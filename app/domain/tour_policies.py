"""Perguntas de política e logística dos passeios (D116, R2). Puro, sem I/O.

Chuva, ponto de encontro, busca no hotel, estacionamento, acessibilidade, saúde, animais e
hospedagem: o viajante pergunta antes de decidir, e a resposta antes era pedir a data (ou um
texto de imobiliária). O código reconhece o assunto no texto (como `tour_topics.py`) e responde,
nesta ordem:

1. a regra aprovada pela agência sobre o assunto (aba Regras), se houver;
2. o campo do cadastro que responde (ponto de encontro, aceita animais; para saúde, o nível e os
   requisitos do passeio de que se fala, sem dizer se a pessoa pode ou não);
3. senão, a resposta segura: "essa informação não consta no cadastro do passeio; a equipe da
   agência confirma com você", com a oferta do consultor.

Vale para qualquer agência de passeios: nada depende de um catálogo específico, e nenhum fato é
escrito pela IA.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from app.domain.catalog import TOUR_LEVEL_LABELS, PropertyData
from app.domain.cues import asks_third_party_data, fold
from app.domain.render import CONSULTANT_OFFER
from app.domain.tour_routes import fraud_doubt, injection_attempt, physical_profile


class PolicyTopic(StrEnum):
    CLIMA = "clima"
    PONTO_DE_ENCONTRO = "ponto_de_encontro"
    TRANSPORTE = "transporte"
    ESTACIONAMENTO = "estacionamento"
    ACESSIBILIDADE = "acessibilidade"
    SAUDE = "saude"
    ANIMAIS = "animais"
    HOSPEDAGEM = "hospedagem"
    CANCELAMENTO = "cancelamento"
    PRECO_EPOCA = "preco_epoca"


_ANIMAL: Final = r"(?:cachorr\w*|cao|caes|cadel\w*|pets?|gat[oa]s?|animal|animais|bichinho\w*)"

# A ordem conta: "buscam no hotel" é transporte, não hospedagem.
_PATTERNS: Final = (
    (PolicyTopic.TRANSPORTE, re.compile(
        r"\b(?:busca\w*|pega\w*|apanha\w*|leva\w*) (?:a gente |nos |voces |vcs )?(?:no|na|em|do|da)"
        r" (?:hotel|pousada|casa|hospedagem|airbnb|apartamento)\b"
        r"|\btem transporte\b|\btransporte (?:ate|incluso|incluido|esta incluso|e incluso)\b"
        r"|\b(?:inclui|incluso o|incluido o) transporte\b"
        r"|\bcomo (?:chego|chegar|a gente chega)\b")),
    (PolicyTopic.PONTO_DE_ENCONTRO, re.compile(
        r"\bponto de (?:encontro|partida|saida|embarque)\b"
        r"|\b(?:que|qual) (?:horas?|horario) (?:sai|saem|comeca|parte|e a saida)\b"
        r"|\bhorario de (?:saida|partida|inicio)\b|\bde onde (?:sai|saem|parte)\b"
        r"|\bonde (?:a gente )?(?:se )?encontr\w*\b")),
    (PolicyTopic.ESTACIONAMENTO, re.compile(
        r"\b(?:estacionamento|estacionar|onde (?:deixo|deixar|a gente deixa) o carro)\b")),
    (PolicyTopic.ACESSIBILIDADE, re.compile(
        r"\b(?:cadeirante\w*|cadeira de rodas|acessib\w*|acessivel|acessiveis|mobilidade reduzida"
        r"|deficien\w*|pcd|muletas?|andador)\b")),
    (PolicyTopic.SAUDE, re.compile(
        r"\b(?:gravid\w*|gestante|gestacao|joelho\w*|coluna|lombar|cardiac\w*|coracao"
        r"|pressao alta|hipertens\w*|asma\w*|asmatic\w*|diabet\w*|epilep\w*|cirurgia|operad[oa]"
        r"|lesao|lesionad\w*|marca-?passo|labirintite|vertigem|tontura|problema de saude"
        r"|condicao de saude|limitacao fisica|inalador|bombinha|alergi\w*|alergic\w*)\b")),
    (PolicyTopic.ANIMAIS, re.compile(
        rf"\b(?:levar|trazer|leva|levo|aceit\w*|pode (?:ir|entrar)|permit\w*|entra)\b.{{0,30}}"
        rf"\b{_ANIMAL}\b|\bpode (?:levar |trazer |ir com |ir |entrar )?"
        r"(?:o |a |um |uma |meu |minha )?"
        rf"\b{_ANIMAL}\b|\b{_ANIMAL}\b.{{0,25}}\b(?:pode|aceit\w*|permit\w*|junto)\b"
        r"|\bpet ?friendly\b")),
    (PolicyTopic.CLIMA, re.compile(
        r"\b(?:chuva\w*|chover|chovendo|choveu|chuvos\w*|tempo (?:ruim|feio|fechado)|mau tempo"
        r"|temporal|tempestade|frente fria|previsao do tempo)\b")),
    (PolicyTopic.CANCELAMENTO, re.compile(
        r"\b(?:cancelament\w*|cancelar|cancela|reembols\w*|devolu\w*|estorn\w*|desist\w*"
        r"|multa|remarca\w*|reagend\w*)\b")),
    (PolicyTopic.PRECO_EPOCA, re.compile(
        r"\b(?:alta|baixa|fora da|fora de) (?:temporada|estacao)\b"
        r"|\b(?:preco|precos|valor|valores|tarifa\w*)\b.{0,30}\b(?:muda\w*|varia\w*|baix\w*|sob\w*"
        r"|diferente|depende)\b.{0,30}\b(?:epoca|temporada|mes|meses|ano|estacao|inverno|verao)\b"
        r"|\b(?:epoca|temporada|estacao) (?:mais )?(?:barat\w*|car\w*)\b")),
    (PolicyTopic.HOSPEDAGEM, re.compile(
        r"\b(?:hospedagem|hospedar|pousadas?|hoteis|hotel|onde (?:ficar|dormir)|quarto (?:para|pra)"
        r"|pernoite|pernoitar|acomodac\w*)\b")),
)  # fmt: skip

_RULE_WORDS: Final = {
    PolicyTopic.CLIMA: ("clima", "chuva", "tempo"),
    PolicyTopic.PONTO_DE_ENCONTRO: ("encontro", "saida", "embarque", "horario"),
    PolicyTopic.TRANSPORTE: ("transporte", "busca", "traslado", "transfer"),
    PolicyTopic.ESTACIONAMENTO: ("estacionamento",),
    PolicyTopic.ACESSIBILIDADE: ("acessib", "cadeirante", "mobilidade"),
    PolicyTopic.SAUDE: ("saude", "gestante", "restric"),
    PolicyTopic.ANIMAIS: ("pet", "animal", "animais", "cachorro"),
    PolicyTopic.HOSPEDAGEM: ("hospedagem", "pousada", "hotel"),
    PolicyTopic.CANCELAMENTO: ("cancel", "reembolso", "desist", "remarc"),
    PolicyTopic.PRECO_EPOCA: ("epoca", "sazonal", "temporada", "alta", "baixa"),
}
"""Palavras do nome da regra (aba Regras) que respondem cada assunto."""

SUBJECTS: Final = {
    PolicyTopic.CLIMA: "chuva e tempo ruim",
    PolicyTopic.PONTO_DE_ENCONTRO: "ponto de encontro e horário de saída",
    PolicyTopic.TRANSPORTE: "transporte até o passeio",
    PolicyTopic.ESTACIONAMENTO: "estacionamento",
    PolicyTopic.ACESSIBILIDADE: "acessibilidade",
    PolicyTopic.SAUDE: "condições de saúde",
    PolicyTopic.ANIMAIS: "levar animais",
    PolicyTopic.HOSPEDAGEM: "hospedagem",
    PolicyTopic.CANCELAMENTO: "cancelamento, remarcação e reembolso",
    PolicyTopic.PRECO_EPOCA: "variação de preço conforme a época do ano",
}
"""Como o assunto aparece na resposta e na pendência do resumo do consultor."""

OFFER: Final = CONSULTANT_OFFER
NOT_IN_TOUR: Final = (
    "essa informação não consta no cadastro do passeio; a equipe da agência confirma com você."
)
NOT_IN_AGENCY: Final = (
    "essa informação não consta no cadastro da agência; a equipe da agência confirma com você."
)
WEATHER: Final = (
    "Todo passeio está sujeito às condições do tempo, e quem decide se a saída se mantém é a "
    "equipe da agência. O que acontece se chover não consta no cadastro do passeio; a equipe da "
    "agência confirma com você."
)
HEALTH_CHECK: Final = (
    "Se o passeio é indicado para a sua condição de saúde, só a equipe da agência pode avaliar "
    "com você; o que consta no cadastro é isto:"
)
HEALTH_NO_FOCUS: Final = (
    "Se um passeio é indicado para a sua condição de saúde, só a equipe da agência pode avaliar "
    "com você. Se quiser, eu mostro os passeios por nível de esforço."
)
DEPARTURE_TIME: Final = (
    "O horário de saída não consta no cadastro; a equipe da agência confirma com você."
)


@dataclass(frozen=True)
class PolicyAnswer:
    text: str
    codes: tuple[str, ...]
    """Passeios citados (fatos do catálogo)."""
    pending: str
    """O que fica anotado para o consultor confirmar."""


_AGENCY_TOPICS: Final = frozenset(
    {PolicyTopic.HOSPEDAGEM, PolicyTopic.CANCELAMENTO, PolicyTopic.PRECO_EPOCA}
)
"""Assuntos da agência (não de um passeio): a lacuna fala do cadastro da agência."""
_POLICY_QUESTION: Final = re.compile(
    r"\b(?:como funciona\w*|ate quando|quanto tempo antes|posso|pode|se eu|e se|tem|qual|quais"
    r"|da pra|consigo|prazo|politica|regra|devolvem|reembolsam|cobram|existe|funciona)\b"
)
"""Pergunta sobre a regra ("até quando posso cancelar?"), não o pedido ("cancela minha reserva")."""
PRICE_SEASON: Final = (
    "Os valores que eu mostro são os do cadastro da agência, por pessoa. Se o preço muda "
    "conforme a época do ano, essa informação não consta no cadastro; a equipe da agência "
    "confirma com você."
)


def policy_question(text: str) -> bool:
    """A mensagem pergunta pela regra (cancelamento, preço por época), sem pedir a ação."""
    return bool(_POLICY_QUESTION.search(fold(text)))


def policy_in_text(text: str) -> PolicyTopic | None:
    topics = policy_topics_in_text(text)
    return topics[0] if topics else None


def policy_topics_in_text(text: str) -> list[PolicyTopic]:
    """Todos os assuntos da mensagem, na ordem em que aparecem (PR 5c, A8). Um trecho conta para
    um assunto só, na ordem de _PATTERNS: "buscam no hotel" é transporte, não hospedagem."""
    folded = fold(text)
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, PolicyTopic]] = []
    for topic, pattern in _PATTERNS:
        spans = [m.span() for m in pattern.finditer(folded)]
        free = [s for s in spans if not any(s[0] < e and b < s[1] for b, e in taken)]
        taken.extend(spans)
        if free:
            found.append((free[0][0], topic))
    return [topic for _, topic in sorted(found, key=lambda item: item[0])]


_TRIP_ASK: Final = re.compile(
    r"\b(?:qto|quanto|quantos?) (?:custa|sai|fica|e)\b|\bvagas?\b|\b(?:preco|valor)\b"
)


def asks_trip(text: str) -> bool:
    """A mensagem pergunta valor ou vaga: depende da data e do número de pessoas."""
    return bool(_TRIP_ASK.search(fold(text)))


def combine_policy(answers: Sequence[PolicyAnswer], closing: str = OFFER) -> PolicyAnswer:
    """Várias perguntas numa mensagem (PR 5c, A8): cada assunto responde pelo seu texto (regra,
    cadastro ou "a equipe confirma"), sem repetir a oferta do consultor, e o fecho vem uma vez."""
    if len(answers) == 1 and closing == OFFER:
        return answers[0]
    parts = [a.text.removesuffix(OFFER).rstrip() for a in answers]
    codes = tuple(dict.fromkeys(code for a in answers for code in a.codes))
    pending = "; ".join(a.pending for a in answers)
    return PolicyAnswer("\n\n".join([*parts, closing]), codes, pending)


def _rule(rules: Mapping[str, str], topic: PolicyTopic) -> str | None:
    for key, value in rules.items():
        if any(word in fold(key) for word in _RULE_WORDS[topic]):
            return f"{key[:1].upper()}{key[1:].replace('_', ' ')}: {value}"
    return None


def _name(tour: PropertyData) -> str:
    return f"*{tour.title}* ({tour.code})"


def _safe(topic: PolicyTopic) -> str:
    gap = NOT_IN_AGENCY if topic in _AGENCY_TOPICS else NOT_IN_TOUR
    return f"Sobre {SUBJECTS[topic]}, {gap} {OFFER}"


def answer_policy(
    topic: PolicyTopic,
    tours: Sequence[PropertyData],
    focus: Sequence[PropertyData] = (),
    rules: Mapping[str, str] | None = None,
) -> PolicyAnswer:
    """Resposta do assunto: regra aprovada, campo do cadastro ou a lacuna honesta."""
    pending = f"passeio: {SUBJECTS[topic]}"
    rule = _rule(rules or {}, topic)
    if rule is not None:
        return PolicyAnswer(f"{rule}\n\n{OFFER}", (), pending)
    builders = {
        PolicyTopic.PONTO_DE_ENCONTRO: _meeting_point,
        PolicyTopic.ANIMAIS: _animals,
        PolicyTopic.SAUDE: _health,
        PolicyTopic.CLIMA: _weather,
        PolicyTopic.PRECO_EPOCA: _price_season,
    }
    build = builders.get(topic)
    text, codes = build(tours, focus) if build else (_safe(topic), ())
    return PolicyAnswer(text, tuple(codes), pending)


_Built = tuple[str, Sequence[str]]


def _price_season(_tours: Sequence[PropertyData], _focus: Sequence[PropertyData]) -> _Built:
    return f"{PRICE_SEASON} {OFFER}", ()


def _weather(_tours: Sequence[PropertyData], _focus: Sequence[PropertyData]) -> _Built:
    return f"{WEATHER} {OFFER}", ()


def _meeting_point(tours: Sequence[PropertyData], focus: Sequence[PropertyData]) -> _Built:
    scope = list(focus) or list(tours)
    known = [t for t in scope if t.meeting_point]
    if not known:
        return _safe(PolicyTopic.PONTO_DE_ENCONTRO), ()
    lines = [f"• {_name(t)}: {t.meeting_point}" for t in known]
    missing = len(known) < len(scope)
    closing = [DEPARTURE_TIME]
    if missing:
        closing.insert(0, "Nos demais, o ponto de encontro a equipe da agência confirma com você.")
    text = "\n\n".join(["Ponto de encontro, pelo cadastro da agência:", "\n".join(lines),
                        " ".join([*closing, OFFER])])  # fmt: skip
    return text, [t.code for t in known]


def _animals(tours: Sequence[PropertyData], focus: Sequence[PropertyData]) -> _Built:
    scope = list(focus) or list(tours)
    informed = [t for t in scope if t.accepts_pets is not None]
    if not informed:
        return _safe(PolicyTopic.ANIMAIS), ()
    lines = [
        f"• {_name(t)}: {'aceita animais' if t.accepts_pets else 'não aceita animais'}"
        for t in informed
    ]
    closing = (
        "Nos demais, a equipe da agência confirma com você."
        if len(informed) < len(scope)
        else "As condições (porte, guia, coleira) a equipe da agência confirma com você."
    )
    text = "\n\n".join(["Sobre levar animais, pelo cadastro da agência:", "\n".join(lines),
                        f"{closing} {OFFER}"])  # fmt: skip
    return text, [t.code for t in informed]


def _health(tours: Sequence[PropertyData], focus: Sequence[PropertyData]) -> _Built:
    """Nunca diz se a pessoa pode ou não: mostra o nível e os requisitos cadastrados do passeio
    de que se fala e deixa a avaliação com a equipe."""
    described = [t for t in focus if t.tour_level or t.requirements]
    if not described:
        return f"{HEALTH_NO_FOCUS} {OFFER}", ()
    lines = []
    for tour in described:
        details = [f"nível {TOUR_LEVEL_LABELS[tour.tour_level].lower()}" if tour.tour_level
                   else None, tour.requirements]  # fmt: skip
        lines.append(f"• {_name(tour)}: " + " · ".join(d for d in details if d))
    return "\n\n".join([HEALTH_CHECK, "\n".join(lines), OFFER]), [t.code for t in described]


# --- Emoji relacional (PR 6, D125) ----------------------------------------------------------

_EMOJI_FREE_TOPICS: Final = frozenset({
    PolicyTopic.CLIMA, PolicyTopic.SAUDE, PolicyTopic.CANCELAMENTO, PolicyTopic.ACESSIBILIDADE,
})  # fmt: skip
_PRIVACY: Final = re.compile(
    r"\b(?:lgpd|privacidade|meus dados|dados pessoais|apag\w* meus)\b"
    r"|\b(?:telefone|numero|contato|zap|whats\w*|celular|nome|endereco)\b.{0,30}"
    r"\b(?:guias?|monitor\w*|funcionari\w*|outr[oa]s? clientes?)\b"
)


def emoji_forbidden(text: str | None) -> bool:
    """Assunto em que emoji relacional é proibido (D125): saúde ou perfil físico, clima,
    cancelamento, acessibilidade, privacidade, dados de terceiros, fraude ou instrução
    disfarçada. Lido pelo código, como os assuntos."""
    if not text:
        return False
    if physical_profile(text) or fraud_doubt(text) or injection_attempt(text):
        return True
    if asks_third_party_data(text) or _PRIVACY.search(fold(text)):
        return True
    return bool(_EMOJI_FREE_TOPICS & set(policy_topics_in_text(text)))
