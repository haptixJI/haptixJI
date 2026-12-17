"""The optional runtime libraries (DLSS, FSR and so on) the engine can use.

They are downloaded and hash-checked by the engine's own
``scripts/get-runtimes.ps1``; this module runs it and reports what is
installed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .launch import Command, LaunchError

SCRIPT = Path("scripts") / "get-runtimes.ps1"


@dataclass(frozen=True)
class Runtime:
    component: str   # the name the download script knows it by
    name: str
    folder: str      # inside the engine folder ("" means the engine folder itself)
    marker: str      # a file that shows it is installed
    optional: bool = False


RUNTIMES = (
    Runtime("D3D12", "Direct3D 12 Agility SDK", "D3D12", "D3D12Core.dll"),
    Runtime("DLSS", "DLSS", "dlss", "nvngx_dlss.dll"),
    Runtime("Streamline", "NVIDIA Streamline (DLSS frame generation, Reflex)", "streamline", "sl.interposer.dll"),
    Runtime("MFG", "MFG unlocker (DLSS frame generation on RTX 20 and 30)", "mfg", "MFGUnlocker.dll"),
    Runtime("FSR", "AMD FidelityFX (FSR)", "fsr", "amd_fidelityfx_loader_dx12.dll"),
    Runtime("XeSS", "Intel XeSS", "xess", "libxess.dll"),
    Runtime("SDL3", "SDL3 (controller support)", "", "SDL3.dll"),
    Runtime("DLSSRR", "DLSS Ray Reconstruction", "dlss", "nvngx_dlssd.dll", optional=True),
    Runtime("DLSSLATEWARP", "DLSS Frame Warp", "dlss", "nvngx_latewarp.dll", optional=True),
    Runtime("DLSSINT8", "DLSS INT8 (frame generation on RTX 20 and 30)", "dlss-int8", "dlssg_sm86.dll", optional=True),
)

DEFAULT_COMPONENTS = tuple(r.component for r in RUNTIMES if not r.optional)


def installed(engine_dir: str | os.PathLike[str], runtime: Runtime) -> bool:
    return (Path(engine_dir) / runtime.folder / runtime.marker).is_file()


def status(engine_dir: str | os.PathLike[str]) -> list[tuple[Runtime, bool]]:
    return [(runtime, installed(engine_dir, runtime)) for runtime in RUNTIMES]


def install_command(
    engine_dir: str,
    components: tuple[str, ...] = DEFAULT_COMPONENTS,
    base: dict[str, str] | None = None,
) -> Command:
    """The command that downloads and verifies the given runtimes."""
    if not engine_dir.strip():
        raise LaunchError("Choose the engine folder first.")
    root = Path(engine_dir)
    script = root / SCRIPT
    if not script.is_file():
        raise LaunchError(f"{SCRIPT} was not found in {root}.")
    known = {r.component for r in RUNTIMES}
    unknown = [c for c in components if c not in known]
    if unknown:
        raise LaunchError(f"Unknown runtime: {', '.join(unknown)}.")
    if not components:
        raise LaunchError("Pick at least one runtime to install.")
    return Command(
        argv=[
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-Components",
            ",".join(components),
        ],
        env=dict(os.environ if base is None else base),
        cwd=str(root),
        title="Install runtimes",
    )
