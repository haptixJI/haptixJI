"""How much memory Windows can still hand out before the game starts.

Windows keeps one shared pool, the "commit limit": RAM plus the page file.
Every program's memory counts against it, used or not. The game commits about
22 GB on its own (measured on a 31 GB PC), so when other programs have already
taken most of the pool the game freezes or closes even though RAM looks free.
This reads the pool through ``GlobalMemoryStatusEx`` and says in plain words
whether the game is likely to fit.
"""

from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass

GAME_COMMIT_MB = 22 * 1024  # what the game committed in a real run
MARGIN_MB = 4 * 1024  # room for the launcher, Windows and the graphics driver


@dataclass(frozen=True)
class Memory:
    ram_mb: int  # physical memory installed
    ram_free_mb: int
    commit_limit_mb: int  # RAM plus page file
    commit_free_mb: int  # what is left to hand out right now


class _Status(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def read() -> Memory | None:
    """The figures now, or None where Windows cannot be asked."""
    if os.name != "nt":
        return None
    status = _Status()
    status.dwLength = ctypes.sizeof(_Status)
    try:
        ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
    except (OSError, AttributeError):
        return None
    if not ok:
        return None
    mb = 1 << 20
    return Memory(
        ram_mb=status.ullTotalPhys // mb,
        ram_free_mb=status.ullAvailPhys // mb,
        commit_limit_mb=status.ullTotalPageFile // mb,
        commit_free_mb=status.ullAvailPageFile // mb,
    )


def advice(memory: Memory | None) -> str:
    """One sentence for the Play page: empty when there is room."""
    if memory is None:
        return ""
    need = GAME_COMMIT_MB + MARGIN_MB
    if memory.commit_free_mb >= need:
        return ""
    free_gb = memory.commit_free_mb / 1024
    limit_gb = memory.commit_limit_mb / 1024
    room = (
        "Close browsers and other programs first."
        if memory.commit_limit_mb >= memory.ram_mb + 16 * 1024
        else "Let Windows manage the page file (Advanced system settings > Performance > Advanced > Virtual memory)."
    )
    return (
        f"Windows has {free_gb:.0f} GB of memory left to give (of {limit_gb:.0f} GB) and the game needs about "
        f"{GAME_COMMIT_MB // 1024} GB. It may freeze or close. {room}"
    )
