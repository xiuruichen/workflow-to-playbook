"""Turn what an engineer decided in past coding sessions into guidance they approve once, then hand it to the agent.

Two sources, both from events.jsonl and both only proposals until the person approves:

- `stated`: a lasting preference the person typed ("never commit to main") or gave as the reason for rejecting a tool call. Repeats are merged; when a
  later statement says the opposite, it wins and the note says so.
- `fitted`: an act the person keeps rejecting at the prompt (at least 5 decisions, at least 80% rejections, still 80% with any one decision left
  out). Never a rule that approves anything: what a person let through once says little about what they want.

`merge` keeps whatever the person did (status, edits, number); `scan`, `listing`, `decide`, `review` and `forget` are what the commands call.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import re
import time
from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime
from difflib import SequenceMatcher

from . import events as ev
from .base import UserError, _locked, _write_unlocked, home
from .events import GLOBAL, Event, Guidance
from .security import redact
from .actions import describe, fits
from .stated import EDIT_VERB, PAUSE_RX, Stated, _flag_literal, find

MIN_DECISIONS, MIN_REJECT_RATE = 5, 0.8
SAME_WORDS, SAME_TOPIC = 0.5, 0.7  # how much two sentences must share to count as one rule, and as one subject (to see that one contradicts the other)
EVERYWHERE = re.compile(r"\b(?:everywhere|all (?:my )?(?:projects|repos|repositories)|in general|in every (?:project|repo)|any project|any repo)\b", re.I)
EXCEPTION = re.compile(r"\b(unless|except(?: when| for| if)?|without (?:asking|checking|permission)|only when|only if)\b[^,.;]*", re.I)

STOP = set("a an the and or but to of in on at for with from by is are was were be been it its this that these those i me my we our you your they them there here as so if then than "
           "too very just also please pls can could would will should shall do does did have has had up out into over any some all each every one more most such".split())
POLARITY = {"never", "always", "dont", "don", "not", "stop", "avoid", "use", "ever", "instead", "rather", "no", "only", "must", "need", "make", "sure", "ensure", "going", "forward", "now"}


def stem(w: str) -> str:
    for suffix in ("ing", "ed", "es", "s", "ly"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3:
            return w[: -len(suffix)]
    return w


def tokens(text: str, drop: set | None = None) -> list[str]:
    """Words of a sentence as stems, without small words (and without `drop`); `don't` is `dont`."""
    out = []
    for w in re.findall(r"[a-z0-9][a-z0-9_.+-]*", str(text).lower().replace("'", "").replace("’", "")):
        w = w.strip(".-_")
        if w and w not in STOP and not (drop and w in drop):
            out.append(stem(w))
    return out


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def day(t: float) -> str:
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not t:
        return "an unknown day"
    try:
        return datetime.fromtimestamp(t).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return "an unknown day"


def when_text(when: dict) -> str:
    """The conditions of a rule as one short line: `git push --force`, `edit db/migrations/*`, `git commit (branch main)`."""
    if not isinstance(when, dict) or not when:
        return ""
    if isinstance(when.get("any"), list):
        return " or ".join(when_text(w) for w in when["any"] if isinstance(w, dict))
    if when.get("tool") == "edit" or (when.get("path") and not when.get("cmd")):
        base = f"edit {when.get('path', '')}".strip()
    else:
        base = " ".join(x for x in (when.get("cmd") or when.get("tool") or "", when.get("flag", ""), when.get("arg", "")) if x)
    return (base + (f" (branch {when['branch']})" if when.get("branch") else "")).strip()


# ---------------------------------------------------------------- stated

def _act_when(reason: str, acts: list[dict]) -> dict:
    """A rejection reason may refer to the act it rejected ("don't push without asking"): then the act's own words give the condition."""
    low = set(re.findall(r"[a-z0-9_.*/-]+", reason.lower()))
    for a in acts:
        if a.get("tool") == "bash" and a.get("cmd") and all(w in low for w in a["cmd"].split()):
            return {"cmd": a["cmd"]}
        if a.get("tool") == "edit" and a.get("path") and (a["path"].rsplit("/", 1)[-1].lower() in low or a["path"].lower() in low):
            return {"tool": "edit", "path": a["path"]}
    return {}


def _statements(events: list[Event]) -> list[dict]:
    out = []
    for e in events:
        if e.kind == "said" and e.text:
            found = [(s, False) for s in find(e.text)]
        elif e.kind in ("rejected", "plan_rejected") and e.reason:
            found = [(s, True) for s in find(e.reason, lenient=True)]
        else:
            continue
        for s, from_reason in found:
            when, action = s.when, s.action
            if from_reason and not when and s.negative:
                when = _act_when(s.text, e.acts)
                action = "ask" if when else "tell"
            strength = min(1.0, s.strength + 0.1) if from_reason else s.strength  # a reason typed while rejecting is strong evidence
            out.append({"e": e, "s": s, "when": when, "action": action, "strength": strength, "words": set(tokens(s.text)), "topic": set(tokens(s.text, POLARITY))})
    return out


def _stable_id(origin: str, negative: bool, when: dict, words: set) -> str:
    raw = json.dumps([origin, negative, when, sorted(words)], sort_keys=True)
    return "g-" + hashlib.sha256(raw.encode()).hexdigest()[:10]


def propose(events: list[Event]) -> list[Guidance]:
    """Proposed guidance from what the person said and gave as reasons for rejecting, plus the acts they keep rejecting."""
    return _propose(events)[0]


def _propose(events: list[Event]) -> tuple[list[Guidance], dict[str, str]]:
    """`propose`, and for each proposal that says the opposite of an older statement: its id -> the id the older statement's rule has."""
    events = sorted(events, key=lambda e: e.t)
    clusters: list[list[dict]] = []
    holds: dict[str, list[int]] = defaultdict(list)  # word -> the clusters whose first statement has it: only those can be alike
    for st in _statements(events):
        for i in sorted({i for w in st["words"] for i in holds[w]}):
            head = clusters[i][0]
            if head["s"].negative == st["s"].negative and head["when"] == st["when"] and jaccard(head["words"], st["words"]) >= SAME_WORDS:
                clusters[i].append(st)
                break
        else:
            for w in st["words"]:
                holds[w].append(len(clusters))
            clusters.append([st])
    # a later statement that says the opposite about the same thing replaces the older one, unless each was said in a project of its own
    where = [None if any(EVERYWHERE.search(x["s"].text) for x in c) or not (known := {x["e"].project for x in c if x["e"].project}) else known for c in clusters]
    about: dict[str, list[int]] = defaultdict(list)
    for j, b in enumerate(clusters):
        for w in b[0]["topic"]:
            about[w].append(j)
    dropped: dict[int, int] = {}  # index of the replaced cluster -> index of the one that replaces it
    for i, a in enumerate(clusters):
        for j in range(len(clusters)) if a[0]["when"] else sorted({j for w in a[0]["topic"] for j in about[w]}):
            b = clusters[j]
            if i == j or i in dropped or j in dropped or a[0]["s"].negative == b[0]["s"].negative:
                continue
            same = (a[0]["when"] and a[0]["when"] == b[0]["when"]) or jaccard(a[0]["topic"], b[0]["topic"]) >= SAME_TOPIC
            apart = where[i] is not None and where[j] is not None and len(where[i]) == len(where[j]) == 1 and where[i] != where[j]
            if same and not apart and a[-1]["e"].t < b[-1]["e"].t:
                dropped[i] = j
    out: list[tuple[tuple, Guidance]] = []
    replaces: dict[str, str] = {}
    for k, c in enumerate(clusters):
        if k in dropped:
            continue
        gid = _stable_id("stated", c[0]["s"].negative, c[0]["when"], c[0]["words"])
        c = [x for x in c if x["e"].prompted_by != gid]  # the answer to a pause this rule asked for is not evidence for it
        if not c:
            continue
        evs = list(dict.fromkeys(x["e"].id for x in c))
        projects = {x["e"].project for x in c if x["e"].project}  # a decision with no known project says nothing about where the rule holds
        everywhere = any(EVERYWHERE.search(x["s"].text) for x in c)
        scope = GLOBAL if len(projects) != 1 or everywhere else next(iter(projects))
        name = "" if scope == GLOBAL else next((x["e"].project_name for x in c if x["e"].project_name), "")
        last = max(c, key=lambda x: x["e"].t)
        first_t = min(x["e"].t for x in c)
        notes = [f"This replaced an older statement that said the opposite: \"{clusters[i][-1]['s'].text[:120]}\"." for i, j in dropped.items() if j == k]
        if m := EXCEPTION.search(last["s"].text):
            notes.append(f"It has an exception: \"{m.group(0).strip()}\".")
        notes = list(dict.fromkeys(notes))
        when = last["when"] if len(last["s"].text) <= ev.MAX_RULE else {}  # a sentence that is shown cut short must not pause: the missing end may narrow it
        for i, j in dropped.items():
            if j == k:
                old = clusters[i]
                replaces[gid] = _stable_id("stated", old[0]["s"].negative, old[0]["when"], old[0]["words"])
        g = Guidance(id=gid, text=last["s"].text[:ev.MAX_RULE], when=when,
                     action="ask" if when and c[0]["s"].negative else "tell", scope=scope, scope_name=name, status="proposed", origin="stated", evidence=evs,
                     count=len(evs), first=first_t, last=last["e"].t, note=" ".join(notes))
        out.append(((-g.count, -max(x["strength"] for x in c), -g.last), g))
    out.sort(key=lambda p: p[0])
    return [g for _, g in out] + fitted(events), replaces


# ---------------------------------------------------------------- fitted

def _patterns(acts: list[dict]) -> dict[tuple, dict]:
    """The act patterns of one call, each with the conditions that name it."""
    found: dict[tuple, dict] = {}
    for a in acts:
        if a.get("tool") == "bash" and a.get("cmd"):
            found[("cmd", a["cmd"])] = {"cmd": a["cmd"]}
            for f in a.get("flags", []):
                found[("flag", a["cmd"], f)] = {"cmd": a["cmd"], "flag": f}
            if a.get("branch"):  # never the branch alone: that would pause every act on it
                found[("branch", a["cmd"], a["branch"])] = {"cmd": a["cmd"], "branch": a["branch"]}
        if a.get("tool") == "edit" and "/" in str(a.get("path", "")):
            top = a["path"].split("/", 1)[0]
            if top not in ("..", ".", ""):
                found[("path", top)] = {"tool": "edit", "path": top + "/*"}
    return found


def fitted(events: list[Event]) -> list[Guidance]:
    """Acts the person usually rejects at the prompt, from calls nothing of ours asked about (`prompted_by` empty)."""
    rows = []  # (event, rejected?, patterns)
    for e in events:
        if e.kind in ("approved", "rejected") and not e.prompted_by and e.acts:
            rows.append((e, e.kind == "rejected", _patterns(e.acts)))
    by: dict[tuple, list[tuple[Event, bool]]] = defaultdict(list)
    spec: dict[tuple, dict] = {}
    for e, rej, pats in rows:
        for key, when in pats.items():
            by[key].append((e, rej))
            spec[key] = when
    good = {}
    for key, decided in by.items():
        n, rej = len(decided), sum(r for _, r in decided)
        if n < MIN_DECISIONS or rej / n < MIN_REJECT_RATE:
            continue
        # leave each decision out in turn: the pattern must still be mostly rejected (only the rate is re-checked: with exactly 5 decisions a size test would always fail)
        if all((rej - r) / (n - 1) >= MIN_REJECT_RATE for _, r in decided):
            good[key] = (n, rej, decided)
    out = []
    for key, (n, rej, decided) in good.items():
        if key[0] == "flag" and ("cmd", key[1]) in good:
            continue  # the general pattern already says it
        evs = [e for e, r in decided if r]
        projects = {e.project for e in evs if e.project}
        scope = next(iter(projects)) if len(projects) == 1 else GLOBAL
        text = f"You usually reject `{when_text(spec[key])}`"
        out.append(Guidance(id=_stable_id("fitted", True, spec[key], set()), text=text, when=spec[key], action="ask", scope=scope,
                            scope_name=evs[0].project_name if scope != GLOBAL else "", status="proposed", origin="fitted", evidence=[e.id for e in evs], count=len(evs),
                            first=min(e.t for e in evs), last=max(e.t for e in evs),
                            note=f"You rejected it {rej} of the {n} times you were asked, and still at least 80% with any one of them left out."))
    out.sort(key=lambda g: (-g.count, -g.last))
    return out


# ---------------------------------------------------------------- store

def merge(new: list[Guidance], replaces: dict[str, str] | None = None) -> list[Guidance]:
    """Put proposals into guidance.json. What the person did stays: status, their edits, the number. A rejected item never comes back, and an approved one
    is never rewritten: new evidence only raises its count and last day. `replaces` (from `_propose`) names the older rule a proposal contradicts; if the person
    approved that one, the proposal's note says so and approving the proposal retires it."""
    def change(items: list[Guidance]) -> None:
        for g in new:
            old = next((o for o in items if o.id == g.id), None) or next(
                (o for o in items if o.origin == g.origin == "stated" and set(o.evidence) & set(g.evidence)
                 and (o.text[:250] == g.text[:250]  # the same sentence, read again by a newer version that finds another pause in it
                      or o.when == g.when and o.action == g.action and jaccard(set(tokens(o.text)), set(tokens(g.text))) >= SAME_WORDS)), None)
            prev = next((o for o in items if o.id == (replaces or {}).get(g.id)), None)
            if prev:
                g.retires = prev.n
                if prev.status == "approved":
                    g.note = f"This says the opposite of rule {prev.n}, which you approved: \"{prev.text[:120]}\". Approving this one retires rule {prev.n}. {g.note}".strip()
            if old is None:
                items.append(g)
                continue
            if old.status in ("rejected", ev.DROPPED):
                continue
            old.evidence = list(dict.fromkeys([*old.evidence, *g.evidence]))
            old.count, old.first, old.last = max(old.count, g.count, len(old.evidence)), min(x for x in (old.first, g.first) if x) if (old.first and g.first) else (old.first or g.first), max(old.last, g.last)
            if old.status != "approved" and not old.edited and old.origin == g.origin:
                old.text, old.when, old.action, old.scope, old.scope_name, old.note, old.retires = g.text, g.when, g.action, g.scope, g.scope_name, g.note, g.retires
    return ev.update_guidance(change)


def scan(again: bool, say, budget_s: float | None = None) -> int:
    """Read what is new in the sessions the person agreed to, add the events, propose guidance, tell what was found and the next step."""
    try:
        transcripts = importlib.import_module("playbook.transcripts")
    except ImportError:
        raise UserError("Reading sessions is not available in this version. Update playbook and try again.") from None
    consent = transcripts.consent()
    if not consent["agreed"]:
        say("You have not agreed to read any sessions yet. Run `playbook connect` first.")
        return 1
    result = transcripts.read_new(again, budget_s=budget_s) if budget_s is not None else transcripts.read_new(again)
    if transcripts.consent().get("gen") != consent.get("gen"):  # the agreement changed while the files were read: what was read under the old one is not stored
        say("What you agreed to changed during the reading, so nothing was stored. Run `playbook scan` again.")
        return 1
    have = {e.id for e in ev.read_events()}
    added = ev.add_events(result.events)
    fresh_ids = {e.id for e in result.events} - have
    before = {g.id for g in ev.read_guidance()}
    allowed = [e for e in ev.read_events() if e.project not in consent["excluded"]]
    proposals = _propose(allowed)
    if transcripts.consent().get("gen") != consent.get("gen"):  # the agreement changed while proposing: what was read under the old one is not stored
        if fresh_ids:
            path = ev.events_path()
            with _locked(path):
                keep = [e for e in ev.read_events() if e.id not in fresh_ids]
                _write_unlocked(path, "".join(json.dumps(asdict(e), ensure_ascii=False) + "\n" for e in keep))
        say("What you agreed to changed while the rules were being proposed, so nothing was stored. Run `playbook scan` again.")
        return 1
    items = merge(*proposals)
    if transcripts.consent().get("gen") != consent.get("gen"):  # a project was left out in the moment the rules were stored
        ev.drop_projects(set(transcripts.consent()["excluded"]))
        say("What you agreed to changed while the rules were being stored. Run `playbook scan` again.")
        return 1
    waiting = [g for g in items if g.status == "proposed"]
    fresh = [g for g in items if g.id not in before]
    checks = list(getattr(result, "checks", []) or [])
    if checks:
        from . import store

        store.add_checks(checks)
    result.commit()
    projects = getattr(result, "projects", None)
    say(f"Read {getattr(result, 'files', 0)} session files{f' from {projects} projects' if projects else ''}: {added} new decisions.")
    unknown = getattr(result, "unknown", 0)
    if unknown:
        say(f"{unknown} lines were in a shape this version does not know and were skipped.")
    if unknown and unknown == getattr(result, "lines", 0):
        say("Session lines were read but the session format was not recognised, so no decisions could be read from them. Run `playbook doctor` or update playbook, then try again.")
    say(f"{len(fresh)} new rules proposed, {len(waiting)} waiting for you." if waiting else "Nothing to approve yet.")
    if waiting:
        say("Next: `playbook review` to go through them one at a time, or `playbook review --list` to see them all.")
    return 0


ROUTINE = 300  # characters; shorter messages are compared sentence by sentence
WEIGH = 8  # proposals in one group of the last check
BATCH_CHARS = 12000  # a reader of many messages at once leaves demands out


def remarks(limit: int = 15, again: bool = False, done: list[str] | None = None) -> tuple[list[dict], int]:
    """Things the person typed that may hold a lasting preference and that no rule covers yet, oldest first, and how many are left after these. Most habits are said in
    passing ("don't use bin/dev for that, use ./bin/dev-local"); word patterns cannot tell those from one-off remarks, a reader can. A remark is given until its id comes back in `done`, so an interrupted reading loses nothing."""
    used = {i for g in ev.read_guidance() if g.status != ev.DROPPED and g.origin != "stated" and not _unchecked(g) for i in g.evidence}  # a message can hold more demands than the one a word pattern found
    with _locked(ev.remarks_path()):
        raw = {} if again else ev.read_json(ev.remarks_path(), {})
        saved = raw.get("seen") if isinstance(raw, dict) else []
        seen = ({i for i in saved if isinstance(i, str)} if isinstance(saved, list) else set()) | {i for i in done or [] if isinstance(i, str)}
        if done or again:
            _write_unlocked(ev.remarks_path(), json.dumps({**(raw if isinstance(raw, dict) else {}), "seen": sorted(seen)}))
    rows = []
    for e in sorted(ev.read_events(), key=lambda e: e.t):
        text = e.text if e.kind == "said" else e.reason if e.kind in ("rejected", "plan_rejected") else ""
        if text and e.id not in used and e.id not in seen and len(text.split()) >= 3:
            rows.append({"id": e.id, "day": day(e.t), "project": e.project_name, "said": text, **({"while": "rejecting what Claude was about to do"} if e.kind != "said" else {})})
    given, size = [], 0
    for r in rows[:max(1, min(int(limit), 100))]:
        size += len(r["said"]) + 120
        if given and size > BATCH_CHARS:
            break
        given.append(r)
    return given, len(rows) - len(given)


def _routines(events: list[Event]) -> list[list[Event]]:
    """Long messages that were pasted in two or more sessions with (nearly) the same words, such as how to commit or how to review: each group oldest first."""
    groups: list[tuple[set, list[Event]]] = []
    at: dict[str, list[int]] = defaultdict(list)
    for e in events:
        if e.kind != "said" or len(e.text) < ROUTINE:
            continue
        words = set(tokens(e.text))
        shared = Counter(i for w in words for i in at[w])
        home = next((i for i, n in shared.most_common() if n >= 0.8 * max(len(words), len(groups[i][0])) and jaccard(groups[i][0], words) >= 0.8), None)
        if home is None:
            for w in words:
                at[w].append(len(groups))
            groups.append((words, [e]))
        else:
            groups[home][1].append(e)
    return [g for _, g in groups if len({e.session for e in g}) >= 2]


DOUBLED = 3  # seconds: a reader cannot finish a page of repeated sentences that fast


def repeated(most: int = 60, done: bool = False) -> list[dict]:
    """Sentences the person typed in two or more sessions in the same or nearly the same words, most sessions first. The sentences given last count as handled when the reader calls again with `done`,
    so an interrupted reading loses nothing. A call with `done` that comes less than DOUBLED seconds after the sentences were given, with no rule proposed in between, is the
    same call sent twice, not a reader that has finished them: it gets the same sentences again instead of losing them. A reader of hundreds of remarks misses them, counting does not."""
    found: dict[tuple, list[tuple[Event, str]]] = defaultdict(list)
    events = sorted(ev.read_events(), key=lambda e: e.t)
    routines = _routines(events)
    inside = {e.id: k for k, g in enumerate(routines) for e in g}
    shown = {g[-1].id for g in routines}  # the pasting whose text is given
    for e in events:
        if e.kind == "said":
            for part in re.split(r"(?<=[.!?])\s+", e.text):
                part = part.strip(" -*")
                if len(part) <= 400 and len(set(key := tuple(tokens(part)))) >= 2:
                    found[key].append((e, part))
    rows = {}
    groups: list[tuple[set, bool, list[tuple]]] = []
    at: dict[str, list[int]] = defaultdict(list)  # word -> groups that hold it, so a long history stays quick
    for key in sorted(found, key=lambda k: (len(set(k)), k)):  # the shortest wording opens a group; a longer one joins when it holds nearly the same words
        words = set(key)
        no = bool(NEGATION.search(found[key][0][1]))
        shared = Counter(i for w in words for i in at[w])
        home = next((i for i, n in shared.most_common(20) if n >= 2 and groups[i][1] == no and jaccard(groups[i][0], words) >= 0.6
                     and not any(len(pair & words) == 1 and len(pair & groups[i][0]) == 1 and pair & words != pair & groups[i][0] for pair in OPPOSITES)), None)
        if home is None:
            for w in words:
                at[w].append(len(groups))
            groups.append((words, no, [key]))
        else:
            groups[home][2].append(key)
    for _, _, keys in groups:
        said = sorted((x for k in keys for x in found[k]), key=lambda x: x[0].t)
        key = keys[0]
        n = len({e.session for e, _ in said})
        if n >= 2 and not (said[0][0].id in inside and said[-1][0].id in shown and len({inside.get(e.id) for e, _ in said}) == 1):  # a sentence of a routine only: the routine is shown whole
            ways = list(dict.fromkeys(found[k][-1][1] for k in keys))
            rows[" ".join(key)] = {"said": said[-1][1], **({"also_said": [w for w in ways if w != said[-1][1]][:4]} if len(ways) > 1 else {}), "sessions": n, "remark_ids": list(dict.fromkeys(e.id for e, _ in said))[-40:]}
    for g in routines:
        rows["routine " + g[0].id] = {"routine": g[-1].text, "said": "", "sessions": len({e.session for e in g}), "remark_ids": [e.id for e in g][-40:]}
    with _locked(ev.remarks_path()):
        raw = ev.read_json(ev.remarks_path(), {})
        raw = raw if isinstance(raw, dict) else {}
        names = ("repeated", "offered")
        given, offered = ({k for k in raw.get(name) or [] if isinstance(k, str)} if isinstance(raw.get(name), list) else set() for name in names)
        at = raw.get("offered_at")
        rules = ev.guidance_path()
        mark = hashlib.sha256(rules.read_bytes()).hexdigest()[:16] if rules.is_file() else ""  # what was proposed so far: a reader that proposed something has read the page
        twice = done and offered and isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= time.time() - at < DOUBLED and raw.get("offered_rules") == mark
        if twice:
            return [{n: v for n, v in rows[k].items() if v != ""} for k in raw["offered"] if isinstance(k, str) and k in rows]  # in the order given
        given |= offered if done else set()
        new = sorted((k for k in rows if k not in given), key=lambda k: ("routine" not in rows[k], -rows[k]["sessions"], -len(rows[k]["said"])))
        size, fits = 0, []
        for k in new[:most]:  # a few routines fill a call; the rest comes with the next one
            size += len(rows[k].get("routine", ""))
            if fits and size > BATCH_CHARS:
                break
            fits.append(k)
        new = fits
        if new or offered:
            _write_unlocked(ev.remarks_path(), json.dumps({**raw, names[0]: sorted(given), names[1]: new, "offered_at": time.time(), "offered_rules": mark}))
    return [{n: v for n, v in rows[k].items() if v != ""} for k in new]


NEGATION = re.compile(r"\b(?:never|don'?t|do not|dont|not|no|stop|avoid|without|can'?t|cannot|shouldn'?t|mustn'?t)\b", re.I)
OPPOSITES = [{"always", "never"}, {"enable", "disable"}, {"add", "remove"}, {"allow", "forbid"}, {"include", "exclude"}, {"before", "after"}, {"use", "avoid"}, {"with", "without"}]
FORBID = re.compile(r"\b(?:never|don'?t|do not|dont|stop|avoid|must not|mustn'?t|shouldn'?t|should not|not|no|ask(?: me)?|check with me|confirm with me|hold off|hands off)\b", re.I)
FLAG_WORDS = {"force": "--force", "hard": "--hard", "recursive": "--recursive"}  # a word of the rule that names a flag of the act
ALLOWED = set(tokens("never always dont do ever no not ask first before please pls run running runs use using directly hand hands manually myself me claude agent you anything ok confirm check "
                     "permission approval folder directory dir file files code inside under by hand the any")) | {stem(w) for w in STOP}
REASON = re.compile(r"\s+[\u2014\u2013-]\s+|[.;:!?](?:\s|$)|\s(?:because|since|so that|so|as|which|otherwise)\s|,\s*(?:it|they|this|that|which|because|so|since)\b", re.I)
SAFE_PART = re.compile(r"^[A-Za-z0-9@._+-]{1,60}$")


def _same(a: str, b: str) -> bool:
    """Two sentences that say the same: the same words in nearly the same order, with the same yes or no and no pair of opposite words."""
    ta, tb = tokens(a), tokens(b)
    sa, sb = set(ta), set(tb)
    if not sa or not sb:
        return False
    no = {"never", "dont", "avoid", "stop", "no", "cannot", "cant", "shouldnt", "mustnt"}
    na, nb = ["not" if w in no else w for w in ta], ["not" if w in no else w for w in tb]
    if jaccard(set(na), set(nb)) < SAME_TOPIC:
        return False
    if bool(NEGATION.search(a.replace("\u2019", "'"))) != bool(NEGATION.search(b.replace("\u2019", "'"))):
        return False
    if any((x in sa - sb and y in sb - sa) or (y in sa - sb and x in sb - sa) for x, y in ({stem(w) for w in p} for p in OPPOSITES) if x != y):
        return False
    return SequenceMatcher(None, na, nb).ratio() >= 0.75


def _eaten(w: str, used: set) -> bool:
    return any(w == c or (len(w) >= 4 and len(c) >= 4 and (w.startswith(c) or c.startswith(w))) for c in used)


def _example_act(example: str) -> tuple[dict | None, str]:
    """(the one act an example stands for, why not): `edit PATH`, or one plain shell command with no pipe, no second command and no secret."""
    example = str(example).strip()
    if not example or len(example) > 500 or "\n" in example:
        return None, "the example is empty, too long or has several lines"
    if redact(example) != example:
        return None, "the example looks like it holds a secret, so it was not used"
    if m := re.fullmatch(r"edit\s+(\S+)", example, re.I):
        path = m[1].strip("`'\"").replace("\\", "/").removeprefix("./")
        parts = path.split("/")
        if path.startswith(("/", "~")) or len(parts) > 8 or len(path) > 200 or not all(SAFE_PART.match(x) and x not in (".", "..") for x in parts) or "*" in path:
            return None, "the example path is not a plain path inside the project"
        return {"tool": "edit", "path": path}, ""
    acts = [a for a in describe("Bash", {"command": example}) if a.get("tool") == "bash"]  # `rm x` also gives the edit of x; not a second command
    if len(acts) != 1 or re.search(r"[|;&<>`$(]", example):
        return None, "the example is not one plain command"
    return acts[0], ""


def _examples(when: dict) -> list[str]:
    """Example commands that stand for a stored condition."""
    out = []
    for w in (when["any"] if isinstance(when.get("any"), list) else [when]):
        if isinstance(w, dict) and w.get("cmd"):
            out.append(" ".join(str(x) for x in (w["cmd"], w.get("flag"), w.get("arg"), "origin " + str(w["branch"]) if w.get("branch") and w["cmd"] == "git push" else None) if x))
        elif isinstance(w, dict) and w.get("path"):
            out.append(f"edit {w['path']}")
    return out


def pause_from_example(text: str, example: str | list[str]) -> tuple[dict, str]:
    """Like `_pause_from_one`, for a rule that names up to 4 acts ("never commit or push"): the words of the other acts do not count as "more than the example shows"."""
    many = list(dict.fromkeys(str(x).strip() for x in ([example] if isinstance(example, str) else example)))[:4]
    words = {x: {stem(w) for a in [_example_act(x)[0]] if a for w in re.findall(r"[a-z0-9]+", " ".join([a.get("cmd", ""), *a.get("flags", []), a.get("path", "")]).lower())} for x in many}  # not its arguments: "apply on prod or push to prod" narrows both
    found, why = [], ""
    for x in many:
        when, no = _pause_from_one(text, x, set().union(*(w for y, w in words.items() if y != x)))
        if when and when not in found:
            found.append(when)
        why = why or no
    return ({}, why) if not found else (found[0] if len(found) == 1 else {"any": found}, "")


def _pause_from_one(text: str, example: str, also: set = frozenset()) -> tuple[dict, str]:
    """(the condition of a pause, "") or ({}, why there is none). A pause only for a rule that forbids something or says to ask first, and only when the example's program or
    file is named in the rule and the rule says no more than the condition: a missing pause costs little, a wrong one is paid on every call."""
    text = " ".join(str(text).split())
    if not FORBID.search(text) and not PAUSE_RX.search(text) or EXCEPTION.search(text):
        return {}, "the rule does not forbid something or say to ask first, or it names an exception"
    act, why = _example_act(example)
    if act is None:
        return {}, why
    clause = REASON.split(text.replace("\u2019", "'").lower(), 1)[0]
    if act["tool"] == "edit":
        if not EDIT_VERB.search(clause):
            return {}, "the rule is not about changing files"
        path, parts = act["path"], act["path"].split("/")
        mention = lambda m: bool(re.search(rf"(?<![\w/.-]){re.escape(m.lower())}(?![\w-])", clause))  # noqa: E731
        if mention(path):
            mine, seen = path, [path]
        elif mention(parts[-1]):
            mine, seen = parts[-1], [parts[-1]]
        else:
            deep = [i for i in range(len(parts) - 1) if mention(parts[i])]
            if not deep:
                return {}, "the file or folder of the example is not named in the rule"
            mine, seen = "/".join(parts[:deep[-1] + 1]) + "/*", [parts[i] for i in deep]
        when, rest, used = {"tool": "edit", "path": mine}, EDIT_VERB.sub(" ", clause), set()
        for m in seen:
            rest = re.sub(rf"(?<![\w/.-]){re.escape(m.lower())}(?![\w-])", " ", rest)
    else:
        words = set(re.findall(r"[a-z0-9_.]+", clause.replace("-", " ")))
        lits = re.findall(r"(?<![\w-])--?[a-z][\w-]*", clause)
        parts = act["cmd"].split()
        if parts[0] in words and (len(parts) == 1 or parts[1] in words):
            cmd = " ".join(parts[:2])
        elif parts[0] in words:
            cmd = parts[0]
        elif parts[0] == "git" and len(parts) > 1 and parts[1] in words:
            cmd = " ".join(parts[:2])
        else:
            return {}, "the program of the example is not named in the rule"
        when, flags = {"cmd": cmd}, act.get("flags", [])
        named = {w.split("=")[0] for w in lits} or {w for w in FLAG_WORDS if w in words}
        if len(named) > 1:
            return {}, "the rule names more than one flag"
        if any(re.match(r"^-[a-z]{2,}$", w) for w in lits):
            return {}, "the rule names several short flags together; a pause cannot hold both"
        if lits:
            flag = _flag_literal(lits, act)
            if flag not in flags:
                return {}, "the example does not use the flag the rule names"
            when["flag"] = flag
        elif named:
            flag = FLAG_WORDS[next(iter(named))]
            if flag not in flags:
                return {}, "the example does not use the flag the rule names"
            when["flag"] = flag
        said = [a for a in dict.fromkeys([*act.get("args", []), *([act["branch"]] if act.get("branch") else [])]) if a.lower() in words]
        if len(said) > 1:
            return {}, "the rule names more than one argument"
        if said:
            when["branch" if cmd in ("git push", "git commit") and said[0] == act.get("branch") else "arg"] = said[0]
        used = {stem(w) for w in re.findall(r"[a-z0-9]+", " ".join([cmd, when.get("flag", ""), *said]).lower())}
        rest = re.sub(r"(?<![\w-])--?[a-z][\w-]*", " ", clause)
    if [w for w in tokens(re.sub(r"(?<=\w)-(?=\w)", " ", rest)) if w not in ALLOWED and not _eaten(w, used) and w not in also]:
        return {}, "the rule says more than the example shows, so a pause would be wrong or too wide"
    if not fits(when, act if act["tool"] == "bash" else {"tool": "edit", "path": act["path"]}):
        return {}, "the condition does not fit the example"
    return when, ""


def passage(text: str, about: str, most: int = 400) -> str:
    """The part of a long message that is closest to a sentence, so that whoever sees the rule sees where it came from."""
    text = " ".join(text.split())
    if len(text) <= most:
        return text
    parts, want = re.split(r"(?<=[.!?;])\s+", text), set(tokens(about))
    parts = [p[k:k + most] for p in parts for k in range(0, len(p), most)]
    best = max(range(len(parts)), key=lambda i: len(want & set(tokens(parts[i]))))
    a = b = best
    while True:
        grown = [(a - 1, b)] * (a > 0) + [(a, b + 1)] * (b + 1 < len(parts))
        fit = next(((x, y) for x, y in grown if len(" ".join(parts[x:y + 1])) <= most), None)
        if fit is None:
            return " ".join(parts[a:b + 1])
        a, b = fit


def _contrary(a: str, b: str) -> bool:
    """One of the two says no and the other does not, or they use a pair of opposite words (before, after)."""
    if bool(NEGATION.search(a.replace("\u2019", "'"))) != bool(NEGATION.search(b.replace("\u2019", "'"))):
        return True
    wa, wb = (set(re.findall(r"[a-z]+", x.lower())) for x in (a, b))
    return any(len(p & wa) == 1 and len(p & wb) == 1 and p & wa != p & wb for p in OPPOSITES)


def _about_the_same(a: str, b: str) -> bool:
    """At least half of the words of the shorter sentence are in the other: a rewording, not a second demand from the same message."""
    sa, sb = (set(tokens(x)) - {"never", "always", "alway", "dont", "not", "no", "avoid", "stop", "use"} for x in (a, b))
    least = min(len(sa), len(sb))
    return least > 0 and len(sa & sb) >= max(0.5 * least, min(least, 2))  # one shared word of two says little: "push to main", "push the tags"


def suggest(text: str, ids: list[str], everywhere: bool | None = None, example: str | None = None, replaces: list[int] | None = None) -> tuple[Guidance, str]:
    """Store a rule Claude worded from the person's own remarks, as a proposal; (the item, what happened: new, known, widened or rejected).
    `everywhere`: True when it is a habit of the person, False when it is about this code base, None to follow where the remarks were said.
    A rule that an earlier one already says is not stored again: its evidence grows, a proposed one holds everywhere once it was said in a second project.
    `example`: a command or `edit PATH` the rule forbids or wants asked about first; it gives the pause only where `pause_from_example` finds it safe.
    `replaces`: numbers of unapproved word-pattern proposals this rule says better; their remarks move to it and they are dropped."""
    if everywhere is not None and not isinstance(everywhere, bool):
        raise UserError("everywhere must be true or false.")
    if example is not None and not isinstance(example, str) and not (isinstance(example, list) and all(isinstance(x, str) for x in example)):
        raise UserError("example must be text, or a list of texts: one command or `edit PATH` each.")
    if not isinstance(text, str) or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise UserError("Give the rule as text and the remark ids as a list of text.")
    if replaces is not None and not (isinstance(replaces, list) and all(isinstance(n, int) and not isinstance(n, bool) for n in replaces)):
        raise UserError("replaces must be a list of numbers from `to_check`.")
    if replaces:
        stored = {e.id for e in ev.read_events()}  # a remark of a project that was left out later is gone
        ids = [*ids, *(i for g in ev.read_guidance() if g.n in replaces and _unchecked(g) for i in g.evidence if i not in ids and i in stored)]
    text = " ".join(redact(text).split())[:ev.MAX_RULE]
    by_id = {e.id: e for e in ev.read_events()}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise UserError(f"No stored remark has the id {', '.join(missing[:3])}. Pass the ids that `past_remarks` gave.")
    evs = sorted((by_id[i] for i in dict.fromkeys(ids)), key=lambda e: e.t)
    found = find(text)
    s = found[0] if len(found) == 1 else None
    order = tokens(text)
    projects = {e.project for e in evs if e.project}
    scope = GLOBAL if everywhere or len(projects) != 1 else next(iter(projects))
    when, action = (s.when, s.action) if s else ({}, "tell")
    if replaces and not example and not when:  # reworded without its example: the pause goes over to the new words when they still name the act
        example = [x for g in ev.read_guidance() if g.n in replaces and _unchecked(g) and g.action == "ask" for x in _examples(g.when)][:4]
    if example and (not when or isinstance(example, list) and len(example) > 1):
        mine = (when, action)
        when, _ = pause_from_example(text, example)
        when, action = (when, "ask") if when else mine
    quote = f"You said on {day(evs[-1].t)}: \"{passage(evs[-1].text or evs[-1].reason, text, 200)}\"" if evs else "Claude suggested this; you did not say it in a session that was read."
    g = Guidance(id=_stable_id("suggested", False, {}, {" ".join(order)}), text=text, when=when, action=action, scope=scope, scope_name=evs[0].project_name if evs and scope != GLOBAL else "",
                 origin="suggested", evidence=[e.id for e in evs], count=max(1, len(evs)), first=evs[0].t if evs else 0.0, last=evs[-1].t if evs else 0.0, note=quote)
    state = ["new"]

    def change(items):
        gone = [o for o in items if o.status == "rejected" and (o.id == g.id or (o.text and _same(o.text, text)) or (not o.text and set(o.evidence) & set(g.evidence)))]
        if gone:
            state[0] = "rejected"
            g.id = gone[0].id
            return
        # an approved rule only counts where it holds; a proposed one counts wherever it was said
        same = next((o for o in items if o.status not in ("rejected", ev.DROPPED) and (o.id == g.id or (o.text and _same(o.text, text)))
                     and (o.status == "proposed" or o.scope == GLOBAL or (not everywhere and bool(projects) and projects <= {o.scope}))), None)
        raw = [o for o in items if _unchecked(o) and (o.n in replaces if replaces else o.origin == "stated" and o.check in ("", "offered") and set(o.evidence) & set(g.evidence)
                                                and _about_the_same(o.text, text))]
        swap = max(raw, key=lambda o: (o is same, jaccard(set(tokens(o.text)), set(order))), default=None)  # one remark can hold two rules: the one that reads most like this
        for o in raw if replaces else []:
            if o is not swap or same not in (None, swap):
                o.status = ev.DROPPED
        if swap is not None and same in (None, swap):  # the reader words again what a word pattern found from the same remarks: it replaces that unapproved proposal
            union = list(dict.fromkeys([*swap.evidence, *g.evidence]))
            where = {by_id[i].project for i in union if i in by_id and by_id[i].project}
            swap.scope = GLOBAL if everywhere or len(where) != 1 else next(iter(where))
            swap.scope_name = "" if swap.scope == GLOBAL else next((by_id[i].project_name for i in union if i in by_id and by_id[i].project_name), "")
            swap.text, swap.when, swap.action, swap.origin, swap.note, swap.check, swap.evidence = g.text, g.when, g.action, "suggested", g.note, "weighed" if swap.check in ("weighing", "weighed") else "checked", union
            swap.count, swap.last = max(swap.count, len(union)), max(swap.last, g.last)
            g.id, state[0] = swap.id, "reworded"
            return
        if same is None:
            if any(o.id == g.id for o in items):  # the same words, but not covered by that rule: a rule of its own
                g.id = _stable_id("suggested", False, {}, {" ".join(order), g.scope})
            items.append(g)
            return
        state[0] = "known"
        g.id = same.id
        same.evidence = list(dict.fromkeys([*same.evidence, *g.evidence]))
        same.count = max(same.count, len(same.evidence))
        same.first = min((x for x in (same.first, g.first) if x), default=0.0)
        same.last = max(same.last, g.last)
        union_projects = {by_id[i].project for i in same.evidence if i in by_id and by_id[i].project}
        if same.status == "proposed" and not same.edited and same.scope != GLOBAL and (everywhere or projects - {same.scope} or len(union_projects) > 1):
            same.scope, same.scope_name = GLOBAL, ""
            if everywhere or same.text != text:  # the same words again are known, even when wider evidence widens it
                state[0] = "widened"
    items = ev.update_guidance(change)
    return next(o for o in items if o.id == g.id), state[0]


def _unchecked(g: Guidance) -> bool:
    """A proposal from a word pattern or a reader that the person has not decided on or edited: the only kind a reader may reword or drop."""
    return g.status == "proposed" and g.origin in ("stated", "suggested") and not g.edited


def proposed() -> list[Guidance]:
    """Proposed rules, strongest first: said in more sessions, on more days, then more recent. The numbers do not change with the order."""
    by_id = {e.id: e for e in ev.read_events()}
    return sorted((g for g in ev.read_guidance() if g.status == "proposed"), key=lambda g: ev.strength(g, by_id))


def repeats(items: list[Guidance], by_id: dict | None = None) -> list[Guidance]:
    """Proposed rules said on at least 2 days or in 2 sessions, strongest first (lives in events.py, which a hook may import)."""
    return ev.repeats(items, by_id)


OUTWARD = re.compile(r"\b(?:push|publish|deploy|release|delete)\b", re.I)  # asked for often is still not a standing yes


def pattern_checks(done: bool = False, not_rules: list[int] | None = None, last: bool = False, checked: list[int] | None = None) -> tuple[list[dict], list[int], list[dict]]:
    """For the reader (`past_remarks`): (word-pattern proposals nobody has checked, numbers dropped now, numbers refused with why). Proposals are given until the next call
    that says a batch is finished. `last`: all remarks are read, so the reader's own proposals get their one second look. Only a still-proposed, unedited proposal can be dropped; an approved, rejected, edited or taught one is left as it is."""
    dropped, refused = [], []
    by_id = {e.id: e for e in ev.read_events()}

    def often(g, items) -> bool:  # asked for in 3 sessions or more, and no other proposal says it from the same remarks: the person decides, not the reader
        same = lambda o: (o is not g and o.status in ("proposed", "approved") and o.n not in (not_rules or []) and not _contrary(o.text, g.text) and 2 * len(set(o.evidence) & set(g.evidence)) >= len(set(g.evidence))  # noqa: E731
                          and _about_the_same(o.text, g.text))  # one message can hold five demands: sharing it is not enough
        return g.origin == "suggested" and ev.spread(g, by_id)[0] >= 3 and not OUTWARD.search(g.text) and not any(same(o) for o in items)

    def change(items):
        for g in items:
            if done and g.check == "offered":
                g.check = "checked"
            elif g.check == "weighing" and g.n in {*(checked or []), *(not_rules or [])}:  # by number: a call made twice, or by a second session, skips nothing
                g.check = "weighed"
        for n in not_rules or []:
            g = next((x for x in items if x.n == n), None)
            if g is None:
                refused.append({"number": n, "why": "no rule has this number"})
            elif _unchecked(g) and often(g, items):
                refused.append({"number": n, "why": "the engineer asked for this in 3 or more sessions, so they decide on it; word it better with `replaces` if it is unclear"})
            elif _unchecked(g):
                g.status = ev.DROPPED
                dropped.append(n)
            else:
                refused.append({"number": n, "why": "only a proposal that nobody approved, rejected, edited or taught can be dropped"})
        for g in [g for g in items if _unchecked(g) and g.check not in ("checked", "weighing", "weighed") and (last or g.origin == "stated")][:60 if last else 40]:  # proposals that say the same can only be joined when they are seen together
            g.check = "offered"
        if last and not any(_unchecked(g) and g.check == "offered" for g in items):  # joined: now each one is held against its own remarks, few at a time
            for g in [g for g in items if _unchecked(g) and g.check in ("checked", "weighing")][:WEIGH]:
                g.check = "weighing"
    items = ev.update_guidance(change)
    pasted = [{e.id for e in g} for g in _routines(sorted(by_id.values(), key=lambda e: e.t))]
    rows = []
    for g in sorted((g for g in items if g.check in ("offered", "weighing") and g.status == "proposed"), key=lambda g: ev.strength(g, by_id)):
        e = next((by_id[i] for i in reversed(g.evidence) if i in by_id), None)
        more = [passage(by_id[i].text or by_id[i].reason or "", g.text, 500 if g.check == "weighing" else 200) for i in g.evidence[-6 if g.check == "weighing" else -3:] if i in by_id] if g.origin == "suggested" else []
        rows.append({"number": g.n, "rule": g.text, "found_by": "you" if g.origin == "suggested" else "word pattern", **({"remarks": more} if more else {"remark": passage((e.text or e.reason) if e else "", g.text, 300)}), "remark_ids": g.evidence[-20:], "said": g.count, "sessions": ev.spread(g, by_id)[0], "days": ev.spread(g, by_id)[1], "where": _scope_text(g),
                     **({"pauses_before": when_text(g.when)} if g.action == "ask" and g.when else {}),
                     **({"routine": True} if ev.spread(g, by_id)[0] >= 2 and any(set(g.evidence) <= p for p in pasted) else {})})
    return rows, dropped, refused


def weighing() -> bool:
    """Whether the proposals given last are in their last check."""
    given = {g.check for g in ev.read_guidance() if _unchecked(g)}
    return "weighing" in given and "offered" not in given


def effect(g: Guidance) -> str:
    """Where a rule holds and what it does, in a few words."""
    return f"{_scope_text(g)}; {_what_it_does(g)}"


def _what_it_does(g: Guidance) -> str:
    if g.action == "ask" and g.when:
        return f"Claude Code will pause before: {when_text(g.when)}"
    return "Claude is told this at the start of a session"


def _said(g: Guidance, by_id: dict[str, Event]) -> str:
    if g.origin == "fitted":
        return g.note
    if g.origin == "taught":
        return f"you taught this on {day(g.first)}"
    if g.origin == "suggested" and not g.evidence:
        return "suggested by Claude"
    projects = {by_id[i].project_name or by_id[i].project for i in g.evidence if i in by_id}
    where = (f"in {', '.join(sorted(projects))}" if projects else "") if g.scope == GLOBAL else f"in {g.scope_name or 'one project'}"
    if g.origin == "suggested":
        return f"worded by Claude from what you said on {day(g.last)} {where}".strip()
    times = "once" if g.count == 1 else f"{g.count} times"
    return f"you said this {times}, last on {day(g.last)} {where}".strip()


def _scope_text(g: Guidance) -> str:
    return "everywhere" if g.scope == GLOBAL else f"only in {g.scope_name or 'one project'}"


def totals(say) -> int:
    """Only counts, to paste into a message: no rule text, no words, no project or file names, no paths."""
    from . import __version__

    try:
        events = ev.read_events()
        every = ev.read_guidance()
    except ev.StoreError:  # its message names the file: a path, which totals never prints
        say("playbook totals: the stored files cannot be read. Run `playbook doctor` to see why.")
        return 1
    by_id = {e.id: e for e in events}
    taught = sum(1 for g in every if g.origin == "taught" and g.status == "approved")  # said with `playbook teach`: in force, never proposed
    items = [g for g in every if g.origin != "taught" and not (g.status == "rejected" and not g.text)]  # proposals only; a forgotten rule leaves an empty rejected row
    st = lambda *s: sum(1 for g in items if g.status in s)  # noqa: E731
    shown = [g for g in items if g.status in ("proposed", "approved", "rejected")]
    by_spread = {"1": 0, "2": 0, "3+": 0}
    for g in shown:
        n = ev.spread(g, by_id)[0]
        by_spread["1" if n <= 1 else "2" if n == 2 else "3+"] += 1
    decided = st("approved", "rejected")
    asked = [e for e in events if e.prompted_by and e.kind in ("approved", "rejected")]
    days = {time.strftime("%Y-%m-%d", time.localtime(e.t)) for e in events if e.t}
    say(f"playbook {__version__} totals (counts only: no rule text, no words, no names, no paths)")
    say(f"kept: remarks or decisions from {len({e.session for e in events if e.session})} sessions on {len(days)} days in {len({e.project for e in events if e.project})} projects; {sum(1 for e in events if e.kind == 'said')} remarks")
    say(f"proposals: {st('proposed')} waiting, {st('approved')} approved ({sum(1 for g in items if g.status == 'approved' and g.edited)} of them edited), {st('rejected')} rejected, {st(ev.DROPPED)} left out by the reader")
    say(f"approved of decided: {st('approved')}/{decided}" + (f" = {100 * st('approved') // decided}%" if decided else ""))
    say(f"proposals said in 1 / 2 / 3+ sessions: {by_spread['1']} / {by_spread['2']} / {by_spread['3+']}")
    say(f"rules in force: {st('approved') + taught} ({st('approved')} approved proposals, {taught} you taught), of them {sum(1 for g in every if g.status == 'approved' and g.action == 'ask')} that pause before an action")
    started: dict[str, str] = {}
    try:
        for line in (home() / "started.txt").read_text(encoding="ascii", errors="replace").splitlines():
            key, _, day = line.strip().partition("\t")
            if re.fullmatch(r"[0-9a-f]{16}", key) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                started.setdefault(key, day)
    except OSError:
        pass
    days_on = len(set(started.values()))
    say(f"sessions since you connected: {len(started)} on {days_on} day{'' if days_on == 1 else 's'}")
    say(f"pauses answered: {len(asked)}: let through {sum(1 for e in asked if e.kind == 'approved')}, stopped {sum(1 for e in asked if e.kind == 'rejected')}")
    return 0


def listing(say, everything: bool = False) -> int:
    items = [g for g in ev.read_guidance() if g.status in ("proposed", "approved") + ((ev.DROPPED,) if everything else ())]
    if not items:
        say("Nothing proposed yet. Run `playbook scan` after some coding sessions.")
        return 0
    by_id = {e.id: e for e in ev.read_events()}
    say("Coding rules (from your coding sessions):")
    for title, status in (("Waiting for your decision", "proposed"), ("Approved", "approved"), ("Dropped (judged not to be a working rule; you did not reject them)", ev.DROPPED)):
        rows = [g for g in proposed() if g.n in {x.n for x in items}] if status == "proposed" else sorted((g for g in items if g.status == status), key=lambda g: g.n)
        if rows:
            say(f"{title}:")
        for g in rows:
            say(f"  {g.n}. {g.text}   ({_said(g, by_id)}; {_scope_text(g)}; {_what_it_does(g)})")
    say("Approve a coding rule with `playbook approve N`, reject it with `playbook reject N`.")
    return 0


def decide(numbers: list[int], status: str, say) -> int:
    if status not in ev.STATUSES:
        raise UserError(f"{status!r} is not a status. Use one of: {', '.join(ev.STATUSES)}.")
    have = {g.n for g in ev.read_guidance()}
    bad = [n for n in numbers if n not in have]
    if bad:
        say(f"No rule is numbered {', '.join(map(str, bad))}. Numbers in use: {', '.join(map(str, sorted(have))) or 'none yet (run `playbook scan`)'}. Nothing was changed.")
        return 1

    def change(items):
        for g in items:
            if g.n in numbers:
                g.status = status
        if status == "approved":  # a rule that says the opposite of an approved one retires it
            retired = {g.retires for g in items if g.n in numbers and g.retires}
            for g in items:
                if g.n in retired and g.status in ("approved", "proposed") and g.n not in numbers:
                    g.status = "rejected"
    items = ev.update_guidance(change)
    for g in sorted((g for g in items if g.n in numbers), key=lambda g: g.n):
        if status == "approved":
            say(f"Approved {g.n}: {g.text}\n   {_what_it_does(g)}; {_scope_text(g)}.")
        else:
            say(f"{'Rejected' if status == 'rejected' else 'Set to ' + status} {g.n}: {g.text}")
    return 0


def forget(number: int, say=print) -> int:
    if number not in {g.n for g in ev.read_guidance()}:
        say(f"No rule is numbered {number}. Nothing was changed.")
        return 1
    ev.forget(number)  # keeps a mark, so the next scan does not propose the rule again from the same remarks
    say(f"Forgot {number}. If you say it again in a session, it can be proposed again.")
    return 0


def _origin_project(g: Guidance, by_id: dict[str, Event]) -> tuple[str, str]:
    for i in g.evidence:
        if i in by_id and by_id[i].project:
            return by_id[i].project, by_id[i].project_name
    return g.scope if g.scope != GLOBAL else "", g.scope_name


QUIT = 2


def review(ask, say) -> int:
    """One proposed rule at a time: approve, edit, reject, scope, skip or quit (then it returns QUIT, so a caller can stop there too)."""
    todo = proposed()
    if not todo:
        say("Nothing is waiting for you.")
        return 0
    by_id = {e.id: e for e in ev.read_events()}
    for first in todo:
        while True:
            g = next((x for x in ev.read_guidance() if x.n == first.n), None)
            if g is None or g.status != "proposed":
                break
            say(f"\n{g.n}. {g.text}\n   {_said(g, by_id)}; {_scope_text(g)}\n   {_what_it_does(g)}")
            if g.note and g.origin != "fitted":
                say(f"   {g.note}")
            try:
                answer = str(ask("approve [a], edit [e], reject [r], scope [s], skip [k] or quit [q]? ")).strip().lower()
            except (EOFError, KeyboardInterrupt):
                answer = "q"
            word = {"a": "approve", "e": "edit", "r": "reject", "s": "scope", "k": "skip", "q": "quit", "": "skip"}.get(answer, answer)
            if word == "quit":
                return QUIT
            if word == "skip":
                break
            if word in ("approve", "reject", "edit", "scope"):
                current = next((x for x in ev.read_guidance() if x.n == g.n), None)
                if current is None or current.status != "proposed":
                    break
                if (current.text, current.when, current.action, current.scope) != (g.text, g.when, g.action, g.scope):
                    continue
            if word in ("approve", "reject"):
                decide([g.n], "approved" if word == "approve" else "rejected", say)
                break
            if word == "edit":
                _edit(g, ask, say)
            elif word == "scope":
                _scope(g, by_id, ask, say)
            else:
                say("Type a, e, r, s, k or q.")
    return 0


def _edit(g: Guidance, ask, say) -> None:
    text = " ".join(redact(str(ask("New sentence (empty keeps it): "))).split())[:ev.MAX_RULE]
    keep, when = g.action, g.when
    if text and text != g.text and "run" not in g.when:  # the pause follows the new words
        new, old = (next((x.when for x in find(t) if x.when), {}) for t in (text, g.text))
        if new:
            when = new
        elif old and old == g.when:
            when, keep = {}, "tell"
    if keep == "ask" and when:
        keep = "ask" if str(ask(f"{'Keep the pause' if when == g.when else 'Pause'} before {when_text(when)}? [y/n] ")).strip().lower().startswith("y") else "tell"

    def change(items):
        for x in items:
            if x.n == g.n:
                if text:
                    x.text = text
                x.action, x.when, x.edited = keep, when, True
    ev.update_guidance(change)


def _scope(g: Guidance, by_id: dict[str, Event], ask, say) -> None:
    key, name = _origin_project(g, by_id)
    if not key:
        say("This rule has no project to limit it to.")
        return
    choice = str(ask(f"Apply it everywhere [e] or only in {name or 'this project'} [p]? ")).strip().lower()
    if choice[:1] not in ("e", "p"):
        say("Nothing changed.")
        return

    def change(items):
        for x in items:
            if x.n == g.n:
                x.scope, x.scope_name, x.edited = (GLOBAL, "", True) if choice[:1] == "e" else (key, name, True)
    ev.update_guidance(change)
