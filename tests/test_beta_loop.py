"""store, log, ingest and learn: the path from an engineer's own checks to rules, on the core install."""

import csv
import json
import random
import subprocess
import sys

import pytest

from playbook import __main__ as cli
from playbook import induce, learn, mlsim, store
from playbook.ingest import ingest
from playbook.judgment import ASK, build_judgment, judge


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "elsewhere"))  # the research Settings read this; the store must not
    return tmp_path / "home"


def sim_checks(n=70, tier="T2", seed=0, run_len=12, words=False, facts=False):
    """Simulated checks as stored records, split into runs of `run_len`."""
    runs = mlsim.make_runs(n, tier, seed)
    ds = mlsim.decisions_for(runs, tier, "senior", seed)
    rng = random.Random(seed)
    out = []
    for i, (r, d) in enumerate(zip(runs, ds)):
        rec = store.make_check(f"r{i // run_len:02d}", {"spikes": r.seen_spikes, "batch_size": r.batch_size, "loss": r.loss}, d.outcome, at=1000.0 + i,
                               id=f"c{i:04d}", words={"vendor": rng.choice(["known", "new"])} if words else None,
                               facts={"warmup": r.warmup} if facts and r.warmup else None)
        out.append(rec)
    return out


def test_the_store_is_where_playbook_home_says_and_ignores_the_research_settings(home):
    store.log_check("r1", {"spikes": 3}, "Stop run")
    assert store.checks_path() == home / "checks.jsonl" and (home / "checks.jsonl").exists()


def test_a_logged_check_is_normalised_redacted_and_valid_json(home):
    rec = store.log_check("r1", {"Batch size": 512, "spikes": 3}, "nothing", why='the "token=abcdefgh12345", it said, password: hunter2hunter2', facts={"Warm up": True})
    line = (home / "checks.jsonl").read_text(encoding="utf-8").splitlines()[0]
    got = json.loads(line)
    assert got["readouts"] == {"batch_size": 512.0, "spikes": 3.0} and got["outcome"] == "none" and got["facts"] == {"warm_up": True}
    assert "abcdefgh12345" not in line and "hunter2hunter2" not in line and rec["id"] == got["id"]
    assert len({store.log_check("r1", {"spikes": 1}, "none")["id"] for _ in range(5)}) == 5


@pytest.mark.parametrize("bad", ["3", None, float("nan"), True])
def test_wrong_typed_readouts_are_refused_plainly(home, bad):
    with pytest.raises(store.UserError):
        store.log_check("r1", {"spikes": bad}, "none")
    assert not (home / "checks.jsonl").exists()


def test_a_damaged_line_stops_the_read_and_names_it_without_changing_the_file(home):
    store.log_check("r1", {"spikes": 1}, "none")
    path = store.checks_path()
    path.write_text(path.read_text(encoding="utf-8") + '{"id": "x", "run": "r1", "time": 1, "readouts": {"spikes"', encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(store.StoreError, match="line 2"):
        store.read_checks()
    with pytest.raises(store.StoreError):
        store.log_check("r1", {"spikes": 2}, "none")  # refuses to glue a new line onto a broken one
    assert path.read_bytes() == before


def test_two_processes_appending_at_once_do_not_corrupt_the_file(home):
    code = ("import sys\nfrom playbook import store\n"
            "for i in range(30):\n    store.log_check(sys.argv[1], {'spikes': float(i)}, 'none')\n")
    env = {**__import__("os").environ, "PLAYBOOK_HOME": str(home)}
    procs = [subprocess.Popen([sys.executable, "-c", code, f"p{k}"], env=env, stderr=subprocess.PIPE) for k in range(4)]
    assert all(p.wait(timeout=120) == 0 for p in procs), [p.stderr.read()[-300:] for p in procs]
    checks = store.read_checks()
    assert len(checks) == 120 and len({c["id"] for c in checks}) == 120


def test_the_log_command_records_a_check_and_asks_for_missing_parts(home, capsys):
    assert cli.main(["log", "--run", "r12", "spikes=3", "batch_size=512", "--did", "Stop run", "--why", "diverging", "--fact", "warmup"]) == 0
    assert cli.main(["log", "--run", "r12", "spikes=0", "vendor=known", "--did", "NOTHING"]) == 0
    first, second = store.read_checks()
    assert first["outcome"] == "Stop run" and first["facts"] == {"warmup": True} and second["outcome"] == "none" and second["words"] == {"vendor": "known"}
    assert cli.main(["log", "--run", "r12", "spikes=3"]) == 1  # no keyboard in the test: says what to give, no traceback
    err = capsys.readouterr().err
    assert "--did" in err and "Traceback" not in err
    assert cli.main(["log", "--run", "r12", "spikes", "--did", "x"]) == 1


def test_log_with_no_arguments_prompts_and_offers_the_last_names(home):
    store.log_check("r7", {"spikes": 1, "batch_size": 256}, "none")
    answers = iter(["3", "", "", "Stop run", "it diverged"])
    prompts = []
    args = cli.argparse.Namespace(cmd="log", values=[], run=None, did=None, why="", fact=[])
    from playbook import beta_cli

    rec = beta_cli._log(args, lambda p: (prompts.append(p), next(answers))[1], print)
    assert rec["run"] == "r7" and rec["readouts"] == {"spikes": 3.0} and rec["outcome"] == "Stop run" and rec["why"] == "it diverged"
    assert any(p.startswith("batch_size") for p in prompts)


def _csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


def test_ingest_checks_csv_skips_blank_actions_and_counts_none_as_a_decision(home, tmp_path):
    path = _csv(tmp_path / "checks.csv", ["run", "time", "action", "spikes", "Batch Size"],
                [["a", 1, "Stop run", 3, 256], ["a", 2, "", 0, 256], ["a", 3, "none", 0, 256], ["b", 1, "nothing", 1, 512], ["b", "x", "none", 1, 512]])
    res = ingest(path)
    assert (res.read, res.used, res.added, res.left_alone) == (5, 3, 3, 2)
    assert "blank action (nobody looked)" in res.skipped and "time is not a number or an ISO date" in res.skipped
    assert {c["outcome"] for c in store.read_checks()} == {"Stop run", "none"} and "batch_size" in store.read_checks()[0]["readouts"]
    again = ingest(path)
    assert (again.added, again.already_there) == (0, 3) and len(store.read_checks()) == 3


def test_ingest_warns_when_no_check_is_a_decision_to_leave_the_run_alone(home, tmp_path):
    path = _csv(tmp_path / "c.csv", ["run", "time", "action", "spikes"], [["a", 1, "Stop run", 3], ["a", 2, "Restart", 2]])
    assert "Warning" in ingest(path).summary()


def test_a_metrics_file_without_actions_is_refused_with_an_explanation(home, tmp_path):
    path = _csv(tmp_path / "metrics.csv", ["step", "loss"], [[i, 1.0] for i in range(5)])
    with pytest.raises(store.UserError, match="nobody looked|no action column"):
        ingest(path)
    assert not store.read_checks()


def test_metrics_and_checks_join_takes_the_latest_metrics_of_the_same_run_at_or_before_each_check(home, tmp_path):
    metrics = _csv(tmp_path / "m.csv", ["run", "time", "loss", "spikes"],
                   [["a", "2026-01-01T00:00:00", 3.0, 0], ["a", "2026-01-01T01:00:00", 2.0, 2], ["a", "2026-01-01T02:00:00", 1.0, 5], ["b", "2026-01-01T00:30:00", 9.0, 7]])
    checks = _csv(tmp_path / "c.csv", ["run", "time", "action"],
                  [["a", "2026-01-01T01:30:00", "Stop run"], ["a", "2026-01-01T00:00:00", "none"], ["b", "2026-01-01T00:10:00", "none"], ["a", "2026-01-01T01:45:00", ""]])
    res = ingest(metrics, checks)
    got = {(c["run"], c["outcome"]): c["readouts"] for c in store.read_checks()}
    assert got == {("a", "Stop run"): {"loss": 2.0, "spikes": 2.0}, ("a", "none"): {"loss": 3.0, "spikes": 0.0}}
    assert res.used == 2 and any("no metrics for run b" in k for k in res.skipped) and "blank action (nobody looked)" in res.skipped


def test_context_is_per_run_and_the_first_check_of_a_run_changed_nothing(home):
    recs = [store.make_check("a", {"x": 1}, "none", at=1, id="1"), store.make_check("b", {"x": 9}, "none", at=2, id="2"),
            store.make_check("a", {"x": 1}, "none", at=3, id="3"), store.make_check("b", {"x": 5, "y": 1}, "none", at=4, id="4"),
            store.make_check("a", {"x": 4, "y": 1}, "none", at=5, id="5")]
    f = {d.session: d.features for d in learn.to_decisions(recs)}
    assert f["a/1"]["changed_x"] == 0.0 and f["b/2"]["changed_x"] == 0.0 and f["b/2"]["delta_x"] == 0.0  # first checks
    assert f["a/3"]["changed_x"] == 0.0  # a's previous check, not b's
    assert f["b/4"]["changed_x"] == 1.0 and f["b/4"]["delta_x"] == -4.0
    assert "changed_y" not in f["b/4"] and "changed_y" not in f["a/5"]  # y was absent at the previous check: unknown, not 0


def test_a_fact_not_mentioned_counts_as_zero_for_fitting_and_unknown_for_judging(home):
    recs = [store.make_check("a", {"x": i}, "none", at=i, id=str(i), facts={"warmup": True} if i == 1 else None) for i in range(6)]
    ds = learn.to_decisions(recs)
    assert [d.features["warmup"] for d in ds] == [0.0, 1.0, 0.0, 0.0, 0.0, 0.0]


def test_agent_reported_checks_do_not_teach_until_confirmed(home):
    checks = sim_checks(30)
    extra = store.make_check("r99", {"spikes": 3, "batch_size": 256, "loss": 1}, "Stop run", source="agent-reported", confirmed=False)
    assert not learn.usable(extra) and learn.usable({**extra, "confirmed": True}) and all(learn.usable(c) for c in checks)


def test_learn_refuses_a_handful_and_says_how_much_is_needed(home, capsys):
    for i in range(4):
        store.log_check("r1", {"spikes": i}, "Stop run" if i % 2 else "none")
    assert cli.main(["learn"]) == 1
    err = capsys.readouterr().err
    assert "at least 6" in err and "Traceback" not in err


def test_learn_with_one_outcome_says_there_is_nothing_to_tell_apart(home, capsys):
    for i in range(8):
        store.log_check("r1", {"spikes": i}, "none")
    assert cli.main(["learn"]) == 1 and "same outcome" in capsys.readouterr().err


def test_the_loop_ingest_learn_write_a_versioned_judgment_with_unreviewed_rules(home, tmp_path, capsys):
    rows = [[c["run"], c["time"], c["outcome"], *c["readouts"].values()] for c in sim_checks(70)]
    path = _csv(tmp_path / "checks.csv", ["run", "time", "action", "spikes", "batch_size", "loss"], rows)
    assert cli.main(["ingest", str(path)]) == 0
    assert cli.main(["learn"]) == 0
    out = capsys.readouterr().out
    assert "Learned from 70 checks" in out and "nothing drives an answer until you approve" in out
    j = store.read_judgment()
    assert j["schema_version"] == 1 and j["rule_version"] == 1 and all(r["status"] == "unreviewed" and r["key"] for r in j["judgment"]["rules"])
    assert j["judgment"]["basis"]["dropped_drifting"] and "loss" in j["judgment"]["basis"]["dropped_drifting"]
    assert cli.main(["learn"]) == 0
    assert store.read_judgment()["rule_version"] == 2 and (home / "judgment.prev.json").exists()
    # judge reads the stored rules by default, and an unreviewed rule never drives the answer
    assert cli.main(["judge", "--readouts", '{"spikes": 3, "batch_size": 512, "loss": 1}', "--first-check"]) == 0
    answer = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert answer["outcome"] == ASK and "unreviewed" in answer["reason"]


def test_drift_is_measured_within_runs_and_on_the_training_part_when_scoring(home):
    # loss falls inside each run but restarts high every run: pooled, a third of the steps go up and it is not flagged; within runs it always falls
    recs = [store.make_check(f"r{r}", {"loss": 5.0 - 0.4 * k, "spikes": (r * 7 + k) % 4}, "Stop run" if (r * 7 + k) % 4 >= 2 else "none", at=r * 100 + k, id=f"{r}-{k}")
            for r in range(14) for k in range(3)]
    ds = learn.to_decisions(recs)
    from playbook import mlfeatures

    assert "loss" not in mlfeatures.drifting(ds) and "loss" in mlfeatures.drifting(ds, learn.run_of)
    assert learn.held_out_accuracy(ds) is not None


VARIANTS = [(r, k) for r in ("plain", "ratios") for k in ("tree", "lookahead", "rulelist")]


@pytest.mark.parametrize("ratios, kind", VARIANTS)
def test_strict_judge_agrees_with_every_fitted_variant_on_complete_training_data(home, ratios, kind):
    checks = sim_checks(80, "T4", 1, words=True, facts=True)
    ds = learn.to_decisions(checks)
    fitted, _ = learn.prepare(ds)
    auto = induce.fit_auto(fitted, menu=((ratios, kind),))
    j = build_judgment(fitted, None, auto=auto, runs=7)
    for r in j["rules"]:
        r["status"] = "approved"
    fact_names = {f for c in checks for f in c.get("facts", {})}
    seen_run, agree = {}, 0
    for d in ds:
        run = learn.run_of(d)
        previous = seen_run.get(run)
        facts = {f: bool(d.features.get(f)) for f in fact_names}
        out = judge(j, d.readouts, d.cats, previous, facts=facts, first_check=previous is None)
        seen_run[run] = d.readouts
        if out["outcome"] == ASK:
            assert "few examples" in out["reason"] or "fits only" in out["reason"], (out, d.readouts)  # thin or poor fit, nothing else
        else:
            assert out["outcome"] == auto.predict(next(x for x in fitted if x.session == d.session)), (out, d.features)
            agree += 1
    assert agree > len(ds) // 2


def test_unexplained_cases_come_from_the_kind_of_model_that_was_chosen(home, monkeypatch):
    ds, _ = learn.prepare(learn.to_decisions(sim_checks(40)))
    auto = induce.fit_auto(ds, menu=(("plain", "rulelist"),))
    seen = []
    real = induce._fit_kind
    monkeypatch.setattr(induce, "_fit_kind", lambda d, kind: (seen.append(kind), real(d, kind))[1])
    induce.disagreements_auto(ds, auto)
    assert set(seen) == {"rulelist"}


def test_a_logged_readout_no_rule_uses_is_not_called_unrecognised(home):
    store.add_checks(sim_checks(70))
    j = learn.build([c for c in store.read_checks()], [])[0]
    assert "loss" in j["basis"]["readouts_seen"] and "loss" not in j["basis"]["observed_ranges"]
    for r in j["rules"]:
        r["status"] = "approved"
    out = judge(j, {"spikes": 0, "loss": 1.0, "typo_name": 3}, first_check=True)
    assert out["unrecognised"] == ["typo_name"]


def test_a_word_never_seen_in_fitting_makes_judge_ask():
    j = {"basis": {"observed_ranges": {}, "words_seen": {"vendor": ["known", "new"]}},
         "rules": [{"when": ["vendor=known > 0.5"], "then": "Approve", "support": "20/20", "thin_evidence": False, "status": "approved"},
                   {"when": ["always"], "then": "none", "support": "20/20", "thin_evidence": False, "status": "approved"}], "stated_by_person": []}
    assert judge(j, {"x": 1}, {"vendor": "known"})["outcome"] == "Approve" and judge(j, {"x": 1}, {"vendor": "new"})["outcome"] == "none"
    out = judge(j, {"x": 1}, {"vendor": "foo"})
    assert out["outcome"] == ASK and "never fitted" in out["reason"]
    del j["basis"]["words_seen"]  # an older file has no record: behaves as before
    assert judge(j, {"x": 1}, {"vendor": "foo"})["outcome"] == "none"


def test_the_beta_modules_import_without_the_heavy_packages():
    code = ("import sys, importlib\nfor m in ('store', 'ingest', 'learn', 'beta_cli'):\n    importlib.import_module('playbook.' + m)\n"
            "loaded = [m for m in ('cv2', 'numpy', 'openai', 'streamlit', 'mcp', 'PIL') if m in sys.modules]\nassert not loaded, loaded\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-600:]


def test_a_check_logged_while_the_engineer_decides_is_not_overwritten(home):
    from playbook import review

    store.log_check("r1", {"spikes": 3}, "Stop run", source="agent-reported", confirmed=False)

    def ask(prompt):
        store.log_check("r2", {"spikes": 1}, "none")  # another process appends while the prompt is open
        return "y"

    review.confirm_agent_checks(ask, lambda *a: None)
    got = store.read_checks()
    assert len(got) == 2 and got[0]["confirmed"] is True and got[1]["run"] == "r2"


def test_a_target_held_open_by_another_program_gives_a_plain_message(home, monkeypatch):
    import os

    def locked(a, b):
        raise PermissionError("in use")

    monkeypatch.setattr(os, "replace", locked)
    monkeypatch.setattr("time.sleep", lambda s: None)
    with pytest.raises(store.StoreError, match="open in another program"):
        store.write_json(store.judgment_path(), {"a": 1})
    assert not list(home.glob("*.tmp"))


def test_the_commands_turn_file_errors_into_a_sentence(home, tmp_path, capsys):
    assert cli.main(["ingest", str(tmp_path)]) == 1
    assert "Traceback" not in capsys.readouterr().err


def test_a_first_check_without_a_readout_the_rule_needs_is_unknown_not_zero():
    j = {"basis": {"observed_ranges": {}}, "rules": [{"when": ["delta_x > -3"], "then": "Stop run", "support": "30/30", "thin_evidence": False, "status": "approved"},
                                                     {"when": ["always"], "then": "none", "support": "30/30", "thin_evidence": False, "status": "approved"}]}
    assert judge(j, {"x": 1}, first_check=True)["outcome"] == "Stop run"
    out = judge(j, {"y": 1}, first_check=True)
    assert out["outcome"] == ASK and out["missing"] == ["readout x"]


def test_listing_the_rules_changes_nothing_on_disk(home, capsys):
    from playbook import review

    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    store.write_reviews({})
    before = {p.name: p.read_bytes() for p in home.glob("*.json")}
    review.listing(lambda *a: None)
    assert cli.main(["review"]) == 0
    assert {p.name: p.read_bytes() for p in home.glob("*.json")} == before


def test_answers_are_redacted_before_they_are_written(home):
    from playbook import elicit

    path = store.answers_path()
    elicit.save_answers([elicit.Answer("r1/x", 0.0, "I was told password: hunter2hunter2, so I waited", "warmup")], path)
    assert "hunter2hunter2" not in path.read_text(encoding="utf-8") and store.read_answers()[0].fact == "warmup"
