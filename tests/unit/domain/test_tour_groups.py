"""Grupo fechado e lista de interesse (D109): reconhecimento, etapas e resumo, tudo em código."""

from __future__ import annotations

from datetime import date

import pytest

from app.domain.tour_groups import (
    MAX_NOTE,
    GroupKind,
    GroupRequest,
    GroupStep,
    explicit_day,
    group_kind_in_text,
    headcount,
    next_step,
    plausible_name,
    prefill,
    question,
    read_answer,
    read_name,
    recap,
    summary_note,
)
from app.importer.pilot_kaya import build_pilot_catalog

KAYA = build_pilot_catalog().properties
CANOE = next(t for t in KAYA if t.code == "KAYA05")


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Sou de uma agência de turismo e quero levar um grupo", GroupKind.FECHADO),
        ("Trabalho numa operadora, vocês atendem grupos?", GroupKind.FECHADO),
        ("Grupo fechado de 30 pessoas para a trilha", GroupKind.FECHADO),
        ("Grupo da escola, 40 alunos", GroupKind.FECHADO),
        ("Estamos organizando uma excursão da igreja", GroupKind.FECHADO),
        ("Minha agência quer fechar a canoagem para 20 pax", GroupKind.FECHADO),
        ("Quero entrar na lista de interesse", GroupKind.INTERESSE),
        ("Vou sozinha, vocês têm algum grupo pra eu entrar?", GroupKind.INTERESSE),
        ("Dá pra formar grupo pra aldeia?", GroupKind.INTERESSE),
        ("Me encaixa num grupo da Torre 47", GroupKind.INTERESSE),
        ("Quando abrir turma me fala", GroupKind.INTERESSE),
        ("Qual o passeio mais leve?", None),
        ("Vocês são uma agência de turismo?", None),
        ("Quero ser parceiro de vocês", None),
        ("Somos 4 pessoas, dia 20/12", None),
        ("Vou sozinho, dia 20/12", None),
    ],
)
def test_group_kind_in_text(text: str, kind: GroupKind | None) -> None:
    assert group_kind_in_text(text) is kind


def test_closed_group_asks_name_tour_date_and_people_in_order() -> None:
    request = GroupRequest(kind=GroupKind.FECHADO)
    assert next_step(request) is GroupStep.NOME
    request = read_name(request, "  Agência   Mar Azul  ")
    assert request.name == "Agência Mar Azul"
    assert next_step(request) is GroupStep.PASSEIO
    request = read_answer(request, GroupStep.PASSEIO, "a canoagem", named=[CANOE],
                          tour_date=None, people=None)  # fmt: skip
    assert request.tour_code == "KAYA05" and next_step(request) is GroupStep.DATA
    request = read_answer(request, GroupStep.DATA, "dia 10/01", named=[],
                          tour_date=date(2027, 1, 10), people=None)  # fmt: skip
    assert next_step(request) is GroupStep.PESSOAS
    request = read_answer(request, GroupStep.PESSOAS, "25", named=[], tour_date=None, people=None)
    assert request.people == 25 and next_step(request) is None


def test_interest_list_skips_the_name() -> None:
    request = GroupRequest(kind=GroupKind.INTERESSE)
    assert next_step(request) is GroupStep.PASSEIO
    first = question(request, GroupStep.PASSEIO, first=True)
    assert first.startswith("Posso anotar seu interesse")


def test_every_answer_advances_even_when_not_understood() -> None:
    request = GroupRequest(kind=GroupKind.INTERESSE)
    request = read_answer(request, GroupStep.PASSEIO, "Tanto faz!", named=[], tour_date=None,
                          people=None)  # fmt: skip
    assert request.tour_note == "qualquer um"
    request = read_answer(request, GroupStep.DATA, "lá pro fim de janeiro", named=[],
                          tour_date=None, people=None)  # fmt: skip
    assert request.date_note == "lá pro fim de janeiro"
    request = read_answer(request, GroupStep.PESSOAS, "só eu", named=[], tour_date=None,
                          people=None)  # fmt: skip
    assert request.people == 1 and next_step(request) is None


def test_flexible_date_and_free_text_people() -> None:
    request = read_answer(GroupRequest(kind=GroupKind.INTERESSE, tour_note="qualquer um"),
                          GroupStep.DATA, "Flexível", named=[], tour_date=None,
                          people=None)  # fmt: skip
    assert request.date_note == "flexível"
    request = read_answer(request, GroupStep.PESSOAS, "eu e uns amigos", named=[],
                          tour_date=None, people=None)  # fmt: skip
    assert request.people_note == "eu e uns amigos"


def test_notes_are_trimmed() -> None:
    request = read_name(GroupRequest(kind=GroupKind.FECHADO), "x" * 300)
    assert request.name is not None and len(request.name) == MAX_NOTE
    empty = read_name(GroupRequest(kind=GroupKind.FECHADO), "   ")
    assert empty.name == "não informado"


def test_first_message_fills_what_it_already_says() -> None:
    request = prefill(GroupRequest(kind=GroupKind.FECHADO), named=[CANOE],
                      tour_date=date(2027, 3, 15), people=40)  # fmt: skip
    assert (request.tour_code, request.tour_date, request.people) == (
        "KAYA05",
        date(2027, 3, 15),
        40,
    )
    assert next_step(request) is GroupStep.NOME
    two = prefill(GroupRequest(kind=GroupKind.FECHADO), named=KAYA[:2], tour_date=None,
                  people=None)  # fmt: skip
    assert two.tour_code is None  # dois passeios citados: pergunta qual


def test_headcount_reads_group_words() -> None:
    assert headcount("Grupo da escola, 40 alunos") == 40
    assert headcount("somos 25 pax") == 25
    assert headcount("dia 20/12") is None
    assert headcount("Vou sozinha, tem grupo?") == 1


def test_recap_and_summary_use_only_what_was_said_and_the_catalog() -> None:
    request = GroupRequest(kind=GroupKind.FECHADO, name="Colégio Horizonte", tour_code="KAYA05",
                           tour_date=date(2027, 3, 15), people=40)  # fmt: skip
    text = recap(request, KAYA)
    assert "• Agência ou grupo: Colégio Horizonte" in text
    assert "• Passeio: *Canoagem no Rio Jaguareguava* (KAYA05)" in text
    assert "• Data: 15/03/2027" in text and "• Pessoas: 40" in text
    assert "R$" not in text and "consultor" in text
    note = summary_note(request, KAYA)
    assert note.startswith("grupo fechado — agência ou grupo: Colégio Horizonte")
    interest = GroupRequest(kind=GroupKind.INTERESSE, tour_note="qualquer um",
                            date_note="flexível", people=1)  # fmt: skip
    assert "Nada fica reservado" in recap(interest, KAYA)
    assert "Agência" not in recap(interest, KAYA)
    assert recap(interest, KAYA, "Fora do horário.").endswith("Fora do horário.")


@pytest.mark.parametrize(
    ("text", "plausible"),
    [
        ("Agência Mar Azul", True),
        ("Colégio Horizonte", True),
        ("Quero falar com um atendente", False),
        ("Qual o valor para grupo?", False),
        ("quanto fica?", False),
        ("Não quero mais", False),
        ("", False),
    ],
)
def test_plausible_name(text: str, plausible: bool) -> None:
    assert plausible_name(text) is plausible


def test_explicit_day() -> None:
    assert explicit_day("dia 10/01")
    assert explicit_day("10 de janeiro")
    assert explicit_day("Dia 5")
    assert not explicit_day("em janeiro, qualquer fim de semana")
    assert not explicit_day("flexível")
