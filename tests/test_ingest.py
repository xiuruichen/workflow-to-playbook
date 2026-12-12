import csv

import pytest

from playbook import induce, mlsim
from playbook import learn, store
from playbook.ingest import ingest
from playbook.mlfeatures import drifting, spike_count
from playbook.security import redact


def _write(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerows(rows)


def test_ingest_inline_and_separate_actions(tmp_path, monkeypatch):
    """The older rule (every metrics row is a check, a blank action means none) was replaced: a blank action now means nobody looked."""
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "home"))
    _write(tmp_path / "m.csv", [[1, 0, 256], [2, 3, 256], [3, 3, 512]], ["step", "Spikes", "Batch Size"])
    _write(tmp_path / "a.csv", [[2.5, "Stop run"], [3.5, "none"]], ["time", "action"])
    ingest(tmp_path / "m.csv", tmp_path / "a.csv")
    ds = learn.to_decisions(store.read_checks())
    assert [d.outcome for d in ds] == ["Stop run", "none"]
    assert ds[1].features["changed_batch_size"] == 1.0 and "spikes" in ds[0].readouts


def test_ingest_requires_time_column(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "home"))
    _write(tmp_path / "m.csv", [[1, 2]], ["a", "b"])
    with pytest.raises(store.UserError):
        ingest(tmp_path / "m.csv")


def test_ingested_rule_matches_simulator(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "home"))
    runs = mlsim.make_runs(60, "T2", 0)
    ds = mlsim.decisions_for(runs, "T2", "senior", 0)
    rows = [["r1", i, d.readouts["spikes"], d.readouts["batch_size"], d.readouts["loss"], "Stop run" if d.outcome != "none" else "none"]
            for i, d in enumerate(ds)]
    _write(tmp_path / "m.csv", rows, ["run", "step", "spikes", "batch_size", "loss", "action"])
    ingest(tmp_path / "m.csv")
    again = learn.to_decisions(store.read_checks())
    tree = induce.fit(again[:42])
    assert induce.accuracy(tree, again[42:]) >= 0.85


def test_spike_count():
    assert spike_count([1.0] * 9 + [9.0]) == 1 and spike_count([1.0, 1.1, 0.9, 1.0]) == 0


def test_redact_removes_secrets_but_keeps_text():
    text = ("export WANDB_API_KEY=0123456789abcdef0123456789abcdef01234567 hf_abcdefghijklmnopqrstuvwx "
            "AKIAABCDEFGHIJKLMNOP sk-abcdefghijklmnopqrstu token=abcdefgh12345 stop run 7")
    out = redact(text)
    for bad in ("0123456789abcdef", "hf_abcdef", "AKIAABCDEF", "sk-abcdef", "abcdefgh12345"):
        assert bad not in out
    assert "stop run 7" in out
