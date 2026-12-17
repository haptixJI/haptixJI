"""Where things live on disk."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from .branding import APP_ID, ENGINE_EXE

# The game's executable, inside the game folder.
GAME_EXE = "game_scarlett_master.exe"

# The engine keeps one settings folder per title, named by the title id.
TITLE_DIR = "7952987A"


def _home() -> Path:
    return Path.home()


def config_dir() -> Path:
    """Where the launcher keeps its own configuration."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(_home() / "AppData" / "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(_home() / ".config")
    return Path(base) / APP_ID


def last_run_log() -> Path:
    """The engine's output from the most recent Play, kept for the memory report."""
    return config_dir() / "last-run.log"


def engine_root() -> Path:
    """The engine's default root for its data and cache folders."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(_home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(_home() / ".local" / "share")
    return Path(base) / "larp"


def default_data_dir() -> Path:
    return engine_root() / "data"


def default_cache_dir() -> Path:
    return engine_root() / "cache"


def settings_ini_path(data_dir: str | os.PathLike[str]) -> Path:
    """The engine's settings file for the title, inside its data folder."""
    return Path(data_dir) / TITLE_DIR / "settings.ini"


def bundled_engine_dir() -> Path | None:
    """The folder the launcher program itself sits in, if the engine is beside
    it. That is how the installer lays things out, so nothing needs choosing."""
    if not getattr(sys, "frozen", False):
        return None
    here = Path(sys.executable).resolve().parent
    return here if (here / ENGINE_EXE).is_file() else None


def asset(name: str) -> Path:
    """A file shipped with the launcher (an icon, say)."""
    bundled = getattr(sys, "_MEIPASS", None)  # set inside a PyInstaller exe
    base = Path(bundled) / "mylauncher" if bundled else Path(__file__).parent
    return base / "assets" / name
