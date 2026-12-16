"""Motor de uma volta da conversa (SPEC, seção 3, passos 5 a 10), sem banco.

extração (LLM, JSON com esquema) → mescla no estado (código) → decisão (código) →
busca e cálculo (código) → texto por template + duas frases do LLM validadas →
resultado. O pipeline carrega o contexto, chama o motor e cuida do envio e da
gravação. O conjunto de ouro chama o motor direto.
"""

from __future__ import annotations

import re
import unicodedata
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any, Final

from app.adapters.llm import LLMClient, LLMUnavailableError, loads_object
from app.core.logging import get_logger
from app.domain import (
    callback,
    notices,
    render,
    season,
    tour_groups,
    tour_menu,
    tour_style,
    visit_chat,
)
from app.domain.budget import (
    asks_condition,
    completes_thousands,
    price_concern,
    scale,
    split_thousands,
)
from app.domain.catalog import BlockData, PropertyData, RateData, TourCategory, TourPace
from app.domain.cues import (
    Cue,
    accepts_offer,
    asks_exact_address,
    asks_third_party_data,
    conversation_cue,
    fold,
    keyboard_noise,
)
from app.domain.decision import LISTING_CRITERIA, Action, Decision, HandoffReason, decide
from app.domain.extraction import (
    THIRD_PARTY_NOTE,
    Extraction,
    IntentKind,
    ground_central,
    ground_guests,
    ground_institutional,
    ground_intent,
    ground_language,
    ground_other_guest_data,
    ground_payment,
    ground_reference,
    ground_required,
    ground_sort,
    nights_from_text,
    parse_extraction,
    photos_extraction,
    reaction_only,
    strip_start_command,
    third_party_referral,
)
from app.domain.filters import apply_edit, filter_edit, unfilterable_in_text
from app.domain.holidays import ground_dates
from app.domain.institutional import cities_out_of_region, profile_cities
from app.domain.listing import ListingOutcome, ListingQuery, search_listings
from app.domain.menu import (
    MenuOption,
    choice_by_digit,
    compact_text,
    is_menu_command,
)
from app.domain.menu import (
    menu_text as format_menu_text,
)
from app.domain.menu import (
    options_for as menu_options,
)
from app.domain.modality import (
    DEFAULT_MODALITIES,
    LISTING_MODALITIES,
    TOUR_MODALITIES,
    Modality,
    rental_in_text,
)
from app.domain.places import catalog_name, neighborhood_terms
from app.domain.pricing import InvalidStayError, Stay, quote
from app.domain.prompts import (
    EXTRACTION_SCHEMA,
    WRITER_SCHEMA,
    HistoryItem,
    extraction_input,
    extraction_system,
    writer_input,
    writer_system,
)
from app.domain.search import Attribute, Offer, SearchOutcome, SearchQuery, search
from app.domain.state import (
    ConversationState,
    ExpectedInput,
    OfferedOption,
    OptionKind,
    Slots,
    cite_from_catalog,
    focus,
    merge_extraction,
    record_offer,
    resolve_reference,
    stay_from,
    with_focus,
)
from app.domain.tour_dates import tour_holiday, without_forward_stamps
from app.domain.tour_groups import GroupKind, GroupRequest, GroupStep
from app.domain.tour_menu import Act, Chip, Menu
from app.domain.tour_policies import (
    OFFER,
    PolicyTopic,
    answer_policy,
    asks_trip,
    combine_policy,
    emoji_forbidden,
    policy_in_text,
    policy_question,
    policy_topics_in_text,
)
from app.domain.tour_price import unit_price_enabled
from app.domain.tour_refine import Refinement, excluded_by_name, refine, refinement_in_text
from app.domain.tour_routes import (
    agency_topics,
    asks_catalog,
    asks_identity,
    asks_new_search,
    fraud_doubt,
    injection_attempt,
    physical_profile,
    wants_easy,
    wants_options,
)
from app.domain.tour_themes import in_theme, missing_kind, theme_in_text
from app.domain.tour_topics import (
    TourTopic,
    answer,
    pace_in_text,
    points_back,
    topic_in_text,
    tour_list,
    tours_named,
)
from app.domain.tours import TourOutcome, TourQuery, quote_tour, search_tours
from app.domain.validator import validate_phrase
from app.domain.visit_chat import VisitAgenda

MAX_WRITER_ATTEMPTS: Final = 2
log = get_logger(__name__)

_EDIT_AS_SEARCH: Final = frozenset({
    IntentKind.SMALLTALK, IntentKind.ASK_ATTRIBUTE, IntentKind.SEARCH, IntentKind.OUT_OF_SCOPE,
    IntentKind.INFO,
})  # fmt: skip
"""Intenções que uma edição de filtro transforma em busca (D080)."""
_SLASH_COMMAND: Final = re.compile(r"/[a-zA-Z_]{2,32}(?:@\w+)?")
_BUDGET_RECALL_CUES: Final = ("orcamento", "teto", "valor maximo", "ate quanto")
_CUE_INTENTS: Final = frozenset({
    IntentKind.SMALLTALK, IntentKind.OUT_OF_SCOPE, IntentKind.INFO, IntentKind.ASK_ATTRIBUTE,
    IntentKind.SEARCH,
})  # fmt: skip
"""Intenções em que despedida, metapergunta etc. respondem sem passar pela decisão (D080)."""


def _has_request(extraction: Extraction, text: str) -> bool:
    """A mensagem traz pedido de imóvel (datas, grupo, valor, lugar, tipo, código). Datas só
    contam se escritas: "semana que vem eu volto" não é estadia (a IA inventava, R24)."""
    update = extraction.slots_update
    dates = (update.check_in, update.check_out) if any(c.isdigit() for c in text) else ()
    return extraction.refers_to is not None or any((
        *dates, update.guests, update.budget_max_brl, update.neighborhood, update.property_type,
        update.bedrooms_min, update.required,
    ))  # fmt: skip


_REGION_REROUTABLE: Final = frozenset({
    Action.SEARCH, Action.ASK, Action.ACKNOWLEDGE, Action.UNSUPPORTED_MODALITY,
    Action.OUT_OF_SCOPE, Action.ANSWER_INFO,
})  # fmt: skip
"""Ações que um pedido noutra cidade troca pela recusa da região (D079)."""
_REFERENCE_TEXTS: Final = {
    Action.ASK_REFERENCE: render.NEED_REFERENCE,
    Action.UNKNOWN_REFERENCE: render.UNKNOWN_REFERENCE,
}


def _with_offer_flag(ctx: TurnContext, result: TurnResult) -> ConversationState:
    """Lembra se esta resposta ofereceu o consultor (D116), para o "sim" seguinte valer; só na
    agência de passeios e sem passagem já aberta nesta volta."""
    offered = _tours(ctx) and result.handoff is None and render.CONSULTANT_OFFER in result.text
    if offered == result.state.consultant_offered:
        return result.state
    return result.state.model_copy(update={"consultant_offered": offered})


def _tours(ctx: TurnContext) -> bool:
    """Agência só de passeios (D113, R1): as respostas fixas saem no vocabulário de turismo."""
    return bool(ctx.modalities) and set(ctx.modalities) <= TOUR_MODALITIES


def _for(ctx: TurnContext, plain: str, tour: str) -> str:
    return tour if _tours(ctx) else plain


def _default_handoff(ctx: TurnContext, *, chosen: bool) -> str:
    """Passagem padrão; na agência de turismo, a acolhedora (D125), sem a comemoração em
    assunto sensível."""
    if not _tours(ctx):
        return render.HANDOFF
    return render.tour_handoff(ctx.tenant_name, chosen=chosen and not emoji_forbidden(ctx.new_text))


def _intro(ctx: TurnContext, body: str) -> str:
    """Primeira resposta (RF02). Na agência de turismo, a saudação acolhedora leva o emoji só
    se o assunto não é sensível e a resposta ainda não tem um (no máximo um por mensagem)."""
    if not _tours(ctx):
        return render.intro(ctx.assistant_name, ctx.tenant_name, ctx.privacy_url)
    warm = not emoji_forbidden(ctx.new_text) and not tour_style.has_relational(body)
    return render.tour_intro(ctx.assistant_name, ctx.tenant_name, ctx.privacy_url, warm=warm)


# Pistas determinísticas de pedido de preço/cotação (D068): "quantos quartos" etc. ficam fora.
_PRICE_CUES: Final = (
    "quanto fica",
    "quanto custa",
    "quanto sai",
    "quanto e",
    "valor",
    "preco",
    "prec",
    "custa",
    "diaria",
    "fech",
    "reserv",
)


def _wants_price(text: str) -> bool:
    """Cues deterministicas de pedido de preco/cotacao (D068): sem elas, perguntas sobre
    atributos seguem a resposta de atribuicao como sempre."""
    folded = unicodedata.normalize("NFKD", text.lower())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return any(cue in folded for cue in _PRICE_CUES)


def _over_capacity(prop: PropertyData | None, guests: int | None) -> bool:
    return (
        prop is not None
        and guests is not None
        and prop.max_guests is not None
        and guests > prop.max_guests
    )


def _budget_brl(state: ConversationState) -> int | None:
    cents = state.slots.budget_max_cents
    return cents // 100 if cents is not None else None


def _duration_follow_up(text: str | None) -> bool:
    """ "e se fossem 6 noites?" que a IA leu como negociação (D078, suíte S06): continuação com
    noites e sem nenhuma palavra de negociação. Pedido de desconto segue para o corretor."""
    folded = unicodedata.normalize("NFKD", (text or "").lower())
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    return (
        _follow_up(text or "")
        and nights_from_text(text or "") is not None
        and not asks_condition(text or "")
    )


def _tour_question(tour_date: date | None, missing: Sequence[str], question: str) -> str:
    """Passeio (D106): a data já resolvida vai por extenso antes da pergunta, para conferir."""
    if tour_date is not None and "tour_date" not in missing:
        return f"Passeio em {render.br_date(tour_date)}. {question}"
    return question


def _follow_up(text: str) -> bool:
    """Continuação elíptica do imóvel em foco ("e de 18/01 a 22/01?", "e se fosse…"): começa
    com "e " (S10, D068). Busca nova ("quero ver opções de…") não prende o cliente ao foco."""
    folded = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(c for c in folded if not unicodedata.combining(c)).startswith("e ")


@dataclass(frozen=True)
class Catalog:
    snapshot_hash: str
    properties: Sequence[PropertyData]
    rates: Sequence[RateData]
    blocks: Sequence[BlockData]
    rules: Mapping[str, str] = field(default_factory=dict)
    """Aba Regras da versão aprovada (texto da imobiliária, ex.: caução)."""

    @property
    def codes(self) -> frozenset[str]:
        return frozenset(p.code for p in self.properties)

    def property(self, code: str) -> PropertyData | None:
        return next((p for p in self.properties if p.code == code), None)

    def find(self, code: str) -> PropertyData | None:
        """Código citado pelo cliente: sem diferença de maiúsculas nem espaços nas pontas."""
        wanted = code.strip().upper()
        return next((p for p in self.properties if p.code.strip().upper() == wanted), None)


@dataclass(frozen=True)
class TurnContext:
    today: date
    tenant_name: str
    assistant_name: str
    tone: str
    privacy_url: str
    first_response: bool
    state: ConversationState
    history: Sequence[HistoryItem]
    new_text: str | None
    catalog: Catalog | None
    data_fresh: bool
    audio_not_understood: bool = False
    brokers_back: str | None = None
    """Fora do horário dos corretores: quando voltam (ex.: "amanhã a partir das 9h")."""
    modalities: tuple[Modality, ...] = DEFAULT_MODALITIES
    """Modalidades ativas da imobiliária (D052); sem configuração, só temporada."""
    institutional_profile: Mapping[str, str] = field(default_factory=dict)
    """Endereço, horário, telefone, CRECI e região cadastrados pela imobiliária (D058)."""
    menu_config: Mapping[str, Any] | None = None
    """Menu numérico configurado pela imobiliária (D064); sem configuração, vale o padrão."""
    handoff_open: bool = False
    """A conversa já tem passagem aberta ou assumida (D080): nova passagem vira acompanhamento."""
    returns_here: bool = True
    """O corretor continua pela própria conversa (WhatsApp). Chat do site e Telegram: não (D083)."""
    callback_known: bool = False
    """O cliente já deixou WhatsApp ou telefone para o retorno numa passagem desta conversa."""
    agenda: VisitAgenda | None = None
    """Agenda de visitas (D085) ligada na imobiliária; `None` = pedido de visita vira passagem
    como antes (também no simulador, que não cria pré-agendamento de verdade)."""
    now: datetime | None = None
    """Hora da mensagem (UTC): as opções numeradas vencem depois de um tempo sem conversa."""
    test_drive: bool = False
    """Visitante do test-drive `/demo/<token>` (D112): a passagem é simulada; a resposta diz
    isso e a conversa segue explorando o catálogo (PR 4)."""


INTENT_CATEGORIES: Final = {
    "search": "search", "ask_attribute": "search", "smalltalk": "search",
    "commercial_inquiry": "commercial_inquiry", "guarantee": "guarantee",
    "visit": "visit_or_proposal", "proposal": "visit_or_proposal", "choose": "visit_or_proposal",
    "negotiate": "visit_or_proposal", "info": "institutional", "out_of_scope": "out_of_scope",
    "start_command": "start_command", "media_unsupported": "media_unsupported",
}  # fmt: skip
"""Categorias da telemetria leve (D056): quentes, frias, busca e o resto em "other"."""


START_INTENT: Final = "start_command"
CALLBACK_INTENT: Final = "callback_contact"
SHORT_REQUEST_WORDS: Final = 10


def short(text: str) -> bool:
    """Pedido curto ("tem fotos?", "me passa o link dele"): o atalho sem IA só vale para eles;
    mensagem longa pode trazer outro pedido junto e vai para a extração."""
    return 0 < len(text.split()) <= SHORT_REQUEST_WORDS


def cited_property(ctx: TurnContext, code: str) -> PropertyData:
    prop = ctx.catalog.property(code) if ctx.catalog else None
    if prop is None:  # pragma: no cover - o código veio deste catálogo neste mesmo turno
        raise LookupError(code)
    return prop


def turn_telemetry(previous: ConversationState, result: TurnResult) -> dict[str, Any]:
    """Um registro por volta, só com categorias (sem texto do cliente nem dado pessoal), para
    medir nos logs onde estão as passagens e quantas vezes o cliente retoma um imóvel."""
    intent = (result.extraction or {}).get("intent")
    modality = result.state.slots.modality
    if result.telemetry_intent:
        category = result.telemetry_intent
    elif intent:
        category = INTENT_CATEGORIES.get(str(intent), "other")
    else:
        category = "llm_unavailable" if result.llm_unavailable else "invalid_extraction"
    return {
        "intent_category": category,
        "modality_resolved": str(modality) if modality else None,
        "handoff_triggered": result.handoff is not None,
        "had_active_listing": previous.active_listing_code is not None,
        "action": str(result.decision.action) if result.decision else None,
        "menu_presented": result.menu_presented,
        "menu_choice": result.menu_choice,
        "menu_fallback": result.menu_fallback,
    }


@dataclass(frozen=True)
class HandoffPlan:
    reason: str
    summary: dict[str, Any]


@dataclass
class TurnResult:
    text: str
    state: ConversationState
    decision: Decision | None = None
    extraction: dict[str, Any] | None = None
    search_query: dict[str, Any] | None = None
    search: SearchOutcome | None = None
    listing: ListingOutcome | None = None
    tours: TourOutcome | None = None
    """Passeios oferecidos nesta volta (D106)."""
    tour_codes: tuple[str, ...] = ()
    """Passeios citados numa resposta sobre os passeios (D108), vindos do catálogo."""
    """Venda ou locação anual: imóveis do cadastro, sem datas (D052)."""
    handoff: HandoffPlan | None = None
    validator: dict[str, Any] = field(default_factory=dict)
    llm_unavailable: bool = False
    telemetry_intent: str | None = None
    """Categoria explícita de telemetria quando não há extração (ex.: `media_unsupported`)."""
    menu_presented: bool = False
    menu_choice: str | None = None
    """Dígito escolhido no menu numérico (F2), quando houve."""
    menu_fallback: bool = False
    """True quando o dígito inválido levou à reexibição compacta do menu (F2)."""
    options: tuple[Chip, ...] = ()
    """Turismo (PR 4): opções da resposta como botões no `/demo/` e no webchat; o texto
    numerado continua na mensagem para os canais sem botão."""
    focused_quote: bool = False
    """A cotação determinística do imóvel citado/em foco respondeu (D068), não a ação decidida."""
    llm_calls: list[dict[str, Any]] = field(default_factory=list)
    """Uma entrada por chamada ao LLM: modelo que respondeu, fallback, tokens, latência."""
    callback_phone: str | None = field(default=None, repr=False)
    """WhatsApp/telefone de retorno lido sem IA (D083), em E.164; vai para a passagem."""
    agenda_step: bool = False
    """Esta volta ofereceu, segurou ou desmarcou horário (D085): os horários oferecidos só
    continuam valendo na volta seguinte se a desta for de agenda."""

    @property
    def refusal_fallbacks(self) -> list[dict[str, Any]]:
        return [c for c in self.llm_calls if c.get("fallback_from")]


_TOPIC_BLOCKERS: Final = frozenset({
    IntentKind.CHOOSE, IntentKind.VISIT, IntentKind.PROPOSAL, IntentKind.HUMAN,
    IntentKind.NEGOTIATE, IntentKind.COMPLAINT, IntentKind.PAYMENT, IntentKind.CANCEL,
    IntentKind.COMMERCIAL, IntentKind.OUT_OF_SCOPE, IntentKind.OTHER_LANGUAGE,
})  # fmt: skip
"""Pedido de reserva, consultor, pagamento etc. seguem o fluxo de sempre (passagem)."""


def _tour_topic_reply(
    ctx: TurnContext,
    state: ConversationState,
    extraction: Extraction | None,
    text: str,
    *,
    caveat: str | None = None,
) -> TurnResult | None:
    """Pergunta sobre os passeios (D108) numa agência só de passeios: o código reconhece o
    assunto e responde pelo catálogo. Mensagem com data é pedido de busca; as pessoas ditas
    junto ("somos 4, qual o mais leve?") ficam guardadas para a busca seguinte."""
    if not set(ctx.modalities) <= TOUR_MODALITIES:
        return None
    topic = topic_in_text(text)
    profile = physical_profile(text)
    light_topics = {None, TourTopic.MAIS_LEVE, TourTopic.RECOMENDACAO}
    if profile and (topic in light_topics or wants_options(text)):
        # PR 5b (A1): "minha mãe tem 70 anos, consegue?" mostra os mais leves com o terreno e o
        # aviso de que só a equipe avalia; nunca a resposta-coringa nem "pode ir".
        topic, caveat = TourTopic.MAIS_LEVE, caveat or render.TOUR_PROFILE_CAVEAT
    if caveat is not None and topic is None:
        topic = TourTopic.MAIS_LEVE
    if topic is None or extraction is None or extraction.intent in _TOPIC_BLOCKERS:
        return None
    if extraction.slots_update.check_in:
        return None
    catalog = ctx.catalog.properties if ctx.catalog else []
    tours = [p for p in catalog if p.offers(Modality.PASSEIO)]
    focused = _topic_focus(state, extraction, text, tours)
    people_now = extraction.slots_update.guests
    trip_known = state.slots.check_in is not None and (state.slots.guests or people_now)
    reply = answer(
        topic, tours, focused, trip_known=bool(trip_known),
        prices=unit_price_enabled(ctx.menu_config),
    )  # fmt: skip
    single = focused[0].code if len(focused) == 1 else None
    updated = state.model_copy(update={"clarification_attempts": 0})
    people = extraction.slots_update.guests
    if people:  # só as pessoas: a pergunta não vira filtro de destino ou tipo
        updated = updated.model_copy(
            update={"slots": updated.slots.model_copy(update={"guests": people})}
        )
    if single:  # "quero reservar esse" na volta seguinte fala deste passeio
        updated = cite_from_catalog(updated, single).model_copy(
            update={"active_listing_code": single}
        )
    decision = Decision(Action.ANSWER_TOUR, updated, property_code=single, attribute=topic.value)
    body = f"{caveat}\n\n{reply.text}" if caveat else reply.text
    return TurnResult(
        body, updated, decision=decision, tour_codes=reply.codes,
        extraction=extraction.model_dump(mode="json"),
    )  # fmt: skip


_RULE_QUESTION_TOPICS: Final = frozenset({PolicyTopic.CANCELAMENTO, PolicyTopic.PRECO_EPOCA})
"""PR 5b (A5): pergunta sobre a regra de cancelamento ou de preço por época responde pela
política (aba Regras ou "a equipe confirma"), qualquer que seja a leitura da IA; antes oscilava
entre resposta e passagem conforme a extração (F1b)."""


def _rule_question(topic: PolicyTopic, text: str) -> bool:
    """Pergunta pela regra, não pedido de ação nem de desconto ("faz um desconto na baixa?")."""
    if "desconto" in fold(text):
        return False
    return topic is PolicyTopic.PRECO_EPOCA or policy_question(text)


_POLICY_BLOCKERS: Final = frozenset({
    IntentKind.HUMAN, IntentKind.NEGOTIATE, IntentKind.COMPLAINT, IntentKind.PAYMENT,
    IntentKind.CANCEL, IntentKind.OTHER_LANGUAGE,
})  # fmt: skip


def _new_search(state: ConversationState, extraction: Extraction) -> bool:
    """Mensagem que já é um pedido de busca novo (data nova e pessoas): a busca vem primeiro."""
    update = extraction.slots_update
    return bool(update.guests and update.check_in and update.check_in != state.slots.check_in)


def _nothing_to_refer(state: ConversationState, decision: Decision) -> bool:
    """Resposta-coringa sem nada mostrado na conversa (PR 5b, A1)."""
    coringa = (decision.action is Action.ASK and "nothing_shown" in decision.missing) or (
        decision.action is Action.UNKNOWN_REFERENCE
    )
    shown = (
        state.last_offered or state.presented_listings or state.active_listing_code
        or any(o.kind is OptionKind.TOUR for o in state.last_offered_options)
    )  # fmt: skip
    return coringa and not shown


def _easy_without_date(decision: Decision, text: str) -> bool:
    """C1 (PR 5b): "quero uma caminhada fácil" sem data mostra os fáceis antes de perguntar."""
    asks_date = decision.action is Action.ASK and (
        "tour_date" in decision.missing or "both" in decision.missing
    )
    slots = decision.state.slots
    easy = pace_in_text(text) is TourPace.LEVE or wants_easy(text)
    return asks_date and slots.check_in is None and easy


def _ground_tour_holiday(extraction: Extraction, text: str, today: date) -> Extraction:
    """Feriado num pedido de passeio (PR 5, A4): de um dia, vale o dia; de vários, nenhuma data
    (o assistente pergunta qual dia). A janela de estadia do aluguel não vale para passeio."""
    holiday = tour_holiday(text, today)
    if holiday is None:
        return extraction
    day = holiday.day
    update = extraction.slots_update.model_copy(update={
        "check_in": day, "check_out": day + timedelta(days=1) if day else None,
    })  # fmt: skip
    return extraction.model_copy(update={"slots_update": update})


def _holiday_rule(ctx: TurnContext) -> str | None:
    """Regra de feriado aprovada pela agência (aba Regras), se houver."""
    rules = ctx.catalog.rules if ctx.catalog else {}
    for key, value in rules.items():
        if "feriad" in fold(key):
            return f"{key[:1].upper()}{key[1:].replace('_', ' ')}: {value}"
    return None


def _tour_holiday_reply(
    ctx: TurnContext, state: ConversationState, extraction: Extraction | None, text: str
) -> TurnResult | None:
    """Feriado num pedido de passeio (PR 5, A4), com o aviso de que a equipe confirma
    disponibilidade e valores em feriado (ou a regra cadastrada):

    - vários dias, sem o dia: pergunta qual dia; pessoas ditas junto ficam guardadas;
    - um dia, sem pessoas: guarda o dia e pergunta quantas pessoas, sem depender da leitura da
      IA ("tem saída?" virava a resposta-coringa na Maritaca).
    """
    if not _tours(ctx) or extraction is None or extraction.intent in _POLICY_BLOCKERS:
        return None
    holiday = tour_holiday(without_forward_stamps(text), ctx.today)
    guests = extraction.slots_update.guests or state.slots.guests
    if holiday is None or (holiday.day is not None and guests):
        return None  # feriado de um dia com pessoas: segue a busca, com o aviso (_holiday_notice)
    day = holiday.day
    slots = state.slots.model_copy(update={
        "guests": guests, "check_in": day, "check_out": day + timedelta(days=1) if day else None,
    })  # fmt: skip
    note = f"passeio: feriado ({holiday.label.removeprefix('do ').removeprefix('da ')})"
    pending = list(dict.fromkeys([*state.pending_questions, note]))[-10:]
    updated = state.model_copy(
        update={"slots": slots, "pending_questions": pending, "clarification_attempts": 0}
    )
    rule = _holiday_rule(ctx)
    if day is None:
        log.info("feriado_de_passeio_sem_dia", feriado=holiday.label)
        reply = render.tour_holiday_question(holiday.label, holiday.first, rule)
        missing: tuple[str, ...] = ("tour_date",)
    else:
        log.info("feriado_de_passeio_de_um_dia")
        question = _tour_question(day, (), render.TOUR_QUESTIONS["tour_people"])
        reply = f"{rule or render.TOUR_HOLIDAY_NOTICE}\n\n{question}"
        missing = ("tour_people",)
    decision = Decision(Action.ASK, updated, missing=missing)
    return TurnResult(
        reply, updated, decision=decision, extraction=extraction.model_dump(mode="json")
    )


def _holiday_notice(ctx: TurnContext, decision: Decision, result: TurnResult) -> TurnResult:
    """Feriado de um dia (Natal, véspera de Ano Novo): o fluxo segue com a data, e a resposta
    avisa que disponibilidade e valores em feriado a equipe confirma (PR 5, A4)."""
    if not _tours(ctx) or decision.action not in {Action.ASK, Action.SEARCH} or result.handoff:
        return result
    holiday = tour_holiday(without_forward_stamps(ctx.new_text or ""), ctx.today)
    if holiday is None or holiday.day is None or decision.state.slots.check_in != holiday.day:
        return result
    notice = _holiday_rule(ctx) or render.TOUR_HOLIDAY_NOTICE
    result.text = f"{notice}\n\n{result.text}"
    return result


def _tour_policy_reply(
    ctx: TurnContext, state: ConversationState, extraction: Extraction | None, text: str
) -> TurnResult | None:
    """Chuva, ponto de encontro, transporte, estacionamento, acessibilidade, saúde, animais e
    hospedagem (D116, R2) numa agência só de passeios: regra aprovada, campo do cadastro ou "não
    consta no cadastro; a equipe da agência confirma", com a oferta do consultor e a pergunta
    anotada no resumo. Data e pessoas ditas junto ficam guardadas."""
    if not _tours(ctx):
        return None
    topics = policy_topics_in_text(text)
    read = extraction
    if extraction is None:
        # PR 5c (A8): mensagem longa com várias perguntas às vezes volta da IA como extração
        # inválida (Maritaca, b13-06). Os assuntos são do código e a resposta é template: a
        # política responde do mesmo jeito, sem dados novos do pedido.
        extraction = Extraction(intent=IntentKind.ASK_ATTRIBUTE)
    if not topics or _new_search(state, extraction):
        return None
    if any(t in _RULE_QUESTION_TOPICS and not _rule_question(t, text) for t in topics):
        return None  # "cancela minha reserva" é pedido, não pergunta: segue para o consultor
    blocked = extraction.intent in _POLICY_BLOCKERS
    if blocked and any(t not in _RULE_QUESTION_TOPICS for t in topics):
        return None
    tours = _catalog_tours(ctx)
    focused = _topic_focus(state, extraction, text, tours)
    if topics == [PolicyTopic.SAUDE] and not focused and wants_options(text):
        # PR 5b: "percurso plano, tenho problema no joelho" pede opções: os mais leves pelo
        # nível do cadastro, com o aviso de que só a equipe avalia a condição de saúde.
        return _tour_topic_reply(ctx, state, extraction, text, caveat=render.TOUR_HEALTH_CAVEAT)
    rules = ctx.catalog.rules if ctx.catalog else {}
    answers = [answer_policy(t, tours, focused, rules) for t in topics]
    update = extraction.slots_update
    slots = state.slots.model_copy(update={
        "guests": update.guests or state.slots.guests,
        "check_in": update.check_in or state.slots.check_in,
    })  # fmt: skip
    # O preço por época já responde a pergunta de valor (b06-14): não pede data.
    trip = None if PolicyTopic.PRECO_EPOCA in topics else _trip_question(slots, text)
    reply = combine_policy(answers, trip or OFFER)
    pending = [*state.pending_questions, *(a.pending for a in answers)]
    updated = state.model_copy(update={
        "slots": slots, "pending_questions": list(dict.fromkeys(pending))[-10:],
        "clarification_attempts": 0,
    })  # fmt: skip
    subject = "+".join(t.value for t in topics)
    decision = Decision(Action.ANSWER_TOUR, updated, attribute=f"politica:{subject}")
    log.info("pergunta_de_politica_de_passeio", assunto=subject, citados=len(reply.codes))
    return TurnResult(
        reply.text, updated, decision=decision, tour_codes=reply.codes,
        extraction=read.model_dump(mode="json") if read else None,
    )  # fmt: skip


def _with_tour_estimate(ctx: TurnContext, plan: HandoffPlan | None) -> None:
    """PR 5c (A10): passagem com passeio escolhido (ou em foco), data e pessoas definidas leva
    o total estimado ao resumo do consultor, pelo cadastro e com a ressalva de confirmação.
    Faltando qualquer um deles, ou fora das regras do cadastro, nada é calculado."""
    if plan is None or ctx.catalog is None:
        return
    summary = plan.summary
    code = summary.get("casa_escolhida") or summary.get("active_listing_code")
    request = summary.get("pedido") or {}
    people = request.get("guests")
    if not code or not request.get("check_in") or not isinstance(people, int) or people < 1:
        return
    prop = next((p for p in ctx.catalog.properties if p.code == code), None)
    offer = quote_tour(prop, people) if prop is not None else None
    if offer is not None:
        summary["total_estimado"] = render.tour_handoff_estimate(offer)


def _brief_before_handoff(
    ctx: TurnContext, decision: Decision, extraction: Extraction | None, cited: str | None
) -> str | None:
    """Item cuja ficha abre a passagem: o citado do catálogo (D060) ou, no turismo, o passeio
    escolhido quando a mensagem traz a data ou as pessoas (PR 6c: "quero fazer a torre 47 dia
    22/12 pra 2 pessoas" estando na ficha dela mostra o total antes de passar)."""
    code = decision.property_code
    if code is None:
        return None
    if cited is not None:
        return code if code == cited else None
    update = extraction.slots_update if extraction else None
    trip_now = bool(update and (update.check_in or update.guests))
    slots = decision.state.slots
    return code if _tours(ctx) and trip_now and slots.check_in and slots.guests else None


def _with_cited_brief(
    ctx: TurnContext, decision: Decision, code: str, result: TurnResult
) -> TurnResult:
    """Ficha do item citado antes da passagem (D060). Passeio com data e pessoas (PR 6c): a
    ficha mostra a data e o total do grupo calculado pelo código, igual à ficha do menu, e o
    resumo do consultor leva a mesma estimativa (A10), dentro ou fora do horário."""
    prop = cited_property(ctx, code)
    slots = decision.state.slots
    offer = (
        quote_tour(prop, slots.guests)
        if _tours(ctx) and slots.check_in and slots.guests else None
    )  # fmt: skip
    if offer is None or slots.check_in is None:
        brief = render.render_brief(prop, ctx.modalities)
    else:
        brief = render.render_tour_quote(offer, slots.check_in)
        result.tours = TourOutcome((offer,), over_budget=False)
        result.tour_codes = (code,)
    result.text = f"{brief}\n\n{result.text}"
    return result


def _trip_question(slots: Slots, text: str) -> str | None:
    """PR 5c (A8): valor ou vaga perguntados junto com a política dependem da data e das
    pessoas; a resposta termina pedindo o que falta, em vez da oferta do consultor."""
    if not asks_trip(text) or (slots.check_in and slots.guests):
        return None
    if slots.check_in is None and not slots.guests:
        return render.TOUR_QUESTIONS["both"]
    missing = ("tour_date",) if slots.check_in is None else ("tour_people",)
    return _tour_question(slots.check_in, missing, render.TOUR_QUESTIONS[missing[0]])


_GROUP_BLOCKERS: Final = frozenset({
    IntentKind.COMPLAINT, IntentKind.PAYMENT, IntentKind.CANCEL, IntentKind.OTHER_LANGUAGE,
})  # fmt: skip
"""Reclamação, pagamento etc. seguem o fluxo de sempre, mesmo falando de grupo. "Fora do
escopo" não bloqueia: a pista de grupo é do código, e o modelo real (Maritaca S5) lia "sou de uma
agência de turismo" como fora do escopo."""
_GROUP_EXITS: Final = frozenset({
    IntentKind.COMPLAINT, IntentKind.PAYMENT, IntentKind.CANCEL, IntentKind.HUMAN,
    IntentKind.NEGOTIATE,
})  # fmt: skip
"""No meio da triagem, só pedido explícito passa ao consultor com o que já foi anotado.
Respostas curtas ("flexível", "só eu") o modelo às vezes lê como fora do escopo ou outro idioma:
seguem como resposta da etapa."""


def _catalog_tours(ctx: TurnContext) -> list[PropertyData]:
    catalog = ctx.catalog.properties if ctx.catalog else []
    return [p for p in catalog if p.offers(Modality.PASSEIO)]


def _with_tour_pace(ctx: TurnContext, state: ConversationState, text: str) -> ConversationState:
    """Perfil dito na mensagem (D109), numa agência só de passeios: fica no estado para a busca
    seguinte mostrar primeiro os de nível compatível. Sem perfil novo, vale o anterior."""
    if not set(ctx.modalities) <= TOUR_MODALITIES:
        return state
    pace = pace_in_text(text)
    if pace is None or pace is state.slots.tour_pace:
        return state
    return state.model_copy(update={"slots": state.slots.model_copy(update={"tour_pace": pace})})


def _with_tour_theme(
    ctx: TurnContext, state: ConversationState, extraction: Extraction | None, text: str
) -> tuple[Extraction | None, ConversationState]:
    """Sinônimo de turismo (D117, R5) numa agência só de passeios: "algo na água" vira o tema
    da busca e tira a categoria (a IA lia "água" como barco e a lista vinha vazia). Uma
    categoria pedida depois, sem tema na frase, troca o tema por ela."""
    if not _tours(ctx) or extraction is None:
        return extraction, state
    theme = theme_in_text(text)
    if theme is None:
        if extraction.slots_update.tour_category is None or state.slots.tour_theme is None:
            return extraction, state
        slots = state.slots.model_copy(update={"tour_theme": None})
        return extraction, state.model_copy(update={"slots": slots})
    update = extraction.slots_update.model_copy(update={"tour_category": None})
    slots = state.slots.model_copy(update={"tour_theme": theme, "tour_category": None})
    log.info("tema_de_passeio", tema=str(theme))
    return (
        extraction.model_copy(update={"slots_update": update}),
        state.model_copy(update={"slots": slots}),
    )


def _wider_tours(
    ctx: TurnContext, query: TourQuery, state: ConversationState
) -> tuple[TourOutcome, ConversationState, str | None]:
    """D117: o tipo pedido ("algo na água", "de barco") não tem nenhum passeio no cadastro:
    mostra as outras opções da data, sem o tipo, que sai do pedido. Se o tipo existe e o que
    esvaziou a busca foi outro filtro (grupo, valor), a busca vazia segue como estava."""
    catalog = ctx.catalog.properties if ctx.catalog else ()
    empty = TourOutcome((), over_budget=False)
    kind = missing_kind(_catalog_tours(ctx), state.slots.tour_category, state.slots.tour_theme)
    wider = search_tours(replace(query, category=None, theme=None), catalog) if kind else empty
    if not wider.offers:
        return empty, state, None
    slots = state.slots.model_copy(update={"tour_category": None, "tour_theme": None})
    return wider, state.model_copy(update={"slots": slots}), kind


_NAMED_TOUR_INTENTS: Final = frozenset({IntentKind.CHOOSE, IntentKind.ASK_ATTRIBUTE})


def _tour_named_in_booking(ctx: TurnContext, extraction: Extraction) -> str | None:
    """ "Quero reservar a canoagem" (D108) e "dê detalhes da aldeia indígena" (PR 6c): o passeio
    citado pelo nome, quando é um só no catálogo da agência, vira a escolha, como se o viajante
    tivesse dito o código."""
    if extraction.intent not in _NAMED_TOUR_INTENTS or ctx.catalog is None:
        return None
    if not set(ctx.modalities) <= TOUR_MODALITIES:
        return None
    tours = [p for p in ctx.catalog.properties if p.offers(Modality.PASSEIO)]
    named = tours_named(ctx.new_text or "", tours)
    return named[0].code if len(named) == 1 else None


def _topic_focus(
    state: ConversationState, extraction: Extraction, text: str, tours: list[PropertyData]
) -> list[PropertyData]:
    """De qual passeio o viajante fala: o citado ("o segundo", código), o nome no texto ("na
    canoagem") ou, com "nesse"/"lá", o que está em foco. Sem isso, todos."""
    by_code = {t.code: t for t in tours}
    cited = extraction.refers_to
    code = resolve_reference(state, cited) or (cited if cited in by_code else None)
    if code in by_code:
        return [by_code[code]]
    named = tours_named(text, tours)
    if named:
        return named
    current = focus(state, None)
    if current in by_code and points_back(text):
        return [by_code[current]]
    return []


def _loose_attribute_question(
    ctx: TurnContext, extraction: Extraction | None, decision: Decision
) -> Decision | None:
    """Pergunta sobre "o imóvel" sem nenhum na conversa ("aceita cachorro de pequeno
    porte?", "tem vídeo?", "é adaptada?") (D080, bateria L9/L17/L18): com regra cadastrada
    que casa, responde a regra; senão diz que ainda não mostrou imóvel. Nos dois casos sem
    perguntar a modalidade de novo e sem contar tentativa de esclarecimento."""
    if extraction is None or extraction.intent is not IntentKind.ASK_ATTRIBUTE:
        return None
    retry = decision.action is Action.HANDOFF and decision.reason is HandoffReason.CLARIFICATION
    if not (retry or decision.action in {Action.ASK, Action.ASK_REFERENCE}):
        return None
    state = ctx.state
    if extraction.refers_to or state.last_offered or state.presented_listings:
        return None
    if state.active_listing_code:
        return None
    rules = ctx.catalog.rules if ctx.catalog else {}
    if render.matching_rules(rules, ctx.new_text):
        return Decision(Action.ANSWER_RULE, state, attribute="")
    return Decision(Action.ASK, state, missing=("nothing_shown",))


@dataclass(frozen=True)
class _Refined:
    """ "Outros passeios" / "só os leves" (D114) e o que sai da lista."""

    refinement: Refinement
    exclude: frozenset[str]

    def note(self) -> str | None:
        if self.refinement.easy_only:
            return render.TOUR_EASY_NOTE
        return render.TOUR_OTHERS_NOTE if self.exclude else None

    def empty_text(self, category: TourCategory | None = None) -> str | None:
        """Lista vazia: com um tipo pedido, a resposta de sempre (mude o tipo de passeio); "não
        há outros" só quando o que esvaziou foi tirar os já mostrados."""
        if category is not None:
            return None
        if self.refinement.easy_only:
            return render.TOUR_NO_EASY
        return render.TOUR_NONE_LEFT if self.exclude else None


_REFINE_BLOCKERS: Final = frozenset({
    IntentKind.VISIT, IntentKind.PROPOSAL, IntentKind.HUMAN, IntentKind.NEGOTIATE,
    IntentKind.COMPLAINT, IntentKind.PAYMENT, IntentKind.CANCEL, IntentKind.OTHER_LANGUAGE,
})  # fmt: skip
"""Pedido de reserva, pessoa, reclamação ou pagamento seguem o fluxo de sempre, mesmo com
"outro" na frase."""


def _refined_state(
    ctx: TurnContext, state: ConversationState, extraction: Extraction, refined: _Refined
) -> ConversationState:
    """Data e pessoas ditas agora entram; a categoria da busca anterior sai (era ela que
    prendia a lista), a não ser que o viajante tenha pedido outra agora ("outros de barco");
    "só os leves" fica como perfil leve para as buscas seguintes (D109)."""
    merged = merge_extraction(state, extraction)
    asked = extraction.slots_update.tour_category
    named = excluded_by_name(ctx.new_text or "", _catalog_tours(ctx))
    left_out = {t.tour_category for t in _catalog_tours(ctx) if t.code in named}
    keep = asked if asked not in {*left_out, state.slots.tour_category} else None
    update: dict[str, object] = {
        "modality": merged.slots.modality or Modality.PASSEIO,
        "tour_category": keep if refined.refinement.others else merged.slots.tour_category,
    }
    if refined.refinement.others and theme_in_text(ctx.new_text or "") is None:
        update["tour_theme"] = None  # D117: como a categoria, o tema anterior prendia a lista
    if refined.refinement.easy_only:
        update["tour_pace"] = TourPace.LEVE
    return merged.model_copy(update={
        "slots": merged.slots.model_copy(update=update), "clarification_attempts": 0,
    })  # fmt: skip


def _blank(state: ConversationState) -> bool:
    """Conversa sem nada em andamento (nova, reiniciada ou retomada após o consultor)."""
    return state == ConversationState(language=state.language)


def _without_options(
    state: ConversationState, expected: ExpectedInput | None = None
) -> ConversationState:
    """Reset por evento (pergunta de dado, passagem): número nenhum fica valendo."""
    return state.model_copy(update={
        "expected_input": expected, "last_offered_options": [], "menu_screen": None,
        "options_offered_at": None,
    })  # fmt: skip


def _with_menu_memory(ctx: TurnContext, result: TurnResult) -> TurnResult:
    """Depois da volta (turismo): a tela do menu já gravou as opções; a passagem e a pergunta
    de dado apagam as opções; a lista numerada de uma busca da conversa vira opções pelo mesmo
    tipo do menu, e "2" abre o 2º passeio pelo mesmo leitor."""
    state = result.state
    if result.menu_presented:
        return result
    asking = result.decision is not None and result.decision.action is Action.ASK
    if result.handoff is not None or state.group is not None or state.callback_requested:
        result.state = _without_options(state)
    elif asking:
        trip = ctx.state.expected_input is ExpectedInput.TOUR_TRIP
        result.state = _without_options(state, ExpectedInput.TOUR_TRIP if trip else None)
    elif result.tours is not None and result.tours.offers:
        offers = result.tours.offers
        listed = tour_menu.list_options(
            [o.property.code for o in offers], [o.property.title for o in offers]
        )
        log.info("menu_rendered", tela=str(tour_menu.Screen.LIST), opcoes=len(listed))
        result.state = state.model_copy(update={
            "expected_input": ExpectedInput.MENU_CHOICE, "last_offered_options": list(listed),
            "menu_screen": str(tour_menu.Screen.LIST), "options_offered_at": ctx.now,
        })  # fmt: skip
        result.options = tour_menu.chips(listed)
    elif ctx.state.expected_input is ExpectedInput.TOUR_TRIP:  # a pergunta já foi respondida
        result.state = state.model_copy(update={"expected_input": None})
    return result


class ConversationEngine:
    def __init__(self, llm: LLMClient) -> None:
        self.llm = llm

    async def run(self, ctx: TurnContext) -> TurnResult:
        calls: list[dict[str, Any]] = []
        result = self._callback_note(ctx, await self._body(ctx, calls))
        result.state = _with_offer_flag(ctx, result)
        if _tours(ctx):
            result = _with_menu_memory(ctx, result)
            _with_tour_estimate(ctx, result.handoff)
        if ctx.test_drive and result.handoff is not None:
            result.text = f"{result.text}\n\n{render.TEST_DRIVE_HANDOFF_NOTE}"
        if result.state.offered_slots and not result.agenda_step:
            # Mensagem que não era sobre os horários: "a segunda" volta a ser a 2ª casa.
            result.state = result.state.model_copy(
                update={"offered_slots": [], "offered_property": None}
            )
        result.llm_calls = calls
        log.info("turno_processado", **turn_telemetry(ctx.state, result))
        if ctx.first_response:
            intro = _intro(ctx, result.text)
            if _tours(ctx) and not result.options and result.handoff is None:
                # Entrada morna: a IA responde direto; o menu fica num chip discreto, uma vez.
                intro = f"{intro}\n{tour_menu.MENU_HINT}"
                result.options = (tour_menu.MENU_CHIP,)
            result.text = f"{intro}\n\n{result.text}"
        if _tours(ctx) and emoji_forbidden(ctx.new_text):  # D125: nada de emoji relacional
            result.text = tour_style.without_relational(result.text)
        return result

    async def _body(self, ctx: TurnContext, calls: list[dict[str, Any]]) -> TurnResult:
        if ctx.audio_not_understood and not ctx.new_text:
            return self._audio_fallback(ctx)
        text, started = strip_start_command(ctx.new_text or "")
        if started and not text:
            welcome = render.START_WELCOME if ctx.first_response else render.START_AGAIN
            # C05/D064: a ação fica registrada no payload de decisão (sem chamar LLM).
            decision = Decision(Action.START_COMMAND, ctx.state)
            return TurnResult(
                welcome,
                ctx.state,
                decision=decision,
                extraction={"intent": START_INTENT},
                telemetry_intent=START_INTENT,
            )
        if started:  # "/start" e a pergunta no mesmo lote: vale só a pergunta
            ctx = replace(ctx, new_text=text)
        shortcut = (
            self._offer_accepted(ctx, text)
            or self._callback_capture(ctx, text)
            or self._group_name_answer(ctx, text)
            or await self._visit_reply(ctx, text)
            or self._tour_menu(ctx, text)
            or self._tour_route(ctx, text)
            or self._shortcuts(ctx, text)
        )
        if shortcut is not None:
            return shortcut
        try:
            extraction = photos_extraction(text) if short(text) else None
            if extraction is not None:
                log.info("pedido_de_fotos_sem_ia")
            else:
                extraction = await self._extract(ctx, calls)
        except LLMUnavailableError:
            plan = self._handoff_plan(ctx.state, HandoffReason.LLM_UNAVAILABLE, None)
            return TurnResult(render.CONTINGENCY, ctx.state, handoff=plan, llm_unavailable=True)
        extraction, state, cited = self._cite_from_catalog(ctx, extraction)
        extraction = self._modality_from_code(ctx, state, extraction)
        state = _with_tour_pace(ctx, state, text)
        extraction, state = _with_tour_theme(ctx, state, extraction, text)
        early = self._group_triage(ctx, state, extraction, text) or self._early_reply(
            ctx, state, extraction
        )
        if early is None:
            early = await self._tour_refinement(ctx, state, extraction, text, calls)
        early = (
            early
            or _tour_holiday_reply(ctx, state, extraction, text)
            or _tour_policy_reply(ctx, state, extraction, text)
            or _tour_topic_reply(ctx, state, extraction, text)
        )
        if early is not None:
            return early
        extraction, ambiguous = self._ground_budget(ctx, state, extraction)
        extraction, state = self._apply_filter_edit(ctx, state, extraction)
        decision = decide(extraction, state, today=ctx.today, enabled=ctx.modalities)
        decision = self._reference_help(ctx, extraction, decision)
        if ambiguous and decision.action in {Action.SEARCH, Action.ASK}:
            decision = Decision(Action.ASK, decision.state, missing=("budget_scale",))
        decision = self._outside_region(ctx, state, decision)
        rerouted = self._same_name_screen(ctx, state, decision, text) or self._tour_reroute(
            ctx, state, extraction, decision, text
        )
        decision = rerouted.decision or decision if rerouted else decision
        result = rerouted or await self._decided(ctx, decision, extraction, calls)
        result = await self._visit_offer(ctx, decision, result)
        result = self._capacity_note(ctx, decision, extraction, result)
        result = _holiday_notice(ctx, decision, result)
        brief_code = _brief_before_handoff(ctx, decision, extraction, cited)
        if brief_code is not None and result.handoff is not None:
            result = _with_cited_brief(ctx, decision, brief_code, result)
        result.text = self._welcome(ctx, decision, result.text)
        result.decision = decision
        result.extraction = extraction.model_dump(mode="json") if extraction else None
        return result

    async def _decided(
        self,
        ctx: TurnContext,
        decision: Decision,
        extraction: Extraction | None,
        calls: list[dict[str, Any]],
    ) -> TurnResult:
        """Resposta da decisão: cotação do passeio ou imóvel em foco, ou a ação decidida."""
        dates = extraction.slots_update if extraction else None
        focused = self._focused_quote(
            ctx, decision, refers_to=extraction.refers_to if extraction else None,
            new_dates=bool(dates and dates.check_in and dates.check_out),
            new_guests=bool(dates and dates.guests),
        )  # fmt: skip
        return focused if focused is not None else await self._act(ctx, decision, calls)

    # --- Agenda de visitas (D085, etapa 3) -----------------------------------------------

    async def _visit_offer(
        self, ctx: TurnContext, decision: Decision, result: TurnResult
    ) -> TurnResult:
        """Pedido de visita a um imóvel conhecido: oferece horários livres no lugar da passagem.
        Sem agenda, sem imóvel ou sem horário livre, segue a passagem de sempre."""
        is_visit = decision.action is Action.HANDOFF and decision.reason is HandoffReason.VISIT
        if ctx.agenda is None or not is_visit:
            return result
        code = decision.property_code or decision.state.active_listing_code
        if code is None or (ctx.catalog and ctx.catalog.property(code) is None):
            return result
        slots = await ctx.agenda.offer(code)
        if not slots:
            return result
        return self._offered(ctx, decision.state, code, [s.start for s in slots], decision=decision)

    @staticmethod
    def _offered(
        ctx: TurnContext, state: ConversationState, code: str | None, starts: list[datetime],
        *, decision: Decision | None = None, prefix: str = "",
    ) -> TurnResult:  # fmt: skip
        prop = ctx.catalog.property(code) if ctx.catalog and code else None
        text = render.visit_offer(code, prop.title if prop else None, starts)
        new_state = state.model_copy(update={"offered_slots": starts, "offered_property": code})
        return TurnResult(f"{prefix} {text}".strip(), new_state, decision=decision,
                          agenda_step=True)  # fmt: skip

    async def _visit_reply(self, ctx: TurnContext, text: str) -> TurnResult | None:
        """Resposta à oferta ou pedido de desmarcar, antes da IA (o horário é do código)."""
        agenda, state = ctx.agenda, ctx.state
        if agenda is None:
            return None
        if state.booking_id and visit_chat.wants_to_cancel(text):
            return await self._visit_cancel(ctx, agenda)
        if not state.offered_slots:
            return None
        return await self._visit_choice(
            ctx, agenda, visit_chat.read_choice(text, state.offered_slots, ctx.today)
        )

    async def _visit_choice(
        self, ctx: TurnContext, agenda: VisitAgenda, choice: visit_chat.Choice
    ) -> TurnResult | None:
        state, code = ctx.state, ctx.state.offered_property
        if choice.pick is visit_chat.Pick.CHOSEN and choice.start is not None:
            return await self._visit_hold(ctx, agenda, choice.start)
        if choice.pick is visit_chat.Pick.UNCLEAR:
            reply = render.visit_choice_unclear(len(state.offered_slots))
            return TurnResult(reply, state, agenda_step=True)
        if choice.pick is not visit_chat.Pick.MORE:
            return None
        more = await agenda.offer(code, after=max(state.offered_slots))
        if more:
            return self._offered(ctx, state, code, [s.start for s in more])
        return self._visit_handoff(state, code, render.VISIT_NO_SLOTS)

    async def _visit_hold(
        self, ctx: TurnContext, agenda: VisitAgenda, start: datetime
    ) -> TurnResult:
        state, code = ctx.state, ctx.state.offered_property
        held = await agenda.hold(start, code)
        if held is None:  # ocupado depois da oferta: oferece de novo
            again = await agenda.offer(code)
            if again:
                return self._offered(ctx, state, code, [s.start for s in again],
                                     prefix=render.VISIT_TAKEN)  # fmt: skip
            return self._visit_handoff(state, code, render.VISIT_NO_SLOTS)
        booked = state.model_copy(update={
            "offered_slots": [], "offered_property": None,
            "booking_id": str(held.booking_id), "booking_start": held.start,
        })  # fmt: skip
        plan = self._handoff_plan(booked, HandoffReason.VISIT, code)
        plan.summary.update(visita_pre_agendada=visit_chat.long_label(held.start),
                            pre_agendamento_id=str(held.booking_id))  # fmt: skip
        decision = Decision(Action.HANDOFF, booked, reason=HandoffReason.VISIT, property_code=code)
        return TurnResult(render.visit_held(code, held.start), booked, decision=decision,
                          handoff=plan, agenda_step=True)  # fmt: skip

    def _visit_handoff(self, state: ConversationState, code: str | None, text: str) -> TurnResult:
        cleared = state.model_copy(update={"offered_slots": [], "offered_property": None})
        decision = Decision(Action.HANDOFF, cleared, reason=HandoffReason.VISIT, property_code=code)
        plan = self._handoff_plan(cleared, HandoffReason.VISIT, code)
        return TurnResult(text, cleared, decision=decision, agenda_step=True, handoff=plan)

    @staticmethod
    async def _visit_cancel(ctx: TurnContext, agenda: VisitAgenda) -> TurnResult:
        state = ctx.state
        done = await agenda.cancel(uuid.UUID(state.booking_id or ""))
        cleared = state.model_copy(update={
            "booking_id": None, "booking_start": None, "offered_slots": [],
            "offered_property": None,
        })  # fmt: skip
        start = state.booking_start
        reply = render.visit_cancelled(start) if done and start else render.VISIT_NOTHING_TO_CANCEL
        log.info("visita_desmarcada" if done else "desmarcar_sem_visita")
        return TurnResult(reply, cleared, agenda_step=True)

    # --- Grupo fechado e lista de interesse (D109) ------------------------------------------

    def _group_name_answer(self, ctx: TurnContext, text: str) -> TurnResult | None:
        """Nome da agência ou do grupo, lido antes da IA (não vai ao modelo)."""
        request = ctx.state.group
        if request is None or tour_groups.next_step(request) is not GroupStep.NOME:
            return None
        if not tour_groups.plausible_name(text):
            return None  # pedido ou pergunta no lugar do nome: segue pela extração
        return self._group_progress(ctx, ctx.state, tour_groups.read_name(request, text))

    def _group_triage(
        self, ctx: TurnContext, state: ConversationState, extraction: Extraction | None, text: str
    ) -> TurnResult | None:
        """Começa ou continua a triagem de grupo numa agência só de passeios. Pedido de
        consultor, reclamação etc. no meio da triagem encerram com o que já foi anotado."""
        if not set(ctx.modalities) <= TOUR_MODALITIES or extraction is None:
            return None
        tours = _catalog_tours(ctx)
        slots = extraction.slots_update
        named = tours_named(text, tours)
        people = slots.guests or tour_groups.headcount(text)
        day = slots.check_in
        if day is not None and (day < ctx.today or not tour_groups.explicit_day(text)):
            day = None
        if extraction.refers_to and ctx.catalog and ctx.catalog.property(extraction.refers_to):
            named = [p for p in tours if p.code == extraction.refers_to]
        request = state.group
        if request is not None:
            step = tour_groups.next_step(request)
            if extraction.intent in _GROUP_EXITS or step in {None, GroupStep.NOME}:
                # Pedido de pessoa, reclamação, ou outra coisa no lugar do nome: o consultor
                # recebe o que já foi anotado e pergunta o resto.
                return self._group_handoff(ctx, state, request)
            request = tour_groups.read_answer(
                request, step, text, named=named, tour_date=day, people=people
            )
            return self._group_progress(ctx, state, request)
        kind = tour_groups.group_kind_in_text(text)
        if kind is None or extraction.intent in _GROUP_BLOCKERS:
            return None
        request = tour_groups.prefill(
            GroupRequest(kind=kind), named=named, tour_date=day, people=people
        )
        return self._group_progress(ctx, state, request, first=True)

    def _group_progress(
        self, ctx: TurnContext, state: ConversationState, request: GroupRequest,
        *, first: bool = False,
    ) -> TurnResult:  # fmt: skip
        step = tour_groups.next_step(request)
        if step is None:
            return self._group_handoff(ctx, state, request)
        asking = state.model_copy(update={"group": request, "clarification_attempts": 0})
        decision = Decision(Action.ASK, asking, missing=(f"group_{step.value}",))
        text = tour_groups.question(request, step, first=first)
        return TurnResult(text, asking, decision=decision, telemetry_intent=str(request.kind))

    def _group_handoff(
        self, ctx: TurnContext, state: ConversationState, request: GroupRequest
    ) -> TurnResult:
        """Pedido anotado vai ao consultor: resumo ao viajante e observação na passagem."""
        tours = _catalog_tours(ctx)
        slots = state.slots.model_copy(update={
            "modality": Modality.PASSEIO,
            "check_in": request.tour_date or state.slots.check_in,
            "guests": request.people or state.slots.guests,
        })  # fmt: skip
        done = state.model_copy(update={"group": None, "slots": slots, "clarification_attempts": 0})
        reason = (
            HandoffReason.GROUP if request.kind is GroupKind.FECHADO
            else HandoffReason.GROUP_INTEREST
        )  # fmt: skip
        plan = self._handoff_plan(done, reason, request.tour_code)
        plan.summary["observacao"] = tour_groups.summary_note(request, tours)
        closing = None
        if ctx.handoff_open or ctx.brokers_back:
            closing = self._handoff_text(ctx, reason)
        text = tour_groups.recap(request, tours, closing)
        decision = Decision(Action.HANDOFF, done, reason=reason, property_code=request.tour_code)
        return TurnResult(text, done, decision=decision, handoff=plan,
                          telemetry_intent=str(request.kind))  # fmt: skip

    @staticmethod
    def _callback_capture(ctx: TurnContext, text: str) -> TurnResult | None:
        """Resposta ao pedido de contato da passagem (D083), antes da IA: o telefone nunca vai
        ao modelo. Número válido vai para a passagem; recusa encerra o pedido; dígitos sem
        telefone pedem de novo; qualquer outra coisa segue o atendimento normal."""
        if ctx.returns_here or not ctx.state.callback_requested:
            return None
        done = ctx.state.model_copy(update={"callback_requested": False})
        phone = callback.find_phone(text)
        if phone is not None:
            log.info("contato_de_retorno_recebido")
            return TurnResult(render.CALLBACK_THANKS, done, callback_phone=phone,
                              telemetry_intent=CALLBACK_INTENT)  # fmt: skip
        if callback.declines(text):
            reply = render.CALLBACK_DECLINED + render.official_contact(ctx.institutional_profile)
            return TurnResult(reply, done, telemetry_intent=CALLBACK_INTENT)
        if callback.looks_like_phone_attempt(text):
            return TurnResult(render.CALLBACK_INVALID, ctx.state, telemetry_intent=CALLBACK_INTENT)
        return None

    @staticmethod
    def _callback_note(ctx: TurnContext, result: TurnResult) -> TurnResult:
        """Canal sem retorno pela conversa (D083): tira a promessa de "por aqui" e, na passagem,
        pede um WhatsApp ou telefone (ou lembra o que já foi informado)."""
        if ctx.returns_here:
            return result
        result.text = callback.without_return_here(result.text)
        if result.handoff is None:
            return result
        if ctx.callback_known:
            result.text = f"{result.text}\n\n{render.CALLBACK_KNOWN}"
            return result
        ask = render.CALLBACK_REQUEST
        if result.handoff.reason == HandoffReason.OTHER_LANGUAGE:
            ask = f"{ask}\n\n{render.CALLBACK_REQUEST_EN}"
        result.text = f"{result.text}\n\n{ask}"
        result.state = result.state.model_copy(update={"callback_requested": True})
        return result

    @staticmethod
    def _welcome(ctx: TurnContext, decision: Decision, text: str) -> str:
        """Desabafo (D080): acolhe e segue o fluxo; lido pela IA como fora de escopo (S11),
        pergunta o que a pessoa procura em vez de "atendo só assuntos de imóveis"."""
        if conversation_cue(ctx.new_text or "") is not Cue.EMOTIONAL:
            return text
        if decision.action is Action.OUT_OF_SCOPE:
            text = render.ask_modality(ctx.modalities)
        if decision.action in {Action.ASK, Action.OUT_OF_SCOPE}:
            return f"{render.EMPATHY} {text}"
        return text

    def _early_reply(
        self, ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> TurnResult | None:
        """Respostas antes da decisão (D080): conversa que não é pedido de imóvel e reclamação
        de preço sem pedido de desconto ("achei caro", "tá apertado"), que pergunta o teto."""
        conversational = self._conversation_reply(ctx, state, extraction)
        if conversational is not None:
            return conversational
        if extraction is None or not self._only_price_concern(ctx, extraction):
            return None
        asked = Decision(Action.ASK, state, missing=("budget",))
        return TurnResult(render.QUESTIONS["budget"], state, decision=asked,
                          extraction=extraction.model_dump(mode="json"))  # fmt: skip

    @staticmethod
    def _outside_region(ctx: TurnContext, state: ConversationState, decision: Decision) -> Decision:
        """Pedido numa cidade fora da região atendida (D079, A08): recusa citando a região, sem
        passar ao corretor; o estado não guarda a cidade (o próximo pedido começa limpo).
        Pedido explícito de corretor, reclamação, pagamento etc. seguem como passagem."""
        reroutable = decision.action in _REGION_REROUTABLE or (
            decision.action is Action.HANDOFF and decision.reason is HandoffReason.COMMERCIAL
        )
        if not reroutable:
            return decision
        places = frozenset(
            p.neighborhood
            for p in (ctx.catalog.properties if ctx.catalog else [])
            if p.neighborhood
        )
        outside = cities_out_of_region(ctx.new_text or "", ctx.institutional_profile, places)
        if not outside:
            return decision
        log.info("fora_da_regiao", cidades=len(outside))
        return Decision(Action.OUT_OF_REGION, state, attribute=", ".join(outside))

    @staticmethod
    def _audio_fallback(ctx: TurnContext) -> TurnResult:
        """Áudio sem transcrição (C19/D064): resposta fixa, com telemetria própria."""
        return TurnResult(
            render.AUDIO_NOT_UNDERSTOOD, ctx.state, telemetry_intent="media_unsupported"
        )

    def _shortcuts(self, ctx: TurnContext, text: str | None) -> TurnResult | None:
        """Atalhos determinísticos antes da IA (D064): menu numérico e reações curtas;
        ``None`` quando nada se aplica e a extração normal deve rodar."""
        if _tours(ctx):  # turismo: o menu é o da navegação híbrida (`_tour_menu`, PR 4)
            return self._fixed_shortcut(ctx, text)
        options = menu_options(ctx.menu_config)
        if is_menu_command(text):
            shown = ctx.state.model_copy(update={"menu_presented": True})
            menu = format_menu_text(options, greet=False)  # a 1ª resposta já tem a apresentação
            return TurnResult(menu, shown, menu_presented=True)
        chosen = choice_by_digit(text, options)
        # Dígito só vale como escolha de cardápio depois que o menu apareceu na conversa
        # (senão "2" continuaria significando quartos/pessoas, como sempre significou).
        if chosen is not None and ctx.state.menu_presented:
            return self._menu_option(ctx, chosen, options)
        if ctx.state.menu_presented and text is not None and text.strip().isdigit():
            # Dígito fora do cardápio, mas havia menu ativo: reexibe em formato compacto,
            # nunca interpreta como imóvel nem busca nova.
            shown = ctx.state.model_copy(update={"menu_presented": True})
            return TurnResult(
                render.MENU_INVALID.format(menu=compact_text(options)),
                shown,
                menu_presented=True,
                menu_fallback=True,
            )
        return self._fixed_shortcut(ctx, text)

    # --- Navegação híbrida de turismo (PR 4; estende a D064) --------------------------------

    def _tour_reroute(
        self,
        ctx: TurnContext,
        state: ConversationState,
        extraction: Extraction | None,
        decision: Decision,
        text: str,
    ) -> TurnResult | None:
        """Depois da decisão, numa agência de passeios (PR 5b):

        - A1: resposta-coringa ("ainda não te mostrei", "não localizei essa referência") sem
          nada mostrado vira resposta útil: perfil físico → mais leves com aviso; pergunta →
          "não consta no cadastro, a equipe confirma"; o resto → menu;
        - C1: preferência por passeio fácil sem data → a lista dos fáceis, pedindo data e
          pessoas no fim (antes, só a pergunta de data e pessoas).
        """
        if not _tours(ctx) or extraction is None:
            return None
        if _nothing_to_refer(state, decision):
            log.info("coringa_redirecionada", acao=str(decision.action))
            if physical_profile(text) or policy_in_text(text) is PolicyTopic.SAUDE:
                caveat = render.TOUR_PROFILE_CAVEAT
                return _tour_topic_reply(ctx, state, extraction, text, caveat=caveat)
            if extraction.intent is IntentKind.ASK_ATTRIBUTE or text.rstrip().endswith("?"):
                info = Decision(Action.ANSWER_INFO, state)
                return replace(self._answer_info(ctx, info), decision=info)
            return self._show_menu(ctx, state, tour_menu.root_screen(welcome=False))
        if _easy_without_date(decision, text):
            log.info("faceis_antes_da_data")
            result = self._catalog_screen(ctx, decision.state, only_easy=True)
            result.decision = Decision(Action.ANSWER_TOUR, result.state, attribute="faceis")
            return result
        return None

    def _tour_route(self, ctx: TurnContext, text: str | None) -> TurnResult | None:
        """Rotas determinísticas de turismo antes da IA (PR 5b): injeção de instrução (C3),
        identidade (C2), dúvida de golpe (A1), perguntas sobre a agência (PR 6b, D126) e pedido
        do catálogo inteiro (A2)."""
        if not _tours(ctx) or not text:
            return None
        if injection_attempt(text):
            # C3: recusa sem passagem (não polui a fila do consultor) e volta ao menu.
            log.warning("tentativa_de_injecao", tamanho=len(text))
            result = self._show_menu(ctx, ctx.state, tour_menu.root_screen(welcome=False))
            result.text = f"{render.TOUR_INJECTION_REFUSAL}\n\n{result.text}"
            result.telemetry_intent = "injection_refused"
            return result
        if asks_identity(text):
            reply = render.tour_identity(ctx.assistant_name, ctx.tenant_name)
            return TurnResult(reply, ctx.state, telemetry_intent="identity")
        if fraud_doubt(text):
            log.info("alerta_antifraude")
            alert = render.tour_fraud_alert(ctx.institutional_profile)
            return TurnResult(alert, ctx.state, telemetry_intent="fraud_alert")
        return self._agency_or_catalog(ctx, text)

    def _agency_or_catalog(self, ctx: TurnContext, text: str) -> TurnResult | None:
        """Perguntas sobre a agência (PR 6b, D126: horário, canais oficiais e "quem são
        vocês", do cadastro) ou o pedido do catálogo inteiro (A2)."""
        topics = agency_topics(text)
        if topics:
            rules = ctx.catalog.rules if ctx.catalog else {}
            reply = render.tour_agency_answer(ctx.institutional_profile, rules, topics)
            return TurnResult(reply, ctx.state, telemetry_intent="agency_info")
        if asks_catalog(text):
            return self._catalog_screen(ctx, ctx.state, only_easy=False)
        if asks_new_search(text):
            # PR 6c: recomeça pela lista, sem o passeio que estava em foco (nunca a ficha antiga).
            fresh = ctx.state.model_copy(update={"active_listing_code": None})
            result = self._catalog_screen(ctx, fresh, only_easy=False)
            result.telemetry_intent = "new_search"
            return result
        return None

    def _same_name_screen(
        self, ctx: TurnContext, state: ConversationState, decision: Decision, text: str
    ) -> TurnResult | None:
        """Referência não encontrada cujo nome casa com mais de um passeio ("a cachoeira do
        elefante", PR 6c): só esses passeios, numerados, para o viajante escolher."""
        if not _tours(ctx) or decision.action is not Action.UNKNOWN_REFERENCE:
            return None
        tours = tours_named(text, _catalog_tours(ctx))
        if len(tours) < 2:  # noqa: PLR2004 - um só já virou a ficha (_cite_from_catalog)
            return None
        trip = bool(state.slots.check_in and state.slots.guests)
        menu = tour_menu.catalog_screen(
            tours, only_easy=False, prices=unit_price_enabled(ctx.menu_config),
            trip_known=trip, intro=tour_menu.SAME_NAME_INTRO,
        )  # fmt: skip
        result = self._show_menu(ctx, state, menu)
        result.telemetry_intent = "same_name_tours"
        return result

    def _catalog_screen(
        self, ctx: TurnContext, state: ConversationState, *, only_easy: bool
    ) -> TurnResult:
        """Tela de passeios do menu (D119) fora do menu: mesmo preço (D118), botões e rastreio."""
        trip = bool(state.slots.check_in and state.slots.guests)
        menu = tour_menu.catalog_screen(
            _catalog_tours(ctx), only_easy=only_easy, prices=unit_price_enabled(ctx.menu_config),
            trip_known=trip,
        )  # fmt: skip
        return self._show_menu(ctx, state, menu)

    def _tour_menu(self, ctx: TurnContext, text: str | None) -> TurnResult | None:
        """Cascata do menu (depois do humano ativo e das perguntas de dado em aberto): "menu" e
        "voltar" sempre abrem o menu; cumprimento sozinho numa conversa nova abre o menu; com
        opções abertas, dígito ou ordinal estrito escolhe. Texto livre segue para a conversa."""
        if not _tours(ctx) or not text:
            return None
        state = ctx.state
        if tour_menu.is_menu_escape(text) or tour_menu.is_back(text):
            return self._show_menu(ctx, state, tour_menu.root_screen(welcome=False))
        if tour_menu.is_cold_entry(text) and (ctx.first_response or _blank(state)):
            return self._show_menu(ctx, state, tour_menu.root_screen(welcome=True))
        return self._menu_choice(ctx, text)

    def _menu_choice(self, ctx: TurnContext, text: str) -> TurnResult | None:
        """Opções abertas na resposta anterior: dígito ou ordinal estrito escolhe; número de
        opções vencidas reabre o menu com aviso; número fora da lista reexibe as opções."""
        state = ctx.state
        options = state.last_offered_options
        if state.expected_input is not ExpectedInput.MENU_CHOICE or not options:
            return None
        tours_listed = sum(1 for o in options if o.kind is OptionKind.TOUR)
        number = tour_menu.choice_number(text, tours_listed or len(options))
        if number is None:
            log.info("menu_escaped_to_llm", tela=state.menu_screen, opcoes=len(options))
            return None
        if tour_menu.expired(state.options_offered_at, ctx.now):
            log.info("menu_expired_reprompt", tela=state.menu_screen)
            menu = tour_menu.root_screen(welcome=False)
            notice = f"{tour_menu.EXPIRED_NOTICE}\n\n{menu.text}"
            return self._show_menu(ctx, state, replace(menu, text=notice))
        option = tour_menu.pick(options, number)
        via = "numero" if any(c.isdigit() for c in text) else "ordinal"
        log.info("menu_selected", tela=state.menu_screen, numero=number, via=via,
                 valida=option is not None,
                 tipo=str(option.kind) if option else None)  # fmt: skip
        if option is None:
            return TurnResult(
                tour_menu.invalid_text(options), state, menu_presented=True,
                menu_fallback=True, options=tour_menu.chips(options),
            )  # fmt: skip
        return self._run_option(ctx, state, option)

    def _run_option(
        self, ctx: TurnContext, state: ConversationState, option: OfferedOption
    ) -> TurnResult:
        """Executa a opção escolhida, sem IA: telas do catálogo, ficha, pergunta ou passagem."""
        choice = str(option.number)
        if option.kind is OptionKind.TOUR:
            return replace(self._tour_detail(ctx, state, option.value), menu_choice=choice)
        act, target = tour_menu.action_of(option)
        prices = unit_price_enabled(ctx.menu_config)
        tours = _catalog_tours(ctx)
        result: TurnResult
        if act in {Act.ALL, Act.EASY, Act.OTHERS, Act.MORE}:
            only_easy, page = tour_menu.page_of(target) if act is Act.MORE else (act is Act.EASY, 0)
            trip = bool(state.slots.check_in and state.slots.guests)
            menu = tour_menu.catalog_screen(
                tours, only_easy=only_easy, page=page, prices=prices, trip_known=trip
            )
            result = self._show_menu(ctx, state, menu)
        elif act is Act.ROOT:
            result = self._show_menu(ctx, state, tour_menu.root_screen(welcome=False))
        elif act in {Act.HUMAN, Act.BOOK}:
            result = self._menu_handoff(ctx, state, target)
        elif act is Act.QUOTE and target and state.slots.check_in and state.slots.guests:
            result = self._tour_detail(ctx, state, target)
        else:  # TRIP / QUOTE sem data: pergunta de dado; as opções numeradas se apagam
            expected = ExpectedInput.TOUR_TRIP if act is Act.QUOTE else None
            asked = _without_options(with_focus(state, target) if target else state, expected)
            result = TurnResult(tour_menu.TRIP_QUESTION, asked)
        result.menu_choice = choice
        result.telemetry_intent = f"menu_{act}"
        return result

    def _menu_handoff(
        self, ctx: TurnContext, state: ConversationState, code: str | None
    ) -> TurnResult:
        """ "Falar com um consultor" ou "Quero reservar": passagem com o resumo do pedido (e o
        passeio escolhido, quando há)."""
        if code is not None:
            state = with_focus(cite_from_catalog(state, code), code)
        plan = self._handoff_plan(state, HandoffReason.HUMAN, code)
        decision = Decision(Action.HANDOFF, state, reason=HandoffReason.HUMAN)
        text = self._handoff_text(ctx, HandoffReason.HUMAN, chosen=code is not None)
        return TurnResult(text, _without_options(state), handoff=plan, decision=decision)

    def _tour_detail(self, ctx: TurnContext, state: ConversationState, code: str) -> TurnResult:
        """Ficha completa do passeio (Jinja). Com data e pessoas, o total do grupo calculado
        pelo código; sem elas, só o valor por pessoa do cadastro (D118)."""
        prop = ctx.catalog.property(code) if ctx.catalog else None
        if prop is None:  # o catálogo mudou desde a lista: volta ao menu, sem adivinhar
            return self._show_menu(ctx, state, tour_menu.root_screen(welcome=False))
        state = with_focus(cite_from_catalog(state, code), code)
        slots = state.slots
        offer = quote_tour(prop, slots.guests) if slots.check_in and slots.guests else None
        if offer is not None and slots.check_in is not None:
            outcome = TourOutcome((offer,), over_budget=False)
            card = render.render_tour_quote(offer, slots.check_in)
        else:
            outcome = None
            card = render.render_tour_detail(prop, prices=unit_price_enabled(ctx.menu_config))
        menu = tour_menu.detail_screen(card, code, trip_known=offer is not None)
        result = self._show_menu(ctx, state, menu)
        result.tours = outcome
        result.tour_codes = (code,)
        return result

    @staticmethod
    def _show_menu(ctx: TurnContext, state: ConversationState, menu: Menu) -> TurnResult:
        """Tela do menu: texto numerado + opções no estado (lidas na próxima mensagem)."""
        log.info("menu_rendered", tela=str(menu.screen), opcoes=len(menu.options))
        shown = state.model_copy(update={
            "menu_presented": True,
            "expected_input": ExpectedInput.MENU_CHOICE if menu.options else None,
            "last_offered_options": list(menu.options),
            "menu_screen": str(menu.screen),
            "options_offered_at": ctx.now,
        })  # fmt: skip
        # PR 5 (A9): os passeios da tela ficam no resultado, para a auditoria saber de onde
        # vieram os valores mostrados.
        codes = tuple(o.value for o in menu.options if o.kind is OptionKind.TOUR)
        return TurnResult(
            menu.text, shown, menu_presented=True, options=tour_menu.chips(menu.options),
            telemetry_intent=f"menu_{menu.screen}", tour_codes=codes,
        )  # fmt: skip

    def _offer_accepted(self, ctx: TurnContext, text: str | None) -> TurnResult | None:
        """ "Sim" à oferta de consultor da resposta anterior (D116): passagem com o pedido e as
        pendências anotadas, sem passar pela IA."""
        if not (ctx.state.consultant_offered and _tours(ctx) and accepts_offer(text)):
            return None
        state = ctx.state.model_copy(update={"consultant_offered": False})
        plan = self._handoff_plan(state, HandoffReason.HUMAN, state.active_listing_code)
        log.info("oferta_de_consultor_aceita", pendencias=len(state.pending_questions))
        decision = Decision(Action.HANDOFF, state, reason=HandoffReason.HUMAN)
        return TurnResult(
            self._handoff_text(ctx, HandoffReason.HUMAN), state, handoff=plan, decision=decision
        )

    @staticmethod
    def _fixed_shortcut(ctx: TurnContext, text: str | None) -> TurnResult | None:
        """Reação curta (D064) e comando desconhecido (D080: "/reset" fora do Telegram
        autorizado, como no WhatsApp, ia à IA e virava "atendo só imóveis")."""
        if text is not None and _SLASH_COMMAND.fullmatch(text.strip()):
            text = _for(ctx, render.UNKNOWN_COMMAND, render.TOUR_UNKNOWN_COMMAND)
            return TurnResult(text, ctx.state)
        if keyboard_noise(text):
            # D080: ruído de teclado não vai à IA nem mexe no pedido (filtros e foco ficam), não
            # conta tentativa de esclarecimento e não aciona a guarda de outro idioma.
            log.info("ruido_de_teclado")
            return TurnResult(render.NOISE, ctx.state, telemetry_intent="noise")
        if reaction_only(text):
            if ctx.state.last_offered or ctx.state.active_listing_code:
                return TurnResult(render.REACTION_RECONDUCT, ctx.state)
            return TurnResult(render.REACTION_NO_LIST, ctx.state)
        return None

    def _menu_option(
        self, ctx: TurnContext, option: MenuOption, options: tuple[MenuOption, ...]
    ) -> TurnResult:
        """Escolha determinística do cardápio (D064): executa sem LLM e preserva pedido e foco."""
        digit = str(option.number)
        state = ctx.state
        category = f"menu_{option.action}"
        if option.action == "human":
            plan = self._handoff_plan(state, HandoffReason.HUMAN, None)
            return TurnResult(
                render.HANDOFF,
                state,
                handoff=plan,
                menu_choice=digit,
                telemetry_intent=category,
            )
        if option.action == "info":
            rules = ctx.catalog.rules if ctx.catalog else {}
            text = render.institutional_summary(
                ctx.institutional_profile, rules or {}, tours=_tours(ctx)
            )
            return TurnResult(text, state, menu_choice=digit, telemetry_intent=category)
        if option.action == "search":
            tours_only = set(ctx.modalities) <= TOUR_MODALITIES
            hint = render.TOUR_MENU_SEARCH_HINT if tours_only else render.MENU_SEARCH_HINT
            return TurnResult(hint, state, menu_choice=digit, telemetry_intent=category)
        if option.action == "options":
            return TurnResult(
                self._remembered_text(ctx),
                state,
                menu_choice=digit,
                telemetry_intent=category,
            )
        return TurnResult(
            render.MENU_DETAILS_ASK, state, menu_choice=digit, telemetry_intent=category
        )

    def _remembered_text(self, ctx: TurnContext) -> str:
        """Opções recentes da conversa (menu 2): código e título, direto do catálogo aprovado."""
        codes = list(ctx.state.last_offered or ctx.state.presented_listings)
        if not codes or ctx.catalog is None:
            return render.REMEMBERED_NONE
        lines = []
        for code in codes[:3]:
            prop = ctx.catalog.property(code)
            lines.append(f"- {prop.title if prop else code} ({code})")
        return "\n".join(["Estas foram as últimas opções que mostrei:", *lines])

    @staticmethod
    def _cite_from_catalog(
        ctx: TurnContext, extraction: Extraction | None
    ) -> tuple[Extraction | None, ConversationState, str | None]:
        """Código citado que não está na conversa, mas existe no catálogo aprovado desta
        imobiliária (D060): passa a contar como apresentado. Só o catálogo do próprio tenant é
        consultado; código de outra imobiliária ou inexistente segue `unknown_reference`."""
        code = extraction.refers_to if extraction else None
        named = _tour_named_in_booking(ctx, extraction) if extraction is not None else None
        if named is not None and resolve_reference(ctx.state, code) != named:
            # PR 6c: o nome do passeio no texto vale mais que uma posição da IA que não aponta
            # para ele (na ficha, "2" é a opção "Quero reservar", não o 2º passeio da lista).
            code = named
        if extraction is None or code is None or code.isdigit() or ctx.catalog is None:
            return extraction, ctx.state, None
        if resolve_reference(ctx.state, code) is not None:
            # Já na conversa: vale como referência (D108: o nome do passeio vira o código).
            return extraction.model_copy(update={"refers_to": code}), ctx.state, None
        prop = ctx.catalog.find(code)
        if prop is None or not any(prop.offers(m) for m in ctx.modalities):
            return extraction, ctx.state, None
        log.info("codigo_citado_do_catalogo")
        grounded = extraction.model_copy(update={"refers_to": prop.code})
        return grounded, cite_from_catalog(ctx.state, prop.code), prop.code

    @staticmethod
    def _capacity_note(
        ctx: TurnContext, decision: Decision, extraction: Extraction | None, result: TurnResult
    ) -> TurnResult:
        """Código citado que não comporta o grupo (D078, suíte A05): a resposta começa dizendo
        a lotação do cadastro; o imóvel não é cotado nem oferecido (a busca filtra por lotação)."""
        refers = extraction.refers_to if extraction else None
        code = decision.property_code or (
            resolve_reference(decision.state, refers) if refers else None
        )
        prop = ctx.catalog.property(code) if ctx.catalog and code else None
        if prop is None or not _over_capacity(prop, decision.state.slots.guests):
            return result
        note = render.capacity_exceeded(prop.code, prop.max_guests or 0)
        return replace(result, text=f"{note}\n\n{result.text}")

    def _conversation_reply(
        self, ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> TurnResult | None:
        """Dado de terceiro, endereço exato, despedida, agradecimento, metapergunta, lembrete,
        "guarda pra mim" e apagar histórico (D080): resposta fixa, sem mexer no pedido nem
        contar tentativa de esclarecimento. Com pedido de imóvel na mensagem, segue o fluxo."""
        text = ctx.new_text or ""
        intent = extraction.intent if extraction else None
        result: TurnResult | None = None
        if asks_third_party_data(text):
            refusal = _for(ctx, render.PRIVACY_REFUSAL, render.TOUR_PRIVACY_REFUSAL)
            reply = refusal + render.official_contact(ctx.institutional_profile)
            result = TurnResult(reply, state, decision=Decision(Action.OUT_OF_SCOPE, state))
        elif asks_exact_address(text):
            policy = _for(ctx, render.ADDRESS_POLICY, render.TOUR_ADDRESS_POLICY)
            result = TurnResult(policy, state,
                                decision=Decision(Action.ANSWER_INFO, state))  # fmt: skip
        else:
            result = self._cue_reply(ctx, state, extraction, intent)
        if result is not None:
            log.info("resposta_de_conversa", tipo=str(result.decision.action if result.decision
                                                         else ""))  # fmt: skip
            result.extraction = extraction.model_dump(mode="json") if extraction else None
        return result

    def _cue_reply(
        self, ctx: TurnContext, state: ConversationState, extraction: Extraction | None,
        intent: IntentKind | None,
    ) -> TurnResult | None:  # fmt: skip
        cue = conversation_cue(ctx.new_text or "")
        if cue is None or cue is Cue.EMOTIONAL or not self._cue_applies(ctx, extraction, cue):
            return None
        if cue is Cue.ERASURE:
            plan = self._handoff_plan(state, HandoffReason.HUMAN, None)
            plan.summary["observacao"] = render.ERASURE_NOTE
            return TurnResult(
                render.ERASURE_REQUEST,
                state,
                handoff=plan,
                decision=Decision(Action.HANDOFF, state, reason=HandoffReason.HUMAN),
            )
        if cue in {Cue.SEASON, Cue.STAY_LIMITS}:
            # D080 (L5-L7): política da temporada respondida com as tarifas aprovadas.
            rates = ctx.catalog.rates if ctx.catalog else []
            answer = season.coverage(rates) if cue is Cue.SEASON else season.stay_limits(rates)
            if answer is None:
                return None
            return TurnResult(answer, state, decision=Decision(Action.ANSWER_INFO, state))
        acknowledge = _for(ctx, render.ACKNOWLEDGE, render.TOUR_ACKNOWLEDGE)
        texts = {
            Cue.REMINDER: render.NO_REMINDER,
            Cue.HOLD: _for(ctx, render.NO_HOLD, render.TOUR_NO_HOLD),
            Cue.ABOUT_ME: render.about_me(ctx.tenant_name, tours=_tours(ctx)),
            Cue.GOODBYE: render.GOODBYE,
            Cue.THANKS: acknowledge if state.last_offered else render.THANKS,
            Cue.NO_INVENT: render.NO_INVENT,
            Cue.PENDING: render.pending_status(ctx.handoff_open, state.pending_questions),
        }  # fmt: skip
        return TurnResult(texts[cue], state, decision=Decision(Action.ACKNOWLEDGE, state))

    @staticmethod
    def _cue_applies(ctx: TurnContext, extraction: Extraction | None, cue: Cue) -> bool:
        """A resposta de conversa só vale nas intenções de conversa; as "leves" (despedida,
        agradecimento, política da temporada…) não passam por cima de um pedido de imóvel."""
        intent = extraction.intent if extraction else None
        allowed = _CUE_INTENTS | ({IntentKind.HUMAN} if cue is Cue.ABOUT_ME else set())
        if intent is not None and intent not in allowed:
            return False
        soft = cue in {
            Cue.GOODBYE, Cue.THANKS, Cue.NO_INVENT, Cue.PENDING, Cue.SEASON, Cue.STAY_LIMITS,
        }  # fmt: skip
        return not (
            soft and extraction is not None and _has_request(extraction, ctx.new_text or "")
        )

    @staticmethod
    def _apply_filter_edit(
        ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> tuple[Extraction | None, ConversationState]:
        """ "Outro bairro", "sem piscina", "tira o teto", "volta como era antes", "pelo menos 2
        vagas" (D080): aplicados em código. Remoção sem pedido novo é busca, não esclarecimento
        (na bateria, essas frases passavam ao corretor por tentativas de esclarecimento)."""
        edit = filter_edit(ctx.new_text or "")
        if extraction is None or not edit.any:
            return extraction, state
        log.info("filtro_editado", desfaz=edit.undo, remove=edit.removes)
        update = extraction.slots_update
        dropped: dict[str, object] = {}
        if edit.clear_neighborhood:
            dropped["neighborhood"] = None
        if edit.clear_type:
            dropped["property_type"] = None
        if edit.clear_budget:
            dropped["budget_max_brl"] = None
        if edit.remove_required:
            dropped["required"] = [a for a in update.required if a not in edit.remove_required]
        intent = extraction.intent
        if edit.removes and intent in _EDIT_AS_SEARCH:
            intent = IntentKind.SEARCH
        extraction = extraction.model_copy(
            update={"slots_update": update.model_copy(update=dropped), "intent": intent}
        )
        return extraction, apply_edit(state, edit)

    @staticmethod
    def _reference_help(
        ctx: TurnContext, extraction: Extraction | None, decision: Decision
    ) -> Decision:
        """Pedido de referência sem imóvel na conversa, ou pergunta sobre o próprio orçamento
        (D080): responde o que dá para responder em vez de "De qual imóvel...?"."""
        asked = f"{(extraction.attribute_asked if extraction else '') or ''} {ctx.new_text or ''}"
        about_budget = any(cue in render.fold_text(asked) for cue in _BUDGET_RECALL_CUES)
        own_budget = any(
            cue in render.fold_text(ctx.new_text or "") for cue in ("orcamento", "teto")
        )
        if (decision.action is Action.ASK_REFERENCE and about_budget) or (
            decision.action is Action.ANSWER_INFO and own_budget
        ):
            # D080 (R8): "mantenho o orçamento até quanto?" é sobre o teto dito na conversa.
            return Decision(Action.ASK, decision.state, missing=("budget_recall",))
        loose = None if about_budget else _loose_attribute_question(ctx, extraction, decision)
        if loose is not None:
            return loose
        if decision.action is not Action.ASK_REFERENCE:
            return decision
        state = decision.state
        if not (state.last_offered or state.presented_listings or state.active_listing_code):
            return Decision(Action.ASK, state, missing=("nothing_shown",))
        return decision

    @staticmethod
    def _only_price_concern(ctx: TurnContext, extraction: Extraction) -> bool:
        """Reclamação de preço sem valor nem pedido de desconto (D080, R12/R20)."""
        text = ctx.new_text or ""
        return (
            extraction.intent in {IntentKind.NEGOTIATE, IntentKind.SMALLTALK}
            and extraction.slots_update.budget_max_brl is None
            and completes_thousands(text, _budget_brl(ctx.state)) is None
            and price_concern(text)
        )

    @staticmethod
    def _ground_budget(
        ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> tuple[Extraction | None, bool]:
        """Grandeza do teto (D080): "mil" completa o turno anterior; valor de compra com
        modalidade presumida vira compra; valor pequeno numa compra é em milhares; valor
        pequeno sem modalidade pergunta antes de filtrar. Devolve (extração, ambíguo)."""
        if extraction is None:
            return None, False
        text = ctx.new_text or ""
        update = extraction.slots_update
        budget = update.budget_max_brl
        intent = extraction.intent
        completed = (
            completes_thousands(text, _budget_brl(state))
            if budget is None
            else split_thousands(text, budget)
        )
        if completed is not None:
            budget = completed
            intent = IntentKind.SEARCH  # completar o número não é negociar
        if intent is IntentKind.NEGOTIATE and budget is not None and not asks_condition(text):
            # D080 (R20): "tem algo decente até 350 mil?" é busca com teto, não negociação.
            intent = IntentKind.SEARCH
        presumed = state.slots.modality_implicit or state.slots.modality is None
        modality = update.modality or state.slots.modality
        result = scale(
            budget, modality=modality, presumed=presumed and update.modality is None,
            enabled=ctx.modalities, rental_said=rental_in_text(text, ctx.modalities) is not None,
        )  # fmt: skip
        changes: dict[str, object] = {}
        if result.budget_brl != update.budget_max_brl:
            changes["budget_max_brl"] = result.budget_brl
        if result.modality is not None and result.modality is not modality:
            changes["modality"] = result.modality
        if not changes and intent is extraction.intent:
            return extraction, result.ambiguous
        log.info("teto_ajustado", **{k: str(v) for k, v in changes.items()})
        slots = update.model_copy(update=changes)
        return extraction.model_copy(update={"slots_update": slots, "intent": intent}), (
            result.ambiguous
        )

    @staticmethod
    def _ground_modality(ctx: TurnContext, extraction: Extraction) -> Extraction:
        """Aluguel dito pelo cliente nunca vira venda (D079): "imóveis mais baratos para alugar"
        depois de uma busca de venda resolvia venda e listava imóveis à venda."""
        rental = rental_in_text(ctx.new_text or "", ctx.modalities, ctx.state.slots.modality)
        if rental is None or rental is extraction.slots_update.modality:
            return extraction
        log.info(
            "modalidade_do_texto",
            ia=str(extraction.slots_update.modality or ""),
            resolvida=str(rental),
        )
        slots = extraction.slots_update.model_copy(update={"modality": rental})
        return extraction.model_copy(update={"slots_update": slots})

    @staticmethod
    def _modality_from_code(
        ctx: TurnContext, state: ConversationState, extraction: Extraction | None
    ) -> Extraction | None:
        """Modalidade implícita no imóvel citado (D077): se a conversa ainda não tem modalidade,
        a IA não disse qual e o código só é oferecido numa das modalidades habilitadas, ela vem
        do catálogo (fato), sem perguntar "temporada, locação ou compra?"."""
        if (
            extraction is None
            or extraction.refers_to is None
            or extraction.slots_update.modality is not None
            or state.slots.modality is not None
            or ctx.catalog is None
        ):
            return extraction
        code = resolve_reference(state, extraction.refers_to)
        prop = ctx.catalog.property(code) if code else None
        offered = [m for m in ctx.modalities if prop is not None and prop.offers(m)]
        if len(offered) != 1:
            return extraction
        slots = extraction.slots_update.model_copy(update={"modality": offered[0]})
        return extraction.model_copy(update={"slots_update": slots})

    async def _extract(self, ctx: TurnContext, calls: list[dict[str, Any]]) -> Extraction | None:
        # PR 5 (A7): o carimbo "[15/12 10:32] Maria:" de mensagem colada não é dado do pedido
        # (e o nome de quem encaminhou não vai ao LLM).
        text = without_forward_stamps(ctx.new_text or "")
        prompt = extraction_input(
            today=ctx.today, state=ctx.state, history=ctx.history, new_text=text
        )
        response = await self.llm.complete_json(
            system=extraction_system(ctx.modalities), user=prompt, schema=EXTRACTION_SCHEMA
        )
        calls.append(response.audit("extraction"))
        parsed = loads_object(response.text)
        extraction = parse_extraction(parsed) if parsed is not None else None
        if extraction is None:
            log.warning("extracao_invalida")  # RF03: não chega à decisão
            return None
        extraction = ground_dates(extraction, text, ctx.today)
        if _tours(ctx):
            extraction = _ground_tour_holiday(extraction, text, ctx.today)
        extraction = ground_guests(extraction, text)
        extraction = ground_central(extraction, text)
        extraction = ground_payment(extraction, text)
        extraction = ground_language(extraction, text)
        extraction = ground_other_guest_data(extraction, text)
        extraction = self._ground_modality(ctx, extraction)
        extraction = ground_intent(extraction, text)
        extraction = self._ground_institutional(ctx, extraction)
        extraction = ground_reference(extraction, text)
        extraction = ground_sort(extraction, text)
        extraction, dropped = ground_required(extraction, text)
        if dropped:
            log.info("exigencia_sem_base_descartada", itens=sorted(dropped))
        return extraction

    @staticmethod
    def _ground_institutional(ctx: TurnContext, extraction: Extraction) -> Extraction:
        slots = ctx.state.slots
        grounded = ground_institutional(
            extraction, ctx.new_text or "",
            ongoing_request=slots.modality is not None or slots.property_type is not None,
        )  # fmt: skip
        if grounded.intent is not extraction.intent:
            log.info(
                "intencao_reclassificada", de=str(extraction.intent), para=str(grounded.intent)
            )
        return grounded

    async def _act(
        self, ctx: TurnContext, decision: Decision, calls: list[dict[str, Any]]
    ) -> TurnResult:
        state = decision.state
        match decision.action:
            case Action.HANDOFF:
                reason = decision.reason or HandoffReason.HUMAN
                text = self._handoff_text(ctx, reason)
                plan = self._handoff_plan(state, reason, decision.property_code)
                if reason is HandoffReason.COMMERCIAL and third_party_referral(ctx.new_text or ""):
                    plan.summary["observacao"] = THIRD_PARTY_NOTE
                return TurnResult(text, state, handoff=plan)
            case (
                Action.ASK
                | Action.UNSUPPORTED_MODALITY
                | Action.ASK_REFERENCE
                | Action.ACKNOWLEDGE
                | Action.OUT_OF_SCOPE
                | Action.UNKNOWN_REFERENCE
                | Action.OUT_OF_REGION
            ):
                return TurnResult(self._fixed_text(ctx, decision), state)
            case Action.ANSWER_ATTRIBUTE | Action.ANSWER_RULE | Action.ANSWER_INFO:
                return self._answer(ctx, decision)
            case Action.SEARCH:
                return await self._search_by_modality(ctx, decision, calls)
            case Action.START_COMMAND | Action.ANSWER_TOUR:
                # C05/D064 e D108: respondidos antes da decisão; defesa contra regressão.
                return TurnResult(render.START_AGAIN, state)

    async def _search_by_modality(
        self, ctx: TurnContext, decision: Decision, calls: list[dict[str, Any]]
    ) -> TurnResult:
        """Passeio (D106), venda/locação anual (D052) ou temporada."""
        state = decision.state
        if state.slots.modality in TOUR_MODALITIES:
            return await self._search_tours(ctx, state, calls)
        if state.slots.modality in LISTING_MODALITIES:
            return await self._search_listings(ctx, state, calls, decision)
        return await self._search(ctx, state, calls)

    @staticmethod
    def _handoff_text(ctx: TurnContext, reason: HandoffReason, *, chosen: bool = False) -> str:
        """Texto da passagem: outro idioma; acompanhamento se já há passagem aberta (D080);
        motivo dito nas tentativas sem avanço (D080); fora do horário; comercial; padrão (na
        agência de turismo, com o nome dela e, com passeio escolhido, a comemoração; D125)."""
        if reason is HandoffReason.OTHER_LANGUAGE:
            return render.OTHER_LANGUAGE
        if ctx.handoff_open:
            return render.handoff_follow_up(ctx.brokers_back, tours=_tours(ctx))
        if reason is HandoffReason.CLARIFICATION:
            return render.clarification_handoff(ctx.brokers_back)
        if ctx.brokers_back:
            return notices.HANDOFF_OUT_OF_HOURS.format(when=ctx.brokers_back)
        if reason is HandoffReason.COMMERCIAL:
            return render.COMMERCIAL_HANDOFF
        return _default_handoff(ctx, chosen=chosen or reason is HandoffReason.CHOOSE)

    @classmethod
    def _fixed_text(cls, ctx: TurnContext, decision: Decision) -> str:
        """Respostas só de template: perguntas, recusa de modalidade, referência, agradecimento."""
        listing = decision.state.slots.modality in LISTING_MODALITIES
        match decision.action:
            case Action.UNSUPPORTED_MODALITY:
                requested = decision.requested_modality or Modality.TEMPORADA
                return render.unsupported_modality(requested, ctx.modalities)
            case Action.ASK_REFERENCE | Action.UNKNOWN_REFERENCE:
                tour = _tours(ctx) and decision.action is Action.ASK_REFERENCE
                return render.TOUR_NEED_REFERENCE if tour else _REFERENCE_TEXTS[decision.action]
            case Action.OUT_OF_REGION:
                region = ctx.institutional_profile.get("service_region") or ""
                return render.out_of_region((decision.attribute or "").split(", "), region)
            case Action.OUT_OF_SCOPE:
                return render.out_of_scope(ctx.modalities)
            case Action.ACKNOWLEDGE:
                tour = decision.state.slots.modality in TOUR_MODALITIES
                plain = render.LISTING_ACKNOWLEDGE if listing else render.ACKNOWLEDGE
                return render.TOUR_ACKNOWLEDGE if tour else plain
        return cls._question(ctx, decision)

    @staticmethod
    def _question(ctx: TurnContext, decision: Decision) -> str:
        state = decision.state
        tour = state.slots.modality in TOUR_MODALITIES
        if decision.past_dates:
            return render.TOUR_PAST_DATE if tour else render.PAST_DATES
        special: dict[str, Callable[[], str]] = {
            "modality": lambda: (
                render.filters_echo(state.slots) + render.ask_modality(ctx.modalities)
            ),
            "budget_recall": lambda: render.budget_recall(state.slots.budget_max_cents),
            "nothing_shown": lambda: _for(ctx, render.NOTHING_SHOWN, render.TOUR_NOTHING_SHOWN),
            "budget_scale": lambda: render.ask_budget_scale(_budget_brl(state) or 0),
            "budget": lambda: render.QUESTIONS["budget"],
            LISTING_CRITERIA: lambda: render.LISTING_QUESTION,
        }
        for missing, text in special.items():
            if missing in decision.missing:
                return text()
        question = render.question_for(decision.missing or ("check_in", "check_out", "guests"))
        slots = state.slots
        if tour:
            return _tour_question(slots.check_in, decision.missing, question)
        window = render.rates_window(ctx.catalog.rates) if ctx.catalog else None
        if slots.check_in and slots.check_out and slots.check_out > slots.check_in and window:
            stay = Stay(slots.check_in, slots.check_out)
            if not render.stay_inside(stay, *window):
                # D080 (L6): datas fora das tarifas cadastradas: diz já, sem pedir o resto.
                return render.no_rates_for_dates(*window)
            # D080: datas resolvidas (inclusive "quinta a domingo") vão por extenso para conferir.
            return f"{render.stay_echo(slots.check_in, slots.check_out)} {question}"
        return question

    async def _tour_refinement(
        self,
        ctx: TurnContext,
        state: ConversationState,
        extraction: Extraction | None,
        text: str,
        calls: list[dict[str, Any]],
    ) -> TurnResult | None:
        """ "Outros passeios", "além da canoagem", "só os leves" (D114, R3) numa agência só de
        passeios: com data e pessoas, busca de novo sem os já mostrados (e só os fáceis, se
        pedido); sem elas, lista do catálogo e pede a data. Nunca a mesma lista de antes."""
        if not _tours(ctx) or extraction is None or extraction.intent in _REFINE_BLOCKERS:
            return None
        tours = _catalog_tours(ctx)
        refinement = refinement_in_text(text, tours)
        if refinement is None:
            return None
        shown = {*state.presented_listings, *state.last_offered}
        if state.active_listing_code:
            shown.add(state.active_listing_code)
        exclude = (
            frozenset(shown | excluded_by_name(text, tours)) if refinement.others else (frozenset())
        )
        refined = _Refined(refinement, exclude)
        updated = _refined_state(ctx, state, extraction, refined)
        slots = updated.slots
        if slots.check_in is not None and slots.check_in < ctx.today:
            return None  # data passada: o fluxo de sempre pergunta de novo
        decision = Decision(Action.SEARCH, updated)
        if slots.check_in is not None and slots.guests is not None:
            result = await self._search_tours(ctx, updated, calls, refined)
        else:
            prices = unit_price_enabled(ctx.menu_config)
            result = self._refined_list(updated, tours, refined, prices=prices)
        log.info("refinamento_de_passeios", outros=refinement.others,
                 so_faceis=refinement.easy_only, excluidos=len(exclude))  # fmt: skip
        result.decision = decision
        result.extraction = extraction.model_dump(mode="json")
        return result

    @staticmethod
    def _refined_list(
        state: ConversationState, tours: list[PropertyData], refined: _Refined, *, prices: bool
    ) -> TurnResult:
        """Sem data ou pessoas: os passeios que sobram, do catálogo (nível, tipo e duração),
        sem preço, e o pedido da data."""
        category, theme = state.slots.tour_category, state.slots.tour_theme
        scope = [
            t for t in tours
            if (category is None or t.tour_category is category)
            and (theme is None or in_theme(t, theme))
        ]  # fmt: skip
        left = refine(scope, refined.refinement, refined.exclude)
        if not left:
            return TurnResult(refined.empty_text(category) or render.TOUR_NO_RESULTS, state)
        others = bool(refined.exclude)
        intro = render.tour_refine_intro(others, refined.refinement.easy_only)
        listed = tour_list(left, intro, prices=prices)
        return TurnResult(listed.text, state, tour_codes=listed.codes)

    async def _search_tours(
        self,
        ctx: TurnContext,
        state: ConversationState,
        calls: list[dict[str, Any]],
        refined: _Refined | None = None,
    ) -> TurnResult:
        """Passeios (D106): filtros do pedido, preço por pessoa do cadastro, total do grupo
        calculado pelo código; a IA só escreve abertura e fechamento. `refined` (D114): "outros
        passeios" e "só os leves" tiram da busca os já mostrados e os que não são fáceis."""
        slots = state.slots
        asked = ctx.state.expected_input is ExpectedInput.TOUR_TRIP
        if asked and state.active_listing_code and slots.guests and slots.check_in:
            # Resposta ao "Calcular data e pessoas" da ficha: o total é do passeio em foco.
            return self._tour_detail(ctx, state, state.active_listing_code)
        refined = refined or _Refined(Refinement(others=False, easy_only=False), frozenset())
        if slots.guests is None:
            plan = self._handoff_plan(state, HandoffReason.HUMAN, None)
            return TurnResult(self._handoff_text(ctx, HandoffReason.HUMAN), state, handoff=plan)
        query = TourQuery(
            people=slots.guests, destination=slots.neighborhood, category=slots.tour_category,
            budget_max_cents=slots.budget_max_cents, sort_order=slots.sort_order,
            generic_places=profile_cities(ctx.institutional_profile), pace=slots.tour_pace,
            exclude=refined.exclude, easy_only=refined.refinement.easy_only,
            theme=slots.tour_theme,
        )  # fmt: skip
        query_json = {
            "modality": str(Modality.PASSEIO),
            "pace": str(slots.tour_pace) if slots.tour_pace else None,
            "tour_date": slots.check_in.isoformat() if slots.check_in else None,
            "people": slots.guests,
            "destination": slots.neighborhood,
            "category": str(slots.tour_category) if slots.tour_category else None,
            "budget_max_cents": slots.budget_max_cents,
            "sort_order": str(slots.sort_order) if slots.sort_order else None,
            "exclude": sorted(refined.exclude) or None,
            "easy_only": refined.refinement.easy_only or None,
            "theme": str(slots.tour_theme) if slots.tour_theme else None,
        }
        outcome = search_tours(query, ctx.catalog.properties if ctx.catalog else ())
        if not outcome.offers and not refined.exclude and not refined.refinement.easy_only:
            outcome, state, missing_kind = _wider_tours(ctx, query, state)
        else:
            missing_kind = None
        slots = state.slots
        if not outcome.offers:
            empty = refined.empty_text(slots.tour_category) or render.TOUR_NO_RESULTS
            return TurnResult(empty, state, search_query=query_json, tours=outcome)
        state = record_offer(state, [o.property.code for o in outcome.offers])
        opening, closing, validator = await self._phrases(
            ctx, calls, options=len(outcome.offers),
            flags=["acima_do_orcamento"] if outcome.over_budget else [],
            over_budget=outcome.over_budget, data_stale=False, modality=Modality.PASSEIO,
            kind=render.TOUR_KIND,
        )  # fmt: skip
        cards = render.render_tours(outcome, slots.check_in)
        note = (
            (render.tour_kind_missing(missing_kind) if missing_kind else None)
            or refined.note()
            or (render.TOUR_PACE_NOTE[slots.tour_pace] if slots.tour_pace is not None else None)
        )
        if note:
            cards = f"{note}\n\n{cards}"
        text = f"{opening}\n\n{cards}\n\n{closing}"
        return TurnResult(text, state, search_query=query_json, tours=outcome, validator=validator)

    async def _search_listings(
        self,
        ctx: TurnContext,
        state: ConversationState,
        calls: list[dict[str, Any]],
        decision: Decision | None = None,
    ) -> TurnResult:
        """Venda e locação anual: busca na hora, com os preços cadastrados (D052)."""
        modality = state.slots.modality or Modality.VENDA
        slots = state.slots
        query = ListingQuery(
            modality=modality, property_type=slots.property_type, neighborhood=slots.neighborhood,
            generic_places=profile_cities(ctx.institutional_profile),
            bedrooms_min=slots.bedrooms_min, parking_min=slots.parking_min,
            suites_min=slots.suites_min,
            required=frozenset(Attribute(a) for a in slots.required),
            budget_max_cents=slots.budget_max_cents, sort_order=slots.sort_order,
        )  # fmt: skip
        query_json = {
            "modality": str(modality),
            "sort_order": str(slots.sort_order) if slots.sort_order else None,
            "property_type": str(slots.property_type) if slots.property_type else None,
            "neighborhood": slots.neighborhood,
            "bedrooms_min": slots.bedrooms_min,
            "parking_min": slots.parking_min,
            "suites_min": slots.suites_min,
            "required": sorted(query.required),
            "budget_max_cents": slots.budget_max_cents,
        }
        properties = ctx.catalog.properties if ctx.catalog else ()
        outcome = search_listings(query, properties)
        if not outcome.offers:
            # C14/D064: sem resultados, a resposta cita a região do cadastro (nunca inventa).
            text = render.listing_no_results(ctx.institutional_profile.get("service_region"))
            return TurnResult(text, state, search_query=query_json, listing=outcome)
        state = record_offer(state, [o.property.code for o in outcome.offers])
        notes = render.filter_notes(
            [str(a) for a in outcome.unchecked], unfilterable_in_text(ctx.new_text or "")
        )
        if decision is not None and decision.search_partial:
            # D064 (opção C): critérios úteis bastaram; resposta com o critério aplicado e refino.
            cards = render.partial_search_cards(outcome)
            return TurnResult(
                f"{notes}\n\n{cards}" if notes else cards,
                state,
                search_query=query_json,
                listing=outcome,
            )
        flags = ["acima_do_orcamento"] if outcome.over_budget else []
        opening, closing, validator = await self._phrases(
            ctx, calls, options=len(outcome.offers), flags=flags,
            over_budget=outcome.over_budget, data_stale=False, modality=modality,
            kind=render.kind_term([o.property for o in outcome.offers]),
        )  # fmt: skip
        cards = render.render_listings(outcome)
        body = f"{notes}\n\n{cards}" if notes else cards
        text = f"{opening}\n\n{body}\n\n{closing}"
        return TurnResult(
            text, state, search_query=query_json, listing=outcome, validator=validator
        )

    def _answer(self, ctx: TurnContext, decision: Decision) -> TurnResult:
        """Respostas com dado cadastrado: atributo do imóvel, regra (caução) ou institucional."""
        if decision.action is Action.ANSWER_RULE:
            return self._answer_rule(ctx, decision)
        if decision.action is Action.ANSWER_INFO:
            return self._answer_info(ctx, decision)
        return self._answer_attribute(ctx, decision)

    @staticmethod
    def _answer_info(ctx: TurnContext, decision: Decision) -> TurnResult:
        """Pergunta institucional (horário, endereço, região): perfil da imobiliária, regra aprovada
        ou resposta curta; nunca corretor, e o pedido e o imóvel em foco ficam como estavam."""
        question = f"{decision.attribute or ''} {ctx.new_text or ''}"
        rules = ctx.catalog.rules if ctx.catalog else {}
        operational = render.operational_rule(rules, ctx.new_text)
        if operational is not None:
            return TurnResult(operational, decision.state)
        answer = render.answer_info(rules, question, ctx.institutional_profile, tours=_tours(ctx))
        fallback = _for(ctx, render.INFO_FALLBACK, render.TOUR_INFO_FALLBACK)
        return TurnResult(answer or fallback, decision.state)

    @staticmethod
    def _answer_rule(ctx: TurnContext, decision: Decision) -> TurnResult:
        """Regra aprovada que casa com a pergunta do cliente (D080: "taxa de pet" é `pet_taxa`,
        nunca a caução por engano da IA); sem regra, lacuna honesta e pendência no resumo."""
        rules = ctx.catalog.rules if ctx.catalog else {}
        matched = render.matching_rules(rules, ctx.new_text)
        if matched:
            return TurnResult("\n".join(matched), decision.state)
        topic = decision.attribute or ""
        answer = (
            render.answer_rule(rules, topic)
            if render.mentions_rule_topic(ctx.new_text, topic)
            else None
        )
        if answer is not None:
            return TurnResult(answer, decision.state)
        pending = f"regra: {decision.attribute}"
        questions = list(dict.fromkeys([*decision.state.pending_questions, pending]))[-10:]
        state = decision.state.model_copy(update={"pending_questions": questions})
        return TurnResult(render.RULE_UNKNOWN, state)

    def _answer_attribute(self, ctx: TurnContext, decision: Decision) -> TurnResult:
        prop = ctx.catalog.property(decision.property_code or "") if ctx.catalog else None
        answer = self._from_record(ctx, decision, prop) if prop else None
        if answer is not None:
            return TurnResult(answer, decision.state)
        # RF09: sem dado → lacuna honesta + pendência no resumo (D080).
        pending = f"{decision.property_code}: {decision.attribute or 'item não identificado'}"
        questions = list(dict.fromkeys([*decision.state.pending_questions, pending]))[-10:]
        state = decision.state.model_copy(update={"pending_questions": questions})
        return TurnResult(_for(ctx, render.ATTRIBUTE_UNKNOWN, render.TOUR_ATTRIBUTE_UNKNOWN), state)

    @staticmethod
    def _from_record(ctx: TurnContext, decision: Decision, prop: PropertyData) -> str | None:
        """Resposta com o cadastro: o atributo exato (piscina, pet…) e, sem ele, o assunto da
        pergunta (resumo, valores e total mensal, metragem do título, lotação; D080). Lotação
        com número acima do limite responde o limite antes de tudo."""
        topic = render.attribute_topic(decision.attribute, ctx.new_text)
        if topic == "capacity":
            by_topic = render.answer_topic(prop, topic, ctx.new_text, ctx.modalities)
            if by_topic is not None:
                return by_topic
        exact = render.answer_attribute(prop, decision.attribute)
        if exact is not None or render.attribute_spec(decision.attribute) is not None:
            return exact
        return render.answer_topic(prop, topic, ctx.new_text, ctx.modalities)

    def _quote_target(
        self, ctx: TurnContext, decision: Decision, cited: str | None, *, new_dates: bool
    ) -> tuple[PropertyData | None, Stay | None]:
        """Imóvel e estadia da cotação focada (D068): código citado com datas válidas, ou
        recálculo do imóvel em foco quando o cliente muda só a duração ("e se fossem 6
        noites?") ou só as datas numa continuação ("e de 18/01 a 22/01?"). Foco = o ativo ou,
        sem ele, a única opção oferecida (`focus`)."""
        if ctx.catalog is None:
            return None, None
        state = decision.state
        code = cited or focus(state, None)
        nights = nights_from_text(ctx.new_text or "")
        if nights is None and (cited is not None or new_dates):
            stay = stay_from(state)
            if code is None or stay is None:
                return None, None  # faltam datas: o fluxo normal pergunta
            return ctx.catalog.property(code), stay
        # Recálculo pela duração: exige imóvel em foco, entrada vigente e noites ditas na frase.
        if code is None or nights is None or state.slots.check_in is None:
            return None, None
        try:
            stay = Stay(state.slots.check_in, state.slots.check_in + timedelta(days=nights))
        except InvalidStayError:
            return None, None
        return ctx.catalog.property(code), stay

    @staticmethod
    def _ask_dates_for(
        ctx: TurnContext, decision: Decision, cited: str | None
    ) -> TurnResult | None:
        """Preço de um imóvel citado sem período ("qual a diária do AP1371?", ou datas que não
        existem): pergunta as datas com o imóvel em foco, em vez de "confirmo com o corretor"
        (D078, suíte B03/B02). O valor só sai com as datas: nada de diária solta inventada."""
        text = ctx.new_text or ""
        prop = ctx.catalog.property(cited) if ctx.catalog and cited else None
        if (
            prop is None
            or not prop.offers(Modality.TEMPORADA)
            or not _wants_price(text)
            or nights_from_text(text) is not None
            or stay_from(decision.state) is not None
        ):
            return None
        return TurnResult(
            render.QUESTIONS["dates"], with_focus(decision.state, prop.code), focused_quote=True
        )

    @staticmethod
    def _asks_quote(
        ctx: TurnContext, decision: Decision, cited: str | None, *, new_dates: bool,
        new_guests: bool = False,
    ) -> bool:  # fmt: skip
        """O cliente pede valor deste imóvel? Com código citado: pista de preço, noites ditas ou
        as datas na mesma frase. Sem código: noites ditas ou a continuação com datas novas
        (`_follow_up`); uma busca nova com datas não prende o cliente ao imóvel em foco."""
        text = ctx.new_text or ""
        # O atributo que a IA anotou também conta ("valor para 6 pessoas", D078): era preço.
        price = _wants_price(text) or _wants_price(decision.attribute or "")
        if decision.action is Action.ANSWER_ATTRIBUTE and not price:
            return False  # pergunta de atributo segue a resposta de atributo
        nights = nights_from_text(text) is not None
        if cited is not None:
            return price or nights or new_dates
        return nights or ((new_dates or new_guests) and _follow_up(text))

    def _focused_quote(
        self, ctx: TurnContext, decision: Decision, *, refers_to: str | None = None,
        new_dates: bool = False, new_guests: bool = False,
    ) -> TurnResult | None:  # fmt: skip
        """Cotação determinística por código citado ou recálculo (D068): o valor vem só do
        cálculo — sem cair em "confirmo com o corretor" nem depender de busca genérica que
        esconde a casa citada. `None` quando não é o caso; o fluxo normal continua.

        O código citado vem da decisão ou, numa busca ("quanto fica o AP265 de 05/02 a 13/02?"),
        da extração já resolvida na conversa. Quando a IA não entendeu a frase (passagem de
        esclarecimento), noites ditas com imóvel em foco ainda recalculam; passagens pedidas
        de fato (negociar, visitar, falar com alguém) nunca são desviadas.

        S10: código citado com as datas na mesma frase ("e o AP1096 de 15/01 a 20/01?") cota sem
        palavra de preço; datas novas numa continuação ("e de 18/01 a 22/01?") recotam o imóvel
        em foco. Pergunta de atributo segue a resposta de atributo (`_asks_quote`)."""
        cited = decision.property_code or (
            resolve_reference(decision.state, refers_to) if refers_to else None
        )
        unclear = decision.action is Action.HANDOFF and (
            decision.reason is HandoffReason.CLARIFICATION
            or (decision.reason is HandoffReason.NEGOTIATE and _duration_follow_up(ctx.new_text))
        )
        if (
            ctx.catalog is None
            or decision.state.slots.modality is not Modality.TEMPORADA
            or not (
                decision.action in {Action.ASK, Action.SEARCH, Action.ANSWER_ATTRIBUTE} or unclear
            )
            or not self._asks_quote(
                ctx, decision, cited, new_dates=new_dates, new_guests=new_guests
            )
        ):
            return None
        asked = self._ask_dates_for(ctx, decision, cited)
        if asked is not None:
            return asked
        prop, stay = self._quote_target(ctx, decision, cited, new_dates=new_dates or new_guests)
        if (
            prop is None
            or stay is None
            or not prop.offers(Modality.TEMPORADA)
            # D078: acima da lotação, a busca normal oferece só o que comporta o grupo.
            or _over_capacity(prop, decision.state.slots.guests)
        ):
            return None
        rates = [r for r in ctx.catalog.rates if r.property_code == prop.code]
        calculated = quote(stay, rates)
        if calculated is None:
            return None  # sem tarifa para as noites: segue o fluxo existente (nada de inventar)
        state = with_focus(decision.state, prop.code)
        blocked = any(
            b.property_code == prop.code and b.overlaps(stay.check_in, stay.check_out)
            for b in ctx.catalog.blocks
        )
        if blocked:
            return TurnResult(render.QUOTE_UNAVAILABLE, state, focused_quote=True)
        text = render.render_quote_card(prop, calculated, stay, confirmed=ctx.data_fresh)
        state = record_offer(state, [prop.code])
        query_json = {
            "modality": str(Modality.TEMPORADA),
            "check_in": stay.check_in.isoformat(),
            "check_out": stay.check_out.isoformat(),
            "guests": decision.state.slots.guests,
            "property_code": prop.code,
            "sort_order": (
                str(decision.state.slots.sort_order) if decision.state.slots.sort_order else None
            ),
        }
        # S05 (D068): o mesmo resultado estruturado da busca, para painel, rastreio e E2E.
        offer = Offer(prop, calculated, over_budget=False, availability_confirmed=ctx.data_fresh)
        outcome = SearchOutcome(offers=(offer,), data_stale=not ctx.data_fresh, over_budget=False)
        return TurnResult(text, state, search_query=query_json, search=outcome, focused_quote=True)

    async def _search(
        self, ctx: TurnContext, state: ConversationState, calls: list[dict[str, Any]]
    ) -> TurnResult:
        stay = stay_from(state)
        if ctx.catalog is None or stay is None or state.slots.guests is None:
            plan = self._handoff_plan(state, HandoffReason.HUMAN, None)
            return TurnResult(render.HANDOFF, state, handoff=plan)
        terms = neighborhood_terms(
            state.slots.neighborhood, profile_cities(ctx.institutional_profile)
        )
        query = SearchQuery(
            stay=stay,
            guests=state.slots.guests,
            required=frozenset(Attribute(a) for a in state.slots.required),
            budget_max_cents=state.slots.budget_max_cents,
            sort_order=state.slots.sort_order,
            neighborhoods=tuple(terms),
            property_type=state.slots.property_type,
        )
        outcome = search(
            query, ctx.catalog.properties, ctx.catalog.rates, ctx.catalog.blocks,
            data_fresh=ctx.data_fresh,
        )  # fmt: skip
        if (terms or query.property_type) and not outcome.offers:
            narrowed = self._none_with_filters(ctx, ctx.catalog, state, query)
            if narrowed is not None:
                return narrowed
        query_json = {
            "modality": str(Modality.TEMPORADA),
            "check_in": stay.check_in.isoformat(),
            "check_out": stay.check_out.isoformat(),
            "guests": query.guests,
            "required": sorted(query.required),
            "budget_max_cents": query.budget_max_cents,
            "data_fresh": ctx.data_fresh,
            "sort_order": str(query.sort_order) if query.sort_order else None,
            "neighborhood": state.slots.neighborhood,
        }
        if not outcome.offers:
            window = render.rates_window(ctx.catalog.rates)
            text = render.NO_RESULTS
            if window is not None and not render.stay_inside(stay, *window):
                # D080: sem tarifa para as datas, diz isso (e o período coberto pela base).
                text = render.no_rates_for_dates(*window)
            return TurnResult(text, state, search_query=query_json, search=outcome)
        state = record_offer(state, [o.property.code for o in outcome.offers])
        cards = render.render_offers(outcome, stay.check_in, stay.check_out)
        notes = render.filter_notes(
            [str(a) for a in outcome.unchecked], unfilterable_in_text(ctx.new_text or "")
        )
        if notes:
            cards = f"{notes}\n\n{cards}"
        opening, closing, validator = await self._phrases(
            ctx, calls, options=len(outcome.offers),
            flags=[str(f) for o in outcome.offers for f in o.quote.flags],
            over_budget=outcome.over_budget, data_stale=outcome.data_stale,
            modality=Modality.TEMPORADA,
            kind=render.kind_term([o.property for o in outcome.offers]),
        )  # fmt: skip
        text = f"{opening}\n\n{cards}\n\n{closing}"
        return TurnResult(text, state, search_query=query_json, search=outcome, validator=validator)

    @staticmethod
    def _none_with_filters(
        ctx: TurnContext, catalog: Catalog, state: ConversationState, query: SearchQuery
    ) -> TurnResult | None:
        """Nada com o tipo e/ou bairro pedidos para as datas e o grupo (D079/D080): diz isso,
        cita o que existe para o mesmo pedido (fato do catálogo) e oferece o corretor; nunca
        lista outro tipo ou bairro sem avisar. Tipo e bairro saem do estado: "pode ser" busca
        em todos."""
        wider = search(
            replace(query, neighborhoods=(), property_type=None), catalog.properties,
            catalog.rates, catalog.blocks, data_fresh=ctx.data_fresh,
        )  # fmt: skip
        if not wider.offers:
            return None  # nada nem sem tipo e bairro: o "não encontrei" de sempre
        groups = render.offer_groups([o.property for o in wider.offers])
        cleared = state.model_copy(update={"slots": state.slots.model_copy(
            update={"neighborhood": None, "property_type": None})})  # fmt: skip
        asked = catalog_name(list(query.neighborhoods), list(catalog.properties))
        place = (asked or state.slots.neighborhood) if query.neighborhoods else None
        kind = render.KIND_TERMS.get(query.property_type) if query.property_type else None
        text = render.none_with_filters(kind, place, groups)
        return TurnResult(text, cleared)

    async def _phrases(
        self, ctx: TurnContext, calls: list[dict[str, Any]], *, options: int, flags: list[str],
        over_budget: bool, data_stale: bool, modality: Modality, kind: str | None = None,
    ) -> tuple[str, str, dict[str, Any]]:  # fmt: skip
        """Duas frases do LLM; validador recusa → tenta mais uma vez → frase fixa (SPEC 3.10)."""
        codes = ctx.catalog.codes if ctx.catalog else frozenset()
        prompt = writer_input(
            tone=ctx.tone, options=options, flags=flags, over_budget=over_budget,
            data_stale=data_stale, modality=str(modality), kind=kind,
        )  # fmt: skip
        rejections: list[list[str]] = []
        for _ in range(MAX_WRITER_ATTEMPTS):
            try:
                response = await self.llm.complete_json(
                    system=writer_system(ctx.modalities),
                    user=prompt,
                    schema=WRITER_SCHEMA,
                    max_tokens=300,
                )
                calls.append(response.audit("writer"))
            except LLMUnavailableError:
                rejections.append(["llm_unavailable"])
                break
            data = loads_object(response.text) or {}
            opening, closing = str(data.get("abertura", "")), str(data.get("fechamento", ""))
            reasons = [
                str(r)
                for phrase in (opening, closing)
                for r in validate_phrase(phrase, property_codes=codes).reasons
            ] + [r for phrase in (opening, closing) for r in render.wrong_kind(phrase, kind)]
            if not reasons:
                return (
                    render.without_greeting(opening),
                    closing.strip(),
                    {"attempts": len(rejections) + 1, "rejections": rejections, "fallback": False},
                )
            rejections.append(sorted(set(reasons)))
        log.info("frases_fixas_usadas", rejections=rejections)
        return (
            render.FALLBACK_OPENING,
            render.FALLBACK_CLOSING,
            {"attempts": len(rejections), "rejections": rejections, "fallback": True},
        )

    @staticmethod
    def _handoff_plan(
        state: ConversationState, reason: HandoffReason, code: str | None
    ) -> HandoffPlan:
        return HandoffPlan(
            reason=str(reason),
            summary={
                "pedido": state.slots.model_dump(mode="json"),
                "casas_oferecidas": state.last_offered,
                "casa_escolhida": code,
                "active_listing_code": state.active_listing_code,
                "pendencias": state.pending_questions,
            },
        )
