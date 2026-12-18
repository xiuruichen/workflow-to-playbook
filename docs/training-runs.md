# Training runs: teach your agent when you stop, restart or leave a run

This is the second use of playbook: your own judgment about machine learning training runs, as rules over the numbers you watch. It works without Claude Code sessions: you log checks, import them, or say the rule yourself.

## Say the rule yourself (one minute)

```
playbook teach "stop at 2 or more spikes unless the batch size just changed"
playbook judge --first-check spikes=3 batch_size=256
```

`teach` shows the exact conditions it understood and stores them only after you say yes. A sentence it cannot turn into conditions is refused with the part that was unclear. `changed_batch_size` in its answer is worked out by playbook from the previous check of the run; you never pass it. Names in the sentence must be the names of the numbers your agent will pass (`spikes`, `batch_size`).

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

`learn` should find three rules: with fewer than 2 spikes leave the run alone; with 2 or more spikes stop it unless the batch size just changed; if it just changed, leave it. `judge` answers `Stop run` for the first command (or `stop`, if you taught the rule above: a rule you said yourself comes first). The second finds the previous check of that run and says which one it used.

## Connect Claude Code, then ask it one question

```
playbook connect            # installs the plugin with the judge tool (see [the Claude Code tool page](claude-code-tool.md)); or, without reading any session: playbook mcp --install
playbook agents-md          # optional, in your project folder: adds to CLAUDE.md (or AGENTS.md if only that exists) the instruction to call the judge tool; the rest is left alone
```

`playbook mcp --install` prints one line that registers only the MCP server for every project; copy that line, run it once and restart Claude Code. To remove it later: `claude mcp remove playbook -s user`. The block in `CLAUDE.md` lists no rules, so it cannot go out of date; the rules live in the tool and are read on every call.

Two of the tools Claude Code then has are for training runs. `judge` applies the rules you approved to the readouts it can see and says "ask a human" when it cannot be sure: a value is missing, the rule has few examples, you have not approved it, it failed on checks left out when the rules were fitted, or the numbers are outside what you have seen. When the answer is `none`, it means leave the run alone. `log_decision` records a decision you told the agent you made; it does not teach the rules until you confirm it in `playbook review`. If the agent writes an action in its own words ("killed run" where you say "Stop run"), the answer names the labels you already use, and `review` lets you map it to one of them.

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

Logged something by mistake? `playbook data --delete-check ID` removes one check (`log` prints its id). Run `playbook learn` again so that the rules stop counting it.

A fact needs a name of its own: the name of a value you log (`spikes`) is refused, because it could not mean both.

Or import past checks from a CSV with columns `run`, `time` and `action`, then your readouts (`time` can be a step number, a timestamp or an ISO date):

```
playbook ingest my_checks.csv
playbook ingest metrics.csv --checks my_checks.csv   # metrics.csv has run, time and readouts; each check takes the latest metrics of its run
```

Semicolon files, decimal commas, thousands separators, percent signs, time zones and Weights & Biases columns: see [importing CSV files](importing.md). Anything that could be read two ways is refused with a message, never guessed.

The summary lists the readout names to use from then on (`grad spikes` becomes `grad_spikes`) and the actions it found. `kill`, `Killed it` and `terminated` are three different actions to the rules, so merge the ones that mean the same: `playbook relabel "Killed it" kill`, or `playbook relabel "left it" nothing` (upper and lower case do not matter). A cell that says `NaN` is left out; if a NaN loss is why you stopped, record it as a fact (`--fact loss_is_nan`).

A blank `action` means nobody looked and the row is skipped; only `none` or `nothing` is a decision to leave the run alone. A metrics export with thousands of rows nobody looked at cannot be used on its own, because it would teach false rules.

Then `playbook learn`, `playbook review` (approve, edit, reject or skip each rule, then answer questions about checks no rule explains; without a keyboard, `playbook review --list` and then `playbook review --approve 1 2`), and `playbook learn` again after you log corrections. A rule that changes after learning goes back to unreviewed, and unreviewed or rejected rules only ever make `judge` ask.

## Limits

- It never stops, restarts or changes a run.
- It does not read your tracker or numbers off charts. Readouts are numbers you or your agent give it.
- `learn` needs at least 6 checks and says it is thin under 40. Rules that combine several conditions need about 100.
- `judge` says "ask a human" when it cannot be sure; `Why` and `Needed` say what is missing. Do not guess the value.
- Windows PowerShell removes double quotes from JSON arguments, so `judge` takes plain `name=value` arguments.

What was measured, and what that does not show: [does it help?](does-it-help.md)
