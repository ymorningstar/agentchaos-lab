# agentchaos-lab

**Break an agent pipeline on purpose — then prove, byte for byte, exactly what broke it.**

[![License: MIT](https://img.shields.io/badge/License-MIT-success)](LICENSE)
[![CI](https://github.com/ymorningstar/agentchaos-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/ymorningstar/agentchaos-lab/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Deterministic](https://img.shields.io/badge/Deterministic-by%20construction-success)
![Local-First](https://img.shields.io/badge/Local--First-yes-success)

![Live Demo](docs/demo.gif)

*Recorded from a real run: Clean, resilient, hostile, and corruption scenarios in one real matrix.*

**Windows download:** the one-file `agentchaos.exe` on [Releases](https://github.com/ymorningstar/agentchaos-lab/releases/latest) needs no Python install and runs the full `run`, `verify`, `replay`, and `audit` surface.

Most teams test failure handling with a sleeping mock and a coin flip: `if random.random() < 0.3: raise TimeoutError`. Two months later an incident happens and nobody can answer "which failures did the test actually inject, and did a retry hide a corrupted result?" This repository is a small, dependency-free lab where the hostile run is **reproducible** and every decision lands in a **SHA-256 hash chain** you can verify offline.

```text
$ agentchaos demo
scenario   profile      passed  completed  attempts  retries  head
invoice    clean        True    True       4         0        c94a34b57b16...
invoice    resilient    True    False      7         3        e3677f0b1cc9...
invoice    hostile      True    False      10        6        e8a5138a2d5a...
invoice    corruption   True    True       6         2        0fbd6854e2d4...
search     clean        True    True       3         0        eb0900b4e16c...
search     resilient    True    True       3         0        5252a36d1bec...
search     hostile      True    False      7         4        f6357afd8c07...
search     corruption   True    False      7         4        db7aaa27cbf9...
report     clean        True    True       3         0        7400dfb234d5...
report     resilient    True    True       4         1        093636bb2027...
report     hostile      True    False      9         6        b014571a6bf4...
report     corruption   True    True       5         2        3fbc7ed9bad5...
```

Read that matrix the way it is meant to be read: under the hostile profile the pipeline itself often **does not complete** — that is what chaos does. Every row still reports `passed True`, because the invariants are what this tool guarantees, not that your pipeline survives. When you *want* a pipeline to survive, tune the retry budget and validators until `completed` flips to `True` under a profile you choose.

## What is in the box

- **Order-independent faults.** Decisions come from `SHA-256(seed | purpose | step | attempt)`, not a stateful RNG. Two threads, two processes, or a shuffled operation list see the same decisions. No `sleep`, no wall clock, no `random`.
- **A hash-chained ledger.** Every attempt, injected decision, retry, corruption detection, exhaustion, and final output is appended with `prev_hash`, so a single edited byte is detectable and the failure is locatable.
- **Validators as the corruption oracle.** The `corruption` profile mutates operation outputs; if your validator accepts a mutated output, the `corruption_never_passes_validation` invariant fails and tells you the validator is too weak — a real bug, surfaced deterministically.
- **Replay you can diff.** `agentchaos replay` reruns a seed and compares the *entire* audit payload, and `agentchaos audit diff` finds the first entry where two chains diverge.

## How determinism is achieved

```mermaid
flowchart LR
    A[FaultProfile<br/>seed + rates] --> B[FaultInjector]
    B -- "SHA-256(seed|purpose|step|attempt)" --> C{decision}
    C -- error / timeout --> R[retry or exhaust]
    C -- slow / ok --> D[run operation]
    D -- corrupt_rate --> E[mutate output]
    E --> V{validator}
    V -- rejects --> R
    V -- accepts --> F[accept output]
    R --> H[(AuditChain)]
    D --> H
    F --> H
    H --> S[verify / save]
    S --> T[replay / diff]
```

Two properties make this work:

1. **The fault decision is a pure function of stable inputs.** The digest material is `f"{seed}|{purpose}|{step}|{attempt}"`; order of execution cannot change it.
2. **The audit timestamps are a logical counter**, not `time.time()`. Running the same scenario twice produces identical hashes, which is why `replay` can compare full payloads byte for byte.

## Repository tour

```text
agentchaos-lab/
├── src/agentchaos/
│   ├── audit.py        # entry validation, hash chain, atomic save/load, caps
│   ├── faults.py       # FaultProfile, FaultInjector, structural corruption
│   ├── harness.py      # retry-aware runner + five invariants
│   ├── report.py       # per-step summary and first-divergence diff
│   ├── scenarios.py    # invoice / search / report pipelines + validators
│   ├── cli.py          # run, verify, replay, audit, demo
│   └── __main__.py
├── tests/              # 73 tests: determinism, tampering, retries, caps, BYOK
├── examples/
│   └── hostile-invoice.audit.jsonl
├── benchmarks/
│   └── RESULTS.md      # measured, with machine details
├── scripts/benchmark.py
└── .github/workflows/ci.yml
```

## Install

Not on PyPI yet — install from a fresh clone. Python 3.10 or newer.

**Windows (PowerShell)**

```powershell
git clone https://github.com/ymorningstar/agentchaos-lab.git
cd agentchaos-lab
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
agentchaos demo
```

**macOS / Linux**

```bash
git clone https://github.com/ymorningstar/agentchaos-lab.git
cd agentchaos-lab
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
agentchaos demo
```

`agentchaos` and `python -m agentchaos` are equivalent. The only runtime dependency is the standard library; `dev` adds pytest.

## Command reference

Each output block below is the verbatim output of the command on the machine described in [benchmarks/RESULTS.md](benchmarks/RESULTS.md).

### `agentchaos run` — one scenario under one profile

Flags: `--scenario {invoice,search,report}` (default `invoice`), `--profile {clean,resilient,hostile,corruption}` (default `resilient`), `--seed N` (default: the profile's seed), `--audit PATH` (write the chain), `--json`.

```text
$ agentchaos run --profile resilient --seed 42
scenario invoice | profile resilient | seed 42
completed: False (3/4 operations succeeded)
attempts 6 | retries 2 | injected {'error': 2, 'timeout': 1, 'slow': 0} | corrupted detected 0
audit 18 entries | verified True | head 00adbe02e2f91104...
statuses: extract=succeeded, total=succeeded, tax=succeeded, finalize=exhausted
invariants:
  [PASS] attempts_within_limits: {'extract': 1, 'total': 1, 'tax': 1, 'finalize': 3}
  [PASS] every_operation_finalized: {'extract': 'succeeded', 'total': 'succeeded', 'tax': 'succeeded', 'finalize': 'exhausted'}
  [PASS] corruption_never_passes_validation: 0 corrupted outputs accepted
  [PASS] validators_never_crash: 0 validator exceptions
  [PASS] audit_chain_verifies: all entries verified
```

Exit code is `0` when every invariant held, even if the pipeline did not complete; `1` when an invariant failed. That split matters in CI: a flaky operation is data, a broken invariant is a regression.

### `agentchaos verify` — check an audit file offline

```text
$ agentchaos verify examples/hostile-invoice.audit.jsonl --json
{
  "path": "examples\\hostile-invoice.audit.jsonl",
  "ok": true,
  "checked": 31,
  "head_hash": "e8a5138a2d5aa236990c66e4f8bce9c91304e3ed47421621246a1828bea845a6",
  "failure": null
}
```

Change one payload field on disk and verification names the entry and the reason (`hash mismatch — entry was modified`), exiting `1`.

### `agentchaos replay` — same seed, same bytes

```text
$ agentchaos replay --scenario invoice --profile hostile --seed 7
deterministic: True | scenario invoice | profile hostile | seed 7
31 entries | head e8a5138a2d5aa236...
```

Notice the head hash is the same as the saved chain above: the CLI labels chains with the default actor precisely so a `run --audit` file and a `replay` chain are comparable.

### `agentchaos audit report` — what actually happened

```text
$ agentchaos audit report examples/hostile-invoice.audit.jsonl
verified: True | 31 entries | head e8a5138a2d5aa236...
steps:
  extract      status=succeeded  attempts=1 retries=0 corrupted_detected=0 validator_errors=0 injected=[error=0, timeout=0, slow=0]
  total        status=exhausted  attempts=3 retries=2 corrupted_detected=1 validator_errors=0 injected=[error=2, timeout=0, slow=1]
  tax          status=exhausted  attempts=3 retries=2 corrupted_detected=0 validator_errors=0 injected=[error=1, timeout=2, slow=0]
  finalize     status=exhausted  attempts=3 retries=2 corrupted_detected=0 validator_errors=0 injected=[error=3, timeout=0, slow=0]
actions: attempt=10, corrupted_detected=1, exhausted=3, injected=10, retry=6, succeeded=1
faults: error=6, timeout=2, slow=1 | slow latency 279 ms
```

### `agentchaos audit diff` — first divergence between two chains

```text
$ agentchaos audit diff examples/hostile-invoice.audit.jsonl examples/hostile-invoice.audit.jsonl
identical: True | 31 entries
```

Different seeds diverge at the first seed-dependent decision (exit code `1`). Produce the second chain with `agentchaos run --scenario invoice --profile hostile --seed 8 --audit seed8.audit.jsonl`, then:

```text
$ agentchaos audit diff examples/hostile-invoice.audit.jsonl seed8.audit.jsonl
identical: False | first divergence at entry 1
  left:  {"action": "injected", "payload": {"attempt": 1, "corrupt": false, "digest": "f8082bac6fd89131", "kind": "ok", "latency_ms": 0, "step": "extract"}}
  right: {"action": "injected", "payload": {"attempt": 1, "corrupt": true, "digest": "9c784ae80f1a954e", "kind": "slow", "latency_ms": 815, "step": "extract"}}
```

### `agentchaos audit` help, for completeness

```text
usage: agentchaos audit [-h] {report,diff} ...

positional arguments:
  {report,diff}
    report       per-step attempts, faults, and verdict
    diff         first divergent entry between two chains

options:
  -h, --help     show this help message and exit
```

## Use it as a library

Scenarios are just `Operation` records: an input-free function over accumulated context, plus a validator. Everything else (retries, corruption, audit, invariants) is the harness.

```python
from agentchaos.faults import FaultProfile
from agentchaos.harness import run_pipeline
from agentchaos.scenarios import Operation

operations = [
    Operation(
        "fetch",
        lambda ctx: {"rows": [1, 2, 3]},
        lambda out: out == {"rows": [1, 2, 3]},
        max_attempts=2,
    ),
]
report = run_pipeline(operations, FaultProfile(seed=3))
print(report["statuses"], report["passed"], report["audit"]["entries"])
# {'fetch': 'succeeded'} True 3
```

The operation receives a shallow copy of the context, so a pipeline step cannot replace the shared dict by accident. Outputs must be canonical-JSON-safe; anything else is counted as an invalid output instead of crashing the run.

## Three workflows that actually pay for themselves

**1. A chaos gate in CI, with a fixed seed.** Run `agentchaos replay --scenario invoice --profile hostile --seed 7` in the pipeline. It asserts that the seed still produces the same audit bytes. If a refactor changes retry or validation behavior, the command fails and the checked-in chain tells you exactly which entry moved — instead of a flaky assertion that fails one run in five.

**2. Forensics after an agent incident.** Record the incident's scenario with `--audit`, attach the `.audit.jsonl` to the ticket, and run `agentchaos verify` plus `agentchaos audit report`. The report shows which retries happened inside the failing step, how many corrupted outputs were caught, and whether the failure was exhaustion or an operation error. No log scraping.

**3. Prove your validators are not rubber stamps.** Run the `corruption` profile against a new pipeline. If the run reports `corruption_never_passes_validation: FAIL`, your validator accepted mutated data — before production traffic finds out. Tightening the validator until the invariant passes is the point of the exercise.

## Performance

Measured on an Intel Core 5 210H / Windows 11 / Python 3.14.10, full details and method in [benchmarks/RESULTS.md](benchmarks/RESULTS.md):

| Work | Throughput |
|---|---:|
| fault decisions | ~98,000/s |
| clean 4-step pipelines | ~1,200/s |
| audited hostile pipelines | ~1,400/s |
| audit append | ~69,000 entries/s |
| audit save (20k entries) | ~88,000 entries/s |
| audit verify | ~67,000 entries/s |

Rerun with `python scripts/benchmark.py` (or `--quick` for a CI smoke).

## Where this stops being useful

- **It is not a network or process fault injector.** No latency is actually slept; `slow` records a latency figure in the audit and nothing else. If you need real I/O delays, compose this with your transport layer.
- **Corruption is structural, not semantic.** Leaves become `"[corrupted]"`; a validator that only checks shape will catch it, one that checks semantics may not. That is deliberate: the tool tests validators, not your payload domain.
- **Single-process, in-memory chains.** There is no locking for concurrent writers. Caps: 200,000 entries, 1 MB per line, 512 MB per file; `load` and `save` enforce the same limits so a saved file is always loadable.
- **Determinism covers the harness, not arbitrary pipeline code.** If your operation calls `time.time()` or reads a network socket, the audit payload it returns is still yours to make deterministic.

## Troubleshooting

**`error: seed must be a non-negative integer`** — `--seed` only accepts non-negative integers; the profile seed is used when the flag is omitted.

**`error: cannot write audit: ...`** — the parent directory is not writable, or the path is a directory. The chain is saved atomically (temp file + `fsync` + replace), so a failed save never leaves a half-written chain.

**`audit exceeds the ...-entry limit` / `line limit` / `file exceeds`** — the file is larger than what the loader accepts. Split the run or trim oversized payloads; `run --audit` enforces the same limits at append time, so this usually means the file was produced elsewhere.

**`validators_never_crash: FAIL`** — your validator raised. The harness recorded the exception type in the chain and continued; fix the validator so it is a total function (return `False` for garbage).

## Real providers behind the fault profiles

The harness stays dependency-free, but the step you inject faults into can be a
real model. `agentchaos byok` ships its own 74-provider catalog (free tiers,
flagship APIs, global hosts, local servers, custom base URLs), an AES-256-GCM
vault at `~/.agentchaos/vault.json`, live `/models` discovery with curated and
manual fallback, ordered fallback chains with exponential backoff for 429/5xx,
a half-open circuit breaker, multi-key rotation, and a usage ledger at
`~/.agentchaos/usage.jsonl`.

```bash
agentchaos byok providers --free
agentchaos byok keys add groq
agentchaos byok models groq --json
agentchaos byok ask "Return JSON with a total" \
  --chain "groq:llama-3.3-70b-versatile,openai:gpt-4o-mini"
agentchaos byok usage --limit 5
```

Keys are encrypted whole-file and never appear in logs or ledger rows. Master
key: `AGENTCHAOS_VAULT_KEY`, `AGENTCHAOS_VAULT_PASSPHRASE` (scrypt), or a
user-only key file. No key means an explicit `mode: offline` result — the lab
never pretends a model answered.

## License

MIT © Youssif Abdelfattah — see [LICENSE](LICENSE).
