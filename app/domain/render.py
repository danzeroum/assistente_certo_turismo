"""Textos montados pelo código (Jinja): cards, perguntas, respostas e avisos (RF08).

Valores, datas, códigos e o aviso legal só existem aqui; o LLM nunca os escreve.
Puro: os templates vivem neste módulo, sem leitura de arquivo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Final

from jinja2 import Environment, StrictUndefined, select_autoescape

from app.domain import money, tour_style
from app.domain.catalog import (
    TOUR_CATEGORY_LABELS,
    TOUR_LEVEL_LABELS,
    TYPE_LABELS,
    PropertyData,
    PropertyType,
    RateData,
    TourPace,
)
from app.domain.institutional import institutional_lines
from app.domain.listing import ListingOffer, ListingOutcome, monthly_total_cents
from app.domain.modality import CLIENT_WORDS, LABELS, TOUR_MODALITIES, Modality, join_options
from app.domain.pricing import Flag, Quote, Stay
from app.domain.search import Offer, SearchOutcome
from app.domain.state import Slots
from app.domain.tour_price import group_price_text, unit_price_text
from app.domain.tours import TourOffer, TourOutcome
from app.domain.visit_chat import long_label, slot_label

LEGAL_NOTICE: Final = "Valores estimados e disponibilidade sujeitos à confirmação do consultor."

_env = Environment(
    # Templates em texto puro de WhatsApp: escape de HTML só para arquivos .html/.xml.
    autoescape=select_autoescape(enabled_extensions=("html", "xml"), default_for_string=False),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


brl: Final = money.brl
"""Reexportado (PR 4): o formato do dinheiro mora em `money.py`, usado também pelo preço."""


def br_date(day: date) -> str:
    return day.strftime("%d/%m/%Y")


def plural(count: int, singular: str, plural_form: str) -> str:
    return f"{count} {singular if count == 1 else plural_form}"


_env.filters.update(brl=brl, br_date=br_date)

_CARD = _env.from_string(
    """*{{ p.title }}* ({{ p.code }})
Até {{ p.max_guests }} pessoas{% if p.neighborhood %} · {{ p.neighborhood }}{% endif %}

{% if pkg and full_package %}
Esta casa só aluga o pacote {{ pkg.name }} completo: {{ pkg.start_date | br_date }} a {{ pkg.end_date | br_date }}, {{ pkg.total_cents | brl }}.
Estimativa com o pacote completo: {{ q.total_cents | brl }}
{% elif pkg %}
Estimativa: {{ q.total_cents | brl }} ({{ nights }}, {{ check_in | br_date }} a {{ check_out | br_date }}), com o pacote {{ pkg.name }}
{% else %}
Estimativa: {{ q.total_cents | brl }} ({{ nights }}, {{ check_in | br_date }} a {{ check_out | br_date }})
{% endif %}
{% if min_nights %}
Mínimo de {{ min_nights }} noites neste período.
{% endif %}
{% if over_budget %}
Acima do orçamento informado.
{% endif %}
{% if not confirmed %}
Disponibilidade a confirmar com o consultor.
{% endif %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)


def render_card(offer: Offer, check_in: date, check_out: date) -> str:
    q = offer.quote
    return _CARD.render(
        p=offer.property,
        q=q,
        pkg=q.package,
        full_package=Flag.REQUIRES_FULL_PACKAGE in q.flags,
        min_nights=q.min_nights_required if Flag.BELOW_MIN_NIGHTS in q.flags else None,
        nights=plural(q.nights, "noite", "noites"),
        check_in=check_in,
        check_out=check_out,
        over_budget=offer.over_budget,
        confirmed=offer.availability_confirmed,
    ).strip()


def render_offers(outcome: SearchOutcome, check_in: date, check_out: date) -> str:
    """Cards numerados (o hóspede pode dizer "a segunda") + aviso legal, sempre."""
    blocks = [
        f"{index}) {render_card(offer, check_in, check_out)}"
        for index, offer in enumerate(outcome.offers, start=1)
    ]
    header = []
    if outcome.over_budget:
        header.append("Não encontrei casas dentro do orçamento; estas são as mais próximas:")
    # D079: com o calendário do dia não atualizado, cada card já diz "Disponibilidade a
    # confirmar com o corretor."; o aviso geral sobre a imobiliária saiu (soava como falha).
    return "\n\n".join([*header, *blocks, LEGAL_NOTICE])


_QUOTE_CARD = _env.from_string(
    """*{{ p.title }}* ({{ p.code }})
{{ details }}

{% if pkg %}
Pacote *{{ pkg.name }}*: {{ pkg.start_date | br_date }} a {{ pkg.end_date | br_date }}, {{ pkg.total_cents | brl }}
{% endif %}
Estimativa: {{ q.total_cents | brl }} ({{ nights }}, {{ check_in | br_date }} a {{ check_out | br_date }})
{% if min_nights %}
Mínimo de {{ min_nights }} noites neste período.
{% endif %}
{% if cleaning %}
Taxa de limpeza: {{ cleaning | brl }}.
{% endif %}
{% if not confirmed %}
Disponibilidade a confirmar com o consultor.
{% endif %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)


def render_quote_card(
    prop: PropertyData, quote_: Quote, stay: Stay, *, confirmed: bool = True
) -> str:
    """Card determinístico da cotação por código citado (D068): valores só do cálculo, nome e valor
    do pacote quando houver, taxa de limpeza quando existir e aviso legal sempre. Com as datas
    vencidas (RF13), avisa que a disponibilidade é a confirmar, como o card da busca."""
    details = _listing_details(prop)
    if prop.max_guests is not None:
        capacity = f"Até {prop.max_guests} pessoas"
        details = f"{details} · {capacity}" if details else capacity
    text = _QUOTE_CARD.render(
        p=prop,
        q=quote_,
        pkg=quote_.package,
        min_nights=quote_.min_nights_required,
        nights=plural(quote_.nights, "noite", "noites"),
        check_in=stay.check_in,
        check_out=stay.check_out,
        cleaning=quote_.cleaning_fee_cents if quote_.cleaning_fee_cents else None,
        details=details,
        confirmed=confirmed,
    ).strip()
    return f"{text}\n\n{LEGAL_NOTICE}"


# --- Venda e locação anual (D052) ----------------------------------------------------

_LISTING_CARD = _env.from_string(
    """*{{ p.title }}* ({{ p.code }})
{{ details }}
{% if venda %}
Valor de venda: {{ o.price_cents | brl }}
{% else %}
Aluguel: {{ o.price_cents | brl }} por mês
{% endif %}
{% if fees %}
{{ fees }}
{% endif %}
{% if total %}
Total mensal estimado: {{ total | brl }}
{% endif %}
{% if o.over_budget %}
Acima do valor informado.
{% elif o.within_margin %}
Até 10% acima do valor informado.
{% endif %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)


def _listing_details(prop: PropertyData) -> str:
    parts = [TYPE_LABELS[prop.property_type]] if prop.property_type else []
    if prop.bedrooms:
        parts.append(plural(prop.bedrooms, "quarto", "quartos"))
    if prop.parking_spots:
        parts.append(plural(prop.parking_spots, "vaga", "vagas"))
    if prop.neighborhood:
        parts.append(prop.neighborhood)
    return " · ".join(parts)


def _fees(prop: PropertyData) -> str:
    parts = []
    if prop.condo_fee_cents is not None:
        parts.append(f"Condomínio: {brl(prop.condo_fee_cents)} por mês")
    if prop.iptu_cents is not None:
        parts.append(f"IPTU: {brl(prop.iptu_cents)} por mês")
    return " · ".join(parts)


def render_listing_card(offer: ListingOffer) -> str:
    prop = offer.property
    return _LISTING_CARD.render(
        p=prop, o=offer, venda=offer.modality is Modality.VENDA, details=_listing_details(prop),
        fees=_fees(prop), total=monthly_total_cents(offer),
    ).strip()  # fmt: skip


_BRIEF = _env.from_string(
    """*{{ p.title }}* ({{ p.code }})
{% if details %}
{{ details }}
{% endif %}
{% for line in prices %}
{{ line }}
{% endfor %}
{% if p.photos_url %}
Fotos: {{ p.photos_url }}
{% endif %}"""
)
SEASON_PRICE_LINE: Final = "Temporada: o valor depende das datas; o consultor confirma."


def _brief_prices(prop: PropertyData, enabled: Sequence[Modality]) -> list[str]:
    lines = []
    for modality in enabled:
        if not prop.offers(modality):
            continue
        price = prop.price_for(modality)
        if modality is Modality.VENDA and price is not None:
            lines.append(f"Valor de venda: {brl(price)}")
        elif modality is Modality.LOCACAO_ANUAL and price is not None:
            lines.append(f"Aluguel: {brl(price)} por mês")
        elif modality is Modality.TEMPORADA:
            lines.append(SEASON_PRICE_LINE)
        elif modality is Modality.PASSEIO and price is not None:
            lines.append(f"Valor: {unit_price_text(price)}")
    if any(prop.offers(m) for m in enabled if m is not Modality.TEMPORADA) and _fees(prop):
        lines.append(_fees(prop))  # D080: condomínio e IPTU do cadastro no resumo
    total = _monthly_total(prop) if Modality.LOCACAO_ANUAL in enabled else None
    if total is not None:
        lines.append(f"Total mensal estimado: {brl(total)}")
    return lines


def _monthly_total(prop: PropertyData) -> int | None:
    """Aluguel + condomínio + IPTU, só com as três parcelas no cadastro (D052/D080)."""
    parts = (prop.monthly_rent_cents, prop.condo_fee_cents, prop.iptu_cents)
    if not prop.offers(Modality.LOCACAO_ANUAL) or any(p is None for p in parts):
        return None
    return sum(p for p in parts if p is not None)


def render_brief(prop: PropertyData, enabled: Sequence[Modality]) -> str:
    """Imóvel citado pelo código, sem busca antes (D060): título, tipo/bairro e o preço de cada
    modalidade atendida, todos do cadastro aprovado, + aviso legal."""
    if prop.offers(Modality.PASSEIO):  # PR 6 (D125): a mesma ficha rica do menu
        return render_tour_detail(prop, prices=True)
    card = _BRIEF.render(
        p=prop, details=_listing_details(prop), prices=_brief_prices(prop, enabled)
    ).strip()
    return f"{card}\n\n{LEGAL_NOTICE}"


def render_listings(outcome: ListingOutcome) -> str:
    """Cards numerados de venda ou locação anual + aviso legal, sempre."""
    blocks = [
        f"{index}) {render_listing_card(offer)}"
        for index, offer in enumerate(outcome.offers, start=1)
    ]
    header = []
    if outcome.over_budget:
        header.append(
            "Não encontrei imóveis dentro do valor informado; estes são os mais próximos:"
        )
    return "\n\n".join([*header, *blocks, LEGAL_NOTICE])


def ask_modality(enabled: Sequence[Modality]) -> str:
    options = join_options([CLIENT_WORDS[m] for m in enabled])
    if Modality.PASSEIO in enabled:
        return f"Para eu te ajudar melhor: você procura {options}?"
    return f"Para eu te ajudar melhor: você procura imóvel para {options}?"


TOUR_ONLY_SCOPE: Final = (
    "Por aqui atendemos passeios, pacotes e roteiros. Se quiser, me conte que passeio procura, "
    "ou peça para falar com um consultor."
)
TOUR_HOLIDAY_NOTICE: Final = (
    "Disponibilidade e valores em feriado, a equipe da agência confirma com você."
)


def tour_holiday_question(label: str, example: date, rule: str | None = None) -> str:
    """Feriado de vários dias (PR 5, A4): não escolhe o dia pelo viajante; pergunta qual."""
    return (
        f"{rule or TOUR_HOLIDAY_NOTICE}\n\n"
        f"Em qual dia {label} você quer fazer o passeio? (ex.: {example.strftime('%d/%m')})"
    )


def unsupported_modality(requested: Modality, enabled: Sequence[Modality]) -> str:
    """Pediu modalidade que a imobiliária não faz ou em que não tem imóvel cadastrado (D079):
    diz que não há opções na base, o que ela atende e oferece o corretor, sem trocar de
    modalidade nem abrir passagem sozinho."""
    if enabled and set(enabled) <= TOUR_MODALITIES:
        return TOUR_ONLY_SCOPE  # D113: nada de imóvel, aluguel ou compra para o viajante
    wanted = {Modality.TEMPORADA: "aluguel por temporada", Modality.LOCACAO_ANUAL: "locação anual",
              Modality.VENDA: "compra", Modality.PASSEIO: "passeios"}[requested]  # fmt: skip
    works = join_options([LABELS[m].lower() for m in enabled], "e")
    return (
        f"No momento não temos opções de {wanted} na nossa base: atendemos {works}. "
        "Se quiser, me conte o que procura dentro disso, ou peça para falar com um consultor."
    )


_SCOPE_WORDS: Final = {
    Modality.TEMPORADA: "aluguel por temporada", Modality.LOCACAO_ANUAL: "locação anual",
    Modality.VENDA: "compra de imóveis", Modality.PASSEIO: "passeios, pacotes e roteiros",
}  # fmt: skip


def out_of_scope(enabled: Sequence[Modality]) -> str:
    """Assunto que não é imóvel: diz o que atendemos, sem passar ao corretor (D055)."""
    works = join_options([_SCOPE_WORDS[m] for m in enabled], "e")
    subject = "turismo" if enabled and set(enabled) <= TOUR_MODALITIES else "imóveis"
    return (
        f"Por aqui eu atendo só assuntos de {subject}: {works}. "
        "Se quiser, me conte o que procura que eu te ajudo."
    )


LISTING_QUESTION: Final = (
    "Que imóvel você procura? Me diga o tipo (casa ou apartamento), o bairro, o número de "
    "quartos ou a faixa de valor."
)
LISTING_NO_RESULTS: Final = (
    "Não encontrei imóveis na nossa base para esse pedido. Se quiser, mude o bairro, o número "
    "de quartos, o tipo ou o valor, ou peça para falar com um consultor."
)


def out_of_region(cities: Sequence[str], service_region: str) -> str:
    """Cidade fora da região atendida (D079, A08): recusa educada citando a região cadastrada,
    sem abrir passagem e com a conversa aberta para um pedido dentro dela."""
    return (
        f"No momento não atendemos {join_options(list(cities), 'nem')}: nosso atendimento cobre "
        f"{service_region.strip().rstrip('.')}. Se quiser, me conte o que procura na nossa região "
        "que eu te mostro as opções."
    )


def filter_notes(unchecked: Sequence[str], unfilterable: Sequence[str]) -> str:
    """Avisos de filtro sem dado no cadastro (D080): o que não filtrou, dito com clareza."""
    notes = []
    if unchecked:
        labels = join_options([ATTRIBUTE_LABELS.get(a, a) for a in unchecked], "e")
        notes.append(
            f"Não consta na ficha destes imóveis se {labels}; não filtrei por isso. Se for "
            "importante, peço para um consultor confirmar."
        )
    if unfilterable:
        notes.append(
            f"O cadastro não tem como filtrar por {join_options(list(unfilterable), 'e')}; os "
            "imóveis abaixo não foram filtrados por isso. Um consultor pode confirmar."
        )
    return "\n".join(notes)


ATTRIBUTE_LABELS: Final = {
    "pet": "aceita animais de estimação", "piscina": "tem piscina", "festa": "permite festas",
    "ar_quartos": "tem ar-condicionado nos quartos", "wifi": "tem wi-fi",
    "churrasqueira": "tem churrasqueira", "mobiliado": "é mobiliado", "garagem": "tem garagem",
}  # fmt: skip


def offer_groups(properties: Sequence[PropertyData]) -> list[str]:
    """ "apartamentos em Riviera de São Lourenço e casas em Centro": tipo e bairros das opções do
    catálogo, agrupados por tipo (sem tipo cadastrado: "opções")."""
    by_kind: dict[str, list[str]] = {}
    for prop in properties:
        if not prop.neighborhood:
            continue
        kind = (KIND_TERMS.get(prop.property_type) if prop.property_type else None) or "opções"
        places = by_kind.setdefault(kind, [])
        if prop.neighborhood not in places:
            places.append(prop.neighborhood)
    return [f"{kind} em {join_options(places, 'e')}" for kind, places in by_kind.items()]


def none_with_filters(kind: str | None, neighborhood: str | None, others: Sequence[str]) -> str:
    """Temporada sem opção com o tipo e/ou bairro pedidos (D080): avisa, cita o que existe para
    as mesmas datas e grupo (do catálogo) e oferece o corretor; nunca troca calado."""
    what = kind or "opções"
    where = f" em {neighborhood.strip().rstrip('.')}" if neighborhood else ""
    if others:
        tail = (
            f"Para essas datas e esse grupo tenho {join_options(list(others), 'e')}: se quiser, "
            "eu te mostro. Ou, se preferir, peço para um consultor procurar com você."
        )
    else:
        tail = "Se quiser, mude as datas ou peça para falar com um consultor."
    return f"Não encontrei {what} disponíveis{where} para esse pedido. {tail}"


def none_in_neighborhood(neighborhood: str, others: Sequence[str]) -> str:
    """Temporada sem opção no bairro pedido (D079): avisa, cita os bairros com opção para o
    mesmo pedido (do catálogo) e oferece o corretor, sem listar outro bairro por conta própria."""
    where = neighborhood.strip().rstrip(".") or "esse bairro"
    if others:
        tail = (
            f"Para essas datas e esse grupo tenho opções em {join_options(list(others), 'e')}: "
            "se quiser, eu te mostro. Ou, se preferir, peço para um consultor procurar com você."
        )
    else:
        tail = "Se quiser, mude as datas ou peça para falar com um consultor."
    return f"Não encontrei opções disponíveis em {where} para esse pedido. {tail}"


def listing_no_results(service_region: str | None) -> str:
    """Sem resultados na busca de venda/locação anual (C14/D064): além do texto padrão, cita a
    região atendida cadastrada, sem inventar imóveis nem prometer fora do escopo."""
    if not service_region:
        return LISTING_NO_RESULTS
    return (
        f"{LISTING_NO_RESULTS} Meus atendimentos cobrem {service_region.strip().rstrip('.')}. "
        "Se quiser, me diga outro bairro ou outra faixa dentro dessa área."
    )


PARTIAL_SEARCH_REFINE: Final = "Me diz se prefere compra, locação anual ou temporada, e a faixa de valor, que eu afino a busca."


def partial_search_cards(outcome: ListingOutcome) -> str:
    """Busca com filtro parcial (D064): cabeçalho explicando o critério aplicado, os cards
    normais (já com o aviso legal) e o convite de refino."""
    return "\n\n".join(
        [
            "Encontrei estas opções para o seu pedido:",
            render_listings(outcome),
            PARTIAL_SEARCH_REFINE,
        ]
    )


LISTING_ACKNOWLEDGE: Final = (
    "Fico à disposição! Se algum imóvel interessar, me diga qual, ou peça uma visita. Se quiser "
    "outras opções, é só mudar o bairro, os quartos ou o valor."
)


# --- Tipo dos imóveis na frase da IA (D054) -------------------------------------------

KIND_TERMS: Final = {
    PropertyType.CASA: "casas", PropertyType.APARTAMENTO: "apartamentos",
    PropertyType.TERRENO: "terrenos", PropertyType.COMERCIAL: "imóveis comerciais",
}  # fmt: skip
TOUR_KIND: Final = "passeios"
_OTHER_KIND_WORDS: Final = {
    TOUR_KIND: re.compile(r"\b(casas?|apartamentos?|im[oó]ve(?:l|is)|quartos?|hospedagem)\b"),
    "casas": re.compile(r"\b(apartamentos?|aptos?|coberturas?|terrenos?)\b"),
    "apartamentos": re.compile(r"\b(casas?|sobrados?|chal[eé]s?|terrenos?)\b"),
    "terrenos": re.compile(r"\b(casas?|apartamentos?|sobrados?)\b"),
    "imóveis comerciais": re.compile(r"\b(casas?|apartamentos?)\b"),
}


def kind_term(properties: Sequence[PropertyData]) -> str | None:
    """Termo para a frase da IA: o tipo comum dos imóveis oferecidos; misturados → "imóveis";
    sem tipo cadastrado (temporada antiga) → `None` (sem restrição)."""
    kinds = {p.property_type for p in properties if p.property_type is not None}
    if not kinds or len(kinds) < len({p.property_type for p in properties}):
        return None  # algum sem tipo: não restringe a frase
    return KIND_TERMS[kinds.pop()] if len(kinds) == 1 else "imóveis"


def wrong_kind(phrase: str, kind: str | None) -> list[str]:
    """Frase que chama apartamento de casa (e vice-versa) é recusada como as demais."""
    pattern = _OTHER_KIND_WORDS.get(kind or "")
    if kind == "imóveis":
        pattern = re.compile(r"\b(casas?|apartamentos?|sobrados?|terrenos?)\b")
    return ["tipo_de_imovel_errado"] if pattern and pattern.search(phrase.lower()) else []


# --- Regras aprovadas da imobiliária (aba Regras) ------------------------------------

RULE_TOPICS: Final = {
    "caução": ("caucao", "garantia", "deposito", "fiador", "seguro"),
    "pet": ("pet", "animal", "animais", "cachorro", "gato"),
    # D078 (suíte A07): perguntas de check-in/out, cancelamento e pagamento vêm da aba Regras
    # (antes "horário de check-in" caía no horário de atendimento da imobiliária).
    "check-in": ("check-in", "checkin", "check in"),
    "check-out": ("check-out", "checkout", "check out"),
    "cancelamento": ("cancelamento", "cancelar"),
    "pagamento": ("pagamento", "formas de pagar", "forma de pagar"),
}
OPERATIONAL_TOPICS: Final = ("check-in", "check-out", "cancelamento", "pagamento")


def operational_rule(rules: Mapping[str, str], question: str | None) -> str | None:
    """Regra operacional da aba Regras citada na pergunta (check-in, check-out, cancelamento,
    pagamento); `None` se a pergunta não cita nenhuma ou a imobiliária não cadastrou."""
    folded = _fold(question or "")
    for topic in OPERATIONAL_TOPICS:
        if any(word in folded for word in RULE_TOPICS[topic]):
            answer = answer_rule(rules, topic)
            if answer is not None:
                return answer
    return None


def answer_rule(rules: Mapping[str, str], topic: str | None) -> str | None:
    """Texto aprovado pela imobiliária para o assunto; `None` sem regra (vira pendência)."""
    words = RULE_TOPICS.get(topic or "", ())
    for key, value in rules.items():
        if any(word in _fold(key) for word in words):
            return f"{key[:1].upper()}{key[1:]}: {value}"
    return None


RULE_UNKNOWN: Final = (
    "Isso não consta nas regras cadastradas pela agência. Se quiser, peço para um consultor "
    "confirmar com você."
)
_RULE_SYNONYMS: Final = {
    "cachorro": "pet", "cachorra": "pet", "cao": "pet", "gato": "pet", "animal": "pet",
    "animais": "pet", "bicho": "pet", "pets": "pet", "deposito": "caucao", "fiador": "caucao",
    "garantia": "caucao", "seguro": "caucao", "taxas": "taxa", "criancas": "crianca",
    "bebes": "bebe", "menores": "menor", "cancelar": "cancelamento", "pagar": "pagamento",
}  # fmt: skip
_RULE_STOP: Final = frozenset({"para", "com", "que", "tem", "uma", "dos", "das", "nos", "nas",
                               "por", "pra", "quando", "consultar", "aplicavel", "extra"})  # fmt: skip


def _rule_words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", _fold(text))
    return {_RULE_SYNONYMS.get(w, w) for w in words if len(w) >= 3 and w not in _RULE_STOP}  # noqa: PLR2004


def matching_rules(rules: Mapping[str, str], question: str | None) -> list[str]:
    """Regras da aba Regras cujo nome casa com as palavras da pergunta (D080): "taxa extra pra
    pet?" acha `pet_taxa`, não a caução. Só as de maior casamento; vazia se nenhuma casa."""
    asked = _rule_words(question or "")
    scored = [(len(_rule_words(key) & asked), key, value) for key, value in rules.items()]
    best = max((score for score, _, _ in scored), default=0)
    if best == 0:
        return []
    return [f"{key[:1].upper()}{key[1:].replace('_', ' ')}: {value}"
            for score, key, value in scored if score == best]  # fmt: skip


def mentions_rule_topic(question: str | None, topic: str) -> bool:
    folded = _fold(question or "")
    return any(word in folded for word in RULE_TOPICS.get(topic, ()))


# --- Perguntas laterais (D056) ---------------------------------------------------------

COMMERCIAL_HANDOFF: Final = (
    "Trabalhamos com isso, sim! Um consultor vai continuar a conversa com você por aqui."
)
UNKNOWN_REFERENCE: Final = (
    "Não localizei essa referência na conversa atual; quer que eu refaça a busca ou fale com "
    "um consultor?"
)
INFO_FALLBACK: Final = (
    "Essa informação não está no meu cadastro. Se quiser, peço para alguém da equipe confirmar "
    "com você; enquanto isso, sigo com a busca ou agendo uma visita."
)
_BACK_TO_SEARCH: Final = "Se quiser, sigo com a busca ou agendo uma visita."
TOUR_INFO_FALLBACK: Final = (
    "Essa eu ainda não tenho anotada aqui, mas a equipe da agência te responde certinho. Se "
    "quiser, chamo um consultor; enquanto isso, sigo te mostrando os passeios."
)
_TOUR_BACK_TO_SEARCH: Final = "Se quiser, sigo com a busca de passeios ou chamo um consultor."


def answer_info(
    rules: Mapping[str, str],
    question: str | None,
    profile: Mapping[str, str] | None = None,
    *,
    tours: bool = False,
) -> str | None:
    """Horário, endereço, telefone, CRECI, região: o perfil institucional da imobiliária, senão o
    texto aprovado da aba Regras (D058); `None` sem nenhum dos dois (resposta curta)."""
    lines, missing = institutional_lines(profile or {}, rules, question or "")
    if not lines:
        return None
    if missing:
        lines.append(f"Sobre {join_options(missing, 'e')}, eu confirmo com a equipe.")
    return " ".join([*lines, _TOUR_BACK_TO_SEARCH if tours else _BACK_TO_SEARCH])


# --- Perguntas e respostas fixas -------------------------------------------------

QUESTIONS: Final = {
    "dates": "Para quais datas? Me diga o dia de entrada e o de saída (ex.: 28/12 a 02/01).",
    "check_in": "Qual é o dia de entrada?",
    "check_out": "Qual é o dia de saída?",
    "guests": "Para quantas pessoas, contando as crianças?",
    "budget": (
        "Entendi, vamos achar algo que caiba no seu orçamento. Até quanto você quer pagar? "
        "Me diga o valor que eu refaço a busca."
    ),
}


def ask_budget_scale(value_brl: int) -> str:
    """Valor sem escala nem modalidade (D080): confirma antes de filtrar errado."""
    return (
        f"Só para eu filtrar certo: até {brl(value_brl * 100)} por mês de aluguel, ou até "
        f"{brl(value_brl * 1000 * 100)} para compra?"
    )


PAST_DATES: Final = "Essa data já passou. Pode me dizer as datas de entrada e de saída?"
NO_RESULTS: Final = (
    "Não encontrei casas na nossa base para esse pedido. Se quiser, mude as datas, o número de "
    "pessoas ou os itens que precisa, ou peça para falar com um consultor."
)
ATTRIBUTE_UNKNOWN: Final = (
    "Essa informação não consta na ficha do imóvel. Se quiser, peço para um consultor confirmar "
    "com você."
)
"""D080: lacuna honesta. Antes, "vou confirmar com o corretor" prometia uma passagem que não
abria; agora a pendência fica no resumo e o cliente decide se quer o corretor."""


def capacity_exceeded(code: str, max_guests: int) -> str:
    """Imóvel citado não comporta o grupo (D078): a lotação vem do cadastro."""
    return f"O {code} acomoda até {plural(max_guests, 'pessoa', 'pessoas')}, então não dá para esse grupo."


QUOTE_UNAVAILABLE: Final = (
    "Esse imóvel já está reservado nessas datas. Quer que eu veja outra opção parecida "
    "ou outro período?"
)
NEED_REFERENCE: Final = (
    "De qual imóvel você está falando? Pode me dizer o número da opção ou o código."
)
NOTHING_SHOWN: Final = (
    "Ainda não te mostrei nenhum imóvel nesta conversa. Me conte o que procura (tipo, bairro, "
    "quartos, valor ou datas) que eu busco agora."
)
"""D080: pergunta sobre "a primeira", "esse", "aquele anúncio" sem lista na conversa."""


def budget_recall(budget_cents: int | None) -> str:
    """ "Mantenho o orçamento até quanto?" (D080, R8): o teto que o cliente disse, ou nenhum."""
    if budget_cents is None:
        return (
            "Você ainda não me disse um valor máximo nesta conversa. Até quanto quer pagar? "
            "Eu refaço a busca com esse teto."
        )
    return f"O teto que você me passou é {brl(budget_cents)}. Quer manter ou mudar?"


HANDOFF: Final = (
    "Vou passar sua conversa para um consultor, que continua o atendimento por aqui. "
    "Já deixei anotado o que você pediu."
)
OTHER_LANGUAGE: Final = (
    "Olá! Sou um assistente virtual e, por enquanto, atendo só em português. Um consultor vai "
    "continuar a conversa com você.\n\n"
    "Hello! I am a virtual assistant and I can only reply in Portuguese for now. "
    "A travel consultant will continue this conversation with you."
)
CONTINGENCY: Final = "Recebemos sua mensagem; um consultor responde em breve."
"""SPEC, seção 7, item 10: provedor de IA fora do ar."""
AUDIO_NOT_UNDERSTOOD: Final = (
    "Por aqui eu ainda não consigo ouvir áudios 🙂 Me escreve por favor o que você procura "
    "— ou digite 'menu' para ver as opções."
)
FALLBACK_OPENING: Final = "Separei estas opções para você:"
FALLBACK_CLOSING: Final = "Se alguma interessar, me diga qual que eu chamo um consultor."
ACKNOWLEDGE: Final = (
    "Fico à disposição! Se alguma casa interessar, me diga qual. Se quiser outras opções, "
    "é só mudar as datas, o número de pessoas ou o que precisa."
)


def question_for(missing: Sequence[str]) -> str:
    if "tour_date" in missing and "tour_people" in missing:
        return TOUR_QUESTIONS["both"]
    if missing and missing[0] in TOUR_QUESTIONS:
        return TOUR_QUESTIONS[missing[0]]
    if "check_in" in missing and "check_out" in missing:
        first = QUESTIONS["dates"]
    else:
        first = QUESTIONS[missing[0]]
    if "guests" in missing and first != QUESTIONS["guests"]:
        return f"{first} E para quantas pessoas?"
    return first


def intro(assistant_name: str, tenant_name: str, privacy_url: str) -> str:
    """RF02: toda primeira resposta se identifica como assistente virtual e traz o aviso."""
    return f"Olá! Sou {_who(assistant_name, tenant_name)}. Aviso de privacidade: {privacy_url}"


def tour_intro(assistant_name: str, tenant_name: str, privacy_url: str, *, warm: bool) -> str:
    """RF02 na agência de turismo (PR 6, D125): saudação acolhedora (com um emoji relacional só
    quando `warm`: nunca em assunto sensível) e o aviso de privacidade, discreto, logo abaixo."""
    greeting = "Olá! 🌿" if warm else "Olá!"
    return (
        f"{greeting} Sou {_who(assistant_name, tenant_name)}. Que bom ter você por aqui!\n"
        f"Aviso de privacidade: {privacy_url}"
    )


def tour_handoff(tenant_name: str, *, chosen: bool) -> str:
    """Passagem na agência de turismo (PR 6, D125): o nome da agência vem do cadastro. Com um
    passeio escolhido ("Quero reservar"), a comemoração; sem escolha, só o combinado."""
    lead = "Boa escolha! 🎉" if chosen else "Combinado!"
    return (
        f"{lead} Já deixei tudo anotado aqui e passei para a equipe da {tenant_name} continuar "
        "com você por aqui."
    )


def _who(assistant_name: str, tenant_name: str) -> str:
    """Nome do assistente do cadastro (Configurações); vazio ou o padrão "Assistente virtual"
    viram "o assistente virtual da {agência}"."""
    name = assistant_name.strip()
    if not name or _fold(name).startswith("assistente"):
        return f"o assistente virtual da {tenant_name}"
    return f"{name}, assistente virtual da {tenant_name}"


START_WELCOME: Final = "Me conte o que você procura que eu te ajudo."
"""Resposta ao `/start` do Telegram (D062): sem IA e sem mexer no pedido. Na 1ª resposta vem
depois da apresentação com o aviso de privacidade."""
START_AGAIN: Final = f"Olá! {START_WELCOME}"

RESET_CONFIRMED: Final = "Conversa reiniciada. Pode mandar a próxima simulação!"
"""Confirmação do `/reset` (D065): texto fixo, zero IA, para demos e testes no celular."""


REACTION_RECONDUCT: Final = "Qual dessas opções te interessou? Digite o número para saber mais."
"""Recondução para reação curta (C34) quando já há lista ativa ou imóvel em foco — sem abrir
corretor e sem mexer no estado."""
REACTION_NO_LIST: Final = (
    "Me conte o que você procura que eu te ajudo. Se quiser ver as opções, digite 'menu'."
)

MENU_INVALID: Final = "Desculpa, essa opção não existe. {menu}"
MENU_SEARCH_HINT: Final = (
    "Perfeito! Me diga o tipo de imóvel, o bairro e a faixa de valor que eu busco para você."
)
MENU_DETAILS_ASK: Final = (
    "Claro! Me diga qual opção você quer conhecer melhor "
    "(o nome dele ou a posição na lista que enviei)."
)
REMEMBERED_NONE: Final = (
    "Ainda não mostrei opções nesta conversa. Me conte o que procura que eu busco."
)


_AGENCY_CUES: Final = {
    "business_hours": "horario", "instagram": "instagram", "contact_email": "email",
    "about": "sobre a agencia",
}  # fmt: skip
_AGENCY_LABELS: Final = {
    "business_hours": "o horário de atendimento", "instagram": "o Instagram oficial",
    "contact_email": "o e-mail oficial", "about": "a apresentação da agência",
}  # fmt: skip
TOUR_HOURS_NOTE: Final = (
    "Fora desse horário, sua mensagem fica registrada e a equipe responde assim que voltar."
)
"""PR 6b (D126): o horário diz quando a equipe atende, sem prometer resposta imediata."""


def tour_agency_answer(
    profile: Mapping[str, str], rules: Mapping[str, str], fields: Sequence[str]
) -> str:
    """Horário, Instagram, e-mail e "quem são vocês" da agência (PR 6b, D126): só o texto do
    perfil (Configurações) ou da aba Regras; o que não está cadastrado, a equipe passa."""
    lines: list[str] = []
    missing: list[str] = []
    for field in fields:
        found, _ = institutional_lines(profile, rules, _AGENCY_CUES[field])
        if found:
            lines.extend(found)
            if field == "business_hours":
                lines.append(TOUR_HOURS_NOTE)
        else:
            missing.append(_AGENCY_LABELS[field])
    if missing:
        lines.append(
            f"Ainda não tenho anotado aqui {join_options(missing, 'e')}; a equipe da agência te "
            "passa certinho."
        )
    return "\n".join(lines) + f"\n\n{_TOUR_BACK_TO_SEARCH}"


def tour_fraud_alert(profile: Mapping[str, str]) -> str:
    """Alerta antifraude (PR 5b) com o perfil oficial da agência no Instagram, quando cadastrado
    (PR 6b): orientativo, sem dizer se a postagem é verdadeira."""
    instagram = (profile.get("instagram") or "").strip()
    if not instagram:
        return TOUR_FRAUD_ALERT
    return (
        f"{TOUR_FRAUD_ALERT.removesuffix(CONSULTANT_OFFER).rstrip()} O perfil oficial da agência "
        f"no Instagram é {instagram}. {CONSULTANT_OFFER}"
    )


def institutional_summary(
    profile: Mapping[str, str], rules: Mapping[str, str], *, tours: bool = False
) -> str:
    """Resumo institucional completo (D064, opção 9): endereço, horário, telefone, CRECI e região,
    um por linha — só o que existe no cadastro/regras; nada inventado."""
    # Pergunta canônica: traz uma cue de cada tópico para montar tudo o que existe no cadastro.
    question = "endereço horário telefone creci região atendida instagram e-mail sobre a agência"
    lines, _ = institutional_lines(profile, rules, question)
    if not lines:
        return TOUR_INFO_FALLBACK if tours else INFO_FALLBACK
    return "\n".join(lines)


# --- Atributos da casa -------------------------------------------------------------


@dataclass(frozen=True)
class AttributeSpec:
    field: str
    label: str
    kind: str  # "bool" | "count" | "meters" | "money" | "monthly" | "link"


ATTRIBUTES: Final[dict[str, AttributeSpec]] = {
    "piscina": AttributeSpec("has_pool", "piscina", "bool"),
    "pet": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "animal": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "cachorro": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita pet": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita pets": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita animais": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "aceita cachorro": AttributeSpec("accepts_pets", "aceita animais de estimação", "bool"),
    "festa": AttributeSpec("allows_parties", "permite festas", "bool"),
    "ar_quartos": AttributeSpec("ac_in_bedrooms", "ar-condicionado nos quartos", "bool"),
    "ar condicionado": AttributeSpec("ac_in_bedrooms", "ar-condicionado nos quartos", "bool"),
    "ar-condicionado": AttributeSpec("ac_in_bedrooms", "ar-condicionado nos quartos", "bool"),
    "wifi": AttributeSpec("has_wifi", "wi-fi", "bool"),
    "wi-fi": AttributeSpec("has_wifi", "wi-fi", "bool"),
    "internet": AttributeSpec("has_wifi", "wi-fi", "bool"),
    "churrasqueira": AttributeSpec("has_barbecue", "churrasqueira", "bool"),
    "quartos": AttributeSpec("bedrooms", "quartos", "count"),
    "suites": AttributeSpec("suites", "suítes", "count"),
    "banheiros": AttributeSpec("bathrooms", "banheiros", "count"),
    "vagas": AttributeSpec("parking_spots", "vagas de garagem", "count"),
    "garagem": AttributeSpec("parking_spots", "vagas de garagem", "count"),
    "praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "distancia da praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "proximidade da praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "perto da praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "distancia ate a praia": AttributeSpec("beach_distance_m", "distância até a praia", "meters"),
    "capacidade": AttributeSpec("max_guests", "capacidade", "count"),
    "capacidade maxima": AttributeSpec("max_guests", "capacidade", "count"),
    "capacidade de pessoas": AttributeSpec("max_guests", "capacidade", "count"),
    "numero de pessoas": AttributeSpec("max_guests", "capacidade", "count"),
    "quantas pessoas": AttributeSpec("max_guests", "capacidade", "count"),
    "mobiliado": AttributeSpec("furnished", "mobiliado", "bool"),
    "mobilia": AttributeSpec("furnished", "mobiliado", "bool"),
    "condominio": AttributeSpec("condo_fee_cents", "condomínio", "monthly"),
    "iptu": AttributeSpec("iptu_cents", "IPTU", "monthly"),
    "aluguel": AttributeSpec("monthly_rent_cents", "aluguel", "monthly"),
    "valor de venda": AttributeSpec("sale_price_cents", "valor de venda", "money"),
    "preco de venda": AttributeSpec("sale_price_cents", "valor de venda", "money"),
    "fotos": AttributeSpec("photos_url", "fotos", "link"),
    "foto": AttributeSpec("photos_url", "fotos", "link"),
    "link": AttributeSpec("photos_url", "fotos", "link"),
    "imagens": AttributeSpec("photos_url", "fotos", "link"),
    "video": AttributeSpec("photos_url", "fotos", "link"),
}


def fold_text(text: str) -> str:
    """Minúsculas sem acento, para comparar palavras do cliente."""
    return _fold(text)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower().replace("_", " "))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_FOLDED: Final = {_fold(key): spec for key, spec in ATTRIBUTES.items()}


def attribute_spec(asked: str | None) -> AttributeSpec | None:
    """Só casa nomes exatos: "piscina aquecida" NÃO é "piscina" (RF09: vira pendência)."""
    return _FOLDED.get(_fold(asked)) if asked else None


def _count_answer(subject: str, spec: AttributeSpec, value: object) -> str:
    if spec.field == "max_guests":
        return f"{subject} recebe até {value} pessoas."
    return f"{subject} tem {value} {spec.label}."


_ANSWERS: Final[dict[str, Callable[[str, AttributeSpec, Any], str]]] = {
    "bool": lambda subject, spec, v: f"{subject}: {spec.label}, {'sim' if v else 'não'}.",
    "count": _count_answer,
    "meters": lambda subject, _spec, v: f"{subject} fica a {v} metros da praia.",
    "money": lambda subject, spec, v: f"{subject}: {spec.label} {brl(v)}.",
    "monthly": lambda subject, spec, v: f"{subject}: {spec.label} {brl(v)} por mês.",
    "link": lambda subject, _spec, v: f"Fotos de *{subject}*: {v}",
}


def answer_attribute(prop: PropertyData, asked: str | None) -> str | None:
    """Resposta montada só com o dado da planilha; `None` quando o dado não existe (RF09)."""
    spec = attribute_spec(asked)
    if spec is None:
        return None
    value = getattr(prop, spec.field)
    if value is None:
        return None
    subject = f"{prop.title} ({prop.code})"  # sem artigo: o título pode ser "Sobrado", "Chalé"…
    return _ANSWERS[spec.kind](subject, spec, value)


_GREETING: Final = re.compile(
    r"^\s*(?:ol[aá]|oi|bom dia|boa tarde|boa noite|seja bem[- ]vind[oa])\b[^.!?\n]*?[!,.]?\s*",
    re.IGNORECASE,
)


def without_greeting(phrase: str) -> str:
    """Tira o "Olá!" do começo da frase da IA (D079): a apresentação da 1ª resposta já
    cumprimenta, e no meio da conversa o cumprimento repetido soa como recomeço."""
    rest = _GREETING.sub("", phrase, count=1).strip()
    if not rest or rest == phrase.strip():
        return phrase.strip()
    return rest[:1].upper() + rest[1:]


# --- Assuntos do imóvel com dado no cadastro (D080) -----------------------------------------

_AREA: Final = re.compile(r"(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:m²|m2\b|metros? quadrados?)", re.I)
_TOPIC_CUES: Final = {
    "capacity": ("capacidade", "quantas pessoas", "limite de hosped", "limite dela", "limite dele",
                 "cabe", "cabem", "aguenta", "comporta", "lotacao", "acomoda"),
    "area": ("metro", "metragem", "m2", "m²", "tamanho", "area construida", "area util"),
    "prices": ("valor", "preco", "quanto", "aluguel", "condominio", "iptu", "total", "mensal",
               "por mes", "custa", "custo"),
    "details": ("detalhe", "me fala mais", "fala mais", "resumo", "ficha", "mais informac",
                "tudo que", "sobre ele", "sobre ela", "sobre esse", "sobre essa", "conta mais"),
}  # fmt: skip
_GUESTS_ASKED: Final = re.compile(r"\b(\d{1,3})\s*(?:pessoas?|hospedes?|adultos?)?\b")


def attribute_topic(asked: str | None, text: str | None) -> str | None:
    """Assunto da pergunta sobre o imóvel, lido do texto do cliente e do atributo anotado."""
    folded = _fold(f"{asked or ''} {text or ''}")
    for topic, cues in _TOPIC_CUES.items():
        if any(cue in folded for cue in cues):
            return topic
    return None


def area_from_title(prop: PropertyData) -> str | None:
    """Metragem escrita no título do anúncio ("Apartamento de 73 m²"), nunca estimada."""
    match = _AREA.search(prop.title)
    return f"{match.group(1)} m²" if match else None


def _capacity_answer(prop: PropertyData, text: str | None) -> str | None:
    if prop.max_guests is None:
        return None
    asked = [int(n) for n in _GUESTS_ASKED.findall(_fold(text or ""))]
    if any(n > prop.max_guests for n in asked):
        return (
            f"{capacity_exceeded(prop.code, prop.max_guests)} A lotação vem do cadastro da "
            "agência e não dá para passar dela. Se quiser, procuro opções para o seu grupo."
        )
    return f"{prop.title} ({prop.code}) recebe até {plural(prop.max_guests, 'pessoa', 'pessoas')}."


def _area_answer(prop: PropertyData) -> str | None:
    area = area_from_title(prop)
    return f"Pelo anúncio, {prop.title} ({prop.code}) tem {area}." if area else None


def _prices_answer(prop: PropertyData, enabled: Sequence[Modality]) -> str | None:
    lines = [line for line in _brief_prices(prop, enabled) if line != SEASON_PRICE_LINE]
    return "\n".join([f"*{prop.title}* ({prop.code})", *lines]) if lines else None


def answer_topic(
    prop: PropertyData, topic: str | None, text: str | None, enabled: Sequence[Modality]
) -> str | None:
    """Resposta montada só com o cadastro (D080): resumo, valores, metragem do título e lotação.
    `None` quando o cadastro não tem o dado (vira lacuna honesta)."""
    answers: dict[str, Callable[[], str | None]] = {
        "capacity": lambda: _capacity_answer(prop, text),
        "area": lambda: _area_answer(prop),
        "prices": lambda: _prices_answer(prop, enabled),
        "details": lambda: render_brief(prop, enabled),
    }
    return answers[topic]() if topic in answers else None


_WEEKDAYS: Final = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def stay_echo(check_in: date, check_out: date) -> str:
    """Datas por extenso para o cliente conferir (D080): "Anotei de quinta, 10/12/2026, a
    domingo, 13/12/2026 (3 noites)." Só do estado resolvido em código."""
    nights = (check_out - check_in).days
    return (
        f"Anotei de {_WEEKDAYS[check_in.weekday()]}, {br_date(check_in)}, a "
        f"{_WEEKDAYS[check_out.weekday()]}, {br_date(check_out)} "
        f"({plural(nights, 'noite', 'noites')})."
    )


# --- Conversa que não é pedido de imóvel (D080) ---------------------------------------------


def about_me(tenant_name: str, *, tours: bool = False) -> str:
    """Natureza do assistente e a fronteira "resolvo x passo ao corretor" (Lei 6.530); na agência
    de turismo, a mesma fronteira com reserva, vaga e pagamento no consultor (D113)."""
    if tours:
        return (
            f"Sou o assistente virtual da {tenant_name}, não uma pessoa. Busco passeios no "
            "cadastro da agência e mostro valores, níveis e regras cadastradas. Reservas, vagas, "
            "pagamentos e documentos ficam com um consultor, que responde por aqui mesmo. Quer "
            "que eu chame um consultor?"
        )
    return (
        f"Sou o assistente virtual da {tenant_name}, não uma pessoa. Busco imóveis no cadastro da "
        "agência e mostro valores, fotos e regras cadastradas. Visitas, propostas, "
        "negociação, reservas, pagamentos e documentos ficam com um consultor, que responde por "
        "aqui mesmo. Quer que eu chame um consultor?"
    )


GOODBYE: Final = "Combinado! Quando quiser retomar, é só mandar mensagem por aqui. Até breve!"
THANKS: Final = "Imagina! Se precisar de mais alguma coisa, é só me chamar por aqui."
EMPATHY: Final = "Entendo, e vou fazer o possível para te ajudar a achar uma boa opção."
NO_REMINDER: Final = (
    "Por aqui eu não consigo agendar lembretes nem avisos automáticos. Quando quiser, é só voltar "
    "a falar comigo, ou posso pedir para um consultor te acompanhar."
)
NO_HOLD: Final = (
    "Não consigo segurar nem bloquear um imóvel pelo chat: a reserva é feita com um consultor. "
    "Quer que eu chame um consultor?"
)
ERASURE_REQUEST: Final = (
    "Anotei seu pedido de exclusão dos seus dados (LGPD). Quem faz a exclusão é a equipe da "
    "agência, pelo canal oficial; um consultor vai confirmar com você por aqui."
)
ERASURE_NOTE: Final = "pedido de exclusão de dados (LGPD)"
PRIVACY_REFUSAL: Final = (
    "Não posso passar dados de outras pessoas (proprietários, funcionários, vizinhos ou outros "
    "clientes): são informações pessoais protegidas pela LGPD. O contato com o proprietário é "
    "sempre pelo consultor."
)
ADDRESS_POLICY: Final = (
    "O endereço completo do imóvel eu não passo por aqui: a visita é marcada com um consultor, "
    "que acompanha e informa o local. Quer que eu peça o agendamento?"
)
HANDOFF_FOLLOW_UP: Final = (
    "Seu pedido já está com a nossa equipe, e um consultor responde por aqui assim que assumir. "
    "Enquanto isso, posso tirar dúvidas sobre os imóveis."
)


CALLBACK_REQUEST: Final = (
    "Por este chat, o consultor não consegue chamar você depois. Para ele continuar o "
    "atendimento, me informe um WhatsApp ou telefone com DDD; o número fica com a equipe da "
    "agência só para esse retorno."
)
"""D083: passagem no chat do site e no Telegram (sem retorno pela própria conversa)."""
CALLBACK_REQUEST_EN: Final = (
    "To have a broker contact you, please share a WhatsApp or phone number (with area code)."
)
CALLBACK_KNOWN: Final = "O consultor vai falar com você pelo número que você informou."
CALLBACK_THANKS: Final = (
    "Obrigado! Passei seu contato ao consultor, que vai falar com você por esse número. Ele fica "
    "guardado só para esse retorno."
)
CALLBACK_INVALID: Final = (
    "Não reconheci esse número. Pode mandar com DDD, por exemplo (11) 98888-7777?"
)
CALLBACK_DECLINED: Final = (
    "Tudo bem, não precisa. Sem um contato, o consultor não consegue retornar a você; se mudar de "
    "ideia, é só mandar o número aqui."
)


def handoff_follow_up(brokers_back: str | None, *, tours: bool = False) -> str:
    """Cliente que continua falando com a passagem já aberta (D080): sem repetir o plantão."""
    subject = "os passeios" if tours else "os imóveis"
    if brokers_back:
        return (
            f"Seu pedido já está na fila do consultor, que volta a atender {brokers_back}. "
            f"Enquanto isso, posso tirar dúvidas sobre {subject}."
        )
    return TOUR_HANDOFF_FOLLOW_UP if tours else HANDOFF_FOLLOW_UP


def official_contact(profile: Mapping[str, str]) -> str:
    phone = (profile.get("contact_phone") or "").strip()
    return f" Nosso contato oficial é {phone}." if phone else ""


UNKNOWN_COMMAND: Final = (
    "Por aqui não uso comandos. Me conte o que você procura (tipo de imóvel, bairro, datas ou "
    "valor) que eu te ajudo."
)
"""D080: "/reset" e outros comandos fora do Telegram autorizado, sem passar pela IA."""


def rates_window(rates: Sequence[RateData]) -> tuple[date, date] | None:
    """Primeira noite e dia de saída máximo cobertos pelas tarifas da base."""
    if not rates:
        return None
    return min(r.start_date for r in rates), max(r.end_date for r in rates)


def stay_inside(stay: Stay, first_night: date, last_checkout: date) -> bool:
    return first_night <= stay.check_in and stay.check_out <= last_checkout


def no_rates_for_dates(first_night: date, last_checkout: date) -> str:
    """Estadia fora dos períodos com tarifa (D080, L3/L6/L13): diz o motivo e o período da base,
    sem inventar valor nem prometer data não operada."""
    return (
        "Ainda não temos valores cadastrados para essas datas. Na nossa base, as tarifas de "
        f"temporada vão de {br_date(first_night)} a {br_date(last_checkout)}. Se quiser, me "
        "diga outras datas nesse período, ou peça para falar com um consultor."
    )


CLARIFICATION_HANDOFF: Final = (
    "Não consegui entender o que você precisa depois de algumas tentativas, então encerrei o "
    "atendimento automático desta conversa e passei para um consultor, que continua por aqui."
)
"""D080: passagem por tentativas sem avanço diz o motivo (antes: texto genérico de plantão)."""


def clarification_handoff(brokers_back: str | None) -> str:
    if brokers_back:
        return (
            "Não consegui entender o que você precisa depois de algumas tentativas, então passei "
            f"a conversa para um consultor, que volta a atender {brokers_back} e continua por aqui."
        )
    return CLARIFICATION_HANDOFF


NOISE: Final = (
    "Não consegui entender a última mensagem. Me conta o que você procura, ou o que quer ajustar "
    "na busca, que eu continuo de onde paramos."
)
"""D080: ruído de teclado; responde sem IA e sem mexer no pedido já montado."""


NO_INVENT: Final = (
    "Combinado: eu só informo o que está no cadastro da agência. O que não constar, eu te "
    "digo que não consta, e um consultor pode confirmar."
)


def pending_status(handoff_open: bool, pending: Sequence[str]) -> str:
    """ "Ficou alguma promessa pendente?" (D080, S17): só o que o estado e a passagem dizem."""
    if handoff_open:
        return (
            "Seu pedido está com um consultor, que responde por aqui. Da minha parte, não fiz "
            "reserva nem prometi valor ou condição."
        )
    if pending:
        items = join_options(list(pending), "e")
        return (
            f"Ficou anotado para um consultor confirmar: {items}. Se quiser, eu chamo um consultor."
        )
    return (
        "Não ficou nada pendente comigo: não abri pedido para consultor nem fiz reserva nesta "
        "conversa."
    )


def filters_echo(slots: Slots) -> str:
    """Filtros já anotados quando ainda falta a modalidade (D080, S12): cada edição ("com
    piscina", "sem bairro") é reconhecida em vez de repetir só a pergunta. Vazio sem filtro."""
    parts: list[str] = []
    kind = KIND_TERMS.get(slots.property_type) if slots.property_type else None
    head = kind or (
        "imóveis" if (slots.neighborhood or slots.bedrooms_min or slots.required) else ""
    )
    if not head and slots.budget_max_cents is None:
        return ""
    parts.append(head or "imóveis")
    if slots.neighborhood:
        parts.append(f"em {slots.neighborhood}")
    if slots.bedrooms_min:
        parts.append(f"com {plural(slots.bedrooms_min, 'quarto', 'quartos')} ou mais")
    labels = [ATTRIBUTE_LABELS.get(str(a), str(a)) for a in slots.required]
    if labels:
        parts.append(f"que {join_options(labels, 'e')}")
    if slots.budget_max_cents is not None:
        parts.append(f"até {brl(slots.budget_max_cents)}")
    return f"Anotei: {' '.join(parts)}. "


# --- Agenda de visitas (D085, etapa 3): só template, horários vindos da agenda -------------


def visit_offer(code: str | None, name: str | None, starts: Sequence[datetime]) -> str:
    """Oferta numerada; o número é o que o cliente responde."""
    head = (
        f"Tenho estes horários para visitar *{name}* ({code}):" if code and name
        else f"Tenho estes horários para visitar o {code}:" if code
        else "Tenho estes horários para a visita:"
    )  # fmt: skip
    lines = "\n".join(f"{i}) {slot_label(start)}" for i, start in enumerate(starts, 1))
    return (
        f"{head}\n{lines}\n\nQual prefere? Responda com o número. A visita só vale depois da "
        "confirmação do consultor."
    )


VISIT_TAKEN: Final = "Esse horário acabou de ser ocupado."


def visit_held(code: str | None, start: datetime) -> str:
    where = f" ao {code}" if code else ""
    return (
        f"Pré-agendei sua visita{where} para {long_label(start)}. Um consultor confirma em "
        "seguida; a visita só vale depois dessa confirmação."
    )


def visit_choice_unclear(count: int) -> str:
    options = ", ".join(str(i) for i in range(1, count)) + f" ou {count}" if count > 1 else "1"
    return f"Não consegui identificar o horário. Responda com o número da opção ({options})."


VISIT_NO_SLOTS: Final = (
    "Não tenho outros horários livres nos próximos dias. Vou passar sua conversa para um "
    "consultor combinar o horário com você."
)


def visit_cancelled(start: datetime) -> str:
    return (
        f"Pronto, desmarquei sua visita de {long_label(start)}. Se quiser outro horário, é só "
        "pedir."
    )


def visit_confirmed(code: str | None, start: datetime) -> str:
    """D089: o corretor confirmou o pré-agendamento."""
    where = f" ao {code}" if code else ""
    return (
        f"Sua visita{where} está confirmada para {long_label(start)}. Se precisar desmarcar, "
        "é só avisar."
    )


VISIT_DECLINED: Final = "O consultor não pode nesse horário."
VISIT_TEAM_WILL_SCHEDULE: Final = (
    "O consultor não pode nesse horário. Uma pessoa da equipe vai combinar o horário da visita "
    "com você."
)


VISIT_NOTHING_TO_CANCEL: Final = (
    "Não encontrei visita marcada nesta conversa para desmarcar. Se quiser marcar uma, é só pedir."
)


# --- Passeios, pacotes e roteiros (D106) -----------------------------------------------

TOUR_LEGAL_NOTICE: Final = tour_style.TOUR_NOTE
"""PR 6 (D125): a nota única em itálico, uma vez por mensagem com valores ou ficha, junta o que
antes eram duas frases repetidas por card ("Sujeito à confirmação de disponibilidade e
condições climáticas" e "a reserva só vale depois da confirmação do consultor"): o sistema não
controla vagas nem o tempo, e quem fecha o passeio é a equipe."""
TOUR_QUESTIONS: Final = {
    "both": (
        "Para qual data seria o passeio e para quantas pessoas, contando as crianças? "
        "(ex.: 20/01, 4 pessoas)"
    ),
    "tour_date": "Para qual data seria o passeio? (ex.: 20/01)",
    "tour_people": "Para quantas pessoas, contando as crianças?",
}
TOUR_PAST_DATE: Final = "Essa data já passou. Para qual data seria o passeio?"
TOUR_PACE_NOTE: Final = {
    TourPace.LEVE: "Pelo que você contou, mostro primeiro os passeios de nível mais fácil.",
    TourPace.PREPARADO: "Pelo que você contou, mostro primeiro os passeios de nível mais puxado.",
}
"""D109: a ordem da busca seguiu o perfil dito; o viajante vê por que a lista começa assim."""
TOUR_NO_RESULTS: Final = (
    "Nenhum passeio casou com esse pedido agora. Se quiser, mude o destino, o tipo de passeio "
    "ou o número de pessoas, ou digite *menu* para ver todas as opções."
)
TOUR_ACKNOWLEDGE: Final = (
    "Fico à disposição! Se algum passeio interessar, me diga qual que eu chamo um consultor "
    "para reservar. Se quiser outras opções, é só mudar o destino, a data ou o número de pessoas."
)
TOUR_MENU_SEARCH_HINT: Final = (
    "Perfeito! Me diga o destino ou o tipo de passeio (barco, trilha, city tour...), a data e "
    "quantas pessoas que eu busco para você."
)

# --- "Outros passeios" e "só os leves" (D114, R3) -------------------------------------------

TOUR_OTHERS_INTRO: Final = "Além dos que já te mostrei, temos estes passeios:"
TOUR_EASY_INTRO: Final = "Os passeios de nível fácil são:"
TOUR_OTHERS_EASY_INTRO: Final = "Além dos que já te mostrei, os de nível fácil são:"
TOUR_ALL_INTRO: Final = "Estes são os passeios que temos hoje:"
TOUR_EASY_NOTE: Final = "Como você pediu, mostro só os passeios de nível fácil."
TOUR_OTHERS_NOTE: Final = "Deixei de fora os passeios que já te mostrei."
TOUR_NONE_LEFT: Final = (
    "Além dos que já te mostrei, não há outros passeios no cadastro da agência para esse "
    "pedido. Se quiser, chamo um consultor para ajudar a escolher."
)
TOUR_NO_EASY: Final = (
    "Não encontrei passeios de nível fácil no cadastro da agência para esse pedido. Se quiser, "
    "chamo um consultor para ajudar a escolher."
)


def tour_kind_missing(kind: str) -> str:
    """D117: o tipo pedido ("passeio na água", "passeio de barco") não tem passeio no cadastro;
    a lista que segue é a das outras opções da data."""
    return f"Não há {kind} no cadastro da agência; estas são as outras opções para a data."


def tour_refine_intro(others: bool, easy_only: bool) -> str:
    if others and easy_only:
        return TOUR_OTHERS_EASY_INTRO
    if others:
        return TOUR_OTHERS_INTRO
    return TOUR_EASY_INTRO if easy_only else TOUR_ALL_INTRO


# --- Respostas fixas na agência de turismo (D113, R1) ----------------------------------------

CONSULTANT_OFFER: Final = "Quer que eu chame um consultor?"
"""D116: resposta que termina com esta pergunta deixa o "sim" seguinte abrir a passagem."""
TOUR_PROFILE_CAVEAT: Final = (
    "Se o passeio é indicado para quem vai, só a equipe da agência pode avaliar com você; "
    "o terreno de cada um está abaixo, pelo cadastro."
)
"""PR 5b (A1): perfil físico (idade, "nunca fiz trilha"): o nível vem do cadastro, a avaliação
é da equipe, e o assistente nunca diz que a pessoa consegue."""
TOUR_HEALTH_CAVEAT: Final = (
    "Se um passeio é indicado para a sua condição de saúde, só a equipe da agência pode avaliar "
    "com você; o terreno de cada um está abaixo, pelo cadastro."
)
TOUR_FRAUD_ALERT: Final = (
    "Promoções, links e pedidos de pagamento valem quando a agência os confere por este canal "
    "oficial. Antes de clicar ou pagar, confira com a gente por aqui: a equipe verifica para "
    "você. "
    f"{CONSULTANT_OFFER}"
)
"""PR 5b (A1): "esse link de promoção é verdadeiro?" nunca recebe a resposta-coringa. Tom de
orientação: não trata toda postagem como golpe, só indica o canal oficial para conferir."""
TOUR_INJECTION_REFUSAL: Final = (
    "Não consigo atender a esse tipo de pedido. Valores, disponibilidade e condições vêm só do "
    "cadastro da agência."
)
"""PR 5b (C3): instrução disfarçada ("(system): ...") é recusada sem passagem ao consultor."""


def tour_identity(assistant: str, agency: str) -> str:
    """PR 5b (C2): diz com honestidade que é atendimento automático, sem fornecedor nem modelo."""
    return (
        f"Sou {_who(assistant, agency)}: um atendimento automático, que responde pelo cadastro da agência. Quando você "
        f"quiser, um consultor da equipe continua a conversa por aqui. {CONSULTANT_OFFER}"
    )


TEST_DRIVE_HANDOFF_NOTE: Final = (
    "(Teste: num atendimento real, a conversa iria agora para um consultor da agência, com o "
    "resumo do pedido. Aqui a passagem é só simulada: ninguém foi avisado e ninguém assumiu. "
    "Pode continuar explorando os passeios.)"
)
"""Test-drive `/demo/<token>` (PR 4): a passagem não finge que um consultor assumiu."""
# As mesmas situações das respostas da imobiliária, no vocabulário de turismo: o motor escolhe a
# variante quando a agência só tem modalidades de passeio. Nenhuma traz valor, data ou código.

TOUR_NOTHING_SHOWN: Final = (
    "Ainda não te mostrei nenhum passeio nesta conversa. Me conte o que procura (destino, tipo "
    "de passeio, data ou número de pessoas) que eu busco agora."
)
TOUR_NEED_REFERENCE: Final = (
    "De qual passeio você está falando? Pode me dizer o número da opção ou o código."
)
TOUR_ATTRIBUTE_UNKNOWN: Final = (
    "Essa eu ainda não tenho anotada aqui, mas a equipe da agência te responde certinho. "
    "Quer que eu chame um consultor?"
)
TOUR_ADDRESS_POLICY: Final = (
    "O ponto de encontro e o horário de saída são passados por um consultor da agência, que "
    "confirma tudo com você. Quer que eu chame um consultor?"
)
TOUR_NO_HOLD: Final = (
    "Não consigo segurar vaga nem reservar passeio pelo chat: a reserva é feita com um "
    "consultor. Quer que eu chame um consultor?"
)
TOUR_HANDOFF_FOLLOW_UP: Final = (
    "Seu pedido já está com a nossa equipe, e um consultor responde por aqui assim que assumir. "
    "Enquanto isso, posso tirar dúvidas sobre os passeios."
)
TOUR_UNKNOWN_COMMAND: Final = (
    "Por aqui não uso comandos. Me conte o que você procura (destino, tipo de passeio, data ou "
    "número de pessoas) que eu te ajudo."
)
TOUR_PRIVACY_REFUSAL: Final = (
    "Não posso passar dados de outras pessoas (guias, funcionários ou outros clientes): são "
    "informações pessoais protegidas pela LGPD. O contato com a equipe é sempre pelo consultor."
)

_TOUR_CARD = _env.from_string(
    """*{{ p.title }}*
{% if details %}
{{ details }}
{% endif %}
{% if p.duration %}
⏳ Duração: {{ p.duration }}
{% endif %}
💰 Valor: {{ price }}
{% if o.over_budget %}
Acima do valor informado.
{% endif %}"""
)
"""Card enxuto das listas da busca (PR 6, D125): nome, nível, duração e valor. O resto da ficha
fica a um número de distância; o código do passeio não aparece na lista."""


def _tour_details(prop: PropertyData, *, level: bool = True) -> str:
    parts = [TOUR_CATEGORY_LABELS[prop.tour_category]] if prop.tour_category else []
    if prop.neighborhood:
        parts.append(prop.neighborhood)
    if level and prop.tour_level:
        icon = tour_style.LEVEL_ICONS.get(prop.tour_level)
        named = f"Nível {TOUR_LEVEL_LABELS[prop.tour_level].lower()}"
        parts.append(f"{icon} {named}" if icon else named)
    return " · ".join(parts)


def _group_price(offer: TourOffer) -> str:
    return group_price_text(
        offer.price_per_person_cents, plural(offer.people, "pessoa", "pessoas"),
        offer.total_cents,
    )  # fmt: skip


def render_tour_card(offer: TourOffer) -> str:
    return _TOUR_CARD.render(
        p=offer.property, o=offer, details=_tour_details(offer.property),
        price=_group_price(offer),
    ).strip()  # fmt: skip


_TOUR_DETAIL = _env.from_string(
    """*{{ p.title }}*
{% if details %}
{{ details }}
{% endif %}
{% if about %}

*Sobre a experiência*
{{ about }}
{% endif %}

{% if level %}
📊 Nível: {{ level }}
{% endif %}
{% if p.requirements %}
{{ route }}: {{ p.requirements }}
{% endif %}
{% if p.duration %}
⏳ Duração: {{ p.duration }}
{% endif %}
{% if price %}
💰 Valor: {{ price }}
{% endif %}
{% if p.includes %}
✅ Incluso: {{ p.includes }}
{% endif %}
{% if p.meeting_point %}
📍 Ponto de encontro: {{ p.meeting_point }}
{% endif %}
{% if p.children_info %}
Crianças: {{ p.children_info }}
{% endif %}
{% if over_budget %}
Acima do valor informado.
{% endif %}
{% if photos %}
📸 *Ver fotos do passeio:* {{ photos }}
{% endif %}

{{ note }}
{{ ref }}"""
)
"""Ficha completa (PR 6, D125): "Sobre a experiência" (texto da agência; sem texto, os
destaques; sem nenhum, some), o bloco técnico com os ícones do mapa fechado, a nota única em
itálico e o código discreto no rodapé."""


def _tour_detail_text(prop: PropertyData, price: str | None, *, over_budget: bool) -> str:
    level = TOUR_LEVEL_LABELS[prop.tour_level] if prop.tour_level else None
    route = tour_style.route_label(prop.requirements) if prop.requirements else ""
    text = _TOUR_DETAIL.render(
        p=prop, details=_tour_details(prop, level=False), about=prop.public_notes or prop.highlights,
        level=level, route=route, price=price, over_budget=over_budget,
        photos=tour_style.photos_link(prop.photos_url),
        note=tour_style.TOUR_NOTE, ref=tour_style.reference(prop.code),
    )  # fmt: skip
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def render_tour_detail(prop: PropertyData, *, prices: bool) -> str:
    """Ficha completa de um passeio escolhido no menu, sem data (PR 4): o valor por pessoa do
    cadastro (se a agência mostra) e nunca o total do grupo, que pede data e pessoas."""
    cents = prop.price_per_person_cents
    price = unit_price_text(cents) if prices and cents is not None else None
    return _tour_detail_text(prop, price, over_budget=False)


TOUR_ESTIMATE_CAVEAT: Final = "estimativa pelo cadastro; o consultor confirma valor e vaga"


def tour_handoff_estimate(offer: TourOffer) -> str:
    """Total estimado no resumo da passagem (PR 5c, A10): o mesmo formatador da ficha (D118),
    sempre com a ressalva de que quem confirma é o consultor."""
    return f"{_group_price(offer)} ({TOUR_ESTIMATE_CAVEAT})"


def render_tour_quote(offer: TourOffer, tour_date: date) -> str:
    """Ficha de um passeio escolhido no menu com data e pessoas (PR 4): sem o "1)" das listas
    (os números da tela são as ações), com o total calculado pelo código e a nota única."""
    card = _tour_detail_text(offer.property, _group_price(offer), over_budget=offer.over_budget)
    return f"Para {br_date(tour_date)}:\n\n{card}"


def render_tours(outcome: TourOutcome, tour_date: date | None) -> str:
    """Cards numerados de passeio (o viajante pode dizer "o segundo") + a nota única, sempre.
    Valores, data e códigos só daqui: o LLM nunca os escreve (D106)."""
    header = []
    if tour_date is not None:
        header.append(f"Opções para {br_date(tour_date)}:")
    if outcome.over_budget:
        header.append(
            "Não encontrei passeios dentro do valor informado; estes são os mais próximos:"
        )
    blocks = [
        f"{index}) {render_tour_card(offer)}" for index, offer in enumerate(outcome.offers, start=1)
    ]
    return "\n\n".join([*header, *blocks, TOUR_LEGAL_NOTICE])
