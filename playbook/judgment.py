"""The judging core: fit when-to-do-what rules from decisions, export them as text, and apply them to one situation.

Kept free of OpenCV, numpy, openai and streamlit (and of `skill.py` / `replay.py`, which import this module), so that
`pip install` of the core is enough to judge. `skill.py` and `replay.py` re-export these names for older callers.
"""

from __future__ import annotations

import re

from . import induce
from .decisions import Decision, slug
from .elicit import Answer, apply_answers
from .security import redact

ASK = "ask a human"
_COND = re.compile(r"^(?P<f>\S+) (?P<op><=|>) (?P<v>-?[\d.e+-]+)$")


THIN_SUPPORT = 5  # a rule backed by fewer decisions than this is a hint, not a habit


def build_judgment(decisions: list[Decision], answers: list[Answer] | None = None, lookahead: bool | None = None) -> dict | None:
    """What was learned about *when to do what*, from pooled decisions (see decisions.py, induce.py).

    The rules are a fitted hypothesis about one person's habits, so each carries its support, the
    value ranges seen, and the cases it could not explain. The person's own words are kept.
    """
    if len(decisions) < 6:
        return None
    answers = answers or []
    apply_answers(decisions, answers)
    tree = induce.fit(decisions, lookahead=lookahead)
    odd = induce.disagreements(decisions, lookahead=lookahead)
    used = {p for f in induce.features_used(tree) if not f.startswith(("changed_", "delta_")) for p in f.split("/")}
    names = sorted({f for d in decisions for f in d.readouts} & used)  # a value the rules ignore can drift freely
    train, test = induce.holdout_accuracy(decisions, lookahead=lookahead)
    tagged = {slug(a.fact): len({a.key, *a.also}) for a in answers if a.fact}
    return {
        "basis": {
            "decisions": len(decisions), "sessions": len({d.session for d in decisions}),
            "fits_observed_decisions": round(induce.accuracy(tree, decisions), 3),
            "accuracy_on_later_decisions": round(test, 3) if len(decisions) >= 10 else None,
            "observed_ranges": {n: [min(d.readouts[n] for d in decisions if n in d.readouts),
                                    max(d.readouts[n] for d in decisions if n in d.readouts)] for n in names},
        },
        "rules": [{"when": list(conds) or ["always"], "then": leaf.label, "support": f"{leaf.correct}/{leaf.n}",
                   "thin_evidence": leaf.n < THIN_SUPPORT} for conds, leaf in induce.leaves(tree)],
        "stated_by_person": [{"fact": a.fact, "reason": a.reason, "decisions_tagged": tagged.get(slug(a.fact), 0),
                              "asked_at": a.asked_at} for a in answers if a.fact or a.reason],
        "unexplained": [{"session": d.session, "at_s": round(d.t1, 1), "did": d.outcome, "rule_expected": guess,
                         "saw": d.readouts} for d, guess in odd],
    }


def _judgment_md(j: dict) -> list[str]:
    b = j["basis"]
    out = ["## Judgment calls", "",
           (f"When to act, learned from {b['decisions']} of this person's decisions across {b['sessions']} recording(s), "
            f"including the times they chose to do nothing. The rules below fit {b['fits_observed_decisions']:.0%} of those "
            "decisions. They are a hypothesis about one person's habits, not a policy."),
           "To apply them exactly, do not compare thresholds yourself: run `python -m playbook judge --rules skill.json "
           "--readouts '{\"name\": value, ...}'` (add `--cats` for words on screen and `--previous` for the readouts at the previous "
           "check). It returns the outcome, the rule that fired, and whether to ask a human instead.", ""]
    changed = sorted({c.split()[0] for r in j["rules"] for c in r["when"] if c.startswith("changed_")})
    if changed:
        out += ["In the rules, `changed_x` means: the value of x differs from what it was at the previous check "
                "(1 = changed, 0 = not). It is not shown on the current screen; compare with the earlier check "
                "or ask.", ""]
    words = sorted({c.split()[0] for r in j["rules"] for c in r["when"] if "=" in c.split()[0]})
    if words:
        out += [f"`label=word > 0.5` means the screen shows that word for that label (here: {', '.join(f'`{w}`' for w in words)}); "
                "`label=word <= 0.5` means it shows a different word or none.", ""]
    if any("/" in c.split()[0] for r in j["rules"] for c in r["when"]):
        out += ["`a/b` in a condition is the on-screen value of a divided by the on-screen value of b (a rate), not a label on the screen.", ""]
    stated = {slug(s["fact"]) for s in j["stated_by_person"] if s["fact"]}
    for r in j["rules"]:
        thin = " (few examples: treat as a hint)" if r["thin_evidence"] else ""
        then = "leave it alone (take no action)" if r["then"] == "none" else r["then"]
        hidden = sorted(f for f in stated if any(c.startswith(f + " ") for c in r["when"]))
        ask = f" Not visible on screen: ask whether {', '.join(hidden)} applies." if hidden else ""
        out.append(f"- If {' and '.join(f'`{c}`' for c in r['when'])}: **{then}** (seen {r['support']}){thin}.{ask}")
    out.append("")
    if j["stated_by_person"]:
        out += ["What the person said about their own reasons:", ""]
        out += [f"- {s['fact'] or 'Reason'}: \"{s['reason']}\"" for s in j["stated_by_person"]] + [""]
    ranges = ", ".join(f"{n} {lo:g}–{hi:g}" for n, (lo, hi) in b["observed_ranges"].items())
    out += ["**Ask a human first** when:", "",
            f"- a value is outside what was observed ({ranges}), or the situation involves something not listed above;",
            "- the rule that applies has few examples, or it would take an action that is hard to undo;"]
    if j["unexplained"]:
        out.append(f"- the situation resembles one of the {len(j['unexplained'])} decision(s) the rules could not explain: "
                   + "; ".join(f"{u['session']} (did {u['did']}, rules expected {u['rule_expected']})" for u in j["unexplained"][:5]))
    return out + [""]


def render_agents_md(judgment: dict | None, source: str = "recorded decisions") -> str:
    """A drop-in AGENTS.md / CLAUDE.md section for a coding agent: only the judgment, no step procedure."""
    if not judgment:
        return "# Training-run triage judgment\n\nNot enough recorded decisions yet (need about 6; 20-40 is better).\n"
    body = _judgment_md(judgment)[2:]  # drop the "## Judgment calls" heading, we write our own
    return redact("\n".join(["# Training-run triage judgment", "",
                      f"Source: {source}. Unwritten rules of when to stop, restart or leave a run alone, "
                      "inferred from observed behaviour. Read before acting on a training run; "
                      "never act on a rule below if it says to ask first.", ""] + body))


def evaluate_rules(judgment: dict, features: dict[str, float], readouts: dict[str, float]) -> dict:
    """Apply the exported rules to one situation, in order: the first that matches wins. The one place this logic lives:
    the mechanical reader below, `python -m playbook judge` and the agent arm of the H5 tests all call it.

    Returns {"outcome": a label, or "ask a human", "rule": the rule that fired (or None), "reason": why}. It asks a human
    when a value is outside the range seen (the rules were never fitted there) or no rule matches."""
    for n, (lo, hi) in judgment["basis"]["observed_ranges"].items():
        if n in readouts and not (lo <= readouts[n] <= hi):
            return {"outcome": ASK, "rule": None, "reason": f"{n} = {readouts[n]:g} is outside the range seen ({lo:g} to {hi:g})"}
    for rule in judgment["rules"]:
        ok = True
        for cond in rule["when"]:
            if cond == "always":
                continue
            m = _COND.match(cond)
            value = features.get(m["f"], float("-inf")) if m else None
            if m is None or not ((value <= float(m["v"])) if m["op"] == "<=" else (value > float(m["v"]))):
                ok = False
                break
        if ok:
            return {"outcome": rule["then"], "rule": " and ".join(rule["when"]), "reason": f"matches: {' and '.join(rule['when'])} (seen {rule['support']})"}
    return {"outcome": ASK, "rule": None, "reason": "no rule matches"}


def situation_features(judgment: dict, readouts: dict[str, float], cats: dict[str, str] | None = None, previous: dict[str, float] | None = None) -> dict[str, float]:
    """The features the rules talk about, from what is on screen now (and, for changed_x / delta_x, at the previous check):
    readouts, `label=word` as 0/1, `a/b` as the quotient. Only the features the rules mention are computed beyond the readouts."""
    feats = dict(readouts)
    for n, v in readouts.items():
        if previous and n in previous:
            feats[f"changed_{n}"], feats[f"delta_{n}"] = float(v != previous[n]), v - previous[n]
    wanted = {m["f"] for rule in judgment["rules"] for c in rule["when"] if (m := _COND.match(c))}
    for f in wanted:
        if "=" in f:
            label, word = f.split("=", 1)
            feats[f] = float((cats or {}).get(label) == word)
        elif "/" in f:
            a, b = f.split("/", 1)
            if a in readouts and readouts.get(b, 0) > 0:
                feats[f] = readouts[a] / readouts[b]
    return feats


def judge(judgment: dict, readouts: dict[str, float], cats: dict[str, str] | None = None, previous: dict[str, float] | None = None) -> dict:
    """What the exported rules say about a situation. `judgment` is the "judgment" part of a skill.json."""
    return evaluate_rules(judgment, situation_features(judgment, readouts, cats, previous), readouts)
