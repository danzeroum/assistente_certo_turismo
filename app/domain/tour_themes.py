"""Sinônimos de turismo (D117, R5): "algo na água", "aquático", "remar" viram um tema lido pelo
código, conferido nos dados do próprio catálogo. Puro, sem I/O.

A categoria do cadastro não basta: a canoagem da Kaya é "aventura", e "aventura" também é rapel
ou 4x4. O tema "na água" vale para passeio de barco e para os passeios cujo título ou destaques
citam uma atividade na água (canoa, caiaque, remada, barco, mergulho…). Quem decide o que entra
é o texto cadastrado pela agência, nunca a IA.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from enum import StrEnum
from typing import Final

from app.domain.catalog import PropertyData, TourCategory
from app.domain.cues import fold


class TourTheme(StrEnum):
    AGUA = "agua"


_ASKS: Final = {
    TourTheme.AGUA: re.compile(
        r"\b(?:algo|alguma coisa|passeios?|atividades?|coisas?|prefiro|preferimos|quero|queremos"
        r"|gostaria(?:mos)?|curto|curtimos|gosto|gostamos|mais)\b[^.?!]{0,25}?"
        r"\b(?:n[ao]s? agua|aquatic[oa]s?|remar|de remo)\b"
        r"|\bpasseios? aquatic[oa]s?\b"
    ),
}
_IN_DATA: Final = {
    TourTheme.AGUA: re.compile(
        r"\b(?:canoa\w*|caiaqu\w*|kayak\w*|remo|remada\w*|barcos?|escunas?|lanchas?|catamara\w*"
        r"|rafting|stand ?up|mergulh\w*|snorkel\w*|flutuac\w*|boia ?cross|velej\w*|jet ?ski"
        r"|navegac\w*)\b"
    ),
}
_CATEGORIES: Final = {TourTheme.AGUA: frozenset({TourCategory.BARCO})}

THEME_LABELS: Final = {TourTheme.AGUA: "passeio na água"}
CATEGORY_LABELS: Final = {
    TourCategory.BARCO: "passeio de barco",
    TourCategory.TRILHA: "trilha",
    TourCategory.CITY_TOUR: "city tour",
    TourCategory.TRANSFER: "transfer",
    TourCategory.PACOTE: "pacote",
    TourCategory.AVENTURA: "passeio de aventura",
    TourCategory.CULTURAL: "passeio cultural",
}


def theme_in_text(text: str) -> TourTheme | None:
    """ "Prefiro algo na água", "passeio aquático", "queremos remar" → tema; `None` sem pedido."""
    folded = fold(text)
    return next((theme for theme, asks in _ASKS.items() if asks.search(folded)), None)


def in_theme(tour: PropertyData, theme: TourTheme) -> bool:
    """O passeio entra no tema pela categoria cadastrada ou pelo próprio título e destaques."""
    if tour.tour_category in _CATEGORIES[theme]:
        return True
    return bool(_IN_DATA[theme].search(fold(f"{tour.title} {tour.highlights or ''}")))


def missing_kind(
    tours: Iterable[PropertyData], category: TourCategory | None, theme: TourTheme | None
) -> str | None:
    """Como dizer o tipo pedido ("passeio na água", "passeio de barco") quando o catálogo não
    tem nenhum passeio dele; `None` sem tipo pedido ou quando há algum (aí o que esvaziou a
    busca foi outro filtro, como o tamanho do grupo, e a resposta de sempre vale)."""
    if category is None and theme is None:
        return None
    if any(
        (category is None or t.tour_category is category) and (theme is None or in_theme(t, theme))
        for t in tours
    ):
        return None
    if theme is not None:
        return THEME_LABELS[theme]
    return CATEGORY_LABELS[category] if category is not None else None
