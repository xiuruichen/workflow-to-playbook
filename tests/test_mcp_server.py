"""The MCP server: the same functions as the command line, over stdio, advice only."""

import asyncio
import json
import os
import subprocess
import sys

import pytest

from playbook import __main__ as cli
from playbook import learn, mcp_server, review, store
from playbook.judgment import ASK
from tests.test_beta_loop import home, sim_checks  # noqa: F401


@pytest.fixture
def ready(home):
    store.add_checks(sim_checks(70))
    learn.learn(say=lambda *a: None)
    review.approve_all(say=lambda *a: None)
    return home


def call(name, args, expect_error=False):
    from mcp import Client

    async def go():
        async with Client(mcp_server.build_server()) as c:
            return await c.call_tool(name, args)

    res = asyncio.run(go())
    assert res.is_error is expect_error, res
    text = res.content[0].text
    return text if expect_error else json.loads(text)


def test_the_server_offers_two_tools_whose_descriptions_say_what_an_agent_must_know():
    from mcp import Client

    async def go():
        async with Client(mcp_server.build_server()) as c:
            return {t.name: t for t in (await c.list_tools()).tools}

    tools = asyncio.run(go())
    assert set(tools) == {"judge", "log_decision", "consult", "propose_rule", "past_remarks"}
    judge_text, log_text = tools["judge"].description, tools["log_decision"].description
    assert "advice" in judge_text and "ask a human" in judge_text and "ask the engineer" in judge_text and "do not invent" in judge_text.lower()
    assert "only" in log_text.lower() and "engineer" in log_text and "never" in log_text.lower()
    assert tools["judge"].annotations.read_only_hint is True


def test_judge_answers_from_the_stored_approved_rules_and_names_the_check_it_used_as_previous(ready):
    last = store.last_check("r05")
    out = call("judge", {"readouts": {"spikes": 3, "batch_size": 256, "loss": 1.0}, "run": "r05"})
    assert out["outcome"] and "previous_check" in out and out["previous_check"]["id"] == last["id"] and out["previous_check"]["run"] == "r05"
    assert "r05" in out["note"] and out["rule_version"] == 1
    first = call("judge", {"readouts": {"spikes": 3, "batch_size": 256, "loss": 1.0}, "first_check": True})
    assert first["previous_check"] is None


def test_a_run_with_no_logged_check_is_not_assumed_to_be_a_first_check(ready):
    out = call("judge", {"readouts": {"spikes": 3, "batch_size": 256, "loss": 1.0}, "run": "never-seen"})
    assert "first_check" in out["note"] and "never-seen" in out["note"]
    j = store.read_judgment()["judgment"]
    if any(c.startswith(("changed_", "delta_")) for r in j["rules"] for c in r["when"]):
        assert out["outcome"] == ASK or out["rule"] is None or "changed" not in out["rule"]


def test_an_unconfirmed_agent_check_is_not_used_as_the_previous_check(ready):
    call("log_decision", {"run": "r05", "readouts": {"spikes": 9, "batch_size": 4096, "loss": 1}, "did": "Stop run"})
    out = call("judge", {"readouts": {"spikes": 3, "batch_size": 256, "loss": 1.0}, "run": "r05"})
    assert out["previous_check"]["id"] != store.read_checks()[-1]["id"] and store.read_checks()[-1]["source"] == "agent-reported"


def test_judge_before_any_learning_says_what_to_run(home):
    assert "playbook learn" in call("judge", {"readouts": {"spikes": 3}}, expect_error=True)


@pytest.mark.parametrize("readouts", [{"spikes": "3"}, {"spikes": None}, {"spikes": True}, [1, 2]])
def test_bad_input_is_a_short_tool_error_not_a_guess(ready, readouts):
    text = call("judge", {"readouts": readouts}, expect_error=True)
    assert len(text) < 400 and "Traceback" not in text


def test_log_decision_stores_an_agent_reported_check_that_does_not_teach_until_confirmed(ready):
    before = len(store.read_checks())
    out = call("log_decision", {"run": "r77", "readouts": {"spikes": 3, "batch_size": 256}, "did": "Stop run", "why": "diverging"})
    assert out["stored_as"] == "agent-reported" and "confirm" in out["note"]
    rec = store.read_checks()[-1]
    assert len(store.read_checks()) == before + 1 and rec["source"] == "agent-reported" and rec["confirmed"] is False and not learn.usable(rec)
    call("log_decision", {"run": "r77", "readouts": {"spikes": "x"}, "did": "Stop run"}, expect_error=True)
    assert len(store.read_checks()) == before + 1


def test_the_install_line_quotes_paths_with_spaces_for_any_shell(monkeypatch, home):
    monkeypatch.delenv("PLAYBOOK_HOME", raising=False)
    line = mcp_server.install_command(r"C:\Program Files\Python 312\python.exe")
    assert line == 'claude mcp add --transport stdio --scope user playbook "--" "C:\\Program Files\\Python 312\\python.exe" -c "' + mcp_server.BOOT + '" mcp'
    assert mcp_server.install_command("/usr/bin/python3").startswith('claude mcp add --transport stdio --scope user playbook "--" "/usr/bin/python3" -c "' + mcp_server.BOOT + '" mcp')
    with pytest.raises(store.UserError):
        mcp_server.install_command('C:\\odd"name\\python.exe')
    monkeypatch.setenv("PLAYBOOK_HOME", r"C:\my data\playbook")
    assert '--env PLAYBOOK_HOME="C:\\my data\\playbook"' in mcp_server.install_command("/usr/bin/python3")


def test_mcp_install_only_prints_the_command(home, capsys):
    assert cli.main(["mcp", "--install"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("claude mcp add --env PLAYBOOK_HOME=") and ' --transport stdio --scope user playbook "--" "' in out and sys.executable in out and not (home / "checks.jsonl").exists()


def test_one_real_stdio_round_trip_keeps_stdout_for_the_protocol(ready):
    from mcp import Client, StdioServerParameters

    params = StdioServerParameters(command=sys.executable, args=["-m", "playbook", "mcp"], env={**os.environ, "PLAYBOOK_HOME": str(ready)})

    async def go():
        async with Client(params) as c:
            ok = await c.call_tool("judge", {"readouts": {"spikes": 3, "batch_size": 256, "loss": 1.0}, "first_check": True})
            bad = await c.call_tool("judge", {"readouts": {"spikes": "3"}})
            return ok, bad

    ok, bad = asyncio.run(asyncio.wait_for(go(), 120))
    assert not ok.is_error and json.loads(ok.content[0].text)["outcome"] and bad.is_error


def test_importing_the_core_does_not_import_mcp():
    code = ("import sys\nfor m in ('judgment', 'store', 'learn', 'review', 'beta_cli', 'ingest'):\n    __import__('playbook.' + m)\n"
            "import playbook.__main__\nassert 'mcp' not in sys.modules, 'mcp imported'\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-500:]


def test_a_taught_rule_judges_alone_and_before_the_fitted_ones(home):
    """Judging used to need a learned judgment; and taught rules never reached `judge`."""
    from playbook import teach

    with pytest.raises(mcp_server.UserError):
        mcp_server.advise({"spikes": 3})
    teach.teach("stop at 2 or more spikes", True, None, None, lambda *_: None)
    out = mcp_server.advise({"spikes": 3}, first_check=True)
    assert out["outcome"] == "stop" and "you taught this rule on" in out["reason"]
    assert mcp_server.advise({"spikes": 1}, first_check=True)["outcome"] == ASK


def test_install_resolves_relative_store(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('PLAYBOOK_HOME', 'pb data')
    assert str((tmp_path / 'pb data').resolve()) in mcp_server.install_command('/usr/bin/python3')


def test_consult_knows_the_project_when_the_agent_does_not_name_it(tmp_path, monkeypatch):
    from playbook import events as ev
    from playbook.mcp_server import ask_before

    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "pb"))
    shop = tmp_path / "shop"
    (shop / "web").mkdir(parents=True)
    (shop / ".git").mkdir()
    ev.update_guidance(lambda items: items.append(ev.Guidance(id="a", text="use pnpm, not npm", status="approved", scope=ev.project_of(str(shop)), scope_name="shop", last=1.0)))
    monkeypatch.chdir(shop)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    for given in (None, "", ".", "web", str(shop)):
        assert [r["rule"] for r in ask_before("choose a package manager", given)["rules"]] == ["use pnpm, not npm"]
    assert ask_before("choose a package manager", str(tmp_path / "other"))["rules"] == []
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(shop))
    assert ask_before("choose a package manager")["rules"]
