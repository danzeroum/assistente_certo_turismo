"""Busca de passeios (D106): destino, categoria, grupo, valor e ordem — tudo do cadastro."""

from __future__ import annotations

from dataclasses import replace

from app.domain.catalog import (
    PropertyData,
    SortOrder,
    TourCategory,
    maps_query,
    parse_tour_category,
)
from app.domain.modality import Modality, parse_modality
from app.domain.tours import TourQuery, search_tours, tour_total_cents

BASE = PropertyData(
    code="X", title="Passeio", neighborhood=None, photos_url=None, max_guests=None,
    bedrooms=None, suites=None, bathrooms=None, parking_spots=None, has_pool=None,
    accepts_pets=None, allows_parties=None, ac_in_bedrooms=None, has_wifi=None,
    has_barbecue=None, beach_distance_m=None, public_notes=None,
    modalities=(Modality.PASSEIO,),
)  # fmt: skip


def tour(code: str, price: int | None, **kw: object) -> PropertyData:
    return replace(BASE, code=code, price_per_person_cents=price, **kw)  # type: ignore[arg-type]


ESCUNA = tour("ILHA1", 18000, neighborhood="Ilhabela", tour_category=TourCategory.BARCO,
              max_guests=40)  # fmt: skip
TRILHA = tour("UBA2", 9000, neighborhood="Ubatuba", tour_category=TourCategory.TRILHA,
              max_guests=12)  # fmt: skip
CITY = tour("PTY3", 12000, neighborhood="Paraty", tour_category=TourCategory.CITY_TOUR)
LANCHA = tour("PTY4", 35000, neighborhood="Paraty", tour_category=TourCategory.BARCO,
              max_guests=6)  # fmt: skip
SEM_PRECO = tour("UBA9", None, neighborhood="Ubatuba")
IMOVEL = replace(BASE, code="CASA1", modalities=(Modality.TEMPORADA,), max_guests=6)
ALL = (ESCUNA, TRILHA, CITY, LANCHA, SEM_PRECO, IMOVEL)


def codes(query: TourQuery) -> list[str]:
    return [o.property.code for o in search_tours(query, ALL).offers]


def test_only_priced_tours_enter_cheapest_first() -> None:
    assert codes(TourQuery(people=2)) == ["UBA2", "PTY3", "ILHA1"]


def test_destination_filters_by_whole_word_and_city_name() -> None:
    assert codes(TourQuery(people=2, destination="Paraty")) == ["PTY3", "PTY4"]
    assert codes(TourQuery(people=2, destination="litoral norte")) == ["UBA2", "PTY3", "ILHA1"]


def test_category_filter() -> None:
    assert codes(TourQuery(people=2, category=TourCategory.BARCO)) == ["ILHA1", "PTY4"]


def test_group_larger_than_seats_is_left_out_and_exact_fits() -> None:
    assert "PTY4" in codes(TourQuery(people=6, category=TourCategory.BARCO))
    assert "PTY4" not in codes(TourQuery(people=7, category=TourCategory.BARCO))
    assert codes(TourQuery(people=13, destination="Ubatuba")) == []


def test_total_is_price_per_person_times_people() -> None:
    offer = search_tours(TourQuery(people=3, destination="Ilhabela"), ALL).offers[0]
    assert offer.price_per_person_cents == 18000
    assert offer.total_cents == 54000 == tour_total_cents(18000, 3)


def test_budget_on_group_total_and_over_budget_fallback() -> None:
    within = search_tours(TourQuery(people=2, budget_max_cents=25000), ALL)
    assert [o.property.code for o in within.offers] == ["UBA2", "PTY3"]
    assert not within.over_budget
    above = search_tours(TourQuery(people=2, budget_max_cents=10000), ALL)
    assert above.over_budget
    assert [o.property.code for o in above.offers] == ["UBA2", "PTY3", "ILHA1"]
    assert all(o.over_budget for o in above.offers)


def test_sort_order_most_expensive_first() -> None:
    query = TourQuery(people=1, sort_order=SortOrder.PRICE_DESC)
    assert codes(query)[0] == "PTY4"


def test_limit_three() -> None:
    assert len(search_tours(TourQuery(people=1), ALL).offers) == 3


def test_category_aliases_and_modality_words() -> None:
    assert parse_tour_category("Escuna") is TourCategory.BARCO
    assert parse_tour_category("City Tour") is TourCategory.CITY_TOUR
    assert parse_tour_category("traslado") is TourCategory.TRANSFER
    assert parse_tour_category("helicóptero") is None
    assert parse_modality("Passeio") is Modality.PASSEIO
    assert parse_modality("roteiros") is Modality.PASSEIO


def test_maps_query_uses_meeting_point_and_destination() -> None:
    prop = replace(ESCUNA, meeting_point="Píer da Vila")
    assert maps_query(prop) == "Píer da Vila, Ilhabela"
    assert prop.price_for(Modality.PASSEIO) == 18000
