import pytest

from agentchaos.faults import FaultInjector, FaultProfile


def test_profile_validation():
    for kwargs in (
        {"error_rate": -0.1},
        {"timeout_rate": 1.1},
        {"slow_rate": 0.5, "error_rate": 0.4, "timeout_rate": 0.2},
        {"max_latency_ms": -1},
    ):
        with pytest.raises(ValueError):
            FaultProfile(**kwargs)


def test_clean_profile_is_always_ok():
    injector = FaultInjector(FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=0))
    for attempt in range(1, 10):
        decision = injector.plan("step", attempt)
        assert decision.kind == "ok"
        assert decision.latency_ms == 0
        assert decision.corrupt is False
        assert len(decision.digest) == 64


def test_error_rate_one_always_fails():
    injector = FaultInjector(FaultProfile(error_rate=1, timeout_rate=0, slow_rate=0, corrupt_rate=0))
    assert injector.plan("x", 1).kind == "error"


def test_timeout_and_slow_classification():
    injector = FaultInjector(FaultProfile(error_rate=0, timeout_rate=1, slow_rate=0, corrupt_rate=0))
    assert injector.plan("x", 1).kind == "timeout"
    injector = FaultInjector(FaultProfile(error_rate=0, timeout_rate=0, slow_rate=1, corrupt_rate=0))
    decision = injector.plan("x", 1)
    assert decision.kind == "slow"


def test_latency_is_bounded_and_deterministic():
    injector = FaultInjector(FaultProfile(
        error_rate=0, timeout_rate=0, slow_rate=1, corrupt_rate=0, max_latency_ms=100,
    ))
    first = injector.plan("step", 3)
    second = injector.plan("step", 3)
    assert first == second
    assert 0 <= first.latency_ms <= 100


def test_decisions_are_order_independent():
    injector = FaultInjector(FaultProfile(seed=11, error_rate=0.4, timeout_rate=0.2, slow_rate=0.2, corrupt_rate=0.3))
    forward = {key: injector.plan(*key) for key in [("a", 1), ("a", 2), ("b", 1)]}
    backward = {}
    for key in [("b", 1), ("a", 2), ("a", 1)]:
        backward[key] = injector.plan(*key)
    assert forward == backward


def test_different_seeds_change_decisions():
    first = FaultInjector(FaultProfile(seed=1, error_rate=0.5, timeout_rate=0, slow_rate=0, corrupt_rate=0))
    second = FaultInjector(FaultProfile(seed=2, error_rate=0.5, timeout_rate=0, slow_rate=0, corrupt_rate=0))
    plans = {key: first.plan(*key).kind for key in [("a", i) for i in range(1, 8)]}
    assert plans != {key: second.plan(*key).kind for key in plans}


def test_corruption_preserves_shape_and_replaces_leaves():
    class Injector(FaultInjector):
        pass

    injector = Injector(FaultProfile())
    value = {"rows": [{"qty": 2, "price": 500}], "label": "x", "ok": True}
    corrupted = injector.corrupt(value)
    assert list(corrupted) == ["rows", "label", "ok"]
    assert corrupted["rows"] == [{"qty": "[corrupted]", "price": "[corrupted]"}]
    assert corrupted["label"] == "[corrupted]"
    assert corrupted["ok"] == "[corrupted]"


def test_plan_argument_validation():
    injector = FaultInjector(FaultProfile())
    with pytest.raises(ValueError):
        injector.plan("", 1)
    with pytest.raises(ValueError):
        injector.plan("a", 0)
    with pytest.raises(ValueError):
        injector.plan("a", True)


def test_corrupt_rate_one_always_corrupts():
    injector = FaultInjector(FaultProfile(error_rate=0, timeout_rate=0, slow_rate=0, corrupt_rate=1))
    assert injector.plan("a", 1).corrupt is True
