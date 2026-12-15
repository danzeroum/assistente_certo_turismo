"""'Outros passeios' e 'só os leves' (D114, R3): o pedido é lido pelo código, e a lista nova
deixa de fora os já mostrados e, quando pedido, os que não são de nível fácil."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain.catalog import EASY_LEVELS, TourLevel
from app.domain.tour_refine import Refinement, excluded_by_name, refine, refinement_in_text
from app.domain.tours import TourQuery, search_tours
from app.importer.pilot_kaya import build_pilot_catalog

KAYA = build_pilot_catalog().properties


@pytest.mark.parametrize(
    ("text", "others", "easy"),
    [
        ("quero saber de outros passeios", True, False),
        ("além de canoagem quais são os outros passeios fáceis?", True, True),
        ("E os outros?", True, False),
        ("tem outras opções?", True, False),
        ("fora esse, o que mais tem?", True, False),
        ("na verdade prefiro algo na água", True, False),
        ("não gostei desse, tem algo diferente?", True, False),
        ("além da Torre 47, o que vocês têm?", True, False),
        ("só os leves", False, True),
        ("quero só os passeios leves", False, True),
        ("Apenas os fáceis, por favor", False, True),
        ("e as trilhas mais leves?", False, True),
        ("e outros fáceis?", True, True),
    ],
)
def test_refinement_is_read_from_the_text(text: str, others: bool, easy: bool) -> None:
    assert refinement_in_text(text, KAYA) == Refinement(others, easy)


@pytest.mark.parametrize(
    "text",
    [
        "Quero fazer canoagem dia 20/12 para 2 pessoas",
        "somos outras 3 pessoas",  # "outras pessoas" não é outro passeio
        "além de guia, tem seguro?",
        "fora o almoço, o que está incluso?",
        "fora de temporada vocês atendem?",
        "a trilha é leve?",  # pergunta de nível do assunto (D108), não filtro
        "qual é o passeio mais leve?",
        "além disso, precisa levar lanche?",
    ],
)
def test_questions_are_not_refinements(text: str) -> None:
    assert refinement_in_text(text, KAYA) is None


def test_tours_named_after_except_words_are_left_out() -> None:
    assert excluded_by_name("além da canoagem, quais os outros?", KAYA) == {"KAYA05"}
    assert excluded_by_name("fora a Torre 47", KAYA) == {"KAYA07"}
    assert excluded_by_name("quero outros passeios", KAYA) == frozenset()


def test_refine_drops_shown_and_keeps_only_easy_levels() -> None:
    left = refine(KAYA, Refinement(others=True, easy_only=True), exclude={"KAYA05"})
    assert [t.code for t in left] == ["KAYA01", "KAYA02", "KAYA03"]
    assert all(t.tour_level in EASY_LEVELS for t in left)
    only_easy = refine(KAYA, Refinement(others=False, easy_only=True), exclude={"KAYA05"})
    assert "KAYA05" in {t.code for t in only_easy}  # sem "outros", nada sai por ter sido mostrado


def test_tour_without_level_is_not_assumed_easy() -> None:
    unknown = replace(KAYA[1], code="SEMNIVEL", tour_level=None)
    left = refine([unknown, KAYA[1]], Refinement(others=False, easy_only=True))
    assert [t.code for t in left] == [KAYA[1].code]


def test_search_excludes_codes_and_filters_easy_levels() -> None:
    every = search_tours(TourQuery(people=2, exclude=frozenset({"KAYA05"})), KAYA, limit=10)
    assert "KAYA05" not in {o.property.code for o in every.offers}
    assert len(every.offers) == len(KAYA) - 1
    easy = search_tours(TourQuery(people=2, easy_only=True), KAYA, limit=10)
    levels = {o.property.tour_level for o in easy.offers}
    assert levels <= EASY_LEVELS and TourLevel.INTERMEDIARIO_DIFICIL not in levels
    assert {o.property.code for o in easy.offers} == {"KAYA01", "KAYA02", "KAYA03", "KAYA05"}


@pytest.mark.parametrize(
    "text",
    ["outros passeios facil", "outros passeios fácil", "outros leves", "passeios tranquilos",
     "outras opções mais suaves", "trilha facil"],
)  # fmt: skip
def test_easy_words_without_so_ask_for_easy_tours(text: str) -> None:
    """PR 4 (test-drive da Kaya): "fácil", "leves", "tranquilo" sem "só" e sem acento."""
    found = refinement_in_text(text, [])
    assert found is not None and found.easy_only


@pytest.mark.parametrize(
    "text", ["a trilha é fácil?", "a trilha é tranquila?", "é tranquilo para criança?"]
)
def test_easy_questions_are_not_a_refinement(text: str) -> None:
    assert refinement_in_text(text, []) is None
