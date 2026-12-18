# Roadmap

## Goal

Recover **tacit knowledge** from observed computer work: not only what an expert did, but *when* they act, *when they deliberately don't*, and *why*, in a form they can read, dispute and correct, and that an agent can use. The hard cases are rules visible only across many sessions, decisions that are non-actions, and reasons that depend on context from days earlier. Target use case: an ML engineer deciding over two weeks which training runs to kill, restart or leave alone.

**Success statement:** the expert recognises the fitted rule as partly right and corrects it, and the corrected rule predicts their later decisions better than the first fit.

**Constraint:** everything runs on a light-load laptop, so deterministic code comes first and the small local model is used only where nothing else works.

## Change of direction (2026-12-18)

So far the project has recovered planted rules over on-screen text: knowledge that was undocumented, not knowledge that was unspoken. The owner chose to go after cues a person does not put into words, starting with chart shapes and then think-aloud audio. The real-person pilot is postponed for lack of time, not dropped. The success statement above still needs a real person, and every result until then is synthetic.

## Where we are (2026-12-18)

| Workstream | State | Evidence |
|---|---|---|
| Capture and playbooks (what) | built | four scripted scenarios, local model ([results.md](results.md#playbooks-on-four-scripted-scenarios)) |
| Decision log, including non-actions | built | real-capture check 40/40 on two domains; 50/50 in the [smoke test](smoke-test.md) |
| Rule induction (when) | built; chooses automatically between plain, ratio and rule-list fits | a single-regime rule from 40 visits; rate rules found with no flag; compound rules still need about 100 visits (invoice domain 0.72 at 40) |
| Elicitation (why) | built, scripted experts only | one round helps a little (+0.03 to +0.12) with a perfect expert; the 4B-driven interview now reads 17 of 20 clear answers and recovers the full (small) gain on fresh seeds; which misfit to ask first is unsolved |
| Agent export with judgment | built; rules callable as a tool (`judge`; strict by default: asks a human when anything needed is missing, thin, unreviewed or out of range; `--policy research` reproduces the published runs) | the 4B model with the tool scores what a mechanical reader of the rules scores; the rules fitted from 28 visits are the ceiling |
| Engineer beta: log, ingest, learn, review | built (`playbook log`, `ingest`, `learn`, `review`, `agents-md`, `mcp`, `sample`, `data`; the README is now a one-page first run and the research README is `docs/research.md`; core install, no recording, no model); not used by a real person yet | one place for checks (`PLAYBOOK_HOME`), context per run, drift measured within runs, nothing drives an answer until approved |
| Working rules from Claude Code sessions (v0.3.0b8, preview) | built: `connect`, `/playbook:learn`, `review`, hooks, `consult`, `teach` ([claude-code.md](claude-code.md)); tried on the author's sessions and on public logs of 14 engineers; the version after v0.3.0b3 failed its test on 24 other engineers (7 of 23 repeats covered, the bar is half); v0.3.0b4 keeps pasted routines and every demand of a message, and was not tested again | helps Claude on made-up engineers; did not predict a real person's later choices ([does-it-help.md](does-it-help.md)) |
| Observability classes | built, heuristic | checked only against planted ground truth |
| Chart-shape cues | built; synthetic only | 0.97 against 0.64 held-out when the choice turns on a curve's shape; the one cue tried outside the four features was missed; of five cues written blind to a wider list, two were recovered (H26) ([results.md](results.md#a-cue-the-person-does-not-state-amendment-12-h21-h25)) |
| Think-aloud audio | built (plumbing) | words kept beside each decision, never used as a feature; synthetic voice only, no real microphone or person |
| Real-person pilot | run by the owner only, on toy tasks; no expert yet | the stated cue (bumps) was missing from the features; [results.md](results.md#first-run-with-a-person-2026-12-18-one-participant-not-blind) |
| Evaluation | pre-registered, synthetic only | [evaluation-protocol.md](evaluation-protocol.md) with sixteen amendments |

Nothing has been tested with a real expert. Apart from toy runs by the project owner, everything so far used a scripted person, or an AI that wrote the rule it applied.

## Next steps, in order

1. **Cues no feature list covers** (H26: 2 of 5 blind cues recovered): show the person the two most similar curves they decided differently and ask what differs, instead of adding more features. It needs a person to answer, so it goes with the pilot below. Chart-shape features (amendments 12, 13) are done.
2. **Try think-aloud with a real microphone and a person** (with the pilot below). Plumbing is built.
3. **Run the pilot with one real person** (about 45 minutes; [pilot-guide.md](pilot-guide.md)). Done when the four scoring questions in the guide are answered, including a no. This is the only step that can show the goal is met, and it decides what is worth building next.
4. **A second stage with a real recorded task** (`record`, then `decisions --dwell 3 --navigation <words>`, `induce`, `elicit`, `replay`). Needs readouts that are text on screen.
5. **A human-labelled set for H7**: which steps a reviewer calls "reason not visible", to check the observability classes against people rather than planted truth.
6. **Design the interview questions and the scoring of answers with the team member working on them** ([interview-guide.md](interview-guide.md)), now that extraction works (17 of 20 clear answers); the open problem is *which* misfit to ask about, where nothing tried beat time order.
7. **Triage-type rules at 40 visits** (0.72 held-out, with or without automatic selection): the remaining failure of the induction fixes. Untried: structure from the person's own stated rule, and asking about thresholds.
8. **Re-score the four scripted scenarios** with the step-recall and flag-F1 metrics (needs a model run).
9. **A hint about rare factors** that is not dominated by chance ratio conditions (the H18 failure).
10. Cross-session memory and task models.

## Not built, on purpose

- **Cross-session memory** (Wang 2025): pooling decisions already supplies the cross-session context the experiments needed.
- **Task models** (Jiang 2026): no evidence yet that interleaved tasks are the bottleneck.
- **Training or fine-tuning a vision model:** no labelled data; general models already read arbitrary UIs.

## What each paper contributes to the code

| Source | Idea | Where | State |
|---|---|---|---|
| Iyamu 2026 (`iyamu2026activityframes`) | Model-free compilation of raw capture into evidence-linked episodes | `frames.py` | built |
| Wornow 2024 (`wornow2024wonderbread`) | Evaluate documentation (step recall) separately from judgment | `evaluate.py` | built; not re-scored |
| Brennig 2025, Zuin 2025 | Ask targeted questions to draw out tacit knowledge; iterate with self-critique | `elicit.py`; `interview.py` (`--llm`) | built; scripted experts; with a 4B model the bars on extraction and end-to-end gain were missed in round 1 and met in round 2 (H11, H13); which misfit to ask first is unsolved (H12) |
| Ng and Russell 2000 (`ng2000irl`) | Recover the rule behind behaviour, here as a readable classifier including the "no action" outcome | `induce.py` | built |
| Polanyi 1966, Nonaka and Takeuchi 1995 | Tacit versus explicit framing | `knowledge.py` | built; heuristic |
| Huang 2026 (`huang2026work2skill`) | Skills carry rules, dependencies and completion checks | `skill.py` | built; no agent replay yet |
| Wang 2025 (`wang2025awm`) | Persistent store of induced workflows | `memory.py` | not built |
| Jiang 2026 (`jiang2026taskmodels`) | Goal hierarchy and control flow | `taskmodel.py` | not built |
| Hayati 2026, Meng 2026 | Long-horizon, multi-day evaluation design | evaluation protocol | not started; needs real data |

VideoAgentTrek, Watch and Learn, VPT and ShowUI-Aloha are related work only (they train models or run agents). cotomi Act and Tacit Fragments could not be fetched and are not relied on. Details: [related-work.md](related-work.md).

## The observability rubric (a proposal)

The classes O1–O6 ([tacit-knowledge.md](tacit-knowledge.md#observability-classes)) are implemented as a 0–4 tacit score (a count of reasons, see `knowledge.py`). The proposal behind them scores five axes 0–2 each: articulability, observability class, context dependence, horizon (step, session, multi-session) and verifiability against held-out decisions. The class picks the method: record (O1–O2), pool and fit (O3–O5), ask (O6 and every disagreement). Neither the classes nor the rubric has been checked against human labels (H7).

## Risks

- Synthetic benchmarks show the plumbing works, not real-world accuracy.
- Real people are inconsistent and drift; the noise studies show compound rules degrade quickly, and a disagreement with a poorly learned rule is weak evidence of a hidden reason.
- A pause is a noisy proxy for attention.
- Capture assumes `Label: value` text and (plus one line chart per region given by hand) and needs `--dwell` and `--navigation` for long recordings.
- A cross-session decision log is more sensitive than one recording; keep the egress guard and archive encryption, and redaction (`security.redact`: well-known token shapes, `name=value` secrets, `scheme://user:pass@host`, W&B keys; git commit hashes are kept; exports redact the strings and keys before writing JSON, so the file always parses). Redaction reduces leaks, it does not prove there are none.
- Small local models follow exported rules worse than a mechanical reader does.
- Seeds and criteria were fixed in advance, but some choices (the domains' base rates, which options to test) were made by the people who read the results; the protocol's amendments list them.

## Open questions

See [open-questions.md](open-questions.md): the consent and ethics route for anyone other than the researcher, the scope of a first paper, the human-labelled set for H7, and the theme and participant for the pilot.

## Working rules for coding (v0.3.0b4)

Built: reading past Claude Code sessions after one yes, with lasting exclusions; only decisions the person made themselves count; rules from word patterns, from repeated rejections, and from Claude reading the person's remarks; approval of each rule; delivery at session start, with a message, as a pause before a matching action, and through `consult`; `teach` for coding habits and training runs; `doctor`.

Next: a week's trial by at least 5 engineers outside the project ([try-it.md](try-it.md)), which is a second way to pass [the bar](beta-bar.md#a-second-path-engineers-outside-the-project), written before any of them started.

New in v0.3.0b8: `playbook totals` also prints how many sessions were started since you connected, on how many days (each counts once; only a hash of the session id is kept). The trial counts wrong pauses per 10 of these sessions. [try-it.md](try-it.md) says plainly that `/playbook:learn` and `consult` show Claude your earlier messages.

New in v0.3.0b7: the description that Claude Code shows Claude for playbook's tools starts with the engineer's working rules and `consult`; advice on training runs comes after it. Before, it started with training runs, which most users of the coding rules do not have.

New in v0.3.0b6: a fix. Claude Code starts the hooks and the MCP server in the project folder, and `python -m` put that folder first on Python's import path, so a project with its own `playbook` package (a `playbook.py` file or a `playbook` folder with `__init__.py`) was run instead of playbook. In such a project the rules did not reach Claude, nothing paused, `consult` failed and `playbook approve` went to Claude, all without a visible error. Hooks and the server now start through a small script in the plugin folder, which puts only its own folder on the path. The line that `playbook mcp --install` prints starts the server the same way. `playbook doctor` reports a plugin built by an older version and shows the last line of a failing hook's error; its advice no longer says `pip install -e .`. After upgrading, run `playbook connect` again. The live check in CI now has such a package in its project folder.

New in v0.3.0b5: `playbook totals` (counts only, to share how a trial went) and a one-page trial guide ([try-it.md](try-it.md)). How rules are found did not change; the ideas measured since v0.3.0b4 are in [does-it-help.md](does-it-help.md).

New since v0.3.0b3: pasted routines (a text pasted in two or more sessions is read whole, and its rules are kept), all demands of a long message that is typed again kept, no page of repeated sentences skipped by a call sent twice, and plugin metadata (author, homepage, a description of its marketplace) for `claude plugin validate`.

New since v0.3.0b2: pauses that work when the sentence ends in a full stop and never land on the wanted command, excerpts of 1,500 characters after a new agreement, rules of up to 600 characters, sentences typed in several sessions counted by the program, a left-out project leaves no words behind in shared rules, more kinds of passwords removed, and a test on the public logs of other engineers.

New since v0.3.0b1: Claude drops or rewords proposals that were about the product, merges duplicates and shows the most repeated first; the person is told when they repeat something; 6,000 characters of rules at session start instead of 1,500; up to 4 commands per pause; a bar for the beta label written down before the tests ([beta-bar.md](beta-bar.md)); real Claude Code on Windows, macOS and Linux in CI. A review of every module found 146 mistakes that could be reproduced in v0.3.0b1; those still open are small, and 104 of the fixes have a test of their own.

Next:

0. Cover more of what a person repeats: 7 of 31 on public logs, where the bar is half ([does-it-help.md](does-it-help.md)). First calibrate the two judges against each other on the tuning half, because they disagree on the same pairs; then find the demands the reader leaves out or words too narrowly. The set-aside engineers are still unread.
1. Use by two or three engineers outside the project, with their sessions staying on their computers: how many proposals they approve, whether they still use it after two weeks, which pauses annoyed them.
2. Evidence on choices, not only on stated instructions: the one real test predicted none ([does-it-help.md](does-it-help.md#a3-one-real-person-v030b1)).
3. A way to notice that an approved rule no longer fits what the person does.

Not planned until those are answered: other coding agents, sharing rules in a team, any upload.

## Engineer beta (v0.2.0b2)

Built: a core install (no OpenCV, model or key), `log`, `ingest`, `learn`, `review`, `agents-md`, an MCP server with `judge` and `log_decision`, a packaged simulated sample (`playbook sample`; its runs are named `sample-NN` so `playbook data --delete-sample` can remove exactly them), and a CI job that installs the built wheel without extras and runs the README loop (`scripts/quickstart_check.py`).

A first live test with Claude Code 2.1.346 and an independent check found problems that are fixed before release: the `mcp --install` line (an option now stands between `--env` and the name, and `--scope user` registers the server for every project), action labels written two ways, `none` read as "no answer" (the answer now carries `meaning`), review edits with a malformed number, names that collide after normalising, W&B columns, semicolon and tab files with decimal commas, a `CLAUDE.md` block that listed rules and went stale (it now lists none), and tracebacks on bad input (one sentence now; `PLAYBOOK_DEBUG=1` shows the traceback).

v0.2.0b2 fixes what a second review and a repository audit found in v0.2.0b1. A fact named like a readout (`spikes`) replaced the number on every check, so one answer in `review` could wipe out the learned rules, and `judge` could answer with confidence from `facts={"spikes": true}` although no number was given; such names are now refused, and `learn` leaves out any that are already stored and says so. A reason given in `review` without a condition name made every later `learn` stop. In the research tools: typed passwords are masked (not only the field's value), answers naming one condition are united on every path, `fit_auto` ignores ratios added beforehand, files are replaced in one step, and damaged files, archives without decisions and an unreadable `.env` give a message. The published numbers do not change (the runs they come from keep the original way of applying answers).

It also comes from asking whether the tool is useful ([does-it-help.md](does-it-help.md)). Rules fitted to random decisions used to be answered with confidence; a rule now has to hold on checks left out of its fit, and all of them together have to match always giving the most common answer. `learn` took minutes on logs with eight readouts and a few slips; it takes seconds (the beta no longer tries the lookahead trees, and the rule list counts with bit masks, with the same results). `playbook relabel` merges two names for one action, percent cells are numbers, and `judge` names the facts an answer relied on, because a small model passed one nobody had stated.

An independent check of v0.2.0b2 found one more source of confident wrong answers, also in v0.2.0b1: rules wrote their thresholds with six digits, so a cut between token or step counts such as 1234564 and 1234565 was rounded and the values next to it were judged on the wrong side. Thresholds now keep as many digits as they need. The same check led to: the count of checks a rule predicts now requires that the rule itself names the outcome, a NaN metrics row is no longer replaced by an older number, confirming an agent's report cannot give a name two meanings, and one check can be deleted (`playbook data --delete-check ID`).

A language model that had only the README then walked through it and imported a messy log. It reached correct answers, and what it stumbled on was changed: the import says which names the readouts have from then on, `judge` lists the known names when one is not recognised, `review --approve 1 2` works without a keyboard, and the CSV details moved to [importing.md](importing.md).

Not done: use by anyone outside the project, a clean-machine timing by someone who has not seen the project, ethics review before any data comes back.
