"""Where a rule holds, merging of repeats, pauses from an example, order of proposals and `repeats`."""

from __future__ import annotations

import json

import pytest

from playbook import coding, mcp_server
from playbook import events as ev
from playbook.events import Event

DAY = 86400.0
T0 = 1_790_000_000.0


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "store"))


def remark(i, project="p1", session="s1", day=0, text="a remark of the person about how to work"):
    return Event(id=i, t=T0 + day * DAY, session=session, project=project, project_name="shop" if project == "p1" else "blog", kind="said", text=text)


def store(*events):
    ev.add_events(list(events))


def only():
    return ev.read_guidance()


# ---- where a rule holds

def test_everywhere_true_widens_and_false_or_missing_keeps_the_project():
    store(remark("a"), remark("b"), remark("c"))
    coding.suggest("Write dates as 2026-01-31 in notes.", ["a"], everywhere=True)
    coding.suggest("Run the tests with pytest -q in the shop.", ["b"], everywhere=False)
    coding.suggest("Keep the shop checkout code in one module.", ["c"])
    assert [g.scope for g in only()] == [ev.GLOBAL, "p1", "p1"]


@pytest.mark.parametrize("bad", ["yes", 1, [], {}])
def test_wrong_types_give_a_user_error(bad):
    store(remark("a"))
    with pytest.raises(mcp_server.UserError):
        mcp_server.propose_rule("never rebase shared branches", ["a"], bad)
    with pytest.raises(mcp_server.UserError):
        mcp_server.propose_rule("never rebase shared branches", ["a"], None, [["nested"], bad])
    with pytest.raises(mcp_server.UserError):
        coding.suggest("never rebase shared branches", "a")
    with pytest.raises(mcp_server.UserError):
        coding.suggest(["x"], [])
    assert only() == []


# ---- merging

def test_same_rule_again_adds_evidence_and_widens_a_proposal_from_another_project():
    store(remark("a", day=0), remark("b", project="p2", session="s2", day=3))
    first, _ = coding.suggest("Commit in small steps, one change each.", ["a"])
    g, state = coding.suggest("Commit in small steps: one change each.", ["b"])
    assert state == "widened" and len(only()) == 1
    assert g.id == first.id and set(g.evidence) == {"a", "b"} and g.count == 2 and g.scope == ev.GLOBAL and g.last == T0 + 3 * DAY


def test_same_project_again_stays_in_the_project_and_everywhere_true_widens():
    store(remark("a"), remark("b", session="s2", day=1), remark("c", session="s3", day=2))
    coding.suggest("Commit in small steps, one change each.", ["a"])
    assert coding.suggest("Commit in small steps, one change each.", ["b"])[1] == "known" and only()[0].scope == "p1"
    assert coding.suggest("Commit in small steps, one change each.", ["c"], everywhere=True)[1] == "widened" and only()[0].scope == ev.GLOBAL


def test_an_approved_rule_is_never_changed():
    store(remark("a"), remark("b", session="s2", day=2))
    g, _ = coding.suggest("Never rebase shared branches.", ["a"])
    coding.decide([g.n], "approved", lambda *_: None)
    before = only()[0]
    text, scope, when, action = before.text, before.scope, before.when, before.action
    got, state = coding.suggest("Never rebase shared branches!", ["b"], example="git rebase main")
    after = only()
    assert len(after) == 1 and state == "known" and (after[0].text, after[0].scope, after[0].when, after[0].action) == (text, scope, when, action)
    assert set(after[0].evidence) == {"a", "b"} and after[0].count == 2 and after[0].status == "approved"
    got, state = coding.suggest("Never rebase shared branches!", ["b"], everywhere=True)  # wider than the approved one: a proposal of its own
    assert state == "new" and got.scope == ev.GLOBAL and [x.status for x in only()] == ["approved", "proposed"] and only()[0].scope == scope


def test_a_rejected_rule_does_not_come_back_not_even_widened():
    store(remark("a"), remark("b", project="p2", session="s2"))
    g, _ = coding.suggest("Never rebase shared branches.", ["a"])
    coding.decide([g.n], "rejected", lambda *_: None)
    assert coding.suggest("Never rebase shared branches.", ["b"], everywhere=True)[1] == "rejected"
    assert [x.status for x in only()] == ["rejected"]
    out = mcp_server.propose_rule("Never rebase shared branches.", ["b"])
    assert out["stored"] is None and out["status"] == "rejected"


def test_a_forgotten_rule_is_not_proposed_again_from_its_remark():
    store(remark("a"))
    g, _ = coding.suggest("Never rebase shared branches.", ["a"])
    ev.forget(g.n)
    assert coding.suggest("Do not rebase on shared branches at all.", ["a"])[1] == "rejected"


@pytest.mark.parametrize("a,b", [("Always rebase before merging.", "Never rebase before merging."), ("Use pytest instead of unittest.", "Use unittest instead of pytest."),
                                 ("Always add type hints to new functions.", "Never add type hints to new functions."), ("Enable the linter on save.", "Disable the linter on save.")])
def test_opposite_meaning_is_not_merged(a, b):
    store(remark("a"), remark("b", session="s2", day=1))
    coding.suggest(a, ["a"])
    coding.suggest(b, ["b"])
    assert len(only()) == 2


def test_a_rule_approved_in_another_project_does_not_swallow_a_new_proposal_for_this_one():
    store(remark("a"), remark("b", project="p2", session="s2"))
    g, _ = coding.suggest("Commit in small steps, one change each.", ["a"])
    coding.decide([g.n], "approved", lambda *_: None)
    got, state = coding.suggest("Commit in small steps, one change each.", ["b"])
    assert state == "new" and got.scope == "p2" and len(only()) == 2


# ---- the pause from an example

@pytest.mark.parametrize("text,example,when", [
    ("Never force-push.", "git push --force origin main", {"cmd": "git push", "flag": "--force"}),
    ("Never force-push, it rewrites history.", "git push -f origin feature", {"cmd": "git push", "flag": "--force"}),
    ("Never push to main.", "git push origin main", {"cmd": "git push", "branch": "main"}),
    ("Ask me before running terraform apply.", "terraform apply -auto-approve", {"cmd": "terraform apply"}),
    ("Never edit the migrations by hand.", "edit db/migrations/001_init.sql", {"tool": "edit", "path": "db/migrations/*"}),
    ("Never edit package-lock.json.", "edit web/package-lock.json", {"tool": "edit", "path": "package-lock.json"}),
])
def test_example_gives_the_narrowest_pause(text, example, when):
    assert coding.pause_from_example(text, example) == (when, "")


@pytest.mark.parametrize("text,example", [
    ("Never force-push.", "git push origin main"),  # the example is not what the rule forbids
    ("Never force-push.", "git push --force origin main | tee log"),  # a pipeline
    ("Never force-push.", "git push --force origin main && rm -rf build"),
    ("Never force-push.", "rm -rf build"),  # unrelated to the rule
    ("Never push to prod.", "git push origin main"),  # the rule says more than the example shows
    ("Never push to main.", "git push origin dev"),
    ("Never push to main unless I say so.", "git push origin main"),  # an exception
    ("Always use pytest -q.", "pytest -q"),  # not a prohibition
    ("Never rm -rf anything.", "rm -rf build"),  # two short flags together
    ("Never edit package-lock.json.", "edit README.md"),
    ("Never commit .env.", "edit .env"),  # the rule is not about editing
    ("Never edit the migrations.", "edit ../outside/migrations/x.sql"),
    ("Never edit the migrations.", "edit /etc/migrations/x.sql"),
    ("Never force-push.", "git push --force https://user:hunter2secret@host.io/a.git"),  # a secret
    ("Never force-push.", "git push --force --password hunter2secret"),
    ("Never force-push.", ""),
    ("Never force-push.", "x" * 600),
])
def test_example_that_does_not_fit_gives_no_pause(text, example):
    assert coding.pause_from_example(text, example)[0] == {}


def test_a_proposal_with_an_example_pauses_and_shows_what_it_pauses():
    store(remark("a"))
    out = mcp_server.propose_rule("Never force-push.", ["a"], True, "git push --force origin main")
    g = only()[0]
    assert (g.action, g.when, g.status) == ("ask", {"cmd": "git push", "flag": "--force"}, "proposed") and out["pauses_before"] == "git push --force"
    lines = []
    coding.listing(lines.append)
    assert any("pause before: git push --force" in x for x in lines)
    assert "pause_ignored" not in out


def test_a_bad_example_leaves_a_plain_tell_and_says_why():
    store(remark("a"))
    out = mcp_server.propose_rule("Write dates as 2026-01-31 in notes.", ["a"], None, "rm -rf build")
    g = only()[0]
    assert (g.action, g.when) == ("tell", {}) and out["pauses_before"] == "" and out["pause_ignored"]


def test_the_example_is_never_stored():
    store(remark("a"))
    mcp_server.propose_rule("Never force-push.", ["a"], None, "git push --force https://user:hunter2secret@host.io/a.git")
    assert "hunter2secret" not in ev.guidance_path().read_text(encoding="utf-8")


def test_an_example_does_not_replace_the_pause_the_sentence_already_gives():
    store(remark("a"))
    g, _ = coding.suggest("Never push to main.", ["a"], example="git push --force origin dev")
    assert g.when.get("cmd") == "git push" and g.when.get("branch") == "main" or g.when == {}


# ---- order and repeats

def test_proposed_is_strongest_first_and_numbers_do_not_change():
    store(remark("w1", session="a", day=0), remark("s1", session="b", day=1), remark("s2", session="c", day=2), remark("s3", session="d", day=3), remark("m1", session="e", day=9), remark("m2", session="e", day=9))
    coding.suggest("Weak one: ask me before deleting branches.", ["w1"])
    coding.suggest("Strong one: never amend pushed commits.", ["s1", "s2", "s3"])
    coding.suggest("Middle one: keep replies short.", ["m1", "m2"])
    assert [g.n for g in coding.proposed()] == [2, 3, 1]
    assert [g.n for g in only()] == [1, 2, 3]
    lines = []
    coding.listing(lines.append)
    nums = [int(x.split(".")[0]) for x in lines if x.startswith("  ") and x.strip()[0].isdigit()]
    assert nums == [2, 3, 1]


def test_repeats_needs_two_days_or_two_sessions_and_only_proposals():
    store(remark("a", session="s1", day=0), remark("b", session="s1", day=0), remark("c", session="s1", day=0), remark("d", session="s2", day=0), remark("e", session="s3", day=1), remark("f", session="s3", day=5))
    coding.suggest("Never amend pushed commits.", ["a", "b"])  # one session, one day
    coding.suggest("Keep replies short and plain.", ["c", "d"])  # two sessions
    coding.suggest("Ask me before deleting branches.", ["e", "f"])  # two days
    approved, _ = coding.suggest("Never rebase shared branches.", ["a", "e"])
    coding.decide([approved.n], "approved", lambda *_: None)
    got = coding.repeats(ev.read_guidance())
    assert {g.text for g in got} == {"Keep replies short and plain.", "Ask me before deleting branches."}
    assert coding.repeats([]) == [] and ev.repeats(ev.read_guidance(), {}) == []


def test_repeats_is_importable_without_the_heavy_modules():
    import subprocess
    import sys

    code = "import sys, playbook.events as e; assert callable(e.repeats); assert 'playbook.coding' not in sys.modules and 'playbook.stated' not in sys.modules"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_the_tool_answer_has_what_the_skill_shows():
    store(remark("a", session="s1", day=0), remark("b", session="s2", day=2))
    out = mcp_server.propose_rule("Never amend pushed commits.", ["a", "b"], False)
    assert (out["said"], out["sessions"], out["days"], out["where"]) == (2, 2, 2, "only in shop")


# ---- the reader checks word-pattern proposals

def pattern(i="w1", text="never push to main", n=1):
    store(remark(i, text=text))
    coding.merge(coding.propose(ev.read_events()))
    return only()[0]


def test_to_check_lists_unchecked_pattern_proposals_until_the_batch_is_done():
    g = pattern()
    got = mcp_server.past_remarks()
    assert [r["number"] for r in got["to_check"]] == [g.n] and got["to_check"][0]["remark"]
    assert [r["number"] for r in mcp_server.past_remarks()["to_check"]] == [g.n], "given again until the reader says it is done"
    assert "to_check" not in mcp_server.past_remarks([])


def test_not_rules_drops_only_untouched_pattern_proposals():
    a = pattern("w1", "never push to main")
    store(remark("w2", text="never force push"))
    coding.merge(coding.propose(ev.read_events()))
    b = [g for g in only() if g.n != a.n][0]
    coding.decide([b.n], "approved", lambda *_: None)
    t = ev.Guidance(id="t", text="taught", origin="taught", status="approved")
    ev.update_guidance(lambda items: items.append(t))
    got = mcp_server.past_remarks(None, False, [a.n, b.n, 99, 3])
    assert got["dropped"] == [a.n] and {x["number"] for x in got["not_dropped"]} == {b.n, 99, 3}
    assert {g.n: g.status for g in only() if g.n in (a.n, b.n)} == {a.n: "dropped", b.n: "approved"}
    assert coding.proposed() == []
    lines = []
    coding.listing(lines.append)
    assert not any("never push to main" in x for x in lines)
    coding.listing(lines.append, True)
    assert any("never push to main" in x for x in lines)
    coding.merge(coding.propose(ev.read_events()))  # a later scan does not bring it back
    assert coding.proposed() == [] and len(only()) == 3


def test_an_edited_proposal_cannot_be_dropped_and_wrong_types_are_errors():
    g = pattern()
    ev.update_guidance(lambda items: setattr(items[0], "edited", True))
    assert mcp_server.past_remarks(None, False, [g.n])["not_dropped"][0]["number"] == g.n and only()[0].status == "proposed"
    for bad in ("1", [True], ["1"], 1, [1.5]):
        with pytest.raises(mcp_server.UserError):
            mcp_server.past_remarks(None, False, bad)


def test_rewording_with_the_same_remarks_replaces_the_pattern_proposal():
    g = pattern("w1", "never push to main, it breaks the build")
    out = mcp_server.propose_rule("Do not push to main without asking me.", ["w1"], True)
    assert len(only()) == 1 and only()[0].n == g.n and only()[0].origin == "suggested" and only()[0].text.startswith("Do not push") and out["stored"] == g.n
    coding.merge(coding.propose(ev.read_events()))  # the scan does not undo the rewording
    assert only()[0].text.startswith("Do not push") and len(only()) == 1


def test_rewording_never_touches_an_approved_pattern_rule():
    g = pattern()
    coding.decide([g.n], "approved", lambda *_: None)
    mcp_server.propose_rule("Do not push to main without asking me.", ["w1"])
    assert only()[0].text == "never push to main" and only()[0].status == "approved"


def test_the_reader_gets_the_ids_and_one_clean_rule_replaces_several_raw_ones():
    from playbook import mcp_server

    evs = [ev.Event(id=f"s{i}#0", t=1_790_000_000.0 + i * 90_000, session=f"s{i}", project="p1", project_name="shop", kind="said", text=t)
           for i, t in enumerate(["ALWAYS use the short format when you write to me", "from now on always use the short format for text you write to me pls"])]
    ev.add_events(evs)
    ev.update_guidance(lambda items: items.extend(ev.Guidance(id=f"g-{i}", text=e.text, when={}, action="tell", scope="p1", scope_name="shop", origin="stated", evidence=[e.id], count=1, first=e.t, last=e.t)
                                                  for i, e in enumerate(evs)))
    raw = mcp_server.past_remarks()["to_check"]
    assert {i for r in raw for i in r["remark_ids"]} == {e.id for e in evs}
    out = mcp_server.propose_rule("Use the short format in every text written to the engineer.", raw[0]["remark_ids"], True, None, [r["number"] for r in raw])
    live = [g for g in ev.read_guidance() if g.status == "proposed"]
    assert len(live) == 1 and live[0].n == out["stored"] and live[0].scope == ev.GLOBAL and set(live[0].evidence) == {e.id for e in evs}


def test_replaces_never_touches_what_the_person_decided():
    from playbook import mcp_server

    e = ev.Event(id="s1#0", t=1_790_000_000.0, session="s1", project="p1", project_name="shop", kind="said", text="always use pnpm here")
    ev.add_events([e])
    ev.update_guidance(lambda items: items.append(ev.Guidance(id="g-1", text="always use pnpm here", when={}, action="tell", scope="p1", scope_name="shop", status="approved", origin="stated", evidence=[e.id], count=1, first=e.t, last=e.t)))
    n = ev.read_guidance()[0].n
    mcp_server.propose_rule("Write tests before the code.", [], True, None, [n])
    g = next(g for g in ev.read_guidance() if g.n == n)
    assert g.status == "approved" and g.text == "always use pnpm here"


def test_a_rule_that_names_two_commands_pauses_both():
    from playbook.actions import describe, fits

    when, _ = coding.pause_from_example("Do not commit or push; leave finished changes uncommitted in the working tree.", ["git commit -m x", "git push origin main"])
    hit = lambda c: any(fits(when, a) for a in describe("Bash", {"command": c}))  # noqa: E731
    assert hit("git commit -am 'x'") and hit("npm test && git push") and not hit("git status") and not hit("git add -A")
    assert coding.when_text(when) == "git commit or git push"


@pytest.mark.parametrize("rule, examples", [
    ("Do not commit secrets or push to main.", ["git commit -m x", "git push origin main"]),  # says more than every commit
    ("Use sed and perl freely.", ["sed -i x", "perl -i x"]),
])
def test_several_examples_do_not_make_a_pause_wider_than_the_rule(rule, examples):
    when, _ = coding.pause_from_example(rule, examples)
    assert "git commit" not in coding.when_text(when) and "sed" not in coding.when_text(when)


def test_an_ending_with_two_dots_covers_every_such_file():
    from playbook.actions import fits

    assert fits({"tool": "edit", "path": ".gen.go"}, {"tool": "edit", "path": "api/routes.gen.go"}) and not fits({"tool": "edit", "path": ".env"}, {"tool": "edit", "path": "shop.env"})


def test_nearly_the_same_request_in_two_sessions_is_one_repeat():
    store(remark("a", session="s1", text="refresh the ledger file and commit"), remark("b", session="s2", day=1, text="refresh ledger file commit changes"), remark("c", session="s3", day=2, text="rename the login page"))
    rows = coding.repeated()
    assert len(rows) == 1 and rows[0]["sessions"] == 2 and set(rows[0]["remark_ids"]) == {"a", "b"}
    assert {rows[0]["said"], *rows[0]["also_said"]} == {"refresh the ledger file and commit", "refresh ledger file commit changes"}


def test_every_proposal_is_checked_once_more_in_small_groups():
    names = "linter formatter compiler debugger profiler bundler minifier packager validator generator translator".split()
    store(*(remark(f"r{i}", session=f"s{i}", text=f"{name} first, then release") for i, name in enumerate(names)))
    for i, name in enumerate(names):
        coding.suggest(f"Start the {name} before every release.", [f"r{i}"])
    joined = mcp_server.past_remarks([f"r{i}" for i in range(11)])
    assert len(joined["to_check"]) == 11 and joined["to_check_note"] == mcp_server.SECOND_LOOK
    first = mcp_server.past_remarks([])
    assert len(first["to_check"]) == 8 and first["to_check_note"] == mcp_server.SELF_CHECK
    group = [r["number"] for r in first["to_check"]]
    assert [r["number"] for r in mcp_server.past_remarks([])["to_check"]] == group, "a call made twice skips nothing"
    a, b = (first["to_check"][i] for i in (0, 1))
    g, _ = coding.suggest("Before a release, start this tool and read its output.", a["remark_ids"], replaces=[a["number"]])
    second = mcp_server.past_remarks([], not_rules=[b["number"]], checked=group)
    assert g.n == a["number"] and len(second["to_check"]) == 3 and second["dropped"] == [b["number"]]
    assert "to_check" not in mcp_server.past_remarks([], checked=[r["number"] for r in second["to_check"]]) and len(coding.proposed()) == 10


def test_opposite_requests_are_never_one_repeat():
    store(remark("a", session="s1", text="always run the full test suite before committing"), remark("b", session="s2", text="never run the full test suite before committing"),
          remark("c", session="s3", text="enable the strict type checks in builds"), remark("d", session="s4", text="disable the strict type checks in builds"))
    assert coding.repeated() == []


def test_repeats_of_a_long_history_are_found_quickly():
    import time
    store(*(remark(f"e{i}", session=f"s{i}", text=f"fix alpha{i} beta{i} gamma{i} in the test suite") for i in range(5000)))
    start = time.time()
    coding.repeated()
    assert time.time() - start < 20


def test_a_proposal_with_a_damaged_check_value_is_still_given():
    store(remark("a"))
    coding.suggest("Run the linter before every commit.", ["a"])
    ev.update_guidance(lambda items: setattr(items[0], "check", None))
    assert coding.pattern_checks(last=True)[0]


def test_the_reader_cannot_drop_what_was_asked_in_three_sessions():
    store(*(remark(f"r{i}", session=f"s{i}", text=f"page {i} please, no guessing") for i in range(3)), remark("x", session="s9", text="one more time"))
    ids = ["r0", "r1", "r2"]
    a, _ = coding.suggest("Do not guess.", ids)
    _, dropped, refused = coding.pattern_checks(not_rules=[a.n])
    assert dropped == [] and refused[0]["number"] == a.n and "3 or more sessions" in refused[0]["why"]
    c, _ = coding.suggest("Check every claim against the code and keep answers exact.", ids)
    assert coding.pattern_checks(not_rules=[a.n])[1] == [], "the same remarks, but another demand"
    b, _ = coding.suggest("Never guess: check every claim against the code before you answer.", ids)
    assert b.n not in (a.n, c.n)
    assert coding.pattern_checks(not_rules=[a.n])[1] == [a.n], "another proposal says it from the same remarks"
    assert coding.pattern_checks(not_rules=[b.n])[1] == coding.pattern_checks(not_rules=[c.n])[1] == [], "one forbids, the other does not: neither stands for the other"
    once, _ = coding.suggest("Start the linter before every release.", ["x"])
    assert coding.pattern_checks(not_rules=[once.n])[1] == [once.n]


def test_repeated_orders_to_push_can_be_dropped_by_the_reader():
    store(*(remark(f"r{i}", session=f"s{i}", text="push to github please") for i in range(4)))
    g, _ = coding.suggest("When the work is done, push to GitHub.", [f"r{i}" for i in range(4)])
    assert coding.pattern_checks(not_rules=[g.n])[1] == [g.n]


@pytest.mark.parametrize("text, example, better", [
    ("Do not commit or push.", ["git commit", "git push"], "Do not commit or push; leave the changes in the working tree."),
    ("Never edit db/schema.sql.", "edit db/schema.sql", "Do not edit db/schema.sql yourself; pitch the change in chat first."),
])
def test_a_reworded_ban_keeps_its_pause(text, example, better):
    store(remark("a"))
    g, _ = coding.suggest(text, ["a"], example=example)
    assert g.action == "ask"
    h, _ = coding.suggest(better, ["a"], replaces=[g.n])
    assert h.n == g.n and h.action == "ask" and h.when == g.when


def test_a_reworded_rule_that_no_longer_names_the_act_has_no_pause():
    store(remark("a"))
    g, _ = coding.suggest("Do not run npm publish.", ["a"], example="npm publish")
    h, _ = coding.suggest("Write short answers in the chat.", ["a"], replaces=[g.n])
    assert g.action == "ask" and h.action == "tell" and h.when == {}


ROUTINE = ("When you commit, look at the changed files first and group them by topic. " + "Write one short line per commit in the present tense and name the module. " * 3
           + "Never add generated files. Run the slow tests last and tell me which ones failed.")


def test_a_long_text_pasted_in_two_sessions_is_one_routine():
    store(remark("a", session="s1", text=ROUTINE), remark("b", session="s2", text=ROUTINE + " Thanks."), remark("c", session="s3", text="Build the shop page with a cart and a search box. " * 8))
    rows = coding.repeated()
    assert [(r.get("routine"), r["sessions"], r["remark_ids"]) for r in rows] == [(ROUTINE + " Thanks.", 2, ["a", "b"])], "shown whole, its sentences are not listed again"


def test_a_sentence_of_a_routine_that_is_also_said_alone_is_still_listed():
    store(remark("a", session="s1", text=ROUTINE), remark("b", session="s2", text=ROUTINE), remark("c", session="s3", text="Never add generated files."))
    rows = coding.repeated()
    assert "routine" in rows[0] and [r["said"] for r in rows[1:]] == ["Never add generated files."]


def test_the_same_text_pasted_twice_in_one_session_is_no_routine():
    store(remark("a", text=ROUTINE), remark("b", text=ROUTINE))
    assert coding.repeated() == []


def test_many_routines_come_in_several_calls_and_none_is_lost(monkeypatch):
    words = "amber birch cedar delta ember fjord grove heron inlet jetty".split()
    for i, w in enumerate(words):
        text = " ".join(f"{w}{k}" for k in range(220))
        store(remark(f"a{i}", session=f"s{i}", text=text), remark(f"b{i}", session=f"t{i}", text=text))
    seen, calls = [], 0
    clock = iter(range(0, 10**6, 60))
    monkeypatch.setattr(coding.time, "time", lambda: float(next(clock)))
    while rows := coding.repeated(done=calls > 0):
        seen += [r["remark_ids"][0] for r in rows]
        calls += 1
    assert sorted(seen) == sorted(f"a{i}" for i in range(10)) and calls >= 2


def test_a_call_sent_twice_does_not_skip_a_page(monkeypatch):
    words = "amber birch cedar delta ember fjord grove heron inlet jetty".split()
    for i, w in enumerate(words):
        text = " ".join(f"{w}{k}" for k in range(220))
        store(remark(f"a{i}", session=f"s{i}", text=text), remark(f"b{i}", session=f"t{i}", text=text))
    now = [1000.0]
    monkeypatch.setattr(coding.time, "time", lambda: now[0])
    first = coding.repeated()
    now[0] += 60  # the reader worked through the first page
    second = coding.repeated(done=True)
    now[0] += 0.5  # the same call, sent again at once
    assert coding.repeated(done=True) == second
    now[0] += 60
    third = coding.repeated(done=True)
    ids = lambda rows: {r["remark_ids"][0] for r in rows}  # noqa: E731
    assert first and second and not ids(first) & ids(second) and not ids(second) & ids(third)


def test_rules_from_a_routine_are_marked_for_the_last_check():
    store(remark("a", session="s1", text=ROUTINE), remark("b", session="s2", text=ROUTINE), remark("c", session="s3", text="please keep answers short"))
    coding.suggest("When you commit, group the changed files by topic.", ["a", "b"])
    coding.suggest("Keep answers short.", ["c"])
    assert sorted(r.get("routine", False) for r in coding.pattern_checks(last=True)[0]) == [False, True]


def test_a_left_out_project_is_forgotten():
    store(remark("a", text="please keep the changelog short"))
    coding.remarks(done=["a"])
    ev.drop_projects({"p1"})
    assert all("a" not in v for k, v in ev.read_json(ev.remarks_path(), {}).items() if k.startswith("seen"))


def test_no_rule_is_stored_from_remarks_after_the_agreement_was_taken_back():
    from playbook import mcp_server, transcripts
    store(remark("a", text="please keep the changelog short"))
    transcripts.agree([])
    raw = json.loads((mcp_server.home() / "sources.json").read_text(encoding="utf-8"))
    raw["agreed"] = False
    (mcp_server.home() / "sources.json").write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(mcp_server.UserError):
        mcp_server.propose_rule("Keep the changelog short.", ["a"])
    assert only() == []


def test_two_copies_of_a_rule_asked_three_times_are_not_both_dropped():
    store(*(remark(f"r{i}", session=f"s{i}", text="run the linter after every change") for i in range(3)))
    a, _ = coding.suggest("Run the linter after every change you make.", ["r0", "r1", "r2"])
    ev.update_guidance(lambda items: items.append(type(a)(id="copy", text="After every change, run the linter.", evidence=["r0", "r1"], origin="suggested", count=2)))
    b = next(g for g in only() if g.id == "copy")
    assert coding.pattern_checks(not_rules=[a.n, b.n])[1] == [b.n]


def test_an_opposite_rule_is_no_reason_to_drop_one():
    store(*(remark(f"r{i}", session=f"s{i}", text="formatting and deployments") for i in range(3)))
    a, _ = coding.suggest("Format the code after every deployment and update the changelog.", ["r0", "r1", "r2"])
    coding.suggest("Format the code before every deployment and update the changelog.", ["r0", "r1", "r2"])
    assert coding.pattern_checks(not_rules=[a.n])[1] == []


def test_a_sentence_missing_in_the_last_pasting_of_a_routine_is_listed():
    long = ROUTINE + " " + " ".join(f"word{i}" for i in range(60)) + "."
    extra = " Keep the changelog short."
    store(remark("a", session="s1", text=long + extra), remark("b", session="s2", text=long + extra), remark("c", session="s3", text=long))
    assert "Keep the changelog short." in [r.get("said") for r in coding.repeated()]


def test_damaged_reading_lists_do_not_stop_a_remark_from_being_given_again():
    ev.remarks_path().parent.mkdir(parents=True, exist_ok=True)
    ev.remarks_path().write_text(json.dumps({"seen": ["a", ["x"], None, "b"]}), encoding="utf-8")
    ev._read_again({"a"})
    raw = json.loads(ev.remarks_path().read_text(encoding="utf-8"))
    assert raw["seen"] == ["b"]


def test_joining_keeps_a_part_whose_demand_the_joined_rule_lost():
    store(remark("a", session="s1", text="always run the linter before a commit"), remark("b", session="s2", text="put the release notes in docs/CHANGES.md"),
          remark("c", session="s3", text="always lint before you commit"))
    one = coding.suggest("Always run the linter before a commit.", ["a"])[0]
    two = coding.suggest("Put the release notes in docs/CHANGES.md.", ["b"])[0]
    three = coding.suggest("Lint before you commit.", ["c"])[0]
    coding.suggest("Before a commit, run the linter and write release notes.", ["a", "b", "c"], replaces=[one.n, two.n, three.n])
    left = {g.n: g.status for g in ev.read_guidance()}
    assert left[two.n] == "proposed"  # its file was lost in the joined rule
    assert ev.DROPPED in (left[one.n], left[three.n])  # a rewording that keeps the demand still goes


def test_what_counts_as_lost_when_joining():
    assert coding._lost("Never push to main.", "Push to main after tests.")  # the prohibition is gone
    assert coding._lost("Run `make check` first.", "Run the checks first.")
    assert not coding._lost("Always lint before a commit.", "Before every commit, run the linter.")
    assert not coding._lost("Keep answers short.", "Keep your answers short and plain.")
