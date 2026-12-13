"""The engineer reads each fitted rule, in plain words, with the checks it covers, and approves, edits, rejects or skips it.

Until a rule is approved it never drives an answer: `judge` asks a human and shows the rule's action only as a suggestion. A rejected rule stays
in place (so `judge` asks and does not fall through to a later rule) and is not forgotten when `learn` runs again.

Reviews are kept in reviews.json under the *fitted* rule's text and outcome. Learning again re-applies a review only to an identical rule;
a rule that changed goes back to unreviewed. An edit keeps the original key, so the same rule found again gets the edit back, with its support
counted again on the stored checks (the fitted support belongs to the old thresholds).

After the rules, `review` asks about the checks the rules cannot explain (the same questions as `playbook pilot elicit`). Naming a fact there is how
things the screen does not show ("warming up") reach the rules at the next `learn`. Checks an agent reported are listed too: confirm them here
and they count; until then `learn` ignores them.
"""

from __future__ import annotations

import copy
import re
from datetime import datetime
from pathlib import Path

from . import elicit, learn, store
from .decisions import NONE, Decision, add_ratio_pairs
from .judgment import beats_guessing, holds_up
from .security import redact

STATUSES = ("approved", "rejected", "unreviewed")
BEGIN, END = "<!-- playbook:begin -->", "<!-- playbook:end -->"


def _then(r: dict) -> str:
    return "leave the run alone" if r["then"] == NONE else r["then"]


def describe(rule: dict) -> str:
    """One rule in plain words."""
    when = " and ".join(rule["when"]).replace("always", "in any other case")
    tested = rule.get("tested")
    note = ", few examples" if rule["thin_evidence"] else "" if holds_up(rule) else f", weak: right on only {tested} it had not seen, so judge will ask even if you approve it"
    return f"If {when}: {_then(rule)}.   (seen {rule['support']}{note})"


def evaluation_decisions(judgment: dict) -> list[Decision]:
    """The stored checks as decisions with every feature a rule (or an edit of it) may use, to count support and show examples."""
    checks = [c for c in store.read_checks() if learn.usable(c)]
    ds = learn.to_decisions(checks, store.read_answers())
    pairs = sorted({tuple(f.split("/", 1)) for r in judgment["rules"] for c in [*r["when"], *r.get("fitted_when", [])] if "/" in (f := c.split()[0]) and c != "always"})
    return add_ratio_pairs(ds, pairs) if pairs else ds


def examples(judgment: dict, decisions: list[Decision], n: int = 3) -> list[list[Decision]]:
    """For each rule (first match wins), up to `n` stored checks it decided, latest first."""
    left, out = list(decisions), []
    for r in judgment["rules"]:
        fired = [d for d in left if learn.matches(r["when"], d)]
        gone = {id(d) for d in fired}
        left = [d for d in left if id(d) not in gone]
        out.append(fired[::-1][:n])
    return out


def shadowed(judgment: dict, decisions: list[Decision]) -> list[str]:
    """Rules that decide none of your checks any more because a rule above them (probably one you just edited) covers them first."""
    left, out = list(decisions), []
    for i, r in enumerate(judgment["rules"], 1):
        fired = [d for d in left if learn.matches(r["when"], d)]
        gone = {id(d) for d in fired}
        left = [d for d in left if id(d) not in gone]
        n = int(str(r["support"]).split("/")[-1]) if "/" in str(r["support"]) else 0
        if not fired and n and r["status"] == "approved" and any(x["when"] != x["fitted_when"] for x in judgment["rules"][:i - 1]):
            out.append(f"rule {i} ({' and '.join(r['when'])} -> {r['then']}) no longer decides any of your checks: a rule above it, which you edited, covers them first.")
    return out


def _show(d: Decision) -> str:
    seen = ", ".join(f"{k}={v:.10g}" for k, v in d.readouts.items())
    return f"{d.session}: saw {seen}; you did {d.outcome}"


def _sync(data: dict, reviews: dict, decisions: list[Decision]) -> None:
    learn.apply_reviews(data["judgment"], reviews, decisions)
    store.write_json(store.judgment_path(), data)


def set_review(data: dict, decisions: list[Decision], rule_index: int, status: str, when: list[str] | None = None) -> None:
    """Record one review (atomically) and update the rules file. A review is saved before the rules file is touched, so an interruption loses nothing:
    the next `learn` or `review` applies it."""
    if status not in STATUSES:
        raise store.UserError(f"status must be one of {', '.join(STATUSES)}.")
    rule = data["judgment"]["rules"][rule_index]
    reviews = store.read_reviews()
    entry = {"status": status, "reviewed_at": datetime.now().isoformat(timespec="seconds"), "outcome": rule["then"]}
    if when is not None:
        entry["when"] = learn.check_conditions(when, learn.known_names(data["judgment"]))
    reviews[rule["key"]] = entry
    learn.apply_reviews(copy.deepcopy(data["judgment"]), reviews, decisions)  # works out the result first: nothing is written if it cannot be applied
    store.write_reviews(reviews)
    _sync(data, reviews, decisions)


def load(write: bool = True) -> tuple[dict, list[Decision]]:
    """The rules file with every saved review applied. With `write=False` (listing) nothing on disk is touched."""
    data = store.read_judgment()
    if data is None:
        raise store.UserError("There are no rules yet. Log or import some checks, then run `playbook learn`.")
    decisions = evaluation_decisions(data["judgment"])
    if write:
        _sync(data, store.read_reviews(), decisions)  # a review saved just before an interruption is applied now
        return store.read_judgment(), decisions
    learn.apply_reviews(data["judgment"], store.read_reviews(), decisions)
    return data, decisions


def listing(say=print) -> None:
    data, _ = load(write=False)
    say(f"Training-run rules (version {data['rule_version']}; approve with `playbook review --approve N`):")
    for i, r in enumerate(data["judgment"]["rules"], 1):
        say(f"  {i}. [{r['status']}] {describe(r)}")


def approve(numbers: list[int], say=print) -> int:
    """Approve rules by the number `--list` shows."""
    total = len(load()[0]["judgment"]["rules"])
    if bad := [n for n in numbers if not 1 <= n <= total]:
        raise store.StoreError(f"There is no rule {bad[0]}; the rules are numbered 1 to {total} (playbook review --list). Nothing was approved.")
    return approve_all(say, set(numbers))


def approve_all(say=print, only: set[int] | None = None) -> int:
    data, decisions = load()
    n = 0
    for i, r in enumerate(data["judgment"]["rules"]):
        if only is not None and i + 1 not in only:
            continue
        if r["status"] != "approved":
            set_review(data, decisions, i, "approved", r["when"] if r.get("edited") else None)
            say(f"Approved {i + 1}. {describe(data['judgment']['rules'][i])}")
            n += 1
    say(f"{n} rule(s) approved." if n else "Already approved.")
    if not beats_guessing(data["judgment"]):
        say("On later checks these rules did worse than always giving your most common answer, so `judge` will still ask instead of answering. Log more checks and learn again.")
    return n


def review_rules(ask=input, say=print) -> None:
    data, decisions = load()
    rules = data["judgment"]["rules"]
    shown = examples(data["judgment"], decisions)
    say(f"{len(rules)} rule(s) to review. They are guesses about how you decide: only the ones you approve will drive an answer.\n")
    for i in range(len(rules)):
        r = data["judgment"]["rules"][i]
        say(f"Rule {i + 1} of {len(rules)} [{r['status']}]: {describe(r)}")
        for d in shown[i]:
            say(f"    e.g. {_show(d)}")
        while True:
            pick = ask("approve (a), edit (e), reject (r), skip (s), quit (q): ").strip().lower()[:1]
            if pick in ("a", "r", "s", "q"):
                break
            if pick == "e":
                text = ask(f"New conditions, joined by 'and' (now: {' and '.join(r['when'])}): ").strip()
                try:
                    when = learn.check_conditions(re.split(r"\s+and\s+", text), learn.known_names(data["judgment"]))
                except store.UserError as exc:
                    say(str(exc))
                    continue
                set_review(data, decisions, i, "approved", when)
                r = store.read_judgment()["judgment"]["rules"][i]
                say(f"    Saved as approved. Counted again on your checks: {describe(r)}")
                for warning in shadowed(store.read_judgment()["judgment"], decisions):
                    say(f"    Warning: {warning}")
                break
            say("    Type a, e, r, s or q.")
        if pick == "q":
            say("Stopped. Reviews so far are saved.")
            return
        if pick in ("a", "r"):
            set_review(data, decisions, i, "approved" if pick == "a" else "rejected", r["when"] if r.get("edited") else None)
            say(f"    {'Approved' if pick == 'a' else 'Rejected'}.")
        say("")
    confirm_agent_checks(ask, say)
    ask_about_unexplained(ask, say)


def confirm_agent_checks(ask=input, say=print) -> None:
    """Checks an agent logged for the engineer: the engineer says whether they really made that decision."""
    pending = [c for c in store.read_checks() if c.get("source") == "agent-reported" and "confirmed" in c and not c["confirmed"] and not c.get("rejected")]
    if not pending:
        return
    say(f"{len(pending)} check(s) your agent logged for you. They do not teach the rules until you confirm that you made the decision.")
    said: dict[str, bool] = {}
    relabel: dict[str, str] = {}
    labels = store.known_labels()
    for c in pending:
        seen = ", ".join(f"{k}={v:.10g}" for k, v in c["readouts"].items())
        say(f"  {c['run']} ({c['logged_at']}): saw {seen}; the agent says you did {c['outcome']}" + (f" because {c['why']}" if c.get("why") else ""))
        pick = ask("  that was my decision (y), it was not (n), decide later (Enter): ").strip().lower()[:1]
        if pick in ("y", "n"):
            said[c["id"]] = pick == "y"
        if pick == "y" and c["outcome"] != NONE and labels and c["outcome"].casefold() not in {k.casefold() for k in labels}:
            same = ask(f"  {c['outcome']!r} is a new label. Labels you already use: {', '.join(repr(k) for k in labels)}. "
                       f"If it means the same as one of them, type that label; Enter keeps {c['outcome']!r}: ").strip()
            match = next((k for k in labels if k.casefold() == same.casefold()), None) if same else None
            if match:
                relabel[c["id"]] = match
                say(f"  Stored as {match!r} instead of {c['outcome']!r}.")
            elif same:
                say(f"  {same!r} is not one of your labels, so {c['outcome']!r} is kept.")

    def apply(records: list[dict]) -> None:  # under the lock, on what is stored now: a check logged while you were deciding is kept
        for rec in records:
            if rec["id"] in said:
                if said[rec["id"]]:
                    try:
                        store.check_names([rec], [r for r in records if r is not rec])
                    except store.StoreError as exc:
                        refused.append(f"The check of run {rec['run']} was not confirmed. {exc}")
                        continue
                rec["confirmed"], rec["rejected"] = said[rec["id"]], not said[rec["id"]]
                if rec["id"] in relabel:
                    rec["outcome"] = relabel[rec["id"]]

    refused: list[str] = []
    if said:
        store.update_checks(apply)
    for line in refused:
        say(line)


def ask_about_unexplained(ask=input, say=print) -> None:
    from . import pilot

    data = store.read_judgment()
    ds, _ = learn.prepare(evaluation_decisions(data["judgment"]))  # without the readouts that only drift, as when the rules were fitted
    if not data["judgment"]["unexplained"]:
        say("No check is left unexplained by the rules.")
        return
    path = store.answers_path()
    before = len(store.read_answers())
    by_session = {d.session: d for d in ds}
    misfits = [(by_session[u["session"]], u["rule_expected"]) for u in data["judgment"]["unexplained"] if u["session"] in by_session]  # the ones `learn` reported
    pilot.ask_loop(ds, path, ask=ask, say=say, misfits=misfits)
    if len(store.read_answers()) > before:
        say("Run `playbook learn` again so the rules use what you said.")


# --------------------------------------------------------------------------- AGENTS.md / CLAUDE.md

def default_target(cwd: Path | None = None) -> Path:
    cwd = Path(cwd or ".")
    for name in ("CLAUDE.md", "AGENTS.md"):
        if (cwd / name).exists():
            return cwd / name
    return cwd / "CLAUDE.md"


def agents_block() -> str:
    """The text between the markers: the instruction to ask the `judge` tool instead of comparing numbers. It names no rule, so it cannot go stale."""
    data = store.read_judgment()
    if data is None:
        raise store.UserError("There are no rules yet. Run `playbook learn`, then `playbook review`.")
    # No rule is written here. A copy of the rules in this file would go out of date at the next `learn`, `review` or `data --delete`, and models given rules as text
    # hesitate where the tool, which applies them exactly, does not. The file only says to ask the tool, and where its answers stop.
    return redact("\n".join([
        "## Training-run triage judgment", "",
        "This engineer has a set of rules, learned from their own past decisions about when to stop, restart or leave a training run alone. They are advice about one person's habits, not policy.",
        "Do not compare thresholds yourself: call the `judge` tool of the `playbook` MCP server with the readouts you can see (add `run`, and `facts` for anything the engineer told you).",
        "If it answers \"ask a human\", stop and ask the engineer; do not guess the missing value. If it answers `none`, that means leave the run alone. Never act on a run because of an answer: the engineer decides.",
        "If the tool is not available or says no rules exist yet, ask the engineer instead of deciding."]))


def write_agents_md(path: Path | None = None) -> Path:
    """Put the block between markers in `path`, leaving every other line alone; a file without markers gets the block appended."""
    path = Path(path) if path else default_target()
    block = f"{BEGIN}\n{agents_block()}\n{END}"
    try:
        raw = path.read_bytes().decode("utf-8") if path.exists() else ""
    except UnicodeDecodeError:
        raise store.UserError(f"{path} is not UTF-8 text, so I did not touch it (changing it could damage the file). Save it as UTF-8 or choose another file; nothing was changed.") from None
    crlf = "\r\n" in raw  # keep the file's own line endings: only the block between the markers may change
    text = raw.replace("\r\n", "\n")
    if text.count(BEGIN) > 1 or text.count(END) > 1:
        raise store.UserError(f"{path} has more than one playbook block ({BEGIN} ... {END}). Delete the extra ones by hand, then run this again; nothing was changed.")
    a, b = text.find(BEGIN), text.find(END)
    if (a == -1) != (b == -1) or (a != -1 and b < a):
        raise store.UserError(f"{path} has a playbook marker without its pair. Fix or delete it ({BEGIN} ... {END}), then run this again; nothing was changed.")
    new = text[:a] + block + text[b + len(END):] if a != -1 else (text.rstrip("\n") + "\n\n" if text.strip() else "") + block + "\n"
    store.write_atomic(path, new.replace("\n", "\r\n") if crlf else new, shared=True)
    return path
