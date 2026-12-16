"""PR 6b (D126): link de fotos do passeio e canais oficiais da agência, sempre do cadastro.

- `📸 *Ver fotos do passeio:*` só na ficha (TOUR_DETAIL), nunca nas listas; some em silêncio
  quando o passeio não tem link (ou o link não é `https://`).
- O link vira `<a>` seguro no /demo/ (escape, nova aba, `rel="noopener noreferrer"`) e no
  webchat (nós DOM, sem `innerHTML`).
- Horário, Instagram, e-mail e "quem são vocês" saem do perfil da agência (Configurações); o
  horário não promete resposta imediata; o que não está cadastrado, a equipe passa.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.masking import mask_pii
from app.demo import PILOT_PROFILE
from app.domain import render, tour_style
from app.domain.institutional import (
    EMAIL_ERROR,
    INSTAGRAM_ERROR,
    InstitutionalProfile,
    institutional_lines,
    profile_error,
)
from app.domain.render import render_tour_detail, render_tour_quote, render_tours
from app.domain.tour_menu import catalog_screen
from app.domain.tour_routes import agency_topics
from app.domain.tour_topics import TourTopic, answer, tour_list
from app.domain.tours import TourQuery, quote_tour, search_tours
from app.importer.pilot_kaya import PRODUCT_LINKS, build_pilot_catalog
from app.web.routes_demo import whatsapp_text
from app.workers.engine import TurnContext, TurnResult
from tests.unit.domain.test_tour_phase2a import TODAY, TOURS, Chat

KAYA = {p.code: p for p in build_pilot_catalog().properties}
PHOTOS = "📸 *Ver fotos do passeio:*"
WEBCHAT_JS = Path(__file__).parents[3] / "app" / "web" / "static" / "webchat.js"


class ProfileChat(Chat):
    """Conversa da Kaya com o perfil institucional cadastrado em Configurações."""

    def __init__(self, profile: dict[str, str]) -> None:
        super().__init__()
        self.profile = profile

    async def say(self, text: str) -> TurnResult:
        self.now += timedelta(minutes=1)
        ctx = TurnContext(
            today=TODAY, tenant_name="Kaya", assistant_name="Lia", tone="formal",
            privacy_url="https://x/p", first_response=self.first, state=self.state, history=[],
            new_text=text, catalog=self.catalog, data_fresh=True, modalities=TOURS, now=self.now,
            institutional_profile=self.profile,
        )  # fmt: skip
        result = await self.engine.run(ctx)
        self.state, self.first = result.state, False
        return result


# --- Link de fotos: só na ficha ---------------------------------------------------------------


@pytest.mark.parametrize("code", sorted(PRODUCT_LINKS))
def test_detail_shows_the_official_photo_link_of_the_tour(code: str) -> None:
    card = render_tour_detail(KAYA[code], prices=True)
    assert f"{PHOTOS} {PRODUCT_LINKS[code]}" in card
    assert card.count(PRODUCT_LINKS[code]) == 1
    offer = quote_tour(KAYA[code], 2)
    if offer is not None:
        assert f"{PHOTOS} {PRODUCT_LINKS[code]}" in render_tour_quote(offer, date(2026, 12, 20))


def test_photo_link_comes_before_the_note_and_the_reference() -> None:
    card = render_tour_detail(KAYA["KAYA05"], prices=True)
    assert card.index(PHOTOS) < card.index(tour_style.TOUR_NOTE) < card.index("Ref.: KAYA05")


def test_lists_never_show_photo_links() -> None:
    tours = list(KAYA.values())
    lists = (
        catalog_screen(tours, only_easy=False, prices=True).text,
        catalog_screen(tours, only_easy=True, prices=True).text,
        answer(TourTopic.POR_NIVEL, tours, prices=True).text,
        answer(TourTopic.TIPOS, tours, prices=True).text,
        tour_list(tours, "Passeios:", prices=True).text,
        render_tours(search_tours(TourQuery(people=2), tours), date(2026, 12, 20)),
    )
    for text in lists:
        assert "📸" not in text and "wa.me" not in text, text


@pytest.mark.parametrize("url", [None, "", "http://wa.me/p/1/5511949673366",
                                 "javascript:alert(1)", "https://wa.me/p/1 x"])  # fmt: skip
def test_photo_line_is_silently_omitted_without_a_safe_link(url: str | None) -> None:
    card = render_tour_detail(replace(KAYA["KAYA02"], photos_url=url), prices=True)
    assert "📸" not in card and "Ver fotos" not in card
    assert "\n\n\n" not in card
    assert card.endswith("Ref.: KAYA02")


async def test_menu_list_then_detail_shows_the_link_only_in_the_detail() -> None:
    chat = Chat()
    await chat.say("oi")
    listing = await chat.say("1")
    assert "wa.me" not in listing.text
    detail = await chat.say("1")
    shown = [code for code, link in PRODUCT_LINKS.items() if link in detail.text]
    assert len(shown) == 1 and PHOTOS in detail.text


def test_agency_phone_inside_the_link_never_reaches_the_llm_unmasked() -> None:
    card = render_tour_detail(KAYA["KAYA01"], prices=True)
    assert "5511949673366" not in mask_pii(card)


# --- Linkify seguro no /demo/ -----------------------------------------------------------------


def test_demo_links_open_in_a_new_tab_without_opener() -> None:
    html = str(whatsapp_text(f"{PHOTOS} {PRODUCT_LINKS['KAYA01']}"))
    link = PRODUCT_LINKS["KAYA01"]
    assert f'<a href="{link}" target="_blank" rel="noopener noreferrer">{link}</a>' in html
    assert "📸 <strong>Ver fotos do passeio:</strong> <a " in html


def test_demo_linkify_escapes_and_only_links_https() -> None:
    hostile = (
        'veja https://x.test/a"onmouseover="alert(1) e <script>alert(2)</script> '
        "javascript:alert(3) http://inseguro.test data:text/html,oi"
    )
    html = str(whatsapp_text(hostile))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert html.count("<a ") == 1
    assert (
        'href="https://x.test/a"' in html
        and "onmouseover=" not in html.split("</a>", maxsplit=1)[0]
    )
    assert 'href="javascript' not in html and 'href="http://' not in html
    assert 'href="data:' not in html


def test_demo_linkify_keeps_trailing_punctuation_and_marks_outside_the_link() -> None:
    html = str(whatsapp_text("Fotos: https://wa.me/p/1/2). _até_ *já*"))
    assert '<a href="https://wa.me/p/1/2" ' in html
    assert "</a>). <em>até</em> <strong>já</strong>" in html


def test_webchat_builds_links_with_dom_nodes_only() -> None:
    script = WEBCHAT_JS.read_text(encoding="utf-8")
    assert not re.search(r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML|document\.write", script)
    assert 'target: "_blank", rel: "noopener noreferrer"' in script
    assert "https:\\/\\/" in script and "http:\\/\\/" not in script


# --- Horário e canais oficiais ----------------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    ["qual o horário de atendimento?", "Quando o consultor responde?",
     "que horas vocês atendem?", "vocês atendem domingo?"],
)  # fmt: skip
async def test_hours_come_from_the_profile_without_promising_an_instant_reply(
    question: str,
) -> None:
    chat = ProfileChat(PILOT_PROFILE)
    await chat.say("oi")
    result = await chat.say(question)
    assert result.telemetry_intent == "agency_info"
    assert PILOT_PROFILE["business_hours"] in result.text
    assert render.TOUR_HOURS_NOTE in result.text
    assert not re.search(r"imediat|na hora|agora mesmo|em minutos", result.text, re.IGNORECASE)


@pytest.mark.parametrize(
    ("question", "field"),
    [("qual o instagram de vocês?", "instagram"), ("tem instagram?", "instagram"),
     ("qual o e-mail de vocês?", "contact_email"), ("quem são vocês?", "about")],
)  # fmt: skip
async def test_official_channels_and_about_come_from_the_profile(question: str, field: str) -> None:
    chat = ProfileChat(PILOT_PROFILE)
    await chat.say("oi")
    result = await chat.say(question)
    assert result.telemetry_intent == "agency_info"
    assert PILOT_PROFILE[field] in result.text


async def test_missing_channel_is_passed_to_the_team_not_invented() -> None:
    chat = ProfileChat({"business_hours": "Todos os dias, das 9h às 17h"})
    await chat.say("oi")
    result = await chat.say("qual o instagram de vocês?")
    assert result.telemetry_intent == "agency_info"
    assert "Ainda não tenho anotado aqui" in result.text and "a equipe" in result.text
    assert "instagram.com" not in result.text and "@" not in result.text


@pytest.mark.parametrize(
    "text",
    ["que horas sai a trilha?", "Vi vocês no Instagram, que tipo de passeio vocês fazem?",
     "qual o horário da canoagem?", "quero mandar fotos por e-mail depois"],
)  # fmt: skip
def test_tour_questions_are_not_agency_questions(text: str) -> None:
    assert agency_topics(text) == []


def test_fraud_alert_cites_the_official_instagram_only_when_registered() -> None:
    plain = render.tour_fraud_alert({})
    assert plain == render.TOUR_FRAUD_ALERT
    official = render.tour_fraud_alert(PILOT_PROFILE)
    assert PILOT_PROFILE["instagram"] in official
    assert official.endswith(render.CONSULTANT_OFFER)
    assert not re.search(r"\b(verdadeir|falsa|golpe confirmado)", official, re.IGNORECASE)


# --- Perfil: formato e imobiliária intacta ----------------------------------------------------


@pytest.mark.parametrize(
    "raw", ["@kayaecoturismo", "https://instagram.com/kayaecoturismo",
            "https://www.instagram.com/kayaecoturismo/"],
)  # fmt: skip
def test_instagram_is_stored_as_the_official_link(raw: str) -> None:
    profile = InstitutionalProfile(instagram=raw)
    assert profile.instagram == "https://www.instagram.com/kayaecoturismo"


def test_email_is_validated_and_lowercased() -> None:
    assert InstitutionalProfile(contact_email="Kaya@Gmail.com").contact_email == "kaya@gmail.com"


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [("instagram", "http://evil.test/x", INSTAGRAM_ERROR),
     ("instagram", "javascript:alert(1)", INSTAGRAM_ERROR),
     ("contact_email", "sem-arroba", EMAIL_ERROR)],
)  # fmt: skip
def test_invalid_channels_are_refused_with_a_clear_message(
    field: str, value: str, message: str
) -> None:
    with pytest.raises(ValidationError) as caught:
        InstitutionalProfile.model_validate({field: value})
    assert profile_error(caught.value.errors()) == f"Não salvei. {message}"


def test_pilot_profile_is_valid_and_complete() -> None:
    stored = InstitutionalProfile.model_validate(PILOT_PROFILE).stored()
    assert stored == PILOT_PROFILE
    assert "explorar para conhecer e conhecer para cuidar" in PILOT_PROFILE["about"]


def test_new_optional_topics_do_not_change_real_estate_answers() -> None:
    profile = {"office_address": "Rua A, 1", "business_hours": "9h às 18h"}
    lines, missing = institutional_lines(profile, {}, "endereço e horário")
    assert lines and not missing
    _, missing = institutional_lines({}, {}, "qual o instagram e o e-mail?")
    assert missing == []
