from agentchaos.audit import AuditChain
from agentchaos.harness import run_scenario
from agentchaos.report import diff_chains, summarize


def chain_for(scenario: str, profile: str, seed: int | None = None) -> AuditChain:
    chain = AuditChain()
    run_scenario(scenario, profile, seed=seed, audit=chain)
    return chain


def test_summarize_counts_steps_and_faults():
    report = summarize(chain_for("invoice", "hostile", 7))
    assert report["verified"] is True
    assert report["failure"] is None
    assert set(report["steps"]) == {"extract", "total", "tax", "finalize"}
    total_attempts = sum(info["attempts"] for info in report["steps"].values())
    assert total_attempts == report["actions"]["attempt"]
    # Every attempt logs exactly one injected decision; not all of them are faults.
    assert report["actions"]["injected"] == report["actions"]["attempt"]
    assert sum(report["faults"].values()) <= report["actions"]["injected"]
    assert report["entries"] == sum(report["actions"].values())
    for info in report["steps"].values():
        assert info["status"] in {None, "succeeded", "exhausted", "aborted"}


def test_summarize_reports_tampering_without_crashing():
    chain = chain_for("invoice", "clean")
    chain.entries[0].payload["step"] = "tampered"
    report = summarize(chain)
    assert report["verified"] is False
    assert report["failure"]["seq"] == 0
    assert "tampered" in report["steps"]


def test_diff_of_identical_runs_is_empty():
    left = chain_for("invoice", "hostile", 7)
    right = chain_for("invoice", "hostile", 7)
    report = diff_chains(left, right)
    assert report["identical"] is True
    assert report["diverge_at"] is None
    assert report["entries"] == len(left.entries)


def test_diff_finds_the_first_divergent_entry():
    left = chain_for("invoice", "hostile", 7)
    right = chain_for("invoice", "hostile", 8)
    report = diff_chains(left, right)
    assert report["identical"] is False
    assert report["diverge_at"] is not None
    assert report["left"]["action"] == report["right"]["action"] == "injected"
    assert report["left"] != report["right"]


def test_diff_reports_a_shorter_chain():
    left = chain_for("invoice", "clean")
    right = AuditChain()
    report = diff_chains(left, right)
    assert report["identical"] is False
    assert report["diverge_at"] == 0
    assert report["right"] is None
    assert "left chain has more entries" in report["reason"]


def test_diff_of_identical_empty_chains():
    report = diff_chains(AuditChain(), AuditChain())
    assert report["identical"] is True
    assert report["diverge_at"] is None
