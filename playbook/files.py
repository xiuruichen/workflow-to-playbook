"""Writing and reading the research tools' own files so that an interrupted write cannot leave half a file, and a damaged one is explained in a sentence."""

from __future__ import annotations

import contextlib
import os
import time
import uuid
from pathlib import Path


class DataError(ValueError):
    """A file or session that cannot be used, in one or two plain sentences. The command line prints it without a traceback."""


def write_text(path: Path, text: str) -> None:
    """Replace `path` in one step: a crash leaves the old text or the new, never half of it."""
    path = Path(path)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for attempt in range(20):  # on Windows another program may hold the target open for a moment
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()
