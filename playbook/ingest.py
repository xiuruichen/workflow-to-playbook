"""Build the decision log from run metrics and an action log instead of a screen recording.

ML engineers' evidence is mostly numbers already on disk: metrics exports (W&B, TensorBoard,
MLflow or plain CSV) and what they did (stopped, restarted, resumed). Each metrics row is one
check, the moment the engineer looked; the outcome is the action logged at that check, or `none`.
That puts the same `Decision` objects through the same fit / elicit / export path with no capture.

Metrics CSV: a time column (`time`, `step` or `timestamp`) and numeric columns. Optional action
column in the same file, or a separate actions file (`time,action`), matched to the latest check
at or before the action time.
"""

from __future__ import annotations

import csv
from pathlib import Path

from .decisions import NONE, Decision, add_context
from .security import redact

TIME_COLS = ("time", "step", "timestamp", "t")


def _num(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except (ValueError, AttributeError):
        return None


def ingest_csv(metrics: Path, actions: Path | None = None, action_col: str = "action", run: str | None = None) -> list[Decision]:
    with open(metrics, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        return []
    cols = list(rows[0])
    tcol = next((c for c in cols if c.lower() in TIME_COLS), None)
    if tcol is None:
        raise ValueError(f"{metrics}: need a time column named one of {TIME_COLS}")
    times = [_num(r[tcol]) for r in rows]
    if any(t is None for t in times):
        raise ValueError(f"{metrics}: non-numeric values in '{tcol}'")
    outcomes = [redact((r.get(action_col) or "").strip()) or NONE for r in rows]
    if actions is not None:
        with open(actions, newline="", encoding="utf-8") as f:
            for a in csv.DictReader(f):
                at, what = _num(a.get("time", "")), redact((a.get(action_col) or "").strip())
                if at is None or not what:
                    continue
                idx = max((i for i, t in enumerate(times) if t <= at), default=None)
                if idx is not None:
                    outcomes[idx] = what
    out = []
    for i, r in enumerate(rows):
        readouts = {c.lower().replace(" ", "_"): v for c in cols if c not in (tcol, action_col) and (v := _num(r[c])) is not None}
        out.append(Decision(session=f"{run or metrics.stem}-{i:04d}", t0=times[i], t1=times[i], window=None,
                            readouts=readouts, outcome=outcomes[i]))
    return add_context(out)
