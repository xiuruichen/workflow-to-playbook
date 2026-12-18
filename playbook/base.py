"""Where the beta keeps its files, and how it writes them. Only the standard library: the Claude Code hooks import this on every action, and importing
pydantic there would add a third of a second to each one. `store.py` and `config.py` re-export these names."""

from __future__ import annotations

import contextlib
import os
import sys
import time
import uuid
from pathlib import Path


def default_data_dir() -> Path:
    """Per-user local app-data folder (never inside a cloud-synced folder by default)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "WorkflowPlaybook"


class UserError(Exception):
    """Something the person can fix, in one or two plain sentences. The command line prints it without a traceback."""


class StoreError(UserError):
    pass


def home() -> Path:
    env = os.environ.get("PLAYBOOK_HOME")
    return Path(env).expanduser() if env else default_data_dir() / "beta"


def _private_dir(path: Path) -> Path:
    """Create the folder owner-only. A folder that already exists is the user's own choice (it may be shared on purpose): its mode is left alone."""
    if not path.exists():
        try:
            path.mkdir(parents=True)
        except FileExistsError:  # another process created it a moment ago (and is setting its mode)
            return path
        if os.name != "nt":
            os.chmod(path, 0o700)
    return path


def _path(name: str) -> Path:
    return _private_dir(home()) / name


LOCK_WAIT = 15.0  # seconds; the hook that answers a typed message sets less, because Claude Code ends it after 10


@contextlib.contextmanager
def _locked(path: Path):
    """An exclusive lock for `path` held by one process at a time (a sidecar `.lock` file; msvcrt on Windows, flock elsewhere)."""
    lock = path.with_name(path.name + ".lock")
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, 0)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise StoreError(f"{path.name} is in use by another playbook process. Close it and try again.") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == "nt":
                import msvcrt

                os.lseek(fd, 0, 0)
                with contextlib.suppress(OSError):
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def write_atomic(path: Path, text: str, shared: bool = False) -> None:
    """Replace the file in one step, so a crash leaves the old text or the new, never half of it. `shared` is for a file that belongs to the
    user's project (CLAUDE.md): no lock file beside it, and the usual permissions instead of owner-only."""
    with (contextlib.nullcontext() if shared else _locked(path)):
        _write_unlocked(path, text, shared)


def _write_unlocked(path: Path, text: str, shared: bool = False) -> None:
    if path.is_symlink():
        path = path.resolve()  # write through to the target: replacing the link would leave the real file unchanged
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666 if shared else 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(20):  # on Windows the target can be open in another process (the MCP server reading it) for a moment
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 19:
                    raise StoreError(f"{path.name} is open in another program and could not be replaced. Close it and try again; nothing was lost.") from None
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _append_lines(path: Path, lines: list[str]) -> None:
    """Append whole lines. The caller holds the lock."""
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                raise StoreError(f"The last line of {path} is incomplete (a write was cut short). Delete that line, then try again; nothing was added.")
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "ab") as f:
        f.write("".join(line + "\n" for line in lines).encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
