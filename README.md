# Liquid Glass Dashboard

Единый дашборд для Windows на PyQt6 в стиле «Liquid Glass»: безрамочное
полностью прозрачное окно, системное размытие рабочего стола, карточки из
матового тёмного стекла со скруглением 20 px, светлой рамкой-бликом и мягкой
тенью. Готов к сборке в один `.exe` и умеет прописываться в автозапуск.

## Возможности

| Карточка | Что делает |
|---|---|
| Часы и дата | Время ЧЧ:ММ, секунды, день недели и дата; обновление раз в секунду |
| Калькулятор вкладов | Простые проценты: за год, месяц (`/12`) и день (`/365`) |
| Система | CPU и RAM с тонкими прогресс-барами и цветовой индикацией |
| Температура CPU | `psutil` → WMI `MSAcpi_ThermalZoneTemperature` → OpenHardwareMonitor |
| Быстрый запуск | Браузер, Проводник, Блокнот, Калькулятор, Терминал |

В шапке — переключатель «Автозапуск», кнопки «—» и «×».

## Установка и запуск

```bash
python -m pip install -r requirements.txt
python main.py
```

Требуется Python 3.10+ и Windows 10/11. На Linux приложение тоже запускается:
системного акрила там нет, но карточки остаются полупрозрачными и читаемыми.

## Управление

- Перетаскивание окна — за верхнюю панель (ЛКМ).
- `×` — закрыть, `—` — свернуть, `Esc` — закрыть.
- `Enter` в поле калькулятора запускает расчёт.
- Переключатель «Автозапуск» — добавить/удалить приложение из автозапуска.

## Стекло и прозрачность

- Окно: `FramelessWindowHint` + `WA_TranslucentBackground`, фон **не заливается**
  цветом (`MainDashboard.paintEvent` пустой).
- Карточки: `rgba(25, 25, 25, 0.65)`, `border: 1px solid rgba(255,255,255,0.1)`,
  `border-radius: 20px`, тень `QGraphicsDropShadowEffect` (blur 20 px, offset 0,0).
- Поверх фона карточки рисуется полупрозрачный градиент-блик (верх светлее) —
  имитация объёмного стекла без сторонних библиотек.
- Настоящее размытие рабочего стола: акрил через `SetWindowCompositionAttribute`
  (Windows 10 и 11), на Windows 11 углы скругляет DWM, на Windows 10 — маска.
  `QGraphicsBlurEffect` для этого не подходит: он размывает содержимое самого
  виджета, а не то, что находится за окном.
- Нужен включённый параметр Windows «Эффекты прозрачности».

## Автозапуск

Запись создаётся в ветке текущего пользователя:

```text
HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run
значение: LiquidGlassWidget
```

Команда автозапуска: путь к собранному `.exe`, а при запуске из исходников —
`pythonw.exe main.py` (без консольного окна). Управление:

- переключатель «Автозапуск» в шапке;
- `python main.py --install-autostart`;
- `python main.py --remove-autostart`.

Отключить вручную можно в «Диспетчере задач → Автозагрузка» или удалив
значение `LiquidGlassWidget` в указанной ветке реестра. Права администратора
не требуются: ветка `HKCU` принадлежит пользователю.

## Сборка в .exe

Двойной клик по `build.bat` (или в консоли):

```bat
build.bat
```

Скрипт ставит зависимости и PyInstaller, затем выполняет:

```bat
pyinstaller --noconsole --onefile --name="LiquidGlassWidget" ^
  --icon "assets\app.ico" --add-data "assets;assets" ^
  --hidden-import wmi --hidden-import pythoncom --hidden-import win32com.client ^
  main.py
```

Результат — `dist\LiquidGlassWidget.exe`. Иконка и прочие файлы из `assets`
упаковываются внутрь `.exe` и читаются через `resource_path()` с учётом
`sys._MEIPASS` (см. `main.py`), поэтому приложение работает из любой папки.

После сборки автозапуск можно включить так:

```bat
dist\LiquidGlassWidget.exe --install-autostart
```

## Структура

```text
main.py          # окно, карточки, автозапуск, ресурсы
requirements.txt # PyQt6, psutil, wmi, pywin32
build.bat        # сборка одного .exe через PyInstaller
assets/app.ico   # иконка окна, панели задач и .exe
README.md
AGENTS.md
```

Классы в `main.py`: `GlassCard`, `ClockWidget`, `FinanceWidget`,
`SystemWidget`, `TempWidget`, `LauncherWidget`, `ToggleSwitch`, `TitleBar`,
`MainDashboard`. Обновление данных — только через `QTimer` (1000 мс для часов
и системы, 2000 мс для температуры в фоновом потоке).

## Температура

`MSAcpi_ThermalZoneTemperature` отдаёт десятые доли Кельвина, поэтому значение
переводится как `t / 10 - 273.15`. WMI часто требует прав администратора; если
датчик недоступен, показывается `N/A` и подсказка. Опрос идёт в отдельном
потоке (`TemperatureWorker`), соединение кэшируется, при недоступности —
пауза 60 с, чтобы не грузить COM каждые 2 секунды.
