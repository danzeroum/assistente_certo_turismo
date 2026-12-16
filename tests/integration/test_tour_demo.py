# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Demonstração de turismo (D106/D107) ponta a ponta: seed das agências, página
`/experimente/<chave>`, chat do site de verdade (API, fila, motor) com a ficha de passeio
montada por template e o pedido de reserva virando Passagem para Consultor."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from html import unescape
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select, update

from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.demo import TOUR_DEMOS, seed_tour_demo
from app.domain import render
from app.models import AppUser, Handoff, Property, Tenant, TenantChannel
from app.workers import tenant_admin
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_live_simulator import Worker
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    NOW,
    Sessions,
    keyring,
    redis,
)
from tests.integration.test_webchat_channel import _api, _session

pytestmark = pytest.mark.integration
SITE = "https://demo.agencia.test"
LITORAL, KAYA = TOUR_DEMOS


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def _tours(app: Sessions, tenant_id: uuid.UUID) -> tuple[Tenant, int]:
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        count = await session.scalar(
            select(func.count())
            .select_from(Property)
            .where(Property.snapshot_id == tenant.active_snapshot_id)
        )
    return tenant, int(count or 0)


async def test_seed_tour_demos_are_idempotent(
    app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    first = await seed_tour_demo(ops_sessions, app_sessions, LITORAL, now=NOW, public_base_url=SITE)
    again = await seed_tour_demo(ops_sessions, app_sessions, LITORAL, now=NOW, public_base_url=SITE)
    assert again.demo.tenant_id == first.demo.tenant_id and not again.demo.created
    assert again.demo.snapshot_version == first.demo.snapshot_version + 1
    assert first.web_key and again.web_key == first.web_key
    tenant, count = await _tours(app_sessions, first.demo.tenant_id)
    assert (tenant.name, tenant.is_demo, tenant.status) == (LITORAL.name, True, "active")
    assert list(tenant.modalities) == ["passeio"] and count == 8

    kaya = await seed_tour_demo(ops_sessions, app_sessions, KAYA, now=NOW, public_base_url=SITE)
    tenant, count = await _tours(app_sessions, kaya.demo.tenant_id)
    assert tenant.name == "Kaya Ecoturismo (piloto)" and count == 7
    assert kaya.demo.tenant_id != first.demo.tenant_id and kaya.web_key != first.web_key


async def test_try_page_chat_card_and_consultant_handoff(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions,
    redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    demo = await seed_tour_demo(ops_sessions, app_sessions, LITORAL, now=NOW, public_base_url=SITE)
    key = demo.web_key
    assert key
    page = panel.http.get(f"/experimente/{key}")
    assert page.status_code == 200 and LITORAL.name in unescape(page.text)
    assert f'data-canal="{key}"' in page.text and "/static/webchat.js" in page.text
    assert panel.http.get("/experimente/wc_naoexiste").status_code == 404

    token = _session(panel, key, origin=SITE)
    worker = Worker(app_sessions, redis, keyring)
    _send_site(panel, key, token, "Oi, quero um passeio em Paraty dia 20/12 para 2 pessoas")
    await worker.drain()
    got = _poll_site(panel, key, token)
    answer = got["mensagens"][-1]["texto"]
    assert "Opções para 20/12/2026:" in answer and "(PTY0" not in answer  # D125: sem código
    assert render.TOUR_LEGAL_NOTICE in answer and "por pessoa" in answer
    assert "corretor" not in answer.lower() and "imóvel" not in answer.lower()
    # PR 4: a lista da busca vira botões (o texto numerado continua na mensagem).
    assert got["opcoes"] and got["opcoes"][0]["enviar"] == "1"
    assert got["opcoes"][0]["rotulo"].startswith("1. ")

    _send_site(panel, key, token, "Quero reservar o primeiro")
    await worker.drain()
    after = _poll_site(panel, key, token, got["cursor"])
    booked = after["mensagens"][-1]["texto"]
    assert "consultor" in booked and "corretor" not in booked
    assert after["opcoes"] == [{"rotulo": "Menu", "enviar": "menu"}]  # a passagem apaga as opções
    _send_site(panel, key, token, "menu")  # o mesmo que tocar no botão "Menu"
    await worker.drain()
    menu = _poll_site(panel, key, token, after["cursor"])
    assert [o["enviar"] for o in menu["opcoes"]] == ["1", "2", "3", "4"]
    async with tenant_session(app_sessions, demo.demo.tenant_id) as session:
        handoff = await session.scalar(select(Handoff).order_by(Handoff.created_at.desc()))
    assert handoff is not None and handoff.summary["casa_escolhida"].startswith("PTY")
    assert worker.gateway.sent == []  # nada saiu pelo WhatsApp


async def test_try_page_only_for_active_demo_with_channel_on(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    demo = await seed_tour_demo(ops_sessions, app_sessions, KAYA, now=NOW, public_base_url=SITE)
    key, tenant_id = demo.web_key, demo.demo.tenant_id
    assert key and panel.http.get(f"/experimente/{key}").status_code == 200

    operator = uuid.uuid4()
    async with global_session(app_sessions) as session:
        session.add(AppUser(id=operator, email=f"op-{operator.hex[:8]}@exemplo.com",
                            display_name="Op", is_operator=True))  # fmt: skip
    await tenant_admin.suspend(app_sessions, operator, tenant_id, reason="teste", now=NOW)
    try:
        assert panel.http.get(f"/experimente/{key}").status_code == 404
    finally:
        await tenant_admin.reactivate(app_sessions, operator, tenant_id, reason="fim do teste")

    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(
            update(TenantChannel).where(TenantChannel.channel == "web").values(enabled=False)
        )
    assert panel.http.get(f"/experimente/{key}").status_code == 404
    async with tenant_session(app_sessions, tenant_id) as session:
        await session.execute(
            update(TenantChannel).where(TenantChannel.channel == "web").values(enabled=True)
        )
    assert panel.http.get(f"/experimente/{key}").status_code == 200

    # Agência de verdade (não demonstração), mesmo com o chat ligado: a página não existe.
    await _set_demo(ops_sessions, tenant_id, demo=False)
    try:
        assert panel.http.get(f"/experimente/{key}").status_code == 404
    finally:
        await _set_demo(ops_sessions, tenant_id, demo=True)


async def _set_demo(ops: Sessions, tenant_id: uuid.UUID, *, demo: bool) -> None:
    """Pelo papel de operações (o da aplicação não altera `is_demo`)."""
    async with ops() as session, session.begin():
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_demo=demo))


def _send_site(panel: PanelClient, key: str, token: str, text: str) -> None:
    sent = _api(
        panel, "POST", f"{key}/mensagens", origin=SITE, headers={"X-Webchat-Sessao": token},
        json={"texto": text, "id": str(uuid.uuid4())},
    )  # fmt: skip
    assert sent.status_code == 202, sent.text


def _poll_site(
    panel: PanelClient, key: str, token: str, after: str | None = None
) -> dict[str, Any]:
    query = {"depois": after} if after else None
    got = _api(panel, "GET", f"{key}/mensagens", origin=SITE,
               headers={"X-Webchat-Sessao": token}, params=query)  # fmt: skip
    assert got.status_code == 200, got.text
    return dict(got.json())


async def test_try_page_polls_without_origin_header(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions, settings: Settings
) -> None:
    """D111: o navegador não manda `Origin` no GET da mesma origem (`/experimente` buscando
    `/mensagens`). Vale o `Referer` da própria página, conferido contra a lista do canal mais a
    origem do app (só na agência de demonstração); site de fora segue barrado."""
    demo = await seed_tour_demo(ops_sessions, app_sessions, LITORAL, now=NOW, public_base_url=SITE)
    key = demo.web_key
    assert key
    app_origin = settings.public_base_url.rstrip("/")
    token = _session(panel, key, origin=app_origin)  # POST: o navegador manda Origin
    path = f"/api/webchat/{key}/mensagens"

    def poll(**headers: str) -> int:
        sent = {"X-Webchat-Sessao": token, **headers}
        return int(panel.http.get(path, headers=sent).status_code)

    page = f"{app_origin}/experimente/{key}"
    assert poll(Referer=page, **{"Sec-Fetch-Site": "same-origin"}) == 200
    assert poll(Referer=page) == 200  # navegador sem Sec-Fetch-*
    assert poll(Referer=page, **{"Sec-Fetch-Site": "cross-site"}) == 403
    assert poll() == 403  # sem Origin nem Referer
    forged = {"Sec-Fetch-Site": "same-origin"}
    assert poll(Referer="https://golpe.exemplo.net/x", **forged) == 403
    assert poll(Referer="javascript:alert(1)", **forged) == 403

    tenant_id = demo.demo.tenant_id
    async with ops_sessions.begin() as session:  # o papel do app não muda `is_demo`
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_demo=False))
    try:
        assert poll(Referer=page, **forged) == 403  # fora da demonstração: só a lista do painel
        assert poll(Origin=SITE) == 200
    finally:
        async with ops_sessions.begin() as session:
            await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_demo=True))
