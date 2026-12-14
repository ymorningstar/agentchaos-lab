# SPEC — agentchaos-lab

**Deterministic fault injection for agent pipelines, with every attempt written
to a SHA-256 hash chain that can be verified later — and with a replay check that
proves the same seed produces the same audit bytes.**

## The failure mode

Fault tests are usually either flaky (real sleeps, random failures, wall-clock
timestamps) or incomplete (one injected exception around a happy path). When an
incident happens, nobody can prove which faults were injected, in what order, or
whether a retry masked a corruption. This lab makes the hostile run reproducible
and auditable:

- fault decisions derive from `SHA-256(seed|step|attempt|decision)` rather than a
  stateful RNG, so they do not depend on execution order or concurrency;
- expected outcomes are pure functions with validators, so "corruption" is
  detectable rather than silently accepted;
- every decision, attempt, retry, exhaustion, and result is appended to a
  hash-chained ledger whose verification is part of the test suite;
- the replay command reruns a seed and compares the entire audit payload, not
  just the final output.

## Fault model

`FaultProfile` (validated, all rates in `[0, 1]`):

| Rate | Effect |
|---|---|
| `error_rate` | raises `InjectedError` for the attempt |
| `timeout_rate` | raises `InjectedTimeout`; retryable |
| `slow_rate` | no exception, but adds latency from the digest |
| `corrupt_rate` | returns a deterministic corrupted output; validation should catch it |

Decisions are independent per `(seed, step, attempt)` and use a 64-bit slice of a
SHA-256 digest as the uniform value; latency is another slice mapped into
`[0, max_latency_ms]`. Two runs with the same seed and profile must make the same
decisions regardless of which step is attempted first.

`FaultInjector.plan(step_name, attempt)` returns a `FaultDecision` (`kind`,
`latency_ms`, `corrupt`) and is side-effect free. `corrupt(value)` replaces leaf
values with `"[corrupted]"` recursively while preserving structure.

## Harness

- An `Operation` is `{name, function, validate, max_attempts}`; the function is
  pure for scenarios, but the harness does not require purity.
- Per operation, attempts run up to `max_attempts`. Injected errors/timeouts and
  validator failures are retried; validation failure after a corrupt injection
  counts as `corrupted_detected` and is retried.
- Exceptions from the operation itself are recorded as `operation_error`, are not
  retried unless the operation declares them retryable (default: subclasses of
  `Exception` are retried; explicit `AbortPipeline` stops).
- Latency is recorded, never slept: the lab is fast and deterministic.
- Every attempt writes audit actions: `attempt`, `injected`, `retry`,
  `corrupted_detected`, `succeeded`, `exhausted`, `operation_error`.
- Invariants checked after the run:
  - every attempt count ≤ `max_attempts`;
  - every operation ends `succeeded` or `exhausted`/`aborted` (never silent);
  - corruption never ends as a success;
  - the audit chain verifies;
  - re-running the same profile and operations reproduces the same logical
    entries and head hash.

## Audit chain

Each entry:

```json
{"seq":0,"timestamp":0,"actor":"agentchaos","action":"attempt",
 "payload":{"step":"extract","attempt":1,"kind":"ok"},
 "prev_hash":"000…0","hash":"<sha256>"}
```

`hash = SHA-256(canonical JSON of {seq,timestamp,actor,action,payload,prev_hash})`.
The timestamp is **logical** (0,1,2…) by default, making replay byte-stable; a
wall clock can be injected for real deployments. `verify()` returns `ok`,
`checked`, and the first failure (`seq`, `reason`) for hash mismatch, broken
`prev_hash`, index gaps, or malformed entries. The chain is append-only and
written atomically as JSONL.

Tamper detection is not authenticity: a forger who recomputes every downstream
hash produces a valid chain. Use signatures if the threat model requires it.

## Scenarios

Three pure pipelines ship in `scenarios.py`: invoice extraction, search/rerank,
and report assembly. Each operation has a validator; hostile profiles produce
retries and detectable corruption while clean profiles finish first try.

## Interfaces

- `agentchaos run --scenario invoice --profile hostile --seed 7 [--audit PATH] [--json]`
- `agentchaos verify AUDIT [--json]`
- `agentchaos replay --scenario invoice --seed 7 [--json]` — runs twice, compares
  audit payloads and head hashes, exits 1 on drift.
- `agentchaos demo [--json]` — matrix across scenarios and profiles.

## Non-goals

- No actual sleeping, no network, no subprocess fault injection.
- Not a distributed tracing system; one harness run is one process and one chain.
- No signatures; the chain detects accidental or naive tampering only.
- Scenarios are built-in Python; the CLI does not execute user-provided code.
