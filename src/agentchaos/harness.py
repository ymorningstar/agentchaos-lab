"""Retry-aware pipeline runner with fault injection and an audit chain."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from agentchaos.audit import AuditChain, canonical_json
from agentchaos.faults import FaultInjector, FaultProfile
from agentchaos.scenarios import PROFILES, SCENARIOS, Operation


class AbortPipeline(Exception):
    """Raise from an operation to stop the remaining pipeline immediately."""


def _is_json_safe(value) -> bool:
    """Audit entries must be canonical JSON; reject outputs that cannot be recorded."""
    try:
        canonical_json(value)
    except (TypeError, ValueError):
        return False
    return True


def run_pipeline(
    operations: list[Operation],
    profile: FaultProfile,
    *,
    audit: AuditChain | None = None,
    actor: str = "agentchaos",
) -> dict:
    if not operations:
        raise ValueError("at least one operation is required")
    if any(not isinstance(operation, Operation) for operation in operations):
        raise TypeError("operations must be Operation instances")

    chain = audit or AuditChain(actor=actor)
    injector = FaultInjector(profile)
    context: dict = {}
    statuses: dict[str, str] = {}
    attempts_per_op: dict[str, int] = {}
    stats: dict[str, Any] = {
        "attempts": 0,
        "retries": 0,
        "injected": {"error": 0, "timeout": 0, "slow": 0},
        "corrupted_detected": 0,
        "corrupted_passed": 0,
        "invalid_outputs": 0,
        "operation_errors": 0,
        "validator_errors": 0,
    }
    aborted = False

    def validates(operation: Operation, value, attempt: int) -> bool:
        # A validator is a total function; one that raises is a scenario bug, not
        # a reason to lose the run and its audit chain.
        try:
            return bool(operation.validate(value))
        except Exception as exc:  # noqa: BLE001 - surface it as an invariant instead
            stats["validator_errors"] += 1
            chain.append("validator_error", {
                "step": operation.name,
                "attempt": attempt,
                "error": type(exc).__name__,
            })
            return False

    for operation in operations:
        if aborted:
            statuses[operation.name] = "aborted"
            continue
        status = "exhausted"
        attempt = 0
        while attempt < operation.max_attempts:
            attempt += 1
            stats["attempts"] += 1
            attempts_per_op[operation.name] = attempt
            chain.append("attempt", {"step": operation.name, "attempt": attempt})

            decision = injector.plan(operation.name, attempt)
            chain.append("injected", {"step": operation.name, "attempt": attempt, **decision.as_dict()})

            if decision.kind in ("error", "timeout"):
                stats["injected"][decision.kind] += 1
                if attempt < operation.max_attempts:
                    stats["retries"] += 1
                    chain.append("retry", {
                        "step": operation.name, "attempt": attempt, "reason": decision.kind,
                    })
                    continue
                chain.append("exhausted", {"step": operation.name, "attempt": attempt})
                break

            try:
                output = operation.fn(dict(context))
            except AbortPipeline as exc:
                stats["operation_errors"] += 1
                chain.append("operation_error", {
                    "step": operation.name, "attempt": attempt, "fatal": True, "error": str(exc),
                })
                status = "aborted"
                aborted = True
                break
            except Exception as exc:  # noqa: BLE001 - operation failures are part of the experiment
                stats["operation_errors"] += 1
                chain.append("operation_error", {
                    "step": operation.name,
                    "attempt": attempt,
                    "fatal": False,
                    "error": type(exc).__name__,
                })
                if attempt < operation.max_attempts:
                    stats["retries"] += 1
                    chain.append("retry", {
                        "step": operation.name, "attempt": attempt, "reason": "operation_error",
                    })
                    continue
                chain.append("exhausted", {"step": operation.name, "attempt": attempt})
                break

            if not _is_json_safe(output):
                stats["invalid_outputs"] += 1
                chain.append("invalid_output", {
                    "step": operation.name, "attempt": attempt, "reason": "output is not JSON-safe",
                })
                if attempt < operation.max_attempts:
                    stats["retries"] += 1
                    chain.append("retry", {
                        "step": operation.name, "attempt": attempt, "reason": "non_json_output",
                    })
                    continue
                chain.append("exhausted", {"step": operation.name, "attempt": attempt})
                break

            if decision.corrupt:
                corrupted = injector.corrupt(output)
                if not validates(operation, corrupted, attempt):
                    stats["corrupted_detected"] += 1
                    chain.append("corrupted_detected", {"step": operation.name, "attempt": attempt})
                    if attempt < operation.max_attempts:
                        stats["retries"] += 1
                        chain.append("retry", {
                            "step": operation.name, "attempt": attempt, "reason": "corruption",
                        })
                        continue
                    chain.append("exhausted", {"step": operation.name, "attempt": attempt})
                    break
                # A validator that accepts corrupted data is a real bug; record it
                # so the invariant fails instead of quietly passing the run.
                stats["corrupted_passed"] += 1
                chain.append("corrupted_passed", {"step": operation.name, "attempt": attempt})

            if not validates(operation, output, attempt):
                stats["invalid_outputs"] += 1
                chain.append("invalid_output", {"step": operation.name, "attempt": attempt})
                if attempt < operation.max_attempts:
                    stats["retries"] += 1
                    chain.append("retry", {
                        "step": operation.name, "attempt": attempt, "reason": "invalid_output",
                    })
                    continue
                chain.append("exhausted", {"step": operation.name, "attempt": attempt})
                break

            status = "succeeded"
            chain.append("succeeded", {
                "step": operation.name,
                "attempt": attempt,
                "latency_ms": decision.latency_ms,
                "output": output,
            })
            context[operation.name] = output
            break
        statuses[operation.name] = status

    verification = chain.verify()
    within_limits = all(
        attempts_per_op.get(operation.name, 0) <= operation.max_attempts
        for operation in operations
    )
    finalized = all(status in ("succeeded", "exhausted", "aborted") for status in statuses.values())
    invariants = [
        {"name": "attempts_within_limits", "passed": within_limits, "detail": dict(attempts_per_op)},
        {"name": "every_operation_finalized", "passed": finalized, "detail": dict(statuses)},
        {
            "name": "corruption_never_passes_validation",
            "passed": stats["corrupted_passed"] == 0,
            "detail": f"{stats['corrupted_passed']} corrupted outputs accepted",
        },
        {
            "name": "validators_never_crash",
            "passed": stats["validator_errors"] == 0,
            "detail": f"{stats['validator_errors']} validator exceptions",
        },
        {
            "name": "audit_chain_verifies",
            "passed": verification.ok,
            "detail": verification.failure or "all entries verified",
        },
    ]
    completed = all(status == "succeeded" for status in statuses.values())
    return {
        "completed": completed,
        "statuses": statuses,
        "attempts": dict(attempts_per_op),
        "stats": stats,
        "audit": {
            "entries": len(chain.entries),
            "head_hash": chain.head_hash,
            "verified": verification.ok,
        },
        "invariants": invariants,
        "passed": all(item["passed"] for item in invariants),
    }


def run_scenario(
    scenario: str,
    profile_name: str = "resilient",
    *,
    seed: int | None = None,
    audit: AuditChain | None = None,
) -> dict:
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}; choose from {sorted(SCENARIOS)}")
    if profile_name not in PROFILES:
        raise ValueError(f"unknown profile {profile_name!r}; choose from {sorted(PROFILES)}")
    profile = PROFILES[profile_name]
    if seed is not None:
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            raise ValueError("seed must be a non-negative integer")
        profile = replace(profile, seed=seed)
    report = run_pipeline(SCENARIOS[scenario](), profile, audit=audit)
    report["scenario"] = scenario
    report["profile"] = profile_name
    report["seed"] = profile.seed
    return report


def replay_compare(scenario: str, profile_name: str, *, seed: int | None = None) -> dict:
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}")
    if profile_name not in PROFILES:
        raise ValueError(f"unknown profile {profile_name!r}")
    profile = PROFILES[profile_name]
    if seed is not None:
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
            raise ValueError("seed must be a non-negative integer")
        profile = replace(profile, seed=seed)

    chain_one = AuditChain()
    first = run_pipeline(SCENARIOS[scenario](), profile, audit=chain_one)
    chain_two = AuditChain()
    second = run_pipeline(SCENARIOS[scenario](), profile, audit=chain_two)
    first_entries = [entry.to_dict() for entry in chain_one.entries]
    second_entries = [entry.to_dict() for entry in chain_two.entries]
    deterministic = first_entries == second_entries and first["audit"]["head_hash"] == second["audit"]["head_hash"]
    return {
        "scenario": scenario,
        "profile": profile_name,
        "seed": profile.seed,
        "deterministic": deterministic,
        "head_hash": first["audit"]["head_hash"],
        "entries": first["audit"]["entries"],
        "first": first,
        "second": second,
    }
