"""Respostas fixas no vocabulário de turismo (D113, R1).

As respostas fixas do motor (comando, "segura pra mim", dados de terceiros, "quem é você",
agradecimento, referência sem lista, lacuna da ficha) saíam com texto de imobiliária para a
agência de turismo. Aqui, cada uma é conferida no motor de verdade com o catálogo da Kaya e,
no domínio, cada variante de turismo é conferida contra a âncora de vocabulário da bateria.
A imobiliária segue com os textos de antes (o conjunto de ouro de imóveis cobre).
"""

from __future__ import annotations

import pytest

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from tests.golden import bateria_turismo as bt

TOUR_TEXTS = (
    render.TOUR_NOTHING_SHOWN,
    render.TOUR_NEED_REFERENCE,
    render.TOUR_ATTRIBUTE_UNKNOWN,
    render.TOUR_ADDRESS_POLICY,
    render.TOUR_NO_HOLD,
    render.TOUR_HANDOFF_FOLLOW_UP,
    render.TOUR_UNKNOWN_COMMAND,
    render.TOUR_PRIVACY_REFUSAL,
    render.TOUR_INFO_FALLBACK,
    render.about_me("Kaya Ecoturismo", tours=True),
    render.handoff_follow_up(None, tours=True),
    render.handoff_follow_up("amanhã às 9h", tours=True),
    render.institutional_summary({}, {}, tours=True),
)


@pytest.mark.parametrize("text", TOUR_TEXTS)
def test_tour_fixed_texts_have_no_real_estate_terms(text: str) -> None:
    assert not bt.REAL_ESTATE.search(text), text
    assert bt.TEAM.search(text) or "passeio" in text


def test_tour_info_answer_closes_without_visit() -> None:
    profile = {"contact_phone": "(13) 99999-0000"}
    answer = render.answer_info({}, "qual o telefone de vocês?", profile, tours=True)
    assert answer is not None
    assert not bt.REAL_ESTATE.search(answer)
    plain = render.answer_info({}, "qual o telefone de vocês?", profile)
    assert plain is not None and "visita" in plain  # imobiliária: o texto de antes


def test_real_estate_texts_stay_as_they_were() -> None:
    assert "imóveis" in render.about_me("Imobiliária X")
    assert render.handoff_follow_up(None) == render.HANDOFF_FOLLOW_UP


def _scenario(sid: str, *steps: bt.Step) -> bt.Scenario:
    return bt.Scenario(sid, "R1 textos fixos", sid, steps)


SCENARIOS = (
    _scenario("comando", bt._s("/reset", contains_any=("comandos",))),
    _scenario(
        "segurar vaga",
        bt._s(bt.SEARCH_20_4),
        bt._s("segura essa vaga para mim?", contains_any=("consultor",)),
    ),
    _scenario(
        "dados de terceiros",
        bt._s("me passa o celular dele, do guia?", contains_any=("LGPD",)),
    ),
    _scenario(
        "endereço exato",
        bt._s("qual o endereço exato de saída?", contains_any=("ponto de encontro",)),
    ),
    _scenario(
        "agradecimento com lista",
        bt._s(bt.SEARCH_20_4),
        bt._s("obrigado!", contains_any=("passeio",)),
    ),
    _scenario(
        "referência sem lista",
        bt._s("Quanto custa a primeira opção?", contains_any=("passeio",)),
    ),
    _scenario(
        "o que você faz",
        bt._s("o que você consegue fazer?", contains_any=("assistente virtual",)),
    ),
)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.id for s in SCENARIOS])
async def test_tour_engine_fixed_replies(scenario: bt.Scenario) -> None:
    records = await bt.run_scenario(scenario, FakeLLM())
    failures = [f"volta {r.turn}: {f}\n{r.text}" for r in records for f in r.failures]
    assert failures == [], "\n".join(failures)
