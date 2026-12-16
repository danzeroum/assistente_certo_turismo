"""Navegação híbrida de turismo (PR 4; estende a D064). Puro, sem I/O nem LLM.

Telas fixas (texto + opções estruturadas, para virar botões no `/demo/` e no webchat):

- ROOT: boas-vindas e 1 Ver todos · 2 Só os leves · 3 Por data e pessoas · 4 Consultor;
- CATALOG_LIST: passeios numerados 1..N agrupados por nível (até 9 por tela; mais que isso,
  "9. Ver mais passeios"), valor por pessoa pela função única (`tour_price`) e "0" Voltar;
- TOUR_DETAIL: ficha completa e 1 Calcular data e pessoas · 2 Quero reservar · 3 Outros · 0 Menu.

Toda lista numerada (do menu ou de uma busca da conversa) vira `last_offered_options` no estado
e o mesmo leitor resolve "2", "a segunda" ou "o último". Ordinais só valem quando a resposta
anterior deixou opções abertas e a mensagem inteira é o ordinal (regex ancorada): "é minha
primeira vez" e "na segunda-feira" seguem para a conversa.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final
from zoneinfo import ZoneInfo

from app.domain.catalog import EASY_LEVELS, TOUR_LEVEL_ORDER, PropertyData
from app.domain.cues import fold
from app.domain.state import ConversationState, ExpectedInput, OfferedOption, OptionKind
from app.domain.tour_style import level_heading
from app.domain.tour_topics import ASK_DATE, ASK_DATE_TOTAL, NO_LEVEL, catalog_line


class Screen(StrEnum):
    ROOT = "root"
    CATALOG = "catalog"
    DETAIL = "detail"
    LIST = "list"
    """Lista numerada vinda da conversa (busca com data e pessoas)."""


class Act(StrEnum):
    """Ações das opções do menu (o valor fica no estado; mudar rótulo não quebra conversa)."""

    ALL = "all"
    EASY = "easy"
    TRIP = "trip"
    HUMAN = "human"
    ROOT = "root"
    QUOTE = "quote"
    BOOK = "book"
    OTHERS = "others"
    MORE = "more"


@dataclass(frozen=True)
class Menu:
    screen: Screen
    text: str
    options: tuple[OfferedOption, ...]


MENU_IDLE: Final = timedelta(minutes=45)
"""Passado esse tempo sem conversa (ou virado o dia), um número antigo não é executado."""
PAGE_SIZE: Final = 8
"""Com mais de 9 passeios: 8 por tela e o "9" pede os próximos."""
MAX_DIRECT: Final = 9
_TZ: Final = ZoneInfo("America/Sao_Paulo")

ROOT_WELCOME: Final = "Posso te mostrar nossos passeios por aqui. É só responder com o número:"
ROOT_AGAIN: Final = "É só responder com o número:"
FREE_TEXT_HINT: Final = "Ou, se preferir, me conte do seu jeito o que você procura."
ROOT_OPTIONS: Final = (
    (Act.ALL, "Ver todos os passeios"),
    (Act.EASY, "Ver só os passeios leves/fáceis"),
    (Act.TRIP, "Ver passeios por data e pessoas"),
    (Act.HUMAN, "Falar com um consultor"),
)
DETAIL_OPTIONS: Final = (
    (Act.QUOTE, "Calcular/alterar data e pessoas"),
    (Act.BOOK, "Quero reservar"),
    (Act.OTHERS, "Ver outros passeios"),
)
BACK_LABEL: Final = "Voltar ao menu"
MENU_LABEL: Final = "Menu"
MORE_LABEL: Final = "Ver mais passeios"
CHOOSE_TOUR: Final = "Digite o número do passeio para ver a ficha completa."
CHOOSE_TOUR_TOTAL: Final = (
    "Digite o número do passeio para ver a ficha completa com o total do grupo."
)
TRIP_QUESTION: Final = "Para quando é o passeio e quantas pessoas vão?"
EXPIRED_NOTICE: Final = (
    "Faz um tempinho desde as últimas opções, então prefiro não adivinhar qual era o número. "
    "Aqui está o menu de novo:"
)
INVALID_CHOICE: Final = (
    "Acho que não peguei sua escolha! Me manda o número da opção (ex.: 2) ou escreve do seu "
    "jeito o que procura."
)
INVALID_TOUR_CHOICE: Final = (
    "Acho que não peguei sua escolha! Me manda o número do passeio (ex.: 2) ou escreve o nome dele."
)
NO_TOURS: Final = (
    "Ainda não temos passeios cadastrados por aqui, mas a equipe pode te ajudar. "
    "Quer que eu chame um consultor?"
)
NO_EASY_TOURS: Final = (
    "No momento não temos passeio de nível fácil. Quer ver todos os passeios? "
    "Digite 1 ou me conte o que procura."
)


def _action(number: int, act: Act, label: str, target: str | None = None) -> OfferedOption:
    value = f"{act}:{target}" if target else str(act)
    return OfferedOption(number=number, kind=OptionKind.ACTION, value=value, label=label)


def action_of(option: OfferedOption) -> tuple[Act, str | None]:
    """Ação e alvo (código do passeio ou página) de uma opção de ação."""
    act, _, target = option.value.partition(":")
    return Act(act), target or None


def option_lines(options: Sequence[OfferedOption]) -> str:
    return "\n".join(f"{o.number}. {o.label}" for o in options)


def root_screen(*, welcome: bool) -> Menu:
    options = tuple(_action(n, act, label) for n, (act, label) in enumerate(ROOT_OPTIONS, 1))
    header = ROOT_WELCOME if welcome else ROOT_AGAIN
    text = "\n\n".join([header, option_lines(options), FREE_TEXT_HINT])
    return Menu(Screen.ROOT, text, options)


def easy(tours: Sequence[PropertyData]) -> list[PropertyData]:
    """Mesma regra de "só os leves" da busca (D114): nível fácil cadastrado."""
    return [t for t in tours if t.tour_level in EASY_LEVELS]


def _ordered(tours: Sequence[PropertyData]) -> list[PropertyData]:
    def rank(tour: PropertyData) -> tuple[int, str]:
        level = TOUR_LEVEL_ORDER[tour.tour_level] if tour.tour_level else len(TOUR_LEVEL_ORDER)
        return level, tour.code

    return sorted(tours, key=rank)


SAME_NAME_INTRO: Final = "Temos mais de um passeio com esse nome. De qual você quer saber?"
"""PR 6c: o nome citado casa com mais de um passeio ("cachoeira do elefante")."""


def catalog_screen(
    tours: Sequence[PropertyData],
    *,
    only_easy: bool,
    page: int = 0,
    prices: bool,
    trip_known: bool = False,
    intro: str | None = None,
) -> Menu:
    """Passeios numerados e agrupados por nível; o valor por pessoa pela mesma função das
    listas da conversa. Nada de total do grupo aqui (D118). `intro` troca a frase de abertura
    (PR 6c: só os passeios com o nome citado)."""
    scope = _ordered(easy(tours) if only_easy else tours)
    if not scope:
        return Menu(Screen.CATALOG, NO_EASY_TOURS if only_easy else NO_TOURS, ())
    paged = len(scope) > MAX_DIRECT
    start = page * PAGE_SIZE if paged else 0
    shown = scope[start : start + PAGE_SIZE] if paged else scope
    options: list[OfferedOption] = []
    groups: dict[str, list[str]] = {}
    for number, tour in enumerate(shown, 1):
        options.append(
            OfferedOption(number=number, kind=OptionKind.TOUR, value=tour.code, label=tour.title)
        )
        label = level_heading(tour.tour_level, NO_LEVEL)
        line = catalog_line(tour, prices=prices, level=False).removeprefix("• ")
        groups.setdefault(label, []).append(f"{number}. {line}")
    scope_name = "easy" if only_easy else "all"
    if paged and start + PAGE_SIZE < len(scope):
        options.append(_action(MAX_DIRECT, Act.MORE, MORE_LABEL, f"{scope_name}-{page + 1}"))
    options.append(_action(0, Act.ROOT, BACK_LABEL))
    intro = intro or (
        "Estes são os passeios leves/fáceis:"
        if only_easy
        else "Estes são os nossos passeios, do mais fácil ao mais difícil:"
    )
    blocks = [f"{label}\n" + "\n".join(lines) for label, lines in groups.items()]
    extra = [o for o in options if o.kind is OptionKind.ACTION]
    closing = CHOOSE_TOUR_TOTAL if trip_known else f"{CHOOSE_TOUR} {_ask_date(prices)}"
    text = "\n\n".join([intro, *blocks, option_lines(extra), closing])
    return Menu(Screen.CATALOG, text, tuple(options))


def _ask_date(prices: bool) -> str:
    return ASK_DATE_TOTAL if prices else ASK_DATE


def page_of(target: str | None) -> tuple[bool, int]:
    """Alvo de "Ver mais": escopo (só os fáceis?) e página."""
    scope, _, page = (target or "all-0").partition("-")
    return scope == "easy", int(page) if page.isdigit() else 0


def detail_options(code: str) -> tuple[OfferedOption, ...]:
    options = [_action(n, act, label, code) for n, (act, label) in enumerate(DETAIL_OPTIONS, 1)]
    return (*options, _action(0, Act.ROOT, MENU_LABEL))


def detail_screen(card: str, code: str, *, trip_known: bool) -> Menu:
    """Ficha completa (texto vindo do template Jinja) e as ações do passeio."""
    options = detail_options(code)
    closing = [] if trip_known else ["Para ver o total do grupo, escolha a opção 1."]
    text = "\n\n".join([card, option_lines(options), *closing])
    return Menu(Screen.DETAIL, text, options)


def list_options(codes: Sequence[str], titles: Sequence[str]) -> tuple[OfferedOption, ...]:
    """Lista numerada da conversa (busca com data e pessoas): mesmo tipo das telas do menu."""
    return tuple(
        OfferedOption(number=n, kind=OptionKind.TOUR, value=code, label=title)
        for n, (code, title) in enumerate(zip(codes, titles, strict=True), 1)
    )


# --- Leitura da escolha ------------------------------------------------------------------

_ORDINALS: Final = {
    "primeir": 1, "segund": 2, "terceir": 3, "quart": 4, "quint": 5,
    "sext": 6, "setim": 7, "oitav": 8, "non": 9,
}  # fmt: skip
_ORDINAL_WORD: Final = r"(primeir|segund|terceir|quart|quint|sext|setim|oitav|non|ultim)[oa]"
_STRICT_ORDINAL: Final = re.compile(
    r"^(?:(?:quero|prefiro|escolho|vou de|vou querer|pode ser|me mostra|mostra|ver)\s+)?"
    r"(?:(?:o|a)\s+)?" + _ORDINAL_WORD + r"(?:\s+(?:opcao|op|passeio|item|da lista|mesmo))?"
    r"(?:\s+da lista)?\s*[.!]?\s*$"
)
_WEEKDAY_ALONE: Final = re.compile(r"^(?:segunda|quarta|quinta|sexta)\s*[.!]?\s*$")
"""Sozinha, "segunda" pode ser o dia da semana: ordinal com dia só com artigo ou "opção"."""
_NUMBERED: Final = re.compile(
    r"^(?:(?:a\s+)?opcao|(?:o\s+)?(?:numero|n)|(?:o\s+)?passeio)?\s*(\d{1,2})\s*[.!]?\s*$"
)
_MENU_WORDS: Final = re.compile(r"^(?:menu|menu inicial|ver o menu|ver menu|inicio|opcoes)[.!]?$")
_BACK_WORDS: Final = re.compile(r"^(?:voltar|volta|volte|voltar ao menu)[.!]?$")
_COLD: Final = re.compile(
    r"^(?:oi+e?|ola+|opa|eae|e ai|hey|hello|hi|bom dia|boa tarde|boa noite|tudo bem|"
    r"(?:oi+|ola+),? (?:bom dia|boa tarde|boa noite|tudo bem|tudo bom|td bem))"
    r"(?:,? (?:tudo bem|tudo bom|td bem|como vai))?\s*[!?.,]*\s*$"
)


def is_cold_entry(text: str | None) -> bool:
    """Só um cumprimento ("Oi", "Bom dia!", "olá, tudo bem?"): entrada fria, abre o menu."""
    return bool(text) and bool(_COLD.match(fold(text or "")))


def is_menu_escape(text: str | None) -> bool:
    return bool(text) and bool(_MENU_WORDS.match(fold(text or "")))


def is_back(text: str | None) -> bool:
    return bool(text) and bool(_BACK_WORDS.match(fold(text or "")))


def choice_number(text: str | None, count: int) -> int | None:
    """Número escolhido: dígito ("2", "opção 2") ou ordinal estrito ("a segunda", "o último").
    Só a mensagem inteira vale; `count` resolve "o último"."""
    if not text:
        return None
    folded = fold(text)
    digits = _NUMBERED.match(folded)
    if digits:
        return int(digits.group(1))
    ordinal = _STRICT_ORDINAL.match(folded)
    if ordinal is None or _WEEKDAY_ALONE.match(folded):
        return None
    stem = ordinal.group(1)
    return count if stem == "ultim" else _ORDINALS[stem]


def looks_like_choice(text: str | None) -> bool:
    """Dígito ou ordinal estrito, sem olhar as opções: serve para o aviso de prazo vencido."""
    return choice_number(text, 1) is not None


def pick(options: Sequence[OfferedOption], number: int) -> OfferedOption | None:
    return next((o for o in options if o.number == number), None)


def invalid_text(options: Sequence[OfferedOption]) -> str:
    """Número fora das opções (PR 6, D125): tom cordial e as opções de novo, uma por linha."""
    tours = any(o.kind is OptionKind.TOUR for o in options)
    return "\n\n".join([INVALID_TOUR_CHOICE if tours else INVALID_CHOICE, option_lines(options)])


def expired(offered_at: datetime | None, now: datetime | None) -> bool:
    """Opções vencidas: mais de 45 min sem conversa ou outro dia em São Paulo."""
    if offered_at is None or now is None:
        return False
    if now - offered_at > MENU_IDLE:
        return True
    return offered_at.astimezone(_TZ).date() != now.astimezone(_TZ).date()


# --- Botões (chips) para o /demo/ e o webchat ------------------------------------------


@dataclass(frozen=True)
class Chip:
    """Botão clicável: mostra `label` e envia `send` como se o visitante tivesse digitado.
    O texto numerado continua na mensagem (WhatsApp e Telegram não têm os botões)."""

    label: str
    send: str


MENU_CHIP: Final = Chip("Menu", "menu")
"""Entrada morna (a IA respondeu direto): só um chip discreto para abrir o menu."""
MENU_HINT: Final = "Se preferir, digite *menu* para ver as opções."


def chips(options: Sequence[OfferedOption]) -> tuple[Chip, ...]:
    return tuple(Chip(f"{o.number}. {o.label}", str(o.number)) for o in options)


def state_chips(state: ConversationState) -> tuple[Chip, ...]:
    """Botões da conversa agora (`/demo/` e webchat leem do estado salvo, sem coluna nova):
    as opções abertas da última resposta; sem opções, só o chip discreto do menu."""
    if state.expected_input is ExpectedInput.MENU_CHOICE and state.last_offered_options:
        return chips(state.last_offered_options)
    return (MENU_CHIP,)
