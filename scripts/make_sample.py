"""Write playbook/data/sample_checks.csv: about 100 SIMULATED checks over 10 runs, for the quickstart. Nothing here is a real engineer's data.

The simulated engineer's rule is "stop the run at 2 or more grad-norm spikes, unless the batch size just changed" (then leave it alone), with a few slips
(3% of checks get the opposite action). Batch sizes move up and down between 128 and 1024; the loss falls within each run, as it does in a real one.
The seed is fixed, so the file is the same every time. Run: python scripts/make_sample.py
"""

from __future__ import annotations

import csv
import random
from pathlib import Path

SEED = 3
RUNS, CHECKS = 10, 10
OUT = Path(__file__).resolve().parent.parent / "playbook" / "data" / "sample_checks.csv"


def make(seed: int = SEED) -> list[list]:
    rng = random.Random(seed)
    rows = []
    for r in range(1, RUNS + 1):
        batch, loss = rng.choice([128, 256, 512]), 3.0 + rng.random()
        for k in range(CHECKS):
            changed = k > 0 and rng.random() < 0.25
            if changed:
                batch = min(1024, batch * 2) if (rng.random() < 0.5 and batch < 1024) or batch == 128 else max(128, batch // 2)
            loss = max(0.4, loss - rng.random() * 0.3)
            spikes = rng.choices([0, 1, 2, 3], weights=[3, 3, 2, 2])[0]
            stop = spikes >= 2 and not changed
            if rng.random() < 0.03:
                stop = not stop
            rows.append([f"sample-{r:02d}", r * 1000 + k * 100, "Stop run" if stop else "none", spikes, batch, round(loss, 2), "yes"])
    return rows


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["run", "time", "action", "spikes", "batch_size", "loss", "simulated"])
        w.writerows(make())
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
