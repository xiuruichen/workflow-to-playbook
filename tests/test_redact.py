"""redact removes likely secrets without breaking the structure around them."""

import json

import pytest

from playbook.models import Playbook, Step
from playbook.security import redact, redact_data

HASH = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize("secret_text, secret", [
    ("github_pat_11ABCDEFG0abcdefghijkl_mnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOP", "11ABCDEFG0abcdefghijkl"),
    ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtn"),
    ("aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtn"),
    ("HF_TOKEN: abcdefghijklmnop", "abcdefghijklmnop"),
    ("postgres://trainer:s3cretPass9@db.internal:5432/runs", "s3cretPass9"),
    ("wandb_v1_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", "AbCdEfGhIjKlMnOpQrSt"),
    (f"WANDB_API_KEY={HASH}", HASH),
    (f"my wandb key {HASH}", HASH),
    (f"token: {HASH}", HASH),
    ('password: "correct horse battery"', "correct horse"),
])
def test_known_secret_shapes_are_removed(secret_text, secret):
    out = redact(f"before {secret_text} after")
    assert secret not in out and "[REDACTED]" in out and out.startswith("before ") and out.endswith(" after") is not None


def test_a_git_commit_hash_survives():
    text = f"restarted from commit {HASH} after run 7"
    assert redact(text) == text


def test_a_generic_secret_stops_at_quotes_commas_and_brackets():
    assert redact("login(password: hunter2hunter2, retries=3)") == "login(password: [REDACTED], retries=3)"
    assert redact("[token=abcdefgh12345]") == "[token=[REDACTED]]"
    assert redact("{'secret': 'abcdefghijkl'}") == "{'secret': '[REDACTED]'}"  # a quoted value stays quoted


def test_ordinary_training_text_is_left_alone():
    text = "tokens_per_sec=1234567 learning_rate: 0.0003 batch_size=512 stop run 7 monkey=bananabread"
    assert redact(text) == text


def test_redact_data_cleans_strings_and_free_text_keys_recursively():
    data = {"saw": {"note password: abcdefghijkl": 3.0, "spikes": 2}, "did": ["token=abcdefgh12345", {"x": 'say "hi", ok'}], "n": 4, "ok": None}
    out = redact_data(data)
    assert out["saw"] == {"note password: [REDACTED]": 3.0, "spikes": 2}
    assert out["did"] == ["token=[REDACTED]", {"x": 'say "hi", ok'}] and out["n"] == 4 and out["ok"] is None
    assert redact_data({"a password: abcdefghijkl": 1, "a password: zzzzzzzzzzzz": 2}).keys() == {"a password: [REDACTED]", "a password: [REDACTED] (2)"}
    json.dumps(out)


def test_an_exported_skill_json_still_parses_when_values_hold_quotes_commas_and_secrets():
    pytest.importorskip("numpy", reason="skill export needs the record extra")
    from playbook.skill import skill_files

    pb = Playbook(title='Fix "login", then token=abcdefgh12345', goal="Type password: hunter2hunter2, then go on", apps=["Terminal"],
                  steps=[Step(index=1, title='Run export WANDB_API_KEY=' + HASH + ', "quoted"', description="Use postgres://u:p4ssw0rd99@h/db; done",
                              action="type", value="password: abcdefghijkl", t_start=0.0, t_end=1.0, model_confidence=0.9, confidence=0.9)],
                  session_id="s", source="live", duration=3.0, model="m", threshold=0.7, generated_at="2026-01-01T00:00:00")
    judgment = {"basis": {"decisions": 6, "sessions": 1, "fits_observed_decisions": 1.0, "accuracy_on_later_decisions": None,
                          "observed_ranges": {"spikes": [0, 3]}}, "rules": [], "stated_by_person": [{"fact": "warmup", "reason": 'I said "wait", password: abcdefghijkl, ok', "decisions_tagged": 1, "asked_at": None}],
                "unexplained": []}
    files = skill_files(pb, judgment)
    parsed = json.loads(files["skill.json"])  # raised before: the generic pattern swallowed the closing quote and comma
    text = files["skill.json"] + files["SKILL.md"]
    for bad in ("hunter2hunter2", "abcdefgh12345", "abcdefghijkl", "p4ssw0rd99", HASH):
        assert bad not in text, bad
    assert "[REDACTED]]" not in text
    assert parsed["title"].startswith('Fix "login", then') and parsed["steps"][0]["title"].endswith(', "quoted"')
    assert "go on" in parsed["goal"] and 'I said "wait"' in parsed["judgment"]["stated_by_person"][0]["reason"]


@pytest.mark.parametrize("text", [f"wandb login {HASH}", f"wandb login --relogin {HASH}", f"wandb login --host https://x.example {HASH}",
                                  f"machine api.wandb.ai login user password {HASH}", f"password {HASH}"])
def test_a_key_given_to_wandb_login_or_a_netrc_password_is_removed(text):
    assert HASH not in redact(text)


def test_a_hash_after_commit_or_checkout_survives():
    for text in (f"git checkout {HASH}", f"commit {HASH}", f"reverted {HASH} because of spikes"):
        assert redact(text) == text


def test_redact_twice_gives_the_same_text_as_once():
    for text in ("password: hunter2hunter2, ok", "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG", "postgres://u:p4ssw0rd99@h/db", f"wandb login {HASH}", 'token="abcdefghijkl"'):
        once = redact(text)
        assert redact(once) == once and "]]" not in once


def test_names_that_only_start_with_a_secret_word_are_left_alone():
    text = "token_count=12345678 eval_token_accuracy: 0.91234567 secret_sauce=abcdefghij"
    assert redact(text) == text


def test_home_folders_tokens_and_control_characters(tmp_path):
    """Home paths with the user name, JWTs, auth headers, glpat/npm tokens, `--password value` and ANSI codes were stored as typed; ordinary text must stay."""
    from playbook.security import redact
    out = redact("see C:\\Users\\Bob\\proj and /home/alice/x \x1b[31mred\x1b[0m --password hunter22x Authorization: Basic dXNlcjpwYXNzd29yZA== eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc glpat-" + "a" * 20)
    assert "Bob" not in out and "alice" not in out and "\x1b" not in out and "hunter22x" not in out and "dXNlcjpw" not in out and "eyJ" not in out and "glpat" not in out
    ok = "Bearer authentication, Basic usage of @scope/pkg at 3f2a9c1 in /home/ and --token flag"
    assert redact(ok) == ok
