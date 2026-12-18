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

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

try:  # an error while importing must not reach Claude Code: the hook then does nothing
    from . import base, events
    from .actions import describe, fits, show
    from .base import UserError, _append_lines, home, write_atomic
except Exception:  # noqa: BLE001
    events = None

MAX_STDIN = 4_000_000
MAX_CONTEXT = 9000  # Claude Code allows 10,000 for a hook's additionalContext
LOG_CAP = 50_000
SCAN_EVERY = 60  # seconds between background scans, unless forced
SCAN_STALE = 300  # a scan lock older than this belongs to a process that died
HINT_EVERY = 86_400
REPEAT_EVERY = 43_200  # at most one repeat line per 12 hours, over all sessions
REPEAT_SHOWN = 2  # a repeat line for one rule is shown at most twice ever
NOTE_KEEP = 7 * 86_400  # a per-session note is deleted after this
LATE_MAX = 3  # rules added to one message
CONTROL = re.compile("[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]")

HEAD = ("Standing instructions from this engineer. They approved every rule below themselves: follow them without being asked again. "
        "What the engineer says in this session comes first. Each rule is quoted text, one per line:")
TAIL = ("The `consult` tool of the playbook MCP server holds similar past decisions of this engineer. When it has nothing on a question, ask the engineer.")
LATE = "More standing instructions from this engineer, approved by them and not listed at the session start. They apply to the message below; what they say in it comes first:"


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


def branch_of(cwd: str) -> str:
    """The current branch from HEAD; "" when unknown or detached."""
    git = events.repo(cwd)[1]
    try:
        head = (git / "HEAD").read_text(encoding="utf-8", errors="replace")[:300].strip() if git else ""
    except OSError:
        return ""
    return head[16:] if head.startswith("ref: refs/heads/") else ""


def _scope(cwd: str) -> str:
    """The project key rules are matched with: "" (global rules only) when the engineer left this project out."""
    try:
        excluded = json.loads((home() / "sources.json").read_text(encoding="utf-8")).get("excluded") or []
    except (OSError, ValueError, AttributeError, RecursionError):
        excluded = []
    return "" if events.project_chain(cwd) & {x for x in (excluded if isinstance(excluded, list) else [excluded]) if isinstance(x, str)} else events.project_of(cwd)


def _agreed() -> bool:
    """Hooks speak only while the engineer's agreement to read sessions stands and the store exists; they never create it."""
    try:
        return json.loads((home() / "sources.json").read_text(encoding="utf-8")).get("agreed") is True
    except (OSError, ValueError, AttributeError):
        return False


def _line(text: str, cap: int = 600) -> str:
    return " ".join(CONTROL.sub(" ", text).split())[:cap] if isinstance(text, str) else ""


# ---- session-start -----------------------------------------------------------------------------------------------------------------------

def _quote(t: str) -> str:
    return "- " + json.dumps(t, ensure_ascii=False)  # a rule is data: quotes and backslashes are escaped, so it cannot end its own line


def session_parts(items: list, project: str) -> tuple[str, list]:
    """The session-start text and the approved rules that did not fit into it."""
    rules = [g for g in events.order(events.approved(items, project), project) if _line(g.text)]
    if not rules:
        return "", []
    lines = [_quote(_line(g.text)) for g in rules]
    budget = MAX_CONTEXT - len(HEAD) - len(TAIL) - 4
    keep: list[int] = []
    for reserve in (0, 90):  # first try to fit every rule; if one does not fit, keep room for the "N more" note
        keep, used = [], 0
        for i, line in enumerate(lines):  # a rule that does not fit is left out whole; a shorter one after it may still fit
            if used + len(line) + 1 <= budget - reserve:
                keep.append(i)
                used += len(line) + 1
        if len(keep) == len(lines):
            break
    out = [lines[i] for i in keep]
    kept = set(keep)
    left = [g for i, g in enumerate(rules) if i not in kept]
    if left:
        out.append(f"({len(left)} more: use the consult tool; one that fits a message is added to it)")
    return "\n".join([HEAD, *out, TAIL]), left


def session_text(items: list, project: str) -> str:
    return session_parts(items, project)[0]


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


def _evidence(items: list) -> dict:
    """Event id -> Event for the events the proposed rules cite, without parsing the thousands of others: each line starts with its id."""
    want = {i for g in items if g.status == "proposed" and isinstance(g.evidence, list) for i in g.evidence if isinstance(i, str)}
    out: dict = {}
    try:
        with open(events.events_path(), encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith('{"id": "') and line[8:line.find('"', 8)] in want:
                    try:
                        e = events._load(events.Event, json.loads(line))
                        out[e.id] = e
                    except (ValueError, TypeError, AttributeError):
                        continue
    except OSError:
        pass
    return out


def _repeat_line(items: list, project: str) -> tuple[str, bool]:
    """(line, whether a repeat is waiting): one line for the person about the proposal they repeated most and have not been told of twice; no line
    while one was shown in the last 12 hours."""
    path = home() / "repeats.json"
    try:
        st = json.loads(path.read_text(encoding="utf-8"))
        st = st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        st = {}
    shown = st.get("shown") if isinstance(st.get("shown"), dict) else {}
    now = time.time()
    last = events._num(st.get("t"))
    sound = [g for g in items if isinstance(g.evidence, list) and all(isinstance(i, str) for i in g.evidence)]  # one damaged rule must not hide the approved ones
    g = next((g for g in events.repeats(sound, _evidence(sound)) if g.n and _line(g.text) and events.in_scope(g, project) and events._num(shown.get(str(g.n))) < REPEAT_SHOWN), None)
    if g is None:
        return "", False
    if 0 <= now - last < REPEAT_EVERY:
        return "", True
    shown[str(g.n)] = events._num(shown.get(str(g.n))) + 1
    try:
        write_atomic(path, json.dumps({"t": now, "shown": shown}), shared=True)
    except Exception:  # noqa: BLE001
        return "", True  # not noted: showing it again every start would be worse than saying nothing
    text = _line(g.text, 160).replace('"', "'")
    return f'playbook: you have said this {int(events._num(g.count))} times: "{text}". Type "playbook approve {g.n}" to make it a rule, or "playbook reject {g.n}".', True


def _note_path(sid: str) -> Path:
    return home() / f"note-{hashlib.sha256(sid.encode('utf-8', 'replace')).hexdigest()[:20]}.json"  # one file per session: sessions never write the same file


def _note_read(sid: str) -> dict:
    try:
        n = json.loads(_note_path(sid).read_text(encoding="utf-8"))
        return n if isinstance(n, dict) and isinstance(n.get("left"), list) and isinstance(n.get("given"), list) else {}
    except (OSError, ValueError):
        return {}


def _note_clean() -> None:
    cutoff = time.time() - NOTE_KEEP
    for p in home().glob("note-*.json*"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass


STARTED = "started.txt"  # one line per session start: a hash of the session id and the day; `playbook totals` counts them, nothing else reads them


def _note_started(sid: str) -> None:
    """Count sessions run with playbook connected (resumed ones have the same id and count once). Never stops the session."""
    try:
        fd = os.open(home() / STARTED, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "ab") as f:
            f.write(f"{hashlib.sha256(sid.encode('utf-8', 'replace')).hexdigest()[:16]}\t{time.strftime('%Y-%m-%d')}\n".encode("ascii"))
    except OSError:
        pass


def session_start(data: dict) -> dict | None:
    items = events.read_guidance()
    project = _scope(str(data.get("cwd") or ""))
    text, left = session_parts(items, project)
    sid = str(data.get("session_id") or "")
    if sid:
        _note_started(sid)
        try:
            _note_clean()
            old = _note_read(sid)
            ids = [g.id for g in left]
            if ids or old:
                write_atomic(_note_path(sid), json.dumps({"left": ids, "given": [i for i in old.get("given", []) if i in ids]}), shared=True)
        except Exception:  # noqa: BLE001  without a note the rules that did not fit are only not added later
            pass
    try:
        msg, waiting_repeat = _repeat_line(items, project)
    except Exception:  # noqa: BLE001  one damaged stored remark must not take the approved rules away
        msg, waiting_repeat = "", False
    if not msg and not waiting_repeat:
        waiting = sum(1 for g in items if g.status == "proposed")
        if waiting and _hint_due():
            msg = f"playbook: {waiting} proposed working rule{'s' if waiting != 1 else ''} from your past decisions wait for your review (`playbook review`). None is in force yet."
    out: dict = {}
    if text:
        out["hookSpecificOutput"] = {"hookEventName": "SessionStart", "additionalContext": text}
    if msg:
        out["systemMessage"] = msg  # for the person, not for Claude
    return out or None


# ---- pre-action --------------------------------------------------------------------------------------------------------------------------

def _drop_torn_tail(path: Path) -> None:
    """A hook killed mid-append leaves a last line without its newline, which would stop every later note: cut that fragment off."""
    if path.is_file() and path.stat().st_size:
        data = path.read_bytes()
        if not data.endswith(b"\n"):
            os.truncate(path, data.rfind(b"\n") + 1)  # in place under the caller's lock, so an interruption keeps the complete lines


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


WRITES = re.compile(r">|\b(?:tee|cp|mv|rm|del|sed|perl|python[\d.]*|py|node|copy|move|[a-z]+-(?:content|item)|out-file)\b", re.I)


def _in_store(tool: str, given: dict, cwd: str) -> bool:
    """Does this edit or command write a file in playbook's own folder?"""
    norm = lambda p: os.path.normcase(os.path.abspath(p)).replace("\\", "/") + "/"  # noqa: E731
    store = norm(str(home()))
    path = str(given.get("file_path") or given.get("notebook_path") or "")
    if path:
        return tool in ("Edit", "Write", "MultiEdit", "NotebookEdit") and norm(os.path.join(cwd, os.path.expanduser(path))).startswith(store)
    said = os.path.normcase(str(given.get("command") or "")).replace("\\", "/")
    near = "~/" + store[len(norm(os.path.expanduser("~"))):] if store.startswith(norm(os.path.expanduser("~"))) else store
    return (store in said or near in said) and bool(WRITES.search(said))


GIT_ELSEWHERE = re.compile(r"\bgit\b[^;&|\n]*?\s(?:-C|--git-dir|--work-tree)[\s=][^;&|\n]*")


def pre_action(data: dict) -> dict | None:
    cwd = str(data.get("cwd") or "")
    given = data.get("tool_input")
    command, tool, branch = str(given.get("command") or "") if isinstance(given, dict) else "", str(data.get("tool_name") or ""), branch_of(cwd)
    if GIT_ELSEWHERE.search(command):  # `git -C other ...` acts on another repository: this one's branch applies only to the rest of the line
        acts = describe(tool, given, cwd, "") + describe(tool, {"command": GIT_ELSEWHERE.sub("true", command)}, cwd, branch)
    else:
        acts = describe(tool, given, cwd, branch)
    if _in_store(tool, given if isinstance(given, dict) else {}, cwd):
        why = "This changes the files in which playbook keeps your approved rules and what it may read. That is your decision, not the agent's."
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": why}}
    if not acts:
        return None
    if any(a.get("cmd") == "playbook" and a.get("args") and (a["args"][0] in ("approve", "reject", "teach", "connect") or a["args"][0] == "data" and any(f.startswith("--delete") for f in a["flags"])
                                                                  or a["args"][0] == "review" and any(f.startswith("--a") for f in a["flags"])) for a in acts):
        why = "This command can change which rules are in force or what playbook may read. That is your decision, not the agent's."
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": why}}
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
    why = f'Your own approved rule asks to check with you before this ({_line(what, 100)}): "{_line(g.text)}"{more}. To change or remove it: `playbook review`.'
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": why}}


# ---- prompt ------------------------------------------------------------------------------------------------------------------------------

DECIDE = re.compile(r"^/?playbook\s+(approve|reject)\s+([0-9]{1,6}(?:[\s,]+[0-9]{1,6})*)$", re.I)
LIST = re.compile(r"^/?playbook\s+(rules|review)$", re.I)


def _late(data: dict) -> dict | None:
    """Approved rules that did not fit at the session start and match this message: at most LATE_MAX, each once per session."""
    sid = str(data.get("session_id") or "")
    note = _note_read(sid) if sid else {}
    left = [i for i in note.get("left", []) if i not in note.get("given", [])]
    query_text = str(data.get("prompt") or "")
    if not left or not query_text.strip():
        return None
    rules = events.approved(events.read_guidance(), _scope(str(data.get("cwd") or "")))  # withdrawn, rejected or out-of-scope rules are gone here
    stems = lambda t: {w[:3] for w in re.findall(r"[a-z0-9][a-z0-9_.+-]*", str(t).lower())}  # noqa: E731  stem() never cuts a word below 3 letters
    if not stems(query_text) & set().union(*(stems(g.text) for g in rules if g.id in left)):
        return None  # no shared word at all: skip importing the matcher (the import is the costly part)
    from .coding import tokens

    query = tokens(query_text)
    docs = [tokens(g.text) for g in rules]
    hits = sorted(((sc, g) for sc, g in zip(events.bm25(docs, query), rules) if g.id in left and _line(g.text) and events.enough(*sc[:2], query)), key=lambda x: -x[0][0])[:LATE_MAX]
    if not hits:
        return None
    ids = [g.id for _, g in hits]
    write_atomic(_note_path(sid), json.dumps({"left": note["left"], "given": note["given"] + ids}), shared=True)  # noted before it is said: a failure means silence, not a repeat
    text = "\n".join([LATE, *(_quote(_line(g.text)) for _, g in hits)])
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}


def prompt(data: dict) -> dict | None:
    text = " ".join(str(data.get("prompt") or "").split())
    m, ls = DECIDE.match(text), LIST.match(text)
    if not (m or ls):
        return _late(data)  # a sentence that merely contains the words goes to the model untouched
    from . import coding  # only here: this loads far more than a hook should

    out: list[str] = []
    ok = True
    try:
        if m:
            verb = m.group(1).lower()
            ok = not coding.decide([int(n) for n in re.findall(r"\d+", m.group(2))], "approved" if verb == "approve" else "rejected", lambda *a: out.append(" ".join(str(x) for x in a)))
        else:
            wait = coding.proposed()
            live = [g for g in events.read_guidance() if g.status == "approved"]
            out += [f"Proposed rules ({len(wait)}): `playbook approve N` or `playbook reject N`." if wait else "No proposed rules wait for review."]
            out += [f"  {g.n}. {_line(g.text)} ({coding.effect(g)})" for g in wait[:30]]
            if len(wait) > 30:
                out.append(f"  ... and {len(wait) - 30} more proposed rule{'s' if len(wait) > 31 else ''} (`playbook review --list`).")
            out += [f"Approved rules ({len(live)}):" if live else "No rules are approved yet."]
            out += [f"  {g.n}. {_line(g.text)} ({coding.effect(g)})" for g in live[:30]]
            if len(live) > 30:
                out.append(f"  ... and {len(live) - 30} more approved rule{'s' if len(live) > 31 else ''} (`playbook review --list`).")
    except Exception as exc:  # noqa: BLE001
        if not isinstance(exc, UserError):
            raise
        ok = False
        out.append(str(exc).replace(str(Path.home()), "~"))  # a UserError is already a plain sentence made for this person
    # Claude Code adds "operation blocked by hook" before this text whatever we send, so the first words say it worked and that Claude was not asked.
    lead = ("Done. " if ok else "Not done. ") + "Answered by playbook; Claude was not asked and did not see this.\n" if m else "Answered by playbook; Claude was not asked and did not see this.\n"
    return {"decision": "block", "reason": lead + ("\n".join(out) or "Nothing to show."),
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}}  # documented: leaves the typed prompt out of the notice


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
        if lock.is_file() and not -5 <= now - lock.stat().st_mtime <= SCAN_STALE:
            lock.unlink()
        fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # exists = another scan is running
    except FileExistsError:
        return
    os.close(fd)
    try:
        from . import coding

        coding.scan(False, lambda *a: None, budget_s=120)  # leaves time to store what was read before Claude Code ends this hook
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
        if event == "prompt":
            base.LOCK_WAIT = 4.0  # Claude Code ends this hook after 10 seconds and would then send the typed command to the model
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
