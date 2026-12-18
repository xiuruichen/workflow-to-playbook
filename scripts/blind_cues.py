"""Twelve cues written on 2026-12-18 by deepseek-v4.1-flash-1214-uncensored from a plain description of the curves,
without sight of the feature vocabulary (amendment 13). Kept exactly as written."""

import numpy as np

def cue01(y):
    """Finishes clearly below where it started."""
    return bool(y[-1] < y[0] - 0.03)

def cue02(y):
    """Falls more in the first half of the run than in the second."""
    early = np.mean(y[:10]) - np.mean(y[40:50])
    late = np.mean(y[50:60]) - np.mean(y[90:100])
    return bool(early > late + 0.01)

def cue03(y):
    """Has at least one sharp short-term drop."""
    return bool(np.min(y[5:] - y[:-5]) < -0.08)

def cue04(y):
    """Goes nearly flat over the last quarter."""
    return bool(np.ptp(y[-25:]) < 0.08)

def cue05(y):
    """Stalls for a stretch in the middle of the run."""
    wins = np.array([np.ptp(y[i:i + 15]) for i in range(10, 80)])
    return bool(np.min(wins) < 0.04)

def cue06(y):
    """Bends or wiggles back and forth instead of one smooth trend."""
    s = np.convolve(y, np.ones(7) / 7, mode="valid")
    d = np.diff(s)
    up = d > 0.002
    down = d < -0.002
    rev = np.sum((up[:-1] & down[1:]) | (down[:-1] & up[1:]))
    return bool(np.ptp(s) > 0.08 and rev >= 2)

def cue07(y):
    """Has a broad hump higher than both its beginning and its end."""
    s = np.convolve(y, np.ones(7) / 7, mode="valid")
    peak = np.max(s[8:-8])
    return bool(peak > np.max(s[:8]) + 0.02 and peak > np.max(s[-8:]) + 0.02)

def cue08(y):
    """Contains a sharp one-sample spike or kink."""
    dev = np.abs(y[1:-1] - 0.5 * (y[:-2] + y[2:]))
    return bool(np.max(dev) > 0.035 or np.max(np.abs(np.diff(y))) > 0.12)

def cue09(y):
    """Is still dropping noticeably over the final quarter."""
    return bool(np.mean(y[-5:]) < np.mean(y[-25:-20]) - 0.02)

def cue10(y):
    """Bounces back visibly after a late low point."""
    tail = y[-60:]
    return bool(y[-1] > np.min(tail) + 0.04 and np.argmin(tail) < 55)

def cue11(y):
    """Looks more spread out in the second half than the first."""
    return bool(np.std(y[50:]) > np.std(y[:50]) + 0.002)

def cue12(y):
    """Ends near the bottom of its overall range."""
    return bool(y[-1] < np.min(y) + 0.30 * np.ptp(y))
