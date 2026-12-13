"""security: mistakes found by reading the code before v0.3.0b2, each with a test that failed before its fix."""

import pytest
from playbook.stated import redact


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "pb"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))


def test_concatenated_and_spaced_secret_names_redacted():
    assert 'hunter2secret123' not in redact('PGPASSWORD=hunter2secret123 accessToken: hunter2secret123 api key: hunter2secret123')


def test_password_with_long_filler_redacted():
    assert 'hunter2secret123' not in redact('the password for the production database is hunter2secret123')


def test_home_path_edit_rule_has_no_dead_when():
    from playbook.security import redact
    from playbook.stated import find
    assert find(redact('never edit /home/alice/shop/.env'))[0].when == {}


def test_quoted_apostrophe_passphrase_redacted():
    assert 'forget2024' not in redact('password: "don' + chr(39) + 'tforget2024 milk"')


def test_camelcase_secret_names_are_redacted():
    out = redact('accessToken=abc123def456 clientSecret=xyz987secret99')
    assert 'abc123def456' not in out and 'xyz987secret99' not in out


def test_pass_names_are_redacted():
    out = redact('DB_PASS=hunter2secret99 passphrase: correcthorse99')
    assert 'hunter2secret99' not in out and 'correcthorse99' not in out


def test_framework_key_names_are_redacted():
    out = redact('APP_KEY=base64:AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcd= SECRET_KEY_BASE=abcdef1234567890abcdef1234567890abcdef1234567890')
    assert 'AbCdEfGh' not in out and 'abcdef1234567890' not in out


def test_quoted_password_flag_passphrase_is_redacted(): assert "correct horse" not in redact('tool --password "correct horse battery staple"')


def test_url_password_with_at_sign_is_fully_redacted(): assert "ssw0rd99" not in redact("postgres://trainer:p@ssw0rd99@db.internal:5432/runs")


def test_camel_case_secret_names_are_redacted():
    out = redact('authToken=abc123456789 clientSecret: "hunter2hunter2"')
    assert 'abc123456789' not in out and 'hunter2hunter2' not in out


def test_unterminated_pem_body_is_redacted():
    out = redact('-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgsecret\n')
    assert 'MIIEvQIBADANBgsecret' not in out


def test_windows_icloud_drive_is_synced():
    from pathlib import Path
    from playbook.security import synced_folder
    assert synced_folder(Path('C:/Users/a/iCloudDrive/work')) is not None


def test_long_text_with_hyphens_is_redacted_quickly():
    import time

    began = time.perf_counter()
    for piece in ("word-", "a-", "a_", "ab", "x ", "key "):
        redact(piece * 5000)
    assert time.perf_counter() - began < 10  # it took minutes before
    assert "hunter2" not in redact("--db-password=hunter2hunter2 and my_app_token: hunter2hunter2 and DB_PASSWORD=hunter2hunter2")


def test_secrets_given_as_plain_command_arguments_are_dropped():
    import json

    from playbook.actions import describe

    for command in ("aws configure set aws_secret_access_key abcdefghEXAMPLE1234567890", "openssl enc -pass pass:hunter2hunter2 -in a", "npm config set //registry.npmjs.org/:_authToken=hunter2hunter2"):
        got = json.dumps(describe("Bash", {"command": command}, ""))
        assert got != "[]" and "hunter2" not in got and "abcdefgh" not in got
