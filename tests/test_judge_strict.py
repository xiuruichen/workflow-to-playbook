"""`judge` asks a human when it does not know, instead of falling through to a confident wrong answer."""

import json
import subprocess
import sys

import pytest

from playbook import judgment as jd
from playbook.judgment import ASK, InputError, judge


def rule(when, then, support="12/12", **extra):
    return {"when": when, "then": then, "support": support, "thin_evidence": int(support.split("/")[1]) < 5, **extra}


def make(rules, ranges=None, facts=()):
    return {"basis": {"observed_ranges": ranges or {}}, "rules": rules,
            "stated_by_person": [{"fact": f, "reason": "", "decisions_tagged": 3, "asked_at": None} for f in facts], "unexplained": []}


APPROVED = {"status": "approved"}
# "stop at 2+ spikes unless the batch size just changed", reviewed
SPIKES = make([rule(["spikes > 1.5", "changed_batch_size <= 0.5"], "Stop run", **APPROVED), rule(["always"], "none", "20/20", **APPROVED)],
              {"spikes": [0, 6], "batch_size": [128, 1024]})


def test_a_missing_readout_asks_and_names_it():
    out = judge(SPIKES, {"batch_size": 512}, previous={"batch_size": 512})
    assert out["outcome"] == ASK and out["rule"] == "spikes > 1.5 and changed_batch_size <= 0.5"
    assert out["missing"] == ["readout spikes"] and set(out) >= {"outcome", "suggested", "rule", "reason", "missing", "unrecognised"}
    assert judge(SPIKES, {"batch_size": 512}, previous={"batch_size": 512}, policy="research")["outcome"] == "none"  # the old, confident answer


def test_names_are_normalised_and_unmatched_names_are_reported():
    out = judge(SPIKES, {"Spikes": 0, "Batch size": 512, "Learning Rate": 3e-4}, previous={"batch_size": 512})
    assert out["outcome"] == "none" and out["unrecognised"] == ["Learning Rate"]


def test_an_unknown_change_asks_instead_of_stopping_the_run():
    out = judge(SPIKES, {"spikes": 3, "batch_size": 512})
    assert out["outcome"] == ASK and "previous value of batch_size" in out["missing"]
    assert judge(SPIKES, {"spikes": 3, "batch_size": 512}, previous={"batch_size": 512})["outcome"] == "Stop run"
    assert judge(SPIKES, {"spikes": 3, "batch_size": 256}, previous={"batch_size": 512})["outcome"] == "none"
    assert judge(SPIKES, {"spikes": 3, "batch_size": 512}, first_check=True)["outcome"] == "Stop run"  # a first check changed nothing


def test_a_rule_that_cannot_fire_is_skipped_even_if_another_part_is_unknown():
    assert judge(SPIKES, {"spikes": 0})["outcome"] == "none"  # spikes <= 1.5 is false, so the batch size does not matter


def test_a_fact_nobody_stated_is_unknown_not_false():
    j = make([rule(["loss > 2", "warmup <= 0.5"], "Stop run", **APPROVED), rule(["always"], "none", "20/20", **APPROVED)], {"loss": [0, 9]}, facts=["warmup"])
    out = judge(j, {"loss": 5})
    assert out["outcome"] == ASK and out["missing"] == ["fact warmup (true or false)"]
    assert judge(j, {"loss": 5}, facts={"warmup": False})["outcome"] == "Stop run"
    assert judge(j, {"loss": 5}, facts={"Warmup": True})["outcome"] == "none"
    assert judge(j, {"loss": 1})["outcome"] == "none"


def test_a_thin_or_poor_fit_rule_asks_with_its_action_as_the_suggestion():
    for support in ("3/3", "9/12"):
        j = make([rule(["spikes > 1.5"], "Stop run", support, **APPROVED), rule(["always"], "none", "20/20", **APPROVED)])
        out = judge(j, {"spikes": 3})
        assert out["outcome"] == ASK and out["suggested"] == "Stop run" and out["rule"] == "spikes > 1.5", support


def test_only_approved_rules_drive_the_answer_and_a_rejected_rule_does_not_fall_through():
    base = [rule(["spikes > 1.5"], "Stop run"), rule(["always"], "none", "20/20", **APPROVED)]
    for status in ("unreviewed", "rejected"):
        base[0]["status"] = status
        out = judge(make(base), {"spikes": 3})
        assert out["outcome"] == ASK and out["suggested"] == "Stop run" and status in out["reason"]
    base[0]["status"] = "approved"
    out = judge(make(base), {"spikes": 3})
    assert out["outcome"] == "Stop run" and out["reviewed"] is True and out["suggested"] is None


def test_a_rule_from_an_old_export_has_no_status_and_is_applied_but_marked_unreviewed():
    j = make([rule(["spikes > 1.5"], "Stop run"), rule(["always"], "none", "20/20")])
    out = judge(j, {"spikes": 3})
    assert out["outcome"] == "Stop run" and out["reviewed"] is False
    assert judge(j, {})["outcome"] == ASK  # missing and thin checks still apply


def test_the_range_check_follows_the_feature_the_rule_uses():
    ratio = make([rule(["train_loss/val_loss > 1.2"], "Stop run", **APPROVED), rule(["always"], "none", "20/20", **APPROVED)],
                 {"train_loss": [0.1, 2], "val_loss": [0.2, 2]})
    ratio["basis"]["feature_ranges"] = {"train_loss/val_loss": [0.5, 1.6]}
    assert judge(ratio, {"train_loss": 9, "val_loss": 8})["outcome"] == "none"  # the parts drifted, the ratio did not
    out = judge(ratio, {"train_loss": 1.0, "val_loss": 0.3})
    assert out["outcome"] == ASK and "outside the range" in out["reason"] and "train_loss/val_loss" in out["reason"]
    old = make(ratio["rules"], {"train_loss": [0.1, 2], "val_loss": [0.2, 2]})  # an old export only has the parts
    assert judge(old, {"train_loss": 9, "val_loss": 8})["outcome"] == ASK
    assert judge(old, {"train_loss": 1.0, "val_loss": 0.9})["outcome"] == "none"
    assert judge(old, {"train_loss": 1.0, "val_loss": 0})["outcome"] == ASK  # a ratio with a zero denominator is unknown


@pytest.mark.parametrize("bad", ["3", None, float("nan"), float("inf"), True, [1], {"a": 1}])
def test_wrong_typed_readouts_are_an_error_not_an_answer(bad):
    with pytest.raises(InputError):
        judge(SPIKES, {"spikes": bad, "batch_size": 512})


def test_wrong_typed_other_inputs_are_errors():
    for kw in ({"previous": [1, 2]}, {"previous": {"batch_size": "x"}}, {"cats": {"vendor": 3}}, {"facts": {"warmup": "yes"}}):
        with pytest.raises(InputError):
            judge(SPIKES, {"spikes": 3}, **kw)
    with pytest.raises(InputError):
        judge(SPIKES, ["spikes", 3])
    with pytest.raises(InputError):
        judge(SPIKES, {"spikes": 3}, policy="nonsense")


def test_the_cli_says_what_is_wrong_instead_of_a_traceback(tmp_path, capsys):
    from playbook import __main__ as cli

    path = tmp_path / "skill.json"
    path.write_text(json.dumps({"judgment": SPIKES}), encoding="utf-8")
    for readouts in ('{"spikes": "3"}', "not json", "[1]", '{"spikes": null}'):
        assert cli.main(["judge", "--rules", str(path), "--readouts", readouts]) == 1, readouts
        err = capsys.readouterr().err
        assert err.strip() and "Traceback" not in err
    assert cli.main(["judge", "--rules", str(tmp_path / "missing.json"), "--readouts", "{}"]) == 1
    assert cli.main(["judge", "--rules", str(path), "--readouts", '{"spikes": 3, "batch_size": 512}', "--first-check", "--facts", "{}"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["outcome"] == "Stop run"


def test_strict_and_research_agree_on_complete_data_when_the_rules_are_well_supported_and_approved():
    pytest.importorskip("numpy", reason="study.py needs the record extra")
    from playbook import replay, study
    from playbook.skill import build_judgment

    ds = study.build(study.domains()["service"], 80, 100, ratios=True).decisions
    j = build_judgment(ds[:56], None)
    for r in j["rules"]:
        r.update(status="approved", support="30/30", thin_evidence=False)
    compared = 0
    for i, d in enumerate(ds[56:]):
        previous = ds[55 + i].readouts
        strict = judge(j, d.readouts, d.cats, previous)
        old = judge(j, d.readouts, d.cats, previous, policy="research")
        if strict["outcome"] != ASK:
            assert strict["outcome"] == old["outcome"], d.readouts
            compared += 1
        else:
            assert "outside the range" in strict["reason"] or old["outcome"] == ASK
    assert compared >= 10


def test_a_fitted_judgment_records_the_range_of_each_ratio_it_uses():
    pytest.importorskip("numpy", reason="study.py needs the record extra")
    from playbook import study
    from playbook.skill import build_judgment

    ds = study.build(study.domains()["service"], 80, 100, ratios=True).decisions
    j = build_judgment(ds, None)
    ratios = {f for r in j["rules"] for c in r["when"] if "/" in (f := c.split()[0])}
    assert ratios and all(f in j["basis"]["feature_ranges"] for f in ratios)
    assert not any("/" in n for n in j["basis"]["observed_ranges"])  # the text and research reader only ever saw on-screen names


def test_the_judge_module_answers_in_a_fresh_process_without_heavy_imports(tmp_path):
    code = ("import sys\nfrom playbook.judgment import judge\n"
            f"print(judge({SPIKES!r}, {{'spikes': 3}})['outcome'])\n"
            "assert 'cv2' not in sys.modules and 'numpy' not in sys.modules\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0 and done.stdout.strip() == ASK, done.stderr[-500:]


def test_the_judgment_text_for_models_is_unchanged_by_the_new_options():
    j = {"basis": {"decisions": 40, "sessions": 3, "fits_observed_decisions": 0.9, "accuracy_on_later_decisions": None, "observed_ranges": {"spikes": [0, 5]}},
         "rules": [{"when": ["spikes > 1.5", "changed_batch_size <= 0.5", "vendor=known > 0.5", "a/b > 2"], "then": "Stop run", "support": "9/10", "thin_evidence": False},
                   {"when": ["always"], "then": "none", "support": "3/3", "thin_evidence": True}],
         "stated_by_person": [{"fact": "warmup", "reason": "it was warming up", "decisions_tagged": 2, "asked_at": None}],
         "unexplained": [{"session": "s", "at_s": 1.0, "did": "x", "rule_expected": "y", "saw": {}}]}
    expected = ('## Judgment calls\n\nWhen to act, learned from 40 of this person\'s decisions across 3 recording(s), including the times they chose to do nothing. The rules below fit 90% of those decisions. They are a hypothesis about one person\'s habits, not a policy.\nTo apply them exactly, do not compare thresholds yourself: run `python -m playbook judge --rules skill.json --readouts \'{"name": value, ...}\'` (add `--cats` for words on screen and `--previous` for the readouts at the previous check). It returns the outcome, the rule that fired, and whether to ask a human instead.\n\nIn the rules, `changed_x` means: the value of x differs from what it was at the previous check (1 = changed, 0 = not). It is not shown on the current screen; compare with the earlier check or ask.\n\n`label=word > 0.5` means the screen shows that word for that label (here: `vendor=known`); `label=word <= 0.5` means it shows a different word or none.\n\n`a/b` in a condition is the on-screen value of a divided by the on-screen value of b (a rate), not a label on the screen.\n\n- If `spikes > 1.5` and `changed_batch_size <= 0.5` and `vendor=known > 0.5` and `a/b > 2`: **Stop run** (seen 9/10).\n- If `always`: **leave it alone (take no action)** (seen 3/3) (few examples: treat as a hint).\n\nWhat the person said about their own reasons:\n\n- warmup: "it was warming up"\n\n**Ask a human first** when:\n\n- a value is outside what was observed (spikes 0\u20135), or the situation involves something not listed above;\n- the rule that applies has few examples, or it would take an action that is hard to undo;\n- the situation resembles one of the 1 decision(s) the rules could not explain: s (did x, rules expected y)\n')
    assert "\n".join(jd._judgment_md(j)) == expected
