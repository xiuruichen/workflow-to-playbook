"""Past checks from CSV files, for engineers who already have their runs on disk.

A *check* is a moment the engineer looked at a run and decided, so a metrics export with thousands of rows nobody looked at must not be
imported as checks: labelling them "did nothing" would teach rules that are false. Two ways in:

    checks.csv                     columns run, time, action, then the readouts seen at that check
    metrics.csv --checks checks.csv  metrics.csv has run, time and readouts; checks.csv has run, time, action; each check takes the latest
                                   metrics of the same run at or before the check time

A **blank action means nobody looked** and the row is skipped. Only an explicit `none` or `nothing` is a decision to leave the run alone.
A metrics file with no action column and no checks file is refused. Times are numbers or ISO dates; one file may hold several runs
(without a `run` column the whole file is one run named by `--run` or the file name). Every check gets an id made from its content,
so importing the same file twice adds nothing.
"""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import store
from .decisions import NONE, slug

TIME_COLS = ("time", "timestamp", "step", "t")
ACTION_COLS = ("action", "did")
RUN_COLS = ("run", "run_id")


@dataclass
class Imported:
    read: int = 0
    used: int = 0  # rows that became checks (new or already stored)
    added: int = 0
    already_there: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    left_alone: int = 0
    ignored: set = field(default_factory=set)  # columns with text in them: only numbers are readouts

    def skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1

    def summary(self) -> str:
        parts = [f"{self.read} rows read, {self.used} used as checks ({self.added} new, {self.already_there} already stored), {sum(self.skipped.values())} skipped"]
        parts += [f"  skipped {n}: {why}" for why, n in self.skipped.items()]
        parts.append(f"{self.left_alone} of the checks are 'left alone'.")
        if self.ignored:
            parts.append(f"Ignored columns (not numbers): {', '.join(sorted(self.ignored))}. Only numbers are readouts.")
        if not self.left_alone:
            parts.append("Warning: none of these checks is a decision to leave the run alone (action none or nothing). Rules learned from only actions will "
                         "stop every run. Add the times you looked and did nothing.")
        return "\n".join(parts)


def parse_time(text: str) -> float | None:
    text = (text or "").strip()
    try:
        return float(text.replace(",", ""))
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _number(text: str) -> float | None:
    try:
        v = float((text or "").replace(",", ""))
    except ValueError:
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def _rows(path: Path) -> tuple[list[str], list[dict]]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            return [c.strip() for c in (reader.fieldnames or [])], [{(k or "").strip(): v for k, v in r.items()} for r in rows]
    except FileNotFoundError:
        raise store.UserError(f"The file {path} does not exist. Check the name and the folder you are in.") from None
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise store.UserError(f"Cannot read {path}: {getattr(exc, 'strerror', None) or exc}.") from None


def _col(cols: list[str], names: tuple[str, ...]) -> str | None:
    return next((c for c in cols if c.lower() in names), None)


def _action(text: str) -> str | None:
    """None for blank (nobody looked); `none` for an explicit leave-alone; else the action."""
    text = (text or "").strip()
    if not text:
        return None
    return NONE if text.casefold() in store.LEFT_ALONE else text


def _readouts(row: dict, skip: set[str], ignored: set | None = None) -> dict[str, float]:
    out = {}
    for c, raw in row.items():
        if c in skip or not c:
            continue
        if (v := _number(raw)) is not None:
            out[slug(c)] = v
        elif ignored is not None and (raw or "").strip():
            ignored.add(c)
    return out


def _check_id(run: str, t: float, outcome: str, readouts: dict) -> str:
    return "i" + hashlib.sha1(json.dumps([run, t, outcome, sorted(readouts.items())]).encode()).hexdigest()[:12]


def ingest(path: Path, checks: Path | None = None, run: str | None = None) -> Imported:
    """Import `path` (and `checks`) into the store and say what was used and what was skipped."""
    path = Path(path)
    cols, rows = _rows(path)
    out = Imported()
    tcol, acol, rcol = _col(cols, TIME_COLS), _col(cols, ACTION_COLS), _col(cols, RUN_COLS)
    if tcol is None:
        raise store.UserError(f"{path.name} needs a time column named one of {', '.join(TIME_COLS)}.")
    default_run = run or path.stem
    records: list[dict] = []
    if checks is None:
        if acol is None:
            raise store.UserError(
                f"{path.name} has no action column, so I cannot tell which rows are moments you looked at the run, and treating thousands of unwatched rows as "
                f"'did nothing' would teach false rules. List the times you checked and what you did in a file with columns run, time, action, then run: playbook ingest {path.name} --checks checks.csv")
        meta = {tcol, acol, rcol}
        for row in rows:
            out.read += 1
            t, outcome = parse_time(row[tcol]), _action(row.get(acol))
            if outcome is None:
                out.skip("blank action (nobody looked)")
            elif t is None:
                out.skip("time is not a number or an ISO date")
            elif not (readouts := _readouts(row, meta, out.ignored)):
                out.skip("no numeric readouts")
            else:
                r = (row.get(rcol) or "").strip() if rcol else ""
                records.append(((r or default_run).replace("/", "-"), t, outcome, readouts))
    else:
        mcols, mrows = cols, rows
        ccols, crows = _rows(Path(checks))
        ct, ca, cr = _col(ccols, TIME_COLS), _col(ccols, ACTION_COLS), _col(ccols, RUN_COLS)
        if ct is None or ca is None:
            raise store.UserError(f"{Path(checks).name} needs a time column and an action column (action or did).")
        metrics: dict[str, list[tuple[float, dict]]] = {}
        meta = {tcol, acol, rcol}
        for row in mrows:
            t = parse_time(row[tcol])
            if t is not None and (readouts := _readouts(row, meta, out.ignored)):
                metrics.setdefault((row.get(rcol) or "").strip() or default_run if rcol else default_run, []).append((t, readouts))
        for series in metrics.values():
            series.sort(key=lambda p: p[0])
        cmeta = {ct, ca, cr}
        for row in crows:
            out.read += 1
            t, outcome = parse_time(row[ct]), _action(row.get(ca))
            r = ((row.get(cr) or "").strip() if cr else "") or default_run
            if outcome is None:
                out.skip("blank action (nobody looked)")
            elif t is None:
                out.skip("time is not a number or an ISO date")
            else:
                before = [m for m in metrics.get(r, []) if m[0] <= t]
                readouts = {**(before[-1][1] if before else {}), **_readouts(row, cmeta, out.ignored)}
                if not readouts:
                    out.skip(f"no metrics for run {r} at or before that time")
                else:
                    records.append((r.replace("/", "-"), t, outcome, readouts))
    made = [store.make_check(r, readouts, outcome, source="import", at=t, id=_check_id(r, t, outcome, readouts)) for r, t, outcome, readouts in records]
    out.used, out.left_alone = len(made), sum(c["outcome"] == NONE for c in made)
    out.added = store.add_checks(made)
    out.already_there = out.used - out.added
    return out
