"""Found after v0.2.0b1: a name that means both a readout and a stated fact, and the findings of the 2026-12 repository audit that still applied."""

import json

import pytest

from playbook import decisions as dec
from playbook import elicit, induce, ingest, interview, learn, mcp_server, pilot, review, store, study
from playbook.decisions import Decision
from playbook.judgment import InputError


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "home"))
    return tmp_path


@pytest.fixture
def sample(home):
    ingest.ingest(store.write_sample(home / "s.csv"))
    learn.learn(lambda *_: None)
    review.approve_all(lambda *_: None)
    return home


def _rules():
    said = []
    data = learn.learn(said.append)
    return [(r["when"], r["then"], r["support"]) for r in data["judgment"]["rules"]], "\n".join(said)


def _answer(fact, i=5):
    d = learn.to_decisions(store.read_checks())[i]
    return elicit.Answer(d.session, d.t1, "they came late", fact=fact)


# ------------------------------------------------------------------ one name, two meanings

@pytest.mark.parametrize("fact", ["spikes", "Spikes", "changed batch size", "delta spikes"])
def test_an_answer_named_like_a_readout_does_not_replace_the_readout(sample, fact):
    before, _ = _rules()
    store.write_answers([_answer(fact)])
    after, said = _rules()
    assert after == before
    assert store.slug(fact) in said and "not used" in said
    assert store.read_answers()[0].reason == "they came late"  # the words are kept


def test_a_reason_without_a_named_condition_is_enough(sample):
    """In v0.2.0b1 pressing Enter at the optional condition name made every later `learn` stop with an AttributeError."""
    before, _ = _rules()
    for fact in (None, "???"):  # the second as v0.2.0b1 could store it
        store.write_answers([_answer(fact)])
        assert _rules()[0] == before
        assert [s["reason"] for s in store.read_judgment()["judgment"]["stated_by_person"] if s["reason"]] == ["they came late"]


def test_a_stored_fact_named_like_a_readout_does_not_replace_the_readout(sample):
    before, _ = _rules()
    rec = store.make_check("r1", {"loss": 1.0}, "nothing", facts={"spikes": True})
    with open(store.checks_path(), "a", encoding="utf-8") as f:  # as v0.2.0b1 stored it
        f.write(json.dumps(rec) + "\n")
    after, said = _rules()
    assert [r[0] for r in after] == [r[0] for r in before] and "spikes" in said and "not used" in said


def test_judge_refuses_a_fact_that_is_really_a_readout(sample):
    for fact in ("spikes", "Spikes", "changed_batch_size"):
        with pytest.raises(InputError, match="readout"):
            mcp_server.advise({"batch_size": 256}, facts={fact: True}, first_check=True)
    assert mcp_server.advise({"spikes": 3, "batch_size": 256}, facts={"warmup": True}, first_check=True)["outcome"] == "Stop run"


def test_judge_refuses_a_readout_that_is_really_a_fact(home):
    for i in range(24):
        store.log_check(f"r{i}", {"spikes": i % 2 * 3}, "Stop run" if i % 2 and i % 3 else "nothing", facts={"warmup": True} if i % 2 and not i % 3 else None)
    learn.learn(lambda *_: None)
    review.approve_all(lambda *_: None)
    assert any("warmup" in c for r in store.read_judgment()["judgment"]["rules"] for c in r["when"])
    with pytest.raises(InputError, match="fact"):
        mcp_server.advise({"spikes": 3, "warmup": 7}, first_check=True)


def test_logging_refuses_a_name_already_used_the_other_way(sample):
    n = len(store.read_checks())
    with pytest.raises(store.UserError, match="spikes"):
        store.log_check("r1", {"loss": 1.0}, "nothing", facts={"spikes": True})
    store.log_check("r1", {"loss": 1.0}, "nothing", facts={"warmup": True})
    with pytest.raises(store.UserError, match="warmup"):
        store.log_check("r1", {"warmup": 1.0}, "nothing")
    with pytest.raises(store.UserError, match="delta_loss"):
        store.log_check("r1", {"delta_loss": 1.0}, "nothing")
    (sample / "c.csv").write_text("run,time,action,warmup\na,1,none,3\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="warmup"):
        ingest.ingest(sample / "c.csv")
    assert len(store.read_checks()) == n + 1


def test_an_agents_unconfirmed_report_cannot_reserve_a_name(home):
    store.log_check("r1", {"spikes": 1}, "nothing", facts={"loss": True}, source="agent-reported", confirmed=False)
    store.log_check("r1", {"loss": 1.0}, "nothing")
    assert len(store.read_checks()) == 2


def test_review_asks_again_when_the_condition_is_the_name_of_a_readout(tmp_path):
    ds = [Decision(f"r{i}/c", 0, 0, "", {"spikes": float(i % 4)}, "Stop" if i % 4 > 1 and i != 2 else "none", features={"spikes": float(i % 4)}) for i in range(24)]
    replies, said = iter(["it was new", "spikes", "???", "warming up", ""]), []

    def ask(_):
        try:
            return next(replies)
        except StopIteration:
            raise EOFError from None

    pilot.ask_loop(ds, tmp_path / "a.jsonl", ask=ask, say=said.append)
    assert [a.fact for a in elicit.load_answers(tmp_path / "a.jsonl")] == ["warming up"]
    assert any("spikes" in s and "another name" in s for s in said)


# ------------------------------------------------------------------ answers naming one condition (audit 9.2)

def _three():
    return [Decision(f"s{i}", 0, 0, "", {"x": float(i)}, "none", features={"x": float(i)}) for i in range(3)]


def test_answers_naming_one_condition_are_united_on_every_path():
    answers = [elicit.Answer("s0", 0, "a", "warmup", ["s1@0"]), elicit.Answer("s2", 0, "b", "Warmup")]
    for apply in (elicit.apply_answers, interview.apply_union):
        assert [d.features["warmup"] for d in apply(_three(), answers)] == [1.0, 1.0, 1.0]


def test_measuring_the_effect_of_answers_leaves_the_decisions_alone():
    answers = [elicit.Answer("s0", 0, "a", "warmup")]
    for effect in (elicit.effect, interview.effect):
        ds = _three()
        effect(ds, answers)
        assert all(set(d.features) == {"x"} for d in ds)


# ------------------------------------------------------------------ ratios already present (audit 12.1)

def test_fit_auto_gives_the_same_answer_when_ratios_were_added_before():
    ds = study.build(study.domains()["service"], 40, 11).decisions
    clean = induce.fit_auto(ds)
    again = induce.fit_auto(dec.add_ratios([Decision(**{**d.__dict__, "features": dict(d.features)}) for d in ds]))
    assert (again.choice, again.cv, again.rules()) == (clean.choice, clean.cv, clean.rules())


# ------------------------------------------------------------------ files cut short, and messages instead of tracebacks

def test_a_damaged_cached_reply_is_asked_again(settings, monkeypatch):
    from playbook.analyzer import VisionClient

    client = VisionClient(settings)
    monkeypatch.setattr(client, "_call_with_retry", lambda *a, **k: "fresh")
    messages = [{"role": "user", "content": "hi"}]
    assert client.chat(messages) == "fresh"
    path = client._cache_path(messages, None)
    path.write_text('{"model": "x", "con', encoding="utf-8")
    assert client.chat(messages) == "fresh"
    assert json.loads(path.read_text(encoding="utf-8"))["content"] == "fresh"


def test_a_damaged_ocr_cache_is_read_again(tmp_path):
    from playbook.ocr import SessionOCR

    (tmp_path / "ocr.json").write_text('{"a": [', encoding="utf-8")
    assert SessionOCR(tmp_path).cache == {}


def test_a_damaged_answers_file_names_the_line(tmp_path):
    (tmp_path / "e.jsonl").write_text('{"session": "s", "t1": 1, "reason": "r"}\n{"sess', encoding="utf-8")
    with pytest.raises(ValueError, match="line 2"):
        elicit.load_answers(tmp_path / "e.jsonl")


def test_a_damaged_pilot_log_names_the_case(tmp_path):
    p = tmp_path / "log.json"
    p.write_text(json.dumps({"meta": {}, "cases": [{"index": 0, "choice": "act"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="case 1.*readouts"):
        pilot.load_log(p)


def test_an_archived_session_without_decisions_says_to_restore_it(tmp_path):
    p = tmp_path / "20260101-000000.pbx"
    p.write_bytes(b"not readable")
    with pytest.raises(ValueError, match="restore"):
        dec.pool([p])


def test_an_unreadable_env_file_falls_back_to_the_defaults(monkeypatch, capsys):
    from playbook import config

    real = config.Settings

    def broken(**kw):
        if "_env_file" not in kw:
            raise OSError(22, "Invalid argument")
        return real(**kw)

    monkeypatch.setattr(config, "Settings", broken)
    config.get_settings.cache_clear()
    try:
        assert config.get_settings().provider == real(_env_file=None).provider
        assert ".env" in capsys.readouterr().err
    finally:
        config.get_settings.cache_clear()


# ------------------------------------------------------------------ rules that fit noise (found with scripts/usefulness.py)

def _bench():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("usefulness", Path(__file__).resolve().parent.parent / "scripts" / "usefulness.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_an_engineer_who_acts_at_random_gets_questions_not_answers(monkeypatch):
    """Rules fitted to noise look right on the checks they were fitted to. Before this was tested, 70% of later checks got an answer, 64% of them right."""
    monkeypatch.setenv("PLAYBOOK_HOME", "unused")  # restored afterwards; each trial uses its own folder
    u = _bench()
    rows = [u.trial(u.no_habit, 40, s) for s in range(3)]
    assert sum(r["answered"] for r in rows) / 3 < 0.2


def test_a_real_habit_is_answered_and_right_on_runs_never_seen(monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", "unused")
    u = _bench()
    rows = [u.trial(u.spikes_unless_changed, 100, s) for s in range(3)]
    assert sum(r["answered"] for r in rows) / 3 > 0.8 and min(r["right"] for r in rows) > 0.9


def test_a_rule_that_fails_on_checks_left_out_only_suggests(sample):
    data = store.read_judgment()
    rule = data["judgment"]["rules"][1]
    assert rule["tested"] and mcp_server.advise({"spikes": 3, "batch_size": 256}, first_check=True)["outcome"] == "Stop run"
    rule["tested"] = "20/31"
    store.write_json(store.judgment_path(), data)
    out = mcp_server.advise({"spikes": 3, "batch_size": 256}, first_check=True)
    assert out["outcome"] == "ask a human" and out["suggested"] == "Stop run" and "20/31" in out["reason"]
    rule["edited"] = True  # the engineer wrote the rule: their word, not a fit
    store.write_json(store.judgment_path(), data)
    assert mcp_server.advise({"spikes": 3, "batch_size": 256}, first_check=True)["outcome"] == "Stop run"


def test_the_fast_rule_list_counts_a_missing_value_as_below_every_threshold():
    from playbook.rulelist import fit_rulelist

    ds = [Decision(f"s{i}", 0, 0, "", {}, "Stop" if i % 3 == 0 else "none", features={"x": 5.0 + i} if i % 3 == 0 else {"y": float(i)}) for i in range(30)]
    assert [r.texts() for r in fit_rulelist(ds).rules] == [("x > 4",)]


def test_the_judge_description_gives_no_fact_to_copy_and_the_answer_names_the_facts_it_used(sample):
    """A 2B model passed {"warmup": true}, the example in the description, for a run nobody had said that about."""
    assert "{" not in mcp_server.JUDGE_DOC
    data = store.read_judgment()
    data["judgment"]["rules"][1]["when"].append("warmup <= 0.5")
    data["judgment"]["stated_by_person"] = [{"fact": "warmup"}]
    store.write_json(store.judgment_path(), data)
    out = mcp_server.advise({"spikes": 3, "batch_size": 256}, facts={"warmup": False}, first_check=True)
    assert "warmup = false" in out["note"] and "call again without it" in out["note"]
    assert "warmup" not in (mcp_server.advise({"spikes": 0, "batch_size": 256}, facts={"warmup": True}, first_check=True)["note"] or "")


# ------------------------------------------------------------------ real logs are messy: one action under several names, percents, NaN cells

def _cli(*argv):
    from playbook.__main__ import main

    return main(list(argv))


def test_one_action_written_several_ways_can_be_merged_and_reimport_adds_nothing(home, tmp_path, capsys):
    f = tmp_path / "c.csv"
    names = ["kill", "Killed it", "terminated"]
    f.write_text("run,time,action,spikes\n" + "".join(f"r{i},{i},{names[i % 3] if i % 4 > 1 else 'left it'},{i % 4}\n" for i in range(40)), encoding="utf-8")
    assert _cli("ingest", str(f)) == 0
    out = capsys.readouterr().out
    assert "'left it' (20)" in out and "playbook relabel" in out
    for old, new in (("killed IT", "kill"), ("terminated", "kill"), ("left it", "nothing")):
        assert _cli("relabel", old, new) == 0
    assert {c["outcome"] for c in store.read_checks()} == {"kill", "none"}
    assert "playbook learn" in capsys.readouterr().out
    assert ingest.ingest(f).added == 0
    data = learn.learn(lambda *_: None)
    assert data["judgment"]["basis"]["accuracy_on_later_decisions"] == 1.0
    assert _cli("relabel", "nope", "kill") == 1 and "Labels in use: 'kill'" in capsys.readouterr().err


def test_percent_cells_are_numbers_and_nan_cells_are_reported_not_called_text(home, tmp_path):
    f = tmp_path / "c.csv"
    f.write_text("run,time,action,gpu %,loss,note\na,1,none,96%,0.5,hi\na,2,stop,12 %,NaN,yo\na,3,none,97%,N/A,yo\n", encoding="utf-8")
    out = ingest.ingest(f)
    assert [c["readouts"] for c in store.read_checks()] == [{"gpu": 96.0, "loss": 0.5}, {"gpu": 12.0}, {"gpu": 97.0}]
    assert out.ignored == {"note"} and out.not_finite == {"loss": 1} and "--fact loss_is_nan" in out.summary()


# ------------------------------------------------------------------ found by the last check before v0.2.0b2

@pytest.mark.parametrize("fit", [induce.fit, __import__("playbook.rulelist", fromlist=["x"]).fit_rulelist])
def test_a_rule_about_large_numbers_keeps_enough_digits(fit):
    ds = [Decision(f"s{i}", 0, 0, "", {}, "Stop" if i % 10 >= 5 else "none", features={"tokens": 1234560.0 + i % 10}) for i in range(60)]
    conds = [c for cs, _ in induce.leaves(fit(ds)) for c in cs]
    assert conds and all(1234564 <= float(c.split()[-1]) < 1234565 for c in conds)


def test_large_numbers_are_judged_on_the_right_side(home):
    store.add_checks([store.make_check(f"r{i}", {"tokens": 1234560 + i % 10}, "Stop run" if i % 10 >= 5 else "none", at=i) for i in range(60)])
    learn.learn(lambda *_: None)
    review.approve_all(lambda *_: None)
    assert [mcp_server.advise({"tokens": 1234560 + k})["outcome"] for k in range(10)] == ["none"] * 5 + ["Stop run"] * 5


def test_a_file_with_percents_imported_by_the_first_beta_is_not_added_twice(home, tmp_path):
    f = tmp_path / "c.csv"
    f.write_text("run,time,action,loss,gpu\na,1,none,0.5,96%\n", encoding="utf-8")
    old = "i" + __import__("hashlib").sha1(json.dumps(["a", 1.0, "none", [("loss", 0.5)]]).encode()).hexdigest()[:12]
    store.add_checks([store.make_check("a", {"loss": 0.5}, "none", source="import", at=1, id=old)])
    assert ingest.ingest(f).added == 0


def test_a_fact_logged_by_mistake_can_be_deleted(home, capsys):
    bad = store.log_check("a", {"loss": 1}, "nothing", facts={"spikes": True})
    with pytest.raises(store.StoreError, match=bad["id"]):
        store.log_check("a", {"loss": 1, "spikes": 3}, "Stop run")
    assert _cli("data", "--delete-check", bad["id"]) == 0 and not store.read_checks()
    store.log_check("a", {"loss": 1, "spikes": 3}, "Stop run")
    assert _cli("data", "--delete-check", "nope") == 1


def test_confirming_an_agent_report_may_not_give_a_name_two_meanings(home):
    store.log_check("a", {"loss": 1, "warmup": 1}, "Stop run", source="agent-reported", confirmed=False)
    store.log_check("b", {"loss": 1}, "nothing", facts={"warmup": True})
    said = []
    review.confirm_agent_checks(lambda q: "y" if "my decision" in q else "", said.append)
    assert any("was not confirmed" in s for s in said) and not next(c for c in store.read_checks() if c["run"] == "a")["confirmed"]


def test_nan_is_not_replaced_by_an_older_number(home, tmp_path):
    m, c = tmp_path / "m.csv", tmp_path / "c.csv"
    m.write_text("run,time,loss\na,1,0.5\na,2,nan\n", encoding="utf-8")
    c.write_text("run,time,action\na,1,none\na,2,Stop run\n", encoding="utf-8")
    out = ingest.ingest(m, c)
    assert out.used == 1 and "say only nan" in out.summary() and out.not_finite == {"loss": 1}


def test_a_percent_sign_does_not_hide_an_ambiguous_number(home, tmp_path):
    f = tmp_path / "c.csv"
    f.write_text("run;time;action;tokens;gpu\na;1;none;1.234;0,5%\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="1.234"):
        ingest.ingest(f)


def test_relabel_refuses_what_would_lose_information_and_keeps_the_first_label(home):
    store.log_check("z", {"a": 1}, "STOP RUN", source="agent-reported", confirmed=False)
    store.log_check("a", {"a": 1}, "Killed it")
    for old, new in (("nothing", "Stop run"), ("Killed it", "ask a human")):
        with pytest.raises(store.StoreError):
            store.relabel(old, new)
    assert store.relabel("killed it", "Stop run") == (1, "Stop run")
    assert store.read_checks()[-1]["logged_as"] == "Killed it"


def test_what_a_newcomer_stumbled_on(home, tmp_path, capsys):
    """From a blind walk through the README: the stored names, the leave-alone trap, and no way to approve a rule without a keyboard."""
    f = tmp_path / "c.csv"
    f.write_text("run,time,action,grad spikes\n" + "".join(f"r{i},{i},{'killed' if i % 4 > 1 else 'left it'},{i % 4}\n" for i in range(40)), encoding="utf-8")
    out = ingest.ingest(f).summary()
    assert "grad_spikes" in out and "playbook relabel" in out
    store.relabel("left it", "nothing")
    learn.learn(lambda *_: None)
    assert _cli("review", "--approve", "9") == 1 and _cli("review", "--approve", "2") == 0
    assert [r["status"] for r in store.read_judgment()["judgment"]["rules"]] == ["unreviewed", "approved"]
    capsys.readouterr()
    assert _cli("judge", "spikes=3") == 0
    assert "are called: grad_spikes" in capsys.readouterr().out
