"""Amendment 12, H21-H25.

    python scripts/run_chart_cues.py dev      # leak gate, development seeds 600-619
    python scripts/run_chart_cues.py test     # H21-H25 on seeds 500-509 (only after the freeze tag)
    python scripts/run_chart_cues.py e2e      # seed 500 through recorded sessions and real OCR
"""

from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playbook import charts, curve, induce, pilot  # noqa: E402
from playbook.decisions import NONE, Decision, add_context, pool  # noqa: E402

DEV, TEST = range(600, 620), range(500, 510)
OUT = Path(__file__).resolve().parents[1] / "docs" / "results" / "chart_cues"
CHART_FEATURES = ("chart_plateau_len", "chart_slope_tail")


def build(n: int, seed: int, cell: str) -> tuple[list[Decision], list[curve.Visit]]:
    """Decisions with chart features read from the rendered screen and text values taken from the generator."""
    visits = curve.make_visits(n, seed, cell)
    rows = [Decision(f"visit{i:03d}", i * 30.0, i * 30.0 + 12.0, "curve", v.readouts(), "stop" if v.stop(cell) else NONE,
                     chart=charts.read(curve.screen(v), curve.REGION)) for i, v in enumerate(visits)]
    return add_context(rows), visits


def text_only(rows: list[Decision]) -> list[Decision]:
    return [replace(d, chart={}, features={k: v for k, v in d.features.items() if not k.startswith("chart_")}) for d in rows]


def held_out(rows: list[Decision]) -> float:
    cut = int(len(rows) * 0.7)
    return induce.fit_auto(rows[:cut]).accuracy(rows[cut:])


def used(rows: list[Decision]) -> set[str]:
    """Features of the rule fitted on the earliest 70%, the same fit that is scored."""
    return induce.features_used(induce.fit_auto(rows[:int(len(rows) * 0.7)]).model)


def _correlations(rows: list[Decision], cue: list[bool], chart: bool) -> dict[str, float]:
    """|r| of each feature (chart ones, or all the others) with the cue; a feature missing on a visit counts as 0."""
    names = sorted({k for d in rows for k in d.features if k.startswith("chart_") == chart})
    out = {}
    for name in names:
        col = np.array([d.features.get(name, 0.0) for d in rows])
        out[name] = round(abs(float(np.corrcoef(col, cue)[0, 1])), 3) if col.std() > 0 else 0.0
    return out


def dev() -> dict:
    out = {}
    for cell, attr in (("plateau", "plateau"), ("early", "early")):
        acc, rows_all, cue = [], [], []
        for seed in DEV:
            rows, visits = build(80, seed, cell)
            acc.append(held_out(text_only(rows)))
            rows_all += rows
            cue += [getattr(v, attr) for v in visits]
        out[cell] = {"text_only_mean": round(float(np.mean(acc)), 3), "max_r_text": max(_correlations(rows_all, cue, False).values()),
                     "r_chart": _correlations(rows_all, cue, True)}
    out["gate_passed"] = all(out[c]["text_only_mean"] <= 0.75 and out[c]["max_r_text"] < 0.2 for c in ("plateau", "early")) \
        and max(out["early"]["r_chart"].values()) < 0.2
    return out


def h21() -> dict:
    right = total = 0
    for seed in TEST:
        for v in curve.make_visits(20, seed):
            got = charts.read(curve.screen(v), curve.REGION).get("chart_plateau_len", -999)
            right += abs(got - charts.features(v.series)["chart_plateau_len"]) <= 3
            total += 1
    return {"right": int(right), "of": total, "met": right / total >= 0.95}


def test() -> dict:
    out: dict = {"H21": h21(), "seeds": {}}
    for seed in TEST:
        row = out["seeds"][str(seed)] = {}
        for n in (40, 80):
            rows, _ = build(n, seed, "plateau")
            row[f"chart_{n}"], row[f"text_{n}"] = held_out(rows), held_out(text_only(rows))
        rows, _ = build(80, seed, "plateau")
        row["used"] = sorted(used(rows))
        report = pilot.report(rows, {"stated_rule": curve.STATED_RULE})
        row["report_flags_chart"] = any(f"The fit uses `{f}`: **you did not mention it.**" in report for f in CHART_FEATURES)
        row["report_lists_epoch_unused"] = "You mention `epoch`, but the fit does not use it." in report
        row["early_80"] = held_out(build(80, seed, "early")[0])
        row["text_cell_used"] = sorted(used(build(80, seed, "text")[0]))
    s = list(out["seeds"].values())
    chart, text = [r["chart_80"] for r in s], [r["text_80"] for r in s]
    uses = [r for r in s if set(r["used"]) & set(CHART_FEATURES)]
    said = sum(r["report_flags_chart"] and r["report_lists_epoch_unused"] for r in uses)
    false = sum(any(f.startswith("chart_") for f in r["text_cell_used"]) for r in s)
    mean = lambda k: round(float(np.mean([r[k] for r in s])), 3)  # noqa: E731
    out["H22"] = {"chart_mean": mean("chart_80"), "chart_worst": round(min(chart), 3), "text_mean": mean("text_80"),
                  "seeds_using_plateau_feature": len(uses), "chart_mean_40": mean("chart_40"), "text_mean_40": mean("text_40"),
                  "met": float(np.mean(chart)) >= 0.85 and min(chart) >= 0.75 and float(np.mean(chart) - np.mean(text)) >= 0.15 and len(uses) >= 8}
    out["H23"] = {"said_against_did": said, "of": len(uses), "met": bool(uses) and said / len(uses) >= 0.8}
    out["H24"] = {"early_mean": mean("early_80"), "not_recovered_as_predicted": mean("early_80") < 0.75}
    out["H25"] = {"seeds_with_chart_feature": false, "met": false <= 2}
    return out


def _plain(readouts: dict) -> dict:
    return {k.replace("_", ""): v for k, v in readouts.items()}


def e2e(seed: int = 500, n: int = 80) -> dict:
    from playbook.config import Settings
    from playbook.scenarios import simulate

    visits = curve.make_visits(n, seed)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        settings = Settings(_env_file=None)
        dirs = [simulate(curve.visit_scenario(v, "plateau", f"visit{i:03d}"), settings, root / f"visit{i:03d}") for i, v in enumerate(visits)]
        rows = pool(dirs, chart_region=curve.REGION)
    truth = [v.stop("plateau") for v in visits]
    return {"seed": seed, "decisions": len(rows), "outcomes_right": sum((d.outcome != NONE) == t for d, t in zip(rows, truth)),
            "readouts_right": sum(_plain(d.readouts) == _plain(v.readouts()) for d, v in zip(rows, visits)),  # OCR may drop a space in a label
            "held_out": held_out(rows), "used": sorted(used(rows))}


def _plain_json(o):
    return o.item() if hasattr(o, "item") else str(o)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "dev"
    result = {"dev": dev, "test": test, "e2e": e2e}[what]()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{what}.json").write_text(json.dumps(result, indent=1, default=_plain_json), encoding="utf-8")
    print(json.dumps(result, indent=1, default=_plain_json))
