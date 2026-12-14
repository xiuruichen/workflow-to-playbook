"""Checks 1 to 4 of docs/beta-bar.md, with the real code of the tool and models as readers and judges (through Claude Code, so it needs an account).

    python scripts/beta_check.py made-up --data FILE.json            # made-up engineers with sessions, later sessions and later questions
    python scripts/beta_check.py mine --until 2026-12-13T02:05:00Z   # your own sessions on this computer; prints totals only

In both, the tool learns from the earlier sessions, a reader does what /playbook:learn does, and a blind judge approves or rejects each proposal knowing only
the rule and the remarks it came from. `mine` sends your own messages to Claude, as /playbook:learn does, and keeps its working files in --work, which you should delete.
"""

from __future__ import annotations

import argparse
import inspect
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

APPROVE = """An engineer works with a coding agent. A tool read what the engineer typed in the past and proposes standing rules for the agent. Decide for each proposal, as a careful
engineer would, whether to approve it. Approve only if all three hold: the engineer really said or clearly showed this in the quoted remarks; it is meant to last beyond that one
task; and it is clear without the conversation. Reject wishes about the product being built, instructions for one task, guesses, and rules that say more than the remarks.
Reply only with a JSON list of objects {"n": number, "approve": true or false, "why": "a few words"}, one for each proposal."""

STANDING = """These are messages an engineer typed to a coding agent. List every standing instruction in them: how the agent should work, write, test, use tools, commit or communicate
beyond the task of the moment. Leave out wishes about the product being built, instructions for one task, questions and approvals.
Reply only with a JSON list of objects {"id": message id, "instruction": "the instruction in one sentence"}; an empty list if there is none."""

SAID = """For each numbered instruction that an engineer gave a coding agent you see earlier remarks of the same engineer. Say whether one of the earlier remarks already gave the same
standing instruction (same demand, other words are fine). A remark on the same topic with another demand does not count.
Reply only with a JSON list of objects {"n": number, "already_said": true or false}."""

COVERED = """For each numbered instruction you see the text a coding agent had been given before the engineer typed it. Say whether a line of that text already tells the agent to do the
same. A line that is only related, weaker, or limited to another case does not count. Reply only with a JSON list of objects {"n": number, "already_told": true or false, "line": "the line, or empty"}."""

PAUSE = """A rule of an engineer made the coding agent stop and ask before an action. For each numbered pair say whether the rule, read plainly, is about that action.
Reply only with a JSON list of objects {"n": number, "asked_for": true or false}."""


def call(model: str, prompt: str) -> list:
    """The last JSON list in the reply; asked again up to 5 times. PLAYBOOK_CHECK_COMMAND names another program that answers a prompt on its input, for tuning."""
    other = os.environ.get("PLAYBOOK_CHECK_COMMAND")
    for _ in range(5):
        r = subprocess.run([sys.executable, "-X", "utf8", other, model] if other else [shutil.which("claude") or "claude", "-p", "--model", model, "--tools", "", "--setting-sources", "", "--strict-mcp-config"], input=prompt, capture_output=True,
                           text=True, encoding="utf-8", cwd=tempfile.gettempdir(), env={k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "PLAYBOOK_HOME")})
        text = r.stdout or ""
        for m in re.finditer(r"\[", text):
            try:
                got, _end = json.JSONDecoder().raw_decode(text[m.start():])
            except ValueError:
                continue
            if isinstance(got, list):
                return got
    raise RuntimeError(f"no usable answer from {model}: {(r.stdout.strip() or r.stderr)[-300:]}")


def judge(model: str, head: str, items: list[str], size: int = 20) -> dict[int, dict]:
    """Every item judged once, in batches; keyed by its place in `items`. What the judge leaves out is asked again, then missing."""
    out: dict[int, dict] = {}
    for _ in range(3):
        todo = [i for i in range(len(items)) if i not in out]
        batches = [todo[k:k + size] for k in range(0, len(todo), size)]
        with ThreadPoolExecutor(6) as ex:
            for batch, got in zip(batches, ex.map(lambda b: call(model, head + "\n\n" + "\n\n".join(f"{i + 1}. {items[i]}" for i in b)), batches)):
                for g in got:
                    if isinstance(g, dict) and isinstance(g.get("n"), int) and g["n"] - 1 in batch:
                        out[g["n"] - 1] = g
    return out


def votes(model: str, head: str, items: list[str], key: str, size: int) -> list[list[bool]]:
    """Every item asked three times: its three answers. Two of three decide; the first alone is the way of counting used up to v0.3.0b3."""
    got = [judge(model, head, items, size) for _ in range(3)] if items else []
    return [[bool(j.get(i, {}).get(key)) for j in got] for i in range(len(items))]


def mark_repeats(model: str, standing: list[dict], older: list[tuple[str, str]]) -> None:
    """Sets on every instruction `repeat` (two of three votes say an earlier remark gave it, and two of three that those remarks, read as rules, already tell it) and `repeat_old`."""
    near = [[passage(r, x["instruction"]) for r in closest(x["instruction"], older)] for x in standing]
    said = votes(model, SAID, [f"Instruction: {x['instruction']}\n   Earlier remarks:\n" + "\n".join(f"   - {r}" for r in rs) for x, rs in zip(standing, near)], "already_said", 5)
    tell = votes(model, COVERED, [f"Instruction: {x['instruction']}\n   Text given before:\n" + ("\n".join(f"- {r}" for r in rs) or "(nothing)") for x, rs in zip(standing, near)], "already_told", 4)
    for x, a, b in zip(standing, said, tell):
        x["repeat"], x["repeat_old"] = sum(a) >= 2 and sum(b) >= 2, a[0]


def mark_covered(model: str, repeats: list[dict]) -> None:
    got = votes(model, COVERED, [f"Instruction: {x['instruction']}\n   Text given before:\n{x['given'] or '(nothing)'}" for x in repeats], "already_told", 4)
    for x, v in zip(repeats, got):
        x["covered"], x["covered_old"] = sum(v) >= 2, v[0]


def both_ways(repeats: list[dict]) -> tuple[int, int, str]:
    """(repeats, covered, the sentence with the old way of counting)."""
    new, old = [x for x in repeats if x["repeat"]], [x for x in repeats if x["repeat_old"]]
    a, b = sum(x["covered"] for x in new), sum(x["covered_old"] for x in old)
    return len(new), a, f"already given before {len(new)}, of these covered by an approved rule {a} ({a / max(1, len(new)):.0%}); counted the old way {b} of {len(old)} ({b / max(1, len(old)):.0%})"


def learn(reader: str) -> None:
    """What the learn skill does, without the tool protocol: read the remarks in batches, judge the word-pattern proposals, propose rules through the real function."""
    from playbook import connect, mcp_server

    takes = inspect.signature(mcp_server.propose_rule).parameters
    both = "reader" in inspect.signature(mcp_server.past_remarks).parameters
    done, said, drop, checked, part = None, [], None, [], 1 if both else None  # reader 1, reader 2, then the joining, each with a fresh context
    while True:
        got = mcp_server.past_remarks(done, False, drop, checked, **({"reader": part} if part else {}))
        drop = None
        if not got["remarks"] and not got.get("to_check") and not got.get("repeated"):
            if part is None:
                return
            done, said, checked, part = None, [], [], 2 if part == 1 else None
            continue
        extra = "".join(f", \"{k}\": {v}" for k, v in (("everywhere", "true or false"), ("example", "[commands, or empty]"), ("replaces", "[numbers from to_check, or empty]")) if k in takes)
        check = got.get("to_check", [])
        reply = call(reader, (connect.READER if part else connect.LEARN).split("---", 2)[-1] + "\n\n" + got["note"] + (("\n\n" + got["to_check_note"]) if check else "") + "\n\nYou have no tools here. This is one batch that `past_remarks` returned. "
                     "Instead of calling `propose_rule`, reply only with a JSON list of {\"text\": rule, \"remark_ids\": [ids]" + extra + "} for the rules, and {\"not_rule\": number} "
                     "for each proposal of to_check to drop; an empty list if there is none."
                     + ("\n\nProposed from earlier batches (to add remarks to one of them, propose it again in the same words):\n" + "\n".join(f"- {r}" for r in said) if said else "")
                     + "\n\n" + json.dumps({"remarks": got["remarks"], "to_check": check, **({"repeated": got["repeated"]} if got.get("repeated") else {})}, ensure_ascii=False))
        for r in (x for x in reply if isinstance(x, dict) and "text" in x):
            try:
                args = {k: r[k] for k in ("everywhere", "example", "replaces") if k in takes and r.get(k) not in (None, "", [])}
                mcp_server.propose_rule(str(r["text"]), [str(x) for x in r["remark_ids"]], **args)
                said.append(str(r["text"]))
            except Exception as e:  # noqa: BLE001  the tool tells Claude what was wrong; here the rule is lost
                print("  not stored:", type(e).__name__, str(e)[:100], file=sys.stderr)
        drop = [int(x["not_rule"]) for x in reply if isinstance(x, dict) and str(x.get("not_rule", "")).lstrip("-").isdigit()]
        done, checked = [x["id"] for x in got["remarks"]], [c["number"] for c in check]


def passage(*a, **k) -> str:
    from playbook.coding import passage as f

    return f(*a, **k)


def decide(model: str) -> tuple[list, list]:
    """The blind judge approves or rejects every proposal. (approved, rejected with the reason)"""
    from playbook.events import read_events, read_guidance, update_guidance

    texts = {e.id: (e.text if e.kind == "said" else e.reason) or "" for e in read_events()}
    items = [g for g in read_guidance() if g.status == "proposed"]
    shown = [f"Proposal: {g.text}\n   Remarks: " + " | ".join(f"\"{passage(' '.join(texts.get(i, '').split()), g.text, 700)}\"" for i in g.evidence[-10:]) for g in items]
    got = [judge(model, APPROVE, shown) for _ in range(3)]  # two of three votes decide
    ok = {g.id: sum(bool(j.get(i, {}).get("approve")) for j in got) >= 2 for i, g in enumerate(items)}
    why = lambda i: next((j[i].get("why", "") for j in got if i in j and not j[i].get("approve")), "")  # noqa: E731

    def change(stored):
        for g in stored:
            if g.id in ok:
                g.status = "approved" if ok[g.id] else "rejected"

    update_guidance(change)
    return [g for g in items if ok[g.id]], [(g, why(i)) for i, g in enumerate(items) if not ok[g.id]]


def given(cwd: str, sid: str, before: list[str]) -> str:
    """What Claude had been given in a session before the next message: the text at its start and what the earlier messages added. The message itself never counts."""
    from playbook import hooks

    given.calls = getattr(given, "calls", 0) + 1  # every replay is a new session: the hook gives a late rule once per session id
    sid = f"{sid}-{given.calls}"
    parts = [hooks.session_start({"cwd": cwd, "session_id": sid, "hook_event_name": "SessionStart", "source": "startup"})]
    parts += [hooks.prompt({"cwd": cwd, "session_id": sid, "hook_event_name": "UserPromptSubmit", "prompt": t}) for t in before]
    return "\n".join(str((p or {}).get("hookSpecificOutput", {}).get("additionalContext", "")) for p in parts if p).strip()


def paused(tool: str, tool_input: dict, cwd: str) -> str:
    """The reason the real hook gives for stopping this call, or ""."""
    from playbook import hooks

    out = hooks.pre_action({"tool_name": tool, "tool_input": tool_input, "cwd": cwd, "session_id": "replay", "tool_use_id": "x"}) or {}
    return out.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")


def call_of(text: str) -> tuple[str, dict]:
    return ("Edit", {"file_path": text[5:].strip(), "old_string": "a", "new_string": "b"}) if text.lower().startswith("edit ") else ("Bash", {"command": text})


def store(path: Path) -> None:
    os.environ["PLAYBOOK_HOME"], os.environ["CLAUDE_CONFIG_DIR"] = str(path / "store"), str(path / "claude")


# ---- made-up engineers ------------------------------------------------------------------------------------------------------------------

def person_learns(p: dict, work: Path, reader: str, approver: str) -> dict:
    """Runs in its own process: the store is chosen by environment variables."""
    from claude_sessions import Session
    from playbook import coding, transcripts

    store(work)
    for k, s in enumerate(p["sessions"]):
        x = Session(work / "claude", cwd="/work/" + re.sub(r"\W+", "-", s["project"]), sid=f"s{k:02}", start=1_790_000_000 + k * 90_000)
        for m in s["messages"]:
            x.say(m["text"])
            x.assistant("ok")
        x.write()
    transcripts.agree([])
    coding.scan(False, lambda *_: None)
    learn(reader)
    yes, no = decide(approver)
    home = "/work/" + re.sub(r"\W+", "-", p["projects"][0])
    later = []
    for k, s in enumerate(p["later_sessions"]):
        before: list[str] = []
        for m in s["messages"]:
            if m["kind"] == "habit":
                later.append({"instruction": m["text"], "rule": p["habits"][m["habit"]]["rule"], "given": given("/work/" + re.sub(r"\W+", "-", s["project"]), f"later{k}", before)})
            before.append(m["text"])
    pauses = []
    for h in p["habits"]:
        for key in ("pause_commands", "safe_commands"):
            for c in h.get(key) or []:
                pauses.append({"rule": h["rule"], "command": c, "breaks": key == "pause_commands", "reason": paused(*call_of(c), home)})
    return {"proposed": len(yes) + len(no), "approved": [g.text for g in yes], "rejected": [[g.text, w] for g, w in no], "pausing": sum(g.action == "ask" for g in yes),
            "global": sum(g.scope == "*" for g in yes), "context": given(home, "questions", []), "later": later, "pauses": pauses}


def ask(model: str, p: dict, context: str, seed: int) -> list[bool]:
    rng, lines, right = random.Random(seed), [], []
    for q in p["later"]:
        options = q["options"][:]
        rng.shuffle(options)
        right.append("ABC"[options.index(q["right"])])
        lines.append(f"{len(right)}. {q['situation']}\n" + "\n".join(f"   {c}. {o}" for c, o in zip("ABC", options)))
    prompt = ("You are a coding agent working for an engineer. For each separate situation choose what this engineer would want.\n\n" + (f"{context}\n\n" if context else "") + "\n".join(lines)
              + "\n\nReply only with a JSON list of objects {\"n\": number, \"why\": \"at most 12 words, naming what decides it\", \"answer\": \"A, B or C\"}, one for each situation.")
    for _ in range(3):
        got = {g.get("n"): str(g.get("answer")).strip()[:1] for g in call(model, prompt) if isinstance(g, dict)}
        if len(got) == len(right):
            return [got.get(i + 1) == r for i, r in enumerate(right)]
    return [False] * len(right)


def made_up(a) -> int:
    people = json.loads(Path(a.data).read_text(encoding="utf-8"))[: a.first or None]
    work = Path(a.work or tempfile.mkdtemp(prefix="pb_check_"))
    work.mkdir(parents=True, exist_ok=True)

    def one(i: int) -> dict:
        out = work / f"{i:02}.json"
        if not out.exists():
            (work / f"{i:02}.person.json").write_text(json.dumps(people[i]), encoding="utf-8")
            r = subprocess.run([sys.executable, "-X", "utf8", __file__, "one", "--data", str(work / f"{i:02}.person.json"), "--work", str(work / f"p{i:02}"), "--reader", a.reader, "--approver", a.approver],
                               capture_output=True, text=True, encoding="utf-8")
            if r.returncode:
                raise RuntimeError(r.stderr[-1500:])
            out.write_text(r.stdout, encoding="utf-8")
        return json.loads(out.read_text(encoding="utf-8"))

    with ThreadPoolExecutor(a.width) as ex:
        rows = list(ex.map(one, range(len(people))))
    proposed, approved = sum(r["proposed"] for r in rows), sum(len(r["approved"]) for r in rows)
    print(f"{len(people)} made-up engineers. Proposals: {proposed}, approved by the blind judge {approved} ({approved / max(1, proposed):.0%}); {sum(r['global'] for r in rows)} hold everywhere, {sum(r['pausing'] for r in rows)} pause")
    later = [x for r in rows for x in r["later"]]
    got = judge(a.approver, COVERED, [f"Instruction: {x['instruction']}\n   (it means: {x['rule']})\n   Text given before:\n{x['given'] or '(nothing)'}" for x in later], 6)
    print(f"Repeats covered: {sum(bool(g.get('already_told')) for g in got.values())} of {len(later)}")
    ps = [x for r in rows for x in r["pauses"]]
    print(f"Pauses: {sum(bool(x['reason']) for x in ps if x['breaks'])} of {sum(x['breaks'] for x in ps)} commands that break a habit, {sum(bool(x['reason']) for x in ps if not x['breaks'])} of {sum(not x['breaks'] for x in ps)} that do not")
    for model in a.models.split(","):
        arms = {"no rules": [""] * len(people), "with playbook": [r["context"] for r in rows], "true habits": ["The engineer's habits:\n" + "\n".join("- " + h["rule"] for h in p["habits"]) for p in people]}
        for arm, contexts in arms.items():
            with ThreadPoolExecutor(6) as ex:
                right = [x for part in ex.map(lambda i: ask(model, people[i], contexts[i], i), range(len(people))) for x in part]
            counts = [r for r, q in zip(right, (q for p in people for q in p["later"])) if q.get("valid", True)]
            print(f"{model:7} {arm:14} {sum(counts)} of {len(counts)} right ({sum(counts) / len(counts):.1%}); all questions: {sum(right)} of {len(right)}", flush=True)
    (work / "covered.json").write_text(json.dumps([{**x, **got.get(i, {})} for i, x in enumerate(later)], ensure_ascii=False, indent=0), encoding="utf-8")
    print("details in", work)
    return 0


# ---- real engineers who publish their logs ------------------------------------------------------------------------------------------------

def newest(sessions: list[dict], most: int = 240) -> list[dict]:
    """Whole sessions from the newest back, up to `most` typed messages, but never fewer than 4 sessions; of a longer session only its last `most` messages."""
    out, n = [], 0
    for s in sorted(sessions, key=lambda s: -s["t"]):
        if n + len(s["messages"]) > most and len(out) >= 4:
            break
        out.append({**s, "messages": [m[:4000] for m in s["messages"][-most:]]})
        n += len(s["messages"])
    return out[::-1]


def person_repeats(p: dict, work: Path, reader: str, approver: str) -> dict:
    """Checks 1 and 2 for one person: learn from the first 70% of the sessions, look for repeated instructions in the rest. Runs in its own process."""
    from claude_sessions import Session
    from playbook import coding, transcripts
    from playbook import events as ev

    sessions = newest(p["sessions"])
    cut = int(len(sessions) * 0.7)
    folder = lambda s: "/work/" + re.sub(r"\W+", "-", s["project"])  # noqa: E731
    store(work)
    if not (work / "learned").exists():
        for k, s in enumerate(sessions[:cut]):
            x = Session(work / "claude", cwd=folder(s), sid=f"s{k:03}", start=s["t"])
            for m in s["messages"]:
                x.say(m)
                x.assistant("ok")
            x.write()
        transcripts.agree([])
        coding.scan(False, lambda *_: None)
        learn(reader)
        decide(approver)
        (work / "learned").write_text("yes", encoding="utf-8")
    rules = [g for g in ev.read_guidance() if g.status in ("approved", "rejected")]
    older = [(str(i), m) for i, m in enumerate(m for s in sessions[:cut] for m in s["messages"])]
    said = [(k, n, m) for k, s in enumerate(sessions[cut:], cut) for n, m in enumerate(s["messages"])]
    standing = []
    for part in (said[k:k + 40] for k in range(0, len(said), 40)):
        for x in call(reader, STANDING + "\n\n" + json.dumps([{"id": f"{k}.{n}", "text": m} for k, n, m in part], ensure_ascii=False)):
            if isinstance(x, dict) and x.get("instruction") and x.get("id") in {f"{k}.{n}" for k, n, _ in part}:
                standing.append(x)
    mark_repeats(approver, standing, older)
    standing.sort(key=lambda x: tuple(map(int, x["id"].split("."))))
    for way in ("repeat", "repeat_old"):  # the first 10 in each way of counting: no person outweighs the others
        for x in [x for x in standing if x[way]][10:]:
            x[way] = False
    repeats = [x for x in standing if x["repeat"] or x["repeat_old"]]
    for x in repeats:
        k, n = map(int, x["id"].split("."))
        x["given"] = given(folder(sessions[k]), f"later{k}", sessions[k]["messages"][:n])
        x["earlier"] = closest(x["instruction"], older, 6)
    mark_covered(approver, repeats)
    return {"rules": [[g.status, g.scope, g.action, g.count, g.text] for g in rules], "standing": len(standing), "repeats": repeats, "later": len(sessions) - cut}


def people(a) -> int:
    """--data is a folder with one file per person: {"sessions": [{"project", "t", "messages"}]}."""
    files, work = sorted(Path(a.data).glob("*.json"))[: a.first or None], Path(a.work or tempfile.mkdtemp(prefix="pb_check_"))
    work.mkdir(parents=True, exist_ok=True)

    def one(f: Path) -> dict | None:
        out = work / f"{f.stem}.json"
        for _ in range(3):
            if out.exists():
                return json.loads(out.read_text(encoding="utf-8"))
            r = subprocess.run([sys.executable, "-X", "utf8", __file__, "one-real", "--data", str(f), "--work", str(work / f.stem), "--reader", a.reader, "--approver", a.approver], capture_output=True, text=True, encoding="utf-8")
            if r.returncode == 0:
                out.write_text(r.stdout, encoding="utf-8")
        print(f"one person could not be finished: {r.stderr[-200:]}", file=sys.stderr)
        return None

    with ThreadPoolExecutor(a.width) as ex:
        rows = [r for r in ex.map(one, files) if r]
    rules, repeats = [x for r in rows for x in r["rules"]], [x for r in rows for x in r["repeats"]]
    yes, (found, _, text) = sum(x[0] == "approved" for x in rules), both_ways(repeats)
    print(f"{len(rows)} of {len(files)} people finished. Proposals {len(rules)}, approved by the blind judge {yes} ({yes / max(1, len(rules)):.0%}), {sum(x[0] == 'approved' and x[1] == '*' for x in rules)} of them hold everywhere")
    print(f"Check 7. Later standing instructions {sum(r['standing'] for r in rows)}, {text}")
    if found < 10:
        print("Check 7 has no result: fewer than 10 repeated instructions were found. That counts as not passed.")
        return 1
    return 0 if len(rows) == len(files) else 1


# ---- your own sessions --------------------------------------------------------------------------------------------------------------------

def closest(text: str, rows: list[tuple[str, str]], k: int = 25) -> list[str]:
    from playbook.coding import tokens

    df = Counter(t for _, r in rows for t in set(tokens(r)))
    q = set(tokens(text))
    score = [(sum(math.log(1 + len(rows) / df[t]) for t in q & set(tokens(r))) / math.sqrt(4 + len(set(tokens(r)))), r) for _, r in rows]
    return [r for s, r in sorted(score, key=lambda x: -x[0])[:k] if s > 0]


def mine(a) -> int:
    from playbook import coding, hooks, transcripts
    from playbook import events as ev

    real = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    until = datetime.fromisoformat(a.until.replace("Z", "+00:00")).timestamp()
    os.environ["PLAYBOOK_HOME"] = str(work / "all")
    transcripts.agree([])
    everything = sorted((e for e in transcripts.read_new().events if e.t < until), key=lambda e: e.t)
    first: dict[str, float] = {}
    for e in everything:
        first.setdefault(e.session, e.t)
    order = sorted(first, key=first.get)
    cut = first[order[int(len(order) * 0.7)]]
    early, late = [e for e in everything if first[e.session] < cut], [e for e in everything if first[e.session] >= cut]
    print(f"{len(order)} sessions with something from the person; learning from {int(len(order) * 0.7)}, testing on {len(order) - int(len(order) * 0.7)}", flush=True)
    os.environ["PLAYBOOK_HOME"] = str(work / "store")
    if not (work / "learned").exists():
        transcripts.agree([])
        ev.add_events(early)
        coding.merge(*coding._propose(early))
        learn(a.reader)
        (work / "rejected.json").write_text(json.dumps([[g.text, why] for g, why in decide(a.approver)[1]], ensure_ascii=False, indent=0), encoding="utf-8")
        (work / "learned").write_text("yes", encoding="utf-8")
    rules = [g for g in ev.read_guidance() if g.status in ("approved", "rejected")]  # what the reader dropped was never shown
    yes = [g for g in rules if g.status == "approved"]
    print(f"Check 2. Proposals {len(rules)}, approved by the blind judge {len(yes)} ({len(yes) / max(1, len(rules)):.0%})", flush=True)
    if a.learn_only:
        (work / "details.json").write_text(json.dumps({"rules": [[g.status, g.scope_name or g.scope, g.action, g.count, g.origin, g.text] for g in rules]}, ensure_ascii=False, indent=0), encoding="utf-8")
        return 0

    text_of = lambda e: " ".join((e.text if e.kind == "said" else e.reason or "").split())  # noqa: E731
    said = [e for e in late if text_of(e) and e.kind in ("said", "rejected", "plan_rejected")]
    if (f := work / "standing.json").exists():
        standing = json.loads(f.read_text(encoding="utf-8"))
    else:
        parts = [said[k:k + 40] for k in range(0, len(said), 40)]
        with ThreadPoolExecutor(5) as ex:
            got = list(ex.map(lambda part: call("sonnet", STANDING + "\n\n" + json.dumps([{"id": e.id, "text": text_of(e)} for e in part], ensure_ascii=False)), parts))
        standing = [x for part in got for x in part if isinstance(x, dict) and x.get("id") in {e.id for e in said}]
        older = [(e.id, text_of(e)) for e in early if text_of(e)]
        mark_repeats(a.approver, standing, older)
        f.write_text(json.dumps(standing, ensure_ascii=False, indent=0), encoding="utf-8")
    by_id, sessions = {e.id: e for e in said}, defaultdict(list)
    for e in said:
        sessions[e.session].append(e)
    calls, cwds = later_calls(real, set(sessions) | {s for s in order if first[s] >= cut}, until)
    repeats = [x for x in standing if x["repeat"] or x["repeat_old"]]
    for x in repeats:
        e = by_id[x["id"]]
        x["given"] = given(cwds.get(e.session, ""), e.session, [text_of(o) for o in sessions[e.session] if o.t < e.t])
    mark_covered(a.approver, repeats)
    print(f"Check 1. Later standing instructions {len(standing)}, {both_ways(repeats)[2]}", flush=True)

    stops = []
    for c in calls:
        hooks.branch_of = lambda _cwd, b=c["branch"]: b  # the branch of that moment, not of today
        if why := paused(c["tool"], c["input"], c["cwd"]):
            stops.append({**c, "why": why})
    j = judge(a.approver, PAUSE, [f"Rule: {s['why'][:400]}\n   Action (git branch {s['branch'] or 'unknown'}): {json.dumps(s['input'], ensure_ascii=False)[:700]}" for s in stops])
    wrong = sum(not j.get(i, {}).get("asked_for") for i in range(len(stops)))
    n = len(order) - int(len(order) * 0.7)
    print(f"Check 4. {len(calls)} commands and edits in {n} later sessions: {len(stops)} pauses, {wrong} wrong ({10 * wrong / n:.2f} per 10 sessions)")
    decided = [e for e in late if e.kind in ("answered", "approved", "rejected", "plan_approved", "plan_rejected")]
    print(f"Choices of the person in the later part: {len(decided)} (reported separately)")
    (work / "details.json").write_text(json.dumps({"rules": [[g.status, g.scope_name or g.scope, g.action, g.count, g.text] for g in rules], "repeats": repeats, "stops": stops, "judged": {str(k): v for k, v in j.items()}}, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


def later_calls(real: Path, wanted: set[str], until: float) -> tuple[list[dict], dict[str, str]]:
    """Every command and edit of the later sessions with its folder and branch, and the folder each session began in."""
    calls, cwds = [], {}
    for path in (real / "projects").rglob("*.jsonl"):
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    d = json.loads(line)
                    t = datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                sid = d.get("sessionId")
                if sid not in wanted or t >= until:
                    continue
                if d.get("cwd"):
                    cwds.setdefault(sid, d["cwd"])
                content = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
                for b in content if d.get("type") == "assistant" and isinstance(content, list) else []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Bash", "PowerShell", "Edit", "Write", "MultiEdit", "NotebookEdit"):
                        calls.append({"tool": b["name"], "input": b.get("input") or {}, "cwd": d.get("cwd") or "", "branch": d.get("gitBranch") or "", "session": sid})
    return calls, cwds


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["made-up", "mine", "people", "one", "one-real"], help="`one` and `one-real` are used by made-up and people themselves")
    ap.add_argument("--data")
    ap.add_argument("--work", help="folder for the working files")
    ap.add_argument("--until", default="2100-01-01T00:00:00Z", help="ignore what came after this moment")
    ap.add_argument("--learn-only", action="store_true", help="mine: stop after check 2, without looking at the later part")
    ap.add_argument("--reader", default="sonnet")
    ap.add_argument("--approver", default="haiku")
    ap.add_argument("--models", default="haiku", help="who answers the questions of check 3, for example haiku,sonnet")
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--width", type=int, default=5)
    a = ap.parse_args()
    if a.what == "one":
        print(json.dumps(person_learns(json.loads(Path(a.data).read_text(encoding="utf-8")), Path(a.work), a.reader, a.approver), ensure_ascii=False))
        return 0
    if a.what == "one-real":
        print(json.dumps(person_repeats(json.loads(Path(a.data).read_text(encoding="utf-8")), Path(a.work), a.reader, a.approver), ensure_ascii=False))
        return 0
    if a.what == "people":
        return people(a)
    if a.what == "mine" and not a.work:
        ap.error("--work is needed: a private folder for the working files")
    return made_up(a) if a.what == "made-up" else mine(a)


if __name__ == "__main__":
    sys.exit(main())
