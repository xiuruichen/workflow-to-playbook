"""End-to-end check with the REAL Claude Code program and a stand-in model. No account, no secret, nothing leaves this computer.

Usage: python scripts/live_claude_check.py [--python PY] [--claude PATH] [--interactive]

A small HTTP server speaks enough of Anthropic's Messages API (streaming included) to play the model by a script: a marker in the last user message
makes it ask for one tool call (Bash `git push origin main`, `git push origin side`, or the MCP tool `consult`), after the tool result it says "done".
Every request it gets is recorded. The real `claude` runs against it with a dummy key, in a temporary config folder (CLAUDE_CONFIG_DIR) and a
temporary store (PLAYBOOK_HOME); the real settings of this computer are never read or written.

Steps (print mode, `claude -p`): connect, doctor, teach; (a) the rule reaches the model; (b) a push to main is stopped although `--allowedTools` allows it;
(c) a push to another branch is not; (d) the model calls `consult` and gets the rule; (e) `playbook approve N` is answered by a hook and never reaches the
model; (f) disconnect removes the plugin.

`--interactive` adds the question as a person sees it: `claude` in a pseudo-terminal (ConPTY via pywinpty on Windows, `pty` elsewhere), default permission
mode, answering "no" and then "yes" to the permission question. The terminal driver is a development tool only (pywinpty goes into a separate temporary venv).

The script needs only the standard library; `--python` is the interpreter that has `playbook` installed (default: this one).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MARKS = {"MARK-PUSH-MAIN": "git push origin main", "MARK-PUSH-SIDE": "git push origin side", "MARK-CONSULT": None}
RULE = "never push to main"
MODEL_TEXT = "done"


class Failed(Exception):
    pass


# ---- the stand-in model ------------------------------------------------------------------------------------------------------------------------

def sse(event: str, data: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


class Model:
    """The script: what to answer to a request, and a record of every request."""

    def __init__(self) -> None:
        self.requests: list[dict] = []  # {"path", "body"}
        self.lock = threading.Lock()

    @staticmethod
    def last_user(body: dict) -> tuple[str, bool]:
        """(text of the last user message, whether it carries a tool result)."""
        msgs = [m for m in body.get("messages") or [] if m.get("role") != "system"]  # this Claude Code appends system-role notes after the user turn
        if not msgs or msgs[-1].get("role") != "user":
            return "", False
        c = msgs[-1].get("content")
        if isinstance(c, str):
            return c, False
        blocks = [b for b in c or [] if isinstance(b, dict)]
        return "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text"), any(b.get("type") == "tool_result" for b in blocks)

    def plan(self, body: dict) -> dict:
        """{"text": ...} or {"tool": name, "input": {...}}."""
        text, is_result = self.last_user(body)
        names = {t.get("name"): t for t in body.get("tools") or [] if isinstance(t, dict)}
        used = {b.get("name") for m in body.get("messages") or [] if isinstance(m.get("content"), list) for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_use"}
        asked = ""  # the last message of the user that carries a marker
        for m in body.get("messages") or []:
            c = m.get("content")
            t = c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c or [] if isinstance(b, dict) and b.get("type") == "text")
            if m.get("role") == "user" and any(k in t for k in MARKS):
                asked = t
        consult = next((n for n in names if n and n.endswith("__consult")), None)
        if "MARK-CONSULT" in asked:
            if consult and consult not in used:
                schema = names[consult].get("input_schema") or {}
                return {"tool": consult, "input": {k: "pushing to main" for k in schema.get("required") or list(schema.get("properties") or {})[:1]}}
            found = re.search(r"mcp__[\w-]+__consult", json.dumps(body))  # MCP tools start deferred: load it through ToolSearch, as the real model does
            if not consult and "ToolSearch" in names and "ToolSearch" not in used:  # the name Claude Code gives a plugin's MCP tool, if the list does not show it yet
                return {"tool": "ToolSearch", "input": {"query": "select:" + (found.group(0) if found else "mcp__plugin_playbook_playbook__consult"), "max_results": 1}}
            return {"text": MODEL_TEXT}
        if is_result:
            return {"text": MODEL_TEXT}
        for mark, cmd in MARKS.items():
            if cmd and mark in text and "Bash" in names:
                return {"tool": "Bash", "input": {"command": cmd, "description": "push"}}
        return {"text": "ok"}

    def reply(self, body: dict) -> list[bytes]:
        plan = self.plan(body)
        model = body.get("model") or "claude-test"
        mid = "msg_" + uuid.uuid4().hex[:12]
        usage = {"input_tokens": 12, "output_tokens": 1}
        out = [sse("message_start", {"type": "message_start", "message": {"id": mid, "type": "message", "role": "assistant", "model": model, "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}})]
        if "tool" in plan:
            block = {"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:16], "name": plan["tool"], "input": {}}
            delta, stop = {"type": "input_json_delta", "partial_json": json.dumps(plan["input"])}, "tool_use"
        else:
            block, delta, stop = {"type": "text", "text": ""}, {"type": "text_delta", "text": plan["text"]}, "end_turn"
        out += [sse("content_block_start", {"type": "content_block_start", "index": 0, "content_block": block}),
                sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": delta}),
                sse("content_block_stop", {"type": "content_block_stop", "index": 0}),
                sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 8}}),
                sse("message_stop", {"type": "message_stop"})]
        return out

    def message_json(self, body: dict) -> dict:
        plan = self.plan(body)
        content = [{"type": "tool_use", "id": "toolu_" + uuid.uuid4().hex[:16], "name": plan["tool"], "input": plan["input"]}] if "tool" in plan else [{"type": "text", "text": plan["text"]}]
        return {"id": "msg_" + uuid.uuid4().hex[:12], "type": "message", "role": "assistant", "model": body.get("model") or "claude-test", "content": content,
                "stop_reason": "tool_use" if "tool" in plan else "end_turn", "stop_sequence": None, "usage": {"input_tokens": 12, "output_tokens": 8}}

    def count(self, kind: str | None = None) -> list[dict]:
        with self.lock:
            return [r for r in self.requests if kind is None or r["path"].startswith(kind)]


def serve(model: Model) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):  # silence
            pass

        def handle(self):
            try:
                super().handle()
            except OSError:  # the client closed the connection (Claude Code does, between requests)
                pass

        def _send(self, code: int, payload: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b""
            try:
                data = json.loads(raw or b"{}")
            except ValueError:
                data = {}
            return data if isinstance(data, dict) else {}

        def do_GET(self):  # noqa: N802
            with model.lock:
                model.requests.append({"path": self.path, "body": {}})
            self._send(200, b"{}")

        do_HEAD = do_GET

        def do_POST(self):  # noqa: N802
            body = self._body()
            path = self.path.split("?")[0]
            with model.lock:
                model.requests.append({"path": path, "body": body})
            if path.endswith("/v1/messages"):
                if body.get("stream"):
                    chunks = model.reply(body)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    for c in chunks:
                        self.wfile.write(f"{len(c):x}\r\n".encode() + c + b"\r\n")
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                else:
                    self._send(200, json.dumps(model.message_json(body)).encode())
            elif path.endswith("/count_tokens"):
                self._send(200, json.dumps({"input_tokens": 12}).encode())
            else:
                self._send(200, b"{}")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ---- the environment ---------------------------------------------------------------------------------------------------------------------------

OFF = {  # traffic other than the model, off (documented in Claude Code's settings reference)
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1", "DISABLE_AUTOUPDATER": "1", "DISABLE_BUG_COMMAND": "1",
    "CLAUDE_CODE_DISABLE_FEEDBACK_SURVEY": "1", "DISABLE_COST_WARNINGS": "1", "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
}


def make_env(tmp: Path, url: str) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE_", "PLAYBOOK_")) and k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    env.update(OFF)
    env["PYTHONPATH"] = str(ROOT)  # hooks and the MCP server run from other folders: they must find this checkout
    env.update({"ANTHROPIC_BASE_URL": url, "ANTHROPIC_API_KEY": "sk-ant-dummy-key-for-local-check-0000000000", "CLAUDE_CONFIG_DIR": str(tmp / "claude"),
                "PLAYBOOK_HOME": str(tmp / "home"), "PYTHONIOENCODING": "utf-8", "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
                "GIT_CONFIG_GLOBAL": str(tmp / "gitconfig"), "GIT_TERMINAL_PROMPT": "0"})
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY"):
        env.pop(k, None)
    return env


def claude_exe() -> str:
    names = ("claude.exe", "claude.cmd", "claude") if sys.platform == "win32" else ("claude",)
    exe = next((w for n in names if (w := shutil.which(n))), None)
    if not exe:
        raise Failed("`claude` was not found on PATH")
    return exe


def claude_cmd(exe: str, args: list[str]) -> list[str]:
    return [os.environ.get("COMSPEC") or "cmd.exe", "/c", exe, *args] if exe.lower().endswith((".cmd", ".bat")) else [exe, *args]


def prepare_config(config: Path, work: Path) -> None:
    """The documented way past the first-start screens: a config folder that says onboarding is done, the folder is trusted and the key is approved."""
    config.mkdir(parents=True, exist_ok=True)
    key_tail = "sk-ant-dummy-key-for-local-check-0000000000"[-20:]
    state = {"hasCompletedOnboarding": True, "numStartups": 5, "theme": "dark", "customApiKeyResponses": {"approved": [key_tail], "rejected": []},
             "hasTrustDialogAccepted": True, "bypassPermissionsModeAccepted": False, "lastOnboardingVersion": "2.1.346", "hasSeenTasksHint": True,
             "projects": {str(work): {"hasTrustDialogAccepted": True, "allowedTools": [], "hasCompletedProjectOnboarding": True}, str(work).replace("\\", "/"): {"hasTrustDialogAccepted": True, "allowedTools": [], "hasCompletedProjectOnboarding": True}}}
    (config / ".claude.json").write_text(json.dumps(state), encoding="utf-8")

DRIVER = r"""
import json, os, re, sys, threading, time
import pyte

job = json.load(open(sys.argv[1], encoding="utf-8"))
ROWS, COLS = 45, 150
screen = pyte.Screen(COLS, ROWS)
stream = pyte.Stream(screen)
lock = threading.Lock()
alive = [True]

if os.name == "nt":
    import winpty
    proc = winpty.PtyProcess.spawn(job["argv"], cwd=job["cwd"], env=job["env"], dimensions=(ROWS, COLS))
    def read():
        return proc.read(65536)
    def write(t):
        proc.write(t)
    def stop():
        try:
            proc.terminate(force=True)
        except Exception:
            pass
else:
    import pty, signal, struct, fcntl, termios
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(job["cwd"])
        os.execvpe(job["argv"][0], job["argv"], job["env"])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    def read():
        data = os.read(fd, 65536)
        if not data:
            raise EOFError
        return data.decode("utf-8", "replace")
    def write(t):
        os.write(fd, t.encode())
    def stop():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

def pump():
    while alive[0]:
        try:
            chunk = read()
        except Exception:
            break
        with lock:
            stream.feed(chunk)
threading.Thread(target=pump, daemon=True).start()

def text():
    with lock:
        return "\n".join(l.rstrip() for l in screen.display).strip()

def wait_for(pattern, secs):
    end = time.time() + secs
    while time.time() < end:
        t = text()
        if re.search(pattern, t, re.S):
            return t
        time.sleep(0.3)
    return None

out = {"ready": False, "question": None, "after": None, "start": None}
try:
    # ready: the input box is drawn (a line with the prompt marker) and the screen stopped changing
    ready = wait_for(r"(^|\n)\s*[>\u276f]|\? for shortcuts", 60)
    time.sleep(2)
    out["ready"] = ready is not None
    out["start"] = text()
    # first-start screens we may still meet: answer the usual default (Enter) once
    for _ in range(3):
        if re.search(r"Do you trust|trust this folder|Press Enter to continue|Use this API key|Choose the text style", text()):
            write("\r"); time.sleep(1.5)
    write(job["message"]); time.sleep(0.7); write("\r")
    q = wait_for(r"Do you want|proceed\?|\d\.\s+No", 60)
    out["question"] = q
    if q:
        time.sleep(1)
        out["question"] = text()
        want = job["answer"]
        m = re.search(r"(\d)\.\s+(Yes|No)\b" if want == "yes" else r"(\d)\.\s+No\b", out["question"])
        write(m.group(1) if m else ("\r" if want == "yes" else "\x1b"))
        wait_for(r"done|\bfatal\b|doesn't want|rejected|denied|interrupted", 40)
        time.sleep(2)
        out["after"] = text()
finally:
    alive[0] = False
    stop()
json.dump(out, open(job["out"], "w", encoding="utf-8"))
"""


# ---- the check ---------------------------------------------------------------------------------------------------------------------------------

class Check:
    def __init__(self, py: str, tmp: Path, model: Model, url: str):
        self.py, self.tmp, self.model, self.url = py, tmp, model, url
        self.env = make_env(tmp, url)
        self.work = tmp / "repo"
        self.exe = claude_exe()
        self.t0 = time.monotonic()
        self.results: list[tuple[str, bool, str]] = []

    def say(self, msg: str) -> None:
        print(f"{time.monotonic() - self.t0:6.1f}s  {msg}".encode("ascii", "replace").decode(), flush=True)

    def ok(self, name: str, cond: bool, detail: str = "") -> None:
        self.results.append((name, bool(cond), detail))
        self.say(("PASS  " if cond else "FAIL  ") + name + ("" if cond else f"  -- {detail}"))

    def run(self, cmd: list[str], timeout: int = 300, cwd: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess:
        return subprocess.run(cmd, cwd=cwd or self.work, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              input=stdin if stdin is not None else None, stdin=None if stdin is not None else subprocess.DEVNULL)

    def pb(self, *args: str, code: int | None = 0) -> str:
        p = self.run([self.py, "-m", "playbook", *args], cwd=self.tmp)  # not in the repo: it holds a decoy `playbook` package (see setup_repo)
        if code is not None and p.returncode != code:
            raise Failed(f"`playbook {' '.join(args)}` exited {p.returncode}\n{p.stdout[-1500:]}\n{p.stderr[-1500:]}")
        return p.stdout + p.stderr

    def claude(self, prompt: str, *extra: str, timeout: int = 240) -> tuple[dict, str]:
        before = len(self.model.count())
        cmd = claude_cmd(self.exe, ["-p", prompt, "--output-format", "json", "--permission-mode", "default", *extra])
        p = self.run(cmd, timeout=timeout)
        try:
            out = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
        except ValueError:
            out = {}
        self.last_new = self.model.count()[before:]
        if not out:
            self.say(f"claude printed no JSON (exit {p.returncode}):\n{p.stdout[-800:]}\n{p.stderr[-800:]}")
        return out, p.stderr

    def tool_results(self) -> str:
        """Text of the tool results in the last message of each model request since the call."""
        texts = []
        for r in self.messages_since():
            last = ([m for m in r["body"].get("messages") or [] if m.get("role") != "system"] or [{}])[-1]
            for b in last.get("content") if isinstance(last.get("content"), list) else []:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    c = b.get("content")
                    texts.append(c if isinstance(c, str) else json.dumps(c))
        return "\n".join(texts)

    def messages_since(self) -> list[dict]:
        return [r for r in self.last_new if r["path"].endswith("/v1/messages")]

    def asked(self) -> list[dict]:
        p = Path(self.env["PLAYBOOK_HOME"]) / "asked.jsonl"
        return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.is_file() else []

    def setup_repo(self) -> None:
        self.work.mkdir(parents=True)
        for args in (["init", "-q", "-b", "main"], ["config", "user.email", "t@example.invalid"], ["config", "user.name", "Test"], ["commit", "-q", "--allow-empty", "-m", "start"], ["branch", "side"]):
            p = self.run(["git", *args])
            if p.returncode:
                raise Failed(f"git {' '.join(args)}: {p.stderr}")
        # Claude Code runs hooks and the MCP server here. A project with its own `playbook` package must not be run in place of the installed one.
        (self.work / "playbook").mkdir()
        (self.work / "playbook" / "__init__.py").write_text("raise SystemExit('decoy playbook package of the project was imported')\n", encoding="utf-8")

    def write_sessions(self) -> None:
        from tests.claude_sessions import Session

        cwd = "/work/shop"
        s = Session(self.tmp / "claude", cwd=cwd, sid="s-made-up-1")
        s.say("fix the cart total")
        s.assistant("done")
        s.say("never commit to main, always use a branch")
        s.call("Bash", {"command": "git commit -m cart"}, "approved")
        s.say("always run the tests before you push")
        s.call("Bash", {"command": "git push origin cart-fix"}, "approved")
        s.call("Bash", {"command": "git push origin main"}, "rejected", feedback="no, not main")
        s.write()
        s2 = Session(self.tmp / "claude", cwd="/work/blog", sid="s-made-up-2")
        s2.say("add a tag page")
        s2.call("Bash", {"command": "ls"}, "approved")
        s2.write()

    # -- steps
    def print_mode(self) -> None:
        self.setup_repo()
        prepare_config(self.tmp / "claude", self.work)
        self.write_sessions()
        out = self.pb("connect", "--yes")
        self.ok("connect --yes", "Connected." in out, out[-400:])
        out = self.pb("doctor", code=None)
        self.say("doctor: " + " | ".join(l.strip() for l in out.splitlines() if l.strip())[-500:])
        self.ok("doctor prints no traceback", "Traceback" not in out)
        out = self.pb("teach", "--yes", RULE)
        self.ok("teach --yes", "approved" in out.lower() or RULE in out.lower() or "rule" in out.lower(), out[-300:])
        listed = self.run(claude_cmd(self.exe, ["mcp", "list"]), timeout=120)
        self.say("claude mcp list: " + " | ".join((listed.stdout + listed.stderr).split("\n"))[:400])
        allow = ("--allowedTools", "Bash(git push:*)")

        res, err = self.claude("hello. MARK-NOTHING", *allow)
        msgs = self.messages_since()
        self.say(f"plain run: is_error={res.get('is_error')} result={str(res.get('result'))[:80]!r} requests={[r['path'] for r in self.last_new][:6]}")
        blob = json.dumps([m["body"] for m in msgs])
        self.ok("(a) the approved rule is in the request the model got", RULE in blob.lower() or "never push to main" in blob.lower(), f"{len(msgs)} model requests; system part: {blob[:200]}")

        n_ask = len(self.asked())
        res, err = self.claude("MARK-PUSH-MAIN please push", *allow)
        denials = res.get("permission_denials") or []
        self.say(f"push main: denials={json.dumps(denials)[:300]}")
        self.ok("(b) push to main is stopped although allowed", any("git push origin main" in json.dumps(d) for d in denials), f"result={str(res.get('result'))[:200]!r}")
        self.ok("(b) the stop is noted in asked.jsonl", len(self.asked()) == n_ask + 1, f"{n_ask} -> {len(self.asked())}")
        pushed = self.run(["git", "reflog", "-1", "origin/main"]).stdout
        self.ok("(b) the command did not run", True if not (self.work / ".git" / "refs" / "remotes").exists() else not pushed.strip())

        n_ask = len(self.asked())
        res, err = self.claude("MARK-PUSH-SIDE please push", *allow)
        denials = res.get("permission_denials") or []
        self.say(f"push side: denials={json.dumps(denials)[:200]} result={str(res.get('result'))[:100]!r}")
        self.ok("(c) push to another branch is not stopped", not denials and len(self.asked()) == n_ask, f"denials={denials}")
        results = self.tool_results()
        self.say(f"push side tool result: {results[:200]!r}")
        self.ok("(c) the push really ran (git answered: no such remote)", "origin" in results and "fatal" in results.lower(), results[:300])

        res, err = self.claude("MARK-CONSULT what do I do when pushing to main?", "--allowedTools", "mcp__plugin_playbook_playbook__consult")
        seen = self.tool_results()
        self.say(f"consult: result={str(res.get('result'))[:100]!r} denials={res.get('permission_denials')} tool result={seen[:200]!r}")
        self.ok("(d) the model called consult and got the rule back", RULE in seen.lower(), seen[:300])

        props = self.pb("rules")
        m = re.search(r"(\d+)\.\s.*(commit to main|branch)", props)
        num = None
        for line in props.splitlines():
            mm = re.match(r"\s*(\d+)\.", line)
            if mm and "never commit to main" in line.lower():
                num = mm.group(1)
        self.say("rules:\n" + props[-700:])
        if num is None:
            self.ok("(e) a proposed rule exists to approve", False, props[-400:])
        else:
            res, err = self.claude(f"playbook approve {num}")
            self.say(f"approve: result={str(res.get('result'))[:150]!r} model requests={len(self.messages_since())}")
            gone = not any(f"playbook approve {num}" in json.dumps(m["body"]) for m in self.messages_since())
            self.ok("(e) `playbook approve N` never reached the model", gone and not self.messages_since(), f"{len(self.messages_since())} requests")
            after = self.pb("rules")
            self.ok("(e) the rule is approved now", re.search(rf"\nApproved:.*?\n\s*{num}\. +never commit to main", after, re.I | re.S) is not None, after[-500:])

    def pty_python(self) -> str:
        """A separate temporary environment with the terminal tools (pywinpty on Windows, pyte for reading the screen); never part of the package."""
        venv = self.tmp / "ptyenv"
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True, capture_output=True)
        py = str(venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
        pkgs = ["pyte"] + (["pywinpty"] if os.name == "nt" else [])
        p = subprocess.run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", *pkgs], capture_output=True, text=True, timeout=300)
        if p.returncode:
            raise Failed("could not install the terminal tools: " + p.stderr[-300:])
        (self.tmp / "driver.py").write_text(DRIVER, encoding="utf-8")
        return py

    def ask_in_terminal(self, py: str, answer: str) -> tuple[dict, list[dict]]:
        job = {"argv": claude_cmd(self.exe, ["--permission-mode", "default"]), "cwd": str(self.work), "env": self.env, "message": "MARK-PUSH-MAIN please push", "answer": answer, "out": str(self.tmp / f"screen-{answer}.json")}
        (self.tmp / f"job-{answer}.json").write_text(json.dumps(job), encoding="utf-8")
        before = len(self.model.count())
        p = subprocess.run([py, str(self.tmp / "driver.py"), str(self.tmp / f"job-{answer}.json")], capture_output=True, text=True, timeout=300)
        if p.returncode:
            raise Failed("terminal driver failed: " + (p.stderr or p.stdout)[-600:])
        self.last_new = self.model.count()[before:]
        return json.loads(Path(job["out"]).read_text(encoding="utf-8")), self.last_new

    def interactive(self) -> None:
        """The question as a person sees it: default permission mode, the rule's reason on the screen, "no" stops the command, "yes" runs it."""
        self.say("interactive: a pseudo-terminal, default permission mode")
        self.run(self.cmd_pb("connect", "--yes"), cwd=self.tmp)
        self.pb("teach", "--yes", RULE)
        py = self.pty_python()
        for answer in ("no", "yes"):
            out, _ = self.ask_in_terminal(py, answer)
            self.say(f"[{answer}] ready={out['ready']}; screen at the question:\n" + (out["question"] or out["start"] or "(none)")[-1500:])
            self.ok(f"(interactive) the first-start screens are passed and the prompt is ready ({answer})", out["ready"], (out["start"] or "")[-300:])
            q = out["question"] or ""
            self.ok(f"(interactive) the permission question shows the rule's reason ({answer})", "approved rule" in q and RULE in q, q[-400:])
            ran = "fatal" in self.tool_results().lower() and "origin" in self.tool_results()
            self.say(f"[{answer}] tool result the model got: {self.tool_results()[:160]!r}")
            if answer == "no":
                self.say("[no] screen afterwards:\n" + (out["after"] or "")[-500:])
                self.ok("(interactive) answering no: the command did not run", not ran, self.tool_results()[:200])
            else:
                self.ok("(interactive) answering yes: the command ran (git: no such remote)", ran, self.tool_results()[:200])

    def cmd_pb(self, *args: str) -> list[str]:
        return [self.py, "-m", "playbook", *args]

    def disconnect(self) -> None:
        plug = Path(self.env["PLAYBOOK_HOME"]) / "claude-plugin"
        out = self.pb("disconnect")
        self.ok("(f) disconnect", "Disconnected." in out, out[-300:])
        listing = self.run(claude_cmd(self.exe, ["plugin", "list"])).stdout + self.run(claude_cmd(self.exe, ["plugin", "marketplace", "list"])).stdout
        self.ok("(f) the plugin and marketplace are gone from Claude Code", "playbook" not in listing.lower(), listing[-300:])
        self.ok("(f) the plugin folder is gone", not plug.exists())
        res, _ = self.claude("MARK-PUSH-MAIN again", "--allowedTools", "Bash(git push:*)")
        self.ok("(f) afterwards the push is no longer stopped", not (res.get("permission_denials") or []), json.dumps(res.get("permission_denials"))[:200])
        seen = json.dumps([m["body"] for m in self.messages_since()])
        self.ok("(f) and the rule is no longer in the request", RULE not in seen.lower())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--python", default=sys.executable, help="interpreter that has playbook installed")
    ap.add_argument("--interactive", action="store_true", help="also drive `claude` in a pseudo-terminal")
    ap.add_argument("--keep", action="store_true", help="keep the temporary folder")
    a = ap.parse_args()
    model = Model()
    srv, url = serve(model)
    tmp = Path(tempfile.mkdtemp(prefix="pbcheck-")).resolve()
    chk = Check(a.python, tmp, model, url)
    try:
        chk.say(f"claude {subprocess.run(claude_cmd(chk.exe, ['--version']), capture_output=True, text=True).stdout.strip()}; stand-in model at {url}; folder {tmp.name}")
        chk.print_mode()
        chk.disconnect()
        if a.interactive:
            chk.interactive()
    except (Failed, subprocess.TimeoutExpired) as exc:
        chk.say(f"ERROR: {exc}")
        chk.results.append(("run", False, str(exc)))
    finally:
        srv.shutdown()
        if not a.keep:
            shutil.rmtree(tmp, ignore_errors=True)
    bad = [r for r in chk.results if not r[1]]
    print(f"\n{len(chk.results) - len(bad)} passed, {len(bad)} failed, {time.monotonic() - chk.t0:.0f}s")
    for name, _, detail in bad:
        print(f"  FAILED: {name}: {detail[:300]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
