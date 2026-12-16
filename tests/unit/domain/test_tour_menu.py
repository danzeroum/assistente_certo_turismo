"""Navegação híbrida de turismo (PR 4): telas fixas, leitura estrita de número e ordinal,
entrada fria e prazo das opções. Puro, sem motor."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.domain.catalog import EASY_LEVELS, PropertyData
from app.domain.state import OptionKind
from app.domain.tour_menu import (
    MAX_DIRECT,
    PAGE_SIZE,
    Act,
    Screen,
    action_of,
    catalog_screen,
    chips,
    choice_number,
    detail_screen,
    expired,
    is_back,
    is_cold_entry,
    is_menu_escape,
    page_of,
    pick,
    root_screen,
)
from app.importer.pilot_kaya import build_pilot_catalog

KAYA: list[PropertyData] = list(build_pilot_catalog().properties)


def test_root_has_the_four_options_and_invites_free_text() -> None:
    menu = root_screen(welcome=True)
    assert menu.screen is Screen.ROOT
    assert [o.label for o in menu.options] == [
        "Ver todos os passeios", "Ver só os passeios leves/fáceis",
        "Ver passeios por data e pessoas", "Falar com um consultor",
    ]  # fmt: skip
    assert [action_of(o)[0] for o in menu.options] == [Act.ALL, Act.EASY, Act.TRIP, Act.HUMAN]
    assert "1. Ver todos os passeios" in menu.text and "do seu jeito" in menu.text
    assert not root_screen(welcome=False).text.startswith("Posso")


def test_catalog_lists_every_tour_numbered_by_level_with_back_option() -> None:
    menu = catalog_screen(KAYA, only_easy=False, prices=True)
    tours = [o for o in menu.options if o.kind is OptionKind.TOUR]
    assert len(tours) == len(KAYA) <= MAX_DIRECT
    assert [o.number for o in tours] == list(range(1, len(KAYA) + 1))
    assert menu.options[-1].number == 0 and action_of(menu.options[-1])[0] is Act.ROOT
    assert menu.text.index("🟢 *Fácil*") < menu.text.index("🟠 *Intermediário a difícil*")
    for option in tours:  # D125: nome em negrito, sem o código (que segue na opção do estado)
        assert f"{option.number}. *{option.label}* · " in menu.text
        assert option.value not in menu.text


def test_easy_catalog_keeps_only_easy_levels() -> None:
    menu = catalog_screen(KAYA, only_easy=True, prices=True)
    codes = {o.value for o in menu.options if o.kind is OptionKind.TOUR}
    assert codes == {t.code for t in KAYA if t.tour_level in EASY_LEVELS}


def test_big_catalog_pages_with_nine_for_more() -> None:
    many = [replace(KAYA[0], code=f"T{n:02d}", title=f"Passeio {n:02d}") for n in range(1, 13)]
    first = catalog_screen(many, only_easy=False, prices=False)
    tours = [o for o in first.options if o.kind is OptionKind.TOUR]
    assert len(tours) == PAGE_SIZE
    more = pick(first.options, MAX_DIRECT)
    assert more is not None and action_of(more)[0] is Act.MORE
    only_easy, page = page_of(action_of(more)[1])
    second = catalog_screen(many, only_easy=only_easy, page=page, prices=False)
    assert [o.value for o in second.options if o.kind is OptionKind.TOUR] == [
        "T09", "T10", "T11", "T12",
    ]  # fmt: skip
    assert pick(second.options, MAX_DIRECT) is None  # última página: sem "ver mais"


def test_empty_easy_catalog_says_so() -> None:
    hard = [t for t in KAYA if t.tour_level not in EASY_LEVELS]
    menu = catalog_screen(hard, only_easy=True, prices=True)
    assert not menu.options and "fácil" in menu.text


def test_detail_offers_quote_book_others_and_menu() -> None:
    menu = detail_screen("ficha", "KAYA05", trip_known=False)
    assert [(o.number, action_of(o)) for o in menu.options] == [
        (1, (Act.QUOTE, "KAYA05")), (2, (Act.BOOK, "KAYA05")),
        (3, (Act.OTHERS, "KAYA05")), (0, (Act.ROOT, None)),
    ]  # fmt: skip
    assert "opção 1" in menu.text
    assert "opção 1" not in detail_screen("ficha", "KAYA05", trip_known=True).text


def test_chips_send_the_number() -> None:
    assert next((c.label, c.send) for c in chips(root_screen(welcome=False).options)) == (
        "1. Ver todos os passeios", "1",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("2", 2), (" 3 ", 3), ("opção 2", 2), ("numero 4", 4), ("o primeiro", 1),
        ("a segunda", 2), ("segunda opção", 2), ("quero a terceira", 3), ("o último", 7),
        ("quero a última", 7), ("último da lista", 7), ("a ultima opcao", 7), ("Primeiro!", 1),
        ("prefiro o segundo", 2),
    ],
)  # fmt: skip
def test_strict_choice_reads_digits_and_whole_message_ordinals(text: str, number: int) -> None:
    assert choice_number(text, 7) == number


@pytest.mark.parametrize(
    "text",
    [
        "é minha primeira vez fazendo trilha", "na segunda-feira", "última semana de dezembro",
        "em primeiro lugar", "segunda", "a segunda-feira", "primeira vez", "dia 2",
        "2 pessoas", "somos 3", "quero o segundo passeio de barco do dia", "primeiro de janeiro",
        "a última vez que fui", "segundo o guia é tranquilo", "o primeiro dia de dezembro",
        "terça", "quero reservar o primeiro", "sexta", "Quinta!",
    ],
)  # fmt: skip
def test_ordinals_never_fire_inside_a_sentence(text: str) -> None:
    assert choice_number(text, 7) is None


@pytest.mark.parametrize(
    "text", ["Oi", "oi!", "Olá", "Bom dia", "boa tarde!", "oi, tudo bem?", "Olá, bom dia"]
)
def test_cold_entry_is_only_a_greeting(text: str) -> None:
    assert is_cold_entry(text)


@pytest.mark.parametrize(
    "text", ["oi, quero um passeio de barco", "bom dia, tem trilha leve?", "menu", "2"]
)
def test_greeting_with_a_request_is_a_warm_entry(text: str) -> None:
    assert not is_cold_entry(text)


def test_menu_and_back_words_are_escapes() -> None:
    assert is_menu_escape("Menu") and is_menu_escape("menu.") and is_menu_escape("ver o menu")
    assert is_back("voltar") and is_back("Volta!")
    assert not is_menu_escape("qual o menu do almoço?") and not is_back("quero voltar lá")


def test_options_expire_after_idle_time_or_a_new_day() -> None:
    shown = datetime(2026, 12, 15, 15, 0, tzinfo=UTC)  # 12h em São Paulo
    assert not expired(shown, shown + timedelta(minutes=44))
    assert expired(shown, shown + timedelta(minutes=46))
    late = datetime(2026, 12, 16, 2, 50, tzinfo=UTC)  # 23h50 em São Paulo
    assert expired(late, late + timedelta(minutes=20))  # virou o dia
    assert not expired(None, shown) and not expired(shown, None)
