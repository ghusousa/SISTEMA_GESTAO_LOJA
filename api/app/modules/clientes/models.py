"""Clientes e crediário — o "fiado" da caderneta, dentro do sistema.

Existe por um motivo só: numa loja de bairro parte da venda sai sem dinheiro na hora. Isso
já acontecia; o que não existia era o registro. Caderneta perdida é venda perdida, e
ninguém cobra o que não sabe que tem a receber.

**Fiado não é dinheiro do dia.** A venda é faturamento hoje (competência), mas a gaveta não
recebeu nada — quem confunde as duas coisas fecha o caixa com falta todo dia em que vender
fiado. Ver `FORMAS_DE_GAVETA` em `vendas/models.py`.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import settings
from app.core.db import Base, TimestampMixin
from app.modules.vendas.models import _GAVETA


class Customer(Base, TimestampMixin):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint("credit_limit IS NULL OR credit_limit >= 0", name="credit_limit"),
        # UNIQUE parcial na convenção do projeto: dois cadastros do mesmo CPF viram duas
        # dívidas da mesma pessoa, e nenhuma das duas fecha com o que ela deve.
        Index(
            "uq_customers_document_active",
            "document",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND document IS NOT NULL"),
        ),
        Index(
            "uq_customers_phone_active",
            "phone",
            unique=True,
            postgresql_where=text("deleted_at IS NULL AND phone IS NOT NULL"),
        ),
        Index("ix_customers_name", "name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    #: Guardado só com dígitos, para "(11) 99999-8888" e "11999998888" serem a mesma pessoa.
    phone: Mapped[str | None] = mapped_column(String(20))
    document: Mapped[str | None] = mapped_column(String(20))
    #: Combinado com a cliente. **Avisa, não bloqueia** (ADR-20): a dona conhece a freguesa
    #: melhor que o sistema, e uma trava aqui só ensina a vender por fora do sistema — e aí
    #: a dívida some da conta de verdade.
    credit_limit: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    note: Mapped[str | None] = mapped_column(Text)
    #: Para o "feliz aniversário" e a lista de aniversariantes do mês (ADR-36). Opcional:
    #: ninguém é obrigado a dizer, e a venda não espera por isso.
    nascimento: Mapped[date | None] = mapped_column(Date)
    #: "Veste M, gosta de linho, não usa amarelo." Curto de propósito: é o recado que a
    #: vendedora lê com a cliente na frente, não um prontuário.
    preferencias: Mapped[str | None] = mapped_column(String(200))
    #: Chave do cadastro feito no BALCÃO (`POST /clientes/balcao`). A rede caiu depois de
    #: gravar e a vendedora tocou de novo: sem a chave, a mesma cliente nascia duas vezes e
    #: o histórico dela ficava partido ao meio. Nulo no cadastro do crediário.
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), unique=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CustomerPayment(Base):
    """A cliente veio pagar o que devia. ISTO é dinheiro na gaveta, no dia em que acontece."""

    __tablename__ = "customer_payments"
    __table_args__ = (
        CheckConstraint(f"method IN ('{_GAVETA}')", name="method"),
        CheckConstraint("amount > 0", name="amount"),
        CheckConstraint(
            "parcelas >= 1 AND (parcelas = 1 OR method = 'CREDITO')", name="parcelas"
        ),
        CheckConstraint(
            "taxa_percentual >= 0 AND taxa_percentual < 100"
            " AND (taxa_percentual = 0 OR method IN ('DEBITO','CREDITO'))",
            name="taxa_percentual",
        ),
        # Receber no meio da rua, com o sinal caindo, é justamente onde o retry duplica —
        # e aqui duplicar significa perdoar uma dívida que ninguém pagou.
        UniqueConstraint("client_uuid", name="client_uuid"),
        Index("ix_customer_payments_customer_id", "customer_id"),
        Index("ix_customer_payments_paid_at", "paid_at"),
        # O caixa do dia e o resumo somam os recebimentos POR DIA da loja
        # (`dia_da_loja(paid_at)`, app/core/datas.py). Índice sobre a mesma expressão, como
        # `ix_sales_business_date`: sem ele, achar os de hoje lia todos os já recebidos.
        Index(
            "ix_customer_payments_business_date",
            text(f"((paid_at AT TIME ZONE '{settings.timezone_loja}')::date)"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customers.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    client_uuid: Mapped[uuid.UUID] = mapped_column(
        PgUUID(as_uuid=True), nullable=False
    )
    note: Mapped[str | None] = mapped_column(Text)
    #: Recebimento no cartão também paga maquininha. A taxa é fotografada como na
    #: venda; sem contrato na tabela, `taxa_conhecida=False` (pendência), nunca 0%
    #: fingido. Fora do cartão, zero de verdade e conhecida.
    parcelas: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=1, server_default=text("1")
    )
    bandeira: Mapped[str | None] = mapped_column(String(20))
    taxa_percentual: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, default=Decimal("0.00"), server_default=text("0")
    )
    taxa_conhecida: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    prazo_dias: Mapped[int | None] = mapped_column(SmallInteger)


class CustomerPaymentReversal(Base):
    """Estorno de um recebimento de fiado: lançamento novo, nunca borracha.

    Recebeu R$ 100 da cliente errada? Apagar o recebimento reescreveria o caixa do
    dia em que ele entrou e sumiria com o rastro. Aqui o estorno é evento do dia em
    que acontece, com motivo, autor e vínculo ao lançamento original; o saldo da
    cliente volta a dever porque a conta subtrai os estornos, e o UNIQUE no
    recebimento impede estornar o mesmo dinheiro duas vezes.
    """

    __tablename__ = "customer_payment_reversals"
    __table_args__ = (
        UniqueConstraint("payment_id", name="payment_id"),
        UniqueConstraint("client_uuid", name="client_uuid"),
        # O resumo soma os estornos pelo dia da loja, como os recebimentos.
        Index(
            "ix_customer_payment_reversals_business_date",
            text(f"((reversed_at AT TIME ZONE '{settings.timezone_loja}')::date)"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(
        ForeignKey("customer_payments.id", ondelete="RESTRICT"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    reversed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    #: Idempotência do toque duplo, como no recebimento. Nula para app velho — aí o
    #: UNIQUE do recebimento ainda barra o segundo estorno (409 nomeado).
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True))
