"""The commands of the engineer beta: log, ingest, learn (review, agents-md and mcp are added below). Thin: the logic is in store.py, ingest.py,
learn.py, review.py and mcp_server.py, so the command line and the MCP server do the same things. Runs on the core install (no OpenCV, numpy or openai)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from . import code_cli
from .judgment import InputError
from .store import UserError

COMMANDS = ("log", "ingest", "learn", "review", "agents-md", "mcp", "judge-plain", "sample", "data", "relabel", *code_cli.COMMANDS)


def add_parsers(sub) -> None:
    code_cli.add_parsers(sub)
    lg = sub.add_parser("log", help="record one check: what you saw on a run and what you did (or nothing)",
                        description="Record a check. Facts you state (--fact) are things the screen does not show, such as a warmup phase. A fact you do not "
                                    "mention on a check counts as 'no' when rules are fitted, and stays unknown when `judge` is asked.")
    lg.add_argument("values", nargs="*", help="what you saw, as name=value: spikes=3 batch_size=512 (a word is fine too: vendor=known)")
    lg.add_argument("--run", help="the run's name, for example r12 (default: the run of the last check)")
    lg.add_argument("--did", help='what you did, for example "Stop run"; --did nothing records leaving the run alone')
    lg.add_argument("--why", default="", help="optional: why, in your words")
    lg.add_argument("--fact", action="append", default=[], help="something true now that the screen does not show, for example --fact warmup (or warmup=no)")
    ig = sub.add_parser("ingest", help="bring in past checks from CSV (run,time,action plus readouts; blank action = nobody looked)")
    ig.add_argument("path", type=Path, help="a CSV with columns run, time, action and the readouts, or a metrics CSV when --checks is given")
    ig.add_argument("--checks", type=Path, help="a CSV of run, time, action: the moments you looked; each takes the latest metrics of that run at or before it")
    ig.add_argument("--run", help="the run's name when the file has no run column (default: the file name)")
    rl = sub.add_parser("relabel", help='give two names for one action the same name: playbook relabel "Killed it" "Stop run" (or nothing, for leaving the run alone)')
    rl.add_argument("old", help="the label to replace, in every stored check")
    rl.add_argument("new", help="the label to use instead")
    rv = sub.add_parser("review", help="read each learned rule in plain words and approve, edit, reject or skip it (unapproved rules never drive an answer)")
    rv.add_argument("--list", action="store_true", help="only list the rules and their status")
    rv.add_argument("--approve", type=int, nargs="+", metavar="N", help="approve these rules by the number --list shows, without questions")
    rv.add_argument("--approve-all", action="store_true", help="approve every rule without reading it (prints each one); needs --yes")
    rv.add_argument("--yes", action="store_true", help="with --approve-all: do not ask")
    am = sub.add_parser("agents-md", help="add to CLAUDE.md (or AGENTS.md), between playbook markers, the instruction to call the judge tool; it lists no rules, so it never goes stale")
    am.add_argument("path", nargs="?", type=Path, help="default: CLAUDE.md, or AGENTS.md if that is the one that exists")
    sa = sub.add_parser("sample", help="write about 100 SIMULATED checks to a CSV, to try the loop before using your own data")
    sa.add_argument("path", nargs="?", type=Path, default=Path("sample_checks.csv"), help="where to write it (default: sample_checks.csv; an existing file is never overwritten)")
    da = sub.add_parser("data", help="show everything stored (where, sizes, counts); --delete removes it, --delete-sample removes only the simulated sample")
    da.add_argument("--delete", action="store_true", help="delete the store's own files (asks you to type a word first)")
    da.add_argument("--delete-sample", action="store_true", help="delete the simulated sample checks and the rules learned while they were stored")
    da.add_argument("--delete-check", metavar="ID", help="delete one check, for example one logged by mistake (`log` prints its id)")
    da.add_argument("--yes", action="store_true", help="do not ask")
    mc = sub.add_parser("mcp", help="run the MCP server (stdio) so a coding agent can call judge and log_decision; --install prints the line that registers it with Claude Code")
    mc.add_argument("--install", action="store_true", help="only print the `claude mcp add` command; nothing is registered or changed")
    sub.add_parser("learn", help="fit rules from your logged checks and write judgment.json (nothing drives an answer until you approve it)")


ISSUES = "https://github.com/xiuruichen/workflow-to-playbook/issues"


def run(args, ask=input, say=print) -> int:
    if args.cmd == "hook":  # a hook fails open: whatever goes wrong, print nothing and let the engineer's work go on
        try:
            return _dispatch(args, ask, say)
        except Exception:  # noqa: BLE001
            return 0
    try:
        return _dispatch(args, ask, say)
    except (UserError, InputError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except EOFError:  # stdin is closed or empty (a script, NUL on Windows): whatever was saved before is kept
        print("The input ended while a question was waiting, so there is no keyboard to answer it. Anything already saved is kept; give the answers as arguments or run it in a terminal.", file=sys.stderr)
        return 1
    except OSError as exc:  # a folder given as a file, no permission, a full disk
        print(f"Cannot read or write a file ({exc.strerror or exc}: {getattr(exc, 'filename', None) or 'unknown file'}). Check the path and try again.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped. Anything already saved is kept.", file=sys.stderr)
        return 1
    except Exception as exc:  # last resort: one sentence, not a traceback (PLAYBOOK_DEBUG=1 shows it)
        if os.environ.get("PLAYBOOK_DEBUG"):
            raise
        print(f"Something unexpected went wrong ({type(exc).__name__}: {str(exc)[:120]}). Nothing else was changed. Please report it at {ISSUES} "
              "(describe the command, not your data); PLAYBOOK_DEBUG=1 shows the details.", file=sys.stderr)
        return 1


def _dispatch(args, ask, say) -> int:
    if args.cmd in code_cli.COMMANDS:
        return code_cli.run(args, ask, say)
    from . import store

    if args.cmd == "log":
        notes: list[str] = []
        rec = _log(args, ask, say, notes)
        say(f"Logged check {rec['id']} for run {rec['run']}: {rec['outcome']} (stored in {store.checks_path()}).")
        for note in notes:
            say(note)
        return 0
    if args.cmd == "ingest":
        from . import ingest

        say(ingest.ingest(args.path, args.checks, args.run).summary())
        return 0
    if args.cmd == "relabel":
        n, new = store.relabel(args.old, args.new)
        say(f"{n} check(s) changed from {args.old!r} to {'nothing (left alone)' if new == store.NONE else repr(new)}. The rules still use the old labels until you run `playbook learn`.")
        return 0
    if args.cmd == "learn":
        from . import learn

        learn.learn(say)
        return 0
    if args.cmd == "review":
        from . import coding, review

        if sum(map(bool, (args.list, args.approve, args.approve_all))) > 1:
            raise UserError("Use only one of --list, --approve and --approve-all. Nothing was changed.")
        if args.list:
            _list_rules(say)
        elif args.approve:
            review.approve(args.approve, say)
        elif args.approve_all:
            if not args.yes:
                raise UserError("--approve-all approves every rule without you reading it. Add --yes if that is what you want.")
            review.approve_all(say)
        elif sys.stdin is not None and sys.stdin.isatty():
            waiting = bool(coding.proposed())
            if waiting and coding.review(ask, say) == coding.QUIT:
                return 0
            if store.read_judgment() is not None or store.read_checks() or not waiting:  # the training-run review, exactly as before
                review.review_rules(ask, say)
        else:
            _list_rules(say)
            say("Not at a keyboard, so nothing was changed. Run `playbook review` in a terminal, or approve rules you have read by number: "
                "coding rules with `playbook approve 1 2`, training-run rules with `playbook review --approve 1 2`.")
        return 0
    if args.cmd == "sample":
        path = store.write_sample(args.path)
        say(f"Wrote {path}: about 100 SIMULATED checks over 10 runs (runs named sample-01 ...), made up by a script. They are not anyone's real decisions.\n"
            f"Next: playbook ingest {path}   then   playbook learn")
        return 0
    if args.cmd == "data":
        return _data(args, ask, say)
    if args.cmd == "judge-plain":
        return _judge(args, say)
    if args.cmd == "mcp":
        try:
            from . import mcp_server
        except ImportError as exc:
            raise UserError(f"The MCP package is missing ({exc.name}). Install it with: pip install mcp") from None
        if args.install:
            say(mcp_server.install_command())
            say("Run that line once in a terminal, then restart Claude Code. To remove it later: claude mcp remove playbook -s user")
            return 0
        return mcp_server.serve()
    if args.cmd == "agents-md":
        from . import review

        say(f"Wrote the instruction to call the judge tool to {review.write_agents_md(args.path)}. It lists no rules, so it never goes out of date.")
        return 0
    return 1


def _list_rules(say) -> None:
    """Both kinds of rule, each with the command that approves it: coding rules by `playbook approve N`, training-run rules by `playbook review --approve N`."""
    from . import coding, events as ev, review, store

    has_coding = any(g.status in ("proposed", "approved") for g in ev.read_guidance())
    if has_coding:
        coding.listing(say)
    if store.read_judgment() is not None or not has_coding:  # with nothing at all, this says what to run
        if has_coding:
            say("")
        review.listing(say)


def _log(args, ask, say, notes: list | None = None) -> dict:
    from . import store

    readouts, words = store.parse_assignments(args.values)
    if args.values and not readouts:
        raise UserError("A check needs at least one value that is a number, for example spikes=3. Words such as vendor=known are extra.")
    run_name, did, why = args.run, args.did, args.why
    last = store.last_check(run_name)
    try:
        if not readouts:  # no arguments: ask, offering the names used last time
            run_name = run_name or (last["run"] if last else ask("Run name (for example r12): ").strip())
            for name in (last or {}).get("readouts", {}):
                text = ask(f"{name} [last {last['readouts'][name]:g}, Enter to skip]: ").strip()
                if text:
                    r, w = store.parse_assignments([f"{name}={text}"])
                    readouts, words = {**readouts, **r}, {**words, **w}
            while text := ask("Anything else (name=value, Enter when done): ").strip():
                r, w = store.parse_assignments([text])
                readouts, words = {**readouts, **r}, {**words, **w}
        run_name = run_name or (last["run"] if last else None) or ask("Run name (for example r12): ").strip()
        did = did or ask("What did you do? (words, or 'nothing' if you left it alone): ").strip()
        if args.why == "" and not args.values and not args.did:
            why = ask("Why? (Enter to skip): ").strip()
    except (EOFError, OSError):  # no keyboard: stdin closed or captured
        raise UserError("Not enough to log a check, and there is no keyboard to ask. Give it all as arguments, for example: "
                        "playbook log --run r12 spikes=3 batch_size=512 --did \"Stop run\"") from None
    if notes is not None and (note := store.new_label_note(did)):  # said before the label is stored, so it is still new
        notes.append(note)
    return store.log_check(run_name, readouts, did, why, store.parse_facts(args.fact), words)


def _judge(args, say) -> int:
    """`playbook judge spikes=3 batch_size=512 [--run r12]`: the same function the MCP tool calls, with arguments that survive PowerShell's quoting."""
    import json

    from . import mcp_server, store

    readouts, words = store.parse_assignments(args.values)
    if not readouts:
        raise UserError("Give what you see as numbers, for example: playbook judge --run r12 spikes=3 batch_size=512")
    previous = store.parse_assignments([p for a in args.previously for p in a.split(",") if p])[0] if args.previously else None
    out = mcp_server.advise(readouts, args.run, words or None, store.parse_facts(args.fact) or None, previous, args.first_check, os.getcwd())
    if args.json:
        say(json.dumps(out))
        return 0
    say(f"Answer: {out['meaning'] if out['outcome'] == store.NONE else out['outcome']}")
    if out["suggested"]:
        say(f"The rule says: {mcp_server.MEANING if out['suggested'] == store.NONE else out['suggested']} (a suggestion, not an answer)")
    say(f"Why: {out['reason']}")
    if out.get("previous_check"):
        say(f"Previous check used: run {out['previous_check'].get('run', args.run)} at {out['previous_check']['at']}")
    if out["missing"]:
        say("Needed: " + "; ".join(out["missing"]))
    if out["unrecognised"] and "Not recognised" not in (out["note"] or ""):
        say("Not recognised: " + ", ".join(out["unrecognised"]))
    if out["note"]:
        say(out["note"])
    say("This is advice about one person's habits, not an instruction." + (" Ask the engineer." if out["outcome"] == "ask a human" else ""))
    return 0


def _data(args, ask, say) -> int:
    from . import store

    if sum(map(bool, (args.delete, args.delete_sample, args.delete_check))) > 1:
        raise UserError("Use only one of --delete, --delete-sample and --delete-check. Nothing was deleted.")
    if args.delete_check:
        c = store.delete_check(args.delete_check)
        say(f"Deleted check {c['id']} of run {c['run']} ({c['outcome']}). The rules still count it until you run `playbook learn`.")
        return 0
    if args.delete_sample:
        n = store.delete_sample()
        say(f"Removed {n} simulated sample check(s) and the rules learned from them. Your own checks, if any, are untouched; run `playbook learn` again to learn from them." if n
            else "There are no sample checks in the store.")
        return 0
    if not args.delete:
        for line in store.describe():
            say(line)
        return 0
    files = store._owned_files()
    if not files:
        say("Nothing is stored, so nothing was deleted.")
        return 0
    if not args.yes:
        for line in store.describe():
            say(line)
        if not (sys.stdin is not None and sys.stdin.isatty()):
            raise UserError("Not at a keyboard, so I did not delete anything. Add --yes to delete without being asked.")
        if ask("Type delete to remove these files (your own checks cannot be brought back): ").strip().lower() != "delete":
            say("Nothing was deleted.")
            return 0
    say("Deleted: " + ", ".join(store.delete_all()) + ". Other files in the folder were left alone.")
    return 0
