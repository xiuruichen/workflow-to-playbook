"""Checks proposed from made-up training sessions; precision matters more than recall."""

import pytest

from playbook import runs
from tests.claude_sessions import Session

LOG = "step=1200 loss=3.41 grad_norm=88.2 lr=3e-4 epoch=2"


def session(words, output=LOG, command="python train.py --run_name r7", **kw):
    s = Session("unused", cwd="/work/trainer", sid="abcdef123456")
    s.assistant("started")
    s.call("Bash", {"command": command}, "config", output=output)
    s.say(words, **kw)
    return s.rows


@pytest.mark.parametrize("words,did", [
    ("loss is spiking, lower the learning rate", "Lower learning rate"),
    ("kill it", "Stop run"),
    ("stop the run now", "Stop run"),
    ("stop the training, it diverged", "Stop run"),
    ("restart it from the last checkpoint", "Restart run"),
    ("looks fine, keep it running", "nothing"),
    ("don't stop it, let it run", "nothing"),
    ("fine, leave it alone", "nothing"),
    ("keep it going", "nothing"),
    ("looks fine, let it cook", "nothing"),
    ("great, leave it", "nothing"),
    ("abort this run", "Stop run"),
    ("restart with a fresh seed", "Restart run"),
])
def test_outcome_comes_from_the_persons_words(words, did):
    [c] = runs.propose(session(words))
    assert (c["outcome"], c["run"], c["source"], c["confirmed"], c["why"]) == ("none" if did == "nothing" else did, "r7", "agent-reported", False, words)
    assert c["readouts"]["loss"] == 3.41 and c["readouts"]["grad_norm"] == 88.2 and "lr" in c["readouts"]


@pytest.mark.parametrize("words", [
    "stop the dev server", "kill the server on port 3000", "rerun the tests", "restart the docker container", "thanks, now commit this", "looks good, now write the docs",
    "lower the batch size", "restart the file watcher", "restart the notebook kernel and rerun the plotting cell", "kill that extra terminal tab", "restart the image viewer after the update",
    "restart my editor's spell checker", "kill the docs preview job", "stop the training script from printing so much", "keep that function name but add a docstring", "should I stop it?",
    "if it spikes again, kill it", "change the lr to 0.0003", "leave it for the next sprint", "stop it and restart it with a lower learning rate", "please remember to never stop the run, but stop it", "x " * 200 + "stop it", "",
])
def test_unclear_or_unrelated_makes_none(words):
    assert runs.propose(session(words)) == []


def test_unrelated_coding_session_makes_none():
    s = Session("unused")
    s.say("add a retry to the client")
    s.call("Bash", {"command": "pytest -q"}, output="12 passed in 3s, step=2 loss of precision")
    s.say("stop the dev server")
    s.say("kill it")
    assert runs.propose(s.rows) == []


def test_one_metric_or_counters_only_is_not_a_run():
    assert runs.propose(session("kill it", output="loss=3.2")) == []
    assert runs.propose(session("kill it", output="step=10 epoch=2 lr=0.1")) == []


def test_only_the_next_message_counts_and_only_the_persons():
    rows = session("hmm, what is this?") + session("kill it")[3:]
    assert runs.propose(rows) == []
    assert runs.propose(session("kill it", source="sdk")) == []
    assert runs.propose(session("kill it", origin="peer")) == []
    assert runs.propose(session("kill it", isSidechain=True)) == []


def test_rejection_words_count():
    s = Session("unused")
    s.call("Bash", {"command": "python train.py"}, output=LOG)
    s.call("Bash", {"command": "python train.py --lr 3e-4"}, "rejected", feedback="lower the learning rate first")
    [c] = runs.propose(s.rows)
    assert c["outcome"] == "Lower learning rate"
    s2 = Session("unused")
    s2.call("Bash", {"command": "x"}, output=LOG)
    s2.call("Bash", {"command": "y"}, "rejected")
    assert runs.propose(s2.rows) == []


def test_metric_formats_and_name_fallback():
    for out in ('{"loss": 2.5, "grad_norm": 1.5}', "{'val_loss': 2.5, 'accuracy': 0.8}", "loss: 2.5 | spikes: 3", "gpu_util=97% throughput=1.2e3"):
        [c] = runs.propose(session("kill it", output=out, command="python train.py"))
        assert len(c["readouts"]) == 2 and c["run"] == "trainer-abcdef12"


def test_id_is_stable_and_secrets_are_redacted():
    a = runs.propose(session("looks fine, keep it running, key sk-abcdefghijklmnopqrstuvwxyz123456"))
    b = runs.propose(session("looks fine, keep it running, key sk-abcdefghijklmnopqrstuvwxyz123456"))
    assert a[0]["id"] == b[0]["id"] and "sk-abcdef" not in str(a)


@pytest.mark.parametrize("shown", [
    "step | loss | grad_norm\n3100 | 6.40 | 0.8\n3200 | 6.38 | 0.9", "Epoch 28: val mIoU 0.74, epoch 28 loss 0.3", "| metric | value |\n| grad_norm | 142.6 |\n| loss | 2.0 |",
    "loss=nan grad_norm=12.4", "At step 9200, train loss is 2.18 and still falling.", "epoch=3 reward=12.5 return=3",
])
def test_metric_shapes(shown):
    assert runs.readouts(shown)


@pytest.mark.parametrize("shown", ["return 0", "step=1 epoch=2 lr=0.1", "loss of precision", "loss=nan grad_norm=nan", "let step = 3; return 5"])
def test_not_metrics(shown):
    assert runs.readouts(shown) == {}


def test_negated_and_quoted_instructions_and_screens_in_results_are_not_the_persons_choice():
    """'don't ever stop it' was read as Stop run; a quoted remark and a tool result's text were taken as the person's words."""
    from playbook.runs import outcome, Proposer
    assert outcome("don't ever stop it") == "" and outcome("no need to restart the run") != "Restart run" and outcome("never restart it, just wait") != "Restart run"
    assert outcome("stop it now") == "Stop run" and outcome("don't stop it") == "nothing"
    p = Proposer()
    row = {"type": "user", "origin": {"kind": "human"}, "message": {"content": [{"type": "tool_result", "content": "please stop the run now"}]}}
    assert p._person(row, row["message"]["content"]) == (None, "")
    assert p._person({"type": "user", "origin": {"kind": "human"}, "message": {}}, 'my boss says "stop the run" is silly') == ("my boss says   is silly", "typed")


def test_a_long_log_of_repeated_headers_is_read_once():
    import time

    from playbook.runs import readouts

    began = time.perf_counter()
    readouts("loss|reward\n" * 8000)
    assert time.perf_counter() - began < 2
    assert readouts("step | loss | reward\n1 | 2.5 | 0.1\n2 | 2.25 | 0.2\n")["loss"] == 2.25
