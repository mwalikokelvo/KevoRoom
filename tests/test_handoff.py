import pytest

from kevoroom.handoff import coverage, handoff, milestone_gate, validation_contract

CONTRACT = validation_contract([
    {"id": "A1", "feature": "relay", "check": "bad token refused"},
    {"id": "A2", "feature": "relay", "check": "two clients round-trip"},
    {"id": "A3", "feature": "ui", "check": "handoff card renders"},
])


def ready(**kw):
    base = dict(worker="worker-a", feature="relay", completed=["relay wired"],
                left=[], commands=[("pytest -q", 0)], assertions=["A1", "A2"])
    base.update(kw)
    return handoff(**base)


def test_contract_refuses_duplicates_and_empty():
    with pytest.raises(ValueError):
        validation_contract([])
    with pytest.raises(ValueError):
        validation_contract([{"id": "A1", "feature": "x", "check": "y"},
                             {"id": "A1", "feature": "x", "check": "z"}])


def test_coverage_names_missing_unknown_doubled():
    cov = coverage(CONTRACT, {"relay": ["A1", "A9"], "ui": ["A1"]})
    assert cov["missing"] == ["A2", "A3"]
    assert cov["unknown"] == ["A9"] and cov["doubled"] == ["A1"]
    assert cov["complete"] is False


def test_handoff_ready_only_when_nothing_left_or_failed():
    assert ready()["ready_for_validation"] is True
    assert ready(left=["redeploy"])["ready_for_validation"] is False
    assert ready(commands=[("pytest -q", 1)])["failed_commands"] == ["pytest -q"]
    assert ready(followed_procedure=False)["ready_for_validation"] is False


def test_handoff_requires_real_exit_codes_and_no_secrets():
    with pytest.raises(ValueError):
        ready(commands=[("pytest -q", None)])
    with pytest.raises(ValueError):
        ready(completed=["token=abc123secretvalue"])


def test_milestone_passes_with_fresh_validator():
    ui = handoff(worker="worker-b", feature="ui", completed=["card"],
                 left=[], commands=[("pytest -q", 0)], assertions=["A3"])
    gate = milestone_gate(CONTRACT, [ready(), ui], validator="validator-c")
    assert gate["pass"] is True and gate["problems"] == []


def test_milestone_blocks_creator_as_validator_and_gaps():
    gate = milestone_gate(CONTRACT, [ready()], validator="worker-a")
    assert gate["pass"] is False
    assert any("validator must differ" in p for p in gate["problems"])
    assert any("A3" in p for p in gate["problems"])
