import json

import pytest

from agentchaos.cli import entrypoint


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        entrypoint(["--version"])
    assert exc.value.code == 0
    assert "agentchaos" in capsys.readouterr().out


def test_run_clean_json(capsys):
    assert entrypoint(["run", "--scenario", "invoice", "--profile", "clean", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["completed"] is True
    assert report["audit"]["verified"] is True
    assert report["scenario"] == "invoice"


def test_run_writes_audit_and_verify_passes(tmp_path, capsys):
    audit = tmp_path / "run.audit.jsonl"
    assert entrypoint([
        "run", "--scenario", "search", "--profile", "resilient",
        "--seed", "5", "--audit", str(audit), "--json",
    ]) == 0
    report = json.loads(capsys.readouterr().out)
    assert audit.exists()
    assert report["audit"]["path"] == str(audit)

    assert entrypoint(["verify", str(audit), "--json"]) == 0
    checked = json.loads(capsys.readouterr().out)
    assert checked["ok"] is True
    assert checked["checked"] == report["audit"]["entries"]


def test_verify_detects_tampering(tmp_path, capsys):
    audit = tmp_path / "run.audit.jsonl"
    assert entrypoint(["run", "--scenario", "invoice", "--profile", "clean", "--audit", str(audit)]) == 0
    capsys.readouterr()

    lines = audit.read_text(encoding="utf-8").splitlines()
    entry = json.loads(lines[2])
    entry["payload"]["kind"] = "error"
    lines[2] = json.dumps(entry, separators=(",", ":"))
    audit.write_text("\n".join(lines) + "\n", encoding="utf-8")

    assert entrypoint(["verify", str(audit), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert report["failure"]["seq"] == 1
    assert "hash mismatch" in report["failure"]["reason"]


def test_verify_missing_file_is_clean_error(tmp_path):
    with pytest.raises(SystemExit) as exc:
        entrypoint(["verify", str(tmp_path / "missing.audit.jsonl")])
    assert "cannot read" in str(exc.value)


def test_replay_deterministic(capsys):
    assert entrypoint(["replay", "--scenario", "invoice", "--profile", "hostile", "--seed", "7", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["deterministic"] is True
    assert report["entries"] > 0
    assert len(report["head_hash"]) == 64


def test_demo_matrix(capsys):
    assert entrypoint(["demo"]) == 0
    out = capsys.readouterr().out
    for scenario in ("invoice", "search", "report"):
        assert scenario in out
    for profile in ("clean", "resilient", "hostile", "corruption"):
        assert profile in out


def test_demo_json_rows(capsys):
    assert entrypoint(["demo", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 12
    assert all(row["passed"] for row in rows)


def test_negative_seed_is_a_clean_error():
    with pytest.raises(SystemExit) as exc:
        entrypoint(["run", "--scenario", "invoice", "--seed", "-3"])
    assert "seed must be a non-negative integer" in str(exc.value)


def test_unwritable_audit_path_is_a_clean_error(tmp_path):
    with pytest.raises(SystemExit) as exc:
        entrypoint([
            "run", "--scenario", "invoice", "--profile", "clean", "--audit", str(tmp_path),
        ])
    assert "cannot write audit" in str(exc.value)


def test_bad_choices_exit_two():
    with pytest.raises(SystemExit) as exc:
        entrypoint(["run", "--scenario", "nope"])
    assert exc.value.code == 2
