"""Say a rule yourself, in your own words: "stop at 2 or more spikes unless the batch size just changed", "never use default exports".

`parse` reads one sentence as a rule about a training run (conditions in the grammar `learn.check_conditions` accepts), as a rule about how a coding agent
should work (`stated.find`), or says what is unclear. `teach` shows what it understood, asks to confirm, and stores it as approved guidance.
Run rules are kept in guidance.json (origin `taught`, `when` = {"run": [...conditions], "then": label}); `run_rules()` hands them to `judge` in the shape of
judgment["rules"], to be tried before the rules fitted from checks.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time

from . import events as ev
from .coding import day, when_text
from .decisions import NONE, slug
from .events import GLOBAL, Guidance
from .judgment import ASK
from .learn import LearnError, check_conditions
from .security import redact
from .stated import Stated, find

THEN = (("stop", re.compile(r"\b(?:stop|kill|halt|abort|cancel|end|terminate)\b", re.I)), ("restart", re.compile(r"\b(?:restart|relaunch|resume|reboot)\b", re.I)),
        (NONE, re.compile(r"\b(?:leave (?:it|the run|this) (?:alone|be)|do nothing|let it (?:run|go|be)|keep (?:it )?(?:going|running)|ignore (?:it|this)|don'?t (?:touch|stop|restart)|wait)\b", re.I)))
NUM = r"(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)"
COUNT = re.compile(rf"{NUM}\s*(?:or more|\+|or higher|or above|or over)\s+(?:of\s+)?(?:the\s+)?(?P<n>[a-z][\w ]*?)(?=\s+(?:unless|if|when|and|while|during)\b|$|[,.])|(?:at least)\s+{NUM}\s+(?P<n2>[a-z][\w ]*?)(?=\s+(?:unless|if|when|and|while)\b|$|[,.])", re.I)
CMP = [  # word form -> operator and how the number moves (whole numbers: "over 3" means 4 or more, so the line is 3.5)
    (r"(?:is |are |was |goes |gets |stays )?(?:more than|greater than|over|above|exceeds?|higher than|bigger than|larger than|>)", ">", +1),
    (r"(?:is |are |was |goes |gets |stays )?(?:at least|>=)", ">", -1),
    (r"(?:is |are |was |goes |gets |stays )?(?:less than|under|below|lower than|smaller than|fewer than|<)", "<=", -1),
    (r"(?:is |are |was |goes |gets |stays )?(?:at most|no more than|<=)", "<=", +1),
]


class Understood(Exception):
    """Something in the sentence cannot be turned into a condition; the message is the question to ask back."""


def _bound(op: str, step: int, value: str) -> str:
    """The line a word form draws. For whole numbers, "2 or more" is above 1.5 and "under 40" is at most 39.5; "more than 2" is above 2.5; "at most 40" is 40."""
    v, whole = float(value.replace(",", "")), "." not in value
    if op == ">":
        v = v + (0.5 if step > 0 else -0.5) if whole else v if step > 0 else v - 0.001
    elif step < 0:
        v = v - 0.5 if whole else v - 0.001
    return f"{v:g}"


def _name(phrase: str, known: list[str], what: str) -> str:
    s = slug(re.sub(r"^(?:the|a|an|my|our)\s+", "", phrase.strip()))
    s = re.sub(r"_(?:count|counts|number|value|level)$", "", s) if s not in known else s
    for cand in (s, s.rstrip("s"), s + "s"):
        if cand in known:
            return cand
    if s == "redacted" or s.endswith("_redacted"):
        raise Understood("I could not tell a readout name from a redacted part of the sentence. Which readout do you mean?")
    if not known:
        return s[:60].strip("_")
    raise Understood(f"I do not know a readout called \"{phrase.strip()}\" in {what}. The names I know: {', '.join(known)}. Which one do you mean?")


def _conditions(clause: str, known: list[str], negate: bool = False) -> list[str]:
    """The conditions in one part of the sentence ("2 or more spikes", "gpu util is under 40", "the batch size just changed", "warming up")."""
    c = redact(clause).strip(" ,.")
    if not c:
        return []
    parts = re.split(r"\s+and\s+", c, flags=re.I)
    if len(parts) > 1:
        out = []
        for part in parts:
            out.extend(_conditions(part, known, negate))
        if negate and len(out) > 1:
            raise Understood('After "unless" I can follow only one condition. Which single condition should switch the rule off?')
        return out
    out: list[str] = []
    if m := COUNT.search(c):
        n, num = (m["n"], m.group(1)) if m["n"] else (m["n2"], m.group(3))
        out.append(f"{_name(n, known, c)} > {_bound('>', -1, num)}")
        c = (c[:m.start()] + c[m.end():]).strip()
    for word, op, step in CMP:
        for m in re.finditer(rf"(?P<n>[a-z][\w ]*?)\s+{word}\s+{NUM}(?!\w)", c, re.I):
            out.append(f"{_name(m['n'], known, c)} {op} {_bound(op, step, m.group(m.lastindex))}")
        c = re.sub(rf"(?P<n>[a-z][\w ]*?)\s+{word}\s+{NUM}(?!\w)", " ", c, flags=re.I)
    if m := re.search(r"(?:the\s+)?(?P<n>[a-z][\w ]*?)\s+(?:just |recently |has |had )*(?:changed|changes|was changed|got changed|moved)\b", c, re.I):
        out.append(f"changed_{_name(m['n'], known, c)} > 0.5")
        c = c[:m.start()] + c[m.end():]
    rest = re.sub(r"\b(?:and|the|is|are|we|it|its|run|training|a|an|still|currently|in|of|there|during|while)\b", " ", c, flags=re.I).strip(" ,.")
    if rest and not out:
        out.append(f"{slug(rest)} > 0.5")  # a fact the person states ("warmup", "warming up")
    elif rest and not re.fullmatch(r"[\d\W]*", rest):
        out.append(f"{slug(rest)} > 0.5")
    if negate:
        out = [re.sub(r" > ", " <= ", x) if " > " in x else re.sub(r" <= ", " > ", x) for x in out]
        if len(out) > 1:
            raise Understood("After \"unless\" I can follow only one condition. Which single condition should switch the rule off?")
    return out


def parse(text: str, known_names: list[str] | None = None):
    """{"kind": "run", "when": [...], "then": label} | {"kind": "coding", "stated": Stated} | {"kind": "question", "question": str}"""
    known = [slug(k) for k in (known_names or [])]
    t = re.sub(r"\s+", " ", str(text or "")).strip().rstrip(".!")
    if not t:
        return {"kind": "question", "question": "What is the rule? Say it in one sentence."}
    then, at = next(((label, m.start()) for label, rx in THEN if (m := rx.search(t)) and m.start() < 40), (None, 0))
    # "never stop during warmup" says to leave the run alone then: a negation before the verb turns stop/restart into "leave alone", never into the verb itself
    negated = then in ("stop", "restart") and re.search(r"\b(?:never|don'?t|do not|not|no|cannot|(?:should|must|need)n't)\s+(?:\w+\s+){0,4}$", t[:at].replace("\u2019", "'"), re.I)
    if negated:
        then = NONE
    run_words = bool(re.search(r"\d|\b(?:run|training|epoch|loss|spikes?|gpu|batch|lr|warm\w*|checkpoint)\b" + ("" if negated else r"|\b(?:stop at|restart)\b"), t, re.I))
    if then is not None and run_words and not re.match(r"^(?:always)\b" if negated else r"^(?:never|don'?t|do not|always)\b", t, re.I):
        body = re.sub(r"^.*?\b(?:stop|kill|halt|abort|cancel|end|terminate|restart|relaunch|resume|reboot|leave (?:it|the run|this) (?:alone|be)|do nothing|let it (?:run|go|be)|keep (?:it )?(?:going|running)|ignore (?:it|this)|don'?t (?:touch|stop|restart)|wait)\b\s*(?:the run |it |training )?", "", t, count=1, flags=re.I)
        body = re.sub(r"^(?:at|when|if|once|as soon as|during|while|after|whenever)\s+", "", body, flags=re.I)
        parts = re.split(r"\s+unless\s+", body, maxsplit=1)
        main, exc = parts[0], (parts[1] if len(parts) > 1 else "")
        try:
            conds = _conditions(re.sub(r"^(?:during|while)\s+", "", main), known)
            conds += _conditions(exc, known, negate=True) if exc else []
            if not conds and body:
                conds = _conditions(body, known)
            if not conds:
                return {"kind": "question", "question": "When should that happen? For example: \"stop at 2 or more spikes\" or \"restart if gpu util is under 40\"."}
            return {"kind": "run", "when": check_conditions(conds), "then": then}
        except (Understood, LearnError) as exc2:
            return {"kind": "question", "question": f"{exc2} A sentence that works: \"stop at 2 or more spikes\"."}
    found = find(t, lenient=True)
    if found:
        return {"kind": "coding", "stated": found[0]}
    return {"kind": "question", "question": "I could not tell what rule that is. For a training run, say what to do and when, for example \"stop at 2 or more spikes\". For the coding agent, say it as a habit, for example \"never commit to main\"."}


def _known_names() -> list[str]:
    try:
        from . import store

        return sorted({n for c in store.read_checks() if isinstance(c, dict) and isinstance(c.get("readouts"), dict) for n in c["readouts"]})
    except Exception:  # no checks stored yet, or the file cannot be read: names are then not checked
        return []


def _sentence(parsed: dict) -> str:
    if parsed["kind"] == "run":
        return f"if {' and '.join(parsed['when'])}: {'leave the run alone' if parsed['then'] == NONE else parsed['then']}"
    s: Stated = parsed["stated"]
    return f"tell Claude: \"{s.text}\"" + (f", and make Claude Code pause before: {when_text(s.when)}" if s.action == "ask" else "")


def teach(text: str, yes: bool, project, ask, say) -> int:
    parsed = parse(text, _known_names())
    if parsed["kind"] == "question":
        say(redact(parsed["question"]))
        return 1
    if project:
        proj = os.path.expanduser(str(project))
        proj = proj if os.path.isabs(proj) or proj[:1] in "/\\" else os.path.abspath(proj)
        key, name = ev.project_of(proj), ev.project_name(ev.repo(proj)[0])
    else:
        key, name = GLOBAL, ""
    say(f"I understood: {redact(_sentence(parsed))}. It applies {'everywhere' if key == GLOBAL else 'only in ' + redact(name)}.")
    if not yes and not str(ask("Is that right? [y/n] ")).strip().lower().startswith("y"):
        say("Nothing was stored. Say it again in other words if I misread it.")
        return 1
    now = time.time()
    if parsed["kind"] == "run":
        when, action, words = {"run": parsed["when"], "then": parsed["then"]}, "tell", json.dumps([parsed["when"], parsed["then"]])
    else:
        s = parsed["stated"]
        when, action, words = s.when, s.action, s.text.lower()
    said = str(text).strip() if parsed["kind"] == "run" else parsed["stated"].text
    g = Guidance(id="g-" + hashlib.sha256((words + key).encode()).hexdigest()[:10], text=" ".join(redact(said).split())[:ev.MAX_TEXT], when=when, action=action,
                 scope=key, scope_name=name, status="approved", origin="taught", count=1, first=now, last=now, edited=True, note="You taught this yourself.")

    def change(items):
        old = next((x for x in items if x.id == g.id), None)
        if old:  # the same rule said again: what was just confirmed replaces what was stored under that id
            old.text, old.when, old.action, old.scope, old.scope_name, old.origin = g.text, g.when, g.action, g.scope, g.scope_name, g.origin
            old.status, old.edited, old.last = "approved", True, now
        else:
            items.append(g)
    ev.update_guidance(change)
    say("Stored and approved." + (" `judge` tries it before the rules learned from your checks." if parsed["kind"] == "run" else ""))
    return 0


def run_rules(project: str = "") -> list[dict]:
    """Approved taught run rules in the shape of judgment["rules"], to be tried before the fitted ones. `project` is a folder or its key; without one only
    the rules that apply everywhere are returned."""
    keys = {GLOBAL, project, ev.project_key(project), ev.project_of(project)} if project else {GLOBAL}
    out = []
    for g in ev.read_guidance():
        if not isinstance(g.scope, str) or isinstance(g.first, bool) or not isinstance(g.first, (int, float)):
            continue
        run, then = (g.when.get("run"), g.when.get("then")) if isinstance(g.when, dict) else (None, None)
        if g.origin == "taught" and g.status == "approved" and g.scope in keys and isinstance(run, list) and run and all(isinstance(c, str) for c in run) and isinstance(then, str):
            try:
                taught_on = day(g.first)
            except (OverflowError, OSError, TypeError, ValueError):
                continue
            out.append({"when": list(run), "then": then, "status": "approved", "edited": True, "taught": True, "taught_on": taught_on, "support": "0/0", "thin_evidence": False})
    return out


def with_taught(judgment: dict | None, project: str = "") -> dict | None:
    """The judgment with the person's approved taught run rules in front of the fitted ones (judging works with taught rules alone); None if there is neither."""
    taught = run_rules(project)
    if not taught:
        return judgment
    base = judgment or {"rules": [], "basis": {}}
    return {**base, "rules": [*taught, *base.get("rules", [])]}


def say_taught(out: dict, judgment: dict | None) -> dict:
    """If a taught rule gave the answer, say when the person taught it."""
    text = out.get("rule")
    hit = next((r for r in (judgment or {}).get("rules", []) if r.get("taught") and " and ".join(r["when"]) == text), None)
    if hit and out["outcome"] != ASK:
        out["reason"] = f"matches: {text} (you taught this rule on {hit['taught_on']})"
    elif hit:
        out["reason"] = f"{out['reason']} (you taught this rule on {hit['taught_on']})"
    return out
