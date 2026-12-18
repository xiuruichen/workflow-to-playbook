"""Compare language models as deciders on simulated ML run-triage decisions (text only, small).

  python scripts/model_compare.py export OUT_DIR   write prompts (no answers) for each arm + truth.json apart
  python scripts/model_compare.py local  OUT_DIR   run the local model (llama/Ollama as set up) on those prompts
  python scripts/model_compare.py score  OUT_DIR   score every answers_*.json in OUT_DIR against truth.json

Arms: `skill` = procedure only; `judgment` = procedure plus the fitted judgment section. Data is fictional.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from playbook import mlsim, replay  # noqa: E402
from playbook.decisions import NONE  # noqa: E402
from playbook.skill import build_judgment  # noqa: E402

PROCEDURE = "# Check a training run\n\nOpen the training dashboard, read the readouts, and decide whether to stop the run or leave it alone."
SETS = [("T2", 0), ("T2", 1)]


def build() -> tuple[dict, dict]:
    items, truth, jtext = [], {}, None
    for tier, seed in SETS:
        ds = mlsim.decisions_for(mlsim.make_runs(60, tier, seed), tier, "senior", seed)
        train, test = replay.split(ds)
        j = build_judgment(train)
        jtext = jtext or replay._judgment_text(j)  # rules differ slightly per set; each item carries its own below
        context = sorted({c.split()[0] for r in j["rules"] for c in r["when"] if c.startswith(("changed_", "delta_"))})
        for d in test:
            iid = f"{tier}s{seed}-{d.session}"
            items.append({"id": iid, "screen": replay._screen(d, [], context), "judgment": replay._judgment_text(j)})
            truth[iid] = d.outcome
    return {"procedure": PROCEDURE, "options": ["Stop run", NONE, replay.ASK], "items": items}, truth


def user_msg(screen: str, options: list[str]) -> str:
    return f"{screen}\nOptions: {', '.join(options)}. ('{NONE}' means take no action.) Reply as JSON: {{\"choice\": ...}}"


def main() -> int:
    mode, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    if mode == "export":
        spec, truth = build()
        (out / "prompts.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
        (out / "truth.json").write_text(json.dumps(truth), encoding="utf-8")
        print(f"{len(truth)} held-out decisions; prompts in {out/'prompts.json'}")
    elif mode == "local":
        from contextlib import ExitStack

        from playbook.analyzer import VisionClient
        from playbook.config import get_settings

        spec = json.loads((out / "prompts.json").read_text(encoding="utf-8"))
        s = get_settings()
        vc = VisionClient(s)
        fmt = {"type": "json_schema", "json_schema": {"name": "choice", "schema": {
            "type": "object", "properties": {"choice": {"type": "string", "enum": spec["options"]}}, "required": ["choice"]}}}
        with ExitStack() as st:
            if vc.backend.server is not None:
                from playbook.llama_runtime import serving

                st.enter_context(serving(s, vc.backend.server, status=print))
            for arm in ("skill", "judgment"):
                ans = {}
                for it in spec["items"]:
                    sk = spec["procedure"] + ("\n\n" + it["judgment"] if arm == "judgment" else "")
                    msgs = [{"role": "system", "content": "You act for a person using the skill below. Choose what they would do now.\n\n" + sk},
                            {"role": "user", "content": user_msg(it["screen"], spec["options"])}]
                    try:
                        ans[it["id"]] = json.loads(vc.chat(msgs, fmt)).get("choice", replay.ASK)
                    except Exception:
                        ans[it["id"]] = replay.ASK
                (out / f"answers_local_{arm}.json").write_text(json.dumps(ans), encoding="utf-8")
                print("done", arm)
    elif mode == "score":
        truth = json.loads((out / "truth.json").read_text(encoding="utf-8"))
        print(f"{'arm':<24}{'agree':>7}{'ask':>5}{'wrong act':>10}{'missed':>8}   (n={len(truth)})")
        for f in sorted(out.glob("answers_*.json")):
            ans = json.loads(f.read_text(encoding="utf-8"))
            picks = [(ans.get(i, replay.ASK), t) for i, t in truth.items()]
            answered = [(p, t) for p, t in picks if p != replay.ASK]
            print(f"{f.stem[8:]:<24}{sum(p == t for p, t in picks) / len(picks):>7.0%}{len(picks) - len(answered):>5}"
                  f"{sum(p != NONE and p != t for p, t in answered):>10}{sum(p == NONE and t != NONE for p, t in answered):>8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
