# Handoff: get this ready for outside engineers

Written 2026-12-11 for a fresh coding-agent session on another computer. Read this, then plan, then build.
**Delete this file once you know what to do:** after the owner approves your plan, copy anything still needed
into the plan (the bug list, the working rules, the open questions), then remove `HANDOFF.md` in your first commit and push.

## The goal

**Get this shippable to the advisor's engineers ASAP.** That is the only priority: a beta that a few outside ML engineers
can install and use without help. Target: one night of work. If something does not help reach that, leave it out.

The direction, from the project's advisor:
- Focus on **one domain: coding / machine learning**, and make it as production-ready as possible for that domain.
- The purpose is to **give coding agents the context they need that is not readily available to them by other means**: the unwritten judgment of an experienced engineer (when to stop, restart or leave a training run alone, and why).
- Once it is near beta, a few engineers will be introduced to it. Their time is limited, so the first run has to work.

The owner's words: tight, secured, usable as soon as possible. Prefer a small path that works every time over many features.

**Done means:** an engineer on a clean Windows, macOS or Linux machine can, from the README alone and in about 10 minutes, install it, get their own decisions in, see and correct the fitted rules, and have their coding agent query those rules. No vision model, GPU, API key or screen recording is required for that path.

## Where things stand

`main` is at `fb6d70e` plus this file. The research pipeline is large and works: recorder, decision log, rule fitting (`induce.py`), interview (`elicit.py`, `interview.py`), pilot page (`pilot.py`), skill export (`skill.py`), executable rules (`replay.judge`). Start with `README.md`, `docs/ROADMAP.md`, `docs/open-questions.md`, `docs/results.md`.

The latest commit (`fb6d70e`) added `mlsim.py` with the `ml-demo` command, `ingest.py`, `mlfeatures.py`, `security.redact`, `skill.render_agents_md` and `scripts/model_compare.py`. It was written without knowledge of the ~90 commits before it, so check it for overlap with `study.py`, `dashboard.py` and `replay.judge`.

**No real person has used any of this.** All results come from scripted or AI-played people.

## Broken now (fix first)

1. **CI is red on `fb6d70e`**, on all four jobs, at the pytest step. The commit before it (`0e67b53`) was green. The failing test has not been identified: the full suite was not run before that push. Run it first.
2. **`judge` answers confidently when data is missing. This is the most serious problem.** In `replay.evaluate_rules` a missing feature becomes minus infinity, so every `<=` condition matches. Reproduced with the rule "stop at 2+ spikes unless the batch size just changed":
   - `spikes` missing, or sent as `Spikes`: returns `none` (leave it alone)
   - `--previous` not given, 3 spikes: returns `Stop run`, although the batch-size exception could not be checked

   It must return `ask a human` and name what is missing. Facts a person stated in the interview (not on screen) need the same treatment. Note that fitting (`induce.predict`) uses the same convention, so change the judging side deliberately and test that the two still agree on complete data.
3. **`judge` ignores `thin_evidence`.** The exported text says to ask a human when a rule has few examples; the tool returns the action anyway.
4. **`security.redact` corrupts JSON.** The `password: ...` / `token=...` pattern swallows the closing quote and comma, so a `skill.json` containing such text no longer parses. Redact the string values before `json.dumps`, not the serialized text.
5. **`redact` misses common secrets.** Confirmed leaks: GitHub fine-grained tokens (`github_pat_...`), `AWS_SECRET_ACCESS_KEY=...`, and credentials in URLs (`postgres://user:pass@host`). It also redacts any 40-character hex string, which includes git commit hashes.

## What is missing for an engineer

1. **There is no path from their data to their agent.**
   - `ingest.py` has no CLI command; nothing calls it except tests.
   - `judge` needs a file from `export --judgment`, and `export` requires a `playbook.json`, which requires the vision model.
   - `render_agents_md` is only reachable through the simulator.
2. **`ingest.py` treats every metrics row as a moment the engineer looked.** A real W&B or TensorBoard export has thousands of rows nobody looked at, so labelling them "did nothing" would teach false rules. It needs real check times. It also handles only one run per file.
3. **Not installable.** There is no `pyproject.toml`; `requirements.txt` pulls in Streamlit, OpenCV, OCR and pytest for everyone. The decision and judging code needs little more than pydantic and numpy. On PyPI the name `playbook` is taken; `workflow-to-playbook` was free when checked.
4. **The README presents a research prototype**, not a tool with a first-run path.

## Suggested scope to plan around

A recommendation, not a decision. Check it against the code.

**The loop to ship:** log a decision → learn rules → engineer reviews them → agent asks → engineer corrects → learn again.

- **Must have**
  - Everything under "Broken now", with a regression test for each, and green CI.
  - `log`: record one real check in a few seconds (readouts, what they did or "nothing", optional why). This captures real looks, including non-actions, which log files cannot show.
  - `ingest`: import existing checks from CSV, with explicit check times and a run id.
  - `learn`: fit from those logs with no playbook or vision model, and write a versioned `judgment.json` and an `AGENTS.md` section.
  - `review`: the engineer approves, edits or rejects each rule. Unreviewed rules should not drive an agent.
  - **An MCP server** (stdio, local) exposing `judge` and `log_decision`, so Claude Code, Cursor and similar tools can call it. Advice only: it never stops a run itself.
  - `pyproject.toml` with a light core and optional extras (for example `[record]`), a `playbook` command, and a pinned, tagged release.
  - A one-page quickstart with sample data, tested by following it literally on a clean environment.
- **Should have:** a `doctor` command, a command that shows and deletes everything stored, a redacted bug-report bundle, an issue template, CI that installs the built package and runs the quickstart on all three systems.
- **Not now:** new experiments, more domains, chart reading, audio, cloud models, hosted anything.

**Safety rules for the beta:** local only, no telemetry; when unsure, ask a human; never take the action; plain errors instead of tracebacks; say clearly that rules are guesses about one person's habits.

## Facts to get right when describing results

- **Agent test** (`scripts/model_compare.py`, 36 held-out simulated decisions, one run): Opus agreed 39% with one sentence of instructions and 100% when given the rules. Local Qwen3-VL 2B went from 58% to 22%, because it chose "ask a human" 25 times. The engineer was simulated and the rule was planted, so this shows the handoff works, not that real judgment is recovered. Raw outputs were not kept in the repo.
- This fits the earlier finding in the README that rules given as text make a small model hesitate, while rules called as a tool work. That is the case for `judge` over MCP.
- **The drift filter** (`mlfeatures.drop_drifting`) had mixed effects. Senior agreement with the true rule rose on T2 (89% to 100%) and T4 (78% to 82%), but **fell on T3 (85% to 76%)**. It also decides which values drift using all decisions, including the held-out ones, so those numbers are slightly optimistic. Fix or disclose before quoting them.
- Compound rules need about 100 decisions; 40 is thin (`docs/results.md`). Tell engineers this up front.

## Working rules for this repo

- **The repo is public.** Do not commit `.env`, recordings, sessions, names or emails of advisors or participants, or private call notes.
- Use the GitHub noreply address for commits. On a new computer, set it before the first commit: `git config user.email 188125193+xiuruichen@users.noreply.github.com`
- Do not add Claude or AI co-author or "generated with" lines to commits or pull requests.
- Run the full test suite before pushing, and check that CI passes after.
- Keep the project outside OneDrive or Dropbox if possible; recording into a synced folder is refused by design.
- Use the virtual environment's Python. The old laptop was slow, so heavy model runs were avoided there; check with the owner whether that applies to the new one.

## Needs the owner's answer

1. Which agent and tracking tool the engineers use (Claude Code or Cursor; W&B, MLflow or TensorBoard). Default if unknown: MCP for Claude Code and Cursor, and plain CSV.
2. Their operating systems. Default: support all three.
3. **Consent and ethics** for collecting anything from outside engineers is still open (`docs/open-questions.md`). The advisor is at a university, so ask them whether review is needed before any data is sent back. Using the tool locally without sharing data is a separate matter.
4. The advisor's GitHub username, to add them as a collaborator. Not done yet.

## Start here

```bash
git clone https://github.com/xiuruichen/workflow-to-playbook.git && cd workflow-to-playbook   # or: git pull
python -m venv .venv            # then activate it
pip install -r requirements.txt
python -m pytest -q             # find the CI failure first
python -m playbook ml-demo      # about 15 seconds, no model needed
```

Suggested first prompt: *"Read HANDOFF.md, check its claims against the code, and plan how to get this shippable to the engineers ASAP. Fix the broken items first. Once I approve the plan, delete HANDOFF.md."*
