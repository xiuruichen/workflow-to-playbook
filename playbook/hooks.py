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

try:  # an error while importing must not reach Claude Code: the hook then does nothing
    from . import events
    from .actions import describe, fits, show
    from .base import UserError, _append_lines, home, write_atomic
except Exception:  # noqa: BLE001
    events = None

MAX_STDIN = 4_000_000
MAX_CONTEXT = 1500
LOG_CAP = 50_000
SCAN_EVERY = 60  # seconds between background scans, unless forced
SCAN_STALE = 300  # a scan lock older than this belongs to a process that died
HINT_EVERY = 86_400
CONTROL = re.compile("[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")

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
    except BaseException:  # noqa: BLE001  the log must not be the thing that fails
        pass


def _emit(obj: dict) -> None:
    data = json.dumps(obj, ensure_ascii=True).encode("ascii")  # ASCII escapes: the same bytes whatever the console's code page
    try:
        out = getattr(sys.stdout, "buffer", None)
        if out is not None:
            out.write(data)
            out.flush()
        else:
            sys.stdout.write(data.decode("ascii"))
            sys.stdout.flush()
    except (OSError, ValueError):  # Claude Code closed the pipe: nothing left to tell
        pass


def _read_input() -> dict:
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        return {}
    try:
        raw = stream.read(MAX_STDIN + 1)
        if len(raw) > MAX_STDIN:
            return {}
        data = json.loads(raw.decode("utf-8-sig", "replace"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _repo(cwd: str) -> tuple[str, Path | None]:
    """(project folder, git folder) for cwd, found by walking up to the folder that holds `.git`; no subprocess. A linked worktree counts as its main
    folder. Outside any repository the project is cwd itself and there is no git folder."""
    try:
        start = Path(cwd).expanduser()
        for folder in (start, *start.parents):
            git = folder / ".git"
            if git.is_file():
                text = git.read_text(encoding="utf-8", errors="replace")[:1000].strip()
                if not text.startswith("gitdir:"):
                    return str(folder), None
                target = Path(text[7:].strip())
                target = target if target.is_absolute() else folder / target
                main = target.parent.parent.parent if target.parent.name == "worktrees" else folder
                return str(main), (target if target.is_dir() else None)  # a missing git folder: the branch is unknown, never the parent's
            if git.is_dir():
                return str(folder), git
    except (OSError, ValueError, RuntimeError):
        pass
    return str(cwd or ""), None


def branch_of(cwd: str) -> str:
    """The current branch from HEAD; "" when unknown or detached."""
    git = _repo(cwd)[1]
    try:
        head = (git / "HEAD").read_text(encoding="utf-8", errors="replace")[:300].strip() if git else ""
    except OSError:
        return ""
    return head[16:] if head.startswith("ref: refs/heads/") else ""


def _scope(cwd: str) -> str:
    """The project key rules are matched with: "" (global rules only) when the engineer left this project out."""
    root = _repo(cwd)[0]
    try:
        excluded = json.loads((home() / "sources.json").read_text(encoding="utf-8")).get("excluded") or []
    except (OSError, ValueError, AttributeError):
        excluded = []
    keys = {events.project_key(root), events.project_key(cwd)}
    return "" if keys & set(excluded) else events.project_key(root)


def _agreed() -> bool:
    """Hooks speak only while the engineer's agreement to read sessions stands and the store exists; they never create it."""
    try:
        return json.loads((home() / "sources.json").read_text(encoding="utf-8")).get("agreed") is True
    except (OSError, ValueError, AttributeError):
        return False


def _line(text: str, cap: int = 300) -> str:
    return " ".join(CONTROL.sub(" ", text).split())[:cap] if isinstance(text, str) else ""


# ---- session-start -----------------------------------------------------------------------------------------------------------------------

def _stamp(g) -> float:
    return g.last if isinstance(g.last, (int, float)) and g.last == g.last else 0.0


def session_text(items: list, project: str) -> str:
    rules = sorted(events.approved(items, project), key=lambda g: (g.scope != project, -_stamp(g)))  # this project's first, then newest
    lines = [f"- {t}" for g in rules if (t := _line(g.text))]
    if not lines:
        return ""
    budget = MAX_CONTEXT - len(HEAD) - len(TAIL) - 4
    kept, used = [], 0
    for reserve in (0, 60):  # first try to fit every rule; if one does not fit, keep room for the "N more" note
        kept, used = [], 0
        for line in lines:  # a rule that does not fit is left out whole; a shorter one after it may still fit
            if used + len(line) + 1 <= budget - reserve:
                kept.append(line)
                used += len(line) + 1
        if len(kept) == len(lines):
            break
    if len(kept) < len(lines):
        kept.append(f"({len(lines) - len(kept)} more: use the consult tool)")
    return "\n".join([HEAD, *kept, TAIL])


def _hint_due() -> bool:
    path = home() / "hint.json"
    try:
        last = float(json.loads(path.read_text(encoding="utf-8")).get("t", 0))
    except (OSError, ValueError, AttributeError, TypeError, OverflowError):
        last = 0.0
    if 0 <= time.time() - last < HINT_EVERY:  # a stamp from the future (clock set back) counts as due
        return False
    try:
        write_atomic(path, json.dumps({"t": time.time()}), shared=True)
    except Exception:  # noqa: BLE001  not being able to note the hint must not drop it
        pass
    return True


def session_start(data: dict) -> dict | None:
    items = events.read_guidance()
    text = session_text(items, _scope(str(data.get("cwd") or "")))
    waiting = sum(1 for g in items if g.status == "proposed")
    if waiting and _hint_due():
        text += "\n\n" if text else ""
        text += f"{waiting} proposed working rule{'s' if waiting != 1 else ''} from this engineer's past decisions wait for their review (`playbook review`). None is in force yet."
    if not text:
        return None
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}


# ---- pre-action --------------------------------------------------------------------------------------------------------------------------

def _drop_torn_tail(path: Path) -> None:
    """A hook killed mid-append leaves a last line without its newline, which would stop every later note: cut that fragment off."""
    if path.is_file() and path.stat().st_size:
        data = path.read_bytes()
        if not data.endswith(b"\n"):
            path.write_bytes(data[: data.rfind(b"\n") + 1])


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
            _drop_torn_tail(path)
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


GIT_ELSEWHERE = re.compile(r"\bgit\b[^;&|\n]*?\s(?:-C|--git-dir|--work-tree)[\s=]")


def pre_action(data: dict) -> dict | None:
    cwd = str(data.get("cwd") or "")
    given = data.get("tool_input")
    command = str(given.get("command") or "") if isinstance(given, dict) else ""
    branch = "" if GIT_ELSEWHERE.search(command) else branch_of(cwd)  # `git -C other ...` acts on another repository: this one's branch does not apply
    acts = describe(str(data.get("tool_name") or ""), given, cwd, branch)
    if not acts:
        return None
    hits = []
    for g in events.approved(events.read_guidance(), _scope(cwd)):
        try:
            act = next((a for a in acts if g.action == "ask" and isinstance(g.when, dict) and g.when and fits(g.when, a)), None)
            if act and _line(g.text):
                hits.append((g, show(act)))
        except Exception:  # noqa: BLE001  one damaged rule must not remove the others
            continue
    if not hits:
        return None
    try:
        _note_pause(events.asked_path(), json.dumps({"id": str(data.get("tool_use_id") or "")[:80], "g": [g.id for g, _ in hits], "t": time.time()}))
    except Exception:  # noqa: BLE001  not being able to note the pause must not remove the pause
        pass
    g, what = hits[0]
    more = f" (and {len(hits) - 1} more rule{'s' if len(hits) > 2 else ''})" if len(hits) > 1 else ""
    why = f'Your own approved rule asks to check with you before this ({_line(what, 100)}): "{_line(g.text, 300)}"{more}. To change or remove it: `playbook review`.'
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": why}}


# ---- prompt ------------------------------------------------------------------------------------------------------------------------------

DECIDE = re.compile(r"^/?playbook\s+(approve|reject)\s+([0-9]{1,6}(?:[\s,]+[0-9]{1,6})*)$", re.I)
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
            out += [f"  {g.n}. {_line(g.text)} ({coding.effect(g)})" for g in wait[:30]]
            out += [f"Approved rules ({len(live)}):" if live else "No rules are approved yet."]
            out += [f"  {g.n}. {_line(g.text)} ({coding.effect(g)})" for g in live[:30]]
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
    if not force and stamp.is_file() and -5 <= now - stamp.stat().st_mtime < SCAN_EVERY:  # a stamp from the far future is ignored
        return
    try:
        if lock.is_file() and not 0 <= now - lock.stat().st_mtime <= SCAN_STALE:
            lock.unlink()
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # exists = another scan is running
    except FileExistsError:
        return
    os.close(fd)
    try:
        from . import coding

        coding.scan(False, lambda *a: None)
        stamp.write_text(str(now), encoding="ascii")  # only after a scan that worked, so a failed one is tried again at the next event
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


# ---- entry -------------------------------------------------------------------------------------------------------------------------------

def main(event: str, force: bool = False) -> int:
    """Always 0. Prints at most one JSON object, and nothing when the engineer withdrew consent or the store is gone."""
    try:
        if events is None or not home().is_dir() or not _agreed():
            return 0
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
    """`<event> [--home PATH | --home=PATH] [--force]`. A store that cannot be told for sure (empty, relative, repeated) means do nothing."""
    try:
        args, homes, force = [], [], False
        it = iter(argv)
        for a in it:
            if a == "--home":
                homes.append(next(it, ""))
            elif a.startswith("--home="):
                homes.append(a[7:])
            elif a == "--force":
                force = True
            else:
                args.append(a)
        if len(homes) > 1 or (homes and not os.path.isabs(homes[0])):
            return 0
        if homes:
            os.environ["PLAYBOOK_HOME"] = homes[0]  # the plugin's hooks do not inherit the setting from the engineer's shell
        return main(args[0] if args else "", force)
    except BaseException:  # noqa: BLE001
        return 0


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
