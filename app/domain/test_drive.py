"""Test-drive da agência de turismo pelo link do operador (D112). Puro, sem I/O.

O operador cria um link para uma agência de passeios (a de demonstração ou uma real que está
avaliando o produto), com validade, cota de mensagens e modo de exibição. Cada visitante do
link ganha um telefone fictício próprio, na faixa do simulador (nunca enviado à Meta): as
conversas não se misturam, e o que elas geram (contato, conversa, passagem) é apagado quando o
link vence ou é revogado.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import Final

from app.domain.render import br_date
from app.domain.simulation import SIMULATED_PREFIX

TEST_DRIVE_PREFIX: Final = f"{SIMULATED_PREFIX}9"
"""+55 00 99999-09xxxx: dentro da faixa do simulador (respostas `simulated`, passagem sem aviso
pelo WhatsApp), mas com 15 dígitos, separada das personas do `/operador/simulador` (13)."""
TEST_DRIVE_DIGITS: Final = 4
DEFAULT_MAX_MESSAGES: Final = 200
MIN_MAX_MESSAGES: Final = 10
MAX_MAX_MESSAGES: Final = 2000
QUOTA_WARNING_RATIO: Final = 0.8
MAX_LABEL: Final = 120


class Mode(StrEnum):
    CLIENTE = "cliente"
    """Chat limpo estilo WhatsApp, só a conversa e o campo de digitação (D125)."""
    APRESENTACAO = "apresentacao"
    """Chat e, ao lado, o que o assistente anotou, decidiu e protegeu."""


MODE_LABELS: Final = {
    Mode.CLIENTE: "Modo Cliente (só a conversa)",
    Mode.APRESENTACAO: "Modo Apresentação (conversa + o que o assistente anotou)",
}
VALIDITY: Final = {
    "4h": (timedelta(hours=4), "4 horas"),
    "3d": (timedelta(days=3), "3 dias"),
    "7d": (timedelta(days=7), "7 dias"),
}
DEFAULT_VALIDITY: Final = "3d"


class LinkFormError(ValueError):
    """Mensagem pronta para o formulário do operador."""


@dataclass(frozen=True)
class LinkRequest:
    label: str
    validity: timedelta
    max_messages: int
    mode: Mode


def parse_link_form(label: str, validity: str, max_messages: str, mode: str) -> LinkRequest:
    clean = " ".join(label.split())[:MAX_LABEL]
    if not clean:
        raise LinkFormError("Dê um nome ao link (ex.: test-drive da Agência X).")
    if validity not in VALIDITY:
        raise LinkFormError("Escolha a validade: 4 horas, 3 dias ou 7 dias.")
    try:
        cap = int(max_messages.strip() or DEFAULT_MAX_MESSAGES)
    except ValueError as exc:
        raise LinkFormError("O limite de mensagens precisa ser um número.") from exc
    if not MIN_MAX_MESSAGES <= cap <= MAX_MAX_MESSAGES:
        raise LinkFormError(
            f"O limite de mensagens vai de {MIN_MAX_MESSAGES} a {MAX_MAX_MESSAGES}."
        )
    try:
        chosen = Mode(mode)
    except ValueError as exc:
        raise LinkFormError("Escolha o Modo Cliente ou o Modo Apresentação.") from exc
    return LinkRequest(clean, VALIDITY[validity][0], cap, chosen)


def new_visitor_phone() -> str:
    """Telefone fictício de um visitante (E.164 com `+`)."""
    suffix = "".join(secrets.choice("0123456789") for _ in range(TEST_DRIVE_DIGITS))
    return f"+{TEST_DRIVE_PREFIX}{suffix}"


def is_test_drive_phone(phone: str | None) -> bool:
    digits = (phone or "").removeprefix("+")
    return digits.startswith(TEST_DRIVE_PREFIX) and len(digits) == len(TEST_DRIVE_PREFIX) + (
        TEST_DRIVE_DIGITS
    )


def quota_warning(used: int, cap: int) -> str | None:
    """Aviso discreto a partir de 80% da cota do link."""
    if cap <= 0 or used < cap * QUOTA_WARNING_RATIO:
        return None
    left = max(cap - used, 0)
    return f"Restam {left} de {cap} mensagens neste link de teste."


QUOTA_EXHAUSTED: Final = (
    "Este link de teste chegou ao limite de mensagens. Peça um novo link à equipe do "
    "Assistente Certo para continuar."
)
LINK_CLOSED: Final = (
    "Este link de teste venceu ou foi encerrado. Peça um novo link à equipe do Assistente "
    "Certo para continuar."
)


def next_saturday(today: date) -> date:
    """Sábado seguinte (nunca hoje): a sugestão de data nunca fica no passado."""
    days = (5 - today.weekday()) % 7 or 7
    return today + timedelta(days=days)


INTERACTIVE_BUTTONS: Final = False
"""D125: no Modo Cliente o visitante navega só digitando (número, ordinal ou texto), como no
celular. Botões dentro do balão ficam para uma fase futura, sempre com equivalente digitado; as
opções continuam no estado da conversa e na API, só não são desenhadas."""


def suggestions(today: date) -> tuple[str, ...]:
    """Sugestões de turismo para o visitante tocar; a data é sempre futura."""
    day = br_date(next_saturday(today))[:5]
    return (
        "Quais passeios vocês têm?",
        "Qual é o mais tranquilo?",
        f"Somos 4 pessoas no dia {day}, quanto fica?",
        "Quero falar com um consultor",
    )
