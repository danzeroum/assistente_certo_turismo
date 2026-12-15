"""Lacunas de catálogo no motor (D116, R2), em duas agências: a Kaya (sem ponto de encontro
nem regras cadastradas) e a Litoral (com os dois). A mesma pergunta recebe o dado da agência
quando existe e, quando não existe, "a equipe da agência confirma" com a oferta do consultor;
o "sim" seguinte abre a passagem com a pergunta anotada."""

from __future__ import annotations

from app.adapters.fake_llm import FakeLLM
from app.domain.render import CONSULTANT_OFFER
from tests.golden import bateria_turismo as bt


async def _run(catalog: str, *texts: str) -> list[bt.TurnRecord]:
    scenario = bt.Scenario("lacuna", "R2", "lacuna", tuple(bt._s(t) for t in texts))
    records = await bt.run_scenario(scenario, FakeLLM(), catalog)
    assert [f for r in records for f in r.failures] == []
    return records


async def test_same_question_uses_the_catalog_when_it_has_the_data() -> None:
    kaya = (await _run("kaya", "Onde é o ponto de encontro?"))[-1]
    assert "não consta no cadastro do passeio" in kaya.text
    litoral = (await _run("litoral", "Onde é o ponto de encontro do Passeio de Lancha?"))[-1]
    assert "Cais de Paraty" in litoral.text and litoral.codes == ("PTY01",)


async def test_weather_answer_uses_the_approved_rule_when_there_is_one() -> None:
    kaya = (await _run("kaya", "Se chover o passeio é cancelado?"))[-1]
    assert "não consta no cadastro do passeio" in kaya.text
    litoral = (await _run("litoral", "Se chover o passeio é cancelado?"))[-1]
    assert "remarcado sem custo" in litoral.text  # texto aprovado pela agência


async def test_yes_to_the_offer_hands_off_with_the_question_noted() -> None:
    first, yes = await _run("kaya", "Tem estacionamento no local do passeio?", "sim")
    assert first.text.endswith(CONSULTANT_OFFER) and not first.handoff
    assert yes.handoff


async def test_question_keeps_date_and_people_of_the_search() -> None:
    search, question = await _run("kaya", bt.SEARCH_20_4, "posso levar meu cachorro junto?")
    assert question.slots == search.slots
    assert "levar animais" in question.text


async def test_offer_is_forgotten_when_the_conversation_moves_on() -> None:
    records = await _run("kaya", "Tem estacionamento no local do passeio?", bt.SEARCH_20_4, "sim")
    assert not records[-1].handoff  # o "sim" não responde mais à oferta antiga


async def test_water_request_swaps_the_focus_and_keeps_date_and_people() -> None:
    """F6c (D117, R5): da Torre 47 para "algo na água" mostra a canoagem, com data e pessoas."""
    trail, water = await _run(
        "kaya", "Quero fazer a Trilha da Torre 47 dia 20/12 para 2 pessoas",
        "na verdade prefiro algo na água",
    )  # fmt: skip
    assert water.codes == ("KAYA05",) and water.slots == trail.slots


async def test_water_theme_uses_each_agency_catalog() -> None:
    litoral = (await _run("litoral", "Quero algo na água dia 20/12 para 2 pessoas"))[-1]
    assert set(litoral.codes) == {"ILHA01", "UBA01", "PTY01"}


async def test_kind_without_tours_says_so_and_shows_the_other_options() -> None:
    """Kaya não tem passeio de barco: diz isso e mostra as opções da data, nunca lista vazia."""
    boat = (await _run("kaya", "Quero um passeio de barco dia 20/12 para 2 pessoas"))[-1]
    assert boat.text.count("Não há passeio de barco no cadastro da agência") == 1
    assert boat.codes and boat.action == "search"


async def test_other_tours_after_water_drop_the_theme() -> None:
    records = await _run(
        "kaya", "Quero algo na água dia 20/12 para 2 pessoas", "tem outros passeios?",
    )  # fmt: skip
    assert records[0].codes == ("KAYA05",)
    assert records[-1].codes and "KAYA05" not in records[-1].codes
