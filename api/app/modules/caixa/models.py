import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PgUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, TimestampMixin


class CashClosing(Base, TimestampMixin):
    """Conferência do dia: o que o sistema esperava por forma de pagamento x o que foi contado.

    É registro de conferência — não bloqueia vendas. Bloqueia só o cancelamento de venda do
    dia fechado, que reescreveria o que foi contado; a devolução entra no caixa de hoje
    (ADR-19). Refechar o mesmo dia atualiza o registro com um novo snapshot do esperado.
    """

    __tablename__ = "cash_closings"

    id: Mapped[int] = mapped_column(primary_key=True)
    closing_date: Mapped[date] = mapped_column(Date, nullable=False, unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    total_expected: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    total_counted: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    difference: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), Computed("total_counted - total_expected", persisted=True)
    )
    closed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    lines: Mapped[list["CashClosingLine"]] = relationship(
        back_populates="closing", lazy="selectin", cascade="all, delete-orphan"
    )


class CashClosingLine(Base):
    __tablename__ = "cash_closing_lines"
    __table_args__ = (
        CheckConstraint("method IN ('DINHEIRO','PIX','DEBITO','CREDITO')", name="method"),
        UniqueConstraint("closing_id", "method", name="closing_id_method"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    closing_id: Mapped[int] = mapped_column(
        ForeignKey("cash_closings.id", ondelete="CASCADE"), nullable=False
    )
    method: Mapped[str] = mapped_column(Text, nullable=False)
    expected_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    counted_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0)
    difference: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), Computed("counted_amount - expected_amount", persisted=True)
    )

    closing: Mapped[CashClosing] = relationship(back_populates="lines")


class CashShift(Base):
    """Um turno da gaveta: abertura com fundo, movimentos e fechamento.

    Loja antiga sem abertura continua fechando o dia: o estado sai nomeado
    (SEM_ABERTURA), nunca um fundo zero inventado como se tivesse sido contado.
    """

    __tablename__ = "cash_shifts"
    __table_args__ = (
        CheckConstraint("status IN ('ABERTO','FECHADO')", name="status"),
        CheckConstraint("opening_float >= 0", name="opening_float"),
        # Uma gaveta só: no máximo um turno aberto.
        Index(
            "uq_cash_shifts_um_aberto",
            "status",
            unique=True,
            postgresql_where=text("status = 'ABERTO'"),
        ),
        Index("ix_cash_shifts_business_date", "business_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    opened_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    opening_float: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ABERTO")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(Text)
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), unique=True)

    movements: Mapped[list["CashShiftMovement"]] = relationship(
        back_populates="shift", lazy="selectin", order_by="CashShiftMovement.id"
    )


class CashShiftMovement(Base):
    """Sangria (sai para o cofre/banco) ou suprimento (entra troco). Append-only."""

    __tablename__ = "cash_shift_movements"
    __table_args__ = (
        CheckConstraint("movement_type IN ('SANGRIA','SUPRIMENTO')", name="movement_type"),
        CheckConstraint("amount > 0", name="amount"),
        Index("ix_cash_shift_movements_shift_id", "shift_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    shift_id: Mapped[int] = mapped_column(
        ForeignKey("cash_shifts.id", ondelete="RESTRICT"), nullable=False
    )
    movement_type: Mapped[str] = mapped_column(String(12), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    client_uuid: Mapped[uuid.UUID | None] = mapped_column(PgUUID(as_uuid=True), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    shift: Mapped[CashShift] = relationship(back_populates="movements")


class CashClosingRevision(Base):
    """Cada fechamento/refechamento, congelado. Refechar nunca apaga o que foi contado."""

    __tablename__ = "cash_closing_revisions"
    __table_args__ = (
        UniqueConstraint("closing_id", "revision", name="closing_id_revision"),
        Index("ix_cash_closing_revisions_closing_id", "closing_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    closing_id: Mapped[int] = mapped_column(
        ForeignKey("cash_closings.id", ondelete="RESTRICT"), nullable=False
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    total_expected: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    total_counted: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    #: Linhas como estavam: [{forma, esperado, contado}] com dinheiro em texto.
    lines: Mapped[list] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
