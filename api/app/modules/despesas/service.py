import calendar
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Duplicado, NaoEncontrado, OperacaoInvalida, Validacao
from app.core.pagination import Pagina, Paginacao
from app.modules.despesas.models import UQ_RECORRENCIA, Expense, ExpenseCategory
from app.modules.despesas.repository import DespesaRepository
from app.modules.despesas.schemas import (
    CategoriaDespesaIn,
    CategoriaDespesaOut,
    DespesaIn,
    DespesaOut,
    DespesaUpdate,
    ReplicacaoOut,
)

ZERO = Decimal("0.00")


def _competencia_para_data(competencia: str) -> date:
    ano, mes = competencia.split("-")
    return date(int(ano), int(mes), 1)


def _dia_no_mes(referencia: date, dia_desejado: int) -> date:
    """Aluguel que vence dia 31 cai no último dia de fevereiro, em vez de estourar."""
    ultimo_dia = calendar.monthrange(referencia.year, referencia.month)[1]
    return date(referencia.year, referencia.month, min(dia_desejado, ultimo_dia))


class DespesaService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = DespesaRepository(session)
        self.replay = False

    # ------------------------------------------------------------ categorias
    async def listar_categorias(self, p: Paginacao) -> Pagina[CategoriaDespesaOut]:
        items, total = await self.repo.listar_categorias(p)
        return Pagina.montar([CategoriaDespesaOut.model_validate(c) for c in items], total, p)

    async def criar_categoria(self, dados: CategoriaDespesaIn) -> ExpenseCategory:
        if dados.client_uuid is not None:
            existente = await self.repo.categoria_por_client_uuid(dados.client_uuid)
            if existente is not None:
                if existente.deleted_at is not None or existente.name != dados.nome:
                    raise Duplicado(
                        "Esta chave já gravou outra categoria de despesa.",
                        {"categoria_id": existente.id},
                    )
                self.replay = True
                return existente
        if await self.repo.categoria_por_nome(dados.nome) is not None:
            raise Duplicado(f"Já existe a categoria de despesa '{dados.nome}'.")
        categoria = ExpenseCategory(name=dados.nome, client_uuid=dados.client_uuid)
        self.session.add(categoria)
        try:
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            if dados.client_uuid is not None:
                existente = await self.repo.categoria_por_client_uuid(dados.client_uuid)
                if existente is not None and existente.name == dados.nome:
                    self.replay = True
                    return existente
            raise Duplicado(f"Já existe a categoria de despesa '{dados.nome}'.") from exc
        await self.session.refresh(categoria)
        return categoria

    async def atualizar_categoria(
        self, categoria_id: int, dados: CategoriaDespesaIn
    ) -> ExpenseCategory:
        categoria = await self.repo.categoria_por_id(categoria_id)
        if categoria is None:
            raise NaoEncontrado("Categoria de despesa não encontrada.")
        existente = await self.repo.categoria_por_nome(dados.nome)
        if existente is not None and existente.id != categoria_id:
            raise Duplicado(f"Já existe a categoria de despesa '{dados.nome}'.")
        categoria.name = dados.nome
        await self.session.commit()
        await self.session.refresh(categoria)
        return categoria

    async def excluir_categoria(self, categoria_id: int) -> None:
        categoria = await self.repo.categoria_por_id(categoria_id)
        if categoria is None:
            raise NaoEncontrado("Categoria de despesa não encontrada.")
        if await self.repo.categoria_tem_despesas(categoria_id):
            raise OperacaoInvalida("Esta categoria ainda tem despesas lançadas.")
        categoria.deleted_at = datetime.now(UTC)
        await self.session.commit()

    # ------------------------------------------------------------ despesas
    @staticmethod
    def _out(despesa: Expense) -> DespesaOut:
        return DespesaOut(
            id=despesa.id,
            categoria_id=despesa.category_id,
            categoria=despesa.category.name if despesa.category else "",
            descricao=despesa.description,
            valor=despesa.amount,
            data=despesa.expense_date,
            competencia=despesa.competencia.strftime("%Y-%m"),
            recorrente=despesa.is_recurring,
            observacao=despesa.note,
            origem_recorrente_id=despesa.recurring_source_id,
            pago_em_dinheiro=despesa.paid_in_cash,
        )

    async def obter(self, despesa_id: int) -> DespesaOut:
        despesa = await self.repo.por_id(despesa_id)
        if despesa is None:
            raise NaoEncontrado("Despesa não encontrada.")
        return self._out(despesa)

    async def listar(
        self,
        p: Paginacao,
        inicio: date | None,
        fim: date | None,
        categoria_id: int | None,
        recorrente: bool | None,
    ) -> Pagina[DespesaOut]:
        if inicio and fim and inicio > fim:
            raise Validacao("A data inicial é depois da final.")
        items, total = await self.repo.listar(p, inicio, fim, categoria_id, recorrente)
        return Pagina.montar([self._out(d) for d in items], total, p)

    async def criar(self, dados: DespesaIn) -> DespesaOut:
        if dados.client_uuid is not None:
            existente = await self.repo.por_client_uuid(dados.client_uuid)
            if existente is not None:
                mesmo = (
                    existente.deleted_at is None
                    and existente.category_id == dados.categoria_id
                    and existente.description == dados.descricao
                    and existente.amount == dados.valor
                    and existente.expense_date == dados.data
                    and existente.is_recurring == dados.recorrente
                    and existente.note == dados.observacao
                    and existente.paid_in_cash == dados.pago_em_dinheiro
                )
                if not mesmo:
                    raise Duplicado(
                        "Esta chave já gravou outra despesa.", {"despesa_id": existente.id}
                    )
                self.replay = True
                return self._out(existente)
        if await self.repo.categoria_por_id(dados.categoria_id) is None:
            raise NaoEncontrado("Categoria de despesa não encontrada.")
        despesa = Expense(
            category_id=dados.categoria_id,
            description=dados.descricao,
            amount=dados.valor,
            expense_date=dados.data,
            is_recurring=dados.recorrente,
            note=dados.observacao,
            client_uuid=dados.client_uuid,
            paid_in_cash=dados.pago_em_dinheiro,
        )
        self.session.add(despesa)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            if dados.client_uuid is None:
                raise
            existente = await self.repo.por_client_uuid(dados.client_uuid)
            if existente is None:
                raise
            self.replay = True
            return self._out(existente)
        return await self.obter(despesa.id)

    async def atualizar(self, despesa_id: int, dados: DespesaUpdate) -> DespesaOut:
        despesa = await self.repo.por_id(despesa_id)
        if despesa is None:
            raise NaoEncontrado("Despesa não encontrada.")
        if dados.categoria_id is not None:
            if await self.repo.categoria_por_id(dados.categoria_id) is None:
                raise NaoEncontrado("Categoria de despesa não encontrada.")
            despesa.category_id = dados.categoria_id
        for campo, valor in (
            ("description", dados.descricao),
            ("amount", dados.valor),
            ("expense_date", dados.data),
            ("is_recurring", dados.recorrente),
            ("note", dados.observacao),
            ("paid_in_cash", dados.pago_em_dinheiro),
        ):
            if valor is not None:
                setattr(despesa, campo, valor)
        await self.session.commit()
        return await self.obter(despesa_id)

    async def excluir(self, despesa_id: int) -> None:
        despesa = await self.repo.por_id(despesa_id)
        if despesa is None:
            raise NaoEncontrado("Despesa não encontrada.")
        despesa.deleted_at = datetime.now(UTC)
        await self.session.commit()

    # ------------------------------------------------------------ recorrentes
    async def replicar_recorrentes(self, competencia: str) -> ReplicacaoOut:
        """Traz as contas fixas para o mês pedido.

        Idempotente pela UNIQUE (origem, competência): rodar de novo não duplica o aluguel,
        devolve quantas já existiam — cada uma contada por si, nunca o lote inteiro.
        """
        referencia = _competencia_para_data(competencia)
        origens_lancadas, chaves_lancadas = await self.repo.lancamentos_da_competencia(referencia)
        modelos = await self.repo.recorrentes_ate(referencia)
        # O vencimento é o da raiz, não o da réplica anterior: o aluguel do dia 31 cai em
        # 28/02 e, copiado de fevereiro, ficaria preso no dia 28 para sempre.
        dias = await self.repo.dias_das_origens({m.recurring_source_id or m.id for m in modelos})

        # Montadas ANTES do primeiro INSERT: o rollback de um savepoint expira objetos, e
        # ler atributo expirado em sessão async é MissingGreenlet (o 500 do caixa).
        novas: list[tuple[tuple[int, str], Expense]] = []
        for modelo in modelos:
            # A origem da réplica é sempre a despesa-raiz, não a réplica anterior:
            # assim a UNIQUE cobre a cadeia inteira e o mês nunca duplica.
            origem_id = modelo.recurring_source_id or modelo.id
            nova = Expense(
                category_id=modelo.category_id,
                description=modelo.description,
                amount=modelo.amount,
                expense_date=_dia_no_mes(
                    referencia, dias.get(origem_id, modelo.expense_date.day)
                ),
                is_recurring=True,
                note=modelo.note,
                recurring_source_id=origem_id,
            )
            novas.append(((modelo.category_id, modelo.description.strip().lower()), nova))

        criadas: list[Expense] = []
        ja_existentes = 0
        for chave, nova in novas:
            if nova.recurring_source_id in origens_lancadas or chave in chaves_lancadas:
                ja_existentes += 1
                continue
            # Um SAVEPOINT por conta: a colisão de uma (a outra replicação simultânea
            # chegou antes) conta só ela como "já estava lá". Desfazer o lote inteiro
            # deixava o mês sem a luz por causa do aluguel — e a tela dizia "tudo lançado".
            try:
                async with self.session.begin_nested():
                    self.session.add(nova)
                    await self.session.flush()
            except IntegrityError as exc:
                # Só a UNIQUE da recorrência é "já estava lá". Qualquer outra violação
                # (categoria excluída no meio, valor inválido) é erro de verdade e não pode
                # virar um "tudo certo" que esconde despesa faltando no mês.
                if UQ_RECORRENCIA not in str(exc.orig):
                    raise
                ja_existentes += 1
                continue
            criadas.append(nova)

        await self.session.commit()

        resultado = [await self.obter(d.id) for d in criadas]
        return ReplicacaoOut(
            competencia=competencia,
            criadas=len(resultado),
            ja_existentes=ja_existentes,
            valor_total=sum((d.valor for d in resultado), ZERO),
            despesas=resultado,
        )
