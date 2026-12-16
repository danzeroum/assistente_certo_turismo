"""PR 6 (D125): textos de turismo humanizados, ícones funcionais e nota única.

- Lista enxuta (nome em negrito, duração e valor por pessoa, agrupada por nível com ícone) e
  sem o código do passeio; ficha rica com "Sobre a experiência", bloco com ícones, nota única
  em itálico e `Ref.: KAYA##` discreto no rodapé.
- No máximo um emoji relacional por mensagem, só em saudação, fechamento de vitrine ou
  passagem; nunca em saúde/perfil físico, clima, cancelamento, privacidade ou fraude.
- Emoji sozinho (ou depois de uma lista) não abre passagem nem muda o pedido.
"""

from __future__ import annotations

import re
from dataclasses import replace

import pytest

from app.domain import render, tour_menu, tour_style
from app.domain.catalog import TourLevel
from app.domain.tour_topics import TourTopic, answer
from app.importer.pilot_kaya import build_pilot_catalog
from tests.unit.domain.test_tour_phase2a import Chat

KAYA = {p.code: p for p in build_pilot_catalog().properties}
_CODE = re.compile(r"\bKAYA\d{2}\b")
_RELATIONAL = re.compile("|".join(tour_style.RELATIONAL_EMOJIS))
_CLAIMS = re.compile(r"\b(confirmad[ao]s?|garantid[ao]s?|reservad[ao]s?)\b", re.IGNORECASE)


def relational(text: str) -> int:
    return len(_RELATIONAL.findall(text))


# --- Ficha rica -------------------------------------------------------------------------------


def test_detail_has_story_icons_single_note_and_discreet_reference() -> None:
    card = render.render_tour_detail(KAYA["KAYA05"], prices=True)
    first_line = card.splitlines()[0]
    assert first_line == "*Canoagem no Rio Jaguareguava*"
    assert "*Sobre a experiência*" in card
    assert KAYA["KAYA05"].public_notes and KAYA["KAYA05"].public_notes in card
    for icon in ("📊 Nível: Fácil", "📏 Percurso: 6 km", "⏳ Duração: 3 horas",
                 "💰 Valor: R$ 120,00 por pessoa", "✅ Incluso: Colete"):  # fmt: skip
        assert icon in card, icon
    assert card.count(tour_style.TOUR_NOTE) == 1
    assert card.endswith("Ref.: KAYA05")
    assert _CODE.findall(card) == ["KAYA05"]
    assert "Requisitos:" not in card and "Destaques:" not in card
    assert relational(card) == 0 and not _CLAIMS.search(card)


def test_detail_story_comes_from_the_catalog_and_falls_back_gracefully() -> None:
    bare = replace(KAYA["KAYA02"], public_notes=None, highlights=None)
    card = render.render_tour_detail(bare, prices=True)
    assert "Sobre a experiência" not in card
    assert card.endswith("Ref.: KAYA02")
    only_highlights = replace(KAYA["KAYA02"], public_notes=None)
    card = render.render_tour_detail(only_highlights, prices=True)
    assert f"*Sobre a experiência*\n{only_highlights.highlights}" in card


def test_requirements_without_a_distance_are_not_called_percurso() -> None:
    tour = replace(KAYA["KAYA02"], requirements="A partir de 14 anos")
    card = render.render_tour_detail(tour, prices=True)
    assert "📏" not in card and "Bom saber: A partir de 14 anos" in card


def test_meeting_point_uses_its_icon() -> None:
    tour = replace(KAYA["KAYA02"], meeting_point="Receptivo da agência")
    assert "📍 Ponto de encontro: Receptivo da agência" in render.render_tour_detail(
        tour, prices=True
    )


def test_detail_without_unit_price_hides_the_value_line() -> None:
    assert "💰" not in render.render_tour_detail(KAYA["KAYA05"], prices=False)


# --- Listas -----------------------------------------------------------------------------------


def test_level_icons_are_the_closed_map() -> None:
    assert tour_style.LEVEL_ICONS == {
        TourLevel.FACIL: "🟢", TourLevel.FACIL_MODERADO: "🟡",
        TourLevel.INTERMEDIARIO_DIFICIL: "🟠",
    }  # fmt: skip
    assert tour_style.level_heading(TourLevel.MODERADO) == "*Moderado*"


def test_catalog_screen_is_lean_grouped_by_level_and_has_no_codes() -> None:
    menu = tour_menu.catalog_screen(list(KAYA.values()), only_easy=False, prices=True)
    assert not _CODE.search(menu.text)
    assert "🟢 *Fácil*" in menu.text and "🟡 *Fácil a moderado*" in menu.text
    assert "🟠 *Intermediário a difícil*" in menu.text
    assert "1. *Trilha d'Água* · 4 a 5 horas · R$ 110,00 por pessoa" in menu.text
    assert relational(menu.text) == 0
    assert [o.value for o in menu.options if o.value.startswith("KAYA")] == [
        "KAYA02", "KAYA03", "KAYA05", "KAYA01", "KAYA04", "KAYA06", "KAYA07",
    ]  # fmt: skip


def test_topic_lists_drop_the_code_and_the_agency_jargon() -> None:
    tours = list(KAYA.values())
    for topic in (TourTopic.TIPOS, TourTopic.MAIS_LEVE, TourTopic.POR_NIVEL):
        reply = answer(topic, tours, prices=True)
        assert not _CODE.search(reply.text), topic
        assert reply.codes, topic  # a auditoria continua sabendo quais passeios saíram
        assert "Pelo nível informado pela agência" not in reply.text


async def test_search_results_carry_one_note_and_no_codes() -> None:
    reply = await Chat().say("Quero um passeio dia 20/12 para 4 pessoas")
    assert reply.tours is not None and len(reply.tours.offers) > 1
    assert reply.text.count(tour_style.TOUR_NOTE) == 1
    assert "Sujeito à confirmação" not in reply.text
    assert not _CODE.search(reply.text)
    assert "4 pessoas: R$ 320,00" in reply.text  # D118: o total do grupo segue igual


# --- Tom: abertura, opção inválida e passagem --------------------------------------------------


async def test_first_turn_is_warm_with_discreet_privacy_and_clean_menu() -> None:
    reply = await Chat().say("Oi")
    assert reply.text.startswith("Olá! 🌿 Sou Lia, assistente virtual da Kaya.")
    assert "Aviso de privacidade: https://x/p" in reply.text
    assert "1. Ver todos os passeios" in reply.text
    assert relational(reply.text) == 1


async def test_invalid_choice_is_cordial() -> None:
    chat = Chat()
    await chat.say("Oi")
    reply = await chat.say("7")
    assert reply.text.startswith("Acho que não peguei sua escolha!")
    assert "1. Ver todos os passeios" in reply.text


async def test_booking_handoff_is_warm_and_names_the_agency() -> None:
    chat = Chat()
    for text in ("Oi", "1", "3"):
        await chat.say(text)
    reply = await chat.say("2")
    assert reply.handoff is not None
    assert reply.text.startswith(
        "Boa escolha! 🎉 Já deixei tudo anotado aqui e passei para a equipe da Kaya continuar "
        "com você por aqui."
    )
    assert relational(reply.text) == 1 and not _CLAIMS.search(reply.text)


async def test_plain_handoff_has_no_party_emoji() -> None:
    reply = await Chat().say("Quero falar com um atendente")
    assert reply.handoff is not None
    assert "equipe da Kaya" in reply.text and relational(reply.text) <= 1
    assert "🎉" not in reply.text


@pytest.mark.parametrize(
    "text",
    [
        "Minha mãe tem 70 anos, qual o mais leve?",
        "E se chover?",
        "Tenho problema no joelho, qual passeio é plano?",
        "Qual a política de cancelamento?",
        "Esse link de promoção da Kaya é verdadeiro?",
        "Me passa o telefone do guia",
    ],
)
async def test_sensitive_subjects_never_get_a_relational_emoji(text: str) -> None:
    reply = await Chat().say(text)
    assert relational(reply.text) == 0, reply.text


async def test_no_message_in_a_long_flow_has_more_than_one_relational_emoji() -> None:
    chat = Chat()
    for text in ("Oi", "1", "5", "3", "2", "obrigado"):
        reply = await chat.say(text)
        assert relational(reply.text) <= 1, reply.text


# --- Emoji sozinho não é escolha nem pedido -----------------------------------------------------


@pytest.mark.parametrize("emoji", ["👍", "😊", "🎉🎉", "🌿", "❤️", "🙏 👍"])
async def test_emoji_alone_after_a_list_opens_no_handoff_and_keeps_the_request(
    emoji: str,
) -> None:
    chat = Chat()
    await chat.say("Quero fazer canoagem dia 20/12 para 2 pessoas")
    before = chat.state
    reply = await chat.say(emoji)
    assert reply.handoff is None
    assert reply.state.slots == before.slots
    assert reply.state.active_listing_code == before.active_listing_code


@pytest.mark.parametrize("emoji", ["👍", "🎉", "😊😊"])
async def test_emoji_alone_on_a_cold_start_opens_no_handoff(emoji: str) -> None:
    reply = await Chat().say(emoji)
    assert reply.handoff is None
    assert reply.state.slots.guests is None and reply.state.slots.check_in is None


@pytest.mark.parametrize("emoji", ["👍", "🎉"])
async def test_emoji_alone_after_the_catalog_screen_is_not_a_choice(emoji: str) -> None:
    chat = Chat()
    for text in ("Oi", "1"):
        await chat.say(text)
    before = chat.state
    reply = await chat.say(emoji)
    assert reply.handoff is None and reply.menu_choice is None
    assert reply.state.slots == before.slots and reply.state.active_listing_code is None
