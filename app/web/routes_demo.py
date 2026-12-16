"""Test-drive da agência de turismo (D112): conversa estilo WhatsApp sem login de painel.

O acesso é por link com token (`/demo/entrar/<token>`), criado e revogado pelo operador em
`/operador/demo` para uma agência de passeios, com validade, cota e modo. Mesmo pipeline do
produto, com o catálogo real da agência; nada sai para o WhatsApp.
"""

from __future__ import annotations

import re
import uuid
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse, Response
from markupsafe import Markup, escape

from app.domain import test_drive as td
from app.web.auth import PanelSession
from app.web.common import local_time, redirect, render, templates, verify_csrf
from app.web.routes_operator import Operator
from app.workers.test_drive import TestDriveError, TestDriveService, Visit

router = APIRouter()
DEMO_COOKIE: Final = "rd_demo"
NOINDEX: Final = {"X-Robots-Tag": "noindex, nofollow"}
_MARKS: Final = re.compile(r"\*([^*\n]+)\*|(?<![\w])_([^_\n]+)_(?![\w])")
"""*negrito* e _itálico_ do WhatsApp; o itálico não pega o meio de palavras (nome_de_arquivo)."""
COOKIE_MAX_AGE: Final = int(max(v[0] for v in td.VALIDITY.values()).total_seconds())
"""O cookie dura o maior prazo de link; a visita no Redis vence com o link."""


_URL: Final = re.compile(r"https://[^\s<>\"']+")
_URL_TAIL: Final = ".,;:!?)"
"""Pontuação colada no fim do link é do texto, não do endereço."""


def whatsapp_text(text: str) -> Markup:
    """Mensagem do WhatsApp em HTML seguro (D125, D126): links `https://` clicáveis em nova aba
    (`rel="noopener noreferrer"`), *negrito* e _itálico_; as quebras ficam no CSS.

    Só literais viram HTML: o endereço e cada trecho do texto passam por `escape`. Só `https://`
    vira link (nada de `javascript:`, `data:` ou `http://`), e as marcas não entram no link.
    """
    parts: list[Markup] = []
    last = 0
    for match in _URL.finditer(text):
        url = match.group(0).rstrip(_URL_TAIL)
        parts.append(_marked(text[last : match.start()]))
        parts.append(
            Markup('<a href="{0}" target="_blank" rel="noopener noreferrer">{0}</a>').format(url)
        )
        last = match.start() + len(url)
    parts.append(_marked(text[last:]))
    return Markup("").join(parts)


def _marked(text: str) -> Markup:
    """Negrito e itálico de um trecho sem link, com escape."""
    parts: list[Markup] = []
    last = 0
    for match in _MARKS.finditer(text):
        parts.append(escape(text[last : match.start()]))
        bold, italic = match.group(1), match.group(2)
        tag = Markup("<strong>{}</strong>") if bold is not None else Markup("<em>{}</em>")
        parts.append(tag.format(bold if bold is not None else italic))
        last = match.end()
    parts.append(escape(text[last:]))
    return Markup("").join(parts)


templates.env.filters["whatsapp"] = whatsapp_text


def service(request: Request) -> TestDriveService:
    test_drive: TestDriveService = request.app.state.test_drive
    return test_drive


async def current_visit(request: Request) -> Visit:
    visit = await service(request).visit(request.cookies.get(DEMO_COOKIE))
    if visit is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "link expirado ou revogado")
    return visit


VisitDep = Annotated[Visit, Depends(current_visit)]


def _page(request: Request, name: str, context: dict[str, object], code: int = 200) -> Response:
    response = render(request, name, context, code)
    response.headers.update(NOINDEX)
    return response


@router.get("/demo/entrar/{token}")
async def enter(request: Request, token: str) -> Response:
    try:
        cookie = await service(request).start_visit(token)
    except TestDriveError as exc:
        return _page(request, "demo/invalid.html", {"message": str(exc)}, 503)
    if cookie is None:
        return _page(request, "demo/invalid.html", {}, status.HTTP_403_FORBIDDEN)
    response = redirect("/demo")
    response.set_cookie(
        DEMO_COOKIE, cookie, httponly=True, secure=True, samesite="lax", path="/demo",
        max_age=COOKIE_MAX_AGE,
    )  # fmt: skip
    response.headers.update(NOINDEX)
    return response


@router.get("/demo", response_class=HTMLResponse)
async def conversation(request: Request, visit: VisitDep) -> Response:
    view = await service(request).view(visit)
    if view.closed == td.LINK_CLOSED and not view.messages:
        return _page(request, "demo/invalid.html", {"message": view.closed}, status.HTTP_410_GONE)
    return _page(request, "demo/chat.html", {"view": view})


@router.get("/demo/telas", response_class=HTMLResponse)
async def panes(request: Request, visit: VisitDep) -> Response:
    """Fragmento atualizado pelo HTMX a cada 1,5 s."""
    view = await service(request).view(visit)
    return _page(request, "demo/_panes.html", {"view": view})


async def _act(request: Request, visit: Visit, action: str) -> Response:
    form = await verify_csrf(request)
    test_drive, error = service(request), None
    try:
        if action == "enviar":
            await test_drive.say(visit, str(form.get("text", "")))
        else:
            visit = await test_drive.restart(visit)
    except TestDriveError as exc:
        error = str(exc)
    if not request.headers.get("hx-request"):
        return redirect("/demo")
    view = await test_drive.view(visit)
    return _page(request, "demo/_panes.html", {"view": view, "error": error})


@router.post("/demo/enviar")
async def send(request: Request, visit: VisitDep) -> Response:
    return await _act(request, visit, "enviar")


@router.post("/demo/recomecar")
async def restart(request: Request, visit: VisitDep) -> Response:
    return await _act(request, visit, "recomecar")


# --- Operador: criar e revogar links ---------------------------------------------------


async def _links_page(
    request: Request, operator: PanelSession, extra: dict[str, object] | None = None,
    code: int = 200,
) -> Response:  # fmt: skip
    test_drive = service(request)
    context = {
        "links": await test_drive.links(operator.user_uuid),
        "agencies": await test_drive.agencies(operator.user_uuid),
        "validity": td.VALIDITY, "default_validity": td.DEFAULT_VALIDITY,
        "modes": td.MODE_LABELS, "default_max": td.DEFAULT_MAX_MESSAGES,
        "min_max": td.MIN_MAX_MESSAGES, "max_max": td.MAX_MAX_MESSAGES,
        "fmt": local_time, **(extra or {}),
    }  # fmt: skip
    return render(request, "operator/demo_links.html", context, code)


@router.get("/operador/demo", response_class=HTMLResponse)
async def links_page(request: Request, operator: Operator) -> Response:
    return await _links_page(request, operator)


@router.post("/operador/demo")
async def create_link(request: Request, operator: Operator) -> Response:
    form = await verify_csrf(request)
    try:
        wanted = td.parse_link_form(
            str(form.get("label", "")), str(form.get("validity", "")),
            str(form.get("max_messages", "")), str(form.get("mode", "")),
        )  # fmt: skip
        tenant_id = uuid.UUID(str(form.get("tenant_id", "")))
        token, _ = await service(request).create_link(operator.user_uuid, tenant_id, wanted)
    except (td.LinkFormError, TestDriveError) as exc:
        return await _links_page(request, operator, {"error": str(exc)}, 400)
    except ValueError:
        return await _links_page(request, operator, {"error": "Escolha a agência."}, 400)
    base = request.app.state.settings.public_base_url.rstrip("/")
    return await _links_page(request, operator, {"new_link": f"{base}/demo/entrar/{token}"})


@router.post("/operador/demo/{link_id}/revogar")
async def revoke_link(request: Request, link_id: uuid.UUID, operator: Operator) -> Response:
    await verify_csrf(request)
    removed = await service(request).revoke(link_id, operator.user_uuid)
    notice = f"Link revogado: deixou de abrir, e {removed} conversa(s) de teste foram apagadas."
    return await _links_page(request, operator, {"notice": notice})
