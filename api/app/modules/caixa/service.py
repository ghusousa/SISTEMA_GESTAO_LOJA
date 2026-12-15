from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.datas import dia_da_loja, hoje_na_loja
from app.core.exceptions import Duplicado, NaoEncontrado, OperacaoInvalida, Validacao
from app.core.pagination import Pagina, Paginacao
from app.modules.caixa.models import (
    CashClosing,
    CashClosingLine,
    CashClosingRevision,
    CashShift,
    CashShiftMovement,
)
from app.modules.despesas.models import Expense
from app.modules.caixa.schemas import (
    ContagemCaixaOut,
    DiaCaixaOut,
    FechamentoIn,
    FechamentoOut,
    LinhaCaixa,
    MovimentoTurnoIn,
    MovimentoTurnoOut,
    RevisaoFechamentoOut,
    TurnoIn,
    TurnoOut,
)
from app.modules.usuarios.models import User
from app.modules.clientes.models import CustomerPayment
from app.modules.vendas.devolucao import FORMAS_QUE_SAEM_DA_GAVETA
from app.modules.vendas.models import (
    FORMAS_DE_GAVETA,
    FormaPagamento,
    Sale,
    SalePayment,
    SaleReturn,
    SaleReturnPayment,
    StatusVenda,
)

ZERO = Decimal("0.00")


class CaixaService:
    """Leitura analítica: consulta as tabelas de venda direto, sem escrever nelas (CQRS-lite)."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.replay = False

    async def _somar(self, stmt) -> dict[str, Decimal]:
        return {forma: Decimal(valor) for forma, valor in (await self.session.execute(stmt)).all()}

    async def _movimento_do_dia(
        self, dia: date
    ) -> tuple[dict[str, Decimal], dict[str, Decimal], dict[str, Decimal]]:
        """As três coisas que mexem na gaveta hoje: venda, devolução e fiado recebido.

        **Só formas de gaveta.** VALE e FIADO ficam de fora porque não são dinheiro:
        o vale foi pago na venda que o gerou, e o fiado ainda nem foi pago. Somá-los faria
        a loja procurar na gaveta por um dinheiro que nunca entrou, e o caixa fecharia com
        falta todo santo dia em que alguém vendesse no fiado.
        """
        vendas = await self._somar(
            select(SalePayment.method, func.sum(SalePayment.amount))
            .join(Sale, Sale.id == SalePayment.sale_id)
            .where(
                dia_da_loja(Sale.sold_at) == dia,
                Sale.status == StatusVenda.CONCLUIDA,
                SalePayment.method.in_(FORMAS_DE_GAVETA),
            )
            .group_by(SalePayment.method)
        )
        # Pelo dia da DEVOLUÇÃO, nunca pelo da venda (ADR-19): amarrar pela venda
        # reescreveria um caixa já fechado e o esperado de hoje discordaria do de ontem.
        devolucoes = await self._somar(
            select(SaleReturnPayment.method, func.sum(SaleReturnPayment.amount))
            .join(SaleReturn, SaleReturn.id == SaleReturnPayment.return_id)
            .where(
                dia_da_loja(SaleReturn.returned_at) == dia,
                SaleReturn.reversed_at.is_(None),
                SaleReturnPayment.method.in_(FORMAS_QUE_SAEM_DA_GAVETA),
            )
            .group_by(SaleReturnPayment.method)
        )
        recebimentos = await self._somar(
            select(CustomerPayment.method, func.sum(CustomerPayment.amount))
            .where(
                dia_da_loja(CustomerPayment.paid_at) == dia,
                CustomerPayment.reversed_at.is_(None),
            )
            .group_by(CustomerPayment.method)
        )
        return vendas, devolucoes, recebimentos

    async def _gaveta_do_dia(self, dia: date) -> dict[str, Decimal]:
        """Fundo/movimentos dos turnos do dia e despesa paga em dinheiro.

        Despesa antiga (`paid_in_cash IS NULL`) não entra: não informado não é
        dinheiro nem banco. Só `True` sai da gaveta.
        """
        fundo = await self.session.scalar(
            select(func.coalesce(func.sum(CashShift.opening_float), 0)).where(
                CashShift.business_date == dia
            )
        )
        movimentos = await self._somar(
            select(CashShiftMovement.movement_type, func.sum(CashShiftMovement.amount))
            .join(CashShift, CashShift.id == CashShiftMovement.shift_id)
            .where(CashShift.business_date == dia)
            .group_by(CashShiftMovement.movement_type)
        )
        despesas = await self.session.scalar(
            select(func.coalesce(func.sum(Expense.amount), 0)).where(
                Expense.expense_date == dia,
                Expense.paid_in_cash.is_(True),
                Expense.deleted_at.is_(None),
            )
        )
        return {
            "fundo": Decimal(fundo or 0),
            "sangrias": movimentos.get("SANGRIA", ZERO),
            "suprimentos": movimentos.get("SUPRIMENTO", ZERO),
            "despesas_em_dinheiro": Decimal(despesas or 0),
        }

    async def _esperado_do_dia(self, dia: date) -> tuple[dict[str, Decimal], int, int]:
        vendas, devolucoes, recebimentos = await self._movimento_do_dia(dia)
        por_forma = {
            forma: vendas.get(forma, ZERO)
            + recebimentos.get(forma, ZERO)
            - devolucoes.get(forma, ZERO)
            for forma in FORMAS_DE_GAVETA
        }
        gaveta = await self._gaveta_do_dia(dia)
        por_forma[FormaPagamento.DINHEIRO] += (
            gaveta["fundo"]
            + gaveta["suprimentos"]
            - gaveta["sangrias"]
            - gaveta["despesas_em_dinheiro"]
        )
        contagens = (
            await self.session.execute(
                select(Sale.status, func.count())
                .where(dia_da_loja(Sale.sold_at) == dia)
                .group_by(Sale.status)
            )
        ).all()
        concluidas = next((n for s, n in contagens if s == StatusVenda.CONCLUIDA), 0)
        canceladas = next((n for s, n in contagens if s == StatusVenda.CANCELADA), 0)
        return por_forma, int(concluidas), int(canceladas)

    async def dia(self, dia: date) -> DiaCaixaOut:
        esperado, concluidas, canceladas = await self._esperado_do_dia(dia)
        fechamento = await self._fechamento_do_dia(dia)
        contados = (
            {linha.method: linha.counted_amount for linha in fechamento.lines}
            if fechamento
            else {}
        )
        vendas, devolucoes, recebimentos = await self._movimento_do_dia(dia)
        gaveta = await self._gaveta_do_dia(dia)
        turnos = list(
            (
                await self.session.execute(
                    select(CashShift)
                    .where(CashShift.business_date == dia)
                    .order_by(CashShift.id.desc())
                )
            ).scalars().all()
        )
        turno = turnos[0] if turnos else None
        linhas = [
            LinhaCaixa(
                forma=forma,
                vendas=vendas.get(forma, ZERO),
                devolucoes=devolucoes.get(forma, ZERO),
                recebimentos_de_fiado=recebimentos.get(forma, ZERO),
                fundo=gaveta["fundo"] if forma == FormaPagamento.DINHEIRO else ZERO,
                sangrias=gaveta["sangrias"] if forma == FormaPagamento.DINHEIRO else ZERO,
                suprimentos=(
                    gaveta["suprimentos"] if forma == FormaPagamento.DINHEIRO else ZERO
                ),
                despesas_em_dinheiro=(
                    gaveta["despesas_em_dinheiro"]
                    if forma == FormaPagamento.DINHEIRO
                    else ZERO
                ),
                esperado=esperado.get(forma, ZERO),
                contado=contados.get(forma),
                diferenca=(
                    contados[forma] - esperado.get(forma, ZERO) if forma in contados else None
                ),
            )
            # `FORMAS_DE_GAVETA` e não `FormaPagamento`: pedir a contagem de VALE e de
            # FIADO seria pedir para contar o que não está lá.
            for forma in FORMAS_DE_GAVETA
        ]
        return DiaCaixaOut(
            data=dia,
            linhas=linhas,
            total_esperado=sum(esperado.values(), ZERO),
            quantidade_vendas=concluidas,
            quantidade_canceladas=canceladas,
            fechado=fechamento is not None,
            fechamento_id=fechamento.id if fechamento else None,
            estado_abertura=(
                "SEM_ABERTURA"
                if turno is None
                else ("TURNO_ABERTO" if turno.status == "ABERTO" else "TURNO_FECHADO")
            ),
            turno_id=turno.id if turno else None,
        )

    async def _fechamento_do_dia(
        self, dia: date, *, travar: bool = False
    ) -> CashClosing | None:
        stmt = (
            select(CashClosing)
            .options(selectinload(CashClosing.lines))
            .where(CashClosing.closing_date == dia)
            .execution_options(populate_existing=True)
        )
        if travar:
            # Dois refechamentos ao mesmo tempo: sem a trava, os dois leem a mesma
            # ultima revisao e o segundo estoura o UNIQUE (closing_id, revision).
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).unique().scalar_one_or_none()

    async def contagem(self, dia: date) -> ContagemCaixaOut:
        """Contagem cega: formas e estado, nenhum valor (ver ContagemCaixaOut)."""
        fechamento = await self._fechamento_do_dia(dia)
        turno = await self.session.scalar(
            select(CashShift)
            .where(CashShift.business_date == dia)
            .order_by(CashShift.id.desc())
            .limit(1)
        )
        return ContagemCaixaOut(
            data=dia,
            formas=list(FORMAS_DE_GAVETA),
            estado_abertura=(
                "SEM_ABERTURA"
                if turno is None
                else ("TURNO_ABERTO" if turno.status == "ABERTO" else "TURNO_FECHADO")
            ),
            turno_id=turno.id if turno else None,
            fechado=fechamento is not None,
            fechamento_id=fechamento.id if fechamento else None,
        )

    async def dia_fechado(self, dia: date) -> bool:
        """Público: o cancelamento de venda pergunta antes de mexer num dia já conferido."""
        return (
            await self.session.scalar(
                select(CashClosing.id).where(CashClosing.closing_date == dia)
            )
        ) is not None

    async def _revisoes(self, fechamento_id: int) -> list[CashClosingRevision]:
        stmt = (
            select(CashClosingRevision)
            .where(CashClosingRevision.closing_id == fechamento_id)
            .order_by(CashClosingRevision.revision)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def _preservar_legado(self, fechamento: CashClosing) -> None:
        """Fechamento de antes das revisões vira a revisão 1 antes de ser refeito."""
        if await self._revisoes(fechamento.id):
            return
        self.session.add(
            CashClosingRevision(
                closing_id=fechamento.id,
                revision=1,
                user_id=fechamento.user_id,
                note=fechamento.note,
                total_expected=fechamento.total_expected,
                total_counted=fechamento.total_counted,
                lines=[
                    {
                        "forma": linha.method,
                        "esperado": str(linha.expected_amount),
                        "contado": str(linha.counted_amount),
                    }
                    for linha in fechamento.lines
                ],
                created_at=fechamento.closed_at,
            )
        )
        await self.session.flush()

    async def fechar(self, dados: FechamentoIn, usuario: User) -> FechamentoOut:
        """Registra a conferência do dia. Refechar o mesmo dia atualiza o registro.

        O fechamento não trava vendas: é conferência, não bloqueio. Uma venda lançada
        depois simplesmente muda o esperado, e o dia pode ser refechado. O que ele trava é
        o CANCELAMENTO de venda daquele dia (`VendaService.cancelar`), que reescreveria o
        que foi contado sem passar pelo caixa de hoje — para isso existe a devolução.
        """
        hoje_loja = hoje_na_loja()
        if dados.data > hoje_loja:
            raise Validacao("Não dá para fechar o caixa de um dia que ainda não aconteceu.")
        # Lido já, enquanto o objeto está fresco: o rollback da corrida lá embaixo expira
        # tudo o que a sessão carregou, e ler `usuario.id` depois dele, em sessão async,
        # é MissingGreenlet — o ramo que existe para a corrida dava 500 justo nela.
        usuario_id = usuario.id
        usuario_nome = usuario.name

        formas = [c.forma for c in dados.contagens]
        if len(formas) != len(set(formas)):
            raise Validacao("A mesma forma de pagamento foi contada duas vezes.")

        # UMA leitura do esperado, usada para validar E para gravar. Eram duas: uma venda em
        # crédito que entrasse entre elas passava pela validação com esperado zero ("ninguém
        # precisa contar crédito") e caía no snapshot com R$ 50 esperados e zero contado — o
        # fechamento gravava uma falta que ninguém conferiu. Venda que chega depois desta
        # leitura fica para o refechamento, como qualquer venda lançada depois de fechar.
        esperado, _, _ = await self._esperado_do_dia(dados.data)

        # Forma com dinheiro esperado precisa ser conferida: gravar "contado zero" para uma
        # forma que ninguém contou inventaria uma diferença enorme e mentiria sobre o dia.
        # `!= ZERO` e não `> ZERO`: um dia em que se devolveu mais do que se vendeu numa
        # forma tem esperado NEGATIVO — e é justamente o dia que mais precisa de contagem.
        nao_conferidas = [
            forma
            for forma, valor in esperado.items()
            if valor != ZERO and forma not in set(formas)
        ]
        if nao_conferidas:
            raise Validacao(
                "Há formas de pagamento com valor esperado que não foram conferidas.",
                {"formas": sorted(nao_conferidas)},
            )

        contados = {c.forma: c.valor_contado for c in dados.contagens}
        diferencas = {
            str(forma): str(contados.get(forma, ZERO) - esperado.get(forma, ZERO))
            for forma in FORMAS_DE_GAVETA
            if contados.get(forma, ZERO) != esperado.get(forma, ZERO)
        }
        if diferencas and not (dados.observacao or "").strip():
            raise Validacao(
                "O caixa não bateu: a diferença exige uma observação.",
                {"diferencas": diferencas},
            )

        fechamento = await self._fechamento_do_dia(dados.data, travar=True)
        if fechamento is None:
            fechamento = CashClosing(closing_date=dados.data, user_id=usuario_id)
            self.session.add(fechamento)
            try:
                await self.session.flush()
            except IntegrityError:
                # Dois dispositivos fechando o mesmo dia ao mesmo tempo: a UNIQUE de
                # closing_date segura, e a requisição perdedora vira uma atualização.
                await self.session.rollback()
                fechamento = await self._fechamento_do_dia(dados.data, travar=True)
                if fechamento is None:
                    raise
                await self._preservar_legado(fechamento)
                fechamento.user_id = usuario_id
                fechamento.closed_at = datetime.now(UTC)
                for linha in list(fechamento.lines):
                    await self.session.delete(linha)
                await self.session.flush()
        else:
            await self._preservar_legado(fechamento)
            fechamento.user_id = usuario_id
            fechamento.closed_at = datetime.now(UTC)
            for linha in list(fechamento.lines):
                await self.session.delete(linha)
            await self.session.flush()

        fechamento.note = dados.observacao
        total_esperado = ZERO
        total_contado = ZERO
        # `FORMAS_DE_GAVETA`: o CHECK de `cash_closing_lines` só aceita estas quatro, e é
        # ele que garante que VALE e FIADO nunca entrem numa conferência de gaveta.
        for forma in FORMAS_DE_GAVETA:
            valor_esperado = esperado.get(forma, ZERO)
            valor_contado = contados.get(forma, ZERO)
            total_esperado += valor_esperado
            total_contado += valor_contado
            self.session.add(
                CashClosingLine(
                    closing_id=fechamento.id,
                    method=forma,
                    expected_amount=valor_esperado,
                    counted_amount=valor_contado,
                )
            )
        fechamento.total_expected = total_esperado
        fechamento.total_counted = total_contado
        anteriores = await self._revisoes(fechamento.id)
        revisao_numero = anteriores[-1].revision + 1 if anteriores else 1
        self.session.add(
            CashClosingRevision(
                closing_id=fechamento.id,
                revision=revisao_numero,
                user_id=usuario_id,
                note=dados.observacao,
                total_expected=total_esperado,
                total_counted=total_contado,
                lines=[
                    {
                        "forma": str(forma),
                        "esperado": str(esperado.get(forma, ZERO)),
                        "contado": str(contados.get(forma, ZERO)),
                    }
                    for forma in FORMAS_DE_GAVETA
                ],
            )
        )
        # Fechar o dia fecha o turno aberto dele; sem turno, nada trava (loja antiga).
        turnos_abertos = (
            await self.session.execute(
                select(CashShift).where(
                    CashShift.business_date == dados.data, CashShift.status == "ABERTO"
                )
            )
        ).scalars().all()
        for turno in turnos_abertos:
            turno.status = "FECHADO"
            turno.closed_at = datetime.now(UTC)

        await self.session.flush()
        fechado_em = fechamento.closed_at
        fechamento_id = fechamento.id
        await self.session.commit()
        # O retrato DESTA revisao: reler depois do commit devolveria a revisao de
        # outro aparelho que refechou no meio, com o numero e as linhas dele.
        return FechamentoOut(
            id=fechamento_id,
            data=dados.data,
            fechado_por=usuario_nome,
            fechado_em=fechado_em,
            linhas=[
                LinhaCaixa(
                    forma=forma,
                    esperado=esperado.get(forma, ZERO),
                    contado=contados.get(forma, ZERO),
                    diferenca=contados.get(forma, ZERO) - esperado.get(forma, ZERO),
                )
                for forma in sorted(FORMAS_DE_GAVETA, key=str)
            ],
            total_esperado=total_esperado,
            total_contado=total_contado,
            diferenca=total_contado - total_esperado,
            observacao=dados.observacao,
            revisao=revisao_numero,
        )

    async def obter(self, fechamento_id: int) -> FechamentoOut:
        stmt = (
            select(CashClosing, User)
            .join(User, User.id == CashClosing.user_id)
            .options(selectinload(CashClosing.lines))
            .where(CashClosing.id == fechamento_id)
            .execution_options(populate_existing=True)
        )
        linha = (await self.session.execute(stmt)).unique().first()
        if linha is None:
            raise NaoEncontrado("Fechamento não encontrado.")
        fechamento, usuario = linha
        revisoes = await self._revisoes(fechamento.id)
        return self._out(
            fechamento, usuario.name, revisoes[-1].revision if revisoes else 1
        )

    @staticmethod
    def _out(fechamento: CashClosing, nome_usuario: str, revisao: int = 1) -> FechamentoOut:
        return FechamentoOut(
            id=fechamento.id,
            data=fechamento.closing_date,
            fechado_por=nome_usuario,
            fechado_em=fechamento.closed_at,
            linhas=[
                LinhaCaixa(
                    forma=linha.method,
                    esperado=linha.expected_amount,
                    contado=linha.counted_amount,
                    diferenca=linha.counted_amount - linha.expected_amount,
                )
                for linha in sorted(fechamento.lines, key=lambda linha: linha.method)
            ],
            total_esperado=fechamento.total_expected,
            total_contado=fechamento.total_counted,
            diferenca=fechamento.total_counted - fechamento.total_expected,
            observacao=fechamento.note,
            revisao=revisao,
        )

    async def listar(
        self, p: Paginacao, inicio: date | None, fim: date | None
    ) -> Pagina[FechamentoOut]:
        stmt = (
            select(CashClosing, User)
            .join(User, User.id == CashClosing.user_id)
            .options(selectinload(CashClosing.lines))
        )
        if inicio:
            stmt = stmt.where(CashClosing.closing_date >= inicio)
        if fim:
            stmt = stmt.where(CashClosing.closing_date <= fim)
        total = await self.session.scalar(select(func.count()).select_from(stmt.subquery()))
        stmt = stmt.order_by(CashClosing.closing_date.desc()).offset(p.offset).limit(p.limit)
        linhas = (await self.session.execute(stmt)).unique().all()
        maximas = {}
        if linhas:
            maximas = dict(
                (
                    await self.session.execute(
                        select(
                            CashClosingRevision.closing_id,
                            func.max(CashClosingRevision.revision),
                        )
                        .where(
                            CashClosingRevision.closing_id.in_([f.id for f, _ in linhas])
                        )
                        .group_by(CashClosingRevision.closing_id)
                    )
                ).all()
            )
        return Pagina.montar(
            [self._out(f, u.name, maximas.get(f.id, 1)) for f, u in linhas],
            int(total or 0),
            p,
        )

    # ------------------------------------------------------------ turnos
    async def abrir_turno(self, dados: TurnoIn, usuario: User) -> TurnoOut:
        dia = dados.data or hoje_na_loja()
        if dia > hoje_na_loja():
            raise Validacao("Não dá para abrir o turno de um dia que ainda não aconteceu.")
        if dados.client_uuid is not None:
            existente = await self.session.scalar(
                select(CashShift).where(CashShift.client_uuid == dados.client_uuid)
            )
            if existente is not None:
                if existente.business_date != dia or existente.opening_float != dados.fundo:
                    raise Duplicado(
                        "Esta chave já abriu outro turno.", {"turno_id": existente.id}
                    )
                self.replay = True
                return await self._turno_out(existente)
        turno = CashShift(
            business_date=dia,
            opened_by_id=usuario.id,
            opening_float=dados.fundo,
            note=dados.observacao,
            client_uuid=dados.client_uuid,
        )
        self.session.add(turno)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            if dados.client_uuid is not None:
                existente = await self.session.scalar(
                    select(CashShift).where(CashShift.client_uuid == dados.client_uuid)
                )
                if existente is not None:
                    if existente.business_date != dia or existente.opening_float != dados.fundo:
                        raise Duplicado(
                            "Esta chave já abriu outro turno.", {"turno_id": existente.id}
                        ) from exc
                    self.replay = True
                    return await self._turno_out(existente)
            aberto = await self.session.scalar(
                select(CashShift).where(CashShift.status == "ABERTO")
            )
            raise OperacaoInvalida(
                "Já há um turno aberto na gaveta; feche o caixa antes de abrir outro.",
                {"turno_id": aberto.id if aberto else None},
            ) from exc
        await self.session.refresh(turno)
        return await self._turno_out(turno)

    async def obter_turno(self, turno_id: int) -> TurnoOut:
        turno = await self.session.get(CashShift, turno_id)
        if turno is None:
            raise NaoEncontrado("Turno de caixa não encontrado.")
        return await self._turno_out(turno)

    async def listar_turnos(self, p: Paginacao) -> Pagina[TurnoOut]:
        total = await self.session.scalar(select(func.count()).select_from(CashShift))
        turnos = (
            await self.session.execute(
                select(CashShift).order_by(CashShift.id.desc()).offset(p.offset).limit(p.limit)
            )
        ).scalars().all()
        return Pagina.montar(
            [await self._turno_out(t) for t in turnos], int(total or 0), p
        )

    async def mover_turno(
        self, turno_id: int, dados: MovimentoTurnoIn, usuario: User
    ) -> TurnoOut:
        turno = await self.session.scalar(
            select(CashShift)
            .where(CashShift.id == turno_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if turno is None:
            raise NaoEncontrado("Turno de caixa não encontrado.")
        if dados.client_uuid is not None:
            existente = await self.session.scalar(
                select(CashShiftMovement).where(
                    CashShiftMovement.client_uuid == dados.client_uuid
                )
            )
            if existente is not None:
                if (
                    existente.shift_id != turno_id
                    or existente.movement_type != dados.tipo
                    or existente.amount != dados.valor
                ):
                    raise Duplicado(
                        "Esta chave já gravou outro movimento de caixa.",
                        {"movimento_id": existente.id},
                    )
                self.replay = True
                await self.session.rollback()
                return await self.obter_turno(turno_id)
        if turno.status != "ABERTO":
            await self.session.rollback()
            raise OperacaoInvalida(
                "Turno fechado não recebe sangria nem suprimento.", {"turno_id": turno_id}
            )
        self.session.add(
            CashShiftMovement(
                shift_id=turno.id,
                movement_type=dados.tipo,
                amount=dados.valor,
                reason=dados.motivo,
                user_id=usuario.id,
                client_uuid=dados.client_uuid,
            )
        )
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            if dados.client_uuid is None:
                raise
            existente = await self.session.scalar(
                select(CashShiftMovement).where(
                    CashShiftMovement.client_uuid == dados.client_uuid
                )
            )
            if existente is None or existente.shift_id != turno_id:
                raise Duplicado("Esta chave já gravou outro movimento de caixa.")
            self.replay = True
        return await self.obter_turno(turno_id)

    async def _soma(self, stmt) -> Decimal:
        return Decimal(await self.session.scalar(stmt) or 0)

    async def _turno_out(self, turno: CashShift) -> TurnoOut:
        inicio, fim = turno.opened_at, turno.closed_at

        def no_turno(coluna):
            filtros = [coluna >= inicio]
            if fim is not None:
                filtros.append(coluna <= fim)
            return filtros

        vendas = await self._soma(
            select(func.coalesce(func.sum(SalePayment.amount), 0))
            .join(Sale, Sale.id == SalePayment.sale_id)
            .where(
                *no_turno(Sale.sold_at),
                Sale.status == StatusVenda.CONCLUIDA,
                SalePayment.method == FormaPagamento.DINHEIRO,
            )
        )
        devolucoes = await self._soma(
            select(func.coalesce(func.sum(SaleReturnPayment.amount), 0))
            .join(SaleReturn, SaleReturn.id == SaleReturnPayment.return_id)
            .where(
                *no_turno(SaleReturn.returned_at),
                SaleReturn.reversed_at.is_(None),
                SaleReturnPayment.method == FormaPagamento.DINHEIRO,
            )
        )
        recebimentos = await self._soma(
            select(func.coalesce(func.sum(CustomerPayment.amount), 0)).where(
                *no_turno(CustomerPayment.paid_at),
                CustomerPayment.reversed_at.is_(None),
                CustomerPayment.method == FormaPagamento.DINHEIRO,
            )
        )
        despesas = await self._soma(
            select(func.coalesce(func.sum(Expense.amount), 0)).where(
                *no_turno(Expense.created_at),
                # Despesa de outro dia lancada no turno nao saiu desta gaveta hoje.
                Expense.expense_date == turno.business_date,
                Expense.paid_in_cash.is_(True),
                Expense.deleted_at.is_(None),
            )
        )
        movimentos = list(turno.movements)
        sangrias = sum((m.amount for m in movimentos if m.movement_type == "SANGRIA"), ZERO)
        suprimentos = sum(
            (m.amount for m in movimentos if m.movement_type == "SUPRIMENTO"), ZERO
        )
        quem = await self.session.get(User, turno.opened_by_id)
        return TurnoOut(
            id=turno.id,
            data=turno.business_date,
            estado=turno.status,
            aberto_por=quem.name if quem else f"usuário #{turno.opened_by_id}",
            aberto_em=turno.opened_at,
            fechado_em=turno.closed_at,
            fundo=turno.opening_float,
            sangrias=sangrias,
            suprimentos=suprimentos,
            despesas_em_dinheiro=despesas,
            vendas_dinheiro=vendas,
            devolucoes_dinheiro=devolucoes,
            recebimentos_de_fiado_dinheiro=recebimentos,
            esperado_dinheiro=(
                turno.opening_float + vendas + recebimentos - devolucoes
                + suprimentos - sangrias - despesas
            ),
            movimentos=[
                MovimentoTurnoOut(
                    id=m.id, tipo=m.movement_type, valor=m.amount,
                    motivo=m.reason, criado_em=m.created_at,
                )
                for m in movimentos
            ],
        )

    async def listar_revisoes(
        self, fechamento_id: int, p: Paginacao
    ) -> Pagina[RevisaoFechamentoOut]:
        if await self.session.get(CashClosing, fechamento_id) is None:
            raise NaoEncontrado("Fechamento não encontrado.")
        todas = await self._revisoes(fechamento_id)
        pagina = todas[p.offset : p.offset + p.limit]
        nomes = {}
        for revisao in pagina:
            quem = await self.session.get(User, revisao.user_id)
            nomes[revisao.id] = quem.name if quem else f"usuário #{revisao.user_id}"
        return Pagina.montar(
            [
                RevisaoFechamentoOut(
                    id=r.id,
                    fechamento_id=r.closing_id,
                    revisao=r.revision,
                    fechado_por=nomes[r.id],
                    criado_em=r.created_at,
                    total_esperado=r.total_expected,
                    total_contado=r.total_counted,
                    diferenca=r.total_counted - r.total_expected,
                    observacao=r.note,
                    linhas=[
                        LinhaCaixa(
                            forma=linha["forma"],
                            esperado=Decimal(linha["esperado"]),
                            contado=Decimal(linha["contado"]),
                            diferenca=Decimal(linha["contado"]) - Decimal(linha["esperado"]),
                        )
                        for linha in r.lines
                    ],
                )
                for r in pagina
            ],
            len(todas),
            p,
        )
