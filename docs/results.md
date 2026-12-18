# Results

Everything below was produced with a scripted person, an AI acting as the person, or synthetic recordings. **No real expert has been tested.** Hypotheses H1–H7, criteria and seeds were written before the runs ([evaluation-protocol.md](evaluation-protocol.md), with eleven dated amendments); every number links to a file in [`results/`](results/README.md), which also gives the command that reproduces it. Predictions that turned out wrong are said so.

## The decision work at a glance

| Question | Result |
|---|---|
| Is a planted rule recovered from 40 visits? (H1: held-out agreement ≥ 0.90) | Dashboard: yes, 1.00 on every seed. **Triage: no**, 0.87 mean (worst seed 0.67); 0.89–0.93 at 80 visits. A rule with several regimes needs about 100 visits |
| Does cross-session context help? (H2) | Yes, except one tie on triage at 40 visits |
| Do non-actions have to be logged? (H3) | Yes: without them the rule can only say "act". Descriptive only |
| Does one round of questions to the expert help? (H4) | Narrowly: +0.04 and +0.03 with a perfect scripted expert; 6 of 10 runs unchanged |
| Does the exported judgment help a small model act? (H5, Qwen3-VL 4B, text only) | Not on the dashboard (0.77 → 0.77; 0.80 with the strict prompt). Triage 0.44 → 0.56, mostly because the model asks a human more often. Rate-rule domain 0.55 → 0.68 (0.75 strict). Reading the same rules mechanically scores 1.00 / 0.82 / 0.65 |
| Does real capture read the screens correctly? (H6) | Yes: 40/40 readouts and outcomes on two domains, and 50/50 in the [smoke test](smoke-test.md) with an interactive judge |
| Does a rule about a rate need extra features? | Yes: one-readout trees 0.57–0.72; with `--ratios` 0.78–0.93 (adopted as an option) |
| What did **not** help | Lookahead tree as the default (+0.03, bar +0.05); a guard against wrong interview answers (no effect) |
| Where does it break? | Label noise hurts compound rules far more than simple ones; a recording of many fast checks finds 38% of decisions with the default 8 s dwell; rare factors (2 examples in 50) are missed |

### Hidden-rule smoke test (real window, real clicks, an AI as the person)

Full write-up: [smoke-test.md](smoke-test.md). 50 decisions from 50 clicks, every readout, word and outcome read correctly. With ratio features the fit found the planted loss-ratio threshold and the same-run exception (96% fit, 80% on the last 15 against 67% for the baseline) and missed a rare GPU rule and its exception.

### H1–H4: confirmatory runs (seeds 1–5, code at tag `freeze-1`; [`results/confirmatory.md`](results/confirmatory.md))

Held-out sets are small (12 decisions at 40 visits, 24 at 80), so one miss moves a seed by 8 or 4 points.

- **H1 holds on the dashboard and fails on triage.** Greedy induction: triage 0.87 mean (worst 0.67) at 40 visits and 0.89 (0.75) at 80; with lookahead 0.87 (0.67) and 0.93 (0.79). The prediction written beforehand, that triage would fail, was right, though the development seeds had been more pessimistic (0.64).
- **H2:** the dashboard 1.00 with context against 0.78 (40 visits) and 0.80 (80) without; triage 0.89 against 0.80 at 80 visits (lookahead 0.93 against 0.86); a tie for greedy triage at 40 visits.
- **H3 (descriptive):** without the non-action decisions agreement falls to 0.23–0.48.
- **H4:** mean held-out agreement rose from 0.81 to 0.85 (dashboard) and 0.68 to 0.71 (triage), but in 6 of 10 runs nothing changed, and on triage the unexplained count did not shrink. A perfect scripted expert is the best case.

### H5: does the judgment help an agent? (Qwen3-VL 4B Q4_K_M, text only, seeds 1–5, 40 visits, 12 held-out each, 3 repeats at temperature 0.3; [`results/h5/h5.md`](results/h5/h5.md))

Agreement with the person's later decisions:

| | procedure only | + judgment (A) | + judgment, strict (B) | rules read mechanically | most common outcome |
|---|---|---|---|---|---|
| dashboard | 0.77 | 0.77 | 0.80 | 1.00 | 0.40 |
| triage | 0.44 | 0.56 | 0.55 | 0.82 | 0.40 |
| service (rate rule, ratio features; [`h5_service.md`](results/h5/h5_service.md)) | 0.55 | 0.68 | 0.75 | 0.65 | — |

- On the dashboard the judgment section does not clearly help (inside the seed spread of 0.58–1.00). Procedure-only already scores 0.77 because it answers "do nothing" and the person mostly did. The strict prompt acted far more (32 wrong actions against 9) for a small gain.
- On triage it helps mostly because the model **asks a human** (45 asks in 180 answers) and acts wrongly less often (22–24 wrong actions against 100). It does not apply the thresholds: following the same rules mechanically gets 0.82.
- On the rate-rule domain it helps (+0.13, +0.20), and the model beat the mechanical reader because the reader declines out-of-range values.
- So with a 4B model the judgment section is **a safer boundary more than better decisions**. One model, one run per seed, a scripted person. The strict prompt variant had a bug in its first run (the sentence was never added), found because its numbers matched variant A exactly in all 30 runs; it was fixed and re-run ([protocol deviations](evaluation-protocol.md)).

### H6: real capture (seed 1, 40 visits each, real recorder and mouse, scripted person; [`results/h6/`](results/h6/))

Triage: 40/40 readouts (numbers and the vendor word) and 40/40 outcomes; the rule fitted on 28 scored 0.67 on the last 12, baseline 0.08. Dashboard: 40/40 and 40/40; rules 12/12, baseline 0.67. H6 (≥ 0.95 correct) holds for both.

### The LLM-driven interview

Amendment 7; Qwen3-VL 4B as the interviewer; tables in [`results/interview.md`](results/interview.md). A local model writes the question for each choice the fitted rule cannot explain, reads the person's free-text answer into a short condition, and decides when to stop ([tacit-knowledge.md](tacit-knowledge.md#the-same-interview-driven-by-a-local-model)). Scenario as in H4 (80 visits, hidden off-screen warmup fact), a scripted expert who answers in words (clear, vague and irrelevant phrasings), test seeds 6–10, both domains, 10 interviews. Bars fixed beforehand:

| Bar | Measured | Verdict |
|---|---|---|
| H8: the condition is extracted from at least 80% of clear answers | 3 of 6 (50%) | **fails** |
| H8: no condition for at least 80% of vague and irrelevant answers | 30 of 30 | holds |
| H9: interview gain at least 70% of the structured-expert gain | +0.033 against +0.071 (47%) | **fails** |
| No question contains the hidden terms | 0 of 22 model-written questions | holds |
| H10 (exploratory): Spearman, the model's rating against the measured effect, at least 0.3 | 0.79 over 22 answers | holds |

- **What happened.** The model was conservative: it never read an irrelevant remark as a condition (30 of 30) but missed clear reasons half the time, and the same sentence ("It was still warming up, so I gave it time.") was read in one interview and missed in another. When a condition *was* extracted, the effect was large (4, 5 and 10 more choices explained). Only 3 of 10 interviews named a fact at all; 22 of the 36 answers were about choices the hidden fact did not cause, so the questions often went to the wrong misfits first. Dashboard: +0.058 against +0.117 structured; triage: +0.008 against +0.025.
- **Small samples.** Six clear answers, 22 rated answers, ten interviews. The H10 correlation is probably mostly the difference between clear and vague answers rather than a calibrated self-critique.
- **Development runs (seeds 100–109, the only place prompts were tuned).** Stopping after two answers that explained nothing was too impatient: a condition was named in 3 of 20 interviews, against 12 of 20 with four (gain 78% of the structured gain there), so four became the default. The first prompt leaked the hidden fact through its own example ("run just restarted") and was too quick to answer "no condition"; both were fixed using development phrasings that differ from the test phrasings, and verbatim test strings were removed from the prompt (the generic categories "vague" and "distractions" still overlap the test answers in meaning, which flatters the 30-of-30).
- **Exploratory: question wording** (the 4B as an LLM persona that was told the hidden rule, so its answers depend on the question; 10 interviews per strategy):

  | strategy | gain | questions | a matching condition found in |
  |---|---|---|---|
  | fixed template | +0.067 | 3.1 | 2 of 10 |
  | `v0_open` | +0.071 | 3.6 | 5 of 10 |
  | `v0_context` | +0.071 | 3.7 | 4 of 10 |
  | `v0_counterfactual` | +0.029 | 4.1 | 5 of 10 |

  Open and context questions got a matching condition named more often than the fixed template at a similar gain; the counterfactual question gained least. With ten interviews each these are leads, not findings, and the v0 wordings are placeholders for the team's question design ([interview-guide.md](interview-guide.md)).
- **Reading.** The plumbing works (guards, tagging, stopping, measured effect, no leakage) and the downstream effect is large when a condition is extracted. The 4B model is the bottleneck, in reading answers and in choosing what to ask first. The fixed template with a typed condition stays the default; `--llm` is opt-in.

### Later amendments (seeds 6–10, criteria fixed before each run)

- **Lookahead with `min_leaf` 3 as the default** ([`confirmatory2.md`](results/confirmatory2.md)): at least as good in all six cells (triage at 80 visits 0.97 against 0.88) but +0.03 on average against a +0.05 bar, so **not adopted**; still available.
- **A rate rule and ratio features** ([`confirmatory3.md`](results/confirmatory3.md)): 0.57 / 0.72 / 0.59 without, 0.78 / 0.93 / 0.81 with (+0.21, bar +0.10), no cost on the other domains, **adopted as a switch-on option**. A written prediction was wrong: ratios were predicted to stay under 0.90 at 80 visits and reached 0.93.
- **A guard against wrong interview answers** ([`confirmatory4.md`](results/confirmatory4.md)): no effect in any cell, **not adopted**. With a perfect scripted expert one round gave +0.12 on the dashboard and +0.03 on triage.

### Exploratory studies E1–E7 (nothing pre-set to pass; [`exploratory.md`](results/exploratory.md), [`e7_continuous.md`](results/e7_continuous.md))

- **E1 learning curve.** Dashboard 1.00 from 40 visits (0.77–0.93 at 20). Triage 0.50–0.63 at 20, 0.87 at 40, 0.86–0.93 at 80, 0.86 greedy / 0.97 lookahead at 120.
- **E2 label noise** (the person sometimes acts against their rule). Dashboard 0.97 / 0.93 / 0.77 at 5 / 10 / 20%, with the disagreements pointing at the noisy visits (precision 0.93 / 0.84 / 0.71). Triage degrades much faster (0.72 at 5%, 0.58 at 20%) and its disagreements are mostly *not* the noisy visits (precision 0.42–0.50): a disagreement is weak evidence of a hidden reason when the rule is itself poorly learned.
- **E3 OCR misreads.** No effect up to 5% of readouts on the dashboard; 0.81 at 10%.
- **E4 distractors and drift.** Up to 8 irrelevant readouts cost triage about 4 points and the dashboard nothing. After a rule change, fitting on all earlier visits beats fitting only on the visits after the change for triage (0.86 against 0.67; 20 visits are too few).
- **E5 imperfect expert.** Gains come only from right facts; a wrongly tagged answer can cost (triage 0.68 → 0.64 at worst).
- **E6 classifier check.** The original `classify_decision` marked every decision O5 once the rule used any cross-session feature (60% right on the dashboard, 40% on triage). Using the decision's own path through the rule gets 200/200 and 163/200.
- **E7 one continuous recording of 15 checks** (looks of 2–12 s). The 8 s default finds 7.0 of 15 decisions (readouts right for 5.7); 3 s finds 14.0 (12.0 right); with a "Next run" click counted as an action the outcome is right for only 2–6 visits, against all those found when it is declared a navigation control.

### Pilot dry run with an AI as the person ([`results/pilot_dry_run/`](results/pilot_dry_run/))

A three-part hidden rule written first; 60 cases judged by reading them. The default tree fit 92% and predicted 83% of the last 18 (baseline 78%): it recovered the batch-change exception, a long-gap rule the person never mentioned (reported as "you did not mention it"), and a spike threshold of 3 instead of 2; it missed the new-dataset patience, which only the lookahead tree found (and that variant lost the batch-change exception). A depth-4 tree fit all 60 and predicted no better.

### Early results, before the protocol (dashboard, seed 0, development)

Capture on drawn frames 40/40, with the fitted rule exact and 12/12 on the rest. A first live run (24 visits) found four problems that drawn frames could not: the outcome label was "Button" instead of "Stop run" and click positions needed scaling from screen pixels; a split on a drifting readout (`loss`) made every held-out decision ask a human, so splits must now improve training accuracy; 24 visits were too few to learn the exception; and the test script froze its own window. A second live run (40 visits, after the fixes) recovered the rule exactly. The first replay with the 2B model found the judgment section hurt (1/12 against 5/12): the rules used `changed_batch_size` but nothing said what it meant, which the skill now defines. A simulated expert with one tagged answer cleared all 7 unexplained decisions (88% → 100%).

## Round 2: fixing what failed

Amendments 8-11 ([evaluation-protocol.md](evaluation-protocol.md#round-2-fixing-what-failed-amendments-8-11)) took the failures above, changed what was believed to cause each, and re-tested on **fresh seeds 11-15** and **fresh paraphrases** written before the code was touched. The designs were made after seeing the failures; the bars were not. Predictions written beforehand are marked.

| Failure | Fix | Result (fresh data) |
|---|---|---|
| Interview read only half of clear answers (H8) | three-way ITEM / SELF / NONE classification, then a phrase quoted from the answer, majority of three wordings | **H11 holds:** 17 of 20 clear answers read (the first version 12), 19 of 20 vague and irrelevant answers left empty (13). On 60 development paraphrases the first try (a yes/no "is there a reason?" gate) read only 16 of 30 clear answers and was replaced |
| Interview captured 47% of the structured gain (H9) | the extraction above | **H13 holds:** 100% of the structured gain (+0.071), the first version 82% on the same data. Caveats: the structured gain is small, ten interviews, and the first version also clears the 70% bar on the new phrasings |
| Misfit order put irrelevant questions first | rank by surprise / temporal bursts / cluster | **H12 fails** (predicted): the best order raises the share of the first four questions that concern the hidden fact from 0.23 to 0.30 (bar +0.15). In triage the hidden-fact misfits are 5-10% of the first four whatever the order; they look like the misfits caused by the rule itself being wrong |
| Group question (one question about several similar misfits) | `group_first` | no better than one-by-one on development seeds; not adopted |
| Compound rules need ~100 visits (H1) | `fit_auto`: choose between plain or ratio features and the tree, lookahead tree or rule list by blocked cross-validation | **H14 fails on its main bar** (predicted): triage at 40 visits 0.717 (the plain tree 0.717), bar 0.90. It does not cost anything (dashboard 40 visits 0.98 against 0.83, triage 80 visits 0.87 against 0.84) and finds the rate rule alone (service 0.92 against 0.72 at 40 visits, within 0.02 of ratios switched on; a prediction that it would not be within 0.02 was wrong) |
| Ratios found only with a flag (smoke test) | the same | **H15 holds:** on the untouched smoke-test recording, with no flags, the fitted rule uses `train_loss/val_loss` and the same-run exception (cross-validated 0.92 against 0.72 for the plain tree) |
| A misfit is weak evidence under label noise (E2) | stable misfits: a decision is flagged only if it disagrees across at least 80% of bootstrap fits | **H16 holds, barely:** precision 0.71 against 0.56 for one leave-one-out fit, at the cost of recall 0.71 against 0.90. The threshold was 0.7 in the amendment and was changed to 0.8 on development seeds before the run (0.7 gave 0.60) |
| Drift not followed (E4b) | choose the window of history by cross-validation | **H17 fails** (predicted): it kept the full history in nearly every case (dashboard 0.860 against 0.970 for the last 20 only) |
| Rare factors missed (the GPU rule) | list what the unexplained choices have in common | **H18 fails:** on the smoke-test data the hint was dominated by ratio conditions that cover both unexplained choices by chance, not the plain `gpu_util <= 29` that is true |
| Capture of numbers with separators | keep the raw OCR token and repair `9.871` to `9,871` when the label's other readings show it | **H20 holds, but not demonstrated by the test**: all 40 amounts were read exactly even before the repair (OCR misread none). On development seed 100, where a comma was once misread, the repair takes 11 of 12 to 12 of 12. The repair is also unit-tested |
| 4B model misapplies the rules (H5) | an executable evaluator the model calls (`python -m playbook judge`) | **H19 fails on two of three domains, but for a different reason than expected** (below): the evaluator arm scores exactly what the mechanical reader scores on triage and service (0.67 and 0.70) and within 0.08 on the dashboard, so the model now follows the rules; the ceiling is the rules themselves, fitted from 28 visits |

**H19 in detail** (Qwen3-VL 4B, text only, seeds 11-15, 40 visits, **one repetition per seed**, not three as the amendment said: a repetition took about six minutes). Agreement with the person's later decisions:

| | procedure only | + judgment as text | + evaluator (model reads the screen) | + evaluator (post hoc: code reads the screen) | the same rules read mechanically |
|---|---|---|---|---|---|
| dashboard | 0.63 | 0.52 | 0.75 | 0.73 | 0.83 |
| triage | 0.43 | 0.43 | 0.67 | 0.67 | 0.67 |
| service | 0.70 | 0.92 | 0.70 | 0.70 | 0.70 |

- The bars (evaluator within 0.05 of the mechanical reader and at least 0.10 above procedure only): triage holds; dashboard misses on the gap (0.08); service misses because procedure only already scores 0.70 (the person acted on 5 of 12 held-out visits on average, so "do nothing" is right 70% of the time) and the mechanical reader, which asks a human whenever a value is outside the range seen, scores 0.70 too.
- **What changed:** the model now does what the rules say. Before, on the same kind of setup, the 4B model with the rules as text scored 0.43-0.56 where the rules read mechanically scored 0.67-1.00; with the evaluator it scores the same as the mechanical reader. On triage that is +0.24 over the text version. On the service domain the *text* version scored 0.92, above both: the model sometimes does better than a strict reader (it uses the text loosely, which here helped) and the strict reader asks a human on 15 of 60 visits.
- **What limits it:** the rules, fitted from the first 28 visits, are wrong on some seeds (the mechanical reader ranges from 0.17 to 1.00 on the service domain). An executable evaluator cannot fix a rule that is not right.
- Reading the numbers off the screen text was not the problem: the model copied the needed readouts exactly on triage and service (108 of 108, 144 of 144) and on 95 of 108 on the dashboard; code parsing, tried afterwards, was no better (83 of 108 on the dashboard, because of how the dashboard's names are printed) and gave the same agreement. (An earlier version of this summary reported 62% because the counter divided by every readout, not only the ones the rules need.)

What did not work: the rule list as a learner (development: triage at 40 visits 0.69 against 0.65 for the tree, worse on the other cells); the ordering heuristics; the window choice. What is still open: triage-type rules at 40 visits (0.72), rare factors, drift, and everything with a real person.

## A cue the person does not state (amendment 12, H21-H25)

A synthetic dashboard where the planted choice depends on the shape of a loss curve, and the person's stated rule leaves the curve out. Text readouts are drawn independently of the curve. Code at tag `freeze-7`; test seeds 500-509; data in `results/chart_cues/`.

| Bar | Result | Met |
|---|---|---|
| H21: plateau length read from pixels within 3 points on at least 95% of 200 screens | 200 of 200 | yes |
| H22: held-out agreement at 80 visits, with chart features / text only | 0.97 (worst seed 0.88) / 0.64; a plateau feature used on 10 of 10 seeds. At 40 visits, no bar: 0.93 / 0.56 | yes |
| H23: the report marks the chart feature "you did not mention it" and epoch as unused (word matching only: a check of the report's plumbing) | 10 of 10 seeds | yes |
| H24: a cue outside the four features (early drop) is not recovered (below 0.75), as predicted | 0.59 | prediction held |
| H25: no chart feature when the choice depends on text only (at most 2 of 10) | 0 of 10. The written prediction said this bar was the most likely to fail; it did not | yes |

End to end on seed 500 (recorded-session format, real OCR, 80 visits): 80 of 80 outcomes and readouts read (label names compared ignoring underscores), held-out agreement 1.00, the fit used `chart_slope_tail`.

H22 takes the text values from the generator, not from OCR; only the end-to-end run below reads them from screens.

**What this shows and does not.** On this benchmark the tool found the one planted cue (a flat ending) that the scripted person acts on and leaves out of their stated rule, using a feature listed in advance. Spikes and noise were never planted as cues. The same author planted the cue and chose the features, the charts are clean single lines, and no person was involved. The one unlisted cue tried was missed (H24), so this is not evidence about knowledge a person *cannot* put into words.

After the run: the script counted H23's seeds from the 70% fit, although the addendum says the all-80 report fit; both flags were true on all 10 seeds, so the result is the same. A review then led to changes that do not touch how the features are computed on these screens: `judge` asks a human when a chart value is missing, chart features are matched by whole words in the report, and `--chart` input is checked. Later, label words the OCR glued together were matched too; this only adds matches, so H23 is unchanged.

## Cues written without sight of the features (amendment 13, H26)

A different model (DeepSeek) wrote twelve yes/no shape cues from a plain description of the curves, without seeing the feature list. Five held on 30% to 70% of development curves and all five were tested (seven were too common or too rare). Features: a general vocabulary of fifteen, plus the four of amendment 12. Code at tag `freeze-8`, test seeds 800-804, data in `results/blind_cues/`.

| Cue, as written | Held-out, with shape features | Text only | Recovered (0.85) |
|---|---|---|---|
| Falls more in the first half than in the second | 0.87 | 0.62 | yes |
| Contains a sharp one-sample spike or kink | 0.92 | 0.70 | yes |
| Stalls for a stretch in the middle | 0.73 | 0.70 | no |
| Wiggles back and forth instead of one trend | 0.71 | 0.62 | no |
| More spread out in the second half than the first | 0.78 | 0.58 | no |

**H26 is not met: 2 of 5 (bar: half), as predicted.** A fixed list of features covers some cues nobody listed and misses others; "stalls in the middle" gains almost nothing over text. Five cues from one model on synthetic curves is a small sample. The first test run was stopped by the machine for low memory and restarted with unchanged code.

**Exploratory, after H26, on development seeds 700-719 only.** All fifteen features vary (none constant or missing). For the three missed cues, the best single feature correlates with the cue at |r| 0.33 (stalls in the middle), 0.52 (wiggles; the best is the spike count, and `chart_turns` is not among the top three) and 0.58 (more spread out later). The first two look like gaps in the vocabulary: nothing measures a local stall, and `chart_turns` (0.02 threshold on a 9-point median) barely responds to small wobbles. The two recovered cues had 0.68 and 0.81.

`results/blind_cues/prompt.txt` is the request and `raw_reply.txt` the answer as received. A first request returned nothing and was sent again with "Keep your thinking short" added; no output was discarded. Text values come from the generator and chart features from rendered screens, as in H22.

## First run with a person (2026-12-18, one participant, not blind)

The project owner did 45 cases of `pilot make --theme curve`. They knew the tool looks for shape cues, so this shows the loop working with a person and supports no general claim. The log is not in the repository.

- Stated rule after the cases: stop when there are fewer than two spikes. Asked what a spike is: any bump, a local maximum of any width.
- The first fit used noise and roughness and no spike count: the features counted only one-sample spikes. It agreed with 11 of the last 14 choices.
- **Post hoc:** counting bumps that stand at least 0.05 of the plot height, the stated rule alone agrees with 38 of 45 choices (12 of the last 14). The threshold was picked after seeing the data (0.04 gives 37; 0.015 to 0.03 give 28 to 33).
- With that count added as `chart_bumps`, the refitted rule splits on it first. It still predicts 11 of the last 14, and its other splits on noise and roughness are probably chance.
- The same curve got the same choice all 5 times it repeated.

So the person could say the cue once asked, and their words supplied a feature the fixed list lacked. That is a result for asking, not evidence about knowledge a person cannot put into words.

## A hidden rule learned by feel, run 1 (amendment 14)

One participant (the owner), 80 learning and 60 test curves, median 0.8 s per answer. **H27 not met:** agreement with the hidden rule 0.48, which is chance, so H28 is not judged. The tool's held-out agreement with the participant was 0.53 and the nearest-curves vote 0.42; neither beats always answering "leave" (0.58). Its rule used the hidden feature (H29), which means nothing when the person had not learned it. Stated afterwards: "spiky means leave, wavy/sinusoidal means stop". Cause: the drawn rule turned on a difference too small to see (amendment 15). Code at commit `585312e`.

## A hidden rule learned by feel, run 2 (amendment 15)

Same participant, visible rule: stop if the curve starts above 0.506 of the plot height. 80 learning and 60 test curves, median 0.6 s per answer. Agreement with the hidden rule 1.00 (**H27 met**). The tool's held-out agreement with the participant 1.00 and it split on `chart_start` (**H29 met**); nearest-curves vote 0.98. Stated afterwards: "if the graph at any point reaches above 50% mark of the height of the box, STOP; otherwise, LEAVE", which is the hidden rule in other words. **H28 not met**, as predicted: there is no gap between what was done and what was said. DeepSeek returned nothing when asked to code the sentence, so it was coded as `y.max() > 0.5` (deviation). The tool recovered a rule learned from feedback; the rule was explicit by the end, so this is not tacit knowledge.

## A hidden rule weighing two properties, run 3 (amendment 16)

Same participant: stop when a combination of high start and early fall is above its median. 200 learning and 80 test curves. Agreement with the hidden rule 0.91 (**H27 met**). Held-out agreement with the participant: weighted sum 0.96, tree 0.94, nearest curves 0.90. Stated afterwards: "at any point reaching above 50% mark stop; otherwise leave", coded as `y.max() > 0.5`, agreement 0.93. **H28 not met** (gap 0.04, bar 0.10). **H29 not met:** the tree used the start only.

**The design did not force the two properties to be combined.** The participant's one-property rule agrees with the hidden rule on 71 of 80 test curves (0.89), so a short sentence was nearly enough. No check of the best single property was made before the run; it should have been. Of the 6 test choices where the stated rule differs from what the participant did, 4 follow the hidden rule, which is too few to mean anything.

## Think-aloud plumbing

A plumbing check, written down before it ran (amendment 12): six sentences from the Windows speech synthesiser, one in each of six 12-second decision windows, transcribed by the `base` model on the CPU and assigned to windows. Result: the key word landed in its own window and no other for 6 of 6 (bar: 5). One word, the first of the sixth sentence ("let"), was given an early time and landed in the window before. `scripts/check_speech.py`, data in `results/chart_cues/speech_check.json`. This says nothing about a person's speech, a real microphone, or whether thinking aloud helps.

## Playbooks on four scripted scenarios

Scenarios (`playbook.evaluate`, [playbooks.md](playbooks.md#evaluating-playbooks)) have one planted mistake each. The mistakes are caught by the deterministic checks, not the model.

**Local model on an 8 GB laptop** (7.6 GB RAM, Intel Core Ultra 5 135U, no GPU, `LOW_POWER=true`; Qwen3-VL 2B Instruct Q4_K_M on llama-server):

| scenario | steps | expected found | mistake | false flags | time | peak RAM |
|---|---|---|---|---|---|---|
| email (28 s recording) | 10 | 5/5 | caught | 0 | 14 min | 2.0 GB |
| files (6 segments) | 12 | 4/4 | n/a | 0 | 29 min | 2.0 GB |
| research | 8 | 3/4 | caught | 0 | 8 min | 3.1 GB |
| coding | 12 | 4/5 | caught | 0 | 21 min | 3.1 GB |

Email and files ran at 4 threads, research and coding at 6 with other apps closed. Peak RAM for the last two is the server's working set sampled every 15 s; the 2.0 GB figures were measured differently and are probably low, so plan on about 3 GB. Missed steps: "read 168,412" (research, also missed by a Gemini Flash-Lite run) and the Ctrl+S save (coding). The new step-recall and flag-F1 metrics have **not** been re-run on these scenarios.

**How the email scenario went from 38 to 14 minutes** (one run each):

| setup | expected found | false flags | time | peak RAM |
|---|---|---|---|---|
| Ollama, `qwen3-vl:2b-instruct` | 5/5 | 1 | 38 min | ~2.6 GB |
| llama-server, Bonsai 2 2B (ternary) | 4/5 | 12 (consolidation failed twice) | 24 min | 1.0 GB |
| llama-server, Bonsai 2 4B | stopped | — | ~10 min per segment | — |
| llama-server, Qwen3-VL 2B, full consolidation | 5/5 | 1 | 33 min | 1.9 GB |
| llama-server, Qwen3-VL 2B, lean consolidation (current) | 5/5 | 1 | 14 min | 2.0 GB |

- **Runtime.** Ollama scales every screenshot to ~1,040 tokens; llama-server's `--image-max-tokens 448` keeps an 896 px screenshot at native size and reuses the cached system prompt, so a segment went from ~4,800 to ~1,750 new prompt tokens.
- **Consolidation** was the other half of the wait: rewriting every step took the 2B model ~3,000 tokens (8 min). In low-power mode it now returns only an id, a title and keep/drop per step, without merging (allowed to merge, it collapsed 9 actions into 2) and without review notes (it wrote one for every step); the deterministic check still flags typed-versus-on-screen mismatches. About 1.5 min now.
- **Threads.** Encoding a screenshot is the slowest part of a request: 40–46 s at 4 threads, 24–26 s at 6, 20–26 s at 8 on a 14-thread CPU, so low-power mode uses half the threads, at most 6.
- **Bonsai 2** used half the RAM but lost a step and could not produce a valid consolidation; its 4B read prompts at ~5.6 tokens/s against ~23 for Qwen3-VL 2B. Neither is offered.
- **Earlier fixes on the Ollama path.** The plain `qwen3-vl:2b` tag is the *thinking* variant (~2,000 hidden tokens for a two-line answer), so all tiers use the `-instruct` tags and replies are capped. Ollama spends ~1,040 tokens on every image whatever its size, so low-power mode skips zoomed crops. The smallest tier's context is 8,192 tokens.
- **The 2B model lists steps well and judges them poorly:** it never wrote a review note for the planted email typo, so the deterministic check does that job. It had flagged the typo on the wrong step at first (the model times steps a keyframe late); notes now go on the step that says it entered the value.
- **Fixes from live runs (2026-11).** A consolidation prompt overflowed the 8,192-token window by 58 tokens (now retried text-only); OCR dropped spaces ("isnotrecognized"), hiding a terminal's rejection (the check now also tries text without spaces); a small model's free-text remarks appeared on nearly every step (on local models a remark becomes a flag only if it quotes two near-miss values code can check).

**Optional cloud run** (2026-10-24, `gemini-3.5-flash-lite`, stronger models out of quota): coding 5/5 with the mistake caught by the model; email 5/5, caught by the consistency check; files 4/4, none planted; research 3/4, caught by the model; no false alarms; 2–3 API calls each. The first run missed the email typo (the model never wrote a "read John's email" step) and over-flagged the corrected `python app.py`; both are fixed and tested.

**Token certainty** (2026-11-03, a partial run: coding and email; stopped for low memory before `research`): at a 0.30 cutoff two coding steps flag. One is a real catch (`line` over `code` on a step that said `pyhton` was typed into "the line of code" when it went to the terminal, though the rejected-input check had already flagged it); one is a false alarm (`terminal` over `command`, wording). Email's specific targets scored 0.84–1.0. One good flag and one false alarm from 20 synthetic steps: enough to set a starting cutoff, not to say how well hesitation predicts wrong steps. Reviewer labels now include `token_certainty` so real recordings can answer that.

**First real test** (Gemini, 3-minute live recording of looking up five cities' populations into Excel; 70 keyframes): the playbook reconstructed the workflow (11 steps, right values and timestamps) and noticed two genuine data-entry discrepancies but reported them only as open questions while the steps scored 0.95, which motivated the review-note flag. The consolidation pass needs the strongest model available; the lite model that ran after quota ran out merged poorly (32 steps against 11).

## Caveats

- The scenarios and benchmarks are synthetic: clean screens, readable fonts, clean rules.
- The people in the decision experiments are scripted or an AI who wrote the rule they apply.
- Held-out sets are small; the smoke test's was 15 cases.
- The pre-registration fixes seeds and criteria, but some choices (the domains' base rates, which options to test) were made by the people who read the results; the protocol's amendments list them.
