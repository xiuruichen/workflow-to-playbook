# workflow-to-playbook: let your coding agent ask how you judge a training run

This tool learns, from your own past decisions, when you stop, restart or leave a training run alone. You review the rules it finds and approve the ones that are right. Your coding agent (Claude Code) can then ask for your judgment through a tool, and it is told to stop and ask you whenever the rules do not cover the situation.

**Status: a beta nobody has used yet.** No real engineer has tried it; every result so far comes from simulated or scripted people. The rules are guesses about one person's habits, not policy, and they can be wrong. Nothing in this tool ever acts on a run: it only gives advice.

## Install (about 2 minutes)

You need Python 3.10 or newer. The install is one file from a GitHub release. It needs no GPU, no API key and no screen recording.

Windows PowerShell (this avoids `Activate.ps1`, which PowerShell often blocks):

```powershell
python -m venv playbook-env
playbook-env\Scripts\python.exe -m pip install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.2.0b1/workflow_to_playbook-0.2.0b1-py3-none-any.whl
Set-Alias playbook (Resolve-Path playbook-env\Scripts\playbook.exe)   # lasts for this window; repeat it in a new one
playbook --help
```

macOS or Linux:

```bash
python3 -m venv playbook-env
playbook-env/bin/python -m pip install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.2.0b1/workflow_to_playbook-0.2.0b1-py3-none-any.whl
source playbook-env/bin/activate
playbook --help
```

If you use `uv`: `uv tool install https://github.com/xiuruichen/workflow-to-playbook/releases/download/v0.2.0b1/workflow_to_playbook-0.2.0b1-py3-none-any.whl` puts `playbook` on your PATH.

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

Remove the sample before you use your own data, so the two are never mixed: `playbook data --delete-sample`. It deletes only the simulated checks and the rules learned while they were stored; `playbook data` shows what is stored.

## Connect Claude Code

```
playbook mcp --install      # prints one line (the path to this Python is quoted); run that line, then restart Claude Code
playbook agents-md          # in your project folder: writes the approved rules into CLAUDE.md, between markers, leaving the rest of the file alone
```

Claude Code then has two tools. `judge` applies your approved rules to the readouts it can see and says "ask a human" when it cannot be sure: a value is missing, the rule has few examples, you have not approved it, or the numbers are outside what you have seen. `log_decision` records a decision you told the agent you made; it does not teach the rules until you confirm it in `playbook review`. To remove the connection later: `claude mcp remove playbook`.

## Use your own data

Log a check as you make it (a few seconds). Use `--did nothing` for the checks where you looked and left the run alone: those teach the most.

```
playbook log --run r12 spikes=3 batch_size=512 loss=0.8 --did "Stop run" --why "diverging"
playbook log --run r12 spikes=0 batch_size=512 loss=0.7 --did nothing --fact warmup     # a fact the screen does not show
```

Or import past checks from a CSV with columns `run`, `time` and `action`, then your readouts (`time` can be a step number, a timestamp or an ISO date):

```
playbook ingest my_checks.csv
playbook ingest metrics.csv --checks my_checks.csv   # metrics.csv has run, time and readouts; each check takes the latest metrics of its run
```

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

- [Research write-up](docs/research.md): the method, the experiments and what failed. [Results](docs/results.md), [roadmap](docs/ROADMAP.md), [open questions](docs/open-questions.md).
- The older research tools (screen recording, local vision model, pilot kit) need the `record` extra: install the same wheel as `"workflow-to-playbook[record] @ <the wheel URL above>"`.
- MIT license ([LICENSE](LICENSE)).
