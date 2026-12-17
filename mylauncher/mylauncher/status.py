"""A plain checklist of what is ready, for the Play tab."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import runtimes
from .branding import ENGINE_EXE
from .config import Config
from .paths import GAME_EXE


@dataclass(frozen=True)
class Check:
    ok: bool
    text: str


def checks(config: Config) -> list[Check]:
    out: list[Check] = []

    game = Path(config.game_dir) / GAME_EXE if config.game_dir.strip() else None
    if game is not None and game.is_file():
        out.append(Check(True, f"Game found: {config.game_dir}"))
    else:
        out.append(Check(False, f"Game not found. Choose the folder that contains {GAME_EXE}."))

    engine = Path(config.engine_dir) / ENGINE_EXE if config.engine_dir.strip() else None
    if engine is not None and engine.is_file():
        out.append(Check(True, "Engine ready."))
        state = runtimes.status(config.engine_dir)
        needed = [(r, ok) for r, ok in state if not r.optional]
        missing = [r.name for r, ok in needed if not ok]
        if not missing:
            out.append(Check(True, "Runtimes (DLSS, frame generation and so on) are installed."))
        else:
            out.append(Check(False, f"Runtimes missing: {len(missing)} of {len(needed)}. Click 'Install runtimes'."))
    else:
        out.append(Check(False, f"{ENGINE_EXE} was not found. Open the Advanced tab and choose the engine folder."))
    return out
