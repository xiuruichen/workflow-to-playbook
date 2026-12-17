"""The hook Claude Code runs: it answers fast, never blocks, never allows or denies, and says nothing at all when anything is wrong."""

import io
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from playbook import events, hooks

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def store(tmp_path, monkeypatch):
    h = tmp_path / "home with space"
    h.mkdir()
    monkeypatch.setenv("PLAYBOOK_HOME", str(h))
    (h / "sources.json").write_text('{"agreed": true, "excluded": [], "files": {}}')  # hooks speak only after the engineer agreed
    return h


def put(items):
    events.update_guidance(lambda cur: cur.extend(items))


def rule(i, text, status="approved", scope=events.GLOBAL, action="tell", when=None, last=1.0):
    return events.Guidance(id=i, text=text, status=status, scope=scope, action=action, when=when or {}, last=last)


def feed(monkeypatch, data, capfd=None):
    raw = data if isinstance(data, bytes) else json.dumps(data).encode()
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8"))


def run_main(monkeypatch, capsys, event, data):
    feed(monkeypatch, data)
    code = hooks.main(event)
    out = capsys.readouterr().out
    assert code == 0
    return json.loads(out) if out else None


PUSH = rule("g1", "Never push to main without asking me.", action="ask", when={"cmd": "git push", "branch": "main"})


def test_pre_action_asks_when_an_approved_ask_rule_fits_and_notes_the_pause(store, monkeypatch, capsys):
    put([PUSH])
    cwd = store.parent / "repo"
    (cwd / ".git").mkdir(parents=True)
    (cwd / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    out = run_main(monkeypatch, capsys, "pre-action", {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "cwd": str(cwd), "tool_use_id": "tu1"})
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "PreToolUse" and spec["permissionDecision"] == "ask"
    assert "Never push to main" in spec["permissionDecisionReason"]
    line = json.loads(events.asked_path().read_text().splitlines()[0])
    assert line["id"] == "tu1" and line["g"] == ["g1"] and line["t"] > 0


def test_pre_action_is_silent_for_other_branch_proposed_rule_or_other_command(store, monkeypatch, capsys):
    put([PUSH, rule("g2", "x", status="proposed", action="ask", when={"cmd": "ls"})])
    cwd = store.parent / "repo"
    (cwd / ".git").mkdir(parents=True)
    (cwd / ".git" / "HEAD").write_text("ref: refs/heads/dev\n")
    for cmd in ("git push origin dev", "ls", "npm test"):
        assert run_main(monkeypatch, capsys, "pre-action", {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(cwd)}) is None


def test_branch_is_read_in_a_worktree_where_dot_git_is_a_file(tmp_path):
    real = tmp_path / "main repo" / ".git" / "worktrees" / "w"
    real.mkdir(parents=True)
    (real / "HEAD").write_text("ref: refs/heads/feat/x\n")
    wt = tmp_path / "wt dir"
    (wt / "sub").mkdir(parents=True)
    (wt / ".git").write_text(f"gitdir: {real}\n")
    assert hooks.branch_of(str(wt / "sub")) == "feat/x"
    (real / "HEAD").write_text("0123abcd\n")  # detached
    assert hooks.branch_of(str(wt)) == ""


def test_session_start_lists_project_rules_first_newest_first_and_cuts_whole_rules(store, monkeypatch, capsys):
    cwd = str(store.parent / "proj")
    (store.parent / "proj" / ".git").mkdir(parents=True)  # a folder in a checkout; the walk up must stop here, not at a .git further up the disk
    key = events.project_key(cwd)
    items = [rule("a", "global old", last=1), rule("b", "project old", scope=key, last=2), rule("c", "project new", scope=key, last=3), rule("d", "other project", scope="zzz"),
             rule("p", "proposed one", status="proposed")]
    put(items)
    ctx = run_main(monkeypatch, capsys, "session-start", {"cwd": cwd})["hookSpecificOutput"]["additionalContext"]
    assert ctx.index("project new") < ctx.index("project old") < ctx.index("global old")
    assert "other project" not in ctx and "proposed one" not in ctx
    assert "consult" in ctx and "ask the engineer" in ctx
    put([rule(f"x{i}", f"rule number {i} " + "w" * 150, last=100 + i) for i in range(60)])
    ctx = run_main(monkeypatch, capsys, "session-start", {"cwd": cwd})["hookSpecificOutput"]["additionalContext"]
    assert len(ctx) <= hooks.MAX_CONTEXT
    assert "more: use the consult tool" in ctx
    assert not any("rule number" in l and not l.endswith("w" * 150 + '"') for l in ctx.splitlines())  # no rule is cut in the middle


def test_session_start_hints_at_proposed_rules_once_a_day(store, monkeypatch, capsys):
    put([rule("p1", "a", status="proposed"), rule("p2", "b", status="proposed")])
    first = run_main(monkeypatch, capsys, "session-start", {"cwd": "/x"})["systemMessage"]  # for the person, so not in the context Claude gets
    assert "2 proposed" in first and "playbook review" in first
    assert run_main(monkeypatch, capsys, "session-start", {"cwd": "/x"}) is None


def test_session_start_says_nothing_with_no_rules(store, monkeypatch, capsys):
    assert run_main(monkeypatch, capsys, "session-start", {"cwd": "/x"}) is None


@pytest.fixture
def fake_coding(monkeypatch):
    calls = []
    mod = types.ModuleType("playbook.coding")
    mod.decide = lambda numbers, status, say: (calls.append((list(numbers), status)), say(f"{status} {len(numbers)} rule(s)"))[1] or 0
    mod.proposed = lambda: [rule("p1", "wait for me", status="proposed")]
    mod.effect = lambda g: "everywhere"
    monkeypatch.setitem(sys.modules, "playbook.coding", mod)
    import playbook
    monkeypatch.setattr(playbook, "coding", mod, raising=False)
    return calls


@pytest.mark.parametrize("text, want", [("playbook approve 1 3", ([1, 3], "approved")), ("/Playbook REJECT 2", ([2], "rejected")), ("playbook approve 1, 3,4", ([1, 3, 4], "approved"))])
def test_prompt_commands_are_answered_and_blocked(store, monkeypatch, capsys, fake_coding, text, want):
    out = run_main(monkeypatch, capsys, "prompt", {"prompt": text})
    assert out["decision"] == "block" and out["reason"].startswith("Done.") and want[1] in out["reason"] and "Claude was not asked" in out["reason"]
    assert fake_coding == [want]


def test_prompt_rules_lists_proposed_and_approved(store, monkeypatch, capsys, fake_coding):
    put([rule("a", "keep tests green")])
    out = run_main(monkeypatch, capsys, "prompt", {"prompt": "playbook rules"})
    assert "wait for me" in out["reason"] and "keep tests green" in out["reason"]


@pytest.mark.parametrize("text", ["please playbook approve 1", "playbook approve 1 because it is right", "playbook approve", "playbook approve x", "can you playbook rules?", "", "hello"])
def test_other_prompts_pass_through(store, monkeypatch, capsys, fake_coding, text):
    assert run_main(monkeypatch, capsys, "prompt", {"prompt": text}) is None and fake_coding == []


@pytest.fixture
def fake_scan(monkeypatch):
    calls = []
    tr = types.ModuleType("playbook.transcripts")
    tr.consent = lambda: {"agreed": True, "excluded": [], "files": {}}
    co = types.ModuleType("playbook.coding")
    co.scan = lambda again, say, budget_s=None: calls.append(again) or 0
    monkeypatch.setitem(sys.modules, "playbook.transcripts", tr)
    monkeypatch.setitem(sys.modules, "playbook.coding", co)
    import playbook
    monkeypatch.setattr(playbook, "transcripts", tr, raising=False)
    monkeypatch.setattr(playbook, "coding", co, raising=False)
    return calls, tr


def test_scan_needs_consent_runs_once_a_minute_unless_forced_and_one_at_a_time(store, monkeypatch, capsys, fake_scan):
    calls, tr = fake_scan
    tr.consent = lambda: {"agreed": False, "excluded": [], "files": {}}
    assert run_main(monkeypatch, capsys, "scan", {}) is None and calls == []
    tr.consent = lambda: {"agreed": True, "excluded": [], "files": {}}
    run_main(monkeypatch, capsys, "scan", {})
    run_main(monkeypatch, capsys, "scan", {})
    assert calls == [False]
    feed(monkeypatch, {})
    hooks.main("scan", force=True)
    assert len(calls) == 2
    (store / "scan.stamp").unlink()
    (store / "scan.lock").write_text("busy")  # another scan is running
    run_main(monkeypatch, capsys, "scan", {})
    assert len(calls) == 2
    old = time.time() - 3600
    os.utime(store / "scan.lock", (old, old))  # a dead one
    run_main(monkeypatch, capsys, "scan", {})
    assert len(calls) == 3 and not (store / "scan.lock").exists()


@pytest.mark.parametrize("event", ["session-start", "pre-action", "prompt", "scan", "nonsense", ""])
def test_a_broken_store_prints_nothing_and_logs_one_line_without_content(store, monkeypatch, capsys, event, fake_scan):
    (store / "guidance.json").write_text('{"guidance": [ SECRET-TEXT', encoding="utf-8")
    fake_scan[1].consent = lambda: (_ for _ in ()).throw(ValueError("SECRET-TEXT"))
    assert run_main(monkeypatch, capsys, event, {"prompt": "playbook rules", "tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": "/x"}) is None
    if event in ("session-start", "pre-action", "prompt", "scan"):
        log = (store / "hooks.log").read_text()
        assert len(log.splitlines()) == 1 and "SECRET" not in log


def test_the_log_is_capped(store, monkeypatch):
    monkeypatch.setattr(hooks, "LOG_CAP", 2000)
    for _ in range(200):
        hooks._log("pre-action", ValueError("x"))
    assert (store / "hooks.log").stat().st_size <= hooks.LOG_CAP + 200


# ---- the real process ----------------------------------------------------------------------------------------------------------------

def spawn(event, data, home, *extra, env_extra=None):
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PLAYBOOK_HOME": str(home), "PYTHONIOENCODING": "cp1252", **(env_extra or {})}
    t = time.perf_counter()
    p = subprocess.run([sys.executable, "-m", "playbook.hooks", event, *extra], input=data, capture_output=True, env=env, cwd=str(ROOT), timeout=30)
    return p, (time.perf_counter() - t) * 1000


BAD = [b"", b"not json", b"[1,2]", b"null", b'{"tool_name": null}', b'{"tool_name": "Bash"}', b'{"tool_name": "Bash", "tool_input": "x", "cwd": 5}', b"\xff\xfe\x00bad",
       '{"tool_name":"Bash","tool_input":{"command":"echo ünï ☃ 日本"},"cwd":"C:\\\\Users\\\\Ünï Ço\\\\my project"}'.encode(),
       b'{"x":' * 5000]


@pytest.mark.parametrize("data", BAD, ids=range(len(BAD)))
@pytest.mark.parametrize("event", ["pre-action", "session-start", "prompt"])
def test_odd_input_to_a_real_process_prints_nothing_and_exits_0(store, data, event):
    put([PUSH])
    p, _ = spawn(event, data, store)
    assert p.returncode == 0 and p.stderr == b"", p.stderr[-300:]
    assert p.stdout == b"" or event == "session-start"  # approved rules are told at session start whatever the input says; elsewhere odd input says nothing
    if p.stdout:
        json.loads(p.stdout)


def test_a_real_process_asks_in_a_windows_style_folder_with_spaces_and_non_ascii(store):
    put([rule("g9", "Frage mich vor jedem Push, bitte \u2603", action="ask", when={"cmd": "git push"})])
    cwd = store.parent / "Mein Ordner \u00dc"
    cwd.mkdir()
    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push"}, "cwd": str(cwd), "tool_use_id": "t"}).encode("utf-8")
    p, _ = spawn("pre-action", data, store)
    out = json.loads(p.stdout)
    assert out["hookSpecificOutput"]["permissionDecision"] == "ask" and "\u2603" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert p.stdout.isascii()


def test_home_argument_sets_the_store_for_the_process(tmp_path):
    other = tmp_path / "other store"
    other.mkdir()
    (other / "sources.json").write_text('{"agreed": true}')
    (other / "guidance.json").write_text(json.dumps({"version": 1, "guidance": [{"id": "z", "text": "from the argument", "status": "approved"}]}))
    p, _ = spawn("session-start", b'{"cwd": "/x"}', tmp_path / "wrong", "--home", str(other))
    assert "from the argument" in json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]


def test_the_pre_action_path_does_not_load_heavy_modules(store):
    code = ("import io,sys\nsys.stdin=io.TextIOWrapper(io.BytesIO(b'{\"tool_name\":\"Bash\",\"tool_input\":{\"command\":\"ls\"},\"cwd\":\"/x\"}'))\n"
            "from playbook import hooks\nhooks.main('pre-action')\n"
            "bad=[m for m in sys.modules if m.split('.')[0] in ('pydantic','mcp') or m in ('playbook.store','playbook.coding','playbook.transcripts')]\n"
            "sys.stderr.write(repr(bad))\n")
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PLAYBOOK_HOME": str(store)}
    p = subprocess.run([sys.executable, "-c", code], capture_output=True, env=env, timeout=30)
    assert p.stderr.decode() == "[]", p.stderr


def test_pre_action_process_time(store):
    put([PUSH])
    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "cwd": str(store)}).encode()
    times = sorted(spawn("pre-action", data, store)[1] for _ in range(5))
    print(f"\npre-action subprocess: median {times[2]:.0f} ms, max {times[-1]:.0f} ms")
    assert times[2] < 2000


def test_huge_input_is_ignored(store):
    put([PUSH])
    p, ms = spawn("pre-action", b'{"tool_name":"Bash","tool_input":{"command":"git push ' + b"a " * 2_100_000 + b'"}}', store)
    assert p.returncode == 0 and p.stdout == b"" and p.stderr == b"" and ms < 5000


def test_a_busy_lock_never_loses_the_pause(store):
    from playbook import base
    put([rule("g3", "Ask before any push.", action="ask", when={"cmd": "git push"})])
    data = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "cwd": str(store), "tool_use_id": "t"}).encode()
    with base._locked(events.asked_path()):  # another process holds the lock
        p, ms = spawn("pre-action", data, store)
    assert json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "ask" and ms < 1500


def _repo(path, branch="main"):
    (path / ".git").mkdir(parents=True)
    (path / ".git" / "HEAD").write_text(f"ref: refs/heads/{branch}\n")
    return str(path)


def test_hooks_say_nothing_and_create_nothing_without_consent_or_store(store, monkeypatch, capsys, tmp_path):
    """Withdrawing consent, or deleting the store, left the hooks still talking (and recreating the folder)."""
    put([rule("a", "global rule")])
    (store / "sources.json").write_text('{"agreed": false}')
    assert run_main(monkeypatch, capsys, "session-start", {"cwd": "/x"}) is None
    gone = tmp_path / "gone"
    monkeypatch.setenv("PLAYBOOK_HOME", str(gone))
    assert run_main(monkeypatch, capsys, "session-start", {"cwd": "/x"}) is None and not gone.exists()


def test_an_excluded_project_and_a_subfolder_and_a_worktree(store, monkeypatch, capsys, tmp_path):
    """A subfolder or linked worktree did not count as its project; an excluded project still got its project rules."""
    repo = _repo(tmp_path / "repo")
    key = events.project_key(repo)
    put([rule("a", "global rule"), rule("b", "project rule", scope=key)])
    sub = tmp_path / "repo" / "src" / "deep"
    sub.mkdir(parents=True)
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / ".git").write_text(f"gitdir: {tmp_path / 'repo' / '.git' / 'worktrees' / 'wt'}\n")
    for cwd in (repo, str(sub), str(wt)):
        assert "project rule" in run_main(monkeypatch, capsys, "session-start", {"cwd": cwd})["hookSpecificOutput"]["additionalContext"]
    (store / "sources.json").write_text(json.dumps({"agreed": True, "excluded": [key]}))
    ctx = run_main(monkeypatch, capsys, "session-start", {"cwd": str(sub)})["hookSpecificOutput"]["additionalContext"]
    assert "global rule" in ctx and "project rule" not in ctx


def test_one_corrupt_rule_is_skipped_and_the_others_still_work(store, monkeypatch, capsys):
    """One rule with a bad `when` or `last` stopped every pause and every rule in the session text."""
    bad = rule("bad", "bad rule", action="ask", when="git push", last="oops")
    put([bad, rule("ok", "good rule", last=2), PUSH])
    ctx = run_main(monkeypatch, capsys, "session-start", {"cwd": "/x"})["hookSpecificOutput"]["additionalContext"]
    assert "good rule" in ctx
    cwd = _repo(store.parent / "r")
    out = run_main(monkeypatch, capsys, "pre-action", {"tool_name": "Bash", "tool_input": {"command": "git push origin main"}, "cwd": cwd})
    assert out["hookSpecificOutput"]["permissionDecision"] == "ask" and "playbook review" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_git_dash_c_does_not_use_this_projects_branch(store, monkeypatch, capsys):
    """`git -C other push` was judged on the branch checked out here."""
    put([PUSH])
    cwd = _repo(store.parent / "r")
    assert run_main(monkeypatch, capsys, "pre-action", {"tool_name": "Bash", "tool_input": {"command": "git -C ../other push origin"}, "cwd": cwd}) is None
    assert run_main(monkeypatch, capsys, "pre-action", {"tool_name": "Bash", "tool_input": {"command": "git checkout x && git push origin"}, "cwd": cwd}) is not None


def test_a_shorter_rule_still_fits_after_a_long_one_that_did_not(store):
    """The text stopped at the first rule that did not fit, dropping shorter ones that would have."""
    items = [rule(f"l{i}", "x" * 290, last=10 + i) for i in range(40)] + [rule("s", "short rule", last=1)]
    text = hooks.session_text(items, events.GLOBAL)
    assert "short rule" in text and 0 < text.count("x" * 290) < 40 and "more:" in text and len(text) <= hooks.MAX_CONTEXT


def test_a_torn_pause_note_does_not_block_later_notes(store):
    """A hook killed mid-append left a line without newline, so no later pause was ever noted."""
    path = store / "asked.jsonl"
    path.write_bytes(b'{"id": "1"}\n{"id": "torn", "g": [')
    hooks._note_pause(path, '{"id": "2"}')
    assert [json.loads(l)["id"] for l in path.read_text().splitlines()] == ["1", "2"]


def test_an_import_error_or_odd_home_argument_ends_silently(store, monkeypatch, capsys):
    """Errors outside main (a broken import, `--home=` forms, a relative store) must exit 0 with no output."""
    monkeypatch.setattr(hooks, "events", None)
    assert run_main(monkeypatch, capsys, "session-start", {}) is None
    feed(monkeypatch, {})
    assert hooks._cli(["session-start", "--home", "relative/store"]) == 0 and capsys.readouterr().out == ""


def test_the_cli_hook_command_takes_home_and_never_fails_and_version_is_one_value(store, monkeypatch, capsys):
    """`playbook hook EVENT --home PATH` was an argparse error (exit 2); the version was written in two places and had no --version."""
    from playbook import __main__ as cli

    put([rule("a", "global rule")])
    feed(monkeypatch, {"cwd": "/x"})
    assert cli.main(["hook", "session-start", "--home", str(store)]) == 0 and "global rule" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    import playbook

    assert playbook.__version__ in capsys.readouterr().out
    assert f'version = {{ attr = "playbook.__version__" }}' in (ROOT / "pyproject.toml").read_text() and 'version = "' not in (ROOT / "pyproject.toml").read_text().split("[project.optional")[0]


def test_git_dash_c_status_then_local_push_pauses(store, monkeypatch, capsys):
    put([PUSH])
    cwd = store.parent / "r"
    (cwd / ".git").mkdir(parents=True)
    (cwd / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    out = run_main(monkeypatch, capsys, "pre-action", {"tool_name": "Bash", "tool_input": {"command": "git -C ../other status && git push origin"}, "cwd": str(cwd)})
    assert out is not None and out["hookSpecificOutput"]["permissionDecision"] == "ask"


def test_background_scan_passes_budget(store, monkeypatch, capsys, fake_scan):
    seen = []
    monkeypatch.setattr(sys.modules["playbook.coding"], "scan", lambda again, say, budget_s=None: (seen.append(budget_s), 0)[1])
    run_main(monkeypatch, capsys, "scan", {})
    assert seen and seen[0] is not None and 0 < seen[0] <= 300


def test_prompt_rules_shows_truncation(store, monkeypatch, capsys):
    put([rule(f"p{i}", f"proposed {i}", status="proposed") for i in range(35)] + [rule(f"a{i}", f"approved {i}") for i in range(35)])
    out = run_main(monkeypatch, capsys, "prompt", {"prompt": "playbook rules"})
    assert out["reason"].count("and 5 more") == 2


def test_a_change_to_the_stored_rules_by_the_agent_pauses(store):
    from playbook.base import home

    for tool, given in (("Write", {"file_path": str(home() / "guidance.json")}), ("Edit", {"file_path": str(home() / "sources.json")}), ("Bash", {"command": f'echo x > "{(home() / "guidance.json").as_posix()}"'})):
        out = hooks.pre_action({"tool_name": tool, "tool_input": given, "cwd": "/work/shop"})
        assert out and out["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert hooks.pre_action({"tool_name": "Bash", "tool_input": {"command": f'cat "{(home() / "guidance.json").as_posix()}"'}, "cwd": "/work/shop"}) is None
    assert hooks.pre_action({"tool_name": "Write", "tool_input": {"file_path": "/work/shop/guidance.json"}, "cwd": "/work/shop"}) is None


def test_an_approval_typed_while_the_store_is_busy_is_answered_before_claude_code_ends_the_hook(store):
    put([rule("a", "use pnpm", status="proposed")])
    hold = "import sys, time; from pathlib import Path; from playbook.base import _locked\nwith _locked(Path(sys.argv[1])):\n    print('held', flush=True); time.sleep(30)"
    other = subprocess.Popen([sys.executable, "-c", hold, str(events.guidance_path())], stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": str(Path(hooks.__file__).parents[1])})
    try:
        assert other.stdout.readline().strip() == "held"
        began = time.monotonic()
        got = subprocess.run([sys.executable, "-m", "playbook.hooks", "prompt", "--home", str(store)], input=json.dumps({"prompt": "playbook approve 1", "cwd": "/work/shop"}), capture_output=True, text=True, timeout=25,
                             env={**os.environ, "PYTHONPATH": str(Path(hooks.__file__).parents[1])})
        assert "Not done" in got.stdout and time.monotonic() - began < 9
    finally:
        other.kill()
        other.wait()


def test_totals_counts_sessions_since_connecting_once_each_and_by_day(tmp_path):
    from playbook import coding
    from playbook.base import home as store_home
    env_home = tmp_path / "store"
    env_home.mkdir()
    (env_home / "sources.json").write_text('{"agreed": true}')
    for sid in ("s-made-up-1", "s-made-up-1", "s-made-up-2"):  # a resumed session keeps its id and counts once
        p, _ = spawn("session-start", json.dumps({"session_id": sid, "cwd": "/work/shop"}).encode(), env_home)
        assert p.returncode == 0
    lines = (env_home / "started.txt").read_text(encoding="ascii").splitlines()
    assert len(lines) == 3 and all("s-made-up" not in line for line in lines)  # only a hash of the id is kept
    old = os.environ.get("PLAYBOOK_HOME")
    os.environ["PLAYBOOK_HOME"] = str(env_home)
    try:
        assert store_home() == env_home
        out = []
        coding.totals(out.append)
    finally:
        os.environ.pop("PLAYBOOK_HOME") if old is None else os.environ.__setitem__("PLAYBOOK_HOME", old)
    assert "sessions since you connected: 2 on 1 days" in "\n".join(out)
