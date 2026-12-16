"""PR 6b (D126): Instagram, e-mail e apresentação no Perfil da agência de passeios.

Fica num arquivo depois de `test_migrations.py` (como os outros testes que semeiam passeios):
a descida da 0026 recusa banco com passeios cadastrados.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from app.core.config import Settings
from app.demo import TOUR_DEMOS, seed_listing_demo, seed_tour_demo
from tests.integration.panel_client import PanelClient, panel_client
from tests.integration.test_institutional_profile import NOW, _profile
from tests.integration.test_live_simulator import _enter, _operator
from tests.integration.test_pipeline import Sessions

pytestmark = pytest.mark.integration


@pytest.fixture
def panel(settings: Settings) -> Iterator[PanelClient]:
    with panel_client(settings) as client:
        yield client


async def test_panel_saves_official_channels_and_refuses_bad_formats(
    panel: PanelClient, app_sessions: Sessions, ops_sessions: Sessions
) -> None:
    """PR 6b (D126): Instagram e e-mail oficiais no perfil, com formato conferido."""
    listing = await seed_listing_demo(ops_sessions, app_sessions, now=NOW)
    _enter(panel, await _operator(app_sessions), listing.tenant_id)
    page = panel.get("/painel/configuracoes/perfil").text
    assert 'name="office_address"' in page and 'name="instagram"' not in page  # imobiliária igual
    tour = await seed_tour_demo(ops_sessions, app_sessions, TOUR_DEMOS[0], now=NOW,
                                public_base_url="https://demo.agencia.test")  # fmt: skip
    demo = tour.demo
    _enter(panel, await _operator(app_sessions), demo.tenant_id)
    page = panel.get("/painel/configuracoes/perfil").text
    assert 'name="instagram"' in page and 'name="contact_email"' in page and 'name="about"' in page
    bad = panel.post("/painel/configuracoes/perfil", {"instagram": "javascript:alert(1)"})
    assert bad.status_code == 400 and "Instagram: use @perfil" in bad.text
    bad = panel.post("/painel/configuracoes/perfil", {"contact_email": "sem-arroba"})
    assert bad.status_code == 400 and "E-mail: use um endereço completo" in bad.text
    saved = panel.post(
        "/painel/configuracoes/perfil",
        {"instagram": "@agenciaexemplo", "contact_email": "Contato@Agencia.test"},
    )
    assert saved.status_code in (200, 303)
    saved_profile = await _profile(app_sessions, demo.tenant_id)
    assert saved_profile["instagram"] == "https://www.instagram.com/agenciaexemplo"
    assert saved_profile["contact_email"] == "contato@agencia.test"
