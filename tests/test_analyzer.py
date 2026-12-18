import json

import pytest

from playbook.analyzer import Analyzer, AnalysisError, assign_events, build_windows, parse_json
from playbook.models import Event, Keyframe, Playbook
from tests.conftest import FakeClient

PASS1 = {
    "window_context": "User searches and opens a result",
    "steps": [
        {"action": "click", "description": "Click Search", "start_image": 2, "end_image": 3, "confidence": 0.95,
         "evidence": "ring on Search button"},
        {"action": "shortcut", "description": "Press Ctrl+L", "start_image": 1, "end_image": 2, "confidence": 0.9,
         "evidence": "address bar focused"},
        {"action": "read", "description": "Read the population figure", "start_image": 3, "end_image": 4,
         "confidence": 0.6, "evidence": "article open", "uncertainty_reason": "text is small"},
    ],
}
PASS2 = {
    "title": "Look up a city population",
    "goal": "Find the population and record it",
    "steps": [
        {"title": "Focus the address bar", "source_ids": ["c2"], "confidence": 0.9},
        {"title": "Click Search", "source_ids": ["c1"], "confidence": 0.95},
    ],
    "inputs": [{"name": "city", "example": "Springfield"}],
    "open_questions": ["Why this source?"],
}


def run(settings, session, pass1=(PASS1,), pass2=(PASS2,)):
    client = FakeClient(pass1, pass2)
    pb = Analyzer(settings, client=client).analyze(session)
    return pb, client


def test_parse_json_tolerates_fences_and_prose():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Sure! {"a": 2} hope that helps') == {"a": 2}
    assert parse_json('[{"description": "x"}]') == {"steps": [{"description": "x"}]}


def test_windows_share_boundary_and_assign_each_event_once():
    kfs = [Keyframe(id=i, t=float(i), path="", trigger="change") for i in range(10)]
    wins = build_windows(kfs, 4)
    assert [w[0].id for w in wins] == [0, 3, 6]
    assert all(wins[i][-1].id == wins[i + 1][0].id for i in range(len(wins) - 1))
    events = [Event(t=t, kind="click", x=0, y=0) for t in (0.5, 3.0, 3.5, 9.5)]
    seen = []
    for n, w in enumerate(wins):
        for per_img in assign_events(w, events, n == len(wins) - 1):
            seen += [gi for gi, _ in per_img]
    assert sorted(seen) == [0, 1, 2, 3]


def test_full_pipeline_calibrates_merges_and_flags(settings, make_session):
    session = make_session()
    pb, client = run(settings, session)
    assert len(client.requests) == 2  # one window + consolidation
    assert pb.title == "Look up a city population"
    assert [s.title for s in pb.steps][:2] == ["Focus the address bar", "Click Search"]
    by_src = {s.source_ids[0]: s for s in pb.steps}
    # shortcut had no supporting input event -> 0.90 - 0.15; pass 2 can't raise a single-source step
    assert by_src["c2"].confidence == pytest.approx(0.75)
    assert any("No mouse/keyboard event" in n for n in by_src["c2"].calibration_notes)
    assert by_src["c1"].confidence == pytest.approx(0.95)
    # c3 was not placed by pass 2: kept as its own (flagged) step
    assert by_src["c3"].needs_review and by_src["c3"].confidence == pytest.approx(0.6)
    assert [s.index for s in pb.review_steps] == [by_src["c3"].index]
    assert (session / "analysis.json").exists()
    assert Playbook.load(session).steps[0].title == pb.steps[0].title


def test_cache_avoids_repeat_calls(settings, make_session):
    session = make_session()
    run(settings, session)
    _, client = run(settings, session)
    assert client.requests == []


def test_invalid_json_is_repaired_and_penalised(settings, make_session):
    pb, client = run(settings, make_session(), pass1=("not json at all", PASS1))
    assert len(client.requests) == 3
    click = next(s for s in pb.steps if s.source_ids == ["c1"])
    assert click.confidence == pytest.approx(0.85)
    assert any("repair" in n for n in click.calibration_notes)


def test_imported_video_gets_no_event_penalty(settings, make_session):
    pb, _ = run(settings, make_session(source="import"))
    click = next(s for s in pb.steps if s.source_ids == ["c1"])
    assert click.confidence == pytest.approx(0.80)
    assert any("Imported video" in n for n in click.calibration_notes)
    assert any("imported video" in n.lower() for n in pb.notes)


def test_consolidation_failure_falls_back_to_raw_steps(settings, make_session):
    pb, _ = run(settings, make_session(), pass2=("garbage", "still garbage"))
    assert len(pb.steps) == 3
    assert any("Consolidation pass failed" in n for n in pb.notes)


def test_merged_steps_may_rise_slightly_above_weakest(settings, make_session):
    merged = dict(PASS2, steps=[{"title": "Search", "source_ids": ["c1", "c2"], "confidence": 0.95}])
    pb, _ = run(settings, make_session(), pass2=(merged,))
    step = next(s for s in pb.steps if s.source_ids == ["c1", "c2"])
    assert step.confidence == pytest.approx(0.85)  # weakest (0.75) + 0.10 leeway
    assert step.t_start == 0.0 and step.keyframe_after.endswith("0002.jpg")


def test_cloud_needs_explicit_opt_in_and_a_key(settings, make_session):
    settings.provider = "gemini"
    with pytest.raises(AnalysisError, match="ALLOW_CLOUD"):
        Analyzer(settings).analyze(make_session())
    settings.allow_cloud, settings.gemini_api_key = True, ""
    with pytest.raises(AnalysisError, match="GEMINI_API_KEY"):
        Analyzer(settings).analyze(make_session())


def test_unreachable_local_model_server_is_a_clear_error(settings, make_session):
    settings.local_base_url = "http://127.0.0.1:9/v1"  # nothing listens on the discard port
    settings.local_timeout_s = 5
    with pytest.raises(AnalysisError, match="local model server"):
        Analyzer(settings).analyze(make_session())


def test_images_and_events_are_sent(settings, make_session):
    _, client = run(settings, make_session())
    parts = client.requests[0]["messages"][1]["content"]
    # 4 keyframes + 1 zoomed crop around the click (local models get crops to read small labels)
    assert sum(p["type"] == "image_url" for p in parts) == 5
    assert any(p["type"] == "text" and p["text"].startswith("Zoom on event #1") for p in parts)
    assert client.requests[0]["response_format"]["type"] == "json_schema"  # structured output for local models
    text = json.dumps(parts)
    assert "click at (100,100)" in text and "typed" in text and "hello" in text



def test_low_power_skips_zoom_crops(settings, make_session):
    settings.low_power = True  # every image costs ~1 min of CPU there; OCR covers the clicked label
    _, client = run(settings, make_session())
    parts = client.requests[0]["messages"][1]["content"]
    assert sum(p["type"] == "image_url" for p in parts) == 4
    assert not any(p["type"] == "text" and p["text"].startswith("Zoom on") for p in parts)

def test_review_note_flags_a_confident_step(settings, make_session):
    noted = dict(PASS2, steps=[{"title": "Click Search", "source_ids": ["c1"], "confidence": 0.95,
                                "review_note": "Searched for 315,613 but the page shows 315,663"}])
    pb, _ = run(settings, make_session(), pass2=(noted,))
    step = next(s for s in pb.steps if s.source_ids == ["c1"])
    assert step.confidence > settings.confidence_threshold
    assert step.needs_review and "315,663" in step.review_note


def test_image_numbers_in_model_text_become_timestamps(settings, make_session):
    p1 = {"steps": [{"action": "click", "description": "Click Search", "start_image": 2, "end_image": 3,
                     "confidence": 0.9, "evidence": "Image 2 shows the button; images 3 confirms"}]}
    pb, _ = run(settings, make_session(), pass1=(p1,), pass2=("bad", "bad"))
    assert pb.steps[0].evidence == "[00:00:02] shows the button; [00:00:04] confirms"


def test_consistency_check_flags_cross_segment_typo(settings, make_session):
    events = [Event(t=2.0, kind="click", x=100, y=100), Event(t=4.0, kind="type", text="315,613")]
    p1 = {"steps": [
        {"action": "read", "description": "Read the population", "value": "Population: 315,663", "start_image": 1, "end_image": 2, "confidence": 0.9},
        {"action": "type", "description": "Type the population", "value": "315,613", "start_image": 3, "end_image": 4, "confidence": 0.95},
    ]}
    pb, _ = run(settings, make_session(events=events), pass1=(p1,), pass2=("bad", "bad"))
    typed_step = next(s for s in pb.steps if s.action == "type")
    assert typed_step.needs_review and "315,663" in typed_step.review_note
    assert not next(s for s in pb.steps if s.action == "read").needs_review


def test_low_power_consolidation_is_lean_and_text_only(settings, make_session):
    settings.low_power = True  # the long consolidation reply was most of the wait on a laptop CPU
    lean = {"title": "Look up a city population", "steps": [
        {"id": "c1", "title": "Click Search"}, {"id": "c2", "title": "Focus the address bar"},
        {"id": "c3", "title": "Read it again", "keep": False}]}
    pb, client = run(settings, make_session(), pass2=(lean,))
    req = client.requests[-1]
    step_schema = req["response_format"]["json_schema"]["schema"]["properties"]["steps"]["items"]
    assert set(step_schema["properties"]) == {"id", "title", "keep"}
    assert not any(p["type"] == "image_url" for p in req["messages"][1]["content"])
    assert [s.title for s in pb.steps] == ["Focus the address bar", "Click Search"]  # c3 dropped, never merged
    by_title = {s.title: s for s in pb.steps}
    assert by_title["Click Search"].action == "click"  # filled from the source candidate
    assert by_title["Click Search"].confidence <= 0.95  # pass-1 confidence; the model can't raise it


def test_low_power_keeps_full_consolidation_for_cloud_models(settings, make_session):
    settings.low_power, settings.provider, settings.allow_cloud = True, "gemini", True  # the lean reply is a CPU shortcut
    pb, client = run(settings, make_session())
    req = client.requests[-1]
    assert sum(p["type"] == "image_url" for p in req["messages"][1]["content"]) == 2
    assert pb.title == PASS2["title"] and [s.source_ids for s in pb.steps] == [["c2"], ["c1"], ["c3"]]


def test_consolidation_that_overflows_the_context_retries_text_only(settings, make_session):
    """Live finding: on a small context window the steps plus two screenshots were 58 tokens too many."""
    import httpx2
    import openai

    lean = {"title": "Look up a city population", "steps": [
        {"id": "c1", "title": "Click Search"}, {"id": "c2", "title": "Focus the address bar"}, {"id": "c3", "title": "Read it"}]}
    client = FakeClient((PASS1,), (lean,))
    real = client.chat.completions.create

    def create(**kw):
        content = kw["messages"][-1]["content"]
        if isinstance(content, list) and content[0]["text"].startswith("Recording length") and len(content) > 1:
            # A real response: openai 3.63+ reads response.request.headers, .history and .next_request when it builds the error.
            resp = httpx2.Response(400, request=httpx2.Request("POST", "http://localhost:8080/v1/chat/completions"))
            raise openai.BadRequestError("request (8250 tokens) exceeds the available context size (8192 tokens)", response=resp, body=None)
        return real(**kw)

    client.chat.completions.create = create
    pb = Analyzer(settings, client=client).analyze(make_session())
    assert not any("Consolidation pass failed" in n for n in pb.notes)
    assert [s.title for s in pb.steps] == ["Focus the address bar", "Click Search", "Read it"]
