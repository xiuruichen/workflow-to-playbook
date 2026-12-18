"""Think-aloud plumbing: no microphone is opened and no model is loaded."""

import json
import wave

import numpy as np
import pytest

from playbook import elicit, interview, pilot, speech
from playbook.decisions import Decision, add_context, load_decisions, save_decisions
from playbook.recorder import Recorder


def dec(i, t0, outcome="none", said=""):
    return Decision(f"v{i}", t0, t0 + 10, None, {"epoch": 10.0 + i}, outcome, said=said)


def test_words_go_to_the_pause_they_fall_in_and_each_is_used_once():
    rows = [dec(0, 0), dec(1, 11)]
    words = [{"t0": 2, "t1": 3, "w": "flat"}, {"t0": 10.2, "t1": 10.6, "w": "stop"}, {"t0": 11.2, "t1": 11.4, "w": "next"},
             {"t0": 40, "t1": 41, "w": "lunch"}]
    speech.align(words, rows)
    assert [d.said for d in rows] == ["flat stop", "next"]


def test_speech_is_never_a_feature_and_survives_the_log(tmp_path):
    rows = add_context([dec(0, 0, said="I will stop this"), dec(1, 30, said="leave it")])
    assert all(set(d.features) <= {"epoch", "changed_epoch", "delta_epoch"} for d in rows)
    save_decisions(rows, tmp_path / "d.jsonl")
    assert load_decisions(tmp_path / "d.jsonl")[0].said == "I will stop this"


def test_a_feature_the_person_never_mentions_is_marked():
    lines = speech.said_against_fit([dec(0, 0, said="the epoch is late")], {"epoch", "chart_plateau_len"}, "I watch the epoch")
    text = "\n".join(lines)
    assert "`chart_plateau_len`: **you never mentioned it while deciding**; it is not in your stated rule." in text
    assert "`epoch`: you mentioned it while making 1 choice(s); it is in your stated rule." in text
    assert speech.said_against_fit([dec(0, 0)], {"epoch"}) == []


class FakeStream:
    def __init__(self, callback, **kw):
        self.callback = callback

    def start(self):
        pass

    stop = close = start


def test_microphone_writes_silence_while_paused_and_keeps_time(tmp_path):
    now = [0.0]
    streams = []
    mic = speech.Mic(tmp_path, clock=lambda: now[0], stream_factory=lambda **kw: streams.append(FakeStream(**kw)) or streams[0])
    mic.start()
    for second in range(1, 13):
        now[0] = second * 1.01  # a sound card 1% slow against the session clock
        mic.paused = second == 2
        streams[0].callback(b"\x01\x00" * speech.RATE, speech.RATE, None, None)
    mic.stop()
    with wave.open(str(tmp_path / speech.AUDIO)) as w:
        assert w.getnframes() == 12 * speech.RATE
        w.setpos(speech.RATE)
        assert set(w.readframes(speech.RATE)) == {0}
    anchors = json.loads((tmp_path / speech.CLOCK).read_text())["anchors"]
    assert abs(speech.session_time(12.0, anchors) - 12.12) < 0.02
    assert speech.session_time(3.0, []) == 3.0


def test_the_sound_of_a_video_is_extracted_and_a_silent_one_gives_nothing(tmp_path):
    import subprocess

    import imageio_ffmpeg

    exe = imageio_ffmpeg.get_ffmpeg_exe()
    video = ["-f", "lavfi", "-i", "color=c=black:s=64x64:d=1"]
    subprocess.run([exe, "-loglevel", "error", *video, "-f", "lavfi", "-i", "sine=d=1", "-shortest", str(tmp_path / "a.mp4")], check=True)
    subprocess.run([exe, "-loglevel", "error", *video, str(tmp_path / "s.mp4")], check=True)
    assert speech.extract_audio(tmp_path / "a.mp4", tmp_path / "a.wav") and (tmp_path / "a.wav").stat().st_size > 20000
    assert not speech.extract_audio(tmp_path / "s.mp4", tmp_path / "s.wav") and not (tmp_path / "s.wav").exists()


def test_a_failing_device_still_closes_the_file(tmp_path):
    class Broken(FakeStream):
        closed = False

        def stop(self):
            raise OSError("unplugged")

        def close(self):
            Broken.closed = True

    mic = speech.Mic(tmp_path, clock=lambda: 1.0, stream_factory=lambda **kw: Broken(**kw))
    mic.start()
    with pytest.raises(OSError):
        mic.stop()
    assert Broken.closed and mic._writer is None and (tmp_path / speech.CLOCK).exists()
    mic.stop()  # a second stop does nothing


def test_recorded_words_are_not_in_the_text_meant_for_a_model():
    q = elicit.Question(dec(0, 0, "stop", said="private remark"), "none", [], [])
    assert "private remark" in q.text() and "private remark" not in interview.make_question(q, None, "template")[0]


def test_a_late_sound_track_keeps_its_place(tmp_path):
    import subprocess

    import imageio_ffmpeg

    exe = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([exe, "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=4", "-itsoffset", "2", "-f", "lavfi",
                    "-i", "sine=d=1", str(tmp_path / "late.mp4")], check=True)
    assert speech.extract_audio(tmp_path / "late.mp4", tmp_path / "late.wav")
    x = speech._samples(tmp_path / "late.wav")
    assert abs(np.flatnonzero(np.abs(x) > 0.02)[0] / speech.RATE - 2.0) < 0.1


def test_a_broken_wav_is_a_clear_error(tmp_path):
    (tmp_path / "x.wav").write_bytes(b"junk")
    with pytest.raises(speech.SpeechError):
        speech._samples(tmp_path / "x.wav")


def test_a_label_the_ocr_glued_together_still_counts_as_mentioned():
    assert pilot._mentioned("changed_batchsize", "I wait after changing the batch size")
    assert not pilot._mentioned("changed_batchsize", "I watch the epoch")


@pytest.fixture
def fake_mic(monkeypatch):
    mics = []
    real = speech.Mic

    def make(session_dir, clock):
        mics.append(real(session_dir, clock, stream_factory=lambda **kw: FakeStream(**kw)))
        return mics[-1]

    monkeypatch.setattr(speech, "Mic", make)
    return mics


def recorder_with_audio(settings, monkeypatch):
    rec = Recorder(settings.model_copy(update={"capture_audio": True, "capture_ui_elements": False}))
    monkeypatch.setattr(rec, "_start_listeners", lambda: None)
    monkeypatch.setattr(rec, "_run_capture", lambda: rec._stop.wait(10))
    return rec


def test_a_failed_start_turns_the_microphone_off(settings, monkeypatch, fake_mic):
    rec = recorder_with_audio(settings, monkeypatch)

    def boom():
        raise RuntimeError("no hooks")

    monkeypatch.setattr(rec, "_start_listeners", boom)
    with pytest.raises(RuntimeError):
        rec.start()
    assert fake_mic[0]._stream is None and fake_mic[0]._writer is None


def test_the_stop_hotkey_turns_the_microphone_off_before_stop_is_called(settings, monkeypatch, fake_mic):
    rec = recorder_with_audio(settings, monkeypatch)
    rec.start()
    rec.toggle_pause()
    assert fake_mic[0].paused
    rec.request_stop()
    rec._thread.join(timeout=10)
    assert fake_mic[0]._stream is None
    rec.stop()
