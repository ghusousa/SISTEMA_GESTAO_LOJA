"""Regras da NFC-e (ADR-41): emitir, consultar e cancelar junto com a venda.

Três promessas que este arquivo cumpre:

1. **Nota autorizada não se emite de novo.** "Emitir" numa venda com nota autorizada
   devolve a mesma nota; dois cliques simultâneos esperam um pelo outro (fila por venda).
   E o banco nunca fica atrás do emissor: referência e tentativa são commitadas ANTES de
   cada envio, então um processo que cai no meio deixa "pode ter saído", nunca "nunca
   saiu" nem "rejeitada" sobre uma nota que o emissor autorizou.
2. **Falha fiscal nunca impede vender.** A venda grava sem passar por aqui; a emissão vem
   depois — pelo botão, ou sozinha (`automatico.py`) — e o que der errado fica na nota,
   com a mensagem, para tentar de novo.
3. **Venda com nota autorizada só se cancela se a nota se cancelar.** A nota vai ao
   emissor ANTES; se ele recusar (prazo de 30 minutos da SEFAZ, sem internet...), a venda
   continua concluída e a tela diz por quê. O contrário — venda cancelada e nota valendo —
   é imposto sobre uma venda que não existe.
"""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.exceptions import AppError, OperacaoInvalida, Validacao
from app.core.pagination import Pagina, Paginacao
from app.modules.catalogo.service import CatalogoService
from app.modules.configuracao.service import ConfiguracaoService
from app.modules.fiscal import emissores
from app.modules.fiscal.emissores import (
    DadosFiscaisIncompletos,
    Emissor,
    NotaParaEmitir,
    Resultado,
)
from app.modules.fiscal.models import (
    ESTADOS_DA_FILA,
    PENDENCIA_FISCAL_DEVOLUCAO,
    Ambiente,
    FilaFiscal,
    NotaFiscal,
    StatusNota,
)
from app.modules.fiscal.nfce import DadosDaLoja, montar_nota, o_que_falta
from app.modules.fiscal.repository import FiscalRepository, nova_referencia
from app.modules.fiscal.schemas import EmissorOut, FilaFiscalOut, NfceOut, NotaOut
from app.modules.usuarios.models import User
from app.modules.vendas.models import StatusVenda
from app.modules.vendas.schemas import VendaOut
from app.modules.vendas.service import VendaService

#: Mínimo da SEFAZ para a justificativa do cancelamento (e máximo, 255).
JUSTIFICATIVA_MINIMA = 15
JUSTIFICATIVA_MAXIMA = 255


def emissor_out() -> EmissorOut:
    estado = emissores.estado_do_emissor()
    return EmissorOut(
        nome=estado.nome,
        ambiente=estado.ambiente,
        configurado=estado.configurado,
        faltando=estado.faltando,
        emitir_automatico=settings.fiscal_emitir_automatico,
    )


class VendaComDevolucao(OperacaoInvalida):
    code = "VENDA_COM_DEVOLUCAO"


def _fila_out(linha: FilaFiscal) -> FilaFiscalOut:
    return FilaFiscalOut(
        id=linha.id, venda_id=linha.sale_id, tipo=linha.tipo, estado=linha.estado,
        tentativas=linha.tentativas, erro_original=linha.erro_original,
        criada_em=linha.created_at, atualizada_em=linha.updated_at,
    )


def _resumo(nota: NotaFiscal) -> dict:
    return {"status": nota.status, "chave": nota.chave, "mensagem": nota.mensagem}


class FiscalService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = FiscalRepository(session)

    async def _out(self, venda_id: int, nota: NotaFiscal | None) -> NfceOut:
        if nota is not None:
            # `updated_at` é do banco (onupdate): depois do commit, só relendo.
            await self.session.refresh(nota)
        fila = (
            await self.session.execute(
                select(FilaFiscal).where(FilaFiscal.sale_id == venda_id).order_by(FilaFiscal.id)
            )
        ).scalars().all()
        return NfceOut(
            venda_id=venda_id,
            emissor=emissor_out(),
            nota=NotaOut.model_validate(nota) if nota is not None else None,
            fila=[_fila_out(linha) for linha in fila],
        )

    @staticmethod
    async def _registrar_fila(
        venda_id: int, tipo: str, estado: str,
        erro: str | None = None, *, incrementar: bool = False,
    ) -> None:
        """Sessão própria e commit imediato: erro/rollback da emissão não apaga a fila."""
        async with SessionLocal() as sessao:
            # INSERT ... ON CONFLICT DO NOTHING antes da trava: dois cliques ao mesmo
            # tempo nao estouram o UNIQUE (a corrida que o log da rodada pausada ja
            # tinha mostrado), e o FOR UPDATE serializa quem atualiza estado/tentativas.
            await sessao.execute(
                insert(FilaFiscal)
                .values(sale_id=venda_id, tipo=tipo, estado=estado, tentativas=0)
                .on_conflict_do_nothing(index_elements=[FilaFiscal.sale_id, FilaFiscal.tipo])
            )
            linha = await sessao.scalar(
                select(FilaFiscal)
                .where(FilaFiscal.sale_id == venda_id, FilaFiscal.tipo == tipo)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            assert linha is not None
            linha.estado = estado
            if erro is not None:
                linha.erro_original = erro
            if incrementar:
                linha.tentativas += 1
            await sessao.commit()

    async def listar_fila(self, p: Paginacao, estado: str | None) -> Pagina[FilaFiscalOut]:
        if estado is not None and estado not in ESTADOS_DA_FILA:
            raise Validacao(
                "Estado da fila fiscal desconhecido.", {"estados": list(ESTADOS_DA_FILA)}
            )
        stmt = select(FilaFiscal)
        if estado:
            stmt = stmt.where(FilaFiscal.estado == estado)
        total = await self.session.scalar(select(func.count()).select_from(stmt.subquery()))
        linhas = (
            await self.session.execute(
                stmt.order_by(FilaFiscal.id.desc()).offset(p.offset).limit(p.limit)
            )
        ).scalars().all()
        return Pagina.montar([_fila_out(linha) for linha in linhas], int(total or 0), p)

    # ------------------------------------------------------------------ leitura
    async def obter(self, venda_id: int, usuario: User) -> NfceOut:
        # A venda decide quem enxerga: a vendedora vê a nota só das vendas dela.
        await VendaService(self.session).obter(venda_id, usuario)
        return await self._out(venda_id, await self.repo.por_venda(venda_id))

    # ------------------------------------------------------------------ emissão
    async def emitir(self, venda_id: int, usuario: User) -> NfceOut:
        vendas = VendaService(self.session)
        venda = await vendas.obter(venda_id, usuario)
        existente = await self.repo.por_venda(venda_id)
        devolvidos = [
            {
                "variante_id": item.variante_id,
                "quantidade": item.quantidade,
                "quantidade_devolvida": item.quantidade_devolvida,
            }
            for item in venda.itens
            if item.quantidade_devolvida > 0
        ]
        if devolvidos:
            # A integração Focus existente só emite, consulta e cancela NFC-e
            # (emissores.Emissor): não há nota de devolução nela. Inventar um
            # caminho SEFAZ seria pior que a pendência nomeada para o contador.
            pendencia = PENDENCIA_FISCAL_DEVOLUCAO
            await self._registrar_fila(venda_id, "DEVOLUCAO", "PENDENCIA", pendencia)
            if existente is not None and existente.status == StatusNota.AUTORIZADA:
                return await self._out(venda_id, existente)
            raise VendaComDevolucao(
                "Venda com devolução não emite NFC-e cheia: ficou pendência fiscal "
                "nomeada na fila.",
                {"itens_devolvidos": devolvidos, "pendencia_fiscal": pendencia},
            )
        try:
            emissor = emissores.emissor_configurado()
        except AppError as exc:
            await self._registrar_fila(
                venda_id, "EMISSAO", "PENDENTE", f"{exc.code}: {exc.message}", incrementar=True
            )
            raise
        if (
            existente is not None
            and existente.status == StatusNota.AUTORIZADA
            and self._mesma_origem(existente, emissor)
        ):
            return await self._out(venda_id, existente)
        if venda.status != StatusVenda.CONCLUIDA:
            raise OperacaoInvalida("Venda cancelada não emite NFC-e.")
        await self._registrar_fila(venda_id, "EMISSAO", "PENDENTE", incrementar=True)
        try:
            nota_para_emitir = await self._preparar(venda)
            async with self.repo.uma_emissao_por_vez(venda_id):
                resultado = await self._emitir_na_fila(
                    venda_id, emissor, vendas, usuario, nota_para_emitir
                )
        except AppError as exc:
            await self._registrar_fila(venda_id, "EMISSAO", "ERRO", f"{exc.code}: {exc.message}")
            raise
        estado = {
            StatusNota.AUTORIZADA: "CONCLUIDA",
            StatusNota.REJEITADA: "REJEITADA",
            StatusNota.CANCELADA: "CONCLUIDA",
        }.get(resultado.nota.status if resultado.nota else None, "PENDENTE")
        await self._registrar_fila(
            venda_id, "EMISSAO", estado,
            resultado.nota.mensagem if resultado.nota else None,
        )
        return await self.obter(venda_id, usuario)

    async def _emitir_na_fila(
        self,
        venda_id: int,
        emissor: Emissor,
        vendas: VendaService,
        usuario: User,
        nota_para_emitir: NotaParaEmitir,
    ) -> NfceOut:
        nota = await self._travar_para_emitir(venda_id, emissor, vendas, usuario)

        if nota.status == StatusNota.AUTORIZADA:
            # Outro pedido autorizou enquanto este esperava a trava.
            await self.session.commit()
            return await self._out(venda_id, nota)
        if nota.status == StatusNota.CANCELADA:
            erro = OperacaoInvalida("A NFC-e desta venda foi cancelada.", {"nfce": _resumo(nota)})
            await self.session.rollback()  # expira a nota: a mensagem sai antes
            raise erro

        if nota.status == StatusNota.PENDENTE and nota.tentativas > 0:
            # Já foi enviada e não teve resposta: pergunta antes de reenviar.
            consulta = await emissor.consultar(nota.referencia)
            if consulta.encontrada and consulta.status != StatusNota.REJEITADA:
                self._aplicar(nota, consulta)
                await self.session.commit()
                return await self._out(venda_id, nota)

        # O envio é anotado e commitado ANTES do POST: se o processo cair com o emissor já
        # tendo autorizado, a linha diz "pode ter saído" (PENDENTE, tentativa contada), e
        # quem vier depois — cancelar a venda, trocar de ambiente, tentar de novo — pergunta
        # ao emissor. Gravada só com a resposta, a queda deixava REJEITADA (o cancelamento
        # nem perguntava) ou PENDENTE com 0 tentativas (a troca de ambiente largava a nota).
        nota.status = StatusNota.PENDENTE
        nota.tentativas += 1
        nota.mensagem = (
            "Enviada ao emissor, sem resposta registrada. Tentar de novo pergunta a ele "
            "antes de reenviar."
        )
        await self.session.commit()
        # O commit soltou a trava da linha: retrava e relê a venda (um cancelamento pode
        # ter entrado nesse vão). Outro "Emitir" não entra: a fila é por venda.
        nota = await self._travar_para_emitir(venda_id, emissor, vendas, usuario)
        self._aplicar(nota, await emissor.emitir(nota.referencia, nota_para_emitir))
        await self.session.commit()
        return await self._out(venda_id, nota)

    async def _travar_para_emitir(
        self, venda_id: int, emissor: Emissor, vendas: VendaService, usuario: User
    ) -> NotaFiscal:
        """A nota da venda, travada (`FOR UPDATE`) até o fim do pedido, com a referência do
        emissor de agora JÁ gravada e commitada: nenhuma referência sai para o emissor antes
        de estar no banco (ver models.py). Se o processo cair no meio do envio, a próxima
        tentativa acha o que o emissor já fez em vez de sortear outra — duas notas."""
        await self.repo.garantir(venda_id, emissor=emissor.nome, ambiente=emissor.ambiente)
        await self.session.commit()
        while True:
            nota = await self.repo.por_venda(venda_id, travar=True)
            assert nota is not None
            # Relida COM a nota travada: um cancelamento que terminou enquanto este pedido
            # esperava não pode ganhar uma nota de presente.
            venda = await vendas.obter(venda_id, usuario)
            if venda.status != StatusVenda.CONCLUIDA:
                await self.session.rollback()
                raise OperacaoInvalida("Venda cancelada não emite NFC-e.")
            if any(item.quantidade_devolvida > 0 for item in venda.itens):
                await self.session.rollback()
                raise VendaComDevolucao(
                    "A venda ganhou devolução antes do envio; NFC-e cheia recusada."
                )
            if self._mesma_origem(nota, emissor):
                return nota
            if not self._pode_recomecar(nota):
                erro = OperacaoInvalida(
                    f"A NFC-e desta venda é do emissor '{nota.emissor}' em {nota.ambiente} "
                    f"(situação: {nota.status}). Emitir por outro emissor ou ambiente "
                    "deixaria a venda com duas notas: confira no painel dele primeiro.",
                    {"nfce": _resumo(nota)},
                )
                # O rollback expira a nota: ler `nota.emissor` depois dele é MissingGreenlet
                # (um 500 no lugar desta recusa).
                await self.session.rollback()
                raise erro
            # Troca de emissor/ambiente (homologação → produção): a referência nova segue a
            # mesma regra da linha nova — commit antes do envio — e a volta do laço retrava
            # a linha e relê a venda, como na primeira passada.
            self._recomecar(nota, emissor)
            await self.session.commit()

    async def emitir_pelo_sistema(self, venda_id: int, vendedor_id: int) -> NfceOut:
        """Emissão automática depois da venda, em nome de quem vendeu (`automatico.py`)."""
        from app.modules.usuarios.service import UsuarioService

        vendedora = await UsuarioService(self.session).obter(vendedor_id)
        return await self.emitir(venda_id, vendedora)

    async def _preparar(self, venda: VendaOut) -> NotaParaEmitir:
        config = await ConfiguracaoService(self.session).obter()
        loja = DadosDaLoja(
            documento=config.documento,
            inscricao_estadual=config.inscricao_estadual,
            regime_tributario=config.regime_tributario,
            serie_nfce=config.serie_nfce,
        )
        pecas = await CatalogoService(self.session).dados_fiscais_das_pecas(
            [item.variante_id for item in venda.itens]
        )
        faltando, sem_ncm = o_que_falta(loja, pecas)
        faltando.extend(
            f"Peça #{item.variante_id} não encontrada no catálogo"
            for item in venda.itens
            if item.variante_id not in pecas
        )
        if faltando:
            raise DadosFiscaisIncompletos(
                "Faltam dados fiscais para emitir a NFC-e desta venda.",
                {"faltando": faltando, "produtos_sem_ncm": sem_ncm},
            )
        return montar_nota(venda, loja, pecas, datetime.now(settings.tz_loja))

    # ------------------------------------------------------------------ cancelamento
    async def _aplicar_na_nota(self, venda_id: int, aplicar) -> None:
        """Transação curta: trava a nota, aplica a palavra do emissor e confirma.

        É a única escrita do cancelamento, e acontece DEPOIS da chamada externa —
        nenhuma transação (nem trava de linha) fica aberta enquanto a rede responde.
        """
        nota = await self.repo.por_venda(venda_id, travar=True)
        if nota is not None:
            aplicar(nota)
        await self.session.commit()

    async def registrar_reconciliacao(self, venda_id: int, erro: str) -> None:
        """A nota caiu lá fora e a venda não pôde cair aqui: pendência nomeada."""
        await self._registrar_fila(
            venda_id,
            "CANCELAMENTO",
            "PENDENCIA",
            "RECONCILIACAO_FISCAL_CANCELAMENTO: a NFC-e foi cancelada no emissor, "
            f"mas a venda continua concluída ({erro}). Resolver com o contador; "
            "não emitir outra nota sem conferir.",
        )

    async def cancelar_nota_da_venda(self, venda_id: int, justificativa: str) -> bool:
        """Cancela a nota SEM transação aberta durante a chamada externa (Fase 5).

        Estados explícitos na fila persistente: CANCELAMENTO/PENDENTE é gravado e
        confirmado ANTES de falar com o emissor (queda no meio deixa o trabalho
        visível, com tentativa contada), CONCLUIDA ou ERRO (com a resposta original)
        depois. Devolve True só quando uma nota que valia foi cancelada lá fora —
        é o que deixa a venda registrar reconciliação se o cancelamento local
        falhar em seguida. Recusa continua sendo AppError, como antes.
        """
        nota = await self.repo.por_venda(venda_id)
        if nota is None or nota.status in (StatusNota.REJEITADA, StatusNota.CANCELADA):
            await self.session.rollback()
            return False  # nada vale na SEFAZ: a venda segue
        # Fotografia: depois do rollback o objeto expira, e a rede não espera o banco.
        status, emissor_nome, ambiente, referencia = (
            nota.status, nota.emissor, nota.ambiente, nota.referencia
        )
        resumo = _resumo(nota)

        estado = emissores.estado_do_emissor()
        homologacao_ligada = (
            estado.configurado
            and estado.nome == emissor_nome
            and estado.ambiente == Ambiente.HOMOLOGACAO
        )
        if ambiente == Ambiente.HOMOLOGACAO and not homologacao_ligada:
            # Nota de teste, sem valor fiscal. Não há imposto a desfazer.
            await self.session.rollback()
            return False

        emissor = emissores.emissor_da_nota(emissor_nome)  # 409 se sumiu do .env
        if emissor.ambiente != ambiente:
            await self.session.rollback()
            raise OperacaoInvalida(
                f"A NFC-e desta venda é de {ambiente}, e o servidor está em "
                f"{emissor.ambiente}: ela só pode ser cancelada no ambiente em que nasceu.",
                {"nfce": resumo},
            )
        texto = " ".join(justificativa.split())
        if status == StatusNota.AUTORIZADA and len(texto) < JUSTIFICATIVA_MINIMA:
            await self.session.rollback()
            raise Validacao(
                "Esta venda tem NFC-e autorizada: o motivo do cancelamento vai para a SEFAZ "
                f"e precisa de pelo menos {JUSTIFICATIVA_MINIMA} caracteres.",
                {"minimo": JUSTIFICATIVA_MINIMA},
            )

        await self.session.rollback()  # fecha a leitura: daqui em diante, só rede
        await self._registrar_fila(venda_id, "CANCELAMENTO", "PENDENTE", incrementar=True)

        if status == StatusNota.PENDENTE:
            # Sem resposta definitiva: pode ter sido autorizada. Pergunta antes. Só
            # resposta definitiva libera — "não existe" ou "recusada"; o resto trava.
            consulta = await emissor.consultar(referencia)
            if not consulta.encontrada or consulta.status == StatusNota.REJEITADA:
                def _rejeitada(n: NotaFiscal) -> None:
                    if n.status == StatusNota.PENDENTE:
                        n.status = StatusNota.REJEITADA
                        n.mensagem = (
                            "Venda cancelada antes de a NFC-e ser autorizada: "
                            "nenhuma nota vale."
                        )

                await self._aplicar_na_nota(venda_id, _rejeitada)
                await self._registrar_fila(venda_id, "CANCELAMENTO", "CONCLUIDA")
                return False
            if consulta.status == StatusNota.CANCELADA:
                await self._aplicar_na_nota(
                    venda_id, lambda n: self._aplicar(n, consulta)
                )
                await self._registrar_fila(venda_id, "CANCELAMENTO", "CONCLUIDA")
                return True
            if consulta.status != StatusNota.AUTORIZADA or not (consulta.chave or resumo["chave"]):
                await self._registrar_fila(
                    venda_id, "CANCELAMENTO", "ERRO",
                    consulta.mensagem or "consulta sem resposta definitiva",
                )
                raise OperacaoInvalida(
                    "Não deu para confirmar com o emissor fiscal se a NFC-e desta venda foi "
                    "autorizada (processando na SEFAZ, emissor ocupado ou sem internet), "
                    "então a venda NÃO foi cancelada. Tente de novo em um minuto — cancelar "
                    "agora poderia deixar uma nota valendo.",
                    {"nfce": resumo},
                )
            # Autorizada lá: a palavra do emissor entra no banco antes do DELETE.
            await self._aplicar_na_nota(venda_id, lambda n: self._aplicar(n, consulta))
            resumo = {**resumo, "status": StatusNota.AUTORIZADA, "chave": consulta.chave}
            if len(texto) < JUSTIFICATIVA_MINIMA:
                await self._registrar_fila(
                    venda_id, "CANCELAMENTO", "ERRO", "justificativa curta demais"
                )
                raise Validacao(
                    "Esta venda tem NFC-e autorizada: o motivo do cancelamento vai para a "
                    f"SEFAZ e precisa de pelo menos {JUSTIFICATIVA_MINIMA} caracteres.",
                    {"minimo": JUSTIFICATIVA_MINIMA},
                )

        resposta = await emissor.cancelar(referencia, texto[:JUSTIFICATIVA_MAXIMA])
        if resposta.status != StatusNota.CANCELADA:
            await self._registrar_fila(
                venda_id, "CANCELAMENTO", "ERRO",
                resposta.mensagem or "sem resposta do emissor",
            )
            raise OperacaoInvalida(
                "O emissor fiscal não cancelou a NFC-e desta venda, então a venda também "
                f"NÃO foi cancelada. Resposta: {resposta.mensagem or 'sem resposta'}. "
                "A SEFAZ só cancela NFC-e até 30 minutos depois da autorização; passado "
                "isso, registre a Devolução das peças (e veja com o contador a nota de "
                "devolução).",
                {"nfce": {**resumo, "resposta_do_emissor": resposta.mensagem}},
            )
        await self._aplicar_na_nota(venda_id, lambda n: self._aplicar(n, resposta))
        await self._registrar_fila(
            venda_id, "CANCELAMENTO", "CONCLUIDA", resposta.mensagem
        )
        return True

    # ------------------------------------------------------------------ apoio
    @staticmethod
    def _mesma_origem(nota: NotaFiscal, emissor: Emissor) -> bool:
        return nota.emissor == emissor.nome and nota.ambiente == emissor.ambiente

    @staticmethod
    def _pode_recomecar(nota: NotaFiscal) -> bool:
        """Trocar de emissor/ambiente só larga a nota antiga quando ela não vale nada:
        de homologação (sem valor fiscal), rejeitada, ou que nunca chegou a ser enviada.
        "Nunca enviada" é `tentativas == 0` — e só quer dizer isso porque a tentativa é
        commitada antes do POST (`_emitir_na_fila`): uma queda no meio deixa 1, não 0."""
        return (
            nota.ambiente == Ambiente.HOMOLOGACAO
            or nota.status == StatusNota.REJEITADA
            or (nota.status == StatusNota.PENDENTE and nota.tentativas == 0)
        )

    @staticmethod
    def _recomecar(nota: NotaFiscal, emissor: Emissor) -> None:
        nota.emissor = emissor.nome
        nota.ambiente = emissor.ambiente
        nota.referencia = nova_referencia(nota.sale_id)
        nota.status = StatusNota.PENDENTE
        nota.tentativas = 0
        for campo in ("numero", "serie", "chave", "protocolo", "url_danfe", "url_xml"):
            setattr(nota, campo, None)
        nota.autorizada_em = None
        nota.cancelada_em = None
        nota.mensagem = None

    @staticmethod
    def _aplicar(nota: NotaFiscal, resultado: Resultado) -> None:
        if resultado.status is None:
            return
        agora = datetime.now(settings.tz_loja)
        chave = resultado.chave or nota.chave
        if resultado.status == StatusNota.AUTORIZADA and not chave:
            # Autorizada sem chave não se consulta nem se cancela: fica pendente, e a
            # próxima tentativa consulta o emissor de novo.
            nota.status = StatusNota.PENDENTE
            nota.mensagem = "O emissor disse 'autorizada' sem mandar a chave. Consulte de novo."
            return
        nota.status = resultado.status
        nota.mensagem = resultado.mensagem
        nota.numero = resultado.numero if resultado.numero is not None else nota.numero
        nota.serie = resultado.serie if resultado.serie is not None else nota.serie
        nota.chave = chave
        nota.url_danfe = resultado.url_danfe or nota.url_danfe
        nota.url_xml = resultado.url_xml or nota.url_xml
        if resultado.status == StatusNota.AUTORIZADA:
            nota.protocolo = resultado.protocolo or nota.protocolo
            nota.autorizada_em = nota.autorizada_em or agora
        if resultado.status == StatusNota.CANCELADA:
            nota.cancelada_em = nota.cancelada_em or agora
