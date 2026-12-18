"""Amendment 13: curves of many shapes, and a general shape vocabulary, for cues written by someone who has not seen it."""

from __future__ import annotations

import random

import numpy as np

from . import charts

N = charts.POINTS


def series(rng: random.Random) -> np.ndarray:
    """A loss-like curve of 100 heights: two to five stretches (falling, flat or rising), sometimes a wobble or a
    bump, always some noise, and up to two one-sample spikes."""
    cuts = sorted(rng.sample(range(10, N - 8), rng.randint(1, 4)))
    steps = []
    for a, b in zip([0, *cuts], [*cuts, N]):
        kind = rng.choices(["fall", "fast", "flat", "rise"], weights=[5, 2, 3, 1])[0]
        slope = {"fall": -rng.uniform(0.002, 0.008), "fast": -rng.uniform(0.012, 0.03), "flat": 0.0, "rise": rng.uniform(0.002, 0.007)}[kind]
        steps += [slope] * (b - a)
    y = np.cumsum(steps)
    y = y - y.min()
    y = 0.08 + y * min(1.0, 0.8 / max(float(y.max()), 1e-9))
    t = np.arange(N)
    if rng.random() < 0.3:
        start = rng.randint(0, 60)
        y = y + rng.uniform(0.02, 0.05) * np.sin(2 * np.pi * t / rng.uniform(8, 16)) * (t >= start)
    if rng.random() < 0.25:
        y = y + rng.uniform(0.06, 0.15) * np.exp(-(((t - rng.randint(20, 85)) / rng.uniform(4, 8)) ** 2))
    noise = rng.uniform(0.002, 0.006)
    y = y + np.array([rng.gauss(0, noise) for _ in range(N)])
    for i in rng.sample(range(5, N - 3), rng.randint(0, 2)):
        y[i] += rng.uniform(0.08, 0.12)
    return np.clip(y, 0.0, 1.0)


def vocabulary(y: np.ndarray) -> dict[str, float]:
    """The fifteen general features fixed in amendment 13 (the four of `charts.features` are added by the caller)."""
    y = np.asarray(y, float)
    five = charts._median5(y)
    nine = np.median(np.lib.stride_tricks.sliding_window_view(np.pad(y, 4, mode="edge"), 9), axis=1)
    out = {}
    for q, (s, r) in enumerate(zip(np.array_split(five, 4), np.array_split(y - five, 4)), start=1):
        out[f"chart_slope_q{q}"] = round(float(np.polyfit(np.arange(len(s)), s, 1)[0]), 5)
        out[f"chart_rough_q{q}"] = round(float(np.std(r)), 5)
    fallen = five[0] - five
    total = float(five[0] - five.min())
    for pct in (25, 50, 75):
        hit = np.flatnonzero(fallen >= total * pct / 100) if total > 0 else []
        out[f"chart_fall{pct}_at"] = round(float(hit[0]) / (len(y) - 1), 3) if len(hit) else 1.0
    out["chart_max_rise"] = round(float(np.max(nine - np.minimum.accumulate(nine))), 4)
    turns, anchor, direction = 0, nine[0], 0
    for v in nine:  # a change of direction counts once the curve has moved 0.02 the other way
        if abs(v - anchor) > 0.02 and np.sign(v - anchor) != direction:
            turns += direction != 0
            direction, anchor = np.sign(v - anchor), v
        elif direction and np.sign(v - anchor) == direction:
            anchor = v
    out["chart_turns"] = float(turns)
    out["chart_start"], out["chart_end"] = round(float(five[0]), 3), round(float(five[-1]), 3)
    return out
