"""Datas ditas pelo viajante numa agência de passeios (PR 5, A4 e A7). Puro, sem I/O.

- **Mensagem encaminhada ou colada do WhatsApp:** o carimbo "[15/12 10:32] Maria:" não é a data
  do passeio. Sai do texto antes de o código ancorar datas, pessoas e o resto.
- **Feriado:** o passeio é de um dia, não uma estadia.
  - Feriado de um dia ("Natal", "véspera de Ano Novo", "Tiradentes") vale o próprio dia.
  - Feriado de vários dias ("Carnaval", "Réveillon", "Semana Santa") não vira data sozinho: o
    assistente pergunta em qual dia o viajante quer o passeio (decisão do PR 5).
  - Nos dois casos, a disponibilidade e os valores em feriado são confirmados pela equipe da
    agência, salvo regra cadastrada.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Final

from app.domain.cues import fold
from app.domain.holidays import Span, has_numeric_date, named_holiday

_FORWARD_STAMP: Final = re.compile(
    r"^\s*\[\d{1,2}/\d{1,2}(?:/\d{2,4})?,?\s+\d{1,2}:\d{2}(?::\d{2})?\]\s*[^:\n]{0,60}:[ \t]*",
    re.MULTILINE,
)
"""Cabeçalho de mensagem copiada do WhatsApp: "[15/12 10:32] Maria:" ou
"[15/12/2026, 10:32:05] +55 11 9...:"."""
_FORWARD_LABEL: Final = re.compile(
    r"^\s*(?:mensagem )?encaminhada\s*$", re.IGNORECASE | re.MULTILINE
)


def without_forward_stamps(text: str) -> str:
    """Tira o carimbo de data e hora (e o rótulo "Encaminhada") das mensagens coladas."""
    cleaned = _FORWARD_LABEL.sub("", _FORWARD_STAMP.sub("", text))
    return cleaned.strip() if cleaned != text else text


@dataclass(frozen=True)
class TourHoliday:
    label: str
    """Como o feriado entra na pergunta: "Em qual dia {label}..." ("do Carnaval")."""
    day: date | None
    """Feriado de um dia: o próprio dia. Vários dias: `None`, e a pergunta é qual dia."""
    first: date
    """Primeiro dia do feriado (exemplo na pergunta)."""


_EVE: Final = (
    (re.compile(r"\bvespera d[eo] (?:ano novo|reveillon)\b"), 12, 31),
    (re.compile(r"\bvespera d[eo] natal\b"), 12, 24),
)
_LABELS: Final = (
    (("reveillon", "virada do ano", "ano novo", "confraternizacao"), "do Réveillon"),
    (("carnaval", "entrudo"), "do Carnaval"),
    (("semana santa", "pascoa"), "da Semana Santa"),
    (("corpus christi", "corpuschristi", "corpus"), "do feriado de Corpus Christi"),
)


def _eve(folded: str, today: date) -> date | None:
    for pattern, month, day in _EVE:
        if pattern.search(folded):
            candidate = date(today.year, month, day)
            return candidate if candidate >= today else date(today.year + 1, month, day)
    return None


def _label(folded: str) -> str:
    for words, label in _LABELS:
        if any(word in folded for word in words):
            return label
    return "do feriado"


def tour_holiday(text: str, today: date) -> TourHoliday | None:
    """Feriado nomeado sem data em números. `None` quando não há feriado, ou quando o
    viajante já escreveu a data ("no Carnaval, dia 06/02"), que então vale sozinha."""
    if has_numeric_date(text):
        return None
    folded = fold(text)
    eve = _eve(folded, today)
    if eve is not None:
        return TourHoliday("da véspera", eve, eve)
    span: Span | None = named_holiday(text, today)
    if span is None:
        return None
    single = span.start == span.end
    return TourHoliday(_label(folded), span.start if single else None, span.start)
