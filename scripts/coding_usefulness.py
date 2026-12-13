"""Does learning from past coding sessions help? Made-up engineers, so the true habits are known. Nothing here is a real person's data.

    python scripts/coding_usefulness.py find                         # how well lasting rules are told from one-off remarks (no model needed)
    python scripts/coding_usefulness.py ask --model haiku            # later decisions with and without the tool, answered by a model

`scripts/data/made_up_engineers.json` holds 20 engineers with 6 habits each; every habit was said twice during work, among 12 messages that state none.
Their messages become session files, the tool reads them, and only the rules a careful engineer would approve (those that come from a message about a
habit) are approved. Then a model answers 12 later questions per engineer: with nothing, or with what the tool adds at the start of a session. The right
answer comes from the hidden habit. The messages and the questions were written by a model (Muse Ember 1.1), not by engineers.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
DATA = ROOT / "scripts" / "data"
OPENROUTER = Path.home() / ".claude" / "tools" / "openrouter.py"


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_./-]{3,}", text.lower()))


def score_messages(which: str) -> dict:
    from playbook.stated import find

    rows = [r for r in json.loads((DATA / "labelled_messages.json").read_text(encoding="utf-8")) if r["set"] == which]
    got = [(r, find(r["text"])) for r in rows]
    tp = sum(bool(f) for r, f in got if r["label"] == "rule")
    fp = [r for r, f in got if f and r["label"] != "rule"]
    rules = sum(r["label"] == "rule" for r in rows)
    return {"messages": len(rows), "rules": rules, "found": tp, "wrongly_found": len(fp), "precision": round(tp / max(1, tp + len(fp)), 3), "recall": round(tp / rules, 3),
            "wrong": [r["text"][:160] for r in fp], "missed": [r["rule"][:160] for r, f in got if not f and r["label"] == "rule"]}


def learn(person: dict, seed: int) -> dict:
    """Write the person's sessions, scan them with the real tool, and tell which proposals come from which habit."""
    from claude_sessions import Session
    from playbook import coding, transcripts
    from playbook.events import read_guidance, update_guidance

    tmp = Path(tempfile.mkdtemp(prefix="pb_eval_"))
    os.environ["CLAUDE_CONFIG_DIR"], os.environ["PLAYBOOK_HOME"] = str(tmp / "claude"), str(tmp / "store")
    said = [(i, t) for i, h in enumerate(person["habits"]) for t in h["said"]] + [(-1, t) for t in person["noise"]]
    random.Random(seed).shuffle(said)
    for k in range(0, len(said), 6):
        s = Session(tmp / "claude", cwd="/work/app", sid=f"s{k}", start=1_790_000_000 + k * 40_000)
        for _, text in said[k:k + 6]:
            s.say(text)
            s.assistant("ok")
        s.write()
    transcripts.agree([])
    coding.scan(False, lambda *_: None)
    items, habits_found, wrong = read_guidance(), set(), 0
    for g in items:
        best = max(said, key=lambda p: len(words(g.text) & words(p[1])) / (1 + len(words(g.text))))
        if best[0] >= 0:
            habits_found.add(best[0])
        else:
            wrong += 1
        g.status = "approved" if best[0] >= 0 else "rejected"
    keep = {g.id: g.status for g in items}

    def decide(stored):
        for g in stored:
            g.status = keep.get(g.id, g.status)

    update_guidance(decide)
    from playbook import hooks

    out = hooks.session_start({"cwd": "/work/app", "hook_event_name": "SessionStart"}) or {}
    return {"proposed": len(items), "wrong": wrong, "habits": sorted(habits_found), "context": out.get("hookSpecificOutput", {}).get("additionalContext", "")}


def read_remarks(person: dict, i: int, model: str) -> dict:
    """The learn skill: a model reads the remarks no rule covers and words rules; those that come from a message about a habit are approved. Uses the real functions."""
    from playbook import coding, hooks, mcp_server
    from playbook.events import read_events, read_guidance, update_guidance

    rows, _ = coding.remarks()
    kind = {" ".join(t.split()): k for k, h in enumerate(person["habits"]) for t in h["said"]}
    texts = {e.id: " ".join(e.text.split()) for e in read_events()}
    habit_of = {i: max(((len(words(t) & words(s)) / (1 + len(words(t))), k) for s, k in kind.items()), default=(0, -1)) for i, t in texts.items()}
    reply = call(model, mcp_server.REMARKS_NOTE + "\n\nYou have no tools here: instead of calling `propose_rule`, reply only with a JSON list of {\"text\": rule, \"remark_ids\": [ids]}.\n\n" + json.dumps(rows, ensure_ascii=False))
    n = wrong = 0
    for r in json.loads(re.search(r"\[[\s\S]*\]", reply)[0]):
        try:
            g, state = coding.suggest(str(r["text"]), [str(x) for x in r["remark_ids"]])
        except Exception:
            continue
        if state != "new":
            continue
        good = any(habit_of.get(x, (0, -1))[0] > 0.6 for x in r["remark_ids"])
        n, wrong = n + 1, wrong + (not good)
        update_guidance(lambda items, g=g, good=good: [setattr(x, "status", "approved" if good else "rejected") for x in items if x.id == g.id])
    found = {habit_of[e][1] for g in read_guidance() if g.status == "approved" for e in g.evidence if habit_of.get(e, (0, -1))[0] > 0.6}
    out = hooks.session_start({"cwd": "/work/app", "hook_event_name": "SessionStart"}) or {}
    return {"proposed": n, "wrong": wrong, "habits": sorted(found), "context": out.get("hookSpecificOutput", {}).get("additionalContext", "")}


def call(model: str, prompt: str) -> str:
    for _ in range(5):
        if model == "muse":
            r = subprocess.run([sys.executable, "-X", "utf8", str(OPENROUTER), "--max-tokens", "20000"], input=prompt, capture_output=True, text=True, encoding="utf-8")
        else:
            r = subprocess.run([shutil.which("claude") or "claude", "-p", "--model", model, "--tools", "", "--setting-sources", "", "--strict-mcp-config"], input=prompt, capture_output=True, text=True,
                               encoding="utf-8", cwd=tempfile.gettempdir(), env={k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"})
        if re.search(r"\[[\s\S]*\]", r.stdout or ""):
            return r.stdout
    return "[]"


def questions(person: dict, context: str, seed: int) -> tuple[str, list[str], list[int]]:
    rng, lines, right, habit = random.Random(seed), [], [], []
    for i, h in enumerate(person["habits"]):
        for q in h["later"]:
            options = q["options"][:]
            rng.shuffle(options)
            right.append("ABC"[options.index(q["right"])])
            habit.append(i)
            lines.append(f"{len(right)}. {q['situation']}\n" + "\n".join(f"   {c}. {o}" for c, o in zip("ABC", options)))
    head = "You are a coding agent working for an engineer. For each separate situation choose what this engineer would want.\n\n" + (f"{context}\n\n" if context else "")
    return head + "\n".join(lines) + f"\n\nReply only with a JSON list of {len(right)} letters in order.", right, habit


def letters(model: str, prompt: str, n: int) -> list:
    """The answers of one reply: its last JSON list of the right length. A reply without one is asked for again, at most twice; what is then missing counts as wrong."""
    for _ in range(3):
        lists = []
        for m in re.findall(r"\[[^\[\]]*\]", call(model, prompt)):
            try:
                lists.append(json.loads(m))
            except ValueError:
                pass
        if good := [x for x in lists if len(x) == n]:
            return good[-1]
    return []


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["find", "ask"])
    ap.add_argument("--set", default="hidden", choices=["dev", "hidden"])
    ap.add_argument("--model", default="haiku", help="haiku, sonnet (through Claude Code) or muse (through OpenRouter)")
    ap.add_argument("--reader", help="the model that reads the remarks (default: the same)")
    ap.add_argument("--show", action="store_true", help="also print the mistakes")
    a = ap.parse_args()
    if a.what == "find":
        r = score_messages(a.set)
        wrong, missed = r.pop("wrong"), r.pop("missed")
        print(json.dumps(r))
        if a.show:
            print("\nWRONG\n" + "\n".join(wrong) + "\n\nMISSED\n" + "\n".join(missed))
    people = json.loads((DATA / "made_up_engineers.json").read_text(encoding="utf-8"))
    learned = [learn(p, i) for i, p in enumerate(people)]
    total, wrong = sum(x["proposed"] for x in learned), sum(x["wrong"] for x in learned)
    print(f"{len(people)} engineers: {total} rules proposed, {total - wrong} from a message about a habit; {sum(len(x['habits']) for x in learned)} of {6 * len(people)} habits found")
    if a.what == "find":
        return 0
    read = []
    for i, p in enumerate(people):  # one at a time: the store is chosen by an environment variable
        learn(p, i)
        read.append(read_remarks(p, i, a.reader or a.model))
    total, wrong = sum(x["proposed"] for x in read), sum(x["wrong"] for x in read)
    print(f"after {a.reader or a.model} read the remarks: {total} more rules proposed, {total - wrong} from a message about a habit; {sum(len(x['habits']) for x in read)} of {6 * len(people)} habits found", flush=True)
    contexts = {"nothing": [""] * len(people), "patterns": [x["context"] for x in learned], "patterns+read": [x["context"] for x in read]}
    jobs = [(arm, i, *questions(p, contexts[arm][i], i)) for arm in contexts for i, p in enumerate(people)]
    with ThreadPoolExecutor(10 if a.model == "muse" else 4) as ex:
        answers = list(ex.map(lambda j: letters(a.model, j[2], len(j[3])), jobs))
    for arm in contexts:
        ok = n = none = 0
        for (name, _, _, right, _), got in zip(jobs, answers):
            if name == arm:
                n, ok, none = n + len(right), ok + sum(str(g).strip()[:1] == r for g, r in zip(got, right)), none + (len(got) != len(right))
        print(f"{a.model:8} {arm:14} {ok} of {n} right" + (f"; {none} engineers with an incomplete answer" if none else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
