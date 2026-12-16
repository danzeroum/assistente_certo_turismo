"""Navegação híbrida no motor real (FakeLLM, sem banco; PR 4): a cascata humano → pergunta de
dado → escolha de menu → conversa livre, o mesmo leitor para listas do menu e da conversa, e os
resets por evento e por tempo."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import structlog

from app.adapters.fake_llm import FakeLLM
from app.domain import tour_menu
from app.domain.modality import Modality
from app.domain.state import ConversationState, ExpectedInput
from app.importer.pilot_kaya import build_pilot_catalog
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 15)
NOON = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)


class Chat:
    def __init__(self) -> None:
        data = build_pilot_catalog()
        self.catalog = Catalog("0" * 64, data.properties, data.rates, data.blocks, data.rules)
        self.engine, self.state = ConversationEngine(FakeLLM()), ConversationState()
        self.now, self.first = NOON, True

    async def say(self, text: str, *, minutes: int = 1) -> TurnResult:
        self.now += timedelta(minutes=minutes)
        ctx = TurnContext(
            today=TODAY, tenant_name="Kaya", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=self.first, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=(Modality.PASSEIO,),
            now=self.now,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state, self.first = result.state, False
        return result


async def test_cold_entry_shows_root_with_privacy_notice_and_chips() -> None:
    chat = Chat()
    root = await chat.say("Oi")
    assert "Aviso de privacidade" in root.text and tour_menu.ROOT_WELCOME in root.text
    assert [c.send for c in root.options] == ["1", "2", "3", "4"]
    assert root.state.expected_input is ExpectedInput.MENU_CHOICE
    assert root.state.menu_screen == "root"


async def test_warm_entry_answers_directly_with_a_discreet_menu_chip() -> None:
    chat = Chat()
    warm = await chat.say("Quero fazer um passeio de barco")
    assert tour_menu.ROOT_WELCOME not in warm.text and tour_menu.MENU_HINT in warm.text
    assert warm.options == (tour_menu.MENU_CHIP,)
    later = await chat.say("tem trilha leve?")
    assert tour_menu.MENU_HINT not in later.text  # o menu não se repete sozinho


async def test_menu_route_from_root_to_detail_quote_and_booking() -> None:
    chat = Chat()
    await chat.say("Bom dia")
    listed = await chat.say("1")
    assert listed.state.menu_screen == "catalog" and "R$ 120,00 por pessoa" in listed.text
    assert "pessoas: R$" not in listed.text
    canoe = next(o for o in listed.state.last_offered_options if o.value == "KAYA05")
    detail = await chat.say(str(canoe.number))
    assert detail.state.menu_screen == "detail" and detail.tour_codes == ("KAYA05",)
    assert "💰 Valor: R$ 120,00 por pessoa" in detail.text and "✅ Incluso:" in detail.text
    assert "Ref.: KAYA05" in detail.text
    assert detail.state.active_listing_code == "KAYA05"
    ask = await chat.say("1")  # calcular data e pessoas
    assert ask.text == tour_menu.TRIP_QUESTION and not ask.state.last_offered_options
    assert ask.state.expected_input is ExpectedInput.TOUR_TRIP
    quoted = await chat.say("dia 20/12, 3 pessoas")
    assert "Para 20/12/2026:" in quoted.text and "3 pessoas: R$ 360,00" in quoted.text
    assert quoted.tours is not None and quoted.state.menu_screen == "detail"
    booked = await chat.say("2")  # quero reservar
    assert booked.handoff is not None and booked.handoff.summary["casa_escolhida"] == "KAYA05"
    assert not booked.state.last_offered_options and booked.state.expected_input is None


async def test_slot_question_wins_over_the_menu_so_a_digit_is_people() -> None:
    chat = Chat()
    await chat.say("Oi")
    ask = await chat.say("3")  # ver passeios por data e pessoas
    assert ask.text == tour_menu.TRIP_QUESTION and ask.state.expected_input is None
    answer = await chat.say("dia 20/12")
    assert answer.state.slots.check_in == date(2026, 12, 20)
    people = await chat.say("2")  # pergunta de dado aberta: "2" não é escolha de menu
    assert people.menu_choice is None and people.state.menu_screen is None


async def test_conversational_search_list_binds_numbers_to_the_same_resolver() -> None:
    chat = Chat()
    found = await chat.say("Quero uma trilha dia 20/12 para 2 pessoas")
    assert found.tours is not None and found.state.menu_screen == "list"
    codes = [o.property.code for o in found.tours.offers]
    assert [o.value for o in found.state.last_offered_options] == codes
    assert [c.send for c in found.options] == [str(n) for n in range(1, len(codes) + 1)]
    second = await chat.say("a segunda")
    assert second.tour_codes == (codes[1],) and "2 pessoas: R$" in second.text


async def test_free_text_with_open_options_goes_to_the_conversation() -> None:
    chat = Chat()
    await chat.say("Oi")
    free = await chat.say("é minha primeira vez fazendo trilha")
    assert free.menu_choice is None and free.state.menu_screen != "detail"
    weekday = await chat.say("na segunda-feira")
    assert weekday.menu_choice is None


async def test_invalid_number_shows_the_options_again() -> None:
    chat = Chat()
    await chat.say("Oi")
    wrong = await chat.say("7")
    assert wrong.menu_fallback and wrong.text.startswith(tour_menu.INVALID_CHOICE)
    assert wrong.state.expected_input is ExpectedInput.MENU_CHOICE


async def test_old_number_is_never_executed_after_idle_time() -> None:
    chat = Chat()
    await chat.say("Oi")
    await chat.say("1")
    late = await chat.say("2", minutes=90)
    assert late.text.startswith(tour_menu.EXPIRED_NOTICE) and late.state.menu_screen == "root"
    assert late.menu_choice is None


async def test_menu_and_back_always_escape() -> None:
    chat = Chat()
    await chat.say("Quero uma trilha dia 20/12 para 2 pessoas")
    back = await chat.say("menu")
    assert back.state.menu_screen == "root" and tour_menu.ROOT_AGAIN in back.text
    await chat.say("1")
    await chat.say("1")
    again = await chat.say("voltar")
    assert again.state.menu_screen == "root"


async def test_human_option_hands_off_and_clears_the_options() -> None:
    chat = Chat()
    await chat.say("Oi")
    human = await chat.say("4")
    assert human.handoff is not None and not human.state.last_offered_options
    after = await chat.say("1")  # sem opções abertas, "1" não executa menu nenhum
    assert after.menu_choice is None


async def test_menu_telemetry_goes_to_structured_logs_without_text() -> None:
    """PR 4: quatro eventos de log, só com tela, número e categoria (nunca o texto do cliente)."""
    chat = Chat()
    with structlog.testing.capture_logs() as logs:
        await chat.say("Oi")
        await chat.say("a segunda")
        await chat.say("é minha primeira vez fazendo trilha")
        await chat.say("menu")
        await chat.say("2", minutes=90)
    events = [e for e in logs if str(e["event"]).startswith("menu_")]
    names = [e["event"] for e in events]
    assert names[:2] == ["menu_rendered", "menu_selected"]
    assert {"menu_escaped_to_llm", "menu_expired_reprompt"} <= set(names)
    selected = next(e for e in events if e["event"] == "menu_selected")
    assert selected["tela"] == "root" and selected["numero"] == 2 and selected["via"] == "ordinal"
    for event in events:
        assert "primeira vez" not in str(event)
