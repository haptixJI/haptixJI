"""Finding the graphics card, so the video memory estimate has a size to compare
with. Only NVIDIA cards are detected (``nvidia-smi`` ships with the driver)."""

from __future__ import annotations

import os
import shutil
import subprocess

from .graphics import Hardware

_WINDOWS_PATHS = (
    r"C:\Windows\System32\nvidia-smi.exe",
    r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
)

_ARCH = (
    ("rtx 50", "blackwell"), ("rtx pro", "blackwell"),
    ("rtx 40", "ada"), ("rtx 6000 ada", "ada"),
    ("rtx 30", "ampere"), ("rtx a", "ampere"),
    ("rtx 20", "turing"), ("gtx 16", "turing"), ("titan rtx", "turing"),
)


def architecture(name: str) -> str:
    lowered = " ".join(name.lower().split())
    for needle, arch in _ARCH:
        if needle in lowered:
            return arch
    return "unknown"


def parse(output: str) -> Hardware | None:
    """The first card in ``nvidia-smi --query-gpu=name,memory.total
    --format=csv,noheader,nounits`` output (memory in MiB)."""
    for line in output.splitlines():
        name, sep, memory = line.rpartition(",")
        if not sep:
            continue
        try:
            mib = float(memory.strip())
        except ValueError:
            continue
        name = name.strip()
        return Hardware(name=name, vram_gb=round(mib / 1024, 2), nvidia=True, arch=architecture(name))
    return None


def _find_smi() -> str | None:
    found = shutil.which("nvidia-smi")
    if found:
        return found
    return next((p for p in _WINDOWS_PATHS if os.path.isfile(p)), None)


def detect(timeout: float = 8.0) -> Hardware | None:
    exe = _find_smi()
    if exe is None:
        return None
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0  # type: ignore[attr-defined]
    try:
        done = subprocess.run(
            [exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=timeout, creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return parse(done.stdout) if done.returncode == 0 else None


def manual(vram_gb: int) -> Hardware | None:
    """A card size the user typed in, for when detection finds nothing."""
    return Hardware(name="Your graphics card", vram_gb=float(vram_gb)) if vram_gb > 0 else None
