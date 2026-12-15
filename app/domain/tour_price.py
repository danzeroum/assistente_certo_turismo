"""Preço de passeio em texto: uma função só para todas as rotas (PR 4, emenda à D108/D115).
Puro, sem I/O.

O valor **por pessoa** vem do cadastro e pode aparecer em qualquer lista de passeios (menu,
"por nível", "outros passeios"), se a agência não desligar em `menu_config` (`unit_price`).
O **total** do grupo só aparece na ficha da busca, com data e pessoas, calculado pelo código
(`tours.tour_total_cents`). A IA nunca escreve nenhum dos dois.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from app.domain.catalog import PropertyData
from app.domain.money import brl

UNIT_PRICE_KEY: Final = "unit_price"


def unit_price_text(cents: int) -> str:
    """O valor por pessoa, igual em todas as rotas ("R$ 80,00 por pessoa")."""
    return f"{brl(cents)} por pessoa"


def unit_price_of(tour: PropertyData) -> str | None:
    """Valor por pessoa do cadastro; `None` sem preço cadastrado."""
    cents = tour.price_per_person_cents
    return unit_price_text(cents) if cents is not None else None


def group_price_text(unit_cents: int, people_label: str, total_cents: int) -> str:
    """Ficha da busca (data e pessoas ditas): "R$ 80,00 por pessoa · 2 pessoas: R$ 160,00"."""
    return f"{unit_price_text(unit_cents)} · {people_label}: {brl(total_cents)}"


def unit_price_enabled(menu_config: Mapping[str, Any] | None) -> bool:
    """Padrão ligado; a agência desliga com `{"unit_price": false}` em `menu_config`."""
    return bool((menu_config or {}).get(UNIT_PRICE_KEY, True))
