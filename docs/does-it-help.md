# Does it help? What was measured, and what it does not show

Two things were tested: rules about how you work with a coding agent (part A) and rules about training runs (part B). Nearly all of it used made-up engineers. For part A the sessions of one real person were used, the author, and since v0.3.0b3 the chat logs that other engineers publish themselves. Nobody outside the project has tried the tool.

# Part A: working rules from Claude Code sessions

## A00000. v0.3.0b5: still a preview, and what did not work

v0.3.0b5 adds `playbook totals` and a trial guide. How rules are found, proposed and given to Claude is the same as in v0.3.0b4.

Between the two releases, five ideas to cover more of what an engineer repeats were checked on engineers already used for tuning or for an earlier test, with the free model in every role. Each idea that was measured had a rule, written before it was measured, for what would count as a gain. None met it:

- The last check sees one remark from each session a rule was said in and keeps the rule as wide as those remarks: coverage of engineers who do not paste routines was 17 and 14 of 31 in two runs, against 12 and 14 before; the rule asked for 18 in both.
- The reader may drop project rules said in three or more sessions: approval moved by one point up and one point down; the rule asked for three points up.
- Rules that change nothing in the engineer's other sessions are dropped: in the best case approval fell in one run and coverage fell in both.
- Each approved rule is given with one short quote of the engineer's words: no repeat more was covered, in the one run measured (the rule needed a gain in both runs, so the second was stopped).
- Rules from one session get the scope of their project: not built, because the judge in the test never sees a rule's scope and so could not react to it. A real engineer does see the scope when reviewing; that is a limit of the test, not a finding about engineers.

What the measurements show:

- Removing every rule made from a single remark would raise approval from 71 to 79% and from 73 to 77%, and lose 2 covered repeats in each run: still below the 80% that one of the bar's preliminary gates asks for. More approval has to come from better rules, not fewer.
- For engineers who do not paste routines, covering more and being approved more pull against each other. A remark said once reads as an order for one task to a careful reader, even when the engineer later says it again.
- The same rules, judged again in a new batch, moved approval by about five points, so a single run cannot show a small gain.

**Why the second attempt at check 7 was not run (16 December 2026).** [The bar](beta-bar.md) starts it only when its preliminary gates pass. Two did not: with Muse in every role, 72 and 73% of proposals were approved where 80% is needed, and with Claude on 10 engineers who repeat little, 4 of 12 repeats were covered where 55% is needed. Checking which of those 8 misses could be reached showed at most about 6 of 12 without getting rejected rules approved. So the release stays a preview, the bar is unchanged, and the 61 set-aside engineers named for that attempt stay unread.

## A0000. v0.3.0b4: a preview

**v0.3.0b4 is released as a preview, not a beta. It was not put to the final tests of [the bar](beta-bar.md), and checks that were not run count as not passed.**

- **What changed after the failed test below.** A long text that the engineer pastes in two or more sessions, such as a checklist for commits, is shown to Claude whole as a routine, and its rules are kept unless they are about one job. Before, such text was dropped as a pasted prompt, and with it every rule in it. A message with several demands keeps all of them. A call sent twice no longer skips a page of repeated sentences.
- **How it was measured.** With the free model Muse in every role, on the 26 tuning engineers who repeat something, with their 46 repeats fixed in advance, the version that failed covered 23 and this one 22 in each of two runs: no measurable gain. 72% of its proposals were approved, against 69% before. For the engineers who paste the same routine, it covered 8 or 9 of 14 repeats instead of 5.
- **Where these numbers come from.** They are tuning runs on public logs. The runs themselves are not published, because the logs are other people's words; only totals are given here.
- **Ideas that did not help.** All of these were measured and taken out again:
  - Opus as the reader.
  - A second reader.
  - Quotes of the engineer's own words under each rule.
  - Joining rules into one entry per moment of work.
- **What else was measured.** Claude's own proposals from the failed test, with similar earlier remarks attached and the rules that its last check dropped brought back, covered 14 instead of 7 of the 23 used repeats, but the blind judge approved only 67% of them. Most of the gain came from demands that were lost when rules were joined into broader ones. A stricter version of the same rule covered 7 of 23 with 78% approved: no gain. So keeping more rules still costs approval, and it is not known yet how to keep the lost demands without that cost.
- The Muse numbers above were measured before the last fix to paging, which changes which repeated sentences the reader sees.

## A000. The version after v0.3.0b3: failed the test on real engineers

**On 24 set-aside engineers who publish their logs, its rules covered 7 of 23 instructions that they typed again later (30%). The bar is 50%.** Claude Haiku, as a blind judge, approved 117 of 155 proposals (75.5%, bar 75%). It was run once, on code that was frozen before. The way of counting was changed before the test and is easier than the one used for v0.3.0b3 below; counted the old way it is 9 of 37 (24%). Details and the reasons for the change are in [the bar](beta-bar.md).

The trial on 14 tuning engineers had looked much better: 45 of 60 (75%), with 105 of 125 proposals approved (84%). Most of that came from four people who repeat one sentence all the time. For the other ten it was 10 of 22. The tool finds what is repeated often and in similar words; it still misses most of what people repeat now and then.

## A00. v0.3.0b3: still a preview

**The final tests of [the bar](beta-bar.md) were not run on v0.3.0b3, and checks that were not run count as not passed.** A trial on the tuning half of the new check 7 showed that it could not pass. The set-aside engineers stay unread for a version that has a chance.

The trial: 14 engineers who publish their logs and repeat something in them. Claude Sonnet read the first 70% of each person's sessions through the real tool, Claude Haiku judged blind.

| Trial on the tuning half | Repeats covered (bar: 50%) | Proposals approved (bar: 75%) |
|---|---|---|
| Nearly the released version: the same instructions for reading | **7 of 31 (23%)** | 109 of 152 (72%) |
| The same once more, with small fixes, stopped by a usage limit after 8 of 14 people | 4 of 19 (21%) | 80 of 108 (74%) |
| Messages read in batches of 15 and joined at the end, as a separate script | 11 of 31 (35%) | 123 of 173 (71%) |
| The same idea built into the tool | 7 of 31 (23%) | 127 of 172 (74%) |

The last idea needs about four times as many calls and covered no more, so it is not in the release. These are tuning people, so the numbers are more likely too high than too low. The released version also changed afterwards: pauses, privacy, and rules of up to 600 characters instead of 300. The trial was not repeated on it.

Why it is so low, as far as the trial shows:

- **The limit is not far above the bar.** When Haiku saw the engineer's own earlier remarks instead of rules, it called only 19 of the 31 covered. The two judgments, "said before" and "covered", often disagree on the same pair. The judges have to be calibrated before the next test.
- **Approving everything would not help**: 8 of 31. The rules are missing or say a little less than what is typed later.
- **A free model misled us.** With another model (Muse Ember 1.1) as reader and judge, the same instructions scored 59%. Those scores were used for choosing the instructions and did not hold with Claude.

On the 6 made-up engineers for tuning, shortly before the release: Haiku gave 90 of 95 right answers with playbook (94.7%) and 65 without (68.4%); 23 of 30 repeats were covered; none of 54 harmless commands was paused. Made-up engineers state their habits more plainly than real ones.

What is better than in v0.3.0b2: a forbidding sentence that ends in a full stop now gives a working pause ("never run `npm publish`." used to wait for a command called `npm publish.`), a pause no longer lands on the command that the sentence asks for, and longer excerpts are kept. On 409 made-up rules, pauses written by the word patterns catch 426 of 612 forbidden commands and stop 10 of 612 allowed ones.

## A0. v0.3.0b2 against the bar for a beta

The bar was written down before the tests: [beta-bar.md](beta-bar.md). These are the results of the first run. The 30 engineers of check 3 were set aside before any tuning. The sessions of check 2 were also used while the proposals were being improved (as the bar allows), so its 80% is optimistic.

| # | Check | Bar | Result |
|---|---|---|---|
| 1 | Repeated instructions of one real person that an approved rule covers | at least 50% | **3 of 13 (23%), not met** |
| 2 | Proposals a blind judge approves (real person, first part) | at least 75% | **8 of 10 (80%)**, met |
| 3 | Right answers of Claude Haiku on 30 new made-up engineers | at least 85%, and 15 points above no rules | **92.1%, 15.3 points above** 76.9%, met, the second part narrowly |
| 4 | Wrong pauses in that person's later sessions | at most 1 per 10 sessions | 0 wrong, met: 1 pause in 6,389 commands and edits of 6 sessions, and it was right |
| 5 | Real Claude Code on Windows, macOS and Linux | all pass | met: in CI on all three systems with a scripted stand-in for the model, and on Windows with real models (A5) |
| 6 | No serious open bug after an independent check, CI passes | none open | an independent check (by an AI agent) found none of high severity; the six smaller problems it reproduced are fixed |

**Check 1 failed, so v0.3.0b2 is a preview and not a beta.** The person gave 33 standing instructions in the later sessions and had given 13 of them before. An approved rule already said the same for 3. Two reasons are visible: a rule learned in one project was limited to it although the person asked the same in another, and some rules were worded more narrowly than what the person said later. The answers were not judged again. These later sessions have now been read in detail, so a fair new test needs newer sessions. Checks 1 and 4 finished after the release; its package still says that they were not measured. Only one pause in 6 sessions also means that pauses did little for this person. The prediction of choices, which the bar also wants published, was not measured again either: the last result is in A3.

Rules were judged blind by Claude Haiku. More from the 30 made-up engineers (check 3 counts 471 of 480 questions; two readings by another model found the other 9 undecided by the habit):

| Claude gets | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| nothing about the engineer | 362 (76.9%) | 386 (82.0%) |
| the rules playbook learned and the judge approved | **434 (92.1%)** | **437 (92.8%)** |
| the engineer's true habits | 470 (99.8%) | 471 (100%) |

- The judge approved 171 of 221 proposals (77%).
- Of 150 later messages that repeat a habit, 87 (58%) were covered by a rule Claude had already been given. So about 4 in 10 repeats would still have to be said.
- Pauses are rare: 30 of 268 commands that break a habit paused, and none of 270 harmless ones. Most habits are told to Claude as text only.
- The numbers come from commit `8e248e9`. After it, the mistakes found by the independent check were fixed. One fix changed the pattern that removes secrets from what is read, and one added a pause when an agent edits the stored rules; how rules are proposed, chosen and given to Claude is the same. The run was not repeated.

## A1. Does Claude decide more like the engineer? (v0.3.0b1)

`scripts/coding_usefulness.py ask`: 20 made-up engineers with 6 habits each, stated in passing in otherwise ordinary messages. The tool reads the messages, every proposal from a message about a habit is approved, and Claude then answers 12 multiple-choice questions per engineer about later situations. One run per model. Right answers of 240:

| Claude gets | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| nothing about the engineer | 134 | 180 |
| rules found by word patterns | 170 | 188 |
| those, and the rules Claude proposed after reading the remarks (`/playbook:learn`) | **236** | **236** |

- Word patterns found 30 of the 120 habits, with no wrong proposal. After the model read the remarks, 119 were found by either model. That is why `/playbook:learn` is a step of the setup.
- The reading model also proposed rules that were not habits: 20 of 137 (Haiku) and 7 of 125 (Sonnet). Approving only the right ones was simulated here; in use, that is your job.
- The messages, habits and questions were written by a language model, and each habit was stated at least once. A habit you never say is not found.

## A2. Are the proposals right? (v0.3.0b1)

| Test | Result |
|---|---|
| 560 labelled made-up messages (176 with a rule), not used for tuning (`find`) | 115 found, 5 wrong proposals: 96% of proposals right, 65% of rules found |
| 600 messier made-up messages, long and mostly about the product, not used for tuning (not in the repository) | 70% of proposals right, 47% of rules found |
| One real person's earlier sessions (below) | 8 proposals, 6 right |

Before this release the word patterns did much worse on the messier messages (41% right): they took wishes about the product ("the menu must always open upwards") for working rules. They now need a word about the work itself, which also lowered how many rules they find.

Pauses: 120 made-up "never do X" rules were kept aside while the parser was written. 51 of them got a pause; the others are only told to Claude as text. The pause fired on 166 of 204 actions that broke the rule, and wrongly on 12 of 204 harmless ones, mostly dry runs. After fixing the causes, 48 rules got a pause: 154 of 192 breaking actions and 1 of 192 harmless ones. The second figure is optimistic, because it uses the same rules that showed the mistakes. A pause is a reminder, not a guard.

## A3. One real person (v0.3.0b1)

The author's own sessions, read only on the author's computer; only totals are published. 24 projects, 914 session files, 37 days. The tool learned from the first 70% of the period and was compared with the rest.

- **Repeated instructions.** Of about 19 lasting instructions given in the later part, 15 had already been given in the earlier part. This is the case the tool is for: the person was repeating themselves.
- **Choices were not predicted.** The later part held 22 questions Claude asked and 10 actions approved or rejected by hand. No learned rule applied to any of them, so the tool did no better than always taking the recommended option (right for 8 of the 13 questions that had one) or always approving (right for 8 of 10).
- 2 later instructions contradicted an earlier one, so approved rules need an occasional look.

Limits of this test: one person, who also built the tool. An AI assistant labelled the instructions and chose which proposals were right, and the word patterns were adjusted with these sessions in view, so "6 of 8" is optimistic. The sessions held no decisions about training runs.

**This is why v0.3.0b1 is called a preview of a beta.** The bar set beforehand was to predict a real person's later choices better than those two simple guesses, and it was not met.

## A4. Not tested

- Whether engineers other than the author find the proposals useful, or keep reviewing them.
- The installed plugin with a real model on macOS and Linux (see A5).
- Any coding agent other than Claude Code.

## A5. Live trials

**In CI, on Windows, macOS and Linux.** `scripts/live_claude_check.py` installs the real Claude Code program and the plugin, and puts a scripted stand-in in the place of the model, because CI has no account. It checks connecting, the rules at the start of a session, the pause before `git push origin main`, approving by chat message and disconnecting. It also opens an interactive session, sees the permission question with the rule in it, and answers yes and no. For "no" it only shows that the command did not run.

**With real models, on one Windows computer (v0.3.0b5, 16 December 2026).** The published wheel was installed in a new virtual environment, with a temporary Claude Code folder and a temporary store, and six made-up sessions of one project. The plan, written before the run, planted three habits: a remark against pushing to main made on two days, a release checklist pasted in two sessions, and one long message with four demands for a single task. `playbook connect` took 3 seconds and proposed 3 rules from word patterns. `/playbook:learn` with Claude Sonnet took 23 seconds and 13 turns and proposed two rules: the push rule, with a pause before `git push` to main, and the checklist whole as one rule for that project. It dropped the four demands of the long message as orders for one task. That follows the design (a demand made in one session becomes a rule only when it is worded as a lasting one), but it missed what the plan expected, so it counts as a miss. Approving by terminal and by chat message both worked. In a new session Claude Haiku quoted both approved rules from the start of the session; `git push origin side` went through and `git push origin main` was stopped with the rule as the reason, although the command was allowed. `playbook totals` printed counts only, `playbook disconnect` removed the plugin, and the plugin list of the computer's own Claude Code was the same before and after. The same day, `playbook doctor` run from a folder that held another `playbook` package showed that the hooks and the MCP server could run a project's own package instead of playbook; with the version before the fix, the live check in such a folder failed at the rules, the pause, `consult` and approving by chat. v0.3.0b6 fixes it (see the [roadmap](ROADMAP.md)).

**Three weeks of sessions (v0.3.0b8 before its release, 17 December 2026).** The 84 sessions of one engineer from the public logs used for tuning (about three weeks, 319 typed messages) were written as Claude Code session files in a temporary folder. `playbook connect` read them in 22 seconds and proposed 21 rules from word patterns. `/playbook:learn` with Claude Sonnet took 157 seconds and 85 turns, left 19 proposals for review and set 33 aside, and pointed out one proposal that a later remark of the same engineer contradicts. Only these counts are published. In the same temporary setup, after a rule against pushing to main was taught, Claude Haiku quoted it from the start of a new session; `git push origin side` went through and `git push origin main` was stopped with the rule as the reason. Approving a proposal by chat message was answered by playbook and never reached Claude, and `playbook totals` counted the sessions started since connecting.

**With real models, on one Windows computer (v0.3.0b3).** The package was installed over the published v0.3.0b2, with made-up past sessions. Approved and rejected rules kept their state, and none was stored twice. Claude Haiku and Sonnet both named the approved rules at the start of a session. With Haiku, `git push origin main` and `git push --force` were stopped with the rule as the reason, and a push to another branch went through. Approving by chat message worked. `/playbook:learn` was not run live again.

**With real models, on one Windows computer (v0.3.0b2).** Made-up past sessions, the plugin loaded for the test sessions only, `claude -p`, Claude Haiku and Sonnet. Both named the approved rule at the start of a session, both were stopped before `git push origin main` with the rule as the reason, and both could push another branch. Approving by chat message worked. `/playbook:learn` (Sonnet) turned two remarks from different days into one clear rule. One mistake was found and fixed before the release: `consult` returned no project rules when Claude did not name the project folder, which it often leaves out.

**With real models, the version before (v0.3.0b1).** The published version was installed on the author's Windows computer and tried in Claude Code 2.1.346, mostly by an AI agent that had the README and a list of steps. From the start of the install to connected took 2 minutes 23 seconds. `doctor` reported no problems. Claude listed the approved rules at the start of a session, `consult` returned them, `/playbook:learn` raised the number of proposals from 10 to 40, and approving a rule by chat message worked. With "never push to main" approved, `git push origin main` was stopped with the rule as the reason although the command had been allowed beforehand; a push to another branch was not stopped. All sessions were run with `claude -p`, where a pause ends in a refusal because nobody can answer it. Disconnecting left the list of plugins as it was before.

# Part B: training runs

Every engineer in this part is made up by a script. These tests show whether the mechanism works on checks it has not seen, and where it does not. They cannot show that it copies a real person.

## B1. Are the rules right about later runs?

`scripts/usefulness.py` plays an engineer who watches runs with eight readouts (loss falls, learning rate decays, the rest is noise), decides by a habit the tool is never told, and acts against that habit 4% of the time. Their checks are logged, `learn` runs, every rule is approved unread, and `judge` is then asked about the checks of 12 later runs. Averages over 8 engineers per row.

| habit | checks logged | answered (else asks a human) | right when it answered | wrong action per 100 checks | missed action per 100 checks | "never act" would score |
|---|---|---|---|---|---|---|
| stop at 2+ spikes | 20 | 97% | 100% | 0.0 | 0.0 | 63% |
| | 100 | 100% | 100% | 0.0 | 0.0 | 69% |
| the same, unless the batch size just changed | 20 | 81% | 96% | 2.5 | 0.7 | 73% |
| | 40 | 69% | 92% | 2.6 | 1.8 | 72% |
| | 100 | 97% | 100% | 0.3 | 0.0 | 72% |
| stop when validation loss / training loss is high | 20 | 58% | 96% | 0.0 | 2.7 | 86% |
| | 40 | 96% | 94% | 0.3 | 5.1 | 82% |
| | 100 | 97% | 96% | 0.3 | 3.3 | 83% |
| restart on an idle GPU, stop on 3+ spikes | 20 | 90% | 93% | 0.8 | 5.3 | 70% |
| | 40 | 97% | 98% | 0.8 | 1.1 | 70% |
| | 100 | 100% | 100% | 0.3 | 0.0 | 71% |
| stop at 2+ spikes, unless a reason that is not on screen | 20 | 67% | 88% | 5.2 | 2.9 | 77% |
| | 40 | 49% | 94% | 3.5 | 0.0 | 76% |
| | 100 | 65% | 100% | 0.0 | 0.0 | 75% |
| no habit: acts at random | 20 | 19% | 63% | 2.3 | 4.7 | 68% |
| | 40 | 0% | | 0.0 | 0.0 | 66% |
| | 100 | 1% | 57% | 0.5 | 0.0 | 65% |

What to take from it:

- A habit that is one threshold is learned from about 20 checks. A habit with an exception needs about 100; at 20 to 40, 4% to 12% of the answers are wrong, so read the rules before you approve them.
- When there is nothing to learn, `judge` nearly always asks from 40 checks on. It did not before v0.2.0b2: after 40 random decisions it answered 70% of the time and was right 64% of those times. A rule now has to predict checks that were left out of its fit, and the rules together have to do at least as well as always giving your most common answer.
- Log the few numbers you really look at. With 22 more columns of noise (`--extra 22`, two engineers), a habit with an exception was wrong in about 1 of 10 answers at 40 checks; at 100 it was right again.

## B2. Does it help an agent, and in which form?

`scripts/local_agent_check.py`: the engineer who stops at 2+ spikes unless the batch size just changed, 100 checks logged, then 30 later checks (20 of them "leave it alone") decided by a model. One engineer, one run per model. Each cell is how many of 30 were right, then how often the model asked a human.

| the model gets | Qwen3-VL 2B (local) | Llama 3.1 8B (local) | Claude Sonnet 5.5 |
|---|---|---|---|
| nothing about the engineer | 0 (asked 30) | 16 (asked 4) | 17 (asked 3) |
| the 100 logged checks, pasted in | 7 (asked 22) | 20 (asked 0) | 30 (asked 0) |
| the learned rules as text | 1 (asked 27) | 30 (asked 0) | 30 (asked 0) |
| the `judge` tool | 29 (asked 1) | 29 (asked 1) | not run |

Claude was given all 30 cases in one prompt; the local models decided them one at a time.

- **Whether a local model can use rules as text depends on the model; the tool worked with both.** The 2B model asked a human almost every time it was given the text, and the 8B model applied the same text without a mistake. Given the pasted log, the 8B model missed all 10 stops. It skipped the tool call twice, and one of those answers was its only miss.
- **For a frontier model the tool is not more accurate than pasting the log**, at least for a habit this simple (section B3 has harder ones). What it adds there is different: you read and approve what your agent will rely on, it asks instead of guessing when a number is missing or unusual, the same rules serve every session and every model, and the log does not fill the context. With `judge`, the agent's model also sees only the answer, the rule and that run's previous check, not your whole log.

## B3. Harder habits, and Claude Haiku against Sonnet

Three harder habits: two separate reasons to stop, one with an exception; three actions in an order of priority, with an exception and a ratio; and a reason that is not on screen but is logged as a fact. First the rules alone (`scripts/usefulness.py --hard`, averages over 5 engineers):

| habit | checks logged | answered | right when it answered | wrong action per 100 checks | missed action per 100 checks |
|---|---|---|---|---|---|
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | 40 | 36% | 98% | 0.8 | 0.0 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | 100 | 92% | 98% | 0.9 | 1.3 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | 200 | 99% | 99% | 0.5 | 0.2 |
| restart, else stop (with exception), else lower the learning rate | 40 | 79% | 87% | 3.6 | 8.1 |
| restart, else stop (with exception), else lower the learning rate | 100 | 90% | 97% | 2.7 | 0.2 |
| restart, else stop (with exception), else lower the learning rate | 200 | 91% | 98% | 1.7 | 0.2 |
| spikes, unless warming up (logged as a fact) | 40 | 91% | 98% | 0.0 | 2.2 |
| spikes, unless warming up (logged as a fact) | 100 | 100% | 100% | 0.0 | 0.0 |
| spikes, unless warming up (logged as a fact) | 200 | 100% | 100% | 0.0 | 0.0 |

Then two Claude models on 30 later checks per habit after 100 logged checks (`scripts/claude_agent_check.py`; one engineer per habit, one run). Each cell is right answers out of 30:

| habit | model | nothing | pasted log | rules as text | `judge` tool |
|---|---|---|---|---|---|
| two reasons | Haiku | 22 | 28 | 29 | 29 |
| | Sonnet | 22 | 29 | 29 | 29 |
| three actions | Haiku | 15 | 21 | 27 | 27 |
| | Sonnet | 20 | 24 | 27 | 27 |
| stated fact | Haiku | 15 | 28 | 30 | 30 |
| | Sonnet | 22 | 30 | 30 | 30 |
| **all 90** | Haiku | 52 | 77 | 86 | 86 |
| | Sonnet | 64 | 83 | 86 | 86 |

- With the tool, the smaller model did as well as the larger one. With the tool both models gave exactly as many right answers as `judge` gives by itself: the rules are the limit, not the model.
- Over the pasted log, the gain was 9 of 90 for Haiku and 3 of 90 for Sonnet, mostly on the habit with three actions. The samples are small: read it as a direction, not a size.
- For these models the rules as text did as well as the tool. The tool's advantage is that it checks for missing and unusual values the same way every time, and that small local models can use it.
- The three-action habit still gave 2 to 3 wrong actions per 100 checks at 100 to 200 logged checks. `judge` is advice; do not let an agent act on it alone.

## What part B leaves open

- No real engineer. Real habits may be less regular than these, use numbers nobody logs, or change over time (if yours change, the tool averages the old habit and the new one; it has no notion of "recently").
- The habits were written by the people who wrote the tool.
- Whether logging a check takes little enough effort that someone keeps doing it. This is the first thing a trial should find out.
