"""Learn when to do what from the stored checks, without a recording or a vision model.

The pipeline, in order:

1. Take the checks that may teach: yours and imported ones. A check an agent reported (`agent-reported`) is left out until you confirm it in
   `review`, so the rules never learn from an agent's own actions.
2. Turn each check into a `Decision` and add its context **per run**: `changed_x` / `delta_x` compare with the *previous check of the same run*
   (the same definition `judge` uses). The first check of a run has `changed_x = delta_x = 0`, which is what `judge(first_check=True)` assumes.
   If a readout is missing from this check or the previous one, its changed/delta feature is absent; the fit then reads an absent feature as
   minus infinity (the convention of `induce.py`), while `judge` calls it unknown and asks. A fact you did not state on a check counts as 0
   when fitting, and stays unknown when judging.
3. Measure drift **within runs** (loss falls inside a run; pooling all checks in one list hides that) and drop the raw value of a drifting readout,
   keeping its `changed_x` flag. When scoring, drift is measured on the earliest 70% only, so the held-out 30% never decides which features are used.
4. Fit with `induce.fit_auto` (the plain tree, or ratio features / a rule list if cross-validation says they are clearly better).
   Every feature a rule uses is one `judge` can compute: a readout, `changed_x`, `delta_x`, `label=word`, `a/b`, or a stated fact.
5. Write `judgment.json` (schema version, rule version, review status per rule), keeping the previous version. Reviews are re-applied only to rules
   whose text and outcome are unchanged; a rule that changed goes back to unreviewed.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import replace
from datetime import datetime

from . import elicit, induce, mlfeatures, store
from .decisions import NONE, Decision, _recurring_categories, slug
from .judgment import _COND, THIN_SUPPORT, _names_in, beats_guessing, build_judgment, holds_up

MIN_DECISIONS = 6
THIN_DECISIONS = 40
# What `learn` chooses from: `induce.AUTO_MENU` without the two lookahead trees. With eight readouts, 70 checks and a person who sometimes slips, they took
# about a minute; without them the rules answer later runs just as well (scripts/usefulness.py). The published runs use the full menu.
MENU = tuple(m for m in induce.AUTO_MENU if m[1] != "lookahead")
COMPOUND_DECISIONS = 100
TRAIN_FRACTION = 0.7
SCHEMA_VERSION = 1


class LearnError(store.UserError):
    pass


def run_of(d: Decision) -> str:
    return d.session.split("/", 1)[0]


def usable(check: dict) -> bool:
    """Agent-reported checks teach nothing until the engineer confirms them."""
    return check.get("source") != "agent-reported" or bool(check.get("confirmed"))


def unusable_facts(checks: list[dict], answers: list[elicit.Answer] | None = None) -> dict[str, str]:
    """Facts that cannot be used because their name already means a readout (or its change), with where each was said. Using one would replace the
    number on every check, so the rules about that number would silently be about the fact. `log` and `review` refuse such names; v0.2.0b1 stored them."""
    readouts = {n for c in checks for n in c["readouts"]}
    out: dict[str, str] = {}
    for c in checks:
        for f in c.get("facts", {}):
            if elicit.is_readout_name(f, readouts):
                out.setdefault(slug(f), f"check {c['id']} of run {c['run']}")
    for a in answers or []:
        if a.fact and elicit.is_readout_name(a.fact, readouts):
            out.setdefault(slug(a.fact), f"your answer about {a.session}")
    return out


def to_decisions(checks: list[dict], answers: list[elicit.Answer] | None = None) -> list[Decision]:
    """Decisions in time order (ties in file order) with context per run, words, facts and answers as features."""
    unusable = unusable_facts(checks, answers)
    answers = [a for a in answers or [] if a.fact and slug(a.fact) and slug(a.fact) not in unusable]
    order = sorted(range(len(checks)), key=lambda i: (checks[i]["time"], i))
    decisions = [Decision(session=f"{checks[i]['run']}/{checks[i]['id']}", t0=0.0, t1=0.0, window=store.when_text(checks[i]["time"]), readouts=dict(checks[i]["readouts"]),
                          outcome=checks[i]["outcome"], cats=dict(checks[i].get("words", {}))) for i in order]
    kept = _recurring_categories(decisions)
    previous: dict[str, dict[str, float]] = {}  # run -> readouts at that run's previous check
    for d in decisions:
        feats = dict(d.readouts)
        for label, word in d.cats.items():
            if label in kept:
                feats.update({f"{label}={w}": float(w == word) for w in kept[label]})
        run = run_of(d)
        before = previous.get(run)
        for name, value in d.readouts.items():
            if before is None:
                feats[f"changed_{name}"] = feats[f"delta_{name}"] = 0.0  # the first check of a run: nothing came before
            elif name in before:
                feats[f"changed_{name}"], feats[f"delta_{name}"] = float(value != before[name]), value - before[name]
        previous[run] = d.readouts
        d.features = feats
    by_id = {c["id"]: c for c in checks}
    names = sorted(({slug(f) for c in checks for f in c.get("facts", {})} | {slug(a.fact) for a in answers}) - set(unusable))
    for d in decisions:
        said = {slug(f): v for f, v in by_id[d.session.split("/", 1)[1]].get("facts", {}).items()}
        for name in names:
            d.features[name] = 1.0 if said.get(name) else 0.0  # not stated: 0 for fitting (judge treats it as unknown)
    return elicit.apply_answers(decisions, answers)


def _copies(ds: list[Decision]) -> list[Decision]:
    return [replace(d, features=dict(d.features)) for d in ds]


def _drop(ds: list[Decision], names: set[str]) -> None:
    for d in ds:
        for n in names:
            d.features.pop(n, None)
            d.features.pop(f"delta_{n}", None)


def prepare(decisions: list[Decision]) -> tuple[list[Decision], set[str]]:
    """Copies with drifting readouts dropped, drift measured within runs on these decisions only."""
    ds = _copies(decisions)
    names = mlfeatures.drifting(ds, run_of)
    _drop(ds, names)
    return ds, names


def held_out_accuracy(decisions: list[Decision]) -> float | None:
    """Fit on the earliest 70% (drift measured on those only), score on the rest. None with under ten decisions."""
    if len(decisions) < 10:
        return None
    cut = max(1, int(len(decisions) * TRAIN_FRACTION))
    train, names = prepare(decisions[:cut])
    test = _copies(decisions[cut:])
    _drop(test, names)
    return induce.fit_auto(train, menu=MENU).accuracy(test)


def majority_accuracy(decisions: list[Decision]) -> float | None:
    """What always giving the most common outcome of the earliest 70% scores on the rest: rules that do not beat it have found nothing."""
    if len(decisions) < 10:
        return None
    cut = max(1, int(len(decisions) * TRAIN_FRACTION))
    common = Counter(d.outcome for d in decisions[:cut]).most_common(1)[0][0]
    return sum(d.outcome == common for d in decisions[cut:]) / (len(decisions) - cut)


def _record_tested(judgment: dict, decisions: list[Decision]) -> None:
    """Per rule, `tested`: of the checks it decides, how many have its outcome and are also predicted right by the same kind of fit when left out of it. A rule's support is counted on
    the checks it was fitted to, and enough readouts can fit any noise; this count cannot be flattered that way, so `judge` relies on it."""
    missed = {u["session"] for u in judgment["unexplained"]}
    left = list(decisions)
    for rule in judgment["rules"]:
        fired = [d for d in left if matches(rule["when"], d)]
        gone = {id(d) for d in fired}
        left = [d for d in left if id(d) not in gone]
        right = sum(d.outcome == rule["then"] and d.session not in missed for d in fired)
        rule["tested"] = f"{right}/{len(fired)}"


def rule_key(when: list[str], then: str) -> str:
    return f"{' and '.join(when)} -> {then}"


def matches(when: list[str], d: Decision) -> bool:
    for cond in when:
        if cond == "always":
            continue
        m = _COND.match(cond)
        if m is None:
            return False
        v = d.features.get(m["f"], float("-inf"))
        if not ((v <= float(m["v"])) if m["op"] == "<=" else (v > float(m["v"]))):
            return False
    return True


def known_names(judgment: dict) -> list[str]:
    """The names a rule may talk about: readouts logged, word labels, stated facts. Empty for an old export that does not record them."""
    b = judgment.get("basis", {})
    if "readouts_seen" not in b:
        return []
    return sorted(set(b["readouts_seen"]) | set(b.get("words_seen", {})) | {slug(s["fact"]) for s in judgment.get("stated_by_person", []) if s.get("fact")})


def check_conditions(conds: list[str], known: list[str] | None = None) -> list[str]:
    """Validate edited conditions (the grammar judge reads): `feature <= number`, `feature > number`, or `always`. Returns them cleaned.
    With `known`, a name that was never logged is refused: judge would ask about it forever."""
    out = []
    for c in conds:
        c = re.sub(r"\s+", " ", c.strip())
        m = _COND.match(c)
        if c != "always" and not m:
            raise LearnError(f"{c!r} is not a condition I can read. Write feature <= number or feature > number, for example spikes > 1.5.")
        if m and not math.isfinite(float(m["v"])):
            raise LearnError(f"{c!r}: the number is too large to use. Write a number such as 1.5.")
        if m and known:
            bad = sorted(n for n in _names_in(m["f"]) if n not in known)
            if bad:
                raise LearnError(f"I have never seen {', '.join(bad)} in your checks. Names I know: {', '.join(known)} (also changed_<name>, delta_<name>, <a>/<b>).")
        out.append(c)
    if not out:
        raise LearnError("A rule needs at least one condition (or 'always').")
    return out


def apply_reviews(judgment: dict, reviews: dict, decisions: list[Decision]) -> None:
    """Set each rule's status and edits from `reviews` (keyed by the original fitted rule text and outcome). An edited rule keeps its original key,
    and its support is counted again on the stored decisions, because the fitted support belongs to the old thresholds."""
    # A tree leaf means the same whatever the other leaves are. A rule in a list (and any `always`) means "when the rules above did not apply", so its key
    # holds the rules above it: an approved `always -> none` must not stay approved once the stop rule above it is gone.
    ordered = "rulelist" in judgment.get("basis", {}).get("fitted_with", "")
    above: list[str] = []
    for rule in judgment["rules"]:
        rule.setdefault("fitted_when", list(rule["when"]))
        base = rule_key(rule["fitted_when"], rule["then"])
        rule["key"] = f"after [{'; '.join(above)}]: {base}" if above and (ordered or rule["fitted_when"] == ["always"]) else base
        above.append(base)
    for rule in judgment["rules"]:
        rule["when"] = list(rule["fitted_when"])
        rev = reviews.get(rule["key"])
        if rev is not None:
            try:
                if not isinstance(rev, dict) or rev.get("status") not in ("approved", "rejected", "unreviewed"):
                    raise LearnError("it has no valid status")
                if rev.get("when"):
                    rev = {**rev, "when": check_conditions(rev["when"])}
            except (LearnError, TypeError, AttributeError) as exc:
                raise LearnError(f"The saved review of the rule {rule['key']!r} in reviews.json is not valid ({exc}). Fix or delete that entry in "
                                 f"{store.reviews_path()}; nothing was changed.") from None
        rule["status"] = rev["status"] if rev else "unreviewed"
        if rev and rev.get("when") and rev["when"] != rule["fitted_when"]:
            rule["when"], rule["edited"] = list(rev["when"]), True
        else:
            rule.pop("edited", None)
    left = list(decisions)
    for rule in judgment["rules"]:
        fired = [d for d in left if matches(rule["when"], d)]
        gone = {id(d) for d in fired}
        left = [d for d in left if id(d) not in gone]
        if rule.get("edited"):
            ok = sum(d.outcome == rule["then"] for d in fired)
            rule["support"], rule["thin_evidence"] = f"{ok}/{len(fired)}", len(fired) < THIN_SUPPORT
    _record_ranges(judgment, decisions)


def _record_ranges(judgment: dict, decisions: list[Decision]) -> None:
    """An edited rule may use a readout or ratio no fitted rule used, which has no recorded range, so `judge` would never ask about a value far outside what
    was seen. Record the range of every feature an edited rule uses, from the stored checks."""
    basis = judgment.get("basis")
    if basis is None:
        return
    seen, ratios = basis.setdefault("observed_ranges", {}), basis.setdefault("feature_ranges", {})
    for rule in judgment["rules"]:
        if not rule.get("edited"):
            continue
        for c in rule["when"]:
            m = _COND.match(c)
            if not m:
                continue
            f = m["f"]
            if "/" in f and not f.startswith(("changed_", "delta_")):
                a, b = f.split("/", 1)
                vals = [d.readouts[a] / d.readouts[b] for d in decisions if a in d.readouts and d.readouts.get(b, 0) > 0]
                if vals and f not in ratios:
                    ratios[f] = [min(vals), max(vals)]
            else:
                for n in _names_in(f):
                    vals = [d.readouts[n] for d in decisions if n in d.readouts]
                    if vals and n not in seen:
                        seen[n] = [min(vals), max(vals)]


def build(checks: list[dict], answers: list[elicit.Answer]) -> tuple[dict, list[Decision], dict]:
    """(judgment dict, all the decisions with every feature a rule may use, notes). Raises LearnError when there is not enough to learn from."""
    decisions = to_decisions(checks, answers)
    if len(decisions) < MIN_DECISIONS:
        raise LearnError(f"Only {len(decisions)} usable checks so far; I need at least {MIN_DECISIONS} to find anything, and 20 to 40 or more to trust it. "
                         "Log more with `playbook log`, or bring past ones in with `playbook ingest`.")
    if len({d.outcome for d in decisions}) < 2:
        raise LearnError(f"Every check so far has the same outcome ({decisions[0].outcome}), so there is nothing to tell apart. "
                         "Add checks where you did something different, including times you looked and left the run alone.")
    held = held_out_accuracy(decisions)
    fitted, dropped = prepare(decisions)
    auto = induce.fit_auto(fitted, menu=MENU)
    unusable = unusable_facts(checks, answers)
    answers = [replace(a, fact=None) if a.fact and (not slug(a.fact) or slug(a.fact) in unusable) else a for a in answers]  # the words are kept, the name is not a fact
    stated = {f: sum(bool(c.get("facts", {}).get(f)) for c in checks) for f in sorted({slug(k) for c in checks for k in c.get("facts", {})}) if f not in unusable}
    judgment = build_judgment(fitted, answers, auto=auto, held_out=held, runs=len({run_of(d) for d in fitted}), stated_facts=stated)
    _record_tested(judgment, auto.prepare(decisions))
    judgment["basis"]["always_most_common_on_later"] = majority_accuracy(decisions)
    judgment["basis"]["dropped_drifting"] = sorted(dropped)
    judgment["basis"]["fitted_with"] = auto.choice
    judgment["basis"]["includes_sample"] = any(store.is_sample(c) for c in checks)  # simulated checks from `playbook sample` are in these rules
    return judgment, auto.prepare(decisions), {"auto": auto, "held_out": held, "dropped": dropped, "unusable": unusable}


def learn(say=print) -> dict:
    """Read the store, fit, write judgment.json, and say what was found. Returns {"judgment": the file's content, "notes": ...}."""
    checks = store.read_checks()
    teach = [c for c in checks if usable(c)]
    waiting = len(checks) - len(teach)
    answers = store.read_answers()
    judgment, fitted, notes = build(teach, answers)
    previous = store.read_judgment()
    reviews = store.read_reviews()
    apply_reviews(judgment, reviews, fitted)
    n = len(fitted)
    out = {"schema_version": SCHEMA_VERSION, "rule_version": (previous or {}).get("rule_version", 0) + 1,
           "learned_at": datetime.now().isoformat(timespec="seconds"), "judgment": judgment}
    store.write_judgment(out)
    b = judgment["basis"]
    say(f"Learned from {n} checks in {b['sessions']} run(s)" + (f" ({waiting} agent-reported check(s) left out until you confirm them in `review`)." if waiting else "."))
    if n < THIN_DECISIONS:
        say(f"That is thin: under {THIN_DECISIONS} checks fit simple rules at best, and rules that combine several conditions need about {COMPOUND_DECISIONS}.")
    if b["includes_sample"]:
        say("Note: these rules were learned from SIMULATED sample checks" + (" mixed with your own" if any(not store.is_sample(c) for c in teach) else "")
            + ". To learn only from your own, run: playbook data --delete-sample, then playbook learn.")
    say(f"Fitted with {b['fitted_with']}. Fits {b['fits_observed_decisions']:.0%} of your checks"
        + (f"; on the latest 30% it had not seen: {b['accuracy_on_later_decisions']:.0%}." if b["accuracy_on_later_decisions"] is not None else "."))
    base = b["always_most_common_on_later"]
    if not beats_guessing(judgment):
        say(f"Warning: always giving your most common answer would get {base:.0%} of those, so these rules have not shown that they predict you, and `judge` "
            "will ask instead of answering. Log more checks, and log the numbers you really look at (a few that matter, not every metric).")
    if notes["dropped"]:
        say(f"Ignored values that only drift within a run (their change since the previous check can still count): {', '.join(sorted(notes['dropped']))}.")
    for name, where in notes["unusable"].items():
        say(f"The fact {name!r} ({where}) was not used: that is already the name of a value you log, so it would have replaced the number. State it again under another name.")
    say("Rules (nothing drives an answer until you approve it with `playbook review`):")
    for i, r in enumerate(judgment["rules"], 1):
        tested = r.get("tested")
        thin = "  [few examples]" if r["thin_evidence"] else "" if holds_up(r) else f"  [weak: right on only {tested} checks it had not seen, so judge will ask]"
        say(f"  {i}. if {' and '.join(r['when'])}: {'leave it alone' if r['then'] == NONE else r['then']}  (seen {r['support']}, {r['status']}){thin}")
    if judgment["unexplained"]:
        say(f"{len(judgment['unexplained'])} of your checks no rule explains; `playbook review` asks about them.")
    return out
