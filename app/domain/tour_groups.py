"""Grupos fechados e lista de interesse (D109). Puro, sem I/O.

Dois pedidos de turismo que o assistente não cota e passa direto ao consultor, depois de anotar
o essencial em poucas perguntas fixas:

- **Grupo fechado**: outra agência, operadora ou receptivo, ou um grupo próprio (escola,
  empresa, igreja, excursão). Coleta o nome da agência ou do grupo, o passeio, a data e o número
  de pessoas.
- **Lista de interesse / formação de grupo**: quem vai sozinho ou em poucos e quer entrar num
  grupo. Coleta o passeio (ou "qualquer um"), a data (ou "flexível") e quantas pessoas.

As perguntas e o resumo saem do código; a IA não decide nada aqui. Toda resposta avança uma
etapa (o que não for reconhecido fica anotado como texto para o consultor), então a triagem
nunca prende o viajante em pergunta repetida. O nome do grupo é lido antes da IA e não vai ao
modelo.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, ConfigDict, Field

from app.domain.catalog import PropertyData
from app.domain.cues import fold

MAX_NOTE: Final = 80
DATE_FORMAT: Final = "%d/%m/%Y"
"""Mesmo formato de `render.br_date`; `render` importa o estado, que importa este módulo."""


class GroupKind(StrEnum):
    FECHADO = "grupo_fechado"
    INTERESSE = "lista_interesse"


class GroupStep(StrEnum):
    NOME = "nome"
    PASSEIO = "passeio"
    DATA = "data"
    PESSOAS = "pessoas"


STEPS: Final = {
    GroupKind.FECHADO: (GroupStep.NOME, GroupStep.PASSEIO, GroupStep.DATA, GroupStep.PESSOAS),
    GroupKind.INTERESSE: (GroupStep.PASSEIO, GroupStep.DATA, GroupStep.PESSOAS),
}


class GroupRequest(BaseModel):
    """Triagem em andamento, guardada no estado da conversa."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    kind: GroupKind
    name: str | None = Field(default=None, max_length=MAX_NOTE)
    tour_code: str | None = None
    tour_note: str | None = Field(default=None, max_length=MAX_NOTE)
    tour_date: date | None = None
    date_note: str | None = Field(default=None, max_length=MAX_NOTE)
    people: int | None = Field(default=None, ge=1)
    people_note: str | None = Field(default=None, max_length=MAX_NOTE)


_CLOSED: Final = re.compile(
    r"\bgrupo fechado\b|\bexcurs\w*|\bfretamento\b|\bpax\b"
    r"|\bgrupo (?:d[aoe]s? )?(?:escola|colegio|empresa|igreja|faculdade|universidade|"
    r"condominio|turma|firma|associacao|clube)\b"
    r"|\b(?:sou|somos|trabalho|falo) (?:d[ae] |numa |em uma |de uma |na |no )?"
    r"(?:agencia|operadora|receptivo)\b"
    r"|\b(?:minha|nossa) (?:agencia|operadora)\b|\bagencia parceira\b"
    r"|\b(?:levar|trazer) (?:um grupo|meus clientes|nossos clientes|os clientes)\b"
)  # fmt: skip
_INTEREST: Final = re.compile(
    r"\blista de (?:interesse|espera)\b|\bformar (?:um )?grupo\b|\bformacao de grupo\b"
    r"|\b(?:entrar|participar|me juntar|juntar|encaix\w*|coloc\w*) (?:em|num|no|de|a|com) "
    r"(?:um |outro |algum )?(?:grupo|turma)\b"
    r"|\bgrupo (?:aberto|em formacao|formado|pra entrar|para entrar)\b"
    r"|\b(?:quando|se) (?:tiver|abrir|fechar|formar) (?:uma |um )?(?:turma|grupo)\b"
    r"|\bsozinh\w*\b.*\b(?:grupo|turma)\b|\b(?:grupo|turma)\b.*\bsozinh\w*"
)  # fmt: skip
_ANY_TOUR: Final = re.compile(
    r"^(?:qualquer(?: um| uma)?|tanto faz|nao sei(?: ainda)?|ainda nao sei|nenhum em especial|"
    r"varios|todos)\b"
)  # fmt: skip
_FLEXIBLE: Final = re.compile(
    r"^(?:flexivel|tanto faz|qualquer(?: data| dia)?|nao sei(?: ainda)?|ainda nao sei|"
    r"sem data|a combinar|depende)\b"
)  # fmt: skip
_NUMBER: Final = re.compile(r"\b(\d{1,4})\b")
_HEADCOUNT: Final = re.compile(
    r"\b(\d{1,4}) (?:pessoas|alunos|alunas|pax|passageiros|participantes|integrantes|"
    r"clientes|criancas|adultos|funcionarios|colaboradores|fieis|membros)\b"
)  # fmt: skip
_GOING_ALONE: Final = re.compile(r"\b(?:vou|estou|to|sou|viajo|irei) sozinh\w*")
_ALONE: Final = re.compile(r"^(?:so eu|somente eu|apenas eu|eu sozinh\w*|sozinh\w*|1)\b")


def group_kind_in_text(text: str) -> GroupKind | None:
    """Pedido de grupo fechado ou de lista de interesse, reconhecido no texto (como `cues`)."""
    folded = fold(text)
    if _CLOSED.search(folded):
        return GroupKind.FECHADO
    if _INTEREST.search(folded):
        return GroupKind.INTERESSE
    return None


def next_step(request: GroupRequest) -> GroupStep | None:
    for step in STEPS[request.kind]:
        if not _filled(request, step):
            return step
    return None


def _filled(request: GroupRequest, step: GroupStep) -> bool:
    match step:
        case GroupStep.NOME:
            return request.name is not None
        case GroupStep.PASSEIO:
            return request.tour_code is not None or request.tour_note is not None
        case GroupStep.DATA:
            return request.tour_date is not None or request.date_note is not None
        case GroupStep.PESSOAS:
            return request.people is not None or request.people_note is not None


def _note(text: str) -> str:
    return " ".join(text.split())[:MAX_NOTE]


_NOT_A_NAME: Final = re.compile(
    r"^(?:quero|queria|gostaria|preciso|pode|posso|podemos|como|qual|quais|quanto|onde|quando|"
    r"nao|desist\w*|cancel\w*|esquece|deixa|para|parar|sair)\b"
    r"|\b(?:falar com|atendente|consultor|humano|reclam\w*|desconto)\b"
)  # fmt: skip
MAX_NAME_WORDS: Final = 8


def plausible_name(text: str) -> bool:
    """Resposta que parece um nome ("Agência Mar Azul", "Colégio Horizonte"), não um pedido ou
    uma pergunta: pedido no lugar do nome segue o fluxo normal (passagem com o que já há)."""
    folded = fold(text).strip()
    if not folded or "?" in folded or len(folded.split()) > MAX_NAME_WORDS:
        return False
    return _NOT_A_NAME.search(folded) is None


def read_name(request: GroupRequest, text: str) -> GroupRequest:
    """Resposta à pergunta do nome: o texto como veio (limitado), sem passar pela IA."""
    return request.model_copy(update={"name": _note(text) or "não informado"})


_EXPLICIT_DAY: Final = re.compile(r"\b\d{1,2}/\d{1,2}\b|\bdia \d{1,2}\b|\b\d{1,2} de [a-z]{3,}")


def explicit_day(text: str) -> bool:
    """Data com dia dito ("10/01", "dia 10", "10 de janeiro"). "Em janeiro, qualquer fim de
    semana" não vira um dia escolhido pela IA: fica anotado como texto para o consultor."""
    return _EXPLICIT_DAY.search(fold(text)) is not None


def headcount(text: str) -> int | None:
    """ "40 alunos", "25 pax": o número do grupo dito com a palavra (a IA pode não somar);
    "vou sozinha" = 1."""
    folded = fold(text)
    found = _HEADCOUNT.search(folded)
    if found and int(found.group(1)) >= 1:
        return int(found.group(1))
    return 1 if _GOING_ALONE.search(folded) else None


def prefill(
    request: GroupRequest, *, named: Sequence[PropertyData], tour_date: date | None,
    people: int | None,
) -> GroupRequest:  # fmt: skip
    """O que a própria mensagem já disse (passeio pelo nome ou código, data, pessoas)."""
    update: dict[str, object] = {}
    if len(named) == 1 and request.tour_code is None:
        update["tour_code"] = named[0].code
    if tour_date is not None and request.tour_date is None:
        update["tour_date"] = tour_date
    if people is not None and request.people is None:
        update["people"] = people
    return request.model_copy(update=update)


def read_answer(
    request: GroupRequest, step: GroupStep, text: str, *, named: Sequence[PropertyData],
    tour_date: date | None, people: int | None,
) -> GroupRequest:  # fmt: skip
    """Resposta à etapa pedida. O que não for reconhecido fica anotado como texto: a etapa
    avança do mesmo jeito e o consultor lê a anotação."""
    request = prefill(request, named=named, tour_date=tour_date, people=people)
    if _filled(request, step):
        return request
    folded = fold(text).strip(" .!")
    match step:
        case GroupStep.NOME:
            return read_name(request, text)
        case GroupStep.PASSEIO:
            note = "qualquer um" if _ANY_TOUR.match(folded) else _note(text)
            return request.model_copy(update={"tour_note": note})
        case GroupStep.DATA:
            note = "flexível" if _FLEXIBLE.match(folded) else _note(text)
            return request.model_copy(update={"date_note": note})
        case GroupStep.PESSOAS:
            return _read_people(request, folded, text)


def _read_people(request: GroupRequest, folded: str, text: str) -> GroupRequest:
    if _ALONE.match(folded):
        return request.model_copy(update={"people": 1})
    number = _NUMBER.search(folded)
    if number and int(number.group(1)) >= 1:
        return request.model_copy(update={"people": int(number.group(1))})
    return request.model_copy(update={"people_note": _note(text)})


# --- Textos fixos ------------------------------------------------------------------------------

INTRO: Final = {
    GroupKind.FECHADO: (
        "Grupos fechados são atendidos direto por um consultor. Vou anotar alguns dados para ele "
        "já chegar com tudo em mãos."
    ),
    GroupKind.INTERESSE: (
        "Posso anotar seu interesse para um consultor ver se há grupo em formação para o passeio "
        "ou se dá para montar um."
    ),
}
QUESTIONS: Final = {
    GroupStep.NOME: "Qual o nome da agência ou do grupo (escola, empresa, excursão)?",
    GroupStep.PASSEIO: (
        'Qual passeio? Pode ser o nome ou o código. Se ainda não sabe, diga "qualquer um".'
    ),
    GroupStep.DATA: 'Para qual data? (ex.: 20/01). Se for flexível, diga "flexível".',
    GroupStep.PESSOAS: "Quantas pessoas, contando as crianças?",
}
RECAP_TITLE: Final = {
    GroupKind.FECHADO: "Anotei o pedido do grupo:",
    GroupKind.INTERESSE: "Anotei seu interesse:",
}
CLOSING: Final = {
    GroupKind.FECHADO: (
        "Vou passar para um consultor, que confirma disponibilidade, valores para o grupo e "
        "condições."
    ),
    GroupKind.INTERESSE: (
        "Vou passar para um consultor, que vê com você se há grupo em formação, as datas e as "
        "condições. Nada fica reservado até ele confirmar."
    ),
}
SUMMARY_LABEL: Final = {
    GroupKind.FECHADO: "grupo fechado",
    GroupKind.INTERESSE: "lista de interesse / formação de grupo",
}


def question(request: GroupRequest, step: GroupStep, *, first: bool) -> str:
    text = QUESTIONS[step]
    return f"{INTRO[request.kind]}\n\n{text}" if first else text


def _tour_label(request: GroupRequest, tours: Sequence[PropertyData]) -> str | None:
    by_code = {t.code: t for t in tours}
    if request.tour_code in by_code:
        tour = by_code[request.tour_code]
        return f"*{tour.title}* ({tour.code})"
    return request.tour_note


def _fields(request: GroupRequest, tours: Sequence[PropertyData]) -> list[tuple[str, str]]:
    people = str(request.people) if request.people is not None else request.people_note
    when = (
        request.tour_date.strftime(DATE_FORMAT)
        if request.tour_date is not None
        else request.date_note
    )
    rows = [
        ("Agência ou grupo", request.name),
        ("Passeio", _tour_label(request, tours)),
        ("Data", when),
        ("Pessoas", people),
    ]
    return [(label, value) for label, value in rows if value]


def recap(request: GroupRequest, tours: Sequence[PropertyData], closing: str | None = None) -> str:
    """Resumo ao viajante: só o que ele disse e o título/código do catálogo."""
    lines = [f"• {label}: {value}" for label, value in _fields(request, tours)]
    end = closing or CLOSING[request.kind]
    return "\n\n".join([RECAP_TITLE[request.kind], "\n".join(lines), end])


def summary_note(request: GroupRequest, tours: Sequence[PropertyData]) -> str:
    """Observação da passagem (uma linha, vai no aviso ao consultor)."""
    parts = [f"{label.lower()}: {value}" for label, value in _fields(request, tours)]
    return f"{SUMMARY_LABEL[request.kind]} — " + "; ".join(parts)
