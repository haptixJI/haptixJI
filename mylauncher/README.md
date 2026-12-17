## Install (Windows)

Open the repository's **Releases** page, download `MyLauncher-Setup.exe` and run it. It installs the launcher together with the VODKA engine into `%LOCALAPPDATA%\Programs\MyLauncher`, adds Start menu and desktop shortcuts, and can be removed from Windows Settings. Windows may warn that the program is unsigned: choose *More info*, then *Run anyway*. A portable `MyLauncher-win64.zip` and `SHA256SUMS.txt` are on the same page.

You still need your own game files; pick the game folder on the Play tab.

# My Launcher

A small Windows launcher for the VODKA engine in this repository. It is written from scratch in Python (customtkinter) and does not reuse the original Tauri launcher's code.

It can: pick the game and engine folders, start the game with a console preset and resolution, run shader preparation (fast / balanced / full), edit the 41 picture options in `settings.ini` (keeping comments and unknown keys), show which runtimes (DLSS, Streamline, FSR, XeSS...) are installed and download them with the engine's own script, and show the engine's output.

## Run from source
```
pip install -r requirements.txt
python run_launcher.py
```
## Get the .exe
Push to GitHub; the **Build launcher** workflow (Actions tab) runs the tests and uploads `MyLauncher-windows`.

## Test
`python -m pytest tests` (the core logic has no UI dependency).

## Make it yours
The name lives in `mylauncher/branding.py`.

Not yet tested on a real Windows + NVIDIA machine. The engine itself is GPL-3.0-or-later (see the repository `LICENSE` and `NOTICE.md`); no separate license has been chosen for this launcher folder yet.
