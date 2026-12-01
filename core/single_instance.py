"""Keep a single recording instance per machine.

Two instances compete for the same loopback endpoint and write into separate
output folders, which produces two half-broken recordings at the same time.
A named Windows mutex is released by the OS when the process dies, so a crashed
run never leaves a stale lock behind.
"""

from __future__ import annotations

import ctypes
import logging
import os

logger = logging.getLogger(__name__)

MUTEX_NAME = "MeikLabs.Transcriptor.MeetingAssistant"
ERROR_ALREADY_EXISTS = 183

# The mutex lives as long as its handle; keeping the handles referenced keeps the
# lock held for the whole process lifetime.
_held_handles: list[int] = []


def acquire_single_instance(name: str = MUTEX_NAME) -> bool:
    """Return ``False`` when another recording instance already holds the lock."""

    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateMutexW(None, False, name)
    except (OSError, AttributeError):  # pragma: no cover - defensive
        logger.exception("Could not create the single-instance mutex")
        return True
    if not handle:
        return True
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _held_handles.append(handle)
    return True
