"""The last fix batch before release: found by running the real `claude` and by an independent check."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from playbook import __main__ as cli
from playbook import elicit, ingest as ing, learn, mcp_server, review, security, store
from playbook.decisions import Decision
from tests.test_beta_fixes import _ready
from tests.test_beta_loop import home, sim_checks  # noqa: F401

WHEEL = f"https://github.com/xiuruichen/workflow-to-playbook/releases/download/v{cli.__version__}/workflow_to_playbook-{cli.__version__}-py3-none-any.whl"


def say_into(lines):
    return lambda *a: lines.append(" ".join(str(x) for x in a))


# ---------------------------------------------------------------- A: found with the real claude

def test_install_line_puts_an_option_between_env_and_the_name_and_registers_for_every_project(monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", "/data/pb")
    line = mcp_server.install_command("/usr/bin/python3")
    assert line == 'claude mcp add --env PLAYBOOK_HOME="/data/pb" --transport stdio --scope user playbook "--" "/usr/bin/python3" -c "' + mcp_server.BOOT + '" mcp'
    monkeypatch.delenv("PLAYBOOK_HOME")
    assert mcp_server.install_command("/usr/bin/python3") == 'claude mcp add --transport stdio --scope user playbook "--" "/usr/bin/python3" -c "' + mcp_server.BOOT + '" mcp'


def test_install_hint_removes_with_the_same_scope(home, capsys):
    assert cli.main(["mcp", "--install"]) == 0
    assert "claude mcp remove playbook -s user" in capsys.readouterr().out


def test_a_new_action_label_is_named_back_to_the_agent_and_the_engineer(home, capsys):
    store.log_check("r1", {"spikes": 3}, "Stop run")
    first = mcp_server.record("r1", {"spikes": 3}, "Stop run")
    assert "label" not in first["note"].lower() or "new" not in first["note"].lower()
    got = mcp_server.record("r1", {"spikes": 4}, "killed run")
    assert "new action label" in got["note"].lower() and "Stop run" in got["note"] and "existing label" in got["note"]
    assert "existing label" in mcp_server.LOG_DOC
    assert cli.main(["log", "--run", "r2", "spikes=5", "--did", "restarted"]) == 0
    out = capsys.readouterr().out
    assert "new action label" in out.lower() and "Stop run" in out
    assert cli.main(["log", "--run", "r2", "spikes=5", "--did", "stop run"]) == 0 and "new action label" not in capsys.readouterr().out.lower()
    assert "killed run" in {c["outcome"] for c in store.read_checks()}  # never renamed silently


def test_review_lets_the_engineer_map_an_agent_reported_label_to_an_existing_one(home):
    for i in range(6):
        store.log_check(f"r{i}", {"spikes": i}, "Stop run" if i > 2 else "none")
    store.log_check("r9", {"spikes": 9}, "killed run", source="agent-reported", confirmed=False)
    said, answers = [], iter(["y", "Stop run"])
    review.confirm_agent_checks(lambda p: next(answers), say_into(said))
    mapped = [c for c in store.read_checks() if c["run"] == "r9"][0]
    assert mapped["outcome"] == "Stop run" and mapped["confirmed"] is True
    assert any("killed run" in s and "Stop run" in s for s in said)
    store.log_check("r10", {"spikes": 9}, "killed run", source="agent-reported", confirmed=False)
    answers = iter(["y", ""])  # Enter keeps the agent's label
    review.confirm_agent_checks(lambda p: next(answers), lambda *a: None)
    assert [c for c in store.read_checks() if c["run"] == "r10"][0]["outcome"] == "killed run"
    store.log_check("r11", {"spikes": 9}, "dropped run", source="agent-reported", confirmed=False)
    answers = iter(["y", "not a label i know"])  # only an existing label is accepted
    review.confirm_agent_checks(lambda p: next(answers), lambda *a: None)
    assert [c for c in store.read_checks() if c["run"] == "r11"][0]["outcome"] == "dropped run"


def test_none_means_leave_the_run_alone_in_every_reader(home, capsys):
    _ready(home)
    got = mcp_server.advise({"spikes": 0, "batch_size": 256, "loss": 1}, first_check=True)
    assert got["outcome"] == "none" and got["meaning"] == "leave the run alone"
    stop = mcp_server.advise({"spikes": 4, "batch_size": 256, "loss": 1}, first_check=True)
    assert "meaning" not in stop or stop["meaning"] is None
    assert cli.main(["judge", "spikes=0", "batch_size=256", "loss=1", "--first-check"]) == 0
    out = capsys.readouterr().out
    assert "leave the run alone" in out and "Answer: none" not in out
    assert cli.main(["judge", "spikes=0", "batch_size=256", "loss=1", "--first-check", "--json"]) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["outcome"] == "none" and j["meaning"] == "leave the run alone"


# ---------------------------------------------------------------- B: from the checker

@pytest.mark.parametrize("bad", ["spikes > 1e-", "spikes > 1.2.3", "spikes > -", "spikes > 1e999", "spikes > ."])
def test_a_condition_with_a_bad_number_is_refused(bad):
    with pytest.raises(learn.LearnError):
        learn.check_conditions([bad])


def test_a_refused_edit_writes_nothing_and_a_bad_stored_entry_is_named(home):
    _ready(home)
    data, decisions = review.load()
    before = (home / "reviews.json").read_text(encoding="utf-8")
    with pytest.raises(store.UserError):
        review.set_review(data, decisions, 0, "approved", ["spikes > 1e-"])
    assert (home / "reviews.json").read_text(encoding="utf-8") == before
    reviews = json.loads(before)
    key = data["judgment"]["rules"][0]["key"]
    reviews[key] = {"status": "approved", "when": ["spikes > 1e-"]}
    (home / "reviews.json").write_text(json.dumps(reviews), encoding="utf-8")
    for command in (["review", "--list"], ["learn"]):
        assert cli.main(command) == 1
    err = subprocess.run([sys.executable, "-m", "playbook", "review", "--list"], capture_output=True, text=True, env={**__import__("os").environ, "PLAYBOOK_HOME": str(home)}).stderr
    assert "Traceback" not in err and key in err and "reviews.json" in err


def test_names_that_collide_after_normalising_are_refused_not_merged(home):
    with pytest.raises(store.UserError, match="train/loss.*train loss|train loss.*train/loss"):
        store.log_check("r1", {"train/loss": 1, "train loss": 2}, "none")
    with pytest.raises(store.UserError, match="warmup"):
        store.log_check("r1", {"warmup": 1}, "none", facts={"warmup": True})
    with pytest.raises(store.UserError):
        store.log_check("r1", {"%%%": 1}, "none")


def test_csv_columns_that_collide_or_repeat_are_refused(home, tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("run,time,action,train/loss,train_loss\nr1,1,none,1,2\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="train/loss.*train_loss"):
        ing.ingest(p)
    p.write_text("run,time,action,loss,loss\nr1,1,none,1,2\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="loss.*more than once"):
        ing.ingest(p)
    assert store.read_checks() == []


def test_a_wandb_export_imports_with_its_bookkeeping_columns_ignored(home, tmp_path):
    p = tmp_path / "w.csv"
    p.write_text("_step,_runtime,_timestamp,spikes,loss,action\n1,5,1700000000,2,1.5,Stop run\n2,9,1700000100,0,1.2,none\n", encoding="utf-8")
    out = ing.ingest(p)
    assert out.used == 2 and set(store.read_checks()[0]["readouts"]) == {"spikes", "loss"}
    assert "_runtime" in out.summary() and "bookkeeping" in out.summary()
    assert store.read_checks()[0]["time"] == 1.0  # _step is the time when there is no plain time column


def test_runs_that_differ_only_by_a_slash_are_not_merged(home, tmp_path):
    p = tmp_path / "r.csv"
    p.write_text("run,time,action,spikes\na/b,1,none,1\na-b,2,none,2\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="a/b.*a-b"):
        ing.ingest(p)
    assert store.read_checks() == []


def test_the_block_in_claude_md_names_no_rules_so_it_cannot_go_stale(home, tmp_path):
    with pytest.raises(store.UserError, match="no rules"):
        review.agents_block()
    _ready(home)
    block = review.agents_block()
    assert "judge" in block and "ask a human" in block and "spikes" not in block and "->" not in block and "approved rules" not in block.lower()
    first = review.agents_block()
    assert cli.main(["data", "--delete-sample"]) == 0 and review.agents_block() == first


def test_a_claude_md_that_is_not_utf8_is_refused_unchanged(home, tmp_path):
    _ready(home)
    target = tmp_path / "CLAUDE.md"
    target.write_bytes("caf\xe9\n".encode("latin-1"))
    with pytest.raises(store.UserError, match="UTF-8"):
        review.write_agents_md(target)
    assert target.read_bytes() == "caf\xe9\n".encode("latin-1")
    assert cli.main(["agents-md", str(target)]) == 1


def test_more_than_one_marker_pair_is_refused(home, tmp_path):
    _ready(home)
    target = tmp_path / "CLAUDE.md"
    pair = f"{review.BEGIN}\nold\n{review.END}\n"
    target.write_text(pair + "mine\n" + pair, encoding="utf-8")
    with pytest.raises(store.UserError, match="more than one"):
        review.write_agents_md(target)
    assert target.read_text(encoding="utf-8") == pair + "mine\n" + pair


def test_a_symlinked_claude_md_is_written_through(home, tmp_path):
    _ready(home)
    real = tmp_path / "real.md"
    real.write_text("mine\n", encoding="utf-8")
    link = tmp_path / "CLAUDE.md"
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("this system does not let this user make symbolic links")
    review.write_agents_md(link)
    assert link.is_symlink() and "playbook:begin" in real.read_text(encoding="utf-8")


@pytest.mark.parametrize("line", [
    '{"id": "x", "run": "r", "time": "soon", "readouts": {"a": 1}, "outcome": "none"}',
    '{"id": "x", "run": "r", "time": 1, "readouts": [1], "outcome": "none"}',
    '{"id": "x", "run": "r", "time": 1, "readouts": {"a": "1"}, "outcome": "none"}',
    '{"id": "x", "run": "r", "time": 1, "readouts": {"a": 1}, "outcome": 5}',
    '{"id": "x", "run": "r", "time": 1, "readouts": {"a": 1}, "outcome": "none", "words": {"v": 3}}',
    '{"id": "x", "run": "r", "time": 1, "readouts": {"a": 1}, "outcome": "none", "facts": {"w": "yes"}}',
])
def test_a_check_line_with_wrong_types_is_named_on_read(home, line):
    home.mkdir(parents=True)
    (home / "checks.jsonl").write_text(line + "\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="line 1"):
        store.read_checks()


def test_any_unexpected_error_becomes_one_sentence_and_debug_shows_the_traceback(home, monkeypatch, capsys):
    monkeypatch.setattr(store, "describe", lambda: 1 / 0)
    assert cli.main(["data"]) == 1
    err = capsys.readouterr().err
    assert "ZeroDivisionError" in err and "github.com/xiuruichen/workflow-to-playbook/issues" in err and "Traceback" not in err and err.strip().count("\n") == 0
    monkeypatch.setenv("PLAYBOOK_DEBUG", "1")
    with pytest.raises(ZeroDivisionError):
        cli.main(["data"])


def test_a_semicolon_file_with_decimal_commas_is_read_correctly(home, tmp_path):
    p = tmp_path / "s.csv"
    p.write_text("run;time;action;spikes;loss\nr1;1;Stop run;3;0,5\nr1;2;none;0;1,25\n", encoding="utf-8")
    out = ing.ingest(p)
    got = {c["time"]: c["readouts"] for c in store.read_checks()}
    assert got[1.0] == {"spikes": 3.0, "loss": 0.5} and got[2.0]["loss"] == 1.25 and ";" in out.summary()


def test_a_tab_separated_file_is_read(home, tmp_path):
    p = tmp_path / "t.tsv"
    p.write_text("run\ttime\taction\tspikes\nr1\t1\tStop run\t3\nr1\t2\tnone\t0\n", encoding="utf-8")
    assert ing.ingest(p).used == 2


def test_an_ambiguous_comma_is_refused_not_guessed(home, tmp_path):
    p = tmp_path / "a.csv"
    p.write_text('run,time,action,loss\nr1,1,none,"0,5"\n', encoding="utf-8")
    with pytest.raises(store.UserError, match="0,5"):
        ing.ingest(p)
    p.write_text("run;time;action;loss\nr1;1;none;1,234\n", encoding="utf-8")
    with pytest.raises(store.UserError, match="1,234"):
        ing.ingest(p)
    p.write_text('run,time,action,loss\nr1,1,none,"1,234"\n', encoding="utf-8")
    assert ing.ingest(p).used == 1 and store.read_checks()[0]["readouts"]["loss"] == 1234.0
    with pytest.raises(store.UserError, match="0,5"):
        store.parse_assignments(["spikes=0,5"])


def test_duplicate_rows_inside_one_file_are_stored_once_and_counted(home, tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("run,time,action,spikes\nr1,1,none,1\nr1,1,none,1\nr1,2,Stop run,3\n", encoding="utf-8")
    out = ing.ingest(p)
    assert out.added == 2 and len(store.read_checks()) == 2 and "1 duplicate" in out.summary()


def test_an_edited_rule_on_a_readout_no_rule_used_gets_a_range(home):
    _ready(home)
    data, decisions = review.load()
    assert "loss" not in data["judgment"]["basis"]["observed_ranges"]
    review.set_review(data, decisions, 0, "approved", ["loss <= 0.5"])
    j = store.read_judgment()["judgment"]
    assert "loss" in j["basis"]["observed_ranges"]
    out = mcp_server.advise({"spikes": 0, "batch_size": 256, "loss": 9999}, first_check=True)
    assert out["outcome"] == "ask a human" and "loss" in out["reason"]


def test_a_new_home_folder_is_private_but_an_existing_one_is_left_alone(tmp_path, monkeypatch):
    if sys.platform == "win32":
        pytest.skip("modes are POSIX")
    shared = tmp_path / "shared"
    shared.mkdir()
    shared.chmod(0o755)
    monkeypatch.setenv("PLAYBOOK_HOME", str(shared))
    store.log_check("r1", {"a": 1}, "none")
    assert (shared.stat().st_mode & 0o777) == 0o755
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "fresh"))
    store.log_check("r1", {"a": 1}, "none")
    assert ((tmp_path / "fresh").stat().st_mode & 0o777) == 0o700


@pytest.mark.parametrize("secret", ["sk_live_" + "a1B2c3D4e5F6g7H8i9J0", "rk_test_" + "a1B2c3D4e5F6g7H8i9J0", "AIza" + "SyA-1234567890abcdefghijklmnopqrstu"])
def test_more_key_shapes_are_redacted(secret):
    assert "[REDACTED]" in security.redact(f"key was {secret} ok") and secret not in security.redact(f"key was {secret} ok")


# ---------------------------------------------------------------- C: text

def test_the_record_hint_names_the_release_wheel_not_a_package_index():
    text = Path(cli.__file__).read_text(encoding="utf-8")
    assert cli.WHEEL_URL == WHEEL and 'pip install \\"workflow-to-playbook[record]\\"' not in text
    readme = (Path(cli.__file__).parent.parent / "README.md").read_text(encoding="utf-8")
    assert "not on PyPI" in readme


def test_the_top_level_help_leads_with_the_beta_commands_in_working_order(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    out = capsys.readouterr().out
    assert "screen recordings into Markdown" not in out
    order = [re.search(rf"^    {re.escape(c)}(\s|$)", out, re.M).start() for c in ("connect", "rules", "review", "approve", "reject", "teach", "scan", "doctor", "disconnect", "data", "sample", "log", "ingest", "learn", "judge", "mcp", "agents-md")]
    assert order == sorted(order)
    assert "research tools" in out.lower() and "record extra" in out.lower() and out.lower().index("research tools") > order[-1]


def test_the_dist_checker_uses_a_generic_personal_path_pattern():
    sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
    import check_dist

    assert check_dist.personal_path("see C:\\Users\\bob\\x") and check_dist.personal_path("/Users/bob/x") and check_dist.personal_path("/home/bob/x")
    assert not check_dist.personal_path("/home/runner/work") and not check_dist.personal_path("C:\\Users\\<name>\\x")


def test_a_number_too_large_to_use_is_refused_not_stored_as_a_word(home):
    with pytest.raises(store.UserError, match="too large"):
        store.parse_assignments(["spikes=1e999"])
    with pytest.raises(store.UserError):
        store.parse_assignments(["spikes=nan"])
    assert store.parse_assignments(["spikes=1", "vendor=known"]) == ({"spikes": 1.0}, {"vendor": "known"})


def test_a_comma_error_in_an_import_names_the_file_line_and_column(home, tmp_path):
    p = tmp_path / "g.csv"
    p.write_text('run,time,action,spikes,gpus\nr1,1,none,1,"0,1"\n', encoding="utf-8")
    with pytest.raises(store.UserError, match=r"g\.csv line 2, column 'gpus'.*0,1"):
        ing.ingest(p)
    assert store.read_checks() == []


def test_a_nan_cell_in_a_metrics_file_is_a_missing_value_not_an_error(home, tmp_path):
    p = tmp_path / "n.csv"
    p.write_text("run,time,action,spikes,loss\nr1,1,none,1,nan\nr1,2,Stop run,3,inf\n", encoding="utf-8")
    assert ing.ingest(p).used == 2 and set(store.read_checks()[0]["readouts"]) == {"spikes"}


def test_a_fact_with_the_name_of_a_readout_is_refused_by_judge(home, capsys):
    _ready(home)
    from playbook.judgment import InputError
    with pytest.raises(InputError, match="both as a readout and as a fact"):
        mcp_server.advise({"spikes": 3, "batch_size": 256}, facts={"spikes": True}, first_check=True)
    assert cli.main(["judge", "spikes=3", "batch_size=256", "--first-check", "--fact", "spikes"]) == 1
    assert "fact" in capsys.readouterr().err


def test_the_readme_example_question_asks_for_the_first_check_so_the_agent_can_answer(home):
    """The README tells Claude Code about a new run r12: with `run` alone and nothing stored, judge must ask (it never assumes a first check)."""
    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    review.approve_all(say=lambda *a: None)
    alone = mcp_server.advise({"spikes": 3, "batch_size": 256, "loss": 1}, run="r-new")
    assert alone["outcome"] == "ask a human"
    first = mcp_server.advise({"spikes": 3, "batch_size": 256, "loss": 1}, run="r-new", first_check=True)
    assert first["outcome"] == "Stop run"
    readme = (Path(cli.__file__).parent.parent / "docs" / "training-runs.md").read_text(encoding="utf-8")
    assert "first check" in readme.split("try this in Claude Code")[1].split("##")[0].lower()


@pytest.mark.parametrize("bad", [{"words": "I just killed it"}, {"facts": ["warmup"]}, {"readouts": "spikes 3"}])
def test_log_decision_given_a_sentence_instead_of_names_says_what_to_send(home, bad):
    """Live finding: Claude Code passed the engineer's sentence as `words`; the tool failed with a bare AttributeError and the decision was lost."""
    from playbook import mcp_server

    given = {"run": "r50", "readouts": {"spikes": 3}, "did": "Stop run", **bad}
    with pytest.raises(store.UserError, match="must be names with values"):
        mcp_server.record(**given)
    assert store.read_checks() == []


def test_the_tools_name_on_screen_words_unambiguously(home):
    import asyncio

    from mcp import Client

    from playbook import mcp_server

    async def schemas():
        async with Client(mcp_server.build_server()) as client:
            return {t.name: t.input_schema["properties"] for t in (await client.list_tools()).tools}

    for props in (p for p in asyncio.run(schemas()).values() if "readouts" in p):  # the judge and log tools; consult and the others take no screen words
        assert "screen_words" in props and "words" not in props  # `words` was read as "the engineer's words"


def _csv(tmp_path, text, name="n.csv"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize("cell", ["0,123", "0,500", "-0,001", "00,123"])
def test_a_decimal_comma_with_three_decimals_is_not_read_as_thousands(home, tmp_path, cell):
    """Found before release: "0,123" in a comma file was stored as 123."""
    with pytest.raises(store.UserError, match="could be a decimal comma"):
        ing.ingest(_csv(tmp_path, f'run,time,action,loss\nr,1,none,"{cell}"\n'))
    assert store.read_checks() == []


@pytest.mark.parametrize("rows", ["r;1;none;0,5\nr;2;none;1.000\n", "r;1.000;none;0,5\nr;2.000;Stop;0,6\n"])
def test_grouped_points_in_a_decimal_comma_file_are_refused(home, tmp_path, rows):
    """Found before release: 1.000 (one thousand in a decimal-comma file) was stored as 1, readout or time."""
    with pytest.raises(store.UserError, match="thousands"):
        ing.ingest(_csv(tmp_path, "run;time;action;loss\n" + rows))
    assert store.read_checks() == []


def test_the_summary_says_how_ambiguous_numbers_were_read(home, tmp_path):
    tabbed = ing.ingest(_csv(tmp_path, "run\ttime\taction\tloss\na\t1\tnone\t2.314\n", "a.tsv")).summary()
    grouped = ing.ingest(_csv(tmp_path, 'run,time,action,tokens\nb,1,none,"1,234"\n')).summary()
    assert [c["readouts"] for c in store.read_checks()] == [{"loss": 2.314}, {"tokens": 1234.0}]
    assert "2.314" in tabbed and "decimal point" in tabbed
    assert "1,234" in grouped and "thousands" in grouped


def test_a_checks_file_gets_the_same_number_checks_as_the_metrics_file(home, tmp_path):
    metrics = _csv(tmp_path, "run,time,loss\nr,1,0.5\n", "m.csv")
    with pytest.raises(store.UserError, match="thousands"):
        ing.ingest(metrics, _csv(tmp_path, "run;time;action;lr\nr;1.000;none;0,5\n", "c.csv"))
