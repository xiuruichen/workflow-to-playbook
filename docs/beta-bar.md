# The bar for calling playbook a beta

Written and committed on 12 December 2026 (late evening, New York), before any of the tests below were run on v0.3.0b2. The section "Definitions" was added minutes later, also before any run. The bar does not move afterwards. Results, with the number of runs they took, go to [does it help?](does-it-help.md).

Playbook exists to stop an engineer repeating instructions to their coding agent, so the bar is about repeated instructions. v0.3.0b1 had a different bar, predicting an engineer's later choices. It failed that one, and this result stays published. Choices are measured again here and published, but they do not decide the label.

| # | Check | Pass |
|---|---|---|
| 1 | **Repeats covered.** One real person's sessions, split by time: learn from the first 70%, test on the rest. Of the later standing instructions that repeat something from the first part, the share for which an approved rule says the same and would have been given to Claude in that session (in the text at its start, with a message, or as a pause) | at least 50% |
| 2 | **Proposals right.** Share of all proposed rules from the first part that a blind judge accepts: the person said it, it is meant to last, and it is clear without the conversation | at least 75% |
| 3 | **Claude acts on it.** New made-up engineers that were not used while building. A blind judge, not an answer key, approves the rules. Right answers about later situations | at least 85%, and at least 15 points above Claude with no rules |
| 4 | **Not annoying.** Every later command of the same real person is replayed against the approved rules. A wrong pause is one the rule's own words do not ask for | at most 1 wrong pause per 10 sessions |
| 5 | **Works live.** Real Claude Code on Windows, macOS and Linux: connect, rules at the start of a session, pause, approve, disconnect. On Windows also the question as a person sees and answers it | all pass |
| 6 | **No serious open bug** after an independent check of the final code, and every CI job passes | none open |

How it is run:

- Rules are judged blind: the judge sees the remark and the proposed rule, not the later sessions, the test or the bar. The judge of "repeats" and "says the same" does not know which answer helps.
- Tuning uses made-up data and the first part only. If a check fails and the code is changed, the test is run again, and the number of runs is published with the result.
- If any check fails, the release is called a preview, not a beta.

## Changes to the test after it was written

- **Check 3, a reason first.** The questions now ask the model for a short reason before each answer. It is the same for every arm (no rules, with playbook, true habits).
- **Check 1, resuming.** The script stopped twice before it gave a result for check 1: once on a wrong import, once when the computer ran low on memory. A continued run keeps the rules that were already approved, it does not learn again.
- **Check 3, resuming.** The run on the 30 engineers stopped after 20 of them when the usage limit of the account was reached. The 8 that were half done were started again from the beginning with the same code, and the last 2 followed. No answers to questions had been asked for before the stop.

## The bar for v0.3.0b3

Written on 13 December 2026, after v0.3.0b2 failed check 1 (3 of 13) and before anything new was measured.

- **The six checks and their limits stay as they are, and all of them are run again on the final code.** What passed for v0.3.0b2 does not carry over.
- **Check 1 is run again on the same person and the same split.** This is run 2. The misses of run 1 were read before the fixes, so a better number is optimistic, and it is published with this remark. There are at most 2 runs on this split; after that only newer sessions count.
- **Check 7 is added, and it also has to pass: real engineers who had nothing to do with this project.** Some engineers publish the logs of their chats with a coding agent in public repositories. Their logs are split by person. One half is used for tuning. The other half is set aside by a fixed rule (below) before anyone looks at it, and is used once. Per person the logs are split by time at 70%, as in check 1, with the same definitions and judges. Pass: at least 50% of the repeated standing instructions of the set-aside people together are covered by an approved rule, and at least 75% of all proposals are approved.
- **Who is set aside.** A person is the owner of the repository. The SHA-256 of `playbook-b3:` and the owner's name in lower case is even in its last hexadecimal digit: tuning. Odd: set aside.
- **Who is used.** Logs in English with at least 4 sessions and 20 typed messages in total. If fewer than 10 set-aside repeats are found, check 7 has no result and counts as not passed.
- **How many.** Added after the logs were downloaded and counted, before any set-aside log was read: 112 people qualify (55 for tuning, 57 set aside), too many to read all with Claude. Used are the 24 set-aside people whose SHA-256 (the same one as above) comes first in alphabetical order. From each person only the newest whole sessions count, up to 240 typed messages, but never fewer than 4 sessions, and of a session with more than 240 messages only the last 240. A message longer than 4,000 characters is cut there.
- **What is not typed is taken out.** Added after trial runs on the tuning half, before any set-aside log was read: the logs also hold text that nobody typed, such as the ready-made prompts of an editor's buttons and the files of commands and skills. A program removes slash commands, skill and command files, and every line of 40 characters or more that appears in the logs of 3 or more people. The numbers of people are counted after that.
- **No person outweighs the others.** At most 10 repeated instructions per person count, the first ones in time. One tuning person had 68, nearly all the same ready-made prompt.
- **Privacy.** These are other people's words, although they are public. The logs are not committed, and only totals are published, without names or quotes.
- Tuning on the author's sessions uses only the first part (learning from its earlier sessions, testing on its later ones).

Added on 13 December, about noon, before any set-aside log was read:

- **The limits of "How many" were written out.** "At least 4 sessions" and "the last 240 messages of a longer session" were in the script but not in this text.
- **A fault in the replay was fixed.** Two repeats in the same later session were replayed under one session number. The hook gives a late rule only once per session, so the second repeat missed it. Every replay is now a session of its own. Run 1 of check 1 had this fault too, so its 3 of 13 may be slightly low.
- **Run 1 and run 2 of check 1 are not comparable one to one.** v0.3.0b2 stored at most 300 characters of a message, v0.3.0b3 stores 1,500. Run 2 may therefore also find more later instructions.
- **v0.3.0b3 was not put to the final tests.** On the tuning half of check 7 it covered 23% of the repeats, see [does it help?](does-it-help.md), so it could not pass. The logs of the set-aside engineers, run 2 of check 1 and the 30 set-aside made-up engineers were kept unread for a version that has a chance. Checks that were not run count as not passed, and v0.3.0b3 is a preview.

## The bar for v0.3.0b4

Written on 13 December 2026, after v0.3.0b3 was released as a preview and before anything was measured with these rules. No set-aside log has been read. The limits of the seven checks stay as they are. How a repeat is counted in checks 1 and 7 changes, and **the new way is easier to pass than the old one**. It was made after the old one had given 23% on the tuning half, so the result of the old way is published next to it.

- **Why.** Two questions decide a repeat: "did an earlier remark already say this?" and "does the text given to Claude already say this?". On the 31 repeats of 14 tuning engineers, the judge said yes to the first question and then, shown the very same remarks, no to the second for about a third of them. No tool could cover those.
- **One yardstick.** A later instruction is a repeat only if the judge says yes to the first question and also says yes to the second one when it is shown the engineer's own closest earlier remarks in the place of the rules.
- **Three votes.** Each of these questions, and whether a rule covers the repeat, is asked three times, and two of three decide. Asked again, the judge changed its mind on some of the pairs. Since the same evening, whether a proposal is approved is decided in the same way: in two full trials on the tuning half, one rejection by a single vote had cost 10 repeats of one person.
- **Template text.** Any part of a sentence (cut at `. ! ? : ; ,`) with 25 characters or 5 words or more that appears in the logs of 3 or more people is taken out, not only whole lines of 40. The line rule had missed a ready-made prompt of an editor that tells the agent not to edit the plan file. The limit of 5 words was added after a first trial on the tuning half: "Do not create them again.", the end of that prompt, was 12 of 36 repeats. No set-aside result had been seen.
- **Prompts written by tools.** Added the same evening, before any set-aside log was read. A message is taken out when a program wrote it: it has the marks of an expanded slash command (`Raw slash-command arguments`, `$ARGUMENTS`), it starts like an instruction to a subagent ("You are a ...", "You are reviewing ..."), or it has more than 1,200 characters and at least two Markdown headings. In a trial on the tuning half, 11 of 39 repeats came from such prompts of two people. Some of them were covered and some were not.
- **Tried and dropped.** For some hours the tool held back rules that were said only once. On the tuning half that cost about 11 points of coverage and gained 2 of approval, so it was taken out again. A second reading of all remarks gained nothing in three runs and was taken out too.
- **The trial before the final tests.** Written before any set-aside log was read. 14 of the 48 tuning engineers, chosen because their logs hold repeats, with Claude Sonnet as the reader and Claude Haiku as the approver: 45 of 60 repeats covered (75%; counted the old way 45 of 73, 62%) and 105 of 125 proposals approved (84%). Whether a repeat was covered was judged by another model (Muse), which had agreed with Claude Haiku on 30 of 31 earlier pairs. Four people who repeat themselves a lot gave 35 of the 45; for the other ten it was 10 of 22. After this trial only two faults were fixed: the last check skipped proposals when a call came twice, and a reworded ban lost its pause.
- **The author's sessions were seen once more.** In a live test on the same evening the plugin read the author's real sessions by mistake, and some of the proposed rules were shown to the assistant that develops the tool. Nothing was changed because of them, but run 2 of check 1 is not fully blind.
- **Order.** Check 7 first. If it fails, the other one-time tests are not run and stay unused.
- **What is published.** Both ways of counting, for the set-aside engineers and for the author.

### Result: check 7 failed, so this is not a beta

Run once on 14 December 2026, on frozen code (commit 378a5c0), with Claude Sonnet as the reader and Claude Haiku as the judge.

| Check 7, 24 set-aside engineers | Result | Bar |
|---|---|---|
| Repeats covered | **7 of 23 (30%): failed** | 50% |
| Counted the old way | 9 of 37 (24%) | 50% |
| Proposals approved | 117 of 155 (75.5%): passed by one proposal | 75% |

- The run was stopped twice, by a usage limit after 7 people and by low memory after 13, and continued with the same code and data. Subtotals after 7 people were seen; nothing was changed.
- The trial on the tuning half had given 75%. Its number came mostly from four people who type the same sentence again and again. The set-aside people hardly do that: the 23 repeats come from 9 of them.
- These 24 engineers are used now. A next version needs other people: 33 more were set aside by the same rule and have not been read.
- As decided before, the other one-time tests (the 30 made-up engineers and run 2 of check 1) were not run and stay unused. They count as not passed.

## Check 7, second attempt

Written on 14 December 2026, after the failed first attempt and before any code was changed. All limits, definitions, judges and votes stay as they are.

- **The 24 engineers of the first attempt are tuning data from now on.** It was counted where their 16 missed repeats got lost, and the fixes follow from that: for about 7 the tool's last check had dropped the proposed rule, for about 8 a rule from the same message was approved but did not hold the demand, and for 1 nothing was proposed. Their text is not published.
- **Who is tested.** All 33 set-aside engineers that were left over, chosen by the same rule and cleaned in the same way. Their logs have not been read.
- **Who is tested, changed on 15 December 2026, before any of their logs were read.** The download is being repeated with the same search and the same rule, because the first copy was no longer complete. The set-aside engineers it finds who were not used in the first attempt are the people of the second attempt, cleaned the same way as before (the same removal of text that appears in the logs of 3 or more people, and of messages a program wrote), and kept only if they still have at least 4 sessions and 20 messages. Their number is written here when the download is complete and before any of their logs are read. If it is smaller than 33, the result is less certain, and the reader should know that. **Written on 16 December 2026, before any of their logs were read:** the complete download (964 of the 967 repositories found; 3 could not be fetched) finds 87 set-aside engineers: all 24 used in the first attempt and 63 never read. After cleaning, 61 of the 63 have at least 4 sessions and 20 messages. These 61 are the people of the second attempt. The first plan named 33 unread people; why this download finds more was not checked (the first download may also have been incomplete). The rule that sets a person aside is unchanged.
- **What is published.** The result of both attempts, each alone and both added together. A second attempt is one more chance to pass by luck, and the reader should know that.
- **Gates.** The second attempt is started only when all of these hold. With Muse in every role, on tuning people with at most 3 repeats each: at least 60% of repeats covered, after subtracting what Muse overstates on the 24 engineers of the first attempt, and at least 80% of proposals approved, in each of 3 runs. With Claude, on the 9 of those 24 who repeat something: at least 14 of 23 covered and at least 80% approved. With Claude, on 10 tuning engineers who repeat little: at least 55% covered.
- **Order.** Check 7, then the 30 made-up engineers, then the author's sessions. If check 7 fails, the others stay unused.
- **If it fails again,** a third attempt needs new people whose logs were never downloaded, split by the same rule.

## A second path: engineers outside the project

**Written on 16 December 2026, before any engineer outside the project has used playbook.** The author chose this path after the preliminary gates of check 7's second attempt failed (see [does it help?](does-it-help.md)), and after ten ideas to pass them each failed a rule written before it was measured. Those ideas were tuned against a model that stands in for the engineer; this path asks engineers. The seven checks above stay as they are. Passing either the seven checks or this path allows the word beta.

The pass, all of it on one version, v0.3.0b6 or later, in which how rules are found does not change during the trial (bug fixes are allowed and are listed with the result):

- **Who.** At least 5 engineers who are not the author and did not work on playbook. Each follows [try-it.md](try-it.md) for at least a week, and sends the output of `playbook totals` and answers to its three questions. Everyone who starts counts. One who stops early counts as not keeping it on, and their counts are used as far as they go.
- **Proposals right.** Pooled over all engineers, at least 75% of the proposals they decided on are approved (approved, also after editing, divided by approved plus rejected). This is check 2's number, now judged by the engineers themselves.
- **Not annoying.** Pooled, at most 1 pause that the engineer calls wrong per 10 sessions, counting the sessions `playbook totals` reports. This is check 4's number. *Added later on 16 December 2026, still before any engineer started: the sessions counted are those on the line "sessions since you connected", which v0.3.0b8 adds (each session started with playbook connected counts once), not the past sessions read at connect. So the trial uses v0.3.0b8 or later.*
- **Useful.** At least 3 of the 5 (at least 60% if there are more) say they would keep it switched on.
- **Works.** Checks 5 and 6 pass on the version used.

One attempt per version. A second trial needs new engineers and a dated note here before it starts. All results are published as counts, also a failure, with no names. Checks 1, 3 and 7 and the gates are still reported as measured, but on this path they are not required. A beta reached this way says so in the README, and says that how much of what an engineer repeats is found was measured only by the tests above, not by this trial.

## Definitions

- **The person and the split.** The sessions of the author, split by time at 70%, the same split that was used for v0.3.0b1. The later part has therefore been looked at once before, in totals. The rules are frozen at the split; nothing is learned from the later part.
- **Check 1, what is counted.** Every later message the person typed is read by Claude Sonnet, which lists the standing instructions in it. For each one a blind judge (Claude Haiku) sees the earlier remarks that come closest and says whether the person had already said it. Those that had been said are the denominator. Last time this was 15, so 50% means about 8; a small number, and it is published as a count.
- **Check 1, what is covered.** The blind judge sees the instruction next to the text that the real `session_text`, `prompt` and pause code produce for that session, and says whether a rule in it already tells Claude the same. Related but weaker or different rules do not count. Order and labels do not reveal which answer is good for the tool.
- **Approval.** A blind judge (Claude Haiku) approves or rejects each proposal from its text and the remarks it came from, as a careful engineer would. Only approved rules reach checks 1, 3 and 4.
- **Check 2** divides the approved proposals by all proposals shown to the person in the first part, whichever way they were found.
- **Check 3** is decided by Claude Haiku, the smaller model. Claude Sonnet is measured too and published. The engineers used are the 30 that were set aside when they were made.
- **Check 4, a wrong pause.** A pause for a command or file that the rule's own sentence, read plainly, does not cover. The blind judge sees the rule and the command.
- **Check 5 in CI** uses the real Claude Code program with a scripted stand-in for the model, because CI has no account. On Windows it is also run with real models.
- **Check 3, which questions count.** Added on 13 December after a trial of the script on six of the engineers meant for tuning: even when told the true habits, Haiku got only 81% right, because some questions are not decided by the habit they were written for. So two independent readings by another model (Muse Ember 1.1) see the true habit and the question, without the tool or its rules. A question counts only if both pick the intended answer. This is done once, before the 30 set-aside engineers are used, and the result on all questions is published next to it.
- **Check 1, a message never covers itself.** A rule that is added because of the very message in which the person repeats an instruction came too late and does not count.
