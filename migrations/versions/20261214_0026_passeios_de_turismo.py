"""passeios, pacotes e roteiros de turismo (D106)

- Modalidade nova `passeio` em `tenant.modalities` e `property.modalities` (as checagens de
  modalidade são recriadas com o valor novo).
- Colunas do passeio em `property`, todas opcionais: `meeting_point` (ponto de encontro),
  `tour_category`, `duration`, `price_per_person_cents`, `includes` e `requirements`; e, para
  as respostas sobre os passeios (D108), `tour_level`, `highlights` e `children_info`. O destino
  usa `neighborhood` e as vagas máximas usam `max_guests` (D106).
- Passeio sem preço por pessoa é recusado pelo banco (`tour_has_price`), como venda e locação.
- RLS: nenhuma tabela nova; `property` segue com ENABLE + FORCE e a política de sempre.
- Downgrade para a 0025: só com o banco sem passeio cadastrado (para em erro claro em vez de
  apagar catálogo aprovado de cliente). A trava desliga o FORCE RLS de `tenant` e `property` só
  durante a conferência (D117): com FORCE, o dono também passa pela política e, sem agência no
  contexto, via zero linhas e seguia até o erro cru do CHECK de modalidades.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-14 12:00:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_MODALITIES = (
    "cardinality(modalities) >= 1 AND "
    "modalities <@ ARRAY['temporada', 'locacao_anual', 'venda']::varchar[]"
)
NEW_MODALITIES = (
    "cardinality(modalities) >= 1 AND "
    "modalities <@ ARRAY['temporada', 'locacao_anual', 'venda', 'passeio']::varchar[]"
)
TOUR_CHECKS = {
    "tour_has_price": "price_per_person_cents IS NOT NULL OR NOT ('passeio' = ANY(modalities))",
    "tour_category": (
        "tour_category IS NULL OR tour_category IN "
        "('barco', 'trilha', 'city_tour', 'transfer', 'pacote', 'aventura', 'cultural')"
    ),
    "tour_price_non_negative": "coalesce(price_per_person_cents, 0) >= 0",
    "tour_level": (
        "tour_level IS NULL OR tour_level IN "
        "('facil', 'facil_moderado', 'moderado', 'intermediario_dificil', 'dificil')"
    ),
}
NO_TOURS_LEFT = """
-- FORCE valeria também para o dono (como na descida da 0023): sem agência no contexto, a
-- conferência não veria nenhuma linha. Se a trava disparar, a transação desfaz o NO FORCE.
ALTER TABLE tenant NO FORCE ROW LEVEL SECURITY;
ALTER TABLE property NO FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM tenant WHERE 'passeio' = ANY(modalities))
     OR EXISTS (SELECT 1 FROM property WHERE 'passeio' = ANY(modalities)) THEN
    RAISE EXCEPTION 'há passeios cadastrados: remova a modalidade passeio antes do downgrade';
  END IF;
END $$;
ALTER TABLE property FORCE ROW LEVEL SECURITY;
ALTER TABLE tenant FORCE ROW LEVEL SECURITY;
"""


def _replace_modalities(check: str) -> None:
    for table in ("tenant", "property"):
        name = op.f(f"ck_{table}_modalities")
        op.drop_constraint(name, table, type_="check")
        op.create_check_constraint(name, table, check)


def upgrade() -> None:
    _replace_modalities(NEW_MODALITIES)
    op.add_column("property", sa.Column("meeting_point", sa.String(length=200), nullable=True))
    op.add_column("property", sa.Column("tour_category", sa.String(length=20), nullable=True))
    op.add_column("property", sa.Column("duration", sa.String(length=60), nullable=True))
    op.add_column("property", sa.Column("price_per_person_cents", sa.BigInteger(), nullable=True))
    op.add_column("property", sa.Column("includes", sa.Text(), nullable=True))
    op.add_column("property", sa.Column("requirements", sa.Text(), nullable=True))
    op.add_column("property", sa.Column("tour_level", sa.String(length=30), nullable=True))
    op.add_column("property", sa.Column("highlights", sa.Text(), nullable=True))
    op.add_column("property", sa.Column("children_info", sa.Text(), nullable=True))
    for name, check in TOUR_CHECKS.items():
        op.create_check_constraint(op.f(f"ck_property_{name}"), "property", check)


def downgrade() -> None:
    op.execute(NO_TOURS_LEFT)
    for name in TOUR_CHECKS:
        op.drop_constraint(op.f(f"ck_property_{name}"), "property", type_="check")
    for column in (
        "children_info", "highlights", "tour_level", "requirements", "includes",
        "price_per_person_cents", "duration", "tour_category", "meeting_point",
    ):  # fmt: skip
        op.drop_column("property", column)
    _replace_modalities(OLD_MODALITIES)
