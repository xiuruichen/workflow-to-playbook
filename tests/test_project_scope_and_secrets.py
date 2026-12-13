"""Found by the check before v0.3.0b1: projects were matched in three different ways, leaving one out kept its rules, and secrets in command arguments were stored."""

from __future__ import annotations

import json

import pytest

from playbook import coding, consult, hooks, teach
from playbook import events as ev
from playbook import transcripts as tr
from playbook.actions import describe, fits
from playbook.security import redact
from tests.claude_sessions import Session


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "store"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    return tmp_path


def repo(path):
    (path / ".git").mkdir(parents=True)
    (path / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (path / "web").mkdir()
    return path


def session(env, cwd, *said):
    (env / "claude").mkdir(exist_ok=True)
    s = Session(env / "claude", cwd=str(cwd), sid="s" + ev.project_key(str(cwd)))
    for text in said:
        s.say(text)
    s.write()


def pause(cwd, command):
    return hooks.pre_action({"cwd": str(cwd), "tool_name": "Bash", "tool_input": {"command": command}, "tool_use_id": "t1"})


def test_a_rule_said_in_a_subfolder_holds_in_the_whole_repository(env):
    r = repo(env / "shop")
    session(env, r / "web", "never push to main")
    tr.agree([])
    assert coding.scan(False, lambda *_: None) == 0
    assert [p.name for p in tr.projects()] == ["shop"]
    coding.decide([1], "approved", lambda *_: None)
    for cwd in (r, r / "web"):
        assert pause(cwd, "git push origin main")
        assert consult.consult("push", str(cwd), "git push origin main")["rules"]
    assert pause(repo(env / "other"), "git push origin main") is None


def test_a_repository_in_the_home_folder_does_not_join_all_projects(env, monkeypatch):
    home = repo(env / "person")
    monkeypatch.setattr(ev.Path, "home", classmethod(lambda cls: home))
    a, b = home / "a", home / "b"
    a.mkdir(), b.mkdir()
    assert ev.project_of(str(a)) != ev.project_of(str(b))
    assert not ev.project_chain(str(a)) & {ev.project_of(str(home))}
    assert hooks.branch_of(str(a)) == "" and hooks.branch_of(str(home)) == "main"


def test_leaving_a_project_out_removes_its_rules_and_covers_its_subfolders(env):
    shop = env / "shopA"
    (shop / "api").mkdir(parents=True)
    session(env, shop, "never push to main")
    session(env, shop / "api", "never push to develop")
    tr.agree([])
    coding.scan(False, lambda *_: None)
    coding.decide([1, 2], "approved", lambda *_: None)
    teach.teach("never force push", True, None, None, lambda *_: None)
    tr.agree([ev.project_key(str(shop)), ev.project_key(str(shop / "api"))])
    assert ev.read_events() == [] and [g.origin for g in ev.read_guidance()] == ["taught"]
    tr.agree([ev.project_key(str(shop))])
    coding.scan(True, lambda *_: None)
    assert ev.read_events() == []


def test_a_scan_started_under_an_older_agreement_stores_nothing(env, monkeypatch):
    session(env, env / "shopA", "never push to main")
    tr.agree([])
    real = tr.read_new

    def slow(*a, **k):
        got = real(*a, **k)
        tr.agree([ev.project_key(str(env / "shopA"))])
        return got
    monkeypatch.setattr(tr, "read_new", slow)
    assert coding.scan(False, lambda *_: None) == 1 and ev.read_events() == []


def test_looking_at_the_agreement_creates_no_folder(env):
    assert tr.consent()["agreed"] is False and not (env / "store").exists()


@pytest.mark.parametrize("command", ["mysql --password hunter2secret db", "mysql -phunter2secret db", "curl -u admin:hunter2secret https://x.io", "curl --user=admin:hunter2secret https://x.io",
                                     "tool --api-key=hunter2secret run", "sshpass -p hunter2secret ssh host", "docker login -u me -p hunter2secret", "tool --auth-token 'hunter2secret'"])
def test_a_secret_argument_is_never_kept(command):
    assert "hunter2secret" not in json.dumps(describe("Bash", {"command": command}))


def test_ordinary_p_and_u_flags_are_kept():
    assert describe("Bash", {"command": "docker run -p 8080:80 nginx"})[0]["cmd"] == "docker run"
    assert "-u" in describe("Bash", {"command": "git push -u origin main"})[0]["flags"] and describe("Bash", {"command": "git push -u origin main"})[0]["branch"] == "main"
    assert describe("Bash", {"command": "git push -u origin main:main"})[0]["branch"] == "main"


@pytest.mark.parametrize("text", ["my password is hunter2xyz", "use secret hunter2xyz", "Authorization: Basic dXNlcjpwYXNz", "key sk_abc123def456ghi789", "see /mnt/c/Users/bobby/p", r"open C:\Users\John Smith\x", "cat /var/home/bobby/x"])
def test_more_secrets_and_home_folders_are_removed(text):
    got = redact(text)
    assert not any(w in got for w in ("hunter2xyz", "dXNlcjpwYXNz", "sk_abc", "bobby", "Smith"))
    assert redact(got) == got


@pytest.mark.parametrize("text", ["the password is required", "token count is high", "never commit a secret to the repo", "use token budgets", "open C:\\Users and Look"])
def test_ordinary_sentences_are_not_redacted(text):
    assert redact(text) == text


def test_consult_returns_what_was_taught(env):
    teach.teach("never force push", True, None, None, lambda *_: None)
    assert consult.consult("about to force push", None, "git push --force origin x")["rules"]


def test_dry_push_and_docker_compose():
    assert not fits({"cmd": "git push", "branch": "main"}, describe("Bash", {"command": "git push -n origin main"})[0])
    for said, done in (("docker compose down", "docker-compose down"), ("docker-compose down", "docker compose down")):
        assert fits({"cmd": said}, describe("Bash", {"command": done})[0])


def test_an_agent_cannot_approve_rules_without_the_person(env):
    for command in ("playbook approve 3", "python -m playbook teach --yes 'x'", "playbook data --delete"):
        assert pause(env, command)["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert pause(env, "playbook rules") is None and pause(env, "playbook data") is None


def test_the_session_text_with_the_hint_stays_under_the_limit(env):
    ev.update_guidance(lambda items: items.extend([ev.Guidance(id=f"g{i}", text=f"rule {i} " + "x" * 130, status="approved", scope="*") for i in range(10)] + [ev.Guidance(id="p", text="wait", scope="*")]))
    assert len(hooks.session_start({"cwd": str(env)})["hookSpecificOutput"]["additionalContext"]) <= hooks.MAX_CONTEXT
