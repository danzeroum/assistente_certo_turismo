"""D125: `sync-pilot-catalog` leva as descrições revisadas da Kaya à conta que já existe.

Idempotente, só na conta do piloto e só enquanto ela for de demonstração; a outra agência de
demonstração e as conversas não mudam.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.rls import global_session, tenant_session
from app.demo import PILOT_PROFILE, TOUR_DEMOS, DemoError, seed_tour_demo, sync_pilot_catalog
from app.importer.model import WorkbookData
from app.importer.pilot_kaya import DESCRIPTIONS, PRODUCT_LINKS
from app.models import AuditLog, DataSnapshot, Property, Tenant

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime(2026, 12, 16, 12, tzinfo=UTC)
SITE = "https://demo.agencia.test"
LITORAL, KAYA = TOUR_DEMOS


async def _active(app: Sessions, tenant_id: object) -> tuple[int, dict[str, str | None]]:
    async with tenant_session(app, tenant_id) as session:  # type: ignore[arg-type]
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None and tenant.active_snapshot_id is not None
        snapshot = await session.get(DataSnapshot, tenant.active_snapshot_id)
        assert snapshot is not None
        rows = await session.scalars(select(Property).where(Property.snapshot_id == snapshot.id))
        return snapshot.version, {p.code: p.public_notes for p in rows}


async def test_sync_brings_descriptions_once_and_leaves_others_alone(
    ops_sessions: Sessions, app_sessions: Sessions
) -> None:
    old_catalog = WorkbookData(
        properties=[replace(p, public_notes=None) for p in KAYA.catalog.properties]
    )
    kaya = await seed_tour_demo(
        ops_sessions, app_sessions, replace(KAYA, catalog=old_catalog), now=NOW,
        public_base_url=SITE,
    )  # fmt: skip
    litoral = await seed_tour_demo(
        ops_sessions, app_sessions, LITORAL, now=NOW, public_base_url=SITE
    )
    before, notes = await _active(app_sessions, kaya.demo.tenant_id)
    assert set(notes.values()) == {None}
    litoral_before = await _active(app_sessions, litoral.demo.tenant_id)

    first = await sync_pilot_catalog(app_sessions, now=NOW)
    assert first.changed and first.snapshot_version == before + 1
    version, notes = await _active(app_sessions, kaya.demo.tenant_id)
    assert version == first.snapshot_version and notes == DESCRIPTIONS

    again = await sync_pilot_catalog(app_sessions, now=NOW)
    assert not again.changed and again.snapshot_version == version
    assert await _active(app_sessions, kaya.demo.tenant_id) == (version, notes)
    assert await _active(app_sessions, litoral.demo.tenant_id) == litoral_before


async def _profile_and_links(
    app: Sessions, tenant_id: object
) -> tuple[dict[str, str], dict[str, str | None], int]:
    async with tenant_session(app, tenant_id) as session:  # type: ignore[arg-type]
        tenant = await session.get(Tenant, tenant_id)
        assert tenant is not None
        rows = await session.scalars(
            select(Property).where(Property.snapshot_id == tenant.active_snapshot_id)
        )
        settings = select(AuditLog).where(AuditLog.event_type == "settings_changed")
        synced = [a for a in await session.scalars(settings) if a.payload.get("via") == "sync-kaya"]
        profile = dict(tenant.institutional_profile or {})
        return profile, {p.code: p.photos_url for p in rows}, len(synced)


async def test_sync_brings_official_channels_and_photo_links_once(
    ops_sessions: Sessions, app_sessions: Sessions
) -> None:
    """PR 6b (D126): horário, Instagram, e-mail, apresentação e os 7 links do catálogo oficial
    chegam à conta da Kaya que já existe, uma vez, com registro na auditoria; a outra agência de
    demonstração não muda."""
    old_catalog = WorkbookData(
        properties=[replace(p, photos_url=None) for p in KAYA.catalog.properties]
    )
    old = {"business_hours": "Seg a sex, 8h às 18h"}
    kaya = await seed_tour_demo(
        ops_sessions, app_sessions, replace(KAYA, catalog=old_catalog, profile=old), now=NOW,
        public_base_url=SITE,
    )  # fmt: skip
    litoral = await seed_tour_demo(
        ops_sessions, app_sessions, LITORAL, now=NOW, public_base_url=SITE
    )
    litoral_before = await _profile_and_links(app_sessions, litoral.demo.tenant_id)
    *_, audits_before = await _profile_and_links(app_sessions, kaya.demo.tenant_id)

    first = await sync_pilot_catalog(app_sessions, now=NOW)
    assert first.changed and first.profile_changed
    profile, links, audits = await _profile_and_links(app_sessions, kaya.demo.tenant_id)
    assert profile == PILOT_PROFILE and links == PRODUCT_LINKS and audits == audits_before + 1

    again = await sync_pilot_catalog(app_sessions, now=NOW)
    assert not again.changed and not again.profile_changed
    assert await _profile_and_links(app_sessions, kaya.demo.tenant_id) == (profile, links, audits)
    assert await _profile_and_links(app_sessions, litoral.demo.tenant_id) == litoral_before


async def test_sync_refuses_an_account_that_left_demonstration(
    ops_sessions: Sessions, app_sessions: Sessions
) -> None:
    kaya = await seed_tour_demo(ops_sessions, app_sessions, KAYA, now=NOW, public_base_url=SITE)
    tenant_id = kaya.demo.tenant_id
    async with global_session(ops_sessions) as session:
        await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_demo=False))
    try:
        with pytest.raises(DemoError, match="não é conta de demonstração"):
            await sync_pilot_catalog(app_sessions, now=NOW)
    finally:
        async with global_session(ops_sessions) as session:
            await session.execute(update(Tenant).where(Tenant.id == tenant_id).values(is_demo=True))
