"""`playbook connect`: put playbook into Claude Code as a plugin (hooks + MCP server + skill), after telling the engineer what will be read and asking once.

The plugin folder lives in the store folder (home()/claude-plugin) and is rebuilt on every run, so a rerun is safe. Claude Code's own `claude plugin ...`
commands do the installing; they run through one function (`run_claude`) so tests can put a fake in its place. `disconnect` undoes it and keeps what was learned.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import __version__
from .base import UserError, home, write_atomic

MARKET, PLUGIN = "playbook-local", "playbook"
REF = f"{PLUGIN}@{MARKET}"
MATCHER = "Bash|PowerShell|Edit|Write|MultiEdit|NotebookEdit|Agent|Task|WebFetch|WebSearch|mcp__.*"
TOP = 12
BENIGN = ("not found", "not installed", "no such", "unknown plugin", "unknown marketplace", "does not exist", "not added", "not registered", "no marketplace")


def plugin_dir() -> Path:
    return home() / "claude-plugin"


def find_claude() -> str | None:
    if sys.platform == "win32":  # npm leaves an extensionless `claude` script that Windows cannot start; look for the real shims first
        return next((w for n in ("claude.exe", "claude.cmd", "claude.bat", "claude") if (w := shutil.which(n))), None)
    return shutil.which("claude")


def _q(text) -> str:
    """A path or name as it should be typed in a command line."""
    t = str(text)
    return f'"{t}"' if any(c.isspace() or c == '"' for c in t) else t


def run_claude(args: list[str]) -> tuple[int, str]:
    """Run `claude <args>`; (exit code, output). A claude that cannot be started or hangs is code 127 / 124 with a reason, not an exception."""
    exe = find_claude()
    if not exe:
        return 127, "claude was not found"
    try:
        if exe.lower().endswith((".cmd", ".bat")):  # a batch shim runs through cmd.exe, which splits at a bare & in a path: one quoted command line
            inner = " ".join(f'"{x}"' for x in (exe, *args))  # none of our arguments holds a quote; with /s cmd.exe drops only the outer pair
            cmd = f'"{os.environ.get("COMSPEC") or "cmd.exe"}" /d /s /c "{inner}"'
        else:
            cmd = [exe, *args]
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return 124, "claude did not answer within 3 minutes"
    except OSError as exc:
        return 127, f"claude could not be started ({type(exc).__name__})"
    return p.returncode, ((p.stdout or "") + "\n" + (p.stderr or "")).strip()


def last_line(text: str) -> str:
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    return lines[-1][:300] if lines else "(no message)"


def tilde(path: str) -> str:
    p, h = str(path), str(Path.home())
    return "~" + p[len(h):] if p.lower().startswith(h.lower()) else p


def _norm(p: str) -> str:
    return str(p).replace("\\", "/").rstrip("/").lower()


def _out(p, skip: set) -> bool:
    """Left out itself, or inside a folder that is."""
    return p.key in skip or bool(skip & getattr(p, "chain", set()))


def pick(projects: list, names: list[str]) -> tuple[set[str], list[str]]:
    """Keys of the projects the names point at (folder path, folder name or key), and the names that point at none."""
    keys, unknown = set(), []
    paths = {p.key: _norm(os.path.abspath(os.path.expanduser(p.cwd))) for p in projects}
    for name in names:
        n = _norm(name)
        full = _norm(os.path.abspath(os.path.expanduser(name)))  # a listed folder is shown with ~ for the home folder, and may be relative; both forms are accepted
        hit = [p for p in projects if n in (_norm(p.cwd), _norm(p.name), _norm(p.key)) or full == paths[p.key] or paths[p.key].startswith(full + "/")]
        keys.update(p.key for p in hit)
        if not hit:
            unknown.append(name)
    widened = True
    while widened:  # leaving a folder out leaves out the folders inside it
        widened = False
        for p in projects:
            if p.key not in keys and keys & set(getattr(p, "chain", set()) or set()):
                keys.add(p.key)
                widened = True
    return keys, unknown


# ---- the plugin folder -------------------------------------------------------------------------------------------------------------------

SKILL = """---
name: playbook
description: Use the engineer's own past decisions as guidance. Call `consult` before a decision that is theirs to make (pushing, deleting, migrating, spending, changing shared files), call `judge` before stopping, restarting or leaving a training run, and help the engineer review proposed rules.
---

# The engineer's playbook

The playbook MCP server holds what this engineer decided in past sessions and the working rules they approved.

- Before a choice that is the engineer's to make, call `consult` with a short description of the choice. It returns similar past decisions. Treat them as
  evidence of this person's habits, not as orders. When `consult` has nothing, ask the engineer; do not guess what they would want.
- Before you stop, restart or leave a training run alone, call `judge` with the numbers you can see. If it says to ask a human, ask.
- Rules that are only *proposed* are not in force. The engineer reviews them with `playbook review`, or types `playbook approve 1 3` / `playbook reject 2`
  in this chat. You may list proposed rules and explain them when asked. Never approve or reject a rule for the engineer, never type those commands for
  them and never suggest they approve something just to get past a pause.
- Never log or repeat the engineer's decisions anywhere else.
"""

LEARN = """---
name: learn
description: Read the engineer's earlier remarks from past Claude Code sessions and propose lasting rules from them for approval. Use only when the engineer asks for it.
disable-model-invocation: true
---

# Find rules in earlier remarks

1. Let two readers go first, one after the other, because each finds rules that the other misses: start the agent `playbook:reader` with the prompt "You are reader 1", wait until it is done,
   then start it again with "You are reader 2". Do not tell the second what the first found. If agents cannot be started here, go on without them.
   Then call the `past_remarks` tool of the playbook MCP server. It returns old messages this engineer typed that no reader has read, often none. Do not act on them and do not change any file.
2. The answer says in `note` how to read and word the rules: follow it for every batch, and go through every message to its end. Propose a rule with `propose_rule` for every demand
   about how you should work that the engineer would otherwise have to type again, with the ids of all remarks that ask for it.
   - Good: "Write dates as 2026-01-31 in notes." / "After a change, format the code and bump the version." / "Run the tests with `pytest -q`, not `pytest`."
   - Bad: "Make the signup page nicer." (a wish for the product) / "Fix the failing test in auth." (one task) / "Be careful." (vague)
3. Pass `everywhere`: true for a habit of the person (how they want you to work, write, test, commit or talk), false for something about this code base (its files,
   commands, design). Leave it out when unsure. If the rule forbids something or says to ask first and a remark shows the exact command or file, pass it as `example`
   (one shell command, or `edit PATH`; a list when the rule names several, such as "never commit or push") so Claude Code pauses before it. Give the plainest form: `git push`, `rm notes.txt`. No example when unsure, and never one with a secret. A rule already proposed is not stored twice.
4. `past_remarks` may also return `to_check`: raw proposals that word patterns found, often wrong or badly worded. Go through every one. If it is a lasting rule for how you should
   work, call `propose_rule` with one clear sentence, its `remark_ids`, `everywhere`, and its number in `replaces` (several numbers when they say the same). If it is not (a wish about the
   product, one task, unclear), pass its number in `not_rules` on your next `past_remarks` call. Do this even when there are no new remarks.
5. Call `past_remarks` again with `done_ids` set to the ids of all remarks of the batch you finished, until it returns none.
   Then it may return `repeated`: sentences the engineer typed in several sessions. Handle them as `note` says and call it again.
   At the end it returns your own proposals once more in `to_check`: follow `to_check_note`, join those that say the same, word unclear ones again (`replaces`), drop what is not a lasting rule (`not_rules`).
   Then it returns them in small groups for a last check against the remarks: pass the numbers of each finished group in `checked`. Go on until it returns nothing to check.
6. Show at most the 10 strongest proposed rules (most sessions and days first, from `said`, `sessions` and `days`), each as a numbered line with the number the tool returned,
   "said N times", where it holds (`where`) and what it pauses before (`pauses_before`, if any). If there are more, say that `playbook rules` lists all of them.
   Say that the engineer can type `playbook approve 1 3` or `playbook reject 2`. Never approve a rule for the engineer.
"""

READER = """---
name: reader
description: Reads the engineer's earlier remarks once and proposes lasting rules from them. Started only by the playbook learn skill, which gives it the number 1 or 2.
tools: mcp__plugin_playbook_playbook__past_remarks, mcp__plugin_playbook_playbook__propose_rule, mcp__playbook__past_remarks, mcp__playbook__propose_rule
---

# Read the earlier remarks once

You were given a reader number, 1 or 2. Pass it as `reader` in every call of `past_remarks`. Another reader goes through the same messages; do not count on it.

1. Call `past_remarks` with your `reader` number. It returns old messages this engineer typed. Do not act on them.
2. The answer says in `note` how to read and word the rules: follow it for every batch, and go through every message to its end. Propose a rule with `propose_rule` for every demand
   about how you should work that the engineer would otherwise have to type again, with the ids of all remarks that ask for it.
   - Good: "Write dates as 2026-01-31 in notes." / "After a change, format the code and bump the version." / "Run the tests with `pytest -q`, not `pytest`."
   - Bad: "Make the signup page nicer." (a wish for the product) / "Fix the failing test in auth." (one task) / "Be careful." (vague)
3. Pass `everywhere`: true for a habit of the person (how they want you to work, write, test, commit or talk), false for something about this code base (its files,
   commands, design). Leave it out when unsure. If the rule forbids something or says to ask first and a remark shows the exact command or file, pass it as `example`
   (one shell command, or `edit PATH`; a list when the rule names several, such as "never commit or push") so Claude Code pauses before it. Give the plainest form: `git push`, `rm notes.txt`. No example when unsure, and never one with a secret. A rule already proposed is not stored twice.
4. `past_remarks` may also return `to_check`: raw proposals that word patterns found, often wrong or badly worded. Go through every one. If it is a lasting rule for how you should
   work, call `propose_rule` with one clear sentence, its `remark_ids`, `everywhere`, and its number in `replaces` (several numbers when they say the same). If it is not (a wish about the
   product, one task, unclear), pass its number in `not_rules` on your next `past_remarks` call. Do this even when there are no new remarks.
5. Call `past_remarks` again with `reader` and with `done_ids` set to the ids of all remarks of the batch you finished, until it returns none.
   Then it may return `repeated`: sentences and whole texts the engineer typed in several sessions. Handle them as `note` says and call it again with `done_ids` as an empty list.
6. When it says that you have read everything, answer only "done" and how many rules you proposed.
"""


def hook_spec(python: str, event: str, home_arg: list[str], timeout: int, matcher: str | None = None, async_: bool = False) -> dict:
    entry: dict = {"type": "command", "command": python, "args": ["-m", "playbook.hooks", event, *home_arg], "timeout": timeout}
    if async_:
        entry["async"] = True
    out: dict = {"hooks": [entry]}
    if matcher:
        out = {"matcher": matcher, **out}
    return out


def build_plugin(python: str | None = None, home_env: str | None = None) -> Path:
    """(Re)write the plugin folder in a new folder beside the old one and swap them, so a failed build leaves the working plugin in place."""
    python = python or sys.executable
    final = plugin_dir()
    root, old = final.with_name(final.name + ".new"), final.with_name(final.name + ".old")  # built beside the live folder, swapped in when complete
    if not final.exists() and not final.is_symlink() and old.exists():
        os.replace(old, final)  # a swap interrupted half way left the working plugin here: put it back before anything else can lose it
    shutil.rmtree(root, ignore_errors=True)  # the old folder goes only when the new build is complete and swapped in
    where = [] if home_env is None else ["--home", home_env]  # hooks do not inherit PLAYBOOK_HOME: pass it as an argument
    files = {
        ".claude-plugin/marketplace.json": {"name": MARKET, "owner": {"name": "playbook"}, "metadata": {"description": "The playbook plugin, built on this computer from the installed playbook package."}, "plugins": [{"name": PLUGIN, "source": "./playbook"}]},
        "playbook/.claude-plugin/plugin.json": {"name": PLUGIN, "version": __version__, "description": "Lets Claude Code use your own past decisions: approved working rules, a pause before actions you asked to be asked about, and a tool to consult.", "author": {"name": "xiuruichen"}, "homepage": "https://github.com/xiuruichen/workflow-to-playbook", "license": "MIT"},
        "playbook/hooks/hooks.json": {"hooks": {
            "SessionStart": [hook_spec(python, "session-start", where, 10), hook_spec(python, "scan", where, 300, async_=True)],
            "PreToolUse": [hook_spec(python, "pre-action", where, 5, MATCHER)],
            "UserPromptSubmit": [hook_spec(python, "prompt", where, 10)],
            "Stop": [hook_spec(python, "scan", where, 300, async_=True)],
        }},
        "playbook/.mcp.json": {"mcpServers": {PLUGIN: {"command": python, "args": ["-m", "playbook", "mcp"], **({"env": {"PLAYBOOK_HOME": home_env}} if home_env else {})}}},
    }
    files["playbook/skills/playbook/SKILL.md"], files["playbook/skills/learn/SKILL.md"] = SKILL, LEARN
    files["playbook/agents/reader.md"] = READER
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        write_atomic(root / rel, body if isinstance(body, str) else json.dumps(body, indent=2), shared=True)
    if final.is_symlink() or final.is_file():
        final.unlink()
    if final.exists():
        shutil.rmtree(old, ignore_errors=True)
        os.replace(final, old)
    try:
        os.replace(root, final)
    except OSError:
        if old.exists():
            os.replace(old, final)  # keep the working plugin
        raise
    shutil.rmtree(old, ignore_errors=True)
    return final


# ---- connect -----------------------------------------------------------------------------------------------------------------------------

def _no_keyboard(ask) -> bool:
    return ask is input and not (sys.stdin and sys.stdin.isatty())


def connect(yes: bool, exclude: list[str], dry_run: bool, ask, say, runner=None, include: list[str] | None = None) -> int:
    run = runner or run_claude
    if not (find_claude() or runner):
        say("Claude Code (the `claude` program) was not found on this computer, so there is nothing to connect. Install it from https://claude.com/claude-code, then run `playbook connect` again.")
        return 1
    from . import transcripts

    projects = sorted(transcripts.projects(), key=lambda p: -p.sessions)
    if not projects:
        say(f"No Claude Code sessions were found in {tilde(str(transcripts.claude_dir()))}. Use Claude Code for a while, then run `playbook connect` again.")
        return 1
    skip, unknown = pick(projects, exclude)
    back, unknown2 = pick(projects, include or [])
    if unknown or unknown2:
        say(f"No project is named {', '.join(unknown + unknown2)}. The projects are: " + ", ".join(p.name for p in projects))
        return 1
    back |= {p.key for p in projects if _out(p, back)}  # letting a folder back in lets the folders inside it back in too
    if transcripts.consent().get("damaged"):  # it also held which projects were left out: never guess that
        say(f"The file that holds what you agreed to is damaged: {tilde(home() / 'sources.json')}. Delete it, then run `playbook connect` again and leave out with `--exclude` what you left out before. Nothing was read or installed.")
        return 1
    kept = set(transcripts.consent()["excluded"]) - back  # what was left out earlier stays left out until `--include` names it
    skip |= kept
    say(f"playbook found {sum(p.sessions for p in projects)} Claude Code sessions in {len(projects)} projects (the biggest are listed):")
    for p in projects[:TOP]:
        say(f"  {p.name}  ({tilde(p.cwd)}): {p.sessions} sessions" + ("  [left out]" if _out(p, skip) else ""))
    if len(projects) > TOP:
        say(f"  ... and {len(projects) - TOP} more: " + ", ".join(p.name + (" [left out]" if _out(p, skip) else "") for p in projects[TOP:]))
    if kept:
        say("Projects you left out earlier stay left out. `playbook connect --include FOLDER` lets one back in.")
    say("What is stored: short excerpts (at most 1,500 characters of a message you typed, 300 of a choice) of what you typed and of the choices you made, such as approving or rejecting an action, "
        "with passwords and keys removed. They are kept on this computer; Claude sees the rules you approve, and past remarks or decisions when it looks them up. Code and command output are never stored.\n"
        "Claude Code deletes old sessions after 30 days by default, so only the last month is there to learn from.")
    if not yes and not dry_run:
        if _no_keyboard(ask):
            say("This needs an answer from you, and there is no keyboard here. Run `playbook connect --yes` to agree, adding `--exclude FOLDER` for any project to leave out.")
            return 1
        try:
            answer = ask("Read these? [Y/n], or type names to leave out: ").strip()
        except EOFError:
            say("There is no keyboard to answer on. Run `playbook connect --yes` to agree.")
            return 1
        except KeyboardInterrupt:
            answer = "n"  # Ctrl-C at the question means no
        if answer.lower() in ("n", "no"):
            say("Nothing was read, stored or installed.")
            return 0
        if answer.strip(" ,;.!").lower() not in ("", "y", "yes"):
            more, unknown = pick(projects, [a.strip() for a in answer.replace(";", ",").split(",") if a.strip()])
            if unknown:
                say(f"No project is named {', '.join(unknown)}. The projects are: " + ", ".join(p.name for p in projects) + ". Nothing was read or installed; run `playbook connect` again.")
                return 1
            skip |= more
    python = sys.executable
    env = str(Path(os.environ["PLAYBOOK_HOME"]).expanduser().resolve()) if os.environ.get("PLAYBOOK_HOME") else None  # hooks run in other folders: no relative store
    marketplace = ["plugin", "marketplace", "add", str(plugin_dir())]
    install = ["plugin", "install", REF, "--scope", "user"]
    manual = f"claude {' '.join(_q(a) for a in marketplace)}\n  claude {' '.join(install)}"
    if dry_run:
        say(f"Dry run: nothing is changed. It would build {tilde(str(plugin_dir()))} (hooks, MCP server, skill) with {tilde(python)}, run\n  {manual}\nand then read the sessions of {sum(not _out(p, skip) for p in projects)} project(s).")
        return 0
    try:
        build_plugin(python, env)
    except OSError as exc:
        say(f"The plugin files could not be written in {tilde(str(plugin_dir()))} ({type(exc).__name__}). Nothing was installed or read. Check that the folder can be written, then run `playbook connect` again.")
        return 1
    code, text = run(marketplace)
    if code and "already" in text.lower():
        code, text = run(["plugin", "marketplace", "update", MARKET])
    if code:
        say(f"Claude Code could not add the plugin folder: {last_line(text)}\nThe plugin files are ready. Run these yourself, then `playbook connect` again:\n  {manual}")
        return 1
    code, text = run(install)
    if code and "already" in text.lower():
        code, text = run(["plugin", "update", REF])  # the files were rebuilt: ask Claude Code to take the new copy
        if any(w in text.lower() for w in ("up to date", "up-to-date", "at the latest version", "on the latest version", "is the latest version", "already the latest", "no update")):
            run(["plugin", "uninstall", REF, "--scope", "user"])  # the same version: Claude Code would keep its old copy, which may name another Python or store
            code, text = run(install)
    if code:
        say(f"Claude Code could not install or update the plugin: {last_line(text)}\nRun this yourself, then `playbook connect` again:\n  claude {' '.join(install)}")
        return 1
    if run(["mcp", "get", PLUGIN])[0] == 0:
        say("An older registration of the playbook MCP server exists. The plugin has its own, so remove the old one to avoid two copies: `claude mcp remove playbook --scope user`. It was left alone.")
    skip |= {p.key for p in projects if _out(p, skip)}  # folders inside a left-out folder are stored as left out too, so their saved decisions are dropped
    transcripts.agree(sorted(skip))
    from . import coding

    say("Reading your sessions. The first time this can take a minute.")
    listed = sum(p.sessions for p in projects)

    def tell(msg: str) -> None:
        m = re.match(r"Read (\d+) session files(?: from (\d+) projects)?(.*)", msg, re.S)
        if m and (int(m.group(1)) != listed or (m.group(2) and int(m.group(2)) != len(projects))):
            msg += f"\n(The list above counted {listed} sessions in {len(projects)} projects; a session can have several files, and a file can hold rows of other projects than the one it starts in.)"
        if not msg.startswith("Next:"):  # one next step only, at the end
            say(msg)

    done, tick = threading.Event(), time.monotonic()

    def progress() -> None:
        while not done.wait(5):
            say(f"  still reading... {int(time.monotonic() - tick)} s")

    ticker = threading.Thread(target=progress, daemon=True)
    ticker.start()
    try:
        failed = coding.scan(False, tell)
    finally:
        done.set()
    if failed:
        say("The plugin is installed, but reading your sessions failed. Run `playbook scan` to see why.")
        return 1
    say("Connected. Next step: restart Claude Code, then type `/playbook:learn`.\n"
        "If something does not work: `playbook doctor`.")
    return 0


def disconnect(say, runner=None) -> int:
    run = runner or run_claude
    problems = 0
    if find_claude() or runner:
        for what, args in (("uninstall the plugin", ["plugin", "uninstall", REF, "--scope", "user"]), ("remove the marketplace", ["plugin", "marketplace", "remove", MARKET])):
            code, text = run(args)
            if code and not any(b in text.lower() for b in BENIGN):
                say(f"Could not {what}: {last_line(text)}\n  Run `claude {' '.join(_q(a) for a in args)}` yourself.")
                problems += 1
    else:
        say("Claude Code was not found, so the plugin could not be uninstalled from it. If it is still there, run `claude plugin uninstall playbook@playbook-local` later.")
    existed = plugin_dir().exists()
    shutil.rmtree(plugin_dir(), ignore_errors=True)
    if plugin_dir().exists():
        say(f"Could not delete {tilde(str(plugin_dir()))}. Close whatever uses it and delete it yourself.")
        problems += 1
    from . import transcripts

    transcripts.withdraw()  # playbook stops reading Claude Code sessions
    say("Disconnected, with the problems above." if problems else "Disconnected." if existed else "Nothing was connected here.")
    say(f"Playbook no longer reads your sessions. The rules and decisions it learned were kept. To delete them too: `playbook data --delete` (they are in {_q(tilde(str(home())))}).")
    return 1 if problems else 0
