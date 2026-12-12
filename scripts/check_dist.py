"""Check the built wheel and sdist before they are released: nothing private inside, the sample data inside.

Usage: python scripts/check_dist.py dist/
Fails (exit 1) if a file name or text content looks private (.env, sessions, a checks file, handoff notes, a personal folder path), or the packaged sample CSV is missing.
"""

from __future__ import annotations

import re
import sys
import tarfile
import zipfile
from pathlib import Path

BAD_NAMES = (".env", "sessions/", "checks.jsonl", "answers.jsonl", "judgment.json", "reviews.json", "handoff", ".pbx", ".git/", ".venv/")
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
    files = sorted([*dist.glob("*.whl"), *dist.glob("*.tar.gz")])
    if len(files) < 2:
        print(f"Expected a wheel and an sdist in {dist}, found {[f.name for f in files]}")
        return 1
    problems = []
    for f in files:
        names = []
        for name, data in members(f):
            low = name.lower()
            names.append(name)
            problems += [f"{f.name}: {name} (name looks private: {b})" for b in BAD_NAMES if b in low.replace("\\", "/") and not low.endswith("/.gitignore")]
            if low.endswith(TEXT_SUFFIXES):
                text = data.decode("utf-8", "replace").lower()
                problems += [f"{f.name}: {name} contains {t!r}" for t in BAD_TEXT if t in text and not name.startswith(("tests/",)) and "/tests/" not in name]
                if (hit := personal_path(data.decode("utf-8", "replace"))) and not name.startswith(("tests/",)) and "/tests/" not in name:
                    problems.append(f"{f.name}: {name} contains a personal path ({hit})")
        if not any(n.endswith("playbook/data/sample_checks.csv") for n in names):
            problems.append(f"{f.name}: playbook/data/sample_checks.csv is missing")
        print(f"{f.name}: {len(names)} files")
    for p in problems:
        print("PROBLEM:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "dist")))
