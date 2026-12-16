"""Todos os passeios agrupados por nível (D115, R4): assunto pelo código, grupos pelo nível
cadastrado, do mais fácil ao mais difícil, sem preço e sem adivinhar nível."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain.catalog import TOUR_LEVEL_LABELS, TourLevel
from app.domain.tour_topics import (
    ASK_DATE,
    NO_LEVEL,
    PICK_TO_QUOTE,
    TourTopic,
    answer,
    by_level,
    topic_in_text,
)
from app.importer.pilot_kaya import build_pilot_catalog
from app.importer.tour_sample import build_tour_sample

KAYA = build_pilot_catalog().properties
LITORAL = build_tour_sample().properties


@pytest.mark.parametrize(
    "text",
    [
        "me fale todos os passeios de vocês agrupando por nível de dificuldade",
        "quais passeios vocês têm, do mais fácil ao mais difícil?",
        "pode listar os passeios por nível?",
        "separa os passeios por dificuldade pra mim",
        "me manda em ordem de dificuldade",
        "do mais puxado ao mais leve, quais são?",
        "quais os passeios por nível de esforço?",
    ],
)
def test_grouping_by_level_is_recognized(text: str) -> None:
    assert topic_in_text(text) is TourTopic.POR_NIVEL


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("qual é o passeio mais fácil?", TourTopic.MAIS_LEVE),
        ("quais passeios vocês têm?", TourTopic.TIPOS),
        ("qual o nível da canoagem?", None),
    ],
)
def test_other_level_questions_keep_their_topic(text: str, topic: TourTopic | None) -> None:
    assert topic_in_text(text) is topic


def _groups(text: str) -> list[str]:
    """Cabeçalhos dos grupos ("🟢 *Fácil*", D125): só o nome do nível."""
    return [line.split("*")[1] for line in text.splitlines() if line.endswith("*") and "*" in line]


def test_every_tour_is_listed_from_easiest_to_hardest() -> None:
    reply = by_level(KAYA)
    assert sorted(reply.codes) == sorted(t.code for t in KAYA)
    assert _groups(reply.text) == [
        TOUR_LEVEL_LABELS[TourLevel.FACIL],
        TOUR_LEVEL_LABELS[TourLevel.FACIL_MODERADO],
        TOUR_LEVEL_LABELS[TourLevel.INTERMEDIARIO_DIFICIL],
    ]
    assert "R$" not in reply.text  # valores só na busca, com data e pessoas
    assert reply.text.endswith(ASK_DATE)


def test_known_trip_asks_which_tour_instead_of_the_date() -> None:
    assert answer(TourTopic.POR_NIVEL, KAYA, trip_known=True).text.endswith(PICK_TO_QUOTE)


def test_tour_without_level_goes_to_its_own_group_last() -> None:
    unknown = replace(KAYA[0], code="SEMNIVEL", tour_level=None)
    reply = by_level([unknown, *KAYA])
    assert _groups(reply.text)[-1] == NO_LEVEL
    assert reply.codes[-1] == "SEMNIVEL"


def test_focus_does_not_shrink_the_grouping() -> None:
    reply = answer(TourTopic.POR_NIVEL, LITORAL, focus=LITORAL[:1])
    assert len(reply.codes) == len(LITORAL)


def test_empty_catalog_offers_the_consultant() -> None:
    reply = by_level([])
    assert reply.codes == () and "consultor" in reply.text
