# Open questions and known problems

## Decisions still to make

1. **Consent and ethics** for recording anyone other than the researcher. Until decided, the pilot guide assumes the participant is the researcher or someone who agrees in writing, and nothing leaves the computer.
2. **Scope of the first paper:** the benchmark, the ask-the-expert loop, or both. The results so far (the loop helps little; compound rules need about 100 visits) read as a paper with negative and mixed findings unless the pilot goes well.
3. **A human-labelled set for H7** (which steps a reviewer calls "reason not visible"). Until it exists, E6 (the classifier against planted ground truth) is the only check, and it is a proxy.
4. **Think-aloud audio** (roadmap B8, the cheapest route to class O6) needs a local speech-to-text dependency and microphone capture. Not built; the pilot's typed reasons and interview cover the same ground at small scale.
5. **Theme and participant for the pilot** ([pilot-guide.md](pilot-guide.md)). Someone with real experience in the theme gives a real rule; otherwise the rule is improvised.

## Not done

- **The four scripted scenarios were not re-scored** with the step-recall and flag-F1 metrics in `evaluate.py`. That needs a model run or cached answers; the metrics themselves are implemented and tested. Run `python -m playbook.evaluate` with a provider configured.
- **A model larger than the 4B** for H5 (an 8B does not fit comfortably in 15 GB), and any cloud model.
- **A browser test of the pilot page.** Its JavaScript is exercised under node with a stub DOM only.

## Known problems (not fixed)

- Local OCR can read `9,871` as `9.871`. The pool now repairs it when the label's other readings show thousands (comma-grouped, or 1,000 or more); if every reading of a label is misread there is no evidence and it stays wrong.
- OCR can drop the space in a label (`Batchsize`). Names that differ only by underscores are merged (`decisions.unify_names`); other variants, two spellings on one screen, and category labels are not.
- The decision log needs readouts as `Label: value` text; charts and unlabelled numbers are not read.
- A long recording of many checks needs `--dwell` and `--navigation`; nothing infers which controls only move to the next item (experiment E7).
- `export --judgment` and `replay` fit the plain tree, not the automatic choice (`fit_auto`), so a rule about a rate appears there only if ratios were added. The agent tests (H5, H19) measured it that way; changing it needs a new amendment and fresh seeds.
- `decisions.add_ratios` is switched on per call site (`--ratios`), not stored with the log. `fit_auto` ignores ratios added beforehand and tries its own.
- `judge` checks ranges only for the readouts its rules use. An absurd value in a readout no rule uses does not make it ask, because values such as a run number are always new.
- In low-power mode the model can list one action twice where two windows meet (no merge pass). Two steps with the same title within a second are probably one.
- A recording that is killed leaves its events and screenshots but no `manifest.json`, and there is no command to recover it.
- The password check in the recorder needs the control to say it is a password field or a telling name (Windows only). A terminal prompt is not recognised.
- `examples/city-population-lookup` is a snapshot made by an older version; its `skill.json` is not the current format.
- The test that rules must do at least as well as always giving the most common answer sometimes blocks a correct rule: 15 of 472 simulated fits on 20 to 80 checks. `judge` then asks a human and `learn` says why; more checks resolve it.
- An agent that logs a decision stores its own wording first and is told about your existing labels afterwards (in a live test it logged `killed` where the label in use was `Stop run`). `playbook review` lets you map it before the rules learn from it.
- When the screen recorder cannot ask Windows about the focused field at all, it cannot tell that the field is a password, and typed text is kept as typed. Do not type passwords while recording.
- Habits that change over time are averaged: the rules have no notion of "recently".
- There is no `playbook doctor` to collect versions and settings for a bug report without private content.

## Engineer beta: open questions and facts to quote carefully

Carried over from the handoff note written before the beta work (the note itself was deleted once the plan was approved).

Open questions for the owner:

1. Which coding agent and experiment tracker the first engineers use. Decided so far: Claude Code is the supported agent, past runs come in as plain CSV.
2. Operating systems. Default: Windows, macOS and Linux.
3. **Consent and ethics** for collecting anything from outside engineers. The advisor is at a university: ask whether review is needed before any data is sent back. Using the tool locally without sharing data is a separate matter. Until this is answered the README asks engineers not to send logs back.
4. The advisor's GitHub username, if they should be a collaborator. The repository is public, so installing does not need it.

Facts to get right when describing results:

- **Agent test** (`scripts/model_compare.py`, 36 held-out simulated decisions, one run): Opus agreed 39% with one sentence of instructions and 100% when given the rules. Local Qwen3-VL 2B went from 58% to 22%, because it chose "ask a human" 25 times. The engineer was simulated and the rule was planted, so this shows the handoff works, not that real judgment is recovered. Raw outputs were not kept in the repository.
- This fits the earlier finding that rules given as text make a small model hesitate, while rules called as a tool work. That is the case for `judge` over MCP.
- **The drift filter** (`mlfeatures.drop_drifting`) had mixed effects. Senior agreement with the true rule rose on T2 (89% to 100%) and T4 (78% to 82%), but **fell on T3 (85% to 76%)**. It also decides which values drift using all decisions, including the held-out ones, so those numbers are slightly optimistic. Fix or disclose before quoting them.
- Compound rules need about 100 decisions; 40 is thin (`docs/results.md`). Tell engineers this up front.
- No real person has used any of this yet. All results come from scripted or AI-played people.

Known problems found while preparing the beta (the red CI after `fb6d70e` was dependency drift, not that commit: `opencv-python` 5.1 broke OCR on Python 3.12, and `openai` 3.63 reads fields the old test fixture did not provide):

- (Research tools only; the beta gives every check its own id and compares within a run.) `elicit.key` formats time with `:g`, so real timestamps with more than 6 digits collide.
- (Research tools only, same reason.) `decisions.add_context` compares `changed_x` and `delta_x` with the previous decision of any session, so mixed runs give wrong "just changed" values.

