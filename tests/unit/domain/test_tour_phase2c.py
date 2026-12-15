"""PR 5c, fase 2: fechos e resumo.

- A3: a resposta sobre crianças termina com o próximo passo.
- A8: várias perguntas de política numa mensagem são todas respondidas, numa resposta só.
- A10: o resumo da passagem traz o total estimado só com passeio, data e pessoas definidos,
  sempre com a ressalva de que o consultor confirma.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain import render
from app.domain.notices import summary_text
from app.domain.prompts import EXTRACTION_SCHEMA
from app.domain.tour_policies import (
    OFFER,
    PolicyAnswer,
    PolicyTopic,
    asks_trip,
    combine_policy,
    policy_in_text,
    policy_topics_in_text,
)
from app.domain.tour_topics import ASK_DATE
from app.workers.engine import ConversationEngine
from tests.unit.domain.test_tour_phase2a import Chat

_MULTI = "Qto custa? Pra quantas pessoas? Tem vaga sábado? Pode cachorro? E se chover?"


# --- A3: crianças ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Criança de 5 anos aguenta? Cansa rápido?",
        "Bebê de colo dá pra levar? Tem colete infantil?",
        "Meus filhos adolescentes, tem algo pra eles?",
    ],
)
async def test_children_answer_ends_with_next_step(text: str) -> None:
    reply = await Chat().say(text)
    assert reply.text.rstrip().endswith(ASK_DATE), reply.text
    assert "O consultor confirma a idade mínima" in reply.text


async def test_children_answer_after_search_offers_to_quote_instead_of_asking_date() -> None:
    chat = Chat()
    await chat.say("Quero um passeio dia 20/12 para 4 pessoas")
    reply = await chat.say("Criança de 5 anos aguenta?")
    assert ASK_DATE not in reply.text, reply.text


# --- A8: várias perguntas --------------------------------------------------------------------


def test_every_policy_topic_in_the_message_is_found_in_order() -> None:
    assert policy_topics_in_text(_MULTI) == [PolicyTopic.ANIMAIS, PolicyTopic.CLIMA]
    assert policy_topics_in_text("Tem estacionamento? E se chover?") == [
        PolicyTopic.ESTACIONAMENTO,
        PolicyTopic.CLIMA,
    ]


def test_one_stretch_counts_for_one_topic_only() -> None:
    """'buscam no hotel' é transporte; não vira também pergunta de hospedagem."""
    assert policy_topics_in_text("Vocês buscam no hotel?") == [PolicyTopic.TRANSPORTE]
    assert policy_in_text("Vocês buscam no hotel?") is PolicyTopic.TRANSPORTE


@pytest.mark.parametrize("text", ["Pode cachorro?", "Pode levar meu cachorro?", "pode o gato?"])
def test_short_animal_questions(text: str) -> None:
    assert policy_topics_in_text(text) == [PolicyTopic.ANIMAIS]


@pytest.mark.parametrize("text", ["Qto custa?", "Tem vaga sábado?", "Qual o valor?"])
def test_price_or_vacancy_questions(text: str) -> None:
    assert asks_trip(text)


def test_policy_without_price_question_does_not_ask_the_trip() -> None:
    assert not asks_trip("Pode levar cachorro? E se chover?")


def test_single_answer_is_kept_as_is() -> None:
    answer = PolicyAnswer(f"Texto. {OFFER}", ("KAYA01",), "passeio: x")
    assert combine_policy([answer]) is answer


def test_combined_answer_offers_the_consultant_once() -> None:
    answers = [
        PolicyAnswer(f"Um. {OFFER}", ("KAYA01",), "passeio: a"),
        PolicyAnswer(f"Dois.\n\n{OFFER}", ("KAYA01", "KAYA02"), "passeio: b"),
    ]
    combined = combine_policy(answers)
    assert combined.text == f"Um.\n\nDois.\n\n{OFFER}"
    assert combined.codes == ("KAYA01", "KAYA02")


async def test_several_questions_are_all_answered_and_end_asking_date_and_people() -> None:
    reply = await Chat().say(_MULTI)
    assert reply.decision is not None
    assert reply.decision.attribute == "politica:animais+clima"
    assert "Sobre levar animais" in reply.text
    assert "condições do tempo" in reply.text
    assert reply.text.rstrip().endswith(render.TOUR_QUESTIONS["both"]), reply.text
    assert reply.text.count(OFFER) == 0
    assert {"passeio: levar animais", "passeio: chuva e tempo ruim"} <= set(
        reply.state.pending_questions
    )


async def test_several_policy_questions_without_price_end_with_one_offer() -> None:
    reply = await Chat().say("Tem estacionamento? E se chover?")
    assert "Sobre estacionamento" in reply.text
    assert "condições do tempo" in reply.text
    assert reply.text.count(OFFER) == 1
    assert reply.text.rstrip().endswith(OFFER)


async def test_price_question_with_known_date_asks_only_the_people() -> None:
    chat = Chat()
    await chat.say("Quero um passeio dia 20/12")
    reply = await chat.say("Quanto custa? Pode levar meu cachorro?")
    assert "Sobre levar animais" in reply.text
    assert reply.text.rstrip().endswith(render.TOUR_QUESTIONS["tour_people"]), reply.text
    assert "20/12/2026" in reply.text


class InvalidExtractionLLM(FakeLLM):
    """A extração volta fora do esquema (como a Maritaca em b13-06); a redação fica com o
    FakeLLM."""

    async def complete_json(self, **kwargs: Any) -> LLMResponse:
        response = await super().complete_json(**kwargs)
        if kwargs.get("schema") is not EXTRACTION_SCHEMA:
            return response
        return LLMResponse(text='{"intent": "???"}', model=response.model)


async def test_several_questions_are_answered_even_when_the_extraction_is_invalid() -> None:
    chat = Chat()
    chat.engine = ConversationEngine(InvalidExtractionLLM())
    reply = await chat.say(_MULTI)
    assert "Sobre levar animais" in reply.text
    assert "condições do tempo" in reply.text
    assert reply.text.rstrip().endswith(render.TOUR_QUESTIONS["both"]), reply.text
    assert reply.extraction is None


async def test_price_by_season_question_still_does_not_ask_the_date() -> None:
    reply = await Chat().say("Preço baixa fora da temporada? E pode levar cachorro?")
    assert "Para qual data" not in reply.text, reply.text
    assert reply.text.rstrip().endswith(OFFER)


# --- A10: total estimado no resumo da passagem ------------------------------------------------


async def _handoff_after(*messages: str) -> dict[str, object]:
    chat = Chat()
    result = None
    for message in messages:
        result = await chat.say(message)
    assert result is not None and result.handoff is not None, result and result.text
    return result.handoff.summary


async def test_handoff_with_tour_date_and_people_has_the_estimated_total() -> None:
    summary = await _handoff_after(
        "Quero fazer canoagem dia 20/12 para 2 pessoas", "Quero reservar a canoagem"
    )
    estimate = str(summary["total_estimado"])
    assert "R$ 120,00 por pessoa" in estimate
    assert "2 pessoas: R$ 240,00" in estimate
    assert render.TOUR_ESTIMATE_CAVEAT in estimate
    assert f"total estimado {estimate}" in summary_text(summary)


async def test_handoff_without_people_has_no_total() -> None:
    summary = await _handoff_after("Quero falar com um atendente")
    assert "total_estimado" not in summary
    assert "total estimado" not in summary_text(summary)


def test_estimate_text_never_claims_a_confirmed_booking() -> None:
    text = render.TOUR_ESTIMATE_CAVEAT.lower()
    assert "consultor confirma" in text
    assert "confirmad" not in text and "garantid" not in text
