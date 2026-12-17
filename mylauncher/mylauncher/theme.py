"""Colours and fonts. The palette is VODKA's "ember" theme: near-black with a
warm orange accent."""

from __future__ import annotations

import os

import customtkinter as ctk

BG = "#0c0b0a"
ELEV = "#141210"
SURFACE = "#1c1917"
HOVER = "#26221f"
BORDER = "#2a2522"
BORDER_STRONG = "#433b35"
FG = "#f5f2ee"
MUTED = "#a89f96"
SUBTLE = "#736a62"
ACCENT = "#f97316"
ACCENT_HOVER = "#fb8a3c"
ACCENT_FG = "#140900"
OK = "#4ade80"
WARN = "#fbbf24"
DANGER = "#f87171"

# Tints of the accent for the segments of the video memory bar.
SHADES = ("#f97316", "#b45309", "#fdba74", "#92400e", "#fed7aa", "#7c2d12", "#ffedd5")

_FAMILY = "Segoe UI" if os.name == "nt" else None


def font(size: int = 13, bold: bool = False) -> ctk.CTkFont:
    return ctk.CTkFont(family=_FAMILY, size=size, weight="bold" if bold else "normal")
