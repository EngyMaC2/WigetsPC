# AGENTS.md

## Project

Liquid Glass Dashboard — single-file PyQt6 desktop dashboard (`main.py`) for Windows.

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
python main.py                          # normal run
QT_QPA_PLATFORM=offscreen python main.py  # headless smoke test (no display needed)
```

Headless rendering checks: create `MainDashboard`, call `show()`, process events,
then `widget.grab().save("/tmp/dashboard.png")` to inspect the layout.

## Notes

- Windows-only features are guarded: `enable_native_blur()` (DWM acrylic on Win11,
  `SetWindowCompositionAttribute` on Win10) and WMI temperature readers. On Linux
  the app falls back to a painted gradient and `psutil.sensors_temperatures`.
- Temperature polling runs in `TemperatureWorker` (QThread). Always stop it via
  `TempWidget.stop()`; `closeEvent` and `app.aboutToQuit` already do this.
- Qt stylesheet supports `letter-spacing` in Qt6 (verified), so titles/clock spacing
  lives in `APP_QSS`.
- Layout minimum is tied to card `minimumSizeHint()`: finance card needs ~332 px of
  height, launcher row ~328 px of width. Window minimum is 1120x780.
- Keep UI updates on QTimer; never block the GUI thread with WMI or sleeps.
