# AGENTS.md

## Project

Liquid Glass Dashboard — PyQt6 desktop app for Windows. It is no longer one
dashboard window: each widget is an independent frameless top-level window,
and `ControlCenter` is the main menu/tray controller. `main.py` contains the
shared UI classes and `widgets/` contains one plugin module per widget.

## Setup

```bash
python -m pip install -r requirements.txt
```

Linux dev sandbox may need Qt runtime libraries:

```bash
sudo apt-get install -y libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1 libxcb-cursor0
```

## Run / verify

```bash
python main.py
QT_QPA_PLATFORM=offscreen python main.py
```

For headless checks, create `QApplication`, `PluginManager`, `WidgetManager`,
then `ControlCenter(manager)` and `restore_open_widgets()`. Call `show()` and
process events. `widget.grab()` composites a transparent top-level onto white
offscreen, so judge dark-glass contrast only after checking the grab; on a real
desktop the transparent margin shows the wallpaper/acrylic.

Useful checks:

- `ruff check main.py widgets`
- `python -m py_compile main.py widgets/*.py`
- clear `QSettings("LiquidGlass", "Dashboard")` before deterministic tests.
- `timeout 4 python main.py` should exit 124 (event loop), with no traceback.

## Themes and hover styles

`Theme` is a frozen dataclass in `main.py` with both material and animation
fields:

- `style`: `frost`, `crystal`, `smoke`, `ripple`, `pearl` — controls the
  painted glass gradient and highlights.
- `hover_effect`: `sheen`, `glint`, `glow`, `ripple`, `wave` — controls the
  hover animation.
- `hover_duration`: per-theme animation length in ms.

`GlassCard._paint_surface()` draws the material, and
`GlassCard._paint_hover_effect()` dispatches on `hover_effect`. Cursor position
is tracked through the child event filter for `glow`/`ripple`, so those effects
follow the pointer. When adding a theme, update all `Theme` fields and the
README style table.

## Architecture

- `GlassCard(QFrame)` paints glass, border and top sheen; it owns `CardHeader`
  and `body` layout. `QGraphicsDropShadowEffect` is the soft shadow.
- `CardHeader` drags the top-level window (`startSystemMove`, with manual
  fallback), pins it and closes/hides it. `HeaderButton` draws vector glyphs.
- `WidgetWindow(QWidget)` wraps one plugin card in a transparent 18 px margin,
  owns eight `ResizeHandle`s, persists geometry/pin state and re-applies blur.
  It uses `FramelessWindowHint | Tool | NoDropShadowWindowHint`; the native
  window shadow would otherwise look like a rectangular back window.
- `PluginManager` imports every non-underscore `.py` in `widgets/`. A plugin
  exposes `WIDGET_ID`, `WIDGET_NAME`, `DEFAULT_SIZE`, `MIN_SIZE`, and
  `create_widget(parent=None)`. Plugins import shared classes from
  `liquid_api` (an alias for the running `main` module).
- `WidgetManager` owns plugin registry, open windows, `QSettings`, themes,
  tray, hide/show/quit and reload. `ControlCenter` is the glass menu with
  checkboxes, theme combo, autostart, New/Refresh/Folder/Tray/Quit. At startup
  it stays hidden when a tray is available and opens from the tray icon, so it
  is not a permanent background window.
- `MainDashboard`, `TitleBar` and `SettingsPopup` remain as legacy code for
  compatibility; the running app uses `ControlCenter` and `WidgetWindow`.
- Do not reintroduce `QScrollArea` in the widget path. If a card is too small,
  the user resizes it; content scales down to the plugin `MIN_SIZE`. Minimums
  follow content hints (clock 240×160, finance 270×300, launcher 260×120,
  system 180×170, temperature 230×110).

## Windows specifics

- Native DWM blur is **off by default** (`NATIVE_BLUR_ENABLED`): on some
  Windows builds it paints the transparent top-level black. Opt in with
  `LIQUID_GLASS_BLUR=1`. `enable_native_blur()` still contains the accent/Mica
  code for that path. Every top-level paints via `clear_window_background()`
  (`CompositionMode_Source` + transparent fill), so the area around cards is
  truly transparent even if Qt leaves an opaque buffer.
- WMI temperature: `MSAcpi_ThermalZoneTemperature` is tenths of Kelvin, so
  `t / 10 - 273.15`; fallback is `psutil` sensors and OpenHardwareMonitor, then
  `N/A`. Poll in `TemperatureWorker`, never on the GUI thread.
- Autostart writes `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`,
  value `LiquidWidgets`; CLI flags `--install-autostart` /
  `--remove-autostart`; ControlCenter checkbox uses the same API.
- Tray: `QSystemTrayIcon`; app uses `setQuitOnLastWindowClosed(False)`. Closing
  a widget hides/removes it; closing the menu hides to tray. If tray is
  unavailable, closing the menu quits.

## Style / behavior

- Window flags: `FramelessWindowHint | Tool`, plus `WindowStaysOnTopHint` when
  pinned. `WA_TranslucentBackground` and `WA_NoSystemBackground` are required.
- Card glass alpha ≈ 0.67 (hover ≈ 0.8), radius 20 px, 1 px white border and
  a subtle top sheen. Keep enough opacity for white text over bright wallpaper.
- `hoverProgress` animation is 200 ms; child Enter/Leave events are filtered to
  avoid flicker.
- `ClockWidget` has two pages in one card: the clock page is a `ClickableFrame`
  and opens a month grid; the calendar page has prev/next month, today
  highlight, selected day and a `Часы` button to return. Rebuild the grid with
  `setParent(None)` before `deleteLater()`, otherwise old day buttons remain
  visible until the next event-loop pass.
- All periodic UI updates use `QTimer` (1 s clock/system, 2 s temperature
  worker). The only capture loop is `webclip`'s `_CaptureWorker` QThread; it
  sleeps 30 ms between frames and never blocks the GUI thread.
- Currency has two pages: rates and converter (`⇄`). Converter rates are CBR
  RUB-per-unit values including `RUB=1`; default direction is RUB → KZT.
- Every widget that owns a QThread must expose `stop()` and wait for it:
  `WidgetWindow.closeEvent` calls `card.stop()` before `deleteLater()`. Career
  cancels its executor with `wait(timeout=...)`; loans uses `TextFetcher`
  instead of a QThread. If a stop wait times out (microphone, WMI, capture),
  the worker is detached from the window and kept in a module-level orphan set
  until `finished` — never destroy a running QThread with its parent.
- Live-data widgets keep a `QSettings` cache and show the last successful data
  when a source fails. Sources: `cbr-xml-daily.ru` JSON + official CBR XML
  (`cp1251`) for currency, `cbr.ru/hd_base/KeyRate/` for the key rate, CBR XLSX
  for loan rates, Yandex Realty JSON-LD/offers with Etagi/Росриэлт fallback for
  real estate, and `opendata.trudvsem.ru` for the profession ranking. Do not
  replace them with demo arrays; the user explicitly rejected static data.
- `webclip` is Windows-only: it lists top-level windows, captures the selected
  one with `PrintWindow(PW_RENDERFULLCONTENT)` via `pywin32`, and stores a crop
  in `QSettings`. Tracking runs in `_CaptureWorker` (QThread) continuously at
  ~30 fps; never put the capture loop on the GUI thread. Keep the last
  successful frame because Windows often returns black for a minimized window;
  the UI labels that state. Selection is done on a captured image, not with a
  screen overlay.
- Notes auto-installs `SpeechRecognition` + `sounddevice` + `numpy` in
  `_SpeechWorker` on the first microphone click; keep this off the GUI thread.
  PyAudio is intentionally not used (no Python 3.14 wheels): capture via
  `sounddevice.InputStream`, VAD by RMS, then pass `sr.AudioData` to
  `recognize_google`. Preserve the old 6 s wait / 20 s phrase / 0.8 s pause.
- Geometry, pin and open-widget list persist via `QSettings`; `ControlCenter`
  saves control geometry/pin too.

## Build

`build.bat` runs PyInstaller with `--onefile --noconsole`, bundles `assets` and
`widgets`, and adds hidden imports `wmi`, `pythoncom`, `win32com.client`,
`win32gui`, `win32ui`, `win32process`, `openpyxl`, `speech_recognition`,
`sounddevice`, `numpy`.
`widgets_directory()` prefers an external `widgets/` folder next to the `.exe`
when present, otherwise the bundled `sys._MEIPASS/widgets`.
