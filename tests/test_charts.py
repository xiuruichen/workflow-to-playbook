"""Chart features (amendment 12), on development seeds only."""

import json

import numpy as np
import pytest

from playbook import charts, curve, pilot, replay
from playbook.decisions import Decision, add_context, add_ratios, load_decisions, save_decisions


def test_features_of_known_series():
    flat_end = np.concatenate([np.linspace(0.9, 0.3, 60), np.full(40, 0.3)])
    falling = np.linspace(0.9, 0.1, 100)
    assert charts.features(flat_end)["chart_plateau_len"] >= 40
    assert charts.features(falling)["chart_plateau_len"] < 10
    spiky = falling.copy()
    spiky[[20, 50]] += 0.1
    assert charts.features(spiky)["chart_spikes"] == 2


@pytest.mark.parametrize("seed", [600, 601])
def test_pixels_agree_with_the_plotted_series(seed):
    for v in curve.make_visits(6, seed):
        got, want = charts.read(curve.screen(v), curve.REGION), charts.features(v.series)
        assert abs(got["chart_plateau_len"] - want["chart_plateau_len"]) <= 3
        assert abs(got["chart_slope_tail"] - want["chart_slope_tail"]) < 0.001


def test_no_line_gives_no_features():
    assert charts.read(np.full((200, 300, 3), 255, np.uint8), (0, 0, 300, 200)) == {}
    assert charts.read(np.full((200, 300, 3), 255, np.uint8), (500, 500, 600, 600)) == {}


def test_chart_features_get_no_context_or_ratios_and_survive_the_log(tmp_path):
    rows = [Decision(f"v{i}", i, i + 10, None, {"epoch": 10.0 + i, "temp": 70.0}, "none", chart={"chart_plateau_len": 5.0 + i})
            for i in range(3)]
    add_ratios(add_context(rows))
    assert rows[2].features["chart_plateau_len"] == 7.0
    assert not [k for k in rows[2].features if "chart_" in k and k != "chart_plateau_len"]
    save_decisions(rows, tmp_path / "d.jsonl")
    assert load_decisions(tmp_path / "d.jsonl")[1].chart == {"chart_plateau_len": 6.0}


def test_a_chart_rule_without_the_chart_value_asks_a_human():
    judgment = {"basis": {"observed_ranges": {}}, "rules": [{"when": ["chart_plateau_len <= 32"], "then": "none", "support": "1/1"},
                                                           {"when": ["always"], "then": "stop", "support": "1/1"}]}
    assert replay.evaluate_rules(judgment, {}, {})["outcome"] == replay.ASK
    assert replay.evaluate_rules(judgment, {"chart_plateau_len": 50.0}, {})["outcome"] == "stop"


def test_chart_features_are_matched_by_whole_words():
    assert not pilot._mentioned("chart_plateau_len", "I check for silent failures")
    assert not pilot._mentioned("chart_slope_tail", "I check every detail")
    assert pilot._mentioned("chart_plateau_len", "I stop when the curve goes flat")


def test_the_curve_pilot_flags_a_shape_cue_the_person_did_not_mention(tmp_path):
    cases = pilot.make_cases("curve", 60, 600)
    assert "c.series" in pilot.render_html(cases, "curve", 600)
    log = [{**c, "index": i, "dwell_s": 9.0, "choice": "act" if charts.features(c["series"])["chart_spikes"] else "leave"}
           for i, c in enumerate(cases)]
    (tmp_path / "log.json").write_text(json.dumps({"meta": {"act": "Stop"}, "stated_rule": "I stop late epochs.", "cases": log}))
    decisions, raw = pilot.load_log(tmp_path / "log.json")
    assert "The fit uses `chart_spikes`: **you did not mention it.**" in pilot.report(decisions, raw)
    assert pilot._mentioned("chart_fall50_at", "it dropped early") and not pilot._mentioned("chart_slope_q2", "look at the chart")


def test_loose_words_do_not_count_as_naming_a_shape():
    for feature, said in (("chart_max_rise", "it looks risky"), ("chart_slope_q4", "it looks risky"), ("chart_fall50_at", "I stop late epochs."),
                          ("chart_end", "I spend time on it"), ("chart_start", "I start by looking")):
        assert not pilot._mentioned(feature, said), feature


def test_repeat_cases_keep_their_curve_and_the_interview_draws_it(tmp_path):
    cases = pilot.make_cases("curve", 60, 601)
    assert any(a["series"] == b["series"] for a, b in zip(cases, cases[1:]))
    log = [{**c, "index": i, "dwell_s": 9.0, "choice": "act" if i % 7 == 0 else "leave"} for i, c in enumerate(cases)]
    (tmp_path / "log.json").write_text(json.dumps({"meta": {"act": "Stop"}, "cases": log}))
    decisions, _ = pilot.load_log(tmp_path / "log.json")
    said: list[str] = []
    pilot.ask_loop(decisions, tmp_path / "a.jsonl", ask=lambda _: "", say=said.append,
                   curves={f"case{i:03d}": c["series"] for i, c in enumerate(cases)})
    text = "\n".join(said)
    assert "The curve of this case:" in text and "chart_rough" not in text
    assert pilot._shape([0.1, 0.2]) == {} and pilot._shape([None] * 100) == {}


def test_bumps_of_any_width_are_counted():
    y = np.full(100, 0.3)
    y[20] += 0.1
    y[50:70] += 0.1 * np.sin(np.linspace(0, np.pi, 20))
    y[80] += 0.02
    assert pilot.bumps(list(y)) == 2
    assert pilot._mentioned("chart_bumps", "less than 2 bumps of any sort")
