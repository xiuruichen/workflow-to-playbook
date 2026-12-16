"""Commands for decisions made in coding sessions: connect, scan, teach, doctor, and the hook Claude Code runs. Thin: each calls one function."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

def _number(text: str) -> int:
    if not (text.isascii() and text.isdigit() and 0 < int(text) < 10**6):
        raise argparse.ArgumentTypeError("a rule number is a whole number from 1, as `playbook review` shows")
    return int(text)


COMMANDS = ("connect", "disconnect", "scan", "teach", "doctor", "approve", "reject", "rules", "totals", "hook")


def add_parsers(sub) -> None:
    co = sub.add_parser("connect", help="start here: learn from your past Claude Code sessions and let Claude Code ask for your judgment")
    co.add_argument("--yes", action="store_true", help="do not ask before reading past sessions")
    co.add_argument("--exclude", action="append", default=[], metavar="FOLDER", help="a project folder (or its name) never to read; may be given more than once")
    co.add_argument("--include", action="append", default=[], metavar="FOLDER", help="let a project you left out earlier be read again")
    co.add_argument("--dry-run", action="store_true", help="show what would be read and installed, and change nothing")
    sub.add_parser("disconnect", help="remove the Claude Code plugin; what was learned is kept")
    sc = sub.add_parser("scan", help="read new decisions from the Claude Code sessions you agreed to")
    sc.add_argument("--again", action="store_true", help="read every session from the beginning (nothing is stored twice)")
    sc.add_argument("--quiet", action="store_true", help="print nothing unless something is wrong")
    te = sub.add_parser("teach", help='say a rule yourself: playbook teach "stop at 2 or more spikes unless the batch size just changed"')
    te.add_argument("text", nargs="+")
    te.add_argument("--yes", action="store_true", help="approve it as read, without asking")
    te.add_argument("--project", type=Path, help="only for this project folder (default: everywhere)")
    sub.add_parser("doctor", help="check that Claude Code, the plugin, the hooks and the stored files work; prints nothing private")
    sub.add_parser("totals", help="print only counts (sessions read, proposals, approved, rejected, pauses), to share how it went without sharing anything you wrote")
    sub.add_parser("rules", help="list the rules from your coding sessions with their numbers").add_argument("--all", action="store_true", help="also show proposals judged not to be working rules")
    for name in ("approve", "reject"):
        p = sub.add_parser(name, help=f"{name} proposed rules by the number `playbook review` shows")
        p.add_argument("numbers", type=_number, nargs="+")
    hk = sub.add_parser("hook", help="used by the Claude Code plugin")
    hk.add_argument("event")
    hk.add_argument("--home")
    hk.add_argument("--force", action="store_true")


def run(args, ask=input, say=print) -> int:
    """The errors are handled by beta_cli.run, which calls this."""
    if args.cmd in ("connect", "disconnect"):
        from . import connect

        if args.cmd == "connect" and args.yes and args.dry_run:
            say("--yes and --dry-run contradict each other: one changes things, the other changes nothing. Use one of them.")
            return 2
        return connect.connect(args.yes, args.exclude, args.dry_run, ask, say, include=args.include) if args.cmd == "connect" else connect.disconnect(say)
    if args.cmd == "scan":
        from . import coding

        return coding.scan(args.again, (lambda *_: None) if args.quiet else say)
    if args.cmd == "teach":
        from . import teach

        project = str(args.project or "")
        if project and not os.path.isdir(os.path.expanduser(project)):  # a name as `playbook connect` lists it, or a mistake
            from . import transcripts

            known = transcripts.projects()
            named = [p for p in known if project.lower().replace("\\", "/") in (p.name.lower(), p.cwd.lower().replace("\\", "/"))]
            if len(named) != 1:
                say(f"No folder or project is called {project}." if not named else f"{len(named)} projects are called {project}: give the folder.")
                if known and not named:
                    say(f"The projects are: {', '.join(sorted({p.name for p in known}))}.")
                say("Nothing was stored.")
                return 1
            project = named[0].cwd
        return teach.teach(" ".join(args.text), args.yes, project or None, ask, say)
    if args.cmd == "doctor":
        from . import doctor

        return doctor.doctor(say)
    if args.cmd == "totals":
        from . import coding

        return coding.totals(say)
    if args.cmd == "rules":
        from . import coding

        return coding.listing(say, bool(getattr(args, "all", False)))
    if args.cmd in ("approve", "reject"):
        from . import coding

        return coding.decide(args.numbers, "approved" if args.cmd == "approve" else "rejected", say)
    if args.cmd == "hook":
        try:  # a hook never fails: whatever goes wrong, nothing is printed and the exit code is 0
            from . import hooks

            return hooks._cli([args.event, *(["--home", args.home] if args.home is not None else []), *(["--force"] if args.force else [])])
        except BaseException:  # noqa: BLE001
            return 0
    return 1
