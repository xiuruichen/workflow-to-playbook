"""Check the built wheel and sdist before they are released: nothing private inside, the sample data inside.

Usage: python scripts/check_dist.py dist/
Fails (exit 1) if there is not exactly one wheel and one sdist, a file name or text content looks private (.env, sessions, a checks file, the stored
events, rules or agreement, handoff notes, a personal folder path), the version inside either file differs from playbook/__init__.py, the console command
is wrong, or the sample CSV or a core module is missing from the wheel.
"""

from __future__ import annotations

import re
import sys
import tarfile
import zipfile
from pathlib import Path

BAD_NAMES = (".env", "sessions/", "checks.jsonl", "answers.jsonl", "judgment.json", "reviews.json", "handoff", ".pbx", ".git/", ".venv/",
             "events.jsonl", "guidance.json", "sources.json", "asked.jsonl", "remarks.json")
BAD_TEXT = ("password=", "wandb_api_key=")  # a secret-looking line
# A personal folder: C:\Users\<name>, /Users/<name>, /home/<name>. Placeholders and the names CI machines and documentation use are not personal.
PERSONAL_PATH = re.compile(r"(?:[A-Za-z]:[\\/]+Users[\\/]+|/Users/|/home/)([^\\/\s\"'<>*:;,)(\]\[|]+)")
GENERIC_NAMES = {"runner", "user", "username", "you", "name", "me", "public", "default", "example", "someone", "yourname", "your-name", "all", "build", "vsts", "appveyor"}


def personal_path(text: str) -> str | None:
    """The first personal-looking folder name in `text` (a real user's name, not a placeholder), or None."""
    for m in PERSONAL_PATH.finditer(text):
        name = m.group(1).strip("{}%$").lower()
        if name and name not in GENERIC_NAMES and not name.startswith(("<", "{", "$", "%")):
            return m.group(0)
    return None
TEXT_SUFFIXES = (".py", ".md", ".toml", ".txt", ".csv", ".json", ".cfg", ".yml", ".yaml", ".in")


REQUIRED = ("playbook/__main__.py", "playbook/hooks.py", "playbook/connect.py", "playbook/doctor.py", "playbook/mcp_server.py", "playbook/coding.py",
            "playbook/transcripts.py", "playbook/actions.py", "playbook/events.py", "playbook/data/sample_checks.csv")
VERSION = re.compile(r"""__version__\s*=\s*["']([^"']+)["']""")


def members(path: Path):
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                yield n, z.read(n)
    else:
        with tarfile.open(path) as t:
            for m in t.getmembers():
                if m.isfile():
                    yield m.name, t.extractfile(m).read()


def main(dist: Path) -> int:
    wheels, sdists = sorted(dist.glob("*.whl")), sorted(dist.glob("*.tar.gz"))
    if len(wheels) != 1 or len(sdists) != 1:
        print(f"Expected exactly one wheel and one sdist, found {[f.name for f in [*wheels, *sdists]]}")
        return 1
    version = VERSION.search((Path(__file__).resolve().parent.parent / "playbook" / "__init__.py").read_text(encoding="utf-8")).group(1)
    problems = []
    for f in (*wheels, *sdists):
        names, versions = [], []
        try:
            found = list(members(f))
        except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError) as exc:
            problems.append(f"{f.name} cannot be read ({type(exc).__name__})")
            continue
        for name, data in found:
            low = name.lower().replace("\\", "/")
            names.append(low)
            problems += [f"{f.name}: {name} (name looks private: {b})" for b in BAD_NAMES if b in low and not low.endswith("/.gitignore")]
            if low.endswith(("/metadata", "/pkg-info")) and low.count("/") <= 2:
                versions += re.findall(r"^Version: (\S+)", data.decode("utf-8", "replace"), re.M)
            if low.endswith("playbook/__init__.py"):
                versions += VERSION.findall(data.decode("utf-8", "replace"))
            if low.endswith("entry_points.txt") and "playbook = playbook.__main__:main" not in data.decode("utf-8", "replace"):
                problems.append(f"{f.name}: the `playbook` command does not point to playbook.__main__:main")
            if low.endswith(TEXT_SUFFIXES):
                text = data.decode("utf-8", "replace")
                if "/tests/" in low or low.startswith("tests/"):
                    continue
                problems += [f"{f.name}: {name} contains {t!r}" for t in BAD_TEXT if t in text.lower()]
                if personal_path(text):
                    problems.append(f"{f.name}: {name} contains a personal path")
        if len(versions) < 2 or set(versions) != {version}:
            problems.append(f"{f.name}: versions inside it are {sorted(set(versions)) or 'missing'}, expected {version}")
        if f.suffix == ".whl":
            problems += [f"{f.name}: {m} is missing" for m in REQUIRED if m not in names]
        print(f"{f.name}: {len(names)} files")
    for p in problems:
        print("PROBLEM:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "dist")))
