# Tacit knowledge: can a machine learn what you do but cannot say?

[![tests](https://github.com/xiuruichen/workflow-to-playbook/actions/workflows/tests.yml/badge.svg)](https://github.com/xiuruichen/workflow-to-playbook/actions/workflows/tests.yml)

"We know more than we can tell" (Polanyi, 1966). Skilled people make good calls they cannot fully explain. Asking them gets you the part they can put into words. This research project is after the other part.

## The test

Writing down what someone tells you is not tacit knowledge. So the bar here is one comparison, on choices the model has not seen:

> **Does a model learned from what a person *does* predict them better than their *own explanation* does?**

If the person can state their rule and the statement predicts them as well as the model, there was nothing tacit to extract, and we report that.

## Where it stands

**The bar has not been met yet with a person.** What has been measured:

| Question | Result |
|---|---|
| Can it find a shape cue that the scripted person's stated rule leaves out? | Yes, when the cue was among features listed in advance: 0.97 against 0.64 from on-screen text (synthetic) |
| And cues written by a model that never saw the feature list? | 2 of 5 (synthetic) |
| A person with a rule of their own | The first fit missed their cue (bumps). It was found by asking them, not by watching |
| A person learning a hidden one-property rule from right/wrong feedback | Learned it and stated it exactly: the tool matched, with nothing tacit left |
| A person learning a rule that weighs two properties | Model 0.96, their own sentence 0.93: below the bar. The rule was too close to one property (our design fault) |

The person runs had one participant, the project owner, who knows the project. They support no general claim. Details, including the failures: [results](docs/results.md). Hypotheses and bars were written before the runs: [protocol](docs/evaluation-protocol.md).

## Method

1. **Watch choices, including doing nothing.** Leaving a run alone leaves no click, only time spent looking.
2. **Read what was looked at,** as text on screen and as the shape of a chart.
3. **Fit what predicts the choices,** both as short rules a person can dispute and as a weighted sum for judgments that no short rule holds.
4. **Compare with what the person says,** afterwards or while deciding (think-aloud, transcribed on the machine).
5. **Ask about the misfits,** with the closest case they decided the other way.

## What is not new, and what would be

Inferring a judge's policy from their choices is old (Brunswik's lens model, policy capturing, "bootstrapping" expert judges), so is comparing it with the judge's own account (self-insight studies), as are laboratory rules that are learned but poorly verbalised, and interview methods for eliciting expertise. See [related work](docs/related-work.md).

The open question this project aims at: doing it from **ordinary screen work**, with non-actions as evidence, from the raw picture and not only from features someone listed, and scored against the expert's own account. That is a goal. It is not yet a contribution.

## Try it

From a clone of this repository (the package is not on PyPI: do not install a package of this name from there).

```bash
pip install -e ".[record]"                 # Python 3.10+, runs on your machine
python -m playbook pilot make --theme curve --cases 60   # you choose; then: pilot report pilot_log.json
python -m playbook.gut make                # learn a hidden rule by feel, then: python -m playbook.gut score LOG
python -m playbook record --audio          # record real work, thinking aloud (pip install -e ".[audio]")
```

## Documentation

| Read this | For |
|---|---|
| [tacit-knowledge.md](docs/tacit-knowledge.md) | decision log, rule fitting, interview, think-aloud, charts |
| [results.md](docs/results.md), [evaluation-protocol.md](docs/evaluation-protocol.md) | every result and the bar written for it |
| [ROADMAP.md](docs/ROADMAP.md), [open-questions.md](docs/open-questions.md) | what is next |
| [privacy-and-archives.md](docs/privacy-and-archives.md), [getting-started.md](docs/getting-started.md) | privacy, install |
| [claude-code-tool.md](docs/claude-code-tool.md), [playbooks.md](docs/playbooks.md) | engineering by-products: a rules tool for Claude Code, and playbooks from recordings. Neither extracts tacit knowledge |

MIT license ([LICENSE](LICENSE)).
