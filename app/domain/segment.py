"""Vocabulário do segmento (D072): a casca do painel é neutra de setor e as palavras do ramo
vêm daqui. Segmentos: imobiliária e turismo (agência só de passeios, D117); pousada, restaurante
ou clínica entram como novas linhas, sem mexer nos templates. Puro, sem I/O."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from app.domain.modality import TOUR_MODALITIES, normalize


@dataclass(frozen=True)
class Rotulos:
    pessoa_equipe: str
    pessoa_equipe_plural: str
    item_catalogo: str
    item_catalogo_plural: str
    cliente: str
    passagem: str


SEGMENTOS: Final = {
    "imobiliaria": Rotulos(
        pessoa_equipe="corretor", pessoa_equipe_plural="corretores",
        item_catalogo="imóvel", item_catalogo_plural="imóveis",
        cliente="cliente", passagem="passagem",
    ),
    "turismo": Rotulos(
        pessoa_equipe="consultor", pessoa_equipe_plural="consultores",
        item_catalogo="passeio", item_catalogo_plural="passeios",
        cliente="cliente", passagem="passagem",
    ),
}  # fmt: skip
"""`cliente` (e não "hóspede"): a casca serve temporada, locação anual e venda."""
PADRAO: Final = "imobiliaria"


def rotulos(segmento: str | None = None) -> Rotulos:
    return SEGMENTOS.get(segmento or PADRAO, SEGMENTOS[PADRAO])


def segmento_de(modalities: Iterable[str] | None) -> str:
    """Agência que só atende passeios usa o vocabulário de turismo; o resto, o padrão."""
    return "turismo" if set(normalize(modalities or ())) <= TOUR_MODALITIES else PADRAO
