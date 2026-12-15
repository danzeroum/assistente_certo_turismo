"""Migrações: modelos e banco sem divergência; ida e volta limpas."""

import uuid
from typing import Any

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from tests.conftest import TEST_DATABASE_MIGRATION_URL, TEST_DATABASE_OPS_URL, TEST_DATABASE_URL
from tests.factories import create_tenant, create_user, seed_tenant_data

pytestmark = pytest.mark.integration


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("DATABASE_MIGRATION_URL", TEST_DATABASE_MIGRATION_URL)
    return Config("alembic.ini")


def test_models_match_migrations(alembic_config: Config) -> None:
    command.check(alembic_config)  # levanta erro se um modelo mudou sem migração


def test_channels_migration_goes_down_and_up_with_telegram_data(alembic_config: Config) -> None:
    """D061: o `downgrade` da 0015 apaga rotas e contatos do Telegram mesmo com FORCE RLS (o dono
    também passa pela política) e a volta para o `head` funciona com os dados que sobraram."""
    tenant_id, channel_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        ops.execute(
            "INSERT INTO tenant (id, name, slug) VALUES (%s, 'Migração Telegram', %s)",
            (tenant_id, f"t-{tenant_id.hex[:12]}"),
        )
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "INSERT INTO tenant_channel (id, tenant_id, channel) VALUES (%s, %s, 'telegram')",
            (channel_id, tenant_id),
        )
        app.execute(
            "INSERT INTO tenant_route (channel, external_id, tenant_id) "
            "VALUES ('telegram', %s, %s)",
            (str(channel_id), tenant_id),
        )
        app.execute(
            "INSERT INTO contact (tenant_id, channel, channel_id, external_user_id) "
            "VALUES (%s, 'telegram', %s, '900000555')",
            (tenant_id, channel_id),
        )
    command.downgrade(alembic_config, "0014")
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        left = ops.execute(
            "SELECT count(*) FROM tenant_route WHERE channel = 'telegram' AND tenant_id = %s",
            (tenant_id,),
        ).fetchone()
    assert left == (0,)


def test_app_sessions_migration_goes_down_and_up_with_data(alembic_config: Config) -> None:
    """D098: a 0024 desce para a 0023 com sessões, aparelhos, plantão e `client_id` gravados
    (FORCE RLS nas tabelas novas) e sobe de novo; as tabelas voltam com RLS forçado."""
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        ops.execute(
            "INSERT INTO tenant (id, name, slug) VALUES (%s, 'Migração App', %s)",
            (tenant_id, f"t-{tenant_id.hex[:12]}"),
        )
        ops.execute(
            "INSERT INTO app_user (id, email, display_name) VALUES (%s, %s, 'Pessoa')",
            (user_id, f"{user_id.hex[:10]}@exemplo.com.br"),
        )
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "INSERT INTO tenant_member (tenant_id, user_id, role, duty_status) "
            "VALUES (%s, %s, 'corretor', 'pausa')",
            (tenant_id, user_id),
        )
        app.execute(
            "INSERT INTO app_session (tenant_id, user_id, family_id, secret_hash, expires_at) "
            "VALUES (%s, %s, gen_random_uuid(), %s, now() + interval '30 days')",
            (tenant_id, user_id, uuid.uuid4().hex * 2),
        )
        app.execute(
            "INSERT INTO app_device (tenant_id, user_id, platform, token_hash, token_cipher) "
            "VALUES (%s, %s, 'android', %s, '\\x00')",
            (tenant_id, user_id, uuid.uuid4().hex * 2),
        )
    command.downgrade(alembic_config, "0023")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        tables = ops.execute(
            "SELECT count(*) FROM pg_class WHERE relname IN ('app_session', 'app_device')"
        ).fetchone()
        columns = ops.execute(
            "SELECT count(*) FROM information_schema.columns WHERE "
            "(table_name, column_name) IN (('tenant_member', 'duty_status'), "
            "('message', 'client_id'), ('block', 'note'))"
        ).fetchone()
    assert tables == (0,)
    assert columns == (0,)
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        forced = ops.execute(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname IN ('app_session', 'app_device') ORDER BY relname"
        ).fetchall()
        duty = ops.execute(
            "SELECT duty_status FROM tenant_member WHERE user_id = %s", (user_id,)
        ).fetchone()
    assert forced == [("app_device", True, True), ("app_session", True, True)]
    assert duty == ("online",)


async def test_media_and_address_migration_goes_down_and_up_with_data(
    alembic_config: Config, app_sessions: Any, ops_sessions: Any
) -> None:
    """D101: a 0025 desce para a 0024 com imagem registrada e endereço preenchido (FORCE RLS na
    tabela nova: o dono também passa pela política) e sobe de novo, com RLS forçado."""
    tenant_id = await create_tenant(ops_sessions, "Migração Mídia")
    await seed_tenant_data(app_sessions, tenant_id, await create_user(app_sessions))
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(tenant_id),))
        app.execute(
            "UPDATE property SET address = 'Rua das Flores, 123', postal_code = '11680-000' "
            "WHERE tenant_id = %s",
            (tenant_id,),
        )
        media = app.execute(
            "SELECT count(*) FROM conversation_media WHERE tenant_id = %s", (tenant_id,)
        ).fetchone()
    assert media == (1,)
    command.downgrade(alembic_config, "0024")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        tables = ops.execute(
            "SELECT count(*) FROM pg_class WHERE relname = 'conversation_media'"
        ).fetchone()
        columns = ops.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'property' "
            "AND column_name IN ('address', 'postal_code')"
        ).fetchone()
    assert tables == (0,)
    assert columns == (0,)
    command.upgrade(alembic_config, "0025")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        forced = ops.execute(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'conversation_media'"
        ).fetchone()
        policies = ops.execute(
            "SELECT count(*) FROM pg_policies WHERE tablename = 'conversation_media'"
        ).fetchone()
    assert forced == (True, True)
    assert policies == (1,)
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_URL) as app, app.transaction():
        app.execute("SELECT set_config('app.current_tenant_id', %s, true)", (str(uuid.uuid4()),))
        assert app.execute("SELECT count(*) FROM conversation_media").fetchone() == (0,)


def test_demo_link_migration_handles_legacy_links(alembic_config: Config) -> None:
    """D112: a 0027 sobe com links antigos do kit (sem agência): ganham os padrões, vencem e
    ficam marcados como expurgados antes do NOT NULL; as duas tabelas saem com RLS forçado e
    a ida e volta funciona."""
    command.downgrade(alembic_config, "0026")
    link_id = uuid.uuid4()
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        ops.execute(
            "INSERT INTO demo_link (id, token_hash, label, visits) "
            "VALUES (%s, %s, 'kit antigo', 3)",
            (link_id, uuid.uuid4().hex + uuid.uuid4().hex),
        )
    command.upgrade(alembic_config, "head")
    with psycopg.connect(TEST_DATABASE_OPS_URL) as ops:
        legacy = ops.execute(
            "SELECT tenant_id, max_messages, messages_used, mode, visits, "
            "expires_at <= now(), purged_at IS NOT NULL FROM demo_link WHERE id = %s",
            (link_id,),
        ).fetchone()
        forced = ops.execute(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname IN ('demo_link', 'demo_visitor') ORDER BY relname"
        ).fetchall()
        ops.execute("DELETE FROM demo_link WHERE id = %s", (link_id,))
        ops.commit()
    assert legacy == (None, 200, 0, "cliente", 3, True, True)
    assert forced == [("demo_link", True, True), ("demo_visitor", True, True)]


def test_tours_migration_refuses_downgrade_with_tours_under_force_rls(
    alembic_config: Config,
) -> None:
    """D117: a trava da descida da 0026 enxerga passeios mesmo com FORCE RLS em `tenant` e
    `property` (antes via zero linhas e caía no erro cru do CHECK). A recusa desfaz tudo: o
    banco fica no `head` e as duas tabelas seguem com RLS forçado."""
    tenant_id = uuid.uuid4()
    with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
        ops.execute(
            "INSERT INTO tenant (id, name, slug, modalities) "
            "VALUES (%s, 'Migração Passeios', %s, ARRAY['passeio'])",
            (tenant_id, f"t-{tenant_id.hex[:12]}"),
        )
    try:
        with pytest.raises(Exception, match="há passeios cadastrados"):
            command.downgrade(alembic_config, "0025")
        with psycopg.connect(TEST_DATABASE_MIGRATION_URL) as owner:
            forced = owner.execute(
                "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
                "WHERE relname IN ('property', 'tenant') ORDER BY relname"
            ).fetchall()
            version = owner.execute("SELECT version_num FROM alembic_version").fetchone()
        assert forced == [("property", True, True), ("tenant", True, True)]
        assert version == (ScriptDirectory.from_config(alembic_config).get_current_head(),)
    finally:
        with psycopg.connect(TEST_DATABASE_OPS_URL, autocommit=True) as ops:
            ops.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))
        command.upgrade(alembic_config, "head")
