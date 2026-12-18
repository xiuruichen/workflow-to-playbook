"""Amendment 14: the hidden-rule page and its scoring, with a scripted learner."""

import json
import shutil
import subprocess

import pytest

from playbook import gut


def test_a_scripted_learner_is_scored_and_the_rule_is_found():
    rule, curves = gut.hidden_rule(), gut.curves()
    log = {"stated_rule": "no idea", "cases": [{"index": i, "phase": "learn" if i < gut.LEARN else "test", "dwell_s": 2.0,
                                                "choice": "act" if gut.truth(c, rule) else "leave"} for i, c in enumerate(curves)]}
    out = gut.score(log, stated=lambda f, y: False)
    assert out["a_person_vs_rule"] == 1.0 and out["H27_learned"] and out["H29_uses_hidden_feature"]
    assert out["b_tool_held_out"] >= 0.85 and out["H28_tacit"]


def test_the_page_never_names_the_rule_and_test_cases_carry_no_answer():
    page = gut.render()
    assert not any(feature in page for feature, _ in gut.RULES)
    assert page.count('"stop":') == gut.LEARN


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_page_runs_to_the_end(tmp_path):
    script = gut.render().split("<script>")[1].split("</script>")[0]
    stub = """const els={};const el=()=>({hidden:false,textContent:"",value:"",style:{},setAttribute(){},click(){}});
global.document={getElementById:id=>els[id]||(els[id]=el()),addEventListener(){},createElement:el};
global.setTimeout=f=>f();global.URL={createObjectURL:b=>""};let saved;global.Blob=class{constructor(p){saved=p[0]}};
"""
    drive = "\nels.case={...el(),hidden:false};$('start').onclick();for(let k=0;k<CASES.length;k++)choose(k%2==0);$('save').onclick();console.log(saved);"
    (tmp_path / "p.js").write_text(stub + script + drive, encoding="utf-8")
    log = json.loads(subprocess.run(["node", str(tmp_path / "p.js")], capture_output=True, text=True, check=True).stdout)
    assert [c["phase"] for c in log["cases"]].count("test") == gut.TEST and len(log["cases"]) == gut.LEARN + gut.TEST
