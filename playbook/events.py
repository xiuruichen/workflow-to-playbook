"""Decisions a person made in past coding sessions (`events.jsonl`) and the guidance learned from them (`guidance.json`). Standard library only.

An event is one thing the *person* did: something they typed, a tool call they approved or rejected at the prompt, a question they answered. What settings,
a classifier, a script or another agent decided is never an event. Guidance is a rule in words; it reaches an agent only when its status is `approved`.

    Event     id, t, session, project, project_name, kind, text, acts, reason, question, options, chosen, recommended, prompted_by
    Guidance  id, n, text, when, action, scope, scope_name, status, origin, evidence, count, first, last, edited, note
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from .actions import fits
from .base import StoreError, _locked, _path, _write_unlocked
from .security import redact

KINDS = ("said", "approved", "rejected", "answered", "plan_approved", "plan_rejected", "interrupted")
STATUSES = ("proposed", "approved", "rejected")
DROPPED = "dropped"  # a proposal the reader found not to be a working rule: out of sight, not rejected by the person, not offered again unchanged
ORIGINS = ("stated", "fitted", "taught", "suggested")  # suggested: worded by Claude from things the person typed
MAX_TEXT = 300
MAX_RULE = 600  # characters of one rule; a phrase that someone types under many messages is often longer than 300, and half of it is another rule
MAX_SAID = 1500  # of a message the person typed; a longer message often holds several standing demands
GLOBAL = "*"

events_path = lambda: _path("events.jsonl")  # noqa: E731
guidance_path = lambda: _path("guidance.json")  # noqa: E731
sources_path = lambda: _path("sources.json")  # noqa: E731  what the person agreed to read, and how far each file has been read

remarks_path = lambda: _path("remarks.json")  # noqa: E731  ids of the remarks already given to Claude to look for rules in
asked_path = lambda: _path("asked.jsonl")  # noqa: E731  one line per pause a hook asked for: {"id": tool_use_id, "g": [guidance ids], "t": time}


def project_key(cwd: str) -> str:
    """A short stable key for a project folder (the same folder written with other slashes or, on Windows, in other case is the same project)."""
    p = str(cwd or "").replace("\\", "/").rstrip("/")
    if len(p) > 1 and p[1] == ":":
        p = p.lower()
    return hashlib.sha256(p.encode()).hexdigest()[:12]


def project_name(cwd: str) -> str:
    return str(cwd or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1][:60]


def repo(cwd: str) -> tuple[str, Path | None]:
    """(project folder, git folder) for cwd, found by walking up to the folder that holds `.git`; no subprocess. A linked worktree counts as its main
    folder. Outside any repository the project is cwd itself and there is no git folder. A repository in the person's home folder (or above it) does not
    make everything below it one project."""
    try:
        start = Path(cwd).expanduser()
        top = {Path.home(), *Path.home().parents}
        for folder in (start, *start.parents):
            git = folder / ".git"
            if git.is_file():
                if folder in top and folder != start:
                    return str(cwd), None
                text = git.read_text(encoding="utf-8", errors="replace")[:1000].strip()
                if not text.startswith("gitdir:"):
                    return str(folder), None
                target = Path(text[7:].strip())
                target = target if target.is_absolute() else folder / target
                main = (target.parent.parent.parent if target.parent.parent.name == ".git" else target.parent.parent) if target.parent.name == "worktrees" else folder  # a bare repository has no .git folder
                return str(main), (target if target.is_dir() else None)  # a missing git folder: the branch is unknown, never the parent's
            if git.is_dir():
                return (str(cwd), None) if folder in top and folder != start else (str(folder), git)
    except (OSError, ValueError, RuntimeError):
        pass
    return str(cwd or ""), None


def project_of(cwd: str) -> str:
    """The key of the project a folder belongs to: its repository, or the folder itself. Everything that stores or matches a project uses this."""
    return project_key(repo(cwd)[0])


def project_chain(cwd: str) -> set[str]:
    """Keys of the project, the folder and the folders above it up to the home folder: leaving one of these out leaves out what is inside it."""
    out, folder, above = {project_of(cwd), project_key(cwd)}, str(cwd or "").replace("\\", "/").rstrip("/"), project_key(str(Path.home()))
    while "/" in folder.strip("/"):
        folder = folder.rsplit("/", 1)[0]
        if project_key(folder) == above:
            break
        out.add(project_key(folder))
    return out


@dataclass
class Event:
    id: str  # from the transcript's own id, so reading a session twice adds nothing
    t: float
    session: str
    project: str
    kind: str
    project_name: str = ""
    text: str = ""  # at most MAX_SAID characters of the person's own words, redacted
    acts: list[dict] = field(default_factory=list)  # actions.describe of the call decided on
    reason: str = ""  # what the person typed when rejecting, redacted
    question: str = ""
    options: list[str] = field(default_factory=list)
    chosen: str = ""
    recommended: str = ""  # the option marked as recommended, "" if none
    prompted_by: str = ""  # id of the guidance whose question this decision answered: never evidence for that guidance


@dataclass
class Guidance:
    id: str
    text: str  # the rule in words; for `stated` the person's own sentence
    when: dict = field(default_factory=dict)  # conditions on an act (actions.fits); {} = advice with no action to watch
    action: str = "tell"  # "tell" (show it to the agent) or "ask" (also pause when an act fits `when`)
    scope: str = GLOBAL  # a project key, or GLOBAL
    scope_name: str = ""
    status: str = "proposed"
    origin: str = "stated"
    evidence: list[str] = field(default_factory=list)  # event ids
    count: int = 1
    first: float = 0.0
    last: float = 0.0
    edited: bool = False
    n: int = 0  # the number a person types to approve it; given once by update_guidance and never reused
    retires: int = 0  # number of the approved rule this one contradicts; approving this one rejects that one
    check: str = ""  # a word-pattern proposal and the reader: "" not looked at, "offered" given to Claude to judge, "checked" judged
    note: str = ""  # for a person: why it is proposed, or how well it held on decisions left out


def _load(cls, raw: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in raw.items() if k in names})  # a field from a newer version is ignored


def read_events() -> list[Event]:
    path, out = events_path(), []
    if path.is_file():
        with open(path, "rb") as f:
            for n, raw in enumerate(f, 1):
                if not raw.strip():
                    continue
                try:
                    e = _load(Event, json.loads(raw.decode("utf-8")))
                    if e.kind not in KINDS:
                        raise ValueError(f"kind {e.kind!r}")
                except UnicodeDecodeError:
                    if not raw.endswith(b"\n"):
                        break  # a last line cut off half way: what came before it is sound
                    raise StoreError(f"{path} line {n} is not UTF-8 text. Delete that line, then run `playbook scan --again`.") from None
                except (ValueError, TypeError, AttributeError) as exc:
                    if not raw.endswith(b"\n"):
                        break
                    raise StoreError(f"{path} line {n} is not a valid event ({exc}). Delete that line, then run `playbook scan --again`.") from None
                out.append(e)
    return out


def _read_again(ids: set[str]) -> None:
    """These remarks have more text now than when they were given to a reader: give them once more."""
    with _locked(remarks_path()):
        raw = read_json(remarks_path(), {})
        if isinstance(raw, dict) and isinstance(raw.get("seen"), list) and ids & {i for i in raw["seen"] if isinstance(i, str)}:
            _write_unlocked(remarks_path(), json.dumps({**raw, "seen": [i for i in raw["seen"] if i not in ids]}))


def _strings(x):
    """Every text in a stored value, at any depth."""
    if isinstance(x, str):
        yield x
    elif isinstance(x, (list, tuple, dict)):
        for v in x.values() if isinstance(x, dict) else x:
            yield from _strings(v)


def add_events(new: list[Event]) -> int:
    """Append events whose id is not stored yet; how many were added."""
    path = events_path()
    with _locked(path):
        known = read_events()
        have = {e.id for e in known}
        fresh = list({e.id: e for e in new if e.id not in have}.values())
        fuller = {e.id: e for e in new if e.id in have}

        def improves(new: Event, old: Event) -> bool:
            """A longer excerpt, or one without a secret that an older version did not recognise."""
            return new.project == old.project and (len(new.text) + len(new.reason) > len(old.text) + len(old.reason) or any(x != redact(x) for x in _strings(asdict(old))))

        better = [fuller[e.id] if e.id in fuller and improves(fuller[e.id], e) else e for e in known]
        if any(a is not b for a, b in zip(known, better)):  # read again after the person agreed to longer excerpts
            _write_unlocked(path, "".join(json.dumps(asdict(e), ensure_ascii=False) + "\n" for e in better))
            _read_again({b.id for a, b in zip(known, better) if a is not b})
        if fresh:
            old = path.read_bytes() if path.is_file() else b""
            if old and not old.endswith(b"\n"):
                cut = old.rfind(b"\n") + 1
                try:
                    json.loads(old[cut:].decode("utf-8"))
                    old += b"\n"
                except ValueError:
                    old = old[:cut]  # read_events left this half line out too
            _write_unlocked(path, old.decode("utf-8") + "".join(json.dumps(asdict(e), ensure_ascii=False) + "\n" for e in fresh))
    return len(fresh)


def _read_guidance() -> tuple[list[Guidance], int]:
    path = guidance_path()
    if not path.is_file():
        return [], 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        items = [_load(Guidance, g) for g in data["guidance"]]
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise StoreError(f"{path} cannot be read ({exc}). Move it away and run `playbook scan` to propose the rules again.") from None
    saved = data.get("next_n") if isinstance(data, dict) else 0
    return items, saved - 1 if isinstance(saved, int) and not isinstance(saved, bool) and saved > 0 else 0


def read_guidance() -> list[Guidance]:
    return _read_guidance()[0]


def update_guidance(change) -> list[Guidance]:
    """Read, let `change(list)` edit it in place, write back, all under the lock. Numbers come from the saved high-water mark, so a dropped rule's number is never given again."""
    path = guidance_path()
    with _locked(path):
        items, top = _read_guidance()
        top = max(top, max((g.n for g in items), default=0))
        change(items)
        top = max(top, max((g.n for g in items), default=0))
        for g in items:
            if not g.n:
                top += 1
                g.n = top
        _write_unlocked(path, json.dumps({"version": 1, "next_n": top + 1, "guidance": [asdict(g) for g in items]}, ensure_ascii=False, indent=1))
    return items


def held(g: Guidance) -> bool:
    """A proposal from a single remark: kept and listed, but not put in front of the person until they say it again. A ban with a pause is shown at once."""
    return g.status == "proposed" and g.action != "ask" and not g.edited and g.origin in ("stated", "suggested") and len(g.evidence) == 1 and _num(g.count) < 2


def spread(g: Guidance, by_id: dict) -> tuple[int, int]:
    """(different sessions, different days) the rule was said on, from the events its evidence names."""
    seen = [by_id[i] for i in g.evidence if i in by_id]
    return len({e.session for e in seen if e.session}), len({time.strftime("%Y-%m-%d", time.localtime(e.t)) for e in seen if e.t})


def strength(g: Guidance, by_id: dict) -> tuple:
    """Sort key, strongest first: more sessions, more days, then more recent. The number breaks ties, so the order is stable."""
    sessions, days = spread(g, by_id)
    return (-sessions, -days, -_num(g.last), g.n)


def repeats(items: list[Guidance], by_id: dict | None = None) -> list[Guidance]:
    """Proposed rules said on at least 2 different days or in 2 different sessions, strongest first. Pure and light: a hook may call it
    (pass `by_id`, event id -> Event, to save a second reading of events.jsonl)."""
    wanted = [g for g in items if g.status == "proposed" and g.evidence]
    if not wanted:
        return []
    by_id = {e.id: e for e in read_events()} if by_id is None else by_id
    return sorted((g for g in wanted if max(spread(g, by_id)) >= 2), key=lambda g: strength(g, by_id))


def forget(n: int) -> bool:
    """Take guidance number `n` out of sight but keep a mark: a rejected item with no text. The next scan finds the same id or evidence and leaves it, and the number is never given again."""
    def change(items: list[Guidance]) -> None:
        for g in items:
            if g.n == n:
                g.status, g.text, g.when, g.action, g.note = "rejected", "", {}, "tell", ""
    return any(g.n == n for g in update_guidance(change))


def drop_projects(keys) -> int:
    """Delete the stored events of these projects (the person stopped sharing them) and the rules that came only from them; how many events were removed.
    What the person taught directly stays."""
    path, keys = events_path(), set(keys)
    stored = read_events()
    left, gone = {e.id for e in stored if e.project not in keys}, {e.id for e in stored if e.project in keys}

    def change(items: list[Guidance]) -> None:
        items[:] = [g for g in items if g.origin == "taught" or not (g.scope in keys or (g.evidence and not set(g.evidence) & left))]
        for g in items:
            if g.evidence and set(g.evidence) & gone:  # it was also said elsewhere: the rule stays, what was said in the left-out project goes
                g.evidence = [i for i in g.evidence if i not in gone]
                g.count = max(1, len(g.evidence))
                if g.origin == "suggested":
                    g.note = ""
    if guidance_path().is_file():
        update_guidance(change)
    with _locked(path):
        old = read_events()
        keep = [e for e in old if e.project not in keys]
        if len(keep) < len(old):
            _write_unlocked(path, "".join(json.dumps(asdict(e), ensure_ascii=False) + "\n" for e in keep))
            _read_again(gone)  # let back in later, they are new to the reader
    return len(old) - len(keep)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default
    except ValueError:
        return default


def in_scope(g: Guidance, project: str) -> bool:
    return g.scope in (GLOBAL, project)


def approved(items: list[Guidance], project: str) -> list[Guidance]:
    return [g for g in items if g.status == "approved" and in_scope(g, project)]


def conflicts(items: list[Guidance], acts: list[dict], project: str) -> list[Guidance]:
    """Approved guidance that asks to pause before one of these acts."""
    return [g for g in approved(items, project) if g.action == "ask" and g.when and any(fits(g.when, a) for a in acts)]


# ---- matching and repeats, shared by consult and the hooks ------------------------------------------------------------------------------------

MIN_SHARE = 0.3  # of the query's words (weighted) a text must contain to count as matching


def bm25(docs: list[list[str]], query: list[str], k1: float = 1.5, b: float = 0.75) -> list[tuple[float, int]]:
    """For each doc: its score as a share (0..1) of the best a doc could get from the query words that occur anywhere, and how many query words it has.
    Words nobody has used do not count against it: a situation is usually worded more widely than the past."""
    n = len(docs)
    avg = (sum(map(len, docs)) / n) if n else 1.0
    df = Counter(w for d in docs for w in set(d))
    seen = [w for w in set(query) if df[w]]
    idf = {w: math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5)) for w in seen}
    best = sum(idf[w] * (k1 + 1) / (1 + k1 * (1 - b)) for w in seen) or 1.0
    out = []
    for d in docs:
        tf = Counter(d)
        score = sum(idf[w] * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * len(d) / avg)) for w in seen if tf[w])
        out.append((score / best, sum(1 for w in seen if tf[w])))
    return out


def enough(share: float, matched: int, query: list[str]) -> bool:
    return share >= MIN_SHARE and matched >= min(2, len(set(query)))


def _num(x, default=0.0) -> float:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and abs(x) != float("inf") else default


def order(rules: list[Guidance], project: str) -> list[Guidance]:
    """This project's rules first, then by how often they were said, then the most recent."""
    return sorted(rules, key=lambda g: (g.scope != project, -_num(g.count), -_num(g.last)))
