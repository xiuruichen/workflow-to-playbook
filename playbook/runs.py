"""Proposes checks from training runs seen in a coding session: metrics on screen, then the person says what to do about the run. Standard library only.

A check is proposed only when (1) a tool result or message showed at least two named training metrics, one of them a real signal (not just step, epoch or lr),
and (2) the person's very next message, or the words they typed when rejecting a call, say in a few plain phrases to stop, restart, lower the learning rate,
or leave the run alone. The outcome comes from the person's words alone; anything unclear gives no check. Missing a check costs little, a wrong one costs trust.
"""

from __future__ import annotations

import hashlib
import re

from .base import StoreError
from .events import project_name
from .security import redact
from .store import make_check

HINTS = (b"loss", b"epoch", b"grad_norm", b"accuracy", b"throughput", b"gpu_util")  # a line without any of these cannot show training metrics
SIGNALS = {"loss": "loss", "train_loss": "loss", "training_loss": "loss", "val_loss": "val_loss", "valid_loss": "val_loss", "eval_loss": "val_loss", "grad_norm": "grad_norm",
           "gradnorm": "grad_norm", "gnorm": "grad_norm", "spikes": "spikes", "accuracy": "accuracy", "acc": "accuracy", "val_acc": "val_accuracy", "val_accuracy": "val_accuracy",
           "gpu_util": "gpu_util", "gpu_utilization": "gpu_util", "throughput": "throughput", "perplexity": "perplexity", "ppl": "perplexity"}
COUNTERS = {"step": "step", "global_step": "step", "epoch": "epoch", "lr": "lr", "learning_rate": "lr"}
NAMES = {**SIGNALS, **COUNTERS}
VALUE = re.compile(r"(?<![\w.])[\"']?(" + "|".join(sorted(NAMES, key=len, reverse=True)) + r")[\"']?\s*[=:]\s*[\"']?(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(?![\w.])", re.I)
RUN_NAME = re.compile(r"(?:--?(?:run|exp(?:eriment)?)[_-]?name[ =]|\brun_name\s*[=:]\s*|\bRun name:\s*)[\"']?([A-Za-z0-9][\w.-]{1,40})", re.I)
WINDOW_S, WINDOW_ROWS, MAX_WORDS = 3600, 60, 300
NOT = r"(?<!don't )(?<!do not )(?<!never )(?<!not )(?<!no need to )(?<!dont )(?<!without )(?<!shouldn't )"
STOP = re.compile(NOT + r"\b(?:stop|kill|cancel|abort|halt|terminate)\s+(?:(?:the|this|that|it)\s+)?(?:(?:current|whole|entire|training)\s+)?(?:run|runs|training|job|experiment|it|this|that|them|everything)\b", re.I)
RESTART = re.compile(NOT + r"\b(?:restart|relaunch|re-?run|start\s+(?:it\s+)?over|start\s+(?:it\s+)?again|run\s+it\s+again)\s*(?:(?:the|this)\s+)?(?:training|run|job|experiment|it|from|with|again|over)?\b", re.I)
LOWER = re.compile(r"\b(?:lower|reduce|decrease|drop|halve|cut|decay)\b[^.!?\n]{0,25}\b(?:lr|learning[ -]?rate)\b|\b(?:lr|learning[ -]?rate)\b[^.!?\n]{0,20}\b(?:too (?:high|big|large)|lower|smaller|halve)\b", re.I)
LEAVE = re.compile(r"\b(?:keep (?:it |this |the (?:run|training) )?(?:running|going|training)|let it (?:run|go|keep (?:running|going))|leave it(?: alone| running| be| going)?|carry on|"
                   r"(?:don't|do not|no need to|never) (?:stop|kill|touch|restart|interrupt) (?:it|the run|the training|this))\b", re.I)
NOUN = re.compile(r"\b(?:tests?|build|lint|linter|server|migration|script|container|docker|npm|port|app)\b", re.I)


def readouts(text: str) -> dict:
    """{metric: latest value} when the text shows at least two named training metrics, at least one of them a signal; else {}."""
    out: dict = {}
    for m in VALUE.finditer(text[:200000]):
        try:
            out[NAMES[m.group(1).lower()]] = float(m.group(2))
        except (ValueError, KeyError):
            continue
    return dict(list(out.items())[:12]) if len(out) >= 2 and any(k in SIGNALS.values() for k in out) else {}


def outcome(words: str) -> str:
    """What the person said to do: 'Stop run', 'Restart run', 'Lower learning rate', 'nothing', or '' when it is not one clear thing."""
    text = words.replace("’", "'")
    if len(text) > MAX_WORDS:
        return ""
    found = []
    if STOP.search(text):
        found.append("Stop run")
    if RESTART.search(text) and not NOUN.search(text):
        found.append("Restart run")
    if LOWER.search(text):
        found.append("Lower learning rate")
    if LEAVE.search(text):
        found.append("nothing")
    if "Stop run" in found and "nothing" in found:
        found.remove("Stop run")  # "don't stop" is caught by the pattern itself; both present means the sentence is not clear
        return ""
    return found[0] if len(found) == 1 else ""


def _text(content) -> str:
    if isinstance(content, list):
        content = "\n".join(str(b.get("text", "")) if b.get("type") == "text" else _text(b.get("content")) if b.get("type") == "tool_result" else "" for b in content if isinstance(b, dict))
    return content if isinstance(content, str) else ""


def _clean(text: str) -> str:
    for pat in (r"<pasted_content\b[^>]*>.*?(?:</pasted_content>|$)", r"<system-reminder>.*?(?:</system-reminder>|$)", r"```.*?(?:```|$)"):
        text = re.sub(pat, " ", text, flags=re.S)
    return "\n".join(x for x in text.splitlines() if not x.lstrip().startswith(">")).strip()


class Proposer:
    """Feed session rows in order (the Claude Code shape); `feed` returns the checks a row completes."""

    def __init__(self):
        self.shown: dict = {}
        self.rows = 0
        self.t = 0.0
        self.run = ""

    def feed(self, row: dict) -> list[dict]:
        if not isinstance(row, dict) or row.get("isSidechain") or row.get("type") not in ("user", "assistant"):
            return []
        msg = row.get("message") if isinstance(row.get("message"), dict) else {}
        content = msg.get("content")
        t = _stamp(row)
        if row["type"] == "assistant":
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and isinstance(b.get("input"), dict):
                    self._note(str(b["input"].get("command") or ""))
            self._see(_text(content), t)
            return []
        said, via = self._person(row, content)
        if said is None:
            self._note(_text(content))
            self._see(_text(content) + "\n" + str((row.get("toolUseResult") or {}).get("stdout", "") if isinstance(row.get("toolUseResult"), dict) else ""), t)
            return []
        shown, expired = self.shown, not self.shown or self.rows > WINDOW_ROWS or (t and self.t and t - self.t > WINDOW_S)
        self.shown, self.rows = {}, 0
        self._see(said, t)  # what the person pasted counts for the message after this one
        did = "" if expired else outcome(said)
        if not did:
            return []
        run = self.run or f"{project_name(str(row.get('cwd') or '')) or 'project'}-{str(row.get('sessionId') or '')[:8]}"
        run = re.sub(r"[^\w.-]+", "-", run).strip("-")[:60] or "run"
        try:
            return [make_check(run, shown, did, why=said[:MAX_WORDS], source="agent-reported", confirmed=False, at=t or None,
                               id=hashlib.sha1(f"{row.get('sessionId')}|{row.get('uuid')}|{run}".encode()).hexdigest()[:12])]
        except StoreError:
            return []

    def _person(self, row: dict, content) -> tuple[str | None, str]:
        """The person's words in this row (None when the row is not the person speaking)."""
        if row.get("toolDenialKind") == "user-rejected":
            return redact(str(row.get("userFeedback") or "")).strip(), "rejected"
        origin = row.get("origin")
        if row.get("isMeta") or row.get("isCompactSummary") or not isinstance(origin, dict) or origin.get("kind") != "human" or row.get("promptSource", "typed") not in ("typed", "queued"):
            return None, ""
        text = _clean(_text(content))
        return (None, "") if not text or text.startswith(("<", "/", "!", "[Request interrupted")) else (redact(text), "typed")

    def _note(self, text: str) -> None:
        m = RUN_NAME.search(text[:20000])
        if m:
            self.run = m.group(1)

    def _see(self, text: str, t: float) -> None:
        self.rows += 1
        found = readouts(text) if text else {}
        if found:
            self.shown, self.rows, self.t = found, 0, t


def _stamp(row: dict) -> float:
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(row.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return 0.0


def propose(rows) -> list[dict]:
    """Check records (unconfirmed, source agent-reported) for the training runs in these session rows."""
    p, out = Proposer(), []
    for r in rows:
        out += p.feed(r)
    return out
