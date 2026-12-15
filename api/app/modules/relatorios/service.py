"""Relatórios: leitura analítica sobre as tabelas de venda, estoque e despesa.

Como `caixa`, este módulo é a exceção documentada à regra de não olhar tabela alheia:
ele só lê, nunca escreve, e agregação em SQL é ordens de grandeza mais barata do que
carregar objetos para somar em Python.
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import case, exists, func, select, union
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Validacao
from app.core.datas import dia_da_loja
from app.core.pagination import Pagina, Paginacao
from app.modules.catalogo.models import Product, ProductVariant
from app.modules.despesas.models import Expense, ExpenseCategory
from app.modules.estoque.models import StockBalance, StockMovement, TipoMovimento
from app.modules.relatorios.cartao import agenda_de_recebiveis, taxas_do_periodo
from app.modules.relatorios.schemas import (
    DescontoLinhaOut,
    DescontoVendedoraOut,
    DespesaCategoriaOut,
    DiaVendaOut,
    EstoqueBaixoOut,
    MaisVendidoOut,
    PaginaDescontos,
    RecebivelOut,
    ResumoOut,
)
from app.modules.clientes.models import CustomerPayment, CustomerPaymentReversal
from app.modules.vendas.models import (
    FormaPagamento,
    Sale,
    SaleItem,
    SalePayment,
    SaleReturn,
    SaleReturnItem,
    StatusVenda,
)

ZERO = Decimal("0.00")
MAX_DIAS = 366


def _centavos(valor: Decimal) -> Decimal:
    return Decimal(valor or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class RelatorioService:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def validar_periodo(inicio: date, fim: date) -> None:
        if inicio > fim:
            raise Validacao("A data inicial é depois da final.")
        if (fim - inicio) > timedelta(days=MAX_DIAS):
            raise Validacao(
                f"O período não pode passar de {MAX_DIAS} dias.",
                {"dias_pedidos": (fim - inicio).days},
            )

    def _vendas_do_periodo(self, inicio: date, fim: date):
        """Só vendas concluídas: cancelada não fatura nem consome mercadoria."""
        return (
            dia_da_loja(Sale.sold_at).between(inicio, fim),
            Sale.status == StatusVenda.CONCLUIDA,
        )

    async def resumo(self, inicio: date, fim: date) -> ResumoOut:
        self.validar_periodo(inicio, fim)
        filtros = self._vendas_do_periodo(inicio, fim)

        # Faturamento sai do total da venda (já com desconto); o CMV, do custo
        # congelado CONHECIDO dos itens. Peça sem custo não entra como zero: a
        # receita dela sai da base do lucro e vira pendência nomeada.
        faturamento, qtd_vendas = (
            await self.session.execute(
                select(func.coalesce(func.sum(Sale.total), 0), func.count()).where(*filtros)
            )
        ).one()

        rateado = case(
            (
                Sale.subtotal > 0,
                SaleItem.unit_price * SaleItem.quantity * Sale.total / Sale.subtotal,
            ),
            else_=0,
        )
        cmv, qtd_pecas, vendido_sem_custo = (
            await self.session.execute(
                select(
                    func.coalesce(
                        func.sum(
                            case(
                                (SaleItem.custo_conhecido.is_(True),
                                 SaleItem.unit_cost * SaleItem.quantity),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(func.sum(SaleItem.quantity), 0),
                    func.coalesce(
                        func.sum(
                            case((SaleItem.custo_conhecido.is_(False), rateado), else_=0)
                        ),
                        0,
                    ),
                )
                .join(Sale, Sale.id == SaleItem.sale_id)
                .where(*filtros)
            )
        ).one()

        despesas = await self.session.scalar(
            select(func.coalesce(func.sum(Expense.amount), 0)).where(
                Expense.expense_date.between(inicio, fim), Expense.deleted_at.is_(None)
            )
        )
        canceladas = await self.session.scalar(
            select(func.count()).where(
                dia_da_loja(Sale.sold_at).between(inicio, fim),
                Sale.status == StatusVenda.CANCELADA,
            )
        )

        # Devoluções pelo dia em que ACONTECERAM (ADR-19), como sempre.
        devolvido, pecas_devolvidas, cmv_devolvido, devolvido_sem_custo = (
            await self.session.execute(
                select(
                    func.coalesce(func.sum(SaleReturnItem.refund_amount), 0),
                    func.coalesce(func.sum(SaleReturnItem.quantity), 0),
                    func.coalesce(
                        func.sum(
                            case(
                                (
                                    SaleReturnItem.restock.is_(True)
                                    & SaleItem.custo_conhecido.is_(True),
                                    SaleItem.unit_cost * SaleReturnItem.quantity,
                                ),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (SaleItem.custo_conhecido.is_(False),
                                 SaleReturnItem.refund_amount),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                )
                .join(SaleReturn, SaleReturn.id == SaleReturnItem.return_id)
                .join(SaleItem, SaleItem.id == SaleReturnItem.sale_item_id)
                .where(dia_da_loja(SaleReturn.returned_at).between(inicio, fim))
            )
        ).one()

        # Quantas vendas o período tocou sem custo conhecido (vendidas ou devolvidas).
        sem_custo_ids = union(
            select(SaleItem.sale_id)
            .join(Sale, Sale.id == SaleItem.sale_id)
            .where(*filtros, SaleItem.custo_conhecido.is_(False)),
            select(SaleReturn.sale_id)
            .join(SaleReturnItem, SaleReturnItem.return_id == SaleReturn.id)
            .join(SaleItem, SaleItem.id == SaleReturnItem.sale_item_id)
            .where(
                dia_da_loja(SaleReturn.returned_at).between(inicio, fim),
                SaleItem.custo_conhecido.is_(False),
            ),
        ).subquery()
        vendas_sem_custo = int(
            await self.session.scalar(select(func.count()).select_from(sem_custo_ids)) or 0
        )

        a_prazo = await self.session.scalar(
            select(func.coalesce(func.sum(SalePayment.amount), 0))
            .join(Sale, Sale.id == SalePayment.sale_id)
            .where(*filtros, SalePayment.method == FormaPagamento.FIADO)
        )
        # Recebimento é evento do dia; estorno também, no dia DELE.
        recebido = Decimal(
            await self.session.scalar(
                select(func.coalesce(func.sum(CustomerPayment.amount), 0)).where(
                    dia_da_loja(CustomerPayment.paid_at).between(inicio, fim)
                )
            )
            or 0
        ) - Decimal(
            await self.session.scalar(
                select(func.coalesce(func.sum(CustomerPayment.amount), 0))
                .join(
                    CustomerPaymentReversal,
                    CustomerPaymentReversal.payment_id == CustomerPayment.id,
                )
                .where(dia_da_loja(CustomerPaymentReversal.reversed_at).between(inicio, fim))
            )
            or 0
        )

        # Taxas conhecidas: vendas (líquidas de devolução) + recebimentos de fiado no
        # cartão, menos o estorno deles no período. Desconhecida vira pendência.
        taxa_recebimento = func.round(
            CustomerPayment.amount * CustomerPayment.taxa_percentual / 100, 2
        )
        cartao = CustomerPayment.method.in_((FormaPagamento.DEBITO, FormaPagamento.CREDITO))
        taxas_recebidas = Decimal(
            await self.session.scalar(
                select(func.coalesce(func.sum(taxa_recebimento), 0)).where(
                    dia_da_loja(CustomerPayment.paid_at).between(inicio, fim),
                    cartao,
                    CustomerPayment.taxa_conhecida.is_(True),
                )
            )
            or 0
        ) - Decimal(
            await self.session.scalar(
                select(func.coalesce(func.sum(taxa_recebimento), 0))
                .join(
                    CustomerPaymentReversal,
                    CustomerPaymentReversal.payment_id == CustomerPayment.id,
                )
                .where(
                    dia_da_loja(CustomerPaymentReversal.reversed_at).between(inicio, fim),
                    cartao,
                    CustomerPayment.taxa_conhecida.is_(True),
                )
            )
            or 0
        )
        taxas_cartao = _centavos(
            Decimal(await taxas_do_periodo(self.session, inicio, fim)) + taxas_recebidas
        )
        qtd_sem_taxa_venda, valor_sem_taxa_venda = (
            await self.session.execute(
                select(func.count(), func.coalesce(func.sum(SalePayment.amount), 0))
                .join(Sale, Sale.id == SalePayment.sale_id)
                .where(
                    *filtros,
                    SalePayment.method.in_((FormaPagamento.DEBITO, FormaPagamento.CREDITO)),
                    SalePayment.taxa_conhecida.is_(False),
                )
            )
        ).one()
        estornado = exists().where(
            CustomerPaymentReversal.payment_id == CustomerPayment.id
        )
        qtd_sem_taxa_fiado, valor_sem_taxa_fiado = (
            await self.session.execute(
                select(func.count(), func.coalesce(func.sum(CustomerPayment.amount), 0)).where(
                    dia_da_loja(CustomerPayment.paid_at).between(inicio, fim),
                    cartao,
                    CustomerPayment.taxa_conhecida.is_(False),
                    ~estornado,
                )
            )
        ).one()

        # Comissão: a mesma conta da folha (ADR-37), arredondada uma vez por pessoa.
        base_comissao: dict[int, Decimal] = {}
        for vendedor_id, soma in (
            await self.session.execute(
                select(Sale.seller_id, func.sum(Sale.total * Sale.comissao_percentual))
                .where(*filtros)
                .group_by(Sale.seller_id)
            )
        ).all():
            base_comissao[vendedor_id] = Decimal(soma or 0)
        for vendedor_id, soma in (
            await self.session.execute(
                select(
                    Sale.seller_id,
                    func.sum(SaleReturnItem.refund_amount * Sale.comissao_percentual),
                )
                .select_from(SaleReturnItem)
                .join(SaleReturn, SaleReturn.id == SaleReturnItem.return_id)
                .join(Sale, Sale.id == SaleReturnItem.sale_id)
                .where(dia_da_loja(SaleReturn.returned_at).between(inicio, fim))
                .group_by(Sale.seller_id)
            )
        ).all():
            base_comissao[vendedor_id] = base_comissao.get(vendedor_id, ZERO) - Decimal(soma or 0)
        comissoes = sum(
            (
                (base / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                for base in base_comissao.values()
            ),
            ZERO,
        )

        # Perdas conhecidas: ajuste/inventário para MENOS, ao último custo da peça.
        # Peça devolvida com defeito já ficou no CMV; contar aqui de novo dobraria.
        perdas, pecas_perdidas_sem_custo = (
            await self.session.execute(
                select(
                    func.coalesce(
                        func.sum(
                            case(
                                (ProductVariant.custo_conhecido.is_(True),
                                 -StockMovement.quantity * ProductVariant.cost_price),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                    func.coalesce(
                        func.sum(
                            case(
                                (ProductVariant.custo_conhecido.is_(False),
                                 -StockMovement.quantity),
                                else_=0,
                            )
                        ),
                        0,
                    ),
                )
                .join(ProductVariant, ProductVariant.id == StockMovement.variant_id)
                .where(
                    dia_da_loja(StockMovement.created_at).between(inicio, fim),
                    StockMovement.movement_type.in_(
                        (TipoMovimento.AJUSTE, TipoMovimento.INVENTARIO)
                    ),
                    StockMovement.quantity < 0,
                )
            )
        ).one()

        faturamento = _centavos(faturamento)
        devolvido = _centavos(devolvido)
        cmv = _centavos(cmv)
        cmv_devolvido = _centavos(cmv_devolvido)
        despesas = _centavos(despesas)
        perdas = _centavos(perdas)
        faturamento_liquido = faturamento - devolvido
        valor_sem_custo = _centavos(
            Decimal(vendido_sem_custo or 0) - Decimal(devolvido_sem_custo or 0)
        )
        receita_conhecida = faturamento_liquido - valor_sem_custo
        lucro_bruto = receita_conhecida - (cmv - cmv_devolvido)
        margem = (
            (lucro_bruto / receita_conhecida * 100).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if receita_conhecida > 0
            else None
        )
        ticket = _centavos(faturamento / qtd_vendas) if qtd_vendas else ZERO
        pagamentos_sem_taxa = int(qtd_sem_taxa_venda or 0) + int(qtd_sem_taxa_fiado or 0)
        nao_incluido = ["imposto"]
        if vendas_sem_custo:
            nao_incluido.append("custo das peças sem custo conhecido")
        if pagamentos_sem_taxa:
            nao_incluido.append("taxa dos pagamentos no cartão sem taxa cadastrada")
        if int(pecas_perdidas_sem_custo or 0):
            nao_incluido.append("perdas de estoque de peças sem custo conhecido")

        return ResumoOut(
            inicio=inicio,
            fim=fim,
            faturamento=faturamento,
            devolucoes=devolvido,
            faturamento_liquido=faturamento_liquido,
            custo_mercadoria_vendida=cmv,
            cmv_devolvido=cmv_devolvido,
            pecas_devolvidas=int(pecas_devolvidas),
            vendas_a_prazo=_centavos(a_prazo),
            recebimentos_de_fiado=_centavos(recebido),
            lucro_bruto=lucro_bruto,
            despesas=despesas,
            taxas_cartao=taxas_cartao,
            comissoes=comissoes,
            perdas_estoque=perdas,
            resultado=lucro_bruto - despesas - taxas_cartao - comissoes - perdas,
            margem_bruta_pct=margem,
            vendas_sem_custo=vendas_sem_custo,
            valor_sem_custo=valor_sem_custo,
            pagamentos_sem_taxa=pagamentos_sem_taxa,
            valor_sem_taxa=_centavos(
                Decimal(valor_sem_taxa_venda or 0) + Decimal(valor_sem_taxa_fiado or 0)
            ),
            resultado_completo=(
                not vendas_sem_custo
                and not pagamentos_sem_taxa
                and not int(pecas_perdidas_sem_custo or 0)
            ),
            nao_incluido=nao_incluido,
            quantidade_vendas=int(qtd_vendas),
            quantidade_pecas=int(qtd_pecas),
            ticket_medio=ticket,
            vendas_canceladas=int(canceladas or 0),
        )

    async def vendas_por_dia(self, inicio: date, fim: date) -> list[DiaVendaOut]:
        """Série diária sem buracos e LÍQUIDA: a devolução sai do dia em que
        aconteceu (ADR-19), em dinheiro e em peças. Dia só de devolução fica
        negativo — é o que aconteceu, e esconder isso era o gráfico mentindo."""
        self.validar_periodo(inicio, fim)
        filtros = self._vendas_do_periodo(inicio, fim)
        dia = dia_da_loja(Sale.sold_at).label("dia")

        linhas = (
            await self.session.execute(
                select(dia, func.sum(Sale.total), func.count()).where(*filtros).group_by(dia)
            )
        ).all()
        totais = {data: (Decimal(faturado or 0), qtd) for data, faturado, qtd in linhas}
        pecas = dict(
            (
                await self.session.execute(
                    select(dia, func.sum(SaleItem.quantity))
                    .join(Sale, Sale.id == SaleItem.sale_id)
                    .where(*filtros)
                    .group_by(dia)
                )
            ).all()
        )
        dia_devolucao = dia_da_loja(SaleReturn.returned_at).label("dia")
        devolvidos = {
            data: (Decimal(valor or 0), int(qtd or 0))
            for data, valor, qtd in (
                await self.session.execute(
                    select(
                        dia_devolucao,
                        func.sum(SaleReturnItem.refund_amount),
                        func.sum(SaleReturnItem.quantity),
                    )
                    .join(SaleReturn, SaleReturn.id == SaleReturnItem.return_id)
                    .where(dia_da_loja(SaleReturn.returned_at).between(inicio, fim))
                    .group_by(dia_devolucao)
                )
            ).all()
        }

        serie: list[DiaVendaOut] = []
        atual = inicio
        while atual <= fim:
            faturamento, quantidade = totais.get(atual, (ZERO, 0))
            devolvido, pecas_devolvidas = devolvidos.get(atual, (ZERO, 0))
            serie.append(
                DiaVendaOut(
                    data=atual,
                    faturamento=_centavos(faturamento - devolvido),
                    quantidade_vendas=int(quantidade),
                    quantidade_pecas=int(pecas.get(atual, 0)) - pecas_devolvidas,
                )
            )
            atual += timedelta(days=1)
        return serie

    async def mais_vendidos(self, inicio: date, fim: date, limite: int) -> list[MaisVendidoOut]:
        """Ranking LÍQUIDO do período: vendido menos devolvido, desconto rateado.

        Antes era o bruto do item: a peça que mais voltava liderava o ranking e o
        desconto não existia. Sem custo conhecido, o lucro é `null` — nunca a
        receita inteira. Peça que zerou ou ficou negativa no período sai do ranking.
        """
        self.validar_periodo(inicio, fim)
        filtros = self._vendas_do_periodo(inicio, fim)

        def rateado(quantidade):
            return case(
                (
                    Sale.subtotal > 0,
                    SaleItem.unit_price * quantidade * Sale.total / Sale.subtotal,
                ),
                else_=0,
            )

        por_peca: dict[int, dict] = {}

        def linha(variante_id: int) -> dict:
            return por_peca.setdefault(
                variante_id,
                {"qtd": 0, "valor": Decimal(0), "custo": Decimal(0), "conhecido": True},
            )

        for variante_id, qtd, valor, custo, sem_custo in (
            await self.session.execute(
                select(
                    SaleItem.variant_id,
                    func.sum(SaleItem.quantity),
                    func.sum(rateado(SaleItem.quantity)),
                    func.sum(
                        case(
                            (SaleItem.custo_conhecido.is_(True),
                             SaleItem.unit_cost * SaleItem.quantity),
                            else_=0,
                        )
                    ),
                    func.sum(case((SaleItem.custo_conhecido.is_(False), 1), else_=0)),
                )
                .join(Sale, Sale.id == SaleItem.sale_id)
                .where(*filtros)
                .group_by(SaleItem.variant_id)
            )
        ).all():
            d = linha(variante_id)
            d["qtd"] += int(qtd or 0)
            d["valor"] += Decimal(valor or 0)
            d["custo"] += Decimal(custo or 0)
            d["conhecido"] = d["conhecido"] and not int(sem_custo or 0)

        for variante_id, qtd, valor, custo, sem_custo in (
            await self.session.execute(
                select(
                    SaleReturnItem.variant_id,
                    func.sum(SaleReturnItem.quantity),
                    func.sum(SaleReturnItem.refund_amount),
                    func.sum(
                        case(
                            (
                                SaleReturnItem.restock.is_(True)
                                & SaleItem.custo_conhecido.is_(True),
                                SaleItem.unit_cost * SaleReturnItem.quantity,
                            ),
                            else_=0,
                        )
                    ),
                    func.sum(case((SaleItem.custo_conhecido.is_(False), 1), else_=0)),
                )
                .join(SaleReturn, SaleReturn.id == SaleReturnItem.return_id)
                .join(SaleItem, SaleItem.id == SaleReturnItem.sale_item_id)
                .where(dia_da_loja(SaleReturn.returned_at).between(inicio, fim))
                .group_by(SaleReturnItem.variant_id)
            )
        ).all():
            d = linha(variante_id)
            d["qtd"] -= int(qtd or 0)
            d["valor"] -= Decimal(valor or 0)
            d["custo"] -= Decimal(custo or 0)
            d["conhecido"] = d["conhecido"] and not int(sem_custo or 0)

        ranking = sorted(
            ((vid, d) for vid, d in por_peca.items() if d["qtd"] > 0),
            key=lambda par: (-par[1]["qtd"], par[0]),
        )[:limite]
        if not ranking:
            return []
        pecas = {
            v.id: (v, produto)
            for v, produto in (
                await self.session.execute(
                    select(ProductVariant, Product)
                    .join(Product, Product.id == ProductVariant.product_id)
                    .where(ProductVariant.id.in_([vid for vid, _ in ranking]))
                )
            ).all()
        }
        return [
            MaisVendidoOut(
                variante_id=vid,
                produto=pecas[vid][1].name,
                tamanho=pecas[vid][0].size,
                cor=pecas[vid][0].color,
                codigo_barras=pecas[vid][0].barcode,
                quantidade=d["qtd"],
                faturamento=_centavos(d["valor"]),
                lucro_bruto=_centavos(d["valor"] - d["custo"]) if d["conhecido"] else None,
                custo_conhecido=d["conhecido"],
            )
            for vid, d in ranking
            if vid in pecas
        ]

    async def despesas_por_categoria(
        self, inicio: date, fim: date
    ) -> list[DespesaCategoriaOut]:
        self.validar_periodo(inicio, fim)
        linhas = (
            await self.session.execute(
                select(
                    ExpenseCategory.id,
                    ExpenseCategory.name,
                    func.sum(Expense.amount),
                    func.count(),
                )
                .join(Expense, Expense.category_id == ExpenseCategory.id)
                .where(
                    Expense.expense_date.between(inicio, fim), Expense.deleted_at.is_(None)
                )
                .group_by(ExpenseCategory.id, ExpenseCategory.name)
                .order_by(func.sum(Expense.amount).desc())
            )
        ).all()
        total_geral = sum((Decimal(linha[2]) for linha in linhas), ZERO)
        return [
            DespesaCategoriaOut(
                categoria_id=categoria_id,
                categoria=nome,
                total=_centavos(total),
                percentual=(
                    (Decimal(total) / total_geral * 100).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    if total_geral > 0
                    else ZERO
                ),
                quantidade=int(quantidade),
            )
            for categoria_id, nome, total, quantidade in linhas
        ]

    async def estoque_baixo(self, p: Paginacao) -> Pagina[EstoqueBaixoOut]:
        """Fotografia do agora: peças no mínimo ou abaixo. Não tem período por natureza.

        Paginada como toda listagem: numa loja com milhares de peças esgotadas (mínimo 0 e
        saldo 0 entram) eram 7 mil linhas e 1,5 MB a cada venda, só para a aba Financeiro
        mostrar "N peças no mínimo". O total sai contado pelo banco; quem só quer o número
        pede `size=1` e lê `total`.
        """
        saldo = func.coalesce(StockBalance.quantity, 0)
        filtros = (
            ProductVariant.deleted_at.is_(None),
            Product.deleted_at.is_(None),
            saldo <= ProductVariant.min_stock,
        )
        total = await self.session.scalar(
            select(func.count())
            .select_from(ProductVariant)
            .join(Product, Product.id == ProductVariant.product_id)
            .outerjoin(StockBalance, StockBalance.variant_id == ProductVariant.id)
            .where(*filtros)
        )
        linhas = (
            await self.session.execute(
                select(
                    ProductVariant.id,
                    Product.name,
                    ProductVariant.size,
                    ProductVariant.color,
                    ProductVariant.barcode,
                    saldo,
                    ProductVariant.min_stock,
                    ProductVariant.cost_price,
                    ProductVariant.custo_conhecido,
                )
                .join(Product, Product.id == ProductVariant.product_id)
                .outerjoin(StockBalance, StockBalance.variant_id == ProductVariant.id)
                .where(*filtros)
                # Mais urgente primeiro: quem tem mínimo definido e está mais abaixo dele.
                # O id desempata — sem ele, duas peças empatadas podiam trocar de lugar
                # entre uma página e outra, e uma aparecia duas vezes enquanto a outra sumia.
                .order_by(
                    case((ProductVariant.min_stock == 0, 1), else_=0),
                    saldo - ProductVariant.min_stock,
                    Product.name,
                    ProductVariant.id,
                )
                .offset(p.offset)
                .limit(p.limit)
            )
        ).all()
        itens = [
            EstoqueBaixoOut(
                variante_id=variante_id,
                produto=produto,
                tamanho=tamanho,
                cor=cor,
                codigo_barras=codigo,
                saldo=int(quantidade),
                estoque_minimo=int(minimo),
                faltam=max(int(minimo) - int(quantidade), 0),
                preco_custo=custo,
                custo_conhecido=bool(conhecido),
            )
            for (
                variante_id, produto, tamanho, cor, codigo, quantidade,
                minimo, custo, conhecido,
            ) in linhas
        ]
        return Pagina.montar(itens, int(total or 0), p)

    async def recebiveis(self, inicio: date, fim: date, p: Paginacao) -> Pagina[RecebivelOut]:
        """Agenda do cartão: quanto cai na conta em cada dia do período (ADR-35)."""
        self.validar_periodo(inicio, fim)
        dias, total = await agenda_de_recebiveis(self.session, inicio, fim, p)
        itens = [
            RecebivelOut(
                data=dia,
                bruto=_centavos(bruto),
                taxa=_centavos(taxa),
                liquido=(
                    None if _centavos(sem_taxa) != ZERO
                    else _centavos(bruto) - _centavos(taxa)
                ),
                valor_sem_taxa=_centavos(sem_taxa),
            )
            for dia, bruto, taxa, sem_taxa in dias
        ]
        return Pagina.montar(itens, total, p)

    async def descontos(
        self, inicio: date, fim: date, p: Paginacao, vendedora_id: int | None = None
    ) -> PaginaDescontos:
        """Todo desconto do período: venda, percentual, valor, motivo e aprovador,
        com o resumo por vendedora do período inteiro (não da página). Só venda de
        pé — cancelada não deu desconto a ninguém."""
        from sqlalchemy.orm import aliased

        from app.modules.usuarios.models import User
        from app.modules.vendas.aprovacao import percentual_do_desconto

        self.validar_periodo(inicio, fim)
        filtros = (*self._vendas_do_periodo(inicio, fim), Sale.discount > 0)
        if vendedora_id is not None:
            filtros = (*filtros, Sale.seller_id == vendedora_id)
        total = await self.session.scalar(select(func.count()).where(*filtros))
        aprovador = aliased(User)
        linhas = (
            await self.session.execute(
                select(Sale, User.name, aprovador.name)
                .join(User, User.id == Sale.seller_id)
                .outerjoin(aprovador, aprovador.id == Sale.aprovado_por_id)
                .where(*filtros)
                .order_by(Sale.sold_at.desc(), Sale.id.desc())
                .offset(p.offset)
                .limit(p.limit)
            )
        ).all()
        por_vendedora = (
            await self.session.execute(
                select(
                    Sale.seller_id,
                    User.name,
                    func.count(),
                    func.sum(Sale.subtotal),
                    func.sum(Sale.discount),
                )
                .join(User, User.id == Sale.seller_id)
                .where(*filtros)
                .group_by(Sale.seller_id, User.name)
                .order_by(func.sum(Sale.discount).desc(), Sale.seller_id)
            )
        ).all()
        resumo = [
            DescontoVendedoraOut(
                vendedora_id=vid,
                vendedora=nome,
                quantidade_vendas=int(qtd or 0),
                subtotal=_centavos(subtotal),
                desconto_total=_centavos(desconto),
            )
            for vid, nome, qtd, subtotal, desconto in por_vendedora
        ]
        return PaginaDescontos(
            items=[
                DescontoLinhaOut(
                    venda_id=venda.id,
                    vendida_em=venda.sold_at,
                    vendedora_id=venda.seller_id,
                    vendedora=nome,
                    subtotal=venda.subtotal,
                    desconto=venda.discount,
                    desconto_percentual=percentual_do_desconto(venda.discount, venda.subtotal),
                    total=venda.total,
                    motivo=venda.motivo_desconto,
                    aprovado_por_id=venda.aprovado_por_id,
                    aprovado_por=nome_aprovador,
                )
                for venda, nome, nome_aprovador in linhas
            ],
            total=int(total or 0),
            page=p.page,
            size=p.size,
            por_vendedora=resumo,
            desconto_total=sum((r.desconto_total for r in resumo), ZERO),
        )
