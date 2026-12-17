"""coding: proposals from what a person said and decided, merge, review. Made-up events only; the store is a temp folder."""

import sys
import types

import pytest

from playbook import coding, events as ev, store
from playbook.events import Event, Guidance

DAY = 86400.0
T0 = 1_790_000_000.0


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "pb"))


def said(i, text, project="p1", name="shop", t=None):
    return Event(id=f"s{i}", t=t if t is not None else T0 + i * DAY, session="x", project=project, project_name=name, kind="said", text=text)


def call(i, kind, act, project="p1", reason="", prompted_by="", t=None):
    return Event(id=f"c{i}", t=t if t is not None else T0 + i * 60, session="x", project=project, project_name="shop", kind=kind, acts=[act], reason=reason, prompted_by=prompted_by)


PUSH = {"tool": "bash", "cmd": "git push", "flags": ["--force"], "args": []}


def test_repeats_merge_into_one_item_with_count_and_dates():
    got = coding.propose([said(1, "never commit directly to main"), said(2, "we never commit directly to main in this repo"), said(3, "use black everywhere")])
    commit = [g for g in got if "commit" in g.text]
    assert len(commit) == 1 and commit[0].count == 2 and commit[0].first < commit[0].last and commit[0].evidence == ["s1", "s2"]
    assert commit[0].when == {"cmd": "git commit", "branch": "main"} and commit[0].action == "ask" and commit[0].scope == "p1"
    assert got[0] is commit[0]  # the one said twice comes first


def test_global_when_said_in_two_projects_or_everywhere():
    two = coding.propose([said(1, "always run the linter before committing", "p1"), said(2, "always run the linter before committing", "p2", "blog")])
    assert two[0].scope == ev.GLOBAL and two[0].count == 2
    assert coding.propose([said(1, "use black everywhere")])[0].scope == ev.GLOBAL
    assert coding.propose([said(1, "use black for formatting in this repo")])[0].scope == "p1"


def test_one_offs_and_requests_are_not_proposed():
    assert coding.propose([said(1, "don't touch the header in this PR"), said(2, "can you fix the build?"), said(3, "thanks")]) == []


def test_later_contradiction_wins_and_says_so():
    got = coding.propose([said(1, "always add comments to public functions"), said(2, "stop adding comments to public functions")])
    assert len(got) == 1 and got[0].text.startswith("stop") and "replaced" in got[0].note


def test_rejection_reason_is_evidence_and_refers_to_the_act():
    e = call(1, "rejected", {"tool": "bash", "cmd": "git push", "flags": [], "args": []}, reason="no, don't push without asking me")
    got = coding.propose([e])
    assert got and got[0].when == {"cmd": "git push"} and got[0].action == "ask" and "without asking" in got[0].note
    weaker = coding.propose([call(2, "rejected", {"tool": "bash", "cmd": "npm install", "flags": [], "args": []}, reason="we use pnpm in this repo")])
    assert weaker and weaker[0].origin == "stated"


def test_fitted_needs_five_decisions_and_eighty_percent():
    ev_ = [call(i, "rejected", PUSH) for i in range(5)]
    got = coding.propose(ev_)
    assert [g.text for g in got] == ["You usually reject `git push --force`"] or any(g.when == {"cmd": "git push"} for g in got)
    assert all(g.origin == "fitted" and g.action == "ask" for g in got)
    assert coding.propose(ev_[:4]) == []
    mixed = [call(i, "rejected", PUSH) for i in range(4)] + [call(9, "approved", PUSH)]
    assert coding.propose(mixed) == []  # 4 of 5 is 80%, but leaving out a rejection leaves 3 of 4


def test_fitted_ignores_answers_to_our_own_pauses_and_never_approves():
    asked = [call(i, "rejected", PUSH, prompted_by="g-1") for i in range(8)]
    assert coding.propose(asked) == []
    allowed = [call(i, "approved", {"tool": "bash", "cmd": "ls", "flags": [], "args": []}) for i in range(9)]
    assert coding.propose(allowed) == []


def test_fitted_general_pattern_hides_the_flag_pattern():
    got = coding.propose([call(i, "rejected", PUSH) for i in range(6)])
    assert [g.when for g in got] == [{"cmd": "git push"}]


def test_merge_keeps_what_the_person_did():
    first = coding.propose([said(1, "never push to main")])
    items = coding.merge(first)
    n = items[0].n
    ev.update_guidance(lambda xs: [setattr(xs[0], "status", "approved"), setattr(xs[0], "text", "my words"), setattr(xs[0], "edited", True)])
    again = coding.merge(coding.propose([said(1, "never push to main"), said(2, "never push to main")]))
    assert len(again) == 1 and again[0].n == n and again[0].status == "approved" and again[0].text == "my words" and again[0].count == 2
    coding.decide([n], "rejected", lambda *_: None)
    assert coding.merge(coding.propose([said(1, "never push to main"), said(3, "never push to main")]))[0].status == "rejected"
    assert len(ev.read_guidance()) == 1


def test_decide_unknown_number_changes_nothing():
    coding.merge(coding.propose([said(1, "never push to main")]))
    out = []
    assert coding.decide([1, 7], "approved", out.append) == 1
    assert "7" in out[0] and "1" in out[0] and ev.read_guidance()[0].status == "proposed"
    assert coding.decide([1], "approved", out.append) == 0 and ev.read_guidance()[0].status == "approved"


def test_forget_removes_one():
    coding.merge(coding.propose([said(1, "never push to main"), said(2, "use black everywhere")]))
    assert coding.forget(1, lambda *_: None) == 0 and [(g.n, g.status, g.text == "") for g in ev.read_guidance()] == [(1, "rejected", True), (2, "proposed", False)]
    coding.merge(coding.propose([said(1, "never push to main")]))
    assert [g.n for g in ev.read_guidance() if g.status == "proposed"] == [2], "a forgotten rule must not come back from the same remark"
    assert coding.forget(9, lambda *_: None) == 1


def answers(*given):
    it = iter(given)
    return lambda prompt: next(it)


def test_review_walks_through_one_at_a_time():
    coding.merge(coding.propose([said(1, "never push to main"), said(2, "never push to main"), said(3, "use black for formatting in this repo"), said(4, "always write tests first here")]))
    out = []
    coding.review(answers("a", "r", "k", "q"), out.append)
    text = "\n".join(out)
    assert "you said this 2 times" in text and "in shop" in text and "Claude Code will pause before: git push (branch main)" in text and "Claude is told this" in text
    status = {g.n: g.status for g in ev.read_guidance()}
    assert list(status.values()).count("approved") == 1 and list(status.values()).count("rejected") == 1


def test_review_edit_and_scope():
    coding.merge(coding.propose([said(1, "never push to main")]))
    coding.review(answers("e", "never push to main or master, ever", "n", "s", "e", "a"), lambda *_: None)
    g = ev.read_guidance()[0]
    assert g.text.startswith("never push to main or master") and g.action == "tell" and g.scope == ev.GLOBAL and g.status == "approved" and g.edited


from playbook import transcripts as real_transcripts  # noqa: E402


def fake_transcripts(monkeypatch, events=(), checks=()):
    log = []
    res = types.SimpleNamespace(events=list(events), checks=list(checks), unknown=0, recognised=3, finished=1, projects=1, files=2, commit=lambda: log.append("commit"))
    mod = types.ModuleType("playbook.transcripts")
    mod.read_new = lambda again: (log.append(("read", again)), res)[1]
    mod.consent = real_transcripts.consent
    monkeypatch.setitem(sys.modules, "playbook.transcripts", mod)
    return log


def test_scan_needs_agreement(monkeypatch):
    log = fake_transcripts(monkeypatch)
    out = []
    assert coding.scan(False, out.append) == 1 and "playbook connect" in " ".join(out) and not log


def test_scan_reads_nothing_after_consent_is_withdrawn(monkeypatch):
    """sources.json with agreed false but other keys (what disconnect leaves) is not agreement: nothing is read."""
    ev.sources_path().write_text('{"agreed": false, "excluded": [], "files": {"s.jsonl": 99}}', encoding="utf-8")
    log = fake_transcripts(monkeypatch, [said(1, "never push to main")])
    assert coding.scan(False, lambda *_: None) == 1 and not log


def test_scan_stores_proposes_and_commits_last(monkeypatch):
    ev.sources_path().write_text('{"agreed": true}', encoding="utf-8")
    log = fake_transcripts(monkeypatch, [said(1, "never push to main")])
    out = []
    assert coding.scan(True, out.append) == 0
    assert log == [("read", True), "commit"] and len(ev.read_events()) == 1 and len(ev.read_guidance()) == 1
    assert 2 <= len(out) <= 5 and "playbook review" in out[-1]
    coding.scan(False, out.append)  # again: nothing is stored twice
    assert len(ev.read_events()) == 1 and len(ev.read_guidance()) == 1


def test_listing_and_proposed():
    out = []
    coding.listing(out.append)
    assert "Nothing proposed" in out[0]
    coding.merge(coding.propose([said(1, "never push to main")]))
    coding.listing(out.append)
    assert any("1. never push to main" in line for line in out) and len(coding.proposed()) == 1


def _remark_store(tmp_path, monkeypatch):
    from playbook import events as ev

    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "store"))
    ev.add_events([ev.Event(id="a", t=1_790_000_000, session="s", project="p1", project_name="shop", kind="said", text="don't use bin/dev for that, use ./bin/dev-local, bin/dev locks up my laptop"),
                   ev.Event(id="b", t=1_790_000_100, session="s", project="p1", project_name="shop", kind="said", text="thanks"),
                   ev.Event(id="c", t=1_790_000_200, session="s", project="p1", project_name="shop", kind="rejected", reason="please ask before you touch the schema")])
    return ev


def test_remarks_are_given_until_done_and_only_if_they_may_hold_a_preference(tmp_path, monkeypatch):
    """A reader must not get the same messages again at every call, nor chatter."""
    from playbook import coding

    _remark_store(tmp_path, monkeypatch)
    rows, left = coding.remarks(limit=1)
    assert [r["id"] for r in rows] == ["a"] and left == 1
    assert coding.remarks(limit=1)[0] == rows, "an interrupted reading gets the same batch again"
    assert [r["id"] for r in coding.remarks(done=["a"])[0]] == ["c"] and coding.remarks(done=["c"]) == ([], 0) and len(coding.remarks(again=True)[0]) == 2


def test_a_suggested_rule_is_a_proposal_that_quotes_the_person(tmp_path, monkeypatch):
    """Claude words the rule, so the person must see what they really said, and only they can approve it."""
    from playbook import coding

    ev = _remark_store(tmp_path, monkeypatch)
    g, state = coding.suggest("Start the dev server with ./bin/dev-local, never with bin/dev.", ["a"])
    assert (state, g.status, g.scope, g.origin) == ("new", "proposed", "p1", "suggested") and "locks up my laptop" in g.note
    assert coding.suggest("Start the dev server with ./bin/dev-local, never with bin/dev.", ["a"])[1] == "known"
    coding.decide([g.n], "rejected", lambda *_: None)
    assert coding.suggest("Start the dev server with ./bin/dev-local, never with bin/dev.", ["a"])[1] == "rejected"
    assert ev.approved(ev.read_guidance(), "p1") == []
    with pytest.raises(Exception, match="No stored remark"):
        coding.suggest("x y z", ["nope"])


def _approve_all():
    ev.update_guidance(lambda items: [setattr(g, "status", "approved") for g in items])


def test_scan_never_rewrites_an_approved_rule_only_counts_evidence():
    """A second project saying the same used to widen an approved rule to everywhere and replace its text."""
    coding.merge(coding.propose([said(1, "never push to main", "p1")]))
    _approve_all()
    before = ev.read_guidance()[0]
    coding.merge(coding.propose([said(1, "never push to main", "p1"), said(2, "never push to main", "p2", "blog")]))
    after = ev.read_guidance()
    assert len(after) == 1 and after[0].status == "approved" and (after[0].scope, after[0].text, after[0].when) == (before.scope, before.text, before.when)
    assert after[0].count == 2 and after[0].last > before.last


def test_opposite_of_an_approved_rule_is_a_new_proposal_that_retires_it():
    evs = [said(1, "always add comments to public functions")]
    coding.merge(*coding._propose(evs))
    _approve_all()
    evs.append(said(2, "stop adding comments to public functions"))
    coding.merge(*coding._propose(evs))
    old, new = ev.read_guidance()
    assert old.status == "approved" and new.status == "proposed" and f"retires rule {old.n}" in new.note
    out = []
    coding.decide([new.n], "approved", out.append)
    assert [g.status for g in ev.read_guidance()] == ["rejected", "approved"] and "stop adding comments" in out[0]


def test_two_rules_from_one_message_stay_two_rules():
    """Evidence shared by two rules used to make the second overwrite the first."""
    a = Guidance(id="g-a", text="never push to main", when={"cmd": "git push", "branch": "main"}, evidence=["s1"], origin="stated")
    b = Guidance(id="g-b", text="always run the linter before committing", evidence=["s1"], origin="stated")
    assert len(coding.merge([a, b])) == 2


def test_decision_with_no_known_project_does_not_widen_scope():
    got = coding.propose([said(1, "never push to main", "p1"), said(2, "never push to main", "")])
    assert got[0].scope == "p1"


def test_opposite_rules_of_two_projects_are_both_kept():
    got = coding.propose([said(1, "always use npm for the install", "p1"), said(2, "never use npm for the install", "p2", "blog")])
    assert sorted(g.scope for g in got) == ["p1", "p2"]


def test_rules_command_lists_numbers_scope_and_effect(capsys):
    from playbook import __main__ as cli

    coding.merge(coding.propose([said(1, "never push to main")]))
    assert cli.main(["rules"]) == 0
    out = capsys.readouterr().out
    assert "1. never push to main" in out and "pause before" in out


def test_editing_a_rule_moves_its_pause_with_the_words():
    coding.merge(coding.propose([said(1, "never push to main")]))
    coding.review(answers("e", "never push to develop", "y", "a"), lambda *_: None)
    g = ev.read_guidance()[0]
    assert g.status == "approved" and g.action == "ask" and g.when == {"cmd": "git push", "branch": "develop"}


def test_editing_the_command_out_of_a_rule_drops_its_pause():
    coding.merge(coding.propose([said(1, "never push to main")]))
    coding.review(answers("e", "always write short commit messages", "a"), lambda *_: None)
    g = ev.read_guidance()[0]
    assert g.status == "approved" and g.action == "tell" and g.when == {}


def test_suggested_rule_unknown_project_does_not_widen_scope():
    ev.add_events([said(1, 'use ./bin/dev-local here', 'p1'), said(2, 'use ./bin/dev-local here', '')])
    g, _ = coding.suggest('Never use bin/dev, use ./bin/dev-local.', ['s1', 's2'])
    assert g.scope == 'p1'


def test_suggest_opposite_of_approved_is_new():
    ev.add_events([said(1, 'always use the legacy dev server script for local work')])
    ev.update_guidance(lambda xs: xs.append(Guidance(id='g-old', text='never use the legacy dev server script for local work', status='approved', origin='taught')))
    g, state = coding.suggest('always use the legacy dev server script for local work', ['s1'])
    assert state == 'new'


def test_unknown_project_statement_keeps_opposite_projects_separate():
    got = coding.propose([said(1, 'always use npm for the install', 'p1'), said(2, 'always use npm for the install', ''), said(3, 'never use npm for the install', 'p2', 'blog')])
    assert sorted((g.scope for g in got)) == ['p1', 'p2']


def test_later_opposite_retires_earlier():
    a = said(1, 'always add comments to public functions')
    b = said(2, 'stop adding comments to public functions')
    coding.merge(coding.propose([a]))
    coding.merge(*coding._propose([a, b]))
    coding.decide([1], 'approved', lambda *_: None)
    coding.decide([2], 'approved', lambda *_: None)
    assert [(g.n, g.status) for g in ev.read_guidance()] == [(1, 'rejected'), (2, 'approved')]


def test_suggest_opposite_is_new():
    a = said(1, 'always add comments to every public function in the codebase')
    n = said(2, 'never add comments to every public function in the codebase')
    ev.add_events([a, n])
    coding.merge(coding.propose([a]))
    coding.decide([1], 'approved', lambda *_: None)
    g, state = coding.suggest('never add comments to every public function in the codebase', ['s2'])
    assert state == 'new' and g.text.startswith('never')


def test_scan_agreement_change_during_propose(monkeypatch):
    ev.sources_path().write_text('{"agreed": true}', encoding='utf-8')
    fake_transcripts(monkeypatch, [said(1, 'never push to main')])
    real = coding._propose

    def sneaky(evs):
        out = real(evs)
        real_transcripts.agree(['p1'])
        return out
    monkeypatch.setattr(coding, '_propose', sneaky)
    assert coding.scan(False, lambda *_: None) == 1 and ev.read_guidance() == [] and (ev.read_events() == [])


def test_excluding_parent_drops_child_remark(tmp_path, monkeypatch):
    from playbook import coding, connect, transcripts as tr
    from tests.claude_sessions import Session
    monkeypatch.setenv('PLAYBOOK_HOME', str(tmp_path / 'pb'))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    root = tmp_path / 'claude'
    parent = tmp_path / 'work'
    child = parent / 'secret'
    child.mkdir(parents=True)
    s = Session(root, cwd=str(parent), sid='p')
    s.say('hello there team')
    s.write()
    s = Session(root, cwd=str(child), sid='c')
    s.say("don't use bin/dev for that, use ./bin/dev-local, bin/dev locks up my laptop")
    s.write()
    tr.agree([])
    coding.scan(False, lambda *a: None)
    keys, _ = connect.pick(tr.projects(), ['work'])
    tr.agree(sorted(keys))
    assert coding.remarks(again=True)[0] == []


def test_scan_agreement_change_mid_propose_stores_nothing(monkeypatch):
    ev.sources_path().write_text('{"agreed": true, "excluded": [], "gen": "g1"}', encoding='utf-8')
    fake_transcripts(monkeypatch, [said(1, 'never push to main')])
    real = coding._propose

    def slow(events):
        from playbook import transcripts as tr
        tr.agree(['p1'])
        return real(events)
    monkeypatch.setattr(coding, '_propose', slow)
    assert coding.scan(False, lambda *a: None) == 1 and ev.read_guidance() == []


def test_review_rechecks_changed_rule():
    coding.merge(coding.propose([said(1, 'never push to main', 'p1')]))
    calls = []

    def ask(prompt):
        calls.append(1)
        if len(calls) == 1:
            coding.merge(coding.propose([said(1, 'never push to main', 'p1'), said(2, 'never push to main', 'p2', 'blog')]))
            return 'a'
        return 'q'
    coding.review(ask, lambda *a: None)
    assert ev.read_guidance()[0].status == 'proposed'


def test_listing_survives_one_corrupt_rule():
    ev.update_guidance(lambda xs: xs.extend([Guidance(id='bad', text='bad rule', status='proposed', action='ask', when='git push', last='oops'), Guidance(id='ok', text='never push to main', status='proposed')]))
    out = []
    coding.listing(out.append)
    assert 'never push to main' in '\n'.join(out)


def test_totals_prints_counts_and_nothing_written():
    secret = "keep the walrus ledger in the attic folder"
    ev.add_events([said(1, secret, name="walrus-shop"), said(2, secret, name="walrus-shop"),
                   call(3, "approved", PUSH, prompted_by="g-ask"), call(4, "rejected", PUSH, prompted_by="g-ask")])
    ev.update_guidance(lambda xs: xs.extend([
        Guidance(id="g1", text=secret, status="approved", origin="suggested", evidence=["s1", "s2"], edited=True),
        Guidance(id="g2", text="never feed the attic walrus", status="rejected", origin="suggested", evidence=["s1"]),
        Guidance(id="g3", text="walrus rule waiting", status="proposed", origin="suggested", evidence=["s2"]),
        Guidance(id="g4", text="dropped walrus", status=ev.DROPPED, origin="suggested"),
        Guidance(id="g5", text="never feed walruses after six", status="approved", origin="taught"),
        Guidance(id="g6", text="", status="rejected", origin="suggested")]))  # a forgotten rule leaves an empty rejected row
    out = []
    assert coding.totals(out.append) == 0
    text = "\n".join(out)
    assert "walrus" not in text and "attic" not in text and "shop" not in text and "\\" not in text and "PLAYBOOK" not in text.upper().replace("PLAYBOOK 0", "")
    assert "1 waiting, 1 approved (1 of them edited), 1 rejected, 1 left out" in text
    assert "approved of decided: 1/2 = 50%" in text
    assert "pauses answered: 2: let through 1, stopped 1" in text
    assert "rules in force: 2 (1 approved proposals, 1 you taught)" in text


def test_totals_on_a_broken_store_prints_no_path(tmp_path):
    ev.add_events([said(1, "an invented remark")])
    path = ev.events_path() if hasattr(ev, "events_path") else next((tmp_path / "pb").rglob("events.jsonl"))
    with open(path, "a", encoding="utf-8") as f:
        f.write("{not json\n")
    out = []
    assert coding.totals(out.append) == 1
    assert "cannot be read" in out[0] and str(tmp_path) not in out[0] and "events.jsonl" not in out[0]


def test_totals_skips_malformed_session_lines_and_data_delete_removes_them():
    from playbook.base import home
    home().mkdir(parents=True, exist_ok=True)
    (home() / "started.txt").write_text("0123456789abcdef\t2026-12-01\nz\tq\u00e9\nnot a line\n0123456789abcdef\t2026-12-02\nfedcba9876543210\t2026-12-02\n", encoding="utf-8")
    out = []
    coding.totals(out.append)
    assert "sessions since you connected: 2 on 2 days" in "\n".join(out)
    assert "started.txt" in store.OWNED
