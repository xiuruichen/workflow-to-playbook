"""Builds made-up Claude Code session files in the shape Claude Code 2.1 writes them. Every project, message and id here is invented."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class Session:
    """s = Session(root, cwd="/work/shop"); s.say("never push to main"); s.call("Bash", {"command": "git push"}, "approved"); s.write()"""

    def __init__(self, root: Path, cwd: str = "/work/shop", sid: str = "s1", start: float = 1_790_000_000.0, branch: str = "main"):
        self.root, self.cwd, self.sid, self.t, self.branch, self.rows, self.n = Path(root), cwd, sid, start, branch, [], 0

    def row(self, kind: str, message: dict, **extra) -> dict:
        self.n += 1
        self.t += 30
        r = {"type": kind, "uuid": f"{self.sid}-{self.n}", "sessionId": self.sid, "cwd": self.cwd, "gitBranch": self.branch, "version": "2.1.346", "isSidechain": False,
             "timestamp": datetime.fromtimestamp(self.t, timezone.utc).isoformat().replace("+00:00", "Z"), "message": message, **extra}
        self.rows.append(r)
        return r

    def say(self, text: str, source: str | None = "typed", origin: str | None = "human", **extra) -> dict:
        """source: typed, queued, suggestion_accepted, sdk, system, None; origin: human, peer, task-notification, None."""
        more = {"promptSource": source} if source else {}
        if origin:
            more |= {"origin": {"kind": origin}, "turnOrigin": origin}
        return self.row("user", {"role": "user", "content": text}, **more, **extra)

    def assistant(self, text: str) -> dict:
        return self.row("assistant", {"role": "assistant", "content": [{"type": "text", "text": text}]})

    def call(self, tool: str, tool_input: dict, decided: str = "config", output: str = "ok", feedback: str = "", result: dict | None = None, **extra) -> dict:
        """decided: config (settings), classifier, approved, approved-session, rejected, blocked (by the classifier), none."""
        use = f"toolu_{self.sid}_{self.n}"
        self.row("assistant", {"role": "assistant", "content": [{"type": "tool_use", "id": use, "name": tool, "input": tool_input}]}, **extra)
        block = {"type": "tool_result", "tool_use_id": use, "content": output}
        more: dict = {"toolUseResult": result if result is not None else {"stdout": output}}
        if decided == "config":
            more["permissionDecision"] = {"decision": "accept", "source": "config", "reasonType": "mode"}
        elif decided == "classifier":
            more["permissionDecision"] = {"decision": "accept", "source": "config", "reasonType": "classifier"}
        elif decided in ("approved", "approved-session"):
            more["permissionDecision"] = {"decision": "accept", "source": "user_temporary", "grantScope": "session" if "-" in decided else "once", "reasonCode": "unknown"}
        elif decided == "rejected":
            block |= {"is_error": True, "content": "The user doesn't want to proceed with this tool use." + (f" To tell you how to proceed, the user said:\n{feedback}" if feedback else "")}
            more = {"toolUseResult": "User rejected tool use", "toolDenialKind": "user-rejected", "permissionDecision": {"decision": "reject", "source": "user_reject", "reasonCode": "unknown"}}
            if feedback:
                more |= {"userFeedback": feedback, "holdsPersonsWords": True}
        elif decided == "blocked":
            block |= {"is_error": True, "content": "Permission for this action was denied by the classifier."}
            more = {"toolUseResult": "denied", "toolDenialKind": "automode-blocked", "permissionDecision": {"decision": "reject", "source": "config", "reasonType": "classifier"}}
        return self.row("user", {"role": "user", "content": [block]}, **more, **extra)

    def answer(self, question: str, options: list[str], chosen: str) -> dict:
        q = {"question": question, "header": "Choice", "multiSelect": False, "options": [{"label": o, "description": ""} for o in options]}
        return self.call("AskUserQuestion", {"questions": [q]}, "approved", f'Your questions have been answered: "{question}"="{chosen}".',
                         result={"questions": [q], "answers": {question: chosen}, "annotations": {}})

    def interrupt(self) -> dict:
        return self.row("user", {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user]"}]}, rowSource="harness")

    def path(self) -> Path:
        return self.root / "projects" / self.cwd.replace("\\", "/").replace(":", "-").replace("/", "-") / f"{self.sid}.jsonl"

    def write(self, append: bool = False) -> Path:
        p = self.path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a" if append else "w", encoding="utf-8", newline="\n") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in self.rows)
        self.rows = []
        return p
