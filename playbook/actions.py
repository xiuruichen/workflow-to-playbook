"""What a tool call of a coding agent does, as a few words that can be compared: {"tool": "bash", "cmd": "git push", "flags": ["--force"], ...}.

One call can hold several commands (`npm test && git push`), so `describe` returns a list of acts. The same function is used when past sessions are
read and when a hook looks at a call about to run, so a rule means the same in both. Standard library only. Nothing here keeps a whole command: long
words, quoted text, environment values and here-documents are left out.
"""

from __future__ import annotations

import re
from fnmatch import fnmatch
from pathlib import PurePosixPath

SHELLS = {"bash": "bash", "powershell": "bash"}  # both are a command line; the engineer's rule is about the command, not the shell
EDITS = {"edit": "edit", "write": "edit", "multiedit": "edit", "notebookedit": "edit"}
WRAPPERS = {"sudo", "time", "nohup", "command", "exec", "env", "xargs", "timeout", "nice", "!", "{", "}", "doas", "do", "then", "else", "elif", "if", "while", "until"}
INNER = {"bash", "sh", "zsh", "dash", "pwsh", "powershell", "ssh", "cmd", "eval"}  # their quoted argument is a command line of its own
RUNNERS = {"npx", "bunx", "uvx", "pipx"}
SUBCOMMANDS = {"git", "npm", "pnpm", "yarn", "bun", "pip", "pip3", "uv", "docker", "kubectl", "gh", "cargo", "go", "poetry", "conda", "brew", "apt", "apt-get", "make", "terraform",
               "aws", "gcloud", "az", "helm", "heroku", "vercel", "wrangler", "supabase", "prisma", "alembic", "systemctl", "wandb", "hatch", "just", "ruff", "deno", "nx", "turbo", "rails", "bundle", "php", "flutter", "dotnet", "mvn", "gradle", "pre-commit", "fly", "flyctl", "pipenv"}
TWO_LEVELS = {"gh", "aws", "gcloud", "az", "supabase", "docker compose", "docker system", "docker image", "docker volume", "docker container", "docker network", "docker buildx",
              "uv pip", "uv tool", "npm run", "pnpm run", "yarn run", "bun run", "kubectl rollout", "kubectl config", "prisma migrate", "prisma db", "git stash", "git remote",
              "git worktree", "git submodule", "git bisect"}
VALUE_FLAGS = {"git": {"-C", "-c", "--git-dir", "--work-tree"}, "docker": {"--context", "-H", "--host", "-f", "--file", "-p", "--project-name", "--env-file"},
               "kubectl": {"-n", "--namespace", "--context", "--kubeconfig"}, "npm": {"--prefix", "-w", "--workspace"}, "pnpm": {"--filter", "-F", "-C", "--dir"}, "yarn": {"--cwd"},
               "gh": {"-R", "--repo", "--hostname"}, "make": {"-C", "-f"}, "uv": {"--directory", "--project"}, "helm": {"-n", "--namespace", "--kube-context"}, "mvn": {"-f", "--file", "-pl", "-s"}, "gradle": {"-p", "-b"}, "terraform": {"-chdir"}}
WRAPPER_VALUES = {"sudo": {"-u", "-g", "-h", "-p", "-C"}, "xargs": {"-n", "-I", "-P", "-L", "-a", "-d", "-s"}, "timeout": {"-s", "-k"}, "nice": {"-n"}, "env": {"-u", "-C"}}
CARRIERS = {"uv run", "poetry run", "pipenv run", "hatch run", "conda run", "pnpm exec", "npm exec", "yarn exec", "bundle exec", "srun", "watch", "docker exec", "kubectl exec",
            "docker run", "docker compose exec", "docker compose run"}  # they run another command, given after their own options
HARMLESS = {"--dry-run", "--dryrun", "--help", "--version", "--abort", "--check"}  # the same command, but it changes nothing (or undoes itself)
ALIASES = {"npm i": "npm install", "npm in": "npm install", "pnpm i": "pnpm install", "npm t": "npm test", "bun i": "bun install", "docker-compose": "docker compose", "pip3 install": "pip install"}
SAFE_WORD = re.compile(r"^[A-Za-z0-9@._/:~^=+-]{1,60}$")
MAX_ACTS, MAX_ARGS = 12, 6


SECRET_ARG = re.compile(r"(?i)(?<![\w-])(--?(?:[a-z]+-)*(?:password|passwd|passphrase|token|secret|api-?key|access-?key|secret-?key))(?:=|[ \t]+(?!-))(?:\"[^\"\n]*\"|'[^'\n]*'|[^\s;|&]+)")  # --password x: the value is dropped
USER_PASS = re.compile(r"(?<![\w-])(-u|--user|--proxy-user)(?:=|[ \t]*)[\"']?[^\s:\"'/]+:[^\s\"']+[\"']?")  # curl -u name:password
P_IS_PASSWORD = {"mysql", "mysqldump", "mysqladmin", "mariadb", "mariadb-dump", "sshpass", "docker login", "podman login", "redis-cli"}


class Quoted(str):
    """A quoted word with a space in it: text, not something to compare. Used only as a program path or as the command line given to `bash -c`."""


def _words(command: str) -> list[list[str]]:
    """The simple commands of a shell line as lists of words. Operators, subshells and `{ }` split."""
    def document(m):  # a here-document is data, unless a shell reads it; the rest of its first line is still command
        return f" {m[3]}\n" + (m[4] if re.search(r"(^|[\s;&|/])(bash|sh|zsh)(\s+-\w+)*\s*$", command[max(0, m.start() - 60):m.start()]) else "")

    command = SECRET_ARG.sub(r"\1", USER_PASS.sub(r"\1", command))
    if command.count("<<") <= 40:  # more is not a real command, and would take seconds
        command = re.sub(r"<<-?\s*(['\"]?)(\w+)\1([^\n]*)\n([\s\S]*?)^[ \t]*\2[ \t]*$", document, command, flags=re.M)
    command = re.sub(r"[<>]\(", "; ", command)  # <(command)
    command = re.sub(r"(^|[;\n(]\s*)\$[\w:]+\s*=\s*(?=\S)", r"\1; ", command)  # PowerShell: $x = command
    out: list[list[str]] = [[]]
    i, n, word, quoted = 0, len(command), "", False
    started, substituted = False, []

    def end():
        nonlocal word, started, quoted
        if started:
            out[-1].append(Quoted(word) if quoted and re.search(r"\s", word) else word)
        word, started, quoted = "", False, False

    while i < n and len(out) <= 60:
        ch = command[i]
        if ch in "'\"":
            j = i + 1
            while j < n and command[j] != ch:
                j += 2 if command[j] == "\\" and ch == '"' else 1
            word, started, quoted = word + command[i + 1:j], True, True
            if ch == '"':
                substituted += re.findall(r"\$\(([^()]*)\)", command[i + 1:j])
            i = j + 1
            continue
        if ch == "\\" and i + 1 < n:
            if command[i + 1] == "\n":
                i += 2
                continue
            if command[i + 1] in " \"'$&|;()":
                word, started = word + command[i + 1], True
                i += 2
                continue
            word, started = word + ch, True  # a Windows path
        elif ch == "#" and not started:
            while i < n and command[i] != "\n":
                i += 1
            continue
        elif ch in "\n;|&()" or (ch in "{}" and not started and (i + 1 == n or command[i + 1].isspace() or command[i + 1] in ";)")):
            if ch == "&" and word[-1:] in "><" and started:  # 2>&1
                word += ch
            else:
                end()
                if out[-1]:
                    out.append([])
        elif ch.isspace():
            end()
        else:
            word, started = word + ch, True
        i += 1
    end()
    return [w for w in out if w] + [w for text in substituted[:10] for w in _words(text)]  # "... $(command) ..."


def _act(words: list[str]) -> dict | None:
    kept, skip = [], False
    for w in words:  # without redirections: `> out.txt`, `2>&1`, `<in`
        if skip:
            skip = False
        elif not isinstance(w, Quoted) and (m := re.match(r"^(\d|&)?(>>?|<)(.*)$", w)):
            skip = not m[3]
        else:
            kept.append(w)
    words, wrapped, wrapper = kept, False, ""
    while words and (re.match(r"^[A-Za-z_]\w*=", words[0]) or words[0] in WRAPPERS or (wrapped and (words[0].startswith("-") or re.match(r"^\d+[smh]?$", words[0])))):
        wrapped, wrapper = True, words[0] if words[0] in WRAPPERS else wrapper
        words = words[2:] if words[0] in WRAPPER_VALUES.get(wrapper, ()) else words[1:]
    if not words:
        return None
    prog = re.sub(r"\.(exe|cmd|ps1|bat)$", "", words[0].replace("\\", "/").rsplit("/", 1)[-1], flags=re.I).lower()
    rest, first = words[1:], prog
    if prog == "docker-compose":
        prog, rest = "docker", ["compose", *rest]
    if prog in RUNNERS or prog == "cargo":
        while rest and rest[0][:1] in ("-" if prog in RUNNERS else "+"):
            rest = rest[1:]
    if prog in RUNNERS and rest and rest[0] and not rest[0].startswith("-"):
        prog, rest = str(rest[0]).rsplit("/", 1)[-1].lower(), rest[1:]
    if re.match(r"^python[\d.]*$|^py$", prog) and "-m" in rest and rest.index("-m") + 1 < len(rest):
        k = rest.index("-m")
        prog, rest = str(rest[k + 1]).lower(), rest[k + 2:]
    if prog in ("cd", "pushd", "popd", "echo", "set", "export", "true", ":", "then", "do", "done", "fi", "else", "if", "for", "while", "read", "case", "esac", ""):
        return None
    if not SAFE_WORD.match(prog) or prog.startswith("-"):
        return None
    via = first if first in RUNNERS else ""
    cmd, flags, args, skip = prog, [], [], False
    levels = 1 if prog in SUBCOMMANDS else 0
    if prog in P_IS_PASSWORD or f"{prog} {rest[0] if rest else ''}" in P_IS_PASSWORD:  # -pSECRET, -p SECRET, redis-cli -a SECRET
        attached = prog not in ("docker", "podman", "sshpass", "redis-cli")
        rest = [w for k, w in enumerate(rest) if not (re.match(r"^-[pa].+", w) or (not attached and k and rest[k - 1] in ("-p", "-a")))]
    for w in rest:
        if skip:
            skip = False
            continue
        if isinstance(w, Quoted):
            continue
        if w.startswith("-") and len(w) > 1:
            name = w.split("=", 1)[0]
            if name in VALUE_FLAGS.get(prog, ()) and "=" not in w:
                skip = True
                continue
            if re.match(r"^-[A-Za-z]{2,5}$", w) and prog in ("rm", "git", "ls", "tar", "grep", "cp", "chmod", "chown"):
                flags += [f"-{c}" for c in w[1:]]
            elif SAFE_WORD.match(name):
                flags.append(name)
            continue
        if levels and SAFE_WORD.match(w):
            cmd, levels = f"{cmd} {w.lower()}", levels - 1
            if cmd in TWO_LEVELS or (prog in TWO_LEVELS and cmd.count(" ") == 1):
                levels = 1
            continue
        if SAFE_WORD.match(w) and len(args) < MAX_ARGS:
            args.append(w)
    if cmd == "git push" and "-f" in flags:
        flags.append("--force")
    if cmd == "git push" and any(a.startswith("+") for a in args):
        flags.append("--force")
    if prog == "rm":
        flags += [long for short, long in (("-r", "--recursive"), ("-R", "--recursive"), ("-f", "--force")) if short in flags]
    return {"tool": "bash", "cmd": ALIASES.get(cmd, cmd), "flags": sorted(set(flags))[:12], "args": args, **({"via": via} if via else {})}


def _written(words: list[str], act: dict | None) -> list[str]:
    """Files a command changes: `> f`, `tee f`, `sed -i f`, `cp a f`, `rm f`. A rule about a file means these too, not only the agent's own edit tool."""
    files = []
    for k, w in enumerate(words):
        if not isinstance(w, Quoted) and (m := re.match(r"^(\d|&)?>>?(.*)$", w)):
            files.append(m[2] or (words[k + 1] if k + 1 < len(words) else ""))
    args, cmd, flags = (act or {}).get("args", []), (act or {}).get("cmd"), (act or {}).get("flags", [])
    if cmd in ("tee", "out-file", "set-content", "add-content", "rm", "del", "remove-item", "truncate", "touch", "git rm"):
        files += args
    elif cmd in ("cp", "mv", "copy", "move", "copy-item", "move-item", "git mv", "rsync", "ln"):
        files += args if "m" in cmd.split()[-1][:1] else args[-1:]
    elif cmd in ("sed", "perl") and any(f.startswith(("-i", "-pi", "--in-place")) for f in flags):
        files += args
    elif cmd in ("git checkout", "git restore") and "--" in words:
        files += [w for w in words[words.index("--") + 1:] if not isinstance(w, Quoted)]
    return [f for f in files if f and SAFE_WORD.match(f.replace("\\", "/")) and f not in ("/dev/null", "NUL", "$null") and not f.startswith("&")][:MAX_ARGS]


def _acts(command: str, depth: int = 0, cwd: str = "") -> list[dict]:
    out = []
    for words in _words(command):
        act = _act(words)
        if act:
            out.append(act)
        out += [{"tool": "edit", "path": _rel(f, cwd), "new": False} for f in _written(words, act)]
        inner = [w for w in words[1:] if isinstance(w, Quoted)]
        if act and act["cmd"] in INNER and inner and depth < 3:
            out += _acts(inner[-1], depth + 1, cwd)
        if not act or depth >= 3:
            continue
        rest: list[str] = []
        if act["cmd"] == "find" and (k := next((n for n, w in enumerate(words) if w in ("-exec", "-execdir", "-ok")), 0)):
            rest = words[k + 1:]
        elif act["cmd"] in CARRIERS:
            if "--" in words:
                rest = words[words.index("--") + 1:]
            elif act["cmd"].split()[0] not in ("docker", "kubectl"):  # there the first word after the options is an image or a container
                rest = words[len(act["cmd"].split()):]
                while rest and rest[0].startswith("-"):
                    rest = rest[1:]
        more = _act(rest) if rest else None
        out += [more] if more else []
    return out


def _rel(path: str, cwd: str) -> str:
    """The path inside the project, with forward slashes; a path outside it keeps only its file name behind `../`."""
    p, c = path.replace("\\", "/"), (cwd or "").replace("\\", "/").rstrip("/")
    if c and p.lower().startswith(c.lower() + "/"):
        return p[len(c) + 1:]
    if re.match(r"^([A-Za-z]:)?/", p) or p.startswith("~"):
        return "../" + PurePosixPath(p).name
    return p.removeprefix("./")


def describe(tool: str, tool_input: dict | None, cwd: str = "", branch: str = "") -> list[dict]:
    """The acts of one tool call; [] for a call with nothing worth comparing."""
    tool, given = str(tool or ""), tool_input if isinstance(tool_input, dict) else {}
    low = tool.lower()
    extra = {"branch": branch[:60]} if branch and SAFE_WORD.match(branch) else {}
    if low in SHELLS:
        acts = _acts(str(given.get("command") or "")[:20000], 0, cwd)
        unique: list[dict] = []
        for a in acts:
            a.update(extra)
            if a.get("cmd") == "git push" and len(a["args"]) > 1 and (to := a["args"][-1].lstrip("+").rsplit(":", 1)[-1].removeprefix("refs/heads/")) not in ("", "HEAD"):
                a["branch"] = to  # what the push changes, whatever is checked out
            if a not in unique:
                unique.append(a)
        return unique[:MAX_ACTS]
    if low in EDITS:
        path = given.get("file_path") or given.get("notebook_path")
        return [{"tool": "edit", "path": _rel(str(path), cwd)[:200], "new": low == "write", **extra}] if path else []
    if low.startswith("mcp__"):
        return [{"tool": low[:80], **extra}]
    return [{"tool": low[:40], **extra}] if low in ("webfetch", "websearch", "agent", "task") else []


KEYS = ("tool", "cmd", "flag", "arg", "path", "branch")


def fits(when: dict, act: dict) -> bool:
    """True if `act` meets every condition of `when`. `cmd` also matches its longer forms (`git` fits `git push`), `path`, `arg` and `branch` take
    wildcards (`migrations/*`, `*.lock`). `any` holds several such conditions, one is enough. An unknown key never fits: a rule this version cannot read must not fire."""
    if isinstance(when, dict) and set(when) == {"any"}:
        return isinstance(when["any"], list) and any(isinstance(w, dict) and "any" not in w and fits(w, act) for w in when["any"])
    if not when or any(k not in KEYS for k in when):
        return False
    for k, want in when.items():
        want = str(want)
        if k == "cmd":
            want = ALIASES.get(want, want).replace("docker-compose ", "docker compose ")
            if not (want in (act.get("cmd"), act.get("via")) or str(act.get("cmd", "")).startswith(want + " ")):
                return False
            harmless = HARMLESS & set(act.get("flags", ())) or (act.get("cmd") in ("git clean", "git push", "rsync", "make") and {"-n"} & set(act.get("flags", ())))
            if harmless and when.get("flag") not in harmless:
                return False
        elif k == "flag":
            if want not in act.get("flags", ()):
                return False
        elif k == "arg":
            if not any(fnmatch(a, want) for a in act.get("args", ())):
                return False
        elif k == "path":
            p, want = str(act.get("path", "")).lower(), want.lower()  # two of the three systems ignore case in file names
            if not p or not (fnmatch(p, want) or fnmatch(p.rsplit("/", 1)[-1], "*" + want if want.startswith(".") and want.count(".") > 1 else want) or p.startswith(want.rstrip("/*") + "/") or p == want.rstrip("/*")):
                return False
        elif not fnmatch(str(act.get(k, "")), want):
            return False
    return True


def show(act: dict) -> str:
    """One short line for a person: `git push --force (branch main)`, `edit tests/test_a.py`."""
    if act.get("tool") == "bash":
        text = " ".join([act["cmd"], *act.get("flags", []), *act.get("args", [])])
    else:
        text = f"{act.get('tool')} {act.get('path', '')}".strip()
    return text + (f" (branch {act['branch']})" if act.get("branch") else "")
