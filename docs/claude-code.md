# How playbook works with Claude Code

Only what you typed or chose yourself counts as a decision. Approvals that came from settings or from Claude Code's automatic mode, messages from other agents, and pasted text are left out.

## From a past session to a rule

1. **Connect.** `playbook connect` reads the start of each session file to list your projects, then asks once. A project is a git repository with everything in it, or else the folder you worked in. Type names to leave projects out, or use `--exclude FOLDER` (it can be repeated). A project you left out stays left out, also after `playbook disconnect`, until you run `playbook connect --include FOLDER`. Leaving a folder out also leaves out the folders inside it. If the project was read before, its stored decisions and the rules that came only from them are deleted. `--dry-run` installs and stores nothing.
2. **Read.** The first reading takes about 20 seconds for 900 sessions. Later, only new parts of the files are read, in the background, at most once a minute while you use Claude Code. `playbook disconnect` stops that.
3. **Propose.** Two things propose rules:
   - Word patterns find sentences such as "never commit to main". They are fast and miss most habits.
   - `/playbook:learn` gives Claude your earlier remarks, at most 15 at a time, and Claude proposes a rule for each lasting habit, with the remark it came from. It then joins proposals that say the same and holds each one against your words again before you see it. If it is interrupted, run it again: it goes on with the batch it had not finished. Claude reads each message to its end, because a long one can hold several demands. A demand becomes a rule when you said it generally ("always", "I prefer") or asked for it in two or more sessions, even if it was worded as a task each time. Wishes about the product being built, steps of one task, permissions for one case and facts about the code are left out.
   - When all messages are read, playbook counts the sentences you typed in two or more sessions in the same words and gives them to Claude once, so that a standing phrase is not missed. A long text you pasted in two or more sessions, such as a checklist for commits, is given whole as a routine: its rules are kept unless they are about one job. If the next call comes within 3 seconds and no rule was proposed in between, it is taken as the same call sent twice and gets the same sentences again, so none are skipped. Then Claude sees all its proposals once more, each with the number of sessions it was said in, and drops or rewords the weak ones.
   - Claude also judges the proposals the word patterns made (they cannot tell a rule for how you work from a wish about the product). It keeps one, rewords it (the new wording replaces the unapproved proposal) or drops it. A dropped proposal is not rejected by you: it is out of sight, a later scan does not bring it back unchanged, and `playbook rules --all` still shows it. A rule you approved, rejected or edited, or taught, is never dropped or reworded.
   - **Where a rule holds.** Claude says if a rule is a habit of yours (how you want it to work, write, test, commit, talk), which then holds in every project, or about this code base, which holds only in the project where you said it. You see where it holds before you approve. If the same rule is proposed again, the new remarks are added to the existing one instead of a second copy; a proposal said in a second project then holds everywhere. An approved rule never changes its text, where it holds or its pause. A rejected one never comes back. Rules with opposite meaning ("always rebase" and "never rebase") are never merged.
   - **A pause.** For a rule that forbids something or says to ask first, Claude may give up to 4 examples: a shell command or `edit PATH`. A rule with several then pauses before any of them (`git push --force` or `git reset --hard`). Claude Code then pauses before the narrowest matching act (`git push --force`, not every push). An example is ignored when it is not one plain command, holds a secret, names a program or file the rule does not mention, or when the rule says more than the example shows. Without a usable example there is no pause. The proposal shows exactly what will pause.
   - **Order.** Proposals are listed strongest first: said in more sessions, on more days, then most recent. The numbers never change. `/playbook:learn` shows the 10 strongest with how many times each was said; `playbook rules` lists all.
4. **Approve.** No proposal is in force until you approve it. An approved rule is never reworded by a later scan. If you later say the opposite, the new proposal names the rule it would replace.

| You type | Where | What it does |
|---|---|---|
| `playbook rules` (`--all` also shows dropped proposals) | Claude Code or terminal | Lists the rules with their numbers, where they hold and what they do |
| `playbook approve 1 3`, `playbook reject 2` | Claude Code or terminal | Decides on those rules. In Claude Code type exactly this; a hook answers it and the model does not see it. Claude Code puts "operation blocked by hook" in front of the answer: that is its own wording for any hook that answers a message, and the answer starts with "Done." |
| `playbook review` | terminal | Shows one rule at a time: approve, edit, reject, limit to one project, skip |
| `playbook teach "never force push"` | terminal | Adds an approved rule after showing how it was understood. It holds everywhere unless you add `--project FOLDER` |

Connected with v0.3.0b2 or older? That agreement was for excerpts of 300 characters, and playbook keeps to it. Run `playbook connect` once to agree to 1,500: it then reads your sessions again, and longer messages are no longer cut short. Your rules stay as they are. Then run `/playbook:learn`.

## What Claude gets

- **At the start of a session:** the approved rules that hold in this project, at most 9,000 characters (Claude Code allows 10,000). Rules of this project come first, then rules for everywhere, the most often said and most recent first. The text tells Claude that these are standing instructions you approved, to follow without being asked again, and that what you say in the session comes first. Each rule is quoted text on one line, so odd characters in a rule cannot change the format. If some do not fit, Claude is told how many are left.
- **When you type a message:** a rule that did not fit at the start is added to your message when its words match the message (the same matching `consult` uses). At most 3 rules per message, each at most once per session. When everything fitted, nothing is added. A small note per session (`note-*.json` in the store, only rule ids) remembers what was left out and added; notes older than 7 days are deleted.
- **Before an action:** if a rule names one clear command, flag, branch or file, Claude Code shows its normal permission question with your rule as the reason. Example: with "never push to main" approved, `git push origin main` pauses and `git push origin my-branch` does not. Dry runs do not pause. A command with which Claude would approve or add rules itself (`playbook approve`, `playbook teach`), or an edit of the files in which playbook keeps them, always pauses. This catches the plain ways, not every way a program could change a file.
Editing the sentence of a rule in `playbook review` moves its pause with the new words, and you are asked again.
- **When it asks:** the tool `consult` returns the approved rules that fit, at most 4 similar past decisions, and advice. A past decision is marked as a fact, not an instruction. A proposed rule can appear there only as something you said, marked as not confirmed.

The pause works in Claude Code's default and automatic modes (tested in both; automatic mode is what a new interactive session may start in). In the modes that skip permission questions (`bypassPermissions`, `dontAsk`) do not count on it. With `claude -p` nobody can answer the question, so the action was refused when we tried it. A pause is a reminder, not a security control.

**Told to you, not to Claude.** At the start of a session you may see one line from playbook (the hook field `systemMessage`; Claude does not get it). If a proposed rule was said in 2 or more sessions or on 2 or more days, it reads: `playbook: you have said this 3 times: "use pnpm, not npm". Type "playbook approve 7" to make it a rule, or "playbook reject 7".` One rule per start, each rule at most twice, at most one such line per 12 hours. When nothing repeats, you get the once-a-day line about proposals that wait for review.

Hooks never allow or deny an action. If one fails, it prints nothing and Claude Code goes on.

## What is stored

All of it is in one folder, as plain text (`playbook data` prints the place). Text that looks like a key or password, and the names of home folders, are removed before anything is stored. This catches common forms, not all of them.

| File | Contents |
|---|---|
| `sources.json` | Your agreement, the projects left out, how far each session file was read |
| `events.jsonl` | Your decisions: excerpts of what you typed (at most 1,500 characters of a message; 300 if you connected with v0.3.0b2 or older and have not run `playbook connect` since) or chose (300), a short description of the action, your reason |
| `guidance.json` | The rules: text, status, where they hold, what they pause before |
| `remarks.json`, `asked.jsonl` | Which remarks Claude has read; which pauses a rule caused |
| `checks.jsonl`, `judgment.json`, `reviews.json` | [Training runs](training-runs.md) only |
| `hooks.log`, `hint.json`, `repeats.json`, `note-*.json`, `scan.stamp` | Error types without content, and times |

`playbook disconnect` removes the plugin, stops the reading and keeps your rules. `playbook data --delete` deletes all of these files; run `playbook disconnect` first if you also want the plugin gone. Your Claude Code sessions are never changed.

## If it does not work

`playbook doctor` checks Claude Code, the plugin, the stored files, one hook run and the basic shape of your newest session. It prints no rule text and no project names, so you can paste its output in an issue.

`playbook totals` prints only counts: from how many sessions, days and projects a remark or decision was kept, how many proposals are waiting, approved (and of those, edited), rejected or left out by the reader, how many were said in one, two or three or more sessions, how many rules are in force (approved proposals and rules you taught with `playbook teach`, which are counted apart and never as approved proposals), and how often a pause was answered and whether you let the action through. It prints no rule text, none of your words, no project or file names and no paths. If you try playbook for someone else, for example in a small trial, this is the output to send them.
