"""The packaged sample, `playbook sample`, and `playbook data`."""

import csv
import io
import sys
from pathlib import Path

import pytest

from playbook import __main__ as cli
from playbook import learn, mcp_server, review, store
from tests.test_beta_loop import home  # noqa: F401


def test_the_sample_file_is_what_the_committed_script_writes(tmp_path):
    sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
    import make_sample

    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["run", "time", "action", "spikes", "batch_size", "loss", "simulated"])
    w.writerows(make_sample.make())
    assert store.sample_text() == buf.getvalue()


def test_the_sample_looks_like_runs_and_is_labelled_simulated():
    rows = list(csv.DictReader(io.StringIO(store.sample_text())))
    assert 95 <= len(rows) <= 105 and len({r["run"] for r in rows}) == 10 and {r["simulated"] for r in rows} == {"yes"}
    sizes = [int(r["batch_size"]) for r in rows]
    assert min(sizes) >= 128 and max(sizes) <= 1024
    steps = [(int(a["batch_size"]) - int(b["batch_size"])) for a, b in zip(rows, rows[1:]) if a["run"] == b["run"]]
    assert any(s > 0 for s in steps) and any(s < 0 for s in steps)  # up and down, not only doubling
    assert all(r["run"].startswith(store.SAMPLE_PREFIX) for r in rows)


def test_the_sample_command_refuses_to_overwrite_and_says_it_is_simulated(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["sample"]) == 0
    assert "SIMULATED" in capsys.readouterr().out and (tmp_path / "sample_checks.csv").exists()
    before = (tmp_path / "sample_checks.csv").read_bytes()
    (tmp_path / "sample_checks.csv").write_text("mine", encoding="utf-8")
    assert cli.main(["sample"]) == 1 and "already exists" in capsys.readouterr().err
    assert (tmp_path / "sample_checks.csv").read_text(encoding="utf-8") == "mine" and before


def test_learning_from_the_sample_finds_the_planted_rule_and_no_thin_rule(home, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["sample"]) == 0 and cli.main(["ingest", "sample_checks.csv"]) == 0 and cli.main(["learn"]) == 0
    out = capsys.readouterr().out
    assert "Ignored columns (not numbers): simulated" in out and "SIMULATED" in out
    rules = store.read_judgment()["judgment"]["rules"]
    assert [(r["when"], r["then"]) for r in rules][:2] == [(["spikes <= 1.5"], "none"), (["spikes > 1.5", "changed_batch_size <= 0.5"], "Stop run")]
    assert not any(r["thin_evidence"] for r in rules) and all(int(r["support"].split("/")[0]) / int(r["support"].split("/")[1]) >= 0.8 for r in rules)
    assert store.read_judgment()["judgment"]["basis"]["includes_sample"] is True


def test_sample_checks_are_easy_to_remove_without_touching_the_engineers_own(home, tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cli.main(["sample"]), cli.main(["ingest", "sample_checks.csv"])
    for i in range(8):
        store.log_check(f"mine{i % 2}", {"spikes": i % 4, "batch_size": 256}, "Stop run" if i % 4 >= 2 else "none")
    capsys.readouterr()
    assert cli.main(["learn"]) == 0 and "mixed with your own" in capsys.readouterr().out
    note = mcp_server.advise({"spikes": 1, "batch_size": 256}, first_check=True)["note"]
    assert "simulated sample" in note
    assert cli.main(["data"]) == 0 and "SIMULATED" in capsys.readouterr().out
    assert cli.main(["data", "--delete-sample"]) == 0
    runs = {c["run"] for c in store.read_checks()}
    assert runs == {"mine0", "mine1"} and store.read_judgment() is None and not (home / "reviews.json").exists()
    capsys.readouterr()
    assert cli.main(["data", "--delete-sample"]) == 0 and "no sample checks" in capsys.readouterr().out


def test_data_delete_removes_only_the_stores_own_files_and_asks_first(home, capsys):
    store.log_check("r1", {"spikes": 1}, "none")
    (home / "notes.txt").write_text("keep me", encoding="utf-8")
    (home / "checks.jsonl.lock").write_text("", encoding="utf-8")
    (home / "judgment.prev.json").write_text("{}", encoding="utf-8")
    assert cli.main(["data", "--delete"]) == 1 and "keyboard" in capsys.readouterr().err and (home / "checks.jsonl").exists()
    assert cli.main(["data", "--delete", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "checks.jsonl" in out and "judgment.prev.json" in out and "checks.jsonl.lock" in out
    assert sorted(p.name for p in home.iterdir()) == ["notes.txt"]
    assert cli.main(["data", "--delete", "--yes"]) == 0 and "Nothing is stored" in capsys.readouterr().out


def test_data_with_nothing_stored_says_so(home, capsys):
    assert cli.main(["data"]) == 0 and "Nothing is stored" in capsys.readouterr().out
