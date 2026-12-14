"""Catálogo aprovado da imobiliária: imóveis, tarifas e bloqueios. Puro, sem I/O.

Períodos seguem a convenção da estadia: `start_date` ≤ noite < `end_date`.
Dinheiro em centavos.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Final

from app.domain.modality import DEFAULT_MODALITIES, Modality


class PropertyType(StrEnum):
    """Tipo do imóvel (planilha `tipo`, extração `property_type`)."""

    CASA = "casa"
    APARTAMENTO = "apartamento"
    TERRENO = "terreno"
    COMERCIAL = "comercial"


class SortOrder(StrEnum):
    """ "Mais barato" / "mais caro" (D055)."""

    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"


class TourCategory(StrEnum):
    """Categoria do passeio (planilha `categoria`, extração `tour_category`; D106)."""

    BARCO = "barco"
    TRILHA = "trilha"
    CITY_TOUR = "city_tour"
    TRANSFER = "transfer"
    PACOTE = "pacote"
    AVENTURA = "aventura"
    CULTURAL = "cultural"


CEP_DIGITS: Final = 8

TOUR_CATEGORY_LABELS: Final = {
    TourCategory.BARCO: "Passeio de barco",
    TourCategory.TRILHA: "Trilha",
    TourCategory.CITY_TOUR: "City tour",
    TourCategory.TRANSFER: "Transfer",
    TourCategory.PACOTE: "Pacote",
    TourCategory.AVENTURA: "Aventura",
    TourCategory.CULTURAL: "Cultural",
}
_TOUR_CATEGORY_ALIASES: Final = {
    "barco": TourCategory.BARCO, "passeio de barco": TourCategory.BARCO,
    "escuna": TourCategory.BARCO, "lancha": TourCategory.BARCO, "nautico": TourCategory.BARCO,
    "trilha": TourCategory.TRILHA, "caminhada": TourCategory.TRILHA,
    "ecoturismo": TourCategory.TRILHA, "city tour": TourCategory.CITY_TOUR,
    "city_tour": TourCategory.CITY_TOUR, "citytour": TourCategory.CITY_TOUR,
    "tour pela cidade": TourCategory.CITY_TOUR, "cultural": TourCategory.CULTURAL,
    "aldeia": TourCategory.CULTURAL, "aldeia indigena": TourCategory.CULTURAL,
    "canoagem": TourCategory.AVENTURA, "caiaque": TourCategory.AVENTURA,
    "cachoeira": TourCategory.TRILHA,
    "transfer": TourCategory.TRANSFER, "traslado": TourCategory.TRANSFER,
    "translado": TourCategory.TRANSFER, "pacote": TourCategory.PACOTE,
    "roteiro": TourCategory.PACOTE, "aventura": TourCategory.AVENTURA,
    "mergulho": TourCategory.AVENTURA, "rapel": TourCategory.AVENTURA,
    "rafting": TourCategory.AVENTURA, "4x4": TourCategory.AVENTURA,
}  # fmt: skip


def _fold_name(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower().replace("_", " "))
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


class TourLevel(StrEnum):
    """Nível de esforço do passeio (D108), do mais leve ao mais puxado: a ordem conta."""

    FACIL = "facil"
    FACIL_MODERADO = "facil_moderado"
    MODERADO = "moderado"
    INTERMEDIARIO_DIFICIL = "intermediario_dificil"
    DIFICIL = "dificil"


TOUR_LEVEL_LABELS: Final = {
    TourLevel.FACIL: "Fácil",
    TourLevel.FACIL_MODERADO: "Fácil a moderado",
    TourLevel.MODERADO: "Moderado",
    TourLevel.INTERMEDIARIO_DIFICIL: "Intermediário a difícil",
    TourLevel.DIFICIL: "Difícil",
}
TOUR_LEVEL_ORDER: Final = {level: rank for rank, level in enumerate(TourLevel)}
_TOUR_LEVEL_ALIASES: Final = {
    "facil": TourLevel.FACIL, "leve": TourLevel.FACIL,
    "facil a moderado": TourLevel.FACIL_MODERADO, "facil moderado": TourLevel.FACIL_MODERADO,
    "moderado": TourLevel.MODERADO, "medio": TourLevel.MODERADO,
    "intermediario": TourLevel.MODERADO,
    "intermediario a dificil": TourLevel.INTERMEDIARIO_DIFICIL,
    "intermediario dificil": TourLevel.INTERMEDIARIO_DIFICIL,
    "dificil": TourLevel.DIFICIL, "pesado": TourLevel.DIFICIL,
}  # fmt: skip


def parse_tour_level(text: str) -> TourLevel | None:
    """ "Fácil a moderado", "Intermediário a difícil"… → nível; `None` se não reconhecido."""
    folded = _fold_name(text).removeprefix("nivel ").strip()
    return _TOUR_LEVEL_ALIASES.get(folded)


class TourPace(StrEnum):
    """Perfil dito na conversa (D109): "algo leve", "vai criança" ou "queremos desafio".
    Não filtra: a busca mostra primeiro os passeios de nível compatível."""

    LEVE = "leve"
    PREPARADO = "preparado"


EASY_LEVELS: Final = frozenset({TourLevel.FACIL, TourLevel.FACIL_MODERADO})
CHALLENGING_LEVELS: Final = frozenset({TourLevel.INTERMEDIARIO_DIFICIL, TourLevel.DIFICIL})


def pace_fit(pace: TourPace | None, level: TourLevel | None) -> int:
    """0 = nível compatível com o perfil, 1 = neutro (moderado ou não informado), 2 = oposto."""
    if pace is None or level is None or level is TourLevel.MODERADO:
        return 0 if pace is None else 1
    wanted, opposite = (
        (EASY_LEVELS, CHALLENGING_LEVELS) if pace is TourPace.LEVE
        else (CHALLENGING_LEVELS, EASY_LEVELS)
    )  # fmt: skip
    if level in wanted:
        return 0
    return 2 if level in opposite else 1


def parse_tour_category(text: str) -> TourCategory | None:
    """ "Escuna", "City tour", "Traslado"… → categoria; `None` se não reconhecida."""
    folded = _fold_name(text)
    return _TOUR_CATEGORY_ALIASES.get(folded) or _TOUR_CATEGORY_ALIASES.get(
        folded.replace(" ", "_")
    )


TYPE_LABELS: Final = {
    PropertyType.CASA: "Casa",
    PropertyType.APARTAMENTO: "Apartamento",
    PropertyType.TERRENO: "Terreno",
    PropertyType.COMERCIAL: "Comercial",
}
_TYPE_ALIASES: Final = {
    "casa": PropertyType.CASA, "sobrado": PropertyType.CASA, "chale": PropertyType.CASA,
    "casa de condominio": PropertyType.CASA, "apartamento": PropertyType.APARTAMENTO,
    "apto": PropertyType.APARTAMENTO, "ap": PropertyType.APARTAMENTO,
    "cobertura": PropertyType.APARTAMENTO, "kitnet": PropertyType.APARTAMENTO,
    "flat": PropertyType.APARTAMENTO, "studio": PropertyType.APARTAMENTO,
    "terreno": PropertyType.TERRENO, "lote": PropertyType.TERRENO,
    "comercial": PropertyType.COMERCIAL, "sala": PropertyType.COMERCIAL,
    "sala comercial": PropertyType.COMERCIAL, "loja": PropertyType.COMERCIAL,
    "galpao": PropertyType.COMERCIAL, "ponto comercial": PropertyType.COMERCIAL,
}  # fmt: skip


def parse_property_type(text: str) -> PropertyType | None:
    """ "Sobrado", "Apto", "Sala comercial"… → tipo; `None` se não reconhecido."""
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    folded = " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())
    return _TYPE_ALIASES.get(folded)


@dataclass(frozen=True)
class PropertyData:
    code: str
    title: str
    neighborhood: str | None
    photos_url: str | None
    max_guests: int | None
    """Obrigatório para temporada; venda e locação anual podem não ter."""
    bedrooms: int | None
    suites: int | None
    bathrooms: int | None
    parking_spots: int | None
    has_pool: bool | None
    accepts_pets: bool | None
    allows_parties: bool | None
    ac_in_bedrooms: bool | None
    has_wifi: bool | None
    has_barbecue: bool | None
    beach_distance_m: int | None
    public_notes: str | None
    modalities: tuple[Modality, ...] = DEFAULT_MODALITIES
    property_type: PropertyType | None = None
    sale_price_cents: int | None = None
    monthly_rent_cents: int | None = None
    condo_fee_cents: int | None = None
    """Condomínio por mês."""
    iptu_cents: int | None = None
    """IPTU por mês (o anual dividido por 12, como no anúncio de locação; D052)."""
    furnished: bool | None = None
    address: str | None = None
    """D101: rua e número (coluna opcional `endereco`). SÓ para a equipe e o mapa da visita:
    nunca entra em ficha, resposta ao cliente ou texto para o LLM (protege o proprietário)."""
    postal_code: str | None = None
    """D101: CEP `00000-000` (coluna opcional `cep`), mesma regra do endereço."""
    # --- Passeio (D106). Destino = `neighborhood`; vagas máximas = `max_guests`. ---
    meeting_point: str | None = None
    """Ponto de encontro/embarque: público (vai na ficha e no link do mapa)."""
    tour_category: TourCategory | None = None
    duration: str | None = None
    """Texto livre do cadastro, ex.: "4 horas", "dia inteiro", "3 dias e 2 noites"."""
    price_per_person_cents: int | None = None
    includes: str | None = None
    requirements: str | None = None
    """Percurso, cuidados e o que levar (respostas sobre "cuidados", D108)."""
    tour_level: TourLevel | None = None
    highlights: str | None = None
    """O que o viajante vai encontrar (D108)."""
    children_info: str | None = None
    """Orientação da agência para crianças (idade mínima, se é indicado). Vazio = não informado:
    o assistente não diz nada além disso (D108)."""

    def offers(self, modality: Modality) -> bool:
        return modality in self.modalities

    def price_for(self, modality: Modality) -> int | None:
        """Preço cadastrado da modalidade (venda: total; locação anual: por mês)."""
        if modality is Modality.VENDA:
            return self.sale_price_cents
        if modality is Modality.LOCACAO_ANUAL:
            return self.monthly_rent_cents
        if modality is Modality.PASSEIO:
            return self.price_per_person_cents
        return None


@dataclass(frozen=True)
class RateData:
    """Período de tarifa; `end_date` exclusivo (noites de `start_date` até a véspera)."""

    property_code: str
    start_date: date
    end_date: date
    daily_cents: int
    min_nights: int
    package_name: str | None
    package_cents: int | None
    package_closed: bool
    cleaning_fee_cents: int

    def covers(self, night: date) -> bool:
        return self.start_date <= night < self.end_date

    @property
    def is_package(self) -> bool:
        return self.package_cents is not None


@dataclass(frozen=True)
class BlockData:
    property_code: str
    start_date: date
    end_date: date

    def overlaps(self, start: date, end: date) -> bool:
        return self.start_date < end and start < self.end_date


PRIVATE_FIELDS: Final = ("address", "postal_code")
"""D101: campos só da equipe. Vazios, ficam fora do hash do catálogo (planilha antiga mantém o
mesmo hash e não pede nova aprovação só por causa da coluna nova)."""
TOUR_FIELDS: Final = (
    "meeting_point", "tour_category", "duration", "price_per_person_cents", "includes",
    "requirements", "tour_level", "highlights", "children_info",
)  # fmt: skip
"""D106: campos do passeio. Vazios, também ficam fora do hash (mesma razão do D101)."""
OPTIONAL_HASH_FIELDS: Final = (*PRIVATE_FIELDS, *TOUR_FIELDS)


def postal_code(text: str | None) -> str | None:
    """CEP com 8 dígitos em qualquer formato (`88000000`, `88.000-000`) → `88000-000`.
    `None` se vazio; `ValueError` se não tiver 8 dígitos."""
    if text is None or not text.strip():
        return None
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) != CEP_DIGITS or len(digits) != sum(ch.isalnum() for ch in text):
        raise ValueError("CEP deve ter 8 dígitos, ex.: 88000-000")
    return f"{digits[:5]}-{digits[5:]}"


def maps_query(prop: PropertyData) -> str | None:
    """Busca do mapa da visita (D101): com endereço, `endereço, bairro, CEP`; sem, o de antes
    (`título, bairro`). O catálogo não tem cidade: o CEP desambigua quando existe.
    Passeio (D106): o ponto de encontro (embarque) e o destino."""
    if prop.meeting_point:
        parts: tuple[str | None, ...] = (prop.meeting_point, prop.neighborhood)
        return ", ".join(x for x in parts if x)
    if prop.address:
        parts = (prop.address, prop.neighborhood, prop.postal_code)
    else:
        parts = (prop.title, prop.neighborhood)
    text = ", ".join(x for x in parts if x)
    return text or None
