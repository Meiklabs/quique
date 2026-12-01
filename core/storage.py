"""Disk-space checks for long recordings."""

from __future__ import annotations

import shutil
from pathlib import Path


def free_disk_gb(path: Path) -> float | None:
    """Return the free space in GB for the volume holding ``path``.

    ``None`` means the volume could not be read, so callers can skip the check
    instead of inventing a number.
    """

    target = path
    while not target.exists() and target.parent != target:
        target = target.parent
    try:
        return shutil.disk_usage(target).free / 1_000_000_000
    except OSError:
        return None
