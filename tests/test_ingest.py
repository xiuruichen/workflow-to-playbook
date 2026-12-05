import csv

import pytest

from playbook import induce, mlsim
from playbook.ingest import ingest_csv
from playbook.mlfeatures import drifting, spike_count
from playbook.security import redact


def _write(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


def test_ingest_inline_and_separate_actions(tmp_path):
    _write(tmp_path / "m.csv", [[1, 0, 256], [2, 3, 256], [3, 3, 512]], ["step", "Spikes", "Batch Size"])
    _write(tmp_path / "a.csv", [[2.5, "Stop run"]], ["time", "action"])
    ds = ingest_csv(tmp_path / "m.csv", tmp_path / "a.csv")
    assert [d.outcome for d in ds] == ["none", "Stop run", "none"]
    assert ds[2].features["changed_batch_size"] == 1.0 and "spikes" in ds[0].readouts


def test_ingest_requires_time_column(tmp_path):
    _write(tmp_path / "m.csv", [[1, 2]], ["a", "b"])
    with pytest.raises(ValueError):
        ingest_csv(tmp_path / "m.csv")


def test_ingested_rule_matches_simulator(tmp_path):
    runs = mlsim.make_runs(60, "T2", 0)
    ds = mlsim.decisions_for(runs, "T2", "senior", 0)
    rows = [[i, d.readouts["spikes"], d.readouts["batch_size"], d.readouts["loss"], "Stop run" if d.outcome != "none" else ""]
            for i, d in enumerate(ds)]
    _write(tmp_path / "m.csv", rows, ["step", "spikes", "batch_size", "loss", "action"])
    again = ingest_csv(tmp_path / "m.csv")
    tree = induce.fit(again[:42])
    assert induce.accuracy(tree, again[42:]) >= 0.85


def test_drifting_values_are_dropped_from_simulated_features():
    ds = mlsim.decisions_for(mlsim.make_runs(60, "T4", 0), "T4", "senior", 0)
    assert "loss" in drifting(ds) and "loss" not in ds[5].features and "spikes" in ds[5].features


def test_spike_count():
    assert spike_count([1.0] * 9 + [9.0]) == 1 and spike_count([1.0, 1.1, 0.9, 1.0]) == 0


def test_redact_removes_secrets_but_keeps_text():
    text = ("export WANDB_API_KEY=0123456789abcdef0123456789abcdef01234567 hf_abcdefghijklmnopqrstuvwx "
            "AKIAABCDEFGHIJKLMNOP sk-abcdefghijklmnopqrstu token=abcdefgh12345 stop run 7")
    out = redact(text)
    for bad in ("0123456789abcdef", "hf_abcdef", "AKIAABCDEF", "sk-abcdef", "abcdefgh12345"):
        assert bad not in out
    assert "stop run 7" in out
