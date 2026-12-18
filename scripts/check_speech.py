"""Think-aloud plumbing check (amendment 12): synthetic Windows speech, the real speech model, alignment to decisions.

    python scripts/check_speech.py            # Windows; add --download the first time
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playbook import speech  # noqa: E402
from playbook.decisions import Decision  # noqa: E402

SENTENCES = [("The loss curve has gone completely flat.", "flat"), ("This batch size was just changed.", "batch"),
             ("The temperature looks too high.", "temperature"), ("I will stop this run now.", "stop"),
             ("There is a strange spike in the middle.", "spike"), ("Let me leave it alone and wait.", "wait")]
OUT = Path(__file__).resolve().parents[1] / "docs" / "results" / "chart_cues" / "speech_check.json"


def say(text: str, path: Path) -> bytes:
    script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono'); "
              f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak('{text}'); $s.Dispose()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
    with wave.open(str(path)) as w:
        return w.readframes(w.getnframes())


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        track = bytearray(2 * speech.RATE * 14 * len(SENTENCES))
        for i, (sentence, _) in enumerate(SENTENCES):
            sound = say(sentence, d / f"{i}.wav")
            at = 2 * speech.RATE * (14 * i + 3)
            track[at:at + len(sound)] = sound
        with wave.open(str(d / speech.AUDIO), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(speech.RATE)
            w.writeframes(bytes(track))
        words = speech.transcribe(d, download="--download" in sys.argv)
    rows = speech.align(words, [Decision("s", 14.0 * i, 14.0 * i + 12.0, None, {}, "none") for i in range(len(SENTENCES))])
    heard = [r.said.lower() for r in rows]
    right = [key in heard[i] and not any(key in h for j, h in enumerate(heard) if j != i) for i, (_, key) in enumerate(SENTENCES)]
    result = {"model": speech.MODEL, "windows_right": sum(right), "of": len(SENTENCES), "met": sum(right) >= 5, "heard": heard}
    OUT.write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
