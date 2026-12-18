"""`playbook doctor`: one line per check, `ok` or `problem` with what to do. Prints nothing private: no rule text, no project names, and the home folder is shown as ~."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import __version__
from .base import home

SLOW_MS = 500
SAMPLE = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo doctor"}, "cwd": "doctor-test", "tool_use_id": "doctor"})


def tilde(path) -> str:
    p = Path(path)
    try:
        return "~/" + p.relative_to(Path.home()).as_posix()
    except ValueError:
        pass
    p = str(path)
    return ".../" + Path(p).name  # outside the home folder: the whole path could name a person or a client, the last part is enough to find it


def claude_version() -> str | None:
    from .connect import find_claude, run_claude

    exe = find_claude()
    if not exe:
        return None
    try:
        code, text = run_claude(["--version"])
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (text or "").strip().splitlines()[0][:60] if code == 0 and (text or "").strip() else ""


def _run_hook(python: str, h: Path) -> tuple[int, float, bytes, bytes]:
    """One hook run on harmless input in a temporary store, so nothing is written to the real one, started as the plugin starts it (through its launch.py)."""
    launch = h / "claude-plugin" / "playbook" / "bin" / "launch.py"
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "sources.json").write_text('{"agreed": true}')
        env = {**os.environ, "PLAYBOOK_HOME": tmp}
        t = time.perf_counter()
        start = [str(launch), "playbook.hooks"] if launch.is_file() else ["-m", "playbook.hooks"]
        p = subprocess.run([python, *start, "pre-action"], input=SAMPLE.encode(), capture_output=True, env=env, cwd=tmp, timeout=30)
        return p.returncode, (time.perf_counter() - t) * 1000, p.stdout, p.stderr


def _newest_session(root: Path, excluded=()) -> Path | None:
    found = []
    for f in (root / "projects").glob("*/*.jsonl") if (root / "projects").is_dir() else []:
        try:
            found.append((f.stat().st_mtime, f))
        except OSError:
            continue
    excluded = {str(x) for x in excluded or ()}
    head_cwd = chain = None
    if excluded:
        from . import events, transcripts

        head_cwd, chain = transcripts._head_cwds, events.project_chain
    for _, f in sorted(found, key=lambda x: -x[0]):
        if head_cwd and ((cwds := head_cwd(str(f))) == [] or any(chain(str(c)) & excluded for c in cwds)):  # a file whose folder is not known is not opened either
            continue
        return f
    return None


def _recognised(path: Path) -> bool | None:
    """Do the first rows look like what the reader expects: JSON objects with a type, a session id and a message?"""
    complete = False
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            if i > 200:
                break
            if line.strip() and line.endswith("\n"):
                complete = True
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if isinstance(row, dict) and row.get("type") in ("user", "assistant") and "sessionId" in row and isinstance(row.get("message"), dict):
                return True
    return False if complete else None


def doctor(say, claude_version_fn=None, run_hook=None) -> int:
    bad, agreed, excluded = 0, False, []

    def line(ok: bool | None, what: str, detail: str = "", fix: str = "") -> None:
        nonlocal bad
        bad += ok is False
        say(f"{'ok     ' if ok else 'warn   ' if ok is None else 'problem'}  {what}" + (f": {detail}" if detail else "") + (f". {fix}" if fix and not ok else ""))

    from . import events
    from .base import StoreError

    h = home()
    line(True, "playbook", f"version {__version__}, Python {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")
    cv = (claude_version_fn or claude_version)()
    line(bool(cv), "Claude Code", cv or ("not found" if cv is None else "did not answer to --version"), "Install it, or make sure `claude` runs in this terminal")
    try:
        if not h.is_dir():
            raise FileNotFoundError
        tempfile.NamedTemporaryFile(dir=h).close()
        line(True, "store folder", f"{tilde(h)} is writable")
    except FileNotFoundError:
        line(False, "store folder", f"{tilde(h)} does not exist yet", "Run `playbook connect`")
    except OSError as exc:
        line(False, "store folder", f"{tilde(h)} cannot be written ({type(exc).__name__})", "Set PLAYBOOK_HOME to a folder you can write to")
    n_events = n_prop = n_appr = 0
    try:
        if not h.is_dir():
            raise FileNotFoundError
        damaged = "events.jsonl"
        n_events = len(events.read_events())
        damaged = "guidance.json"
        items = events.read_guidance()
        n_prop, n_appr = sum(g.status == "proposed" for g in items), sum(g.status == "approved" for g in items)
        line(True, "stored files", f"{n_events} decisions, {n_prop} proposed rules, {n_appr} approved rules")
    except FileNotFoundError:
        line(False, "stored files", "not created yet", "Run `playbook connect`")
    except (StoreError, OSError, ValueError, RecursionError) as exc:
        line(False, "stored files", f"{damaged} cannot be read ({type(exc).__name__})", f"Run `playbook scan --again`; if it persists move only {damaged} out of the store folder" + (" (it holds your approved rules, so keep the copy)" if damaged == "guidance.json" else ""))
    try:
        from . import transcripts

        c = transcripts.consent() if h.is_dir() else {}
        excluded = c.get("excluded") or []
        agreed = bool(c.get("agreed"))
        line(bool(c.get("agreed")), "consent", f"agreed, {len(c.get('excluded') or [])} project(s) left out" if c.get("agreed") else "not given yet", "Run `playbook connect`")
        root = transcripts.claude_dir()
    except Exception as exc:  # noqa: BLE001
        line(False, "consent", f"could not be read ({type(exc).__name__})", "Run `playbook connect`")
        root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    plugin, python = h / "claude-plugin", sys.executable
    hooks_json = plugin / "playbook" / "hooks" / "hooks.json"
    if hooks_json.is_file():
        try:
            named = [(ev, e) for ev, evs in json.loads(hooks_json.read_text(encoding="utf-8"))["hooks"].items() for g in evs for e in g["hooks"]]
            entries = [e for _, e in named]
            cmds = {e["command"] for e in entries}
            want = {os.path.normcase(str(h.resolve()))} if os.environ.get("PLAYBOOK_HOME") else set()
            bad_store = any({os.path.normcase(str(a[i + 1])) for a in [e.get("args") or []] for i, x in enumerate(a[:-1]) if x == "--home"} != want for _, e in named)
            missing = [c for c in cmds if not Path(c).exists()]
            python = next(iter(sorted(cmds)), python) if not missing else python
            problem = ("the Python it points to no longer exists" if missing else "it uses another Python than this one" if cmds != {sys.executable} else "it was built by an older version that can run a project's own `playbook` package" if any("-m" in (e.get("args") or []) for e in entries)
                       else "the PreToolUse entry does not invoke pre-action" if not any(ev == "PreToolUse" and "pre-action" in (e.get("args") or []) for ev, e in named)
                       else "it points to another store folder than this one" if bad_store else "")
            line(not problem, "plugin folder", f"{tilde(plugin)}, same Python and store" if not problem else problem, "Run `playbook connect` again")
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            line(False, "plugin folder", "hooks.json cannot be read", "Run `playbook connect` again")
    else:
        line(False, "plugin folder", "not built", "Run `playbook connect`")
    try:
        settings = json.loads((root / "settings.json").read_text(encoding="utf-8"))
        on = settings.get("enabledPlugins", {}).get("playbook@playbook-local")
        line(bool(on), "plugin enabled in Claude Code", "yes" if on else "not enabled", "Run `playbook connect`, then restart Claude Code")
    except (OSError, ValueError, AttributeError, RecursionError):
        line(False, "plugin enabled in Claude Code", "Claude Code's settings.json was not found or not readable", "Run `playbook connect`, then restart Claude Code")
    try:
        code, ms, out, err = (run_hook or _run_hook)(python, h)
        if code != 0 or err.strip() or (out or b"").strip():
            last = (err.decode("utf-8", "replace").strip().splitlines() or [""])[-1][:200]
            line(False, "pre-action hook", f"exit {code}" + (f", wrote an error: {last}" if err.strip() else ", wrote unexpected output" if (out or b"").strip() else ""),
                 "Run `playbook connect` again; if that does not help, install playbook again as docs/claude-code-tool.md in the repository says")
        else:
            line(ms <= SLOW_MS or None, "pre-action hook", f"{ms:.0f} ms", "Slow: antivirus or a slow disk may be scanning Python; Claude Code waits for this before each action")
    except (OSError, subprocess.TimeoutExpired) as exc:
        line(False, "pre-action hook", f"could not run ({type(exc).__name__})", "Run `playbook connect` again")
    log = h / "hooks.log"
    if log.is_file():
        try:
            last = [l for l in log.read_bytes()[-4000:].decode("utf-8", "replace").splitlines() if l.strip()]
        except OSError:
            last = []
        line(True if not last else None, "hook log", f"last entry: {last[-1][:120]}" if last else "empty", "Errors in hooks are ignored so Claude Code keeps working; run `playbook doctor` after the next one")
    else:
        line(True, "hook log", "no errors recorded")
    newest = _newest_session(root, excluded) if agreed else None
    if not agreed:
        line(None, "session files", "not read: no consent given", "Run `playbook connect`")
    elif newest is None:
        line(None, "session files", "none found yet", "Use Claude Code once, then run this again")
    else:
        try:
            ok = _recognised(newest)
            line(ok, "newest session file", "recognised" if ok else "its format is not recognised" if ok is False else "inconclusive (still being written)", "Claude Code may have changed its format; update playbook" if ok is False else "")
        except OSError:
            line(False, "newest session file", "cannot be read", "Check its permissions")
    say("Everything works." if not bad else f"{bad} problem{'s' if bad != 1 else ''} found.")
    return 1 if bad else 0
