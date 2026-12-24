"""The launcher's own saved choices."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import paths
from .branding import ENGINE_EXE


@dataclass
class Config:
    # Folders.
    game_dir: str = ""       # contains game_scarlett_master.exe
    engine_dir: str = ""     # contains vodka.exe, shader-replace, scripts
    data_dir: str = ""       # empty means the engine's default
    cache_dir: str = ""      # empty means the engine's default

    # Launch choices.
    console: str = "series-s"
    resolution: str = "default"
    prepare_mode: str = "full"        # fast, balanced or full
    ultrawide: bool = False
    vsync: bool = False
    allow_tearing: bool = True
    async_compute: bool = True
    perf_overlay: bool = False
    lazy_pipelines: bool = False
    hide_pipeline_banner: bool = False
    use_mfg_unlocker: bool = False
    stream_budget_mb: int = 0         # 0 means leave it to the engine
    card_budget_mb: int = 0

    vram_gb: int = 0                  # 0 means detect the graphics card
    check_updates: bool = True        # look for a newer launcher when it opens

    # Switches that change engine behaviour. All off by default: try one at a
    # time with a profile run and keep what helps.
    exp_submit_ahead: bool = False     # LARP_SUBMIT_AHEAD: queue submissions on their own thread
    exp_scoped_barriers: bool = False  # VODKA_SCOPED_BARRIERS: narrower GPU waits around copies
    exp_adaptive_mips: bool = False    # LARP_ADAPTIVE_MIP_LIMITS: more texture requests when frames fall behind
    exp_storage_priority: bool = False # LARP_DSTORAGE_PRIORITY=match: storage workers match translator priority
    # From PengVIn through 20kVI; need an engine built from this repository (0.8.1 or later).
    exp_auto_tune: bool = False        # LARP_THIN_TUNE: find the best count of translating threads while playing
    exp_helpers_first: bool = False    # LARP_THIN_BOOST=2: a helper a frame waits for runs before the game's threads
    exp_fast_cpu_jobs: bool = False    # LARP_FAST_CPU_JOBS: four busy game functions as AVX2 versions
    exp_load_boost: bool = False       # LARP_LOAD_BOOST: more unpacking threads while the game loads
    exp_textures_ahead: bool = False   # LARP_STREAM_LOOKAHEAD=1.5: ask for textures 1.5 s ahead of the camera
    exp_textures_reach: bool = False   # LARP_STREAM_REACH=1.5: ask for finer textures from further out
    small_texture_cache: bool = False  # LARP_KEPT_MIPS_MB=128: smaller kept-texture cache, less video memory

    # Measuring: write the engine's timing report to a file you can send back.
    profile_run: bool = False
    profile_detail: bool = False      # also the per-reason wait breakdown (bigger file)

    # For testing: extra environment variables (one KEY=VALUE per line) and
    # extra arguments for the game.
    extra_env: str = ""
    extra_args: str = ""

    def effective_data_dir(self) -> Path:
        return Path(self.data_dir) if self.data_dir.strip() else paths.default_data_dir()

    def effective_cache_dir(self) -> Path:
        return Path(self.cache_dir) if self.cache_dir.strip() else paths.default_cache_dir()


def config_path() -> Path:
    return paths.config_dir() / "config.json"


def _coerce(default: object, value: object) -> object:
    """``value`` if it has the type of ``default``, else None."""
    if isinstance(default, bool):
        return value if isinstance(value, bool) else None
    if isinstance(default, int):
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    if isinstance(default, str):
        return value if isinstance(value, str) else None
    return None


def from_dict(data: object) -> Config:
    """A config from loaded JSON. Unknown keys and wrong types are ignored."""
    config = Config()
    if not isinstance(data, dict):
        return config
    for field in fields(Config):
        if field.name not in data:
            continue
        value = _coerce(getattr(config, field.name), data[field.name])
        if value is not None:
            setattr(config, field.name, value)
    return config


def load(path: Path | None = None) -> Config:
    target = path or config_path()
    try:
        config = from_dict(json.loads(target.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        config = Config()
    heal(config)
    return config


def find_game_dir(start: str, max_depth: int = 3) -> Path | None:
    """The folder holding the game program: ``start`` itself, or the nearest
    folder below it (people often pick the title's outer folder)."""
    if not start.strip():
        return None
    root = Path(start)
    if not root.is_dir():
        return None
    level = [root]
    for _ in range(max_depth + 1):
        for folder in level:
            if (folder / paths.GAME_EXE).is_file():
                return folder
        nxt: list[Path] = []
        for folder in level:
            try:
                with os.scandir(folder) as entries:
                    nxt.extend(Path(e.path) for e in entries if e.is_dir(follow_symlinks=False))
            except OSError:
                continue
        level = nxt[:2000]
        if not level:
            break
    return None


def heal(config: Config) -> list[str]:
    """Correct folder choices that cannot work, where the right answer is
    obvious. Returns a plain-language note for each change."""
    notes: list[str] = []
    engine_ok = bool(config.engine_dir.strip()) and (Path(config.engine_dir) / ENGINE_EXE).is_file()
    if not engine_ok:
        bundled = paths.bundled_engine_dir()
        if bundled is not None:
            config.engine_dir = str(bundled)
            notes.append(f"Using the engine installed with the launcher ({bundled}).")
    game_ok = bool(config.game_dir.strip()) and (Path(config.game_dir) / paths.GAME_EXE).is_file()
    if not game_ok:
        found = find_game_dir(config.game_dir)
        if found is not None:
            config.game_dir = str(found)
            notes.append(f"Found the game program in {found}.")
    return notes


def save(config: Config, path: Path | None = None) -> None:
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(asdict(config), handle, indent=2)
        os.replace(temp, target)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
