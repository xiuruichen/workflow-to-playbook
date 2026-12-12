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
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import store
from .decisions import NONE, slug

TIME_COLS = ("time", "timestamp", "step", "t")
WANDB_TIME_COLS = ("_step", "_timestamp")  # Weights & Biases exports: used as the time only when there is no plain time column
BOOKKEEPING = ("_step", "_runtime", "_timestamp")  # W&B's own columns, never readouts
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
    bookkeeping: set = field(default_factory=set)  # W&B _step, _runtime, _timestamp left out of the readouts
    duplicates: int = 0  # identical rows inside the file, counted once
    delimiter: str = ","
    names: list[str] = field(default_factory=list)  # the readouts as stored: these are the names to use with log and judge
    actions: dict[str, int] = field(default_factory=dict)  # each action label and how many checks have it
    not_finite: dict[str, int] = field(default_factory=dict)  # cells that say nan or inf, by column
    notes: list[str] = field(default_factory=list)  # how numbers that could be read two ways were read

    def skip(self, why: str) -> None:
        self.skipped[why] = self.skipped.get(why, 0) + 1

    def summary(self) -> str:
        parts = [f"{self.read} rows read, {self.used} used as checks ({self.added} new, {self.already_there} already stored), {sum(self.skipped.values())} skipped"]
        parts += [f"  skipped {n}: {why}" for why, n in self.skipped.items()]
        parts.append(f"{self.left_alone} of the checks are 'left alone'.")
        parts += self.notes
        if self.delimiter != ",":
            parts.append(f"The file is separated by {'a tab' if self.delimiter == chr(9) else repr(self.delimiter)}; numbers written with a decimal comma were read as such.")
        if self.duplicates:
            parts.append(f"{self.duplicates} duplicate row(s) inside the file were counted once.")
        if self.bookkeeping:
            parts.append(f"Ignored bookkeeping columns (not readouts): {', '.join(sorted(self.bookkeeping))}.")
        if self.names:
            parts.append(f"Readouts, by the names to use from now on: {', '.join(self.names)}.")
        if self.ignored:
            parts.append(f"Ignored columns (not numbers): {', '.join(sorted(self.ignored))}. Only numbers are readouts.")
        if self.not_finite:
            parts.append(f"Left out cells that say nan or inf: {', '.join(f'{c} ({n})' for c, n in sorted(self.not_finite.items()))}. If that was your reason to act, record it as a fact: "
                         "playbook log ... --fact loss_is_nan")
        if self.actions:
            parts.append(f"Actions: {', '.join(f'{a!r} ({n})' for a, n in sorted(self.actions.items(), key=lambda t: (-t[1], t[0])))}."
                         + (' Each label is a different action to the rules. If two mean the same: playbook relabel "old label" "new label" (or nothing, for leaving the run alone).'))
        if not self.left_alone:
            parts.append("Warning: none of these checks is a decision to leave the run alone (action none or nothing). Rules learned from only actions will "
                         "stop every run. " + (f"If an action above means you left it alone, say so: playbook relabel \"{max(self.actions, key=self.actions.get)}\" nothing (use the right label). Otherwise add" if self.actions else "Add")
                         + " the times you looked and did nothing.")
        return "\n".join(parts)


def parse_time(text: str, decimal_comma: bool = False) -> float | None:
    text = (text or "").strip()
    if (v := store.parse_number(text, decimal_comma)) is not None:
        return v
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _delimiter(header: str) -> str:
    """The separator that splits the header line into the most columns: comma, semicolon, tab or bar (a comma wins a tie)."""
    best, most = ",", 1
    for d in (",", ";", "\t", "|"):
        try:
            n = len(next(csv.reader([header], delimiter=d)))
        except (csv.Error, StopIteration):
            continue
        if n > most:
            best, most = d, n
    return best


def _rows(path: Path) -> tuple[list[str], list[dict], str]:
    """(column names, rows, separator). A header that repeats a name is refused: the reader would keep only the last of them."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            sep = _delimiter(f.readline())
            f.seek(0)
            reader = csv.DictReader(f, delimiter=sep)
            rows = list(reader)
            cols = [c.strip() for c in (reader.fieldnames or [])]
            dup = sorted({c for c in cols if cols.count(c) > 1})
            if dup:
                raise store.UserError(f"{path.name} has the column {', '.join(repr(d) for d in dup)} more than once, so one would silently replace the other. Rename or delete one.")
            return cols, [{(k or "").strip(): v for k, v in r.items()} for r in rows], sep
    except FileNotFoundError:
        raise store.UserError(f"The file {path} does not exist. Check the name and the folder you are in.") from None
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise store.UserError(f"Cannot read {path}: {getattr(exc, 'strerror', None) or exc}.") from None


_COMMA_DECIMAL = re.compile(r"^[+-]?\d*,\d+(e[+-]?\d+)?$", re.I)
_COMMA_GROUPED = re.compile(r"^[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d+)?$")
_POINT_GROUPED = re.compile(r"^[+-]?[1-9]\d{0,2}(\.\d{3})+$")


def _number_style(path: Path, rows: list[dict], sep: str, text_cols: set, notes: list[str]) -> None:
    """Look at the whole file before reading any number. `1.234` is 1234 to someone who writes 0,5 and 1.234 to everyone else: refuse it in a file that
    also has decimal commas, and where a comma or point could have meant the other thing, say in the summary how it was read."""
    cells = [(n, c, v.strip().removesuffix("%").rstrip()) for n, row in enumerate(rows, 2) for c, v in row.items() if c and c not in text_cols and isinstance(v, str)]
    if sep == ",":
        if hit := next((v for _, _, v in cells if _COMMA_GROUPED.match(v)), None):
            notes.append(f"{path.name}: commas inside numbers were read as thousands separators ({hit} is {hit.replace(',', '')}).")
        return
    grouped = next(((n, c, v) for n, c, v in cells if _POINT_GROUPED.match(v)), None)
    if grouped is None:
        return
    n, c, v = grouped
    if any(_COMMA_DECIMAL.match(x) for _, _, x in cells):
        raise store.UserError(f"{path.name} row {n}, column {c!r}: this file writes decimals with a comma, so {v!r} could mean {v.replace('.', '')} (points as thousands "
                              "separators) or a decimal. Export the file without thousands separators, then import it again; nothing was imported.")
    notes.append(f"{path.name}: points were read as decimal points, not thousands separators ({v} is {float(v):g}, not {v.replace('.', '')})." if v.count(".") == 1 else
                 f"{path.name}: {v} has more than one point and is not read as a number.")


def _col(cols: list[str], names: tuple[str, ...]) -> str | None:
    return next((c for c in cols if c.lower() in names), None)


def _action(text: str) -> str | None:
    """None for blank (nobody looked); `none` for an explicit leave-alone; else the action."""
    text = (text or "").strip()
    if not text:
        return None
    return NONE if text.casefold() in store.LEFT_ALONE else text


def _check_columns(cols: list[str], meta: set[str], path: Path) -> None:
    """Two columns that become the same readout name (`train/loss`, `train_loss`) would lose one of them: refuse, naming both."""
    seen: dict[str, str] = {}
    for c in cols:
        if c in meta or not c:
            continue
        name = slug(c)
        if name in seen:
            raise store.UserError(f"{path.name}: the columns {seen[name]!r} and {c!r} both become the readout {name!r}, so one would replace the other. Rename one of them.")
        seen[name] = c


def _time(row: dict, col: str, decimal_comma: bool) -> float | None:
    try:
        return parse_time(row[col], decimal_comma)
    except store.StoreError as exc:
        raise store.UserError(f"column {col!r}: {exc}") from None


def _readouts(row: dict, skip: set[str], ignored: set | None = None, decimal_comma: bool = False, not_finite: dict | None = None, percent: set | None = None) -> dict[str, float]:
    out = {}
    for c, raw in row.items():
        if c in skip or not c:
            continue
        try:
            v = store.parse_number(raw, decimal_comma)
        except store.StoreError as exc:
            raise store.UserError(f"column {c!r}: {exc}") from None
        if v is not None:
            out[slug(c)] = v
            if percent is not None and raw.strip().endswith("%"):
                percent.add(slug(c))
        elif ignored is not None and isinstance(raw, str) and (text := raw.strip()):
            if text.lstrip("+-").casefold() in ("nan", "inf", "infinity"):
                if not_finite is not None:
                    not_finite[c] = not_finite.get(c, 0) + 1
            elif text.casefold() not in ("null", "none", "n/a", "na", "-"):  # an empty cell written as a word
                ignored.add(c)
    return out


def _check_id(run: str, t: float, outcome: str, readouts: dict, percent: set) -> str:
    """Percent cells do not count: v0.2.0b1 skipped them, and a file imported then must not be added a second time now."""
    readouts = {k: v for k, v in readouts.items() if k not in percent}
    return "i" + hashlib.sha1(json.dumps([run, t, outcome, sorted(readouts.items())]).encode()).hexdigest()[:12]


def _time_col(cols: list[str]) -> str | None:
    return _col(cols, TIME_COLS) or _col(cols, WANDB_TIME_COLS)


def ingest(path: Path, checks: Path | None = None, run: str | None = None) -> Imported:
    """Import `path` (and `checks`) into the store and say what was used and what was skipped."""
    path = Path(path)
    cols, rows, sep = _rows(path)
    out = Imported(delimiter=sep)
    dc = sep != ","  # semicolon and tab files often write 0,5 for 0.5
    tcol, acol, rcol = _time_col(cols), _col(cols, ACTION_COLS), _col(cols, RUN_COLS)
    if tcol is None:
        raise store.UserError(f"{path.name} needs a time column named one of {', '.join(TIME_COLS)} (or _step / _timestamp from Weights & Biases).")
    default_run = run or path.stem
    book = {c for c in cols if c.lower() in BOOKKEEPING and c != tcol}
    out.bookkeeping |= {c for c in book}
    _number_style(path, rows, sep, {acol, rcol, *book}, out.notes)
    records: list[tuple] = []
    if checks is None:
        if acol is None:
            raise store.UserError(
                f"{path.name} has no action column, so I cannot tell which rows are moments you looked at the run, and treating thousands of unwatched rows as "
                f"'did nothing' would teach false rules. List the times you checked and what you did in a file with columns run, time, action, then run: playbook ingest {path.name} --checks checks.csv")
        meta = {tcol, acol, rcol, *book}
        _check_columns(cols, meta, path)
        for n, row in enumerate(rows, 2):  # file line numbers: the header is line 1
            out.read += 1
            pct: set[str] = set()
            try:
                t, outcome = _time(row, tcol, dc), _action(row.get(acol))
                if outcome is None:
                    out.skip("blank action (nobody looked)")
                elif t is None:
                    out.skip("time is not a number or an ISO date")
                elif not (readouts := _readouts(row, meta, out.ignored, dc, out.not_finite, pct)):
                    out.skip("no numeric readouts")
                else:
                    r = (row.get(rcol) or "").strip() if rcol else ""
                    records.append((r or default_run, t, outcome, readouts, pct))
            except store.UserError as exc:
                raise store.UserError(f"{path.name} line {n}, {exc} Nothing was imported.") from None
    else:
        mcols, mrows = cols, rows
        ccols, crows, csep = _rows(Path(checks))
        ct, ca, cr = _time_col(ccols), _col(ccols, ACTION_COLS), _col(ccols, RUN_COLS)
        if ct is None or ca is None:
            raise store.UserError(f"{Path(checks).name} needs a time column and an action column (action or did).")
        cdc = csep != ","
        metrics: dict[str, list[tuple[float, dict, set]]] = {}
        meta = {tcol, acol, rcol, *book}
        _check_columns(mcols, meta, path)
        cbook = {c for c in ccols if c.lower() in BOOKKEEPING and c != ct}
        out.bookkeeping |= cbook
        cmeta = {ct, ca, cr, *cbook}
        _number_style(Path(checks), crows, csep, {ca, cr, *cbook}, out.notes)
        _check_columns(ccols, cmeta, Path(checks))
        for n, row in enumerate(mrows, 2):
            try:
                t, mpct, nan = _time(row, tcol, dc), set(), {}
                readouts = _readouts(row, meta, out.ignored, dc, nan, mpct) if t is not None else {}
                for c, k in nan.items():
                    out.not_finite[c] = out.not_finite.get(c, 0) + k
                if readouts or nan:  # a row that says only nan is still the latest: an older number must not stand in for it
                    metrics.setdefault((row.get(rcol) or "").strip() or default_run if rcol else default_run, []).append((t, readouts, mpct))
            except store.UserError as exc:
                raise store.UserError(f"{path.name} line {n}, {exc} Nothing was imported.") from None
        for series in metrics.values():
            series.sort(key=lambda p: p[0])
        for n, row in enumerate(crows, 2):
            out.read += 1
            pct: set[str] = set()
            try:
                t, outcome = _time(row, ct, cdc), _action(row.get(ca))
                r = ((row.get(cr) or "").strip() if cr else "") or default_run
                if outcome is None:
                    out.skip("blank action (nobody looked)")
                elif t is None:
                    out.skip("time is not a number or an ISO date")
                else:
                    before = [m for m in metrics.get(r, []) if m[0] <= t]
                    readouts = {**(before[-1][1] if before else {}), **_readouts(row, cmeta, out.ignored, cdc, out.not_finite, pct)}
                    if not readouts:
                        out.skip(f"the latest metrics of run {r} at that time say only nan" if before else f"no metrics for run {r} at or before that time")
                    else:
                        records.append((r, t, outcome, readouts, pct | (before[-1][2] if before else set())))
            except store.UserError as exc:
                raise store.UserError(f"{Path(checks).name} line {n}, {exc} Nothing was imported.") from None
    # A run name may not hold a slash (it is the separator in a check's session name), so `a/b` is stored as `a-b`. If the file also has a run `a-b`,
    # the two would merge into one run: refuse rather than mix two runs' checks.
    stored_as: dict[str, str] = {}
    for r, *_ in records:
        short = r.replace("/", "-")
        if stored_as.setdefault(short, r) != r:
            raise store.UserError(f"The runs {stored_as[short]!r} and {r!r} would both be stored as {short!r} (a slash is not allowed in a run name), which would merge two runs. "
                                  "Rename one of them in the file.")
    made = [store.make_check(r.replace("/", "-"), readouts, outcome, source="import", at=t, id=_check_id(r, t, outcome, readouts, pct)) for r, t, outcome, readouts, pct in records]
    unique = list({c["id"]: c for c in made}.values())
    out.duplicates = len(made) - len(unique)
    out.used, out.left_alone = len(unique), sum(c["outcome"] == NONE for c in unique)
    out.names = sorted({n for c in unique for n in c["readouts"]})
    for c in unique:
        if c["outcome"] != NONE:
            out.actions[c["outcome"]] = out.actions.get(c["outcome"], 0) + 1
    out.added = store.add_checks(unique)
    out.already_there = out.used - out.added
    return out
