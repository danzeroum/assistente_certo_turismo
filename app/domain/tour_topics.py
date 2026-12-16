"""Perguntas sobre os passeios respondidas pelo catálogo (D108). Puro, sem I/O.

O viajante conversa antes de decidir: "que passeios vocês têm?", "qual é o mais leve?", "dá pra
levar criança?", "quais os cuidados?", "o que a gente vai encontrar lá?", "qual você recomenda?".
O código reconhece o assunto no texto (como `cues.py`, D080) e monta a resposta com os campos da
planilha (nível, destaques, crianças, requisitos). A IA não escreve nenhum fato e não "acha"
nada: o que a agência não informou fica de fora, e a resposta diz que o consultor orienta.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from itertools import pairwise
from typing import Final

from app.domain.catalog import (
    TOUR_CATEGORY_LABELS,
    TOUR_LEVEL_LABELS,
    TOUR_LEVEL_ORDER,
    PropertyData,
    TourCategory,
    TourLevel,
    TourPace,
)
from app.domain.cues import fold
from app.domain.tour_price import unit_price_of
from app.domain.tour_style import LEVEL_ICONS, level_heading


class TourTopic(StrEnum):
    POR_NIVEL = "por_nivel"  # todos, agrupados do mais fácil ao mais difícil (D115)
    COMPARACAO = "comparacao"  # diferença entre dois ou mais passeios citados (D116)
    TIPOS = "tipos"  # que passeios existem
    MAIS_LEVE = "mais_leve"  # o mais fácil/tranquilo; idosos, sem preparo
    CRIANCAS = "criancas"  # criança pode ir, é indicado
    CUIDADOS = "cuidados"  # atenção, o que levar, riscos, exigências
    DESTAQUES = "destaques"  # o que vai encontrar/ver
    RECOMENDACAO = "recomendacao"  # qual recomenda/indica


# A ordem conta: o assunto mais específico primeiro ("qual recomenda para criança?" é criança).
_PATTERNS: Final = (
    (TourTopic.POR_NIVEL, re.compile(
        r"\b(?:agrup|separ|organiz|divid|orden|list)\w* (?:\w+ ){0,4}por (?:nivel|dificuldade"
        r"|grau|esforco)|\bpor (?:nivel|grau) de (?:dificuldade|esforco)\b"
        r"|\bdo mais (?:facil|leve|tranquilo) (?:ao|ate o|para o|pro) mais (?:dificil|puxado"
        r"|pesado|radical|intenso)\b|\bdo mais (?:dificil|puxado) (?:ao|ate o|para o|pro) mais "
        r"(?:facil|leve)\b|\bem ordem de (?:nivel|dificuldade|esforco)\b"
        r"|\b(?:qual|quais) (?:o|os|e o|sao os) (?:nivel|niveis) de (?:cada|todos)\b")),
    (TourTopic.COMPARACAO, re.compile(
        r"\bdiferenca\w* entre\b|\b(?:qual|quais) (?:e |sao )?(?:a |as )?diferencas?\b"
        r"|\bcompar\w*\b|\bversus\b|\bvs\.?\b|\bem que (?:se )?difere\w*")),
    (TourTopic.CRIANCAS, re.compile(
        r"\b(?:crianca|criancas|crianca?s? pequen|filh[oa]s?|bebes?|nenem|infantil|kids)\b")),
    (TourTopic.MAIS_LEVE, re.compile(
        r"\bmais (?:leve|leves|facil|faceis|tranquil\w*|suave|calm\w*|light)\b"
        r"|\bmenos (?:pesad\w*|puxad\w*|cansativ\w*|dificil|esforco)\b"
        r"|\b(?:pouco|sem) preparo\b|\bsedentari\w*|\bidos[oa]s?\b|\bterceira idade\b"
        r"|\bnivel (?:mais )?facil\b|\bpasseio (?:leve|facil|tranquilo)\b|\baguent\w*")),
    (TourTopic.CUIDADOS, re.compile(
        r"\bcuidados?\b|\batenc(?:ao|oes)\b|\bo que (?:eu |a gente )?(?:levar|precis\w* levar|"
        r"devo levar|tenho que levar)\b|\b(?:preciso|precisa|precisamos) levar\b|\bperig\w*"
        r"|\barrisc\w*|\b(?:precis\w*|devo|devemos) saber\b|\brestric\w*|\bexigenc\w*"
        r"|\bpreparo fisico\b|\b(?:e|eh) seguro\b|\bprecis\w* (?:ter )?experiencia\b"
        r"|\bprecis\w* saber nadar\b")),
    (TourTopic.DESTAQUES, re.compile(
        r"\bo que (?:a gente |nos |eu |voces? )?(?:vai|vamos|vou|da pra|consegue) "
        r"(?:encontrar|ver|conhecer|fazer)\b|\bo que tem (?:la|no|na|nesse|nessa|de bonito)\b"
        r"|\bcomo (?:e|eh|funciona) (?:o|a|os|as|esse|essa|esses|essas) \w+"
        r"|\bcomo (?:e|eh|funciona)\s*\??\s*$"
        r"|\b(?:me )?(?:conta|fala|explica) (?:mais|um pouco)\b|\bdestaques?\b|\batrativos?\b"
        r"|\btem (?:algum|alguma) (?:passeio|trilha|lugar|opcao) (?:com|que tem|pra|para)\b")),
    (TourTopic.TIPOS, re.compile(
        r"\b(?:que|quais|qual) (?:tipos? de |sao os |as opcoes de |opcoes de )?passeios?\b"
        r"(?! (?:e|eh) o mais| mais)|\bquais (?:sao )?(?:as )?opcoes\b|\bque opcoes\b"
        r"|\bo que voces? (?:tem|oferecem|fazem)\b|\blista de passeios\b"
        r"|\bpasseios? (?:voces|que voces) (?:tem|oferecem|fazem)\b")),
    (TourTopic.RECOMENDACAO, re.compile(
        r"\b(?:recomend\w*|indic\w*|suger\w*|sugest\w*)\b|\bqual (?:e |eh )?o melhor\b"
        r"|\bqual (?:vale|compensa) mais\b|\bqual escolher\b|\bnao sei qual\b"
        r"|\bo que (?:voce|vc) acha\b")),
)  # fmt: skip

_DEICTIC: Final = re.compile(r"\b(?:ness[ea]|nest[ea]|ess[ea]|est[ea]|dess[ea]|dest[ea]|nele|"
                             r"nela|dele|dela|la|ali|nesse passeio)\b")  # fmt: skip
_TITLE_STOP: Final = frozenset({
    "trilha", "trilhas", "passeio", "passeios", "cachoeira", "cachoeiras", "praia", "praias",
    "tour", "city", "centro", "volta", "dias", "agua", "ilha", "ilhas", "pela", "pelas", "pelo",
    "para", "com", "historico", "indigena", "ida",
})  # fmt: skip
_NON_WORD: Final = re.compile(r"[^a-z0-9]+")
MAX_NAMED: Final = 3
MAX_SHARED_WORD: Final = 2
"""Palavra do título que aparece em até dois passeios ainda identifica ("Elefante")."""
MIN_NAME_WORD: Final = 4
MIN_COMPARED: Final = 2
"""Comparação: pelo menos dois passeios citados."""


@dataclass(frozen=True)
class TopicAnswer:
    text: str
    codes: tuple[str, ...]
    """Passeios citados (fatos do catálogo; o conjunto de ouro confere contra estes)."""


def topic_in_text(text: str) -> TourTopic | None:
    folded = fold(text)
    for topic, pattern in _PATTERNS:
        if pattern.search(folded):
            return topic
    return None


def points_back(text: str) -> bool:
    """ "Nesse passeio", "lá", "dele": fala do passeio em foco da conversa."""
    return bool(_DEICTIC.search(fold(text)))


def _words(text: str) -> list[str]:
    return [w for w in _NON_WORD.split(fold(text).replace("'", "")) if w]


def _number_pairs(words: Sequence[str]) -> set[tuple[str, str]]:
    """Número com o vizinho ("10 km", "torre 47"): número solto ("dia 10") não cita passeio."""
    return {p for p in pairwise(words) if p[0].isdigit() or p[1].isdigit()}


def _matched(title: Sequence[str], words: set[str], pairs: set[tuple[str, str]]) -> set[str]:
    named = {w for w in title if len(w) >= MIN_NAME_WORD and not w.isdigit() and w in words}
    return named | {w for p in _number_pairs(title) & pairs for w in p if w.isdigit()}


def tours_named(text: str, tours: Sequence[PropertyData]) -> list[PropertyData]:
    """Passeios citados pelo nome ("na canoagem", "a aldeia", "Torre 47"). Só palavras do título
    que distinguem até dois passeios contam ("Elefante" devolve as duas versões; "Elefante de
    10 km", só a que tem esse número no título)."""
    text_words = _words(text)
    words, pairs = set(text_words), _number_pairs(text_words)
    counts = Counter(w for t in tours for w in set(_words(t.title)))
    matches: dict[str, set[str]] = {}
    for tour in tours:
        title = [w for w in _words(tour.title) if counts[w] <= MAX_SHARED_WORD]
        own = _matched(title, words, pairs) - _TITLE_STOP
        if own:
            matches[tour.code] = own
    found = [t for t in tours if t.code in matches and not _outnamed(t.code, matches, counts)]
    return found if len(found) <= MAX_NAMED else []


def _outnamed(code: str, matches: dict[str, set[str]], counts: Counter[str]) -> bool:
    """Citado só por palavra que divide com outro passeio, que também foi citado por palavra
    exclusiva: "Elefante de 10 km" fica com a versão de 10 km."""
    mine = matches[code]
    if any(counts[w] == 1 for w in mine):
        return False
    return any(
        other != code and mine & theirs and any(counts[w] == 1 for w in theirs)
        for other, theirs in matches.items()
    )


def answer(
    topic: TourTopic,
    tours: Sequence[PropertyData],
    focus: Sequence[PropertyData] = (),
    *,
    trip_known: bool = False,
    prices: bool = False,
) -> TopicAnswer:
    """Resposta montada do catálogo. `focus`: passeios de que o viajante fala; vazio = todos.
    `trip_known`: data e pessoas já ditas (a lista por nível não pede de novo). `prices`: as
    listas do catálogo mostram o valor por pessoa (PR 4, emenda à D108/D115); total nunca."""
    if topic is TourTopic.POR_NIVEL:
        return by_level(tours, trip_known=trip_known, prices=prices)
    scope = list(focus) or sorted(tours, key=_by_level)
    builders: dict[TourTopic, Callable[[list[PropertyData], bool], _Built]] = {
        TourTopic.TIPOS: partial(_overview, prices=prices),
        TourTopic.MAIS_LEVE: partial(_lightest, prices=prices),
        TourTopic.CRIANCAS: _children, TourTopic.CUIDADOS: _care,
        TourTopic.DESTAQUES: _highlights, TourTopic.RECOMENDACAO: _recommend,
        TourTopic.COMPARACAO: _compare,
    }  # fmt: skip
    text, cited = builders[topic](scope, bool(focus))
    if trip_known:  # data e pessoas já ditas: não pede de novo
        text = text.replace(ASK_DATE, PICK_TO_QUOTE).replace(ASK_DATE_TOTAL, PICK_TO_QUOTE)
    return TopicAnswer(text, tuple(t.code for t in cited))


# --- Montagem ---------------------------------------------------------------------------------

_PREPARED: Final = re.compile(
    r"\bmais (?:puxad\w*|pesad\w*|dificil|dificeis|desafiador\w*|radical|intens\w*)\b"
    r"|\b(?:desafio|aventureir\w*|radical|adrenalina)\b|\b(?:temos|tenho|com) (?:bom )?preparo\b"
    r"|\bacostumad\w* (?:a|com) trilha|\bnivel (?:mais )?(?:dificil|avancado)\b"
)  # fmt: skip
_LIGHT_WORDS: Final = re.compile(
    r"\b(?:algo|passeio|trilha|coisa) (?:mais )?(?:leve|facil|tranquil\w*|calm\w*)\b"
    r"|\bcom (?:crianc\w*|(?:os |meus |minhas )?filh\w*|bebe\w*|idos\w*)\b"
    r"|\bsem (?:muito )?esforco\b|\bnada (?:muito )?(?:puxado|pesado|cansativo)\b"
)  # fmt: skip


def pace_in_text(text: str) -> TourPace | None:
    """Perfil dito na mensagem (D109): "algo leve", "vai criança", "minha mãe é idosa" → leve;
    "queremos desafio", "temos preparo" → preparado. Lido pelo código, como os assuntos."""
    folded = fold(text)
    if _PREPARED.search(folded):
        return TourPace.PREPARADO
    if _LIGHT_WORDS.search(folded):
        return TourPace.LEVE
    if topic_in_text(text) in {TourTopic.MAIS_LEVE, TourTopic.CRIANCAS}:
        return TourPace.LEVE
    return None


ASK_DATE: Final = "Para ver valores, me diga a data e quantas pessoas vão."
ASK_DATE_TOTAL: Final = "Para ver o total do grupo, me diga a data e quantas pessoas vão."
"""Fechamento das listas com o valor por pessoa (PR 4): o que falta é o total do grupo."""
CONSULTANT_GUIDES: Final = "Um consultor pode orientar vocês: é só pedir."
_GROUPS: Final = (
    ("Cultura e tradição", (TourCategory.CULTURAL,)),
    ("Na água", (TourCategory.BARCO, TourCategory.AVENTURA)),
)


def _by_level(tour: PropertyData) -> tuple[int, str]:
    rank = TOUR_LEVEL_ORDER[tour.tour_level] if tour.tour_level else len(TOUR_LEVEL_ORDER)
    return rank, tour.code


def _name(tour: PropertyData) -> str:
    """Nome em negrito, sem o código (PR 6, D125): o código fica na ficha e na auditoria."""
    return f"*{tour.title}*"


def _level(tour: PropertyData) -> str | None:
    if not tour.tour_level:
        return None
    named = f"nível {TOUR_LEVEL_LABELS[tour.tour_level].lower()}"
    icon = LEVEL_ICONS.get(tour.tour_level)
    return f"{icon} {named}" if icon else named


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _line(tour: PropertyData, *details: str | None) -> str:
    shown = [d for d in details if d]
    return f"• {_name(tour)}" + (f": {' · '.join(shown)}" if shown else "")


def _block(intro: str, lines: Sequence[str], *closing: str) -> str:
    return "\n\n".join([intro, "\n".join(lines), *closing])


_Built = tuple[str, list[PropertyData]]


def _about(scope: Sequence[PropertyData]) -> str:
    return "Sobre esse passeio:" if len(scope) == 1 else "Sobre esses passeios:"


PICK_TO_QUOTE: Final = (
    "Me diga qual te interessa que eu mostro o valor para a data e o número de pessoas que "
    "você passou."
)
NO_LEVEL: Final = "Nível não informado pela agência"


def by_level(
    tours: Sequence[PropertyData], *, trip_known: bool = False, prices: bool = False
) -> TopicAnswer:
    """Todos os passeios agrupados por nível (D115, R4), do mais fácil ao mais difícil, pelo
    nível cadastrado; sem nível, num grupo à parte (nada é adivinhado). Com `prices` (PR 4,
    emenda à D115), o valor por pessoa do cadastro; o total só na busca, com data e pessoas."""
    ordered = sorted(tours, key=_by_level)
    if not ordered:
        return TopicAnswer(f"A agência ainda não cadastrou passeios. {CONSULTANT_GUIDES}", ())
    groups: dict[str, list[PropertyData]] = {}
    for tour in ordered:
        groups.setdefault(level_heading(tour.tour_level, NO_LEVEL), []).append(tour)
    blocks = [
        f"{label}\n" + "\n".join(
            catalog_line(t, prices=prices, level=False)
            for t in group
        )
        for label, group in groups.items()
    ]  # fmt: skip
    intro = "Estes são os nossos passeios por nível de esforço, do mais fácil ao mais difícil:"
    closing = PICK_TO_QUOTE if trip_known else _ask_date(prices)
    return TopicAnswer("\n\n".join([intro, *blocks, closing]), tuple(t.code for t in ordered))


def tour_list(scope: Sequence[PropertyData], intro: str, *, prices: bool = False) -> TopicAnswer:
    """Lista de passeios do catálogo (D114: "outros passeios" e "só os leves" antes da data):
    tipo, nível, duração e, com `prices` (PR 4), o valor por pessoa; pede data e pessoas."""
    lines = [catalog_line(t, prices=prices) for t in scope]
    return TopicAnswer(_block(intro, lines, _ask_date(prices)), tuple(t.code for t in scope))


def catalog_line(tour: PropertyData, *, prices: bool, level: bool = True) -> str:
    """Uma linha de passeio nas listas do catálogo (conversa e menu, PR 4): tipo, nível,
    duração e o valor por pessoa pela mesma função da ficha (`tour_price`). Agrupada por nível
    (`level=False`, PR 6): só nome, duração e valor, que o grupo já diz o nível."""
    price = unit_price_of(tour) if prices else None
    if not level:
        return " · ".join(d for d in (f"• {_name(tour)}", tour.duration, price) if d)
    category = TOUR_CATEGORY_LABELS[tour.tour_category] if tour.tour_category else None
    return _line(tour, category, _level(tour), tour.duration, price)


def _ask_date(prices: bool) -> str:
    return ASK_DATE_TOTAL if prices else ASK_DATE


def _compare(scope: list[PropertyData], focused: bool) -> _Built:
    """Dois ou mais passeios citados, lado a lado, só com o que a agência cadastrou (nível,
    duração, requisitos); sem dizer qual é melhor. Sem dois citados, a lista de passeios."""
    if not focused or len(scope) < MIN_COMPARED:
        return _overview(scope, focused)
    lines = [_line(t, _level(t), t.duration, t.requirements) for t in scope]
    closing = "Se quiser, conto o que vocês vão encontrar em cada um."
    return _block("Lado a lado:", lines, closing, ASK_DATE), scope


def _overview(scope: list[PropertyData], _focused: bool, *, prices: bool = False) -> _Built:
    lines = [catalog_line(t, prices=prices) for t in scope]
    intro = "Estes são os passeios que temos hoje:" if len(scope) > 1 else "Este é o passeio:"
    closing = "Posso contar qual é o mais leve, o que vocês vão encontrar e os cuidados de cada um."
    return _block(intro, lines, closing, _ask_date(prices)), scope


def _lightest(scope: list[PropertyData], focused: bool, *, prices: bool = False) -> _Built:
    """Os de nível mais leve (ou os citados), com o terreno do cadastro e, com `prices` (PR 6c,
    paridade da D118), o valor por pessoa pela mesma função das outras listas."""
    leveled = [t for t in scope if t.tour_level]
    if not leveled:
        return (
            "A agência ainda não informou o nível de esforço desses passeios, então prefiro não "
            f"arriscar. {CONSULTANT_GUIDES}"
        ), []
    if not focused:
        lightest = min(TOUR_LEVEL_ORDER[t.tour_level] for t in leveled if t.tour_level)
        leveled = [
            t for t in leveled if t.tour_level and TOUR_LEVEL_ORDER[t.tour_level] == lightest
        ]
    lines = [
        _line(t, _level(t), t.requirements, unit_price_of(t) if prices else None) for t in leveled
    ]
    if focused:
        intro = _about(leveled)
    else:
        intro = "Os de nível mais leve são:" if len(leveled) > 1 else "O de nível mais leve é:"
    return _block(intro, lines, _ask_date(prices)), leveled


def _children(scope: list[PropertyData], focused: bool) -> _Built:
    informed = [t for t in scope if t.children_info]
    lines = [_line(t, t.children_info) for t in informed]
    missing = [t for t in scope if not t.children_info]
    if not informed:
        text = (
            "A agência ainda não informou a orientação para crianças "
            + ("nesse passeio" if len(scope) == 1 else "nesses passeios")
            + ", e eu não quero arriscar. O consultor confirma a idade mínima antes da reserva."
        )
        light = [t for t in scope if t.tour_level in {TourLevel.FACIL, TourLevel.FACIL_MODERADO}]
        leveled = [t for t in scope if t.tour_level]
        if focused and leveled:
            text += "\n\n" + "\n".join(_line(t, _level(t), t.requirements) for t in leveled)
            return f"{text}\n\n{ASK_DATE}", leveled
        if light and not focused:
            names = ", ".join(_name(t) for t in light)
            text += f"\n\nSe ajudar, os de nível mais leve são: {names}."
        # PR 5c (A3): a resposta termina com o próximo passo, como as outras listas.
        return f"{text}\n\n{ASK_DATE}", light if not focused else []
    closing = []
    if missing:
        closing.append("Nos demais, o consultor confirma antes da reserva.")
    closing.append(ASK_DATE)
    return _block("Sobre crianças:", lines, *closing), informed


def _care(scope: list[PropertyData], _focused: bool) -> _Built:
    noted = [t for t in scope if t.requirements]
    if not noted:
        return f"A agência não cadastrou cuidados específicos. {CONSULTANT_GUIDES}", []
    lines = [_line(t, _level(t), t.requirements) for t in noted]
    closing = "Em todos, a saída depende das condições do tempo e da confirmação do consultor."
    return _block("Pontos de atenção de cada passeio:", lines, closing), noted


def _highlights(scope: list[PropertyData], focused: bool) -> _Built:
    if focused:  # passeio citado: o que houver no cadastro, mesmo sem destaques
        lines = [
            _line(t, _level(t), t.duration, t.highlights,
                  f"inclui {_lower_first(t.includes)}" if t.includes else None)
            for t in scope
        ]  # fmt: skip
        return _block(_about(scope), lines, ASK_DATE), scope
    described = [t for t in scope if t.highlights]
    if not described:
        return (
            "A agência ainda não descreveu o que se encontra "
            + ("nesse passeio" if len(scope) == 1 else "nesses passeios")
            + f". {CONSULTANT_GUIDES}"
        ), []
    lines = [_line(t, t.highlights) for t in described]
    return _block("O que vocês vão encontrar:", lines, ASK_DATE), described


def _recommend(scope: list[PropertyData], focused: bool) -> _Built:
    if focused:
        lines = [_line(t, _level(t), t.highlights, t.requirements) for t in scope]
        return _block(_about(scope), lines, ASK_DATE), scope
    light = [t for t in scope if t.tour_level in {TourLevel.FACIL, TourLevel.FACIL_MODERADO}]
    hard = [
        t for t in scope if t.tour_level in {TourLevel.INTERMEDIARIO_DIFICIL, TourLevel.DIFICIL}
    ]
    groups = [("Para ir com calma", light), ("Para quem tem mais preparo", hard)]
    groups += [(label, [t for t in scope if t.tour_category in cats]) for label, cats in _GROUPS]
    lines = [f"• {label}: {', '.join(_name(t) for t in tours)}" for label, tours in groups if tours]
    if not lines:
        return _overview(scope, False)
    order = {t.code: t for _, tours in groups for t in tours}
    cited = list(order.values())
    intro = "Depende do que vocês procuram. Pelo cadastro da agência:"
    closing = "Me conte quem vai (idades e preparo) e a data, que eu mostro os valores."
    return _block(intro, lines, closing), cited
