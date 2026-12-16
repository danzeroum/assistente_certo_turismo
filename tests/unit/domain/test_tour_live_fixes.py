"""PR 6c: três falhas do teste ao vivo no `/demo/` depois do PR 6/6b.

As extrações abaixo repetem o que a Maritaca devolveu ao vivo (a IA erra a posição e o
FakeLLM não reproduziria): a correção é do código, não depende da IA acertar.

1. Na ficha de um passeio, "dê detalhes do passeio da aldeia indígena" abre a ficha da Aldeia
   (a IA mandou `refers_to: "2"`, que na ficha é "Quero reservar"); "refaça a busca" volta à
   lista, sem repetir a ficha antiga. Nome que casa com dois passeios mostra só esses dois.
2. "[15/12 10:32] Maria: quero fazer a trilha da torre 47 dia 22/12 pra 2 pessoas" mostra a
   ficha com a data e o total do grupo antes da passagem, com a estimativa (A10) no resumo do
   consultor, dentro e fora do horário de atendimento.
3. "É minha primeira vez fazendo trilha": os mais leves com o valor por pessoa (D118) e o
   fechamento "Para ver o total do grupo…".
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMResponse
from app.domain import render
from app.domain.prompts import EXTRACTION_SCHEMA
from app.domain.state import ConversationState
from app.domain.tour_menu import SAME_NAME_INTRO
from app.domain.tour_routes import asks_new_search
from app.domain.tour_topics import ASK_DATE, ASK_DATE_TOTAL
from app.importer.pilot_kaya import build_pilot_catalog
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult
from tests.unit.domain.test_tour_phase2a import NOON, TODAY, TOURS

KAYA = {p.code: p for p in build_pilot_catalog().properties}
FORWARDED = "[15/12 10:32] Maria: quero fazer a trilha da torre 47 dia 22/12 pra 2 pessoas"
TOTAL = "💰 Valor: R$ 80,00 por pessoa · 2 pessoas: R$ 160,00"


def extraction(
    intent: str, *, refers_to: str | None = None, attribute: str | None = None, **slots: Any
) -> dict[str, Any]:
    """Saída da IA como a Maritaca mandou ao vivo (esquema completo)."""
    base: dict[str, Any] = {
        "check_in": None, "check_out": None, "guests": None, "budget_max_brl": None,
        "neighborhood": None, "required": [], "modality": "passeio", "property_type": None,
        "bedrooms_min": None, "sort_order": None, "tour_category": None,
    }  # fmt: skip
    return {
        "intent": intent, "slots_update": {**base, **slots}, "refers_to": refers_to,
        "attribute_asked": attribute,
    }  # fmt: skip


class ReplayLLM(FakeLLM):
    """Devolve a extração gravada para a mensagem (quando há); o resto fica com o FakeLLM."""

    def __init__(self, replies: dict[str, dict[str, Any]]) -> None:
        super().__init__()
        self.replies = replies
        self.current = ""

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> LLMResponse:
        response = await super().complete_json(
            system=system, user=user, schema=schema, max_tokens=max_tokens
        )
        if schema is EXTRACTION_SCHEMA and self.current in self.replies:
            body = json.dumps(self.replies[self.current], ensure_ascii=False)
            return LLMResponse(text=body, model=response.model)
        return response


class LiveChat:
    """Conversa da Kaya com as extrações do teste ao vivo; `brokers_back` = fora do horário."""

    def __init__(
        self, replies: dict[str, dict[str, Any]] | None = None, brokers_back: str | None = None
    ) -> None:
        data = build_pilot_catalog()
        self.catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks, data.rules)
        self.llm = ReplayLLM(replies or {})
        self.engine, self.state = ConversationEngine(self.llm), ConversationState()
        self.now, self.first, self.brokers_back = NOON, True, brokers_back

    async def say(self, text: str) -> TurnResult:
        self.now += timedelta(minutes=1)
        self.llm.current = text
        ctx = TurnContext(
            today=TODAY, tenant_name="Kaya", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=self.first, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=TOURS, now=self.now,
            brokers_back=self.brokers_back,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state, self.first = result.state, False
        return result


async def _on_detail(chat: LiveChat, number: str = "1") -> TurnResult:
    """Menu → todos os passeios → ficha do passeio `number` (1 = Trilha d'Água)."""
    await chat.say("oi")
    await chat.say("1")
    return await chat.say(number)


# --- 1. Ficha de outro passeio pelo nome e "refaça a busca" -----------------------------------

ALDEIA = "de detalhes do passeio da aldeia indigena"
ALDEIA_AS_LIVE = extraction(
    "ask_attribute", refers_to="2", attribute="detalhes do passeio", tour_category="cultural"
)


async def test_detail_of_another_tour_by_name_opens_its_detail() -> None:
    chat = LiveChat({ALDEIA: ALDEIA_AS_LIVE})
    detail = await _on_detail(chat)
    assert detail.text.startswith("*Trilha d'Água*")
    result = await chat.say(ALDEIA)
    assert result.text.startswith("*Aldeia Indígena do Rio Silveira*"), result.text
    assert render.UNKNOWN_REFERENCE not in result.text
    assert "Ref.: KAYA03" in result.text and "Ref.: KAYA02" not in result.text
    assert result.state.active_listing_code == "KAYA03"


@pytest.mark.parametrize(
    ("text", "code"),
    [("me fala da canoagem", "KAYA05"), ("detalhes da torre 47", "KAYA07")],
)
async def test_other_names_from_a_detail_open_the_right_tour(text: str, code: str) -> None:
    chat = LiveChat({text: extraction("ask_attribute", refers_to="2", attribute="detalhes")})
    await _on_detail(chat)
    result = await chat.say(text)
    assert f"*{KAYA[code].title}*" in result.text and f"Ref.: {code}" in result.text
    assert result.state.active_listing_code == code


async def test_redo_search_after_a_missed_reference_lists_tours_not_the_old_detail() -> None:
    # A IA mandou uma posição que não existe na ficha (antes do PR 6c, mesmo com o nome).
    missed = "quero saber daquela outra"
    redo = "refaça a busca"
    chat = LiveChat({missed: extraction("ask_attribute", refers_to="5"), redo: ALDEIA_AS_LIVE})
    await _on_detail(chat)
    not_found = await chat.say(missed)
    assert render.UNKNOWN_REFERENCE in not_found.text
    result = await chat.say(redo)
    assert result.telemetry_intent == "new_search"
    assert "Estes são os nossos passeios" in result.text
    assert "Sobre a experiência" not in result.text and "Ref.:" not in result.text
    assert result.state.active_listing_code is None
    pick = await chat.say("3")  # a lista vale: o 3º é a canoagem
    assert pick.text.startswith("*Canoagem no Rio Jaguareguava*")


@pytest.mark.parametrize(
    "text", ["refaça a busca", "Refaz a pesquisa", "nova busca", "procura de novo"]
)
def test_redo_search_phrases(text: str) -> None:
    assert asks_new_search(text)


@pytest.mark.parametrize(
    "text", ["refaça a busca pra dia 20/01 com 3 pessoas", "a busca foi boa", "nova trilha?"]
)
def test_redo_search_with_trip_data_or_other_text_is_not_the_route(text: str) -> None:
    assert not asks_new_search(text)


async def test_name_shared_by_two_tours_lists_just_those() -> None:
    text = "quero saber mais da cachoeira do elefante"
    chat = LiveChat({text: extraction("ask_attribute", refers_to="2", attribute="detalhes")})
    await _on_detail(chat)
    result = await chat.say(text)
    assert result.telemetry_intent == "same_name_tours"
    assert result.text.startswith(SAME_NAME_INTRO)
    assert "1. *Cachoeira do Elefante (3 km ida e volta)*" in result.text
    assert "2. *Cachoeira do Elefante (10 km)*" in result.text
    assert "Trilha d'Água" not in result.text
    pick = await chat.say("2")
    assert pick.text.startswith("*Cachoeira do Elefante (10 km)*")


# --- 2. Cotação com data e pessoas antes da passagem (A10) ------------------------------------

FORWARDED_AS_LIVE = extraction(
    "choose", refers_to="2", check_in="2026-12-22", guests=2, tour_category="trilha"
)


@pytest.mark.parametrize("brokers_back", [None, "amanhã às 8h"], ids=["no_horario", "fora"])
@pytest.mark.parametrize("start", ["1", "7"], ids=["na_ficha_de_outro", "na_ficha_dela"])
async def test_choice_with_date_and_people_shows_the_group_total_before_handoff(
    brokers_back: str | None, start: str
) -> None:
    chat = LiveChat({FORWARDED: FORWARDED_AS_LIVE}, brokers_back=brokers_back)
    await _on_detail(chat, start)
    result = await chat.say(FORWARDED)
    assert result.handoff is not None
    assert result.text.startswith("Para 22/12/2026:\n\n*Trilha da Torre 47*"), result.text
    assert TOTAL in result.text and "Ref.: KAYA07" in result.text
    assert result.text.count(render.TOUR_LEGAL_NOTICE) == 1
    assert result.handoff.summary["total_estimado"].startswith(
        "R$ 80,00 por pessoa · 2 pessoas: R$ 160,00"
    )
    assert result.tours is not None and result.tours.offers[0].total_cents == 16000
    if brokers_back:
        assert brokers_back in result.text


async def test_choice_without_people_keeps_the_plain_detail() -> None:
    text = "quero fazer a trilha da torre 47"
    chat = LiveChat({text: extraction("choose", refers_to="2")})
    await _on_detail(chat)
    result = await chat.say(text)
    assert result.handoff is not None
    assert "💰 Valor: R$ 80,00 por pessoa\n" in result.text
    assert "2 pessoas" not in result.text and "total_estimado" not in result.handoff.summary


# --- 3. Paridade D118 na lista dos mais leves -------------------------------------------------


async def test_first_time_on_a_trail_lists_the_lightest_with_unit_prices() -> None:
    result = await LiveChat().say("é minha primeira vez fazendo trilha")
    assert "Os de nível mais leve são:" in result.text
    for code in ("KAYA02", "KAYA03", "KAYA05"):
        line = next(x for x in result.text.splitlines() if f"*{KAYA[code].title}*" in x)
        assert line.endswith(" por pessoa"), line
    assert ASK_DATE_TOTAL in result.text and ASK_DATE not in result.text
