"""PR 5, fase 2a: achados determinísticos da massa Kaya.

- A6: "temporada" numa agência de passeios é época do ano, não aluguel.
- A9: a tela de catálogo do menu registra os passeios mostrados.
- A7: o carimbo de mensagem colada do WhatsApp não vira a data do passeio.
- A4: feriado de vários dias faz a pergunta "qual dia"; feriado de um dia vale o dia. Os dois
  levam o aviso de que a equipe confirma disponibilidade e valores em feriado.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from app.domain.decision import Action, decide
from app.domain.extraction import Extraction, IntentKind, SlotsUpdate
from app.domain.holidays import date_range_from_text
from app.domain.modality import Modality
from app.domain.state import ConversationState
from app.domain.tour_dates import tour_holiday, without_forward_stamps
from app.importer.pilot_kaya import build_pilot_catalog
from app.workers.engine import Catalog, ConversationEngine, TurnContext, TurnResult

TODAY = date(2026, 12, 15)
NOON = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)
TOURS = (Modality.PASSEIO,)
_RENTAL_WORDS = ("aluguel", "imóve", "imove", "locação", "compra")


class Chat:
    def __init__(self, rules: dict[str, str] | None = None) -> None:
        data = build_pilot_catalog()
        self.catalog = Catalog(
            "0" * 64, data.properties, data.rates, data.blocks, rules or data.rules
        )
        self.engine, self.state = ConversationEngine(FakeLLM()), ConversationState()
        self.now, self.first = NOON, True

    async def say(self, text: str) -> TurnResult:
        self.now += timedelta(minutes=1)
        ctx = TurnContext(
            today=TODAY, tenant_name="Kaya", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=self.first, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=TOURS, now=self.now,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state, self.first = result.state, False
        return result


# --- A6: "temporada" -------------------------------------------------------------------------


def test_season_word_in_tour_agency_is_not_a_rental_request() -> None:
    extraction = Extraction(
        intent=IntentKind.SEARCH, slots_update=SlotsUpdate(modality=Modality.TEMPORADA)
    )
    decision = decide(extraction, ConversationState(), today=TODAY, enabled=TOURS)
    assert decision.action is not Action.UNSUPPORTED_MODALITY
    assert decision.state.slots.modality is Modality.PASSEIO


def test_rental_agency_still_refuses_unsupported_modality() -> None:
    extraction = Extraction(
        intent=IntentKind.SEARCH, slots_update=SlotsUpdate(modality=Modality.VENDA)
    )
    decision = decide(extraction, ConversationState(), today=TODAY)
    assert decision.action is Action.UNSUPPORTED_MODALITY


def test_unsupported_modality_text_for_tour_agency_has_no_real_estate_words() -> None:
    for requested in (Modality.TEMPORADA, Modality.LOCACAO_ANUAL, Modality.VENDA):
        text = render.unsupported_modality(requested, TOURS).lower()
        assert "passeios" in text
        assert not any(word in text for word in _RENTAL_WORDS), text


async def test_off_season_price_question_never_mentions_rental() -> None:
    reply = await Chat().say("Preço baixa fora da temporada?")
    assert not any(word in reply.text.lower() for word in _RENTAL_WORDS), reply.text


# --- A9: rastreio da tela de catálogo --------------------------------------------------------


async def test_catalog_screen_records_the_tours_whose_prices_it_shows() -> None:
    chat = Chat()
    await chat.say("Oi")
    listed = await chat.say("1")
    assert listed.state.menu_screen == "catalog"
    shown = [o.value for o in listed.state.last_offered_options if o.kind == "tour"]
    assert listed.tour_codes == tuple(shown) and len(shown) == 7


async def test_root_screen_cites_no_tour() -> None:
    root = await Chat().say("Oi")
    assert root.tour_codes == ()


# --- A7: mensagem colada / encaminhada -------------------------------------------------------


@pytest.mark.parametrize(
    "pasted",
    [
        "[15/12 10:32] Maria: Quero fazer a trilha dia 20/12",
        "[15/12/2026, 10:32] Maria Souza: Quero fazer a trilha dia 20/12",
        "[15/12/2026, 10:32:05] +55 11 99999-0000: Quero fazer a trilha dia 20/12",
        "Encaminhada\n[15/12 10:32] Maria: Quero fazer a trilha dia 20/12",
    ],
)
def test_forward_stamp_is_removed(pasted: str) -> None:
    assert without_forward_stamps(pasted) == "Quero fazer a trilha dia 20/12"


def test_text_without_stamp_is_untouched() -> None:
    plain = "Dia 20/12 às 10:30, [com] 3 pessoas: pode ser?"
    assert without_forward_stamps(plain) == plain


async def test_forwarded_message_keeps_the_trip_date_not_the_stamp() -> None:
    reply = await Chat().say(
        "[15/12 10:32] Maria: Encaminhada\nQuero fazer a trilha da torre dia 20/12 para 3 pessoas"
    )
    assert reply.state.slots.check_in == date(2026, 12, 20)
    assert "15/12/2026" not in reply.text


# --- A4: feriados ----------------------------------------------------------------------------


def test_multi_day_holidays_have_no_day() -> None:
    carnival = tour_holiday("Aberto no feriadão de Carnaval?", TODAY)
    assert carnival is not None and carnival.day is None
    assert carnival.label == "do Carnaval" and carnival.first == date(2027, 2, 5)
    new_year = tour_holiday("Preço muda em Réveillon?", TODAY)
    assert new_year is not None and new_year.day is None


@pytest.mark.parametrize(
    ("text", "day"),
    [
        ("Véspera de Ano Novo tem saída?", date(2026, 12, 31)),
        ("véspera de natal", date(2026, 12, 24)),
        ("No Natal vocês saem?", date(2026, 12, 25)),
        ("E no Tiradentes?", date(2027, 4, 21)),
    ],
)
def test_single_day_holidays_resolve_to_that_day(text: str, day: date) -> None:
    holiday = tour_holiday(text, TODAY)
    assert holiday is not None and holiday.day == day


def test_written_date_wins_over_holiday_name() -> None:
    assert tour_holiday("No Carnaval, dia 06/02", TODAY) is None
    assert tour_holiday("Quero uma trilha para 3 pessoas", TODAY) is None


def test_common_word_work_is_not_labor_day() -> None:
    # "trabalho" sozinho virava 01/05 (também no aluguel): só "Dia do Trabalho" é o feriado.
    assert date_range_from_text("tenho trabalho cedo", TODAY).check_in is None
    labor = date_range_from_text("no dia do trabalho", TODAY).check_in
    assert labor == date(2027, 5, 1)


async def test_carnival_asks_which_day_with_team_confirmation() -> None:
    reply = await Chat().say("Aberto no feriadão de Carnaval? Somos 4 pessoas")
    assert "Em qual dia do Carnaval" in reply.text
    assert render.TOUR_HOLIDAY_NOTICE in reply.text
    assert reply.state.slots.check_in is None and reply.state.slots.guests == 4
    assert "Passeio em" not in reply.text
    assert any("feriado" in q for q in reply.state.pending_questions)


async def test_new_year_eve_uses_the_day_and_warns_about_holiday_terms() -> None:
    reply = await Chat().say("Véspera de Ano Novo tem saída?")
    assert reply.state.slots.check_in == date(2026, 12, 31)
    assert "Passeio em 31/12/2026" in reply.text
    assert render.TOUR_HOLIDAY_NOTICE in reply.text


async def test_registered_holiday_rule_replaces_generic_notice() -> None:
    chat = Chat(rules={"feriados": "saídas normais, com valor de tabela"})
    reply = await chat.say("E no Carnaval, como fica?")
    assert "Feriados: saídas normais, com valor de tabela" in reply.text
    assert render.TOUR_HOLIDAY_NOTICE not in reply.text


async def test_day_answer_after_holiday_question_follows_normal_flow() -> None:
    chat = Chat()
    await chat.say("Aberto no feriadão de Carnaval? Somos 2 pessoas")
    reply = await chat.say("dia 06/02")
    assert reply.state.slots.check_in == date(2027, 2, 6) and reply.state.slots.guests == 2


async def test_single_day_holiday_with_people_goes_straight_to_options() -> None:
    reply = await Chat().say("Véspera de Ano Novo, 2 pessoas, tem trilha?")
    assert reply.state.slots.check_in == date(2026, 12, 31) and reply.state.slots.guests == 2
    assert reply.text.count(render.TOUR_HOLIDAY_NOTICE) == 1
    assert "31/12/2026" in reply.text
