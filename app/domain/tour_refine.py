"""Refinamento de uma lista de passeios já mostrada (D114, R3). Puro, sem I/O.

"Quero saber de outros passeios", "além da canoagem, quais os outros?", "fora esse", "na
verdade prefiro algo diferente": o viajante quer passeios **diferentes** dos que já viu. "Só os
leves", "os passeios fáceis": quer só os de nível fácil. Antes, essas mensagens chegavam à
busca com o mesmo pedido (a categoria da busca anterior ficava gravada) e a mesma lista voltava.

O código reconhece o pedido no texto (como `cues.py` e `tour_topics.py`) e decide o que sai da
lista: os passeios já mostrados e os citados depois de "além de"/"fora", e, com "só os leves",
os que não são de nível fácil (`EASY_LEVELS`). A IA não escolhe passeio nenhum.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from app.domain.catalog import EASY_LEVELS, PropertyData
from app.domain.cues import fold
from app.domain.tour_topics import tours_named

_OTHERS: Final = re.compile(
    r"\boutr[oa]s? (?:passeios?|opcoes?|tipos?|coisas?|lugares?|trilhas?|atividades?|roteiros?)\b"
    r"|\boutr[oa]s (?:mais )?(?:leves|faceis|tranquil\w*)\b"
    r"|\b(?:quais|que) (?:sao )?(?:os |as )?outr[oa]s\b|\be (?:os |as )?outr[oa]s\s*\??\s*$"
    r"|\b(?:alem|fora|menos) (?:dess[ea]s?|ess[ea]s?|daquel[ea]s?|aquel[ea]s?)\b"
    r"|\b(?:algo|alguma coisa|outra coisa|passeio) diferente\b"
    r"|\bprefiro (?:algo|outr[oa]|um outr|uma outr|alguma coisa)"
    r"|\bnao (?:quero|curti|gostei)\w* (?:ess[ea]s?|dess[ea]s?|desses passeios)\b"
)  # fmt: skip
_EASY: Final = re.compile(
    r"\b(?:so|somente|apenas)\b(?: (?:os|as|o|a|uns|umas|passeios?|trilhas?|opcoes|mais))*"
    r" (?:leves?|faceis|facil|tranquil\w*|suaves?)\b"
    r"|\b(?:passeios|trilhas|opcoes|outr[oa]s) (?:mais )?(?:leves|faceis|facil|tranquil[oa]s"
    r"|suaves)\b"
    r"|\b(?:passeio|trilha|opcao) (?:leve|facil|tranquil[oa]|suave)\b"
    r"|\b(?:os|as) (?:leves|faceis)\b"
)  # fmt: skip
_EASY_WORD: Final = re.compile(r"\b(?:leves?|faceis|facil|tranquil\w*|suaves?)\b")
"""Com pedido de outros passeios, a palavra sozinha basta (PR 4: "outros passeios facil", sem
"só" e sem acento, no test-drive da Kaya)."""
_EXCEPT: Final = re.compile(r"\b(?:alem d(?:e|a|o|as|os)|fora|menos) (.{1,40})")


@dataclass(frozen=True)
class Refinement:
    others: bool
    """Quer passeios diferentes dos já mostrados (ou dos citados depois de "além de")."""
    easy_only: bool
    """Quer só os de nível fácil (fácil ou fácil a moderado)."""


def refinement_in_text(text: str, tours: Sequence[PropertyData]) -> Refinement | None:
    """ "Além de"/"fora"/"menos" só contam com um passeio citado logo depois ("além da
    canoagem") ou com "esse"/"desse": "além de guia, tem seguro?" e "fora o almoço, o que
    inclui?" são perguntas, não pedido de outros passeios."""
    folded = fold(text)
    others = bool(_OTHERS.search(folded) or excluded_by_name(text, tours))
    easy = bool(_EASY.search(folded) or (others and _EASY_WORD.search(folded)))
    return Refinement(others, easy) if others or easy else None


def excluded_by_name(text: str, tours: Sequence[PropertyData]) -> frozenset[str]:
    """Passeios citados logo depois de "além de", "fora" ou "menos" ("além da canoagem")."""
    found = _EXCEPT.search(fold(text))
    return frozenset(t.code for t in tours_named(found.group(1), tours)) if found else frozenset()


def refine(
    tours: Iterable[PropertyData], refinement: Refinement, exclude: Iterable[str] = ()
) -> list[PropertyData]:
    """Os passeios que sobram, na ordem recebida: sem os excluídos e, com "só os leves", só os
    de nível fácil (sem nível informado não conta como fácil: não se adivinha)."""
    skip = set(exclude) if refinement.others else set()
    return [
        t
        for t in tours
        if t.code not in skip and (not refinement.easy_only or t.tour_level in EASY_LEVELS)
    ]
