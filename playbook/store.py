"""Where the beta keeps what the engineer logs, and the rules learned from it: plain text files in one folder.

    checks.jsonl     one line per check: when, which run, what the engineer saw, what they did (or "none")
    answers.jsonl    the engineer's words about decisions the rules could not explain (see elicit.py)
    reviews.json     which fitted rules the engineer approved, edited or rejected
    judgment.json    the current rules (judgment.prev.json is the version before)

The folder is `PLAYBOOK_HOME` if set, else `<local app data>/WorkflowPlaybook/beta`. Nothing else decides it: the research tools' `Settings`
(which read variables such as DATA_DIR) are not consulted, so an ML machine's own environment cannot move the data. Everything stays on this
computer; files are readable only by the owner on macOS and Linux. Text written here is passed through `security.redact` first.

Appends take a lock, so the command line and the MCP server can write at the same time without interleaving; rewrites are atomic.
A line that is not a valid check stops the read with a message naming it: nothing is skipped silently and nothing is rewritten.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import time
import uuid
from datetime import datetime
from pathlib import Path

from .config import default_data_dir
from .decisions import NONE, slug
from .security import redact, redact_data

SCHEMA_VERSION = 1
SOURCES = ("engineer", "import", "agent-reported")
LEFT_ALONE = ("none", "nothing", "leave it alone", "left alone", "no action", "did nothing")


class UserError(Exception):
    """Something the person can fix, in one or two plain sentences. The command line prints it without a traceback."""


class StoreError(UserError):
    pass


def home() -> Path:
    env = os.environ.get("PLAYBOOK_HOME")
    return Path(env).expanduser() if env else default_data_dir() / "beta"


def _private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(path, 0o700)
    return path


def _path(name: str) -> Path:
    return _private_dir(home()) / name


checks_path = lambda: _path("checks.jsonl")  # noqa: E731
answers_path = lambda: _path("answers.jsonl")  # noqa: E731
reviews_path = lambda: _path("reviews.json")  # noqa: E731
judgment_path = lambda: _path("judgment.json")  # noqa: E731


@contextlib.contextmanager
def _locked(path: Path):
    """An exclusive lock for `path` held by one process at a time (a sidecar `.lock` file; msvcrt on Windows, flock elsewhere)."""
    lock = path.with_name(path.name + ".lock")
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + 15
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, 0)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise StoreError(f"{path.name} is in use by another playbook process. Close it and try again.") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, 0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def write_atomic(path: Path, text: str, shared: bool = False) -> None:
    """Replace the file in one step, so a crash leaves the old text or the new, never half of it. `shared` is for a file that belongs to the
    user's project (CLAUDE.md): no lock file beside it, and the usual permissions instead of owner-only."""
    with (contextlib.nullcontext() if shared else _locked(path)):
        _write_unlocked(path, text, shared)


def _write_unlocked(path: Path, text: str, shared: bool = False) -> None:
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666 if shared else 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(20):  # on Windows the target can be open in another process (the MCP server reading it) for a moment
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 19:
                    raise StoreError(f"{path.name} is open in another program and could not be replaced. Close it and try again; nothing was lost.") from None
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _append_lines(path: Path, lines: list[str]) -> None:
    """Append whole lines. The caller holds the lock."""
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                raise StoreError(f"The last line of {path} is incomplete (a write was cut short). Delete that line, then try again; nothing was added.")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "ab") as f:
        f.write("".join(line + "\n" for line in lines).encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())


# --------------------------------------------------------------------------- checks

def _number(what: str, v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise StoreError(f"{what} must be a number, not {v!r}.")
    return float(v)


def make_check(run: str, readouts: dict, outcome: str, *, words: dict | None = None, facts: dict | None = None, why: str = "",
               source: str = "engineer", at: float | None = None, id: str | None = None, confirmed: bool | None = None) -> dict:
    """One check as it is stored. Names are normalised (`Batch size` -> `batch_size`) and text is redacted; a wrong-typed value is an error."""
    run = redact(str(run or "").strip())
    if not run or "/" in run:
        raise StoreError("Give the run a short name without a slash, for example r12.")
    if source not in SOURCES:
        raise StoreError(f"source must be one of {', '.join(SOURCES)}.")
    clean = {slug(str(k)): _number(f"The readout {k!r}", v) for k, v in (readouts or {}).items()}
    if not clean:
        raise StoreError("A check needs at least one readout, for example spikes=3.")
    outcome = redact(str(outcome or "").strip())
    if not outcome:
        raise StoreError("Say what you did: --did \"Stop run\", or --did nothing if you left the run alone.")
    for k, v in (words or {}).items():
        if not isinstance(v, str) or not v.strip():
            raise StoreError(f"The word for {k!r} must be text, not {v!r}.")
    for k, v in (facts or {}).items():
        if not isinstance(v, bool):
            raise StoreError(f"The fact {k!r} must be true or false, not {v!r}.")
    rec = {"id": id or uuid.uuid4().hex[:12], "run": run, "time": _number("The time", time.time() if at is None else at),
           "readouts": clean, "words": {slug(str(k)): v.strip().lower() for k, v in (words or {}).items()},
           "facts": {slug(str(k)): v for k, v in (facts or {}).items()}, "outcome": NONE if outcome.casefold() in LEFT_ALONE else outcome,
           "why": redact(why or "").strip(), "source": source, "logged_at": datetime.now().isoformat(timespec="seconds")}
    if confirmed is not None:
        rec["confirmed"] = confirmed
    return redact_data(rec)


def read_checks() -> list[dict]:
    """Every stored check, in file order. A line that is damaged stops the read with a message naming it."""
    path = checks_path()
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                if not isinstance(rec, dict) or not {"id", "run", "time", "readouts", "outcome"} <= set(rec):
                    raise ValueError("missing id, run, time, readouts or outcome")
            except ValueError as exc:
                raise StoreError(f"{path} line {n} is not a valid check ({exc}). Fix or delete that line; nothing was changed or skipped.") from None
            out.append(rec)
    return out


def add_checks(records: list[dict]) -> int:
    """Append checks whose id is not stored yet (importing the same file twice adds nothing). Returns how many were added."""
    path = checks_path()
    with _locked(path):  # the read and the append happen under one lock
        have = {c["id"] for c in read_checks()}
        new = [r for r in records if r["id"] not in have]
        if new:
            _append_lines(path, [json.dumps(r, ensure_ascii=False) for r in new])
    return len(new)


def update_checks(change) -> None:
    """Read the checks, let `change(records)` edit them in place, and write them back, all under the lock: a check another process appended
    while you were deciding is read here, not overwritten by an older copy."""
    path = checks_path()
    with _locked(path):
        records = read_checks()
        change(records)
        _write_unlocked(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))


def last_check(run: str | None = None) -> dict | None:
    """The most recent stored check (of `run`, if given) that may be relied on, by check time, then by position in the file.
    A check an agent reported and the engineer has not confirmed is not one."""
    found = [(c["time"], i, c) for i, c in enumerate(read_checks()) if (run is None or c["run"] == run) and (c.get("source") != "agent-reported" or c.get("confirmed"))]
    return max(found, key=lambda t: t[:2])[2] if found else None


# --------------------------------------------------------------------------- reviews and judgment

def read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise StoreError(f"{path} is not valid JSON ({exc}). Fix it or delete it; the rules are learned again with `playbook learn`.") from None


def write_json(path: Path, data) -> None:
    write_atomic(path, json.dumps(redact_data(data), indent=2, ensure_ascii=False) + "\n")


def read_judgment() -> dict | None:
    """The stored file {schema_version, rule_version, ..., "judgment": {...}}, or None before the first `learn`."""
    data = read_json(judgment_path(), None)
    if data is not None and (not isinstance(data, dict) or "judgment" not in data):
        raise StoreError(f"{judgment_path()} has no rules in it. Run `playbook learn` to write it again.")
    return data


def write_judgment(data: dict) -> None:
    """Keep the version being replaced as judgment.prev.json, then write the new one in one step."""
    path = judgment_path()
    if path.exists():
        write_atomic(path.with_name("judgment.prev.json"), path.read_text(encoding="utf-8"))
    write_json(path, data)


def read_reviews() -> dict:
    data = read_json(reviews_path(), {})
    return data if isinstance(data, dict) else {}


def write_reviews(reviews: dict) -> None:
    write_json(reviews_path(), reviews)


def inventory() -> list[Path]:
    return sorted(p for p in home().glob("*") if p.is_file() and not p.name.endswith(".lock")) if home().exists() else []


def when_text(t: float) -> str:
    """A check's time for people: a small number is a step ("step 4200"), a plausible epoch time a date, anything else is shown as it is."""
    if abs(t) < 1e8:
        return f"step {t:g}"
    try:
        return datetime.fromtimestamp(t).isoformat(timespec="minutes")
    except (OverflowError, OSError, ValueError):
        return f"time {t:g}"


# --------------------------------------------------------------------------- logging one check

def parse_assignments(tokens: list[str]) -> tuple[dict[str, float], dict[str, str]]:
    """`spikes=3 batch_size=512 vendor=known` -> ({"spikes": 3.0, "batch_size": 512.0}, {"vendor": "known"}): numbers are readouts, words are words."""
    readouts: dict[str, float] = {}
    words: dict[str, str] = {}
    for tok in tokens:
        name, eq, value = tok.partition("=")
        if not eq or not name.strip() or not value.strip():
            raise StoreError(f"{tok!r} is not name=value. Write what you saw like this: spikes=3 batch_size=512")
        try:
            number = float(value.replace(",", ""))
        except ValueError:
            words[name.strip()] = value.strip()
            continue
        if not math.isfinite(number):
            raise StoreError(f"{tok!r} is not a finite number.")
        readouts[name.strip()] = number
    return readouts, words


def parse_facts(items: list[str]) -> dict[str, bool]:
    """`warmup` -> {"warmup": True}; `warmup=no` -> {"warmup": False}. Only facts you state are stored."""
    out: dict[str, bool] = {}
    for item in items or []:
        name, eq, value = item.partition("=")
        if not name.strip():
            raise StoreError("A fact needs a name, for example --fact warmup.")
        truth = value.strip().casefold()
        if eq and truth not in ("yes", "true", "1", "no", "false", "0"):
            raise StoreError(f"{item!r}: write the fact alone (it is true), or as name=no.")
        out[slug(name)] = not eq or truth in ("yes", "true", "1")
    return out


def known_outcome(label: str) -> str:
    """The label as already stored if it differs only in case ("stop run" -> "Stop run"), so one action is not two labels."""
    for c in read_checks():
        if c["outcome"].casefold() == label.strip().casefold():
            return c["outcome"]
    return label


def log_check(run: str, readouts: dict, did: str, why: str = "", facts: dict | None = None, words: dict | None = None, source: str = "engineer",
              confirmed: bool | None = None) -> dict:
    rec = make_check(run, readouts, did, words=words, facts=facts, why=why, source=source, confirmed=confirmed)
    rec["outcome"] = known_outcome(rec["outcome"]) if rec["outcome"] != NONE else NONE
    add_checks([rec])
    return rec


def read_answers() -> list:
    """The engineer's answers (elicit.Answer), or a plain message naming the damaged line."""
    from . import elicit

    path = answers_path()
    out = []
    if path.is_file():
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip():
                try:
                    out.append(elicit.Answer(**json.loads(line)))
                except (ValueError, TypeError) as exc:
                    raise StoreError(f"{path} line {n} is not a valid answer ({exc}). Fix or delete that line; nothing was changed.") from None
    return out


# --------------------------------------------------------------------------- the sample, and everything stored

SAMPLE_PREFIX = "sample-"  # every run in the packaged sample has this prefix, so it can be told apart from the engineer's own runs
OWNED = ("checks.jsonl", "answers.jsonl", "reviews.json", "judgment.json", "judgment.prev.json")


def is_sample(check_or_run) -> bool:
    run = check_or_run["run"] if isinstance(check_or_run, dict) else str(check_or_run)
    return run.startswith(SAMPLE_PREFIX)


def sample_text() -> str:
    from importlib import resources

    return (resources.files("playbook") / "data" / "sample_checks.csv").read_text(encoding="utf-8")


def write_sample(path: Path) -> Path:
    path = Path(path)
    if path.exists():
        raise UserError(f"{path} already exists, so I did not overwrite it. Choose another name: playbook sample other.csv")
    path.write_text(sample_text(), encoding="utf-8", newline="")
    return path


def _owned_files() -> list[Path]:
    """The beta store's own files in its folder (including a lock, a temporary file or the previous rules left beside them); nothing else."""
    if not home().exists():
        return []
    return sorted(p for p in home().iterdir() if p.is_file() and any(p.name == n or (p.name.startswith(n + ".") and p.name.endswith((".lock", ".tmp"))) for n in OWNED))


def describe() -> list[str]:
    lines = [f"Folder: {home()}"]
    files = _owned_files()
    if not files:
        return lines + ["Nothing is stored yet."]
    lines += [f"  {p.name}  {p.stat().st_size} bytes" for p in files]
    checks = read_checks()
    runs = {c["run"] for c in checks}
    by = {s: sum(c["source"] == s for c in checks) for s in SOURCES}
    lines.append(f"{len(checks)} check(s) in {len(runs)} run(s) ({', '.join(f'{n} {s}' for s, n in by.items() if n)}); {len(read_answers())} answer(s).")
    if any(is_sample(c) for c in checks):
        lines.append(f"{sum(is_sample(c) for c in checks)} of them are SIMULATED sample checks (runs named {SAMPLE_PREFIX}...). Remove them with: playbook data --delete-sample")
    data = read_judgment()
    if data:
        lines.append(f"Rules: version {data['rule_version']}, {len(data['judgment']['rules'])} rule(s).")
    return lines


def delete_all() -> list[str]:
    """Delete the store's own files and nothing else in the folder; remove the folder only if that leaves it empty."""
    gone = []
    for p in _owned_files():
        p.unlink()
        gone.append(p.name)
    if home().exists() and not any(home().iterdir()):
        home().rmdir()
    return gone


def delete_sample() -> int:
    """Remove the sample's checks and answers, and the rules (and reviews) learned while they were in the store, which are no longer the engineer's."""
    if not any(is_sample(c) for c in read_checks()):
        return 0
    removed = []

    def drop(records: list[dict]) -> None:
        removed.extend(c for c in records if is_sample(c))
        records[:] = [c for c in records if not is_sample(c)]

    update_checks(drop)
    keep = [a for a in read_answers() if not is_sample(a.session.split("/", 1)[0])]
    if keep or answers_path().exists():
        write_answers(keep)
    for name in ("judgment.json", "judgment.prev.json", "reviews.json"):
        (home() / name).unlink(missing_ok=True)
    return len(removed)


def write_answers(answers: list) -> None:
    from . import elicit

    elicit.save_answers(answers, answers_path())
