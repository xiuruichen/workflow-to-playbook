# workflow-to-playbook: let your coding agent ask how you judge a training run

This tool learns, from your own past decisions, when you stop, restart or leave a training run alone. You review the rules it finds and approve the ones that are right. Your coding agent (Claude Code) can then ask for your judgment through a tool, and it is told to stop and ask you whenever the rules do not cover the situation.

**Status: beta.** When v0.2.0b2 was released, no one outside the project had used it, and every result so far came from simulated or scripted people. The rules are guesses about one person's habits, not policy, and they can be wrong. Nothing in this tool ever acts on a run: it only gives advice.

## Is it worth your time?

Probably, if you watch runs often, use a coding agent, and act on numbers you could name. Probably not if you decide from the shape of a curve, or if every decision is different. In tests with made-up engineers ([what was measured](docs/does-it-help.md)):

- A one-number habit was learned from about 20 logged checks, and one with an exception from about 100. Rules were scored on later runs they had not seen.
- When the decisions followed no pattern, it asked a human instead of inventing a rule.
- With the `judge` tool, a 2B and an 8B local model each got 29 of 30 decisions right. Without it, the pasted log gave them 7 and 20, and the rules as text gave 1 and 30. Claude Sonnet got 30 of 30 from the pasted log alone, so with a strong model the gain is not accuracy: it is that you approve what the agent relies on, and that it asks when something is missing.

## Install (about 2 minutes)

You need Python 3.10 or newer. The install is one file from a GitHub release (the package is not on PyPI, so `pip install workflow-to-playbook` will not find it, and you should not install a package of that name from there). It needs no GPU, no API key and no screen recording.

Windows PowerShell (this avoids `Activate.ps1`, which PowerShell often blocks):

```powershell
python -m venv playbook-env
playbook-env\Scripts\python.exe -m pip install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.2.0b2/workflow_to_playbook-0.2.0b2-py3-none-any.whl
Set-Alias playbook (Resolve-Path playbook-env\Scripts\playbook.exe)   # lasts for this window; repeat it in a new one
playbook --help
```

macOS or Linux:

```bash
python3 -m venv playbook-env
playbook-env/bin/python -m pip install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.2.0b2/workflow_to_playbook-0.2.0b2-py3-none-any.whl
source playbook-env/bin/activate
playbook --help
```

If you use `uv`: `uv tool install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.2.0b2/workflow_to_playbook-0.2.0b2-py3-none-any.whl` puts `playbook` on your PATH.

## Try it on simulated data (about 3 minutes)

The sample is made up by a script: about 100 **simulated** checks over 10 runs, from an imaginary engineer who stops a run at 2 or more grad-norm spikes unless the batch size just changed. It is not anyone's real data.

```
playbook sample                        # writes sample_checks.csv (never overwrites a file)
playbook ingest sample_checks.csv
playbook learn
playbook review --approve-all --yes    # for the sample only; with your own data, run `playbook review` and read every rule
playbook judge --first-check spikes=3 batch_size=256
playbook judge --run sample-05 spikes=3 batch_size=512
```

`learn` should find three rules: with fewer than 2 spikes leave the run alone; with 2 or more spikes stop it unless the batch size just changed; if it just changed, leave it. `judge` answers `Stop run` for the first command. The second finds the previous check of that run and says which one it used.

## Connect Claude Code, then ask it one question

```
playbook mcp --install      # prints one line (the path to this Python is quoted); run that line once, then restart Claude Code
playbook agents-md          # in your project folder: adds to CLAUDE.md the instruction to call the judge tool; the rest of the file is left alone
```

The printed line registers the server for every project (`--scope user`). To remove it later: `claude mcp remove playbook -s user`. The block in `CLAUDE.md` lists no rules, so it cannot go out of date; the rules live in the tool and are read on every call.

Claude Code then has two tools. `judge` applies the rules you approved to the readouts it can see and says "ask a human" when it cannot be sure: a value is missing, the rule has few examples, you have not approved it, it failed on checks left out when the rules were fitted, or the numbers are outside what you have seen. When the answer is `none`, it means leave the run alone. `log_decision` records a decision you told the agent you made; it does not teach the rules until you confirm it in `playbook review`. If the agent writes an action in its own words ("killed run" where you say "Stop run"), the answer names the labels you already use, and `review` lets you map it to one of them.

With the sample still stored, try this in Claude Code (any folder):

> Run r12 is new and this is its first check. I see 3 grad-norm spikes and batch size 256. Use the playbook judge tool and tell me what it says.

You should see it call `judge` with `first_check` set and answer that the rule is to stop the run. (`judge` never assumes a first check on its own: without `first_check`, and with no earlier check of that run stored, it asks for the previous batch size. That is the intended behaviour.) Leave `batch_size` out and it should stop and ask you for it.

When you are done trying the sample, remove it so it is never mixed with your own checks: `playbook data --delete-sample`. It deletes only the simulated checks and the rules learned while they were stored (including any review you made of them); `playbook data` shows what is stored.

## Use your own data

Log a check as you make it (a few seconds). Use `--did nothing` for the checks where you looked and left the run alone: those teach the most.

```
playbook log --run r12 spikes=3 batch_size=512 loss=0.8 --did "Stop run" --why "diverging"
playbook log --run r12 spikes=0 batch_size=512 loss=0.7 --did nothing --fact warmup     # a fact the screen does not show
```

Logged something by mistake? `playbook data --delete-check ID` removes one check (`log` prints its id).

A fact needs a name of its own: the name of a value you log (`spikes`) is refused, because it could not mean both.

Or import past checks from a CSV with columns `run`, `time` and `action`, then your readouts (`time` can be a step number, a timestamp or an ISO date):

```
playbook ingest my_checks.csv
playbook ingest metrics.csv --checks my_checks.csv   # metrics.csv has run, time and readouts; each check takes the latest metrics of its run
```

Files separated by semicolons, tabs or bars are read as such, and a decimal comma (`0,5`) is read as 0.5 there. In a comma-separated file `0,5` is refused rather than guessed, and `1,234.5` is a thousands separator. A Weights & Biases export is fine: `_step` (or `_timestamp`) is the time when there is no plain time column, and `_runtime` and the like are ignored and named. Two columns that become the same readout name (`train/loss` and `train_loss`), a repeated column, or two runs that would be stored under one name (`a/b` and `a-b`) are refused with a message naming them. Identical rows inside one file are counted once.

Write numbers plainly (`0.5`, `1234`). Files with decimal commas or thousands separators are read when the meaning is certain and refused when it is not; the import summary says how they were read, so check it. Write a time zone in ISO times (`2026-01-05T10:00Z`) or leave it out everywhere; without one your computer's local time is assumed.

The summary lists the actions it found. `kill`, `Killed it` and `terminated` are three different actions to the rules, so merge the ones that mean the same: `playbook relabel "Killed it" kill`, or `playbook relabel "left it" nothing`. A cell that says `NaN` is left out; if a NaN loss is why you stopped, record it as a fact (`--fact loss_is_nan`).

A blank `action` means nobody looked and the row is skipped; only `none` or `nothing` is a decision to leave the run alone. A metrics export with thousands of rows nobody looked at cannot be used on its own, because it would teach false rules.

Then `playbook learn`, `playbook review` (approve, edit, reject or skip each rule, then answer questions about checks no rule explains), and `playbook learn` again after you log corrections. A rule that changes after learning goes back to unreviewed, and unreviewed or rejected rules only ever make `judge` ask.

## What it will not do

- It never stops, restarts or changes a run. It gives advice to you and your agent.
- It does not read your tracker, logs or code. It knows only what you log or import.
- It does not work from a few decisions: `learn` needs at least 6 checks and says it is thin under 40. Rules that combine several conditions need about 100.
- It does not read numbers off charts. Readouts are numbers you give it.

## Privacy

Everything stays on your computer. Checks, answers and rules are plain text files in one folder (`playbook data` prints where; set `PLAYBOOK_HOME` to move it). On macOS and Linux they are readable only by you. There is no telemetry and the tool itself makes no network calls; the MCP server talks to your agent over standard input and output. Text you type, such as `--why`, is scanned for key- and password-like strings before it is written; that reduces leaks, it does not prove there are none. `playbook data --delete` removes everything the tool stored.

**Please do not send your logs back yet.** Whether this needs an ethics review is still being decided.

## Troubleshooting

- `playbook` is not found: use the full path (`playbook-env\Scripts\playbook.exe` or `playbook-env/bin/playbook`) or the alias above.
- `learn` says there are too few checks: log or import more; it names the number it needs.
- `judge` says "ask a human": read `Why` and `Needed`. Supply the missing value; do not guess it.
- Windows PowerShell removes double quotes from JSON arguments, so `judge` takes plain `name=value` arguments.
- Something looks wrong with the stored files: `playbook data` shows them, and a damaged line is reported with its line number.

## More

- [Does it help?](docs/does-it-help.md): tests on simulated engineers and what they leave open.
- [Research write-up](docs/research.md): the method, the experiments and what failed. [Results](docs/results.md), [roadmap](docs/ROADMAP.md), [open questions](docs/open-questions.md).
- The older research tools (screen recording, local vision model, pilot kit) need the `record` extra: `pip install "workflow-to-playbook[record] @ https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.2.0b2/workflow_to_playbook-0.2.0b2-py3-none-any.whl"`.
- MIT license ([LICENSE](LICENSE)).
