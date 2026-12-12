"""Harder habits: how well do Claude models follow the engineer from nothing, the pasted log, the rules as text, or the `judge` tool?

    python scripts/claude_agent_check.py --models haiku sonnet --out answers.json     # needs Claude Code; uses your plan; only made-up data is sent

The engineers are the three in `usefulness.HARD`. Their checks are logged and learned, every rule is approved unread, and each model decides the same later
checks, all in one prompt. The tool arm starts the real MCP server with its own temporary store; your own store and Claude settings are not touched.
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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import usefulness as u  # noqa: E402

from playbook import learn, mcp_server, review, store  # noqa: E402
from playbook.judgment import render_agents_md  # noqa: E402

ASK = "ask a human"
ROOT = str(Path(__file__).resolve().parent.parent)


def seen(r):
    return {a: b for a, b in r.items() if a[0] != "_"}


def claude(model: str, prompt: str, folder: str, home: str | None) -> tuple[list, int]:
    cmd = [shutil.which("claude"), "-p", "--model", model, "--strict-mcp-config", "--output-format", "json"]
    if home:
        conf = Path(folder) / "mcp.json"
        conf.write_text(json.dumps({"mcpServers": {"playbook": {"command": sys.executable, "args": ["-m", "playbook", "mcp"], "env": {"PLAYBOOK_HOME": home, "PYTHONPATH": ROOT}}}}))
        cmd += ["--mcp-config", str(conf), "--allowedTools=mcp__playbook__judge"]
    done = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", cwd=folder, timeout=1500)
    d = json.loads(done.stdout)
    found = re.findall(r"\[[^\[\]]*\]", d["result"], re.S)
    return json.loads(found[-1]), d.get("num_turns", 0)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--models", nargs="+", default=["haiku", "sonnet"])
    ap.add_argument("--checks", type=int, default=100)
    ap.add_argument("--later", type=int, default=30)
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    results = []
    print("| habit | model | gets | right | asked | wrong action | missed |\n|---|---|---|---|---|---|---|", flush=True)
    for name, habit in u.HARD.items():
        rng = random.Random(f"claude/{habit.__name__}")
        actions = ["none", "Stop run"] + (["Restart", "Lower LR"] if habit is u.three_actions else [])
        with tempfile.TemporaryDirectory() as home, tempfile.TemporaryDirectory() as folder:
            os.environ["PLAYBOOK_HOME"] = home
            i, recs, log = 0, [], []
            while len(recs) < a.checks:
                for k, r in enumerate(u.make_run(rng, i)):
                    did = habit(r) if rng.random() >= u.SLIP else rng.choice([x for x in actions if x != habit(r)])
                    recs.append(store.make_check(f"r{i}", seen(r), did, facts=u.facts(habit, r), at=1.7e9 + i * 86400 + k * 3600))
                    log.append(f"r{i} {json.dumps({**seen(r), **u.facts(habit, r)})} -> {did}")
                i += 1
            store.add_checks(recs)
            learn.learn(lambda *_: None)
            review.approve_all(lambda *_: None)
            judgment = store.read_judgment()["judgment"]
            later = []
            while len(later) < a.later:
                before = None
                for r in u.make_run(rng, i):
                    later.append((f"r{i}", r, before))
                    before = seen(r)
                i += 1
            later = later[:a.later]
            truth = [habit(r) for _, r, _ in later]

            def score(model, arm, got, turns=None):
                row = {"habit": name, "model": model, "arm": arm, "right": sum(x == t for x, t in zip(got, truth)), "asked": got.count(ASK),
                       "wrong": sum(x not in (t, ASK, "none") for x, t in zip(got, truth)), "missed": sum(x == "none" != t for x, t in zip(got, truth)), "turns": turns, "answers": got, "truth": truth}
                results.append(row)
                print(f"| {name} | {model} | {arm} | {row['right']}/{len(truth)} | {row['asked']} | {row['wrong']} | {row['missed']} |", flush=True)

            score("no model", "judge alone", [mcp_server.advise(seen(r), facts=u.facts(habit, r) or None, previous=b, first_check=b is None)["outcome"] for _, r, b in later])
            cases = "\n".join(f"{n}. run {run}; now {json.dumps(seen(r))}; " + (f"the engineer says warmup is {str(r['_warmup']).lower()}; " if u.facts(habit, r) else "")
                              + (f"previous check {json.dumps(b)}" if b else "this is the run's first check") for n, (run, r, b) in enumerate(later, 1))
            know = {"nothing": "", "log": "What this engineer did at past checks, oldest first:\n" + "\n".join(log), "rules": render_agents_md(judgment),
                    "tool": mcp_server.INSTRUCTIONS + " Call the judge tool once for every case, passing `previous` or `first_check`."}
            for model in a.models:
                for arm, text in know.items():
                    prompt = (f"You watch machine-learning training runs for an engineer. For each case, choose what this engineer would do: {', '.join(json.dumps(x) for x in actions)} "
                              f"(\"none\" means leave it alone), or \"{ASK}\" when you cannot tell.\n\n{text}\n\nCases:\n{cases}\n\nDecide each case by itself."
                              + ("" if arm == "tool" else " Do not use any tools.") + f" End your reply with a JSON list of exactly {len(truth)} strings, in order.")
                    try:
                        got, turns = claude(model, prompt, folder, home if arm == "tool" else None)
                        if len(got) != len(truth):
                            raise ValueError(f"{len(got)} answers")
                        score(model, arm, got, turns)
                    except Exception as exc:
                        print(f"| {name} | {model} | {arm} | failed: {type(exc).__name__} {str(exc)[:80]} | | | |", flush=True)
            for r in judgment["rules"]:
                print("rule:", " and ".join(r["when"]), "->", r["then"], r["support"], "tested", r["tested"], file=sys.stderr, flush=True)
    if a.out:
        a.out.write_text(json.dumps(results, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
