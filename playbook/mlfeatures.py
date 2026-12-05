"""Stable features for ML run decisions, computed from metric series (no OCR, no model).

A fitted rule should cite things an engineer would cite ("two grad-norm spikes", "batch size just
changed"), not a value that merely drifts with time. Raw loss falls and the batch size only grows,
so a tree can split on them and look right on the past while saying nothing about the next run.
`drop_drifting` removes the raw value (and its delta) of any readout that moves one way across the
checks, and keeps its `changed_x` flag, which is the part that carries a decision.
"""

from __future__ import annotations

from .decisions import Decision

DRIFT_MIN_CHECKS = 8
DRIFT_SHARE = 0.9  # share of non-zero steps that go the same way


def spike_count(series: list[float], window: int = 10, k: float = 3.0) -> int:
    """Points in the last `window` that exceed the window's median by k times its median absolute deviation (>= 1e-9)."""
    w = sorted(series[-window:])
    if len(w) < 3:
        return 0
    med = w[len(w) // 2]
    mad = sorted(abs(x - med) for x in w)[len(w) // 2] or 1e-9
    return sum(x - med > k * max(mad, 0.05 * abs(med)) for x in series[-window:])


def drifting(decisions: list[Decision]) -> set[str]:
    """Readout names that move (almost) only one way across the checks."""
    out = set()
    for name in {n for d in decisions for n in d.readouts}:
        vals = [d.readouts[name] for d in decisions if name in d.readouts]
        steps = [b - a for a, b in zip(vals, vals[1:]) if b != a]
        if len(vals) >= DRIFT_MIN_CHECKS and steps:
            up = sum(s > 0 for s in steps)
            if max(up, len(steps) - up) / len(steps) >= DRIFT_SHARE:
                out.add(name)
    return out


def drop_drifting(decisions: list[Decision]) -> tuple[list[Decision], set[str]]:
    """Remove raw and delta features of drifting readouts (in place); returns (decisions, names dropped)."""
    names = drifting(decisions)
    for d in decisions:
        for n in names:
            d.features.pop(n, None)
            d.features.pop(f"delta_{n}", None)
    return decisions, names
