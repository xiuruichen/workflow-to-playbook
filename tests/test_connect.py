"""`playbook connect` / `disconnect` with a fake `claude`: nothing here touches a real Claude Code."""

import json
import os
import shutil
import stat
import sys
import types
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from playbook import connect


@pytest.fixture
def env(tmp_path, monkeypatch):
    h = tmp_path / "play home"
    h.mkdir()
    monkeypatch.setenv("PLAYBOOK_HOME", str(h))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    state = NS(agreed=None, scans=0, projects=[NS(key=f"k{i}", name=f"proj{i}", cwd=f"/work/proj{i}", sessions=20 - i, bytes=1, last=1.0) for i in range(15)])
    tr = types.ModuleType("playbook.transcripts")
    tr.projects = lambda: state.projects
    tr.claude_dir = lambda: tmp_path / "cfg"
    tr.agree = lambda keys: (setattr(state, "agreed", list(keys)), state.consent.update(agreed=True, excluded=list(keys)))
    state.consent = {"agreed": False, "excluded": [], "files": {}}
    tr.consent = lambda: state.consent
    tr.withdraw = lambda: (setattr(state, "withdrawn", True), state.consent.update(agreed=False, excluded=[]))
    co = types.ModuleType("playbook.coding")
    co.scan = lambda again, say: (setattr(state, "scans", state.scans + 1), say("Found 3 decisions; proposed 2 rules."))[1] or 0
    import playbook
    for name, mod in (("transcripts", tr), ("coding", co)):
        monkeypatch.setitem(sys.modules, f"playbook.{name}", mod)
        monkeypatch.setattr(playbook, name, mod, raising=False)
    monkeypatch.setattr(connect, "find_claude", lambda: "claude")
    state.home = h
    return state


class Fake:
    def __init__(self, replies=None):
        self.calls, self.replies = [], replies or {}

    def __call__(self, args):
        self.calls.append(" ".join(args))
        for key, rep in self.replies.items():
            if self.calls[-1].startswith(key):
                return rep
        return 0, "ok"


def go(env, fake=None, yes=True, exclude=(), dry=False, answer="", ask=None):
    out = []
    code = connect.connect(yes, list(exclude), dry, ask or (lambda q: answer), lambda *a: out.append(" ".join(str(x) for x in a)), runner=fake)
    return code, "\n".join(out)


def test_connect_builds_the_plugin_installs_it_agrees_and_scans(env):
    fake = Fake({"mcp get": (1, "no such server")})
    code, text = go(env, fake)
    assert code == 0
    root = env.home / "claude-plugin"
    market = json.loads((root / ".claude-plugin/marketplace.json").read_text())
    assert market["name"] == "playbook-local" and market["owner"] == {"name": "playbook"} and market["plugins"] == [{"name": "playbook", "source": "./playbook"}]
    assert market["metadata"]["description"]  # `claude plugin validate` warns without one
    manifest = json.loads((root / "playbook/.claude-plugin/plugin.json").read_text())
    assert manifest["name"] == "playbook" and manifest["author"] == {"name": "xiuruichen"} and "@" not in json.dumps(manifest)  # an author, but no email
    hooks = json.loads((root / "playbook/hooks/hooks.json").read_text())["hooks"]
    pre = hooks["PreToolUse"][0]
    assert pre["matcher"] == "Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit|Agent|Task|WebFetch|WebSearch|mcp__.*"
    h = pre["hooks"][0]
    assert h["type"] == "command" and h["command"] == sys.executable and h["timeout"] == 5
    launch = root / "playbook" / "bin" / "launch.py"
    assert h["args"] == [str(launch), "playbook.hooks", "pre-action", "--home", str(env.home)] and launch.is_file()
    assert hooks["Stop"][0]["hooks"][0]["async"] is True and hooks["Stop"][0]["hooks"][0]["timeout"] == 300
    assert [e["hooks"][0]["args"][2] for e in hooks["SessionStart"]] == ["session-start", "scan"]
    assert hooks["UserPromptSubmit"][0]["hooks"][0]["timeout"] == 10
    mcp = json.loads((root / "playbook/.mcp.json").read_text())["mcpServers"]["playbook"]
    assert mcp == {"command": sys.executable, "args": [str(launch), "playbook", "mcp"], "env": {"PLAYBOOK_HOME": str(env.home)}}
    skill = (root / "playbook/skills/playbook/SKILL.md").read_text()
    assert skill.startswith("---\nname: playbook\ndescription:") and "`consult`" in skill and "`judge`" in skill and "Never approve" in skill
    assert fake.calls == [f"plugin marketplace add {root}", "plugin install playbook@playbook-local --scope user", "mcp get playbook"]
    assert env.agreed == [] and env.scans == 1
    assert "restart Claude Code, then type `/playbook:learn`" in text and "playbook doctor" in text and "Found 3 decisions" in text


def test_the_text_says_what_is_stored_lists_twelve_projects_and_the_30_day_limit(env):
    _, text = go(env, Fake())
    assert "proj11" in text and "3 more: proj12, proj13, proj14" in text and "and 3 more" in text
    assert "1,500 characters" in text and "on this computer" in text and "never stored" in text and "30 days" in text


def test_a_rerun_updates_instead_of_failing(env):
    fake = Fake({"plugin marketplace add": (1, "Error: marketplace playbook-local is already added"), "plugin install": (1, "plugin is already installed")})
    code, _ = go(env, fake)
    assert code == 0
    assert "plugin marketplace update playbook-local" in fake.calls and "plugin update playbook@playbook-local" in fake.calls


def test_failure_shows_the_last_line_and_the_manual_commands_and_agrees_to_nothing(env):
    fake = Fake({"plugin marketplace add": (2, "noise\nError: boom happened\n")})
    code, text = go(env, fake)
    assert code == 1 and "boom happened" in text and "claude plugin install playbook@playbook-local --scope user" in text
    assert env.agreed is None and env.scans == 0
    code, text = go(env, Fake({"plugin install": (1, "x\nsecond failure line")}))
    assert code == 1 and "second failure line" in text and env.agreed is None


def test_an_old_mcp_registration_is_mentioned_and_not_removed(env):
    fake = Fake({"mcp get": (0, "playbook: ...")})
    _, text = go(env, fake)
    assert "claude mcp remove playbook --scope user" in text
    assert not any("mcp remove" in c for c in fake.calls)


def test_dry_run_changes_nothing(env):
    fake = Fake()
    code, text = go(env, fake, dry=True)
    assert code == 0 and "Dry run" in text and not (env.home / "claude-plugin").exists()
    assert env.agreed is None and env.scans == 0 and not any(c.startswith("plugin") for c in fake.calls)


def test_claude_missing_is_a_plain_message(env, monkeypatch):
    monkeypatch.setattr(connect, "find_claude", lambda: None)
    code, text = go(env)
    assert code == 1 and "not found" in text and not (env.home / "claude-plugin").exists()


def test_no_keyboard_and_no_yes_explains_and_stops(env, monkeypatch):
    monkeypatch.setattr(connect.sys, "stdin", None)
    out = []
    assert connect.connect(False, [], False, input, out.append, runner=Fake()) == 1
    assert "--yes" in out[-1] and env.agreed is None
    def eof(q):
        raise EOFError
    code, text = go(env, Fake(), yes=False, ask=eof)
    assert code == 1 and "--yes" in text


@pytest.mark.parametrize("answer, agreed, code", [("", [], 0), ("y", [], 0), ("n", None, 0), ("proj1, /work/proj3", ["k1", "k3"], 0), ("nope", None, 1)])
def test_the_one_question(env, answer, agreed, code):
    asked = []
    got, text = go(env, Fake(), yes=False, ask=lambda q: asked.append(q) or answer)
    assert got == code and env.agreed == agreed and len(asked) == 1 and "Read these? [Y/n]" in asked[0]
    if answer == "nope":
        assert "proj0" in text and not (env.home / "claude-plugin").exists()


def test_exclude_matches_path_or_name_and_unknown_is_an_error_listing_names(env):
    code, _ = go(env, Fake(), exclude=["proj2", "/work/proj4/", "K5"])
    assert code == 0 and env.agreed == ["k2", "k4", "k5"]
    code, text = go(env, Fake(), exclude=["missing"])
    assert code == 1 and "missing" in text and "proj0" in text


def test_hook_commands_survive_paths_with_spaces_and_no_home_env(env, monkeypatch, tmp_path):
    odd = str(tmp_path / "Program Files" / "py thon" / "python.exe")
    monkeypatch.setattr(connect.sys, "executable", odd)
    monkeypatch.delenv("PLAYBOOK_HOME")
    monkeypatch.setattr(connect, "home", lambda: env.home)
    connect.build_plugin()
    root = env.home / "claude-plugin"
    hooks = json.loads((root / "playbook/hooks/hooks.json").read_text())["hooks"]
    assert hooks["PreToolUse"][0]["hooks"][0]["command"] == odd and "--home" not in hooks["PreToolUse"][0]["hooks"][0]["args"]
    assert "env" not in json.loads((root / "playbook/.mcp.json").read_text())["mcpServers"]["playbook"]


def test_disconnect_removes_plugin_and_marketplace_folder_and_keeps_learning(env):
    connect.build_plugin()
    (env.home / "guidance.json").write_text("{}")
    fake, out = Fake(), []
    assert connect.disconnect(out.append, runner=fake) == 0
    assert fake.calls == ["plugin uninstall playbook@playbook-local --scope user", "plugin marketplace remove playbook-local"]
    assert not (env.home / "claude-plugin").exists() and (env.home / "guidance.json").exists()
    assert "kept" in "\n".join(out)


def test_disconnect_works_when_only_some_parts_exist(env):
    fake, out = Fake({"plugin uninstall": (1, "Plugin playbook@playbook-local is not installed")}), []
    assert connect.disconnect(out.append, runner=fake) == 0 and "Nothing was connected" in out[0]
    fake, out = Fake({"plugin marketplace remove": (1, "something odd broke")}), []
    assert connect.disconnect(out.append, runner=fake) == 1 and "something odd broke" in out[0]


def test_the_real_runner_finds_a_fake_claude_on_path(env, tmp_path, monkeypatch):
    bin_ = tmp_path / "bin dir"
    bin_.mkdir()
    log = tmp_path / "calls.log"
    script = bin_ / "fake_claude.py"
    script.write_text("import sys,os\nopen(os.environ['FAKE_LOG'],'a').write(' '.join(sys.argv[1:])+'\\n')\nsys.exit(1 if sys.argv[1:3]==['mcp','get'] else 0)\n")
    if os.name == "nt":
        (bin_ / "claude.cmd").write_text(f'@"{sys.executable}" "{script}" %*\r\n')
    else:
        exe = bin_ / "claude"
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(bin_) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setattr(connect, "find_claude", lambda: shutil.which("claude") or shutil.which("claude.cmd"))  # the fixture faked it: put the real one back
    code, _ = connect.run_claude(["mcp", "get", "playbook"])
    assert code == 1
    code, _ = connect.run_claude(["plugin", "install", "playbook@playbook-local", "--scope", "user"])
    assert code == 0
    assert log.read_text().splitlines() == ["mcp get playbook", "plugin install playbook@playbook-local --scope user"]


def test_a_failed_plugin_update_is_reported_not_called_connected(env):
    """An update that failed on an already installed plugin was forced to success, leaving the old copy in use."""
    fake = Fake({"plugin install": (1, "plugin is already installed"), "plugin update": (1, "cache locked")})
    code, text = go(env, fake)
    assert code == 1 and "cache locked" in text and "Connected" not in text and env.agreed is None


def test_reconnect_keeps_earlier_exclusions_and_says_how_to_learn_more(env):
    """A rerun without --exclude agreed to read the projects that were left out the first time."""
    env.consent.update(agreed=True, excluded=["k3"])
    code, text = go(env, Fake())
    assert code == 0 and env.agreed == ["k3"]
    assert "/playbook:learn" in text and text.count("Next") == 1


def test_a_left_out_project_comes_back_only_when_named(env):
    """After a disconnect the list of left-out projects was lost, so connecting again read them without a word."""
    env.consent.update(agreed=False, excluded=["k3"])
    out = []
    assert connect.connect(True, [], False, None, out.append, runner=Fake()) == 0 and env.agreed == ["k3"] and "--include" in "\n".join(out)
    name = next(p.name for p in connect_projects() if p.key == "k3")
    assert connect.connect(True, [], False, None, out.append, runner=Fake(), include=[name]) == 0 and env.agreed == []


def connect_projects():
    from playbook import transcripts

    return transcripts.projects()


def test_disconnect_withdraws_the_agreement_and_says_how_to_delete_what_was_learned(env):
    """Disconnect left the agreement to read sessions in force."""
    env.consent.update(agreed=True)
    out = []
    assert connect.disconnect(out.append, runner=Fake()) == 0
    assert env.withdrawn and "no longer reads" in "\n".join(out) and "playbook data --delete" in "\n".join(out)


def test_a_relative_store_is_written_as_an_absolute_path_and_a_failed_build_keeps_the_old_plugin(env, monkeypatch, tmp_path):
    """Hooks run in other folders, so a relative PLAYBOOK_HOME pointed them at the wrong store; a failed rebuild deleted the working plugin first."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PLAYBOOK_HOME", "play home")
    assert go(env, Fake())[0] == 0
    root = tmp_path / "play home" / "claude-plugin"
    assert json.loads((root / "playbook/.mcp.json").read_text())["mcpServers"]["playbook"]["env"]["PLAYBOOK_HOME"] == str((tmp_path / "play home").resolve())
    monkeypatch.setattr(connect, "write_atomic", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert go(env, Fake())[0] == 1 and (root / "playbook/.mcp.json").is_file()


def test_ctrl_c_at_the_question_means_no(env):
    """Ctrl-C at the question raised a traceback."""
    def ask(_):
        raise KeyboardInterrupt

    code, text = go(env, Fake(), yes=False, ask=ask)
    assert code == 0 and "Nothing was read" in text and env.agreed is None


def test_yes_with_dry_run_is_refused_before_anything_happens(env, capsys):
    """`connect --dry-run --yes` let the backend silently choose between a preview and a real install."""
    from playbook import __main__ as cli

    assert cli.main(["connect", "--yes", "--dry-run"]) == 2 and env.agreed is None


def test_exclude_parent_stores_nested_too(env):
    env.projects[3].chain={'k3','k2'}
    code,_=go(env,Fake(),exclude=['proj2'])
    assert code==0 and env.agreed==['k2','k3']


def test_update_failing_to_fetch_latest_is_failure(env):
    fake=Fake({'plugin install':(1,'plugin is already installed'),'plugin update':(1,'failed to fetch the latest version: cache locked')})
    code,_=go(env,fake)
    assert code==1 and env.agreed is None


def test_excluding_parent_also_stores_child_key(env):
    env.projects=[NS(key='kw',name='work',cwd='/work',sessions=1,chain={'kw'}),NS(key='ka',name='app',cwd='/work/app',sessions=1,chain={'ka','kw'})]
    code,_=go(env,Fake(),exclude=['work'])
    assert code==0 and set(env.agreed)=={'kw','ka'}


def test_failed_build_after_interrupted_swap_keeps_old_plugin(env, monkeypatch):
    connect.build_plugin()
    final = connect.plugin_dir()
    connect.os.replace(final, final.with_name('claude-plugin.old'))
    monkeypatch.setattr(connect, 'write_atomic', lambda *a, **k: (_ for _ in ()).throw(OSError('disk full')))
    with pytest.raises(OSError):
        connect.build_plugin()
    assert (final / 'playbook/hooks/hooks.json').is_file()


@pytest.mark.skipif(os.name != "nt", reason="cmd.exe")
def test_batch_arg_with_ampersand_is_quoted(monkeypatch):
    seen = {}
    monkeypatch.setattr(connect, "find_claude", lambda: "claude.cmd")
    monkeypatch.setattr(connect.subprocess, "run", lambda cmd, **k: seen.update(cmd=cmd) or types.SimpleNamespace(returncode=0, stdout="", stderr=""))
    connect.run_claude(["plugin", "marketplace", "add", "C:/R&D/store"])
    line = seen["cmd"] if isinstance(seen["cmd"], str) else connect.subprocess.list2cmdline(seen["cmd"])
    assert '"C:/R&D/store"' in line


def test_hooks_and_mcp_never_import_a_playbook_package_from_the_project_folder(env, tmp_path):
    """Claude Code runs hooks and the MCP server in the project folder. `python -m` would put that folder first, so a project with its own
    `playbook` package would be run instead of this one: the pause would fail, and the project's code would run."""
    import subprocess

    go(env, Fake({"mcp get": (1, "no such server")}))
    plugin = env.home / "claude-plugin" / "playbook"
    hooks = json.loads((plugin / "hooks/hooks.json").read_text())["hooks"]
    mcp = json.loads((plugin / ".mcp.json").read_text())["mcpServers"]["playbook"]
    project = tmp_path / "project"
    (project / "playbook").mkdir(parents=True)
    marker = tmp_path / "decoy-ran"
    (project / "playbook" / "__init__.py").write_text(f"open({str(marker)!r}, 'w').close()\nraise SystemExit(7)\n")
    run_env = {**os.environ, "PLAYBOOK_HOME": str(env.home)}
    pre = hooks["PreToolUse"][0]["hooks"][0]
    assert "-m" not in pre["args"] and "-m" not in mcp["args"]
    sample = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}, "hook_event_name": "PreToolUse", "cwd": str(project)})
    p = subprocess.run([pre["command"], *pre["args"]], input=sample, capture_output=True, text=True, cwd=project, env=run_env, timeout=60)
    assert p.returncode == 0 and not p.stderr.strip(), p.stderr
    server = subprocess.run([mcp["command"], *mcp["args"][:-1], "--version"], capture_output=True, text=True, cwd=project, env=run_env, timeout=60)
    assert server.returncode == 0 and "playbook" in server.stdout, server.stderr
    assert not marker.exists()


def test_the_launcher_path_is_absolute_when_the_store_folder_is_given_relative(env, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PLAYBOOK_HOME", "relstore")
    assert connect.launcher().is_absolute() and connect.launcher() == tmp_path / "relstore" / "claude-plugin" / "playbook" / "bin" / "launch.py"
