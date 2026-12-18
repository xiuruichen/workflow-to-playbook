"""The judging core must import without OpenCV, numpy, openai, streamlit or mcp, so a light install works."""

import subprocess
import sys

import pytest

HEAVY = ("cv2", "numpy", "openai", "streamlit", "mcp", "PIL")
LIGHT_MODULES = ("judgment", "decisions", "frames", "induce", "elicit", "rulelist", "knowledge", "mlfeatures", "mlsim", "security")


def test_the_core_modules_import_without_the_heavy_packages():
    code = ("import sys, importlib\n"
            f"for m in {LIGHT_MODULES!r}:\n    importlib.import_module('playbook.' + m)\n"
            f"loaded = [m for m in {HEAVY!r} if m in sys.modules]\n"
            "assert not loaded, loaded\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-800:]


def test_old_import_places_still_work():
    pytest.importorskip("numpy", reason="skill.py imports the recording code (the record extra)")
    from playbook import judgment, replay, skill

    assert skill.build_judgment is judgment.build_judgment and skill._judgment_md is judgment._judgment_md
    assert skill.render_agents_md is judgment.render_agents_md
    assert replay.judge is judgment.judge and replay.evaluate_rules is judgment.evaluate_rules
    assert replay.situation_features is judgment.situation_features and replay.ASK == judgment.ASK


def test_the_judge_command_runs_without_loading_the_recording_tools(tmp_path):
    import json

    rules = tmp_path / "judgment.json"
    rules.write_text(json.dumps({"basis": {"observed_ranges": {}}, "rules": [
        {"when": ["always"], "then": "none", "support": "9/9", "thin_evidence": False}]}), encoding="utf-8")
    code = ("import sys\nfrom playbook.__main__ import main\n"
            f"code = main(['judge', '--rules', {str(rules)!r}, '--readouts', '{{}}'])\n"
            f"loaded = [m for m in {HEAVY!r} if m in sys.modules]\n"
            "assert code == 0 and not loaded, (code, loaded)\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-800:]


def test_packaging_metadata_matches_the_code():
    import pytest

    tomllib = pytest.importorskip("tomllib")
    from pathlib import Path

    import playbook

    meta = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8"))
    project = meta["project"]
    assert project["name"] == "workflow-to-playbook" and "version" in project["dynamic"]  # read from playbook.__version__ at build time
    assert project["scripts"]["playbook"] == "playbook.__main__:main"
    core = " ".join(project["dependencies"])
    assert "mcp" in core and "opencv" not in core and "numpy" not in core and "openai" not in core
    assert any(d.startswith("opencv-python") and "<5.1" in d for d in project["optional-dependencies"]["record"])
    assert "data/*.csv" in meta["tool"]["setuptools"]["package-data"]["playbook"]


def test_a_recording_command_without_the_extra_says_what_to_install():
    code = ("import sys\nfor m in ('cv2', 'numpy', 'mss', 'pynput'):\n    sys.modules[m] = None  # as if not installed\n"
            "from playbook.__main__ import main\nsys.exit(main(['list']))\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 1 and "workflow-to-playbook[record]" in done.stderr and "Traceback" not in done.stderr
