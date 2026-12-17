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
from .paths import GAME_EXE, settings_ini_path
from .status import checks as check_status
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
        self._refresh_job = None
        self._after_exit = None  # called with the exit code once, then cleared
        self.vars: dict[str, tk.Variable] = {}
        self.option_vars: dict[str, tk.StringVar] = {}

        self.tabs = ctk.CTkTabview(self)
        self.tabs.pack(fill="both", expand=True, padx=PAD, pady=PAD)
        for name in ("Play", "Settings", "Runtimes", "Advanced", "Log"):
            self.tabs.add(name)
        self._build_play(self.tabs.tab("Play"))
        self._build_advanced(self.tabs.tab("Advanced"))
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
        if hasattr(self, "extra_env_box"):
            self.config_.extra_env = self.extra_env_box.get("1.0", "end").strip()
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

        # What is ready and what is not.
        self.check_box = ctk.CTkFrame(tab)
        self.check_box.grid(row=0, column=0, columnspan=3, sticky="ew", padx=PAD, pady=(PAD, 8))
        self.check_labels: list[ctk.CTkLabel] = []
        for _ in range(3):
            label = ctk.CTkLabel(self.check_box, text="", anchor="w", justify="left", wraplength=780)
            label.pack(fill="x", padx=12, pady=3)
            self.check_labels.append(label)

        ctk.CTkLabel(tab, text="Game folder", anchor="w").grid(row=1, column=0, sticky="w", padx=PAD, pady=6)
        ctk.CTkEntry(tab, textvariable=self._var("game_dir")).grid(row=1, column=1, sticky="ew", pady=6)
        ctk.CTkButton(tab, text="Browse", width=80, command=self._pick_game).grid(row=1, column=2, padx=PAD, pady=6)

        ctk.CTkLabel(tab, text="Console preset", anchor="w").grid(row=2, column=0, sticky="w", padx=PAD, pady=6)
        ctk.CTkOptionMenu(tab, values=list(CONSOLES), variable=self._var("console")).grid(row=2, column=1, sticky="w", pady=6)

        ctk.CTkLabel(tab, text="Resolution", anchor="w").grid(row=3, column=0, sticky="w", padx=PAD, pady=6)
        res = schema.by_key(self.options).get("resolution")
        values = list(res.values) if res else ["default"]
        current = self.config_.resolution if self.config_.resolution in values else "default"
        self._var("resolution").set(current)
        ctk.CTkOptionMenu(tab, values=values, variable=self.vars["resolution"]).grid(row=3, column=1, sticky="w", pady=6)

        checks = ctk.CTkFrame(tab, fg_color="transparent")
        checks.grid(row=4, column=0, columnspan=3, sticky="w", padx=PAD, pady=4)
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

        play_row = ctk.CTkFrame(tab, fg_color="transparent")
        play_row.grid(row=5, column=0, columnspan=3, sticky="w", padx=PAD, pady=(12, 4))
        self.play_btn = ctk.CTkButton(play_row, text="Play", width=180, height=46, font=ctk.CTkFont(size=16, weight="bold"), command=self._play)
        self.play_btn.pack(side="left", padx=6)
        self.stop_btn = ctk.CTkButton(play_row, text="Stop", width=80, height=46, fg_color="#8a3030", hover_color="#a33c3c", command=self.runner.stop)
        self.stop_btn.pack(side="left", padx=6)

        ctk.CTkLabel(tab, text="First-time setup, in this order", anchor="w", font=ctk.CTkFont(size=13, weight="bold")).grid(row=6, column=0, columnspan=3, sticky="w", padx=PAD, pady=(14, 2))
        setup = ctk.CTkFrame(tab, fg_color="transparent")
        setup.grid(row=7, column=0, columnspan=3, sticky="w", padx=PAD, pady=2)
        self.nv_btn = ctk.CTkButton(setup, text="1. NVIDIA driver setup", width=170, command=self._nvprofile)
        self.nv_btn.pack(side="left", padx=6)
        self.install_btn = ctk.CTkButton(setup, text="2. Install runtimes", width=150, command=self._install_runtimes)
        self.install_btn.pack(side="left", padx=6)
        self.prep_btn = ctk.CTkButton(setup, text="3. Prepare shaders", width=150, command=self._prepare)
        self.prep_btn.pack(side="left", padx=6)
        ctk.CTkOptionMenu(setup, values=list(PREPARE_MODES), variable=self._var("prepare_mode"), width=100).pack(side="left", padx=6)
        ctk.CTkLabel(tab, text="Shader preparation takes a long time the first time. 'full' avoids stutter later.", text_color="gray", anchor="w").grid(row=8, column=0, columnspan=3, sticky="w", padx=PAD + 6)

        self.status = ctk.CTkLabel(tab, text="Ready.", anchor="w", justify="left", wraplength=800)
        self.status.grid(row=9, column=0, columnspan=3, sticky="w", padx=PAD, pady=(12, 0))

        self.vars["game_dir"].trace_add("write", lambda *_: self._soon_refresh_checks())
        self._refresh_checks()

    def _build_advanced(self, tab) -> None:
        tab.grid_columnconfigure(1, weight=1)
        self._folder_row(tab, "Engine folder", "engine_dir", 0)
        ctk.CTkLabel(tab, text="The folder with vodka.exe. An installed launcher fills this in by itself.", text_color="gray", anchor="w").grid(row=1, column=0, columnspan=3, sticky="w", padx=PAD)

        ctk.CTkLabel(tab, text="Memory limits in MB (0 = automatic)", anchor="w", font=ctk.CTkFont(size=13, weight="bold")).grid(row=2, column=0, columnspan=3, sticky="w", padx=PAD, pady=(18, 4))
        limits = ctk.CTkFrame(tab, fg_color="transparent")
        limits.grid(row=3, column=0, columnspan=3, sticky="w", padx=PAD)
        ctk.CTkLabel(limits, text="Texture streaming").pack(side="left")
        ctk.CTkEntry(limits, textvariable=self._var("stream_budget_mb"), width=80).pack(side="left", padx=(6, 18))
        ctk.CTkLabel(limits, text="Card budget").pack(side="left")
        ctk.CTkEntry(limits, textvariable=self._var("card_budget_mb"), width=80).pack(side="left", padx=6)
        ctk.CTkLabel(tab, text="Lower streaming (for example 3000) if you run out of video memory. Far textures thin first.", text_color="gray", anchor="w").grid(row=4, column=0, columnspan=3, sticky="w", padx=PAD, pady=(2, 0))

        ctk.CTkLabel(tab, text="Measuring", anchor="w", font=ctk.CTkFont(size=13, weight="bold")).grid(row=5, column=0, columnspan=3, sticky="w", padx=PAD, pady=(18, 4))
        measure = ctk.CTkFrame(tab, fg_color="transparent")
        measure.grid(row=6, column=0, columnspan=3, sticky="w", padx=PAD)
        ctk.CTkCheckBox(measure, text="Profile run (write a timing report)", variable=self._var("profile_run")).pack(side="left", padx=(0, 16))
        ctk.CTkCheckBox(measure, text="Detailed", variable=self._var("profile_detail")).pack(side="left")
        ctk.CTkLabel(tab, text="After a run, the report is profile-log.txt in the engine's data folder.", text_color="gray", anchor="w").grid(row=7, column=0, columnspan=3, sticky="w", padx=PAD, pady=(2, 0))

        ctk.CTkLabel(tab, text="Extra environment variables (one KEY=VALUE per line)", anchor="w", font=ctk.CTkFont(size=13, weight="bold")).grid(row=8, column=0, columnspan=3, sticky="w", padx=PAD, pady=(18, 4))
        self.extra_env_box = ctk.CTkTextbox(tab, height=90)
        self.extra_env_box.grid(row=9, column=0, columnspan=3, sticky="ew", padx=PAD)
        self.extra_env_box.insert("1.0", self.config_.extra_env)
        ctk.CTkLabel(tab, text="Extra game arguments", anchor="w", font=ctk.CTkFont(size=13, weight="bold")).grid(row=10, column=0, columnspan=3, sticky="w", padx=PAD, pady=(14, 4))
        ctk.CTkEntry(tab, textvariable=self._var("extra_args")).grid(row=11, column=0, columnspan=3, sticky="ew", padx=PAD)
        self.vars["engine_dir"].trace_add("write", lambda *_: self._soon_refresh_checks())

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

    def _soon_refresh_checks(self) -> None:
        if self._refresh_job is not None:
            self.after_cancel(self._refresh_job)
        self._refresh_job = self.after(400, self._refresh_checks)

    def _refresh_checks(self) -> None:
        self._refresh_job = None
        probe = cfg.Config(
            game_dir=self.vars["game_dir"].get() if "game_dir" in self.vars else self.config_.game_dir,
            engine_dir=self.vars["engine_dir"].get() if "engine_dir" in self.vars else self.config_.engine_dir,
        )
        shown = check_status(probe)
        for label, check in zip(self.check_labels, shown):
            label.configure(text=("\u2714  " if check.ok else "\u2718  ") + check.text, text_color="#6fcf97" if check.ok else "#eb8f8f")
        for label in self.check_labels[len(shown):]:
            label.configure(text="")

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
        self.install_btn2 = ctk.CTkButton(row, text="Install standard set", command=self._install_runtimes)
        self.install_btn2.pack(side="left", padx=8)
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
        for b in (self.play_btn, self.prep_btn, self.install_btn, self.install_btn2, self.nv_btn):
            b.configure(state=state)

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
                self._write(note)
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
        self.destroy()


def main() -> None:
    App().mainloop()
