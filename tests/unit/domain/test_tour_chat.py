"""Conversa de turismo no motor real (FakeLLM), sem banco (D106).

O viajante pede um passeio; o código pergunta data e pessoas, busca no catálogo, monta a ficha
por template (valor por pessoa, total do grupo, aviso de disponibilidade e clima) e passa ao
consultor quando o viajante quer reservar. A IA nunca escreve valor, data ou código.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.catalog import TourCategory, TourPace
from app.domain.decision import Action, HandoffReason
from app.domain.modality import Modality
from app.domain.prompts import (
    TOUR_EXTRACTION_SYSTEM,
    TOUR_WRITER_SYSTEM,
    extraction_system,
    writer_input,
)
from app.domain.state import ConversationState
from app.importer.model import WorkbookData
from app.importer.pilot_kaya import build_pilot_catalog
from app.importer.tour_sample import build_tour_sample
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 14)
TOURS = (Modality.PASSEIO,)


class Chat:
    def __init__(self, build: Callable[[], WorkbookData] = build_tour_sample) -> None:
        data = build()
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
    assert "*Escuna Volta à Ilha*" in second.text and "(ILHA01)" not in second.text
    assert "Opções para 20/01/2027:" in second.text
    assert "💰 Valor: R$ 180,00 por pessoa · 3 pessoas: R$ 540,00" in second.text
    assert second.text.count(render.TOUR_LEGAL_NOTICE) == 1  # D125: nota única
    assert second.state.last_offered == ["ILHA01"]
    detail = await chat.say("1")  # a ficha completa traz o ponto de encontro e o código
    assert "📍 Ponto de encontro: Píer da Vila, Ilhabela" in detail.text
    assert "Ref.: ILHA01" in detail.text


async def test_booking_request_goes_to_consultant_not_visit_agenda() -> None:
    chat = Chat()
    await chat.say("Passeio em Paraty dia 10/02 para 4 pessoas")
    booked = await chat.say("Quero reservar o primeiro")
    assert booked.handoff is not None and booked.decision is not None
    assert booked.decision.reason is HandoffReason.CHOOSE
    assert booked.decision.property_code == "PTY02"  # o mais barato vem primeiro
    assert "equipe da Agência Demo" in booked.text and "corretor" not in booked.text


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
    # PR 4 (emenda à D108/D115): valor por pessoa na lista; total do grupo só com data e pessoas.
    assert len(kinds.tour_codes) == 8 and "por pessoa" in kinds.text
    assert "pessoas: R$" not in kinds.text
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
    assert "Crianças:" not in result.text  # D125: lista enxuta; o dado fica na ficha
    number, shown = next(
        (n, o.property) for n, o in enumerate(result.tours.offers, 1) if o.property.children_info
    )
    detail = await chat.say(str(number))
    assert f"Crianças: {shown.children_info}" in detail.text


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


async def test_light_profile_said_before_orders_the_search() -> None:
    """D109: "qual o mais tranquilo?" e depois data e pessoas: a busca não abre com a trilha
    difícil mais barata (Torre 47), e diz por que começou pelos mais fáceis."""
    chat = Chat(build_pilot_catalog)
    await chat.say("Qual é o passeio mais tranquilo?")
    assert chat.state.slots.tour_pace is TourPace.LEVE
    found = await chat.say("Somos 4 pessoas, dia 20/12")
    assert found.tours is not None
    offered = [o.property.code for o in found.tours.offers]
    assert "KAYA07" not in offered
    assert offered == ["KAYA01", "KAYA02", "KAYA05"]
    assert render.TOUR_PACE_NOTE[TourPace.LEVE] in found.text
    assert found.search_query is not None and found.search_query["pace"] == "leve"


async def test_without_profile_the_cheapest_comes_first() -> None:
    chat = Chat(build_pilot_catalog)
    found = await chat.say("Quero um passeio dia 20/12 para 4 pessoas")
    assert found.tours is not None and found.tours.offers[0].property.code == "KAYA07"
    assert "Pelo que você contou" not in found.text


async def test_prepared_profile_puts_hard_trails_first() -> None:
    chat = Chat(build_pilot_catalog)
    found = await chat.say("Queremos desafio, temos preparo. Dia 20/12, 2 pessoas")
    assert found.tours is not None
    levels = {o.property.code for o in found.tours.offers}
    assert levels == {"KAYA04", "KAYA06", "KAYA07"}


async def test_profile_is_not_kept_for_property_agencies() -> None:
    chat = Chat()
    chat_ctx_modalities = (Modality.TEMPORADA,)
    ctx = TurnContext(
        today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=chat.state, history=[],
        new_text="Algo mais leve, com crianças", catalog=chat.catalog, data_fresh=True,
        modalities=chat_ctx_modalities,
    )  # fmt: skip
    result = await chat.engine.run(ctx)
    assert result.state.slots.tour_pace is None


# --- Grupo fechado e lista de interesse (D109) -------------------------------------------------


async def test_closed_group_collects_and_goes_straight_to_the_consultant() -> None:
    chat = Chat(build_pilot_catalog)
    first = await chat.say("Sou de uma agência e quero levar um grupo para a Trilha d'Água")
    assert first.decision is not None and first.decision.action is Action.ASK
    assert first.tours is None and "R$" not in first.text
    assert "nome da agência ou do grupo" in first.text
    await chat.say("Agência Mar Azul")
    await chat.say("dia 10/01")
    done = await chat.say("25 pessoas")
    assert done.handoff is not None and done.decision is not None
    assert done.decision.reason is HandoffReason.GROUP
    assert done.handoff.summary["casa_escolhida"] == "KAYA02"
    assert "Agência Mar Azul" in done.handoff.summary["observacao"]
    assert done.handoff.summary["pedido"]["guests"] == 25
    assert done.handoff.summary["pedido"]["check_in"] == "2027-01-10"
    assert done.state.group is None


async def test_group_name_is_not_sent_to_the_llm() -> None:
    chat = Chat(build_pilot_catalog)
    await chat.say("Grupo fechado da empresa para a canoagem")
    calls = len(chat.llm.calls)
    await chat.say("Transportes Fictícios Ltda")
    assert len(chat.llm.calls) == calls


async def test_interest_list_for_someone_alone() -> None:
    chat = Chat(build_pilot_catalog)
    await chat.say("Vou sozinha, vocês têm algum grupo pra eu entrar?")
    await chat.say("qualquer um")
    done = await chat.say("flexível")  # "vou sozinha" já disse que é 1 pessoa
    assert done.decision is not None and done.decision.reason is HandoffReason.GROUP_INTEREST
    assert "Nada fica reservado" in done.text


async def test_asking_for_a_person_mid_triage_hands_off_with_what_was_noted() -> None:
    chat = Chat(build_pilot_catalog)
    await chat.say("Grupo da escola, 40 alunos, canoagem")
    done = await chat.say("Quero falar com um atendente")
    assert done.decision is not None and done.decision.reason is HandoffReason.GROUP
    assert done.handoff is not None and "40" in done.handoff.summary["observacao"]


async def test_complaint_about_a_group_is_not_triaged() -> None:
    chat = Chat(build_pilot_catalog)
    result = await chat.say("Quero reclamar, o guia do nosso grupo fechado atrasou")
    assert chat.state.group is None
    assert result.decision is None or result.decision.reason is not HandoffReason.GROUP


async def test_group_triage_is_only_for_tour_agencies() -> None:
    chat = Chat()
    ctx = TurnContext(
        today=TODAY, tenant_name="X", assistant_name="Lia", tone="formal",
        privacy_url="https://x/p", first_response=False, state=chat.state, history=[],
        new_text="Grupo fechado de 30 pessoas", catalog=chat.catalog, data_fresh=True,
        modalities=(Modality.TEMPORADA,),
    )  # fmt: skip
    result = await chat.engine.run(ctx)
    assert result.state.group is None


async def test_booking_by_name_of_a_tour_already_offered() -> None:
    """O passeio citado pelo nome já estava na lista: vira a escolha (bug do D108, achado no
    teste ponta a ponta do Telegram)."""
    chat = Chat(build_pilot_catalog)
    await chat.say("Qual é o mais tranquilo?")
    found = await chat.say("Somos 4 pessoas, dia 20/12")
    assert found.tours is not None and "KAYA05" in [o.property.code for o in found.tours.offers]
    booked = await chat.say("Quero reservar a canoagem")
    assert booked.decision is not None and booked.decision.property_code == "KAYA05"
    assert booked.handoff is not None and booked.handoff.summary["casa_escolhida"] == "KAYA05"


async def test_test_drive_handoff_says_it_is_simulated_and_lets_the_visitor_go_on() -> None:
    """PR 4: no `/demo/<token>` a passagem é simulada. A resposta diz isso (sem fingir que um
    consultor assumiu) e a conversa segue buscando passeios normalmente."""
    chat = Chat()
    ctx: dict[str, Any] = {
        "today": TODAY, "tenant_name": "Agência Demo", "assistant_name": "Lia",
        "tone": "formal", "privacy_url": "https://x/p", "first_response": False, "history": [],
        "catalog": chat.catalog, "data_fresh": True, "modalities": TOURS, "test_drive": True,
    }  # fmt: skip
    handoff = await chat.engine.run(
        TurnContext(state=chat.state, new_text="quero falar com um consultor", **ctx)
    )
    assert handoff.handoff is not None and handoff.text.endswith(render.TEST_DRIVE_HANDOFF_NOTE)
    more = await chat.engine.run(
        TurnContext(state=handoff.state, new_text="trilha em Ubatuba dia 10/02 para 2", **ctx)
    )
    assert more.handoff is None and more.tours is not None and more.tours.offers


async def test_real_handoff_has_no_test_drive_note() -> None:
    chat = Chat()
    result = await chat.say("quero falar com um consultor")
    assert result.handoff is not None and render.TEST_DRIVE_HANDOFF_NOTE not in result.text
