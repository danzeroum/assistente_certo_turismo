"""demo_link test drive

D112: o link do kit vira test-drive de uma agência de turismo, com validade, cota atômica de
mensagens e modo de exibição; `demo_visitor` guarda o telefone fictício de cada visitante,
para separar as conversas e apagar só as do link que terminou.

Linhas antigas (kit de imobiliária, sem agência): ganham os valores padrão e vencem na hora da
migração (`expires_at = now()`), já marcadas como expurgadas — as imobiliárias delas saem do
`seed-demo` e o link não teria para onde levar. Nada é apagado.

As duas tabelas passam a ter `tenant_id`, então ganham RLS **forçado** (como toda tabela com
`tenant_id`): `demo_link` tem leitura global (o visitante chega só com o token, como em
`tenant_route`); criação e alteração pelo operador ou sob o tenant do link; sem `DELETE`;
`demo_visitor` é isolada por tenant, com leitura também para o operador.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-15 18:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "demo_link",
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_demo_link_tenant_id_tenant"), "demo_link", "tenant", ["tenant_id"], ["id"],
        ondelete="CASCADE",
    )  # fmt: skip
    op.create_index(op.f("ix_demo_link_tenant_id"), "demo_link", ["tenant_id"])
    op.add_column(
        "demo_link", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "demo_link",
        sa.Column("max_messages", sa.Integer(), server_default=sa.text("200"), nullable=False),
    )
    op.add_column(
        "demo_link",
        sa.Column("messages_used", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )
    op.add_column(
        "demo_link",
        sa.Column("mode", sa.String(length=20), server_default=sa.text("'cliente'"),
                  nullable=False),
    )  # fmt: skip
    op.add_column("demo_link", sa.Column("purged_at", sa.DateTime(timezone=True), nullable=True))
    # Links do kit antigo: vencem agora (sem agência para onde levar), antes do NOT NULL.
    op.execute(
        "UPDATE demo_link SET expires_at = GREATEST(now(), created_at), "
        "purged_at = GREATEST(now(), created_at) WHERE expires_at IS NULL"
    )
    op.alter_column("demo_link", "expires_at", nullable=False)
    op.create_check_constraint(
        op.f("ck_demo_link_max_messages_positive"), "demo_link", "max_messages > 0"
    )
    op.create_check_constraint(
        op.f("ck_demo_link_messages_within_quota"), "demo_link",
        "messages_used >= 0 AND messages_used <= max_messages",
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_demo_link_mode"), "demo_link", "mode IN ('cliente', 'apresentacao')"
    )
    op.create_table(
        "demo_visitor",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("link_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("phone_e164", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["link_id"], ["demo_link.id"], name=op.f("fk_demo_visitor_link_id_demo_link"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name=op.f("fk_demo_visitor_tenant_id_tenant"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demo_visitor")),
        sa.UniqueConstraint("tenant_id", "phone_e164", name=op.f("uq_demo_visitor_tenant_id_phone_e164")),
    )  # fmt: skip
    op.create_index(op.f("ix_demo_visitor_link_id"), "demo_visitor", ["link_id"])
    op.execute("REVOKE TRUNCATE ON demo_visitor FROM rentaldesk_app")
    op.execute(POLICIES)


POLICIES = """
ALTER TABLE demo_link ENABLE ROW LEVEL SECURITY;
ALTER TABLE demo_link FORCE ROW LEVEL SECURITY;
-- Leitura global: o visitante chega só com o token (guardado em hash), antes de haver tenant.
CREATE POLICY demo_link_read ON demo_link FOR SELECT USING (true);
CREATE POLICY demo_link_insert ON demo_link FOR INSERT
  WITH CHECK (tenant_id = app_current_tenant() OR app_current_user_is_operator());
CREATE POLICY demo_link_update ON demo_link FOR UPDATE
  USING (tenant_id = app_current_tenant() OR app_current_user_is_operator())
  WITH CHECK (tenant_id = app_current_tenant() OR app_current_user_is_operator());

ALTER TABLE demo_visitor ENABLE ROW LEVEL SECURITY;
ALTER TABLE demo_visitor FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON demo_visitor
  USING (tenant_id = app_current_tenant()) WITH CHECK (tenant_id = app_current_tenant());
CREATE POLICY demo_visitor_operator_read ON demo_visitor FOR SELECT
  USING (app_current_user_is_operator());
"""


def downgrade() -> None:
    op.execute(
        """
DROP POLICY demo_link_update ON demo_link;
DROP POLICY demo_link_insert ON demo_link;
DROP POLICY demo_link_read ON demo_link;
ALTER TABLE demo_link NO FORCE ROW LEVEL SECURITY;
ALTER TABLE demo_link DISABLE ROW LEVEL SECURITY;
"""
    )
    op.drop_index(op.f("ix_demo_visitor_link_id"), table_name="demo_visitor")
    op.drop_table("demo_visitor")
    op.drop_constraint(op.f("ck_demo_link_mode"), "demo_link", type_="check")
    op.drop_constraint(op.f("ck_demo_link_messages_within_quota"), "demo_link", type_="check")
    op.drop_constraint(op.f("ck_demo_link_max_messages_positive"), "demo_link", type_="check")
    for column in ("purged_at", "mode", "messages_used", "max_messages", "expires_at"):
        op.drop_column("demo_link", column)
    op.drop_index(op.f("ix_demo_link_tenant_id"), table_name="demo_link")
    op.drop_constraint(op.f("fk_demo_link_tenant_id_tenant"), "demo_link", type_="foreignkey")
    op.drop_column("demo_link", "tenant_id")
