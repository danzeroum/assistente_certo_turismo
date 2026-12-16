"""Agências e imobiliárias de demonstração (`is_demo`).

`make seed-demo` cria (ou renova) só as agências de turismo (D112): a Agência Demo Litoral &
Trilhas (fictícia) e o piloto da Kaya Ecoturismo (`seed_tour_demo`), com catálogo aprovado,
ativas e com o chat de demonstração ligado. Com o número de teste da Meta
(`make seed-demo PNID=<phone_number_id>`, token em `DEMO_WHATSAPP_TOKEN` no shell, nunca em
argumento nem no código), o número vai para a agência fictícia, nunca para a Kaya.

`seed_demo` (Imobiliária Demo Riviera) e `seed_listing_demo` (venda e locação anual) ficam
como base dos testes de integração dos canais, do perfil institucional e das modalidades;
o comando não os chama mais.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.link_checker import FakeLinkChecker
from app.core.audit import append_audit
from app.core.crypto import Keyring
from app.core.rls import global_session, tenant_session
from app.domain.institutional import profile_from
from app.domain.modality import Modality
from app.importer.convert import Conversion, Mode, convert_catalog
from app.importer.listing_sample import LISTING_TENANT_NAME, build_listing_sample
from app.importer.model import BlockData, PropertyData, RateData, WorkbookData
from app.importer.pilot_kaya import PILOT_TENANT_NAME, build_pilot_catalog
from app.importer.sample import DEMO_TENANT_NAME, build_sample
from app.importer.service import approve_snapshot, prepare_import, save_draft
from app.importer.tour_sample import TOUR_TENANT_NAME, build_tour_sample
from app.importer.workbook import build_workbook
from app.models import (
    AppUser,
    DataSnapshot,
    Property,
    Rate,
    Tenant,
    TenantMember,
    TenantRoute,
    WhatsAppAccount,
)
from app.models.enums import MemberRole, TenantStatus
from app.onboarding import SLUG_CHANNEL, create_tenant, slugify
from app.workers.channel import seal_token
from app.workers.channels import save_web, web_status

DEMO_GESTOR_EMAIL = "gestor-demo@rentaldesk.invalid"
"""Domínio reservado (.invalid): ninguém recebe e-mail; o operador entra como suporte."""
WHATSAPP_CHANNEL = "whatsapp"


class DemoError(Exception):
    pass


@dataclass(frozen=True)
class DemoResult:
    tenant_id: uuid.UUID
    slug: str
    created: bool
    snapshot_version: int
    phone_connected: bool


def season_year(today: date) -> int:
    """Temporada de dezembro a março: em janeiro-março ainda vale a do ano anterior."""
    return today.year if today.month >= 4 else today.year - 1  # noqa: PLR2004


async def existing_tenant(app: async_sessionmaker[AsyncSession], slug: str) -> uuid.UUID | None:
    async with global_session(app) as session:
        tenant_id: uuid.UUID | None = await session.scalar(
            select(TenantRoute.tenant_id).where(
                TenantRoute.channel == SLUG_CHANNEL, TenantRoute.external_id == slug
            )
        )
    return tenant_id


async def seed_demo(
    ops: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    keyring: Keyring,
    *,
    now: datetime,
    phone_number_id: str | None = None,
    access_token: str | None = None,
) -> DemoResult:
    if phone_number_id and not access_token:
        raise DemoError("defina DEMO_WHATSAPP_TOKEN no shell para ligar o número de teste")
    slug = slugify(DEMO_TENANT_NAME)
    tenant_id, created = await existing_tenant(app, slug), False
    if tenant_id is None:
        new = await create_tenant(
            ops, app, name=DEMO_TENANT_NAME, gestor_email=DEMO_GESTOR_EMAIL,
            gestor_name="Gestor da demonstração", is_demo=True,
        )  # fmt: skip
        tenant_id, slug, created = new.tenant_id, new.slug, True
    snapshot_version = await load_catalog(
        app, tenant_id, DEMO_GESTOR_EMAIL, build_sample(season_year(now.date())),
        now=now, file_name="demo-riviera.xlsx",
    )  # fmt: skip
    await set_demo_profile(app, tenant_id)
    if phone_number_id and access_token:
        async with tenant_session(app, tenant_id) as session:
            await connect_number(session, keyring, tenant_id, phone_number_id, access_token)
    return DemoResult(tenant_id, slug, created, snapshot_version, bool(phone_number_id))


DEMO_PROFILE: Final = {
    "business_hours": "Segunda a sábado, das 9h às 18h",
    "service_region": "Bertioga e Riviera de São Lourenço",
}
"""Perfil institucional das imobiliárias fictícias (D058): sem endereço, telefone nem CRECI
inventados — a pergunta de endereço mostra a resposta "confirmo com a equipe"."""


async def set_demo_profile(app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID) -> None:
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(institutional_profile=DEMO_PROFILE)
        )


LISTING_GESTOR_EMAIL = "gestor-demo-litoral@rentaldesk.invalid"
LISTING_MODALITIES_DEMO = [Modality.LOCACAO_ANUAL.value, Modality.VENDA.value]


async def seed_listing_demo(
    ops: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    *,
    now: datetime,
) -> DemoResult:
    """ "Imobiliária Demo Litoral": só venda e locação anual, catálogo fictício (D052). Base dos
    testes de integração; fora do `seed-demo` desde o D112."""
    slug = slugify(LISTING_TENANT_NAME)
    tenant_id, created = await existing_tenant(app, slug), False
    if tenant_id is None:
        new = await create_tenant(
            ops, app, name=LISTING_TENANT_NAME, gestor_email=LISTING_GESTOR_EMAIL,
            gestor_name="Gestor da demonstração", is_demo=True,
        )  # fmt: skip
        tenant_id, slug, created = new.tenant_id, new.slug, True
    version = await load_catalog(
        app, tenant_id, LISTING_GESTOR_EMAIL, build_listing_sample(), now=now,
        file_name="demo-litoral.xlsx",
    )  # fmt: skip
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(modalities=LISTING_MODALITIES_DEMO)
        )
    await set_demo_profile(app, tenant_id)
    return DemoResult(tenant_id, slug, created, version, phone_connected=False)


TOUR_GESTOR_EMAIL = "gestor-demo-turismo@rentaldesk.invalid"
PILOT_GESTOR_EMAIL = "gestor-piloto-kaya@rentaldesk.invalid"
TOUR_MODALITIES_DEMO = [Modality.PASSEIO.value]
TOUR_PROFILE: Final = {
    "business_hours": "Todos os dias, das 8h às 18h",
    "service_region": "Litoral Norte de São Paulo e Paraty",
}
"""Perfil da agência fictícia (D106): sem endereço, telefone nem CADASTUR inventados."""
PILOT_PROFILE: Final = {
    "business_hours": (
        "Segunda a sexta, das 8h às 20h; sábado, das 8h às 18h; domingo, das 8h às 16h"
    ),
    "service_region": "Bertioga e Serra do Mar",
    "instagram": "https://www.instagram.com/kayaecoturismo",
    "contact_email": "kayaecoturismo@gmail.com",
    "about": (
        'Condutora de experiências ecológicas em Bertioga, com o propósito "explorar para '
        'conhecer e conhecer para cuidar"'
    ),
}
"""Piloto (D107; PR 6b, D126): só o que a agência publica no WhatsApp Business dela (horário,
canais oficiais e apresentação) e a região dos passeios."""


@dataclass(frozen=True)
class TourDemo:
    name: str
    gestor_email: str
    catalog: WorkbookData
    profile: dict[str, str]
    file_name: str


TOUR_DEMOS: Final = (
    TourDemo(TOUR_TENANT_NAME, TOUR_GESTOR_EMAIL, build_tour_sample(), TOUR_PROFILE,
             "demo-litoral-trilhas.xlsx"),
    TourDemo(PILOT_TENANT_NAME, PILOT_GESTOR_EMAIL, build_pilot_catalog(), PILOT_PROFILE,
             "piloto-kaya.xlsx"),
)  # fmt: skip


@dataclass(frozen=True)
class TourDemoResult:
    demo: DemoResult
    name: str
    web_key: str | None
    """Chave pública do chat do site (página de demonstração `/experimente/<chave>`)."""


async def seed_tour_demo(
    ops: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    demo: TourDemo,
    *,
    now: datetime,
    public_base_url: str,
) -> TourDemoResult:
    """Agência de turismo de demonstração (D106/D107): só passeios, catálogo aprovado, ativa e
    com o chat do site ligado para a própria página de demonstração."""
    slug = slugify(demo.name)
    tenant_id, created = await existing_tenant(app, slug), False
    if tenant_id is None:
        new = await create_tenant(
            ops, app, name=demo.name, gestor_email=demo.gestor_email,
            gestor_name="Gestor da demonstração", is_demo=True,
        )  # fmt: skip
        tenant_id, slug, created = new.tenant_id, new.slug, True
    version = await load_catalog(
        app, tenant_id, demo.gestor_email, demo.catalog, now=now, file_name=demo.file_name
    )
    async with tenant_session(app, tenant_id) as session:
        await session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(
                modalities=TOUR_MODALITIES_DEMO, institutional_profile=demo.profile
            )
        )  # fmt: skip
        await save_web(
            session, tenant_id, enabled=True, origins_raw=public_base_url, allow_local=True,
            user_id=None,
        )  # fmt: skip
        key = (await web_status(session)).key
    result = DemoResult(tenant_id, slug, created, version, phone_connected=False)
    return TourDemoResult(result, demo.name, key)


async def load_catalog(
    app: async_sessionmaker[AsyncSession], tenant_id: uuid.UUID, gestor_email: str,
    workbook: WorkbookData, *, now: datetime, file_name: str, activate: bool = True,
) -> int:  # fmt: skip
    """Valida e aprova a planilha (como uma importação); com `activate`, deixa a imobiliária
    atendendo. Devolve a versão."""
    report = await prepare_import(
        build_workbook(workbook), today=now.date(), link_checker=FakeLinkChecker()
    )
    if not report.ok:
        problems = "; ".join(i.describe() for i in report.errors[:3])
        raise DemoError(f"a planilha convertida não passou na validação: {problems}")
    async with global_session(app) as session:
        gestor_id = await session.scalar(select(AppUser.id).where(AppUser.email == gestor_email))
    if gestor_id is None:  # pragma: no cover - criado junto com a imobiliária
        raise DemoError("gestor da demonstração não encontrado")
    async with tenant_session(app, tenant_id, user_id=gestor_id) as session:
        draft = await save_draft(
            session, tenant_id=tenant_id, user_id=gestor_id, report=report, file_name=file_name
        )
    async with tenant_session(app, tenant_id, user_id=gestor_id) as session:
        snapshot = await approve_snapshot(
            session, tenant_id=tenant_id, snapshot_id=draft.id, user_id=gestor_id, now=now
        )
        if activate:
            await session.execute(
                update(Tenant).where(Tenant.id == tenant_id).values(status=TenantStatus.ACTIVE)
            )
    return snapshot.version


@dataclass(frozen=True)
class PilotSync:
    slug: str
    changed: bool
    """O catálogo mudou (nova versão aprovada)."""
    snapshot_version: int
    """Versão aprovada em uso depois da sincronização (nova só quando algo mudou)."""
    profile_changed: bool = False
    """O perfil da agência (horário, canais, apresentação) mudou (PR 6b, D126)."""


async def sync_pilot_catalog(app: async_sessionmaker[AsyncSession], *, now: datetime) -> PilotSync:
    """D125: leva o catálogo revisado do piloto (descrições da Kaya) à conta que já existe na
    VPS, como uma planilha nova aprovada pelo gestor da demonstração. Idempotente: com o
    catálogo em uso igual ao do código, nada muda. Não toca em conversas, passagens, links de
    test-drive nem em outras agências, e se recusa a rodar se a conta deixou de ser
    demonstração (a agência já aprovou a própria planilha)."""
    pilot = next(d for d in TOUR_DEMOS if d.name == PILOT_TENANT_NAME)
    slug = slugify(pilot.name)
    tenant_id = await existing_tenant(app, slug)
    if tenant_id is None:
        raise DemoError(f"{slug} não existe: rode `make seed-demo` antes")
    async with tenant_session(app, tenant_id) as session:
        tenant = await session.get(Tenant, tenant_id)
        if tenant is None or not tenant.is_demo:
            raise DemoError(
                f"{slug} não é conta de demonstração: o catálogo é da agência e só muda pela "
                "planilha dela"
            )
        snapshot = (
            await session.get(DataSnapshot, tenant.active_snapshot_id)
            if tenant.active_snapshot_id
            else None
        )
        profile_changed = profile_from(tenant.institutional_profile) != pilot.profile
        if profile_changed:  # PR 6b (D126): horário, canais oficiais e apresentação
            tenant.institutional_profile = dict(pilot.profile)
            await append_audit(
                session, tenant_id=tenant_id, event_type="settings_changed",
                payload={"institutional_profile": sorted(pilot.profile), "via": "sync-kaya"},
            )  # fmt: skip
        current: list[PropertyData] = []
        if snapshot is not None:
            rows = await session.scalars(
                select(Property).where(Property.snapshot_id == snapshot.id)
            )
            current = sorted((p.to_data() for p in rows), key=lambda p: p.code)
    wanted = sorted(pilot.catalog.properties, key=lambda p: p.code)
    if snapshot is not None and current == wanted:
        return PilotSync(slug, False, snapshot.version, profile_changed=profile_changed)
    version = await load_catalog(
        app, tenant_id, pilot.gestor_email, pilot.catalog, now=now, file_name=pilot.file_name,
        activate=False,
    )  # fmt: skip
    return PilotSync(slug, True, version, profile_changed=profile_changed)


async def connect_number(
    session: AsyncSession, keyring: Keyring, tenant_id: uuid.UUID, pnid: str, token: str,
    *, display_phone: str = "teste da Meta",
) -> None:  # fmt: skip
    sealed = seal_token(keyring, tenant_id, token)
    account = await session.scalar(
        select(WhatsAppAccount).where(WhatsAppAccount.phone_number_id == pnid)
    )
    if account is None:
        session.add(
            WhatsAppAccount(
                tenant_id=tenant_id, phone_number_id=pnid, display_phone=display_phone,
                access_token_enc=sealed, is_test_number=True,
            )
        )  # fmt: skip
        session.add(TenantRoute(channel=WHATSAPP_CHANNEL, external_id=pnid, tenant_id=tenant_id))
    else:
        account.access_token_enc = sealed


# --- Conversão do catálogo de demonstração (D053) ------------------------------------------


@dataclass(frozen=True)
class ConversionResult:
    slug: str
    total: int
    changed: list[Conversion]
    snapshot_version: int | None
    """Versão aprovada com os imóveis convertidos; `None` no ensaio ou sem nada a mudar."""


async def _demo_catalog(
    session: AsyncSession, tenant_id: uuid.UUID
) -> tuple[Tenant, DataSnapshot, WorkbookData]:
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise DemoError("imobiliária não encontrada")
    if not tenant.is_demo:
        raise DemoError(
            f"{tenant.slug} não é imobiliária de demonstração (is_demo = falso): a conversão "
            "inventa preços e nunca roda em catálogo de cliente real"
        )
    snapshot = (
        await session.get(DataSnapshot, tenant.active_snapshot_id)
        if tenant.active_snapshot_id
        else None
    )
    if snapshot is None:
        raise DemoError(f"{tenant.slug} não tem planilha aprovada para converter")
    props = await session.scalars(select(Property).where(Property.snapshot_id == snapshot.id))
    rates = await session.scalars(select(Rate).where(Rate.snapshot_id == snapshot.id))
    data = WorkbookData(
        properties=[p.to_data() for p in props],
        rates=[
            RateData(
                r.property_code,
                r.start_date,
                r.end_date,
                r.daily_cents,
                r.min_nights,
                r.package_name,
                r.package_cents,
                r.package_closed,
                r.cleaning_fee_cents,
            )
            for r in rates
        ],
        blocks=[
            BlockData(
                b["codigo"], date.fromisoformat(b["start_date"]), date.fromisoformat(b["end_date"])
            )
            for b in snapshot.blocks or []
        ],
        rules=dict(snapshot.rules or {}),
    )
    return tenant, snapshot, data


async def _approver(session: AsyncSession) -> uuid.UUID:
    gestor = await session.scalar(
        select(TenantMember.user_id).where(TenantMember.role == MemberRole.GESTOR).limit(1)
    )
    if gestor is None:
        raise DemoError("a imobiliária não tem gestor para registrar a aprovação da nova versão")
    return gestor


async def convert_demo_listings(
    app: async_sessionmaker[AsyncSession],
    slug: str,
    *,
    mode: Mode,
    now: datetime,
    dry_run: bool = False,
) -> ConversionResult:
    """Imóveis só de temporada viram venda/locação anual com valores estimados, numa versão
    nova da planilha (validada, aprovada e na trilha), como uma importação. Idempotente."""
    tenant_id = await existing_tenant(app, slug)
    if tenant_id is None:
        raise DemoError(f"imobiliária {slug!r} não encontrada")
    async with tenant_session(app, tenant_id) as session:
        _, _, data = await _demo_catalog(session, tenant_id)
        approver = await _approver(session)
    conversions = convert_catalog(data.properties, data.rates, mode)
    changed = [c for c in conversions if c.changed]
    if dry_run or not changed:
        return ConversionResult(slug, len(conversions), changed, None)
    converted = WorkbookData(
        properties=[c.after for c in conversions], rates=data.rates, blocks=data.blocks,
        rules=data.rules,
    )  # fmt: skip
    gestor_email = await _email(app, approver)
    version = await load_catalog(
        app, tenant_id, gestor_email, converted, now=now, file_name=f"conversao-{mode}.xlsx",
        activate=False,
    )  # fmt: skip
    return ConversionResult(slug, len(conversions), changed, version)


async def _email(app: async_sessionmaker[AsyncSession], user_id: uuid.UUID) -> str:
    async with global_session(app) as session:
        email = await session.scalar(select(AppUser.email).where(AppUser.id == user_id))
    if email is None:  # pragma: no cover - membro sempre tem usuário
        raise DemoError("gestor não encontrado")
    return email
