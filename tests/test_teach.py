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
    assert teach.run_rules() == [{"when": ["gpu_util <= 39.5"], "then": "restart", "status": "approved", "edited": True, "taught": True, "taught_on": teach.day(g.first), "support": "0/0", "thin_evidence": False}]
    teach.teach("restart if gpu util is under 40", True, None, None, out.append)  # saying it twice stores it once
    assert len(ev.read_guidance()) == 1


def test_taught_coding_rule_is_approved_and_not_a_run_rule():
    teach.teach("never push to main", True, "/work/shop", None, lambda *_: None)
    g = ev.read_guidance()[0]
    assert g.status == "approved" and g.scope == ev.project_key("/work/shop") and g.action == "ask" and teach.run_rules() == []


def test_question_stores_nothing():
    out = []
    assert teach.teach("blah", True, None, None, out.append) == 1 and ev.read_guidance() == []


def test_a_negated_stop_is_never_turned_into_a_stop():
    """"never stop during warmup" and "please don't stop at 2 or more spikes" used to be read as rules that stop."""
    assert teach.parse("never stop during warmup", KNOWN) == {"kind": "run", "when": ["warmup > 0.5"], "then": "none"}
    assert teach.parse("please don't stop at 2 or more spikes", KNOWN)["then"] == "none"
    assert teach.parse("do not restart the server", KNOWN)["kind"] != "run"
    q = teach.parse("stop at 2 or more sparks", KNOWN)
    assert q["kind"] == "question" and "stop at 2 or more spikes" in q["question"]


def test_taught_run_rules_by_project_and_a_same_rule_taught_again():
    teach.teach("restart if gpu util is under 40", True, "/work/shop", None, lambda *_: None)
    assert teach.run_rules() == [] and len(teach.run_rules("/work/shop")) == 1 and teach.run_rules("/work/other") == []
    assert len(teach.run_rules(ev.project_key("/work/shop"))) == 1
    g = ev.read_guidance()[0]
    ev.update_guidance(lambda items: items[0].__setattr__("when", {"run": ["loss > 9.5"], "then": "stop"}))
    teach.teach("restart if gpu util is under 40", True, "/work/shop", None, lambda *_: None)
    assert ev.read_guidance()[0].when == g.when and len(ev.read_guidance()) == 1


def test_taught_text_is_redacted_and_capped():
    teach.teach("restart if gpu util is under 40 api_key=sk-a1b2c3d4a1b2c3d4 " + "please " * 80, True, None, None, lambda *_: None)
    t = ev.read_guidance()[0].text
    assert "sk-a1b2" not in t and len(t) <= ev.MAX_TEXT


def test_distant_negation():
    assert teach.parse('I never want you to stop at 2 or more spikes', KNOWN) == {'kind': 'run', 'when': ['spikes > 1.5'], 'then': 'none'}


def test_comma_number():
    assert teach.parse('restart if batch size is over 1,000', KNOWN) == {'kind': 'run', 'when': ['batch_size > 1000.5'], 'then': 'restart'}


def test_there_is_not_a_fact():
    assert teach.parse('stop when there are 2 or more spikes', KNOWN) == {'kind': 'run', 'when': ['spikes > 1.5'], 'then': 'stop'}


def test_and_joined_conditions():
    got = teach.parse('restart if gpu util is under 40 and loss is over 3', KNOWN)
    assert got['kind'] == 'run' and got['then'] == 'restart' and set(got['when']) == {'gpu_util <= 39.5', 'loss > 3.5'}


def test_keep_it_going():
    assert teach.parse('keep it going if loss is over 3', KNOWN) == {'kind': 'run', 'when': ['loss > 3.5'], 'then': 'none'}


def test_mcp_advise_uses_cwd_project(tmp_path, monkeypatch):
    from playbook import mcp_server
    repo = tmp_path.resolve()
    monkeypatch.chdir(repo)
    teach.teach('stop at 2 or more spikes', True, str(repo), None, lambda *_: None)
    assert mcp_server.advise({'spikes': 3}, first_check=True)['outcome'] == 'stop'


def test_teach_docstring_example():
    assert teach.parse('never use default exports', [])['kind'] == 'coding'


def test_terminate_is_stop():
    assert teach.parse('terminate the run if loss is over 3', ['loss']) == {'kind': 'run', 'when': ['loss > 3.5'], 'then': 'stop'}


def test_compound_and_conditions():
    assert teach.parse('stop if loss is over 3 and gpu util is under 40', ['loss', 'gpu_util']) == {'kind': 'run', 'when': ['loss > 3.5', 'gpu_util <= 39.5'], 'then': 'stop'}


def test_taught_secret_not_in_conditions(home):
    import json
    teach.teach('restart if gpu util is under 40 api_key=supersecret123', True, None, None, lambda *_: None)
    assert 'supersecret123' not in json.dumps([vars(g) for g in ev.read_guidance()])


def test_run_rules_survives_one_corrupt_taught_rule(home):
    bad = ev.Guidance(id='g-bad', text='bad', when={'run': ['loss > 0.5'], 'then': 'stop'}, scope='*', status='approved', origin='taught', first='oops')
    good = ev.Guidance(id='g-good', text='good', when={'run': ['spikes > 1.5'], 'then': 'stop'}, scope='*', status='approved', origin='taught', first=1)
    ev.update_guidance(lambda items: items.extend([bad, good]))
    assert ['spikes > 1.5'] in [r['when'] for r in teach.run_rules()]


def test_teach_refuses_a_project_that_does_not_exist(tmp_path, monkeypatch, capsys):
    from playbook import __main__ as cli
    from playbook import transcripts

    monkeypatch.setattr(transcripts, "projects", lambda: [transcripts.Project("k1", "shop", "/work/shop")])
    assert cli.main(["teach", "--yes", "--project", "nope", "never force push"]) == 1
    assert "nope" in capsys.readouterr().out and ev.read_guidance() == []
    assert cli.main(["teach", "--yes", "--project", "shop", "never force push"]) == 0
    assert ev.read_guidance()[0].scope == ev.project_of("/work/shop")
