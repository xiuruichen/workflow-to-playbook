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
