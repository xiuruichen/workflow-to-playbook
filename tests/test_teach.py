"""teach: a rule said in words becomes conditions judge can read, or a coding rule, or a question."""

import pytest

from playbook import events as ev, teach
from playbook.learn import check_conditions

KNOWN = ["spikes", "batch_size", "gpu_util", "loss"]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "pb"))


@pytest.mark.parametrize("text,when,then", [
    ("stop at 2 or more spikes unless the batch size just changed", ["spikes > 1.5", "changed_batch_size <= 0.5"], "stop"),
    ("restart if gpu util is under 40", ["gpu_util <= 39.5"], "restart"),
    ("leave it alone during warmup", ["warmup > 0.5"], "none"),
    ("stop the run when loss is over 3", ["loss > 3.5"], "stop"),
    ("kill it if gpu util is at most 10", ["gpu_util <= 10"], "stop"),
    ("stop at at least 3 spikes", ["spikes > 2.5"], "stop"),
])
def test_run_rules_become_conditions(text, when, then):
    got = teach.parse(text, KNOWN)
    assert got == {"kind": "run", "when": when, "then": then}
    check_conditions(got["when"])


def test_unknown_readout_is_a_question_not_a_guess():
    got = teach.parse("stop if the temperature is over 90", KNOWN)
    assert got["kind"] == "question" and "temperature" in got["question"] and "gpu_util" in got["question"]


def test_coding_rule_and_unclear():
    got = teach.parse("never force push", KNOWN)
    assert got["kind"] == "coding" and got["stated"].when == {"cmd": "git push", "flag": "--force"}
    assert teach.parse("hello there", KNOWN)["kind"] == "question" and teach.parse("", KNOWN)["kind"] == "question"


def test_teach_confirms_then_stores_and_run_rules_have_judgment_shape():
    out, asked = [], []
    assert teach.teach("restart if gpu util is under 40", False, None, lambda p: (asked.append(p), "n")[1], out.append) == 1
    assert ev.read_guidance() == [] and "gpu_util <= 39.5" in out[0]
    assert teach.teach("restart if gpu util is under 40", True, None, None, out.append) == 0
    g = ev.read_guidance()[0]
    assert g.origin == "taught" and g.status == "approved" and g.when == {"run": ["gpu_util <= 39.5"], "then": "restart"}
    assert teach.run_rules() == [{"when": ["gpu_util <= 39.5"], "then": "restart", "status": "approved", "edited": True, "taught": True, "support": "0/0", "thin_evidence": False}]
    teach.teach("restart if gpu util is under 40", True, None, None, out.append)  # saying it twice stores it once
    assert len(ev.read_guidance()) == 1


def test_taught_coding_rule_is_approved_and_not_a_run_rule():
    teach.teach("never push to main", True, "/work/shop", None, lambda *_: None)
    g = ev.read_guidance()[0]
    assert g.status == "approved" and g.scope == ev.project_key("/work/shop") and g.action == "ask" and teach.run_rules() == []


def test_question_stores_nothing():
    out = []
    assert teach.teach("blah", True, None, None, out.append) == 1 and ev.read_guidance() == []
