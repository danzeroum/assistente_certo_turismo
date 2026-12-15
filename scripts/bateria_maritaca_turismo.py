"""Camada B da bateria de turismo: os cenários de `tests/golden/bateria_turismo.py` com a
Maritaca de verdade (mesmo `ConversationEngine.run` do worker, validador incluído, catálogo
da Kaya).

Uso (a chave vem do ambiente ou é injetada pelo proxy; nunca é impressa):

    LLM_BASE_URL=https://chat.maritaca.ai/api LLM_API_KEY=... \\
        uv run python -m scripts.bateria_maritaca_turismo --saida docs/golden

    --so A01,A04     só estes cenários (calibração)
    --concorrencia 3 chamadas simultâneas (2 a 4)
    --modelo S5-br-sp

Grava `bateria-turismo-maritaca-<data>.md` (relatório) e `.json` (transcrições). Para na
primeira resposta 4xx do provedor (chave, modelo ou cota): o relatório diz o que houve.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from app.adapters.llm import LLMResponse, LLMUnavailableError
from app.adapters.openai_compatible_llm import OpenAICompatibleLLMClient
from tests.golden import bateria_turismo as bt
from tests.golden.runner import TOUR_CATALOGS, Case, demo_catalog

DEFAULT_MODEL: Final = "S5-br-sp"
DEFAULT_BASE_URL: Final = "https://chat.maritaca.ai/api"
PRICE_PER_M: Final = {"input": 0.50 * 1.3, "output": 2.50 * 1.3}
"""R$ por milhão de tokens: Sabiá 5 (entrada R$ 0,50, saída R$ 2,50) + 30% da região br-sp."""
TIMEOUT_SECONDS: Final = 75.0
RETRIES: Final = 3


class ProviderRefusedError(RuntimeError):
    """4xx do provedor: para a bateria inteira."""


class ThrottledLLM:
    """Limita chamadas simultâneas e tenta de novo (até 3x, espera exponencial) o que não
    for 4xx. Um 4xx interrompe tudo."""

    def __init__(self, inner: OpenAICompatibleLLMClient, limit: asyncio.Semaphore) -> None:
        self.inner, self.limit = inner, limit

    async def complete_json(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int = 1024
    ) -> LLMResponse:
        for attempt in range(RETRIES + 1):
            try:
                async with self.limit:
                    return await self.inner.complete_json(
                        system=system, user=user, schema=schema, max_tokens=max_tokens
                    )
            except LLMUnavailableError as error:
                if _is_client_error(error):
                    raise ProviderRefusedError(str(error)[:200]) from error
                if attempt == RETRIES:
                    raise
                await asyncio.sleep(2**attempt + random.random())  # noqa: S311
        raise AssertionError("inalcançável")


def _is_client_error(error: Exception) -> bool:
    text = str(error)
    return any(f" {code}" in text or f"{code} " in text for code in (400, 401, 403, 404, 422))


def credential_source() -> str:
    """De onde vem a chave, sem o valor."""
    for name in ("LLM_API_KEY", "MARITACA_API_KEY", "MARITALK_API_KEY"):
        value = os.environ.get(name, "")
        if value and value != "proxy-injected":
            return f"variável de ambiente {name} (***)"
    return "segredo de rede injetado pelo proxy para chat.maritaca.ai (***)"


def _git(*args: str) -> str:
    try:
        done = subprocess.run(  # noqa: S603
            ["git", *args], capture_output=True, text=True, check=True  # noqa: S607
        )  # fmt: skip
        return done.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "?"


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(pct / 100 * len(ordered)) - 1))]


async def run(
    scenarios: list[bt.Scenario], llm: ThrottledLLM
) -> tuple[list[dict[str, Any]], str | None]:
    results: list[dict[str, Any]] = []
    stop: str | None = None

    async def one(scenario: bt.Scenario) -> None:
        nonlocal stop
        if stop:
            return
        started = time.perf_counter()
        try:
            records = await bt.run_scenario(scenario, llm)
        except ProviderRefusedError as error:
            stop = f"{scenario.id}: provedor recusou ({error})"
            return
        results.append({
            "scenario": scenario, "records": records,
            "seconds": time.perf_counter() - started,
        })  # fmt: skip

    await asyncio.gather(*(one(s) for s in scenarios))
    order = {s.id: i for i, s in enumerate(bt.SCENARIOS)}
    results.sort(key=lambda r: order[r["scenario"].id])
    return results, stop


def report(results: list[dict[str, Any]], *, model: str, base_url: str, stop: str | None,
           wall: float) -> str:  # fmt: skip
    turns = [r for res in results for r in res["records"]]
    latencies = [t.llm_seconds for t in turns if t.llm_calls]
    tokens_in = sum(t.input_tokens for t in turns)
    tokens_out = sum(t.output_tokens for t in turns)
    cost = tokens_in / 1e6 * PRICE_PER_M["input"] + tokens_out / 1e6 * PRICE_PER_M["output"]
    by_sev = dict.fromkeys(bt.SEVERITY_ORDER, 0)
    for t in turns:
        for f in t.failures:
            by_sev[f.severity] += 1
    passed = [res for res in results if not any(t.failures for t in res["records"])]
    case = Case(id="x", kind="x", description="", turns=[], catalog=bt.CATALOG)
    version = demo_catalog(case).snapshot_hash[:12]
    commit, branch = _git("rev-parse", "--short", "HEAD"), _git("rev-parse", "--abbrev-ref", "HEAD")
    lines = [
        f"# Bateria de turismo com a Maritaca — {datetime.now(UTC):%d/%m/%Y}",
        "",
        "## Procedência",
        "",
        f"- Credencial: {credential_source()}",
        f"- `base_url`: `{base_url}` · modelo: `{model}`",
        f"- Data: {datetime.now(UTC):%Y-%m-%d %H:%M} UTC · commit `{commit}` (branch `{branch}`)",
        f"- Catálogo: {TOUR_CATALOGS[bt.CATALOG][0]} · versão `{version}`"
        f" · data simulada {bt.TODAY:%d/%m/%Y}",
        "- Caminho: `ConversationEngine.run` (o mesmo do worker, com validador e templates);",
        "  sem fila nem banco. O caminho completo (ingest → fila → motor, com FakeLLM) é",
        "  coberto por `tests/integration/test_turismo_testdrive_borda.py`.",
        "",
        "## Resumo",
        "",
        f"- Cenários: {len(results)} ({len(passed)} sem falha) · voltas: {len(turns)}",
        f"- Falhas: BLOQUEADOR {by_sev[bt.BLOQUEADOR]} · GRAVE {by_sev[bt.GRAVE]}"
        f" · MENOR {by_sev[bt.MENOR]}",
        f"- Latência do LLM por volta: p50 {percentile(latencies, 50):.2f} s · p95"
        f" {percentile(latencies, 95):.2f} s · total da bateria {wall:.0f} s",
        f"- Tokens: entrada {tokens_in} · saída {tokens_out} · custo estimado R$ {cost:.4f}",
    ]
    if stop:
        lines += ["", f"**Interrompida:** {stop}"]
    lines += [
        "",
        "## Cenários",
        "",
        "| Cenário | Família | Título | Resultado | Pior |",
        "|---|---|---|---|---|",
    ]
    for res in results:
        fails = [f for t in res["records"] for f in t.failures]
        worst = bt.worst(fails) or ""
        scenario = res["scenario"]
        result = "falhou" if fails else "passou"
        lines.append(
            f"| {scenario.id} | {scenario.family} | {scenario.title} | {result} | {worst} |"
        )
    lines += ["", "## Transcrições", ""]
    for res in results:
        lines += [f"### {res['scenario'].id} · {res['scenario'].title}", ""]
        for t in res["records"]:
            lines += [
                f"**Viajante:** {t.guest}",
                "",
                f"**Assistente** (`{t.action}`, passeios {list(t.codes)}, data/pessoas {t.slots},"
                f" {t.llm_seconds:.2f} s):",
                "",
                *[f"> {line}" if line else ">" for line in t.text.splitlines()],
                "",
            ]
            lines += [f"- ❌ {f}" for f in t.failures]
            lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--so", default="", help="cenários separados por vírgula")
    parser.add_argument("--modelo", default=DEFAULT_MODEL)
    parser.add_argument("--concorrencia", type=int, default=3, choices=(2, 3, 4))
    parser.add_argument("--saida", default="docs/golden")
    args = parser.parse_args(argv)
    base_url = os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL)
    api_key = (
        os.environ.get("LLM_API_KEY") or os.environ.get("MARITACA_API_KEY") or "proxy-injected"
    )
    wanted = {s.strip() for s in args.so.split(",") if s.strip()}
    scenarios = [s for s in bt.SCENARIOS if not wanted or s.id in wanted]
    client = OpenAICompatibleLLMClient(
        base_url=base_url, model=args.modelo, api_key=api_key, reasoning_effort="none",
        timeout_seconds=TIMEOUT_SECONDS, max_retries=0,
    )  # fmt: skip
    llm = ThrottledLLM(client, asyncio.Semaphore(args.concorrencia))
    started = time.perf_counter()
    results, stop = asyncio.run(run(scenarios, llm))
    text = report(results, model=args.modelo, base_url=base_url, stop=stop,
                  wall=time.perf_counter() - started)  # fmt: skip
    out = Path(args.saida)
    out.mkdir(parents=True, exist_ok=True)
    stem = out / f"bateria-turismo-maritaca-{datetime.now(UTC):%Y-%m-%d}"
    stem.with_suffix(".md").write_text(text + "\n", encoding="utf-8")
    payload = [
        {"scenario": res["scenario"].id, "turns": [
            {**asdict(t), "failures": [str(f) for f in t.failures]} for t in res["records"]
        ]}
        for res in results
    ]  # fmt: skip
    stem.with_suffix(".json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"relatório: {stem.with_suffix('.md')}")
    print(text.split("## Cenários")[0])
    return 2 if stop else 0


if __name__ == "__main__":
    sys.exit(main())
