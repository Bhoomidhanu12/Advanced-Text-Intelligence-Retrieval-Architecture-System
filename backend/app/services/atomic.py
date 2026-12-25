"""Atomic file writes (D1).

Write to a temporary file in the destination directory, flush and fsync, then ``os.replace`` it over
the destination. A crash or an exception mid-write leaves the previous file intact and removes the
temporary file. File formats are unchanged.

Limits (honest): this protects against torn files. It does not serialise concurrent read-modify-write
sequences, so two writers updating the same record still resolve as last-writer-wins.
"""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

TEMP_PREFIX = ".tmp-"
TEMP_SUFFIX = ".part"


def _atomic_write(path: Path, write: Callable[[BinaryIO], None]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = _mkstemp(path.parent)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            write(fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _mkstemp(directory: Path) -> tuple[int, str]:
    import tempfile

    return tempfile.mkstemp(prefix=TEMP_PREFIX, suffix=TEMP_SUFFIX, dir=directory)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    _atomic_write(path, lambda fh: fh.write(data))


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    atomic_write_bytes(path, text.encode(encoding))


def atomic_save_npy(path: Path, array) -> None:
    import numpy as np

    _atomic_write(path, lambda fh: np.save(fh, array))


def sweep_stale_temp_files(root: Path, *, older_than_seconds: float = 3600.0) -> int:
    """Remove leftover ``.tmp-*.part`` files from interrupted writes. Never touches other files."""
    if not root.exists():
        return 0
    cutoff = time.time() - older_than_seconds
    removed = 0
    for p in root.rglob(f"{TEMP_PREFIX}*{TEMP_SUFFIX}"):
        try:
            if p.is_file() and p.stat().st_mtime < cutoff:
                p.unlink()
                removed += 1
        except OSError:
            continue
    return removed
