"""Reads the person's own decisions out of Claude Code session files (`<claude dir>/projects/*/*.jsonl`) once they have agreed to it. Standard library only.

Only the person's decisions become events: what they typed, tool calls they approved or rejected at the prompt, plan and question answers, interruptions.
Settings, classifiers, SDK callers, peers, sub-agents and hook output never do. Files are read by byte offset, so each run reads only what is new; real
folders are over a gigabyte with lines of many megabytes, so a line is parsed only when a cheap check on its bytes says it could matter.

    sources.json  {"agreed": bool, "excluded": [project keys], "files": {path under the Claude folder: {"offset", "mtime", "head", "session_state": {"pending": {tool_use_id: {"tool", "acts"}}}}}}
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .actions import describe
from .base import _locked, _write_unlocked, home
from .events import MAX_SAID, MAX_TEXT, Event, asked_path, drop_projects, project_chain, project_key, project_name, project_of, read_json, repo, sources_path
from .security import redact

MAX_LINE = 64 * 1024 * 1024  # a longer line is skipped and counted
CHUNK = 4 * 1024 * 1024  # the time budget is checked after this many bytes
HEAD = 256 * 1024
MAX_PENDING = 100
USER_HINTS = (b'"human"', b'"user_', b"user-rejected", b'"answers"', b"Request interrupted")
TYPE = re.compile(rb'"type"\s*:\s*"(user|assistant)"')
CWD = re.compile(rb'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')
PREFER = re.compile(r"\b(always|never|don['’]?t|do not|use|instead|prefer|stop|must|only|from now on|remember|make sure)\b", re.I)
HOME = re.compile(r"(?<![\w.])(?:[A-Za-z]:|/mnt/[a-z]|/var)?[\\/]+(?:Users|home)[\\/]+[^\\/\s\"'<>|:*?]+(?:(?: [A-Z][\w.-]*){1,2}(?=[\\/]))?")
STRIP = (re.compile(r"<pasted_content\b[^>]*>.*?(?:</pasted_content>|$)", re.S), re.compile(r"<system-reminder>.*?(?:</system-reminder>|$)", re.S), re.compile(r"```.*?(?:```|$)", re.S),
         re.compile(r"\[(?:Pasted text|Image) #\d+[^\]]*\]"))
PROMPT = re.compile(r"(?<![\w@/.-])(?!git@)[\w.-]+@[\w.-]+(?=\s+(?:MINGW\d*|MSYS|UCRT64|CLANG\d*)\b|:[~/]\S*\s*[$#%](?:\s|$)|:\s*[$#%](?:\s|$)|\s+[~/]\S*\s*[$#%](?:\s|$))")  # a shell prompt: jo@host MINGW64 ~/x, jo@host:~$
COMMAND = re.compile(r"playbook\s+(?:approve|reject|forget|scan|connect|review|rules|list)\b", re.I)  # a command typed to this tool, not a remark
RECOMMENDED = re.compile(r"\s*\(Recommended\)", re.I)


def claude_dir() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(env).expanduser() if env else Path.home() / ".claude"


# --------------------------------------------------------------------------- projects

@dataclass
class Project:
    key: str
    name: str
    cwd: str
    files: int = 0
    sessions: int = 0
    bytes: int = 0
    last: float = 0.0
    chain: set = field(default_factory=set)  # keys of this folder and those above it


def _files() -> list[tuple[str, int, float]]:
    """(path, size, mtime) of every top-level session file; sub-agent files live in deeper folders and are not listed."""
    out = []
    root = claude_dir() / "projects"
    try:
        with os.scandir(root) as top:
            for d in top:
                try:
                    if not d.is_dir():
                        continue
                    with os.scandir(d.path) as inner:
                        for f in inner:
                            if f.name.endswith(".jsonl") and f.is_file():
                                s = f.stat()
                                out.append((f.path, s.st_size, s.st_mtime))
                except OSError:
                    continue
    except OSError:
        pass
    return out


def _head_cwds(path: str) -> list[str]:
    """Every distinct cwd in the start of a file: whole lines until HEAD is covered and the first few lines are read however long they are (a huge first message must not hide its cwd), and further while none has been found."""
    out: list[str] = []
    try:
        import json

        with open(path, "rb") as f:
            total = lines = 0
            while lines < 4 or total < HEAD or (not out and total < 4 * HEAD):
                line = f.readline()
                if not line:
                    break
                total += len(line)
                lines += 1
                for m in CWD.finditer(line):
                    try:
                        cwd = str(json.loads(b'"' + m.group(1) + b'"'))
                    except ValueError:
                        continue
                    if cwd and cwd not in out:
                        out.append(cwd)
    except (OSError, ValueError):
        pass
    return out


def _head_cwd(path: str) -> str:
    cwds = _head_cwds(path)
    return cwds[0] if cwds else ""


def projects() -> list[Project]:
    """One entry per real working folder named inside the files (a folder's own name is lossy), newest first. Only the start of each file is read."""
    found: dict[str, Project] = {}
    stems: dict[str, set] = {}
    newest: dict[str, float] = {}
    for path, size, mtime in _files():
        cwds = {}
        for raw in _head_cwds(path):
            cwd = repo(raw)[0]
            cwds.setdefault(project_key(cwd), cwd)
        for key, cwd in cwds.items():
            p = found.setdefault(key, Project(key, redact(project_name(cwd)), HOME.sub("~", redact(cwd)), chain=project_chain(cwd)))
            if mtime >= newest.get(key, 0.0):
                newest[key], p.cwd, p.name = mtime, HOME.sub("~", redact(cwd)), redact(project_name(cwd))
            stems.setdefault(key, set()).add(Path(path).stem)
            p.files, p.bytes, p.last = p.files + 1, p.bytes + size, max(p.last, mtime)
    for k, p in found.items():
        p.sessions = len(stems[k])
    return sorted(found.values(), key=lambda p: -p.last)


# --------------------------------------------------------------------------- consent

def consent() -> dict:
    path = home() / "sources.json"
    raw = read_json(path, None)  # reading never creates the folder
    damaged = path.is_file() and not isinstance(raw, dict)
    raw = raw if isinstance(raw, dict) else {}
    files = raw.get("files")
    excluded = raw.get("excluded")
    out = {"agreed": raw.get("agreed") is True, "excluded": [str(k) for k in excluded] if isinstance(excluded, list) else [], "files": files if isinstance(files, dict) else {},
            "gen": str(raw.get("gen") or ""), "excerpt": MAX_SAID if raw.get("excerpt") == MAX_SAID else MAX_TEXT}  # an agreement given to v0.3.0b2 or older was for 300 characters
    return {**out, "damaged": True} if damaged else out


def _save(change) -> None:
    path = sources_path()
    with _locked(path):
        data = consent()
        change(data)
        data.pop("damaged", None)
        import json

        _write_unlocked(path, json.dumps(data, ensure_ascii=False, indent=1))


def agree(excluded: list[str] | None = None) -> None:
    now: set = set()

    def go(d):
        now.update({str(k) for k in excluded or []})
        if set(d["excluded"]) - now:
            d["files"] = {}  # a project is let back in: read from the start again (decisions already stored are recognised by their id)
        if d["excerpt"] != MAX_SAID:
            d["files"], d["excerpt"] = {}, MAX_SAID  # longer excerpts were agreed to now: read the sessions again
        d["agreed"], d["excluded"], d["gen"] = True, sorted(now), secrets.token_hex(4)

    _save(go)
    dropped = set(now)
    if now:
        dropped.update(p.key for p in projects() if (getattr(p, "chain", None) or {p.key}) & now)  # leaving a folder out leaves out the folders inside it too
    if dropped:
        drop_projects(dropped)  # what was read from a project the person now leaves out is deleted, not only ignored from now on; using the full set now, not only the change, retries a deletion that failed last time


def withdraw() -> None:
    """Stop reading. The saved offsets go too. The projects left out are remembered, so connecting again does not quietly read them."""
    if consent().get("damaged"):
        return  # a damaged file counts as not agreed; writing it again would hide that the left-out projects were lost

    def go(d):
        d["agreed"], d["files"], d["gen"] = False, {}, secrets.token_hex(4)

    _save(go)


# --------------------------------------------------------------------------- text

def _own(s) -> str:
    """A stored string: secrets out first, then the home folder."""
    return PROMPT.sub("~", HOME.sub("~", redact(str(s))))


def _own_data(x):
    if isinstance(x, str):
        return _own(x)
    if isinstance(x, dict):
        return {k: _own_data(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_own_data(v) for v in x]
    return x


def short(text: str, limit: int = MAX_TEXT) -> str:
    """Redacted, whitespace-tidy, at most `limit` characters; a longer text keeps the sentences that carry a preference first, in their original order."""
    lines = [x for x in (re.sub(r"\s+", " ", x).strip() for x in _own(text).splitlines()) if x]
    text = _own(joined := " ".join(lines))  # once more: a secret can be split over two lines
    if len(text) <= limit:
        return text
    if text != joined:
        lines = [text]
    parts = [s for x in lines for s in re.split(r"(?<=[.!?])\s+(?!(?:unless|except|otherwise)\b)", x, flags=re.I) if s]
    for i in range(len(parts) - 1, 0, -1):
        if re.match(r"(?:[-*\u2022]\s*)?(?:unless|except|otherwise)\b", parts[i], re.I):  # on a line of its own it still belongs to the rule before it
            parts[i - 1] += " " + parts.pop(i)  # "Never push. Unless I say so." is one rule
    left, picked = limit, set()
    for want in (True, False):
        for i, s in enumerate(parts):
            if bool(PREFER.search(s)) == want and len(s) + (1 if picked else 0) <= left:
                picked.add(i)
                left -= len(s) + (1 if len(picked) > 1 else 0)
    if not picked or not any(i in picked for i, s in enumerate(parts) if PREFER.search(s)) and any(PREFER.search(s) for s in parts):
        first = next((s for s in parts if PREFER.search(s)), parts[0])
        return first[:limit - 1].rstrip() + "…"
    return _own(" ".join(parts[i] for i in sorted(picked)))[:limit]


def persons_words(content) -> str:
    """The text of a user message without what was not typed by the person: pasted blocks, reminders, code fences, quoted lines."""
    if isinstance(content, list):
        content = "\n".join(str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(content, str):
        return ""
    for pat in STRIP:
        content = pat.sub(" ", content)
    return "\n".join(line for line in content.splitlines() if not line.lstrip().startswith(">")).strip()


def _time(row: dict, fallback: float) -> float:
    try:
        return datetime.fromisoformat(str(row.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return fallback


# --------------------------------------------------------------------------- reading

@dataclass
class Scan:
    events: list[Event] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    files: int = 0  # files that had new bytes
    lines: int = 0
    unknown: int = 0  # lines that could not be read
    projects: int = 0  # projects with new lines
    finished: bool = True
    recognised: int = 0  # user / assistant rows understood; 0 with lines > 0 means the format is not one this version knows
    agreed: bool = True
    _state: dict = field(default_factory=dict, repr=False)
    _gen: str = field(default="", repr=False)  # the consent this scan was read under: a scan that finishes after withdraw or a new agree is dropped

    def commit(self) -> None:
        """Remember how far each file was read. Call it after the events are stored: a crash in between only means reading the same lines again (ids make that harmless)."""
        if not self._state:
            return

        def go(d):
            if d["agreed"] and d["gen"] == self._gen:
                d["files"].update(self._state)

        _save(go)
        self._state = {}


def _clean_pending(saved) -> dict:
    """Saved pending calls, rebuilt: anything not shaped like a call is dropped and strings are redacted again (the file may come from an older version)."""
    if not isinstance(saved, dict):
        return {}
    return {str(k)[:80]: {**_own_data({a: v for a, v in c.items() if a != "acts"}), "acts": _own_data(c.get("acts") if isinstance(c.get("acts"), list) else [])}
            for k, c in saved.items() if isinstance(c, dict)}


def _clip_pending(pending: dict) -> dict:
    while len(pending) > MAX_PENDING:
        pending.pop(next(iter(pending)))
    return pending


def _clean_proposer(saved) -> dict:
    """Saved Proposer state, rebuilt: shown values are numbers only, and metric and run names are redacted again."""
    if not isinstance(saved, dict):
        return {}
    shown = {}
    if isinstance(saved.get("shown"), dict):
        for k, v in saved["shown"].items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf"):
                shown[_own(str(k))[:40]] = float(v)
    rows, t = saved.get("rows"), saved.get("t")
    return {"shown": shown, "run": _own(str(saved.get("run") or ""))[:80],
            "rows": int(rows) if isinstance(rows, (int, float)) and not isinstance(rows, bool) and rows > 0 and rows == rows and abs(rows) != float("inf") else 0,
            "t": float(t) if isinstance(t, (int, float)) and not isinstance(t, bool) and t > 0 and t == t and abs(t) != float("inf") else 0.0}


def _proposer_state(proposer) -> dict:
    if proposer is None:
        return {}
    return _clean_proposer({"shown": getattr(proposer, "shown", {}), "run": getattr(proposer, "run", ""), "rows": getattr(proposer, "rows", 0), "t": getattr(proposer, "t", 0.0)})


class _File:
    """What is carried while one file is read."""
    limit = MAX_TEXT  # characters kept of a typed message: what the person agreed to

    def __init__(self, path: str, cwd: str, pending: dict, asked: dict, excluded: set, scan: Scan, proposer):
        self.path, self.cwd, self.pending, self.asked, self.excluded, self.scan, self.proposer = path, cwd, pending, asked, excluded, scan, proposer
        self.keys: dict[str, str] = {}
        self.out: dict[str, bool] = {}
        self.mtime = 0.0
        self.seen: set[str] = set()

    def project(self, cwd: str) -> str:
        if cwd not in self.keys:
            self.keys[cwd] = project_of(cwd)
        return self.keys[cwd]

    def left_out(self, cwd: str) -> bool:
        if cwd not in self.out:
            self.out[cwd] = bool(self.excluded) and bool(project_chain(cwd) & self.excluded)
        return self.out[cwd]

    def event(self, row: dict, n: int | str, kind: str, use: str = "", **kw) -> None:
        cwd = str(row.get("cwd") or self.cwd)
        base = row.get("uuid") or f"{row.get('sessionId', '')}@{row.get('timestamp', '')}"
        self.scan.events.append(Event(id=f"{base}#{n}", t=_time(row, self.mtime), session=str(row.get("sessionId") or Path(self.path).stem)[:80], project=self.project(cwd), kind=kind,
                                      project_name=_own(project_name(repo(cwd)[0])), prompted_by=self.asked.get(use, ""), **kw))

    def row(self, row: dict) -> None:
        if not isinstance(row, dict) or row.get("isSidechain"):
            return
        kind, msg = row.get("type"), row.get("message")
        cwd = str(row.get("cwd") or self.cwd)
        if self.left_out(cwd):
            return
        self.seen.add(self.project(cwd))
        if self.proposer is not None:
            self.scan.checks += self.proposer.feed(row)
        content = msg.get("content") if isinstance(msg, dict) else None
        if kind == "assistant" and isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id"):
                    acts = describe(str(b.get("name") or ""), b.get("input"), cwd, str(row.get("gitBranch") or ""))
                    call = {"tool": _own(str(b.get("name") or ""))[:80], "acts": _own_data(acts)}
                    if call["tool"] == "AskUserQuestion":
                        call["q"] = self.asked_questions(b.get("input"))
                    self.pending[str(b["id"])] = call
            _clip_pending(self.pending)
        elif kind == "user":
            self.user(row, content, cwd)

    @staticmethod
    def asked_questions(given) -> list:
        qs = given.get("questions") if isinstance(given, dict) else None
        return [{"question": short(str(q.get("question", ""))), "options": [short(str(o.get("label", "")) if isinstance(o, dict) else str(o)) for o in q.get("options") or []][:12]}
                for q in (qs if isinstance(qs, list) else [])[:4] if isinstance(q, dict)]

    def user(self, row: dict, content, cwd: str) -> None:
        blocks = [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []
        results = [b for b in blocks if b.get("type") == "tool_result"]
        if not results:
            if persons_words(content).startswith("[Request interrupted by user") or any(str(b.get("text", "")).startswith("[Request interrupted by user") for b in blocks):
                if not self.person(row):
                    return
                use = next(reversed(self.pending), "")
                self.event(row, 0, "interrupted", use, acts=self.pending.pop(use, {}).get("acts", []))
            else:
                self.said(row, content)
            return
        if not self.person(row):
            for b in results:
                self.pending.pop(str(b.get("tool_use_id") or ""), None)
            return
        for bi, b in enumerate(results):
            at = lambda k: b[k] if k in b else row.get(k)  # noqa: E731  a result block may carry its own verdict; the row's is the fallback
            decision = at("permissionDecision") if isinstance(at("permissionDecision"), dict) else {}
            source = str(decision.get("source", ""))
            denied = at("toolDenialKind") == "user-rejected" and (not source or source.startswith("user"))
            accepted = decision.get("decision") == "accept" and source.startswith("user_")
            use = str(b.get("tool_use_id") or "")
            ids = (lambda n: n) if bi == 0 else (lambda n: f"{bi}.{n}")  # the first block keeps its old ids
            call = self.pending.pop(use, {})
            tool, acts = call.get("tool", ""), call.get("acts", [])
            res = row.get("toolUseResult")
            plan = tool == "ExitPlanMode" or (isinstance(res, dict) and ("plan" in res or "shownPlanDigest" in res))
            if tool == "AskUserQuestion" or (isinstance(res, dict) and isinstance(res.get("answers"), dict) and isinstance(res.get("questions"), list)):
                if denied:
                    q = (call.get("q") or [{}])[0]
                    labels = q.get("options", [])
                    self.event(row, ids(0), "rejected", use, question=q.get("question", ""), options=[RECOMMENDED.sub("", x).strip() for x in labels],
                               recommended=next((RECOMMENDED.sub("", x).strip() for x in labels if RECOMMENDED.search(x)), ""), reason=short(str(at("userFeedback") or "")))
                else:
                    self.answered(row, res, use, ids)
            elif denied:
                self.event(row, ids(0), "plan_rejected" if plan else "rejected", use, acts=acts, reason=short(str(at("userFeedback") or ""), self.limit))
            elif accepted:
                self.event(row, ids(0), "plan_approved" if plan else "approved", use, acts=acts)

    @staticmethod
    def person(row: dict, typed: bool = False) -> bool:
        """The row is from the person: not meta, not a compact summary, not another origin or prompt source. Typed words must also say so (`origin` human)."""
        origin = row.get("origin")
        if row.get("isMeta") or row.get("isCompactSummary") or row.get("promptSource", "typed") not in ("typed", "queued"):
            return False
        return origin.get("kind") == "human" if isinstance(origin, dict) else not typed and origin is None

    def said(self, row: dict, content) -> None:
        if not self.person(row, typed=True):
            return
        text = persons_words(content)
        if text and not text.startswith(("<", "/", "!", "[Request interrupted")) and not COMMAND.match(text):
            self.event(row, 0, "said", text=short(text, self.limit))

    def answered(self, row: dict, res, use: str, ids=lambda n: n) -> None:
        if not isinstance(res, dict):
            return
        answers = res.get("answers")
        for i, q in enumerate(res.get("questions") or []):
            if not isinstance(q, dict) or not isinstance(answers, dict):
                continue
            chosen = str(answers.get(q.get("question"), "") or "")
            labels = [str(o.get("label", "")) if isinstance(o, dict) else str(o) for o in q.get("options") or []]
            if not chosen:
                continue
            rec = next((RECOMMENDED.sub("", x).strip() for x in labels if RECOMMENDED.search(x)), "")
            self.event(row, ids(i), "answered", use, question=short(str(q.get("question", ""))), options=[short(RECOMMENDED.sub("", x).strip()) for x in labels][:12],
                       chosen=short(RECOMMENDED.sub("", chosen).strip()), recommended=short(rec))


def _read_file(path: str, start: int, f: _File, deadline: float | None, progress, base: int, total: int) -> tuple[int, bool]:
    """Read whole lines from `start`; (offset after the last whole line handled, whether the end was reached)."""
    off, since, scan = start, 0, f.scan
    hints = _hints()
    with open(path, "rb") as fh:
        fh.seek(start)
        while True:
            if since >= CHUNK:  # between lines, so the offset is always a line start
                since = 0
                if progress:
                    progress(base + off - start, total)
                if deadline is not None and time.monotonic() >= deadline:
                    return off, False
            line = fh.readline(MAX_LINE + 1)
            if not line:
                return off, True
            if not line.endswith(b"\n"):
                if len(line) <= MAX_LINE:
                    return off, True  # still being written: leave it for next time
                while True:  # a line too long to look at: skip to its end
                    more = fh.readline(CHUNK)
                    if not more:
                        off, scan.lines, scan.unknown = fh.tell(), scan.lines + 1, scan.unknown + 1
                        return off, True
                    if progress:
                        progress(base + fh.tell() - start, total)
                    if deadline is not None and time.monotonic() >= deadline:
                        return off, False
                    if more.endswith(b"\n"):
                        break
                off, scan.lines, scan.unknown = fh.tell(), scan.lines + 1, scan.unknown + 1
                continue
            off += len(line)
            since += len(line)
            if len(line.strip()) == 0:
                continue
            scan.lines += 1
            head, tail = line[:16].lstrip(), line[-16:].rstrip()
            if not (head.startswith(b"{") and tail.endswith(b"}")):
                scan.unknown += 1
                continue
            m = TYPE.search(line, 0, 4096) or TYPE.search(line, max(0, len(line) - 4096))  # real rows put "type" after a long "message", so look at both ends
            kind = m.group(1) if m else None
            scan.recognised += bool(m)
            if kind == b"user":
                need = any(h in line for h in USER_HINTS)
            elif kind == b"assistant":
                need = b'"tool_use"' in line
            else:
                need = b'"tool_use"' in line or any(h in line for h in USER_HINTS)  # "type" is somewhere in the middle: decide by what the line holds
            if not need and f.proposer is not None:
                need = any(h in line for h in hints)
            if need:
                try:
                    import json

                    row = json.loads(line)
                    scan.recognised += kind is None and isinstance(row, dict) and row.get("type") in ("user", "assistant")
                    f.row(row)
                except (ValueError, TypeError, AttributeError, RecursionError):
                    scan.unknown += 1
    return off, True


def _hints() -> tuple:
    try:
        from . import runs

        return tuple(runs.HINTS)
    except (ImportError, AttributeError):
        return ()


def _key(path: str) -> str:
    """The saved name of a file: its place under the Claude folder, so the saved state does not hold the home folder."""
    return os.path.relpath(path, claude_dir()).replace("\\", "/")


def _head_hash(path: str, n: int) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha1(fh.read(min(n, 256))).hexdigest()[:16]


def _tail_hash(path: str, off: int) -> str:
    with open(path, "rb") as fh:
        fh.seek(max(0, off - 65536))
        return hashlib.sha1(fh.read(min(off, 65536))).hexdigest()[:16]


def read_new(again: bool = False, budget_s: float | None = None, progress=None) -> Scan:
    """New decisions in every agreed, not excluded project. `again` ignores the saved offsets. With `budget_s` it stops between chunks, newest files first."""
    scan, state = Scan(), consent()
    scan.agreed, scan._gen = state["agreed"], state["gen"]
    if not scan.agreed:
        return scan
    deadline = None if budget_s is None else time.monotonic() + budget_s
    excluded = set(state["excluded"])
    try:
        asked = {}
        p = asked_path()
        if p.is_file():
            import json

            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    r = json.loads(line)
                    if isinstance(r, dict) and r.get("id") and r.get("g"):
                        asked[str(r["id"])] = str(r["g"][0])
                except (ValueError, TypeError, IndexError):
                    continue
    except OSError:
        asked = {}
    try:
        from . import runs
    except ImportError:
        runs = None
    todo = []
    for path, size, mtime in sorted(_files(), key=lambda x: -x[2]):
        saved = state["files"].get(_key(path)) if not again and isinstance(state["files"].get(_key(path)), dict) else {}
        off = saved.get("offset", 0) if isinstance(saved.get("offset"), int) else 0
        if saved and off == size and saved.get("mtime") == mtime:
            continue
        try:
            if off and (size < off or saved.get("head") != _head_hash(path, off) or saved.get("tail", "") not in ("", _tail_hash(path, off))):
                saved, off = {}, 0  # shrunk or replaced (the end of what was read has changed too): read it again from the start
        except OSError:
            continue
        if size > off:
            todo.append((path, size, mtime, off, saved))
    total, done = sum(t[1] - t[3] for t in todo), 0
    touched: set[str] = set()
    limit = consent()["excerpt"]
    for path, size, mtime, off, saved in todo:
        if deadline is not None and time.monotonic() >= deadline:
            scan.finished = False
            break
        sess = saved.get("session_state") if isinstance(saved.get("session_state"), dict) else {}
        cwd = _head_cwd(path)  # a file can hold rows of several projects: each row is checked against the exclusions
        proposer = runs.Proposer() if runs else None
        if proposer is not None:
            st = _clean_proposer(sess.get("proposer"))
            proposer.shown, proposer.run, proposer.rows, proposer.t = st.get("shown", {}), st.get("run", ""), st.get("rows", 0), st.get("t", 0.0)
        f = _File(path, cwd, _clean_pending(sess.get("pending")), asked, excluded, scan, proposer)
        f.mtime, f.limit = mtime, limit
        before = scan.lines
        try:
            new_off, end = _read_file(path, off, f, deadline, progress, done, total)
        except OSError:
            continue
        done += size - off
        scan.files += scan.lines > before
        touched |= f.seen
        scan._state[_key(path)] = {"offset": new_off, "mtime": mtime, "head": _head_hash(path, new_off) if new_off else "", "tail": _tail_hash(path, new_off) if new_off else "", "session_state": {"pending": _clip_pending(f.pending), "proposer": _proposer_state(f.proposer)}}
        if not end:
            scan.finished = False
            break
    scan.projects = len(touched)
    if progress:
        progress(total, total)
    return scan
