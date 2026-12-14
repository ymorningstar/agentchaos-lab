"""Append-only SHA-256 hash chain for every injection and attempt."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

FORMAT = "agentchaos-audit/1"
GENESIS = "0" * 64
MAX_ENTRIES = 200_000
MAX_LINE_BYTES = 1_000_000
MAX_FILE_BYTES = 512 * 1024 * 1024
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


class AuditError(ValueError):
    def __init__(self, message: str, seq: int | None = None) -> None:
        self.seq = seq
        super().__init__(message)


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


@dataclass
class AuditEntry:
    seq: int
    timestamp: int
    actor: str
    action: str
    payload: dict
    prev_hash: str
    hash: str

    def body(self) -> dict:
        return {
            "seq": self.seq,
            "timestamp": self.timestamp,
            "actor": self.actor,
            "action": self.action,
            "payload": self.payload,
            "prev_hash": self.prev_hash,
        }

    @property
    def computed_hash(self) -> str:
        return hashlib.sha256(canonical_json(self.body()).encode("utf-8")).hexdigest()

    def to_dict(self) -> dict:
        return {**self.body(), "hash": self.hash}

    @classmethod
    def from_dict(cls, data: dict, seq: int | None = None) -> AuditEntry:
        required = {"seq", "timestamp", "actor", "action", "payload", "prev_hash", "hash"}
        if not isinstance(data, dict) or not required.issubset(data):
            raise AuditError("audit entry is missing fields", seq)
        entry = cls(
            seq=data["seq"],
            timestamp=data["timestamp"],
            actor=data["actor"],
            action=data["action"],
            payload=data["payload"],
            prev_hash=data["prev_hash"],
            hash=data["hash"],
        )
        entry.validate(seq)
        return entry

    def validate(self, line_seq: int | None = None) -> None:
        if isinstance(self.seq, bool) or not isinstance(self.seq, int) or self.seq < 0:
            raise AuditError("seq must be a non-negative integer", line_seq)
        if isinstance(self.timestamp, bool) or not isinstance(self.timestamp, int) or self.timestamp < 0:
            raise AuditError("timestamp must be a non-negative integer", line_seq)
        if not isinstance(self.actor, str) or not 1 <= len(self.actor) <= 100:
            raise AuditError("actor must be 1-100 characters", line_seq)
        if not isinstance(self.action, str) or not 1 <= len(self.action) <= 80:
            raise AuditError("action must be 1-80 characters", line_seq)
        if not isinstance(self.payload, dict):
            raise AuditError("payload must be an object", line_seq)
        if not isinstance(self.prev_hash, str) or not HEX64_RE.match(self.prev_hash):
            raise AuditError("prev_hash must be 64 lowercase hex characters", line_seq)
        if not isinstance(self.hash, str) or not HEX64_RE.match(self.hash):
            raise AuditError("hash must be 64 lowercase hex characters", line_seq)
        try:
            canonical_json(self.payload)
        except (TypeError, ValueError) as exc:
            raise AuditError(f"payload must be JSON-safe: {exc}", line_seq) from exc


@dataclass
class VerifyReport:
    ok: bool
    checked: int
    head_hash: str
    failure: dict | None = None

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "checked": self.checked,
            "head_hash": self.head_hash,
            "failure": self.failure,
        }


class AuditChain:
    """Logical-clock chain: same inputs → same hashes, byte for byte."""

    def __init__(self, actor: str = "agentchaos", *, clock=None) -> None:
        if not isinstance(actor, str) or not 1 <= len(actor) <= 100:
            raise ValueError("actor must be a non-empty string (max 100 chars)")
        self.actor = actor
        self._clock = clock
        self._entries: list[AuditEntry] = []
        self._logical_timestamp = 0

    @property
    def entries(self) -> list[AuditEntry]:
        return list(self._entries)

    @property
    def head_hash(self) -> str:
        return self._entries[-1].hash if self._entries else GENESIS

    def _next_timestamp(self) -> int:
        if self._clock is not None:
            return int(self._clock())
        value = self._logical_timestamp
        self._logical_timestamp += 1
        return value

    def append(self, action: str, payload: dict) -> AuditEntry:
        if not isinstance(action, str) or not 1 <= len(action) <= 80:
            raise ValueError("action must be a non-empty string (max 80 chars)")
        if not isinstance(payload, dict):
            raise TypeError("payload must be a dict")
        try:
            canonical_json(payload)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"payload must be JSON-safe: {exc}") from exc
        seq = len(self._entries)
        timestamp = self._next_timestamp()
        previous = self.head_hash
        body = {
            "seq": seq,
            "timestamp": timestamp,
            "actor": self.actor,
            "action": action,
            "payload": payload,
            "prev_hash": previous,
        }
        digest = hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()
        entry = AuditEntry(
            seq=seq,
            timestamp=timestamp,
            actor=self.actor,
            action=action,
            payload=payload,
            prev_hash=previous,
            hash=digest,
        )
        if len(self._entries) >= MAX_ENTRIES:
            raise ValueError(f"audit chain is full ({MAX_ENTRIES} entries)")
        if len(canonical_json(entry.to_dict()).encode("utf-8")) > MAX_LINE_BYTES:
            raise ValueError(f"audit entry exceeds the {MAX_LINE_BYTES}-byte line limit")
        self._entries.append(entry)
        return entry

    def verify(self) -> VerifyReport:
        previous = GENESIS
        for index, entry in enumerate(self._entries):
            try:
                entry.validate(index)
            except AuditError as exc:
                return VerifyReport(False, index, previous, {
                    "seq": index, "reason": str(exc),
                })
            if entry.seq != index:
                return VerifyReport(False, index, previous, {
                    "seq": index, "reason": f"expected seq {index}, found {entry.seq}",
                })
            if entry.prev_hash != previous:
                return VerifyReport(False, index, previous, {
                    "seq": index, "reason": "prev_hash does not match the previous entry",
                })
            if entry.hash != entry.computed_hash:
                return VerifyReport(False, index, previous, {
                    "seq": index, "reason": "hash mismatch — entry was modified",
                })
            previous = entry.hash
        return VerifyReport(True, len(self._entries), self.head_hash)

    def save(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        lines = [canonical_json({"format": FORMAT, "actor": self.actor})]
        lines.extend(canonical_json(entry.to_dict()) for entry in self._entries)
        payload = "\n".join(lines) + "\n"
        if len(payload.encode("utf-8")) > MAX_FILE_BYTES:
            raise ValueError(f"audit exceeds the {MAX_FILE_BYTES}-byte file limit")
        fd, temporary = tempfile.mkstemp(prefix=".agentchaos-", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        return target

    @classmethod
    def load(cls, path: str | Path) -> AuditChain:
        source = Path(path)
        try:
            if source.stat().st_size > MAX_FILE_BYTES:
                raise AuditError(f"audit file exceeds the {MAX_FILE_BYTES}-byte limit")
            text = source.read_text(encoding="utf-8")
        except OSError as exc:
            raise AuditError(f"cannot read audit: {exc}") from exc
        if not text.strip():
            raise AuditError("audit file is empty")
        lines = text.splitlines()
        try:
            meta = json.loads(lines[0], object_pairs_hook=_no_duplicate_keys)
        except (json.JSONDecodeError, ValueError) as exc:
            raise AuditError(f"invalid metadata line: {exc}") from exc
        if not isinstance(meta, dict) or meta.get("format") != FORMAT:
            raise AuditError(f"unsupported audit format {meta!r}")
        actor = meta.get("actor", "unknown")
        if not isinstance(actor, str) or not 1 <= len(actor) <= 100:
            raise AuditError("metadata actor must be 1-100 characters")
        chain = cls(actor)
        for offset, raw in enumerate(lines[1:], start=1):
            if not raw.strip():
                raise AuditError("blank lines are not allowed in an audit file")
            if len(raw.encode("utf-8")) > MAX_LINE_BYTES:
                raise AuditError("audit line exceeds the size limit", offset - 1)
            if offset > MAX_ENTRIES:
                raise AuditError(f"audit exceeds the {MAX_ENTRIES}-entry limit", offset - 1)
            try:
                data = json.loads(raw, object_pairs_hook=_no_duplicate_keys)
            except (json.JSONDecodeError, ValueError) as exc:
                raise AuditError(f"invalid entry JSON: {exc}", offset - 1) from exc
            entry = AuditEntry.from_dict(data, offset - 1)
            if entry.seq != offset - 1:
                raise AuditError(f"expected seq {offset - 1}, found {entry.seq}", entry.seq)
            chain._entries.append(entry)
        chain._logical_timestamp = len(chain._entries)
        return chain

    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "actor": self.actor,
            "head_hash": self.head_hash,
            "entries": [entry.to_dict() for entry in self._entries],
        }
