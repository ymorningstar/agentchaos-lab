"""Read-side analytics over a finished audit chain: summaries and chain diffs."""

from __future__ import annotations

from agentchaos.audit import AuditChain

STATUS_ACTIONS = ("succeeded", "exhausted", "aborted")
FAULT_KINDS = ("error", "timeout", "slow")


def summarize(chain: AuditChain) -> dict:
    """Per-step attempt/fault table plus global action counts for a chain."""
    actions: dict[str, int] = {}
    steps: dict[str, dict] = {}
    faults = dict.fromkeys(FAULT_KINDS, 0)
    slow_ms = 0

    for entry in chain.entries:
        actions[entry.action] = actions.get(entry.action, 0) + 1
        payload = entry.payload if isinstance(entry.payload, dict) else {}
        step = payload.get("step")
        if not isinstance(step, str):
            continue
        info = steps.setdefault(step, {
            "attempts": 0,
            "retries": 0,
            "injected": dict.fromkeys(FAULT_KINDS, 0),
            "corrupted_detected": 0,
            "validator_errors": 0,
            "status": None,
        })
        if entry.action == "attempt":
            info["attempts"] += 1
        elif entry.action == "retry":
            info["retries"] += 1
        elif entry.action == "injected":
            kind = payload.get("kind")
            if isinstance(kind, str) and kind in info["injected"]:
                info["injected"][kind] += 1
                faults[kind] += 1
            if kind == "slow" and isinstance(payload.get("latency_ms"), int):
                slow_ms += payload["latency_ms"]
        elif entry.action == "corrupted_detected":
            info["corrupted_detected"] += 1
        elif entry.action == "validator_error":
            info["validator_errors"] += 1
        elif entry.action in STATUS_ACTIONS:
            info["status"] = entry.action

    verification = chain.verify()
    return {
        "verified": verification.ok,
        "failure": verification.failure,
        "entries": len(chain.entries),
        "head_hash": chain.head_hash,
        "actions": actions,
        "steps": steps,
        "faults": faults,
        "slow_latency_ms": slow_ms,
    }


def diff_chains(left: AuditChain, right: AuditChain) -> dict:
    """Locate the first entry where two chains diverge (replay debugging)."""
    left_entries = [entry.to_dict() for entry in left.entries]
    right_entries = [entry.to_dict() for entry in right.entries]
    limit = min(len(left_entries), len(right_entries))
    for index in range(limit):
        if left_entries[index] != right_entries[index]:
            return {
                "identical": False,
                "entries": limit,
                "diverge_at": index,
                "left": left_entries[index],
                "right": right_entries[index],
            }
    if len(left_entries) != len(right_entries):
        longer = "left" if len(left_entries) > len(right_entries) else "right"
        return {
            "identical": False,
            "entries": limit,
            "diverge_at": limit,
            "left": left_entries[limit] if len(left_entries) > limit else None,
            "right": right_entries[limit] if len(right_entries) > limit else None,
            "reason": f"{longer} chain has more entries",
        }
    return {"identical": True, "entries": limit, "diverge_at": None, "left": None, "right": None}
