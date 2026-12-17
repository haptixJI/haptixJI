"""The graphics choices that are not just a value in a file: output and render
sizes, an estimate of video memory use, and one-click presets.

This is the same arithmetic the VODKA launcher uses (its ``budget.ts``,
``controls.ts`` and ``graphics-presets.ts``), written out here again so the
numbers in the two launchers agree. The estimate is approximate.
"""

from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field

# An upscaler mode and how much of the output size it renders at.
SCALES = {
    "native": 1.0,
    "ultra quality": 0.77,
    "quality": 2 / 3,
    "balanced": 0.58,
    "performance": 0.5,
    "ultra performance": 1 / 3,
}

# Outputs a Series S profile may use at native resolution (verified budgets).
SERIES_S_NATIVE = frozenset(
    {"1280x720", "1280x800", "1664x936", "1680x1050", "1920x1080", "1920x1200", "2560x1440"}
)

TIGHT_MARGIN = 55  # hundredths of a GB


def _round_half_up(x: float) -> int:
    return math.floor(x + 0.5)


def _f32(x: float) -> float:
    return struct.unpack("f", struct.pack("f", x))[0]


_NAMES = {"dlss": "DLSS", "fsr": "FSR", "xess": "XeSS", "rcas": "RCAS", "cas": "CAS", "hdr": "HDR"}


def label(value: str) -> str:
    """How a choice is shown: ``2560x1440`` as ``2560×1440``, ``2x`` as ``2×``,
    ``dlss`` as ``DLSS``, other words capitalised."""
    if re.fullmatch(r"\d+x\d+", value) or re.fullmatch(r"\d+x", value):
        return value.replace("x", "\u00d7")
    return _NAMES.get(value) or value[:1].upper() + value[1:]


def output_size(console: str, resolution: str) -> str:
    if resolution != "default":
        return resolution
    return "1920x1080" if console == "series-s" else "3840x2160"


def default_mode(console: str) -> str:
    return "quality" if console == "series-s" else "performance"


def allows_native(console: str, resolution: str, upscaler: str, nvidia: bool) -> bool:
    if console != "series-s":
        return True
    return nvidia and upscaler in ("dlss", "default") and output_size(console, resolution) in SERIES_S_NATIVE


def effective_mode(console: str, resolution: str, mode: str, upscaler: str, nvidia: bool) -> str:
    if mode in ("default", "auto"):
        return default_mode(console)
    if mode == "native" and not allows_native(console, resolution, upscaler, nvidia):
        return "quality"
    return mode


def effective_upscaler(upscaler: str, nvidia: bool) -> str:
    return upscaler if upscaler != "default" else ("dlss" if nvidia else "fsr")


def render_dimensions(
    console: str, resolution: str, mode: str, upscaler: str, nvidia: bool
) -> str:
    """The size the game renders at before upscaling, as ``1968×1104``, or an
    empty string when there is no upscaling to preview."""
    output = output_size(console, resolution)
    backend = effective_upscaler(upscaler, nvidia)
    eff = effective_mode(console, resolution, mode, upscaler, nvidia)
    scale = SCALES.get(eff)
    if scale is None or not re.fullmatch(r"\d+x\d+", output) or backend not in ("dlss", "fsr", "xess"):
        return ""
    unit = 1 if backend == "dlss" and scale == 1 else 16
    sides = []
    for side in map(int, output.split("x")):
        n = max(1, min(side // unit, _round_half_up(side * _f32(scale) / unit)))
        sides.append(n * unit)
    return "\u00d7".join(map(str, sides))


# ---- video memory estimate -------------------------------------------------


@dataclass(frozen=True)
class Hardware:
    name: str
    vram_gb: float
    nvidia: bool = True
    arch: str = "unknown"


@dataclass(frozen=True)
class Segment:
    id: str
    label: str
    gb: float


@dataclass
class Fit:
    verdict: str  # "fits", "tight" or "over"
    estimated_gb: float
    budget_gb: float
    total_gb: float
    segments: list[Segment] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    trims: list[tuple[str, str]] = field(default_factory=list)  # (key, value)


# Hundredths of a GB the engine was seen to hold beyond the modelled parts (see _measure).
OPEN_WORLD_PEAKS = 120

# What is given up, in order, when the estimate is over the budget.
TRIMS = (
    ("neural_rendering", "off"),
    ("ray_reconstruction", "off"),
    ("frame_warp", "off"),
    ("frame_generation", "off"),
    ("upscaler_mode", "performance"),
    ("console", "series-s"),
)


def _output_cost(output: str) -> int:
    if not re.fullmatch(r"\d+x\d+", output):
        return 0
    w, h = map(int, output.split("x"))
    if w > 65535 or h > 65535:
        return 0
    pixels = w * h
    if pixels <= 3_686_400:
        return _round_half_up(max(0, pixels - 2_073_600) * 50 / 1_612_800)
    return 50 + _round_half_up((pixels - 3_686_400) * 60 / 4_608_000)


def _measure(hw: Hardware | None, console: str, resolution: str, values: dict[str, str]) -> Fit:
    x = console == "series-x"
    output = output_size(console, resolution)
    nvidia = hw.nvidia if hw else True
    up = values.get("upscaler", "default")
    dlss = nvidia and up in ("dlss", "default")
    rr = dlss and values.get("ray_reconstruction") == "on"
    mode = effective_mode(console, resolution, values.get("upscaler_mode", "default"), up, nvidia)
    fg = {"2x": 45, "3x": 60, "4x": 75}.get(values.get("frame_generation", ""), 0)

    segments: list[Segment] = []
    estimate = 0

    def add(id_: str, text: str, cost: int) -> None:
        nonlocal estimate
        if cost:
            estimate += cost
            segments.append(Segment(id_, text, cost / 100))

    add("console", "Series X" if x else "Series S", 570 if x else 540)
    add("resolution", "Resolution", _output_cost(output))
    if rr:
        add("ray_reconstruction", "Ray Reconstruction", 90)
    if nvidia and up != "off" and values.get("neural_rendering") == "on":
        add("neural_rendering", "Neural Rendering", 80)
    add("frame_generation", "Frame generation", fg)
    if hw is not None and nvidia:
        # Measured in the open world on a 10 GB RTX 3080 (Series X): the engine held about
        # 1.2 GB more than the sum above at its busiest, at both 4K DLSS Performance with
        # no frame generation and 1440p Ultra Quality with 4x frame generation.
        add("world", "Open-world peaks", OPEN_WORLD_PEAKS)
    if (
        nvidia and up != "off" and values.get("frame_warp") == "on"
        and (not fg or values.get("frame_generator", "default") in ("default", "dlss"))
    ):
        add("frame_warp", "Frame Warp", 25)
    if dlss:
        add("upscaler_mode", "Upscaler mode", {"quality": 15, "ultra quality": 30, "native": 45}.get(mode, 0))

    total = _round_half_up((hw.vram_gb if hw else 0) * 100)
    budget = total * 88 // 100
    over = budget > 0 and estimate >= budget
    tight = budget > 0 and estimate + TIGHT_MARGIN >= budget
    reasons: list[str] = []
    if tight:
        if over:
            reasons.append(f"Estimated video memory use meets or exceeds the usable {budget / 100:g} GB.")
        else:
            reasons.append(f"Less than {TIGHT_MARGIN / 100:g} GB of headroom.")
    verdict = "over" if over else "tight" if tight else "fits"
    return Fit(verdict, estimate / 100, budget / 100, total / 100, segments, reasons)


def evaluate(hw: Hardware | None, console: str, resolution: str, values: dict[str, str]) -> Fit:
    """The estimate, and what could be switched off to make it fit."""
    values = dict(values)
    fit = _measure(hw, console, resolution, values)
    current = fit
    for key, value in TRIMS:
        if current.verdict != "over":
            break
        flagged = {s.id for s in current.segments if s.id != "console" or console == "series-x"}
        if key not in flagged:
            continue
        if key == "console":
            console = value
        else:
            values[key] = value
        fit.trims.append((key, value))
        current = _measure(hw, console, resolution, values)
    return fit


# ---- presets ---------------------------------------------------------------

_PROFILES = (
    ("performance", "Performance", "series-s", "performance", "1 level down", "80%", "65%", "off"),
    ("balanced", "Balanced", "series-s", "quality", "full", "100%", "100%", "default"),
    ("quality", "Quality", "series-x", "native", "full", "125%", "100%", "default"),
)


@dataclass(frozen=True)
class Preset:
    id: str
    label: str
    console: str
    use_mfg_unlocker: bool
    settings: dict[str, str]


def presets(nvidia: bool = True) -> list[Preset]:
    out = []
    provider = "dlss" if nvidia else "fsr"
    for id_, text, console, mode, texture, draw, density, blur in _PROFILES:
        settings = {
            "upscaler": provider,
            "upscaler_mode": mode,
            "frame_generator": provider,
            "frame_generation": "2x",
            "texture_detail": texture,
            "draw_scale": draw,
            "crowd_density": density,
            "traffic_density": density,
            "motion_blur": blur,
            "depth_of_field": blur,
        }
        if nvidia:
            settings["reflex"] = "on"
        out.append(Preset(id_, text, console, nvidia, settings))
    return out


def matching_preset(
    options: list[Preset], console: str, use_mfg_unlocker: bool, values: dict[str, str]
) -> str | None:
    for p in options:
        if p.console != console or (p.use_mfg_unlocker and not use_mfg_unlocker):
            continue
        if all(values.get(k, "default") == v for k, v in p.settings.items()):
            return p.id
    return None


def suggest_stream_budget(hw: Hardware | None) -> int:
    """A texture streaming limit in MB for a card the engine leaves unlimited.

    The engine lowers it by itself only for cards under 10 GiB (a third of
    the card's budget). A 10 or 12 GB card therefore gets no limit and can run
    out of video memory with frame generation on. Its own safe ceiling on
    NVIDIA is 3000 MB. Returns 0 when no limit is suggested."""
    if hw is None or not hw.nvidia:
        return 0
    if not (9.5 <= hw.vram_gb <= 12.5):
        return 0
    third = int(hw.vram_gb * 1024 * 88 / 100 / 3) // 50 * 50
    return min(3000, third)
