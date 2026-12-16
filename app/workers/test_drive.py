"""Test-drive da agência de turismo pelo link do operador (D112).

O operador cria em `/operador/demo` um link para uma agência de passeios ativa, com validade,
cota de mensagens e modo de exibição. Quem abre `/demo/entrar/<token>` ganha uma visita
(cookie `rd_demo`) e um telefone fictício só dele (`app/domain/test_drive.py`): duas pessoas no
mesmo link nunca veem a conversa uma da outra; só a cota do link é compartilhada, somada num
`UPDATE` atômico.

Cada mensagem segue o caminho do produto (`ingest_for_tenant` → debounce → worker → IA →
decisão e busca no código → cartões). Como o telefone está na faixa do simulador, a resposta é
gravada como `simulated` (nunca chamada à Meta) e a passagem fica no painel sem aviso pelo
WhatsApp. Nada é ligado aos canais da agência (sem número, rota ou chat do site), então o
WhatsApp oficial, o Telegram e o chat do site convivem sem conflito.

Quando o link vence ou é revogado, os contatos dos visitantes daquele link (com conversas,
mensagens, buscas e passagens, em cascata) são apagados; outro link da mesma agência, as
conversas reais e a trilha (`audit_log`, imutável) não são tocados.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.media_storage import MediaStorage
from app.adapters.whatsapp_webhook import InboundMessage
from app.core.audit import append_audit
from app.core.logging import get_logger
from app.core.rls import global_session, tenant_session
from app.core.security import hash_token, new_token
from app.domain import simulation as sim
from app.domain import test_drive as td
from app.domain import tour_menu
from app.domain.lifecycle import OUT_OF_SERVICE
from app.domain.modality import TOUR_MODALITIES, Modality, normalize
from app.domain.state import load_state
from app.models import Contact, Conversation, DemoLink, DemoVisitor, Message, Tenant
from app.models.enums import Direction, MessageKind, TenantStatus
from app.workers.ingest import ingest_for_tenant
from app.workers.live_simulator import (
    ChatMessage,
    DecisionView,
    HandoffView,
    LiveSimulator,
    decision_view,
)
from app.workers.media_purge import delete_files, media_keys
from app.workers.queue import WorkQueue

log = get_logger(__name__)

VISIT_PREFIX: Final = "rd:testdrive:visit:"
TEST_DRIVE_CHANNEL: Final = "test-drive"
"""`phone_number_id` simbólico das mensagens de entrada (a rota é a agência do link)."""
INBOUND_ID_PREFIX: Final = f"{sim.SIMULATED_ID_PREFIX}td."
TYPING_FOR: Final = timedelta(seconds=90)
"""Depois disso sem resposta, a tela para de mostrar "digitando…"."""
PHONE_ATTEMPTS: Final = 8
MAX_PURGE_PER_RUN: Final = 50

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class TestDriveError(Exception):
    """Mensagem pronta para a tela."""

    __test__ = False  # o pytest não confunde com classe de teste


@dataclass(frozen=True)
class Visit:
    key: str
    link_id: uuid.UUID
    tenant_id: uuid.UUID
    phone: str
    """Telefone fictício deste visitante (E.164 com `+`)."""

    @property
    def wa_id(self) -> str:
        return self.phone.removeprefix("+")


@dataclass(frozen=True)
class LinkState:
    link_id: uuid.UUID
    tenant_id: uuid.UUID
    mode: td.Mode
    used: int
    cap: int
    open: bool
    """Não revogado, não vencido e com agência atendendo."""


@dataclass(frozen=True)
class Agency:
    id: uuid.UUID
    name: str
    is_demo: bool


@dataclass(frozen=True)
class LinkRow:
    link: DemoLink
    agency: str
    status: str
    """"ativo", "vencido", "revogado" ou "limite atingido"."""


@dataclass
class TestDriveView:
    __test__ = False
    agency: str
    mode: td.Mode
    phone: str
    messages: list[ChatMessage] = field(default_factory=list)
    typing: bool = False
    facts: list[sim.Fact] = field(default_factory=list)
    decision: DecisionView | None = None
    handoffs: list[HandoffView] = field(default_factory=list)
    quota_notice: str | None = None
    closed: str | None = None
    """Texto quando o link venceu, foi revogado ou a cota acabou."""
    suggestions: tuple[str, ...] = ()
    options: tuple[tour_menu.Chip, ...] = ()
    """Botões do menu de turismo (PR 4), lidos do estado da conversa."""
    interactive: bool = td.INTERACTIVE_BUTTONS
    """D125: desenha `options` como botões; desligado (o visitante digita, como no celular)."""


def _eligible(tenant: Tenant) -> bool:
    return (
        tenant.status == TenantStatus.ACTIVE
        and tenant.active_snapshot_id is not None
        and set(normalize(tenant.modalities or ())) <= TOUR_MODALITIES
    )


def link_status(link: DemoLink, now: datetime) -> str:
    if link.revoked_at is not None:
        return "revogado"
    if link.expires_at <= now:
        return "vencido"
    if link.messages_used >= link.max_messages:
        return "limite atingido"
    return "ativo"


class TestDriveService:
    __test__ = False

    def __init__(
        self,
        *,
        sessions: async_sessionmaker[AsyncSession],
        redis: Redis,
        queue: WorkQueue,
        storage: MediaStorage | None = None,
        clock: Clock = _utcnow,
    ) -> None:
        self.sessions, self.redis, self.queue, self.storage = sessions, redis, queue, storage
        self.clock = clock

    # --- Operador -------------------------------------------------------------------------

    async def agencies(self, operator_id: uuid.UUID | None) -> list[Agency]:
        """Agências de passeio ativas com planilha aprovada; as de demonstração primeiro."""
        async with global_session(self.sessions, user_id=operator_id) as session:
            rows = list(await session.scalars(select(Tenant)))
        tenants = [t for t in rows if _eligible(t)]
        ordered = sorted(tenants, key=lambda t: (not t.is_demo, t.name))
        return [Agency(t.id, t.name, t.is_demo) for t in ordered]

    async def create_link(
        self, operator_id: uuid.UUID | None, tenant_id: uuid.UUID, request: td.LinkRequest
    ) -> tuple[str, DemoLink]:
        """Confere a agência e grava o link sob o RLS dela: vale para o painel do operador e
        para o `make demo-link` (sem usuário)."""
        token = new_token()
        now = self.clock()
        link = DemoLink(
            token_hash=hash_token(token), label=request.label, created_by=operator_id,
            tenant_id=tenant_id, created_at=now, expires_at=now + request.validity,
            max_messages=request.max_messages, mode=request.mode.value,
        )  # fmt: skip
        async with tenant_session(self.sessions, tenant_id, user_id=operator_id) as session:
            tenant = await session.get(Tenant, tenant_id)
            if tenant is None or not _eligible(tenant):
                raise TestDriveError(
                    "Escolha uma agência de passeios ativa e com planilha aprovada."
                )
            session.add(link)
            await session.flush()
            await session.refresh(link)
        log.info("test_drive_link_criado", link_id=str(link.id), tenant_id=str(tenant_id))
        return token, link

    async def links(self, operator_id: uuid.UUID | None) -> list[LinkRow]:
        names = {a.id: a.name for a in await self.agencies(operator_id)}
        async with global_session(self.sessions, user_id=operator_id) as session:
            rows = list(
                await session.scalars(select(DemoLink).order_by(DemoLink.created_at.desc()))
            )
            missing = {r.tenant_id for r in rows if r.tenant_id and r.tenant_id not in names}
            if missing:
                found = await session.execute(
                    select(Tenant.id, Tenant.name).where(Tenant.id.in_(missing))
                )
                names |= {row[0]: row[1] for row in found}
        now = self.clock()
        return [
            LinkRow(r, names.get(r.tenant_id, "—") if r.tenant_id else "kit antigo",
                    link_status(r, now))
            for r in rows
        ]  # fmt: skip

    async def revoke(self, link_id: uuid.UUID, user_id: uuid.UUID) -> int:
        """Revoga e apaga na hora as conversas dos visitantes deste link."""
        async with global_session(self.sessions, user_id=user_id) as session:
            await session.execute(
                update(DemoLink)
                .where(DemoLink.id == link_id, DemoLink.revoked_at.is_(None))
                .values(revoked_at=self.clock())
            )
        log.info("test_drive_link_revogado", link_id=str(link_id))
        return await self.purge_link(link_id)

    # --- Visita ---------------------------------------------------------------------------

    async def _link(self, link_id: uuid.UUID) -> LinkState | None:
        """Situação do link. O estado da agência é lido sob o RLS dela (o `tenant` não aparece
        numa sessão global)."""
        async with global_session(self.sessions) as session:
            link = await session.get(DemoLink, link_id)
            if link is None or link.tenant_id is None:
                return None
            tenant_id, revoked, expires = link.tenant_id, link.revoked_at, link.expires_at
            mode, used, cap = td.Mode(link.mode), link.messages_used, link.max_messages
        async with tenant_session(self.sessions, tenant_id) as session:
            tenant_status = await session.scalar(
                select(Tenant.status).where(Tenant.id == tenant_id)
            )
        open_ = (
            revoked is None
            and expires > self.clock()
            and tenant_status is not None
            and tenant_status not in OUT_OF_SERVICE
        )
        return LinkState(link_id, tenant_id, mode, used, cap, open_)

    async def start_visit(self, token: str) -> str | None:
        """Token de link aberto → visitante novo, com telefone próprio; devolve o cookie."""
        now = self.clock()
        async with global_session(self.sessions) as session:
            link = await session.scalar(
                select(DemoLink).where(
                    DemoLink.token_hash == hash_token(token),
                    DemoLink.revoked_at.is_(None),
                    DemoLink.expires_at > now,
                    DemoLink.tenant_id.is_not(None),
                )
            )
            if link is None or link.tenant_id is None:
                return None
            link_id, tenant_id, expires = link.id, link.tenant_id, link.expires_at
        async with tenant_session(self.sessions, tenant_id) as session:
            await session.execute(
                update(DemoLink)
                .where(DemoLink.id == link_id)
                .values(last_used_at=now, visits=DemoLink.visits + 1)
            )
        phone = await self._new_visitor(link_id, tenant_id)
        cookie = new_token()
        visit = Visit(VISIT_PREFIX + hash_token(cookie), link_id, tenant_id, phone)
        await self._save(visit, expires)
        log.info("test_drive_visita_iniciada", link_id=str(link_id))
        return cookie

    async def _new_visitor(self, link_id: uuid.UUID, tenant_id: uuid.UUID) -> str:
        """Telefone fictício livre nesta agência (nem visitante vivo nem contato existente)."""
        for _ in range(PHONE_ATTEMPTS):
            phone = td.new_visitor_phone()
            try:
                async with tenant_session(self.sessions, tenant_id) as session:
                    session.add(DemoVisitor(link_id=link_id, tenant_id=tenant_id,
                                            phone_e164=phone))  # fmt: skip
            except IntegrityError:
                continue
            async with tenant_session(self.sessions, tenant_id) as session:
                taken = await session.scalar(
                    select(Contact.id).where(Contact.phone_e164 == phone).limit(1)
                )
            if taken is None:
                return phone
            await self._forget(tenant_id, phone)
        raise TestDriveError("Não deu para abrir a conversa agora. Tente de novo.")

    async def _forget(self, tenant_id: uuid.UUID, phone: str) -> None:
        async with tenant_session(self.sessions, tenant_id) as session:
            await session.execute(
                delete(DemoVisitor).where(
                    DemoVisitor.tenant_id == tenant_id, DemoVisitor.phone_e164 == phone
                )
            )

    async def _save(self, visit: Visit, expires: datetime) -> None:
        ttl = max(int((expires - self.clock()).total_seconds()), 1)
        payload = {"link": str(visit.link_id), "tenant": str(visit.tenant_id), "phone": visit.phone}
        await self.redis.set(visit.key, json.dumps(payload), ex=ttl)

    async def visit(self, cookie: str | None) -> Visit | None:
        """Visita do cookie (mesmo com o link já encerrado: a tela explica o porquê)."""
        if not cookie:
            return None
        raw = await self.redis.get(VISIT_PREFIX + hash_token(cookie))
        if raw is None:
            return None
        data = json.loads(raw)
        return Visit(
            VISIT_PREFIX + hash_token(cookie), uuid.UUID(data["link"]), uuid.UUID(data["tenant"]),
            str(data["phone"]),
        )  # fmt: skip

    async def restart(self, visit: Visit) -> Visit:
        """Outro telefone fictício: a conversa recomeça do zero, como um viajante novo."""
        state = await self._link(visit.link_id)
        async with global_session(self.sessions) as session:
            expires = await session.scalar(
                select(DemoLink.expires_at).where(DemoLink.id == visit.link_id)
            )
        if state is None or not state.open or expires is None:
            raise TestDriveError(td.LINK_CLOSED)
        fresh = Visit(visit.key, visit.link_id, visit.tenant_id,
                      await self._new_visitor(visit.link_id, visit.tenant_id))  # fmt: skip
        await self._save(fresh, expires)
        return fresh

    # --- Conversa -------------------------------------------------------------------------

    async def say(self, visit: Visit, text: str) -> None:
        text = sim.clean_text(text)
        if not text:
            return
        await self._spend(visit)
        now = self.clock()
        message = InboundMessage(
            phone_number_id=TEST_DRIVE_CHANNEL,
            external_id=f"{INBOUND_ID_PREFIX}{uuid.uuid4().hex}",
            wa_id=visit.wa_id, kind=MessageKind.TEXT, timestamp=now, text=text,
        )  # fmt: skip
        result = await ingest_for_tenant(
            message, tenant_id=visit.tenant_id, sessions=self.sessions, queue=self.queue, now=now
        )
        if result.silenced:
            log.info("test_drive_limite_anti_abuso", link_id=str(visit.link_id))

    async def _spend(self, visit: Visit) -> None:
        """Uma mensagem da cota do link, de forma atômica (vale para todos os visitantes)."""
        before = await self._link(visit.link_id)
        if before is None or not before.open:
            raise TestDriveError(td.LINK_CLOSED)
        now = self.clock()
        async with tenant_session(self.sessions, visit.tenant_id) as session:
            spent = await session.scalar(
                update(DemoLink)
                .where(
                    DemoLink.id == visit.link_id,
                    DemoLink.revoked_at.is_(None),
                    DemoLink.expires_at > now,
                    DemoLink.messages_used < DemoLink.max_messages,
                )
                .values(messages_used=DemoLink.messages_used + 1, last_used_at=now)
                .returning(DemoLink.messages_used)
            )
        if spent is not None:
            return
        state = await self._link(visit.link_id)
        if state is not None and state.open:
            raise TestDriveError(td.QUOTA_EXHAUSTED)
        raise TestDriveError(td.LINK_CLOSED)

    async def view(self, visit: Visit) -> TestDriveView:
        state = await self._link(visit.link_id)
        if state is None:
            return TestDriveView("", td.Mode.CLIENTE, visit.phone, closed=td.LINK_CLOSED)
        async with tenant_session(self.sessions, visit.tenant_id) as session:
            tenant = await session.get(Tenant, visit.tenant_id)
            modalities = normalize(tenant.modalities or ()) if tenant else ()
            view = TestDriveView(
                tenant.name if tenant else "", state.mode, visit.phone,
                facts=sim.slot_facts({}, modalities),
                suggestions=td.suggestions(self.clock().date()),
            )  # fmt: skip
            conversation = await session.scalar(
                select(Conversation)
                .join(Contact, Contact.id == Conversation.contact_id)
                .where(Contact.phone_e164 == visit.phone)
                .order_by(Conversation.created_at.desc())
                .limit(1)
            )
            if conversation is not None:
                await self._fill(session, view, conversation, modalities)
        if not state.open:
            view.closed = td.LINK_CLOSED
        elif state.used >= state.cap:
            view.closed = td.QUOTA_EXHAUSTED
        else:
            view.quota_notice = td.quota_warning(state.used, state.cap)
        return view

    async def _fill(
        self, session: AsyncSession, view: TestDriveView, conversation: Conversation,
        modalities: Sequence[Modality],
    ) -> None:  # fmt: skip
        view.messages = await LiveSimulator.read_messages(session, conversation.id)
        newest = (
            await session.execute(
                select(Message.direction, Message.created_at)
                .where(Message.conversation_id == conversation.id)
                .order_by(Message.created_at.desc())
                .limit(1)
            )
        ).first()
        view.typing = bool(
            newest and newest[0] == Direction.INBOUND and self.clock() - newest[1] < TYPING_FOR
        )
        view.options = tour_menu.state_chips(load_state(conversation.state_json))
        if view.mode is not td.Mode.APRESENTACAO:
            return
        state = conversation.state_json or {}
        view.facts = sim.slot_facts(state.get("slots") or {}, modalities) + sim.focus_facts(state)
        view.decision = decision_view(await LiveSimulator.read_events(session, conversation.id))
        view.handoffs = await LiveSimulator.read_handoffs(session, conversation.id)

    # --- Expurgo --------------------------------------------------------------------------

    async def purge_link(self, link_id: uuid.UUID) -> int:
        """Apaga os contatos dos visitantes deste link (conversas, mensagens, buscas e
        passagens em cascata) e marca o link como expurgado. Idempotente."""
        async with global_session(self.sessions) as session:
            link = await session.get(DemoLink, link_id)
            if link is None or link.purged_at is not None or link.tenant_id is None:
                return 0
            tenant_id = link.tenant_id
        async with tenant_session(self.sessions, tenant_id) as session:
            phones = list(
                await session.scalars(
                    select(DemoVisitor.phone_e164).where(DemoVisitor.link_id == link_id)
                )
            )
            ids = select(Contact.id).where(Contact.phone_e164.in_(phones))
            keys = await media_keys(session, Conversation.contact_id.in_(ids)) if phones else []
            deleted = await session.scalars(
                delete(Contact).where(Contact.phone_e164.in_(phones)).returning(Contact.id)
            )
            removed = len(deleted.all())
            await append_audit(
                session, tenant_id=tenant_id, event_type="test_drive_purged",
                payload={"link_id": str(link_id), "contacts": removed},
            )  # fmt: skip
            await session.execute(delete(DemoVisitor).where(DemoVisitor.link_id == link_id))
            await session.execute(
                update(DemoLink).where(DemoLink.id == link_id).values(purged_at=self.clock())
            )
        await delete_files(self.storage, tenant_id, keys)
        log.info("test_drive_expurgado", link_id=str(link_id), contatos=removed)
        return removed

    async def purge_finished(self) -> int:
        """Links vencidos ou revogados que ainda não foram expurgados (job do scheduler)."""
        now = self.clock()
        async with global_session(self.sessions) as session:
            due = list(
                await session.scalars(
                    select(DemoLink.id)
                    .where(
                        DemoLink.purged_at.is_(None),
                        (DemoLink.expires_at <= now) | DemoLink.revoked_at.is_not(None),
                    )
                    .limit(MAX_PURGE_PER_RUN)
                )
            )
        return sum([await self.purge_link(link_id) for link_id in due])
