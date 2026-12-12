"""Is the beta useful? A simulated engineer uses the real commands' code (log, learn, review, judge) and is scored only on later runs.

    python scripts/usefulness.py                 # prints the table; nothing is written to your own store

Each engineer watches runs with eight readouts that move as real ones do (loss falls, learning rate decays, step grows, the rest is noise), and
decides by a habit the tool is never told. Checks of the earliest runs are logged, rules are learned and all approved unread (so this measures the
rules, not the reviewer), then the runs after them are judged one check at a time, before the engineer's decision on each is known.

    answered     share of the later checks where `judge` gave an answer instead of asking a human
    right        share of those answers that match the habit (the decision the engineer would make without a slip)
    wrong stop   answers that would act on a run the habit leaves alone, per 100 later checks (the costly mistake)
    missed       answers "leave it alone" on a run the habit acts on, per 100 later checks
    always none  what "never do anything" would score on the same checks

The engineers are made up: this shows whether the mechanism works on checks it has not seen, not how well it copies a real person.
"""

from __future__ import annotations

import argparse
import os
import random
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playbook import learn, mcp_server, review, store  # noqa: E402

EXTRA = 0  # further columns of noise, as in a wide tracker export
SLIP = 0.04  # how often the engineer acts against their own habit


def make_run(rng: random.Random, i: int) -> list[dict]:
    """One run's checks, oldest first. `_` names are the simulator's own."""
    bs, lr, overfit = rng.choice([64, 128, 256, 512]), rng.choice([1e-4, 3e-4, 1e-3]), rng.random() < 0.35
    out, train = [], rng.uniform(2.2, 3.0)
    for k in range(rng.randint(5, 9)):
        warm = rng.random() < 0.3
        changed = k > 0 and rng.random() < 0.2
        if changed:
            bs = rng.choice([b for b in (64, 128, 256, 512) if b != bs])
        train *= rng.uniform(0.80, 0.93)
        gap = 1.02 + (0.09 * k if overfit else 0.0) + rng.uniform(0, 0.06)
        out.append({"grad_spikes": rng.choices([0, 1, 2, 3, 4], [40, 25, 15, 12, 8])[0], "batch_size": bs, "lr": lr * 0.9 ** k, "train_loss": round(train, 3),
                    "val_loss": round(train * gap, 3), "gpu_util": rng.choice([rng.randint(82, 99)] * 6 + [rng.randint(5, 35)]), "step": 500 * (k + 1),
                    "tokens_per_s": rng.randint(900, 1400), "_changed": changed, "_warmup": warm, "_coin": rng.random() < 0.35,
                    **{f"metric_{j}": round(rng.gauss(0, 1), 3) for j in range(EXTRA)}})
    return out


def spikes(r):  # one number
    return "Stop run" if r["grad_spikes"] >= 2 else "none"


def spikes_unless_changed(r):  # an exception that needs the previous check
    return "Stop run" if r["grad_spikes"] >= 2 and not r["_changed"] else "none"


def overfitting(r):  # a ratio of two falling numbers
    return "Stop run" if r["val_loss"] / r["train_loss"] >= 1.25 else "none"


def two_actions(r):  # two habits with different actions
    return "Restart" if r["gpu_util"] < 40 else "Stop run" if r["grad_spikes"] >= 3 else "none"


def warmup(r):  # the reason is not among the readouts, and the engineer never says so
    return "Stop run" if r["grad_spikes"] >= 2 and not r["_warmup"] else "none"


def no_habit(r):  # acts at random: there is nothing to learn, so it should mostly ask
    return "Stop run" if r["_coin"] else "none"


def two_reasons(r):  # two separate reasons to stop, the first with an exception
    return "Stop run" if (r["grad_spikes"] >= 3 and not r["_changed"]) or r["val_loss"] / r["train_loss"] >= 1.3 else "none"


def three_actions(r):  # an order of priority, three actions, an exception and a ratio
    if r["gpu_util"] < 40:
        return "Restart"
    if r["grad_spikes"] >= 3 and not r["_changed"]:
        return "Stop run"
    return "Lower LR" if r["val_loss"] / r["train_loss"] >= 1.25 else "none"


def stated_warmup(r):  # the reason is not on screen, and the engineer logs it as a fact
    return warmup(r)


def facts(habit, r: dict) -> dict:
    return {"warmup": r["_warmup"]} if habit is stated_warmup else {}


HARD = {"stop on 3+ spikes unless batch size changed, or on a high loss ratio": two_reasons,
        "restart, else stop (with exception), else lower the learning rate": three_actions,
        "spikes, unless warming up (logged as a fact)": stated_warmup}
HABITS = {"spikes": spikes, "spikes, unless batch size just changed": spikes_unless_changed, "val/train loss ratio": overfitting, "restart on idle GPU, stop on spikes": two_actions,
          "spikes, unless a reason not on screen": warmup, "no habit at all (acts at random)": no_habit}


def trial(habit, n: int, seed: int) -> dict:
    rng = random.Random(f"{habit.__name__}/{seed}")
    quiet = lambda *_: None  # noqa: E731
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["PLAYBOOK_HOME"] = tmp
        outcomes = ("none", "Stop run", "Restart", "Lower LR")

        def decide(r):
            right = habit(r)
            return rng.choice([o for o in {right, "none", "Stop run"} if o != right] or [right]) if rng.random() < SLIP else right

        made, i, recs = 0, 0, []
        while made < n:
            for k, r in enumerate(make_run(rng, i)):
                recs.append(store.make_check(f"r{i}", {a: b for a, b in r.items() if a[0] != "_"}, decide(r), facts=facts(habit, r), at=1.7e9 + i * 86400 + k * 3600))
                made += 1
            i += 1
        store.add_checks(recs)
        try:
            learn.learn(quiet)
        except store.UserError:
            return {"answered": 0.0, "right": None, "wrong_act": 0.0, "missed": 0.0, "none": None, "why": {}}
        review.approve_all(quiet)
        tally, why, total, none = {"ok": 0, "act": 0, "miss": 0, "ask": 0}, {}, 0, 0
        for j in range(i, i + 12):
            for k, r in enumerate(make_run(rng, j)):
                seen, truth = {a: b for a, b in r.items() if a[0] != "_"}, habit(r)
                got = mcp_server.advise(seen, run=f"r{j}", facts=facts(habit, r) or None, first_check=k == 0)
                total, none = total + 1, none + (truth == "none")
                if got["outcome"] not in outcomes:
                    tally["ask"] += 1
                    reason = "out of range" if "outside" in got["reason"] else "few examples" if "few" in got["reason"] else "fits badly" if "fits only" in got["reason"] or "may be chance" in got["reason"] else "missing" if got["missing"] else "other"
                    why[reason] = why.get(reason, 0) + 1
                else:
                    tally["ok" if got["outcome"] == truth else "miss" if got["outcome"] == "none" else "act"] += 1
                store.add_checks([store.make_check(f"r{j}", seen, decide(r), facts=facts(habit, r), at=1.7e9 + j * 86400 + k * 3600)])
        answered = total - tally["ask"]
        return {"answered": answered / total, "right": tally["ok"] / answered if answered else None, "wrong_act": 100 * tally["act"] / total, "missed": 100 * tally["miss"] / total,
                "none": none / total, "why": {k: v / total for k, v in why.items()}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--checks", type=int, nargs="+", default=[20, 40, 100, 200])
    ap.add_argument("--extra", type=int, default=0, help="further columns of pure noise, as in a wide tracker export")
    ap.add_argument("--hard", action="store_true", help="three harder habits: two reasons, three actions, a stated fact")
    a = ap.parse_args()
    global EXTRA
    habits = HARD if a.hard else HABITS
    EXTRA = a.extra
    keep = os.environ.get("PLAYBOOK_HOME")
    try:
        print("| habit | checks logged | answered | right when answered | wrong stop /100 | missed /100 | always none | why it asked |\n|---|---|---|---|---|---|---|---|")
        for name, habit in habits.items():
            for n in a.checks:
                rows = [trial(habit, n, s) for s in range(a.seeds)]
                mean = lambda k: (lambda v: sum(v) / len(v) if v else float("nan"))([r[k] for r in rows if r[k] is not None])  # noqa: E731
                why = {k: sum(r["why"].get(k, 0) for r in rows) / len(rows) for k in {k for r in rows for k in r["why"]}}
                print(f"| {name} | {n} | {mean('answered'):.0%} | {mean('right'):.0%} | {mean('wrong_act'):.1f} | {mean('missed'):.1f} | {mean('none'):.0%} | "
                      + ", ".join(f"{k} {v:.0%}" for k, v in sorted(why.items(), key=lambda t: -t[1])) + " |", flush=True)
    finally:
        os.environ.pop("PLAYBOOK_HOME", None) if keep is None else os.environ.__setitem__("PLAYBOOK_HOME", keep)
    return 0


if __name__ == "__main__":
    sys.exit(main())
