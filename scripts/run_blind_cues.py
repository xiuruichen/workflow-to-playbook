"""Amendment 13 (H26): how often a general shape vocabulary covers cues written by someone who has not seen it.

    python scripts/run_blind_cues.py eligible   # prevalence of each cue on development curves; draws the test cues
    python scripts/run_blind_cues.py test       # H26, only after the freeze tag

The cues are in `scripts/blind_cues.py`, as DeepSeek wrote them.
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import blind_cues  # noqa: E402
from playbook import blind, charts, curve, induce  # noqa: E402
from playbook.decisions import NONE, Decision, add_context  # noqa: E402

DEV, TEST = range(700, 720), range(800, 805)
OUT = Path(__file__).resolve().parents[1] / "docs" / "results" / "blind_cues"
CUES = {f"cue{i:02d}": getattr(blind_cues, f"cue{i:02d}") for i in range(1, 13)}


def visits(n: int, seed: int) -> list[tuple[np.ndarray, int, int, int, bool]]:
    """(curve, epoch, batch size, GPU temperature, batch just changed): the same for every cue."""
    rng = random.Random(f"blind-{seed}")
    out, batch = [], 256
    for i in range(n):
        changed = i > 0 and rng.random() < 0.3
        if changed:
            batch = rng.choice([b for b in (128, 256, 512) if b != batch])
        out.append((blind.series(rng), rng.randint(10, 50), batch, rng.randint(60, 85), changed))
    return out


def seen(y: np.ndarray) -> dict[str, float]:
    """The chart features as read from the rendered screen."""
    got = charts.trace(curve.screen(curve.Visit(0, 0, 0, False, False, False, y)), curve.REGION)
    return charts.features(got) | blind.vocabulary(got)


def rows_for(data: list, features: list[dict], cue) -> list[Decision]:
    out = []
    for i, ((y, epoch, batch, temp, changed), chart) in enumerate(zip(data, features)):
        stop = bool(cue(y.copy())) and not changed
        out.append(Decision(f"visit{i:03d}", i * 30.0, i * 30.0 + 12.0, "blind", {"epoch": float(epoch), "batch_size": float(batch), "gpu_temp": float(temp)},
                            "stop" if stop else NONE, chart=chart))
    return add_context(out)


def held_out(rows: list[Decision]) -> float:
    cut = int(len(rows) * 0.7)
    return induce.fit_auto(rows[:cut]).accuracy(rows[cut:])


def eligible() -> dict:
    curves = [v[0] for s in DEV for v in visits(80, s)]
    share = {name: round(float(np.mean([bool(f(y.copy())) for y in curves])), 3) for name, f in CUES.items()}
    ok = [name for name, p in share.items() if 0.3 <= p <= 0.7]
    drawn = sorted(random.Random("amendment-13").sample(ok, min(8, len(ok))))
    return {"share_true_on_dev": share, "eligible": ok, "drawn": drawn, "docs": {n: (CUES[n].__doc__ or "").strip() for n in CUES}}


def test() -> dict:
    drawn = json.loads((OUT / "eligible.json").read_text(encoding="utf-8"))["drawn"]
    scores: dict = {name: {"chart": [], "text": []} for name in drawn}
    for seed in TEST:
        data = visits(80, seed)
        features = [seen(v[0]) for v in data]
        for name in drawn:
            scores[name]["chart"].append(held_out(rows_for(data, features, CUES[name])))
            scores[name]["text"].append(held_out(rows_for(data, [{}] * len(data), CUES[name])))
    cues = {n: {"chart_mean": round(float(np.mean(s["chart"])), 3), "text_mean": round(float(np.mean(s["text"])), 3),
                "recovered": bool(np.mean(s["chart"]) >= 0.85)} for n, s in scores.items()}
    hit = sum(c["recovered"] for c in cues.values())
    return {"cues": cues, "recovered": hit, "of": len(drawn), "H26_met": hit * 2 >= len(drawn), "per_seed": scores}


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "eligible"
    result = {"eligible": eligible, "test": test}[what]()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{what}.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "per_seed"}, indent=1))
