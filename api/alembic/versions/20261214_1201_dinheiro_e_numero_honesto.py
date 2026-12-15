"""Dinheiro interno e numero honesto (auditoria de 14/12/2026, frente API-1)

- Tetos de desconto por cargo e validade do vale em `store_config` (padroes
  declarados 5/10/20 e 90 dias; dono sem teto operacional).
- Aprovacao gravada na venda (desconto e fiado), vencimento do fiado. Fiado antigo
  fica SEM vencimento: pendencia nomeada, nunca data inventada.
- Vale: codigo novo aleatorio (coluna maior), dono quando conhecido e `legado`.
  Todo vale existente e legado e continua valido, com as condicoes com que foi
  emitido (validade antiga nao muda). Tentativas de consulta em tabela propria.
- Custo/taxa desconhecidos como estado proprio. Custo ZERO existente vira
  desconhecido (era o zero de quem nao podia informar, indistinguivel de fato);
  cartao antigo com taxa zero idem, e recebimento de fiado antigo no cartao nunca
  teve taxa registrada. Zero confirmado daqui para frente e fato.
- Recebimento de fiado com taxa fotografada e estorno auditavel em tabela nova.
- Condicional congela preco da saida e % de quem abriu; a antiga fica nula (legado).

Revision ID: aa141201
Revises: b8c9daebfc08
Create Date: 2026-12-14 12:01:00.000000+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'aa141201'
down_revision: str | None = 'b8c9daebfc08'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ---------------------------------------------------------- configuracao
    for coluna, padrao in (
        ('desconto_teto_vendedora', '5'),
        ('desconto_teto_supervisora', '10'),
        ('desconto_teto_gerente', '20'),
    ):
        op.add_column(
            'store_config',
            sa.Column(coluna, sa.Numeric(5, 2), nullable=False, server_default=padrao),
        )
    op.add_column(
        'store_config',
        sa.Column('vale_validade_dias', sa.Integer(), nullable=False, server_default='90'),
    )
    op.create_check_constraint(
        op.f('ck_store_config_desconto_tetos'),
        'store_config',
        'desconto_teto_vendedora BETWEEN 0 AND 100'
        ' AND desconto_teto_supervisora BETWEEN 0 AND 100'
        ' AND desconto_teto_gerente BETWEEN 0 AND 100',
    )
    op.create_check_constraint(
        op.f('ck_store_config_vale_validade_dias'),
        'store_config',
        'vale_validade_dias BETWEEN 1 AND 3650',
    )

    # ----------------------------------------------------------------- venda
    op.add_column('sales', sa.Column('motivo_desconto', sa.Text(), nullable=True))
    op.add_column('sales', sa.Column('aprovado_por_id', sa.Integer(), nullable=True))
    op.add_column('sales', sa.Column('motivo_fiado', sa.Text(), nullable=True))
    op.add_column('sales', sa.Column('fiado_aprovado_por_id', sa.Integer(), nullable=True))
    op.add_column('sales', sa.Column('vencimento_fiado', sa.Date(), nullable=True))
    op.create_foreign_key(
        op.f('fk_sales_aprovado_por_id_users'), 'sales', 'users',
        ['aprovado_por_id'], ['id'], ondelete='RESTRICT',
    )
    op.create_foreign_key(
        op.f('fk_sales_fiado_aprovado_por_id_users'), 'sales', 'users',
        ['fiado_aprovado_por_id'], ['id'], ondelete='RESTRICT',
    )
    op.add_column(
        'sale_items',
        sa.Column('custo_conhecido', sa.Boolean(), nullable=False, server_default='true'),
    )
    op.execute("UPDATE sale_items SET custo_conhecido = false WHERE unit_cost = 0")
    # O CMV agora le custo_conhecido: sem ele no INCLUDE, a soma do mes sai do
    # Index Only Scan e volta a ler a tabela.
    op.drop_index('ix_sale_items_sale_id', table_name='sale_items')
    op.create_index('ix_sale_items_sale_id', 'sale_items', ['sale_id'],
                    postgresql_include=['variant_id', 'quantity', 'unit_price',
                                        'unit_cost', 'custo_conhecido'])
    op.add_column(
        'sale_payments',
        sa.Column('taxa_conhecida', sa.Boolean(), nullable=False, server_default='true'),
    )
    op.execute(
        "UPDATE sale_payments SET taxa_conhecida = false"
        " WHERE method IN ('DEBITO','CREDITO') AND taxa_percentual = 0"
    )
    op.add_column(
        'product_variants',
        sa.Column('custo_conhecido', sa.Boolean(), nullable=False, server_default='true'),
    )
    op.execute("UPDATE product_variants SET custo_conhecido = false WHERE cost_price = 0")

    # ------------------------------------------------------------------ vale
    op.alter_column(
        'vouchers', 'code', existing_type=sa.String(16), type_=sa.String(24),
        existing_nullable=False,
    )
    op.add_column('vouchers', sa.Column('customer_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f('fk_vouchers_customer_id_customers'), 'vouchers', 'customers',
        ['customer_id'], ['id'], ondelete='RESTRICT',
    )
    # Nasce `true` para tudo que ja existe ser legado; o padrao da coluna volta a
    # `false` em seguida, para vale novo esquecido nao nascer legado.
    op.add_column(
        'vouchers',
        sa.Column('legado', sa.Boolean(), nullable=False, server_default='true'),
    )
    op.alter_column('vouchers', 'legado', server_default='false')
    op.create_table(
        'voucher_lookup_attempts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('ip', sa.String(64), nullable=True),
        sa.Column('sucesso', sa.Boolean(), nullable=False),
        sa.Column(
            'created_at', sa.DateTime(timezone=True),
            server_default=sa.text('now()'), nullable=False,
        ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE',
                                name=op.f('fk_voucher_lookup_attempts_user_id_users')),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_voucher_lookup_attempts')),
    )
    op.create_index('ix_voucher_attempts_user_created', 'voucher_lookup_attempts',
                    ['user_id', 'created_at'])
    op.create_index('ix_voucher_attempts_ip_created', 'voucher_lookup_attempts',
                    ['ip', 'created_at'])

    # ---------------------------------------------------- recebimento e estorno
    op.add_column(
        'customer_payments',
        sa.Column('parcelas', sa.SmallInteger(), nullable=False, server_default='1'),
    )
    op.add_column('customer_payments', sa.Column('bandeira', sa.String(20), nullable=True))
    op.add_column(
        'customer_payments',
        sa.Column('taxa_percentual', sa.Numeric(5, 2), nullable=False, server_default='0'),
    )
    op.add_column(
        'customer_payments',
        sa.Column('taxa_conhecida', sa.Boolean(), nullable=False, server_default='true'),
    )
    op.add_column(
        'customer_payments', sa.Column('prazo_dias', sa.SmallInteger(), nullable=True)
    )
    op.execute(
        "UPDATE customer_payments SET taxa_conhecida = false"
        " WHERE method IN ('DEBITO','CREDITO')"
    )
    op.create_check_constraint(
        op.f('ck_customer_payments_parcelas'), 'customer_payments',
        "parcelas >= 1 AND (parcelas = 1 OR method = 'CREDITO')",
    )
    op.create_check_constraint(
        op.f('ck_customer_payments_taxa_percentual'), 'customer_payments',
        "taxa_percentual >= 0 AND taxa_percentual < 100"
        " AND (taxa_percentual = 0 OR method IN ('DEBITO','CREDITO'))",
    )
    op.create_table(
        'customer_payment_reversals',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('payment_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column(
            'reversed_at', sa.DateTime(timezone=True),
            server_default=sa.text('now()'), nullable=False,
        ),
        sa.Column('client_uuid', postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(
            ['payment_id'], ['customer_payments.id'], ondelete='RESTRICT',
            name=op.f('fk_customer_payment_reversals_payment_id_customer_payments'),
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], ondelete='RESTRICT',
            name=op.f('fk_customer_payment_reversals_user_id_users'),
        ),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_customer_payment_reversals')),
        sa.UniqueConstraint('payment_id', name=op.f('uq_customer_payment_reversals_payment_id')),
        sa.UniqueConstraint('client_uuid', name=op.f('uq_customer_payment_reversals_client_uuid')),
    )
    op.create_index(
        'ix_customer_payment_reversals_business_date', 'customer_payment_reversals',
        [sa.literal_column("((reversed_at AT TIME ZONE 'America/Sao_Paulo')::date)")],
    )

    # ------------------------------------------------------------ condicional
    op.add_column(
        'consignments', sa.Column('comissao_percentual', sa.Numeric(5, 2), nullable=True)
    )
    op.add_column(
        'consignment_items', sa.Column('unit_price', sa.Numeric(14, 2), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('consignment_items', 'unit_price')
    op.drop_column('consignments', 'comissao_percentual')
    op.drop_index('ix_customer_payment_reversals_business_date',
                  table_name='customer_payment_reversals')
    op.drop_table('customer_payment_reversals')
    op.drop_constraint(op.f('ck_customer_payments_taxa_percentual'), 'customer_payments',
                       type_='check')
    op.drop_constraint(op.f('ck_customer_payments_parcelas'), 'customer_payments', type_='check')
    for coluna in ('prazo_dias', 'taxa_conhecida', 'taxa_percentual', 'bandeira', 'parcelas'):
        op.drop_column('customer_payments', coluna)
    op.drop_index('ix_voucher_attempts_ip_created', table_name='voucher_lookup_attempts')
    op.drop_index('ix_voucher_attempts_user_created', table_name='voucher_lookup_attempts')
    op.drop_table('voucher_lookup_attempts')
    op.drop_column('vouchers', 'legado')
    op.drop_constraint(op.f('fk_vouchers_customer_id_customers'), 'vouchers', type_='foreignkey')
    op.drop_column('vouchers', 'customer_id')
    # Codigo novo tem 19 caracteres: encolher a coluna com vale novo gravado
    # truncaria papel valido. A volta so e segura sem vale novo; o Postgres recusa
    # sozinho se houver um, em vez de estragar calado.
    op.alter_column(
        'vouchers', 'code', existing_type=sa.String(24), type_=sa.String(16),
        existing_nullable=False,
    )
    op.drop_column('product_variants', 'custo_conhecido')
    op.drop_column('sale_payments', 'taxa_conhecida')
    op.drop_index('ix_sale_items_sale_id', table_name='sale_items')
    op.drop_column('sale_items', 'custo_conhecido')
    op.create_index('ix_sale_items_sale_id', 'sale_items', ['sale_id'],
                    postgresql_include=['variant_id', 'quantity', 'unit_price', 'unit_cost'])
    op.drop_constraint(op.f('fk_sales_fiado_aprovado_por_id_users'), 'sales', type_='foreignkey')
    op.drop_constraint(op.f('fk_sales_aprovado_por_id_users'), 'sales', type_='foreignkey')
    for coluna in ('vencimento_fiado', 'fiado_aprovado_por_id', 'motivo_fiado',
                   'aprovado_por_id', 'motivo_desconto'):
        op.drop_column('sales', coluna)
    op.drop_constraint(op.f('ck_store_config_vale_validade_dias'), 'store_config', type_='check')
    op.drop_constraint(op.f('ck_store_config_desconto_tetos'), 'store_config', type_='check')
    for coluna in ('vale_validade_dias', 'desconto_teto_gerente',
                   'desconto_teto_supervisora', 'desconto_teto_vendedora'):
        op.drop_column('store_config', coluna)
