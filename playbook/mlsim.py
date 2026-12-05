"""Text-level simulation of ML engineers triaging training runs, for a fast, CPU-light check.

`dashboard.py` renders real screens and runs the recorder and OCR (minutes per run). This module
skips the pixels and generates the decisions directly, so a whole experiment runs in about a second.
It answers three questions:

  1. How much of the rule can be recovered as decisions get harder (tiers T1-T4)?
  2. What does an agent inherit from a noisy junior compared with a senior (personas)?
  3. Which decisions are tacit? (decision-level classes from knowledge.py)

Tiers (the senior's true rule; every tier's outcome is "stop" or "none"):
  T1  stop when spikes >= 2
  T2  ... unless the batch size was just changed (cross-session context)
  T3  ... unless the run is still warming up (a fact that is NOT on screen)
  T4  T2 and T3 together, and the spike readout is misread 15% of the time

Personas label the same runs. Senior: the true rule, 3% slips. Junior: ignores the exceptions and
slips 20% of the time. The scorecard fits a rule on each persona's earliest 70% of decisions and
reports (a) agreement with that persona's later decisions and (b) agreement with the senior's
true rule on those runs, which is what a coding agent would actually get right.

All data is fictional; the experts are simulated, so this shows the mechanism, not real people.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from . import induce
from .decisions import NONE, Decision, add_context
from .mlfeatures import drop_drifting
from .knowledge import classify_decision

TIERS = {"T1": "one threshold", "T2": "+ batch-size exception", "T3": "+ hidden warmup fact", "T4": "all, with misread numbers"}
PERSONAS = {"senior": 0.03, "junior": 0.20}  # slip rate: how often the label is flipped
STOP = "Stop run"


@dataclass
class Run:
    spikes: int
    batch_size: int
    loss: float
    batch_changed: bool
    warmup: bool  # true state of the run; never shown on screen
    seen_spikes: int  # what the dashboard showed (equals `spikes` unless misread)


def make_runs(n: int, tier: str, seed: int) -> list[Run]:
    rng = random.Random(f"{tier}/{seed}")
    runs, batch, loss = [], 256, 3.0
    for i in range(n):
        changed = tier in ("T2", "T4") and i > 0 and rng.random() < 0.3
        if changed:
            batch *= 2
        warm = tier in ("T3", "T4") and rng.random() < 0.25
        loss = max(0.5, loss - rng.random() * 0.1)
        spikes = rng.choices([0, 1, 2, 3], weights=[2, 2, 3, 2])[0]
        seen = max(0, spikes + rng.choice([-1, 1])) if tier == "T4" and rng.random() < 0.15 else spikes
        runs.append(Run(spikes, batch, round(loss, 2), changed, warm, seen))
    return runs


def truth(r: Run, tier: str) -> str:
    """The senior's true rule for this tier, evaluated on the run's real state."""
    exception = (tier in ("T2", "T4") and r.batch_changed) or (tier in ("T3", "T4") and r.warmup)
    return STOP if r.spikes >= 2 and not exception else NONE


def label(r: Run, tier: str, persona: str, rng: random.Random) -> str:
    base = truth(r, tier) if persona == "senior" else (STOP if r.spikes >= 2 else NONE)  # junior ignores exceptions
    if rng.random() < PERSONAS[persona]:
        return NONE if base == STOP else STOP
    return base


def decisions_for(runs: list[Run], tier: str, persona: str, seed: int) -> list[Decision]:
    rng = random.Random(f"{tier}/{persona}/{seed}/labels")
    out = [Decision(session=f"run{i:03d}", t0=0.0, t1=12.0, window="Training dashboard",
                    readouts={"spikes": float(r.seen_spikes), "batch_size": float(r.batch_size), "loss": r.loss},
                    outcome=label(r, tier, persona, rng)) for i, r in enumerate(runs)]
    add_context(out)
    return drop_drifting(out)[0]


def evaluate_cell(tier: str, persona: str, n: int = 60, seed: int = 0) -> dict:
    runs = make_runs(n, tier, seed)
    ds = decisions_for(runs, tier, persona, seed)
    cut = int(n * 0.7)
    tree = induce.fit(ds[:cut])
    test, test_runs = ds[cut:], runs[cut:]
    majority = Counter(d.outcome for d in ds[:cut]).most_common(1)[0][0]
    odd = induce.disagreements(ds)
    used = induce.features_used(tree)
    odd_ids = {x.session for x, _ in odd}
    classes = Counter(classify_decision(d, used, rule_gets_it_right=(d.session not in odd_ids)).observability for d in ds)
    tacit = sum(classify_decision(d, used, rule_gets_it_right=False).tacit_score >= 3 for d, _ in odd)
    return {
        "tier": tier, "persona": persona, "n": n,
        "agrees_with_persona": induce.accuracy(tree, test),
        "agrees_with_senior_truth": sum(induce.predict(tree, d) == truth(r, tier) for d, r in zip(test, test_runs)) / len(test),
        "majority_baseline": sum(d.outcome == majority for d in test) / len(test),
        "unexplained": len(odd), "unexplained_tacit": tacit,
        "classes": dict(sorted(classes.items())), "rules": induce.rules(tree),
    }


def evaluate(seeds: int = 3, n: int = 60) -> list[dict]:
    """Average each tier x persona cell over several seeds (seed 0's rules are kept for display)."""
    rows = []
    for tier in TIERS:
        for persona in PERSONAS:
            cells = [evaluate_cell(tier, persona, n, s) for s in range(seeds)]
            avg = {k: round(sum(c[k] for c in cells) / seeds, 3) for k in
                   ("agrees_with_persona", "agrees_with_senior_truth", "majority_baseline", "unexplained", "unexplained_tacit")}
            rows.append({**cells[0], **avg, "seeds": seeds})
    return rows


def scorecard(rows: list[dict]) -> str:
    head = f"{'tier':<5}{'what changes':<28}{'persona':<8}{'vs own':>7}{'vs truth':>9}{'majority':>9}{'unexplained':>12}"
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(f"{r['tier']:<5}{TIERS[r['tier']]:<28}{r['persona']:<8}{r['agrees_with_persona']:>7.0%}"
                     f"{r['agrees_with_senior_truth']:>9.0%}{r['majority_baseline']:>9.0%}{r['unexplained']:>12.1f}")
    lines += ["", "vs own = fitted rule vs that persona's later decisions; vs truth = vs the senior's true rule on the same runs;",
              f"unexplained = decisions per {rows[0]['n']} that the rule can't account for (these become questions for the person)."]
    return "\n".join(lines)


def agents_md(tier: str, persona: str, seed: int = 0, n: int = 60) -> str:
    """The AGENTS.md section a coding agent would inherit from this persona's decisions."""
    from .skill import build_judgment, render_agents_md

    ds = decisions_for(make_runs(n, tier, seed), tier, persona, seed)
    return render_agents_md(build_judgment(ds), source=f"{persona} engineer, {n} simulated run checks, tier {tier}")


def write_demo(out: Path, seeds: int = 3) -> str:
    out.mkdir(parents=True, exist_ok=True)
    rows = evaluate(seeds)
    card = scorecard(rows)
    t4 = {r["persona"]: r for r in rows if r["tier"] == "T4"}
    report = ["# ML run-triage simulation", "", "```", card, "```", "",
              "## Fitted rules, tier T4 (hardest), seed 0", ""]
    for p in PERSONAS:
        report += [f"**{p}**", ""] + [f"- `{x}`" for x in t4[p]["rules"]] + [""]
    report += ["## Where the tacit part sits", "",
               "Decisions the fitted rule cannot explain (T3/T4 senior) are the ones driven by something off screen, "
               "so they become questions for the person (elicit.py). Recorded playbook steps were almost all explicit; "
               "labelling tacit vs explicit at the decision level is where the signal is.", ""]
    (out / "report.md").write_text("\n".join(report), encoding="utf-8")
    for p in PERSONAS:
        (out / f"AGENTS.{p}.md").write_text(agents_md("T4", p), encoding="utf-8")
    return card
