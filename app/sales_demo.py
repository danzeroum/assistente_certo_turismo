"""Limpeza diária das agências de demonstração (`is_demo`).

Visitantes do chat do site (`/experimente`) e do simulador nas agências fictícias são
apagados uma vez por dia, de madrugada. Os visitantes de test-drive (D112) ficam de fora:
saem quando o link deles vence ou é revogado (`app/workers/test_drive.py`), para um teste de
três ou quatro dias não perder a conversa à noite.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Final

from redis.asyncio import Redis
from sqlalchemy import delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.adapters.demo_gateway import DemoOutbox
from app.adapters.media_storage import MediaStorage
from app.core.config import TIMEZONE
from app.core.logging import get_logger
from app.core.rls import tenant_session
from app.domain.test_drive import TEST_DRIVE_PREFIX
from app.models import Contact, Conversation, Tenant
from app.workers.media_purge import delete_files, media_keys

PURGE_HOUR: Final = 3
log = get_logger(__name__)


async def demo_tenants(ops_engine: AsyncEngine) -> list[uuid.UUID]:
    """Imobiliárias de demonstração (consulta global, só no scheduler)."""
    async with ops_engine.connect() as conn:
        rows = await conn.execute(text("SELECT id FROM tenant WHERE is_demo"))
    return [row[0] for row in rows]


def purge_due(now: datetime) -> bool:
    """Madrugada no horário de Brasília, quando ninguém está demonstrando."""
    return now.astimezone(TIMEZONE).hour >= PURGE_HOUR


async def purge_sales_demos(
    redis: Redis, ops_engine: AsyncEngine, app: async_sessionmaker[AsyncSession], *,
    now: datetime, storage: MediaStorage | None = None,
) -> int:  # fmt: skip
    """Uma vez por dia: apaga visitantes e conversas das imobiliárias demo e as telas no Redis
    (e as imagens do chat delas no disco, D101)."""
    if not purge_due(now):
        return 0
    day = now.astimezone(TIMEZONE).date().isoformat()
    if not await redis.set(f"rd:demo:purge:{day}", "1", nx=True, ex=2 * 86400):
        return 0
    deleted = 0
    for tenant_id in await demo_tenants(ops_engine):
        deleted += await purge_contacts(app, tenant_id, now, storage)
    screens = await DemoOutbox(redis).clear_all()
    log.info("demo_limpa", contatos=deleted, telas=screens)
    return deleted


async def purge_contacts(
    app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, now: datetime,
    storage: MediaStorage | None = None,
) -> int:  # fmt: skip
    """Apaga os visitantes da demo (contatos, conversas e mensagens em cascata) e renova as
    datas: numa demonstração ninguém confirma as datas às 9h, e sem isso, depois de 24 h, os
    cartões passariam a dizer que a disponibilidade não foi atualizada."""
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None or not tenant.is_demo:
            return 0
        tenant.availability_updated_at = now
        not_test_drive = or_(
            Contact.phone_e164.is_(None), ~Contact.phone_e164.startswith(f"+{TEST_DRIVE_PREFIX}")
        )
        keys = await media_keys(
            session,
            Conversation.contact_id.in_(select(Contact.id).where(not_test_drive)),
        )
        deleted = await session.scalars(
            delete(Contact)
            .where(Contact.tenant_id == tenant_id, not_test_drive)
            .returning(Contact.id)
        )
        count = len(deleted.all())
        await delete_files(storage, tenant_id, keys)
        return count
