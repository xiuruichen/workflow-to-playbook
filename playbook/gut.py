"""Amendment 14: a hidden rule about curve shape, learned by feel from feedback, then judged without it.

    python -m playbook.gut make            # writes the page (to ~/tacit-pilot/gut.html)
    python -m playbook.gut score LOG [RULE.py]   # RULE.py: `def stated(f, y) -> bool`, the person's sentence as code
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import numpy as np

from . import induce, pilot
from .blind import series
from .decisions import NONE, Decision

LEARN, TEST, SEED = 80, 60, 1508
# Only features that differ visibly between curves (amendment 15; the first run drew one that did not).
RULES = (("chart_fall50_at", "<"), ("chart_start", ">"), ("chart_slope_q4", ">"))


def _dev(feature: str) -> list[float]:
    dev = []
    for seed in range(900, 910):
        rng = random.Random(f"gut-{seed}")
        dev += [pilot._shape(list(series(rng)))[feature] for _ in range(40)]
    return dev


def hidden_rule() -> tuple[str, str, float]:
    feature, op = random.Random("amendment-15").choice(RULES)
    return feature, op, float(np.median(_dev(feature)))


def truth(curve: list, rule: tuple[str, str, float]) -> bool:
    feature, op, cut = rule
    value = pilot._shape(curve)[feature]
    return value < cut if op == "<" else value > cut


def curves() -> list[list[float]]:
    """Curves that are clearly on one side: the closest quarter to the threshold is left out."""
    feature, _, cut = hidden_rule()
    margin = float(np.quantile(np.abs(np.array(_dev(feature)) - cut), 0.25))
    rng = random.Random(f"gut-{SEED}")
    out: list[list[float]] = []
    while len(out) < LEARN + TEST:
        curve = [round(float(v), 4) for v in series(rng)]
        if abs(pilot._shape(curve)[feature] - cut) >= margin:
            out.append(curve)
    return out


_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Gut call</title><style>
body{margin:0;font:20px/1.5 system-ui,sans-serif;background:#14161a;color:#eceff3}main{max-width:720px;margin:0 auto;padding:24px 16px}
button{font:inherit;padding:12px 24px;border:0;border-radius:10px;color:#fff;background:#2f5fd0;margin-right:10px;cursor:pointer}
#leave{background:#4a4f57}textarea{font:inherit;width:100%;box-sizing:border-box}#mark{font-size:40px;height:60px}
</style></head><body><main>
<div id="intro"><p>Each curve is a training run. <b>Stop it (A)</b> or <b>leave it (L)</b>. There is a hidden rule. For the first __LEARN__ you
see &#10003; or &#10007; after each answer. Then __TEST__ more with no feedback.</p><p><b>Go by feel, about 2 seconds each. Don't try to work the rule out.</b></p>
<button id="start">Start</button></div>
<div id="case" hidden><div id="count"></div><svg viewBox="0 0 600 306" width="100%" style="border:1px solid #555"><polyline id="line" fill="none" stroke="#6d93f0" stroke-width="2"/></svg>
<div id="mark"></div><button id="act">Stop (A)</button><button id="leave">Leave (L)</button></div>
<div id="end" hidden><p>Done. What do you think the rule was? Write it as best you can, even if it is just a feeling.</p>
<textarea id="rule" rows="4"></textarea><p><button id="save">Download the log</button></p></div>
<script>
const CASES=__CASES__, LEARN=__LEARN__;
let i=0,shown=0,busy=false,log=[];const $=id=>document.getElementById(id);
function show(){const c=CASES[i];busy=false;$("mark").textContent="";
 $("count").textContent=(i<LEARN?"Learning "+(i+1)+" of "+LEARN:"No feedback now: "+(i-LEARN+1)+" of "+(CASES.length-LEARN));
 $("line").setAttribute("points",c.series.map((v,x)=>(x*6+3)+","+(303-v*300).toFixed(1)).join(" "));shown=performance.now();}
function next(){i++;if(i>=CASES.length){$("case").hidden=true;$("end").hidden=false;}else show();}
function choose(a){if($("case").hidden||busy)return;const c=CASES[i];busy=true;
 log.push({index:i,phase:i<LEARN?"learn":"test",choice:a?"act":"leave",dwell_s:(performance.now()-shown)/1000});
 if(i<LEARN){$("mark").textContent=a===c.stop?"\\u2713":"\\u2717";$("mark").style.color=a===c.stop?"#5c5":"#e66";setTimeout(next,700);}else next();}
$("start").onclick=()=>{$("intro").hidden=true;$("case").hidden=false;show();};
$("act").onclick=()=>choose(true);$("leave").onclick=()=>choose(false);
document.addEventListener("keydown",e=>{if(e.ctrlKey||e.metaKey||e.altKey||e.repeat||e.target.tagName==="TEXTAREA")return;const k=e.key.toLowerCase();if(k==="a")choose(true);if(k==="l")choose(false);});
$("save").onclick=()=>{const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([JSON.stringify({stated_rule:$("rule").value,cases:log})],{type:"application/json"}));
 a.download="gut_log.json";a.click();};
</script></main></body></html>"""


def render() -> str:
    rule = hidden_rule()
    # Only learning cases carry the right answer; the page never names the rule.
    cases = [{"series": c, **({"stop": truth(c, rule)} if i < LEARN else {})} for i, c in enumerate(curves())]
    return _PAGE.replace("__CASES__", json.dumps(cases)).replace("__LEARN__", str(LEARN)).replace("__TEST__", str(TEST))


def _blocks(n: int, k: int = 5):
    for b in range(k):
        lo, hi = b * n // k, (b + 1) * n // k
        yield list(range(lo, hi)), [i for i in range(n) if not lo <= i < hi]


def score(log: dict, stated=None) -> dict:
    rule, all_curves = hidden_rule(), curves()
    test = [c for c in log["cases"] if c["phase"] == "test"]
    ys = [all_curves[c["index"]] for c in test]
    act = [c["choice"] == "act" for c in test]
    feats = [pilot._shape(y) for y in ys]
    rows = [Decision(f"g{i:03d}", i * 30.0, i * 30.0 + 2.0, "gut", {}, "stop" if a else NONE, features=dict(f), chart=f)
            for i, (a, f) in enumerate(zip(act, feats))]
    n = len(rows)
    tool = knn = 0
    raw = np.array(ys)
    for held, rest in _blocks(n):
        model = induce.fit_auto([rows[i] for i in rest])
        tool += sum(model.predict(rows[i]) == rows[i].outcome for i in held)
        for i in held:
            near = sorted(rest, key=lambda j: float(np.sum((raw[i] - raw[j]) ** 2)))[:5]
            knn += (sum(act[j] for j in near) >= 3) == act[i]
    fitted = induce.fit_auto(rows)
    out = {"hidden_rule": list(rule), "a_person_vs_rule": sum(a == truth(y, rule) for a, y in zip(act, ys)) / n,
           "b_tool_held_out": tool / n, "d_nearest_curves": knn / n, "tool_rule": fitted.rules(),
           "H29_uses_hidden_feature": rule[0] in induce.features_used(fitted.model), "stated_rule": log.get("stated_rule", ""),
           "stop_share": sum(act) / n}
    out["H27_learned"] = out["a_person_vs_rule"] >= 0.75
    if stated is not None:
        out["c_stated_vs_person"] = sum(bool(stated(f, np.array(y))) == a for f, y, a in zip(feats, ys, act)) / n
        out["H28_tacit"] = out["H27_learned"] and out["b_tool_held_out"] - out["c_stated_vs_person"] >= 0.10
    return out


def main(argv: list[str]) -> int:
    if argv[:1] == ["make"]:
        out = Path.home() / "tacit-pilot" / "gut.html"
        out.parent.mkdir(exist_ok=True)
        out.write_text(render(), encoding="utf-8")
        print(f"Wrote {out}")
        return 0
    if argv[:1] == ["score"]:
        stated = None
        if len(argv) > 2:
            ns: dict = {"np": np}
            exec(Path(argv[2]).read_text(encoding="utf-8"), ns)  # a few reviewed lines written from the person's sentence
            stated = ns["stated"]
        print(json.dumps(score(json.loads(Path(argv[1]).read_text(encoding="utf-8")), stated), indent=1))
        return 0
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
