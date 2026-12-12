"""The whole loop at the command line, and on a machine without the recording packages."""

import csv
import json
import subprocess
import sys

import pytest

from playbook import __main__ as cli
from playbook import review, store
from playbook.judgment import ASK
from tests.test_beta_loop import home, sim_checks  # noqa: F401


def write_csv(path, checks):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["run", "time", "action", "spikes", "batch_size", "loss"])
        for c in checks:
            w.writerow([c["run"], c["time"], c["outcome"], *c["readouts"].values()])


def test_log_learn_review_judge_correct_learn_again(home, tmp_path, capsys):
    write_csv(tmp_path / "checks.csv", sim_checks(70))
    assert cli.main(["ingest", str(tmp_path / "checks.csv")]) == 0 and cli.main(["learn"]) == 0
    assert cli.main(["review", "--approve-all", "--yes"]) == 0
    capsys.readouterr()
    before = {r["key"]: r["status"] for r in store.read_judgment()["judgment"]["rules"]}
    assert set(before.values()) == {"approved"}
    assert cli.main(["judge", "--readouts", '{"spikes": 3, "batch_size": 256, "loss": 1}', "--first-check"]) == 0
    first = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert first["reviewed"] is True and first["outcome"] != ASK
    # the engineer's habit changes: from now on one spike is already enough to stop
    for i in range(20):
        assert cli.main(["log", "--run", f"n{i:02d}", "spikes=1", "batch_size=256", "loss=1.0", "--did", "Stop run"]) == 0
    assert cli.main(["learn"]) == 0
    after = {r["key"]: r["status"] for r in store.read_judgment()["judgment"]["rules"]}
    assert "unreviewed" in after.values()
    assert all(after[k] == "approved" for k in after if k in before), "an identical rule keeps its review"
    assert any(k not in before for k in after), "a rule that changed is a different rule"
    capsys.readouterr()
    asked = []
    for run in sorted({c["run"] for c in store.read_checks() if c["run"].startswith("r")}):
        first_check = min((c for c in store.read_checks() if c["run"] == run), key=lambda c: c["time"])
        assert cli.main(["judge", "--readouts", json.dumps(first_check["readouts"]), "--first-check"]) == 0
        asked.append(json.loads(capsys.readouterr().out.splitlines()[-1]))
    assert any(a["outcome"] == ASK and "unreviewed" in a["reason"] for a in asked), asked
    assert cli.main(["agents-md", str(tmp_path / "CLAUDE.md")]) == 0 and "playbook:begin" in (tmp_path / "CLAUDE.md").read_text(encoding="utf-8")
    assert cli.main(["mcp", "--install"]) == 0 and "claude mcp add" in capsys.readouterr().out


def test_the_whole_command_line_runs_with_the_recording_packages_absent(tmp_path):
    write_csv(tmp_path / "checks.csv", sim_checks(70))
    code = f"""
import sys
for m in ('cv2', 'numpy', 'openai', 'streamlit', 'PIL', 'mss', 'pynput'):
    sys.modules[m] = None   # as if not installed
from playbook.__main__ import main
import playbook.pilot, playbook.review
steps = [['ingest', {str(tmp_path / 'checks.csv')!r}], ['learn'], ['review', '--approve-all', '--yes'],
         ['judge', '--readouts', '{{"spikes": 3, "batch_size": 256, "loss": 1}}', '--first-check'],
         ['log', '--run', 'x1', 'spikes=2', '--did', 'nothing'], ['agents-md', {str(tmp_path / 'CLAUDE.md')!r}], ['mcp', '--install']]
for s in steps:
    code = main(s)
    assert code == 0, (s, code)
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**__import__("os").environ, "PLAYBOOK_HOME": str(tmp_path / "home")})
    assert done.returncode == 0, done.stderr[-800:] + done.stdout[-400:]
    assert "Traceback" not in done.stderr
