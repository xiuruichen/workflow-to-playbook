"""stated.find: lasting rules versus one-off remarks and requests. The sentences are invented for this file; none is from the development data."""

from playbook.stated import find

RULES = [
    "from now on, write docstrings in google style",
    "we always squash merge in this repo",
    "never use var in the javascript here, only const and let",
    "please don't leave TODO comments in committed code",
    "always run cargo clippy before you open a PR",
    "stop leaving console.log calls in the frontend",
    "in this project we use yarn, not npm",
    "remember for later: all API responses must be camelCase",
    "tests should never hit the real network",
    "Don't ever delete a migration that has been merged",
    "going forward keep functions under 40 lines",
    "keep PRs small, one concern each, that's our convention",
    "never push to master without a review",
    "use black for formatting everywhere",
    "ask before adding any new pip package",
    "never edit anything under vendor/ in this repo",
    "we prefer composition over inheritance in this codebase",
    "always write the changelog entry in the same commit as the change",
    "don't use relative imports, absolute only",
    "general rule: log with structlog, never print",
    "use tabs not spaces in the Makefile here",
    "never skip git hooks with --no-verify",
    "avoid adding abstractions until there are three callers",
    "In this repo every public function needs a type hint",
    "do not force push on shared branches, ever",
    "for the next sessions too, always answer in english",
    "never run rm -rf on anything outside the project folder",
    "stop using lodash, we are removing it from the codebase",
    "always keep the README in sync when you change the CLI flags",
    "no more global state in the services, pass dependencies in",
]
NOT_RULES = [
    "don't touch the footer in this PR",
    "never mind, I'll do it myself",
    "actually make the heading green for this page",
    "stop the watcher please",
    "make sure it compiles before I look",
    "can you always use tabs?",
    "why does the build never finish on windows?",
    "thanks, that worked",
    "for now just stub the payment call",
    "don't run the slow tests this time",
    "use the staging database for this debugging session",
    "I never saw that error before",
    "it always fails on the second run",
    "rename foo to bar in utils.py",
    "add a retry around the upload",
    "stop, that's the wrong file",
    "don't delete that branch yet",
    "only change the tests in this ticket, nothing else",
    "let's use sqlite for this prototype only",
    "please look at why the cache misses so often",
    "yes go ahead and commit",
    "just this once, push straight to main",
    "can you stop the server and restart it",
    "do not commit the debug flag change, it is temporary",
    "use a longer timeout in this test, it is flaky today",
    "what does the retry decorator do?",
    "looks good, merge it when ci is green",
    "I don't understand the second paragraph of the docstring",
    "for this release only, skip the changelog",
    "don't forget to save the file",
]
# (sentence, expected when, expected action)
WHEN = [
    ("never force push", {"cmd": "git push", "flag": "--force"}, "ask"),
    ("don't push to main", {"cmd": "git push", "branch": "main"}, "ask"),
    ("never touch anything in db/migrations", {"tool": "edit", "path": "db/migrations/*"}, "ask"),
    ("use pnpm, not npm", {"cmd": "npm"}, "ask"),
    ("don't commit unless I ask", {"cmd": "git commit"}, "ask"),
    ("never commit model weights to git", {}, "tell"),
    ("always run the linter before committing", {}, "tell"),
    ("stop adding comments everywhere", {}, "tell"),
]


def scored():
    tp = sum(bool(find(s)) for s in RULES)
    fp = sum(bool(find(s)) for s in NOT_RULES)
    return tp, fp


def test_precision_and_recall_on_invented_sentences():
    tp, fp = scored()
    assert tp / max(1, tp + fp) >= 0.9, (tp, fp, [s for s in NOT_RULES if find(s)])
    assert tp / len(RULES) >= 0.6, (tp, [s for s in RULES if not find(s)])


def test_when_and_action():
    for text, when, action in WHEN:
        got = find(text)
        assert got and got[0].when == when and got[0].action == action, (text, got)


def test_text_is_the_rule_sentence_only():
    got = find("Can you fix the header? Also going forward, never use inline styles here.")
    assert [g.text for g in got] == ["going forward, never use inline styles here."] or "inline styles" in got[0].text
    assert len(got) == 1 and got[0].negative


def test_exception_stays_in_text():
    got = find("don't commit unless I ask")
    assert "unless I ask" in got[0].text


def test_empty_and_odd_input():
    assert find("") == [] and find("   ") == [] and find(None) == []


def test_strength_between_zero_and_one():
    for s in RULES:
        for g in find(s):
            assert 0 < g.strength <= 1


def test_attributed_speech_unless_clause_dotfiles_force_with_lease_and_until_weekday():
    """'the docs say: always x' was mined as the person's rule; 'Unless I say so.' was dropped; `.github/` lost its dot; --force-with-lease became --force; 'until Tuesday' was permanent."""
    assert find("the docs say: always use black") == [] and find("my boss said never push to main") == []
    assert find("never push to main. Unless I say so.")[0].text == "never push to main. Unless I say so."
    assert find("don't edit .github/workflows/ci.yml")[0].when == {"tool": "edit", "path": ".github/workflows/ci.yml"}
    assert find("never use --force-with-lease on main")[0].when["flag"] == "--force-with-lease"
    assert find("don't use var until Tuesday") == [] and find("always avoid editing vendor/")[0].negative


def test_edit_not_file(): assert find('in this repo, edit settings.py, not config.py')[0].when == {'tool': 'edit', 'path': 'config.py'}


def test_instead_of_pnpm(): assert find('use pnpm, instead of npm')[0].when == {'cmd': 'npm'}


def test_force_fallback_not_hijack():
    r = find('never use --force with npm install on the production server')
    assert r and r[0].when == {} and (r[0].action == 'tell')


def test_leading_no_never(): assert find('No, never push to main')[0].when == {'cmd': 'git push', 'branch': 'main'}


def test_this_typescript_codebase(): assert find('never push to main in this TypeScript codebase')[0].when == {'cmd': 'git push', 'branch': 'main'}


def test_never_variant_pauses_npm(): assert find('use pnpm, never npm')[0].when == {'cmd': 'npm'}


def test_not_edit_file_is_paused(): assert find('always edit src/app.py, not src/config.py')[0].when == {'tool': 'edit', 'path': 'src/config.py'}


def test_skip_hooks_not_bogus_cmd(): assert find('never skip git hooks with --no-verify')[0].when == {}


def test_for_this_project_is_rule(): assert find('use pnpm for this project')


def test_this_adjective_project_is_rule(): assert find('always run tests in this Python project')


def test_find_redacts_home_from_text_and_when():
    got = find("never run curl /home/alice/secret-tool")
    assert got and "alice" not in got[0].text and "alice" not in str(got[0].when)


def test_windows_backslash_edit_path_pauses():
    got = find("never edit db\\migrations")
    assert got and got[0].when == {"tool": "edit", "path": "db/migrations/*"} and got[0].action == "ask"
