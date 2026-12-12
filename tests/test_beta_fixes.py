"""Problems found by driving the real commands."""

import json
import subprocess
import sys

import pytest

from playbook import __main__ as cli
from playbook import elicit, ingest as ing, learn, mcp_server, review, store
from playbook.decisions import Decision
from playbook.judgment import ASK
from tests.test_beta_loop import home, sim_checks  # noqa: F401


def rl(*rules, kind="plain features, rulelist"):
    return {"basis": {"fitted_with": kind}, "rules": [{"when": list(w), "then": t, "support": "9/9", "thin_evidence": False} for w, t in rules]}


def test_the_review_of_an_always_rule_does_not_survive_a_change_to_the_rules_above_it():
    before = rl((["spikes > 1.5"], "Stop run"), (["always"], "none"))
    learn.apply_reviews(before, {}, [])
    reviews = {r["key"]: {"status": "approved"} for r in before["rules"]}
    again = rl((["spikes > 1.5"], "Stop run"), (["always"], "none"))
    learn.apply_reviews(again, reviews, [])
    assert [r["status"] for r in again["rules"]] == ["approved", "approved"]  # identical list: reviews apply
    without = rl((["always"], "none"))  # a later fit lost the stop rule: the same words now mean something else
    learn.apply_reviews(without, reviews, [])
    assert without["rules"][0]["status"] == "unreviewed"
    other = rl((["spikes > 3.5"], "Stop run"), (["always"], "none"))
    learn.apply_reviews(other, reviews, [])
    assert [r["status"] for r in other["rules"]] == ["unreviewed", "unreviewed"]


def test_tree_leaves_keep_the_simple_key():
    tree = rl((["spikes <= 1.5"], "none"), (["spikes > 1.5"], "Stop run"), kind="plain features, tree")
    learn.apply_reviews(tree, {}, [])
    assert tree["rules"][1]["key"] == "spikes > 1.5 -> Stop run"


def test_an_edit_that_swallows_the_rules_below_it_is_warned_about(home):
    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    review.approve_all(say=lambda *a: None)
    data, decisions = review.load()
    review.set_review(data, decisions, 0, "approved", ["spikes > -1"])  # now covers every check
    said = review.shadowed(store.read_judgment()["judgment"], decisions)
    assert said and "no longer decides" in said[0]


def test_end_of_input_at_any_prompt_is_a_sentence_and_keeps_what_was_saved(home, monkeypatch, capsys):
    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    code = ("import sys\nsys.stdin.isatty = lambda: True\nfrom playbook.__main__ import main\nsys.exit(main(['review']))\n")
    import os

    done = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL, capture_output=True, text=True, env={**os.environ, "PLAYBOOK_HOME": str(home)})
    assert done.returncode == 1 and "Traceback" not in done.stderr and "no keyboard" in done.stderr.lower()
    done = subprocess.run([sys.executable, "-m", "playbook", "log"], stdin=subprocess.DEVNULL, capture_output=True, text=True, env={**os.environ, "PLAYBOOK_HOME": str(home)})
    assert done.returncode == 1 and "Traceback" not in done.stderr


def test_a_log_command_with_a_non_number_fails_at_once(home, capsys):
    assert cli.main(["log", "--run", "z", "spikes=x", "--did", "nothing"]) == 1
    assert "number" in capsys.readouterr().err and not (home / "checks.jsonl").exists()


def test_mcp_judge_shows_steps_as_steps_and_survives_a_silly_time(home):
    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    review.approve_all(say=lambda *a: None)
    store.add_checks([store.make_check("s1", {"spikes": 1, "batch_size": 256, "loss": 1}, "none", at=4200, id="step"),
                      store.make_check("s2", {"spikes": 1, "batch_size": 256, "loss": 1}, "none", at=5e14, id="huge")])
    out = mcp_server.advise({"spikes": 1, "batch_size": 256, "loss": 1}, run="s1")
    assert out["previous_check"]["at"] == "step 4200" and "1969" not in json.dumps(out)
    out = mcp_server.advise({"spikes": 1, "batch_size": 256, "loss": 1}, run="s2")
    assert out["previous_check"]["at"].startswith("time ")


def test_an_unexpected_failure_in_a_tool_is_a_short_tool_error(home, monkeypatch):
    import asyncio

    from mcp import Client

    monkeypatch.setattr(mcp_server, "advise", lambda *a, **k: 1 / 0)

    async def go():
        async with Client(mcp_server.build_server()) as c:
            return await c.call_tool("judge", {"readouts": {"spikes": 1}})

    res = asyncio.run(go())
    assert res.is_error and len(res.content[0].text) < 300 and "Traceback" not in res.content[0].text and "could not answer" in res.content[0].text


def _ready(home):
    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    review.approve_all(say=lambda *a: None)


def test_judge_takes_plain_arguments_that_survive_powershell_quoting(home, capsys):
    _ready(home)
    assert cli.main(["judge", "spikes=3", "batch_size=256", "loss=1", "--first-check"]) == 0
    out = capsys.readouterr().out
    assert "Answer:" in out and "{" not in out
    assert cli.main(["judge", "--run", "r05", "spikes=3", "batch_size=256", "loss=1", "--json"]) == 0
    got = json.loads(capsys.readouterr().out)
    assert got["previous_check"]["run"] == "r05" and got["outcome"]
    assert cli.main(["judge", "--run", "r05", "spikes=3", "batch_size=256", "loss=1"]) == 0
    assert "Previous check used: run r05" in capsys.readouterr().out
    # the flag takes pairs without swallowing the current readouts that follow it
    assert cli.main(["judge", "--previous-values", "batch_size=256,spikes=1", "spikes=3", "batch_size=256", "--fact", "warmup=no", "--json"]) == 0
    capsys.readouterr()
    assert cli.main(["judge", "spikes=x"]) == 1 and "number" in capsys.readouterr().err


def test_the_json_flags_and_output_still_work_when_rules_are_given(home, tmp_path, capsys):
    _ready(home)
    assert cli.main(["judge", "--rules", str(store.judgment_path()), "--readouts", '{"spikes": 3, "batch_size": 256, "loss": 1}', "--first-check"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"]


def test_an_edit_naming_something_never_seen_is_refused_with_the_known_names(home):
    _ready(home)
    said = []
    script = iter(["e", "spike > 2", "q"])
    review.review_rules(lambda p: next(script), said.append)
    text = " ".join(said)
    assert "spike" in text and "spikes" in text and "batch_size" in text
    assert [r["status"] for r in store.read_judgment()["judgment"]["rules"]] == ["approved"] * len(store.read_judgment()["judgment"]["rules"])


def test_ingest_names_the_columns_it_ignored_and_a_missing_file_reads_plainly(home, tmp_path):
    p = tmp_path / "c.csv"
    p.write_text("run,time,action,spikes,notes,status\nr1,1,none,2,fine,ok\nr1,2,Stop run,3,bad,ok\n", encoding="utf-8")
    res = ing.ingest(p)
    assert "notes" in res.summary() and "status" in res.summary()
    with pytest.raises(store.UserError) as err:
        ing.ingest(tmp_path / "nope.csv")
    assert "Errno" not in str(err.value) and "nope.csv" in str(err.value)


def test_review_questions_name_the_run_and_the_time_not_zero_seconds():
    d = Decision(session="r05/c1", t0=0.0, t1=0.0, window="step 4200", readouts={"x": 1.0}, outcome="none", features={"x": 1.0})
    q = elicit.Question(d, "Stop run", [], [])
    assert "at 0s" not in q.text() and "r05" in q.text() and "step 4200" in q.text()
    old = Decision(session="s1", t0=0.0, t1=12.0, window=None, readouts={}, outcome="none")
    assert "(at 12s)" in elicit.Question(old, "x", [], []).text()


def test_edits_naming_a_change_a_fact_or_a_word_are_accepted(home):
    _ready(home)
    from playbook import learn
    names = learn.known_names(store.read_judgment()["judgment"])
    assert "spikes" in names and "batch_size" in names
    assert learn.check_conditions(["changed_batch_size > 0.5", "spikes > 1"], names) == ["changed_batch_size > 0.5", "spikes > 1"]
