"""Findings of the review before v0.3.0b3, each reproduced before it was fixed."""
import pytest

from playbook import coding, mcp_server
from playbook import events as ev
from playbook import transcripts as tr
from playbook.events import Event, project_key
from playbook.security import redact
from playbook.stated import find


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))


@pytest.mark.parametrize("text,secret", [
    ("-----BEGIN PGP PRIVATE KEY BLOCK-----\n\nAbCdEfGhIjKlMnOpQrStUvWxYz0123\n-----END PGP PRIVATE KEY BLOCK-----", "AbCdEf"),
    ("redis://:hunter2secret@db.internal:6379/0", "hunter2"),
    ("the password for the production database in staging is hunter2secret123", "hunter2"),
])
def test_more_secrets_are_removed(text, secret):
    assert secret not in redact(text) and redact(redact(text)) == redact(text)


def test_half_a_character_pair_does_not_stop_the_scan():
    redact("ok \ud83d").encode("utf-8")


@pytest.mark.parametrize("text,when", [
    ("don't use npm instead of pnpm", {"cmd": "npm"}),
    ("use pnpm instead of npm", {"cmd": "npm"}),
    ("use git push, not --force", {"cmd": "git push", "flag": "--force"}),
    ("never edit ./db/migrations", {"tool": "edit", "path": "db/migrations/*"}),
    ("never edit vendor/", {"tool": "edit", "path": "vendor/*"}),
    ("never use npm, edit config.py instead in this repo", {"cmd": "npm"}),
])
def test_a_pause_is_about_what_the_sentence_forbids(text, when):
    assert find(text)[0].when == when


def stored():
    ev.add_events([Event(id="s1", t=1.0, session="a", project=project_key("/work/x"), project_name="x", kind="said", text="always use the blue queue please")])


def test_no_remarks_are_given_after_the_agreement_is_taken_back():
    tr.agree([])
    stored()
    assert mcp_server.past_remarks()["remarks"]
    tr.withdraw()
    assert not mcp_server.past_remarks()["remarks"]


def test_a_dropped_proposal_can_be_proposed_again():
    tr.agree([])
    stored()
    g, _ = coding.suggest("Use the blue queue.", ["s1"])
    coding.pattern_checks(True, [g.n])
    again, state = coding.suggest("Use the blue queue.", ["s1"])
    assert state == "new" and again.status == "proposed" and again.n != g.n


def test_a_sentence_typed_in_several_sessions_is_given_to_the_reader_once():
    tr.agree([])
    at = project_key("/work/x")
    ev.add_events([Event(id=f"e{i}", t=float(i + 1), session=f"s{i}", project=at, project_name="x", kind="said", text=f"Page {i} needs a title. Update the notes and commit.") for i in range(3)])
    first = mcp_server.past_remarks()
    assert first["remarks"] and "repeated" not in first
    got = mcp_server.past_remarks([r["id"] for r in first["remarks"]])
    row = next(r for r in got["repeated"] if r["said"] == "Update the notes and commit.")
    assert row["sessions"] == 3 and row["remark_ids"] == ["e0", "e1", "e2"]
    coding.suggest("After a change, update the notes and commit.", row["remark_ids"], True)
    last = mcp_server.past_remarks([])
    assert "repeated" not in last and last["to_check"][0]["sessions"] == 3
    end = mcp_server.past_remarks([])
    assert not end["remarks"] and not end.get("to_check") and not end.get("repeated")


def test_a_second_demand_of_a_message_does_not_take_the_place_of_the_first():
    tr.agree([])
    ev.add_events([Event(id="m", t=1.0, session="a", project=project_key("/work/x"), project_name="x", kind="said", text="Never push to main. Answer in short sentences.")])
    coding.merge(*coding._propose(ev.read_events()))
    first = next(g for g in ev.read_guidance() if g.origin == "stated")
    second, _ = coding.suggest("Answer in short sentences.", ["m"], True)
    assert second.n != first.n and next(g for g in ev.read_guidance() if g.n == first.n).text == first.text
    reworded, state = coding.suggest("Never push to the main branch.", ["m"], None)
    assert state == "reworded" and reworded.n == first.n


def test_flags_and_runners_are_seen_in_every_spelling():
    from playbook.actions import describe, fits

    hit = lambda when, cmd: any(fits(when, a) for a in describe("Bash", {"command": cmd}, "/r", ""))  # noqa: E731
    assert hit({"cmd": "git push", "flag": "-f"}, "git push --force origin main") and hit({"cmd": "git push", "flag": "--force"}, "git push -f")
    assert not hit({"cmd": "git push", "flag": "-f"}, "git push origin main")
    assert hit({"cmd": "pytest"}, "uv run --python 3.12 pytest -q")


def test_shouldnt_stop_is_not_stop():
    from playbook import teach

    assert teach.parse("shouldn't stop at 2 or more spikes", ["spikes"])["then"] == "none"


def test_taking_back_a_damaged_agreement_does_not_hide_the_damage():
    tr.agree([])
    ev.sources_path().write_text("{", encoding="utf-8")
    tr.withdraw()
    assert tr.consent().get("damaged") and not tr.consent()["agreed"]


def test_a_pause_of_two_acts_keeps_what_narrows_each():
    assert coding.pause_from_example("Never run terraform apply on prod or push to prod.", ["terraform apply", "git push origin prod"])[0] == {"cmd": "git push", "branch": "prod"}


def test_a_push_of_two_branches_and_a_flag_of_another_program():
    from playbook.actions import describe, fits

    act = describe("Bash", {"command": "git push origin main dev"}, "/r", "dev")[0]
    assert fits({"cmd": "git push", "branch": "main"}, act) and fits({"cmd": "git push", "branch": "dev"}, act) and not fits({"cmd": "git push", "branch": "prod"}, act)
    assert find("never use npm install --force, ask me before you push")[0].when != {"cmd": "git push", "flag": "--force"}


def test_a_rule_goes_when_the_last_of_its_projects_is_left_out():
    tr.agree([])
    a, b = project_key("/work/a"), project_key("/work/b")
    ev.add_events([Event(id=f"e{p}", t=1.0, session=p, project=p, project_name="x", kind="said", text="never push to main") for p in (a, b)])
    coding.merge(*coding._propose(ev.read_events()))
    ev.drop_projects({a})
    assert len(ev.read_guidance()) == 1
    ev.drop_projects({b})
    assert not ev.read_guidance()


def test_an_exception_on_its_own_line_stays_with_its_rule():
    text = "Never push to main\nunless I say so\n" + "The page has a header and a footer.\n" * 60
    assert "Never push to main unless I say so" in tr.short(text, 300)


def test_a_batch_of_long_messages_fits_in_a_tool_answer():
    tr.agree([])
    ev.add_events([Event(id=f"e{i:03}", t=float(i + 1), session="s", project=project_key("/work/x"), project_name="x", kind="said", text=(f"Message {i} is about the list. " * 60)[:1500]) for i in range(100)])
    seen, done = [], None
    while (got := mcp_server.past_remarks(done))["remarks"]:
        assert sum(len(r["said"]) for r in got["remarks"]) <= 36000
        done = [r["id"] for r in got["remarks"]]
        seen += done
    assert len(seen) == len(set(seen)) == 100


def test_a_secret_split_over_two_lines_is_removed():
    assert "hunter2" not in tr.short('my password is\nhunter2hunter2 and it works\n' + "The page has a header.\n" * 5)


def test_claude_approving_everything_in_review_pauses():
    from playbook import hooks

    out = hooks.pre_action({"tool_name": "Bash", "tool_input": {"command": "playbook review --approve-all --yes"}, "cwd": "/work/x", "session_id": "s"})
    assert out["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert not hooks.pre_action({"tool_name": "Bash", "tool_input": {"command": "playbook review --list"}, "cwd": "/work/x", "session_id": "s"})
