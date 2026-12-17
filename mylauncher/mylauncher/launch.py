"""Building the command and environment that start the engine.

The engine reads its options from environment variables and ``settings.ini``.
Playing and preparing shaders share one environment on purpose: the engine's
caches are keyed on some of these values, so preparing shaders with a
different environment from the one used to play would leave the caches cold.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .branding import ENGINE_EXE
from .config import Config
from .paths import GAME_EXE
from .schema import DEFAULT, Option

CONSOLES = ("series-s", "series-x")
PREPARE_MODES = ("fast", "balanced", "full")

# Variables the launcher decides itself. A copy of one in the surrounding
# environment is removed first, so a stale value cannot override the launcher.
_FIXED_ENV = (
    "LARP_LOG",
    "LARP_GAME_DIR",
    "LARP_CACHE_DIR",
    "LARP_DATA_DIR",
    "LARP_SHADER_REPLACE",
    "LARP_DLSS_PATH",
    "LARP_FSR_PATH",
    "LARP_XESS_PATH",
    "LARP_STREAMLINE_DIR",
    "LARP_MFG_UNLOCKER",
    "LARP_RT",
    "LARP_ULTRAWIDE",
    "LARP_LAZY_PIPELINES",
    "LARP_PERF_OVERLAY",
    "LARP_HIDE_PIPELINE_BANNER",
    "LARP_NO_TEARING",
    "LARP_VSYNC",
    "LARP_ASYNC_COMPUTE",
    "LARP_CARD_TIMES",
    "LARP_LOG_FILE",
    "LARP_MEM_LOG",
    "LARP_SUBMIT_AHEAD",
    "VODKA_SCOPED_BARRIERS",
    "LARP_ADAPTIVE_MIP_LIMITS",
    "LARP_DSTORAGE_PRIORITY",
    "LARP_KEPT_MIPS_MB",
)

# Config switch -> (environment variable, value). See Config for what each does.
SWITCHES = (
    ("exp_submit_ahead", "LARP_SUBMIT_AHEAD", "1"),
    ("exp_scoped_barriers", "VODKA_SCOPED_BARRIERS", "1"),
    ("exp_adaptive_mips", "LARP_ADAPTIVE_MIP_LIMITS", "1"),
    ("exp_storage_priority", "LARP_DSTORAGE_PRIORITY", "match"),
    ("small_texture_cache", "LARP_KEPT_MIPS_MB", "128"),
)

# What `vodka.exe nvprofile` answers with.
NVPROFILE_MEANINGS = {
    0: "The NVIDIA driver profile is set. Nothing more to do.",
    1: "The profile could not be written. Try again as administrator.",
    2: "Needs administrator rights to change the driver profile.",
    3: "Nothing to do: this PC has no NVIDIA card (or the engine runs under Wine).",
}
NVPROFILE_NEEDS_ADMIN = 2

_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class LaunchError(Exception):
    """Something the user can fix before the engine can be started."""


@dataclass
class Command:
    argv: list[str]
    env: dict[str, str]
    cwd: str
    title: str = ""
    notes: list[str] = field(default_factory=list)

    def display(self) -> str:
        return subprocess.list2cmdline(self.argv)


def parse_extra_env(text: str) -> dict[str, str]:
    """Environment variables from lines of ``KEY=VALUE``. Blank lines and lines
    starting with ``#`` are skipped."""
    out: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not _ENV_KEY.match(key):
            raise LaunchError(f"Extra environment variables, line {number}: write it as KEY=VALUE.")
        out[key] = value.strip()
    return out


def split_args(text: str) -> list[str]:
    """Extra arguments, split like a command line (quotes group words)."""
    try:
        parts = shlex.split(text, posix=(os.name != "nt"))
    except ValueError as error:
        raise LaunchError(f"Extra arguments: {error}.") from error
    return [p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]


def engine_paths(config: Config) -> tuple[Path, Path, Path]:
    """The engine program, its shader folder and the game program, after
    checking that each exists."""
    if not config.engine_dir.strip():
        raise LaunchError(f"Choose the folder that contains {ENGINE_EXE}.")
    root = Path(config.engine_dir)
    engine = root / ENGINE_EXE
    if not engine.is_file():
        raise LaunchError(
            f"{ENGINE_EXE} was not found in {root}. "
            f"Open the Advanced tab and choose the folder that contains {ENGINE_EXE}."
        )
    shaders = root / "shader-replace"
    if not shaders.is_dir():
        raise LaunchError(
            f"The 'shader-replace' folder is missing next to {ENGINE_EXE}. "
            "Extract the whole release archive into one folder, not only the .exe files."
        )
    if not config.game_dir.strip():
        raise LaunchError("Choose your game folder.")
    game = Path(config.game_dir) / GAME_EXE
    if not game.is_file():
        raise LaunchError(
            f"{GAME_EXE} was not found in {config.game_dir}. "
            "Choose the folder that contains it (the game's own program, not the engine)."
        )
    return engine, shaders, game


def _flag(on: bool) -> str:
    return "1" if on else "0"


def build_env(
    config: Config,
    options: list[Option],
    base: dict[str, str] | None = None,
) -> dict[str, str]:
    """The environment the engine is started with."""
    _, shaders, _ = engine_paths(config)
    root = Path(config.engine_dir)

    env = dict(os.environ if base is None else base)
    for key in _FIXED_ENV:
        env.pop(key, None)
    # An option's own variable wins over settings.ini inside the engine, so a
    # stale one would hide what the user picked here.
    for option in options:
        if option.env:
            env.pop(option.env, None)

    env["LARP_LOG"] = "info"
    env["NO_COLOR"] = "1"
    env["LARP_GAME_DIR"] = config.game_dir
    env["LARP_DATA_DIR"] = str(config.effective_data_dir())
    env["LARP_CACHE_DIR"] = str(config.effective_cache_dir())
    env["LARP_SHADER_REPLACE"] = str(shaders)
    env["LARP_RT"] = "hardware"
    env["LARP_ULTRAWIDE"] = _flag(config.ultrawide)
    env["LARP_LAZY_PIPELINES"] = _flag(config.lazy_pipelines)
    env["LARP_PERF_OVERLAY"] = _flag(config.perf_overlay)
    if config.hide_pipeline_banner:
        env["LARP_HIDE_PIPELINE_BANNER"] = "1"
    if not config.allow_tearing:
        env["LARP_NO_TEARING"] = "1"
    if config.vsync:
        env["LARP_VSYNC"] = "1"
    if not config.async_compute:
        env["LARP_ASYNC_COMPUTE"] = "0"

    env["LARP_DLSS_PATH"] = str(root / "dlss")
    env["LARP_FSR_PATH"] = str(root / "fsr")
    env["LARP_XESS_PATH"] = str(root / "xess")
    if (root / "streamline" / "sl.interposer.dll").is_file():
        env["LARP_STREAMLINE_DIR"] = str(root / "streamline")
    unlocker = root / "mfg" / "MFGUnlocker.dll"
    if config.use_mfg_unlocker and unlocker.is_file():
        env["LARP_MFG_UNLOCKER"] = str(unlocker)

    resolution = next((o for o in options if o.key == "resolution"), None)
    if resolution and config.resolution != DEFAULT:
        if not resolution.accepts(config.resolution) or not resolution.env:
            raise LaunchError(f"Unknown resolution: {config.resolution}.")
        env[resolution.env] = config.resolution

    for attr, var, value in SWITCHES:
        if getattr(config, attr):
            env[var] = value

    if config.profile_run:
        env["LARP_CARD_TIMES"] = "1"
        env["LARP_LOG_FILE"] = str(profile_log_path(config))
        if config.profile_detail:
            env["LARP_LOG"] = "info,larp=debug"

    if config.mem_log:
        env["LARP_MEM_LOG"] = "1"
        env["LARP_LOG_FILE"] = str(memory_log_path(config))

    env.update(parse_extra_env(config.extra_env))
    return env


def memory_log_path(config: Config) -> Path:
    """Where the memory log goes: with a profile run, in the same file as its
    report (the engine writes one log file), otherwise its own."""
    if config.profile_run:
        return profile_log_path(config)
    return (config.effective_data_dir() / "memory-log.txt").resolve()


def profile_log_path(config: Config) -> Path:
    """Where a profile run writes its report. Absolute, as the engine needs,
    and outside the engine's own folder."""
    return (config.effective_data_dir() / "profile-log.txt").resolve()


def _changed(env: dict[str, str], base: dict[str, str]) -> list[str]:
    return [f"{k}={v}" for k, v in sorted(env.items()) if k.startswith(("LARP_", "VODKA_")) and base.get(k) != v]


def play_command(
    config: Config,
    options: list[Option],
    base: dict[str, str] | None = None,
) -> Command:
    engine, _, game = engine_paths(config)
    if config.console not in CONSOLES:
        raise LaunchError(f"Unknown console preset: {config.console}.")
    env = build_env(config, options, base)
    argv = [str(engine), "run", str(game), "--execute", "--console", config.console]
    if config.stream_budget_mb > 0:
        argv += ["--stream-budget", str(config.stream_budget_mb)]
    if config.card_budget_mb > 0:
        argv += ["--card-budget", str(config.card_budget_mb)]
    argv.append("--")
    argv += split_args(config.extra_args)
    return Command(
        argv=argv,
        env=env,
        cwd=str(engine.parent),
        title="Play",
        notes=_changed(env, dict(os.environ if base is None else base)),
    )


def prepare_shaders_command(
    config: Config,
    options: list[Option],
    base: dict[str, str] | None = None,
) -> Command:
    engine, _, _ = engine_paths(config)
    if config.prepare_mode not in PREPARE_MODES:
        raise LaunchError(f"Unknown shader preparation mode: {config.prepare_mode}.")
    env = build_env(config, options, base)
    argv = [str(engine), "prepare-shaders", config.game_dir]
    if config.prepare_mode == "balanced":
        argv += ["--prepare-mode", "balanced"]
    elif config.prepare_mode == "full":
        argv.append("--pipelines")
    return Command(
        argv=argv,
        env=env,
        cwd=str(engine.parent),
        title="Prepare shaders",
        notes=_changed(env, dict(os.environ if base is None else base)),
    )


def _engine_only(config: Config) -> Path:
    """The engine program alone: the driver setup does not need the game folder."""
    if not config.engine_dir.strip():
        raise LaunchError(f"Choose the folder that contains {ENGINE_EXE}.")
    engine = Path(config.engine_dir) / ENGINE_EXE
    if not engine.is_file():
        raise LaunchError(
            f"{ENGINE_EXE} was not found in {config.engine_dir}. "
            f"Open the Advanced tab and choose the folder that contains {ENGINE_EXE}."
        )
    return engine


def nvprofile_command(config: Config, base: dict[str, str] | None = None) -> Command:
    """Raises the NVIDIA driver's shader heap for the engine. Without it, cards
    with 8 GB can lose the device (0x887A0005)."""
    engine = _engine_only(config)
    return Command(
        argv=[str(engine), "nvprofile"],
        env=dict(os.environ if base is None else base),
        cwd=str(engine.parent),
        title="NVIDIA driver setup",
    )


def nvprofile_elevated_command(config: Config) -> Command:
    """The same, asking Windows for administrator rights (a prompt appears).
    An elevated window's output cannot be captured, so the result is checked
    by running the plain command again afterwards."""
    engine = _engine_only(config)
    quoted = str(engine).replace("'", "''")
    script = f"Start-Process -FilePath '{quoted}' -ArgumentList 'nvprofile' -Verb RunAs -Wait"
    return Command(
        argv=["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        env=dict(os.environ),
        cwd=str(engine.parent),
        title="NVIDIA driver setup (administrator)",
    )
