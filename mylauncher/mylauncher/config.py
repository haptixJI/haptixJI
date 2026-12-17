"""The launcher's own saved choices."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import paths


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
    # An installed copy finds its own engine; a folder the user chose stays.
    if not config.engine_dir.strip():
        bundled = paths.bundled_engine_dir()
        if bundled is not None:
            config.engine_dir = str(bundled)
    return config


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
