"""Think-aloud: what the person said while deciding, kept beside each decision as evidence.

Everything runs on this machine. The microphone is off unless asked for (`record --audio`), a pause records
silence, and the speech model is downloaded only by an explicit `transcribe --download`.

The words are never a feature. People announce what they are about to do ("I'll stop this one"), so a rule fitted
to their words would predict the action from the action. What the words are for is comparison: a feature the fitted
rule uses that the person never mentions is a candidate for something they act on without saying.

Optional dependencies (requirements-audio.txt): faster-whisper, and sounddevice for the microphone.
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from .files import DataError

RATE = 16000
AUDIO = "audio.wav"
CLOCK = "audio.json"  # where the audio sits on the session's clock
TRANSCRIPT = "transcript.json"
MODEL = "base"  # multilingual; larger is more accurate and slower
TAIL_S = 2.0  # words spoken just after the pause still belong to it
ANCHOR_S = 5.0


class SpeechError(RuntimeError):
    pass


def _need(module: str):
    try:
        return __import__(module)
    except (ImportError, OSError) as exc:  # OSError: the PortAudio library is missing
        raise SpeechError(f"Think-aloud needs {module}: pip install -r requirements-audio.txt ({exc})") from None


class Mic:
    """The microphone, written to `audio.wav` while a session records. `clock` is the recorder's session time."""

    def __init__(self, session_dir: Path, clock: Callable[[], float], device: int | str | None = None, stream_factory=None):
        self.path, self.clock_path = Path(session_dir) / AUDIO, Path(session_dir) / CLOCK
        self.clock = clock
        self.paused = False
        self._blocks: queue.Queue[bytes | None] = queue.Queue()
        self._anchors: list[list[float]] = []  # [seconds of audio, session time]: the sound card's clock drifts
        self._samples = 0
        self._factory = stream_factory or (lambda **kw: _need("sounddevice").RawInputStream(device=device, **kw))
        self._stream = None
        self._writer: threading.Thread | None = None
        self._closing = threading.Lock()  # the recorder and its capture thread may both stop the microphone

    def start(self) -> None:
        try:
            self._stream = self._factory(samplerate=RATE, channels=1, dtype="int16", callback=self._callback)
            self._stream.start()
        except SpeechError:
            raise
        except Exception as exc:
            raise SpeechError(f"Could not open the microphone: {exc}") from None
        self._writer = threading.Thread(target=self._write, name="microphone", daemon=True)
        self._writer.start()

    def _callback(self, data, frames: int, time, status) -> None:
        block = bytes(len(data)) if self.paused else bytes(data)  # paused means not captured, and time stays aligned
        now = self.clock()
        self._samples += frames
        audio_s = self._samples / RATE
        if not self._anchors or audio_s - self._anchors[-1][0] >= ANCHOR_S:
            self._anchors.append([round(audio_s, 3), round(now, 3)])
        self._last = [round(audio_s, 3), round(now, 3)]
        self._blocks.put(block)

    def _write(self) -> None:
        with wave.open(str(self.path), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(RATE)
            while (block := self._blocks.get()) is not None:
                out.writeframes(block)

    def stop(self) -> None:
        with self._closing:
            stream, self._stream = self._stream, None
            if stream is None:
                return
            try:
                try:
                    stream.stop()
                finally:
                    stream.close()
            finally:  # whatever the device does, the file is finished
                self._finish()

    def _finish(self) -> None:
        if self._writer is not None:
            self._blocks.put(None)
            self._writer.join(timeout=30)
            self._writer = None
        anchors = self._anchors + ([self._last] if self._anchors and self._last != self._anchors[-1] else [])
        self.clock_path.write_text(json.dumps({"anchors": anchors}), encoding="utf-8")


def session_time(audio_s: float, anchors: list[list[float]]) -> float:
    """Audio seconds to session seconds, following the anchors (no anchors: the two are the same, as in a video file)."""
    if not anchors:
        return audio_s
    a, s = np.array(anchors).T
    if audio_s <= a[0]:
        return float(s[0] - (a[0] - audio_s))
    if audio_s >= a[-1]:
        return float(s[-1] + (audio_s - a[-1]))
    return float(np.interp(audio_s, a, s))


def extract_audio(video: Path, out: Path) -> bool:
    """The sound track of a video as 16 kHz mono WAV. False if it has none."""
    import imageio_ffmpeg

    run = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(video), "-map", "0:a:0",
                          "-af", "aresample=async=1:first_pts=0",  # keep a late-starting track at its place in the video
                          "-ac", "1", "-ar", str(RATE), str(out)], capture_output=True)
    if run.returncode != 0:
        Path(out).unlink(missing_ok=True)
        return False
    return True


def _samples(wav: Path) -> np.ndarray:
    """The WAV this module writes, as floats. Passing samples keeps faster-whisper's own decoder (PyAV) out of it."""
    try:
        opened = wave.open(str(wav))
    except (EOFError, wave.Error) as exc:
        raise SpeechError(f"{wav.name} cannot be read: {exc!r}") from None
    with opened as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (RATE, 1, 2):
            raise SpeechError(f"{wav.name} must be 16 kHz mono 16-bit.")
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768.0


def transcribe(session_dir: Path, model: str = MODEL, download: bool = False) -> list[dict]:
    """Speech to words on the session's clock, saved as transcript.json. Nothing leaves this machine; the model is
    fetched from Hugging Face only when `download` is true."""
    session_dir = Path(session_dir)
    wav = session_dir / AUDIO
    if not wav.is_file():
        raise SpeechError(f"No {AUDIO} in {session_dir.name}: record with --audio, or import a video that has sound.")
    whisper = _need("faster_whisper")
    try:
        engine = whisper.WhisperModel(model, device="cpu", compute_type="int8", local_files_only=not download)
    except Exception as exc:
        hint = "" if download else " If it is not downloaded yet, add --download (fetches the model once; sends no audio)."
        raise SpeechError(f"Could not load the speech model '{model}': {exc}.{hint}") from None
    segments, info = engine.transcribe(_samples(wav), word_timestamps=True, vad_filter=True)
    clock = session_dir / CLOCK
    anchors = json.loads(clock.read_text(encoding="utf-8"))["anchors"] if clock.is_file() else []
    words = [{"t0": round(session_time(w.start, anchors), 2), "t1": round(session_time(w.end, anchors), 2), "w": w.word.strip()}
             for seg in segments for w in (seg.words or []) if w.word.strip()]
    (session_dir / TRANSCRIPT).write_text(json.dumps({"model": model, "language": info.language, "words": words},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    return words


def align(words: list[dict], decisions: list, tail_s: float = TAIL_S) -> list:
    """Set `said` on each decision (one session's, any order). A word goes to the pause its midpoint falls in;
    failing that, to the latest pause that ended at most `tail_s` before it. Each word is used once."""
    said: dict[int, list[str]] = {}
    for w in words:
        mid = (w["t0"] + w["t1"]) / 2
        inside = [i for i, d in enumerate(decisions) if d.t0 <= mid <= d.t1]
        after = [i for i, d in enumerate(decisions) if d.t1 < mid <= d.t1 + tail_s]
        if inside or after:
            owner = inside[0] if inside else max(after, key=lambda i: decisions[i].t1)
            said.setdefault(owner, []).append(w["w"])
    for i, d in enumerate(decisions):
        d.said = " ".join(said.get(i, []))
    return decisions


def attach(decisions: list, session_dir: Path) -> list:
    """Add the session's transcript, if there is one, to its decisions."""
    path = Path(session_dir) / TRANSCRIPT
    if path.is_file():
        try:
            align(json.loads(path.read_text(encoding="utf-8"))["words"], decisions)
        except (ValueError, KeyError, TypeError) as exc:
            raise DataError(f"{path} cannot be read ({exc!r}). Run `python -m playbook transcribe` again, or delete the file.") from None
    return decisions


def said_against_fit(decisions: list, used: set[str], stated: str = "") -> list[str]:
    """For each feature the fitted rule uses: did the person mention it while deciding, or in their stated rule?"""
    from .pilot import _mentioned

    spoken = [d.said for d in decisions if d.said]
    if not spoken:
        return []
    out = [f"What you said while deciding ({len(spoken)} of {len(decisions)} choices had speech), against the fitted rule.",
           "Words are matched literally: a different wording counts as not mentioned."]
    for f in sorted(used):
        n = sum(_mentioned(f, s) for s in spoken)
        line = f"- The fit uses `{f}`: " + (f"you mentioned it while making {n} choice(s)" if n else "**you never mentioned it while deciding**")
        if stated:
            line += "; it is in your stated rule." if _mentioned(f, stated) else "; it is not in your stated rule."
        else:
            line += "."
        out.append(line)
    return out
