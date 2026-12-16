"""D125: test-drive com cara de celular de verdade e formatação do WhatsApp segura."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from app.domain import test_drive as td
from app.domain import tour_menu
from app.web.common import templates
from app.web.routes_demo import whatsapp_text
from app.workers.live_simulator import ChatMessage
from app.workers.test_drive import TestDriveView

_STATIC = Path(__file__).resolve().parents[3] / "app" / "web" / "static"


def _page(mode: td.Mode, *, interactive: bool = False) -> str:
    view = TestDriveView(
        "Agência Teste", mode, "x", messages=[ChatMessage(True, "Oi", "10:00")],
        suggestions=td.suggestions(date(2026, 12, 16)), options=(tour_menu.MENU_CHIP,),
        interactive=interactive,
    )  # fmt: skip
    return templates.get_template("demo/chat.html").render(
        view=view, csrf="t", error=None, request=None
    )


def _phone(html: str) -> str:
    """Só a moldura da conversa (sem o painel do Modo Apresentação)."""
    start = html.index('aria-label="Conversa do viajante"')
    end = html.index("</section>", start)
    return html[start:end]


@pytest.mark.parametrize("mode", list(td.Mode))
def test_phone_has_no_fixed_buttons_by_default(mode: td.Mode) -> None:
    phone = _phone(_page(mode))
    assert 'class="chip"' not in phone
    assert 'id="demo-opcoes"' in phone and "hidden" in phone.split('id="demo-opcoes"')[1][:200]


def test_restart_is_a_header_icon_outside_the_composer() -> None:
    phone = _phone(_page(td.Mode.CLIENTE))
    header = phone[phone.index('class="celular-topo"') : phone.index("</header>")]
    assert 'action="/demo/recomecar"' in header
    assert 'aria-label="Recomeçar como um viajante novo"' in header
    composer = phone[phone.index('class="escrever"') :]
    assert "recomecar" not in composer


def test_suggestions_only_in_presentation_side_panel() -> None:
    assert "Quais passeios vocês têm?" not in _page(td.Mode.CLIENTE)
    html = _page(td.Mode.APRESENTACAO)
    panel = html[html.index('id="anotacoes"') :]
    assert "Quais passeios vocês têm?" in panel


def test_interactive_flag_draws_the_buttons_when_enabled() -> None:
    assert td.INTERACTIVE_BUTTONS is False
    phone = _phone(_page(td.Mode.CLIENTE, interactive=True))
    assert 'class="chip"' in phone and 'value="menu"' in phone


def test_whatsapp_marks_become_html_and_everything_else_is_escaped() -> None:
    html = str(whatsapp_text("Oi *Trilha* e _nota_ <script>*x*</script> nome_de_arquivo"))
    assert "<strong>Trilha</strong>" in html and "<em>nota</em>" in html
    assert "&lt;script&gt;<strong>x</strong>&lt;/script&gt;" in html
    assert "nome_de_arquivo" in html and "<em>de</em>" not in html


def test_marks_cannot_smuggle_html() -> None:
    html = str(whatsapp_text("*<img src=x onerror=alert(1)>* _<b>oi</b>_"))
    assert "<img" not in html and "<b>" not in html
    assert "&lt;img" in html


def test_layout_keeps_safe_areas_and_dynamic_height() -> None:
    css = (_STATIC / "demo.css").read_text()
    assert "env(safe-area-inset-bottom)" in css and "100dvh" in css


def test_webchat_never_uses_inner_html_and_keeps_buttons_off_by_default() -> None:
    js = (_STATIC / "webchat.js").read_text()
    code = re.sub(r"/\*.*?\*/|^\s*//.*$", "", js, flags=re.S | re.M)
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML", code)
    assert 'getAttribute("data-botoes") === "sim"' in js
    assert "if (!BOTOES) itens = [];" in js
