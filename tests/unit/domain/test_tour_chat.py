"""Conversa de turismo no motor real (FakeLLM), sem banco (D106).

O viajante pede um passeio; o código pergunta data e pessoas, busca no catálogo, monta a ficha
por template (valor por pessoa, total do grupo, aviso de disponibilidade e clima) e passa ao
consultor quando o viajante quer reservar. A IA nunca escreve valor, data ou código.
"""

from __future__ import annotations

from datetime import date

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.catalog import TourCategory
from app.domain.decision import Action, HandoffReason
from app.domain.modality import Modality
from app.domain.prompts import (
    TOUR_EXTRACTION_SYSTEM,
    TOUR_WRITER_SYSTEM,
    extraction_system,
    writer_input,
)
from app.domain.state import ConversationState
from app.importer.tour_sample import build_tour_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 14)
TOURS = (Modality.PASSEIO,)


class Chat:
    def __init__(self) -> None:
        data = build_tour_sample()
        self.catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks, data.rules)
        self.llm = FakeLLM()
        self.engine, self.state = ConversationEngine(self.llm), ConversationState()

    async def say(self, text: str) -> TurnResult:
        ctx = TurnContext(
            today=TODAY, tenant_name="Agência Demo", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=False, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=TOURS,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state = result.state
        return result


def test_tour_agency_uses_tourism_prompts() -> None:
    assert extraction_system(TOURS) is TOUR_EXTRACTION_SYSTEM
    assert "imobiliária (aluguel" in extraction_system((Modality.TEMPORADA,))
    assert "consultor" in TOUR_WRITER_SYSTEM and "imóveis" in TOUR_WRITER_SYSTEM


async def test_asks_date_and_people_then_shows_tour_cards() -> None:
    chat = Chat()
    first = await chat.say("Quero fazer um passeio de barco em Ilhabela")
    assert first.decision is not None and first.decision.action is Action.ASK
    assert first.text == render.TOUR_QUESTIONS["both"]
    second = await chat.say("dia 20/01, somos 2 adultos e 1 criança")
    assert second.decision is not None and second.decision.action is Action.SEARCH
    assert second.tours is not None
    assert [o.property.code for o in second.tours.offers] == ["ILHA01"]
    assert "*Escuna Volta à Ilha* (ILHA01)" in second.text
    assert "Opções para 20/01/2027:" in second.text
    assert "Valor: R$ 180,00 por pessoa · 3 pessoas: R$ 540,00" in second.text
    assert "Ponto de encontro: Píer da Vila, Ilhabela" in second.text
    assert render.TOUR_CONDITIONS in second.text
    assert render.TOUR_LEGAL_NOTICE in second.text
    assert second.state.last_offered == ["ILHA01"]


async def test_booking_request_goes_to_consultant_not_visit_agenda() -> None:
    chat = Chat()
    await chat.say("Passeio em Paraty dia 10/02 para 4 pessoas")
    booked = await chat.say("Quero reservar o primeiro")
    assert booked.handoff is not None and booked.decision is not None
    assert booked.decision.reason is HandoffReason.CHOOSE
    assert booked.decision.property_code == "PTY02"  # o mais barato vem primeiro
    assert "consultor" in booked.text and "corretor" not in booked.text


async def test_group_bigger_than_seats_is_not_offered() -> None:
    chat = Chat()
    result = await chat.say("Passeio de lancha em Paraty dia 10/02 para 9 pessoas")
    assert result.tours is not None and result.tours.offers == ()
    assert result.text == render.TOUR_NO_RESULTS


async def test_past_date_is_asked_again() -> None:
    chat = Chat()
    result = await chat.say("trilha em Ubatuba dia 01/01/2026 para 2 pessoas")
    assert result.decision is not None and result.decision.past_dates
    assert result.text == render.TOUR_PAST_DATE


async def test_custom_itinerary_goes_to_consultant() -> None:
    chat = Chat()
    result = await chat.say("Vocês montam um roteiro personalizado de 5 dias para a família?")
    assert result.handoff is not None
    assert result.decision is not None and result.decision.reason is HandoffReason.HUMAN


def test_writer_input_for_tours_has_no_prices_dates_or_codes() -> None:
    prompt = writer_input(
        tone="formal", options=3, flags=["acima_do_orcamento"], over_budget=True,
        data_stale=False, modality="passeio", kind=render.TOUR_KIND,
    )  # fmt: skip
    assert not any(ch.isdigit() for ch in prompt)
    assert "ILHA" not in prompt and "passeios" in prompt


# --- Perguntas sobre os passeios (D108) -------------------------------------------------------


async def test_questions_before_booking_are_answered_from_the_catalog() -> None:
    chat = Chat()
    kinds = await chat.say("Que tipo de passeio vocês têm?")
    assert kinds.decision is not None and kinds.decision.action is Action.ANSWER_TOUR
    assert len(kinds.tour_codes) == 8 and "R$" not in kinds.text
    light = await chat.say("Somos 4, qual o mais leve?")
    assert light.tour_codes == ("ILHA01", "PTY01", "PTY02")
    assert light.state.slots.guests == 4 and light.state.clarification_attempts == 0
    kids = await chat.say("E a trilha da cachoeira escondida, criança pode?")  # não é LGPD
    assert kids.decision is not None and kids.decision.attribute == "criancas"
    assert "A partir de 10 anos" in kids.text and kids.state.active_listing_code == "ILHA02"
    booked = await chat.say("Quero reservar esse")
    assert booked.handoff is not None and booked.decision is not None
    assert booked.decision.property_code == "ILHA02"


async def test_search_after_questions_keeps_people_but_not_the_asked_type() -> None:
    chat = Chat()
    await chat.say("E a trilha da cachoeira escondida, como é?")
    result = await chat.say("Somos 4, dia 10/01")
    assert result.tours is not None and len(result.tours.offers) == 3
    assert {o.property.tour_category for o in result.tours.offers} != {TourCategory.TRILHA}
    assert "Crianças: A partir de 10 anos" in result.text  # a ficha mostra o dado da agência


async def test_booking_by_name_marks_the_chosen_tour() -> None:
    chat = Chat()
    booked = await chat.say("Quero reservar o mergulho de snorkel")
    assert booked.handoff is not None and booked.decision is not None
    assert booked.decision.reason is HandoffReason.CHOOSE
    assert booked.decision.property_code == "UBA01"


async def test_request_for_consultant_is_not_answered_as_a_topic() -> None:
    chat = Chat()
    result = await chat.say("Quero falar com um consultor sobre passeio com criança")
    assert result.handoff is not None and result.decision is not None
    assert result.decision.reason is HandoffReason.HUMAN


async def test_topics_are_only_for_tour_agencies() -> None:
    chat = Chat()
    ctx = TurnContext(
        today=TODAY, tenant_name="Imobiliária", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=ConversationState(), history=[],
        new_text="Qual é o mais leve?", catalog=chat.catalog, data_fresh=True,
        modalities=(Modality.TEMPORADA, Modality.PASSEIO),
    )  # fmt: skip
    result = await chat.engine.run(ctx)
    assert result.decision is None or result.decision.action is not Action.ANSWER_TOUR
