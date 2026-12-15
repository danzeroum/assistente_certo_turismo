# ruff: noqa: F811 - as fixtures `redis` e `keyring` vêm de test_pipeline
"""Turismo pelo Telegram, ponta a ponta (D109): agência só de passeios (piloto Kaya) com bot
conectado pelo painel → webhook com segredo → worker real → respostas pela Bot API.

O viajante pergunta sobre os passeios, diz o perfil ("mais tranquilo"), informa data e pessoas,
reserva pelo nome e deixa um telefone para o retorno (o Telegram não devolve a conversa ao
consultor, D083). A passagem é criada com o passeio, o grupo, a data e o telefone; o número não
passa pela IA. Uma agência parceira pede um grupo fechado e cai direto no consultor.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from redis.asyncio import Redis
from sqlalchemy import select

from app.adapters.fake_llm import FakeLLM
from app.adapters.telegram import BotInfo, FakeTelegramGateway
from app.core.config import Settings
from app.core.crypto import Keyring
from app.core.rls import tenant_session
from app.demo import TOUR_DEMOS, seed_tour_demo
from app.domain import render
from app.domain.catalog import TourPace
from app.models import AuditLog, Conversation, Handoff, Message
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_live_simulator import Worker
from tests.integration.test_pipeline import (  # noqa: F401 - fixtures
    Sessions,
    keyring,
    redis,
)
from tests.integration.test_telegram_channel import (
    NOW,
    TOKEN_A,
    _connect,
    _handoffs,
    _messages,
    new_chat,
    post,
    update,
)

pytestmark = pytest.mark.integration
SITE = "https://demo.agencia.test"
_, KAYA = TOUR_DEMOS
PHONE = "(11) 98888-7777"


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


@pytest.fixture
def bots(panel: PanelClient) -> FakeTelegramGateway:
    fake = FakeTelegramGateway(bots={TOKEN_A: BotInfo(7101, "kaya_teste_bot")})
    panel.app.state.telegram = fake
    return fake


class Chat:
    """Um viajante no Telegram: cada fala entra pelo webhook e o worker responde."""

    def __init__(
        self, panel: PanelClient, bots: FakeTelegramGateway, worker: Worker,
        channel: uuid.UUID, secret: str,
    ) -> None:  # fmt: skip
        self.panel, self.bots, self.worker = panel, bots, worker
        self.channel, self.secret = channel, secret
        self.chat, self.sent = new_chat(), 0

    async def say(self, text: str) -> str:
        self.sent += 1
        body = update(self.chat, self.sent, text)
        assert post(self.panel, self.channel, self.secret, body).json() == {"status": "ok"}
        await self.worker.drain()
        return self.bots.texts_to(self.chat)[-1]


async def _kaya_on_telegram(
    panel: PanelClient, bots: FakeTelegramGateway, app: Sessions, ops: Sessions, redis: Redis,
    keyring: Keyring, llm: FakeLLM,
) -> tuple[uuid.UUID, Chat]:  # fmt: skip
    seeded = await seed_tour_demo(ops, app, KAYA, now=NOW, public_base_url=SITE)
    tenant_id = seeded.demo.tenant_id
    channel, secret = await _connect(panel, app, tenant_id, TOKEN_A)
    worker = Worker(app, redis, keyring, llm=llm, telegram=bots)
    return tenant_id, Chat(panel, bots, worker, channel, secret)


async def test_tour_journey_with_callback_phone_and_handoff(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    llm = FakeLLM()
    tenant_id, chat = await _kaya_on_telegram(
        panel, bots, app_sessions, ops_sessions, redis, keyring, llm
    )
    hello = await chat.say("/start")
    assert "Kaya Ecoturismo" in hello and "/privacidade/" in hello  # aviso LGPD no 1º contato

    kinds = await chat.say("Que tipo de passeio vocês fazem?")
    # D118: listas mostram o valor por pessoa; o total do grupo, só com data e pessoas.
    assert "Estes são os passeios que temos hoje:" in kinds and "por pessoa" in kinds
    assert "pessoas: R$" not in kinds
    calm = await chat.say("Qual é o mais tranquilo?")
    assert "os mais leves são" in calm and "Torre 47" not in calm
    children = await chat.say("Dá pra levar criança?")
    assert "ainda não informou a orientação para crianças" in children  # Kaya não informou

    found = await chat.say("Somos 4 pessoas, dia 20/12")
    assert render.TOUR_PACE_NOTE[TourPace.LEVE] in found
    assert "Opções para 20/12/2026:" in found and "4 pessoas: R$" in found
    assert render.TOUR_CONDITIONS in found and render.TOUR_LEGAL_NOTICE in found
    assert found.index("(KAYA01)") < found.index("Valores por pessoa")
    assert "(KAYA07)" not in found  # a trilha difícil mais barata não abre a lista

    booked = await chat.say("Quero reservar a canoagem")
    # D083: no Telegram o consultor não continua "por aqui": pede um contato de retorno.
    assert booked.endswith(render.CALLBACK_REQUEST) and "por aqui" not in booked
    calls_before_phone = len(llm.calls)
    thanks = await chat.say(f"meu whats é {PHONE}")
    assert thanks == render.CALLBACK_THANKS
    assert len(llm.calls) == calls_before_phone  # o telefone não vai à IA

    (handoff,) = await _handoffs(app_sessions, tenant_id, chat.chat)
    assert handoff.reason == "choose" and handoff.summary["casa_escolhida"] == "KAYA05"
    assert handoff.summary["pedido"]["guests"] == 4
    assert handoff.summary["pedido"]["check_in"] == "2026-12-20"
    assert handoff.summary["pedido"]["tour_pace"] == "leve"
    assert handoff.callback_phone == "+5511988887777" and handoff.callback_phone_at
    await _check_trail(app_sessions, tenant_id, chat.chat)
    page = panel.get("/painel/passagens").text
    assert f"Telegram {chat.chat}" in page and "KAYA05" in page


async def _check_trail(app: Sessions, tenant_id: uuid.UUID, chat: int) -> None:
    """Toda resposta gravou auditoria; o telefone ficou na passagem, não no texto auditado."""
    outbound = await _messages(app, tenant_id, chat, Message.direction == "out")
    assert outbound and {m.delivery_status for m in outbound} == {"sent"}
    async with tenant_session(app, tenant_id) as session:
        conversation_id = outbound[0].conversation_id
        events = list(await session.scalars(
            select(AuditLog.event_type).where(AuditLog.conversation_id == conversation_id)
        ))  # fmt: skip
        payloads = list(await session.scalars(
            select(AuditLog.payload).where(AuditLog.conversation_id == conversation_id)
        ))  # fmt: skip
        conversation = await session.get(Conversation, conversation_id)
    assert events.count("response_sent") == len(outbound)
    assert "handoff_callback_contact" in events
    assert all("98888" not in str(p) for p in payloads)
    assert conversation is not None


async def test_closed_group_from_a_partner_agency_goes_straight_to_the_consultant(
    panel: PanelClient, bots: FakeTelegramGateway, app_sessions: Sessions,
    ops_sessions: Sessions, redis: Redis, keyring: Keyring,
) -> None:  # fmt: skip
    llm = FakeLLM()
    tenant_id, chat = await _kaya_on_telegram(
        panel, bots, app_sessions, ops_sessions, redis, keyring, llm
    )
    first = await chat.say("Oi, sou de uma agência e quero levar um grupo para a Trilha d'Água")
    assert "nome da agência ou do grupo" in first and "R$" not in first
    calls_before_name = len(llm.calls)
    assert "Para qual data?" in await chat.say("Agência Mar Azul Viagens")
    assert len(llm.calls) == calls_before_name  # o nome do grupo não vai à IA
    assert "Quantas pessoas" in await chat.say("dia 10/01")
    done = await chat.say("somos 25 pessoas")
    assert "Anotei o pedido do grupo:" in done and "• Pessoas: 25" in done
    assert done.endswith(render.CALLBACK_REQUEST)
    assert await chat.say(PHONE) == render.CALLBACK_THANKS

    (handoff,) = await _handoffs(app_sessions, tenant_id, chat.chat)
    assert handoff.reason == "grupo_fechado" and handoff.summary["casa_escolhida"] == "KAYA02"
    assert "Agência Mar Azul Viagens" in handoff.summary["observacao"]
    assert handoff.callback_phone == "+5511988887777"
    async with tenant_session(app_sessions, tenant_id) as session:
        stored = await session.get(Handoff, handoff.id)
    assert stored is not None and stored.summary["pedido"]["guests"] == 25
