"""A plain checklist of what is ready, for the Play page."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import runtimes
from .branding import ENGINE_EXE
from .config import Config
from .paths import GAME_EXE


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    text: str


def checks(config: Config) -> list[Check]:
    """Game, engine and runtimes, always in that order."""
    out: list[Check] = []

    game = Path(config.game_dir) / GAME_EXE if config.game_dir.strip() else None
    if game is not None and game.is_file():
        out.append(Check("Game", True, f"Game found: {config.game_dir}"))
    else:
        out.append(Check("Game", False, f"Game not found. Choose the folder that contains {GAME_EXE}."))

    engine = Path(config.engine_dir) / ENGINE_EXE if config.engine_dir.strip() else None
    if engine is not None and engine.is_file():
        out.append(Check("Engine", True, "Engine ready."))
        state = runtimes.status(config.engine_dir)
        needed = [(r, ok) for r, ok in state if not r.optional]
        missing = [r.name for r, ok in needed if not ok]
        if not missing:
            out.append(Check("Runtimes", True, "Runtimes (DLSS, frame generation and so on) are installed."))
        else:
            out.append(Check("Runtimes", False, f"Runtimes missing: {len(missing)} of {len(needed)}. Use step 2 under First-time setup."))
    else:
        out.append(Check("Engine", False, f"{ENGINE_EXE} was not found. Open the Advanced page and choose the engine folder."))
        out.append(Check("Runtimes", False, "Needs the engine first."))
    return out
