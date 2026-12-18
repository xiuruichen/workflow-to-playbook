"""The judging core: fit when-to-do-what rules from decisions, export them as text, and apply them to one situation.

Kept free of OpenCV, numpy, openai and streamlit (and of `skill.py` / `replay.py`, which import this module), so that
`pip install` of the core is enough to judge. `skill.py` and `replay.py` re-export these names for older callers.
"""

from __future__ import annotations

import math
import re
from numbers import Real

from . import induce
from .decisions import Decision, slug
from .elicit import DERIVED, Answer, apply_answers, is_readout_name
from .security import redact

ASK = "ask a human"
_COND = re.compile(r"^(?P<f>\S+) (?P<op><=|>) (?P<v>-?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)$", re.I)


THIN_SUPPORT = 5  # a rule backed by fewer decisions than this is a hint, not a habit


def _ratio_ranges(decisions: list[Decision], tree) -> dict[str, list[float]]:
    """The range seen of each quotient `a/b` the rules use. The parts keep their own ranges in `observed_ranges` (the research reader and the text for models use those);
    the strict reader checks the quotient, because the parts can drift (a loss falls) while the ratio stays where the rule was fitted."""
    out: dict[str, list[float]] = {}
    for f in sorted(f for f in induce.features_used(tree) if "/" in f):
        a, b = f.split("/", 1)
        vals = [d.readouts[a] / d.readouts[b] for d in decisions if a in d.readouts and d.readouts.get(b, 0) > 0]
        if vals:
            out[f] = [min(vals), max(vals)]
    return out


def _words_seen(decisions: list[Decision], tree) -> dict[str, list[str]]:
    """label -> every word seen for it, for the labels the rules use (`label=word`). A word outside this list is one the rules were
    never fitted on: the strict reader asks instead of treating it as "a different word"."""
    labels = {f.split("=", 1)[0] for f in induce.features_used(tree) if "=" in f}
    return {label: sorted({d.cats[label] for d in decisions if label in d.cats}) for label in sorted(labels)}


def build_judgment(decisions: list[Decision], answers: list[Answer] | None = None, lookahead: bool | None = None, *,
                   auto: "induce.Auto | None" = None, held_out: float | None = None, runs: int | None = None,
                   stated_facts: dict[str, int] | None = None) -> dict | None:
    """What was learned about *when to do what*, from pooled decisions (see decisions.py, induce.py).

    The rules are a fitted hypothesis about one person's habits, so each carries its support, the
    value ranges seen, and the cases it could not explain. The person's own words are kept.

    `auto` is a model already fitted with `induce.fit_auto` on these decisions (whose features are final: the caller added the
    answers' facts, so they are not applied again here); otherwise the plain tree is fitted as before. Then the unexplained cases are
    found with the same kind of model (leave-one-out), `held_out` is the accuracy on later decisions the caller measured,
    `runs` counts runs instead of sessions, and `stated_facts` ({name: decisions it was stated on}) adds facts given when logging.
    """
    if len(decisions) < 6:
        return None
    answers = answers or []
    if auto is None:
        apply_answers(decisions, answers)
        tree = induce.fit(decisions, lookahead=lookahead)
        odd = induce.disagreements(decisions, lookahead=lookahead)
        fits = induce.accuracy(tree, decisions)
        later = round(induce.holdout_accuracy(decisions, lookahead=lookahead)[1], 3) if len(decisions) >= 10 else None
    else:
        tree = auto.model
        odd = induce.disagreements_auto(decisions, auto)
        fits = auto.accuracy(decisions)
        later = None if held_out is None else round(held_out, 3)
    used = {p for f in induce.features_used(tree) if not f.startswith(("changed_", "delta_")) for p in f.split("/")}
    names = sorted({f for d in decisions for f in d.readouts} & used)  # a value the rules ignore can drift freely
    tagged: dict[str, set[str]] = {}
    for a in answers:
        if a.fact:
            tagged.setdefault(slug(a.fact), set()).update({a.key, *a.also})
    stated = [{"fact": a.fact, "reason": a.reason, "decisions_tagged": len(tagged[slug(a.fact)]) if a.fact else 0, "asked_at": a.asked_at}
              for a in answers if a.fact or a.reason]
    stated += [{"fact": f, "reason": "stated when the check was logged", "decisions_tagged": n, "asked_at": None}
               for f, n in (stated_facts or {}).items() if f not in tagged]
    words = _words_seen(decisions, tree)
    return {
        "basis": {
            "decisions": len(decisions), "sessions": runs if runs is not None else len({d.session for d in decisions}),
            "fits_observed_decisions": round(fits, 3),
            "accuracy_on_later_decisions": later,
            "observed_ranges": {n: [min(d.readouts[n] for d in decisions if n in d.readouts),
                                    max(d.readouts[n] for d in decisions if n in d.readouts)] for n in names},
            "feature_ranges": _ratio_ranges(decisions, tree),  # separate from observed_ranges, which the text for models and the research reader list as on-screen values
            "readouts_seen": sorted({n for d in decisions for n in d.readouts}),  # names the engineer logs, even those no rule uses (a drifting loss), so they are not reported as unrecognised
            **({"words_seen": words} if words else {}),
        },
        "rules": [{"when": list(conds) or ["always"], "then": leaf.label, "support": f"{leaf.correct}/{leaf.n}",
                   "thin_evidence": leaf.n < THIN_SUPPORT} for conds, leaf in induce.leaves(tree)],
        "stated_by_person": stated,
        "unexplained": [{"session": d.session, "at_s": round(d.t1, 1), "did": d.outcome, "rule_expected": guess,
                         "saw": d.readouts} for d, guess in odd],
    }


def _judgment_md(j: dict, how: str | None = None, unit: str = "recording(s)") -> list[str]:
    """The judgment section as Markdown lines. With the defaults the text is exactly what the research runs gave to models; `how` replaces the
    sentence that says how to apply the rules, and `unit` what the sessions were (the engineer beta says runs, not recordings)."""
    b = j["basis"]
    out = ["## Judgment calls", "",
           (f"When to act, learned from {b['decisions']} of this person's decisions across {b['sessions']} {unit}, "
            f"including the times they chose to do nothing. The rules below fit {b['fits_observed_decisions']:.0%} of those "
            "decisions. They are a hypothesis about one person's habits, not a policy."),
           how or ("To apply them exactly, do not compare thresholds yourself: run `python -m playbook judge --rules skill.json "
                   "--readouts '{\"name\": value, ...}'` (add `--cats` for words on screen and `--previous` for the readouts at the previous "
                   "check). It returns the outcome, the rule that fired, and whether to ask a human instead."), ""]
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
            if m and m["f"].startswith("chart_") and m["f"] not in features:  # unknown is not "small": never guess from it
                return {"outcome": ASK, "rule": None, "reason": f"{m['f']} comes from a chart and was not given"}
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


class InputError(ValueError):
    """The caller passed something that is not a readout, word or fact (a string where a number belongs, say). A plain message, not a guess."""


POLICIES = ("strict", "research")
MIN_FIT = 0.8  # a rule that explained fewer of its own examples than this is not trusted to act alone


def _numbers(what: str, given, *, flags: bool = False) -> dict[str, float]:
    """{slug(name): number}. Strings, null, NaN, infinity and (unless `flags`) booleans are refused: `"3"` or `true` read as a readout would be a guess."""
    if given is None:
        return {}
    if not isinstance(given, dict):
        raise InputError(f"{what} must be a JSON object of names to numbers, not {type(given).__name__}")
    out: dict[str, float] = {}
    for name, v in given.items():
        ok = isinstance(v, Real) and math.isfinite(v) and (flags or not isinstance(v, bool))
        if flags and not isinstance(v, bool):
            ok = ok and v in (0, 1)
        if not ok:
            raise InputError(f"{what}: {name!r} must be {'true, false, 0 or 1' if flags else 'a finite number'}, not {v!r}")
        key = slug(str(name))
        if key in out and out[key] != float(v):
            raise InputError(f"{what}: {name!r} is given twice with different values")
        out[key] = float(v)
    return out


def _words(given) -> dict[str, str]:
    if given is None:
        return {}
    if not isinstance(given, dict):
        raise InputError(f"screen_words must be a JSON object of labels to words, not {type(given).__name__}")
    bad = {k: v for k, v in given.items() if not isinstance(v, str) or not v.strip()}
    if bad:
        raise InputError(f"screen_words: {next(iter(bad))!r} must be a non-empty word, not {next(iter(bad.values()))!r}")
    return {slug(str(k)): v.strip().lower() for k, v in given.items()}


def holds_up(rule: dict) -> bool:
    """False if the rule was tested on checks left out of the fit and was right on fewer than MIN_FIT of them. An edited rule is the engineer's own
    statement, so the test of the fitted one does not apply; a file written before v0.2.0b2 has no test and is not judged by it."""
    m = re.match(r"^(\d+)/(\d+)$", str(rule.get("tested", "")))
    return bool(rule.get("edited")) or m is None or int(m[2]) == 0 or int(m[1]) / int(m[2]) >= MIN_FIT


def beats_guessing(judgment: dict) -> bool:
    """False if, on the later checks kept aside, the rules did worse than always giving the most common answer."""
    b = judgment.get("basis", {})
    base, got = b.get("always_most_common_on_later"), b.get("accuracy_on_later_decisions")
    return base is None or got is None or got >= base - 1e-3  # `got` is stored rounded


def _answer(outcome: str, reason: str, *, suggested=None, rule=None, missing=(), unrecognised=(), reviewed=None) -> dict:
    return {"outcome": outcome, "suggested": suggested, "rule": rule, "reason": reason, "missing": list(dict.fromkeys(missing)),
            "unrecognised": list(unrecognised), "reviewed": reviewed}


def _feature(f: str, readouts, previous, cats, facts, fact_names, first_check) -> tuple[float | None, list[str]]:
    """The value of one feature a rule talks about, or (None, what is needed to know it). Never a stand-in value."""
    if f.startswith(("changed_", "delta_")):
        kind, x = f.split("_", 1)
        if first_check:
            # Nothing came before, which is how learn saw the first check of a run (it zeroes the readouts the check has); a readout that is not given has no such feature.
            return (0.0, []) if x in readouts else (None, [f"readout {x}"])
        need = [f"readout {x}"] * (x not in readouts) + [f"previous value of {x}"] * (x not in previous)
        if need:
            return None, need
        return (float(readouts[x] != previous[x]) if kind == "changed" else readouts[x] - previous[x]), []
    if "=" in f:
        label, word = f.split("=", 1)
        return (float(cats[label] == word), []) if label in cats else (None, [f"word shown for {label}"])
    if "/" in f:
        a, b = f.split("/", 1)
        need = [f"readout {n}" for n in (a, b) if n not in readouts]
        if need:
            return None, need
        if readouts[b] <= 0:
            return None, [f"readout {b} above zero (it is {readouts[b]:g}, so {f} is undefined)"]
        return readouts[a] / readouts[b], []
    if f in facts:
        return facts[f], []
    if f in readouts:
        return readouts[f], []
    return None, [f"fact {f} (true or false)" if f in fact_names else f"readout {f}"]


def _out_of_range(judgment: dict, rules_feats: list[str], readouts: dict[str, float]) -> str | None:
    """The first feature a rule uses whose value lies outside the range the rules were fitted on. A quotient is checked as a quotient when its
    range was recorded; an older export only has ranges for the parts, so those are checked instead."""
    basis = judgment.get("basis", {})
    ranges = basis.get("observed_ranges", {}) | basis.get("feature_ranges", {})
    for f in rules_feats:
        if f.startswith(("changed_", "delta_")):
            checks = {f.split("_", 1)[1]: None}
        elif "=" in f:
            continue
        elif "/" in f:
            a, b = f.split("/", 1)
            if f in ranges:
                checks = {f: readouts[a] / readouts[b] if a in readouts and readouts.get(b, 0) > 0 else None}
            else:
                checks = {a: None, b: None}
        else:
            checks = {f: None}
        for name, value in checks.items():
            value = readouts.get(name) if value is None else value
            if name in ranges and value is not None:
                lo, hi = ranges[name]
                if not lo <= value <= hi:
                    return f"{name} = {value:g} is outside the range seen ({lo:g} to {hi:g})"
    return None


def _names_in(feature: str) -> set[str]:
    """The on-screen names, labels and facts a feature is built from: `a/b` -> a, b; `changed_x` -> x; `label=word` -> label."""
    if feature.startswith(("changed_", "delta_")):
        return {feature.split("_", 1)[1]}
    return set(feature.split("/")) if "/" in feature else {feature.split("=", 1)[0]}


def _one_meaning(judgment: dict, used: list[str], readouts: dict, facts: dict, fact_names: set[str]) -> None:
    """Refuse a fact that is really a readout, and a number that is really a fact. `facts={"spikes": true}` would otherwise be read as spikes = 1 and
    could get a confident answer although no number was given."""
    numbers = set(judgment.get("basis", {}).get("readouts_seen", [])) | set(judgment.get("basis", {}).get("observed_ranges", {}))
    for f in used:
        if f.startswith(DERIVED) or "/" in f:
            numbers |= _names_in(f)
    numbers -= {n for n in numbers if "/" in n}
    if wrong := sorted(f for f in facts if is_readout_name(f, numbers)):
        raise InputError(f"{', '.join(wrong)} is a readout (a number on screen), not a fact. Pass its value in the readouts; if you cannot see it, leave it out")
    if wrong := sorted(n for n in readouts if n in fact_names and n not in numbers):
        raise InputError(f"{', '.join(wrong)} is a fact the engineer states (true or false), not a readout. Pass it in facts; if nobody told you, leave it out")


def _judge_strict(judgment: dict, readouts, cats, previous, facts, first_check: bool) -> dict:
    raw = [r for r in (readouts, previous, cats, facts) if isinstance(r, dict)]
    readouts, previous = _numbers("readouts", readouts), _numbers("previous readouts", previous)
    facts, cats = _numbers("facts", facts, flags=True), _words(cats)
    if clash := sorted(set(facts) & set(readouts)):
        raise InputError(f"{', '.join(clash)} is given both as a readout and as a fact; a fact would replace the number on screen. Pass the readout, or give the fact another name")
    rules = judgment.get("rules", [])
    parsed = [[(c, _COND.match(c)) for c in r["when"] if c != "always"] for r in rules]
    used = list(dict.fromkeys(m["f"] for conds in parsed for _, m in conds if m))
    fact_names = {slug(s["fact"]) for s in judgment.get("stated_by_person", []) if s.get("fact")}
    known = fact_names | set(judgment.get("basis", {}).get("readouts_seen", [])) | {p for n in judgment.get("basis", {}).get("observed_ranges", {}) for p in n.split("/")}
    for f in used:
        known |= _names_in(f)
    _one_meaning(judgment, used, readouts, facts, fact_names)
    unrecognised = list(dict.fromkeys(str(k) for r in raw for k in r if slug(str(k)) not in known))
    if (far := _out_of_range(judgment, used, readouts)):
        return _answer(ASK, far, unrecognised=unrecognised)
    seen = judgment.get("basis", {}).get("words_seen", {})  # absent in older exports: nothing to check against
    for f in used:
        label = f.split("=", 1)[0]
        if "=" in f and label in cats and label in seen and cats[label] not in seen[label]:
            return _answer(ASK, f"{label} shows '{cats[label]}', a word the rules were never fitted on (seen: {', '.join(seen[label])})", unrecognised=unrecognised)
    for rule, conds in zip(rules, parsed):
        text = " and ".join(rule["when"])
        unknown: list[str] = []
        fires = True
        for cond, m in conds:
            if m is None:
                unknown.append(f"a condition this version cannot read: {cond}")
                continue
            value, need = _feature(m["f"], readouts, previous, cats, facts, fact_names, first_check)
            if value is None:
                unknown += need
            elif not ((value <= float(m["v"])) if m["op"] == "<=" else (value > float(m["v"]))):
                fires = False
                break
        if not fires:
            continue  # one false condition settles it, whatever else is unknown
        if unknown:
            return _answer(ASK, f"cannot tell whether `{text}` applies: it needs {', '.join(unknown)}", rule=text, missing=unknown, unrecognised=unrecognised)
        status = rule.get("status")
        why = []
        if status is not None and status != "approved":
            why.append(f"the rule is {status}: only a rule the person approved may drive an answer")
        support = re.match(r"^(\d+)/(\d+)$", str(rule.get("support", "")))
        correct, n = (int(support[1]), int(support[2])) if support else (0, 0)
        if rule.get("thin_evidence", n < THIN_SUPPORT):
            why.append(f"few examples behind it (seen {rule.get('support')})")
        elif n and correct / n < MIN_FIT:
            why.append(f"it fits only {correct}/{n} of its own examples")
        elif not holds_up(rule):
            why.append(f"it was right on only {rule['tested']} checks it had not seen, so it may be chance")
        elif not rule.get("edited") and not beats_guessing(judgment):
            why.append("on later checks these rules did worse than always giving the most common answer, so they may be chance")
        if why:
            return _answer(ASK, f"`{text}` applies, but " + "; ".join(why), suggested=rule["then"], rule=text, unrecognised=unrecognised, reviewed=status == "approved")
        note = "" if status is not None else " (from an export with no review status: unreviewed)"
        return _answer(rule["then"], f"matches: {text} (seen {rule['support']}){note}", rule=text, unrecognised=unrecognised, reviewed=status == "approved")
    return _answer(ASK, "no rule matches", unrecognised=unrecognised)


def judge(judgment: dict, readouts: dict[str, float], cats: dict[str, str] | None = None, previous: dict[str, float] | None = None, *,
          facts: dict[str, bool] | None = None, first_check: bool = False, policy: str = "strict") -> dict:
    """What the exported rules say about a situation. `judgment` is the "judgment" part of a skill.json.

    `policy="strict"` (the default, for anything that acts on the answer): every condition is true, false or unknown. A rule with a false
    condition is skipped; a rule whose conditions are all true fires; any other rule is unknown, and the search stops there with "ask a human"
    and `missing` saying what to supply (a readout, the previous value of a readout, a stated fact, a word). It never skips an unknown rule,
    which would fall through to a later rule and answer confidently on missing data. A rule that fires is answered only if it is approved
    (a rule with no `status` at all comes from an old export and is applied, with "reviewed": False), has at least THIN_SUPPORT examples,
    fits 80% of them and predicts 80% of them when they are left out of the fit (`tested`); otherwise the answer is "ask a human" with the rule's action as `suggested`. Names are normalised (`Spikes` is `spikes`),
    names that match nothing are returned in `unrecognised`. `facts` are things a person stated that the screen does not show (a fact not
    given is unknown, not false). `first_check=True` means no check came before: changed_x and delta_x are 0. Input of the wrong type raises
    InputError. Returns outcome, suggested, rule, reason, missing, unrecognised, reviewed.

    `policy="research"` is the convention fitting uses (a missing value is minus infinity, so a `<=` always matches) and the one the published
    numbers were produced with; it returns only outcome, rule and reason and ignores `facts` and `first_check`."""
    if policy not in POLICIES:
        raise InputError(f"policy must be one of {', '.join(POLICIES)}, not {policy!r}")
    if policy == "research":
        return evaluate_rules(judgment, situation_features(judgment, readouts, cats, previous), readouts)
    return _judge_strict(judgment, readouts, cats, previous, facts, first_check)
