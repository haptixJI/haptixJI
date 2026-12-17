"""Telling Windows to run the engine on the high-performance graphics card.

Matters on PCs with more than one GPU (most laptops): Windows may otherwise run
the game on the integrated one, which is very slow. The setting is the
per-program value Windows Settings writes under
``HKCU\\Software\\Microsoft\\DirectX\\UserGpuPreferences``.
"""

from __future__ import annotations

import os
from pathlib import Path

SUBKEY = r"Software\Microsoft\DirectX\UserGpuPreferences"


def preference(field: str) -> str | None:
    key, sep, value = field.partition("=")
    if sep and key.strip().lower() == "gpupreference":
        return value.strip()
    return None


def high_performance_value(current: str) -> str:
    """``current`` with ``GpuPreference=2;`` first and any other settings for
    the program (such as AutoHDREnable) kept."""
    out = "GpuPreference=2;"
    for field in current.split(";"):
        if field.strip() and preference(field) is None:
            out += field + ";"
    return out


def is_high(current: str) -> bool:
    return any(preference(f) == "2" for f in current.split(";"))


def available() -> bool:
    return os.name == "nt"


def read(exe: str | os.PathLike[str]) -> str | None:
    """The stored value for the program, ``""`` if none, None if unreadable."""
    if not available():
        return None
    import winreg  # noqa: PLC0415 - Windows only

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, SUBKEY) as key:
            return str(winreg.QueryValueEx(key, str(Path(exe)))[0])
    except FileNotFoundError:
        return ""
    except OSError:
        return None


def set_high(exe: str | os.PathLike[str]) -> bool:
    if not available():
        return False
    import winreg  # noqa: PLC0415 - Windows only

    current = read(exe) or ""
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, SUBKEY) as key:
            winreg.SetValueEx(key, str(Path(exe)), 0, winreg.REG_SZ, high_performance_value(current))
        return True
    except OSError:
        return False
