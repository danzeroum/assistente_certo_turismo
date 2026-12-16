"""Estilo das mensagens de turismo (PR 6, D125). Puro, sem I/O nem LLM.

Ícones funcionais num mapa fechado (nível e campos da ficha), a nota única de cada mensagem com
valores e a regra do emoji relacional: no máximo um, só em saudação, fechamento de vitrine ou
passagem, e nunca em assunto sensível (saúde/perfil físico, clima, cancelamento, privacidade,
fraude: o detector é `tour_policies.emoji_forbidden`). Vale só para a agência de turismo: a
imobiliária não usa nada daqui.
"""

from __future__ import annotations

import re
from typing import Final

from app.domain.catalog import TOUR_LEVEL_LABELS, TourLevel

LEVEL_ICONS: Final = {
    TourLevel.FACIL: "🟢",
    TourLevel.FACIL_MODERADO: "🟡",
    TourLevel.INTERMEDIARIO_DIFICIL: "🟠",
}
"""Mapa fechado (D125): nível sem ícone aqui aparece só com o nome, sem cor inventada."""
ICON_LEVEL: Final = "📊"
ICON_ROUTE: Final = "📏"
ICON_DURATION: Final = "⏳"
ICON_PRICE: Final = "💰"
ICON_INCLUDES: Final = "✅"
ICON_MEETING: Final = "📍"
RELATIONAL_EMOJIS: Final = frozenset({"🌿", "😊", "🎉"})

TOUR_NOTE: Final = (
    "_Valores referência do cadastro; nossa equipe valida vaga e condições do tempo antes de "
    "fechar o passeio._"
)
"""Uma vez por mensagem com valores ou ficha, no fim: nunca "confirmado/garantido/reservado"."""

_DISTANCE: Final = re.compile(r"^\s*\d+(?:[.,]\d+)?\s?km\b", re.IGNORECASE)


def level_label(level: TourLevel) -> str:
    """ "🟢 Fácil"; nível fora do mapa, só o nome."""
    icon = LEVEL_ICONS.get(level)
    label = TOUR_LEVEL_LABELS[level]
    return f"{icon} {label}" if icon else label


def level_heading(level: TourLevel | None, fallback: str = "") -> str:
    """Cabeçalho do grupo nas listas: "🟢 *Fácil*"."""
    if level is None:
        return f"*{fallback}*"
    icon = LEVEL_ICONS.get(level)
    heading = f"*{TOUR_LEVEL_LABELS[level]}*"
    return f"{icon} {heading}" if icon else heading


def route_label(requirements: str) -> str:
    """O texto de requisitos começa pela distância ("6 km; ...")? Então é o percurso; se não
    ("A partir de 14 anos"), vira "Bom saber", sem ícone e sem chamar de percurso."""
    if _DISTANCE.match(requirements):
        return f"{ICON_ROUTE} Percurso"
    return "Bom saber"


def reference(code: str) -> str:
    """Código do passeio, discreto, só no rodapé da ficha completa."""
    return f"Ref.: {code}"


def without_relational(text: str) -> str:
    """Tira os emojis relacionais (e o espaço que sobra) de um texto pronto."""
    for emoji in RELATIONAL_EMOJIS:
        text = text.replace(f" {emoji}", "").replace(emoji, "")
    return text


def has_relational(text: str) -> bool:
    return any(emoji in text for emoji in RELATIONAL_EMOJIS)


def photos_link(url: str | None) -> str | None:
    """Link de fotos do passeio (PR 6b, D126): só na ficha completa e só `https://`; qualquer
    outra coisa some em silêncio (a planilha já recusa, isto é a segunda trava)."""
    cleaned = (url or "").strip()
    if not cleaned.startswith("https://") or any(c.isspace() for c in cleaned):
        return None
    return cleaned
