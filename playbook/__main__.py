"""Command-line interface.

    python -m playbook setup-local         # one-time: pick + download a local vision model
    python -m playbook run                 # record -> analyze -> playbook.md
    python -m playbook record              # record only
    python -m playbook import video.mp4    # build a playbook from an existing recording
    python -m playbook analyze [session]   # (re)analyze a session (default: latest)
    python -m playbook render [session]    # re-render playbook.md from playbook.json, no model calls
    python -m playbook export [session]    # agent-ready skill (SKILL.md + skill.json) from the playbook
    python -m playbook list                # list sessions (🔒 = archived)
    python -m playbook compact [session]   # compress + encrypt sessions into .pbx archives
    python -m playbook restore <session>   # decrypt + restore an archived session
    python -m playbook migrate             # move old sessions out of the project (OneDrive) folder
    python -m playbook key --export        # back up the archive key
    python -m playbook check               # is the model installed / reachable?
    python -m playbook labels              # export your step reviews (correct/wrong) to labels.csv
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import PROJECT_ROOT, get_settings
from .files import DataError


def _progress(frac: float, msg: str) -> None:
    bar = "#" * int(frac * 30)
    print(f"\r[{bar:<30}] {frac * 100:5.1f}%  {msg[:70]:<70}", end="", flush=True)
    if frac >= 1.0:
        print()


def _analyze_and_render(session: Path) -> int:
    from .analyzer import AnalysisError, analyze_session
    from .generator import write_playbook

    try:
        pb = analyze_session(session, progress=_progress)
    except AnalysisError as exc:
        print(f"\nAnalysis failed: {exc}", file=sys.stderr)
        return 1
    path = write_playbook(pb, session)
    print(f"\nPlaybook: {path}")
    print(f"  {len(pb.steps)} steps, {len(pb.review_steps)} need review")
    for s in pb.review_steps:
        why = "low confidence" if s.confidence < pb.threshold else "check"
        print(f"   ⚠ Step {s.index} @ {s.t_start:.0f}s ({why}, {s.confidence:.2f}): {s.title}")
    if get_settings().auto_compact == "after_analysis":
        _compact_one(session)
    return 0


def _compact_one(session: Path, video: str | None = None) -> int:
    from .archive import ArchiveError, compact

    try:
        res = compact(session, get_settings(), video=video, status=lambda m: print(f"  {m}"))
    except ArchiveError as exc:
        print(f"Could not archive {session.name}: {exc}", file=sys.stderr)
        return 1
    print(f"Archived {session.name} -> {res.archive}\n{res.report()}")
    return 0


def _auto_compact_idle() -> None:
    """AUTO_COMPACT=idle:<days>: archive sessions nobody has touched for a while."""
    from .archive import ArchiveError, compact_idle, idle_days

    s = get_settings()
    try:
        days = idle_days(s)
        if days is None:
            return
        for res in compact_idle(s, days, status=lambda m: print(m)):
            print(f"  archived {res.archive.name}: {res.before / 1e6:.1f} MB -> {res.after / 1e6:.1f} MB")
    except ArchiveError as exc:
        print(f"(Automatic archiving skipped: {exc})", file=sys.stderr)


def _list_line(path: Path) -> str:
    from .recorder import is_archived

    if not is_archived(path):
        status = "playbook" if (path / "playbook.md").exists() else "not analyzed"
        return f"   {path.name:<28} {status}"
    try:
        from .archive import summary

        info = summary(path)
        status = ("playbook" if info.get("analyzed") else "not analyzed") + (f" · {info['title']}" if info.get("title") else "")
    except Exception as exc:  # wrong key, damaged file
        status = f"(can't read: {exc})"
    return f"🔒 {path.stem:<28} {status}"


WHEEL_URL = f"https://github.com/xiuruichen/workflow-to-playbook/releases/download/v{__version__}/workflow_to_playbook-{__version__}-py3-none-any.whl"
BETA_ORDER = ("connect", "rules", "review", "approve", "reject", "teach", "scan", "doctor", "disconnect", "data", "sample", "log", "ingest", "learn", "judge", "relabel", "mcp", "agents-md")  # coding rules first, then training runs


def _order_help(p: argparse.ArgumentParser, sub) -> None:
    """The engineer-beta commands first, in the order a first run uses them; the recording tools of the research prototype listed after them in the epilog.
    (`_choices_actions` is the list argparse prints the commands from; every command still works.)"""
    by_name = {a.dest: a for a in sub._choices_actions}
    research = [(name, by_name[name].help or "") for name in sub.choices if name not in (*BETA_ORDER, "hook") and name in by_name]
    sub._choices_actions = [by_name[n] for n in BETA_ORDER if n in by_name]
    p.epilog = ("research tools (need the record extra, see the project README; each has --help):\n"
                + "\n".join(f"  {name:<12} {text.replace(chr(37) * 2, chr(37))}" for name, text in research))


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except DataError as exc:
        print(exc, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped. Anything already saved is kept.", file=sys.stderr)
        return 1


def _main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(
        prog="playbook", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Let your coding agent learn how you work: playbook finds the rules you state in your past Claude Code sessions, you approve them,\n"
                    "and Claude gets them in every new session. It also learns when you stop, restart or leave a training run alone.\n"
                    "The tool itself sends nothing anywhere. Start with: playbook connect")
    p.add_argument("--version", action="version", version=f"playbook {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command", title="commands")
    sl = sub.add_parser("setup-local", help="pick and download a local vision model that fits this computer")
    sl.add_argument("--model", help="model instead of the automatic choice: an Ollama tag (e.g. qwen3-vl:2b-instruct) or, with --runtime llama, qwen3-vl-2b")
    sl.add_argument("--yes", action="store_true", help="don't ask before downloading")
    sl.add_argument("--runtime", choices=["auto", "ollama", "llama"],
                    help="local server: llama (llama.cpp, faster on a CPU), ollama, or auto (default: LOCAL_RUNTIME)")
    sub.add_parser("run", help="record, then analyze and write the playbook")
    rc = sub.add_parser("record", help="record a session only")
    for sp in (sub.choices["run"], rc):
        sp.add_argument("--audio", action="store_true", help="think aloud: also record the microphone, to be transcribed on this machine")
    imp = sub.add_parser("import", help="create a playbook from an existing video file")
    imp.add_argument("video", type=Path)
    imp.add_argument("--no-analyze", action="store_true", help="only extract keyframes")
    for name in ("analyze", "render"):
        sp = sub.add_parser(name)
        sp.add_argument("session", nargs="?", default="latest", help="session id, path, or 'latest'")
    ex = sub.add_parser("export", help="write an agent-ready skill (SKILL.md + skill.json) from a session's playbook")
    ex.add_argument("session", nargs="?", default="latest", help="session id, path, or 'latest'")
    ex.add_argument("--out", type=Path, help="output folder (default: <session>/skill)")
    ex.add_argument("--judgment", nargs="*", metavar="SESSION",
                    help="also say when to act, learned from the decisions of these sessions (none listed: every session with decisions)")
    tr = sub.add_parser("transcribe", help="turn a session's recorded speech into words, on this machine, and add them to its decisions")
    tr.add_argument("session", nargs="?", default="latest", help="session id, path, or 'latest'")
    tr.add_argument("--model", default="base", help="faster-whisper model: tiny, base (default), small, medium, or a folder")
    tr.add_argument("--download", action="store_true", help="allow fetching the model once from Hugging Face (no audio is sent)")
    sub.add_parser("list", help="list recorded sessions")
    cp = sub.add_parser("compact", help="compress + encrypt sessions into .pbx archives")
    cp.add_argument("session", nargs="?", help="session id or path")
    cp.add_argument("--all", action="store_true", help="every session that isn't archived yet")
    cp.add_argument("--idle-days", type=float, help="sessions not touched for this many days")
    cp.add_argument("--video", choices=["compress", "original", "drop"], help="how to store the video (default: ARCHIVE_VIDEO)")
    cp.add_argument("--bench", action="store_true", help="measure compression on a copy; the session is left as is")
    rs = sub.add_parser("restore", help="decrypt + restore an archived session")
    rs.add_argument("session", help="session id or path to the .pbx")
    mg = sub.add_parser("migrate", help="move sessions from the old project-folder location to the local data folder")
    mg.add_argument("--no-compact", action="store_true", help="move without archiving")
    ky = sub.add_parser("key", help="show, back up or import the archive encryption key")
    ky.add_argument("--export", action="store_true", help="print the key so you can store it somewhere safe")
    ky.add_argument("--import", dest="import_key", metavar="BACKUP", help="install a key printed by --export")
    sub.add_parser("check", help="test that the vision model is reachable")
    lab = sub.add_parser("labels", help="export reviewed steps (correct/wrong) as training data for calibration")
    lab.add_argument("--out", type=Path, default=Path("labels.csv"))
    dc = sub.add_parser("decisions", help="log what was on screen at each pause and what you did next (one session)")
    dc.add_argument("session", nargs="?", default="latest", help="session id, path, or 'latest'")
    dc.add_argument("--navigation", default="", help="comma-separated words on controls that only move to the next item (e.g. 'Next run,Next'); clicking one is not an action")
    dc.add_argument("--dwell", type=float, default=None, help="shortest pause (seconds) that counts as a look; default 8")
    dc.add_argument("--chart", default="", help="x1,y1,x2,y2 of one line chart in keyframe pixels: its shape becomes features (plateau, slope, spikes, noise)")
    ind = sub.add_parser("induce", help="fit a readable rule to the decisions of several sessions and list the ones it can't explain")
    ind.add_argument("sessions", nargs="*", help="session ids or paths (default: every session with decisions)")
    ind.add_argument("--ratios", action="store_true", help="always add ratios of readouts (errors/requests) as features (the default already tries them and keeps them when they clearly help)")
    ind.add_argument("--plain", action="store_true", help="fit the plain tree only, without the automatic choice between ratio features, a lookahead tree and a rule list")
    ind.add_argument("--without", choices=["context", "none"], help="ablation: fit without cross-session context, or without the non-action decisions")
    el = sub.add_parser("elicit", help="answer questions about the decisions the fitted rule can't explain, then refit")
    el.add_argument("--llm", action="store_true", help="a local model writes the questions and reads your answers (needs the local model)")
    el.add_argument("--questions", default="v0_open", help="question strategy for --llm (see playbook/interview_prompts.py), or 'template'")
    el.add_argument("sessions", nargs="*", help="session ids or paths (default: every session with decisions)")
    md = sub.add_parser("ml-demo", help="fast simulation: ML engineers triaging runs (senior vs junior, 4 difficulty tiers); writes AGENTS.md files")
    md.add_argument("--out", type=Path, default=Path("ml-demo"))
    md.add_argument("--seeds", type=int, default=3)
    rp = sub.add_parser("replay", help="test whether the judgment calls reproduce your later decisions (fit on the earliest 70%%)")
    rp.add_argument("sessions", nargs="*", help="session ids or paths (default: every session with decisions)")
    rp.add_argument("--model", action="store_true", help="also ask the local model to decide with and without the judgment section (slow on a laptop)")
    jd = sub.add_parser("judge", help="ask the learned rules about one situation: playbook judge spikes=3 batch_size=512 (the same answer the agent's tool gives)")
    jd.add_argument("--rules", type=Path, default=None, help="a skill.json written by `export --judgment` (or a judgment JSON); default: the rules `playbook learn` wrote")
    jd.add_argument("values", nargs="*", help="what you see, as name=value: spikes=3 batch_size=512 (a word is fine too: vendor=known). Works in every shell, unlike JSON")
    jd.add_argument("--run", help="the run's name: its last logged check is the previous one")
    jd.add_argument("--previous-values", "--previously", action="append", default=[], dest="previously", metavar="NAME=VALUE[,NAME=VALUE]", help="the readouts at the previous check instead of looking it up: --previous-values spikes=1,batch_size=256 (or repeat the flag)")
    jd.add_argument("--fact", action="append", default=[], help="something you state that the screen does not show, for example --fact warmup=no")
    jd.add_argument("--json", action="store_true", help="print the answer as JSON")
    jd.add_argument("--readouts", default=None, help='(older form, used with --rules) numbers on screen now, as JSON, e.g. \'{"spikes": 2, "batch_size": 512}\'')
    jd.add_argument("--cats", default="{}", help='words on screen now, as JSON, e.g. \'{"vendor": "known"}\'')
    jd.add_argument("--previous", default=None, help="the readouts at the previous check, as JSON, for the rules about change")
    jd.add_argument("--facts", default="{}", help='things you state that the screen does not show, as JSON, e.g. \'{"warmup": false}\' (a fact not given is unknown, not false)')
    jd.add_argument("--first-check", action="store_true", help="no check came before this one: changes count as 0")
    jd.add_argument("--policy", choices=["strict", "research"], default="strict",
                    help="strict (default): ask a human when something needed is missing, thin, unreviewed or out of range; research: the convention the published numbers used")
    pl = sub.add_parser("pilot", help="a pilot with a real person: make the case page, then turn their log into a report")
    pl.add_argument("action", choices=["make", "report", "elicit"], help="make: write the offline page; report: read the downloaded log; elicit: answer the questions about the choices the rule cannot explain")
    pl.add_argument("path", nargs="?", type=Path, help="report: the pilot_log.json the page downloaded")
    pl.add_argument("--theme", choices=["run", "invoice", "ticket", "curve"], default="run")
    pl.add_argument("--cases", type=int, default=60)
    pl.add_argument("--seed", type=int, default=7)
    pl.add_argument("--llm", action="store_true", help="elicit: a local model writes the questions and reads your answers")
    pl.add_argument("--questions", default="v0_open", help="elicit --llm: question strategy (see playbook/interview_prompts.py), or 'template'")
    pl.add_argument("--ratios", action="store_true", help="report/elicit: also try ratios of readouts as features")
    pl.add_argument("--out", type=Path, help="make: page path (default pilot.html); report: report path (default pilot_report.md)")
    from . import beta_cli

    beta_cli.add_parsers(sub)
    _order_help(p, sub)
    args = p.parse_args(argv)
    if args.cmd == "judge" and args.rules is None and args.readouts is None:
        args.cmd = "judge-plain"  # the plain-arguments form, same function as the MCP tool
    if args.cmd in beta_cli.COMMANDS:  # the engineer beta runs on the core install: dispatched before anything that needs OpenCV
        return beta_cli.run(args)

    if args.cmd == "ml-demo":
        from . import mlsim

        print(mlsim.write_demo(args.out, args.seeds))
        print(f"\nWrote {args.out}/report.md, AGENTS.senior.md, AGENTS.junior.md")
        return 0

    if args.cmd == "judge":
        import json as _json

        from .judgment import InputError, judge

        def _load(text: str, what: str):
            try:
                return _json.loads(text)
            except ValueError as exc:
                raise InputError(f"{what} is not valid JSON ({exc}); in a shell, wrap it in single quotes") from None

        try:
            rules_file = args.rules
            if rules_file is None:
                from . import store

                rules_file = store.judgment_path()
            try:
                raw = _json.loads(rules_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise InputError(f"cannot read the rules file {rules_file}: {exc}. Run `playbook learn` first, or pass --rules.") from None
            judgment = raw.get("judgment", raw) if isinstance(raw, dict) else {}
            if not isinstance(judgment, dict) or "rules" not in judgment:
                print("No decision rules in that file: export with `python -m playbook export --judgment`.", file=sys.stderr)
                return 1
            out = judge(judgment, _load(args.readouts, "--readouts"), _load(args.cats, "--cats"), _load(args.previous, "--previous") if args.previous else None,
                        facts=_load(args.facts, "--facts"), first_check=args.first_check, policy=args.policy)
        except InputError as exc:
            print(f"judge: {exc}", file=sys.stderr)
            return 1
        except (KeyError, TypeError, AttributeError) as exc:
            print(f"judge: the rules file is not a well-formed judgment ({type(exc).__name__}: {exc}).", file=sys.stderr)
            return 1
        print(_json.dumps(out))
        return 0
    try:
        from .recorder import import_video, is_archived, list_sessions, record_session, resolve_session
    except ImportError as exc:  # the light install has no OpenCV, screen capture or OCR
        print(f"This command needs the recording tools ({exc.name or exc}), which the light install leaves out. "
              f"Install them with: pip install \"workflow-to-playbook[record] @ {WHEEL_URL}\" (the package is not on PyPI)", file=sys.stderr)
        return 1

    settings = get_settings()
    if args.cmd == "setup-local":
        from .local_setup import setup

        return setup(settings, model=args.model, assume_yes=args.yes, runtime=args.runtime)
    if args.cmd in ("run", "record", "import", "analyze", "list"):
        _auto_compact_idle()
    if args.cmd in ("run", "record"):
        if args.cmd == "run":
            from .backend import resolve_backend
            from .security import SecurityError

            try:
                backend = resolve_backend(settings)
            except SecurityError as exc:
                print(exc, file=sys.stderr)
                return 1
            if backend.local:  # find out before recording, not after
                from .local_setup import preflight

                if why := preflight(settings):
                    print(why, file=sys.stderr)
                    return 1
        if args.audio:
            settings = settings.model_copy(update={"capture_audio": True})
        from .speech import SpeechError

        try:
            session = record_session(settings)
        except SpeechError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"Session saved: {session}")
        return _analyze_and_render(session) if args.cmd == "run" else 0
    if args.cmd == "import":
        if not args.video.is_file():
            print(f"No such file: {args.video}", file=sys.stderr)
            return 1
        session = import_video(args.video, settings, progress=_progress)
        print(f"\nSession created: {session}")
        return 0 if args.no_analyze else _analyze_and_render(session)
    if args.cmd == "analyze":
        return _analyze_and_render(resolve_session(args.session, settings))
    if args.cmd == "render":
        from .generator import render_session

        print(render_session(resolve_session(args.session, settings)))
        return 0
    if args.cmd == "export":
        from .models import Playbook
        from .skill import write_skill

        session = resolve_session(args.session, settings)
        pb = Playbook.load(session)
        judgment = None
        if args.judgment is not None:
            from . import elicit
            from .decisions import has_saved, pool
            from .skill import build_judgment

            dirs = [resolve_session(x, settings) for x in args.judgment] if args.judgment else list_sessions(settings)
            dirs = [d for d in dirs if args.judgment or has_saved(d)]
            judgment = build_judgment(pool(dirs), elicit.load_answers(settings.data_dir / "elicited.jsonl"))
            if judgment is None:
                print("Fewer than 6 decisions found; exporting without judgment calls.", file=sys.stderr)
        path = write_skill(pb, args.out or session / "skill", judgment)
        print(path)
        if open_steps := [s for s in pb.review_steps if s.review != "wrong"]:
            print(f"  {len(open_steps)} step(s) still need human review; the skill asks a human to confirm them first.")
        return 0
    if args.cmd == "transcribe":
        from .decisions import load_decisions, save_decisions
        from .speech import SpeechError, attach, transcribe

        session = resolve_session(args.session, settings)
        try:
            words = transcribe(session, args.model, args.download)
        except SpeechError as exc:
            print(exc, file=sys.stderr)
            return 1
        log = session / "decisions.jsonl"
        if log.is_file():
            save_decisions(attach(load_decisions(log), session), log)
        print(f"{len(words)} word(s) written to {session / 'transcript.json'}" + ("; decisions updated." if log.is_file() else "."))
        return 0
    if args.cmd == "decisions":
        from .decisions import build_decisions, save_decisions

        session = resolve_session(args.session, settings)
        kw = {"navigation": tuple(w.strip() for w in args.navigation.split(",") if w.strip())}
        if args.dwell is not None:
            kw["dwell_min_s"] = args.dwell
        if args.chart:
            parts = [v.strip() for v in args.chart.split(",")]
            region = tuple(int(v) for v in parts) if len(parts) == 4 and all(v.isdecimal() for v in parts) else None
            if region is None or region[2] - region[0] < 20 or region[3] - region[1] < 20:
                print("--chart needs x1,y1,x2,y2 as whole pixels, at least 20 wide and 20 high.", file=sys.stderr)
                return 1
            kw["chart_region"] = region
        found = build_decisions(session, **kw)
        if args.chart and found and not any(d.chart for d in found):
            print("No coloured line found in the --chart region: check the coordinates.", file=sys.stderr)
        save_decisions(found, session / "decisions.jsonl")
        for d in found:
            print(f"{d.t0:7.1f}s  paused {d.dwell_s:5.1f}s  saw {d.readouts or 'no labelled numbers'}{f'  chart {d.chart}' if d.chart else ''}  then: {d.outcome}" + (f'  said: "{d.said}"' if d.said else ""))
        print(f"{len(found)} decision(s) written to {session / 'decisions.jsonl'}")
        return 0
    if args.cmd == "pilot":
        from . import pilot

        if args.action == "make":
            out = args.out or Path("pilot.html")
            out.write_text(pilot.render_html(pilot.make_cases(args.theme, args.cases, args.seed), args.theme, args.seed), encoding="utf-8")
            print(f"Wrote {out}. Open it in a browser (full screen is nice), do the {args.cases} cases, then download the log.")
            return 0
        if args.path is None or not args.path.is_file():
            print("Give the pilot_log.json the page downloaded.", file=sys.stderr)
            return 1
        decisions, raw = pilot.load_log(args.path)
        if args.ratios:
            from .decisions import add_ratios

            add_ratios(decisions)
        if args.action == "elicit":
            from contextlib import ExitStack

            with ExitStack() as stack:
                chat = None
                if args.llm:
                    from .interview import local_chat

                    chat = local_chat(stack, settings)
                result = pilot.ask_loop(decisions, args.path.with_name("pilot_answers.jsonl"), chat=chat, strategy=args.questions,
                                        curves={f"case{c['index']:03d}": c["series"] for c in raw["cases"] if c.get("series")})
            for label in ("before", "after"):
                r = result[label]
                print(f"\nRule {label} your answers ({r['accuracy']:.0%} of cases, {r['unexplained']} unexplained):")
                for line in r["rule"]:
                    print(f"  {line}")
            return 0
        out = args.out or Path("pilot_report.md")
        out.write_text(pilot.report(decisions, raw), encoding="utf-8")
        print(f"Wrote {out}")
        return 0
    if args.cmd == "induce":
        from . import induce
        from .decisions import has_saved, pool
        from .knowledge import classify_decision

        dirs = [resolve_session(x, settings) for x in args.sessions] if args.sessions else list_sessions(settings)
        dirs = [d for d in dirs if args.sessions or has_saved(d)]
        decisions = pool(dirs)
        if args.ratios:
            from .decisions import add_ratios

            add_ratios(decisions)
        if len(decisions) < 6:
            print(f"Only {len(decisions)} decision(s); need about 6 or more to fit a rule (20-40 is better).", file=sys.stderr)
            return 1
        if args.plain or args.without:
            tree = induce.fit(decisions)
            fits, lines = induce.accuracy(tree, decisions), induce.rules(tree)
            train, test = induce.holdout_accuracy(decisions)
        else:  # tries ratios, a lookahead tree and a rule list, and keeps one only if it clearly predicts better
            auto = induce.fit_auto(decisions)
            decisions, tree = auto.prepare(decisions), auto.model
            fits, lines = auto.accuracy(decisions), auto.rules()
            cut = max(1, int(len(decisions) * 0.7))
            train, test = auto.accuracy(decisions[:cut]), induce.fit_auto(decisions[:cut]).accuracy(decisions[cut:])
            print(f"Chose: {auto.choice} (cross-validated accuracy {auto.cv.get(('ratios' if auto.ratios else 'plain') + '/' + auto.kind)}, plain tree {auto.cv.get('plain/tree')}).")
        print(f"{len(decisions)} decisions from {len(dirs)} session(s). Fitted rule (matches {fits:.0%} of them):")
        for line in lines:
            print(f"  {line}")
        print(f"Fit on the earliest 70%: {train:.0%} on those, {test:.0%} on the later ones.")
        if args.without:
            ab = induce.holdout(decisions, without=args.without)
            print(f"Ablation (without {args.without}): {ab['train_accuracy']:.0%} on the earliest 70%, {ab['test_accuracy']:.0%} on the later ones.")
            for line in ab["rule"]:
                print(f"  {line}")
        odd = induce.disagreements(decisions)
        print()
        print(f"{len(odd)} decision(s) the rule can't explain. Ask the person why:")
        for d, guess in odd:
            c = classify_decision(d, induce.path_features(tree, d), rule_gets_it_right=False)
            print(f"  {d.session} @ {d.t1:.0f}s  did: {d.outcome}; rule expected: {guess}; saw {d.readouts}{f'  chart {d.chart}' if d.chart else ''}  [{c.observability}, tacit {c.tacit_score}/4]")
            if d.said:
                print(f'      said: "{d.said}"')
        from .speech import said_against_fit

        for line in said_against_fit(decisions, induce.features_used(tree)):
            print(line)
        return 0
    if args.cmd == "elicit":
        from . import elicit
        from .decisions import has_saved, pool

        dirs = [resolve_session(x, settings) for x in args.sessions] if args.sessions else list_sessions(settings)
        dirs = [d for d in dirs if args.sessions or has_saved(d)]
        decisions = pool(dirs)
        if len(decisions) < 6:
            print(f"Only {len(decisions)} decision(s); need about 6 or more to fit a rule.", file=sys.stderr)
            return 1
        store = settings.data_dir / "elicited.jsonl"
        answers = elicit.load_answers(store)
        elicit.apply_answers(decisions, answers)
        if args.llm:
            from contextlib import ExitStack

            from . import interview

            saved = list(answers)
            print(f"{len(decisions)} decisions; a model will ask about the ones the rule can't explain. Press Enter to skip a question.\n")

            def keep(turn, ans):
                saved.append(ans)
                elicit.save_answers(saved, store)

            try:
                with ExitStack() as stack:
                    interview.run_interview(decisions, lambda text, ctx: input("> "), interview.local_chat(stack, settings), args.questions, say=print, on_turn=keep)
            except (EOFError, KeyboardInterrupt):
                print("\nStopped; answers so far are saved.")
            result = interview.effect(pool(dirs), saved)
            for label in ("before", "after"):
                r = result[label]
                print(f"\nRule {label} your answers ({r['accuracy']:.0%} of decisions, {r['unexplained']} unexplained):")
                for line in r["rule"]:
                    print(f"  {line}")
            print(f"\nAnswers are in {store}")
            return 0
        questions = elicit.build_questions(decisions)
        print(f"{len(decisions)} decisions; the rule can't explain {len(questions)}. Press Enter to skip a question.\n")
        try:
            for q in questions:
                if any(a.key == elicit.key(q.decision) for a in answers):
                    continue
                print(q.text())
                reason = input("> ").strip()
                if not reason:
                    print()
                    continue
                fact = elicit.ask_fact(input, print, decisions)
                also: list[str] = []
                if fact:
                    cands = elicit.tag_candidates(q, questions)
                    for i, c in enumerate(cands, 1):
                        print(f"  {i}. {c.session} @ {c.t1:.0f}s did {c.outcome}, saw {c.readouts}")
                    picks = input("Did it also hold for any of these? Numbers separated by commas: ").strip()
                    also = [elicit.key(cands[int(n) - 1]) for n in picks.replace(" ", "").split(",")
                            if n.isdigit() and 0 < int(n) <= len(cands)]
                answers.append(elicit.Answer(q.decision.session, q.decision.t1, reason, fact, also))
                elicit.save_answers(answers, store)
                print()
        except (EOFError, KeyboardInterrupt):
            print("\nStopped; answers so far are saved.")
        fresh = pool(dirs)
        result = elicit.effect(fresh, answers)
        for label in ("before", "after"):
            r = result[label]
            print(f"\nRule {label} your answers ({r['accuracy']:.0%} of decisions, {r['unexplained']} unexplained):")
            for line in r["rule"]:
                print(f"  {line}")
        print(f"\nAnswers are in {store}")
        return 0
    if args.cmd == "replay":
        from contextlib import ExitStack

        from . import elicit, replay
        from .decisions import has_saved, pool

        dirs = [resolve_session(x, settings) for x in args.sessions] if args.sessions else list_sessions(settings)
        dirs = [d for d in dirs if args.sessions or has_saved(d)]
        decisions = pool(dirs)
        answers = elicit.load_answers(settings.data_dir / "elicited.jsonl")
        procedure = ""
        with ExitStack() as stack:
            chat = None
            if args.model:
                from .analyzer import VisionClient

                vc = VisionClient(settings)
                if vc.backend.server is not None:
                    from .llama_runtime import serving

                    stack.enter_context(serving(settings, vc.backend.server, status=print))
                chat = vc.chat
                with_playbook = next((d for d in dirs if (d / "playbook.json").is_file()), None)
                if with_playbook:
                    from .models import Playbook
                    from .skill import render_skill_md

                    procedure = render_skill_md(Playbook.load(with_playbook))
            try:
                out = replay.run(decisions, answers, chat, procedure)
            except ValueError as exc:
                print(exc, file=sys.stderr)
                return 1
        print(f"Fit on {out['train']} earlier decisions, replayed {out['test']} later ones.")
        print(f"{'decider':<16} {'agree':>6} {'ask human':>10} {'agree if answered':>18} {'wrong actions':>14} {'missed actions':>15}")
        for name, r in out["arms"].items():
            ans = "-" if r["agreement_when_answered"] is None else f"{r['agreement_when_answered']:.0%}"
            print(f"{name:<16} {r['agreement']:>6.0%} {r['ask_human']:>10} {ans:>18} {r['wrong_actions']:>14} {r['missed_actions']:>15}")
        return 0
    if args.cmd == "labels":
        from .labels import export_labels

        n = export_labels(list_sessions(settings), args.out)
        print(f"Wrote {n} reviewed step(s) to {args.out}")
        return 0
    if args.cmd == "compact":
        if args.bench:
            from .archive import bench

            target = resolve_session(args.session or "latest", settings)
            print(bench(target, settings, status=lambda m: print(f"  {m}")))
            return 0
        if args.idle_days is not None:
            from .archive import compact_idle

            n = len(compact_idle(settings, args.idle_days, status=print))
            print(f"Archived {n} session(s).")
            return 0
        targets = ([s for s in list_sessions(settings) if not is_archived(s)] if args.all
                   else [resolve_session(args.session or "latest", settings, restore=False)])
        if not targets:
            print("Nothing to archive.")
        rc = 0
        for t in targets:
            if is_archived(t):
                print(f"{t.stem} is already archived.")
                continue
            rc |= _compact_one(t, args.video)
        return rc
    if args.cmd == "restore":
        from .archive import ArchiveError

        try:
            print(f"Restored: {resolve_session(args.session, settings)}")
        except (ArchiveError, FileNotFoundError) as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if args.cmd == "migrate":
        from .archive import migrate

        old = [PROJECT_ROOT / "sessions"]
        n = migrate(settings, old, compact_after=not args.no_compact)
        old_cache = PROJECT_ROOT / ".cache"
        if old_cache.exists() and old_cache.resolve() != settings.cache_dir.resolve():
            import shutil

            settings.cache_dir.mkdir(parents=True, exist_ok=True)
            for f in old_cache.glob("*.json"):
                if not (settings.cache_dir / f.name).exists():
                    shutil.move(str(f), str(settings.cache_dir / f.name))
            print(f"Moved the response cache to {settings.cache_dir}")
        print(f"Moved {n} session(s) to {settings.sessions_dir}.")
        print("If the old folder was in OneDrive/Dropbox, the cloud service may still keep copies in its "
              "recycle bin / version history: empty those too.")
        return 0
    if args.cmd == "key":
        from .archive import ArchiveError, default_key, import_key

        try:
            if args.import_key:
                k = import_key(args.import_key)
                print(f"Imported archive key {k.key_id}.")
                return 0
            k = default_key(settings, create=args.export)
        except ArchiveError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"Archive key {k.key_id} ({'OS keyring' if k.kind == 'keyring' else 'ARCHIVE_PASSPHRASE'})")
        if args.export and k.kind == "keyring":
            print("Backup (anyone with this can decrypt your archives; store it like a password):")
            print(k.export())
        return 0
    if args.cmd == "check":
        from .analyzer import AnalysisError, check_models
        from .backend import resolve_backend
        from .security import SecurityError

        try:
            backend = resolve_backend(settings)
        except SecurityError as exc:
            print(exc, file=sys.stderr)
            return 1
        if backend.local:
            from .local_setup import status

            lines = status(settings)
            print("\n".join(lines))
            return 0 if all(not ln.startswith("FAIL") for ln in lines) else 1
        try:
            results = check_models(settings)
        except AnalysisError as exc:
            print(exc, file=sys.stderr)
            return 1
        for model, ok, detail in results:
            mark = "OK  " if ok else "FAIL"
            star = "  <- GEMINI_MODEL" if model == settings.gemini_model else ""
            print(f"{mark} {model:<28} {detail}{star}")
        working = [m for m, ok, _ in results if ok]
        if not working:
            print("\nNo model works right now. Free-tier quotas reset daily (midnight Pacific).")
            return 1
        if settings.gemini_model not in working:
            print(f"\nTip: set GEMINI_MODEL={working[0]} in .env (the analyzer also falls back automatically).")
        return 0
    if args.cmd == "list":
        print(f"Sessions in {settings.sessions_dir}:")
        for s in list_sessions(settings):
            print(_list_line(s))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
