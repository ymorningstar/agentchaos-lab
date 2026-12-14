# Measured benchmarks

All numbers below were produced by executing `scripts/benchmark.py` on the machine
described here. Nothing is estimated or copied from another project.

| Component | |
|---|---|
| CPU | Intel(R) Core(TM) 5 210H |
| RAM | 16 GB |
| OS | Windows 11 (10.0.26300) |
| Python | 3.14.10 (CPython) |
| agentchaos | 0.1.0, editable install from this checkout |

Method: each row is the median of 3-5 repetitions of a timer around the whole
loop; rows are one process, one machine, no warm-up isolation beyond the earlier
rows. Laptop CPUs throttle, so treat differences under ~30% between runs as noise.

| Scenario | Work | Time | Throughput |
|---|---:|---:|---:|
| fault decision plan | 200,000 decisions | 2,032.0 ms | 98,428 decisions/s |
| clean pipeline (4 steps) | 5,000 runs | 4,123.2 ms | 1,213 runs/s |
| hostile pipeline + audit | 1,000 runs | 720.2 ms | 1,388 runs/s |
| audit append | 100,000 entries | 1,458.5 ms | 68,566 entries/s |
| audit save | 20,000 entries | 226.0 ms | 88,477 entries/s (5.4 MB) |
| audit load | 20,000 entries | 535.5 ms | 37,348 entries/s |
| audit verify | 20,000 entries | 300.7 ms | 66,518 entries/s |
| audit summarize | 20,000 entries | 389.5 ms | 51,343 entries/s |
| identical chain diff | 20,000 entries | 34.2 ms | 584,302 entries/s |
| demo matrix | 12 runs | 6.0 ms | 2,014 runs/s |

## What each row exercises

- **fault decision plan** calls `FaultInjector.plan` with a hostile profile. It is
  pure SHA-256 arithmetic: no I/O, no randomness, no global state.
- **clean pipeline** runs the four-step invoice scenario end to end without
  injecting faults, including building and hashing its own audit chain.
- **hostile pipeline + audit** is the same pipeline under 35% errors, 15%
  timeouts, 30% slow responses, and 25% corruption, so retries and extra audit
  entries are part of the measured work.
- **audit append** builds a fresh 100,000-entry chain per repetition (the library
  cap is 200,000 entries).
- **save/load/verify/summarize/diff** operate on a 20,000-entry chain written to a
  temporary file, so the numbers include real disk I/O on this machine.

## Reproduce

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e . pytest
.venv\Scripts\python.exe scripts\benchmark.py
```

On macOS/Linux the paths are `.venv/bin/python`.

## Honest limits

- Single-threaded, one process; no claim about parallel throughput.
- The audit chain is an append-only in-memory list; `save` serializes the whole
  chain. **Not** designed for millions of entries or multi-process writers.
- Latencies measured here are wall-clock timings of CPU-bound Python on a laptop
  under a normal desktop load, not a controlled benchmark harness.
- The `identical chain diff` row is the best case (no divergence); a diff that
  finds a difference at entry 0 does almost no work.
