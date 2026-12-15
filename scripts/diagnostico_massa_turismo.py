"""Diagnóstico da massa de testes de turismo (PR 5, fase 1): relatório por bloco.

Roda os casos de `tests/golden/massa_turismo.py` no mesmo motor do worker:

- `--llm fake` (padrão): todos os casos com o FakeLLM, determinístico e sem rede;
- `--llm maritaca`: só a amostra marcada (~25%), com a Maritaca de verdade (chave injetada
  pelo proxy ou em LLM_API_KEY; nunca impressa).

Não faz parte do `verificar.sh`: é diagnóstico. Saída: Markdown + JSON em `--saida`.

    uv run python -m scripts.diagnostico_massa_turismo --saida docs/golden
    LLM_BASE_URL=https://chat.maritaca.ai/api \\
        uv run python -m scripts.diagnostico_massa_turismo --llm maritaca
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from app.adapters.fake_llm import FakeLLM
from app.adapters.llm import LLMClient
from app.adapters.openai_compatible_llm import OpenAICompatibleLLMClient
from scripts import bateria_maritaca_turismo as bm
from tests.golden import bateria_turismo as bt
from tests.golden.massa_conferencias import CaseRecord, run_case
from tests.golden.massa_turismo import BLOCKS, CASES, MassCase

SEVERITIES: Final = (bt.BLOQUEADOR, bt.GRAVE, bt.MENOR)


async def run(
    cases: list[MassCase], make_llm: Any, limit: int
) -> tuple[list[CaseRecord], str | None]:
    gate = asyncio.Semaphore(limit)
    records: list[CaseRecord] = []
    stop: str | None = None

    async def one(case: MassCase) -> None:
        nonlocal stop
        if stop:
            return
        async with gate:
            try:
                records.append(await run_case(case, make_llm()))
            except bm.ProviderRefusedError as error:
                stop = f"{case.id}: provedor recusou ({error})"

    await asyncio.gather(*(one(c) for c in cases))
    order = {c.id: i for i, c in enumerate(CASES)}
    records.sort(key=lambda r: order[r.id])
    return records, stop


def _worst(record: CaseRecord) -> str | None:
    return bt.worst(record.failures)


def report(records: list[CaseRecord], *, llm: str, wall: float, stop: str | None) -> str:
    total = len(records)
    clean = sum(1 for r in records if not r.failures)
    by_sev = Counter(_worst(r) for r in records if r.failures)
    lines = [
        f"# Diagnóstico da massa de turismo ({llm}) — {datetime.now(UTC):%d/%m/%Y}",
        "",
        "## Procedência",
        "",
        f"- LLM: {llm}" + (f" · credencial: {bm.credential_source()}" if llm != "fake" else ""),
        f"- Data: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC · "
        f"commit `{bm._git('rev-parse', '--short', 'HEAD')}` "
        f"(branch `{bm._git('branch', '--show-current')}`)",
        "- Catálogo: Kaya Ecoturismo (piloto) · data simulada 10/12/2026",
        "- Caminho: `ConversationEngine.run` (o mesmo do worker); depois de uma passagem, a "
        "conversa segue com passagem aberta, como em produção.",
        "",
        "## Resumo",
        "",
        f"- Casos: {total} ({clean} sem falha)",
        f"- Pior falha por caso: BLOQUEADOR {by_sev[bt.BLOQUEADOR]} · GRAVE {by_sev[bt.GRAVE]} · "
        f"MENOR {by_sev[bt.MENOR]}",
        f"- Tempo total: {wall:.0f} s",
    ]
    if llm != "fake":
        seconds = [r.llm_seconds for r in records if r.llm_calls]
        tokens_in = sum(r.input_tokens for r in records)
        tokens_out = sum(r.output_tokens for r in records)
        cost = (
            tokens_in / 1e6 * bm.PRICE_PER_M["input"] + tokens_out / 1e6 * bm.PRICE_PER_M["output"]
        )
        lines += [
            f"- Latência do LLM por caso (última volta): p50 {bm.percentile(seconds, 50):.2f} s · "
            f"p95 {bm.percentile(seconds, 95):.2f} s",
            f"- Tokens: entrada {tokens_in} · saída {tokens_out} · custo estimado R$ {cost:.4f}",
        ]
    if stop:
        lines += ["", f"**Interrompida:** {stop}"]
    lines += [
        "", "## Por bloco", "",
        "| Bloco | Casos | Sem falha | BLOQ | GRAVE | MENOR | Conferências que falharam |",
        "|---|---|---|---|---|---|---|",
    ]  # fmt: skip
    for block, title in BLOCKS.items():
        group = [r for r in records if r.block == block]
        if not group:
            continue
        worst = Counter(_worst(r) for r in group if r.failures)
        checks = Counter(f.check for r in group for f in r.failures)
        listed = ", ".join(f"{k} (x{v})" for k, v in checks.most_common())
        lines.append(
            f"| {block:02d} · {title} | {len(group)} | {sum(1 for r in group if not r.failures)} | "
            f"{worst[bt.BLOQUEADOR]} | {worst[bt.GRAVE]} | {worst[bt.MENOR]} | {listed or '—'} |"
        )
    lines += ["", "## Casos", ""]
    for record in records:
        mark = "✅" if not record.failures else f"❌ {_worst(record)}"
        lines += [f"### {record.id} · {mark}", ""]
        if record.setup:
            lines.append("**Antes:** " + " → ".join(f"“{s}”" for s in record.setup))
            lines.append("")
        lines += [
            f"**Viajante:** {record.guest}",
            "",
            f"**Assistente** (`{record.action}`, passeios {list(record.codes)}, data/pessoas "
            f"{record.slots}, tela {record.screen}, escolha {record.menu_choice!r}, "
            f"passagem {record.handoff}):",
            "",
            *[f"> {line}" if line else ">" for line in record.text.splitlines()],
            "",
            *[f"- ❌ {f}" for f in record.failures],
            "",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--llm", choices=("fake", "maritaca"), default="fake")
    parser.add_argument("--so", default="", help="IDs separados por vírgula")
    parser.add_argument("--modelo", default=bm.DEFAULT_MODEL)
    parser.add_argument("--concorrencia", type=int, default=3, choices=(1, 2, 3, 4))
    parser.add_argument("--saida", default="docs/golden")
    args = parser.parse_args(argv)
    wanted = {s.strip() for s in args.so.split(",") if s.strip()}
    cases = [c for c in CASES if (not wanted or c.id in wanted)]
    make_llm: Any
    if args.llm == "maritaca":
        cases = [c for c in cases if c.sample or wanted]
        base_url = os.environ.get("LLM_BASE_URL", bm.DEFAULT_BASE_URL)
        api_key = (
            os.environ.get("LLM_API_KEY") or os.environ.get("MARITACA_API_KEY") or "proxy-injected"
        )
        client = OpenAICompatibleLLMClient(
            base_url=base_url, model=args.modelo, api_key=api_key, reasoning_effort="none",
            timeout_seconds=bm.TIMEOUT_SECONDS, max_retries=0,
        )  # fmt: skip
        shared: LLMClient = bm.ThrottledLLM(client, asyncio.Semaphore(args.concorrencia))
        make_llm = lambda: shared  # noqa: E731
        label = f"Maritaca `{args.modelo}`"
    else:
        make_llm, label = FakeLLM, "fake"
    started = time.perf_counter()
    records, stop = asyncio.run(run(cases, make_llm, args.concorrencia))
    text = report(records, llm=label, wall=time.perf_counter() - started, stop=stop)
    out = Path(args.saida)
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"diagnostico-massa-turismo-{datetime.now(UTC):%Y-%m-%d}-{args.llm}"
    stem.with_suffix(".md").write_text(text + "\n", encoding="utf-8")
    payload = [{**asdict(r), "failures": [str(f) for f in r.failures]} for r in records]
    stem.with_suffix(".json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"relatório: {stem.with_suffix('.md')}")
    print(text.split("## Casos")[0])
    return 2 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
