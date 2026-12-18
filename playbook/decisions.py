"""The decision log: what the person saw each time they paused, and what they did next.

A decision point is a dwell frame (see frames.py) plus the outcome that followed: the next
action the person took, or "none" when they took no action. "None" is the interesting case
for tacit knowledge: leaving things alone leaves no click, only time spent looking.

What was on screen is read as labelled numbers ("Spikes: 2", "Batch size: 512") from local
OCR of the keyframe at the end of the dwell. No number is read off a chart; if the caller says
where one line chart is, its shape is added as named features (see charts.py).

Pooling decisions from many sessions adds cross-session context: for each readout the
previous decision's value is known, so "the batch size was just changed" becomes a feature
(`changed_<name>`) even when no single recording shows both values. The log is written to
`decisions.jsonl` next to the session.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from .files import DataError, write_text
from .frames import DWELL_MIN_S, compile_frames
from .models import Event, Manifest

if TYPE_CHECKING:  # ocr.py needs OpenCV and numpy; only reading a recording does, not judging
    from .ocr import SessionOCR

NONE = "none"
READOUT = re.compile(r"([A-Za-z][A-Za-z ./_%-]{1,30}?)\s*[:=]\s*(-?\d[\d,]*(?:\.\d+)?)")
# A label with a word for a value ("Vendor: New"). Screens are full of these ("Window: Chrome"), so a
# category only becomes a feature if it varies and recurs across the pooled decisions (see add_context).
CATEGORY = re.compile(r"([A-Za-z][A-Za-z ./_%-]{1,30}?)\s*[:=]\s*([A-Za-z][A-Za-z_-]{1,20})")
MIN_CATEGORY_SUPPORT = 2
ACTION_KINDS = {"click", "double_click", "right_click", "drag", "type", "hotkey", "key"}


@dataclass
class Decision:
    session: str
    t0: float
    t1: float
    window: str | None
    readouts: dict[str, float]  # what was on screen, as numbers
    outcome: str  # NONE, or a short label of the action taken next
    keyframe: str | None = None  # screenshot the readouts came from (evidence)
    features: dict[str, float] = field(default_factory=dict)  # readouts plus cross-session context
    cats: dict[str, str] = field(default_factory=dict)  # words on screen: {"vendor": "new"}; become 0/1 features
    raw: dict[str, str] = field(default_factory=dict)  # each readout as OCR wrote it, to repair misread separators
    chart: dict[str, float] = field(default_factory=dict)  # named features of a chart on screen (see charts.py)
    said: str = ""  # what was said during the pause (speech.py): evidence to read, never a feature

    @property
    def dwell_s(self) -> float:
        return self.t1 - self.t0

    def to_dict(self) -> dict:
        return asdict(self) | {"dwell_s": round(self.dwell_s, 3)}


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def parse_readouts_raw(lines: list[str]) -> tuple[dict[str, float], dict[str, str]]:
    """Like `parse_readouts`, and also the number as OCR wrote it ("9,871", "9.871"), so that a misread separator can be
    repaired once the other readings of the same label are known (`repair_separators`)."""
    found: dict[str, float] = {}
    raw: dict[str, str] = {}
    for line in lines:
        for name, num in READOUT.findall(line):
            try:
                found[slug(name)] = float(num.replace(",", ""))
                raw[slug(name)] = num
            except ValueError:
                continue
    return found, raw


def parse_readouts(lines: list[str]) -> dict[str, float]:
    """'Spikes: 2' -> {'spikes': 2.0}. Later lines win when a name repeats."""
    found: dict[str, float] = {}
    for line in lines:
        for name, num in READOUT.findall(line):
            try:
                found[slug(name)] = float(num.replace(",", ""))
            except ValueError:
                continue
    return found


def parse_categories(lines: list[str]) -> dict[str, str]:
    """'Vendor: New' -> {'vendor': 'new'}. Numbers are readouts, not categories."""
    found: dict[str, str] = {}
    for line in lines:
        for name, word in CATEGORY.findall(line):
            found[slug(name)] = word.lower()
    return found


Labeler = Callable[[Event, "SessionOCR | None", str | None], str]


def default_labeler(ev: Event, ocr: SessionOCR | None, keyframe: str | None) -> str:
    """A short label for an action: the UI element, the typed text, or the words next to the click."""
    if ev.kind == "type":
        return f"type {(ev.text or '')[:30]}".strip()
    if ev.element and '"' in ev.element:  # a named element, e.g. Button "Stop run"
        return ev.element
    if ocr is not None and keyframe and ev.x is not None and ev.y is not None:
        near = ocr.near(keyframe, ev.x, ev.y, size=200, limit=1)
        if near:  # an unnamed control (a bare 'Button'): the words on it say more
            return near[0]
    if ev.element:
        return ev.element
    return f"{ev.kind} {ev.text or ''}".strip()


def build_decisions(session_dir: Path, ocr: SessionOCR | None = None, labeler: Labeler = default_labeler,
                    dwell_min_s: float = DWELL_MIN_S, navigation: tuple[str, ...] = (),
                    chart_region: tuple[int, int, int, int] | None = None) -> list[Decision]:
    """Decision points of one session, in time order. Needs OCR for the screen readouts.

    `navigation` lists words on controls that only move on to the next item ("Next run"): clicking one after a
    pause is not an action on the item, it is the end of the look, so the decision's outcome is "none". Without
    this, one long recording of many checks would count every "Next" click as a decision to act.
    """
    session_dir = Path(session_dir)
    m = Manifest.load(session_dir)
    if ocr is None:
        from .ocr import SessionOCR

        ocr = SessionOCR(session_dir)
    by_id = {k.id: k for k in m.keyframes}
    out: list[Decision] = []
    for fr in compile_frames(m, dwell_min_s):
        if fr.kind != "dwell" or not fr.keyframe_ids:
            continue
        seen = by_id[fr.keyframe_ids[-1]]  # the screen as it was when the person decided
        nxt = next((e for e in m.events if e.t >= fr.t1 - 1e-6 and e.kind in ACTION_KINDS), None)
        # The action only counts as this decision's outcome if it comes right after the pause.
        starts_here = nxt is not None and nxt.t - fr.t1 < 1e-6
        after = by_id[max((k.id for k in m.keyframes if k.t <= fr.t1), default=seen.id)]
        if starts_here and nxt.x is not None and ocr.enabled:
            # Event coordinates are screen pixels; the saved keyframes may be smaller.
            scale = ocr._image(after.path).shape[1] / m.width
            nxt = nxt.model_copy(update={"x": round(nxt.x * scale), "y": round((nxt.y or 0) * scale)})
        outcome = labeler(nxt, ocr, after.path) if starts_here else NONE
        if any(w.lower() in outcome.lower() for w in navigation if w):
            outcome = NONE
        lines = [b.text for b in ocr.boxes(seen.path)]
        readouts, raw = parse_readouts_raw(lines)
        cats = {k: v for k, v in parse_categories(lines).items() if k not in readouts}
        chart = {}
        if chart_region:
            from . import charts

            chart = charts.read(ocr._image(seen.path), chart_region)
        out.append(Decision(m.session_id, round(fr.t0, 3), round(fr.t1, 3), fr.window, readouts, outcome, seen.path, cats=cats,
                            raw=raw, chart=chart))
    ocr.save()
    from . import speech

    return speech.attach(out, session_dir)


_THOUSANDS_AS_DECIMAL = re.compile(r"^[1-9]\d{0,2}\.\d{3}$")  # "9.871": three decimals after a one to three digit integer
_GROUPED = re.compile(r"^\d{1,3}(,\d{3})+$")  # "9,871"


def repair_separators(decisions: list[Decision]) -> int:
    """OCR sometimes reads the comma of "9,871" as a full stop, so the number becomes 9.871. A reading shaped like that is
    taken to be thousands when *other readings of the same label show it*: some are written with comma grouping or are
    whole numbers of 1,000 or more. Without such evidence it is left alone (a loss of 2.314 is a loss of 2.314).
    Returns how many readings were repaired."""
    seen: dict[str, list[str]] = {}
    for d in decisions:
        for name, tok in d.raw.items():
            seen.setdefault(name, []).append(tok)
    fixed = 0
    for name, toks in seen.items():
        evidence = any(_GROUPED.match(t) or (t.isdigit() and int(t) >= 1000) for t in toks)
        if not evidence:
            continue
        for d in decisions:
            tok = d.raw.get(name)
            if tok and _THOUSANDS_AS_DECIMAL.match(tok):
                d.readouts[name] = float(tok.replace(".", ""))
                fixed += 1
    return fixed


def unify_names(decisions: list[Decision]) -> None:
    """OCR sometimes drops the space in a label ("Batchsize" for "Batch size"), which would split one
    readout into two features that each look constant. Names that differ only by underscores are one
    readout; the most common spelling wins (a tie goes to the one with underscores)."""
    count: dict[str, int] = {}
    for d in decisions:
        for name in d.readouts:
            count[name] = count.get(name, 0) + 1
    groups: dict[str, list[str]] = {}
    for name in count:
        groups.setdefault(name.replace("_", ""), []).append(name)
    rename = {n: max(names, key=lambda x: (count[x], "_" in x)) for names in groups.values() if len(names) > 1 for n in names}
    if rename:
        for d in decisions:
            d.readouts = {rename.get(k, k): v for k, v in d.readouts.items()}
            d.raw = {rename.get(k, k): v for k, v in d.raw.items()}


def _recurring_categories(decisions: list[Decision]) -> dict[str, set[str]]:
    """label -> the words worth a feature: the label takes at least two such words, each seen at least
    MIN_CATEGORY_SUPPORT times (a word seen once is OCR noise or a one-off, and would only fit by luck)."""
    seen: dict[str, Counter] = {}
    for d in decisions:
        for label, word in d.cats.items():
            seen.setdefault(label, Counter())[word] += 1
    words = {label: {w for w, n in c.items() if n >= MIN_CATEGORY_SUPPORT} for label, c in seen.items()}
    return {label: ws for label, ws in words.items() if len(ws) >= 2}


def add_context(decisions: list[Decision]) -> list[Decision]:
    """Fill in `features` from readouts plus the previous decision's values (time order).

    changed_<name> is 1.0 when the value differs from the previous decision's (a change the
    person remembers but no single screen shows); delta_<name> is the difference.
    """
    unify_names(decisions)
    repair_separators(decisions)
    kept = _recurring_categories(decisions)
    prev: dict[str, float] = {}
    for d in decisions:
        feats = dict(d.readouts) | d.chart  # no changed_, delta_ or ratio features are derived from a chart
        for label, word in d.cats.items():
            if label in kept:  # one 0/1 feature per word, e.g. vendor=new
                feats.update({f"{label}={w}": float(w == word) for w in kept[label]})
        for name, value in d.readouts.items():
            if name in prev:
                feats[f"changed_{name}"] = float(value != prev[name])
                feats[f"delta_{name}"] = value - prev[name]
        d.features = feats
        prev = {**prev, **d.readouts}
    return decisions


def add_ratios(decisions: list[Decision]) -> list[Decision]:
    """Add one feature per pair of readouts that are always present and positive: "errors/requests".

    People decide on rates ("1% of requests failing") while screens show counts, and a tree that splits on one
    readout at a time cannot express a quotient. The names contain "/", which no readout name does, so these can
    be told apart from on-screen values (and are penalised like the other derived features in induce.py).
    Alphabetical order picks the direction; for a tree a/b and b/a split identically.
    """
    return add_ratio_pairs(decisions, ratio_pairs(decisions))


def ratio_pairs(decisions: list[Decision]) -> list[tuple[str, str]]:
    """The pairs of readouts (a, b), a before b alphabetically, that are present and positive in every decision."""
    names = sorted({k for d in decisions for k in d.readouts})
    usable = [n for n in names if decisions and all(d.readouts.get(n, 0) > 0 for d in decisions)]
    return [(a, b) for i, a in enumerate(usable) for b in usable[i + 1:]]


def add_ratio_pairs(decisions: list[Decision], pairs: list[tuple[str, str]]) -> list[Decision]:
    """Add the quotient feature "a/b" for each given pair, where both are present and the denominator is positive.
    Fitting chooses the pairs; the decisions to be predicted get the same pairs."""
    for d in decisions:
        for a, b in pairs:
            if d.readouts.get(a) is not None and d.readouts.get(b, 0) > 0:
                d.features[f"{a}/{b}"] = d.readouts[a] / d.readouts[b]
    return decisions


def save_decisions(decisions: list[Decision], path: Path) -> None:
    write_text(path, "".join(json.dumps(d.to_dict(), ensure_ascii=False) + "\n" for d in decisions))


def load_decisions(path: Path) -> list[Decision]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            raw = json.loads(line)
            raw.pop("dwell_s", None)
            out.append(Decision(**raw))
    return out


def has_saved(session: Path) -> bool:
    """True if the session (a folder, or an encrypted .pbx archive) already has a decision log."""
    session = Path(session)
    if session.suffix == ".pbx":
        from .archive import read_member

        try:
            return read_member(session, "decisions.jsonl") is not None
        except Exception:  # unreadable archive or no key: treat as having none
            return False
    return (session / "decisions.jsonl").is_file()


def _load_saved(session: Path) -> list[Decision]:
    session = Path(session)
    if session.suffix == ".pbx":
        from .archive import read_member

        raw = (read_member(session, "decisions.jsonl") or b"").decode("utf-8")
        out = []
        for line in raw.splitlines():
            if line.strip():
                row = json.loads(line)
                row.pop("dwell_s", None)
                out.append(Decision(**row))
        return out
    return load_decisions(session / "decisions.jsonl")


def pool(session_dirs: list[Path], **kw) -> list[Decision]:
    """All decisions of several sessions, oldest first, with cross-session context added.

    Sessions without a log are analysed now and the log is saved; archives are read without restoring."""
    all_d: list[Decision] = []
    for s in sorted(session_dirs, key=lambda p: Path(p).stem):
        if has_saved(s):
            d = _load_saved(s)
        elif Path(s).suffix == ".pbx":
            raise DataError(f"{Path(s).name} is an archive without saved decisions, or it cannot be opened with the key on this computer. "
                            f"Run `playbook restore {Path(s).stem}`, then `playbook decisions {Path(s).stem}`.")
        else:
            d = build_decisions(Path(s), **kw)
            save_decisions(d, Path(s) / "decisions.jsonl")
        all_d.extend(d)
    return add_context(all_d)
