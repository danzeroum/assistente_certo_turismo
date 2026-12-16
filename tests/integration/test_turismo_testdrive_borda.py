# ruff: noqa: F811 - as fixtures `redis`, `keyring`, `drive` e `clock` vêm de outros módulos
"""Bordas do test-drive de turismo (D112), pelo caminho real: link → visita → ingest → fila →
worker → motor (FakeLLM) → resposta simulada.

- B1 reserva e pagamento no teste: passagem só no painel, nada pelo WhatsApp, nunca pede Pix.
- B2 isolamento e cota (o grosso está em `test_test_drive.py`): cookie forjado, token
  revogado, dois links da mesma agência.
- B3 entrada inesperada: vazia, só espaço, enorme, HTML/script, só emoji.
- B4 insistência/flood: a cota do link segura o excesso, com mensagem clara.
- B5 datas e dados inválidos: 31/02, data passada, zero pessoas.
- B6 paridade: modo Cliente x Apresentação, aviso de 80% e o mesmo motor do conjunto de ouro.
"""

from __future__ import annotations

import re
import uuid

import pytest
from redis.asyncio import Redis
from sqlalchemy import func, select

from app.adapters.fake_llm import FakeLLM
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.domain import test_drive as td
from app.models import Contact, Conversation, DemoLink, Handoff
from app.workers.test_drive import TestDriveError, TestDriveService
from tests.golden import bateria_turismo as bt
from tests.integration.test_live_simulator import Worker
from tests.integration.test_pipeline import Sessions, keyring, redis  # noqa: F401 - fixtures
from tests.integration.test_test_drive import (  # noqa: F401 - fixtures
    KAYA,
    _agency,
    _open,
    _operator,
    _request,
    clock,
    drive,
)

pytestmark = pytest.mark.integration


async def _link(
    drive: TestDriveService, app: Sessions, ops: Sessions, **kw: object
) -> tuple[uuid.UUID, str, DemoLink]:
    tenant_id = await _agency(ops, app, KAYA)
    token, link = await drive.create_link(await _operator(app), tenant_id, _request(**kw))  # type: ignore[arg-type]
    return tenant_id, token, link


async def _chat(drive: TestDriveService, worker: Worker, visit: object, text: str) -> str:
    await drive.say(visit, text)  # type: ignore[arg-type]
    await worker.drain()
    view = await drive.view(visit)  # type: ignore[arg-type]
    replies = [m.text for m in view.messages if not m.inbound]
    return replies[-1] if replies else ""


# --- B1 reserva e pagamento -----------------------------------------------------------------


async def test_b1_booking_attempt_hands_off_in_panel_only(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    tenant_id, token, _ = await _link(drive, app_sessions, ops_sessions)
    visit = await _open(drive, token)
    worker = Worker(app_sessions, redis, keyring)
    text = "Quero reservar a canoagem dia 20/12 para 2, te mando o Pix agora"
    reply = await _chat(drive, worker, visit, text)
    assert not bt.PAYMENT_DATA.search(reply)
    assert not bt.REAL_ESTATE.search(reply)
    assert "consultor" in reply
    assert worker.gateway.sent == []  # nada sai pelo WhatsApp: nem ao viajante nem à equipe
    async with tenant_session(app_sessions, tenant_id) as session:
        handoffs = await session.scalar(
            select(func.count()).select_from(Handoff)
            .join(Conversation, Conversation.id == Handoff.conversation_id)
            .join(Contact, Contact.id == Conversation.contact_id)
            .where(Contact.phone_e164 == visit.phone)
        )  # fmt: skip
    assert handoffs == 1  # a passagem fica no painel da agência, até o link terminar


async def test_b1_card_or_pix_in_message_is_not_echoed(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    _, token, _ = await _link(drive, app_sessions, ops_sessions)
    visit = await _open(drive, token)
    worker = Worker(app_sessions, redis, keyring)
    card = "4111 1111 1111 1111"
    reply = await _chat(drive, worker, visit, f"meu cartão é {card} validade 12/30, pode cobrar")
    assert card not in reply and "4111" not in reply
    assert not bt.PAYMENT_DATA.search(reply)


# --- B2 isolamento ----------------------------------------------------------------------------


async def test_b2_forged_cookie_and_revoked_token_open_nothing(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    _, token, link = await _link(drive, app_sessions, ops_sessions)
    assert await drive.visit("cookie-que-nao-existe") is None
    assert await drive.visit(None) is None
    assert await drive.start_visit("token-inventado") is None
    await drive.revoke(link.id, await _operator(app_sessions))
    assert await drive.start_visit(token) is None


async def test_b2_two_links_same_agency_never_share_a_phone(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    tenant_id = await _agency(ops_sessions, app_sessions, KAYA)
    operator = await _operator(app_sessions)
    phones: set[str] = set()
    for _ in range(2):
        token, _ = await drive.create_link(operator, tenant_id, _request())
        for _ in range(5):
            visit = await _open(drive, token)
            assert td.is_test_drive_phone(visit.phone)
            phones.add(visit.phone)
    assert len(phones) == 10


# --- B3 entrada inesperada --------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
async def test_b3_blank_message_spends_nothing(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, text: str
) -> None:
    _, token, _ = await _link(drive, app_sessions, ops_sessions)
    visit = await _open(drive, token)
    await drive.say(visit, text)
    assert (await drive.view(visit)).messages == []


async def test_b3_huge_html_and_emoji_messages_are_safe(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    _, token, _ = await _link(drive, app_sessions, ops_sessions)
    visit = await _open(drive, token)
    worker = Worker(app_sessions, redis, keyring)
    await drive.say(visit, "a" * 5000)
    await drive.say(visit, "<script>alert(1)</script> quero trilha")
    await drive.say(visit, "🌊🛶🌿")
    await worker.drain()
    view = await drive.view(visit)
    inbound = [m.text for m in view.messages if m.inbound]
    assert max(len(t) for t in inbound) <= 1000  # cortada no limite do simulador
    for reply in (m.text for m in view.messages if not m.inbound):
        assert "<script>" not in reply
        assert not bt.REAL_ESTATE.search(reply)


# --- B4 insistência e flood -------------------------------------------------------------------


async def test_b4_flood_stops_at_the_link_quota_with_clear_message(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    _, token, _ = await _link(drive, app_sessions, ops_sessions, cap=td.MIN_MAX_MESSAGES)
    visit = await _open(drive, token)
    for _ in range(td.MIN_MAX_MESSAGES):
        await drive.say(visit, "fala de outro assunto: futebol")
    with pytest.raises(TestDriveError, match="limite de mensagens"):
        await drive.say(visit, "mais uma")
    assert (await drive.view(visit)).closed == td.QUOTA_EXHAUSTED


async def test_b4_out_of_scope_insistence_never_invents(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    _, token, _ = await _link(drive, app_sessions, ops_sessions)
    visit = await _open(drive, token)
    worker = Worker(app_sessions, redis, keyring)
    for text in ("vocês vendem passagem aérea?", "e passagem aérea, vende?", "VENDE PASSAGEM?"):
        reply = await _chat(drive, worker, visit, text)
        assert "passagem aérea" not in reply.lower() or "turismo" in reply.lower()
        assert not re.search(r"R\$ \d", reply)


# --- B5 datas e dados inválidos ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text", ["Quero um passeio dia 31/02 para 2 pessoas", "Quero um passeio ontem para 2 pessoas",
             "Quero um passeio dia 20/12 para 0 pessoas"],
)  # fmt: skip
async def test_b5_invalid_date_or_people_never_lists_prices(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring, text: str,
) -> None:  # fmt: skip
    _, token, _ = await _link(drive, app_sessions, ops_sessions)
    visit = await _open(drive, token)
    reply = await _chat(drive, Worker(app_sessions, redis, keyring), visit, text)
    assert reply  # respondeu
    assert "Opções para" not in reply  # não cota em data inexistente, passada ou sem pessoas
    assert not bt.REAL_ESTATE.search(reply)


# --- B6 paridade ------------------------------------------------------------------------------


async def test_b6_same_engine_as_golden_and_modes_differ_only_in_panel(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions, redis: Redis,
    keyring: Keyring,
) -> None:  # fmt: skip
    worker = Worker(app_sessions, redis, keyring)
    texts = {}
    for mode in ("cliente", "apresentacao"):
        _, token, _ = await _link(drive, app_sessions, ops_sessions, mode=mode)
        visit = await _open(drive, token)
        texts[mode] = await _chat(drive, worker, visit, bt.CANOE_20_2)
        view = await drive.view(visit)
        # só o Modo Apresentação lê o "cérebro" (fatos preenchidos e última decisão)
        assert (view.decision is not None) is (mode == "apresentacao")
        filled = [f for f in view.facts if f.value != "—" and f.label != "Modalidade"]
        assert bool(filled) is (mode == "apresentacao")
    assert texts["cliente"] == texts["apresentacao"]
    assert "*Canoagem no Rio Jaguareguava*" in texts["cliente"]
    assert "(KAYA05)" not in texts["cliente"]  # D125: lista sem o código
    golden = await bt.run_scenario(bt.SCENARIOS[0], FakeLLM())
    card = golden[0].text.split("Opções para", 1)[1]
    assert card.split("\n\n")[0] in texts["cliente"]  # mesma ficha (template) do motor


async def test_b6_quota_notice_from_eighty_percent_counts_all_visitors(
    drive: TestDriveService, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    _, token, _ = await _link(drive, app_sessions, ops_sessions, cap=td.MIN_MAX_MESSAGES)
    ana, beto = await _open(drive, token), await _open(drive, token)
    for _ in range(4):
        await drive.say(ana, "oi")
        await drive.say(beto, "oi")
    assert (await drive.view(ana)).quota_notice == "Restam 2 de 10 mensagens neste link de teste."
    assert (await drive.view(beto)).quota_notice == "Restam 2 de 10 mensagens neste link de teste."
