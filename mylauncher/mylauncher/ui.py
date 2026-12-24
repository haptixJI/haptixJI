"""The window. Everything that matters lives in the other modules; this file
shows it and passes the user's choices along."""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from dataclasses import fields
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import __version__, config as cfg, gpupref, graphics, hardware, runtimes, schema, settings_ini, updates, memreport, winmem
from . import theme as T
from .branding import APP_NAME, RELEASE_NAME
from .launch import (
    CONSOLES,
    NVPROFILE_MEANINGS,
    NVPROFILE_NEEDS_ADMIN,
    PREPARE_MODES,
    Command,
    LaunchError,
    nvprofile_command,
    nvprofile_elevated_command,
    play_command,
    prepare_shaders_command,
    profile_log_path,
)
from .paths import GAME_EXE, asset, last_run_log, settings_ini_path
from .runner import ProcessRunner
from .status import checks as check_status
from .widgets import (
    FitMeter,
    Segmented,
    Select,
    Toggle,
    card,
    entry,
    heading,
    primary_button,
    quiet_button,
)

PAGES = (
    ("Play", "\u25b6", "Pick your graphics and start the game"),
    ("Settings", "\u2699", "Every game setting, saved to the game's settings file"),
    ("Runtimes", "\u2b07", "Upscaling and frame generation libraries"),
    ("Advanced", "\u2630", "Folders, memory limits and measuring"),
    ("Log", "\u2261", "What the engine is saying"),
)

PAD = 18


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__(fg_color=T.BG)
        ctk.set_appearance_mode("dark")
        self.title(APP_NAME)
        self.geometry("1180x860")
        self.minsize(1040, 700)
        self.after(250, self._set_icon)  # customtkinter sets its own icon at 200 ms

        self.config_ = cfg.load()
        self.options = schema.load()
        self.by_key = schema.by_key(self.options)
        self.lines: queue.Queue[tuple[str, object]] = queue.Queue()
        self.runner = ProcessRunner(
            on_line=lambda s: self.lines.put(("line", s)),
            on_exit=lambda c: self.lines.put(("exit", c)),
        )
        self._after_exit = None  # called with the exit code once, then cleared
        self._refresh_job = None
        self._graphics_job = None
        self._trim_undo: dict | None = None
        self._trim_signature = None
        self.hardware: graphics.Hardware | None = None
        self.hardware_state = "pending"  # pending, found or missing
        self.vars: dict[str, tk.Variable] = {}
        self.option_vars: dict[str, tk.StringVar] = {}
        self._make_vars()

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._build_rail()
        self._build_topbar()
        self.container = ctk.CTkFrame(self, fg_color="transparent")
        self.container.grid(row=1, column=1, sticky="nsew")
        self.container.grid_columnconfigure(0, weight=1)
        self.container.grid_rowconfigure(0, weight=1)
        self._build_actionbar()

        self.pages: dict[str, ctk.CTkBaseClass] = {}
        for name, _, _ in PAGES:
            page = ctk.CTkScrollableFrame(
                self.container, fg_color="transparent", scrollbar_button_color=T.BORDER_STRONG,
                scrollbar_button_hover_color=T.SUBTLE,
            )
            page.grid_columnconfigure(0, weight=1)
            self.pages[name] = page
        self._build_play(self.pages["Play"])
        self._build_settings(self.pages["Settings"])
        self._build_runtimes(self.pages["Runtimes"])
        self._build_advanced(self.pages["Advanced"])
        self._build_log(self.pages["Log"])
        self.current = ""
        self.show("Play")

        self._watch_graphics()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._drain)
        self.after(200, self._load_settings, True)
        threading.Thread(target=self._detect_card, daemon=True).start()
        self.update_info: updates.Release | None = None
        if self.config_.check_updates and updates.current_build() is not None:
            self.after(1500, self._check_updates)

    # ---- variables -----------------------------------------------------

    def _make_vars(self) -> None:
        for f in fields(self.config_):
            if f.name == "extra_env":
                continue
            value = getattr(self.config_, f.name)
            if isinstance(value, bool):
                self.vars[f.name] = tk.BooleanVar(value=value)
            else:
                self.vars[f.name] = tk.StringVar(value=str(value))
        res = self.by_key.get("resolution")
        if res and self.vars["resolution"].get() not in res.values:
            self.vars["resolution"].set("default")
        for option in self.options:
            if not option.at_launch:
                self.option_vars[option.key] = tk.StringVar(value="default")

    def _watch_graphics(self) -> None:
        for name in ("console", "resolution"):
            self.vars[name].trace_add("write", lambda *_: self._graphics_changed())
        for key in (
            "upscaler", "upscaler_mode", "frame_generation", "frame_generator",
            "ray_reconstruction", "neural_rendering", "frame_warp",
        ):
            self.option_vars[key].trace_add("write", lambda *_: self._graphics_changed())
        self.vars["vram_gb"].trace_add("write", lambda *_: self._graphics_changed())
        self.vars["stream_budget_mb"].trace_add("write", lambda *_: self._graphics_changed())
        self.vars["use_mfg_unlocker"].trace_add("write", lambda *_: self._graphics_changed())
        self.vars["game_dir"].trace_add("write", lambda *_: self._soon_refresh_checks())
        self.vars["engine_dir"].trace_add("write", lambda *_: self._soon_refresh_checks())
        self._refresh_graphics()
        self._refresh_checks()

    def ov(self, key: str) -> tk.StringVar:
        return self.option_vars[key]

    def _values(self) -> dict[str, str]:
        return {k: v.get() for k, v in self.option_vars.items()}

    def _collect(self) -> cfg.Config:
        """Copy the form into the config."""
        for f in fields(self.config_):
            var = self.vars.get(f.name)
            if var is None:
                continue
            value = var.get()
            if f.type in ("int", int):
                try:
                    value = max(0, int(str(value).strip() or 0))
                except ValueError:
                    raise LaunchError(f"{f.name.replace('_', ' ')} must be a whole number.")
            setattr(self.config_, f.name, value)
        if hasattr(self, "extra_env_box"):
            self.config_.extra_env = self.extra_env_box.get("1.0", "end").strip()
        return self.config_

    def _set_icon(self) -> None:
        try:
            path = asset("haptixJI.ico")
            if path.is_file():
                self.iconbitmap(str(path))
        except Exception:  # noqa: BLE001 - an icon is never worth a crash
            pass

    # ---- shell ---------------------------------------------------------

    def _build_rail(self) -> None:
        rail = ctk.CTkFrame(self, fg_color=T.ELEV, corner_radius=0, width=220)
        rail.grid(row=0, column=0, rowspan=3, sticky="nsw")
        rail.grid_propagate(False)
        rail.grid_rowconfigure(10, weight=1)

        logo = ctk.CTkFrame(rail, fg_color="transparent")
        logo.grid(row=0, column=0, sticky="w", padx=20, pady=(24, 22))
        try:
            from PIL import Image

            picture = Image.open(asset("logo.png"))
            self._logo_image = ctk.CTkImage(light_image=picture, dark_image=picture, size=(42, 42))
            ctk.CTkLabel(logo, image=self._logo_image, text="").pack(side="left", padx=(0, 10))
        except Exception:  # noqa: BLE001 - the name alone is fine without the picture
            pass
        ctk.CTkLabel(logo, text="haptix", font=T.font(21, True), text_color=T.FG).pack(side="left")
        ctk.CTkLabel(logo, text="JI", font=T.font(21, True), text_color=T.ACCENT).pack(side="left")

        self.nav: dict[str, tuple[ctk.CTkFrame, ctk.CTkButton]] = {}
        for i, (name, glyph, _) in enumerate(PAGES, start=1):
            row = ctk.CTkFrame(rail, fg_color="transparent")
            row.grid(row=i, column=0, sticky="ew", padx=(0, 12), pady=2)
            bar = ctk.CTkFrame(row, width=4, height=26, fg_color="transparent", corner_radius=2)
            bar.pack(side="left", padx=(8, 6))
            button = ctk.CTkButton(
                row, text=f"{glyph}   {name}", anchor="w", height=40, corner_radius=10,
                fg_color="transparent", hover_color=T.HOVER, text_color=T.MUTED, font=T.font(14),
                command=lambda n=name: self.show(n),
            )
            button.pack(side="left", fill="x", expand=True)
            self.nav[name] = (bar, button)

        foot = ctk.CTkFrame(rail, fg_color="transparent")
        foot.grid(row=11, column=0, sticky="sw", padx=22, pady=20)
        ctk.CTkLabel(foot, text=RELEASE_NAME, font=T.font(12, True), text_color=T.MUTED, anchor="w").pack(anchor="w")
        build = updates.current_build()
        ctk.CTkLabel(
            foot, text=f"v{__version__}" + (f" build {build}" if build else "") + " \u00b7 engine VODKA",
            font=T.font(11), text_color=T.SUBTLE, anchor="w",
        ).pack(anchor="w")
        ctk.CTkButton(
            foot, text="Check for updates", height=22, width=0, corner_radius=6, font=T.font(11),
            fg_color="transparent", hover_color=T.HOVER, text_color=T.MUTED, anchor="w",
            command=lambda: self._check_updates(True),
        ).pack(anchor="w", pady=(6, 0), ipadx=0)

    def _build_topbar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color="transparent", height=76)
        bar.grid(row=0, column=1, sticky="ew", padx=PAD + 6, pady=(18, 0))
        bar.grid_columnconfigure(0, weight=1)
        titles = ctk.CTkFrame(bar, fg_color="transparent")
        titles.grid(row=0, column=0, sticky="w")
        self.page_title = ctk.CTkLabel(titles, text="", font=T.font(26, True), text_color=T.FG, anchor="w")
        self.page_title.pack(anchor="w")
        self.page_sub = ctk.CTkLabel(titles, text="", font=T.font(13), text_color=T.MUTED, anchor="w")
        self.page_sub.pack(anchor="w")
        self.pill = ctk.CTkLabel(
            bar, text="\u25cf  Ready", font=T.font(12, True), text_color=T.OK, fg_color=T.SURFACE,
            corner_radius=14, height=28, padx=14,
        )
        self.pill.grid(row=0, column=2, sticky="e")
        self.update_btn = ctk.CTkButton(
            bar, text="Update available", height=28, corner_radius=14, font=T.font(12, True),
            fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER, text_color=T.ACCENT_FG, command=self._update_clicked,
        )
        self.update_btn.grid(row=0, column=1, sticky="e", padx=(0, 10))
        self.update_btn.grid_remove()

    def _build_actionbar(self) -> None:
        wrap = ctk.CTkFrame(self, fg_color=T.ELEV, corner_radius=0)
        wrap.grid(row=2, column=1, sticky="ew")
        wrap.grid_columnconfigure(0, weight=1)
        ctk.CTkFrame(wrap, height=1, fg_color=T.BORDER, corner_radius=0).grid(row=0, column=0, columnspan=3, sticky="ew")
        self.status = ctk.CTkLabel(
            wrap, text="Ready.", font=T.font(13), text_color=T.MUTED, anchor="w", justify="left", wraplength=560
        )
        self.status.grid(row=1, column=0, sticky="w", padx=PAD + 6, pady=14)
        self.stop_btn = quiet_button(wrap, "Stop", self.runner.stop, width=84, height=44)
        self.stop_btn.grid(row=1, column=1, padx=6, pady=14)
        self.play_btn = primary_button(wrap, "\u25b6   PLAY", self._play, width=180, height=44, size=15)
        self.play_btn.grid(row=1, column=2, padx=(6, PAD + 6), pady=14)

    def show(self, name: str) -> None:
        if name == self.current:
            return
        if self.current:
            self.pages[self.current].grid_remove()
        self.pages[name].grid(row=0, column=0, sticky="nsew", padx=(PAD + 6, PAD), pady=(14, 8))
        self.current = name
        for key, (bar, button) in self.nav.items():
            active = key == name
            bar.configure(fg_color=T.ACCENT if active else "transparent")
            button.configure(fg_color=T.SURFACE if active else "transparent", text_color=T.FG if active else T.MUTED)
        info = next(p for p in PAGES if p[0] == name)
        self.page_title.configure(text=info[0])
        self.page_sub.configure(text=info[2])

    # ---- play page -----------------------------------------------------

    def _build_play(self, page) -> None:
        page.grid_columnconfigure(0, weight=5, uniform="play")
        page.grid_columnconfigure(1, weight=4, uniform="play")

        # Graphics
        g = card(page)
        g.grid(row=0, column=0, rowspan=4, sticky="nsew", padx=(0, 12), pady=(0, 12))
        page.grid_rowconfigure(3, weight=1)
        g.grid_columnconfigure(1, weight=1)
        heading(g, "Graphics").grid(row=0, column=0, columnspan=2, sticky="w", padx=PAD, pady=(16, 8))

        def row(n: int, title: str, hint: str = "") -> ctk.CTkFrame:
            left = ctk.CTkFrame(g, fg_color="transparent")
            left.grid(row=n, column=0, sticky="nw", padx=(PAD, 10), pady=6)
            ctk.CTkLabel(left, text=title, font=T.font(13, True), text_color=T.FG, anchor="w").pack(anchor="w")
            if hint:
                ctk.CTkLabel(left, text=hint, font=T.font(11), text_color=T.SUBTLE, anchor="w", justify="left", wraplength=140).pack(anchor="w")
            right = ctk.CTkFrame(g, fg_color="transparent")
            right.grid(row=n, column=1, sticky="ew", padx=(0, PAD), pady=6)
            return right

        # Preset
        right = row(1, "Preset", "Applies a bundle of the choices below")
        self.preset_seg = Segmented(
            right, [(p.id, p.label) for p in graphics.presets()], self._apply_preset
        )
        self.preset_seg.pack(anchor="w")

        # Console
        right = row(2, "Console profile", "Series S uses less video memory. Series X shows more detail.")
        Segmented(right, [("series-s", "Series S"), ("series-x", "Series X")], self.vars["console"].set).bind_var(
            self.vars["console"]
        ).pack(anchor="w")

        # Resolution
        right = row(3, "Resolution", "The size of the picture on your screen")
        self.res_select = Select(right, self.vars["resolution"], self._resolution_options(), width=280)
        self.res_select.pack(anchor="w")
        self.res_hint = ctk.CTkLabel(right, text="", font=T.font(12), text_color=T.MUTED, anchor="w")
        self.res_hint.pack(anchor="w", pady=(4, 0))

        # Upscaler
        right = row(4, "Upscaler")
        Segmented(
            right, [("off", "Off"), ("dlss", "DLSS"), ("fsr", "FSR"), ("xess", "XeSS")], self.ov("upscaler").set
        ).bind_var(self.ov("upscaler"), lambda v: self._effective_upscaler() if v == "default" else v).pack(anchor="w")
        self.mode_select = Select(right, self.ov("upscaler_mode"), self._mode_options(), width=280)
        self.mode_select.pack(anchor="w", pady=(8, 0))

        # Frame generation
        right = row(5, "Frame generation")
        Segmented(
            right, [("off", "Off"), ("2x", "2\u00d7"), ("3x", "3\u00d7"), ("4x", "4\u00d7")], self.ov("frame_generation").set
        ).bind_var(self.ov("frame_generation"), lambda v: "off" if v == "default" else v).pack(anchor="w")
        self.gen_frame = ctk.CTkFrame(right, fg_color="transparent")
        ctk.CTkLabel(self.gen_frame, text="Frame generator", font=T.font(12), text_color=T.MUTED).pack(side="left", padx=(0, 10))
        Select(
            self.gen_frame, self.ov("frame_generator"),
            [("default", "Default"), ("dlss", "DLSS"), ("fsr", "FSR"), ("xess", "XeSS")], width=150,
        ).pack(side="left")
        self.gen_frame.pack(anchor="w", pady=(8, 0))

        # FPS cap
        right = row(6, "FPS cap")
        Segmented(
            right, [("20", "20"), ("30", "30"), ("40", "40"), ("60", "60")], self.ov("frame_rate").set
        ).bind_var(self.ov("frame_rate")).pack(anchor="w")

        # Extras
        right = row(7, "Extras", "Each one uses more video memory")
        extras = ctk.CTkFrame(right, fg_color="transparent")
        extras.pack(anchor="w")
        Toggle(extras, self.ov("ray_reconstruction"), "Ray Reconstruction").grid(row=0, column=0, sticky="w", pady=3, padx=(0, 18))
        Toggle(extras, self.ov("frame_warp"), "Frame Warp").grid(row=0, column=1, sticky="w", pady=3)
        Toggle(extras, self.ov("neural_rendering"), "Neural Rendering").grid(row=1, column=0, sticky="w", pady=3, padx=(0, 18))

        # Video memory
        self.meter = FitMeter(g)
        self.meter.grid(row=8, column=0, columnspan=2, sticky="ew", padx=PAD, pady=(6, 4))
        self.trim_bar = ctk.CTkFrame(g, fg_color="transparent")
        self.trim_bar.grid(row=9, column=0, columnspan=2, sticky="ew", padx=PAD, pady=(0, 16))
        self.trim_btn = quiet_button(self.trim_bar, "Trim to fit", self._trim, width=110)
        self.undo_btn = quiet_button(self.trim_bar, "Undo", self._undo_trim, width=80)
        self.trim_note = ctk.CTkLabel(self.trim_bar, text="", font=T.font(12), text_color=T.MUTED, anchor="w", justify="left", wraplength=460)
        self.stream_btn = quiet_button(self.trim_bar, "Limit streaming", self._apply_stream_suggestion, width=130)
        self.stream_note = ctk.CTkLabel(
            self.trim_bar, text="", font=T.font(12), text_color=T.MUTED, anchor="w", justify="left", wraplength=470
        )

        # Game
        game = card(page)
        game.grid(row=0, column=1, sticky="new", pady=(0, 12))
        game.grid_columnconfigure(0, weight=1)
        heading(game, "Game").grid(row=0, column=0, columnspan=2, sticky="w", padx=PAD, pady=(16, 8))
        entry(game, self.vars["game_dir"]).grid(
            row=1, column=0, sticky="ew", padx=(PAD, 8), pady=(0, 8)
        )
        quiet_button(game, "Browse", self._pick_game, width=84).grid(row=1, column=1, padx=(0, PAD), pady=(0, 8))
        self.chips = ctk.CTkFrame(game, fg_color="transparent")
        self.chips.grid(row=2, column=0, columnspan=2, sticky="w", padx=PAD - 4, pady=(0, 4))
        self.chip_labels: list[ctk.CTkLabel] = []
        for _ in range(3):
            chip = ctk.CTkLabel(self.chips, text="", font=T.font(12, True), fg_color=T.SURFACE, corner_radius=12, height=26, padx=12)
            chip.pack(side="left", padx=4)
            self.chip_labels.append(chip)
        self.check_hint = ctk.CTkLabel(game, text="", font=T.font(12), text_color=T.MUTED, anchor="w", justify="left", wraplength=290)
        self.check_hint.grid(row=3, column=0, columnspan=2, sticky="w", padx=PAD, pady=(0, 16))

        # First-time setup
        setup = card(page)
        setup.grid(row=1, column=1, sticky="new", pady=(0, 12))
        setup.grid_columnconfigure(0, weight=1)
        heading(setup, "First-time setup", "in this order").grid(row=0, column=0, columnspan=3, sticky="w", padx=PAD, pady=(16, 8))

        def step(n: int, title: str, sub: str) -> ctk.CTkFrame:
            line = ctk.CTkFrame(setup, fg_color="transparent")
            line.grid(row=n, column=0, columnspan=3, sticky="ew", padx=PAD, pady=7)
            ctk.CTkLabel(
                line, text=str(n), width=28, height=28, corner_radius=14, fg_color=T.SURFACE,
                text_color=T.ACCENT, font=T.font(13, True),
            ).pack(side="left", anchor="n", padx=(0, 12))
            action = ctk.CTkFrame(line, fg_color="transparent")
            action.pack(side="right", anchor="n", padx=(8, 0))
            text = ctk.CTkFrame(line, fg_color="transparent")
            text.pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(text, text=title, font=T.font(13, True), text_color=T.FG, anchor="w").pack(anchor="w")
            ctk.CTkLabel(text, text=sub, font=T.font(11), text_color=T.SUBTLE, anchor="w", justify="left", wraplength=190).pack(anchor="w")
            return action

        self.nv_btn = quiet_button(step(1, "NVIDIA driver", "Stops device resets on cards with 8 to 10 GB"), "Apply", self._nvprofile, width=90)
        self.nv_btn.pack()
        self.install_btn = quiet_button(step(2, "Runtimes", "DLSS, frame generation and more"), "Install", self._install_runtimes, width=90)
        self.install_btn.pack()
        action = step(3, "Shaders", "Slow the first time. 'full' avoids stutter later.")
        Select(action, self.vars["prepare_mode"], [(m, m) for m in PREPARE_MODES], width=90).pack(pady=(0, 6))
        self.prep_btn = quiet_button(action, "Prepare", self._prepare, width=90)
        self.prep_btn.pack()
        setup.grid_rowconfigure(4, minsize=10)

        # This PC
        pc = card(page)
        pc.grid(row=2, column=1, sticky="new", pady=(0, 12))
        heading(pc, "Your PC").grid(row=0, column=0, sticky="w", padx=PAD, pady=(16, 6))
        self.pc_label = ctk.CTkLabel(pc, text="Looking for your graphics card\u2026", font=T.font(13), text_color=T.FG, anchor="w", justify="left", wraplength=330)
        self.pc_label.grid(row=1, column=0, sticky="w", padx=PAD, pady=(0, 16))

    def _pick_game(self) -> None:
        chosen = filedialog.askdirectory(title="Game folder")
        if not chosen:
            return
        found = cfg.find_game_dir(chosen)
        if found is None:
            messagebox.showwarning(APP_NAME, f"{GAME_EXE} was not found in that folder or the folders inside it.")
        else:
            chosen = str(found)
        self.vars["game_dir"].set(chosen)

    # ---- graphics ------------------------------------------------------

    def _nvidia(self) -> bool:
        return self.hardware.nvidia if self.hardware else True

    def _effective_upscaler(self) -> str:
        return graphics.effective_upscaler("default", self._nvidia())

    def _resolution_options(self) -> list[tuple[str, str]]:
        console = self.vars["console"].get() if "console" in self.vars else "series-s"
        name = "Series S" if console == "series-s" else "Series X"
        default = graphics.output_size(console, "default")
        out = [("default", f"Default ({graphics.label(default)} \u00b7 {name})")]
        res = self.by_key.get("resolution")
        out += [(c, graphics.label(c)) for c in (res.choices if res else ())]
        return out

    def _mode_options(self) -> list[tuple[str, str]]:
        console = self.vars["console"].get() if "console" in self.vars else "series-s"
        res = self.vars["resolution"].get() if "resolution" in self.vars else "default"
        up = self.ov("upscaler").get() if "upscaler" in self.option_vars else "default"
        nv = self._nvidia()
        out: list[tuple[str, str]] = []
        for mode in ("default", *self.by_key["upscaler_mode"].choices):
            size = graphics.render_dimensions(console, res, mode, up, nv)
            if mode == "default":
                text = f"Auto ({graphics.label(graphics.default_mode(console))})"
            else:
                text = graphics.label(mode)
            out.append((mode, f"{text} \u00b7 {size}" if size else text))
        return out

    def _graphics_changed(self) -> None:
        if self._graphics_job is None:
            self._graphics_job = self.after_idle(self._refresh_graphics)

    def _current_hw(self) -> graphics.Hardware | None:
        try:
            gb = int(str(self.vars["vram_gb"].get()).strip() or 0)
        except ValueError:
            gb = 0
        return hardware.manual(gb) if gb > 0 else self.hardware

    def _refresh_graphics(self) -> None:
        self._graphics_job = None
        console = self.vars["console"].get()
        resolution = self.vars["resolution"].get()
        values = self._values()
        up = values["upscaler"]
        nv = self._nvidia()

        self.res_select.set_options(self._resolution_options())
        self.mode_select.set_options(self._mode_options())
        output = graphics.output_size(console, resolution)
        size = graphics.render_dimensions(console, resolution, values["upscaler_mode"], up, nv)
        eff_up = graphics.effective_upscaler(up, nv)
        if size and eff_up != "off" and size != graphics.label(output):
            hint = f"Renders at {size}, upscaled to {graphics.label(output)}"
        elif size and eff_up != "off":
            hint = f"Native {graphics.label(output)}, no upscaling"
        else:
            hint = f"Output {graphics.label(output)}"
        self.res_hint.configure(text=hint)
        if values["frame_generation"] in ("2x", "3x", "4x"):
            self.gen_frame.pack(anchor="w", pady=(8, 0))
        else:
            self.gen_frame.pack_forget()

        options = graphics.presets(nv)
        self.preset_seg.show(
            graphics.matching_preset(options, console, bool(self.vars["use_mfg_unlocker"].get()), values) or ""
        )

        hw = self._current_hw()
        if hw is not None:
            arch = f" ({hw.arch.title()})" if hw.arch != "unknown" else ""
            self.pc_label.configure(text=f"{hw.name}{arch}\n{hw.vram_gb:g} GB video memory")
        elif self.hardware_state == "missing":
            self.pc_label.configure(text="No NVIDIA card found.\nSet your video memory on the Advanced page.")
        for widget in (self.trim_btn, self.undo_btn, self.trim_note, self.stream_btn, self.stream_note):
            widget.pack_forget()
        self._show_stream_tip(hw)
        if hw is None:
            if self.hardware_state == "pending":
                self.meter.set_message("Looking for your graphics card\u2026")
            else:
                self.meter.set_message(
                    "No NVIDIA card was found, so there is nothing to compare with. "
                    "Set your video memory on the Advanced page to see the estimate."
                )
            return
        fit = graphics.evaluate(hw, console, resolution, values)
        self.meter.set_fit(fit)
        # An undo offer is only good while nothing else has changed.
        signature = (console, resolution, tuple(sorted(values.items())))
        if self._trim_undo is not None and signature != self._trim_signature:
            self._trim_undo = None
        if self._trim_undo is not None:
            self.undo_btn.pack(side="left")
            self.trim_note.configure(text="Settings trimmed.")
            self.trim_note.pack(side="left", padx=10)
        elif fit.verdict == "over" and fit.trims:
            names = ", ".join(graphics.label(k.replace("_", " ")) for k, _ in fit.trims)
            self.trim_btn.pack(side="left")
            self.trim_note.configure(text=f"Would switch off: {names}")
            self.trim_note.pack(side="left", padx=10)

    def _show_stream_tip(self, hw) -> None:
        """Cards of 10 to 12 GB get no automatic texture streaming limit from the engine."""
        suggestion = graphics.suggest_stream_budget(hw)
        try:
            current = int(str(self.vars["stream_budget_mb"].get()).strip() or 0)
        except ValueError:
            current = 0
        if not suggestion or current:
            return
        self.stream_note.configure(
            text=f"Your card is not limited automatically. If you run out of video memory, limit texture streaming to {suggestion} MB."
        )
        self.stream_note.pack(side="bottom", anchor="w", pady=(8, 0), fill="x")
        self.stream_btn.configure(text=f"Limit to {suggestion} MB")
        self.stream_btn.pack(side="bottom", anchor="w", pady=(6, 0))

    def _apply_stream_suggestion(self) -> None:
        value = graphics.suggest_stream_budget(self._current_hw())
        if value:
            self.vars["stream_budget_mb"].set(str(value))
            self.status.configure(text=f"Texture streaming limited to {value} MB. It is saved when you press Play.")
            self._refresh_graphics()

    def _set_value(self, key: str, value: str) -> None:
        if key == "console":
            self.vars["console"].set(value)
        else:
            self.ov(key).set(value)

    def _trim(self) -> None:
        console = self.vars["console"].get()
        fit = graphics.evaluate(self._current_hw(), console, self.vars["resolution"].get(), self._values())
        if not fit.trims:
            return
        undo = {}
        for key, value in fit.trims:
            undo[key] = self.vars["console"].get() if key == "console" else self.ov(key).get()
            self._set_value(key, value)
        self._trim_undo = undo
        self._trim_signature = (
            self.vars["console"].get(), self.vars["resolution"].get(), tuple(sorted(self._values().items()))
        )
        self._refresh_graphics()

    def _undo_trim(self) -> None:
        undo, self._trim_undo = self._trim_undo, None
        for key, value in (undo or {}).items():
            self._set_value(key, value)
        self._refresh_graphics()

    def _apply_preset(self, preset_id: str) -> None:
        preset = next((p for p in graphics.presets(self._nvidia()) if p.id == preset_id), None)
        if preset is None:
            return
        self.vars["console"].set(preset.console)
        if preset.use_mfg_unlocker:
            self.vars["use_mfg_unlocker"].set(True)
        for key, value in preset.settings.items():
            if key in self.option_vars:
                self.option_vars[key].set(value)
        self.status.configure(text=f"Applied the {preset.label} preset. Nothing is saved until you press Play.")

    # ---- settings page -------------------------------------------------

    def _build_settings(self, page) -> None:
        top = ctk.CTkFrame(page, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.search = tk.StringVar()
        ctk.CTkLabel(top, text="Search", font=T.font(13), text_color=T.MUTED).grid(row=0, column=0, padx=(2, 10))
        entry(top, self.search).grid(row=0, column=1, sticky="ew", padx=(0, 10))
        top.grid_columnconfigure(0, weight=0)
        top.grid_columnconfigure(1, weight=1)
        quiet_button(top, "Load from file", self._load_settings, width=120).grid(row=0, column=2, padx=4)
        quiet_button(top, "Save to file", self._save_settings, width=110).grid(row=0, column=3, padx=(4, 0))
        ctk.CTkLabel(
            page, text="'Default' keeps the game's own value. Choices made on the Play page appear here too.",
            font=T.font(12), text_color=T.SUBTLE, anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(0, 10))

        body = ctk.CTkFrame(page, fg_color="transparent")
        body.grid(row=2, column=0, sticky="ew")
        body.grid_columnconfigure(0, weight=1)
        self._groups: list[tuple[ctk.CTkFrame, list[tuple[ctk.CTkFrame, str]]]] = []
        for group, opts in schema.grouped(self.options).items():
            box = card(body)
            ctk.CTkLabel(box, text=group.upper(), font=T.font(11, True), text_color=T.ACCENT, anchor="w").pack(
                anchor="w", padx=PAD, pady=(14, 4)
            )
            rows: list[tuple[ctk.CTkFrame, str]] = []
            for o in opts:
                if o.at_launch:
                    continue
                item = ctk.CTkFrame(box, fg_color="transparent")
                item.grid_columnconfigure(0, weight=1)
                label = o.label + ("  \u00b7 needs restart" if o.applies == "restart" else "")
                ctk.CTkLabel(item, text=label, font=T.font(13, True), text_color=T.FG, anchor="w").grid(row=0, column=0, sticky="w")
                ctk.CTkLabel(
                    item, text=o.description, font=T.font(12), text_color=T.SUBTLE, anchor="w", justify="left", wraplength=520
                ).grid(row=1, column=0, sticky="w")
                Select(
                    item, self.option_vars[o.key], [(v, graphics.label(v) if v != "default" else "Default") for v in o.values], width=190
                ).grid(row=0, column=1, rowspan=2, sticky="e", padx=(12, 0))
                rows.append((item, f"{o.label} {o.description} {o.key} {group}".lower()))
            self._groups.append((box, rows))
        self.search.trace_add("write", lambda *_: self._filter_settings())
        self._filter_settings()

    def _filter_settings(self) -> None:
        needle = self.search.get().strip().lower()
        for box, rows in self._groups:
            box.pack_forget()
            for item, _ in rows:
                item.pack_forget()
        for box, rows in self._groups:
            shown = [item for item, text in rows if needle in text]
            if not shown:
                continue
            box.pack(fill="x", pady=(0, 12))
            for item in shown:
                item.pack(fill="x", padx=PAD, pady=7)

    def _ini_path(self):
        c = cfg.Config(data_dir=str(self.vars["data_dir"].get()))
        return settings_ini_path(c.effective_data_dir())

    def _load_settings(self, quiet: bool = False) -> None:
        path = self._ini_path()
        try:
            values = settings_ini.read_values(path, self.options)
        except OSError as e:
            if quiet is not True:
                messagebox.showerror(APP_NAME, str(e))
            return
        for key, v in values.items():
            if key in self.option_vars:
                self.option_vars[key].set(v)
        if quiet is not True:
            self.status.configure(text=f"Loaded {path}")

    def _save_settings(self, quiet: bool = False) -> None:
        path = self._ini_path()
        try:
            ini = settings_ini.IniFile.load(path)
            changed = settings_ini.apply_values(ini, self.options, {k: v.get() for k, v in self.option_vars.items()})
            if changed or not path.exists():
                ini.save(path)
        except (OSError, ValueError) as e:
            messagebox.showerror(APP_NAME, str(e))
            return
        if quiet is not True:
            self.status.configure(text=f"Saved {len(changed)} change(s) to {path}")

    # ---- runtimes page -------------------------------------------------

    def _build_runtimes(self, page) -> None:
        self.runtime_card = card(page)
        self.runtime_card.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        self.runtime_card.grid_columnconfigure(1, weight=1)
        row = ctk.CTkFrame(page, fg_color="transparent")
        row.grid(row=1, column=0, sticky="w")
        quiet_button(row, "Refresh", self._refresh_runtimes, width=90).pack(side="left")
        self.install_btn2 = primary_button(row, "Install standard set", self._install_runtimes, width=170, height=32)
        self.install_btn2.pack(side="left", padx=10)
        ctk.CTkCheckBox(
            row, text="Use the MFG unlocker (frame generation on RTX 20 and 30)", variable=self.vars["use_mfg_unlocker"],
            fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER, checkmark_color=T.ACCENT_FG, border_color=T.BORDER_STRONG,
            text_color=T.FG, font=T.font(13),
        ).pack(side="left", padx=14)
        self._refresh_runtimes()

    def _refresh_runtimes(self) -> None:
        for child in self.runtime_card.winfo_children():
            child.destroy()
        engine = str(self.vars["engine_dir"].get())
        ctk.CTkLabel(
            self.runtime_card, text="Optional libraries for upscaling and frame generation",
            font=T.font(13, True), text_color=T.FG, anchor="w",
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=PAD, pady=(16, 8))
        for i, (rt, ok) in enumerate(runtimes.status(engine), start=1):
            ctk.CTkLabel(
                self.runtime_card, text="\u25cf" if ok else "\u25cb", font=T.font(14), text_color=T.OK if ok else T.SUBTLE, width=24
            ).grid(row=i, column=0, padx=(PAD, 6), pady=5)
            name = rt.name + ("  (optional)" if rt.optional else "")
            ctk.CTkLabel(self.runtime_card, text=name, font=T.font(13), text_color=T.FG, anchor="w").grid(row=i, column=1, sticky="w")
            ctk.CTkLabel(
                self.runtime_card, text="installed" if ok else "missing", font=T.font(12),
                text_color=T.OK if ok else T.WARN, anchor="e",
            ).grid(row=i, column=2, sticky="e", padx=PAD)
        self.runtime_card.grid_rowconfigure(99, minsize=10)

    # ---- advanced page -------------------------------------------------

    def _build_advanced(self, page) -> None:
        folders = card(page)
        folders.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        folders.grid_columnconfigure(1, weight=1)
        heading(folders, "Folders").grid(row=0, column=0, columnspan=3, sticky="w", padx=PAD, pady=(16, 6))
        for n, (title, name, hint) in enumerate(
            (
                ("Engine", "engine_dir", "The folder with vodka.exe. An installed copy fills this in by itself."),
                ("Data", "data_dir", "Settings and saves. Empty uses the engine's default."),
                ("Cache", "cache_dir", "Prepared shaders. Empty uses the engine's default."),
            ),
            start=1,
        ):
            ctk.CTkLabel(folders, text=title, font=T.font(13, True), text_color=T.FG, anchor="w").grid(
                row=n * 2 - 1, column=0, sticky="w", padx=(PAD, 12), pady=(8, 0)
            )
            entry(folders, self.vars[name]).grid(row=n * 2 - 1, column=1, sticky="ew", pady=(8, 0))
            quiet_button(folders, "Browse", lambda v=self.vars[name]: self._pick_into(v), width=84).grid(
                row=n * 2 - 1, column=2, padx=PAD, pady=(8, 0)
            )
            ctk.CTkLabel(folders, text=hint, font=T.font(11), text_color=T.SUBTLE, anchor="w").grid(
                row=n * 2, column=1, sticky="w"
            )
        folders.grid_rowconfigure(9, minsize=12)

        mem = card(page)
        mem.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        heading(mem, "Memory").grid(row=0, column=0, columnspan=6, sticky="w", padx=PAD, pady=(16, 6))
        for col, (title, name, width) in enumerate(
            (("Texture streaming (MB)", "stream_budget_mb", 80), ("Card budget (MB)", "card_budget_mb", 80), ("Video memory (GB)", "vram_gb", 60))
        ):
            ctk.CTkLabel(mem, text=title, font=T.font(13), text_color=T.FG).grid(row=1, column=col * 2, padx=(PAD if col == 0 else 20, 8), sticky="w")
            entry(mem, self.vars[name], width=width).grid(row=1, column=col * 2 + 1, sticky="w")
        quiet_button(mem, "Suggest", self._suggest_stream, width=80, height=30).grid(row=1, column=6, padx=(14, PAD))
        ctk.CTkLabel(
            mem,
            text="0 means automatic. If you run out of video memory, try 3000 for texture streaming: far textures thin out first.\n"
                 "'Video memory' is only needed if your card is not detected; it drives the estimate on the Play page.",
            font=T.font(11), text_color=T.SUBTLE, anchor="w", justify="left", wraplength=700,
        ).grid(row=2, column=0, columnspan=6, sticky="w", padx=PAD, pady=(8, 16))

        # Windows' own setting for which graphics card runs the engine.
        win = card(page)
        win.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        win.grid_columnconfigure(0, weight=1)
        heading(win, "Windows graphics preference").grid(row=0, column=0, columnspan=2, sticky="w", padx=PAD, pady=(16, 4))
        self.gpu_label = ctk.CTkLabel(win, text="", font=T.font(12), text_color=T.MUTED, anchor="w", justify="left", wraplength=640)
        self.gpu_label.grid(row=1, column=0, sticky="w", padx=PAD, pady=(0, 14))
        self.gpu_btn = quiet_button(win, "Use high performance", self._set_gpu_pref, width=170)
        self.gpu_btn.grid(row=1, column=1, padx=PAD, pady=(0, 14))
        self._refresh_gpu_pref()

        speed = card(page)
        speed.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        heading(speed, "Speed experiments", "off by default").grid(row=0, column=0, sticky="w", padx=PAD, pady=(16, 4))
        ctk.CTkLabel(
            speed,
            text="Engine switches that are not on by default. Turn on one at a time, play the same stretch with Profile run, and keep it only if it helps.",
            font=T.font(12), text_color=T.MUTED, anchor="w", justify="left", wraplength=700,
        ).grid(row=1, column=0, sticky="w", padx=PAD, pady=(0, 6))
        for n, (name, title, why) in enumerate(
            (
                ("exp_auto_tune", "Self-tuning for your processor", "Tries different thread settings while you play and keeps the fastest. Uneven for the first minute or so."),
                ("exp_helpers_first", "Helper threads go first", "When a frame is stuck waiting for a helper thread, that thread runs before the game's own. Self-tuning tries this too."),
                ("exp_fast_cpu_jobs", "Fast CPU jobs", "Runs four of the game's busiest functions as faster versions. For processor limits. Could crash if one is wrong."),
                ("exp_load_boost", "Load boost", "More unpacking threads on loading screens only. Sleeps while you play."),
                ("exp_textures_ahead", "Load textures ahead of you", "Asks for road and car textures 1.5 s earlier when driving. Backs off when video memory is nearly full."),
                ("exp_textures_reach", "Sharper textures further away", "Asks for detail from 1.5x further out, even standing. Uses more video memory; backs off when nearly full."),
                ("exp_submit_ahead", "Queue submissions on their own thread", "May cut processor waiting when the game thread is the limit."),
                ("exp_scoped_barriers", "Narrower GPU waits around copies", "May reduce GPU stalls; could show up as glitches if it is wrong."),
                ("exp_adaptive_mips", "Adaptive texture requests", "Asks for more textures per frame after slow frames. Helps pop-in."),
                ("exp_storage_priority", "Storage workers match translator priority", "Helps streaming keep up on busy processors."),
                ("small_texture_cache", "Smaller texture cache", "Saves a little video memory (128 MB cache). Costs some re-streaming."),
            ),
            start=2,
        ):
            ctk.CTkCheckBox(
                speed, text=title, variable=self.vars[name], fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER,
                checkmark_color=T.ACCENT_FG, border_color=T.BORDER_STRONG, text_color=T.FG, font=T.font(13),
            ).grid(row=n * 2 - 2, column=0, sticky="w", padx=PAD, pady=(6, 0))
            ctk.CTkLabel(speed, text=why, font=T.font(11), text_color=T.SUBTLE, anchor="w").grid(
                row=n * 2 - 1, column=0, sticky="w", padx=PAD + 34
            )
        speed.grid_rowconfigure(40, minsize=14)

        measure = card(page)
        measure.grid(row=4, column=0, sticky="ew", pady=(0, 12))
        heading(measure, "Measuring").grid(row=0, column=0, columnspan=2, sticky="w", padx=PAD, pady=(16, 6))
        for col, (text, name) in enumerate((("Profile run (write a timing report)", "profile_run"), ("Detailed", "profile_detail"))):
            ctk.CTkCheckBox(
                measure, text=text, variable=self.vars[name], fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER,
                checkmark_color=T.ACCENT_FG, border_color=T.BORDER_STRONG, text_color=T.FG, font=T.font(13),
            ).grid(row=1, column=col, sticky="w", padx=PAD, pady=4)
        row = ctk.CTkFrame(measure, fg_color="transparent")
        row.grid(row=2, column=0, columnspan=2, sticky="w", padx=PAD, pady=(2, 8))
        ctk.CTkLabel(row, text="The report is profile-log.txt in the data folder.", font=T.font(11), text_color=T.SUBTLE).pack(side="left")
        quiet_button(row, "Open data folder", self._open_data, width=130, height=28).pack(side="left", padx=12)
        mem = ctk.CTkFrame(measure, fg_color="transparent")
        mem.grid(row=3, column=0, columnspan=2, sticky="w", padx=PAD, pady=(0, 16))
        quiet_button(mem, "Show memory report", self._show_memory_report, width=160, height=28).pack(side="left")
        ctk.CTkLabel(
            mem, text="Reads the video memory lines from your last Play. Play 15+ minutes first.",
            font=T.font(11), text_color=T.SUBTLE,
        ).pack(side="left", padx=12)

        extra = card(page)
        extra.grid(row=5, column=0, sticky="ew", pady=(0, 12))
        extra.grid_columnconfigure(0, weight=1)
        heading(extra, "Extra").grid(row=0, column=0, sticky="w", padx=PAD, pady=(16, 6))
        ctk.CTkLabel(extra, text="Environment variables, one KEY=VALUE per line", font=T.font(12), text_color=T.MUTED, anchor="w").grid(row=1, column=0, sticky="w", padx=PAD)
        self.extra_env_box = ctk.CTkTextbox(
            extra, height=90, fg_color=T.SURFACE, border_width=1, border_color=T.BORDER_STRONG,
            text_color=T.FG, font=T.font(13), corner_radius=9,
        )
        self.extra_env_box.grid(row=2, column=0, sticky="ew", padx=PAD, pady=(4, 8))
        self.extra_env_box.insert("1.0", self.config_.extra_env)
        ctk.CTkLabel(extra, text="Game arguments", font=T.font(12), text_color=T.MUTED, anchor="w").grid(row=3, column=0, sticky="w", padx=PAD)
        entry(extra, self.vars["extra_args"]).grid(row=4, column=0, sticky="ew", padx=PAD, pady=(4, 16))

        upd = card(page)
        upd.grid(row=6, column=0, sticky="ew", pady=(0, 12))
        heading(upd, "Updates").grid(row=0, column=0, columnspan=2, sticky="w", padx=PAD, pady=(16, 6))
        ctk.CTkCheckBox(
            upd, text="Look for a newer launcher when it opens", variable=self.vars["check_updates"],
            fg_color=T.ACCENT, hover_color=T.ACCENT_HOVER, checkmark_color=T.ACCENT_FG,
            border_color=T.BORDER_STRONG, text_color=T.FG, font=T.font(13),
        ).grid(row=1, column=0, sticky="w", padx=PAD, pady=(0, 8))
        quiet_button(upd, "Check now", lambda: self._check_updates(True), width=110, height=28).grid(row=1, column=1, padx=12, pady=(0, 8))
        ctk.CTkLabel(
            upd, text="Updating keeps your settings, saved pipelines and game files. Nothing is installed without asking.",
            font=T.font(11), text_color=T.SUBTLE, anchor="w",
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=PAD, pady=(0, 16))

    def _show_memory_report(self) -> None:
        self.show("Log")
        self._write("--- Memory report ---", "note")
        path = last_run_log()
        if not path.is_file():
            self._write("No Play has been recorded yet. Press Play, play for 15 minutes or more, close the game and try again.", "note")
            return
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            self._write(f"Could not read {path}: {exc}", "note")
            return
        samples, pressure = memreport.parse(text)
        for line in memreport.report(samples, pressure):
            self._write(line, "note")
        self._write(f"Log file: {path}", "note")

    def _suggest_stream(self) -> None:
        value = graphics.suggest_stream_budget(self._current_hw())
        if value:
            self.vars["stream_budget_mb"].set(str(value))
        else:
            messagebox.showinfo(
                APP_NAME,
                "No limit is needed for your card: the engine already limits cards under 10 GB, "
                "and larger cards have room.",
            )

    def _engine_exe(self) -> str:
        from .branding import ENGINE_EXE

        return os.path.join(str(self.vars["engine_dir"].get()), ENGINE_EXE)

    def _refresh_gpu_pref(self) -> None:
        if not gpupref.available():
            self.gpu_label.configure(text="Only on Windows.")
            self.gpu_btn.configure(state="disabled")
            return
        value = gpupref.read(self._engine_exe())
        if value is not None and gpupref.is_high(value):
            self.gpu_label.configure(text="Windows runs the engine on the high-performance graphics card.", text_color=T.OK)
            self.gpu_btn.configure(state="disabled")
        else:
            self.gpu_label.configure(
                text="Only matters if this PC has two graphics cards (most laptops). Without it, Windows may run the "
                     "game on the weak built-in one, which is very slow.",
                text_color=T.MUTED,
            )
            self.gpu_btn.configure(state="normal")

    def _set_gpu_pref(self) -> None:
        if gpupref.set_high(self._engine_exe()):
            self.status.configure(text="Windows will now use the high-performance graphics card for the engine.")
        else:
            self.status.configure(text="Could not change the Windows graphics preference.")
        self._refresh_gpu_pref()

    def _pick_into(self, var: tk.Variable) -> None:
        chosen = filedialog.askdirectory()
        if chosen:
            var.set(chosen)

    def _open_data(self) -> None:
        folder = cfg.Config(data_dir=str(self.vars["data_dir"].get())).effective_data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        try:
            os.startfile(folder)  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            self.status.configure(text=f"Data folder: {folder}")

    # ---- log page ------------------------------------------------------

    def _build_log(self, page) -> None:
        page.grid_rowconfigure(1, weight=1)
        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="w", pady=(0, 10))
        quiet_button(bar, "Clear", self._clear_log, width=80).pack(side="left")
        quiet_button(bar, "Copy all", self._copy_log, width=90).pack(side="left", padx=8)
        self.log = ctk.CTkTextbox(
            page, height=520, state="disabled", wrap="none", fg_color=T.ELEV, border_width=1, border_color=T.BORDER,
            text_color=T.MUTED, font=ctk.CTkFont(family="Consolas" if os.name == "nt" else "Courier", size=12), corner_radius=12,
        )
        self.log.grid(row=1, column=0, sticky="nsew")
        self.log._textbox.tag_config("note", foreground=T.ACCENT)
        self.log._textbox.tag_config("bad", foreground=T.DANGER)
        self.log._textbox.tag_config("warn", foreground=T.WARN)

    def _write(self, text: str, tag: str | None = None) -> None:
        if tag is None:
            low = text.lower()
            tag = "bad" if ("error" in low or "panic" in low or "failed" in low) else "warn" if "warn" in low else None
        self.log.configure(state="normal")
        self.log._textbox.insert("end", text + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    # The engine's output from each Play is kept in a file so the memory
    # report can read it after the launcher has been closed and reopened.
    RUN_LOG_LIMIT = 40 * 1024 * 1024

    def _open_run_log(self, command: Command) -> None:
        self._close_run_log()
        if command.title != "Play":
            return
        try:
            path = last_run_log()
            path.parent.mkdir(parents=True, exist_ok=True)
            self._run_log = open(path, "w", encoding="utf-8", errors="replace")
            self._run_log_size = 0
        except OSError:
            self._run_log = None

    def _record(self, line: str) -> None:
        handle = getattr(self, "_run_log", None)
        if handle is None or self._run_log_size > self.RUN_LOG_LIMIT:
            return
        try:
            handle.write(line + "\n")
            handle.flush()
            self._run_log_size += len(line) + 1
        except OSError:
            self._close_run_log()

    def _close_run_log(self) -> None:
        handle = getattr(self, "_run_log", None)
        self._run_log = None
        if handle is not None:
            try:
                handle.close()
            except OSError:
                pass

    def _clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _copy_log(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.log.get("1.0", "end"))
        self.status.configure(text="Log copied.")

    # ---- checks --------------------------------------------------------

    def _soon_refresh_checks(self) -> None:
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
        self._refresh_job = self.after(400, self._refresh_checks)

    def _refresh_checks(self) -> None:
        self._refresh_job = None
        probe = cfg.Config(game_dir=str(self.vars["game_dir"].get()), engine_dir=str(self.vars["engine_dir"].get()))
        shown = check_status(probe)
        for chip, check in zip(self.chip_labels, shown):
            chip.configure(
                text=("\u2714 " if check.ok else "\u2718 ") + check.name,
                text_color=T.OK if check.ok else T.WARN,
            )
        failing = next((c for c in shown if not c.ok), None)
        memory = "" if failing else winmem.advice(winmem.read())
        self.check_hint.configure(
            text=failing.text if failing else (memory or "Everything is ready."),
            text_color=T.WARN if memory else T.MUTED,
        )

    # ---- actions -------------------------------------------------------

    def _busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for b in (self.play_btn, self.prep_btn, self.install_btn, self.install_btn2, self.nv_btn):
            b.configure(state=state)
        if busy:
            self.pill.configure(text="\u25cf  Running", text_color=T.ACCENT)
        else:
            self.pill.configure(text="\u25cf  Ready", text_color=T.OK)

    def _run(self, build) -> None:
        if self.runner.running:
            self._after_exit = None
            return
        try:
            config = self._collect()
            notes = cfg.heal(config)
            for name in ("game_dir", "engine_dir"):
                if self.vars[name].get() != getattr(config, name):
                    self.vars[name].set(getattr(config, name))
            cfg.save(config)
            for note in notes:
                self._write(note, "note")
            command: Command = build(config)
        except LaunchError as e:
            self._after_exit = None
            self.status.configure(text=str(e))
            messagebox.showerror(APP_NAME, str(e))
            return
        self._open_run_log(command)
        self._write(f"> {command.display()}", "note")
        for note in command.notes:
            self._write(f"  {note}", "note")
        try:
            self.runner.start(command)
        except OSError as e:
            self._after_exit = None
            self.status.configure(text=f"Could not start: {e}")
            return
        self._busy(True)
        self.status.configure(text=f"{command.title} is running. Output is on the Log page.")

    def _play(self) -> None:
        self._save_settings(quiet=True)
        self._after_exit = self._play_done
        self._run(lambda c: play_command(c, self.options))

    def _play_done(self, code: int) -> None:
        if self.config_.profile_run:
            self.status.configure(text=f"Finished with code {code}. Timing report: {profile_log_path(self.config_)}")

    def _nvprofile(self) -> None:
        self._after_exit = self._nvprofile_done
        self._run(lambda c: nvprofile_command(c))

    def _nvprofile_done(self, code: int) -> None:
        meaning = NVPROFILE_MEANINGS.get(code, f"Unexpected result (code {code}).")
        self.status.configure(text=meaning)
        if code == NVPROFILE_NEEDS_ADMIN and messagebox.askyesno(
            APP_NAME, meaning + "\n\nAsk Windows for administrator rights and try again?"
        ):
            self._after_exit = self._nvprofile_elevated_done
            self._run(lambda c: nvprofile_elevated_command(c))

    def _nvprofile_elevated_done(self, code: int) -> None:
        # Check again without elevation: the elevated window's result is not visible.
        self._after_exit = self._nvprofile_recheck_done
        self._run(lambda c: nvprofile_command(c))

    def _nvprofile_recheck_done(self, code: int) -> None:
        self.status.configure(text=NVPROFILE_MEANINGS.get(code, f"Unexpected result (code {code})."))

    def _prepare(self) -> None:
        self._run(lambda c: prepare_shaders_command(c, self.options))

    def _install_runtimes(self) -> None:
        self._run(lambda c: runtimes.install_command(c.engine_dir))

    # ---- updates -------------------------------------------------------

    def _check_updates(self, manual: bool = False) -> None:
        if updates.current_build() is None:
            if manual:
                messagebox.showinfo(APP_NAME, "This copy is running from source, so it has no build number to compare.")
            return
        if manual:
            self.status.configure(text="Checking for updates...")

        def work() -> None:
            try:
                self.lines.put(("update", (manual, updates.check(), None)))
            except updates.UpdateError as exc:
                self.lines.put(("update", (manual, None, str(exc))))

        threading.Thread(target=work, daemon=True).start()

    def _update_found(self, manual: bool, release, error) -> None:
        if error:
            if manual:
                self.status.configure(text=error)
            return
        if release is None:
            self.update_info = None
            self.update_btn.grid_remove()
            if manual:
                self.status.configure(text="You have the latest version.")
            return
        self.update_info = release
        self.update_btn.configure(text=f"Update available \u00b7 build {release.build}")
        self.update_btn.grid()
        self.status.configure(text=f"A newer launcher is ready (build {release.build}). Press Update available to install it.")

    def _update_clicked(self) -> None:
        release = self.update_info
        if release is None:
            return
        if self.runner.running:
            messagebox.showinfo(APP_NAME, "Wait for the running command to finish, then update.")
            return
        if not messagebox.askyesno(
            APP_NAME,
            f"Build {release.build} is ready.\n\nDownload it and install it now? haptixJI will close and the installer "
            "will open. Your settings, saved pipelines and game files are kept.",
        ):
            return
        self.update_btn.configure(state="disabled", text="Downloading...")

        def work() -> None:
            try:
                path = updates.download(release, lambda f: self.lines.put(("updprog", f)))
                self.lines.put(("updready", path))
            except updates.UpdateError as exc:
                self.lines.put(("upderr", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def _update_ready(self, path) -> None:
        try:
            updates.start_installer(path)
        except Exception as exc:  # noqa: BLE001
            self._update_failed(f"Could not start the installer ({exc}). It is saved at {path}.")
            return
        self._close_for_update()

    def _update_failed(self, message: str) -> None:
        release = self.update_info
        self.update_btn.configure(state="normal", text=f"Update available \u00b7 build {release.build}" if release else "Update available")
        self.status.configure(text=message)
        messagebox.showerror(APP_NAME, message)

    def _close_for_update(self) -> None:
        try:
            cfg.save(self._collect())
        except LaunchError:
            pass
        self.destroy()

    def _detect_card(self) -> None:
        self.lines.put(("hardware", hardware.detect()))

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.lines.get_nowait()
                if kind == "line":
                    self._write(str(payload))
                    self._record(str(payload))
                elif kind == "update":
                    self._update_found(*payload)  # type: ignore[misc]
                elif kind == "updprog":
                    self.update_btn.configure(text=f"Downloading {int(float(payload) * 100)}%")
                elif kind == "updready":
                    self._update_ready(payload)
                elif kind == "upderr":
                    self._update_failed(str(payload))
                elif kind == "hardware":
                    self.hardware = payload  # type: ignore[assignment]
                    self.hardware_state = "found" if payload else "missing"
                    self._refresh_graphics()
                else:
                    self._write(f"[exited with code {payload}]", "note")
                    self._close_run_log()
                    self.status.configure(text=f"Finished with code {payload}.")
                    self._busy(False)
                    self._refresh_runtimes()
                    self._refresh_checks()
                    done, self._after_exit = self._after_exit, None
                    if done is not None:
                        done(int(payload))
        except queue.Empty:
            pass
        self.after(100, self._drain)

    def _close(self) -> None:
        try:
            cfg.save(self._collect())
        except LaunchError:
            pass
        if self.runner.running and not messagebox.askyesno(APP_NAME, "A command is still running. Stop it and close?"):
            return
        self.runner.stop()
        self._close_run_log()
        self.destroy()


def main() -> None:
    App().mainloop()
