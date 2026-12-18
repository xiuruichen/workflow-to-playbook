"""Ask the person about the decisions a fitted rule cannot explain.

A rule fitted to pooled decisions (induce.py) is a hypothesis. Where the person's choice
disagrees with it, either the rule is wrong or the person used something the screen did not
show. Each such decision becomes a question: what you did, what the rule expected, and how
this screen differs from the most similar ones where you did what the rule expected. The
person answers in their own words and may name a *fact* ("warmup phase", "ran out of budget")
and say which other decisions it also held for. A named fact becomes a new feature (1 for the
decisions it was tagged on, 0 for the rest), and the rule is fitted again. The answer is kept
with its provenance, so a stated rule can be traced to the case that prompted it.

This is the externalization step of Nonaka and Takeuchi (1995): tacit knowledge becomes
explicit by being articulated against concrete cases. Eliciting tacit knowledge with
targeted questions, and adding the answers to the event record, follows the direction of
Brennig (2025) and Zuin et al. (2025), who use LLM interviewers; the questions here are
generated deterministically so they cost nothing and can be audited. See docs/references.bib.
"""

from __future__ import annotations

import json
import statistics
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path

from . import induce
from .decisions import Decision, slug
from .files import DataError, write_text

N_SIMILAR = 3


def key(d: Decision) -> str:
    return f"{d.session}@{d.t1:g}"


@dataclass
class Question:
    decision: Decision
    expected: str  # what the fitted rule predicted
    similar: list[Decision]  # nearest decisions where the person did what the rule expected
    differences: list[tuple[str, float, float]]  # (feature, this value, median over `similar`)

    def text(self, with_speech: bool = True) -> str:
        """`with_speech=False` for anything sent to a model: recorded words are for the person's own screen only."""
        d = self.decision
        where = f"run {d.session.split('/', 1)[0]}, {d.window}" if "/" in d.session and d.t1 == 0 and d.window else f"{d.session} (at {d.t1:.0f}s)"  # a logged check has a time or step, not seconds into a recording
        lines = [f"In {where} you did: {self.decision.outcome}.",
                 f"The rule fitted to your other decisions expected: {self.expected}.",
                 f"On screen: {dict((k, v) for k, v in self.decision.features.items() if not k.startswith('chart_'))}"
                 + (" and a chart." if self.decision.chart else "")]
        shown = [x for x in self.differences if not x[0].startswith("chart_")]  # the person reads the picture, not our numbers
        if shown:
            lines.append(f"Compared with the {len(self.similar)} most similar decisions where you did '{self.expected}':")
            lines += [f"  {f}: {a:g} here, typically {b:g} there" for f, a, b in shown]
        else:
            lines.append("Nothing on screen differs from the similar decisions where you did "
                         f"'{self.expected}'. What did you know that the screen does not show?")
        if with_speech and self.decision.said:
            lines.append(f"At that moment you said: \"{self.decision.said}\"")
        lines.append("Why did you do this one differently?")
        return "\n".join(lines)


@dataclass
class Answer:
    session: str
    t1: float
    reason: str  # the person's words, verbatim
    fact: str | None = None  # a named condition, becomes a 0/1 feature
    also: list[str] = field(default_factory=list)  # keys (session@t1) of other decisions the fact held for
    asked_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    @property
    def key(self) -> str:
        return f"{self.session}@{self.t1:g}"


def _distance(a: Decision, b: Decision, scale: dict[str, float]) -> float:
    shared = [f for f in a.features if f in b.features]
    if not shared:
        return float("inf")
    return sum(abs(a.features[f] - b.features[f]) / scale[f] for f in shared) / len(shared)


def build_questions(decisions: list[Decision], max_depth: int = induce.MAX_DEPTH, misfits: list[tuple[Decision, str]] | None = None) -> list[Question]:
    """One question per decision the rule (fitted on the others) would not predict. `misfits` ((decision, what the rule expected) pairs) replaces
    that search when the caller already knows them, for example from the kind of model that produced the rules."""
    names = {f for d in decisions for f in d.features}
    scale = {f: (statistics.pstdev([d.features[f] for d in decisions if f in d.features]) or 1.0) for f in names}
    out = []
    for d, guess in (misfits if misfits is not None else induce.disagreements(decisions, max_depth)):
        pool_ = [o for o in decisions if o is not d and o.outcome == guess]
        near = sorted(pool_, key=lambda o: _distance(d, o, scale))[:N_SIMILAR]
        diffs = []
        for f in sorted(x for x in d.features if not x.startswith("delta_")):  # deltas are noise to a person
            vals = [o.features[f] for o in near if f in o.features]
            if vals and abs(d.features[f] - statistics.median(vals)) > 0.5 * scale[f]:
                diffs.append((f, d.features[f], statistics.median(vals)))
        out.append(Question(d, guess, near, diffs))
    return out


def tag_candidates(q: Question, questions: list[Question]) -> list[Decision]:
    """Decisions the person is offered when asked which others a fact also held for: this one,
    the similar ones shown, and the other decisions the rule could not explain."""
    seen, out = set(), []
    for d in [q.decision, *q.similar, *(o.decision for o in questions)]:
        if key(d) not in seen:
            seen.add(key(d))
            out.append(d)
    return out


DERIVED = ("changed_", "delta_")  # prefixes of the features computed from a readout and its previous value


def is_readout_name(name: str, readouts) -> bool:
    """True if `name` already means a value on screen (or its change), so it cannot also name a fact: one feature would replace the other, and
    every rule about that value would silently be about the fact instead."""
    name = slug(name)
    return name in readouts or any(name.startswith(p) and name[len(p):] in readouts for p in DERIVED)


def ask_fact(ask, say, decisions: list[Decision]) -> str | None:
    """Ask for the name of a condition (optional). The name of a readout is not accepted: it already means the number on screen."""
    readouts = {n for d in decisions for n in d.readouts}
    while fact := ask("Name the condition in a few words (optional): ").strip():
        if not slug(fact):
            say("A condition's name needs at least one letter a-z or digit, for example warming up. Type one, or press Enter for none.")
            continue
        if not is_readout_name(fact, readouts):
            return fact
        say(f"{slug(fact)} is already the name of a value you log. Give the condition another name (what was special about this case?), or press Enter for none.")
    return None


def apply_answers(decisions: list[Decision], answers: list[Answer]) -> list[Decision]:
    """Add each named condition as a 0/1 feature: 1.0 on the decisions it was tagged on. Answers naming the same condition are one claim, tagged
    piece by piece, so their decisions are united, also with any the condition was already stated on. A condition named like a readout is left out."""
    readouts = {n for d in decisions for n in d.readouts}
    tagged: dict[str, set[str]] = {}
    for a in answers:
        if a.fact and slug(a.fact) and not is_readout_name(a.fact, readouts):
            tagged.setdefault(slug(a.fact), set()).update({a.key, *a.also})
    for name, keys in tagged.items():
        for d in decisions:
            d.features[name] = 1.0 if key(d) in keys else d.features.get(name, 0.0)
    return decisions


def apply_last(decisions: list[Decision], answers: list[Answer]) -> list[Decision]:
    """How the published runs (H4, E5, amendment 4) applied answers: one by one, so the last answer naming a condition replaces the cases the earlier
    ones tagged. Kept only so that those numbers can be reproduced; everything else uses `apply_answers`."""
    for a in answers:
        if a.fact:
            tagged = {a.key, *a.also}
            for d in decisions:
                d.features[slug(a.fact)] = 1.0 if key(d) in tagged else 0.0
    return decisions


def copies(decisions: list[Decision]) -> list[Decision]:
    return [replace(d, features=dict(d.features)) for d in decisions]


def vet(decisions: list[Decision], answers: list[Answer]) -> tuple[list[Answer], list[Answer]]:
    """(kept, dropped): keep an answer only if the fact it names makes the rule explain more of the decisions.

    A named condition is a claim that it explains the decisions it was tagged on. Answers are tried one at a
    time, in order, on copies; one is kept if the refitted rule gets more of the decisions right, or leaves fewer
    of them unexplained under leave-one-out, and is otherwise dropped (the person's words stay on record, the
    condition just does not become a feature). Answers with no named condition are neither kept nor dropped here.
    """
    kept: list[Answer] = []
    dropped: list[Answer] = []

    def score(extra: list[Answer]) -> tuple[float, int]:
        copy = copies(decisions)
        apply_last(copy, extra)
        return induce.accuracy(induce.fit(copy), copy), len(induce.disagreements(copy))

    groups: dict[str, list[Answer]] = {}
    for a in answers:  # answers naming the same condition are one claim, tagged piece by piece
        if a.fact:
            groups.setdefault(slug(a.fact), []).append(a)
    best = score(kept)
    for group in groups.values():
        trial = score([*kept, *group])
        if trial[0] > best[0] + 1e-9 or trial[1] < best[1]:
            kept.extend(group)
            best = trial
        else:
            dropped.extend(group)
    return kept, dropped


def save_answers(answers: list[Answer], path: Path) -> None:
    """Write the answers in one step (a crash leaves the old file or the new). The person's words are passed through `security.redact` first:
    an answer can mention a key or a password."""
    from .security import redact_data

    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, "".join(json.dumps(redact_data(asdict(a)), ensure_ascii=False) + "\n" for a in answers))


def load_answers(path: Path) -> list[Answer]:
    if not path.is_file():
        return []
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                out.append(Answer(**json.loads(line)))
            except (ValueError, TypeError) as exc:
                raise DataError(f"{path} line {n} is not a valid answer ({exc}). Fix or delete that line; nothing was changed.") from None
    return out


def effect(decisions: list[Decision], answers: list[Answer]) -> dict:
    """What the answers changed: the rule and how many decisions it explains, before and after.

    Both are measured on the decisions the person was asked about plus all others, using the
    rule fitted on everything (training accuracy), and by leave-one-out disagreements. The decisions given are not changed.
    """
    before_tree = induce.fit(decisions)
    before = {"rule": induce.rules(before_tree), "accuracy": induce.accuracy(before_tree, decisions),
              "unexplained": len(induce.disagreements(decisions))}
    decisions = apply_answers(copies(decisions), answers)
    after_tree = induce.fit(decisions)
    after = {"rule": induce.rules(after_tree), "accuracy": induce.accuracy(after_tree, decisions),
             "unexplained": len(induce.disagreements(decisions))}
    return {"before": before, "after": after, "facts": sorted({slug(a.fact) for a in answers if a.fact})}
