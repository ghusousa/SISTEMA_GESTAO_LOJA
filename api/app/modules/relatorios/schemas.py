from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, model_validator

from app.core.pagination import Pagina


class ResumoOut(BaseModel):
    """O resultado do período: quanto entrou, quanto custou e quanto sobrou."""

    inicio: date
    fim: date
    #: O que foi vendido no período, antes de descontar o que voltou.
    faturamento: Decimal
    #: O que voltou pela porta — reconhecido no dia da DEVOLUÇÃO, não no da venda.
    #: Aparece separado de propósito: taxa de devolução é sinal de gestão (fornecedor
    #: ruim, grade errada, foto que engana), e somada em silêncio ao faturamento ela fica
    #: invisível exatamente para quem precisaria agir.
    devolucoes: Decimal = Decimal("0.00")
    #: `faturamento - devolucoes`. É este que fecha com o dinheiro.
    faturamento_liquido: Decimal = Decimal("0.00")
    custo_mercadoria_vendida: Decimal
    #: Custo das peças que voltaram E foram para a arara de novo. Peça com defeito não
    #: entra aqui: ela continua sendo custo da loja, porque de fato foi perdida.
    cmv_devolvido: Decimal = Decimal("0.00")
    lucro_bruto: Decimal
    despesas: Decimal
    #: O que a maquininha ficou das vendas no cartão do período, já abatida a taxa da parte
    #: devolvida no período (ADR-35). Sai do resultado: é custo de receber, não de vender.
    taxas_cartao: Decimal = Decimal("0.00")
    #: Comissão da equipe no período (a mesma conta da folha, líquida de devolução).
    comissoes: Decimal = Decimal("0.00")
    #: Perdas de estoque conhecidas: ajuste/inventário para menos, ao último custo.
    perdas_estoque: Decimal = Decimal("0.00")
    #: `lucro_bruto - despesas - taxas_cartao - comissoes - perdas_estoque`, só sobre
    #: a parte conhecida. Com `resultado_completo=False` não é o resultado da loja.
    resultado: Decimal
    #: Lucro conhecido sobre a receita líquida CONHECIDA. `null` sem base — margem
    #: de período sem venda conhecida não é 0%, é pergunta sem resposta.
    margem_bruta_pct: Decimal | None
    #: Pendências que tiram o selo do resultado: vendas com peça sem custo conhecido
    #: (e o valor líquido delas) e pagamentos no cartão sem taxa (e o valor deles).
    vendas_sem_custo: int = 0
    valor_sem_custo: Decimal = Decimal("0.00")
    pagamentos_sem_taxa: int = 0
    valor_sem_taxa: Decimal = Decimal("0.00")
    resultado_completo: bool = True
    #: O que este número NÃO inclui, dito em voz alta (imposto, por exemplo).
    nao_incluido: list[str] = []
    #: O custo usado é o último custo congelado, não custo médio.
    tipo_custo: str = "ULTIMO_CUSTO"
    quantidade_vendas: int
    quantidade_pecas: int
    pecas_devolvidas: int = 0
    ticket_medio: Decimal
    vendas_canceladas: int
    #: Quanto saiu no fiado no período (é faturamento, mas ainda não é dinheiro).
    vendas_a_prazo: Decimal = Decimal("0.00")
    #: Fiado recebido no período (é dinheiro, mas não é venda deste período).
    recebimentos_de_fiado: Decimal = Decimal("0.00")


class DiaVendaOut(BaseModel):
    data: date
    faturamento: Decimal
    quantidade_vendas: int
    quantidade_pecas: int


class MaisVendidoOut(BaseModel):
    variante_id: int
    produto: str
    tamanho: str
    cor: str
    codigo_barras: str
    #: Líquidos do período: vendido menos devolvido, desconto rateado.
    quantidade: int
    faturamento: Decimal
    #: `null` com peça sem custo conhecido no período.
    lucro_bruto: Decimal | None
    custo_conhecido: bool = True
    tipo_custo: str = "ULTIMO_CUSTO"


class DespesaCategoriaOut(BaseModel):
    categoria_id: int
    categoria: str
    total: Decimal
    percentual: Decimal
    quantidade: int


class EstoqueBaixoOut(BaseModel):
    variante_id: int
    produto: str
    tamanho: str
    cor: str
    codigo_barras: str
    saldo: int
    estoque_minimo: int
    faltam: int
    preco_custo: Decimal | None
    custo_conhecido: bool = True
    tipo_custo: str = "ULTIMO_CUSTO"

    @model_validator(mode="after")
    def _custo_desconhecido_e_nulo(self):
        # Integração: desconhecido sai null, nunca 0.00 com bandeira ao lado —
        # tela que lê só o número não pode transformar pendência em custo zero.
        if not self.custo_conhecido:
            self.preco_custo = None
        return self


class RecebivelOut(BaseModel):
    """Quanto cai na conta num dia: o bruto das parcelas, a taxa e o que sobra (ADR-35).

    Estorno no cartão aparece no dia da devolução, com valores negativos.
    """

    data: date
    bruto: Decimal
    #: Só a taxa conhecida; o bruto sem taxa vai ao lado, não vira líquido cheio calado.
    taxa: Decimal
    #: `null` quando há bruto sem taxa conhecida: líquido chutado não sai.
    liquido: Decimal | None
    valor_sem_taxa: Decimal = Decimal("0.00")


# ------------------------------------------------------------------ equipe (ADR-37)


class VendedoraOut(BaseModel):
    """O período de uma pessoa da equipe, já com as devoluções abatidas.

    A devolução entra no dia em que ACONTECEU (ADR-19) e pesa para quem fez a venda
    original, não para quem atendeu a troca: a comissão paga sobre a blusa que voltou é
    estornada no mês em que ela voltou. Por isso o líquido pode ficar negativo num período
    só de devoluções — e a comissão, também: é o estorno.
    """

    usuario_id: int
    nome: str
    #: A % de HOJE (a que o dono configurou), que vale para as vendas novas. Não é,
    #: necessariamente, a da `comissao` abaixo: cada venda guarda a sua (ADR-37).
    comissao_percentual: Decimal
    quantidade_vendas: int
    #: Vendas concluídas no período, com desconto. Cancelada não conta.
    faturamento: Decimal
    #: O que voltou no período, das vendas dela (de qualquer época).
    devolucoes: Decimal
    #: `faturamento - devolucoes`: a base da comissão.
    faturamento_liquido: Decimal
    #: Peças vendidas menos as que voltaram no período.
    pecas: int
    #: Faturamento ÷ número de vendas — a mesma conta do resumo da loja.
    ticket_medio: Decimal
    #: Σ (total da venda × % DA VENDA) − Σ (devolvido × % da venda ORIGINAL), ÷ 100,
    #: arredondado uma vez no centavo. Com a % mudada no período, não é
    #: `faturamento_liquido × comissao_percentual` — a venda de antes leva a % de antes.
    comissao: Decimal


class PaginaVendedoras(Pagina[VendedoraOut]):
    """A página e os totais do PERÍODO INTEIRO — a folha soma a equipe toda, não a página."""

    faturamento_liquido_total: Decimal
    comissao_total: Decimal


class MeuDiaOut(BaseModel):
    """O dia de quem está logado, sem custo nem lucro: é o que a vendedora vê no PDV."""

    data: date
    #: Vendido hoje menos o que voltou hoje das vendas dela — a mesma base da comissão.
    vendido: Decimal
    quantidade_vendas: int
    pecas: int
    #: `null` quando o dono não definiu meta: o PDV não mostra a régua.
    meta: Decimal | None = None
    #: Quanto falta para a meta (zero quando já bateu). `null` sem meta.
    falta: Decimal | None = None


# ------------------------------------------------------- giro do estoque (ADR-38)


class EstoqueParadoOut(BaseModel):
    variante_id: int
    produto_id: int
    produto: str
    tamanho: str
    cor: str
    codigo_barras: str
    saldo: int
    #: Última venda desta peça (movimento VENDA). `null` = nunca vendeu.
    ultima_venda: datetime | None
    #: Última entrada de mercadoria. `null` = o saldo veio de outro caminho (cadastro
    #: antigo, ajuste, inventário) — aí a conta começa no cadastro da peça.
    ultima_entrada: datetime | None
    #: Dias no calendário da loja desde a última venda (ou, sem venda, desde a última
    #: entrada; sem as duas, desde o cadastro).
    dias_parada: int
    preco_custo: Decimal | None
    preco_venda: Decimal
    #: `saldo × custo`; `null` sem custo conhecido, nunca zero.
    valor_em_custo: Decimal | None
    #: `saldo × preço de venda`: quanto entraria se tudo vendesse pelo preço cheio.
    valor_em_venda: Decimal
    custo_conhecido: bool = True
    tipo_custo: str = "ULTIMO_CUSTO"

    @model_validator(mode="after")
    def _custo_desconhecido_e_nulo(self):
        # Integração: desconhecido sai null, nunca 0.00 com bandeira ao lado —
        # tela que lê só o número não pode transformar pendência em custo zero.
        if not self.custo_conhecido:
            self.preco_custo = None
        return self


class PaginaEstoqueParado(Pagina[EstoqueParadoOut]):
    """A página e os totais de TODAS as peças paradas, não só das desta página."""

    dias: int
    pecas_total: int
    #: Só o custo conhecido; as peças sem custo vão contadas ao lado.
    valor_em_custo_total: Decimal
    valor_em_venda_total: Decimal
    pecas_sem_custo: int = 0
    tipo_custo: str = "ULTIMO_CUSTO"


class CurvaAbcOut(BaseModel):
    produto_id: int
    produto: str
    pecas: int
    #: Vendido no período (com o desconto da venda rateado) menos o devolvido no período.
    faturamento_liquido: Decimal
    #: Fatia deste produto no faturamento líquido do período.
    percentual: Decimal
    #: Soma das fatias até este produto, inclusive.
    percentual_acumulado: Decimal
    #: A: os que juntos fazem os primeiros 80% · B: até 95% · C: o resto.
    classe: str


class ValorEstoqueOut(BaseModel):
    """A loja inteira, agora — não a página de uma listagem."""

    pecas: int
    #: Quantas variantes (tamanho × cor) têm ao menos uma peça.
    variantes: int
    #: Só o custo conhecido (último custo); sem custo vai contado ao lado.
    valor_em_custo: Decimal
    valor_em_venda: Decimal
    pecas_sem_custo: int = 0
    tipo_custo: str = "ULTIMO_CUSTO"


# ------------------------------------------------------- descontos


class DescontoLinhaOut(BaseModel):
    venda_id: int
    vendida_em: datetime
    vendedora_id: int
    vendedora: str
    subtotal: Decimal
    desconto: Decimal
    desconto_percentual: Decimal
    total: Decimal
    motivo: str | None = None
    aprovado_por_id: int | None = None
    aprovado_por: str | None = None


class DescontoVendedoraOut(BaseModel):
    vendedora_id: int
    vendedora: str
    quantidade_vendas: int
    subtotal: Decimal
    desconto_total: Decimal


class PaginaDescontos(Pagina[DescontoLinhaOut]):
    """As linhas paginadas e o resumo por vendedora do período inteiro."""

    por_vendedora: list[DescontoVendedoraOut] = []
    desconto_total: Decimal = Decimal("0.00")
