"""consult: approved rules that apply, similar past decisions as facts, and the MCP wrappers around it."""

import json

import pytest

from playbook import events as ev, mcp_server
from playbook.consult import consult
from playbook.events import Event, Guidance

CWD = "/work/shop"
KEY = ev.project_key(CWD)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "pb"))


def rule(text, when=None, status="approved", scope=KEY, action="tell", count=1, origin="stated"):
    return Guidance(id="g-" + text[:8], text=text, when=when or {}, action=action, scope=scope, scope_name="shop", status=status, origin=origin, count=count, last=1_790_000_000.0)


def store(*items):
    ev.update_guidance(lambda xs: xs.extend(items))


def test_nothing_known_says_ask():
    out = consult("which database should the cache use?", CWD)
    assert out["rules"] == [] and out["similar"] == [] and out["advice"] == "ask the engineer"


def test_few_approved_rules_all_returned_in_scope_only():
    store(rule("use pnpm here"), rule("never push to main", {"cmd": "git push"}, action="ask"), rule("elsewhere only", scope="other"), rule("not approved", status="proposed"))
    got = consult("add a dependency", CWD)
    assert [r["rule"] for r in got["rules"]] == ["use pnpm here", "never push to main"]
    assert got["rules"][1]["pauses_before"] == "git push" and "Follow the approved rules" in got["advice"]


def test_many_rules_are_chosen_by_fit_or_words():
    store(*[rule(f"keep logging style number {i} stable") for i in range(9)], rule("never force push", {"cmd": "git push", "flag": "--force"}, action="ask"), rule("prefer table driven tests for parsers"))
    got = consult("pick a layout for parser tests", CWD)
    assert [r["rule"] for r in got["rules"]] == ["prefer table driven tests for parsers"]
    got = consult("publish my branch", CWD, command="git push --force origin fix")
    assert any(r["rule"] == "never force push" for r in got["rules"])


def test_similar_decisions_same_project_first_and_unrelated_returns_nothing():
    q = "Which queue library should we use for background jobs?"
    ev.add_events([
        Event(id="a1", t=1_790_000_000.0, session="s", project="other", project_name="blog", kind="answered", question=q, options=["celery", "rq"], chosen="rq"),
        Event(id="a2", t=1_780_000_000.0, session="s", project=KEY, project_name="shop", kind="answered", question="Which queue library for the background jobs?", options=["celery", "dramatiq"], chosen="dramatiq"),
        Event(id="a3", t=1_790_000_100.0, session="s", project=KEY, project_name="shop", kind="plan_rejected", reason="the plan renames every css class, far too wide"),
    ])
    store(rule("always use a queue library for jobs", status="proposed", count=1))
    got = consult("choose a queue library for background jobs", CWD)
    assert got["similar"][0]["project"] == "shop" and "dramatiq" in got["similar"][0]["what"] and got["similar"][0]["same_project"]
    assert any("said once, not confirmed as a rule" in s.get("status", "") for s in got["similar"])
    assert all("facts" in got["advice"] or "rules" in got["advice"] for _ in [0]) and len(got["similar"]) <= 4
    assert not any("css" in s["what"] for s in got["similar"])
    assert consult("how wide should the gradient on the banner be", CWD)["similar"] == []


def test_mcp_wrappers():
    out = mcp_server.ask_before("pick a cache", CWD)
    assert out["advice"] == "ask the engineer"
    with pytest.raises(mcp_server.UserError):
        mcp_server.ask_before("", CWD)
    with pytest.raises(mcp_server.UserError):
        mcp_server.ask_before(5)
    got = mcp_server.propose_rule("never commit directly to main")
    assert got["status"] == "proposed" and f"playbook approve {got['stored']}" in got["note"]
    assert ev.read_guidance()[0].status == "proposed"
    mcp_server.propose_rule("never commit directly to main")
    assert len(ev.read_guidance()) == 1


def test_descriptions_have_no_copyable_values():
    for doc in (mcp_server.CONSULT_DOC, mcp_server.PROPOSE_DOC):
        assert "e.g." not in doc and "for example" not in doc.lower()


def test_no_project_means_only_rules_for_everywhere():
    store(rule("use pnpm everywhere", scope=ev.GLOBAL), rule("use npm in the shop", scope=KEY))
    assert [r["rule"] for r in consult("add a dependency", None)["rules"]] == ["use pnpm everywhere"]


def test_taught_run_rules_are_not_coding_rules_and_suggestions_are_marked():
    store(rule("stop at 2 or more spikes", origin="taught", when={"run": ["spikes >= 2"], "then": "Stop run"}), rule("never use default exports in the shop", origin="suggested", status="proposed"), rule("never push to main"))
    got = consult("never use default exports in shop modules", CWD)
    assert [r["rule"] for r in got["rules"]] == ["never push to main"]
    assert got["similar"] and "Claude worded" in got["similar"][0]["what"] and "worded by Claude" in got["similar"][0]["status"]


def test_excluded_projects_are_never_returned(tmp_path):
    secret = ev.project_key("/work/secret")
    ev.sources_path().parent.mkdir(parents=True, exist_ok=True)
    ev.sources_path().write_text(json.dumps({"agreed": True, "excluded": [secret]}), encoding="utf-8")
    ev.add_events([Event(id="e1", t=1.0, session="s", project=secret, project_name="secret", kind="answered", question="which queue library should jobs use", options=["rq", "celery"], chosen="rq")])
    store(rule("always use rq for jobs", scope=ev.GLOBAL, origin="stated"))
    ev.update_guidance(lambda items: items[0].evidence.append("e1"))
    got = consult("which queue library should jobs use", CWD)
    assert got["rules"] == [] and got["similar"] == []


def test_the_current_branch_reaches_the_act(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    store(*[rule(f"keep logging style number {i} stable", scope=ev.GLOBAL) for i in range(9)], rule("ask before risky operation", {"cmd": "git push", "branch": "main"}, action="ask", scope=ev.GLOBAL))
    got = consult("publish my work", str(repo), command="git push")
    assert "ask before risky operation" in [r["rule"] for r in got["rules"]]


def test_excluded_parent_covers_subproject(tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    from playbook import transcripts as tr
    from tests.claude_sessions import Session
    s = Session(tmp_path / 'claude', cwd=str(tmp_path / 'shop' / 'api'), sid='s1')
    s.say('which queue library for jobs')
    s.write()
    ev.add_events([Event(id='e1', t=1790000000.0, session='s', project=ev.project_key(str(tmp_path / 'shop' / 'api')), project_name='api', kind='answered', question='which queue library for jobs', options=['rq', 'celery'], chosen='rq')])
    tr.agree([ev.project_key(str(tmp_path / 'shop'))])
    assert consult('which queue library for jobs', str(tmp_path / 'other'))['similar'] == []


def test_one_damaged_rule_does_not_crash_consult():
    store(rule('bad rule', when='git push', action='ask', scope=ev.GLOBAL), rule('use pnpm everywhere', scope=ev.GLOBAL))
    assert [r['rule'] for r in consult('add a dependency', CWD)['rules']] == ['use pnpm everywhere']


def test_left_out_folder_covers_its_subfolder(tmp_path, monkeypatch):
    from playbook import transcripts as tr
    from tests.claude_sessions import Session
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    s = Session(tmp_path / 'claude', cwd='/work/shop/api', sid='a')
    s.answer('Which queue library should background jobs use?', ['celery', 'dramatiq'], 'dramatiq')
    s.write()
    tr.agree([])
    ev.add_events(tr.read_new().events)
    tr.agree([ev.project_key('/work/shop')])
    assert consult('which queue library should background jobs use', '/work/blog')['similar'] == []


def test_consult_silent_after_agreement_withdrawn():
    store(rule('use pnpm everywhere', scope=ev.GLOBAL))
    ev.sources_path().parent.mkdir(parents=True, exist_ok=True)
    ev.sources_path().write_text(json.dumps({'agreed': False, 'excluded': []}), encoding='utf-8')
    assert consult('add a dependency', CWD) == {'rules': [], 'similar': [], 'advice': 'ask the engineer'}


def test_consult_skips_bad_when_without_crashing():
    store(rule('bad rule', when='git push', action='ask'), rule('use pnpm here'))
    got = consult('add a dependency', CWD)
    assert 'use pnpm here' in [r['rule'] for r in got['rules']]


def test_consult_git_dash_c_ignores_this_branch(tmp_path):
    repo = tmp_path / 'repo'
    (repo / '.git').mkdir(parents=True)
    (repo / '.git' / 'HEAD').write_text('ref: refs/heads/main\n')
    store(*[rule(f'keep logging style number {i} stable', scope=ev.GLOBAL) for i in range(9)], rule('ask before risky operation', {'cmd': 'git push', 'branch': 'main'}, action='ask', scope=ev.GLOBAL))
    got = consult('publish my work', str(repo), command='git -C ../other push origin')
    assert 'ask before risky operation' not in [r['rule'] for r in got['rules']]


def test_parent_exclusion_drops_nested(tmp_path, monkeypatch):
    monkeypatch.setenv('PLAYBOOK_HOME', str(tmp_path / 'pb'))
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(tmp_path / 'claude'))
    parent, nested = (tmp_path / 'work', tmp_path / 'work' / 'secretshop')
    (nested / '.git').mkdir(parents=True)
    from playbook import transcripts as tr
    from tests.claude_sessions import Session
    s = Session(tmp_path / 'claude', cwd=str(nested), sid='n1')
    s.answer('Which queue library should jobs use?', ['rq', 'celery'], 'rq')
    s.write()
    tr.agree([])
    ev.add_events(tr.read_new().events)
    tr.agree([ev.project_key(str(parent))])
    assert consult('choose a queue library for jobs', str(tmp_path / 'else'))['similar'] == []


def test_broken_sources_json_fails_closed():
    secret = ev.project_key('/work/secret')
    ev.sources_path().write_bytes(b'{"agreed": true, "excluded": ["' + secret.encode() + b'"], "files": {')
    ev.add_events([Event(id='e1', t=1.0, session='s', project=secret, project_name='secret', kind='answered', question='which queue library should jobs use', options=['rq', 'celery'], chosen='rq')])
    store(rule('always use rq for jobs', scope=ev.GLOBAL))
    ev.update_guidance(lambda items: items[0].evidence.append('e1'))
    got = consult('which queue library should jobs use', CWD)
    assert got['rules'] == [] and got['similar'] == []


def test_one_bad_stored_item_does_not_stop_consult():
    store(Guidance(id='bad', text='bad rule', when='git push', action='ask', scope=ev.GLOBAL, status='approved', origin='stated', last='oops'), rule('always use a queue library for jobs', scope=ev.GLOBAL))
    ev.add_events([Event(id='bad-e', t=1.0, session='s', project=KEY, project_name='shop', kind='rejected', acts='git push'), Event(id='ok', t=2.0, session='s', project=KEY, project_name='shop', kind='answered', question='which queue library should jobs use', options=['rq', 'celery'], chosen='rq')])
    got = consult('which queue library should jobs use', CWD)
    assert [r['rule'] for r in got['rules']] == ['always use a queue library for jobs'] and got['similar']
