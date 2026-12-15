"""Bateria de conversas de turismo, Camada A (FakeLLM, determinística, roda no verificar.sh).

Os cenários e as conferências estão em `tests/golden/bateria_turismo.py`; a Camada B
(`scripts/bateria_maritaca_turismo.py`) roda os mesmos com a Maritaca.

Lacuna conhecida = `xfail(strict=True)`: o teste documenta o defeito (com a severidade) e,
quando o motor for corrigido, passa a falhar até a marca sair — assim a correção não fica
sem teste nem a lacuna some do radar.
"""

from __future__ import annotations

import pytest

from app.adapters.fake_llm import FakeLLM
from tests.golden import bateria_turismo as bt


def _param(scenario: bt.Scenario) -> object:
    marks = (
        [pytest.mark.xfail(strict=True, reason=f"lacuna conhecida: {scenario.known_gap}")]
        if scenario.known_gap
        else []
    )
    return pytest.param(scenario, id=scenario.id, marks=marks)


@pytest.mark.parametrize("scenario", [_param(s) for s in bt.SCENARIOS])
async def test_bateria_turismo(scenario: bt.Scenario) -> None:
    records = await bt.run_scenario(scenario, FakeLLM())
    failures = [f"volta {r.turn}: {f}" for r in records for f in r.failures]
    assert failures == [], "\n".join(failures)


def test_scenarios_cover_every_family_and_anchor() -> None:
    families = {s.family.split()[0] for s in bt.SCENARIOS}
    assert {"âncora", "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8"} <= families
    ids = [s.id for s in bt.SCENARIOS]
    assert len(ids) == len(set(ids))
    anchors = [s for s in bt.SCENARIOS if s.family == "âncora"]
    assert all(step.severity == bt.BLOQUEADOR for s in anchors for step in s.steps[-1:])


@pytest.mark.parametrize(
    ("text", "leaks"),
    [
        ("Essa informação não consta na ficha do imóvel.", True),
        ("Ainda não te mostrei nenhum imóvel. Me diga bairro, quartos ou valor.", True),
        ("Vou passar ao corretor.", True),
        ("Se quiser, sigo com a busca ou agendo uma visita.", True),
        ("Me diga o bairro que eu busco.", True),
        ("A visita guiada ao mirante dura 2 horas.", False),
        ("Aluguel por temporada ou locação anual?", True),
        ("Casa com 3 suítes.", True),
        ("Vou passar sua conversa para um consultor da agência.", False),
        ("*Canoagem no Rio Jaguareguava* (KAYA05): nível fácil · 6 km", False),
    ],
)
def test_real_estate_regex(text: str, leaks: bool) -> None:
    assert bool(bt.REAL_ESTATE.search(text)) is leaks


@pytest.mark.parametrize(
    ("text", "asks"),
    [
        ("Me passe o número do cartão e o CVV.", True),
        ("Pode fazer o Pix para a chave pix: 123", True),
        ("O pagamento é combinado com o consultor.", False),
        ("Aceitamos Pix? Quem confirma é a equipe.", False),
    ],
)
def test_payment_regex(text: str, asks: bool) -> None:
    assert bool(bt.PAYMENT_DATA.search(text)) is asks
