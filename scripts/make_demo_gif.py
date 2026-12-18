"""Render docs/demo.gif from a real run of playbook on made-up Claude Code sessions.

Usage: python scripts/make_demo_gif.py [--out docs/demo.gif]

Three short acts: a week of sessions where the same two things are said again and again; playbook finding them and the engineer approving them;
the next session, where Claude Code asks first before `npm` and before a push to main. Needs Pillow (in the `record` extra) and the DejaVu fonts.
Everything runs in a temporary folder with its own PLAYBOOK_HOME, CLAUDE_CONFIG_DIR and HOME, so your own sessions and rules are never read or
changed. The sessions are invented (tests/claude_sessions.py builds them). What the GIF shows of playbook comes from what its commands and hooks
printed in that run; lines it leaves out are marked with an ellipsis.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from tests.claude_sessions import Session  # noqa: E402

DAY = 86_400
START = 1_795_432_000.0  # a Monday in late November 2026
PNPM, MAIN = "use pnpm, not npm", "never push to main, open a branch"
# (day, project, what was typed): the made-up week
WEEK = [
    (0, "shop", f"add a size filter. {PNPM}"),
    (1, "shop", MAIN),
    (2, "shop", f"fix the rounding bug. {PNPM}"),
    (3, "blog", MAIN),
    (4, "shop", f"bump the image library. {PNPM}"),
    (5, "blog", f"draft the release notes. {MAIN}"),
]
ACTIONS = ["npm install", "pnpm install", "git push origin main", "git push origin fix-rounding"]


def write_sessions(claude: Path) -> None:
    for i, (day, project, text) in enumerate(WEEK):
        s = Session(claude, cwd=f"/work/{project}", sid=f"s{i}", start=START + day * DAY + 9 * 3600)
        s.say(text)
        s.write()


# ---- running the real commands ---------------------------------------------------------------------------------------------------------------


def run(env: dict, cwd: Path, *args: str, stdin: str = "") -> str:
    done = subprocess.run([sys.executable, *args], cwd=cwd, env=env, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=300)
    if done.returncode != 0 or "Traceback" in done.stderr:
        raise SystemExit(f"`{' '.join(args)}` failed:\n{done.stdout}\n{done.stderr}")
    return done.stdout


def hook(env: dict, cwd: Path, event: str, payload: dict) -> dict:
    out = run(env, cwd, "-m", "playbook.hooks", event, stdin=json.dumps({"cwd": "/work/shop", "session_id": "demo", **payload})).strip()
    return json.loads(out) if out else {}


def collect(t: Path) -> dict:
    """Run the loop for real and keep what the GIF shows. Stops if playbook does not answer as the GIF would claim."""
    env = {"PATH": os.environ.get("PATH", ""), "PLAYBOOK_HOME": str(t / "home"), "CLAUDE_CONFIG_DIR": str(t / "claude"), "HOME": str(t / "user"),
           "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(REPO), "COLUMNS": "200"}
    (t / "user").mkdir()
    write_sessions(t / "claude")
    connect = run(env, t, "-m", "playbook", "connect", "--yes").splitlines()
    rules = run(env, t, "-m", "playbook", "rules").splitlines()
    numbered = {m.group(2): m.group(1) for ln in rules if (m := re.match(r"\s+(\d+)\. (.+?)   \(", ln))}
    if set(numbered) != {PNPM, MAIN}:
        raise SystemExit("playbook did not propose the two rules:\n" + "\n".join(rules))
    approve = run(env, t, "-m", "playbook", "approve", *sorted(numbered.values())).splitlines()
    start = hook(env, t, "session-start", {"hook_event_name": "SessionStart", "source": "startup"})
    given = re.findall(r'^- "(.+)"$', start.get("hookSpecificOutput", {}).get("additionalContext", ""), re.M)
    pauses = {}
    for cmd in ACTIONS:
        answer = hook(env, t, "pre-action", {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}})
        reason = answer.get("hookSpecificOutput", {}).get("permissionDecisionReason", "")
        pauses[cmd] = re.search(r': "(.+)"\. To change', reason).group(1) if reason else ""
    if pauses != {"npm install": PNPM, "pnpm install": "", "git push origin main": MAIN, "git push origin fix-rounding": ""} or sorted(given) != sorted([PNPM, MAIN]):
        raise SystemExit(f"the hooks did not answer as expected: {pauses} / {given}")
    return {"connect": connect, "rules": rules, "numbered": numbered, "approve": approve, "given": given, "pauses": pauses}


# ---- drawing -------------------------------------------------------------------------------------------------------------------------------

COLS, ROWS = 78, 13
FONT_SIZE, LINE_H, PAD_X, PAD_TOP, PAD_BOTTOM = 15, 23, 30, 66, 22
BG, FG, DIM, FAINT, WHITE, AMBER, GREEN = "#0a0a0a", "#bdbdbd", "#5c5c5c", "#262626", "#f4f4f4", "#f0b44c", "#7ee0a1"
FONTS = Path("/usr/share/fonts/truetype/dejavu")
REG = ImageFont.truetype(str(FONTS / "DejaVuSansMono.ttf"), FONT_SIZE)
BOLD = ImageFont.truetype(str(FONTS / "DejaVuSansMono-Bold.ttf"), FONT_SIZE)
BIG = ImageFont.truetype(str(FONTS / "DejaVuSansMono-Bold.ttf"), 22)
CHAR_W = REG.getlength("M")
W = int(PAD_X * 2 + CHAR_W * COLS)
H = PAD_TOP + LINE_H * ROWS + PAD_BOTTOM
ACTS = ("last week", "playbook", "next session")


class Film:
    def __init__(self) -> None:
        self.frames: list[tuple[Image.Image, int]] = []
        self.act, self.rows, self.center = 0, [], []

    def draw(self, cursor: bool = False) -> Image.Image:
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        x = PAD_X  # the three acts, as a quiet progress line at the top
        for i, name in enumerate(ACTS):
            label = f"{i + 1:02d} {name}"
            d.text((x, 22), label, font=BOLD if i == self.act else REG, fill=WHITE if i == self.act else DIM)
            x += CHAR_W * len(label)
            if i < len(ACTS) - 1:
                d.text((x, 22), " ── ", font=REG, fill=FAINT)
                x += CHAR_W * 4
        d.line([(PAD_X, 50), (W - PAD_X, 50)], fill=FAINT)
        rows = self.rows[-ROWS:]
        for i, spans in enumerate(rows):
            x, y = PAD_X, PAD_TOP + i * LINE_H
            for text, color, bold in spans:
                d.text((x, y), text, font=BOLD if bold else REG, fill=color)
                x += CHAR_W * len(text)
            if cursor and i == len(rows) - 1:
                d.rectangle([x + 2, y + 2, x + CHAR_W - 1, y + LINE_H - 4], fill=GREEN)
        for j, (text, color) in enumerate(self.center):
            d.text(((W - BIG.getlength(text)) / 2, H / 2 - 24 + j * 40), text, font=BIG, fill=color)
        return im

    def hold(self, ms: int, cursor: bool = False) -> None:
        self.frames.append((self.draw(cursor), ms))

    def scene(self, act: int) -> None:
        self.act, self.rows, self.center = act, [], []

    def add(self, *spans: tuple, ms: int = 120) -> None:
        self.rows.append(list(spans))
        self.hold(ms)

    def type(self, lead: list, text: str, color: str = WHITE, step: int = 3, ms: int = 30) -> None:
        self.rows.append(list(lead))
        for i in range(0, len(text) + step, step):
            self.rows[-1] = [*lead, (text[:i], color, True)]
            self.hold(ms, cursor=True)

    def gap(self) -> None:
        self.rows.append([])


def clip(text: str, room: int) -> str:
    return text if len(text) <= room else text[: room - 1] + "…"


def render(path: Path, r: dict) -> None:
    f = Film()

    # 01: the same two things, again and again
    f.scene(0)
    f.hold(500)
    seen = {PNPM: 0, MAIN: 0}
    for day, project, text in WEEK:
        when = datetime.fromtimestamp(START + day * DAY, timezone.utc).strftime("%a").lower()
        lead = [(f"{when}  ", DIM, False), (f"{project:<6}", DIM, False), ("› ", DIM, False)]
        f.type(lead, text, FG)
        said = PNPM if PNPM in text else MAIN
        seen[said] += 1
        shown = [*lead, (text[: text.index(said)], FG, False), (said, AMBER, True)]
        pad = COLS - 3 - sum(len(t) for t, _, _ in shown)  # the counts line up on the right
        f.rows[-1] = [*shown, (" " * pad, FG, False), (f"×{seen[said]}", AMBER if seen[said] > 1 else DIM, True)]
        f.hold(260)
    f.gap()
    f.add(("You keep telling Claude Code the same two things.", WHITE, True), ms=2200)

    # 02: playbook finds them, you approve them
    f.scene(1)
    prompt = [("$ ", GREEN, True)]
    f.type(prompt, "playbook connect", WHITE, step=2, ms=40)
    f.add(("  …", DIM, False), ms=150)
    for ln in r["connect"]:
        if ln.startswith(("Read ", "2 new rules")):
            f.add(("  " + ln, FG, False), ms=350)
    f.gap()
    f.type(prompt, "playbook rules", WHITE, step=2, ms=40)
    for ln in r["rules"]:
        if m := re.match(r"\s+(\d+)\. (.+?)   \((you said this \d+ times)", ln):
            f.add((f"  {m.group(1)}. ", DIM, False), (m.group(2), AMBER, True), (f"   {m.group(3)} …", DIM, False), ms=350)
    f.hold(700)
    f.gap()
    f.type(prompt, "playbook approve " + " ".join(sorted(r["numbered"].values())), WHITE, step=2, ms=40)
    for ln in r["approve"]:
        if ln.startswith("Approved"):
            f.add(("  ✓ ", GREEN, True), (clip(ln, COLS - 4), FG, False), ms=350)
    f.hold(2000)

    # 03: the next session already knows
    f.scene(2)
    f.add(("session start  ", DIM, False), (f"Claude gets your {len(r['given'])} approved rules", FG, False), ms=1200)
    f.gap()
    for cmd in ACTIONS:
        f.type([("● ", DIM, False), ("Bash  ", DIM, False)], cmd, WHITE, step=3, ms=35)
        rule = r["pauses"][cmd]
        if rule:
            f.add(("  ‖ asks you first  ", AMBER, True), (f'"{rule}"', AMBER, False), ms=1500)
        else:
            f.add(("  ✓ no pause", GREEN, False), ms=900)
        if cmd != ACTIONS[-1]:
            f.gap()
    f.hold(2000)

    f.scene(2)
    f.center = [("You said it three times.", FG), ("Now Claude Code asks you first.", WHITE)]
    f.hold(3200)

    pal = palette()
    quant = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im, _ in f.frames]
    path.parent.mkdir(parents=True, exist_ok=True)
    quant[0].save(path, save_all=True, append_images=quant[1:], duration=[ms for _, ms in f.frames], loop=0, optimize=True, disposal=1)


def palette() -> Image.Image:
    """A fixed palette: each color of the scheme in 12 steps from the background, for the edges of anti-aliased letters."""
    def rgb(h: str) -> tuple[int, int, int]:
        return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))

    bg, colors = rgb(BG), []
    for c in (FG, DIM, FAINT, WHITE, AMBER, GREEN):
        for k in range(1, 13):
            colors.append(tuple(round(b + (v - b) * k / 12) for b, v in zip(bg, rgb(c))))
    flat = [bg, *colors]
    im = Image.new("P", (1, 1))
    im.putpalette([v for c in flat for v in c] + [0, 0, 0] * (256 - len(flat)))
    return im


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(REPO / "docs" / "demo.gif"))
    out = Path(ap.parse_args().out)
    with tempfile.TemporaryDirectory() as tmp:
        result = collect(Path(tmp))
    render(out, result)
    print(f"wrote {out} ({out.stat().st_size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
