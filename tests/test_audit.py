import hashlib
import json

import pytest

from agentchaos.audit import (
    FORMAT,
    GENESIS,
    AuditChain,
    AuditEntry,
    AuditError,
    canonical_json,
)


def make_chain() -> AuditChain:
    chain = AuditChain()
    chain.append("attempt", {"step": "a", "attempt": 1})
    chain.append("injected", {"step": "a", "kind": "ok"})
    chain.append("succeeded", {"step": "a"})
    return chain


def test_append_links_hashes_and_verifies():
    chain = make_chain()
    entries = chain.entries
    assert [entry.seq for entry in entries] == [0, 1, 2]
    assert entries[0].prev_hash == GENESIS
    assert entries[1].prev_hash == entries[0].hash
    assert entries[2].prev_hash == entries[1].hash
    assert chain.head_hash == entries[2].hash
    assert entries[0].timestamp == 0
    assert entries[1].timestamp == 1
    report = chain.verify()
    assert report.ok is True
    assert report.checked == 3
    assert report.failure is None


def test_hash_is_sha256_of_canonical_body():
    chain = make_chain()
    entry = chain.entries[0]
    expected = hashlib.sha256(canonical_json(entry.body()).encode("utf-8")).hexdigest()
    assert entry.hash == expected
    assert entry.computed_hash == entry.hash


def test_payload_tampering_is_detected():
    chain = make_chain()
    chain.entries[1].payload["kind"] = "corrupted"
    report = chain.verify()
    assert report.ok is False
    assert report.failure["seq"] == 1
    assert "hash mismatch" in report.failure["reason"]


def test_prev_hash_and_seq_tampering_is_detected():
    chain = make_chain()
    chain.entries[2].prev_hash = "f" * 64
    report = chain.verify()
    assert report.ok is False
    assert report.failure["seq"] == 2

    chain = make_chain()
    chain.entries[1].seq = 5
    report = chain.verify()
    assert report.ok is False
    assert report.failure["seq"] == 1
    assert "expected seq" in report.failure["reason"]


def test_save_load_roundtrip(tmp_path):
    chain = make_chain()
    path = chain.save(tmp_path / "run.audit.jsonl")
    loaded = AuditChain.load(path)
    assert [entry.to_dict() for entry in loaded.entries] == [entry.to_dict() for entry in chain.entries]
    assert loaded.head_hash == chain.head_hash
    assert loaded.verify().ok is True
    assert loaded.actor == "agentchaos"


def test_save_is_atomic_and_leaves_no_temps(tmp_path):
    chain = make_chain()
    target = tmp_path / "nested" / "run.audit.jsonl"
    chain.save(target)
    assert [path.name for path in target.parent.iterdir()] == ["run.audit.jsonl"]


def test_load_rejects_malformed_files(tmp_path):
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(AuditError, match="empty"):
        AuditChain.load(empty)

    wrong_format = tmp_path / "wrong.jsonl"
    wrong_format.write_text(json.dumps({"format": "other/1"}) + "\n", encoding="utf-8")
    with pytest.raises(AuditError, match="unsupported audit format"):
        AuditChain.load(wrong_format)


def test_load_rejects_duplicates_blank_lines_and_seq_gaps(tmp_path):
    chain = make_chain()
    path = chain.save(tmp_path / "ok.jsonl")
    lines = path.read_text(encoding="utf-8").splitlines()

    duplicate = tmp_path / "dup.jsonl"
    duplicate.write_text(lines[0] + "\n" + lines[1][:-1] + ',"seq":0}\n', encoding="utf-8")
    with pytest.raises(AuditError, match="duplicate|invalid entry|expected seq"):
        AuditChain.load(duplicate)

    blank = tmp_path / "blank.jsonl"
    blank.write_text("\n".join([lines[0], "", lines[1]]) + "\n", encoding="utf-8")
    with pytest.raises(AuditError, match="blank lines"):
        AuditChain.load(blank)

    gap = tmp_path / "gap.jsonl"
    data = json.loads(lines[1])
    data["seq"] = 7
    gap.write_text(lines[0] + "\n" + json.dumps(data) + "\n", encoding="utf-8")
    with pytest.raises(AuditError, match="expected seq 0"):
        AuditChain.load(gap)


def test_validation_of_inputs():
    chain = AuditChain()
    with pytest.raises(ValueError):
        chain.append("", {})
    with pytest.raises(TypeError):
        chain.append("ok", [])
    with pytest.raises(ValueError):
        chain.append("ok", {"bad": {1, 2}})
    with pytest.raises(ValueError):
        AuditChain("")
    with pytest.raises(ValueError):
        AuditChain("a" * 101)


def test_injectable_clock():
    chain = AuditChain(clock=lambda: 99)
    chain.append("a", {})
    chain.append("b", {})
    assert [entry.timestamp for entry in chain.entries] == [99, 99]
    assert chain.verify().ok is True


def test_empty_chain_verifies():
    report = AuditChain().verify()
    assert report.ok is True
    assert report.checked == 0
    assert report.head_hash == GENESIS


def test_to_dict_shape():
    payload = make_chain().to_dict()
    assert payload["format"] == FORMAT
    assert len(payload["entries"]) == 3
    assert payload["head_hash"] == payload["entries"][-1]["hash"]


def test_from_dict_rejects_structural_damage():
    good = make_chain().entries[0].to_dict()
    bad_cases = [
        ("seq", "0", "seq must be a non-negative integer"),
        ("seq", True, "seq must be a non-negative integer"),
        ("timestamp", -1, "timestamp must be a non-negative integer"),
        ("actor", "", "actor must be 1-100 characters"),
        ("action", 42, "action must be 1-80 characters"),
        ("payload", [1, 2], "payload must be an object"),
        ("prev_hash", "NOT-HEX", "prev_hash must be 64 lowercase hex"),
        ("hash", "A" * 64, "hash must be 64 lowercase hex"),
    ]
    for field, value, message in bad_cases:
        data = dict(good)
        data[field] = value
        if field == "hash":
            data["prev_hash"] = GENESIS
        with pytest.raises(AuditError, match=message):
            AuditEntry.from_dict(data)


def test_verify_reports_damage_instead_of_crashing():
    chain = make_chain()
    chain.entries[1].hash = "not-a-hash"
    report = chain.verify()
    assert report.ok is False
    assert report.failure["seq"] == 1
    assert "hash must be 64 lowercase hex" in report.failure["reason"]


def test_load_rejects_oversized_lines(tmp_path, monkeypatch):
    from agentchaos import audit

    chain = make_chain()
    path = chain.save(tmp_path / "run.jsonl")
    monkeypatch.setattr(audit, "MAX_LINE_BYTES", 64)
    with pytest.raises(AuditError, match="size limit"):
        AuditChain.load(path)


def test_load_rejects_too_many_entries(tmp_path, monkeypatch):
    from agentchaos import audit

    chain = make_chain()
    path = chain.save(tmp_path / "run.jsonl")
    monkeypatch.setattr(audit, "MAX_ENTRIES", 2)
    with pytest.raises(AuditError, match="entry limit"):
        AuditChain.load(path)


def test_load_rejects_structural_damage(tmp_path):
    chain = make_chain()
    path = chain.save(tmp_path / "run.jsonl")
    lines = path.read_text(encoding="utf-8").splitlines()
    damaged = json.loads(lines[2])
    damaged["payload"] = "not-an-object"
    path.write_text("\n".join([lines[0], lines[1], json.dumps(damaged)]) + "\n", encoding="utf-8")
    with pytest.raises(AuditError, match="payload must be an object"):
        AuditChain.load(path)


def test_append_enforces_the_same_limits_as_load(tmp_path, monkeypatch):
    from agentchaos import audit

    chain = AuditChain()
    monkeypatch.setattr(audit, "MAX_ENTRIES", 1)
    chain.append("first", {})
    with pytest.raises(ValueError, match="chain is full"):
        chain.append("second", {})

    chain = AuditChain()
    monkeypatch.setattr(audit, "MAX_LINE_BYTES", 32)
    with pytest.raises(ValueError, match="line limit"):
        chain.append("big", {"blob": "x" * 200})
    assert chain.entries == []


def test_load_rejects_oversized_files(tmp_path, monkeypatch):
    from agentchaos import audit

    chain = make_chain()
    path = chain.save(tmp_path / "run.jsonl")
    monkeypatch.setattr(audit, "MAX_FILE_BYTES", 10)
    with pytest.raises(AuditError, match="file exceeds"):
        AuditChain.load(path)


def test_save_rejects_files_above_the_size_cap(tmp_path, monkeypatch):
    from agentchaos import audit

    chain = make_chain()
    target = tmp_path / "too-big.jsonl"
    monkeypatch.setattr(audit, "MAX_FILE_BYTES", 64)
    with pytest.raises(ValueError, match="file limit"):
        chain.save(target)
    assert not target.exists()


def test_load_rejects_bad_metadata_actor(tmp_path):
    path = tmp_path / "meta.jsonl"
    path.write_text(json.dumps({"format": FORMAT, "actor": 7}) + "\n", encoding="utf-8")
    with pytest.raises(AuditError, match="metadata actor"):
        AuditChain.load(path)
