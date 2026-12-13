"""What a command does, as comparable words (playbook/actions.py), and which rules fit it."""

import subprocess
import sys

import pytest

from playbook.actions import describe, fits, show


def cmds(line):
    return [a["cmd"] for a in describe("Bash", {"command": line}) if "cmd" in a]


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


@pytest.mark.parametrize("line", ["echo x > db/schema.sql", "cat a | tee -a db/schema.sql", "sed -i 's/a b/c/' db/schema.sql", "cp /tmp/x.sql db/schema.sql", "mv db/schema.sql old.sql", "rm db/schema.sql",
                                  "bash -c 'cat a >> db/schema.sql'", "git checkout -- db/schema.sql"])
def test_a_file_changed_by_a_command_counts_as_an_edit(line):
    assert any(fits({"tool": "edit", "path": "db/schema.sql"}, a) for a in describe("Bash", {"command": line}))


@pytest.mark.parametrize("line", ["cat db/schema.sql", "cp db/schema.sql /tmp/x", "grep -i a db/schema.sql > /dev/null", "git add db/schema.sql"])
def test_reading_a_file_is_not_an_edit(line):
    assert not any(fits({"tool": "edit", "path": "db/schema.sql"}, a) for a in describe("Bash", {"command": line}))


@pytest.mark.parametrize("line, branch", [("git push origin HEAD:main", "main"), ("git push origin feature/x", "feature/x"), ("git push", "dev"), ("git push -u origin +main", "main"), ("git push origin HEAD", "dev")])
def test_the_branch_of_a_push_is_where_it_goes(line, branch):
    assert describe("Bash", {"command": line}, branch="dev")[0]["branch"] == branch


def test_a_dry_run_does_not_meet_a_rule_about_the_command():
    act = lambda line: describe("Bash", {"command": line})[0]  # noqa: E731
    assert not fits({"cmd": "npm publish"}, act("npm publish --dry-run")) and fits({"cmd": "npm publish"}, act("npm publish"))
    assert not fits({"cmd": "git push", "flag": "--force"}, act("git push --dry-run --force")) and not fits({"cmd": "git clean", "flag": "-f"}, act("git clean -nfd"))
    assert fits({"cmd": "npm publish", "flag": "--dry-run"}, act("npm publish --dry-run"))


def test_runners_and_short_names():
    act = lambda line: describe("Bash", {"command": line})[0]  # noqa: E731
    assert fits({"cmd": "npx"}, act("npx tsc")) and fits({"cmd": "tsc"}, act("npx tsc")) and fits({"cmd": "npm i"}, act("npm install x")) and fits({"cmd": "npm install"}, act("npm i x"))


def test_aws_region_global_flag():
    acts = describe('Bash', {'command': 'aws --region eu-west-1 s3 rm s3://bucket/file'})
    assert any(fits({'cmd': 'aws s3 rm'}, a) for a in acts)


def test_ssh_unquoted_remote_command():
    acts = describe('Bash', {'command': 'ssh prod git push --force origin main'})
    assert any(fits({'cmd': 'git push', 'flag': '--force'}, a) for a in acts)


def test_make_assignment_before_target():
    acts = describe('Bash', {'command': 'make ENV=prod deploy'})
    assert any(fits({'cmd': 'make deploy'}, a) for a in acts)


def test_conda_run_named_env():
    acts = describe('Bash', {'command': 'conda run -n ml-dev pytest -q'})
    assert any(fits({'cmd': 'pytest'}, a) for a in acts)


def test_git_restore_is_an_edit():
    acts = describe('Bash', {'command': 'git restore db/schema.sql'})
    assert any(fits({'tool': 'edit', 'path': 'db/schema.sql'}, a) for a in acts)


def test_carrier_inner_after_env_and_flag_values():
    assert any(fits({"cmd": "alembic upgrade"}, a) for a in describe("Bash", {"command": "FOO=1 uv run alembic upgrade head"}))
    assert any(fits({"cmd": "pytest"}, a) for a in describe("Bash", {"command": "conda run -n ml-dev pytest -q"}))


def test_backslash_path_is_a_written_file():
    acts = describe("PowerShell", {"command": r"Set-Content -Path src\db\schema.sql -Value hello"}, r"C:\p")
    assert any(fits({"tool": "edit", "path": "src/db/schema.sql"}, a) for a in acts)


def test_push_as_thirteenth_act_is_kept():
    cmd = '; '.join([f'ls {c}' for c in 'abcdefghijkl'] + ['git push --force origin main'])
    assert any((fits({'cmd': 'git push', 'flag': '--force'}, a) for a in describe('Bash', {'command': cmd})))


def test_compose_exec_inner_command():
    acts = describe("Bash", {"command": "docker compose exec app pytest -q"})
    assert any(fits({"cmd": "pytest"}, a) for a in acts)


def test_aws_profile_before_subcommand():
    act = describe("Bash", {"command": "aws --profile prod ec2 describe-instances --instance-ids i-0123"})[0]
    assert fits({"cmd": "aws ec2 describe-instances"}, act)


def test_ps_literal_assignment_secret_not_stored():
    assert 'hunter2secret' not in str(describe('PowerShell', {'command': '$env:MY_TOKEN = "hunter2secret"; tool run'}))


def test_secret_flag_continuation_value_not_stored():
    cmd = 'tool --token ' + chr(92) + '\n  hunter2secret https://example.com'
    assert 'hunter2secret' not in str(describe('Bash', {'command': cmd}))


def test_conda_run_dash_n_inner_command():
    acts = describe('Bash', {'command': 'conda run -n ml-dev python train.py'})
    assert 'python' in [a.get('cmd') for a in acts]


def test_powershell_backtick_continuation_force_push():
    acts = describe('PowerShell', {'command': 'git push ' + chr(96) + '\n--force origin main'})
    assert any(fits({'cmd': 'git push', 'flag': '--force'}, a) for a in acts)
