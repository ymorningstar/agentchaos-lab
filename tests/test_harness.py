import pytest

from agentchaos.faults import FaultProfile
from agentchaos.harness import (
    AbortPipeline,
    replay_compare,
    run_pipeline,
    run_scenario,
)
from agentchaos.scenarios import Operation, build_invoice


def test_clean_profile_completes_first_try():
    report = run_scenario("invoice", "clean")
    assert report["completed"] is True
    assert report["passed"] is True
    assert report["attempts"] == {"extract": 1, "total": 1, "tax": 1, "finalize": 1}
    assert report["stats"]["attempts"] == 4
    assert report["stats"]["retries"] == 0
    assert report["audit"]["entries"] == 12
    assert report["audit"]["verified"] is True
    assert all(item["passed"] for item in report["invariants"])


def test_hostile_profile_retries_but_invariants_hold():
    report = run_scenario("invoice", "hostile", seed=7)
    assert report["passed"] is True
    assert report["audit"]["verified"] is True
    assert report["stats"]["retries"] > 0
    assert report["stats"]["injected"]["error"] + report["stats"]["injected"]["timeout"] > 0
    assert report["stats"]["attempts"] <= 4 * 3


def test_corruption_is_detected_by_validators():
    report = run_scenario("report", "corruption", seed=7)
    assert report["stats"]["corrupted_detected"] > 0
    assert report["stats"]["corrupted_passed"] == 0
    assert report["passed"] is True
    assert report["audit"]["verified"] is True


def test_same_seed_is_byte_deterministic():
    first = replay_compare("invoice", "hostile", seed=11)
    second = replay_compare("invoice", "hostile", seed=11)
    assert first["deterministic"] is True
    assert first["head_hash"] == second["head_hash"]
    assert first["entries"] == second["entries"]


def test_weak_validator_breaks_the_corruption_invariant():
    operations = [Operation("weak", lambda ctx: {"value": 1}, lambda value: True)]
    profile = FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=1)
    report = run_pipeline(operations, profile)
    assert report["stats"]["corrupted_passed"] == 1
    assert report["passed"] is False
    failed = [item for item in report["invariants"] if not item["passed"]]
    assert [item["name"] for item in failed] == ["corruption_never_passes_validation"]


def test_abort_pipeline_stops_the_rest():
    def boom(context):
        raise AbortPipeline("stop now")

    operations = [
        Operation("first", boom, lambda value: True),
        Operation("second", lambda context: 1, lambda value: True),
    ]
    report = run_pipeline(operations, FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=0))
    assert report["statuses"] == {"first": "aborted", "second": "aborted"}
    assert report["completed"] is False
    assert report["stats"]["attempts"] == 1
    assert report["passed"] is True


def test_transient_operation_errors_are_retried():
    state = {"calls": 0}

    def flaky(context):
        state["calls"] += 1
        if state["calls"] < 3:
            raise ValueError("temporary")
        return {"ok": True}

    operations = [Operation("flaky", flaky, lambda value: value == {"ok": True})]
    profile = FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=0)
    report = run_pipeline(operations, profile)
    assert report["statuses"]["flaky"] == "succeeded"
    assert report["attempts"]["flaky"] == 3
    assert report["stats"]["operation_errors"] == 2
    assert report["stats"]["retries"] == 2


def test_always_invalid_output_exhausts_attempts():
    operations = [Operation("bad", lambda context: {"n": 0}, lambda value: False, max_attempts=2)]
    report = run_pipeline(operations, FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=0))
    assert report["statuses"]["bad"] == "exhausted"
    assert report["attempts"]["bad"] == 2
    assert report["stats"]["invalid_outputs"] == 2
    assert report["passed"] is True


def test_crashing_validator_fails_an_invariant_instead_of_the_run():
    def explode(value):
        raise AttributeError("validator bug")

    operations = [Operation("buggy", lambda context: {"ok": True}, explode, max_attempts=2)]
    clean = FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=0)
    report = run_pipeline(operations, clean)
    assert report["statuses"]["buggy"] == "exhausted"
    assert report["stats"]["validator_errors"] == 2
    assert report["audit"]["verified"] is True
    failed = [item["name"] for item in report["invariants"] if not item["passed"]]
    assert failed == ["validators_never_crash"]


def test_non_json_output_is_treated_as_invalid():
    operations = [Operation("blob", lambda context: {"bad": {1, 2}}, lambda value: True, max_attempts=2)]
    clean = FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=0)
    report = run_pipeline(operations, clean)
    assert report["statuses"]["blob"] == "exhausted"
    assert report["stats"]["invalid_outputs"] == 2
    assert report["stats"]["validator_errors"] == 0
    assert report["audit"]["verified"] is True


def test_argument_validation():
    with pytest.raises(ValueError):
        run_pipeline([], FaultProfile())
    with pytest.raises(TypeError):
        run_pipeline(["nope"], FaultProfile())
    with pytest.raises(ValueError):
        run_scenario("missing", "clean")
    with pytest.raises(ValueError):
        run_scenario("invoice", "missing")
    with pytest.raises(ValueError):
        run_scenario("invoice", "clean", seed=-1)
    with pytest.raises(ValueError):
        replay_compare("missing", "clean")


def test_scenario_operation_count():
    assert len(build_invoice()) == 4
