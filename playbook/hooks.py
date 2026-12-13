"""What Claude Code runs for the plugin: `python -m playbook.hooks <event> [--home PATH]`, JSON on stdin, JSON on stdout.

    session-start  tell the agent the rules the engineer approved (or, once a day, that proposed rules wait for review)
    pre-action     before a tool call: if an approved rule asks to pause for it, ask the engineer (never allow, never deny)
    prompt         `playbook approve 1 3`, `playbook reject 2`, `playbook rules` typed as a prompt are answered here and never reach the model
    scan           read new decisions from past sessions in the background (only with the engineer's consent)

The one rule above all: fail open. A hook that breaks must never block or slow the engineer's work, so any error, odd input or damaged file prints
nothing and exits 0, and one line (the event and the kind of error, never any content) goes to hooks.log. Standard library plus base/events/actions at
import time: importing pydantic or the MCP package here would add a third of a second to every tool call. `coding` and `transcripts` load only in
the scan and prompt paths.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from . import events
from .actions import describe, show
from .base import UserError, _append_lines, home, write_atomic

MAX_STDIN = 4_000_000
MAX_CONTEXT = 1500
LOG_CAP = 50_000
SCAN_EVERY = 60  # seconds between background scans, unless forced
SCAN_STALE = 300  # a scan lock older than this belongs to a process that died
HINT_EVERY = 86_400

HEAD = "This engineer has approved these working rules, taken from their own past decisions:"
TAIL = ("The `consult` tool of the playbook MCP server holds similar past decisions of this engineer. When it has nothing on a question, ask the engineer.")


def _log(event: str, exc: BaseException) -> None:
    """One line, no content: when, which event, which kind of error and where in our own code."""
    try:
        h = home()
        if not h.is_dir():
            return
        path, tb = h / "hooks.log", exc.__traceback__
        while tb and tb.tb_next:
            tb = tb.tb_next
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {event[:20]} {type(exc).__name__} line {tb.tb_lineno if tb else 0}\n"
        old = path.read_bytes() if path.is_file() else b""
        if len(old) > LOG_CAP:
            old = old[-LOG_CAP // 2:]
            old = old[old.find(b"\n") + 1:]
        path.write_bytes(old + line.encode("ascii", "replace"))
    except Exception:  # noqa: BLE001  the log must not be the thing that fails
        pass


def _emit(obj: dict) -> None:
    data = json.dumps(obj, ensure_ascii=True).encode("ascii")  # ASCII escapes: the same bytes whatever the console's code page
    out = getattr(sys.stdout, "buffer", None)
    if out is not None:
        out.write(data)
        out.flush()
    else:
        sys.stdout.write(data.decode("ascii"))
        sys.stdout.flush()


def _read_input() -> dict:
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return {}
    raw = stream.read(MAX_STDIN + 1)
    if len(raw) > MAX_STDIN:
        return {}
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def branch_of(cwd: str) -> str:
    """The current branch from .git/HEAD, looking upward from cwd; a worktree's `.git` is a file that points at the real folder. No subprocess."""
    try:
        d = Path(cwd).resolve() if cwd else None
        for folder in ([d, *d.parents][:25] if d else []):
            git = folder / ".git"
            if git.is_file():
                text = git.read_text(encoding="utf-8", errors="replace").strip()
                if not text.startswith("gitdir:"):
                    return ""
                target = Path(text[7:].strip())
                git = target if target.is_absolute() else folder / target
            if git.is_dir():
                head = (git / "HEAD").read_text(encoding="utf-8", errors="replace").strip()
                return head[16:] if head.startswith("ref: refs/heads/") else ""
    except (OSError, ValueError):
        pass
    return ""


def _line(text: str, cap: int = 300) -> str:
    return " ".join(str(text).split())[:cap]


# ---- session-start -----------------------------------------------------------------------------------------------------------------------

def session_text(items: list, project: str) -> str:
    rules = sorted(events.approved(items, project), key=lambda g: (g.scope != project, -(g.last or 0)))  # this project's first, then newest
    lines = [f"- {_line(g.text)}" for g in rules if _line(g.text)]
    if not lines:
        return ""
    fixed = len(HEAD) + len(TAIL) + 4
    budget, kept, used = MAX_CONTEXT - fixed, [], 0
    for i, line in enumerate(lines):
        more = f"(+{len(lines) - i} more: use the consult tool)"
        # keep a rule only if it and the "N more" note (if any rule would be cut) still fit
        if used + len(line) + 1 + (0 if i == len(lines) - 1 else len(more) + 1) > budget:
            break
        kept.append(line)
        used += len(line) + 1
    cut = len(lines) - len(kept)
    if cut:
        kept.append(f"({cut} more: use the consult tool)")
    return "\n".join([HEAD, *kept, TAIL])


def _hint_due() -> bool:
    path = home() / "hint.json"
    try:
        last = float(json.loads(path.read_text(encoding="utf-8")).get("t", 0))
    except (OSError, ValueError, AttributeError, TypeError):
        last = 0.0
    if time.time() - last < HINT_EVERY:
        return False
    write_atomic(path, json.dumps({"t": time.time()}), shared=True)
    return True


def session_start(data: dict) -> dict | None:
    items = events.read_guidance()
    text = session_text(items, events.project_key(str(data.get("cwd") or "")))
    if not text:
        waiting = sum(1 for g in items if g.status == "proposed")
        if not waiting or not _hint_due():
            return None
        text = f"{waiting} proposed working rule{'s' if waiting != 1 else ''} from this engineer's past decisions wait for their review (`playbook review`). None is in force yet."
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}


# ---- pre-action --------------------------------------------------------------------------------------------------------------------------

def _note_pause(path: Path, line: str, wait: float = 0.3) -> None:
    """Append under the same lock file the other writers use, but give up after `wait` seconds: base._locked waits up to 15 s and Claude Code kills this hook
    after 5, which would lose the pause itself. A pause with no note is better than no pause."""
    fd = os.open(path.with_name(path.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, 0)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    return
                time.sleep(0.02)
        try:
            _append_lines(path, [line])
        finally:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, 0)
                try:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def pre_action(data: dict) -> dict | None:
    cwd = str(data.get("cwd") or "")
    acts = describe(str(data.get("tool_name") or ""), data.get("tool_input"), cwd, branch_of(cwd))
    if not acts:
        return None
    hits = events.conflicts(events.read_guidance(), acts, events.project_key(cwd))
    if not hits:
        return None
    try:
        _note_pause(events.asked_path(), json.dumps({"id": str(data.get("tool_use_id") or "")[:80], "g": [g.id for g in hits], "t": time.time()}))
    except Exception:  # noqa: BLE001  not being able to note the pause must not remove the pause
        pass
    rules = "; ".join(f'"{_line(g.text, 200)}"' for g in hits[:3])
    why = f"The engineer's own approved rule asks to check with them before this ({show(acts[0])[:100]}): {rules}"
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": why}}


# ---- prompt ------------------------------------------------------------------------------------------------------------------------------

DECIDE = re.compile(r"^/?playbook\s+(approve|reject)\s+(\d+(?:[\s,]+\d+)*)$", re.I)
LIST = re.compile(r"^/?playbook\s+(rules|review)$", re.I)


def prompt(data: dict) -> dict | None:
    text = " ".join(str(data.get("prompt") or "").split())
    m, ls = DECIDE.match(text), LIST.match(text)
    if not (m or ls):
        return None  # a sentence that merely contains the words goes to the model untouched
    from . import coding  # only here: this loads far more than a hook should

    out: list[str] = []
    try:
        if m:
            verb = m.group(1).lower()
            coding.decide([int(n) for n in re.findall(r"\d+", m.group(2))], "approved" if verb == "approve" else "rejected", lambda *a: out.append(" ".join(str(x) for x in a)))
        else:
            wait = coding.proposed()
            live = [g for g in events.read_guidance() if g.status == "approved"]
            out += [f"Proposed rules ({len(wait)}): `playbook approve N` or `playbook reject N`." if wait else "No proposed rules wait for review."]
            out += [f"  {g.n}. {_line(g.text)}" for g in wait[:30]]
            out += [f"Approved rules ({len(live)}):" if live else "No rules are approved yet."]
            out += [f"  {g.n}. {_line(g.text)}" for g in live[:30]]
    except Exception as exc:  # noqa: BLE001
        if not isinstance(exc, UserError):
            raise
        out.append(str(exc))  # a UserError is already a plain sentence made for this person
    return {"decision": "block", "reason": "\n".join(out) or "Done."}


# ---- scan --------------------------------------------------------------------------------------------------------------------------------

def scan(force: bool = False) -> None:
    from . import transcripts

    if not transcripts.consent().get("agreed"):
        return
    h = home()
    stamp, lock = h / "scan.stamp", h / "scan.lock"
    now = time.time()
    if not force and stamp.is_file() and now - stamp.stat().st_mtime < SCAN_EVERY:
        return
    try:
        if lock.is_file() and now - lock.stat().st_mtime > SCAN_STALE:
            lock.unlink()
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # exists = another scan is running
    except FileExistsError:
        return
    os.close(fd)
    try:
        stamp.write_text(str(now), encoding="ascii")
        from . import coding

        coding.scan(False, lambda *a: None)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


# ---- entry -------------------------------------------------------------------------------------------------------------------------------

def main(event: str, force: bool = False) -> int:
    """Always 0. Prints at most one JSON object."""
    try:
        if event == "scan":
            _read_input()
            scan(force)
            return 0
        handler = {"session-start": session_start, "pre-action": pre_action, "prompt": prompt}.get(event)
        if handler is None:
            return 0
        result = handler(_read_input())
        if result:
            _emit(result)
    except BaseException as exc:  # noqa: BLE001  fail open, even on KeyboardInterrupt
        _log(event, exc)
    return 0


def _cli(argv: list[str]) -> int:
    args, home_dir, force = [], None, False
    it = iter(argv)
    for a in it:
        if a == "--home":
            home_dir = next(it, None)
        elif a == "--force":
            force = True
        else:
            args.append(a)
    if home_dir:
        os.environ["PLAYBOOK_HOME"] = home_dir  # the plugin's hooks do not inherit the setting from the engineer's shell
    return main(args[0] if args else "", force)


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
