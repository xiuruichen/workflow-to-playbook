# Does it help? What was measured, and what it does not show

Every engineer below is made up by a script. These tests show whether the mechanism works on checks it has not seen, and where it does not. They cannot show that it copies a real person: nobody has tested that yet.

## 1. Are the rules right about later runs?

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
- When there is nothing to learn, `judge` asks. It did not before v0.2.0b2: after 40 random decisions it answered 70% of the time and was right 64% of those times. A rule now has to predict checks that were left out of its fit, and the rules together have to do at least as well as always giving your most common answer.
- Log the few numbers you really look at. With 22 more columns of noise (`--extra 22`, two engineers), a habit with an exception was wrong in about 1 of 10 answers at 40 checks; at 100 it was right again.

## 2. Does it help an agent, and in which form?

`scripts/local_agent_check.py`: the engineer who stops at 2+ spikes unless the batch size just changed, 100 checks logged, then 30 later checks (20 of them "leave it alone") decided by a model. One engineer, one run per model. Each cell is how many of 30 were right, then how often the model asked a human.

| the model gets | Qwen3-VL 2B (local) | Llama 3.1 8B (local) | Claude Sonnet 5.5 |
|---|---|---|---|
| nothing about the engineer | 0 (asked 30) | 16 (asked 4) | 17 (asked 3) |
| the 100 logged checks, pasted in | 7 (asked 22) | 20 (asked 0) | 30 (asked 0) |
| the learned rules as text | 1 (asked 27) | 30 (asked 0) | 30 (asked 0) |
| the `judge` tool | 29 (asked 1) | 29 (asked 1) | not run |

Claude was given all 30 cases in one prompt; the local models decided them one at a time.

- **Whether a local model can use rules as text depends on the model; the tool worked with both.** The 2B model asked a human almost every time it was given the text, and the 8B model applied the same text without a mistake. Given the pasted log, the 8B model missed all 10 stops. It skipped the tool call twice, and one of those answers was its only miss.
- **For a frontier model the tool is not more accurate than pasting the log**, at least for a habit this simple (section 3 has harder ones). What it adds there is different: you read and approve what your agent will rely on, it asks instead of guessing when a number is missing or unusual, the same rules serve every session and every model, and the log does not fill the context. With `judge`, the agent's model also sees only the answer, the rule and that run's previous check, not your whole log.

## 3. Harder habits, and Claude Haiku against Sonnet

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
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | no model | judge alone | 29/30 | 0 | 1 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | haiku | nothing | 22/30 | 0 | 0 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | haiku | log | 28/30 | 0 | 1 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | haiku | rules | 29/30 | 0 | 1 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | haiku | tool | 29/30 | 0 | 1 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | sonnet | nothing | 22/30 | 0 | 0 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | sonnet | log | 29/30 | 0 | 1 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | sonnet | rules | 29/30 | 0 | 1 |
| stop on 3+ spikes unless batch size changed, or on a high loss ratio | sonnet | tool | 29/30 | 0 | 1 |
| restart, else stop (with exception), else lower the learning rate | no model | judge alone | 27/30 | 2 | 1 |
| restart, else stop (with exception), else lower the learning rate | haiku | nothing | 15/30 | 5 | 0 |
| restart, else stop (with exception), else lower the learning rate | haiku | log | 21/30 | 0 | 3 |
| restart, else stop (with exception), else lower the learning rate | haiku | rules | 27/30 | 1 | 2 |
| restart, else stop (with exception), else lower the learning rate | haiku | tool | 27/30 | 2 | 1 |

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

## What this leaves open

- No real engineer. Real habits may be less regular than these, use numbers nobody logs, or change over time (if yours change, the tool averages the old habit and the new one; it has no notion of "recently").
- The habits were written by the people who wrote the tool.
- Whether logging a check takes little enough effort that someone keeps doing it. This is the first thing a trial should find out.
