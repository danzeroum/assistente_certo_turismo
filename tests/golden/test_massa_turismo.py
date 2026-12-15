"""Travas permanentes da massa de turismo (Kaya).

A massa inteira roda à parte, em `scripts.diagnostico_massa_turismo` (diagnóstico, não
portão de CI). Aqui ficam só as travas determinísticas: o catálogo de casos é coerente,
a amostra da Maritaca tem o tamanho combinado e as conferências de conta e de
resposta-coringa pegam o que precisam pegar.
"""

from __future__ import annotations

from collections import Counter

from tests.golden.massa_conferencias import _FALLBACK, math_failures
from tests.golden.massa_turismo import BLOCKS, CASES


def test_case_ids_are_unique_and_blocks_known() -> None:
    ids = Counter(case.id for case in CASES)
    assert [case_id for case_id, n in ids.items() if n > 1] == []
    assert {case.block for case in CASES} == set(BLOCKS)


def test_case_id_matches_its_block() -> None:
    for case in CASES:
        assert case.id.startswith(f"tur-b{case.block:02d}-"), case.id


def test_maritaca_sample_is_a_fifth_to_a_quarter_and_covers_priority_blocks() -> None:
    sample = [case for case in CASES if case.sample]
    assert 0.20 <= len(sample) / len(CASES) <= 0.25
    assert {3, 5, 11, 12, 13, 15} <= {case.block for case in sample}


def test_math_check_accepts_exact_total_and_flags_wrong_one() -> None:
    right = "Valor: R$ 90,00 por pessoa · 4 pessoas: R$ 360,00"
    wrong = "Valor: R$ 90,00 por pessoa · 4 pessoas: R$ 350,00"
    assert math_failures(right) == []
    assert [f.severity for f in math_failures(wrong)] == ["BLOQUEADOR"]


def test_math_check_handles_thousands_separator() -> None:
    assert math_failures("Valor: R$ 135,00 por pessoa · 15 pessoas: R$ 2.025,00") == []


def test_fallback_pattern_matches_both_generic_replies() -> None:
    assert _FALLBACK.search("Ainda não te mostrei nenhum passeio nesta conversa.")
    assert _FALLBACK.search("Não localizei essa referência na conversa atual")
    assert not _FALLBACK.search("Estes são os passeios que temos hoje:")
