"""Does a small local model decide better with the engineer's judgment, and in which form? Needs Ollama running on this computer.

    python scripts/local_agent_check.py --model llama3.1:8b

A simulated engineer (scripts/usefulness.py) stops a run at 2 or more gradient spikes unless the batch size just changed. Their checks are logged and learned
with the beta's own code, then a model decides about later runs. Every arm sees the same thing: the readouts now and at the previous check.

    nothing   no knowledge of the engineer
    log       the engineer's logged checks pasted into the prompt (what you could do without this tool)
    rules     the learned rules as text
    tool      the model may call `judge`, with the description the MCP server gives it, and then decides

One engineer and one rule, all made up: a check of the handoff to a model, not of how well a real person is copied.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import usefulness as u  # noqa: E402

from playbook import learn, mcp_server, review, store  # noqa: E402
from playbook.judgment import render_agents_md  # noqa: E402

ASK = "ask a human"
OPTIONS = ["Stop run", "none", ASK]
TASK = ("You watch machine-learning training runs for an engineer. For the run below, choose what this engineer would do now: \"Stop run\", \"none\" (leave it alone), "
        "or \"ask a human\" when you cannot tell.")
NUM = {"type": "object", "additionalProperties": {"type": "number"}}
JUDGE = {"type": "function", "function": {"name": "judge", "description": mcp_server.JUDGE_DOC, "parameters": {"type": "object", "required": ["readouts"], "properties": {
    "readouts": NUM, "run": {"type": "string"}, "previous": NUM, "facts": {"type": "object"}, "first_check": {"type": "boolean"}}}}}


def chat(model: str, messages: list, **kw) -> dict:
    body = {"model": model, "messages": messages, "stream": False, "options": {"temperature": 0, "num_ctx": 12288, "num_predict": 400}, **kw}
    if model.startswith("qwen3:"):
        body["think"] = False
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        return json.load(r)["message"]


def seen(r: dict) -> dict:
    return {a: b for a, b in r.items() if a[0] != "_"}


def decide(model: str, arm: str, know: str, now: dict, before: dict | None, run: str) -> tuple[str, dict]:
    """The model's choice, and for the tool arm whether it called and what it was told."""
    info: dict = {}
    text = f"Run: {run}\nNow: {json.dumps(now)}\nPrevious check: {json.dumps(before) if before else 'none, this is the first check of the run'}"
    msgs = [{"role": "system", "content": TASK + ("\n\n" + know if know else "")}, {"role": "user", "content": text}]
    if arm == "tool":
        m = chat(model, msgs, tools=[JUDGE])
        calls = m.get("tool_calls") or []
        info["called"] = bool(calls)
        if calls:
            a = calls[0]["function"]["arguments"]
            try:
                out = mcp_server.advise(a.get("readouts"), a.get("run"), None, a.get("facts"), a.get("previous"), bool(a.get("first_check")))
                info["told"] = out["outcome"]
            except ValueError as exc:
                out = {"error": str(exc)}
                info["told"] = "error"
            info["args"] = a
            msgs += [m, {"role": "tool", "tool_name": "judge", "content": json.dumps(out)}]
    msgs.append({"role": "user", "content": "Reply as JSON: {\"choice\": ...}"})
    schema = {"type": "object", "required": ["choice"], "properties": {"choice": {"type": "string", "enum": OPTIONS}}}
    return json.loads(chat(model, msgs, format=schema)["content"])["choice"], info


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default="llama3.1:8b")
    ap.add_argument("--checks", type=int, default=100)
    ap.add_argument("--later", type=int, default=30)
    ap.add_argument("--arms", nargs="+", default=["nothing", "log", "rules", "tool"])
    ap.add_argument("--out", help="also write every answer to this JSON file")
    a = ap.parse_args()
    quiet = lambda *_: None  # noqa: E731
    habit, rng = u.spikes_unless_changed, random.Random("local-agent/0")
    keep, rows = os.environ.get("PLAYBOOK_HOME"), []
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["PLAYBOOK_HOME"] = tmp
        try:
            i, recs, log = 0, [], []
            while len(recs) < a.checks:
                for k, r in enumerate(u.make_run(rng, i)):
                    did = habit(r) if rng.random() >= u.SLIP else "none" if habit(r) != "none" else "Stop run"
                    recs.append(store.make_check(f"r{i}", seen(r), did, at=1.7e9 + i * 86400 + k * 3600))
                    log.append(f"r{i} {json.dumps(seen(r))} -> {did}")
                i += 1
            store.add_checks(recs)
            learn.learn(quiet)
            review.approve_all(quiet)
            judgment = store.read_judgment()["judgment"]
            know = {"nothing": "", "log": "What this engineer did at past checks, oldest first:\n" + "\n".join(log), "rules": render_agents_md(judgment),
                    "tool": mcp_server.INSTRUCTIONS}
            for r in judgment["rules"]:
                print("rule:", " and ".join(r["when"]), "->", r["then"], r["support"], flush=True)
            later = []
            while len(later) < a.later:
                before = None
                for r in u.make_run(rng, i):
                    later.append((f"r{i}", r, before))
                    before = seen(r)
                i += 1
            later = later[:a.later]
            rows = [{"run": run, "truth": habit(r), "judge": mcp_server.advise(seen(r), previous=before, first_check=before is None)["outcome"]} for run, r, before in later]
            for arm in a.arms:  # one arm at a time, so that Ollama can reuse the part of the prompt that stays the same
                for row, (run, r, before) in zip(rows, later):
                    row[arm], info = decide(a.model, arm, know[arm], seen(r), before, run)
                    row.update({f"{arm}_{k}": v for k, v in info.items()})
                print("done:", arm, file=sys.stderr, flush=True)
        finally:
            os.environ.pop("PLAYBOOK_HOME", None) if keep is None else os.environ.__setitem__("PLAYBOOK_HOME", keep)
    if a.out:
        Path(a.out).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    n = len(rows)
    print(f"\n{a.model}, {n} later checks, {sum(r['truth'] == 'none' for r in rows)} of them \"leave it alone\"\n\n| arm | right | asked a human | wrong stop | missed stop |\n|---|---|---|---|---|")
    for arm in [*a.arms, "judge"]:
        c = [(r[arm], r["truth"]) for r in rows]
        print(f"| {arm if arm != 'judge' else 'judge itself, no model'} | {sum(x == t for x, t in c)}/{n} | {sum(x == ASK for x, _ in c)} | {sum(x == 'Stop run' != t for x, t in c)} | {sum(x == 'none' != t for x, t in c)} |")
    if "tool" in a.arms:
        print(f"\nThe model called judge on {sum(r['tool_called'] for r in rows)} of {n}; on {sum(r.get('tool_told') == r['truth'] for r in rows)} it was told the right answer.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
