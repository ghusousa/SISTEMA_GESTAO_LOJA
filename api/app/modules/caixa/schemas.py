import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

from app.modules.vendas.models import FORMAS_DE_GAVETA, FormaPagamento


class ContagemIn(BaseModel):
    forma: FormaPagamento
    valor_contado: Decimal = Field(ge=0, decimal_places=2)

    @field_validator("forma")
    @classmethod
    def _so_gaveta(cls, v: FormaPagamento) -> FormaPagamento:
        """Contar VALE ou FIADO é contar o que não está na gaveta.

        A validação vive aqui para o erro sair 422 com recado legível, em vez de 500 pelo
        CHECK de `cash_closing_lines` — que é a rede, não a porta.
        """
        if v not in FORMAS_DE_GAVETA:
            raise ValueError("Só dinheiro, PIX, débito e crédito entram na conferência do caixa.")
        return v


class FechamentoIn(BaseModel):
    data: date
    contagens: list[ContagemIn] = Field(min_length=1)
    observacao: str | None = Field(default=None, max_length=2000)


class LinhaCaixa(BaseModel):
    """O esperado do dia, aberto nas três coisas que o compõem.

    Um número só não explica nada a quem está com a gaveta aberta: "esperado R$ 1.240" com
    R$ 1.400 contados vira briga. Aberto — vendeu 1.500, devolveu 300, recebeu 40 de fiado
    — a conferência é uma conversa de dez segundos.
    """

    forma: FormaPagamento
    #: O que as vendas do dia trouxeram nesta forma.
    vendas: Decimal = Decimal("0.00")
    #: O que saiu de volta em devolução nesta forma, HOJE (dia da devolução, não da venda).
    devolucoes: Decimal = Decimal("0.00")
    #: Fiado que a cliente veio pagar hoje. Não é venda de hoje, mas é dinheiro de hoje.
    recebimentos_de_fiado: Decimal = Decimal("0.00")
    #: Só em DINHEIRO: fundo/sangria/suprimento dos turnos do dia e despesa da gaveta.
    fundo: Decimal = Decimal("0.00")
    sangrias: Decimal = Decimal("0.00")
    suprimentos: Decimal = Decimal("0.00")
    despesas_em_dinheiro: Decimal = Decimal("0.00")
    esperado: Decimal
    contado: Decimal | None = None
    diferenca: Decimal | None = None


class DiaCaixaOut(BaseModel):
    """O que o sistema esperava receber no dia, por forma de pagamento."""

    data: date
    linhas: list[LinhaCaixa]
    total_esperado: Decimal
    quantidade_vendas: int
    quantidade_canceladas: int
    fechado: bool
    fechamento_id: int | None = None
    #: SEM_ABERTURA (loja antiga/dia sem turno; não trava), TURNO_ABERTO ou TURNO_FECHADO.
    estado_abertura: str = "SEM_ABERTURA"
    turno_id: int | None = None


class FechamentoOut(BaseModel):
    id: int
    data: date
    fechado_por: str
    fechado_em: datetime
    linhas: list[LinhaCaixa]
    total_esperado: Decimal
    total_contado: Decimal
    diferenca: Decimal
    observacao: str | None = None
    revisao: int = 1


class ContagemCaixaOut(BaseModel):
    """O contrato da contagem CEGA: o que contar, sem nenhum valor esperado.

    A tela de fechamento usa ESTA rota, nunca `/caixa/dia`: quem conta nao ve o
    esperado nem recebe campo pre-preenchido, e o servidor nao entrega o numero
    para a tela "so esconder". O esperado aparece depois, na resposta do
    fechamento, com a diferenca e a observacao exigida.
    """

    data: date
    formas: list[FormaPagamento]
    estado_abertura: str
    turno_id: int | None = None
    fechado: bool
    fechamento_id: int | None = None


class TipoMovimentoCaixa(StrEnum):
    SANGRIA = "SANGRIA"
    SUPRIMENTO = "SUPRIMENTO"


class TurnoIn(BaseModel):
    data: date | None = None
    #: Dinheiro COLOCADO nesta abertura. Num segundo turno do mesmo dia nao e a
    #: contagem total de uma gaveta que ja tinha dinheiro: o dia soma os fundos.
    fundo: Decimal = Field(ge=0, decimal_places=2)
    observacao: str | None = Field(default=None, max_length=2000)
    client_uuid: uuid.UUID | None = None


class MovimentoTurnoIn(BaseModel):
    tipo: TipoMovimentoCaixa
    valor: Decimal = Field(gt=0, decimal_places=2)
    motivo: str = Field(min_length=3, max_length=500)
    client_uuid: uuid.UUID | None = None


class MovimentoTurnoOut(BaseModel):
    id: int
    tipo: TipoMovimentoCaixa
    valor: Decimal
    motivo: str
    criado_em: datetime


class TurnoOut(BaseModel):
    id: int
    data: date
    estado: str
    aberto_por: str
    aberto_em: datetime
    fechado_em: datetime | None = None
    fundo: Decimal
    sangrias: Decimal
    suprimentos: Decimal
    despesas_em_dinheiro: Decimal
    vendas_dinheiro: Decimal
    devolucoes_dinheiro: Decimal
    recebimentos_de_fiado_dinheiro: Decimal
    #: fundo + vendas + fiado recebido - devoluções + suprimentos - sangrias
    #: - despesas em dinheiro, só do intervalo deste turno.
    esperado_dinheiro: Decimal
    movimentos: list[MovimentoTurnoOut] = Field(default_factory=list)


class RevisaoFechamentoOut(BaseModel):
    id: int
    fechamento_id: int
    revisao: int
    fechado_por: str
    criado_em: datetime
    total_esperado: Decimal
    total_contado: Decimal
    diferenca: Decimal
    observacao: str | None = None
    linhas: list[LinhaCaixa]
