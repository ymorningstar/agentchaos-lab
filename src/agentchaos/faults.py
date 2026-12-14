"""Order-independent, seed-derived fault decisions."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass


class InjectedError(RuntimeError):
    """An injected transient failure."""


class InjectedTimeout(InjectedError):
    """An injected timeout (also transient)."""


@dataclass(frozen=True)
class FaultProfile:
    seed: int = 7
    error_rate: float = 0.20
    timeout_rate: float = 0.10
    slow_rate: float = 0.20
    corrupt_rate: float = 0.10
    max_latency_ms: int = 1_000

    def __post_init__(self) -> None:
        for name in ("error_rate", "timeout_rate", "slow_rate", "corrupt_rate"):
            value = getattr(self, name)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1")
        if self.error_rate + self.timeout_rate + self.slow_rate > 1.0:
            raise ValueError("error_rate + timeout_rate + slow_rate must not exceed 1")
        if isinstance(self.max_latency_ms, bool) or not isinstance(self.max_latency_ms, int) or self.max_latency_ms < 0:
            raise ValueError("max_latency_ms must be a non-negative integer")


@dataclass(frozen=True)
class FaultDecision:
    kind: str  # ok | slow | error | timeout
    latency_ms: int
    corrupt: bool
    digest: str

    def as_dict(self) -> dict:
        return {
            "kind": self.kind,
            "latency_ms": self.latency_ms,
            "corrupt": self.corrupt,
            "digest": self.digest[:16],
        }


class FaultInjector:
    """Pure decisions: the same (seed, step, attempt) always yields the same plan."""

    def __init__(self, profile: FaultProfile) -> None:
        self.profile = profile

    def _digest(self, purpose: str, step: str, attempt: int) -> bytes:
        material = f"{self.profile.seed}|{purpose}|{step}|{attempt}".encode()
        return hashlib.sha256(material).digest()

    def _unit(self, purpose: str, step: str, attempt: int) -> float:
        digest = self._digest(purpose, step, attempt)
        return int.from_bytes(digest[:8], "big") / 2**64

    def plan(self, step: str, attempt: int) -> FaultDecision:
        if not isinstance(step, str) or not step:
            raise ValueError("step must be a non-empty string")
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
            raise ValueError("attempt must be a positive integer")
        roll = self._unit("kind", step, attempt)
        profile = self.profile
        if roll < profile.error_rate:
            kind = "error"
        elif roll < profile.error_rate + profile.timeout_rate:
            kind = "timeout"
        elif roll < profile.error_rate + profile.timeout_rate + profile.slow_rate:
            kind = "slow"
        else:
            kind = "ok"
        latency = 0
        if kind == "slow":
            latency = int(self._unit("latency", step, attempt) * profile.max_latency_ms)
        corrupt = False
        if kind in ("ok", "slow") and profile.corrupt_rate > 0:
            corrupt = self._unit("corrupt", step, attempt) < profile.corrupt_rate
        return FaultDecision(kind, latency, corrupt, self._digest("kind", step, attempt).hex())

    def corrupt(self, value):
        """Recursively replace leaves while preserving the container shape."""
        if isinstance(value, dict):
            return {key: self.corrupt(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.corrupt(item) for item in value]
        return "[corrupted]"
