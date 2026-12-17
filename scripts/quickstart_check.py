"""Run the README's sample loop against an INSTALLED playbook, as a user would, including one real stdio MCP call.

Usage: python scripts/quickstart_check.py --python /path/to/venv/python

`--python` is the interpreter of the environment the wheel was installed into (a fresh one, with no extras). The script itself needs only the standard
library, and works in a temporary folder with its own PLAYBOOK_HOME, so it never touches your own checks. It prints each step and the time from the
start to the first `judge` answer, and exits 1 at the first step that does not behave.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MCP_CLIENT = r'''
import asyncio, json, os, sys
from mcp import Client, StdioServerParameters

async def main():
    params = StdioServerParameters(command=sys.executable, args=["-m", "playbook", "mcp"], env=dict(os.environ))  # the default env passes on very little, not PLAYBOOK_HOME
    async with Client(params) as c:
        names = sorted(t.name for t in (await c.list_tools()).tools)
        ok = await c.call_tool("judge", {"readouts": {"spikes": 3, "batch_size": 256}, "run": "r12", "first_check": True})  # the README's example question
        alone = await c.call_tool("judge", {"readouts": {"spikes": 3, "batch_size": 256}, "run": "r12"})
        bad = await c.call_tool("judge", {"readouts": {"spikes": "3"}})
        print(json.dumps({"tools": names, "answer": json.loads(ok.content[0].text), "alone": json.loads(alone.content[0].text)["outcome"], "bad_input_is_error": bool(bad.is_error)}))

asyncio.run(main())
'''


class Failed(Exception):
    pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--python", required=True, help="interpreter of the environment playbook is installed in")
    py = ap.parse_args().python
    t0 = time.monotonic()
    first_answer = None
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "work"
        work.mkdir()
        env = {**os.environ, "PLAYBOOK_HOME": str(Path(tmp) / "home"), "CLAUDE_CONFIG_DIR": str(Path(tmp) / "claude"), "PYTHONIOENCODING": "utf-8"}  # never the real stores
        for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            env.pop(name, None)

        def run(*args: str, code: int = 0, cwd: Path = work, timeout: int = 300) -> str:
            done = subprocess.run([py, *args], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=timeout, stdin=subprocess.DEVNULL)
            label = " ".join(args[:4])
            if done.returncode != code:
                raise Failed(f"`{label}` exited {done.returncode}, expected {code}\n--- stdout\n{done.stdout[-1500:]}\n--- stderr\n{done.stderr[-1500:]}")
            if "Traceback" in done.stderr:
                raise Failed(f"`{label}` printed a traceback:\n{done.stderr[-1500:]}")
            print(f"ok  {time.monotonic() - t0:6.1f}s  playbook {' '.join(args[2:]) if args[:2] == ['-m', 'playbook'] else label}")
            return done.stdout

        def pb(*args: str, **kw) -> str:
            return run("-m", "playbook", *args, **kw)

        try:
            missing = run("-c", "import importlib.util as u; print([m for m in ('cv2', 'openai', 'streamlit') if u.find_spec(m)])")
            if missing.strip() != "[]":
                raise Failed(f"the light install should not contain {missing.strip()}")
            pb("--help")
            if not pb("--version").startswith("playbook 0."):
                raise Failed("`--version` did not print the version")
            hook = subprocess.run([py, "-m", "playbook.hooks", "pre-action"], input="{ not json", cwd=work, env=env, capture_output=True, text=True, timeout=60)
            if hook.returncode != 0 or hook.stdout.strip():
                raise Failed("the hook did not stay silent on damaged input")
            if "SIMULATED" not in pb("sample"):
                raise Failed("`sample` did not say the data is simulated")
            pb("sample", code=1)  # refuses to overwrite
            out = pb("ingest", "sample_checks.csv")
            if "100 used as checks" not in out:
                raise Failed(f"unexpected ingest summary:\n{out}")
            out = pb("learn")
            if "Learned from 100 checks" not in out or "spikes > 1.5 and changed_batch_size <= 0.5: Stop run" not in out:
                raise Failed(f"learn did not find the planted rule:\n{out}")
            pb("review", "--approve-all", "--yes")
            answer = json.loads(pb("judge", "--json", "--first-check", "spikes=3", "batch_size=256"))
            first_answer = time.monotonic() - t0
            if answer["outcome"] != "Stop run" or answer["reviewed"] is not True:
                raise Failed(f"judge answered {answer}")
            asked = json.loads(pb("judge", "--json", "--first-check", "batch_size=256"))
            if asked["outcome"] != "ask a human" or not asked["missing"]:
                raise Failed(f"a missing readout must be asked about, got {asked}")
            if "Answer:" not in pb("judge", "--run", "sample-05", "spikes=1", "batch_size=256"):
                raise Failed("judge printed no readable answer")
            if "leave the run alone" not in pb("judge", "--first-check", "spikes=0", "batch_size=256"):
                raise Failed("judge did not say what `none` means")
            pb("agents-md", str(work / "CLAUDE.md"))
            block = (work / "CLAUDE.md").read_text(encoding="utf-8")
            if "playbook:begin" not in block or "spikes" in block:
                raise Failed("agents-md wrote no block, or the block names a rule")
            line = pb("mcp", "--install")
            if (not line.startswith("claude mcp add ") or ' --transport stdio --scope user playbook "--" ' not in line or "-m playbook" in line or "runpy.run_module('playbook'" not in line or not line.splitlines()[0].endswith('" mcp')
                    or line.index("--env") > line.index("--transport")):
                raise Failed(f"unexpected install line:\n{line}")
            got = json.loads(run("-c", MCP_CLIENT, timeout=180).strip().splitlines()[-1])
            if not {"judge", "log_decision"} <= set(got["tools"]) or got["answer"]["outcome"] != "Stop run" or got["alone"] != "ask a human" or not got["bad_input_is_error"]:
                raise Failed(f"unexpected MCP result: {got}")
            pb("data")
            pb("data", "--delete-sample")
            pb("data", "--delete", "--yes")
        except (Failed, subprocess.TimeoutExpired) as exc:
            print(f"\nFAILED: {exc}", file=sys.stderr)
            return 1
    print(f"\nAll steps passed in {time.monotonic() - t0:.1f}s. Start to the first judge answer: {first_answer:.1f}s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
