"""Busca de passeios (D106): destino, categoria, grupo, valor e ordem — tudo do cadastro."""

from __future__ import annotations

from dataclasses import replace

from app.domain.catalog import (
    PropertyData,
    SortOrder,
    TourCategory,
    TourLevel,
    TourPace,
    maps_query,
    pace_fit,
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


# --- Perfil dito na conversa (D109) ------------------------------------------------------------

FACIL = tour("F1", 12000, tour_level=TourLevel.FACIL)
FACIL_MOD = tour("F2", 15000, tour_level=TourLevel.FACIL_MODERADO)
MODERADO = tour("M1", 9500, tour_level=TourLevel.MODERADO)
DIFICIL = tour("D1", 8000, tour_level=TourLevel.INTERMEDIARIO_DIFICIL)
SEM_NIVEL = tour("S1", 7000)
LEVELED = (FACIL, FACIL_MOD, MODERADO, DIFICIL, SEM_NIVEL)


def paced(pace: TourPace | None, **kw: object) -> list[str]:
    query = TourQuery(people=2, pace=pace, **kw)  # type: ignore[arg-type]
    return [o.property.code for o in search_tours(query, LEVELED, limit=5).offers]


def test_without_profile_the_cheapest_comes_first_even_if_hard() -> None:
    assert paced(None) == ["S1", "D1", "M1", "F1", "F2"]


def test_light_profile_puts_easy_tours_first_without_hiding_the_others() -> None:
    # Compatíveis (por preço), depois neutros (moderado e sem nível), por fim o oposto.
    assert paced(TourPace.LEVE) == ["F1", "F2", "S1", "M1", "D1"]


def test_prepared_profile_puts_hard_tours_first() -> None:
    assert paced(TourPace.PREPARADO) == ["D1", "S1", "M1", "F1", "F2"]


def test_profile_keeps_the_price_order_inside_each_group() -> None:
    assert paced(TourPace.LEVE, sort_order=SortOrder.PRICE_DESC) == ["F2", "F1", "M1", "S1", "D1"]


def test_profile_also_orders_options_above_budget() -> None:
    outcome = search_tours(TourQuery(people=2, pace=TourPace.LEVE, budget_max_cents=1000), LEVELED)
    assert outcome.over_budget
    assert [o.property.code for o in outcome.offers] == ["F1", "F2", "S1"]


def test_three_offers_with_light_profile_skip_the_cheap_hard_tour() -> None:
    assert [o.property.code for o in search_tours(
        TourQuery(people=2, pace=TourPace.LEVE), LEVELED).offers] == ["F1", "F2", "S1"]  # fmt: skip


def test_pace_fit_groups() -> None:
    assert pace_fit(None, TourLevel.DIFICIL) == 0
    assert pace_fit(TourPace.LEVE, TourLevel.FACIL_MODERADO) == 0
    assert pace_fit(TourPace.LEVE, TourLevel.MODERADO) == 1
    assert pace_fit(TourPace.LEVE, None) == 1
    assert pace_fit(TourPace.LEVE, TourLevel.DIFICIL) == 2
    assert pace_fit(TourPace.PREPARADO, TourLevel.FACIL) == 2
