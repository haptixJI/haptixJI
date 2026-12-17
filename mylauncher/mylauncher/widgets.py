"""Small building blocks in the launcher's style."""

from __future__ import annotations

import tkinter as tk
from typing import Callable, Sequence

import customtkinter as ctk

from . import theme as T
from .graphics import Fit

Options = Sequence[tuple[str, str]]  # (value, label)


def card(parent, **kw) -> ctk.CTkFrame:
    return ctk.CTkFrame(parent, fg_color=T.ELEV, corner_radius=14, border_width=1, border_color=T.BORDER, **kw)


def heading(parent, text: str, sub: str = "") -> ctk.CTkFrame:
    box = ctk.CTkFrame(parent, fg_color="transparent")
    ctk.CTkLabel(box, text=text, font=T.font(15, True), text_color=T.FG, anchor="w").pack(side="left")
    if sub:
        ctk.CTkLabel(box, text=sub, font=T.font(12), text_color=T.SUBTLE, anchor="w").pack(side="left", padx=(10, 0))
    return box


def primary_button(parent, text: str, command, width: int = 120, height: int = 34, size: int = 13) -> ctk.CTkButton:
    return ctk.CTkButton(
        parent, text=text, command=command, width=width, height=height, corner_radius=9,
        fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER, text_color=T.ACCENT_FG,
        text_color_disabled="#8a5a2f", font=T.font(size, True),
    )


def quiet_button(parent, text: str, command, width: int = 100, height: int = 32) -> ctk.CTkButton:
    return ctk.CTkButton(
        parent, text=text, command=command, width=width, height=height, corner_radius=9,
        fg_color=T.SURFACE, hover_color=T.HOVER, text_color=T.FG, text_color_disabled=T.SUBTLE,
        border_width=1, border_color=T.BORDER_STRONG, font=T.font(13),
    )


def entry(parent, var, **kw) -> ctk.CTkEntry:
    return ctk.CTkEntry(
        parent, textvariable=var, height=34, corner_radius=9, fg_color=T.SURFACE,
        border_color=T.BORDER_STRONG, border_width=1, text_color=T.FG, font=T.font(13), **kw,
    )


class Segmented(ctk.CTkSegmentedButton):
    """A row of connected choices. Shows ``effective(value)`` for a variable
    whose value may be ``default``."""

    def __init__(self, parent, options: Options, on_pick: Callable[[str], None], width: int = 0) -> None:
        self._value_of = {text: value for value, text in options}
        self._label_of = {value: text for value, text in options}
        super().__init__(
            parent, values=[text for _, text in options], command=self._clicked,
            fg_color=T.SURFACE, selected_color=T.ACCENT, selected_hover_color=T.ACCENT_HOVER,
            unselected_color=T.SURFACE, unselected_hover_color=T.HOVER,
            text_color=T.FG, text_color_disabled=T.SUBTLE, font=T.font(12),
            corner_radius=9, border_width=2, height=32,
        )
        self._on_pick = on_pick
        self._selected_text = T.ACCENT_FG
        self.show("")

    def _clicked(self, text: str) -> None:
        self._on_pick(self._value_of[text])

    def show(self, value: str) -> None:
        text = self._label_of.get(value, "")
        self.set(text)
        for name, button in self._buttons_dict.items():
            button.configure(text_color=T.ACCENT_FG if name == text else T.FG)

    def bind_var(self, var: tk.StringVar, effective: Callable[[str], str] = lambda v: v) -> "Segmented":
        self._on_pick = var.set
        var.trace_add("write", lambda *_: self.show(effective(var.get())))
        self.show(effective(var.get()))
        return self


class Select(ctk.CTkOptionMenu):
    """A drop-down list of (value, label) choices bound to a variable."""

    def __init__(self, parent, var: tk.StringVar, options: Options, width: int = 190) -> None:
        self._var = var
        self._choices = list(options)
        self._busy = False
        super().__init__(
            parent, values=[t for _, t in self._choices], command=self._picked, width=width, height=32,
            corner_radius=9, fg_color=T.SURFACE, button_color=T.HOVER, button_hover_color=T.BORDER_STRONG,
            text_color=T.FG, dropdown_fg_color=T.ELEV, dropdown_hover_color=T.HOVER,
            dropdown_text_color=T.FG, font=T.font(13), dropdown_font=T.font(13), anchor="w",
        )
        var.trace_add("write", lambda *_: self.sync())
        self.sync()

    def _picked(self, text: str) -> None:
        for value, label in self._choices:
            if label == text:
                self._var.set(value)
                return

    def sync(self) -> None:
        current = self._var.get()
        text = next((label for value, label in self._choices if value == current), current)
        self.set(text)

    def set_options(self, options: Options) -> None:
        options = list(options)
        if options == self._choices:
            return
        self._choices = options
        self.configure(values=[t for _, t in options])
        self.sync()


class Toggle(ctk.CTkSwitch):
    """An on/off switch for a setting whose values are ``on`` and ``off``."""

    def __init__(self, parent, var: tk.StringVar, text: str) -> None:
        super().__init__(
            parent, text=text, command=self._flip, progress_color=T.ACCENT, button_color=T.FG,
            button_hover_color="#ffffff", fg_color=T.BORDER_STRONG, text_color=T.FG, font=T.font(13),
            switch_width=38, switch_height=20,
        )
        self._var = var
        var.trace_add("write", lambda *_: self._show())
        self._show()

    def _flip(self) -> None:
        self._var.set("on" if self.get() else "off")

    def _show(self) -> None:
        if (self._var.get() == "on") != bool(self.get()):
            self.toggle()


class FitMeter(ctk.CTkFrame):
    """How the estimated video memory use compares with what the card has."""

    def __init__(self, parent) -> None:
        super().__init__(parent, fg_color=T.SURFACE, corner_radius=12)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(top, text="Approx. video memory", font=T.font(13, True), text_color=T.FG).pack(side="left")
        self.summary = ctk.CTkLabel(top, text="", font=T.font(13), text_color=T.MUTED)
        self.summary.pack(side="right")
        self.canvas = tk.Canvas(self, height=14, bg=T.SURFACE, highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", padx=14, pady=4)
        self.legend = ctk.CTkLabel(self, text="", font=T.font(12), text_color=T.MUTED, anchor="w", justify="left", wraplength=560)
        self.note = ctk.CTkLabel(self, text="", font=T.font(12), text_color=T.MUTED, anchor="w", justify="left", wraplength=560)
        self.actions = ctk.CTkFrame(self, fg_color="transparent", height=8)
        self.actions.pack(fill="x", padx=14, pady=(2, 6))
        self._fit: Fit | None = None
        self.canvas.bind("<Configure>", lambda _e: self._paint())

    def _show_text(self, legend: str, note: str, colour: str) -> None:
        for label, text in ((self.legend, legend), (self.note, note)):
            label.pack_forget()
            if text:
                label.configure(text=text)
        if legend:
            self.legend.pack(fill="x", padx=14, pady=(2, 0), before=self.actions)
        if note:
            self.note.configure(text_color=colour)
            self.note.pack(fill="x", padx=14, pady=(2, 0), before=self.actions)

    def set_message(self, text: str) -> None:
        self._fit = None
        self.summary.configure(text="")
        self._show_text("", text, T.MUTED)
        self._paint()

    def set_fit(self, fit: Fit) -> None:
        self._fit = fit
        colour = {"fits": T.OK, "tight": T.WARN, "over": T.DANGER}[fit.verdict]
        self.summary.configure(
            text=f"{fit.estimated_gb:g} / {fit.budget_gb:g} GB usable", text_color=colour
        )
        self._show_text(
            "   ".join(f"{s.label} {s.gb:g}" for s in fit.segments), " ".join(fit.reasons), colour
        )
        self._paint()

    def _paint(self) -> None:
        c = self.canvas
        c.delete("all")
        width = max(c.winfo_width(), 10)
        height = 14
        c.create_rectangle(0, 0, width, height, fill=T.BORDER, outline="")
        fit = self._fit
        if fit is None or not fit.budget_gb:
            return
        scale = max(fit.estimated_gb, fit.total_gb) or 1
        x = 0.0
        for index, seg in enumerate(fit.segments):
            w = width * seg.gb / scale
            c.create_rectangle(x, 0, x + w - 1, height, fill=T.SHADES[index % len(T.SHADES)], outline="")
            x += w
        limit = width * fit.budget_gb / scale
        c.create_line(limit, 0, limit, height, fill=T.FG, width=2)
