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

`build.bat` runs PyInstaller: `--noconsole --onefile --name LiquidWidgets
--icon assets/app.ico --add-data "assets;assets"` plus hidden imports
`wmi`, `pythoncom`, `win32com.client`. Load bundled files through
`resource_path()` (uses `sys._MEIPASS`).

## Autostart

`winreg` (stdlib) writes `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`,
value `LiquidWidgets` (`APP_NAME`). API: `is_startup_enabled`, `add_to_startup`,
`remove_from_startup`, `set_startup_enabled`. CLI flags:
`--install-autostart` / `--remove-autostart`. The gear menu's
`GlassCheckBox` in `SettingsPopup` binds to the registry; `MainDashboard`
reverts the checkbox if the write fails. On non-Windows `winreg is None`, the
checkbox is disabled and all functions return `False`.

## Notes

- Windows-only features are guarded: `enable_native_blur()` (acrylic via
  `SetWindowCompositionAttribute`; Windows 11 Mica/Acrylic backdrop via
  `DwmSetWindowAttribute`; DWM rounded corners on Win11, window mask on Win10)
  and WMI temperature readers.
- `GlassCard` paints its own background/border (QSS cannot animate rgba) and
  animates `hoverProgress` for 200 ms: card color 25,25,25,0.65 → 40,40,40,0.8
  and shadow blur 20 → 36. Enter/Leave of child widgets are filtered so hover
  does not flicker. Do not add a `QFrame#card` background rule to `APP_QSS`.
- `SettingsPopup` paints its own rounded background: QSS backgrounds on a
  top-level `WA_TranslucentBackground` popup do not reliably render.
- `WindowDeactivate` is ignored in `MainDashboard.event()` on purpose; the
  dashboard must stay open when it loses focus or the user clicks transparent
  space.
- `set_always_on_top()` toggles `WindowStaysOnTopHint` and resets
  `_blur_applied`/`_blur_hwnd`, because Qt recreates the native window.
- Launcher has four buttons; `IconButton` animates a blue glow
  (`QGraphicsDropShadowEffect`) on hover. `AnimatedButton` draws its own
  background and animates press/hover.
- Temperature polling runs in `TemperatureWorker` (QThread). Always stop it via
  `TempWidget.stop()`; `closeEvent` and `app.aboutToQuit` already do this.
- Qt stylesheet supports `letter-spacing` in Qt6 (verified).
- Layout is adaptive: `MainDashboard._layout_mode()` switches between the wide
  3×2 grid (width ≥ 980 and landscape) and a stacked single column. Cards live
  in a transparent `QScrollArea`, so small windows scroll instead of clipping.
  Window minimum is 520×420 on purpose; do not raise it back to 1120×780.
- Scaling: `scaled_stylesheet(scale)` rewrites every `px` in `APP_QSS`
  (fonts, paddings, radii) for the 0.72–1.35 range. Widgets sized in code
  (`TitleBar`, `HeaderButton`, `IconButton`, `AnimatedButton`, `MetricBar`,
  card padding/shadow) expose `apply_scale()`. Clock font is
  `min(width*0.09, height*0.13)`, clamped to 30–160 px, computed from the window
  (never from the card) to avoid layout feedback loops.
- `resizeEvent` only starts a 60 ms single-shot timer; the actual relayout runs
  in `_apply_responsive()`. Keep it that way to avoid restyling on every pixel.
- Stretch factors are equal per row/column (`setRowStretch` / `setColumnStretch`,
  the QGridLayout equivalent of `setStretchFactor`) and are reset on rebuild.
- Keep UI updates on QTimer; never block the GUI thread with WMI or sleeps.
- Style values are fixed by the spec: card `rgba(25, 25, 25, 0.65)` (hover
  `rgba(40, 40, 40, 0.8)`), border `rgba(255,255,255,0.1)`, radius 20 px,
  shadow blur 20 px (hover 36 px), offset 0,0.
