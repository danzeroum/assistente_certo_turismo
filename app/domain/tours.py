"""Busca de passeios, pacotes e roteiros (D106). Puro, sem I/O.

O preço é o cadastrado por pessoa; o total do grupo é preço x pessoas, calculado aqui (nunca
pela IA). Vagas e horários de saída não são controlados pelo sistema: a ficha sempre diz que a
disponibilidade e as condições climáticas são confirmadas pelo consultor.

Filtros: passeio oferecido e com preço; destino (palavra inteira; cidade genérica não filtra);
categoria quando pedida; grupo ≤ vagas máximas (vazio = sem limite cadastrado); D114: sem os
códigos excluídos e, com "só os leves", só os de nível fácil; D117: com tema ("algo na água"),
só os passeios do tema pelo próprio cadastro.
Valor informado: total do grupo ≤ valor; nada cabe → os até 3 mais baratos acima, marcados.
Ordem: nível compatível com o perfil dito (D109: "leve", "vai criança", "desafio") primeiro;
depois menor preço por pessoa (ou o maior, se pedido "mais caro") e o código.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from app.domain.catalog import (
    EASY_LEVELS,
    PropertyData,
    SortOrder,
    TourCategory,
    TourPace,
    pace_fit,
)
from app.domain.modality import Modality
from app.domain.places import in_neighborhood, neighborhood_terms
from app.domain.search import MAX_OFFERS
from app.domain.tour_themes import TourTheme, in_theme


@dataclass(frozen=True)
class TourQuery:
    people: int
    destination: str | None = None
    category: TourCategory | None = None
    budget_max_cents: int | None = None
    """Valor total para o grupo."""
    sort_order: SortOrder | None = None
    generic_places: frozenset[str] = frozenset()
    """Cidades/regiões da própria agência (perfil institucional): não filtram."""
    pace: TourPace | None = None
    """Perfil dito antes (D109): os de nível compatível vêm primeiro, sem excluir os demais."""
    exclude: frozenset[str] = frozenset()
    """Códigos que saem da busca (D114: "outros passeios" deixa de fora os já mostrados)."""
    easy_only: bool = False
    """D114 ("só os leves"): só os de nível fácil; sem nível informado não entra."""
    theme: TourTheme | None = None
    """D117 ("algo na água"): só os passeios do tema, pela categoria, título e destaques."""


@dataclass(frozen=True)
class TourOffer:
    property: PropertyData
    price_per_person_cents: int
    people: int
    total_cents: int
    over_budget: bool = False


@dataclass(frozen=True)
class TourOutcome:
    offers: tuple[TourOffer, ...]
    over_budget: bool


def tour_total_cents(price_per_person_cents: int, people: int) -> int:
    return price_per_person_cents * people


def _offer(prop: PropertyData, people: int) -> TourOffer:
    price = prop.price_per_person_cents or 0
    return TourOffer(prop, price, people, tour_total_cents(price, people))


def quote_tour(prop: PropertyData, people: int) -> TourOffer | None:
    """Ficha com total de um passeio escolhido no menu (PR 4): mesmas regras da busca (preço
    cadastrado e vagas máximas); fora delas, `None` e nada é calculado."""
    if prop.price_per_person_cents is None or not prop.offers(Modality.PASSEIO):
        return None
    if prop.max_guests is not None and people > prop.max_guests:
        return None
    return _offer(prop, people)


def _matches(prop: PropertyData, query: TourQuery, terms: list[str]) -> bool:
    if not prop.offers(Modality.PASSEIO) or prop.price_per_person_cents is None:
        return False
    if query.category is not None and prop.tour_category is not query.category:
        return False
    if query.theme is not None and not in_theme(prop, query.theme):
        return False
    if prop.code in query.exclude or (query.easy_only and prop.tour_level not in EASY_LEVELS):
        return False
    if prop.max_guests is not None and query.people > prop.max_guests:
        return False
    return in_neighborhood(prop, terms)


def _rank(query: TourQuery) -> Callable[[PropertyData], tuple[int, int, str]]:
    sign = -1 if query.sort_order is SortOrder.PRICE_DESC else 1
    return lambda p: (
        pace_fit(query.pace, p.tour_level),
        sign * (p.price_per_person_cents or 0),
        p.code,
    )


def search_tours(
    query: TourQuery, properties: Sequence[PropertyData], *, limit: int = MAX_OFFERS
) -> TourOutcome:
    terms = neighborhood_terms(query.destination, query.generic_places)
    found = sorted(
        (p for p in properties if _matches(p, query, terms)),
        key=_rank(query),
    )
    offers = [_offer(p, query.people) for p in found]
    budget = query.budget_max_cents
    if budget is None:
        return TourOutcome(tuple(offers[:limit]), over_budget=False)
    fitting = [o for o in offers if o.total_cents <= budget]
    if fitting:
        return TourOutcome(tuple(fitting[:limit]), over_budget=False)
    above = sorted(offers, key=lambda o: (
        pace_fit(query.pace, o.property.tour_level), o.total_cents, o.property.code
    ))[:limit]  # fmt: skip
    flagged = tuple(replace(o, over_budget=True) for o in above)
    return TourOutcome(flagged, over_budget=bool(flagged))
