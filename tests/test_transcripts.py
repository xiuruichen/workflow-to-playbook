"""Reading the person's decisions from made-up Claude Code session files."""

import json
import os
import time

import pytest

from playbook import events as ev
from playbook import transcripts as tr
from tests.claude_sessions import Session


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYBOOK_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    return tmp_path / "claude"


def scan(**kw):
    s = tr.read_new(**kw)
    s.commit()
    return s


def kinds(s):
    return [(e.kind, e.text or e.reason) for e in s.events]


def test_not_agreed_reads_nothing(env):
    Session(env).say("never push to main")
    s = Session(env)
    s.say("never push to main")
    s.write()
    r = tr.read_new()
    assert r.events == [] and r.lines == 0 and not r.agreed
    tr.agree([])
    assert [e.kind for e in tr.read_new().events] == ["said"]
    tr.withdraw()
    assert {k: v for k, v in tr.consent().items() if k not in ("gen", "excerpt")} == {"agreed": False, "excluded": [], "files": {}}
    assert tr.read_new().events == []


def test_mixed_origin_filter(env):
    s = Session(env)
    s.say("always use pytest here")
    s.say("queued words", source="queued")
    s.say("older version words", source=None)
    s.say("classifier said so", source="typed", origin=None)
    s.say("accepted suggestion", source="suggestion_accepted")
    s.say("from the sdk", source="sdk")
    s.say("settings text", source="system", origin="human")
    s.say("from a peer", origin="peer")
    s.say("<task-notification>done</task-notification>", origin="task-notification")
    s.say("meta text", isMeta=True)
    s.say("summary", isCompactSummary=True)
    s.say("sidechain text", isSidechain=True)
    s.say("/clear")
    s.say("!ls")
    s.say("<command-name>x</command-name>")
    s.say("[Request interrupted by user]")
    s.say("```\nnever show this\n```")
    s.say("<pasted_content id=1>secret log</pasted_content>")
    s.say("before <system-reminder>hidden rule</system-reminder> after\n> quoted line\n```py\ncode\n```")
    s.write()
    tr.agree([])
    r = scan()
    assert kinds(r) == [("said", "always use pytest here"), ("said", "queued words"), ("said", "older version words"), ("interrupted", ""), ("said", "before after")]
    assert r.recognised >= 19


def test_decisions(env):
    s = Session(env)
    s.call("Bash", {"command": "git push"}, "approved")
    s.call("Bash", {"command": "ls"}, "config")
    s.call("Bash", {"command": "ls"}, "classifier")
    s.call("Bash", {"command": "rm -rf build"}, "rejected", feedback="no, never delete build")
    s.call("Bash", {"command": "rm x"}, "blocked")
    s.call("ExitPlanMode", {"plan": "p"}, "approved")
    s.call("ExitPlanMode", {"plan": "p"}, "rejected", feedback="plan is too big")
    s.answer("Which db?", ["sqlite (Recommended)", "postgres"], "postgres")
    s.answer("Which db?", ["sqlite (Recommended)", "postgres"], "sqlite (Recommended)")
    s.answer("Name?", ["a", "b"], "my own name")
    s.row("assistant", {"role": "assistant", "content": [{"type": "tool_use", "id": "t9", "name": "Bash", "input": {"command": "sleep 99"}}]})
    s.interrupt()
    s.write()
    tr.agree([])
    r = scan()
    assert [e.kind for e in r.events] == ["approved", "rejected", "plan_approved", "plan_rejected", "answered", "answered", "answered", "interrupted"]
    a, rej, pa, pr, q1, q2, q3, itr = r.events
    assert a.acts[0]["cmd"] == "git push" and a.project_name == "shop" and a.project == ev.project_key("/work/shop")
    assert rej.reason == "no, never delete build" and rej.acts[0]["cmd"] == "rm"
    assert pa.text == "" and pr.reason == "plan is too big"
    assert (q1.question, q1.options, q1.chosen, q1.recommended) == ("Which db?", ["sqlite", "postgres"], "postgres", "sqlite")
    assert (q2.chosen, q3.chosen, q3.recommended) == ("sqlite", "my own name", "")
    assert itr.acts[0]["cmd"] == "sleep"
    assert len({e.id for e in r.events}) == 8


def test_append_resume_and_split_call(env):
    s = Session(env)
    s.say("first")
    s.call("Bash", {"command": "git push"}, "approved")
    use, result = s.rows[-2], s.rows.pop()
    s.write()
    tr.agree([])
    r1 = scan()
    assert kinds(r1) == [("said", "first")] and r1.lines == 2
    s.rows = [result]
    s.say("second")
    s.write(append=True)
    r2 = scan()
    assert [(e.kind, e.text) for e in r2.events] == [("approved", ""), ("said", "second")] and r2.events[0].acts[0]["cmd"] == "git push" and r2.lines == 2
    assert tr.read_new().events == [] and tr.read_new().lines == 0
    assert tr.consent()["files"]["projects/-work-shop/s1.jsonl"]["session_state"]["pending"] == {}
    assert use["type"] == "assistant"


def test_pending_state_holds_acts_only(env):
    s = Session(env)
    s.call("Bash", {"command": "echo hi && git push --force origin main"}, "approved")
    s.rows.pop()
    s.write()
    tr.agree([])
    scan()
    st = json.dumps(tr.consent()["files"])
    assert "git push" in st and "echo hi" not in st and '"input"' not in st


def test_half_written_line_is_left_for_next_time(env):
    s = Session(env)
    s.say("one")
    p = s.write()
    full = json.dumps({**s.row("user", {"role": "user", "content": "two"}, promptSource="typed", origin={"kind": "human"})})
    with open(p, "ab") as f:
        f.write(full[:40].encode())
    tr.agree([])
    assert kinds(scan()) == [("said", "one")]
    with open(p, "ab") as f:
        f.write((full[40:] + "\n").encode())
    assert kinds(scan()) == [("said", "two")]


def test_damaged_and_unknown_lines_are_counted(env):
    s = Session(env)
    s.say("good one")
    p = s.write()
    with open(p, "ab") as f:
        f.write(b'{"type": "user", "message": {"content": "cut off\n')
        f.write(b"not json at all\n")
        f.write(b'\xff\xfe{"type":"user"}\n')
        f.write(b'{"type":"user","origin":{"kind":"human"},"message":{"content":[}\n')
        f.write(json.dumps({"type": "summary", "summary": "x"}).encode() + b"\n")
    s.say("after")
    s.write(append=True)
    tr.agree([])
    r = scan()
    assert kinds(r) == [("said", "good one"), ("said", "after")] and r.unknown == 4


def test_unknown_format_is_visible(env):
    p = env / "projects" / "x" / "a.jsonl"
    p.parent.mkdir(parents=True)
    p.write_text('{"cwd": "/work/x", "event": "hello"}\n{"cwd": "/work/x", "event": "bye"}\n', encoding="utf-8")
    tr.agree([])
    r = scan()
    assert r.lines == 2 and r.recognised == 0 and r.events == [] and r.files == 1


def test_replaced_file_is_read_again(env):
    s = Session(env, sid="a")
    s.say("old words that are quite long so the file is big")
    s.say("more old words")
    s.write()
    tr.agree([])
    assert len(scan().events) == 2
    s2 = Session(env, sid="a", start=1_800_000_000.0)
    s2.say("new")
    s2.write()
    r = scan()
    assert kinds(r) == [("said", "new")]
    s3 = Session(env, sid="a", start=1_810_000_000.0)
    s3.say("x" * 400)
    s3.write()
    assert kinds(scan())[0][0] == "said"


def test_excluded_project_is_skipped(env):
    a, b = Session(env, cwd="/work/shop", sid="a"), Session(env, cwd="/work/secret", sid="b")
    a.say("keep this")
    b.say("skip this")
    a.write(), b.write()
    tr.agree([ev.project_key("/work/secret")])
    assert kinds(scan()) == [("said", "keep this")]
    assert tr.consent()["excluded"] == [ev.project_key("/work/secret")]


def test_secrets_and_home_paths_never_stored(env):
    s = Session(env, cwd="/home/alice/shop")
    s.say("use key sk-abcdefghijklmnopqrstuvwxyz123456 and open C:\\Users\\bob\\x\\a.txt or /Users/carol/p or /home/dave/q")
    s.call("Bash", {"command": "cat /home/alice/shop/f.txt && git push"}, "rejected", feedback="token=abcdefghijkl12345 in /home/alice/notes")
    s.call("Edit", {"file_path": "/home/alice/other/a.py"}, "approved")
    s.write()
    tr.agree([])
    r = scan()
    blob = json.dumps([e.__dict__ for e in r.events]) + json.dumps(tr.consent()["files"]).replace("-home-alice-shop", "")
    for bad in ("sk-abcdef", "abcdefghijkl12345", "alice", "bob", "carol", "dave"):
        assert bad not in blob, bad
    assert r.events[0].text.count("~") == 3 and "[REDACTED]" in r.events[0].text


def test_long_text_keeps_preference_sentences_in_order(env):
    filler = " ".join(f"The module number {i} is described here in some detail." for i in range(30))
    s = Session(env)
    s.say(f"{filler} Never touch the migrations folder. {filler} Always run the tests first.")
    s.say("Short and sweet. Stays whole.")
    s.say("x" * 1000)
    s.write()
    tr.agree([])
    a, b, c = scan().events
    assert len(a.text) <= ev.MAX_SAID and "Never touch the migrations folder." in a.text and a.text.index("Never") < a.text.index("Always")
    assert b.text == "Short and sweet. Stays whole." and len(c.text) <= ev.MAX_SAID


def test_prompted_by_and_projects(env):
    s = Session(env)
    s.call("Bash", {"command": "git push"}, "approved")
    s.write()
    use = [r for r in json.loads("[" + ",".join(open(s.path(), encoding="utf-8").read().splitlines()) + "]") if r["message"]["content"][0]["type"] == "tool_use"][0]["message"]["content"][0]["id"]
    ev.asked_path().write_text(json.dumps({"id": use, "g": ["g1", "g2"], "t": 1}) + "\n", encoding="utf-8")
    tr.agree([])
    assert scan().events[0].prompted_by == "g1"


def test_projects_merge_by_real_cwd_and_skip_subagent_files(env):
    a = Session(env, cwd="/work/my-shop", sid="a")
    a.say("hi")
    a.write()
    other = Session(env, cwd="/work/my/shop", sid="b")  # same folder name once munged; a different project
    other.say("hi")
    other.write()
    c = Session(env, cwd="/work/my-shop", sid="c", start=1_791_000_000.0)
    c.say("hi")
    p = c.write()
    sub = p.parent / "c" / "subagents" / "agent-1.jsonl"
    sub.parent.mkdir(parents=True)
    sub.write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    ps = tr.projects()
    assert [(x.name, x.files, x.sessions) for x in ps] == [("my-shop", 2, 2), ("shop", 1, 1)] or sorted((x.name, x.files) for x in ps) == [("my-shop", 2), ("shop", 1)]
    assert ps[0].last >= ps[1].last and ps[0].key == ev.project_key(ps[0].cwd)
    tr.agree([])
    assert len(scan().events) == 3


def test_budget_stops_between_chunks_newest_first(env, monkeypatch):
    monkeypatch.setattr(tr, "CHUNK", 2000)
    s = Session(env, sid="a")
    for i in range(60):
        s.say(f"message number {i} with some padding to make the line longer")
    p = s.write()
    old = Session(env, sid="b")
    old.say("old file")
    q = old.write()
    os.utime(q, (1_000_000_000, 1_000_000_000))
    tr.agree([])
    r = scan(budget_s=0.0)
    assert not r.finished
    got = list(r.events)
    for _ in range(100):
        r = scan(budget_s=0.0)
        got += r.events
        if r.finished:
            break
    r = scan()
    got += r.events
    assert r.finished and len({e.id for e in got}) == 61 and p.exists()


def test_60mb_file_is_scanned_in_seconds(env):
    s = Session(env)
    p = s.path()
    p.parent.mkdir(parents=True)
    big = json.dumps({"type": "assistant", "uuid": "u", "cwd": "/work/shop", "message": {"role": "assistant", "content": [{"type": "text", "text": "lorem ipsum " * 3000}]}}) + "\n"
    out = json.dumps({"type": "user", "uuid": "v", "cwd": "/work/shop", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "line of output\n" * 8000}]}}) + "\n"
    mono = json.dumps({"type": "user", "uuid": "w", "cwd": "/work/shop", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": "z" * 3_000_000}]}}) + "\n"
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        size, n = 0, 0
        while size < 60_000_000:
            for line in (big, out, big, mono if n % 40 == 0 else out):
                f.write(line)
                size += len(line)
            n += 1
            if n % 50 == 0:
                s.say(f"never do thing {n}")
                f.write(json.dumps(s.rows.pop()) + "\n")
    tr.agree([])
    t0 = time.perf_counter()
    r = scan()
    dt = time.perf_counter() - t0
    mb = os.path.getsize(p) / 1e6
    print(f"\n{mb:.0f} MB in {dt:.2f}s = {mb / dt:.0f} MB/s")
    assert dt < 8 and len(r.events) == n // 50 and r.unknown == 0


def test_scan_proposes_checks_for_training_runs(env):
    s = Session(env)
    s.call("Bash", {"command": "python train.py --run_name r7"}, output="step=10 loss=3.4 grad_norm=80.1")
    s.say("kill it")
    s.write()
    tr.agree([])
    r = scan()
    assert [c["outcome"] for c in r.checks] == ["Stop run"] and r.checks[0]["run"] == "r7"


def realistic(path):
    """Rewrite a made-up file the way real ones look: compact JSON, `type` after a long `message`, text and thinking before the tool call, one row per block."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        m = r.pop("message")
        if r["type"] == "assistant" and any(b.get("type") == "tool_use" for b in m["content"]):
            pre = [{"type": "thinking", "thinking": "hmm " * 2000}, {"type": "text", "text": "Let me do this. " * 400}]
            for b in m["content"]:
                out.append({"message": {**m, "id": "msg_1", "content": pre + [b]}, "uuid": r["uuid"], **{k: v for k, v in r.items() if k not in ("uuid", "type")}, "type": "assistant"})
            continue
        out.append({"message": m, **{k: v for k, v in r.items() if k != "type"}, "type": r["type"]})
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in out), encoding="utf-8")


def test_real_shapes_keep_tool_names(env):
    s = Session(env)
    s.call("ExitPlanMode", {"plan": "big plan " * 3000}, "approved")
    s.call("ExitPlanMode", {"plan": "big plan " * 3000}, "rejected", feedback="too big")
    s.call("Read", {"file_path": "/work/shop/a.py"}, "approved")
    s.call("AskUserQuestion", {"questions": [{"question": "Which db?", "options": [{"label": "sqlite (Recommended)"}, {"label": "pg"}]}]}, "rejected", feedback="neither")
    p = s.write()
    realistic(p)
    tr.agree([])
    r = scan()
    assert [e.kind for e in r.events] == ["plan_approved", "plan_rejected", "approved", "rejected"]
    assert r.events[1].reason == "too big"
    q = r.events[3]
    assert (q.question, q.options, q.recommended, q.reason) == ("Which db?", ["sqlite", "pg"], "sqlite", "neither")


def test_tool_name_survives_a_scan_boundary_for_actless_tools(env):
    s = Session(env)
    s.call("ExitPlanMode", {"plan": "p"}, "approved")
    result = s.rows.pop()
    p = s.write()
    realistic(p)
    tr.agree([])
    assert scan().events == []
    assert tr.consent()["files"]["projects/-work-shop/s1.jsonl"]["session_state"]["pending"]["toolu_s1_0"]["tool"] == "ExitPlanMode"
    s.rows = [result]
    s.write(append=True)
    assert [e.kind for e in scan().events] == ["plan_approved"]


def test_plan_result_marks_a_plan_without_the_call(env):
    s = Session(env)
    s.call("Whatever", {}, "approved", result={"plan": "x", "shownPlanDigest": "abc"})
    s.rows.pop(0)
    s.write()
    tr.agree([])
    assert [e.kind for e in scan().events] == ["plan_approved"]


def test_shell_prompts_lose_the_user_name_but_packages_stay(env):
    s = Session(env)
    s.say("jo@LAPTOP-AB12 MINGW64 ~/x (main)\n$ git status then install @scope/pkg from git@github.com:org/r.git; see jo@host:~$ ls; mail a@b.com; @property")
    s.write()
    tr.agree([])
    t = scan().events[0].text
    assert "jo@" not in t and "@scope/pkg" in t and "git@github.com:org/r.git" in t and "@property" in t and t.startswith("~ MINGW64 ~/x")


def test_decision_rows_from_peers_and_meta_are_not_the_persons(env):
    """An approval row from a peer, sdk or meta prompt, and a rejection by a classifier, became the engineer's decisions."""
    s = Session(env)
    s.call("Bash", {"command": "git push"}, "approved", origin={"kind": "peer"})
    s.call("Bash", {"command": "git push"}, "approved", promptSource="sdk")
    s.call("Bash", {"command": "git push"}, "approved", isMeta=True)
    s.call("Bash", {"command": "git push"}, "blocked")
    s.call("Bash", {"command": "git push"}, "approved")
    s.say("playbook approve 1 3")
    s.write()
    tr.agree([])
    assert kinds(scan()) == [("approved", "")]


def test_parallel_tool_results_each_get_their_own_event(env):
    """Two tool_results in one row both got id `uuid#0` and the row's verdict, so one decision was lost."""
    s = Session(env)
    s.row("assistant", {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": c}} for i, c in enumerate(("git push", "rm -rf build"), 1)]})
    s.row("user", {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok", "permissionDecision": {"decision": "accept", "source": "user_prompt"}},
                                               {"type": "tool_result", "tool_use_id": "t2", "content": "no", "toolDenialKind": "user-rejected", "permissionDecision": {"decision": "reject", "source": "user_reject"}}]})
    s.write()
    tr.agree([])
    r = scan()
    assert [e.kind for e in r.events] == ["approved", "rejected"] and len({e.id for e in r.events}) == 2


def test_excluded_cwd_row_inside_a_mixed_file_is_skipped_and_the_rest_read(env):
    """A file whose first row was in an excluded project was skipped whole, so later rows of an included project were never read."""
    s = Session(env, cwd="/work/secret")
    s.say("secret remark")
    s.cwd = "/work/shop"
    s.say("shop remark")
    s.write()
    tr.agree([ev.project_key("/work/secret")])
    assert kinds(scan()) == [("said", "shop remark")]


def test_a_scan_started_before_withdraw_cannot_bring_the_offsets_back(env):
    """commit() of a scan read before `withdraw` wrote the saved offsets back, undoing the withdrawal."""
    s = Session(env)
    s.say("always use pytest")
    s.write()
    tr.agree([])
    r = tr.read_new()
    tr.withdraw()
    r.commit()
    assert tr.consent()["files"] == {} and not tr.consent()["agreed"]


def test_leaving_out_a_project_deletes_what_was_read_from_it(env):
    """Excluding a project later only ignored it from then on; its stored events stayed."""
    a, b = Session(env, cwd="/work/shop", sid="a"), Session(env, cwd="/work/secret", sid="b")
    a.say("keep this"), b.say("drop this")
    a.write(), b.write()
    tr.agree([])
    ev.add_events(scan().events)
    tr.agree([ev.project_key("/work/secret")])
    assert [e.text for e in ev.read_events()] == ["keep this"]


def test_short_keeps_the_unless_clause_with_its_rule(env):
    """A long remark kept 'Never push to main.' and dropped 'Unless I say so.', turning a conditional rule into an absolute one."""
    text = "Some filler about the weather and the office plants, nothing to keep here. " * 3 + "Never push to main. Unless I say so. " + "More filler about lunch plans and trains. " * 5
    out = tr.short(text, 80)
    assert "Never push to main. Unless I say so." in out


def test_saved_pending_state_is_redacted_when_loaded(env):
    """Pending calls saved by an older version were reused as they stood, secrets included."""
    p = tr._clean_pending({"t1": {"tool": "Bash", "acts": [{"cmd": "curl --token abcdef123456"}]}, "t2": "junk"})
    assert list(p) == ["t1"] and "abcdef123456" not in str(p)


def test_forgotten_guidance_does_not_come_back_and_its_number_is_not_reused(env):
    """Deleting a rule let the next scan propose it again from the same evidence, and the number was handed out twice."""
    from playbook import coding
    g = ev.Guidance(id="g1", text="never push to main", origin="stated", evidence=["e1"])
    coding.merge([g])
    assert ev.forget(1)
    coding.merge([ev.Guidance(id="g1", text="never push to main", origin="stated", evidence=["e1"]), ev.Guidance(id="g2", text="use black", origin="stated", evidence=["e2"])])
    items = ev.read_guidance()
    assert [(x.n, x.status) for x in items] == [(1, "rejected"), (2, "proposed")] and items[0].text == ""


def test_left_out_projects_are_remembered_after_withdrawing_and_read_once_let_back_in(env):
    s = Session(env)
    s.say("never push to main")
    s.write()
    key = tr.projects()[0].key
    tr.agree([key])
    assert tr.read_new().events == []
    tr.withdraw()
    assert tr.consent()["excluded"] == [key]
    tr.agree([])
    assert [e.kind for e in tr.read_new().events] == ["said"]


def test_excluding_parent_deletes_subfolder_events(env):
    a = Session(env, cwd='/work/shop', sid='a')
    a.say('keep parent')
    a.write()
    b = Session(env, cwd='/work/shop/api', sid='b')
    b.say('drop subfolder')
    b.write()
    tr.agree([])
    ev.add_events(scan().events)
    tr.agree([ev.project_key('/work/shop')])
    assert ev.read_events() == []


def test_projects_lists_every_project_in_mixed_file(env):
    s = Session(env, cwd='/work/shop')
    s.say('shop remark')
    s.cwd = '/work/secret'
    s.say('secret remark')
    s.write()
    assert {p.name for p in tr.projects()} == {'shop', 'secret'}


def test_project_listed_when_cwd_past_head(env):
    p = env / 'projects' / 'x' / 's1.jsonl'
    p.parent.mkdir(parents=True, exist_ok=True)
    row = {'message': {'role': 'user', 'content': 'x' * 300000}, 'uuid': 'u1', 'sessionId': 's1', 'cwd': '/work/shop', 'type': 'user'}
    p.write_text(json.dumps(row) + '\n')
    assert [x.name for x in tr.projects()] == ['shop']


def test_training_check_survives_scan_split(env):
    s = Session(env)
    s.call('Bash', {'command': 'python train.py --run_name r7'}, output='step=10 loss=3.4 grad_norm=80.1')
    s.write()
    tr.agree([])
    scan()
    s.say('kill it')
    s.write(append=True)
    assert [c['outcome'] for c in scan().checks] == ['Stop run']


def test_replaced_file_same_head_is_reread(env):
    s = Session(env, sid='a')
    s.say('A' * 500)
    s.say('old branch decision')
    s.write()
    tr.agree([])
    scan()
    s2 = Session(env, sid='a')
    s2.say('A' * 500)
    s2.say('new branch decision never push')
    s2.say('padding padding padding to pass the old size')
    s2.write()
    assert any(('new branch' in e.text for e in scan().events))


def test_excluding_parent_drops_subfolder_events(env):
    a = Session(env, cwd='/work/shop', sid='a')
    a.say('never push to main')
    a.write()
    b = Session(env, cwd='/work/shop/api', sid='b')
    b.say('never deploy on friday')
    b.write()
    tr.agree([])
    ev.add_events(scan().events)
    tr.agree([ev.project_key('/work/shop')])
    assert ev.read_events() == []


def test_project_found_after_long_first_message(env):
    p = env / 'projects/-work-shop/s9.jsonl'
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({'message': {'role': 'user', 'content': 'x' * 300000}, 'sessionId': 's9', 'cwd': '/work/shop', 'type': 'user'}) + '\n')
    assert [x.name for x in tr.projects()] == ['shop']


def test_rerun_agree_completes_interrupted_drop(env):
    s = Session(env, cwd='/work/secret', sid='s')
    s.say('never deploy on friday')
    s.write()
    tr.agree([])
    ev.add_events(scan().events)
    orig = tr.drop_projects
    tr.drop_projects = lambda keys: (_ for _ in ()).throw(KeyboardInterrupt())
    try:
        tr.agree([ev.project_key('/work/secret')])
    except KeyboardInterrupt:
        pass
    finally:
        tr.drop_projects = orig
    tr.agree([ev.project_key('/work/secret')])
    assert ev.read_events() == []


def test_late_cwd_project_is_listed(env):
    p = env / 'projects' / 'x' / 'a.jsonl'
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({'message': {'role': 'user', 'content': 'x' * 300000}, 'cwd': '/work/shop', 'type': 'user'}) + '\n')
    assert [x.name for x in tr.projects()] == ['shop']


def test_overlong_unterminated_line_counted(env, monkeypatch):
    monkeypatch.setattr(tr, 'MAX_LINE', 1024)
    monkeypatch.setattr(tr, 'CHUNK', 1024)
    p = env / 'projects' / 'x' / 'a.jsonl'
    p.parent.mkdir(parents=True)
    p.write_bytes(b'x' * 200000)
    tr.agree([])
    r = scan()
    assert r.unknown == 1 and tr.consent()['files']['projects/x/a.jsonl']['offset'] == 200000


def test_every_demand_of_a_long_message_reaches_the_reader(env):
    from playbook import coding

    said = "Let us start with the export page.\n" + "- The table has one row for each order and shows the customer.\n" * 8 + "- commit after each step\n- tell me when a phase is finished, not before\n- never push to main"
    s = Session(env)
    s.say(said)
    s.say("ping me once it is deployed")
    s.write()
    tr.agree([])
    coding.scan(False, lambda *_: None)
    assert coding.ev.read_guidance()  # a word pattern found "never push to main" in the long message
    text = "\n".join(r["said"] for r in coding.remarks()[0])
    assert "commit after each step" in text and "when a phase is finished" in text and "ping me once" in text


def test_longer_excerpts_wait_for_a_new_agreement_and_then_replace_the_short_ones(env):
    from playbook import coding

    s = Session(env)
    s.say("The report has a header. " * 20 + "Commit after each step.")
    s.write()
    tr.agree([])
    saved = json.loads(ev.sources_path().read_text(encoding="utf-8"))
    del saved["excerpt"]  # agreed to with v0.3.0b2
    ev.sources_path().write_text(json.dumps(saved), encoding="utf-8")
    coding.scan(False, lambda *_: None)
    assert len(ev.read_events()[0].text) <= 300
    tr.agree([])
    coding.scan(False, lambda *_: None)
    assert len(ev.read_events()) == 1 and len(ev.read_events()[0].text) > 500


def test_the_person_and_the_second_look_see_the_part_of_a_long_message_a_rule_came_from(env):
    from playbook import coding

    s = Session(env)
    s.say("The report has a header and a footer. " * 15 + "Commit after each step. " + "The page has a menu. " * 15)
    s.write()
    tr.agree([])
    coding.scan(False, lambda *_: None)
    g, _ = coding.suggest("Commit after each step.", [ev.read_events()[0].id], True)
    assert "Commit after each step." in g.note
    rows = coding.pattern_checks(True, None, last=True)[0]
    assert any("Commit after each step." in r for x in rows for r in x.get("remarks", []))
