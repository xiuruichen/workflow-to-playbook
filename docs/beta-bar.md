# The bar for calling playbook a beta

Written and committed on 13 December 2026, before any of the tests below were run on v0.3.0b2. The bar does not move afterwards. Results, with the number of runs they took, go to [does it help?](does-it-help.md).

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
