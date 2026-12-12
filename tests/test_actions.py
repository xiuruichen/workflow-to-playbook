"""What a command does, as comparable words (playbook/actions.py), and which rules fit it."""

import subprocess
import sys

import pytest

from playbook.actions import describe, fits, show


def cmds(line):
    return [a["cmd"] for a in describe("Bash", {"command": line})]


@pytest.mark.parametrize("line, want", [
    ("cd x && npm test && git push -f origin main", ["npm test", "git push"]),
    ("FOO=secret git -C /a/b commit -m 'a b; rm -rf /' --no-verify", ["git commit"]),
    ("python - <<'EOF'\nimport os; os.system('git push --force')\nEOF\nls", ["python", "ls"]),
    ("cat a 2>&1 | grep foo > out.txt", ["cat", "grep"]),
    (r"C:\Users\me\.venv\Scripts\python.exe -m pip install torch", ["pip install"]),
    ("docker compose up -d; gh pr create --title \"x y\"", ["docker compose up", "gh pr create"]),
])
def test_commands_in_a_line(line, want):
    assert cmds(line) == want


def test_quoted_text_and_environment_values_are_not_kept():
    assert "secret" not in str(describe("Bash", {"command": "TOKEN=secret1 git commit -m 'secret2 words' && curl -H 'Authorization: secret3 x' u"}))


@pytest.mark.parametrize("line", ["git push --force", "git push -f origin x", "git -c a=b push origin +main"])
def test_a_forced_push_is_recognised_however_it_is_written(line):
    assert fits({"cmd": "git push", "flag": "--force"}, describe("Bash", {"command": line})[0])


def test_fits_paths_prefixes_and_unknown_keys():
    act = describe("Edit", {"file_path": "C:\\p\\db\\migrations\\1.sql"}, "c:\\p", "main")[0]
    assert act["path"] == "db/migrations/1.sql" and fits({"path": "db/migrations/*", "branch": "main"}, act) and fits({"path": "*.sql"}, act)
    assert not fits({"surprise": "x"}, act) and not fits({}, act)
    assert fits({"cmd": "git"}, {"cmd": "git push"}) and not fits({"cmd": "git"}, {"cmd": "gitk"})


def test_bad_input_is_no_act():
    for given in (None, "x", {"command": None}, {"command": "'"}, {"command": "((("}):
        assert describe("Bash", given) == []
    assert show(describe("Bash", {"command": "git push"}, branch="main")[0]) == "git push (branch main)"


def test_the_hook_path_needs_only_the_standard_library():
    code = "import sys, playbook.actions, playbook.events; bad = {'pydantic', 'mcp', 'numpy'} & set(sys.modules); sys.exit(str(bad) if bad else 0)"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0


@pytest.mark.parametrize("line, want", [
    ('& "C:\\Program Files\\Git\\bin\\git.exe" push --force-with-lease origin main', "git push"),
    ("docker --context prod compose -f x.yml up -d", "docker compose up"),
    ("sudo -E -u deploy docker system prune -f", "docker system prune"),
    ("bash -lc 'cd /opt/a && git push --force'", "git push"),
    ("npm run db:migrate", "npm run db:migrate"),
    ("$b = git branch --show-current", "git branch"),
    ("gh --repo a/b pr merge 1", "gh pr merge"),
    ("{ rm -rf x; } ", "rm"),
    ("find . -name '*.o' -exec rm -rf {} +", "rm"),
    ("uv run alembic upgrade head", "alembic upgrade"),
    ("npx --yes prisma migrate dev", "prisma migrate dev"),
    ("bash <<'E'\ngit push --force\nE", "git push"),
    ("for f in *.sql; do psql db -f $f; done", "psql"),
    ("sudo -n rm -rf x", "rm"),
    ("cat <<'E' | sh -s\nx\nE", "sh"),
    ('git commit -m "v $(git tag --list)"', "git tag"),
])
def test_commands_behind_wrappers_and_global_flags(line, want):
    """From 780 lines written by another model: each of these was once missed, so a rule about it would not have fired."""
    assert want in cmds(line)
