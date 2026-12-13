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
    assert got["note"] == mcp_server.SECOND_READING
    got = mcp_server.past_remarks([r["id"] for r in got["remarks"]])
    row = next(r for r in got["repeated"] if r["said"] == "Update the notes and commit.")
    assert row["sessions"] == 3 and row["remark_ids"] == ["e0", "e1", "e2"]
    coding.suggest("After a change, update the notes and commit.", row["remark_ids"], True)
    last = mcp_server.past_remarks([])
    assert "repeated" not in last and last["to_check"][0]["sessions"] == 3
    end = mcp_server.past_remarks([])
    assert end["to_check_note"] == mcp_server.SELF_CHECK and not end["remarks"] and not end.get("repeated")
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
        assert sum(len(r["said"]) for r in got["remarks"]) <= (24000 if got["note"] == mcp_server.SECOND_READING else 12000) or len(got["remarks"]) == 1
        done = [r["id"] for r in got["remarks"]]
        seen += done
    assert len(seen) == 200 and len(set(seen)) == 100  # each one is read twice


def test_a_secret_split_over_two_lines_is_removed():
    assert "hunter2" not in tr.short('my password is\nhunter2hunter2 and it works\n' + "The page has a header.\n" * 5)


def test_claude_approving_everything_in_review_pauses():
    from playbook import hooks

    out = hooks.pre_action({"tool_name": "Bash", "tool_input": {"command": "playbook review --approve-all --yes"}, "cwd": "/work/x", "session_id": "s"})
    assert out["hookSpecificOutput"]["permissionDecision"] == "ask"
    assert not hooks.pre_action({"tool_name": "Bash", "tool_input": {"command": "playbook review --list"}, "cwd": "/work/x", "session_id": "s"})


def said(i, text, project="/work/x", session="s"):
    return Event(id=i, t=float(ord(i[-1])), session=session, project=project_key(project), project_name="x", kind="said", text=text)


@pytest.mark.parametrize("text,yes,no", [
    ("we don't use npm instead of pnpm", "npm install", "pnpm install"),
    ("you should not use npm instead of pnpm", "", "pnpm install"),
    ("we use pnpm, don't use npm", "npm install", "pnpm install"),
    ("use pnpm instead of npm", "npm install", "pnpm install"),
    ("we never use npm, edit config.py instead", "npm install", "edit config.py"),
    ("use git push --force-with-lease, not --force", "git push --force", "git push --force-with-lease"),
    ("npm install --force is banned on main in this repo, use yarn instead", "", "git push --force origin main"),
    ("never edit anything except notes.md", "", "edit notes.md"),
    ("don't touch generated files, edit config.py instead", "", "edit config.py"),
    ("never rm -R the data folder", "", "ls"),
])
def test_the_pause_is_before_the_forbidden_act_not_the_wanted_one(text, yes, no):
    from playbook.actions import describe, fits

    def pauses(act):
        got = describe("Edit", {"file_path": act[5:]}, "", "dev") if act.startswith("edit ") else describe("Bash", {"command": act}, "", "main" if "main" in act else "dev")
        return any(g.action == "ask" and g.when and fits(g.when, a) for g in find(text, lenient=True) for a in got)

    assert not pauses(no)
    assert not yes or pauses(yes)


def test_flags_and_branches_that_mean_the_same_act():
    from playbook.actions import describe, fits

    assert fits({"cmd": "rm", "flag": "-R"}, describe("Bash", {"command": "rm -rf build"}, "", "")[0])
    assert fits({"cmd": "git push", "branch": "main"}, describe("Bash", {"command": "git push --all origin"}, "", "dev")[0])
    assert not fits({"cmd": "git push", "branch": "main"}, describe("Bash", {"command": "git push origin dev"}, "", "dev")[0])


@pytest.mark.parametrize("text", ["PASS=hunter2hunter2", "pass=hunter2hunter2", "dbpass=hunter2hunter2", "pass = hunter2hunter2", "the password for the company's db/prod box is hunter2hunter2", "oauth2Pass=hunter2hunter2", "the password for the on-prem db.example.com box is hunter2hunter2"])
def test_more_ways_to_write_a_password(text):
    from playbook.security import redact

    assert "hunter2" not in redact(text)


def test_ordinary_sentences_with_pass_stay():
    from playbook.security import redact

    for text in ("Make the tests pass: run them twice", "PASS: 12 tests", "the second pass is slower", "bypass the cache", "compass=north"):
        assert redact(text) == text


def test_a_second_demand_with_one_shared_word_is_a_rule_of_its_own():
    assert not coding._about_the_same("Never push to main", "Always push the tags after a release")
    assert coding._about_the_same("never push to main", "Do not push anything to main without asking me")


def test_repeated_sentences_come_back_until_the_reader_is_done():
    tr.agree([])
    ev.add_events([said("a", "Format the code afterwards.", session="one"), said("b", "Format the code afterwards.", session="two")])
    mcp_server.past_remarks()
    mcp_server.past_remarks(["a", "b"])
    first = mcp_server.past_remarks(["a", "b"])  # after the second reading
    assert first["repeated"]
    assert mcp_server.past_remarks()["repeated"]  # interrupted: a new reading gets them again
    assert "repeated" not in mcp_server.past_remarks([])
    assert "repeated" not in mcp_server.past_remarks()


def test_again_on_every_call_still_ends():
    tr.agree([])
    ev.add_events([said("a", "Format the code afterwards.")])
    assert mcp_server.past_remarks(again=True)["remarks"]
    mcp_server.past_remarks(["a"], again=True)  # the second reading
    assert not mcp_server.past_remarks(["a"], again=True)["remarks"]


def test_a_remark_that_got_longer_is_read_again_and_an_old_secret_goes():
    tr.agree([])
    ev.add_events([said("a", "Never push to main"), said("b", "The box uses dbpass=hunter2hunter2 for now")])
    mcp_server.past_remarks(["a", "b"])
    ev.add_events([said("a", "Never push to main. And always write a changelog entry for it."), said("b", "The box uses dbpass=[REDACTED] for now")])
    assert [r["id"] for r in mcp_server.past_remarks()["remarks"]] == ["a", "b"]
    assert "hunter2" not in ev.events_path().read_text(encoding="utf-8")


def test_a_rejected_rule_stays_rejected_when_a_new_version_finds_another_pause():
    first = ev.Guidance(id="old", text="Never push to main", when={"cmd": "git push"}, action="ask", scope="*", origin="stated", status="proposed", evidence=["a"])
    coding.merge([first])
    ev.update_guidance(lambda items: setattr(items[0], "status", "rejected"))
    coding.merge([ev.Guidance(id="new", text="Never push to main", when={"cmd": "git push", "branch": "main"}, action="ask", scope="*", origin="stated", status="proposed", evidence=["a"])])
    assert [g.status for g in ev.read_guidance()] == ["rejected"]


@pytest.mark.parametrize("text,when", [
    ("Don't use git push --force.", {"cmd": "git push", "flag": "--force"}),
    ("Never run npm publish.", {"cmd": "npm publish"}),
    ("Never run `npm publish`. It goes live at once.", {"cmd": "npm publish"}),
    ("Never use git commit --no-verify!", {"cmd": "git commit", "flag": "--no-verify"}),
    ("Never use `rm -rf`.", {"cmd": "rm", "flag": "--recursive"}),
    ("Never edit files in migrations/.", {"tool": "edit", "path": "migrations/*"}),
])
def test_the_full_stop_of_the_sentence_is_not_part_of_the_command(text, when):
    assert [(g.action, g.when) for g in find(text)] == [("ask", when)]


def test_a_pause_approved_with_a_full_stop_in_it_works_after_the_upgrade():
    from playbook.actions import describe, fits

    assert fits({"cmd": "git push", "flag": "--force."}, describe("Bash", {"command": "git push --force"}, "", "main")[0])
    assert fits({"cmd": "npm publish."}, describe("Bash", {"command": "npm publish"}, "", "main")[0])
    assert not fits({"cmd": "git push", "flag": "--force."}, describe("Bash", {"command": "git push"}, "", "main")[0])


@pytest.mark.parametrize("text,wanted,forbidden", [
    ("we use pnpm, please don't use npm", "pnpm install", "npm install"),
    ("use docker stop instead of docker rm -f", "docker stop web", ""),
    ("Use pnpm install --no-cache instead of npm", "pnpm install --no-cache", "npm install"),
    ("Always push to main, don't push to develop", "git push origin main", "git push origin develop"),
    ("never push to dev, push to main instead", "git push origin main", ""),
    ("Push to develop instead, never push to main", "git push origin develop", "git push origin main"),
    ("use --force-with-lease instead of using --force", "git push --force-with-lease", ""),
    ("in this repo, use git push --force-with-lease here, don't use --force", "git push --force-with-lease", ""),
    ("never use --force and use git push --force-with-lease", "git push --force-with-lease", ""),
    ("in this repo, edit src/config.py and don't edit src/app.py", "edit src/config.py", "edit src/app.py"),
    ("never edit files in the src folder except src/app.py", "edit src/app.py", ""),
    ("Don't edit anything other than config.py.", "edit config.py", ""),
    ("never use npm, edit config.py instead", "edit config.py", "npm install"),
    ("Never install with npm, use pnpm instead", "pnpm install", ""),
    ("In this repo run pytest not npm test", "pytest", ""),
])
def test_the_wanted_act_never_pauses(text, wanted, forbidden):
    from playbook.actions import describe, fits

    def pauses(act):
        branch = next((b for b in ("develop", "main", "dev") if act.endswith(" " + b)), "work")
        got = describe("Edit", {"file_path": act[5:]}, "", branch) if act.startswith("edit ") else describe("Bash", {"command": act}, "", branch)
        return any(g.action == "ask" and g.when and fits(g.when, a) for g in find(text, lenient=True) for a in got)

    assert not pauses(wanted)
    assert not forbidden or pauses(forbidden)


def test_a_left_out_project_leaves_no_words_in_a_rule_that_stays():
    tr.agree([])
    ev.add_events([said("a", "Write short commit messages", project="/work/x"), said("b", "Short commit messages for the secret client", project="/work/y")])
    mcp_server.propose_rule("Write short commit messages.", ["a", "b"], everywhere=True)
    mcp_server.past_remarks(["a", "b"])
    ev.drop_projects({project_key("/work/y")})
    g = ev.read_guidance()[0]
    assert g.evidence == ["a"] and "secret client" not in "".join(p.read_text(encoding="utf-8") for p in ev.events_path().parent.rglob("*") if p.is_file())


def test_two_joined_proposals_leave_one_rule():
    tr.agree([])
    ev.add_events([said("a", "Run the tests before you commit"), said("b", "Run tests before a commit please")])
    one = mcp_server.propose_rule("Run the tests before you commit.", ["a"])["stored"]
    two = mcp_server.propose_rule("Always test first, then make the commit of the day.", ["b"])["stored"]
    mcp_server.propose_rule("Run the tests before you commit.", ["a", "b"], replaces=[one, two])
    assert [g.text for g in ev.read_guidance() if g.status == "proposed"] == ["Run the tests before you commit."]
