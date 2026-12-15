"""Comandos de administração: operador e redefinição do autenticador."""

from __future__ import annotations

import argparse
from collections.abc import Iterator
from datetime import UTC, datetime
from functools import partial
from typing import Any

import pytest
from sqlalchemy import select

from app.cli import CliError, create_demo_link, create_operator, main, reset_totp
from app.core.config import Settings
from app.core.rls import global_session
from app.demo import TOUR_DEMOS, seed_tour_demo
from app.models import AppUser
from app.onboarding import slugify
from tests.integration.panel_client import PanelClient, panel_client

pytestmark = pytest.mark.integration
LITORAL = TOUR_DEMOS[0]


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


def test_create_operator_then_accept_invite(panel: PanelClient) -> None:
    service = panel.app.state.auth
    link = panel.run(create_operator, service, " Op@Exemplo.com ", "Operadora")
    again = panel.run(create_operator, service, "op@exemplo.com", "Operadora")  # idempotente
    assert link != again
    path = again.removeprefix("https://localhost")
    assert panel.post(path, {"password": "girassol azul na varanda"}).status_code == 303
    assert panel.setup_totp().headers["location"] == "/operador"

    async def check() -> AppUser | None:
        async with global_session(service.db) as session:
            return await session.scalar(select(AppUser).where(AppUser.email == "op@exemplo.com"))

    user = panel.run(check)
    assert user is not None and user.is_operator and user.totp_secret_enc is not None

    panel.run(reset_totp, service, "op@exemplo.com")
    assert panel.get("/operador").headers["location"] == "/login"  # sessões encerradas
    assert panel.login_password("op@exemplo.com").headers["location"] == "/totp/cadastro"


def _link_args(label: str = "teste local", slug: str = slugify(LITORAL.name)) -> argparse.Namespace:
    return argparse.Namespace(label=label, slug=slug, validade="3d", limite=200, modo="cliente")


def test_create_demo_link_opens_the_demo(
    panel: PanelClient, settings: Settings, ops_sessions: Any, app_sessions: Any
) -> None:
    """`make demo-link` (sem operador logado): link de test-drive da agência de demonstração."""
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


def test_invalid_input(panel: PanelClient) -> None:
    with pytest.raises(CliError):
        panel.run(create_operator, panel.app.state.auth, "sem-arroba", "x")
    with pytest.raises(CliError):
        panel.run(reset_totp, panel.app.state.auth, "ninguem@exemplo.com")


def test_main_reports_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def failing(_: object) -> str:
        raise CliError("x")

    monkeypatch.setattr("app.cli._run", failing)
    assert main(["reset-totp", "--email", "a@b.c"]) == 1
    assert "ERRO: x" in capsys.readouterr().err
