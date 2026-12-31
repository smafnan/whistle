"""One running copy per user on Linux and macOS: a file lock that ends with the process."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def lock_file(name: str, held: dict[int, object]) -> tuple[int, bool]:
    """Take the lock called `name`; returns (handle, whether another copy already has it)."""
    import fcntl

    folder = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir())
    path = folder / f"{name.rsplit(chr(92), 1)[-1]}.{os.getuid()}.lock"
    handle = path.open("a")
    held[handle.fileno()] = handle
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return handle.fileno(), False
    except OSError:
        return handle.fileno(), True
