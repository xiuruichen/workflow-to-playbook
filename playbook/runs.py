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

HINTS = (b"loss", b"epoch", b"grad_norm", b"accuracy", b"throughput", b"gpu_util", b"reward", b"mAP", b"perplexity", b"psnr")  # a line without any of these cannot show training metrics
SIGNAL = re.compile(r"^(?:[a-z0-9]+_)*(?:loss|reward|accuracy|acc|ppl|perplexity|psnr|ssim|dice|iou|miou|map\d*(?:_\d+)?|f1|auc|entropy|success(?:_rate)?|kl|grad_?norm|gnorm|throughput|gpu_util\w*|spikes|return)$")
COUNTER = {"step": "step", "global_step": "step", "timestep": "step", "iter": "step", "epoch": "epoch", "lr": "lr", "learning_rate": "lr"}
STRICT = {"acc", "f1", "auc", "kl", "return", "spikes", "map"}  # words that are common outside training: only `name=1.2`, `name: 1.2`, `name | 1.2`
TOKEN = r"[A-Za-z][A-Za-z0-9_/.-]{0,40}"
SEP = r"(?P<sep>\s*[=:|]\s*|\s+(?:(?:is|was|at|of|to|fell|rose|from|jumped|dropped|climbed|reached|now|about|around)\s+){0,3}|\s*)"
VALUE = re.compile(r"(?<![\w.])[\"']?(?P<name>" + TOKEN + r")[\"']?" + SEP + r"[\"']?(?P<num>-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|nan|inf|null|NaN|Inf)(?![\w.])", re.I)
PROSE = re.compile(r"\b(loss|reward|accuracy|perplexity)\b[^\n\d=:|]{0,40}?(?<![\w.])(-?\d+\.\d+)\b", re.I)
RUN_NAME = re.compile(r"(?:--?(?:run|exp(?:eriment)?)[_-]?name[ =]|\brun_name\s*[=:]\s*|\bRun name:\s*)[\"']?([A-Za-z0-9][\w.-]{1,40})", re.I)
WINDOW_S, WINDOW_ROWS, MAX_WORDS = 3600, 60, 300
GAP = r"(?=\s*(?:$|[.,;:!?)\u2014-]|\b(?:now|right|immediately|please|then|before|since|because|so|asap|again|from|with|at|to|first|too|already|for|until|as|once|completely|entirely|and\s+(?:restart|rerun|start))\b))"
THE = r"(?:(?:the|this|that|my|our|current|whole|entire|same|whole)\s+)*"
RUNWORD = r"(?:(?:training|training\s+run|run|job|experiment|session)|it|this|that|them|this\s+one|that\s+one|everything)"
NOT = r"(?<!don't )(?<!do not )(?<!never )(?<!not )(?<!need to )(?<!dont )(?<!without )(?<!shouldn't )(?<!no )"
STOP = re.compile(NOT + r"\b(?:stop|kill|cancel|abort|halt|terminate|shut\s+down|interrupt|end)\s+" + THE + RUNWORD + r"\b" + GAP + r"|" + NOT + r"\b(?:stop|kill|abort|halt)\s*(?:$|[.!,]|now\b|immediately\b)", re.I)
RESTART = re.compile(NOT + r"\b(?:restart|relaunch|re-?run|re-?train|start\s+over|start\s+again|run\s+it\s+again)\b(?:\s+" + THE + RUNWORD + r"\b" + GAP + r"|\s+(?:from|with|using|over|again|fresh)\b|\s*(?:$|[.!,]))", re.I)
LOWER = re.compile(r"\b(?:lower|reduce|decrease|halve|cut)\b\s+(?:the\s+|your\s+|its\s+)?(?:lr|learning[ -]?rate)\b", re.I)
CHANGE = re.compile(r"\b(?:change|switch|increase|raise|add|swap|use|bump|set|also|and (?:stop|restart|kill|lower\b.*\band))\b|\bbut\b", re.I)
KEEP = r"(?:running|right there|where it is|going|training|alone|be|as is|as it is|untouched|to (?:finish|complete|run|cook|continue)|for now|until|till|its course|that way|there|continue|finish|run|go|cook)"
LEAVE = re.compile(NOT + r"\b(?:leave|let|keep)\s+" + THE + r"(?:it|this|that|them|one|run|job|training|experiment|this\s+one|that\s+one)\s+(?:run\s+|one\s+)?(?:" + KEEP + r"\b|keep\s+" + KEEP + r"\b)"
                   r"|\bleave\s+" + THE + r"(?:it|this|this\s+one|that\s+one|run|training|the\s+run)\s*(?=$|[.,;!?\u2014-])"
                   r"|\b(?:keep\s+going|carry\s+on|keep\s+training)\s*(?=$|[.,;!?\u2014-])|\bkeep\s+it\s+(?:running|going|training)\b|\blet\s+it\s+(?:run|go|cook|continue|finish)\b"
                   r"|\b(?:don't|do not|no need to|never)\s+(?:stop|kill|touch|restart|interrupt)\s+(?:it|the\s+run|the\s+training|this)\b", re.I)
NEGATED = re.compile(r"(?:n't|\bnot|\bnever|\bno need|\bwithout|\bdont|\bavoid)\b[^.,;!?]*$", re.I)  # "don't ever stop it", "no need to restart": the words before the verb take it back
ASK = re.compile(r"\?|\b(?:if|unless|in case|whenever|once|when|should|could|would|can you|why|what|how)\b", re.I)


def _table(text: str) -> dict:
    """`step | loss | grad_norm` then rows of numbers: the last row, by column."""
    out: dict = {}
    lines = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in text.splitlines() if ln.count("|") >= 1]
    heads: dict[int, list[str]] = {}  # the newest header line for each number of columns, so that a long log is read once
    for row in lines:
        if all(re.fullmatch(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|nan|inf", c, re.I) for c in row):
            out.update({n: _num(c) for n, c in zip(heads.get(len(row), []), row) if n})
            continue
        names = [_name(c) for c in row]
        if sum(1 for n in names if n) >= 2:
            heads[len(row)] = names
    return out


def _name(token: str) -> str:
    """The stored name of a metric word, or '' when it is not one."""
    low = re.sub(r"[^a-z0-9]+", "_", token.lower()).strip("_")
    return COUNTER.get(low) and low or (low if SIGNAL.match(low) else "")


def _num(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return float("nan")


def readouts(text: str) -> dict:
    """{metric: latest value} when the text shows at least two named training metrics, at least one of them a signal; else {}. A value that is nan or inf counts as
    shown but is not stored (a check holds numbers only); nothing is returned if no stored value is left."""
    text = text[:200000]
    out: dict = {}
    for m in VALUE.finditer(text):
        n = _name(m.group("name"))
        if not n or (n in STRICT or n.rsplit("_", 1)[-1] in STRICT) and not re.search(r"[=:|]", m.group("sep")):
            continue
        out[n] = _num(m.group("num"))
    for m in PROSE.finditer(text):  # "loss never left 10.8", "Eval loss at step 11000 is 2.2": the first decimal after the word
        out.setdefault(_name(m.group(1)), _num(m.group(2)))
    out.pop("", None)
    out.update(_table(text))
    if len(out) < 2 or not any(k not in COUNTER.values() and k not in COUNTER for k in out):
        return {}
    kept = {k: v for k, v in out.items() if v == v and abs(v) != float("inf")}
    return dict(list(kept.items())[:12]) if kept else {}


def outcome(words: str) -> str:
    """What the person said to do: 'Stop run', 'Restart run', 'Lower learning rate', 'nothing', or '' when it is not one clear thing. The thing the verb acts
    on must be the run itself (or a bare it/this/that): 'restart the file watcher' and 'kill that tab' say nothing about a run."""
    text = words.replace("\u2019", "'").strip()
    if len(text) > MAX_WORDS or ASK.search(text):
        return ""
    found = []
    if any(not NEGATED.search(text[:m.start()]) for m in STOP.finditer(text)):
        found.append("Stop run")
    if any(not NEGATED.search(text[:m.start()]) for m in RESTART.finditer(text)):
        found.append("Restart run")
    if LOWER.search(text) and not CHANGE.search(text):
        found.append("Lower learning rate")
    if LEAVE.search(text):
        found.append("nothing")
    return found[0] if len(found) == 1 else ""


def _text(content, results: bool = True) -> str:
    """The text blocks of a message and, with `results`, what its tool results hold (screens): never the latter for the person's words."""
    if isinstance(content, list):
        content = "\n".join(str(b.get("text", "")) if b.get("type") == "text" else _text(b.get("content"), False) if results and b.get("type") == "tool_result" else "" for b in content if isinstance(b, dict))
    return content if isinstance(content, str) else ""


def _clean(text: str) -> str:
    for pat in (r"<pasted_content\b[^>]*>.*?(?:</pasted_content>|$)", r"<system-reminder>.*?(?:</system-reminder>|$)", r"```.*?(?:```|$)", r"\"[^\"\n]{3,300}\"|\u201c[^\u201d\n]{3,300}\u201d"):  # a quoted remark is someone else's words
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
        if not isinstance(row, dict) or row.get("isSidechain") or row.get("isMeta") or row.get("isCompactSummary") or row.get("type") not in ("user", "assistant"):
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
        origin, source = row.get("origin"), row.get("promptSource", "typed")
        if source not in ("typed", "queued") or (origin is not None and not (isinstance(origin, dict) and origin.get("kind") == "human")):
            return None, ""
        if row.get("toolDenialKind") == "user-rejected":
            text = _clean(redact(str(row.get("userFeedback") or "")))
            return (text, "rejected") if text else (None, "")  # no words: the screen it came with is not used up
        if not isinstance(origin, dict):
            return None, ""
        text = _clean(redact(_text(content, False)))
        return (None, "") if not text or text.startswith(("<", "/", "!", "[Request interrupted")) else (text, "typed")

    def _note(self, text: str) -> None:
        m = RUN_NAME.search(text[:20000])
        if m:
            self.run = redact(m.group(1))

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
