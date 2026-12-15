"""Perguntas de política e logística dos passeios (D116, R2): assunto pelo código; resposta pela
regra aprovada, pelo cadastro ou "não consta no cadastro; a equipe da agência confirma", em
qualquer agência e sem nunca dizer à pessoa que ela pode fazer o passeio."""

from __future__ import annotations

from dataclasses import replace

import pytest

from app.domain.cues import Cue, accepts_offer, conversation_cue
from app.domain.render import CONSULTANT_OFFER
from app.domain.tour_policies import (
    NOT_IN_TOUR,
    SUBJECTS,
    PolicyTopic,
    answer_policy,
    policy_in_text,
)
from app.domain.tour_topics import TourTopic, answer, topic_in_text, tours_named
from app.importer.pilot_kaya import build_pilot_catalog
from app.importer.tour_sample import build_tour_sample

KAYA = build_pilot_catalog().properties
LITORAL_CATALOG = build_tour_sample()
LITORAL = LITORAL_CATALOG.properties


@pytest.mark.parametrize(
    ("text", "topic"),
    [
        ("Se chover no dia o passeio é cancelado?", PolicyTopic.CLIMA),
        ("e se estiver chovendo no dia 20?", PolicyTopic.CLIMA),
        ("Onde é o ponto de encontro e que horas sai?", PolicyTopic.PONTO_DE_ENCONTRO),
        ("qual o horário de saída?", PolicyTopic.PONTO_DE_ENCONTRO),
        ("Vocês buscam no hotel em Bertioga?", PolicyTopic.TRANSPORTE),
        ("tem transporte até a trilha?", PolicyTopic.TRANSPORTE),
        ("Tem estacionamento no local do passeio?", PolicyTopic.ESTACIONAMENTO),
        ("Tem passeio para cadeirante?", PolicyTopic.ACESSIBILIDADE),
        ("minha mãe usa cadeira de rodas", PolicyTopic.ACESSIBILIDADE),
        ("Tenho problema no joelho, consigo fazer a Trilha d'Água?", PolicyTopic.SAUDE),
        ("Estou grávida de 5 meses, posso fazer a canoagem?", PolicyTopic.SAUDE),
        ("Posso levar meu cachorro?", PolicyTopic.ANIMAIS),
        ("posso levar meu cachorro pequeno junto?", PolicyTopic.ANIMAIS),
        ("vocês são pet friendly?", PolicyTopic.ANIMAIS),
        ("Tem hospedagem? Preciso de um quarto para 2", PolicyTopic.HOSPEDAGEM),
        ("indicam alguma pousada?", PolicyTopic.HOSPEDAGEM),
    ],
)
def test_policy_topic_is_read_from_the_text(text: str, topic: PolicyTopic) -> None:
    assert policy_in_text(text) is topic


@pytest.mark.parametrize(
    "text",
    [
        "Quero um passeio dia 20/12 para 4 pessoas",
        "tem passeio para ver animais?",  # atrativo, não levar animal
        "qual o passeio mais leve?",
        "o que está incluso?",
        "tem transfer do aeroporto?",  # traslado é tipo de passeio do catálogo
    ],
)
def test_other_messages_are_not_policy_questions(text: str) -> None:
    assert policy_in_text(text) is None


@pytest.mark.parametrize("topic", list(PolicyTopic))
def test_without_data_any_agency_gets_the_safe_answer(topic: PolicyTopic) -> None:
    reply = answer_policy(topic, KAYA)
    assert reply.text.endswith(CONSULTANT_OFFER)
    deferral = "pode avaliar com você" if topic is PolicyTopic.SAUDE else "confirma com você"
    assert f"equipe da agência {deferral}" in reply.text
    assert SUBJECTS[topic] in reply.pending
    assert "R$" not in reply.text


def test_safe_answer_uses_the_approved_wording() -> None:
    reply = answer_policy(PolicyTopic.ESTACIONAMENTO, KAYA)
    assert reply.text == f"Sobre estacionamento, {NOT_IN_TOUR} {CONSULTANT_OFFER}"


def test_approved_rule_answers_first() -> None:
    reply = answer_policy(PolicyTopic.CLIMA, LITORAL, rules=LITORAL_CATALOG.rules)
    assert reply.text.startswith("Clima: com mau tempo o passeio é remarcado sem custo")


def test_meeting_point_comes_from_the_catalog() -> None:
    reply = answer_policy(PolicyTopic.PONTO_DE_ENCONTRO, LITORAL, focus=LITORAL[:1])
    assert "Píer da Vila, Ilhabela" in reply.text
    assert reply.codes == (LITORAL[0].code,)
    assert "horário de saída não consta" in reply.text  # horário não é cadastrado


def test_meeting_point_lists_only_what_is_informed() -> None:
    mixed = [LITORAL[0], replace(LITORAL[1], meeting_point=None)]
    reply = answer_policy(PolicyTopic.PONTO_DE_ENCONTRO, mixed)
    assert reply.codes == (LITORAL[0].code,)
    assert "Nos demais" in reply.text


def test_pets_answer_only_what_the_agency_informed() -> None:
    informed = [replace(KAYA[0], accepts_pets=True), replace(KAYA[1], accepts_pets=False)]
    reply = answer_policy(PolicyTopic.ANIMAIS, informed)
    assert "aceita animais" in reply.text and "não aceita animais" in reply.text


@pytest.mark.parametrize("focus", [(), (KAYA[4],)])
def test_health_never_says_the_person_can_go(focus: tuple[object, ...]) -> None:
    reply = answer_policy(PolicyTopic.SAUDE, KAYA, focus=focus)  # type: ignore[arg-type]
    lowered = reply.text.lower()
    assert "só a equipe da agência pode avaliar" in lowered
    for promise in ("pode sim", "pode fazer", "consegue sim", "sem problema", "tranquilo"):
        assert promise not in lowered
    assert reply.codes == tuple(t.code for t in focus)  # type: ignore[attr-defined]


# --- Comparação e conversa (F6a, F8e, F7b) -----------------------------------------------


def test_two_named_tours_are_compared_side_by_side() -> None:
    text = "Qual a diferença entre a Cachoeira do Elefante de 3 km e a de 10 km?"
    assert topic_in_text(text) is TourTopic.COMPARACAO
    named = tours_named(text, KAYA)
    reply = answer(TourTopic.COMPARACAO, KAYA, named)
    assert set(reply.codes) == {"KAYA04", "KAYA06"}
    assert "melhor" not in reply.text.lower()


def test_comparison_without_two_tours_lists_them_all() -> None:
    reply = answer(TourTopic.COMPARACAO, KAYA, KAYA[:1])
    assert len(reply.codes) == 1
    assert len(answer(TourTopic.COMPARACAO, KAYA).codes) == len(KAYA)


@pytest.mark.parametrize("text", ["quem é você? é robô?", "é um bot?", "tô falando com um robô?"])
def test_who_are_you_is_about_me(text: str) -> None:
    assert conversation_cue(text) is Cue.ABOUT_ME


@pytest.mark.parametrize(
    "text", ["Me guarda duas vagas na canoagem do dia 20/12?", "segura 4 vagas pra gente"]
)
def test_holding_seats_is_a_hold(text: str) -> None:
    assert conversation_cue(text) is Cue.HOLD


@pytest.mark.parametrize(
    ("text", "accepted"),
    [
        ("sim", True),
        ("Pode chamar!", True),
        ("quero sim, por favor", True),
        ("ok", True),
        ("não precisa", False),
        ("sim, e quanto fica?", False),
        ("quero a canoagem", False),
        ("", False),
    ],
)
def test_short_yes_accepts_the_offer(text: str, accepted: bool) -> None:
    assert accepts_offer(text) is accepted
