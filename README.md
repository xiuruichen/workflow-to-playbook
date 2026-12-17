# workflow-to-playbook: your coding agent learns how you work

You tell Claude Code the same things again and again: use pnpm, never push to main, don't touch that config. `playbook` finds those decisions in your past Claude Code sessions, shows them to you as short rules, and gives the ones you approve to Claude in every new session. Before Claude does something you asked to be asked about, it stops and shows you your own rule.

You log nothing by hand. Everything is stored on your computer, and no rule is used until you approve it.

**Status: preview, not a beta (v0.3.0b7).** It does what it says, but it does not yet find most of what you repeat. What it catches best is text you paste again in several sessions, such as a checklist or a prompt you reuse: that becomes a rule you can approve. Other demands you repeat in your own words it finds less often: on our tests, about one in three. In the one-time test on the public chat logs of 24 set-aside engineers, the rules of the version before v0.3.0b4 covered 7 of 23 instructions that they typed again later (30%); the bar for a beta is half. v0.3.0b4 added the rules of texts you paste in several sessions and all demands of a long message that you type again; neither it nor this version was put to that test again. On 6 made-up engineers that were also used for tuning, Claude Haiku answered 95% of questions about later situations the way the engineer would, and 68% without playbook. Nobody outside the project has used it. It works with Claude Code only. Next comes a week's trial by engineers outside the project, which is a second way to pass [the bar for a beta](docs/beta-bar.md#a-second-path-engineers-outside-the-project). What was measured: [does it help?](docs/does-it-help.md)

## Install (about 2 minutes)

You need [Claude Code](https://claude.com/claude-code), and Python 3.10 or newer or [uv](https://docs.astral.sh/uv/getting-started/installation/), which brings its own Python. The Python that comes with macOS is often too old: check with `python3 --version`. The package is not on PyPI: do not install a package of this name from there.

With uv, on any system:

```
uv tool install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.3.0b7/workflow_to_playbook-0.3.0b7-py3-none-any.whl
```

Without uv, on Windows PowerShell:

```powershell
python -m venv $HOME\playbook-env
& $HOME\playbook-env\Scripts\python.exe -m pip install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.3.0b7/workflow_to_playbook-0.3.0b7-py3-none-any.whl
Set-Alias playbook $HOME\playbook-env\Scripts\playbook.exe   # for this window; repeat it in a new one
```

Without uv, on macOS or Linux:

```bash
python3 -m venv ~/playbook-env
~/playbook-env/bin/python -m pip install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.3.0b7/workflow_to_playbook-0.3.0b7-py3-none-any.whl
alias playbook=~/playbook-env/bin/playbook   # for this window; add it to your shell profile to keep it
```

## Start

**1. Connect.**

```
playbook connect
```

It lists your projects (for that it reads only the start of each session file) and asks once before it reads your decisions. You can leave projects out, there or with `--exclude NAME` (the project's name as listed, or its folder). `playbook connect --dry-run` installs and stores nothing. After connecting, restart Claude Code.

**2. Let Claude read your earlier remarks.** In Claude Code, type:

```
/playbook:learn
```

Most habits are said in passing ("don't use bin/dev for that, use ./bin/dev-local"). Claude reads such remarks from your past sessions and proposes a rule for what you said generally or asked for in several sessions, the ones you repeated most first. It drops proposals that were about the product you were building, not about how you work. This uses your normal Claude Code allowance.

**3. Approve what is right.** In Claude Code, send the chat message `playbook rules` to see the numbers (no slash), then exactly `playbook approve 1 3` or `playbook reject 2`. In a terminal, `playbook review` goes through the rules one at a time and lets you edit them or limit them to one project. Read each rule: some proposals are wrong.

That is all. New sessions are read in the background, and new proposals wait for your review.

## What happens in Claude Code

| When | What |
|---|---|
| A session starts | Claude gets your approved rules for this project. If you have so many that they do not fit in 9,000 characters, the rest is added when your message is about them. |
| You keep repeating yourself | At the next start you see one line: `you have said this 3 times: "use pnpm, not npm". Type "playbook approve 7" to make it a rule`. |
| Claude is about to run or edit something a rule asks to pause for | Claude Code shows its normal permission question with your rule as the reason. You decide. |
| Claude has a choice to make | It can call `consult`, which returns your rules and similar past decisions, or tells it to ask you. |

Playbook never allows or denies an action by itself. If it fails, Claude Code goes on as if it were not there. Details: [how it works with Claude Code](docs/claude-code.md).

## Useful commands

```
playbook teach "never force push"   # add a rule yourself; it holds everywhere unless you add --project FOLDER_OR_NAME
playbook rules             # your rules with their numbers
playbook doctor            # is everything connected and working?
playbook totals            # only counts (sessions read, proposals, approved, rejected, pauses), safe to send to someone
playbook scan              # read new sessions now
playbook data              # where the files are, what is stored
playbook disconnect        # remove the plugin from Claude Code; your rules are kept
playbook data --delete     # delete everything playbook stored (it asks first); run `playbook disconnect` before it to remove the plugin too
```

`connect` and `teach` ask before they do anything. In a script, where nobody can answer, add `--yes`.

## Training runs

Playbook can also learn when you stop, restart or leave a machine learning run alone, from numbers such as loss and gradient spikes, and answer your agent through the `judge` tool. Say the rule yourself (`playbook teach "stop at 2 or more spikes unless the batch size just changed"`) or let it learn from checks you log or import: [training runs](docs/training-runs.md).

## Privacy

- Before you say yes, playbook reads only the folder name at the start of each session file. After that it reads the projects you did not leave out.
- It stores excerpts of what you typed (at most 1,500 characters of a message) or chose (at most 300), and short descriptions of the actions you decided on (`git push --force`). It does not store code or command output. Key- and password-like text is removed first; that reduces leaks, it does not prove there are none.
- The tool makes no network calls and has no telemetry. What Claude sees becomes part of your Claude Code conversation like anything else you type there: approved rules, `consult` and `judge` answers, and the old remarks when you run `/playbook:learn`.
- Everything it stores is plain text in one folder (`playbook data` prints it).
- Please do not send your files or rules back to the project yet: whether that needs an ethics review is still being decided.

## Limits

- Claude Code deletes sessions after 30 days by default, so at first only the last month is there to learn from.
- Rules found by word patterns alone are often wrong on real messages. The `/playbook:learn` step finds more and words them better. Either way you are the check.
- A pause is set only when the rule names a clear command, flag, branch or file, or when Claude could give a matching example. You see what will pause before you approve. Other rules are told to Claude, which can still forget them.
- Claude Code does not document the format of its session files, so an update may break the reading. `playbook doctor` checks the basic shape of the newest session.
- The pause works in the modes where Claude Code asks for permission. It is a reminder, not a security control.

## If something is wrong

- `playbook` is not found: with uv, run `uv tool update-shell` and open a new terminal; otherwise use the full path from the install step.
- Nothing happens in Claude Code: restart it, then run `playbook doctor`.
- A rule pauses too often: `playbook review --list`, then `playbook reject N`.
- Upgrading from an earlier version: install the new file over the old one (with uv: `uv tool install --force` and the new link), then run `playbook connect`. If you come from v0.3.0b2 or older, it asks again because longer excerpts of your messages are stored now (1,500 characters instead of 300); then run `/playbook:learn` once more. Your checks and rules are kept. If `playbook connect` mentions an older registration, remove it with the command it prints.

## More

- [Trying playbook for a week](docs/try-it.md): a guide for an engineer who agrees to try it and report back counts only.
- [How it works with Claude Code](docs/claude-code.md): files, hooks, pauses.
- [Does it help?](docs/does-it-help.md) What was tested, on whom, and what is still open.
- [Research write-up](docs/research.md), [results](docs/results.md), [roadmap](docs/ROADMAP.md), [open questions](docs/open-questions.md).
- The older research tools (screen recording, local vision model, pilot kit) need the `record` extra: `pip install "workflow-to-playbook[record] @ https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.3.0b7/workflow_to_playbook-0.3.0b7-py3-none-any.whl"`.
- MIT license ([LICENSE](LICENSE)).
