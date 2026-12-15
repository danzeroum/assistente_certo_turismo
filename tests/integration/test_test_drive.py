# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Test-drive pelo link do operador (D112): agência de turismo real ou fictícia, um telefone
fictício por visitante, cota atômica do link, modos Cliente e Apresentação, e expurgo só das
conversas do link que venceu ou foi revogado."""

from __future__ import annotations

import argparse
import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import partial

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from app.cli import CliError, create_demo_link
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.demo import TOUR_DEMOS, seed_tour_demo
from app.domain import test_drive as td
from app.models import AppUser, AuditLog, Contact, DemoLink, DemoVisitor, Handoff, Tenant
from app.onboarding import slugify
from app.sales_demo import purge_contacts
from app.workers.queue import WorkQueue
from app.workers.test_drive import TestDriveError, TestDriveService, Visit
from tests.integration.panel_client import PanelClient, panel_client, user_with_password
from tests.integration.test_live_simulator import Worker
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    NOW,
    Sessions,
    keyring,
    redis,
)

pytestmark = pytest.mark.integration
SITE = "https://demo.agencia.test"
LITORAL, KAYA = TOUR_DEMOS


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _request(
    cap: int = td.DEFAULT_MAX_MESSAGES, validity: str = "3d", mode: str = "cliente"
) -> td.LinkRequest:
    return td.parse_link_form(f"teste {uuid.uuid4().hex[:6]}", validity, str(cap), mode)


async def _agency(ops: Sessions, app: Sessions, demo: object = LITORAL) -> uuid.UUID:
    seeded = await seed_tour_demo(ops, app, demo, now=NOW, public_base_url=SITE)  # type: ignore[arg-type]
    return seeded.demo.tenant_id


async def _operator(app: Sessions) -> uuid.UUID:
    operator = uuid.uuid4()
    async with global_session(app) as session:
        session.add(AppUser(id=operator, email=f"op-{operator.hex[:8]}@exemplo.com",
                            display_name="Op", is_operator=True))  # fmt: skip
    return operator


@pytest.fixture
def clock() -> Clock:
    return Clock(NOW)


@pytest.fixture
def drive(app_sessions: Sessions, redis: Redis, clock: Clock) -> TestDriveService:
    return TestDriveService(sessions=app_sessions, redis=redis, queue=WorkQueue(redis), clock=clock)


async def _open(drive: TestDriveService, token: str) -> Visit:
    cookie = await drive.start_visit(token)
    assert cookie
    visit = await drive.visit(cookie)
    assert visit is not None
    return visit


async def _contacts(app: Sessions, tenant_id: uuid.UUID, phones: list[str]) -> int:
    async with tenant_session(app, tenant_id) as session:
        found = await session.scalar(
            select(func.count()).select_from(Contact).where(Contact.phone_e164.in_(phones))
        )
    return int(found or 0)


async def test_agencies_are_tour_only_active_with_approved_catalog(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    litoral = await _agency(ops_sessions, app_sessions)
    kaya = await _agency(ops_sessions, app_sessions, KAYA)
    operator = await _operator(app_sessions)
    agencies = await drive.agencies(operator)
    ids = [a.id for a in agencies]
    assert litoral in ids and kaya in ids
    assert all(a.is_demo for a in agencies[:2])  # demonstração primeiro
    with pytest.raises(TestDriveError, match="agência de passeios"):
        await drive.create_link(operator, uuid.uuid4(), _request())


async def test_each_visitor_has_own_phone_and_conversation(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    """Dois visitantes no mesmo link: telefones distintos, conversas que não se misturam;
    só a cota é somada."""
    tenant_id = await _agency(ops_sessions, app_sessions)
    token, link = await drive.create_link(await _operator(app_sessions), tenant_id, _request())
    ana, beto = await _open(drive, token), await _open(drive, token)
    assert ana.phone != beto.phone and td.is_test_drive_phone(ana.phone)
    worker = Worker(app_sessions, redis, keyring)
    await drive.say(ana, "Oi, quero um passeio em Paraty dia 20/12 para 2 pessoas")
    await drive.say(beto, "Quais passeios vocês têm?")
    await worker.drain()
    seen_ana, seen_beto = await drive.view(ana), await drive.view(beto)
    ana_texts = [m.text for m in seen_ana.messages]
    beto_texts = [m.text for m in seen_beto.messages]
    assert "Paraty dia 20/12" in ana_texts[0] and len(ana_texts) == 2
    assert beto_texts[0] == "Quais passeios vocês têm?"
    assert not any("Paraty dia 20/12" in t for t in beto_texts)
    assert "Opções para 20/12/2026" in ana_texts[1]
    assert worker.gateway.sent == []  # nada saiu pelo WhatsApp
    async with tenant_session(app_sessions, tenant_id) as session:
        used = await session.scalar(select(DemoLink.messages_used).where(DemoLink.id == link.id))
        visitors = await session.scalar(
            select(func.count()).select_from(DemoVisitor).where(DemoVisitor.link_id == link.id)
        )
    assert used == 2 and visitors == 2
    restarted = await drive.restart(ana)
    assert restarted.phone not in {ana.phone, beto.phone}
    assert (await drive.view(restarted)).messages == []


async def test_quota_is_atomic_under_concurrency(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await _agency(ops_sessions, app_sessions)
    token, link = await drive.create_link(
        await _operator(app_sessions), tenant_id, _request(cap=td.MIN_MAX_MESSAGES)
    )
    visits = [await _open(drive, token) for _ in range(3)]

    async def spend(visit: Visit) -> bool:
        try:
            await drive._spend(visit)
        except TestDriveError as exc:
            assert str(exc) == td.QUOTA_EXHAUSTED
            return False
        return True

    results = await asyncio.gather(*(spend(visits[i % 3]) for i in range(25)))
    assert sum(results) == td.MIN_MAX_MESSAGES
    async with global_session(app_sessions) as session:
        used = await session.scalar(select(DemoLink.messages_used).where(DemoLink.id == link.id))
    assert used == td.MIN_MAX_MESSAGES
    view = await drive.view(visits[0])
    assert view.closed == td.QUOTA_EXHAUSTED
    with pytest.raises(TestDriveError, match="limite de mensagens"):
        await drive.say(visits[1], "mais uma")


async def test_quota_warning_from_eighty_percent(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await _agency(ops_sessions, app_sessions)
    token, link = await drive.create_link(
        await _operator(app_sessions), tenant_id, _request(cap=td.MIN_MAX_MESSAGES)
    )
    visit = await _open(drive, token)
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(
            update(DemoLink).where(DemoLink.id == link.id).values(messages_used=7)
        )
    assert (await drive.view(visit)).quota_notice is None
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(
            update(DemoLink).where(DemoLink.id == link.id).values(messages_used=8)
        )
    assert (await drive.view(visit)).quota_notice == "Restam 2 de 10 mensagens neste link de teste."


async def test_revoke_purges_only_that_link(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    """Revogar o link A apaga contatos, conversas e passagens só do A; o link B da mesma
    agência e a trilha seguem intactos."""
    tenant_id = await _agency(ops_sessions, app_sessions)
    operator = await _operator(app_sessions)
    token_a, link_a = await drive.create_link(operator, tenant_id, _request())
    token_b, _ = await drive.create_link(operator, tenant_id, _request())
    a, b = await _open(drive, token_a), await _open(drive, token_b)
    worker = Worker(app_sessions, redis, keyring)
    async with tenant_session(app_sessions, tenant_id) as session:
        handoffs_start = await session.scalar(select(func.count()).select_from(Handoff)) or 0
        purged_start = await session.scalar(
            select(func.count()).select_from(AuditLog)
            .where(AuditLog.event_type == "test_drive_purged")
        ) or 0  # fmt: skip
    for visit in (a, b):
        await drive.say(visit, "Oi, quero um passeio em Paraty dia 20/12 para 2 pessoas")
        await worker.drain()
        await drive.say(visit, "Quero reservar o primeiro")
        await worker.drain()
    async with tenant_session(app_sessions, tenant_id) as session:
        handoffs_before = await session.scalar(select(func.count()).select_from(Handoff))
        audit_before = await session.scalar(select(func.count()).select_from(AuditLog))
    assert handoffs_before == handoffs_start + 2
    assert worker.gateway.sent == []  # passagem de teste não avisa ninguém pelo WhatsApp

    removed = await drive.revoke(link_a.id, operator)
    assert removed == 1
    assert await _contacts(app_sessions, tenant_id, [a.phone]) == 0
    assert await _contacts(app_sessions, tenant_id, [b.phone]) == 1
    async with tenant_session(app_sessions, tenant_id) as session:
        handoffs_after = await session.scalar(select(func.count()).select_from(Handoff))
        assert handoffs_after == handoffs_start + 1
        audit_after = await session.scalar(select(func.count()).select_from(AuditLog))
        purged = await session.scalar(
            select(func.count()).select_from(AuditLog)
            .where(AuditLog.event_type == "test_drive_purged")
        )  # fmt: skip
    assert audit_after == (audit_before or 0) + 1  # trilha só cresce
    assert purged == purged_start + 1
    async with global_session(app_sessions) as session:
        link = await session.get(DemoLink, link_a.id)
        assert link is not None and link.purged_at is not None
    closed = await drive.view(a)
    assert closed.closed == td.LINK_CLOSED and closed.messages == []
    with pytest.raises(TestDriveError, match="venceu ou foi encerrado"):
        await drive.say(a, "ainda está aí?")
    with pytest.raises(TestDriveError, match="venceu ou foi encerrado"):
        await drive.restart(a)
    assert await drive.start_visit(token_a) is None
    assert (await drive.view(b)).closed is None  # o link B segue aberto
    assert await drive.revoke(link_a.id, operator) == 0  # idempotente


async def test_expired_link_is_purged_by_the_job(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, clock: Clock
) -> None:
    tenant_id = await _agency(ops_sessions, app_sessions, KAYA)
    token, link = await drive.create_link(
        await _operator(app_sessions), tenant_id, _request(validity="4h")
    )
    visit = await _open(drive, token)
    await drive.say(visit, "Quais passeios vocês têm?")
    assert await _contacts(app_sessions, tenant_id, [visit.phone]) == 1
    assert await drive.purge_finished() == 0  # ainda no prazo
    clock.now = NOW + timedelta(hours=4, minutes=1)
    assert (await drive.view(visit)).closed == td.LINK_CLOSED
    assert await drive.purge_finished() == 1
    assert await _contacts(app_sessions, tenant_id, [visit.phone]) == 0
    assert await drive.purge_finished() == 0
    async with tenant_session(app_sessions, tenant_id) as session:
        left = await session.scalar(
            select(func.count()).select_from(DemoVisitor).where(DemoVisitor.link_id == link.id)
        )
    assert left == 0  # telefones fictícios liberados para outros links


async def test_presentation_mode_shows_tour_notes_and_handoff(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id = await _agency(ops_sessions, app_sessions)
    operator = await _operator(app_sessions)
    token, _ = await drive.create_link(operator, tenant_id, _request(mode="apresentacao"))
    visit = await _open(drive, token)
    worker = Worker(app_sessions, redis, keyring)
    await drive.say(visit, "Oi, quero um passeio em Paraty dia 20/12 para 2 pessoas")
    await worker.drain()
    listed = await drive.view(visit)
    assert listed.options and listed.options[0].send == "1"  # PR 4: a lista vira botões
    await drive.say(visit, "Quero reservar o primeiro")
    await worker.drain()
    view = await drive.view(visit)
    assert [c.send for c in view.options] == ["menu"]  # passagem simulada: só o chip do menu
    facts = {f.label: f.value for f in view.facts}
    assert view.mode is td.Mode.APRESENTACAO
    assert facts["Data"] == "20/12/2026" and facts["Pessoas"] == "2"
    assert "Bairro" not in facts and "Quartos (mín.)" not in facts
    assert view.decision is not None and view.handoffs
    token_c, _ = await drive.create_link(operator, tenant_id, _request(mode="cliente"))
    client = await _open(drive, token_c)
    plain = await drive.view(client)
    assert plain.mode is td.Mode.CLIENTE and plain.decision is None and not plain.handoffs
    assert plain.suggestions and all("hóspede" not in s for s in plain.suggestions)


async def test_daily_demo_purge_keeps_test_drive_visitors(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """A limpeza diária das agências `is_demo` não apaga o test-drive de 3 a 4 dias."""
    tenant_id = await _agency(ops_sessions, app_sessions, KAYA)
    token, _ = await drive.create_link(await _operator(app_sessions), tenant_id, _request())
    visit = await _open(drive, token)
    await drive.say(visit, "Quais passeios vocês têm?")
    async with tenant_session(app_sessions, tenant_id) as session:
        session.add(Contact(tenant_id=tenant_id, phone_e164="+5511900001111"))
    await purge_contacts(app_sessions, tenant_id, NOW)
    assert await _contacts(app_sessions, tenant_id, [visit.phone]) == 1
    assert await _contacts(app_sessions, tenant_id, ["+5511900001111"]) == 0


async def test_link_of_suspended_agency_closes(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await _agency(ops_sessions, app_sessions, KAYA)
    token, _ = await drive.create_link(await _operator(app_sessions), tenant_id, _request())
    visit = await _open(drive, token)
    async with ops_sessions.begin() as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(status="suspended")
        )
    try:
        with pytest.raises(TestDriveError, match="venceu ou foi encerrado"):
            await drive.say(visit, "oi")
    finally:
        async with ops_sessions.begin() as session:
            await session.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(status="active")
            )


# --- Telas -------------------------------------------------------------------------------


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _login_operator(panel: PanelClient, app: Sessions) -> None:
    user_id, email, password_hash = user_with_password("op")
    async with global_session(app) as session:
        session.add(AppUser(id=user_id, email=email, display_name="Op", is_operator=True,
                            password_hash=password_hash))  # fmt: skip
    panel.login(email)


async def test_operator_creates_link_and_visitor_chats(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await _agency(ops_sessions, app_sessions, KAYA)
    await _login_operator(panel, app_sessions)
    page = panel.get("/operador/demo").text
    picker = page.split('name="tenant_id"', 1)[1].split("</select>", 1)[0]
    assert "Kaya Ecoturismo (piloto)" in picker and "Imobiliária" not in picker  # só turismo
    bad = panel.post("/operador/demo", {"label": "x", "tenant_id": str(tenant_id),
                                        "validity": "9d", "max_messages": "200",
                                        "mode": "cliente"})  # fmt: skip
    assert bad.status_code == 400 and "Escolha a validade" in bad.text
    created = panel.post("/operador/demo", {"label": "test-drive Kaya", "tenant_id": str(tenant_id),
                                            "validity": "3d", "max_messages": "50",
                                            "mode": "apresentacao"})  # fmt: skip
    assert created.status_code == 200
    link = created.text.split('id="link-novo">')[1].split("<")[0]
    path = link.split("://", 1)[1].split("/", 1)[1]

    visitor = panel.http
    visitor.cookies.clear()
    entered = visitor.get(f"/{path}", follow_redirects=False)
    assert entered.status_code == 303 and entered.headers["location"] == "/demo"
    chat = visitor.get("/demo")
    assert chat.status_code == 200 and "Kaya Ecoturismo (piloto)" in chat.text
    assert "O que o assistente anotou" in chat.text and "Ambiente de teste" in chat.text
    for word in ("hóspede", "corretor", "imóvel", "Imobiliária"):
        assert word not in chat.text
    assert visitor.get("/demo/entrar/token-que-nao-existe").status_code == 403


async def test_revoke_demo_link_asks_naming_the_link(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await _agency(ops_sessions, app_sessions)
    await _login_operator(panel, app_sessions)
    label = f"visita {uuid.uuid4().hex[:6]}"
    panel.post("/operador/demo", {"label": label, "tenant_id": str(tenant_id), "validity": "4h",
                                  "max_messages": "200", "mode": "cliente"})  # fmt: skip
    page = panel.get("/operador/demo").text
    assert f"Revogar o link “{label}”?" in page.replace("&#34;", '"')
    assert "as conversas de teste dele são apagadas" in page


def _link_args(label: str = "teste local", slug: str = slugify(LITORAL.name)) -> argparse.Namespace:
    return argparse.Namespace(label=label, slug=slug, validade="3d", limite=200, modo="cliente")


def test_create_demo_link_opens_the_demo(
    panel: PanelClient, settings: Settings, ops_sessions: Sessions, app_sessions: Sessions
) -> None:
    """`make demo-link` (sem operador logado): link de test-drive da agência de demonstração.
    Fica aqui, depois de `test_migrations` na ordem da suíte: semear agência de passeio antes
    das descidas abaixo da 0026 quebra a escada de migrações (ver o diagnóstico de turismo)."""
    seed = partial(seed_tour_demo, ops_sessions, app_sessions, LITORAL, now=datetime.now(UTC),
                   public_base_url="https://localhost")  # fmt: skip
    panel.run(seed)
    output = panel.run(create_demo_link, panel.app.state.auth, _link_args(), settings)
    url = output.splitlines()[-1]
    assert url.startswith("https://localhost/demo/entrar/")
    assert panel.get(url.removeprefix("https://localhost")).headers["location"] == "/demo"
    with pytest.raises(CliError):
        panel.run(create_demo_link, panel.app.state.auth, _link_args(label="   "), settings)
    with pytest.raises(CliError, match="não encontrada"):
        panel.run(create_demo_link, panel.app.state.auth, _link_args(slug="nao-existe"), settings)
