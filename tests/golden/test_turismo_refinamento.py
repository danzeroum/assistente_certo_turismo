"""'Outros passeios' até o catálogo acabar (D114, R3), no motor com o catálogo da Kaya.

Cada "outros" mostra só passeios fora da janela dos já mostrados (`presented_listings`, os 6
mais recentes, a mesma do fluxo de imóveis), sem repetir a lista nem perder data e pessoas;
quando nada sobra, a resposta diz isso e oferece o consultor.
"""

from __future__ import annotations

from app.adapters.fake_llm import FakeLLM
from app.domain import render
from tests.golden import bateria_turismo as bt


async def test_others_until_the_catalog_runs_out() -> None:
    more = bt._s("quero saber de outros passeios", keep_slots=True)
    scenario = bt.Scenario("outros", "R3", "outros até acabar", (bt._s(bt.SEARCH_20_4),
                                                                   more, more, more))  # fmt: skip
    records = await bt.run_scenario(scenario, FakeLLM())
    assert [f for r in records for f in r.failures] == []
    seen = [code for r in records[:3] for code in r.codes]
    assert len(seen) == len(set(seen)) == 7  # os 7 passeios da Kaya, nenhum repetido
    # na 4ª volta só volta o mais antigo, que saiu da janela de 6
    assert records[3].codes == (records[0].codes[-1],)
    assert records[3].slots == records[0].slots  # data e pessoas seguem


async def test_nothing_left_says_so_and_offers_the_consultant() -> None:
    steps = (bt._s(bt.SEARCH_20_4), bt._s("só os leves"), bt._s("quero outros passeios fáceis"))
    records = await bt.run_scenario(bt.Scenario("faceis", "R3", "fáceis até acabar", steps),
                                    FakeLLM())  # fmt: skip
    shown = {c for r in records[:2] for c in r.codes}
    assert {"KAYA01", "KAYA02", "KAYA05"} <= shown
    assert records[2].codes == ("KAYA03",)  # o único fácil ainda não mostrado
    more = bt.Scenario("fim", "R3", "fim", (*steps, bt._s("e outros fáceis?")))
    last = (await bt.run_scenario(more, FakeLLM()))[-1]
    assert last.codes == ()
    assert render.TOUR_NO_EASY in last.text


async def test_other_category_without_tours_says_no_results_not_none_left() -> None:
    """ "Outros de barco" numa agência sem barco: a resposta de sempre (mude o tipo), nunca
    "não há outros passeios", que seria falso (há passeios de outros tipos)."""
    steps = (bt._s(bt.CANOE_20_2), bt._s("prefiro outros passeios de barco"))
    records = await bt.run_scenario(bt.Scenario("barco", "R3", "barco", steps), FakeLLM())
    assert records[1].text == render.TOUR_NO_RESULTS
