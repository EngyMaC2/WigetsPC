# AGENTS.md

## Project

Liquid Glass Dashboard — single-file PyQt6 desktop dashboard (`main.py`) for
Windows, packaged with PyInstaller (`build.bat`), with optional registry
autostart. Assets live in `assets/` (app icon).

## Setup

```bash
python -m pip install -r requirements.txt
```

Linux dev sandbox additionally needs Qt runtime libraries:

```bash
sudo apt-get install -y libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 libxcb-cursor0
```

## Run / verify

```bash
python main.py                            # normal run
QT_QPA_PLATFORM=offscreen python main.py  # headless smoke test
```

Headless rendering checks: create `MainDashboard`, `show()`, process events,
then `widget.grab().save("/tmp/dashboard.png")`. The window background is fully
transparent (corner alpha = 0), so composite the grab over a synthetic wallpaper
before judging contrast.

## Build

`build.bat` runs PyInstaller: `--noconsole --onefile --name LiquidGlassWidget
--icon assets/app.ico --add-data "assets;assets"` plus hidden imports
`wmi`, `pythoncom`, `win32com.client`. Load bundled files through
`resource_path()` (uses `sys._MEIPASS`).

## Autostart

`winreg` (stdlib) writes `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`,
value `LiquidGlassWidget`. API: `is_startup_enabled`, `add_to_startup`,
`remove_from_startup`, `set_startup_enabled`. CLI flags:
`--install-autostart` / `--remove-autostart`. `TitleBar` binds `ToggleSwitch`
to the registry. On non-Windows `winreg is None`, toggle is disabled and all
functions return `False`.

## Notes

- Windows-only features are guarded: `enable_native_blur()` (acrylic on Win10/11,
  DWM rounded corners on Win11, window mask on Win10) and WMI temperature readers.
- Temperature polling runs in `TemperatureWorker` (QThread). Always stop it via
  `TempWidget.stop()`; `closeEvent` and `app.aboutToQuit` already do this.
- Qt stylesheet supports `letter-spacing` in Qt6 (verified).
- Layout minimum is tied to card `minimumSizeHint()`: finance card needs ~332 px
  of height, launcher row ~328 px of width. Window minimum is 1120x780.
- Keep UI updates on QTimer; never block the GUI thread with WMI or sleeps.
- Style values are fixed by the spec: card `rgba(25, 25, 25, 0.65)`, border
  `rgba(255,255,255,0.1)`, radius 20 px, shadow blur 20 px offset 0,0.
