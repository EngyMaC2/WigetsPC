# Liquid Glass Dashboard

Набор независимых виджетов для Windows на PyQt6 в стиле «Liquid Glass»:
полностью прозрачный фон, системное размытие рабочего стола (Acrylic/Mica),
карточки из матового тёмного стекла со скруглением 20 px, светлой рамкой и
мягкой тенью. Каждый виджет — отдельное безрамочное окно: его можно двигать,
закреплять поверх других окон, растягивать за любой край или угол и скрывать.

## Виджеты

| Виджет | Что делает |
|---|---|
| Часы и дата | Время ЧЧ:ММ, секунды, день недели и дата; обновление раз в секунду |
| Калькулятор вкладов | Простые проценты: за год, месяц (`/12`) и день (`/365`) |
| Система | CPU и RAM с тонкими прогресс-барами и цветовой индикацией |
| Температура CPU | `psutil` → WMI `MSAcpi_ThermalZoneTemperature` → OpenHardwareMonitor |
| Быстрый запуск | Круглые кнопки: Браузер, Проводник, Блокнот, Калькулятор |

Список виджетов читается из папки `widgets/`. Каждый `.py` — отдельный
плагин; новый файл появляется в меню после кнопки «Обновить» или перезапуска.

## Установка и запуск

```bash
python -m pip install -r requirements.txt
python main.py
```

Требуется Python 3.10+ и Windows 10/11. На Linux приложение тоже запускается:
системного акрила там нет, но карточки остаются полупрозрачными.

## Главное меню

Меню — такая же стеклянная карточка, но с расширенным содержимым:

- список виджетов с галочками: включить/выключить;
- выбор темы оформления (`graphite`, `ocean`, `mint`, `aurora`);
- «Показать все», «Скрыть все»;
- «Обновить» — перечитать папку `widgets/`;
- «Новый» — создать файл-заготовку нового виджета из `_template.py`;
- «Папка» — открыть папку плагинов в Проводнике;
- «В трей» — скрыть меню и виджеты в системный трей;
- «Выход» — закрыть приложение.

Крестик в шапке меню скрывает его в трей. Двойной клик по значку в трее
возвращает меню.

## Управление виджетом

- Перетаскивание — за шапку карточки (ЛКМ).
- Кнопка-булавка в шапке — закрепить/открепить поверх остальных окон.
- Крестик — скрыть виджет (он убирается из списка открытых).
- Изменение размера — за любой край или угол; по периметру лежат прозрачные
  Qt-хэндлы (`ResizeHandle`), курсор меняется на resize-стрелки.
- `Esc` — скрыть виджет.
- `Enter` в поле калькулятора запускает расчёт.
- Позиция, размер и закрепление каждого виджета сохраняются в `QSettings`.

## Плагины

Скопируйте `widgets/_template.py` в новый файл, например `widgets/notes.py`,
и поменяйте метаданные:

```python
WIDGET_ID = "notes"
WIDGET_NAME = "Заметки"
DEFAULT_SIZE = (360, 220)
MIN_SIZE = (300, 180)

def create_widget(parent=None):
    return NotesWidget(parent)
```

Виджет наследуется от `liquid_api.GlassCard`; контент добавляется в
`self.body`. Для периодических обновлений используйте `QTimer` с интервалом
1000 мс, а тяжёлые операции — в `QThread`. Подробнее — `widgets/README.md`.

## Стиль и прозрачность

- Каждое окно: `FramelessWindowHint | Tool` (+ `WindowStaysOnTopHint`, если
  закреплено), `WA_TranslucentBackground`, `WA_NoSystemBackground`.
- `GlassCard.paintEvent` рисует фон, рамку и верхний градиент-блик. Альфа
  карточки ≈ 0.67, поэтому сквозь неё виден рабочий стол.
- Настоящее размытие делает DWM: Acrylic через
  `SetWindowCompositionAttribute` с лёгким затемнением, затем Mica/Acrylic
  Windows 11 через `DwmSetWindowAttribute`. На Windows 10 окно скругляется
  маской.
- `QGraphicsDropShadowEffect` даёт мягкую тень; прозрачный отступ 18 px вокруг
  карточки не даёт тени обрезаться.
- Нужен включённый параметр Windows «Эффекты прозрачности».

## Автозапуск

Запись создаётся в ветке текущего пользователя:

```text
HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run
значение: LiquidWidgets
```

Управление:

- `python main.py --install-autostart`;
- `python main.py --remove-autostart`;
- галочка «Автозапуск при входе» в главном меню.

## Сборка в .exe

Двойной клик по `build.bat` (или в консоли):

```bat
build.bat
```

Скрипт ставит зависимости и PyInstaller, затем выполняет:

```bat
pyinstaller --noconsole --onefile --name="LiquidWidgets" ^
  --icon "assets\app.ico" ^
  --add-data "assets;assets" ^
  --add-data "widgets;widgets" ^
  --hidden-import wmi --hidden-import pythoncom --hidden-import win32com.client ^
  main.py
```

Результат — `dist\LiquidWidgets.exe`. Папка `widgets/` упаковывается внутрь
`.exe`; при необходимости свои плагины можно положить рядом с `.exe` и
перечитать через меню.

## Структура

```text
main.py          # окна, менеджер виджетов, темы, трей, автозапуск
widgets/         # плагины: clock, finance, system, temperature, launcher
widgets/_template.py  # шаблон нового виджета
requirements.txt # PyQt6, psutil, wmi, pywin32
build.bat        # сборка одного .exe через PyInstaller
assets/app.ico   # иконка окна, панели задач и .exe
```

Основные классы: `GlassCard`, `CardHeader`, `WidgetWindow`, `WidgetManager`,
`PluginManager`, `ControlCenter`, `ResizeHandle`, `HeaderButton`,
`AnimatedButton`, `MetricBar`, `IconButton`, `ClockWidget`, `FinanceWidget`,
`SystemWidget`, `TempWidget`, `LauncherWidget`. Обновление данных — только
через `QTimer` (1000 мс для часов и системы, 2000 мс для температуры в
фоновом потоке).

## Температура

`MSAcpi_ThermalZoneTemperature` отдаёт десятые доли Кельвина, поэтому значение
переводится как `t / 10 - 273.15`. WMI часто требует прав администратора; если
датчик недоступен, показывается `N/A` и подсказка. Опрос идёт в отдельном
потоке (`TemperatureWorker`), соединение кэшируется, при недоступности —
пауза 60 с, чтобы не грузить COM каждые 2 секунды.
