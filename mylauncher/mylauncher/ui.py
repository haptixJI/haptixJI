"""The window. Everything that matters lives in the other modules; this file
only shows it and passes the user's choices along."""

from __future__ import annotations

import queue
import tkinter as tk
from dataclasses import fields
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import __version__, config as cfg, runtimes, schema, settings_ini
from .branding import APP_NAME
from .launch import (
    CONSOLES,
    PREPARE_MODES,
    LaunchError,
    Command,
    NVPROFILE_MEANINGS,
    NVPROFILE_NEEDS_ADMIN,
    nvprofile_command,
    nvprofile_elevated_command,
    profile_log_path,
    play_command,
    prepare_shaders_command,
)
from .paths import settings_ini_path
from .runner import ProcessRunner

PAD = 12


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.title(f"{APP_NAME} {__version__}")
        self.geometry("920x680")
        self.minsize(760, 560)

        self.config_ = cfg.load()
        self.options = schema.load()
        self.lines: queue.Queue[tuple[str, object]] = queue.Queue()
        self.runner = ProcessRunner(
            on_line=lambda s: self.lines.put(("line", s)),
            on_exit=lambda c: self.lines.put(("exit", c)),
        )
        self._after_exit = None  # called with the exit code once, then cleared
        self.vars: dict[str, tk.Variable] = {}
        self.option_vars: dict[str, tk.StringVar] = {}

        self.tabs = ctk.CTkTabview(self)
        self.tabs.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        for name in ("Play", "Settings", "Runtimes", "Log"):
            self.tabs.add(name)
        self._build_play(self.tabs.tab("Play"))
        self._build_settings(self.tabs.tab("Settings"))
        self._build_runtimes(self.tabs.tab("Runtimes"))
        self._build_log(self.tabs.tab("Log"))

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._drain)

    # ---- helpers -------------------------------------------------------

    def _var(self, name: str) -> tk.Variable:
        value = getattr(self.config_, name)
        if isinstance(value, bool):
            var: tk.Variable = tk.BooleanVar(value=value)
        elif isinstance(value, int):
            var = tk.StringVar(value=str(value))
        else:
            var = tk.StringVar(value=value)
        self.vars[name] = var
        return var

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
        return self.config_

    def _folder_row(self, parent, label: str, name: str, row: int) -> None:
        ctk.CTkLabel(parent, text=label, anchor="w").grid(row=row, column=0, sticky="w", padx=PAD, pady=6)
        ctk.CTkEntry(parent, textvariable=self._var(name)).grid(row=row, column=1, sticky="ew", pady=6)

        def pick() -> None:
            chosen = filedialog.askdirectory(title=label)
            if chosen:
                self.vars[name].set(chosen)

        ctk.CTkButton(parent, text="Browse", width=80, command=pick).grid(row=row, column=2, padx=PAD, pady=6)

    # ---- tabs ----------------------------------------------------------

    def _build_play(self, tab) -> None:
        tab.grid_columnconfigure(1, weight=1)
        self._folder_row(tab, "Game folder", "game_dir", 0)
        self._folder_row(tab, "Engine folder", "engine_dir", 1)
        ctk.CTkLabel(tab, text="Console preset", anchor="w").grid(row=2, column=0, sticky="w", padx=PAD, pady=6)
        ctk.CTkOptionMenu(tab, values=list(CONSOLES), variable=self._var("console")).grid(row=2, column=1, sticky="w", pady=6)

        ctk.CTkLabel(tab, text="Resolution", anchor="w").grid(row=3, column=0, sticky="w", padx=PAD, pady=6)
        res = schema.by_key(self.options).get("resolution")
        values = list(res.values) if res else ["default"]
        current = self.config_.resolution if self.config_.resolution in values else "default"
        self._var("resolution").set(current)
        ctk.CTkOptionMenu(tab, values=values, variable=self.vars["resolution"]).grid(row=3, column=1, sticky="w", pady=6)

        checks = ctk.CTkFrame(tab, fg_color="transparent")
        checks.grid(row=4, column=0, columnspan=3, sticky="w", padx=PAD, pady=6)
        for i, (name, text) in enumerate(
            (
                ("ultrawide", "Ultrawide support"),
                ("vsync", "V-Sync"),
                ("allow_tearing", "Allow tearing"),
                ("async_compute", "Async compute"),
                ("perf_overlay", "Performance overlay"),
            )
        ):
            ctk.CTkCheckBox(checks, text=text, variable=self._var(name)).grid(row=i // 3, column=i % 3, sticky="w", padx=8, pady=4)

        measure = ctk.CTkFrame(tab, fg_color="transparent")
        measure.grid(row=5, column=0, columnspan=3, sticky="w", padx=PAD, pady=(0, 4))
        ctk.CTkCheckBox(measure, text="Profile run (write a timing report)", variable=self._var("profile_run")).pack(side="left", padx=8)
        ctk.CTkCheckBox(measure, text="Detailed", variable=self._var("profile_detail")).pack(side="left", padx=8)
        self.nv_btn = ctk.CTkButton(measure, text="NVIDIA driver setup", width=150, command=self._nvprofile)
        self.nv_btn.pack(side="left", padx=(24, 8))

        limits = ctk.CTkFrame(tab, fg_color="transparent")
        limits.grid(row=6, column=0, columnspan=3, sticky="w", padx=PAD, pady=(4, 0))
        ctk.CTkLabel(limits, text="Memory limits in MB (0 = automatic):").pack(side="left", padx=(8, 10))
        ctk.CTkLabel(limits, text="Texture streaming").pack(side="left")
        ctk.CTkEntry(limits, textvariable=self._var("stream_budget_mb"), width=70).pack(side="left", padx=(6, 14))
        ctk.CTkLabel(limits, text="Card budget").pack(side="left")
        ctk.CTkEntry(limits, textvariable=self._var("card_budget_mb"), width=70).pack(side="left", padx=6)

        buttons = ctk.CTkFrame(tab, fg_color="transparent")
        buttons.grid(row=7, column=0, columnspan=3, sticky="w", padx=PAD, pady=20)
        self.play_btn = ctk.CTkButton(buttons, text="Play", width=140, height=40, command=self._play)
        self.play_btn.pack(side="left", padx=6)
        ctk.CTkLabel(buttons, text="Shader preparation").pack(side="left", padx=(24, 6))
        ctk.CTkOptionMenu(buttons, values=list(PREPARE_MODES), variable=self._var("prepare_mode"), width=110).pack(side="left")
        self.prep_btn = ctk.CTkButton(buttons, text="Prepare shaders", command=self._prepare)
        self.prep_btn.pack(side="left", padx=10)
        self.stop_btn = ctk.CTkButton(buttons, text="Stop", width=70, fg_color="#8a3030", hover_color="#a33c3c", command=self.runner.stop)
        self.stop_btn.pack(side="left")

        self.status = ctk.CTkLabel(tab, text="Ready.", anchor="w", justify="left", wraplength=800)
        self.status.grid(row=8, column=0, columnspan=3, sticky="w", padx=PAD)

    def _build_settings(self, tab) -> None:
        top = ctk.CTkFrame(tab, fg_color="transparent")
        top.pack(fill="x", padx=PAD, pady=(PAD, 0))
        ctk.CTkButton(top, text="Load from file", width=120, command=self._load_settings).pack(side="left")
        ctk.CTkButton(top, text="Save to file", width=120, command=self._save_settings).pack(side="left", padx=8)
        ctk.CTkLabel(top, text="'default' keeps the game's own value.", text_color="gray").pack(side="left", padx=8)

        body = ctk.CTkScrollableFrame(tab)
        body.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        body.grid_columnconfigure(1, weight=1)
        row = 0
        for group, opts in schema.grouped(self.options).items():
            ctk.CTkLabel(body, text=group, font=ctk.CTkFont(size=16, weight="bold")).grid(row=row, column=0, columnspan=2, sticky="w", pady=(14, 4))
            row += 1
            for o in opts:
                if o.at_launch:
                    continue  # resolution lives on the Play tab
                text = o.label + ("  (needs restart)" if o.applies == "restart" else "")
                ctk.CTkLabel(body, text=text, anchor="w").grid(row=row, column=0, sticky="w", padx=(0, 16), pady=2)
                var = tk.StringVar(value="default")
                self.option_vars[o.key] = var
                ctk.CTkOptionMenu(body, values=list(o.values), variable=var, width=170).grid(row=row, column=1, sticky="w", pady=2)
                ctk.CTkLabel(body, text=o.description, anchor="w", justify="left", text_color="gray", wraplength=640).grid(row=row + 1, column=0, columnspan=2, sticky="w", pady=(0, 6))
                row += 2
        self.after(200, self._load_settings, True)

    def _build_runtimes(self, tab) -> None:
        ctk.CTkLabel(tab, text="Optional libraries for upscaling and frame generation.", anchor="w").pack(fill="x", padx=PAD, pady=(PAD, 4))
        self.runtime_box = ctk.CTkTextbox(tab, height=260)
        self.runtime_box.pack(fill="x", padx=PAD, pady=4)
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", padx=PAD, pady=8)
        ctk.CTkButton(row, text="Refresh", width=90, command=self._refresh_runtimes).pack(side="left")
        self.install_btn = ctk.CTkButton(row, text="Install standard set", command=self._install_runtimes)
        self.install_btn.pack(side="left", padx=8)
        ctk.CTkCheckBox(row, text="Use MFG unlocker", variable=self._var("use_mfg_unlocker")).pack(side="left", padx=16)
        self._refresh_runtimes()

    def _build_log(self, tab) -> None:
        self.log = ctk.CTkTextbox(tab, state="disabled", wrap="none")
        self.log.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", padx=PAD, pady=(0, PAD))
        ctk.CTkButton(row, text="Clear", width=80, command=self._clear_log).pack(side="left")

    # ---- actions -------------------------------------------------------

    def _write(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        for b in (self.play_btn, self.prep_btn, self.install_btn, self.nv_btn):
            b.configure(state=state)

    def _run(self, build) -> None:
        if self.runner.running:
            self._after_exit = None
            return
        try:
            config = self._collect()
            cfg.save(config)
            command: Command = build(config)
        except LaunchError as e:
            self._after_exit = None
            self.status.configure(text=str(e))
            messagebox.showerror(APP_NAME, str(e))
            return
        self._write(f"> {command.display()}")
        for note in command.notes:
            self._write(f"  {note}")
        try:
            self.runner.start(command)
        except OSError as e:
            self._after_exit = None
            self.status.configure(text=f"Could not start: {e}")
            return
        self._busy(True)
        self.status.configure(text=f"{command.title} is running. Output is on the Log tab.")

    def _play(self) -> None:
        if self.option_vars:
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

    def _refresh_runtimes(self) -> None:
        engine = self.vars["engine_dir"].get() if "engine_dir" in self.vars else self.config_.engine_dir
        self.runtime_box.configure(state="normal")
        self.runtime_box.delete("1.0", "end")
        for rt, ok in runtimes.status(engine):
            tag = "optional" if rt.optional else ""
            self.runtime_box.insert("end", f"{'[installed]' if ok else '[missing]  '}  {rt.name}  {tag}\n")
        self.runtime_box.configure(state="disabled")

    def _ini_path(self):
        data = self.vars["data_dir"].get() if "data_dir" in self.vars else self.config_.data_dir
        c = cfg.Config(data_dir=data)
        return settings_ini_path(c.effective_data_dir())

    def _load_settings(self, quiet: bool = False) -> None:
        path = self._ini_path()
        try:
            values = settings_ini.read_values(path, self.options)
        except OSError as e:
            if not quiet:
                messagebox.showerror(APP_NAME, str(e))
            return
        for key, v in values.items():
            if key in self.option_vars:
                self.option_vars[key].set(v)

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
        if not quiet:
            self.status.configure(text=f"Saved {len(changed)} change(s) to {path}")

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.lines.get_nowait()
                if kind == "line":
                    self._write(str(payload))
                else:
                    self._write(f"[exited with code {payload}]")
                    self.status.configure(text=f"Finished with code {payload}.")
                    self._busy(False)
                    self._refresh_runtimes()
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
        self.destroy()


def main() -> None:
    App().mainloop()
