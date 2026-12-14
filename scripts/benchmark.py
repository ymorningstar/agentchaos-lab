"""Measured timings for agentchaos-lab on this machine.

Run: python scripts/benchmark.py
Every number below the header is produced by executing the library here; nothing
is a placeholder.
"""

from __future__ import annotations

import argparse
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

from agentchaos import __version__
from agentchaos.audit import AuditChain
from agentchaos.faults import FaultInjector
from agentchaos.harness import run_pipeline, run_scenario
from agentchaos.report import diff_chains, summarize
from agentchaos.scenarios import PROFILES, SCENARIOS, build_invoice


def timed(fn, repeats: int = 5) -> float:
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append(time.perf_counter() - start)
    return statistics.median(samples)


def rate(count: int, seconds: float) -> str:
    return f"{count / seconds:,.0f}/s"


def build_chain(entries: int) -> AuditChain:
    chain = AuditChain()
    for index in range(entries):
        chain.append("injected", {"step": "extract", "attempt": index, "kind": "ok"})
    return chain


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="smaller sizes for CI smoke runs")
    args = parser.parse_args(argv)
    quick = args.quick
    print(f"agentchaos {__version__} | Python {platform.python_version()} | {platform.platform()}")
    print(f"mode: {'quick' if quick else 'full'}")
    print()

    profile = PROFILES["hostile"]
    injector = FaultInjector(profile)
    plans = 20_000 if quick else 200_000
    seconds = timed(lambda: [injector.plan("total", (i % 3) + 1) for i in range(plans)])
    print(f"fault decision plan          {plans:,} decisions   {seconds * 1000:8.1f} ms   {rate(plans, seconds)}")

    operations = build_invoice()
    runs = 500 if quick else 5_000
    seconds = timed(lambda: [run_pipeline(operations, PROFILES["clean"]) for _ in range(runs)])
    print(f"clean pipeline (4 steps)     {runs:,} runs         {seconds * 1000:8.1f} ms   {rate(runs, seconds)}")

    audited = 100 if quick else 1_000

    def audited_runs() -> None:
        for _ in range(audited):
            run_pipeline(operations, profile)

    seconds = timed(audited_runs, repeats=3)
    print(f"hostile pipeline + audit     {audited:,} runs         {seconds * 1000:8.1f} ms   {rate(audited, seconds)}")

    entries = 10_000 if quick else 100_000

    def append_many() -> None:
        chain = AuditChain()
        for index in range(entries):
            chain.append("injected", {"step": "extract", "attempt": index, "kind": "ok"})

    seconds = timed(append_many, repeats=3)
    print(f"audit append                 {entries:,} entries      {seconds * 1000:8.1f} ms   {rate(entries, seconds)}")

    saved_entries = 5_000 if quick else 20_000
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "bench.audit.jsonl"
        big = build_chain(saved_entries)
        seconds = timed(lambda: big.save(path))
        size_mb = path.stat().st_size / (1024 * 1024)
        print(
            f"audit save                   {saved_entries:,} entries      {seconds * 1000:8.1f} ms   "
            f"{rate(saved_entries, seconds)} | {size_mb:.1f} MB"
        )
        seconds = timed(lambda: AuditChain.load(path))
        print(f"audit load                   {saved_entries:,} entries      {seconds * 1000:8.1f} ms   {rate(saved_entries, seconds)}")
        loaded = AuditChain.load(path)
        seconds = timed(lambda: loaded.verify())
        print(f"audit verify                 {saved_entries:,} entries      {seconds * 1000:8.1f} ms   {rate(saved_entries, seconds)}")
        seconds = timed(lambda: summarize(loaded))
        print(f"audit summarize              {saved_entries:,} entries      {seconds * 1000:8.1f} ms   {rate(saved_entries, seconds)}")
        twin = AuditChain.load(path)
        seconds = timed(lambda: diff_chains(loaded, twin))
        print(f"identical chain diff         {saved_entries:,} entries      {seconds * 1000:8.1f} ms   {rate(saved_entries, seconds)}")

    seconds = timed(lambda: [
        run_scenario(scenario, name) for scenario in SCENARIOS for name in PROFILES
    ])
    print(f"demo matrix                  12 runs           {seconds * 1000:8.1f} ms   {rate(12, seconds)}")
    print(f"python {sys.version.split()[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
