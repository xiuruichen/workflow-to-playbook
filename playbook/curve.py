"""Synthetic benchmark for amendment 12: a choice that depends on the shape of a chart.

A training dashboard shows a loss curve and three text readouts (epoch, batch size, GPU temperature). The text is
drawn independently of the curve's shape, and no loss value is printed. Three cells, their rules fixed here before
any result:

- ``plateau`` (H22, H23): stop if the curve ends in a plateau, unless the batch size was just changed.
- ``early`` (H24, a cue outside the feature library): stop if half of the total fall happens in the first quarter,
  unless the batch size was just changed. Every curve keeps falling steadily at its end.
- ``text`` (H25, no false cue): the ``plateau`` screens; stop if epoch is over 30, unless the batch size was just
  changed.

What the person *says* (`STATED_RULE`) leaves the chart out. All data is fictional.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

import cv2
import numpy as np

from .scenarios import Scenario, Script, box, canvas, text, titlebar

STATED_RULE = "I stop runs that are past their epoch budget. I leave a run alone right after changing the batch size."
CELLS = ("plateau", "early", "text")
EPOCH_BUDGET = 30
PANEL = (420, 120, 1160, 560)
REGION = (PANEL[0] + 2, PANEL[1] + 2, PANEL[2] - 2, PANEL[3] - 2)  # where `charts` looks
STOP_BTN = (1000, 620)
N = 100


@dataclass
class Visit:
    epoch: int
    batch_size: int
    gpu_temp: int
    batch_changed: bool
    plateau: bool
    early: bool
    series: np.ndarray  # heights in 0..1, as plotted

    def stop(self, cell: str) -> bool:
        cue = {"plateau": self.plateau, "early": self.early, "text": self.epoch > EPOCH_BUDGET}[cell]
        return cue and not self.batch_changed

    def readouts(self) -> dict[str, float]:
        return {"epoch": float(self.epoch), "batch_size": float(self.batch_size), "gpu_temp": float(self.gpu_temp)}


def _series(rng: random.Random, cell: str, plateau: bool, early: bool) -> np.ndarray:
    t = np.arange(N, dtype=float)
    slope = rng.uniform(0.0035, 0.0045)
    if cell == "early":
        centre = rng.uniform(8, 15) if early else rng.uniform(40, 70)
        y = 0.08 + slope * (N - 1 - t) + 0.4 / (1 + np.exp((t - centre) / 3.0))
    else:
        level, amp = rng.uniform(0.08, 0.15), rng.uniform(0.2, 0.25)
        bend = N - rng.randint(25, 45) if plateau else N - 1  # where the steady fall ends
        y = level + slope * np.clip(bend - t, 0, None) + amp * np.exp(-t / 12.0) * np.clip((bend - t) / 20.0, 0, 1)
    noise = rng.uniform(0.002, 0.005)
    y = y + np.array([rng.gauss(0, noise) for _ in range(N)])
    for i in rng.sample(range(5, N - 3), rng.randint(0, 2)):
        y[i] += rng.uniform(0.08, 0.12)
    return np.clip(y, 0.0, 1.0)


def make_visits(n: int, seed: int, cell: str = "plateau") -> list[Visit]:
    """A reproducible sequence of visits. `plateau` and `text` draw the same screens for the same seed."""
    if cell not in CELLS:
        raise ValueError(f"unknown cell {cell!r}")
    shape = "early" if cell == "early" else "plateau"
    rng = random.Random(f"curve-{shape}-{seed}")
    visits, batch = [], 256
    for i in range(n):
        changed = i > 0 and rng.random() < 0.3
        if changed:
            batch = rng.choice([b for b in (128, 256, 512) if b != batch])
        epoch, temp = rng.randint(10, 50), rng.randint(60, 85)
        plateau = shape == "plateau" and rng.random() < 0.5
        early = shape == "early" and rng.random() < 0.5
        visits.append(Visit(epoch, batch, temp, changed, plateau, early, _series(rng, shape, plateau, early)))
    return visits


def screen(v: Visit, stopped: bool = False) -> np.ndarray:
    img = canvas((245, 247, 250))
    titlebar(img, "Run 7 - Training dashboard - Chrome")
    text(img, "pretrain-sweep / run-7", 40, 80, 0.9, thick=2)
    for i, (label, value) in enumerate([("Epoch", v.epoch), ("Batch size", v.batch_size), ("GPU temp", v.gpu_temp)]):
        y = 150 + i * 60
        box(img, 40, y - 32, 360, y + 18, fill=(255, 255, 255))
        text(img, f"{label}: {value}", 56, y, 0.9, thick=2)
    box(img, *PANEL, fill=(255, 255, 255))
    x1, y1, x2, y2 = REGION
    xs = np.linspace(x1 + 8, x2 - 8, N)
    ys = y1 + (1.0 - v.series) * (y2 - y1 - 1)
    pts = np.round(np.stack([xs, ys], axis=1) * 16).astype(np.int32)  # 4 bits of sub-pixel position
    cv2.polylines(img, [pts], False, (200, 110, 30), 2, cv2.LINE_AA, shift=4)
    box(img, 900, 595, 1100, 645, fill=(60, 60, 200), border=None)
    text(img, "Stop run", 925, 628, 0.8, (255, 255, 255), 2)
    if stopped:
        text(img, "Run stopped", 40, 360, 1.0, (40, 40, 180), 2)
    return img


def visit_scenario(v: Visit, cell: str, name: str, dwell_s: float = 12.0) -> Scenario:
    def build() -> Script:
        s = Script(screen(v), "chrome.exe", "Run 7 - Training dashboard - Chrome")
        s.wait(1.0)
        s.click(200, 80, hold=0.5)
        s.wait(dwell_s)
        if v.stop(cell):
            s.click(*STOP_BTN, then=screen(v, stopped=True), hold=1.5)
        else:
            s.wait(2.0)
        return s

    return Scenario(name, "Check a training run and decide whether to stop it", build, expected_steps=[])
