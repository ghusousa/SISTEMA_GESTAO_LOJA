"""controle completo: turno de caixa, fila fiscal, idempotencia e auditoria

- `cash_shifts`/`cash_shift_movements`: abertura com fundo, sangria e suprimento.
  Dia antigo sem turno continua sem turno (SEM_ABERTURA), sem fundo inventado.
- `cash_closing_revisions`: refechar preserva o que foi contado antes.
- `fiscal_fila`: trabalho/pendencia fiscal persistente, com erro original.
- `client_uuid` opcional e unico em ajuste, despesa, categorias e produto;
  `expenses.paid_in_cash` NULL = nao informado (nunca zero/falso inventado).
- Estorno auditavel de entrada e `audit_log.alteracoes` (lista branca no codigo).

Revision ID: aa141202
Revises: aa141201
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "aa141202"
down_revision: str | None = "aa141201"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TIPOS_ANTES = (
    "'ENTRADA','AJUSTE','INVENTARIO','VENDA','ESTORNO','DEVOLUCAO',"
    "'CONDICIONAL_SAIDA','CONDICIONAL_RETORNO'"
)
_TIPOS_DEPOIS = _TIPOS_ANTES + ",'ESTORNO_ENTRADA','ESTORNO_DEVOLUCAO'"

_CHAVES = [
    ("stock_movements", "client_uuid"),
    ("expenses", "client_uuid"),
    ("expense_categories", "client_uuid"),
    ("categories", "client_uuid"),
    ("products", "client_uuid"),
    ("stock_entries", "reversal_client_uuid"),
    ("customer_payments", "reversal_client_uuid"),
    ("sale_returns", "reversal_client_uuid"),
]

#: Estorno auditavel: original fica, com quem desfez, quando e por que.
_ESTORNOS = ("stock_entries", "customer_payments", "sale_returns")


def upgrade() -> None:
    for tabela, coluna in _CHAVES:
        op.add_column(tabela, sa.Column(coluna, sa.UUID(), nullable=True))
        op.create_unique_constraint(
            op.f(f"uq_{tabela}_{coluna}"), tabela, [coluna]
        )
    op.add_column("expenses", sa.Column("paid_in_cash", sa.Boolean(), nullable=True))
    for tabela in _ESTORNOS:
        op.add_column(
            tabela, sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True)
        )
        op.add_column(tabela, sa.Column("reversed_by_id", sa.Integer(), nullable=True))
        op.add_column(tabela, sa.Column("reversal_reason", sa.Text(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{tabela}_reversed_by_id_users"),
            tabela, "users", ["reversed_by_id"], ["id"], ondelete="RESTRICT",
        )
    op.add_column(
        "vouchers", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.drop_constraint("movement_type", "stock_movements", type_="check")
    op.create_check_constraint(
        "movement_type", "stock_movements", f"movement_type IN ({_TIPOS_DEPOIS})"
    )
    op.add_column("audit_log", sa.Column("alteracoes", postgresql.JSONB(), nullable=True))

    op.create_table(
        "cash_shifts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("opened_by_id", sa.Integer(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("opening_float", sa.Numeric(14, 2), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("client_uuid", sa.UUID(), nullable=True),
        sa.CheckConstraint("status IN ('ABERTO','FECHADO')",
                           name=op.f("ck_cash_shifts_status")),
        sa.CheckConstraint("opening_float >= 0", name=op.f("ck_cash_shifts_opening_float")),
        sa.ForeignKeyConstraint(["opened_by_id"], ["users.id"], ondelete="RESTRICT",
                                name=op.f("fk_cash_shifts_opened_by_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cash_shifts")),
        sa.UniqueConstraint("client_uuid", name=op.f("uq_cash_shifts_client_uuid")),
    )
    op.create_index("uq_cash_shifts_um_aberto", "cash_shifts", ["status"], unique=True,
                    postgresql_where=sa.text("status = 'ABERTO'"))
    op.create_index("ix_cash_shifts_business_date", "cash_shifts", ["business_date"])

    op.create_table(
        "cash_shift_movements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("shift_id", sa.Integer(), nullable=False),
        sa.Column("movement_type", sa.String(12), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("client_uuid", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("movement_type IN ('SANGRIA','SUPRIMENTO')",
                           name=op.f("ck_cash_shift_movements_movement_type")),
        sa.CheckConstraint("amount > 0", name=op.f("ck_cash_shift_movements_amount")),
        sa.ForeignKeyConstraint(["shift_id"], ["cash_shifts.id"], ondelete="RESTRICT",
                                name=op.f("fk_cash_shift_movements_shift_id_cash_shifts")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT",
                                name=op.f("fk_cash_shift_movements_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cash_shift_movements")),
        sa.UniqueConstraint("client_uuid",
                            name=op.f("uq_cash_shift_movements_client_uuid")),
    )
    op.create_index("ix_cash_shift_movements_shift_id", "cash_shift_movements", ["shift_id"])

    op.create_table(
        "cash_closing_revisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("closing_id", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("total_expected", sa.Numeric(14, 2), nullable=False),
        sa.Column("total_counted", sa.Numeric(14, 2), nullable=False),
        sa.Column("lines", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["closing_id"], ["cash_closings.id"], ondelete="RESTRICT",
            name=op.f("fk_cash_closing_revisions_closing_id_cash_closings")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT",
                                name=op.f("fk_cash_closing_revisions_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cash_closing_revisions")),
        sa.UniqueConstraint("closing_id", "revision",
                            name="closing_id_revision"),
    )
    op.create_index("ix_cash_closing_revisions_closing_id",
                    "cash_closing_revisions", ["closing_id"])

    op.create_table(
        "fiscal_fila",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.String(12), nullable=False),
        sa.Column("estado", sa.String(12), nullable=False),
        sa.Column("tentativas", sa.Integer(), nullable=False),
        sa.Column("erro_original", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True),
                  server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "tipo IN ('EMISSAO','DEVOLUCAO','CANCELAMENTO')",
            name=op.f("ck_fiscal_fila_tipo")),
        sa.CheckConstraint(
            "estado IN ('PENDENTE','CONCLUIDA','REJEITADA','PENDENCIA','ERRO')",
            name=op.f("ck_fiscal_fila_estado")),
        sa.CheckConstraint("tentativas >= 0", name=op.f("ck_fiscal_fila_tentativas")),
        sa.ForeignKeyConstraint(["sale_id"], ["sales.id"], ondelete="RESTRICT",
                                name=op.f("fk_fiscal_fila_sale_id_sales")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fiscal_fila")),
        sa.UniqueConstraint("sale_id", "tipo", name="sale_id_tipo"),
    )
    op.create_index("ix_fiscal_fila_estado", "fiscal_fila", ["estado"])


def downgrade() -> None:
    usados = op.get_bind().execute(
        sa.text(
            "SELECT (SELECT count(*) FROM stock_movements WHERE movement_type IN "
            "('ESTORNO_ENTRADA','ESTORNO_DEVOLUCAO')) "
            "+ (SELECT count(*) FROM customer_payments WHERE reversed_at IS NOT NULL) "
            "+ (SELECT count(*) FROM sale_returns WHERE reversed_at IS NOT NULL)"
        )
    ).scalar_one()
    if usados:
        raise RuntimeError(
            f"A loja ja tem {usados} estorno(s) registrados, e historico de estorno nao "
            "se apaga. Restaure o backup anterior em vez de fazer downgrade."
        )
    op.drop_table("fiscal_fila")
    op.drop_table("cash_closing_revisions")
    op.drop_table("cash_shift_movements")
    op.drop_table("cash_shifts")
    op.drop_column("audit_log", "alteracoes")
    op.drop_constraint("movement_type", "stock_movements", type_="check")
    op.create_check_constraint(
        "movement_type", "stock_movements", f"movement_type IN ({_TIPOS_ANTES})"
    )
    op.drop_column("vouchers", "cancelled_at")
    for tabela in reversed(_ESTORNOS):
        op.drop_constraint(
            op.f(f"fk_{tabela}_reversed_by_id_users"), tabela, type_="foreignkey"
        )
        for coluna in ("reversal_reason", "reversed_by_id", "reversed_at"):
            op.drop_column(tabela, coluna)
    op.drop_column("expenses", "paid_in_cash")
    for tabela, coluna in reversed(_CHAVES):
        op.drop_constraint(op.f(f"uq_{tabela}_{coluna}"), tabela, type_="unique")
        op.drop_column(tabela, coluna)
