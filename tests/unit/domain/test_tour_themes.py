"""Sinônimos de turismo (D117, R5): "algo na água" lido pelo código e conferido nos dados do
catálogo; tipo pedido sem nenhum passeio no cadastro é dito, nunca uma lista vazia muda."""

from __future__ import annotations

import pytest

from app.domain.catalog import PropertyData, TourCategory
from app.domain.tour_themes import TourTheme, in_theme, missing_kind, theme_in_text
from tests.golden.runner import TOUR_CATALOGS


def _tours(name: str) -> list[PropertyData]:
    return list(TOUR_CATALOGS[name][1]().properties)


@pytest.mark.parametrize(
    "text",
    [
        "na verdade prefiro algo na água",
        "quero algo aquático",
        "vocês têm passeio aquático?",
        "queremos remar",
        "gostaríamos de alguma coisa na agua",
    ],
)
def test_water_requests_become_the_water_theme(text: str) -> None:
    assert theme_in_text(text) is TourTheme.AGUA


@pytest.mark.parametrize(
    "text",
    [
        "tem água na trilha?",
        "precisa levar água?",
        "dá pra entrar na água da cachoeira?",
        "quero a Trilha d'Água",
        "trilha para 2 pessoas dia 20/12",
    ],
)
def test_questions_about_water_are_not_a_theme(text: str) -> None:
    assert theme_in_text(text) is None


def test_water_theme_comes_from_the_catalog_data() -> None:
    """Canoagem é "aventura" no cadastro da Kaya, mas o título diz canoagem; trilhas com
    cachoeira e a "Trilha d'Água" não são atividade na água."""
    kaya = {t.code for t in _tours("kaya") if in_theme(t, TourTheme.AGUA)}
    litoral = {t.code for t in _tours("litoral") if in_theme(t, TourTheme.AGUA)}
    assert kaya == {"KAYA05"}
    assert litoral == {"ILHA01", "UBA01", "PTY01"}


def test_missing_kind_only_when_the_catalog_has_none() -> None:
    kaya, litoral = _tours("kaya"), _tours("litoral")
    assert missing_kind(kaya, TourCategory.BARCO, None) == "passeio de barco"
    assert missing_kind(litoral, TourCategory.BARCO, None) is None
    assert missing_kind(kaya, None, TourTheme.AGUA) is None
    assert missing_kind([t for t in kaya if t.code != "KAYA05"], None, TourTheme.AGUA) == (
        "passeio na água"
    )
    assert missing_kind(kaya, None, None) is None
