"""Paridade do preço (PR 4, emenda à D108/D115): o mesmo passeio mostra exatamente o mesmo
texto de valor por pessoa em todas as rotas (listas da conversa, lista do menu, ficha da
busca), porque todas usam `tour_price.unit_price_text`. O total do grupo só aparece na ficha
da busca, com data e pessoas."""

from __future__ import annotations

import re
from datetime import date

import pytest

from app.domain.catalog import PropertyData
from app.domain.render import render_tour_detail, render_tour_quote, render_tours
from app.domain.tour_menu import catalog_screen
from app.domain.tour_price import group_price_text, unit_price_enabled, unit_price_of
from app.domain.tour_topics import TourTopic, answer, tour_list
from app.domain.tours import TourQuery, quote_tour, search_tours
from app.importer.pilot_kaya import build_pilot_catalog

TOURS: list[PropertyData] = [
    p for p in build_pilot_catalog().properties if p.price_per_person_cents is not None
]
_TOTAL = re.compile(r"\d+ pessoas?: R\$")


_UNIT = re.compile(r"R\$ [\d.]+,\d{2} por pessoa")


def _price_in(text: str, tour: PropertyData) -> str:
    """Valor por pessoa do passeio: na linha dele (listas) ou na linha "Valor:" da ficha."""
    line = next(line for line in text.splitlines() if f"*{tour.title}*" in line)
    found = _UNIT.search(line) or _UNIT.search(text.split("Valor:", 1)[-1])
    assert found is not None, line
    return found.group(0)


@pytest.mark.parametrize("tour", TOURS, ids=lambda t: t.code)
def test_unit_price_is_identical_in_every_route(tour: PropertyData) -> None:
    expected = unit_price_of(tour)
    by_level = answer(TourTopic.POR_NIVEL, TOURS, prices=True).text
    overview = answer(TourTopic.TIPOS, TOURS, prices=True).text
    listed = tour_list(TOURS, "Passeios:", prices=True).text
    outcome = search_tours(TourQuery(people=2), [tour])
    card = render_tours(outcome, date(2026, 12, 20))
    menu = catalog_screen(TOURS, only_easy=False, prices=True).text  # rota do menu
    # PR 6c: "é minha primeira vez fazendo trilha" (mais leves; aqui com o passeio citado)
    lightest = answer(TourTopic.MAIS_LEVE, TOURS, [tour], prices=True).text
    detail = render_tour_detail(tour, prices=True)  # ficha do menu, sem data
    offer = quote_tour(tour, 2)
    assert offer is not None
    quoted = render_tour_quote(offer, date(2026, 12, 20))  # ficha do menu, com data e pessoas
    routes = (by_level, overview, listed, card, menu, lightest, detail, quoted)
    assert {_price_in(t, tour) for t in routes} == {expected}


def test_lists_never_show_a_group_total() -> None:
    for text in (
        answer(TourTopic.POR_NIVEL, TOURS, prices=True).text,
        answer(TourTopic.TIPOS, TOURS, prices=True).text,
        answer(TourTopic.MAIS_LEVE, TOURS, prices=True).text,
        tour_list(TOURS, "Passeios:", prices=True).text,
        catalog_screen(TOURS, only_easy=False, prices=True).text,
        catalog_screen(TOURS, only_easy=True, prices=True).text,
        *(render_tour_detail(t, prices=True) for t in TOURS),
    ):
        assert not _TOTAL.search(text)


def test_search_card_keeps_the_group_total_with_the_same_unit_text() -> None:
    tour = TOURS[0]
    offer = search_tours(TourQuery(people=3), [tour]).offers[0]
    line = group_price_text(offer.price_per_person_cents, "3 pessoas", offer.total_cents)
    assert line.startswith(str(unit_price_of(tour))) and "3 pessoas: R$" in line


def test_agency_can_turn_the_unit_price_off() -> None:
    assert unit_price_enabled(None) and unit_price_enabled({})
    assert not unit_price_enabled({"unit_price": False})
    off = answer(TourTopic.POR_NIVEL, TOURS, prices=False).text
    assert "R$" not in off and "Para ver valores" in off
    lightest = answer(TourTopic.MAIS_LEVE, TOURS, prices=False).text  # PR 6c
    assert "R$" not in lightest and "Para ver valores" in lightest
    menu = catalog_screen(TOURS, only_easy=False, prices=False).text
    assert "R$" not in menu and "Para ver valores" in menu
    assert "Valor:" not in render_tour_detail(TOURS[0], prices=False)
