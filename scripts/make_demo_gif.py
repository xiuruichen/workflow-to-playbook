"""Render docs/demo.gif from a real run of playbook on made-up Claude Code sessions.

Usage: python scripts/make_demo_gif.py [--out docs/demo.gif]

Needs Pillow (in the `record` extra) and a POSIX terminal (it answers `playbook connect` through a pseudo-terminal). Everything runs in a
temporary folder with its own PLAYBOOK_HOME, CLAUDE_CONFIG_DIR and HOME, so your own sessions and rules are never read or changed. The sessions
are invented (tests/claude_sessions.py builds them); every line of output in the GIF is what the commands and the hook printed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from tests.claude_sessions import Session  # noqa: E402

DAY = 86_400
START = 1_795_000_000.0  # late November 2026

# ---- the made-up sessions ------------------------------------------------------------------------------------------------------------------


def write_sessions(claude: Path) -> None:
    """Three habits said again and again across five sessions in two projects."""
    s = Session(claude, cwd="/work/shop", sid="s1", start=START)
    s.say("add a size filter to the product list. use pnpm, not npm")
    s.call("Bash", {"command": "pnpm test"}, "approved")
    s.say("never push to main, open a branch")
    s.write()
    s = Session(claude, cwd="/work/shop", sid="s2", start=START + 2 * DAY)
    s.say("fix the rounding bug in checkout. use pnpm, not npm")
    s.call("Bash", {"command": "git push origin main"}, "rejected", feedback="never push to main, open a branch")
    s.write()
    s = Session(claude, cwd="/work/shop", sid="s3", start=START + 3 * DAY)
    s.say("bump the image library. use pnpm, not npm")
    s.write()
    s = Session(claude, cwd="/work/blog", sid="b1", start=START + 4 * DAY)
    s.say("draft the release notes")
    s.say("never push to main, open a branch")
    s.write()
    s = Session(claude, cwd="/work/blog", sid="b2", start=START + 5 * DAY)
    s.say("fix the broken links on the about page")
    s.write()


# ---- running the real commands ---------------------------------------------------------------------------------------------------------------


def run(env: dict, cwd: Path, *args: str, stdin: str = "") -> str:
    done = subprocess.run([sys.executable, *args], cwd=cwd, env=env, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=300)
    if done.returncode != 0 or "Traceback" in done.stderr:
        raise SystemExit(f"`{' '.join(args)}` failed:\n{done.stdout}\n{done.stderr}")
    return done.stdout


def connect_with_answer(env: dict, cwd: Path) -> list[str]:
    """`playbook connect` in a pseudo-terminal, answering its one question with y. Returns the lines as a person would see them."""
    import pty

    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.execve(sys.executable, [sys.executable, "-m", "playbook", "connect"], env)
    out, answered = b"", False
    while True:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        out += chunk
        if not answered and b"leave out: " in out:
            os.write(fd, b"y\n")
            answered = True
    os.waitpid(pid, 0)
    text = out.decode("utf-8").replace("\r\n", "\n").replace("\r", "")
    if not answered or "Connected." not in text:
        raise SystemExit(f"`playbook connect` did not ask or did not connect:\n{text}")
    return text.rstrip("\n").split("\n")


def hook(env: dict, cwd: Path, command: str) -> str:
    """The pre-action hook's answer for one shell command, as Claude Code would get it ('' when it lets the command through)."""
    event = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}, "cwd": "/work/shop", "session_id": "demo"}
    out = run(env, cwd, "-m", "playbook.hooks", "pre-action", stdin=json.dumps(event)).strip()
    return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out else ""


# ---- drawing -------------------------------------------------------------------------------------------------------------------------------

COLS, ROWS = 96, 23
FONT_SIZE, LINE_H, PAD_X, PAD_Y, BAR_H = 14, 20, 22, 16, 30
BG, BAR, FG, DIM, PROMPT, CMD, PAUSE, OK = "#0a0a0a", "#141414", "#c9c9c9", "#5f5f5f", "#7ee0a1", "#f2f2f2", "#f0b44c", "#7ee0a1"
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")


def font(bold: bool = False) -> ImageFont.FreeTypeFont:
    for name in (("DejaVuSansMono-Bold.ttf" if bold else "DejaVuSansMono.ttf"),):
        p = FONT_DIR / name
        if p.exists():
            return ImageFont.truetype(str(p), FONT_SIZE)
    return ImageFont.load_default()


REG, BOLD = font(), font(True)
CHAR_W = REG.getlength("M")
W = int(PAD_X * 2 + CHAR_W * COLS)
H = BAR_H + PAD_Y * 2 + LINE_H * ROWS


def wrap(text: str, color: str, bold: bool = False) -> list[tuple[str, str, bool]]:
    """One printed line as screen rows, continuing under its own indentation."""
    indent = len(text) - len(text.lstrip(" "))
    rows = textwrap.wrap(text, COLS, subsequent_indent=" " * (indent + 2) if indent else "", break_on_hyphens=False, drop_whitespace=True) or [""]
    return [(r, color, bold) for r in rows]


class Screen:
    def __init__(self, title: str):
        self.title, self.rows, self.frames = title, [], []  # rows: list of list of (text, color, bold) spans

    def image(self, cursor: bool = False) -> Image.Image:
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, W, BAR_H], fill=BAR)
        d.text((PAD_X, (BAR_H - FONT_SIZE) // 2 - 1), self.title, font=REG, fill=DIM)
        visible = self.rows[-ROWS:]
        for i, spans in enumerate(visible):
            x, y = PAD_X, BAR_H + PAD_Y + i * LINE_H
            for text, color, bold in spans:
                d.text((x, y), text, font=BOLD if bold else REG, fill=color)
                x += CHAR_W * len(text)
            if cursor and i == len(visible) - 1:
                d.rectangle([x + 1, y + 1, x + CHAR_W - 1, y + LINE_H - 3], fill=PROMPT)
        return im

    def hold(self, ms: int, cursor: bool = False) -> None:
        self.frames.append((self.image(cursor), ms))

    def line(self, text: str, color: str = FG, bold: bool = False, ms: int = 70) -> None:
        for r in wrap(text, color, bold):
            self.rows.append([r])
        self.hold(ms)

    def type(self, command: str, prefix: str = "$ ") -> None:
        self.rows.append([(prefix, PROMPT, True)])
        self.hold(450, cursor=True)
        for i in range(0, len(command), 2):
            self.rows[-1] = [(prefix, PROMPT, True), (command[: i + 2], CMD, True)]
            self.hold(45, cursor=True)
        self.hold(380, cursor=True)

    def answer(self, prompt: str, reply: str) -> None:
        self.rows.append([(prompt, FG, False)])
        self.hold(700, cursor=True)
        self.rows[-1] = [(prompt, FG, False), (reply, CMD, True)]
        self.hold(350, cursor=True)

    def box(self, label: str, text: str, color: str) -> None:
        width = COLS - 2
        top = "┌─ " + label + " "
        self.rows.append([(top + "─" * (width - 1 - len(top)) + "┐", color, False)])
        for r in textwrap.wrap(text, width - 5):
            self.rows.append([("│  ", color, False), (r.ljust(width - 4), CMD, False), ("│", color, False)])
        self.rows.append([("└" + "─" * (width - 2) + "┘", color, False)])
        self.hold(120)

    def clear(self) -> None:
        self.rows = []


def palette() -> Image.Image:
    """A fixed palette: each color of the scheme in 12 steps from the background, for the edges of anti-aliased letters."""
    def rgb(h: str) -> tuple[int, int, int]:
        return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))

    bg, colors = rgb(BG), []
    for c in {FG, DIM, PROMPT, CMD, PAUSE, OK}:
        for k in range(1, 13):
            colors.append(tuple(round(b + (v - b) * k / 12) for b, v in zip(bg, rgb(c))))
    flat = [bg, rgb(BAR), *colors]
    im = Image.new("P", (1, 1))
    im.putpalette([v for c in flat for v in c] + [0, 0, 0] * (256 - len(flat)))
    return im


def render(path: Path, connect: list[str], rules: str, approve: str, reason: str, other: str) -> None:
    sc = Screen("~/work/shop  ·  playbook")
    sc.line("# 5 made-up Claude Code sessions in 2 projects. You said some things more than once.", DIM, ms=900)
    sc.line("")
    sc.type("playbook connect")
    for ln in connect:
        if ln.startswith("Read these?"):
            q = ln[: ln.index("leave out: ") + len("leave out: ")]
            sc.answer(q, "y")
        else:
            sc.line(ln, ms=60 if ln.startswith("  ") else 110)
    sc.hold(2600)

    sc.clear()
    sc.line("# what it found, before Claude ever sees it", DIM, ms=500)
    sc.line("")
    sc.type("playbook rules")
    for ln in rules.rstrip("\n").split("\n"):
        sc.line(ln, ms=90)
    sc.hold(2600)
    sc.line("")
    sc.type("playbook approve 1 2")
    for ln in approve.rstrip("\n").split("\n"):
        sc.line(ln, ms=90)
    sc.hold(2400)

    sc.clear()
    sc.line("# next session: Claude gets the approved rules, and the hook checks each command it runs", DIM, ms=900)
    sc.line("")
    sc.line("● Bash  git push origin main", CMD, bold=True, ms=700)
    sc.box("playbook → Claude Code permission prompt", reason, PAUSE)
    sc.line("  You decide. Playbook never allows or denies an action by itself.", DIM, ms=1800)
    sc.line("")
    sc.line("● Bash  git push origin fix-rounding", CMD, bold=True, ms=700)
    sc.line("  " + ("no pause: no rule applies" if not other else other), OK, ms=3800)

    frames = [f for f, _ in sc.frames]
    durations = [ms for _, ms in sc.frames]
    pal = palette()
    quant = [f.quantize(palette=pal, dither=Image.Dither.NONE) for f in frames]
    path.parent.mkdir(parents=True, exist_ok=True)
    quant[0].save(path, save_all=True, append_images=quant[1:], duration=durations, loop=0, optimize=True, disposal=1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(REPO / "docs" / "demo.gif"))
    out = Path(ap.parse_args().out)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        env = {"PATH": os.environ.get("PATH", ""), "PLAYBOOK_HOME": str(t / "home"), "CLAUDE_CONFIG_DIR": str(t / "claude"), "HOME": str(t / "user"),
               "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(REPO), "COLUMNS": "200", "TERM": "dumb"}
        (t / "user").mkdir()
        write_sessions(t / "claude")
        connect = connect_with_answer(env, t)
        rules = run(env, t, "-m", "playbook", "rules")
        approve = run(env, t, "-m", "playbook", "approve", "1", "2")
        reason = hook(env, t, "git push origin main")
        other = hook(env, t, "git push origin fix-rounding")
        if not reason or other:
            raise SystemExit(f"the hook did not answer as expected: {reason!r} / {other!r}")
    render(out, connect, rules, approve, reason, other)
    print(f"wrote {out} ({out.stat().st_size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
