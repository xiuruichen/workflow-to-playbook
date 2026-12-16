"""`playbook doctor` on a made-up store and a made-up Claude Code folder."""

import json
import sys
import types
from pathlib import Path

import pytest

from playbook import doctor, events


@pytest.fixture
def env(tmp_path, monkeypatch):
    h, cfg = tmp_path / "play home", tmp_path / "cfg"
    h.mkdir()
    cfg.mkdir()
    monkeypatch.setenv("PLAYBOOK_HOME", str(h))
    state = types.SimpleNamespace(home=h, cfg=cfg, agreed=True)
    tr = types.ModuleType("playbook.transcripts")
    tr.consent = lambda: {"agreed": state.agreed, "excluded": [], "files": {}}
    tr.claude_dir = lambda: cfg
    import playbook
    monkeypatch.setitem(sys.modules, "playbook.transcripts", tr)
    monkeypatch.setattr(playbook, "transcripts", tr, raising=False)
    return state


def healthy(env):
    events.update_guidance(lambda cur: cur.extend([events.Guidance(id="a", text="SECRET RULE TEXT", status="approved"), events.Guidance(id="b", text="other", status="proposed")]))
    hooks = env.home / "claude-plugin" / "playbook" / "hooks"
    hooks.mkdir(parents=True)
    (hooks / "hooks.json").write_text(json.dumps({"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": sys.executable, "args": [str(hooks.parent / "bin" / "launch.py"), "playbook.hooks", "pre-action", "--home", str(env.home.resolve())]}]}]}}))
    (env.cfg / "settings.json").write_text(json.dumps({"enabledPlugins": {"playbook@playbook-local": True}}))
    d = env.cfg / "projects" / "-work-secret-client"
    d.mkdir(parents=True)
    (d / "s.jsonl").write_text(json.dumps({"type": "user", "sessionId": "s", "message": {"role": "user", "content": "hi"}}) + "\n")


def run(env, ms=50.0, code=0, err=b"", version="2.1.346 (Claude Code)"):
    out = []
    rc = doctor.doctor(out.append, claude_version_fn=lambda: version, run_hook=lambda py, h: (code, ms, b"", err))
    return rc, "\n".join(out)


def test_healthy_setup_is_all_ok_and_private(env):
    healthy(env)
    rc, text = run(env)
    assert rc == 0 and "problem" not in text and "Everything works" in text
    assert "1 proposed rules, 1 approved rules" in text and "2.1.346" in text
    assert "SECRET" not in text and "secret-client" not in text and str(env.home.parent) not in text


def test_every_missing_part_is_a_problem_with_what_to_do(env):
    env.agreed = False
    rc, text = run(env, version=None)
    assert rc == 1
    for want in ("Claude Code: not found", "consent: not given", "plugin folder: not built", "plugin enabled in Claude Code", "playbook connect"):
        assert want in text


def test_damaged_files_and_dead_python_and_unrecognised_session(env):
    healthy(env)
    (env.home / "guidance.json").write_text("{ broken")
    (env.home / "claude-plugin/playbook/hooks/hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"command": str(env.home / "gone" / "python.exe")}]}]}}))
    (next((env.cfg / "projects").iterdir()) / "s.jsonl").write_text('{"weird": 1}\n')
    rc, text = run(env)
    assert rc == 1 and "cannot be read" in text and "no longer exists" in text and "not recognised" in text


def test_slow_hook_is_a_warning_and_a_failing_hook_a_problem(env):
    healthy(env)
    rc, text = run(env, ms=900)
    assert rc == 0 and "warn" in text and "900 ms" in text
    rc, text = run(env, code=1, err=b"Traceback")
    assert rc == 1 and "pre-action hook: exit 1" in text


def test_hook_log_last_line_is_shown(env):
    healthy(env)
    (env.home / "hooks.log").write_text("2026-12-12 10:00:00 pre-action ValueError line 5\n")
    rc, text = run(env)
    assert "ValueError line 5" in text and rc == 0


def test_the_real_hook_run_on_harmless_input_is_fast_enough(env, monkeypatch):
    healthy(env)
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parent.parent))
    code, ms, out, err = doctor._run_hook(sys.executable, env.home)
    assert (code, out, err) == (0, b"", b"") and ms < 2000


def test_no_consent_means_no_session_reading_and_a_missing_store_is_not_created(env, tmp_path, monkeypatch):
    """Doctor read session files without consent, created the store folder, and did not notice plugin files pointing at another store."""
    healthy(env)
    env.agreed = False
    rc, text = run(env)
    assert "session files: not read" in text and "newest session file" not in text
    hooks = env.home / "claude-plugin/playbook/hooks/hooks.json"
    hooks.write_text(hooks.read_text().replace("play home", "other store"))
    assert "another store folder" in run(env)[1]
    gone = tmp_path / "gone"
    monkeypatch.setenv("PLAYBOOK_HOME", str(gone))
    assert "does not exist" in run(env)[1] and not gone.exists()


def test_the_dist_checker_rejects_a_wrong_version_a_private_store_file_and_a_missing_module(tmp_path):
    """check_dist compared no versions, knew none of the stored files and required only the sample CSV."""
    import tarfile
    import zipfile

    import playbook

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
    import check_dist

    with zipfile.ZipFile(tmp_path / "x-1-py3-none-any.whl", "w") as z:
        z.writestr("playbook/__init__.py", '__version__ = "0.0.1"\n')
        z.writestr("playbook/guidance.json", "{}")
        z.writestr("playbook/data/sample_checks.csv", "a")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "PKG-INFO").write_text(f"Version: {playbook.__version__}\n")
    with tarfile.open(tmp_path / "x-1.tar.gz", "w:gz") as t:
        t.add(tmp_path / "pkg" / "PKG-INFO", "x-1/PKG-INFO")
    assert check_dist.main(tmp_path) == 1


def test_pretooluse_must_call_pre_action(env):
    healthy(env)
    p = env.home / 'claude-plugin/playbook/hooks/hooks.json'
    d = json.loads(p.read_text())
    d['hooks']['PreToolUse'][0]['hooks'][0]['args'][2] = 'session-start'
    p.write_text(json.dumps(d))
    rc, text = run(env)
    assert rc == 1 and 'plugin folder' in text and ('problem' in text)


def test_pretooluse_home_checked_per_entry(env):
    healthy(env)
    p = env.home / 'claude-plugin/playbook/hooks/hooks.json'
    d = json.loads(p.read_text())
    d['hooks']['PreToolUse'][0]['hooks'][0]['args'] = d['hooks']['PreToolUse'][0]['hooks'][0]['args'][:3]
    d['hooks']['SessionStart'] = [{'hooks': [{'command': sys.executable, 'args': ['-m', 'playbook.hooks', 'session-start', '--home', str(env.home.resolve())]}]}]
    p.write_text(json.dumps(d))
    rc, text = run(env)
    assert rc == 1 and 'plugin folder' in text and ('problem' in text)


def test_hook_stdout_is_a_problem(env):
    healthy(env)
    out = []
    rc = doctor.doctor(out.append, claude_version_fn=lambda: '2.1.0', run_hook=lambda py, h: (0, 50, b'banner', b''))
    text = '\n'.join(out)
    assert rc == 1 and 'pre-action hook' in text and ('problem' in text)


def test_claude_version_cmd_shim(monkeypatch):
    import subprocess
    import playbook.connect as conn
    monkeypatch.setattr(conn, 'find_claude', lambda: 'claude.cmd')
    def fake(argv, **kw):
        if str(argv[0]).endswith('.cmd'): raise OSError(193, 'bad exe')
        return subprocess.CompletedProcess(argv, 0, '2.1.346 (Claude Code)\n', '')
    monkeypatch.setattr(doctor.subprocess, 'run', fake)
    assert doctor.claude_version().startswith('2.1.346')


def test_newest_checked_once_and_stops_early(env, monkeypatch):
    healthy(env)
    p = next((env.cfg / 'projects').iterdir()) / 's.jsonl'
    p.write_text((p.read_text().strip() + '\n') * 201)
    orig_loads, orig_rec, seen, loads = doctor.json.loads, doctor._recognised, [], []
    monkeypatch.setattr(doctor.json, 'loads', lambda s, *a, **k: (loads.append(1), orig_loads(s, *a, **k))[1])
    monkeypatch.setattr(doctor, '_recognised', lambda q: (seen.append(q), orig_rec(q))[1])
    run(env)
    assert len(seen) == 1 and len(loads) < 10


def test_doctor_recognises_first_row_without_parsing_deep_later_line(env):
    healthy(env)
    p = next((env.cfg / "projects").iterdir()) / "s.jsonl"
    p.write_text(p.read_text() + "["*20000 + "]"*20000 + "\n")
    rc, text = run(env)
    assert rc == 0 and "newest session file: recognised" in text


def test_doctor_skips_excluded_newest_session(env, monkeypatch):
    healthy(env)
    p = next((env.cfg / 'projects').iterdir()) / 's.jsonl'
    row = json.loads(p.read_text())
    row['cwd'] = '/work/secret'
    p.write_text(json.dumps(row) + '\n')
    tr = sys.modules['playbook.transcripts']
    tr._head_cwds = lambda path: ['/work/secret']
    tr.project_chain = events.project_chain
    tr.consent = lambda: {'agreed': True, 'excluded': [events.project_key('/work/secret')], 'files': {}}
    monkeypatch.setattr(doctor, '_recognised', lambda path: (_ for _ in ()).throw(AssertionError('excluded session read')))
    rc, text = run(env)
    assert 'newest session file' not in text


def test_doctor_reports_hooks_json_with_wrong_shape(env):
    healthy(env)
    (env.home / "claude-plugin/playbook/hooks/hooks.json").write_text('{"hooks": "broken"}')
    rc, text = run(env)
    assert rc == 1 and "hooks.json cannot be read" in text


def test_doctor_reports_deeply_nested_guidance_json(env):
    healthy(env)
    (env.home / "guidance.json").write_text("["*20000 + "]"*20000)
    rc, text = run(env)
    assert rc == 1 and "guidance.json cannot be read" in text


def test_a_plugin_built_with_python_dash_m_is_reported_and_the_hook_error_is_shown(env):
    healthy(env)
    hooks = env.home / "claude-plugin" / "playbook" / "hooks" / "hooks.json"
    old = json.loads(hooks.read_text())
    old["hooks"]["PreToolUse"][0]["hooks"][0]["args"] = ["-m", "playbook.hooks", "pre-action", "--home", str(env.home.resolve())]
    hooks.write_text(json.dumps(old))
    rc, text = run(env, code=1, err=b"Traceback (most recent call last):\nImportError: cannot import name 'x'\n")
    assert rc == 1 and "older version" in text and "ImportError: cannot import name 'x'" in text and "pip install -e" not in text
