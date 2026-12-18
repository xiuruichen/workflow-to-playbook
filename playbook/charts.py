"""Named features of a line chart, read from pixels by plain code (amendment 12).

The person, or the caller, says where the plot is (`x1,y1,x2,y2` in keyframe pixels). The one saturated (coloured)
line inside it is traced column by column and resampled to `POINTS` values between 0 (bottom of the plot) and 1 (top).
Each feature can be checked by looking at the chart, so a fitted rule that uses one can be disputed. Charts with
several coloured lines, or a coloured background, are not handled.
"""

from __future__ import annotations

import cv2
import numpy as np

POINTS = 100
PLATEAU_TOL = 0.03  # of plot height
TAIL = 15
SPIKE = 0.05
MIN_SATURATION = 80
NAMES = ("chart_plateau_len", "chart_slope_tail", "chart_spikes", "chart_noise")


def trace(img: np.ndarray, region: tuple[int, int, int, int]) -> np.ndarray | None:
    """The coloured line inside `region` as `POINTS` heights in 0..1, or None if there is no line to speak of."""
    x1, y1, x2, y2 = region
    crop = img[y1:y2, x1:x2]
    if crop.shape[0] < 20 or crop.shape[1] < 20:
        return None
    mask = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[:, :, 1] >= MIN_SATURATION
    xs = np.flatnonzero(mask.any(axis=0))
    if len(xs) < crop.shape[1] * 0.25:
        return None
    ys = np.array([np.median(np.flatnonzero(mask[:, x])) for x in xs])
    heights = 1.0 - ys / (crop.shape[0] - 1)
    return np.interp(np.linspace(xs[0], xs[-1], POINTS), xs, heights)


def _median5(y: np.ndarray) -> np.ndarray:
    padded = np.pad(y, 2, mode="edge")
    return np.median(np.lib.stride_tricks.sliding_window_view(padded, 5), axis=1)


def features(series: np.ndarray) -> dict[str, float]:
    """The four features of a series of heights (see the module text for the units)."""
    y = np.asarray(series, float)
    smooth = _median5(y)
    plateau = 1
    for k in range(2, len(y) + 1):
        if np.ptp(smooth[-k:]) > PLATEAU_TOL:
            break
        plateau = k
    tail = smooth[-TAIL:]
    slope = np.polyfit(np.arange(len(tail)), tail, 1)[0]
    far = np.abs(y - smooth) > SPIKE
    spikes = int(far[0]) + int(np.sum(far[1:] & ~far[:-1]))
    return {"chart_plateau_len": float(plateau), "chart_slope_tail": round(float(slope), 5),
            "chart_spikes": float(spikes), "chart_noise": round(float(np.std((y - smooth)[~far])), 5)}


def read(img: np.ndarray, region: tuple[int, int, int, int]) -> dict[str, float]:
    """Features of the chart in `region`, or nothing if no line is found there."""
    series = trace(img, region)
    return {} if series is None else features(series)
