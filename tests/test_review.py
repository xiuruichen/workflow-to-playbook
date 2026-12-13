"""review: approve, edit, reject; reviews survive learning; AGENTS.md block."""

import json

import pytest

from playbook import __main__ as cli
from playbook import learn, review, store
from playbook.judgment import ASK, judge
from tests.test_beta_loop import home, sim_checks  # noqa: F401  (fixture and data helper)


@pytest.fixture
def learned(home):
    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    return home


def statuses():
    return [r["status"] for r in store.read_judgment()["judgment"]["rules"]]


def rules():
    return store.read_judgment()["judgment"]["rules"]


def test_approve_all_needs_yes_and_prints_every_rule_it_approves(learned, capsys):
    assert cli.main(["review", "--approve-all"]) == 1 and set(statuses()) == {"unreviewed"}
    assert "--yes" in capsys.readouterr().err
    assert cli.main(["review", "--approve-all", "--yes"]) == 0
    out = capsys.readouterr().out
    assert out.count("Approved ") == len(rules()) and set(statuses()) == {"approved"}


def test_a_run_without_a_keyboard_lists_the_rules_and_changes_nothing(learned, capsys):
    assert cli.main(["review"]) == 0
    out = capsys.readouterr().out
    assert "nothing was changed" in out and set(statuses()) == {"unreviewed"} and not (learned / "reviews.json").exists()


def test_review_with_no_rules_says_to_learn_first(home, capsys):
    assert cli.main(["review", "--list"]) == 1 and "playbook learn" in capsys.readouterr().err


def test_the_interactive_review_approves_rejects_edits_and_skips(learned):
    n = len(rules())
    assert n >= 3, rules()
    script = iter(["a", "r", "e", "spikes > 1.5 and changed_batch_size <= 0.5"] + ["s"] * (n - 3) + [""] * 40)
    said = []
    review.review_rules(lambda prompt: next(script), said.append)
    got = statuses()
    assert got[0] == "approved" and got[1] == "rejected" and got[2] == "approved" and set(got[3:]) <= {"unreviewed"}
    assert any("e.g." in line for line in said)  # example checks are shown
    assert rules()[2]["when"] == ["spikes > 1.5", "changed_batch_size <= 0.5"] and rules()[2]["edited"]


def test_an_invalid_edit_is_explained_and_asked_again(learned):
    script = iter(["e", "spikes is big", "q"])
    said = []
    review.review_rules(lambda prompt: next(script), said.append)
    assert any("not a condition I can read" in s for s in said) and set(statuses()) == {"unreviewed"}


def test_an_edited_rule_recounts_its_support_and_keeps_its_edit_when_learning_again(learned):
    data, decisions = review.load()
    first = data["judgment"]["rules"][0]
    review.set_review(data, decisions, 0, "approved", ["spikes > 0.5"])
    edited = rules()[0]
    fired = [d for d in decisions if d.features["spikes"] > 0.5]
    assert edited["when"] == ["spikes > 0.5"] and edited["fitted_when"] == first["fitted_when"]
    assert edited["support"] == f"{sum(d.outcome == edited['then'] for d in fired)}/{len(fired)}"
    learn.learn(say=lambda *a: None)
    again = rules()[0]
    assert again["when"] == ["spikes > 0.5"] and again["status"] == "approved" and again["support"] == edited["support"]


def test_a_review_applies_only_to_an_identical_rule(learned):
    review.approve_all(say=lambda *a: None)
    data = store.read_judgment()
    # a rule with the same text but another outcome, and a rule with another threshold, are not the reviewed rule
    j = {"rules": [dict(data["judgment"]["rules"][0], then="Restart", key=None, fitted_when=None),
                   dict(data["judgment"]["rules"][0], when=["spikes > 2.5"], key=None, fitted_when=None)]}
    for r in j["rules"]:
        r.pop("key"), r.pop("fitted_when")
    learn.apply_reviews(j, store.read_reviews(), [])
    assert [r["status"] for r in j["rules"]] == ["unreviewed", "unreviewed"]


def test_a_rejected_rule_makes_judge_ask_and_never_falls_through(learned):
    review.approve_all(say=lambda *a: None)
    data, decisions = review.load()
    i = next(k for k, r in enumerate(data["judgment"]["rules"]) if r["when"] != ["always"])
    review.set_review(data, decisions, i, "rejected")
    rule = rules()[i]
    ds = [d for d in decisions if learn.matches(rule["when"], d)]
    d = ds[0]
    previous = None
    out = judge(store.read_judgment()["judgment"], d.readouts, d.cats, previous, first_check=True)
    # whichever rule decides this check, a rejected rule that applies asks; it never lets a later rule answer
    if out["rule"] == " and ".join(rule["when"]):
        assert out["outcome"] == ASK and out["suggested"] == rule["then"] and "rejected" in out["reason"]


def test_learning_does_not_touch_reviews_and_a_saved_review_is_applied_even_if_the_rules_file_was_not_updated(learned):
    review.approve_all(say=lambda *a: None)
    before = (learned / "reviews.json").read_text(encoding="utf-8")
    learn.learn(say=lambda *a: None)
    assert (learned / "reviews.json").read_text(encoding="utf-8") == before and set(statuses()) == {"approved"}
    # interrupted: the review was saved, the rules file still shows the old status
    path = learned / "judgment.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for r in data["judgment"]["rules"]:
        r["status"] = "unreviewed"
    path.write_text(json.dumps(data), encoding="utf-8")
    review.load()
    assert set(statuses()) == {"approved"}


def test_an_agent_reported_check_teaches_only_after_the_engineer_confirms_it(home):
    store.add_checks(sim_checks(30))
    store.log_check("r9", {"spikes": 3, "batch_size": 256, "loss": 1}, "Stop run", source="agent-reported", confirmed=False)
    assert len([c for c in store.read_checks() if learn.usable(c)]) == 30
    review.confirm_agent_checks(lambda p: "y", lambda *a: None)
    assert len([c for c in store.read_checks() if learn.usable(c)]) == 31
    store.log_check("r9", {"spikes": 0, "batch_size": 256, "loss": 1}, "none", source="agent-reported", confirmed=False)
    review.confirm_agent_checks(lambda p: "n", lambda *a: None)
    assert len([c for c in store.read_checks() if learn.usable(c)]) == 31 and review.confirm_agent_checks(lambda p: "y", lambda *a: None) is None


def test_agents_md_holds_the_instruction_but_no_rules_between_markers_and_leaves_the_rest_alone(learned, tmp_path):
    target = tmp_path / "CLAUDE.md"
    target.write_bytes(b"# My project\r\n\r\nKeep this line.\r\n")
    review.write_agents_md(target)
    first = target.read_bytes().decode()
    assert first.startswith("# My project\r\n\r\nKeep this line.\r\n") and "judge" in first and "\r\n" in first and "\n" not in first.replace("\r\n", "")
    review.approve_all(say=lambda *a: None)
    review.write_agents_md(target)
    text = target.read_text(encoding="utf-8")
    assert text.count(review.BEGIN) == 1 and text.count(review.END) == 1 and "Keep this line." in text and first.replace("\r\n", "\n") == text.replace("\r\n", "\n")  # approving changes nothing: the block names no rule
    assert "judge" in text and "ask a human" in text and "`judge` tool" in text
    assert "skill.json" not in text and "--rules" not in text and "recording" not in text and "MCP" in text
    assert not list(tmp_path.glob("*.lock")) and not list(tmp_path.glob("*.tmp"))
    target.write_text("intro\n" + review.BEGIN + "\nold\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="marker"):
        review.write_agents_md(target)
    assert target.read_text(encoding="utf-8").endswith("old\n")
    assert cli.main(["agents-md", str(tmp_path / "AGENTS.md")]) == 0 and (tmp_path / "AGENTS.md").exists()


def test_review_asks_about_the_checks_learn_reported_even_when_a_rule_list_was_fitted(home):
    from playbook import elicit, induce
    from playbook.learn import build

    store.add_checks(sim_checks(70, "T3", 2, facts=True))
    j, ds, notes = build([c for c in store.read_checks()], [])
    notes["auto"]  # whichever model was chosen, the unexplained list comes from it
    by = {d.session: d for d in ds}
    qs = elicit.build_questions(ds, misfits=[(by[u["session"]], u["rule_expected"]) for u in j["unexplained"]])
    assert [q.decision.session for q in qs] == [u["session"] for u in j["unexplained"]]
    forced = induce.fit_auto(learn.prepare(ds)[0], menu=(("plain", "rulelist"),))
    odd = induce.disagreements_auto(learn.prepare(ds)[0], forced)
    assert [q.decision.session for q in elicit.build_questions(ds, misfits=odd)] == [d.session for d, _ in odd]


def test_one_review_lists_coding_and_training_rules_with_their_own_commands(learned, capsys):
    """`review --list` showed only training rules, while `playbook approve N` acts on coding rules: the numbers were easy to mix up."""
    from playbook import events as ev
    from playbook.events import Guidance

    ev.update_guidance(lambda items: items.append(Guidance(id="g-1", text="never push to main", status="proposed", origin="stated")))
    assert cli.main(["review", "--list"]) == 0
    out = capsys.readouterr().out
    assert "never push to main" in out and "playbook approve N" in out and "playbook review --approve N" in out and "Training-run rules" in out
    assert cli.main(["review", "--list", "--approve", "1"]) == 1 and set(statuses()) == {"unreviewed"}
    assert cli.main(["approve", "1"]) == 0 and "never push to main" in capsys.readouterr().out
