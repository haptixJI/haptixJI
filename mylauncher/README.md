# My Launcher 3.0 (the program is called haptixJI)

A Windows launcher for the VODKA engine in this repository. It is written from scratch in Python (customtkinter) and does not reuse the original Tauri launcher's code. The look follows VODKA's dark layout and a green accent.

## Install (Windows)

Open the repository's **Releases** page, download `MyLauncher-Setup.exe` and run it. It installs **haptixJI** (the launcher) together with the VODKA engine into `%LOCALAPPDATA%\Programs\haptixJI`, adds Start menu and desktop shortcuts, and can be removed from Windows Settings. An older "My Launcher" install is moved across. Windows may warn that the program is unsigned: choose *More info*, then *Run anyway*. A portable `MyLauncher-win64.zip` and `SHA256SUMS.txt` are on the same page.

You still need your own game files; pick the game folder on the Play page.

## What it does

- **Play:** graphics in one place: preset, console profile, resolution list, upscaler and mode (with the render size shown), frame generation, FPS cap, and an estimate of video memory use with a "Trim to fit" button. First-time setup buttons: NVIDIA driver profile, runtimes, shader preparation.
- **Settings:** all picture options in `settings.ini` (comments and unknown keys are kept), with search.
- **Runtimes:** which libraries (DLSS, Streamline, FSR, XeSS...) are installed.
- **Advanced:** engine, data and cache folders, memory limits, profile run, extra environment variables.
- **Log:** the engine's output, with warnings and errors coloured.

The core logic (building commands, reading and writing the settings file, the memory estimate) has no UI dependency and is covered by tests in `tests/`.

## Run from source

`pip install -r requirements.txt` then `python run_launcher.py`. Tests: `pytest tests`.

## Keeping your compiled pipelines across updates
Compiled pipelines are saved in `%LOCALAPPDATA%\larp\cache`, outside the install folder, so updating or reinstalling never deletes them. The engine only reuses them if `vodka.exe` is byte-for-byte the same, so this launcher pins the engine version in `mylauncher/ENGINE_TAG` and only moves it on purpose. Changing the install folder or the cache folder also makes the engine start again.

## Updating from inside the launcher
When a newer release is on GitHub, an **Update available** button appears at the top. Pressing it (after you confirm) downloads `MyLauncher-Setup.exe`, checks it against the release's `SHA256SUMS.txt`, closes the launcher and opens the installer. Settings, saved pipelines and game files are kept. Turn the automatic check off on the Advanced page. It needs a release made by the build workflow, which stamps each build with its number.

## Checking whether video memory climbs
The engine writes a "card memory summary" line to its log during every run. The launcher keeps the output of your last Play in `last-run.log` (in its settings folder). On the Advanced page, press **Show memory report** after playing 15 minutes or more: it says how close the card got to its budget, whether use climbs, and which part moves most. It reads the engine's own wording, so a future engine that changes those lines would make it say how few it could read.
