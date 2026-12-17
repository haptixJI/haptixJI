"""Colours and fonts. The palette is VODKA's dark layout, in green: near-black with a
green accent."""

from __future__ import annotations

import os

import customtkinter as ctk

BG = "#090d0a"
ELEV = "#0f1511"
SURFACE = "#161d18"
HOVER = "#1f2822"
BORDER = "#222c25"
BORDER_STRONG = "#35433a"
FG = "#f0f5f1"
MUTED = "#98a89d"
SUBTLE = "#66776b"
ACCENT = "#22c55e"
ACCENT_HOVER = "#4ade80"
ACCENT_FG = "#04140a"
OK = "#4ade80"
WARN = "#fbbf24"
DANGER = "#f87171"

# Tints of the accent for the segments of the video memory bar.
SHADES = ("#22c55e", "#15803d", "#86efac", "#166534", "#bbf7d0", "#14532d", "#dcfce7")

_FAMILY = "Segoe UI" if os.name == "nt" else None


def font(size: int = 13, bold: bool = False) -> ctk.CTkFont:
    return ctk.CTkFont(family=_FAMILY, size=size, weight="bold" if bold else "normal")
