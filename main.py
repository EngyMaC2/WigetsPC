#!/usr/bin/env python3
"""Liquid Glass Dashboard — единый дашборд для Windows на PyQt6.

Стиль "Liquid Glass": безрамочное окно с прозрачным фоном, системное размытие
(Acrylic/Mica через ctypes/DWM) и карточки из матового тёмного стекла со
скруглёнными углами, мягкими тенями и светлой рамкой-бликом. Карточки и
кнопки плавно анимируют наведение, кнопка расчёта — нажатие.

Интерфейс адаптивный: широкая сетка 3×2 перестраивается в вертикальный стек,
шрифты/отступы/кнопки масштабируются вместе с окном, а при нехватке места
включается прозрачная прокрутка вместо обрезки карточек.

Дополнительно:
    * меню настроек под шестерёнкой: автозапуск HKCU\\...\\Run и «поверх всех
      окон» (WindowStaysOnTopHint);
    * потеря фокуса и клик по прозрачной области не закрывают окно;
    * окно растягивается за края и углы (прозрачные Qt-хэндлы);
    * сборка в один .exe через PyInstaller (см. build.bat), ресурсы ищутся
      с учётом sys._MEIPASS.

Запуск:
    python main.py
    python main.py --install-autostart
    python main.py --remove-autostart
"""

from __future__ import annotations

import contextlib
import ctypes
import math
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from datetime import datetime

import psutil

# wmi/pythoncom/winreg существуют только в Windows. Импортируем их на верхнем
# уровне (а не внутри функций), чтобы PyInstaller увидел зависимости и включил
# их в .exe; на других ОС просто получаем None.
try:
    import pythoncom
except ImportError:
    pythoncom = None

try:
    import wmi
except ImportError:
    wmi = None

try:
    import winreg
except ImportError:
    winreg = None

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QRegularExpression,
    QSize,
    Qt,
    QThread,
    QTimer,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QRegion,
    QRegularExpressionValidator,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

# ---------------------------------------------------------------------------
# Палитра и таблица стилей
# ---------------------------------------------------------------------------

COLOR_TEXT = "#E6E8EB"
COLOR_MUTED = "#98A0AA"
COLOR_GREEN = QColor(52, 211, 153)
COLOR_YELLOW = QColor(251, 191, 36)
COLOR_RED = QColor(248, 113, 113)

# Имя приложения: значение в реестре автозапуска и AppUserModelID Windows.
# Сборка: pyinstaller --noconsole --onefile --name="LiquidWidgets" main.py
APP_NAME = "LiquidWidgets"

# Вся стилизация вынесена в QSS; карточки рисуют стекло сами (GlassCard),
# потому что их фон и тень анимируются при наведении.
# Все размеры в px масштабируются функцией scaled_stylesheet() при resize.
APP_QSS = """
QLabel {
    color: #E6E8EB;
    background: transparent;
}
QLabel#appTitle {
    color: rgba(255, 255, 255, 0.50);
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 3px;
}
QLabel#cardTitle {
    color: #F5F7FA;
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 1px;
}
QLabel#caption {
    color: #98A0AA;
    font-size: 12px;
}
QLabel#timeLabel {
    color: #FFFFFF;
    font-size: 104px;
    font-weight: 200;
    letter-spacing: 2px;
}
QLabel#secondsLabel {
    color: #9AA3AE;
    font-size: 18px;
    font-weight: 500;
    padding-bottom: 14px;
}
QLabel#dateLabel {
    color: #C8CFD8;
    font-size: 15px;
}
QLabel#bigValue {
    color: #FFFFFF;
    font-size: 40px;
    font-weight: 300;
}
QLabel#metricName {
    color: #C8CFD8;
    font-size: 13px;
}
QLabel#metricValue {
    color: #FFFFFF;
    font-size: 13px;
    font-weight: 600;
}
QLabel#resultKey {
    color: #A6AEB8;
    font-size: 13px;
}
QLabel#resultValue {
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 600;
}

/* Карточки рисуются в GlassCard.paintEvent: QSS не задаёт им фон,
   иначе статичный цвет перекрывал бы плавную hover-анимацию. */

/* Мини-меню настроек рисует фон само (см. SettingsPopup.paintEvent):
   это дочерний overlay, а не отдельное popup-окно. */

QLabel#settingsTitle {
    color: rgba(255, 255, 255, 0.45);
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 2px;
}

QLineEdit {
    background-color: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 12px;
    color: #FFFFFF;
    padding: 8px 12px;
    font-size: 14px;
    selection-background-color: rgba(120, 180, 255, 0.45);
}
QLineEdit:focus {
    border: 1px solid rgba(130, 180, 255, 0.65);
    background-color: rgba(255, 255, 255, 0.09);
}

QToolTip {
    background-color: rgba(24, 24, 28, 0.95);
    color: #E6E8EB;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 8px;
    padding: 6px 10px;
}

/* Прозрачная область прокрутки: карточки не должны получить фон Qt */
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 0px;
}
QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.20);
    border-radius: 3px;
    min-height: 32px;
}
QScrollBar::add-line:vertical,
QScrollBar::sub-line:vertical {
    height: 0px;
    background: transparent;
}
QScrollBar::add-page:vertical,
QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 0px;
}
QScrollBar::handle:horizontal {
    background: rgba(255, 255, 255, 0.20);
    border-radius: 3px;
    min-width: 32px;
}
QScrollBar::add-line:horizontal,
QScrollBar::sub-line:horizontal {
    width: 0px;
    background: transparent;
}
QScrollBar::add-page:horizontal,
QScrollBar::sub-page:horizontal {
    background: transparent;
}
"""

# Базовый размер окна, от которого считается коэффициент масштабирования.
DESIGN_WIDTH = 1240
DESIGN_HEIGHT = 800
MIN_SCALE = 0.72
MAX_SCALE = 1.35

_PX_PATTERN = re.compile(r"(\d+(?:\.\d+)?)px")


def scaled_stylesheet(scale: float) -> str:
    """Пересчитывает все px в QSS под текущий масштаб окна.

    Так шрифты, отступы, радиусы и толщина прокрутки меняются вместе с окном,
    а тонкие линии (1px) остаются тонкими.
    """

    def _scale_px(match: re.Match[str]) -> str:
        value = float(match.group(1))
        if value == 0:
            return "0px"
        if value <= 1:
            return "1px"
        return f"{max(1, round(value * scale))}px"

    return _PX_PATTERN.sub(_scale_px, APP_QSS)


# ---------------------------------------------------------------------------
# Вспомогательные функции
# ---------------------------------------------------------------------------

def level_color(value: float) -> QColor:
    """Цвет индикации: зелёный до 50%, жёлтый 50-80%, красный выше 80%."""
    if value < 50:
        return COLOR_GREEN
    if value <= 80:
        return COLOR_YELLOW
    return COLOR_RED


def temp_color(value: float) -> QColor:
    """Цвет для температуры CPU: спокойный до 60 °C, тревожный выше 80 °C."""
    if value < 60:
        return COLOR_GREEN
    if value <= 80:
        return COLOR_YELLOW
    return COLOR_RED


def _mix_color(start: QColor, end: QColor, t: float) -> QColor:
    """Линейно смешивает два цвета (включая альфу) для плавных анимаций."""
    t = max(0.0, min(1.0, t))
    return QColor(
        round(start.red() + (end.red() - start.red()) * t),
        round(start.green() + (end.green() - start.green()) * t),
        round(start.blue() + (end.blue() - start.blue()) * t),
        round(start.alpha() + (end.alpha() - start.alpha()) * t),
    )


def parse_number(text: str) -> float | None:
    """Разбирает число из поля ввода: '150 000', '7,5', '7.5', '1 234,50'.

    Возвращает None, если ввод пустой, некорректный или неположительный.
    """
    cleaned = text.replace(" ", "").replace("\u00a0", "")
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        # Оба разделителя: запятая — разделитель тысяч, точка — десятичная.
        cleaned = cleaned.replace(",", "")
    else:
        cleaned = cleaned.replace(",", ".")
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return value if value > 0 else None


def format_money(value: float) -> str:
    """Форматирует сумму в рублях: 12345.6 -> '12 345,60 ₽'."""
    formatted = f"{value:,.2f}".replace(",", " ").replace(".", ",")
    return f"{formatted} ₽"


def resource_path(relative_path: str) -> str:
    """Путь к ресурсу и в исходниках, и внутри onefile-сборки PyInstaller.

    PyInstaller распаковывает --add-data во временную папку sys._MEIPASS,
    поэтому иконку и прочие файлы нужно искать именно там.
    """
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, relative_path)


def apply_shadow(
    widget: QWidget,
    blur: float = 20,
    offset: tuple[float, float] = (0.0, 0.0),
    alpha: int = 160,
) -> QGraphicsDropShadowEffect:
    """Вешает на виджет мягкую чёрную тень (эффект парящего стекла)."""
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(*offset)
    effect.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(effect)
    return effect


# ---------------------------------------------------------------------------
# Нативное размытие фона в Windows (acrylic / DWM)
# ---------------------------------------------------------------------------

class _AccentPolicy(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint),
        ("AnimationId", ctypes.c_int),
    ]


class _WindowCompositionAttributeData(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


def _apply_round_mask(window: QWidget, radius: int) -> None:
    """Скругляет окно через маску (нужно для Windows 10, где DWM не скругляет)."""
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, window.width(), window.height()), radius, radius)
    window.setMask(QRegion(path.toFillPolygon().toPolygon()))
    # Запоминаем радиус, чтобы пересчитать маску при изменении размера окна.
    window.setProperty("_roundMaskRadius", radius)


def _set_round_corners(hwnd: int) -> None:
    """Просит DWM скруглить углы окна (Windows 11; на Windows 10 молча игнорируется)."""
    try:
        dwmapi = ctypes.windll.dwmapi
    except (AttributeError, OSError):
        return
    dwmapi.DwmSetWindowAttribute.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
    # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2.
    corner = ctypes.c_int(2)
    dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(hwnd), 33, ctypes.byref(corner), ctypes.sizeof(corner)
    )


def _windows_build() -> int:
    try:
        return sys.getwindowsversion().build
    except AttributeError:
        return 0


def _apply_win11_backdrop(hwnd: int) -> bool:
    """Windows 11: системный материал окна — сначала Mica, затем Acrylic.

    Mica (DWMSBT_MAINWINDOW = 2) даёт «живой» фон рабочего стола, Acrylic
    (DWMSBT_TRANSIENTWINDOW = 3) — более выраженное размытие. На Windows 10
    атрибут неизвестен, DwmSetWindowAttribute вернёт ошибку.
    """
    try:
        dwmapi = ctypes.windll.dwmapi
    except (AttributeError, OSError):
        return False

    # Явные прототипы обязательны: HWND — указатель, при неявном c_int
    # на 64-битной системе значение handle может обрезаться.
    dwmapi.DwmSetWindowAttribute.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

    # DWMWA_SYSTEMBACKDROP_TYPE = 38.
    for backdrop_type in (2, 3):
        backdrop = ctypes.c_int(backdrop_type)
        result = dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 38, ctypes.byref(backdrop), ctypes.sizeof(backdrop)
        )
        if result == 0:
            return True
    return False


def _apply_acrylic(window: QWidget, hwnd: int) -> bool:
    """Акриловое размытие через SetWindowCompositionAttribute (Windows 10 и 11)."""
    try:
        user32 = ctypes.windll.user32
    except (AttributeError, OSError):
        return False

    user32.SetWindowCompositionAttribute.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_WindowCompositionAttributeData),
    ]
    user32.SetWindowCompositionAttribute.restype = ctypes.c_int

    # GradientColor задаётся в формате ABGR (0xAABBGGRR):
    # alpha 0x40 (~25%) и тёмный тон 0x141414 дают лёгкое матовое затемнение,
    # но не превращают всё окно в чёрный прямоугольник.
    policy = _AccentPolicy(4, 2, 0x40141414, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND
    data = _WindowCompositionAttributeData(
        19,  # WCA_ACCENT_POLICY
        ctypes.cast(ctypes.pointer(policy), ctypes.c_void_p),
        ctypes.sizeof(policy),
    )
    enabled = bool(
        user32.SetWindowCompositionAttribute(ctypes.c_void_p(hwnd), ctypes.byref(data))
    )
    if enabled and _windows_build() < 22000:
        # Акрил Windows 10 не скругляет окно сам — ставим маску по форме панели.
        # На Windows 11 углы скругляет DWM, маска там не нужна.
        _apply_round_mask(window, 24)
    return enabled


def enable_native_blur(window: QWidget) -> bool:
    """Включает настоящее размытие фона (Acrylic/Mica). True при успехе.

    Порядок: акрил через SetWindowCompositionAttribute (работает и на Win10,
    и на Win11, включая прозрачные окна), затем системный backdrop Windows 11
    (Mica → Acrylic) через DwmSetWindowAttribute. Если всё недоступно,
    карточки остаются тёмным полупрозрачным стеклом на прозрачном окне.
    """
    if sys.platform != "win32":
        return False
    try:
        hwnd = int(window.winId())
    except Exception:  # noqa: BLE001 — сбой нативного окна
        return False

    # Скругление углов средствами DWM (Windows 11); на Windows 10 — no-op.
    _set_round_corners(hwnd)
    # Акрил поддерживается и Windows 10, и Windows 11.
    if _apply_acrylic(window, hwnd):
        return True
    return _apply_win11_backdrop(hwnd)


# ---------------------------------------------------------------------------
# Чтение температуры процессора
# ---------------------------------------------------------------------------

# Кэш подключений WMI: создание COM-объекта дорогое, поэтому переиспользуем его.
# Обращение идёт только из фонового потока TemperatureWorker, блокировки не нужны.
_wmi_connection = None
_wmi_retry_at = 0.0
_ohm_connection = None
_ohm_retry_at = 0.0

# Пауза перед повторной попыткой подключения, если WMI/датчик недоступен:
# иначе опрос каждые 2 секунды будет постоянно дёргать COM и грузить систему.
_WMI_RETRY_DELAY = 60.0


def _read_psutil_temperature() -> float | None:
    """Температура через psutil.sensors_temperatures (Linux/macOS, иногда Windows)."""
    getter = getattr(psutil, "sensors_temperatures", None)
    if getter is None:
        return None
    try:
        groups = getter() or {}
    except Exception:  # noqa: BLE001 — драйверы могут вернуть что угодно
        return None
    # Сначала смотрим типичные датчики CPU, затем — любой доступный.
    for name in ("coretemp", "k10temp", "zenpower", "cpu_thermal", "acpitz"):
        values = [entry.current for entry in groups.get(name) or [] if entry.current]
        if values:
            return max(values)
    values = [
        entry.current
        for entries in groups.values()
        for entry in entries
        if entry.current
    ]
    return max(values) if values else None


def _read_wmi_acpi_temperature() -> float | None:
    """Температура через WMI MSAcpi_ThermalZoneTemperature.

    Датчик отдаёт значения в десятых долях Кельвина, поэтому:
        °C = CurrentTemperature / 10 - 273.15
    Часто требует прав администратора; при ошибке возвращаем None.
    """
    if wmi is None:
        return None

    global _wmi_connection, _wmi_retry_at
    if _wmi_connection is None:
        if time.monotonic() < _wmi_retry_at:
            return None
        try:
            _wmi_connection = wmi.WMI(namespace="root\\WMI")
        except Exception:  # noqa: BLE001 — WMI может быть отключён/недоступен
            _wmi_retry_at = time.monotonic() + _WMI_RETRY_DELAY
            return None

    try:
        zones = _wmi_connection.MSAcpi_ThermalZoneTemperature()
    except Exception:  # noqa: BLE001 — запрос может быть запрещён без прав админа
        # Соединение оставляем: чаще всего проблема в правах, а не в COM.
        return None

    values = []
    for zone in zones:
        raw = getattr(zone, "CurrentTemperature", None)
        if raw is None:
            continue
        celsius = raw / 10.0 - 273.15
        if -20.0 < celsius < 150.0:
            values.append(celsius)
    return max(values) if values else None


def _read_openhardwaremonitor_temperature() -> float | None:
    """Резервный источник — OpenHardwareMonitor/LibreHardwareMonitor (если запущен)."""
    if wmi is None:
        return None

    global _ohm_connection, _ohm_retry_at
    if _ohm_connection is None:
        if time.monotonic() < _ohm_retry_at:
            return None
        try:
            _ohm_connection = wmi.WMI(namespace="root\\OpenHardwareMonitor")
        except Exception:  # noqa: BLE001 — сервис мониторинга обычно не запущен
            _ohm_retry_at = time.monotonic() + _WMI_RETRY_DELAY
            return None

    try:
        sensors = _ohm_connection.Sensor()
    except Exception:  # noqa: BLE001 — COM-объект мог умереть при перезапуске сервиса
        _ohm_connection = None
        return None

    values = [
        sensor.Value
        for sensor in sensors
        if getattr(sensor, "SensorType", None) == "Temperature"
        and getattr(sensor, "Value", None)
        and "CPU" in (getattr(sensor, "Name", "") or "").upper()
    ]
    return max(values) if values else None


def read_cpu_temperature() -> float | None:
    """Пробует источники по очереди и возвращает первый успешный результат."""
    for reader in (
        _read_psutil_temperature,
        _read_wmi_acpi_temperature,
        _read_openhardwaremonitor_temperature,
    ):
        value = reader()
        if value is not None:
            return value
    return None


def _co_initialize():
    """Инициализирует COM в текущем потоке — WMI требует этого в QThread."""
    if pythoncom is None:
        return None
    try:
        pythoncom.CoInitialize()
    except Exception:  # noqa: BLE001 — COM мог быть уже инициализирован
        return None
    return pythoncom


class TemperatureWorker(QThread):
    """Опрос температуры в фоне: WMI может отвечать десятки миллисекунд,
    поэтому запросы нельзя выполнять в GUI-потоке."""

    reading = pyqtSignal(float)
    unavailable = pyqtSignal()

    def __init__(self, interval_ms: int = 2000, parent=None):
        super().__init__(parent)
        self._interval_ms = interval_ms
        self._stop = False

    def stop(self) -> None:
        self._stop = True
        self.wait(1500)

    def run(self) -> None:
        com = _co_initialize()
        try:
            while not self._stop:
                value = read_cpu_temperature()
                if value is None:
                    self.unavailable.emit()
                else:
                    self.reading.emit(value)
                # Спим короткими порциями, чтобы stop() срабатывал быстро.
                slept = 0
                while not self._stop and slept < self._interval_ms:
                    self.msleep(100)
                    slept += 100
        finally:
            if com is not None:
                with contextlib.suppress(Exception):
                    com.CoUninitialize()


# ---------------------------------------------------------------------------
# Базовые виджеты
# ---------------------------------------------------------------------------

class GlassCard(QFrame):
    """Карточка из матового стекла с плавным hover-эффектом.

    Фон и рамка рисуются вручную: QSS не умеет анимировать rgba. Свойство
    hoverProgress (0..1) за 200 мс одновременно меняет цвет карточки с
    rgba(30,30,30,0.7) на rgba(50,50,50,0.8) и размытие тени с 30 до 44 px.
    """

    BASE_COLOR = QColor(30, 30, 30, 178)  # rgba(30, 30, 30, 0.7)
    HOVER_COLOR = QColor(50, 50, 50, 204)  # rgba(50, 50, 50, 0.8)
    BASE_BORDER = QColor(255, 255, 255, 26)  # rgba(255, 255, 255, 0.1)
    HOVER_BORDER = QColor(255, 255, 255, 41)  # rgba(255, 255, 255, 0.16)

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._radius = 20
        self._shadow_base = 30.0
        self._hover = 0.0
        self._hover_target = 0.0

        # Чёрная тень с размытием 30px и смещением 0,0: карточка "парит"
        # над рабочим столом, не смещаясь визуально ни в одну сторону.
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(self._shadow_base)
        self._shadow.setOffset(0, 0)
        self._shadow.setColor(QColor(0, 0, 0, 180))
        self.setGraphicsEffect(self._shadow)

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(200)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(22, 18, 22, 20)
        self.body.setSpacing(12)

        self.title_label = QLabel(title.upper())
        self.title_label.setObjectName("cardTitle")
        self.body.addWidget(self.title_label)

    def add_caption(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("caption")
        label.setWordWrap(True)
        self.body.addWidget(label)
        return label

    def _watch_child(self, obj) -> None:
        if not isinstance(obj, QWidget):
            return
        obj.installEventFilter(self)
        for child in obj.findChildren(QWidget):
            child.installEventFilter(self)

    def childEvent(self, event) -> None:
        if event.type() == QEvent.Type.ChildAdded:
            self._watch_child(event.child())
        super().childEvent(event)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.ChildAdded:
            self._watch_child(event.child())
        elif event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            # Ждём, пока Qt обновит положение курсора, и проверяем геометрию.
            QTimer.singleShot(0, self._sync_hover)
        return super().eventFilter(obj, event)

    def enterEvent(self, event) -> None:
        self._set_hover_target(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        QTimer.singleShot(0, self._sync_hover)
        super().leaveEvent(event)

    def _sync_hover(self) -> None:
        inside = self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        self._set_hover_target(1.0 if inside else 0.0)

    def _set_hover_target(self, target: float) -> None:
        target = 1.0 if target else 0.0
        if target == self._hover_target:
            return
        self._hover_target = target
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover)
        self._hover_anim.setEndValue(target)
        self._hover_anim.start()

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, value: float) -> None:
        self._hover = max(0.0, min(1.0, float(value)))
        self._shadow.setBlurRadius(self._shadow_base + 14.0 * self._hover)
        self._shadow.setColor(QColor(0, 0, 0, round(180 + 30 * self._hover)))
        self.update()

    hoverProgress = pyqtProperty(float, fget=_get_hover, fset=_set_hover)

    def apply_scale(self, scale: float) -> None:
        """Масштабирует отступы, радиус и тень карточки под размер окна."""
        self._radius = max(10, round(20 * scale))
        self._shadow_base = max(18.0, 30.0 * scale)
        self._shadow.setBlurRadius(self._shadow_base + 14.0 * self._hover)
        self.body.setContentsMargins(
            max(8, round(22 * scale)),
            max(8, round(18 * scale)),
            max(8, round(22 * scale)),
            max(8, round(20 * scale)),
        )
        self.body.setSpacing(max(4, round(12 * scale)))

    def paintEvent(self, event) -> None:
        # QGraphicsBlurEffect размывает только содержимое самого виджета, а не
        # рабочий стол за окном, поэтому настоящий blur фона делает DWM (акрил).
        # Здесь рисуем стекло: фон, рамку и градиент-блик сверху.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(6.0, float(self._radius))
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        background = _mix_color(self.BASE_COLOR, self.HOVER_COLOR, self._hover)
        border = _mix_color(self.BASE_BORDER, self.HOVER_BORDER, self._hover)
        painter.fillPath(path, background)
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

        sheen = QLinearGradient(0, 0, 0, self.height())
        sheen.setColorAt(0.0, QColor(255, 255, 255, round(16 + 10 * self._hover)))
        sheen.setColorAt(0.5, QColor(255, 255, 255, 0))
        painter.fillPath(path, sheen)


class MetricBar(QWidget):
    """Тонкий прогресс-бар без рамок Qt: скруглённые края и плавная анимация."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._value = 0.0
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(350)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply_scale(self, scale: float) -> None:
        """Толщина бара растёт вместе с интерфейсом."""
        self.setFixedHeight(max(5, round(8 * scale)))

    def setValue(self, value: float) -> None:  # camelCase — стиль Qt API
        value = max(0.0, min(100.0, float(value)))
        if abs(value - self._value) < 0.05:
            return
        self._anim.stop()
        self._anim.setStartValue(self._value)
        self._anim.setEndValue(value)
        self._anim.start()

    def _get_value(self) -> float:
        return self._value

    def _set_value(self, value: float) -> None:
        self._value = max(0.0, min(100.0, float(value)))
        self.update()

    value = pyqtProperty(float, fget=_get_value, fset=_set_value)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        height = self.height()
        radius = height / 2.0

        # Дорожка бара — едва заметная светлая полоса.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 22))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), height), radius, radius)

        if self._value <= 0:
            return

        # Минимальная ширина заливки равна высоте, иначе "пилюля" вырождается.
        width = max(height, self.width() * self._value / 100.0)
        color = level_color(self._value)
        gradient = QLinearGradient(0, 0, width, 0)
        gradient.setColorAt(0.0, color.lighter(130))
        gradient.setColorAt(1.0, color)
        painter.setBrush(gradient)
        painter.drawRoundedRect(QRectF(0, 0, width, height), radius, radius)


class IconButton(QAbstractButton):
    """Круглая кнопка быстрого запуска с векторной иконкой (без внешних файлов)."""

    def __init__(self, kind: str, tooltip: str, callback, parent: QWidget | None = None):
        super().__init__(parent)
        self._kind = kind
        self._hover = False
        self._glow_level = 0.0
        self._glow_scale = 1.0
        self.setFixedSize(50, 50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.clicked.connect(callback)

        # Свечение при наведении: тень-ореол вокруг кнопки. Blur и альфа
        # анимируются одним свойством glow, поэтому эффект плавный.
        self._glow = QGraphicsDropShadowEffect(self)
        self._glow.setOffset(0, 0)
        self._glow.setBlurRadius(2)
        self._glow.setColor(QColor(120, 180, 255, 0))
        self.setGraphicsEffect(self._glow)

        self._glow_anim = QPropertyAnimation(self, b"glow", self)
        self._glow_anim.setDuration(180)
        self._glow_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def apply_scale(self, scale: float) -> None:
        """Круглая кнопка, иконка и ореол масштабируются вместе с окном."""
        size = max(30, round(50 * scale))
        self.setFixedSize(size, size)
        self._glow_scale = max(0.7, scale)
        self._set_glow(self._glow_level)

    def _set_glow(self, value: float) -> None:
        self._glow_level = max(0.0, min(1.0, float(value)))
        self._glow.setBlurRadius(2 + 26 * self._glow_scale * self._glow_level)
        self._glow.setColor(QColor(120, 180, 255, round(200 * self._glow_level)))
        self.update()

    def _animate_glow(self, target: float) -> None:
        self._glow_anim.stop()
        self._glow_anim.setStartValue(self._glow_level)
        self._glow_anim.setEndValue(target)
        self._glow_anim.start()

    def _get_glow(self) -> float:
        return self._glow_level

    def _set_glow_property(self, value: float) -> None:
        self._set_glow(value)

    glow = pyqtProperty(float, fget=_get_glow, fset=_set_glow_property)

    def enterEvent(self, event) -> None:
        self._hover = True
        self._animate_glow(1.0)
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self._animate_glow(0.0)
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        if self.isDown():
            alpha, border = 46, 70
        elif self._hover:
            alpha, border = 30, 58
        else:
            alpha, border = 18, 36
        painter.setPen(QPen(QColor(255, 255, 255, border), 1))
        painter.setBrush(QColor(255, 255, 255, alpha))
        painter.drawEllipse(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))

        painter.setPen(
            QPen(
                QColor(240, 244, 250),
                1.6,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        size = self.width() * 0.44
        icon_rect = QRectF(
            (self.width() - size) / 2.0, (self.height() - size) / 2.0, size, size
        )
        self._paint_icon(painter, icon_rect)

    def _paint_icon(self, painter: QPainter, r: QRectF) -> None:
        w, h = r.width(), r.height()
        cx, cy = r.center().x(), r.center().y()

        if self._kind == "browser":  # глобус
            outline = QPainterPath()
            outline.addEllipse(r)
            painter.save()
            painter.setClipPath(outline)
            painter.drawLine(QPointF(r.left(), cy), QPointF(r.right(), cy))
            painter.drawLine(
                QPointF(r.left(), cy - h * 0.27), QPointF(r.right(), cy - h * 0.27)
            )
            painter.drawLine(
                QPointF(r.left(), cy + h * 0.27), QPointF(r.right(), cy + h * 0.27)
            )
            painter.restore()
            painter.drawEllipse(r)
            painter.drawEllipse(QRectF(cx - w * 0.19, r.top(), w * 0.38, h))

        elif self._kind == "folder":  # папка
            tab = QRectF(r.left() + w * 0.08, r.top() + h * 0.14, w * 0.42, h * 0.24)
            body = QRectF(r.left() + w * 0.08, r.top() + h * 0.30, w * 0.84, h * 0.56)
            path = QPainterPath()
            path.addRoundedRect(tab, 2.0, 2.0)
            path.addRoundedRect(body, 3.0, 3.0)
            painter.drawPath(path.simplified())

        elif self._kind == "notepad":  # блокнот
            body = QRectF(r.left() + w * 0.16, r.top() + h * 0.05, w * 0.68, h * 0.90)
            painter.drawRoundedRect(body, 3.0, 3.0)
            for fraction in (0.34, 0.53, 0.72):
                y = body.top() + body.height() * fraction
                painter.drawLine(
                    QPointF(body.left() + body.width() * 0.18, y),
                    QPointF(body.right() - body.width() * 0.18, y),
                )

        elif self._kind == "calculator":  # калькулятор
            body = QRectF(r.left() + w * 0.16, r.top() + h * 0.05, w * 0.68, h * 0.90)
            painter.drawRoundedRect(body, 3.0, 3.0)
            display = QRectF(
                body.left() + body.width() * 0.16,
                body.top() + body.height() * 0.12,
                body.width() * 0.68,
                body.height() * 0.18,
            )
            painter.drawRoundedRect(display, 1.5, 1.5)
            dot_pen = QPen(painter.pen())
            dot_pen.setWidthF(2.4)
            painter.setPen(dot_pen)
            for row in range(3):
                for col in range(3):
                    painter.drawPoint(
                        QPointF(
                            body.left() + body.width() * (0.26 + col * 0.24),
                            body.top() + body.height() * (0.50 + row * 0.16),
                        )
                    )


class HeaderButton(QAbstractButton):
    """Кнопка шапки с векторной иконкой: шестерёнка или «закрыть»."""

    def __init__(self, kind: str, tooltip: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._kind = kind
        self._hover = False
        self.setFixedSize(32, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.setAccessibleName(tooltip)

    def apply_scale(self, scale: float) -> None:
        self.setFixedSize(
            max(22, round(32 * scale)), max(18, round(26 * scale))
        )

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = min(8.0, rect.height() * 0.34)
        is_close = self._kind == "close"

        if self._hover:
            # Крестик при наведении становится красным, остальные — светлее.
            fill = (
                QColor(229, 72, 77, 235)
                if is_close
                else QColor(255, 255, 255, 30)
            )
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, radius, radius)

        color = (
            QColor(255, 255, 255, 245)
            if self._hover and is_close
            else QColor(200, 207, 216)
        )
        width = max(1.2, rect.width() * 0.055)
        painter.setPen(
            QPen(
                color,
                width,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)

        center = rect.center()
        cx, cy = center.x(), center.y()
        size = min(rect.width(), rect.height())

        if is_close:
            delta = size * 0.22
            painter.drawLine(
                QPointF(cx - delta, cy - delta), QPointF(cx + delta, cy + delta)
            )
            painter.drawLine(
                QPointF(cx - delta, cy + delta), QPointF(cx + delta, cy - delta)
            )
        elif self._kind == "gear":
            # Шестерёнка: 8 зубцов, внешнее кольцо и отверстие в центре.
            inner = size * 0.24
            outer = size * 0.33
            for index in range(8):
                angle = math.radians(index * 45)
                painter.drawLine(
                    QPointF(cx + math.cos(angle) * inner, cy + math.sin(angle) * inner),
                    QPointF(cx + math.cos(angle) * outer, cy + math.sin(angle) * outer),
                )
            painter.drawEllipse(center, size * 0.19, size * 0.19)
            painter.drawEllipse(center, size * 0.07, size * 0.07)


class AnimatedButton(QPushButton):
    """Кнопка «Рассчитать» с плавным наведением и анимацией нажатия."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(38)
        self._hover = 0.0
        self._press = 0.0
        self._radius = 12.0
        self._font_px = 14

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(160)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._press_anim = QPropertyAnimation(self, b"pressProgress", self)
        self._press_anim.setDuration(90)
        self._press_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.pressed.connect(lambda: self._animate_press(1.0, 90))
        self.released.connect(lambda: self._animate_press(0.0, 170))

    def apply_scale(self, scale: float) -> None:
        self._radius = max(8.0, 12.0 * scale)
        self._font_px = max(11, round(14 * scale))
        self.setMinimumHeight(max(30, round(38 * scale)))
        self.update()

    def enterEvent(self, event) -> None:
        if self.isEnabled():
            self._animate(self._hover_anim, b"hoverProgress", 1.0, 160)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._animate(self._hover_anim, b"hoverProgress", 0.0, 160)
        super().leaveEvent(event)

    def _animate_press(self, target: float, duration: int) -> None:
        self._animate(self._press_anim, b"pressProgress", target, duration)

    def _animate(self, anim, prop: bytes, target: float, duration: int) -> None:
        anim.stop()
        anim.setDuration(duration)
        anim.setStartValue(self._hover if prop == b"hoverProgress" else self._press)
        anim.setEndValue(target)
        anim.start()

    def _get_hover(self) -> float:
        return self._hover

    def _set_hover(self, value: float) -> None:
        self._hover = max(0.0, min(1.0, float(value)))
        self.update()

    hoverProgress = pyqtProperty(float, fget=_get_hover, fset=_set_hover)

    def _get_press(self) -> float:
        return self._press

    def _set_press(self, value: float) -> None:
        self._press = max(0.0, min(1.0, float(value)))
        self.update()

    pressProgress = pyqtProperty(float, fget=_get_press, fset=_set_press)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        inset = 1.5 * self._press
        rect = QRectF(self.rect()).adjusted(
            0.5 + inset, 0.5 + inset, -0.5 - inset, -0.5 - inset
        )

        base = QColor(255, 255, 255, 36)  # rgba(255,255,255,0.14)
        hover = QColor(255, 255, 255, 56)  # rgba(255,255,255,0.22)
        fill = _mix_color(base, hover, self._hover)
        fill = _mix_color(fill, QColor(255, 255, 255, 18), self._press)
        border = QColor(255, 255, 255, round(51 + 20 * self._hover))

        painter.setPen(QPen(border, 1.0))
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, self._radius, self._radius)

        if self.hasFocus():
            focus = rect.adjusted(2, 2, -2, -2)
            painter.setPen(QPen(QColor(130, 180, 255, 130), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                focus, max(4.0, self._radius - 2), max(4.0, self._radius - 2)
            )

        font = self.font()
        font.setPixelSize(self._font_px)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(
            QColor(255, 255, 255, 255 if self.isEnabled() else 120)
        )
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class GlassCheckBox(QCheckBox):
    """Чекбокс с кастомным стеклянным индикатором и галочкой."""

    def __init__(self, text: str, parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(26)
        self._hover = False
        font = self.font()
        font.setPixelSize(13)
        self.setFont(font)

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        return QSize(
            16 + 10 + metrics.horizontalAdvance(self.text()) + 6,
            max(26, metrics.height() + 8),
        )

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = 16.0
        indicator = QRectF(0.5, (self.height() - box) / 2.0, box, box)
        checked = self.isChecked()

        if not self.isEnabled():
            painter.setOpacity(0.4)

        fill = QColor(255, 255, 255, 12) if not checked else QColor(90, 140, 255, 215)
        if self._hover:
            fill = _mix_color(fill, QColor(255, 255, 255, 40), 0.35)
        border = (
            QColor(255, 255, 255, 60)
            if not checked
            else QColor(130, 180, 255, 240)
        )
        painter.setPen(QPen(border, 1.2))
        painter.setBrush(fill)
        painter.drawRoundedRect(indicator, 5, 5)

        if checked:
            painter.setPen(
                QPen(
                    QColor(255, 255, 255, 245),
                    1.8,
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            check = QPainterPath(
                QPointF(
                    indicator.left() + indicator.width() * 0.24,
                    indicator.center().y(),
                )
            )
            check.lineTo(
                indicator.left() + indicator.width() * 0.44,
                indicator.bottom() - indicator.height() * 0.28,
            )
            check.lineTo(
                indicator.right() - indicator.width() * 0.20,
                indicator.top() + indicator.height() * 0.26,
            )
            painter.drawPath(check)

        if self.hasFocus():
            painter.setPen(QPen(QColor(130, 180, 255, 110), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6
            )

        painter.setPen(QColor("#E6E8EB") if self.isEnabled() else QColor("#98A0AA"))
        text_rect = QRectF(
            box + 10, 0, self.width() - box - 10, self.height()
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            self.text(),
        )


class SettingsPopup(QFrame):
    """Мини-меню настроек под шестерёнкой: автозапуск и «поверх всех окон»."""

    startup_changed = pyqtSignal(bool)
    on_top_changed = pyqtSignal(bool)

    def __init__(self, parent: QWidget | None = None):
        # Дочерний overlay: не отдельное top-level окно, поэтому не забирает
        # фокус у главного окна и не конфликтует с activateWindow() в event().
        super().__init__(parent)
        self.setObjectName("settingsPopup")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFixedWidth(240)
        apply_shadow(self, blur=24, alpha=190)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(8)

        title = QLabel("НАСТРОЙКИ")
        title.setObjectName("settingsTitle")
        layout.addWidget(title)
        layout.addSpacing(2)

        self.startup = GlassCheckBox("Добавить в автозапуск")
        self.startup.setChecked(is_startup_enabled())
        if winreg is None:
            self.startup.setEnabled(False)
            self.startup.setToolTip("Автозапуск доступен только в Windows")
        else:
            self.startup.setToolTip(
                "Запускать дашборд при входе в Windows (HKCU\\...\\Run)"
            )
            self.startup.toggled.connect(self.startup_changed)
        layout.addWidget(self.startup)

        self.on_top = GlassCheckBox("Поверх всех окон")
        self.on_top.setToolTip("Держать дашборд над остальными окнами")
        self.on_top.toggled.connect(self.on_top_changed)
        layout.addWidget(self.on_top)

        self.adjustSize()

    def paintEvent(self, event) -> None:
        # Фон меню рисуем вручную: QSS-фон у полупрозрачного overlay может не
        # отрисоваться, а нам нужны скруглённые углы и тень.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)
        painter.fillPath(path, QColor(24, 24, 28, 248))
        painter.setPen(QPen(QColor(255, 255, 255, 31), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    def refresh(self, startup_enabled: bool, on_top: bool) -> None:
        """Синхронизирует галочки с реальным состоянием перед показом меню."""
        self.startup.blockSignals(True)
        self.startup.setChecked(startup_enabled)
        self.startup.blockSignals(False)
        self.on_top.blockSignals(True)
        self.on_top.setChecked(on_top)
        self.on_top.blockSignals(False)
        self.adjustSize()

    def set_startup_checked(self, checked: bool) -> None:
        self.startup.blockSignals(True)
        self.startup.setChecked(checked)
        self.startup.blockSignals(False)


# ---------------------------------------------------------------------------
# Карточки дашборда
# ---------------------------------------------------------------------------

class ClockWidget(GlassCard):
    """Часы и дата. Таймер на 1000 мс, без циклов и нагрузки."""

    WEEKDAYS = (
        "Понедельник",
        "Вторник",
        "Среда",
        "Четверг",
        "Пятница",
        "Суббота",
        "Воскресенье",
    )
    MONTHS = (
        "января",
        "февраля",
        "марта",
        "апреля",
        "мая",
        "июня",
        "июля",
        "августа",
        "сентября",
        "октября",
        "ноября",
        "декабря",
    )

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Часы и дата", parent)

        self.body.addStretch(1)

        time_row = QHBoxLayout()
        time_row.setSpacing(6)
        time_row.addStretch(1)
        self._time = QLabel("--:--")
        self._time.setObjectName("timeLabel")
        self._time_px = 0
        self._seconds = QLabel("00")
        self._seconds.setObjectName("secondsLabel")
        time_row.addWidget(self._time)
        time_row.addWidget(self._seconds, 0, Qt.AlignmentFlag.AlignBottom)
        time_row.addStretch(1)
        self.body.addLayout(time_row)

        self._date = QLabel("")
        self._date.setObjectName("dateLabel")
        self._date.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.body.addWidget(self._date)

        self.body.addStretch(1)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._update_time)
        self._update_time()
        # Первый тик выравниваем по границе секунды, чтобы не «прыгали» секунды.
        QTimer.singleShot(1000 - datetime.now().microsecond // 1000, self._timer.start)

    def set_time_font(self, px: int) -> None:
        """Крупное время масштабируется от размера окна, а не от карточки.

        Так нет обратной связи «шрифт → минимальная высота → шрифт»: значение
        зависит только от ширины и высоты самого окна.
        """
        px = max(24, px)
        if px == self._time_px:
            return
        self._time_px = px
        self._time.setStyleSheet(
            f"color: #FFFFFF; font-size: {px}px; font-weight: 200; "
            f"letter-spacing: {max(1, px // 45)}px;"
        )

    def _update_time(self) -> None:
        now = datetime.now()
        self._time.setText(now.strftime("%H:%M"))
        self._seconds.setText(f"{now.second:02d}")
        weekday = self.WEEKDAYS[now.weekday()]
        month = self.MONTHS[now.month - 1]
        self._date.setText(f"{weekday}, {now.day} {month}")


class FinanceWidget(GlassCard):
    """Калькулятор вкладов: простые проценты."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Калькулятор вкладов", parent)
        self.body.setSpacing(8)

        self._amount = self._add_input("Сумма вклада (руб)", "например, 150 000")
        self._rate = self._add_input("Процент по вкладу (%)", "например, 7,5")

        self._button = AnimatedButton("Рассчитать")
        self._button.clicked.connect(self._calculate)
        self.body.addWidget(self._button)

        self._results: dict[str, QLabel] = {}
        self._result_rows: list[QHBoxLayout] = []
        for key in ("Проценты за год", "Проценты за месяц", "Проценты за день"):
            row = QHBoxLayout()
            row.setSpacing(8)
            name = QLabel(key)
            name.setObjectName("resultKey")
            value = QLabel("—")
            value.setObjectName("resultValue")
            value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(name)
            row.addStretch(1)
            row.addWidget(value)
            self.body.addLayout(row)
            self._result_rows.append(row)
            self._results[key] = value

        self._hint = QLabel("")
        self._hint.setObjectName("caption")
        self.body.addWidget(self._hint)

        self.body.addStretch(1)

    def apply_scale(self, scale: float) -> None:
        super().apply_scale(scale)
        self.body.setSpacing(max(4, round(8 * scale)))
        self._button.apply_scale(scale)
        for row in self._result_rows:
            row.setSpacing(max(4, round(8 * scale)))

    def _add_input(self, caption: str, placeholder: str) -> QLineEdit:
        label = QLabel(caption)
        label.setObjectName("caption")
        self.body.addWidget(label)

        edit = QLineEdit()
        edit.setPlaceholderText(placeholder)
        edit.setClearButtonEnabled(True)
        # Валидатор допускает цифры, пробелы (разделители тысяч), точку и запятую.
        edit.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"[0-9\s.,]{0,24}"), edit)
        )
        palette = edit.palette()
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(150, 156, 166))
        edit.setPalette(palette)
        edit.returnPressed.connect(self._calculate)
        self.body.addWidget(edit)
        return edit

    def _calculate(self) -> None:
        amount = parse_number(self._amount.text())
        rate = parse_number(self._rate.text())

        if amount is None or rate is None:
            for label in self._results.values():
                label.setText("—")
            self._hint.setText("Введите положительные числа")
            self._hint.setStyleSheet("color: #F2A6A6;")
            return

        self._hint.setText("")
        self._hint.setStyleSheet("")
        # Простые проценты: сумма * процент / 100 за год.
        year = amount * rate / 100.0
        self._results["Проценты за год"].setText(format_money(year))
        self._results["Проценты за месяц"].setText(format_money(year / 12.0))
        self._results["Проценты за день"].setText(format_money(year / 365.0))


class SystemWidget(GlassCard):
    """Мониторинг CPU и RAM с цветовой индикацией и обновлением раз в секунду."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Система", parent)

        self._metric_rows: list[QHBoxLayout] = []
        self._cpu_bar, self._cpu_value = self._add_metric("Процессор")
        self._ram_bar, self._ram_value = self._add_metric("Память")
        self._ram_detail = self.add_caption("")

        self.body.addStretch(1)

        # Первый вызов cpu_percent(interval=None) только запоминает состояние,
        # поэтому вызываем его сразу при создании карточки.
        psutil.cpu_percent(interval=None)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._update_metrics)
        self._timer.start()
        self._update_metrics()

    def apply_scale(self, scale: float) -> None:
        super().apply_scale(scale)
        for bar in (self._cpu_bar, self._ram_bar):
            bar.apply_scale(scale)
        for row in self._metric_rows:
            row.setSpacing(max(4, round(8 * scale)))

    def _add_metric(self, name: str) -> tuple[MetricBar, QLabel]:
        row = QHBoxLayout()
        row.setSpacing(8)
        title = QLabel(name)
        title.setObjectName("metricName")
        value = QLabel("0%")
        value.setObjectName("metricValue")
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(title)
        row.addStretch(1)
        row.addWidget(value)
        self.body.addLayout(row)
        self._metric_rows.append(row)

        bar = MetricBar()
        self.body.addWidget(bar)
        return bar, value

    def _update_metrics(self) -> None:
        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()

        self._cpu_bar.setValue(cpu)
        self._cpu_value.setText(f"{cpu:.0f}%")
        self._cpu_value.setStyleSheet(f"color: {level_color(cpu).name()};")

        self._ram_bar.setValue(memory.percent)
        self._ram_value.setText(f"{memory.percent:.0f}%")
        self._ram_value.setStyleSheet(f"color: {level_color(memory.percent).name()};")

        used_gb = (memory.total - memory.available) / 1024**3
        total_gb = memory.total / 1024**3
        self._ram_detail.setText(f"Использовано {used_gb:.1f} из {total_gb:.1f} ГБ")


class TempWidget(GlassCard):
    """Температура CPU. Значения читаются в фоновом потоке, при недоступности — N/A."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Температура CPU", parent)

        self.body.addStretch(1)

        value_row = QHBoxLayout()
        value_row.setSpacing(10)
        self._value_row = value_row
        value_row.addStretch(1)
        self._dot = QLabel("●")
        self._dot_font = 12
        self._dot_color = COLOR_MUTED
        self._update_dot_style()
        self._value = QLabel("N/A")
        self._value.setObjectName("bigValue")
        self._value.setStyleSheet(f"color: {COLOR_MUTED};")
        value_row.addWidget(self._dot)
        value_row.addWidget(self._value)
        value_row.addStretch(1)
        self.body.addLayout(value_row)

        self._hint = QLabel(
            "Датчик недоступен. Запустите приложение от имени администратора "
            "или установите OpenHardwareMonitor."
        )
        self._hint.setObjectName("caption")
        self._hint.setWordWrap(True)
        self._hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.body.addWidget(self._hint)

        self.body.addStretch(1)

        self._worker = TemperatureWorker(interval_ms=2000, parent=self)
        self._worker.reading.connect(self._on_reading)
        self._worker.unavailable.connect(self._on_unavailable)
        self._worker.start()

    def _update_dot_style(self) -> None:
        self._dot.setStyleSheet(
            f"color: {self._dot_color}; font-size: {self._dot_font}px;"
        )

    def apply_scale(self, scale: float) -> None:
        super().apply_scale(scale)
        self._dot_font = max(8, round(12 * scale))
        self._update_dot_style()
        self._value_row.setSpacing(max(4, round(10 * scale)))

    def _on_reading(self, value: float) -> None:
        self._value.setText(f"{value:.1f} °C")
        self._value.setStyleSheet(f"color: {temp_color(value).name()};")
        self._dot_color = temp_color(value).name()
        self._update_dot_style()
        self._hint.setVisible(False)

    def _on_unavailable(self) -> None:
        if self._value.text() != "N/A":
            self._value.setText("N/A")
            self._value.setStyleSheet(f"color: {COLOR_MUTED};")
            self._dot_color = COLOR_MUTED
            self._update_dot_style()
        self._hint.show()

    def stop(self) -> None:
        self._worker.stop()


# ---------------------------------------------------------------------------
# Запуск стандартных приложений Windows
# ---------------------------------------------------------------------------

_BROWSER_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)


def _spawn(args: list[str]) -> bool:
    try:
        subprocess.Popen(args, close_fds=True)
        return True
    except Exception as error:  # noqa: BLE001 — ОС может отказать в запуске
        print(f"[launcher] не удалось запустить {args[0]}: {error}")
        return False


def open_browser() -> None:
    """Chrome или Edge, иначе браузер по умолчанию."""
    for executable in ("chrome.exe", "msedge.exe"):
        path = shutil.which(executable)
        if path and _spawn([path]):
            return
    for path in _BROWSER_PATHS:
        if os.path.exists(path) and _spawn([path]):
            return
    try:
        os.startfile("https://www.google.com")  # Windows: браузер по умолчанию
    except (AttributeError, OSError):
        webbrowser.open("https://www.google.com")


def open_explorer() -> None:
    home = os.path.expanduser("~")
    if sys.platform == "win32":
        _spawn(["explorer.exe", home])
    else:
        _spawn(["xdg-open", home])


def open_notepad() -> None:
    _spawn(["notepad.exe"] if sys.platform == "win32" else ["gedit"])


def open_calculator() -> None:
    _spawn(["calc.exe"] if sys.platform == "win32" else ["gnome-calculator"])


# ---------------------------------------------------------------------------
# Автозапуск в Windows (реестр HKCU\...\Run)
# ---------------------------------------------------------------------------

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_REG_VALUE_NAME = APP_NAME


def _startup_command() -> str:
    """Команда, которую Windows выполнит при входе пользователя.

    Для собранного .exe достаточно пути к нему. Для запуска из исходников
    используем pythonw.exe — он не открывает консольное окно.
    """
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'

    interpreter = sys.executable
    pythonw = os.path.join(os.path.dirname(interpreter), "pythonw.exe")
    if os.path.exists(pythonw):
        interpreter = pythonw
    return f'"{interpreter}" "{os.path.abspath(__file__)}"'


def is_startup_enabled() -> bool:
    """Проверяет, есть ли приложение в автозапуске текущего пользователя."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, _REG_VALUE_NAME)
    except OSError:
        return False
    return bool(value)


def add_to_startup() -> bool:
    """Добавляет приложение в HKEY_CURRENT_USER\\...\\Run. True при успехе."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(
                key, _REG_VALUE_NAME, 0, winreg.REG_SZ, _startup_command()
            )
    except OSError as error:
        print(f"[autostart] не удалось включить автозапуск: {error}")
        return False
    return True


def remove_from_startup() -> bool:
    """Удаляет запись автозапуска. True, если записи больше нет."""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, _REG_VALUE_NAME)
    except FileNotFoundError:
        return True
    except OSError as error:
        print(f"[autostart] не удалось отключить автозапуск: {error}")
        return False
    return True


def set_startup_enabled(enabled: bool) -> bool:
    """Включает или выключает автозапуск и возвращает фактический результат."""
    return add_to_startup() if enabled else remove_from_startup()


class LauncherWidget(GlassCard):
    """Панель быстрого запуска: ряд круглых кнопок."""

    BUTTONS = (
        ("browser", "Браузер (Chrome / Edge)", open_browser),
        ("folder", "Проводник", open_explorer),
        ("notepad", "Блокнот", open_notepad),
        ("calculator", "Калькулятор", open_calculator),
    )

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Быстрый запуск", parent)

        self.body.addStretch(1)
        row = QHBoxLayout()
        row.setSpacing(8)
        self._row = row
        row.addStretch(1)
        self._buttons: list[IconButton] = []
        for kind, tooltip, callback in self.BUTTONS:
            button = IconButton(kind, tooltip, callback)
            self._buttons.append(button)
            row.addWidget(button)
        row.addStretch(1)
        self.body.addLayout(row)
        self.body.addStretch(1)

    def apply_scale(self, scale: float) -> None:
        super().apply_scale(scale)
        self._row.setSpacing(max(4, round(8 * scale)))
        for button in self._buttons:
            button.apply_scale(scale)


# ---------------------------------------------------------------------------
# Панель заголовка и главное окно
# ---------------------------------------------------------------------------

class TitleBar(QWidget):
    """Кастомная панель: перетаскивание окна мышью и кнопки управления."""

    def __init__(self, window: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self._window = window
        self._drag_offset: QPoint | None = None
        # Верхняя полоса окна целиком — зона перетаскивания.
        self.setFixedHeight(54)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 20, 0, 0)
        layout.setSpacing(6)
        self._layout = layout

        title = QLabel("LIQUID GLASS")
        title.setObjectName("appTitle")
        # Окно прозрачное: тень под текстом сохраняет читаемость на светлых обоях.
        apply_shadow(title, blur=8, alpha=170)
        layout.addWidget(title)
        layout.addStretch(1)

        # Кнопки шапки: настройки и закрыть. Иконки векторные, поэтому не
        # зависят от шрифтов и одинаково выглядят на любой Windows.
        self.settings_button = HeaderButton("gear", "Настройки")
        self.settings_button.clicked.connect(self._window.show_settings)
        layout.addWidget(self.settings_button)

        self.close_button = HeaderButton("close", "Закрыть")
        self.close_button.clicked.connect(self._window.close)
        layout.addWidget(self.close_button)

    def apply_scale(self, scale: float) -> None:
        """Шапка и её кнопки масштабируются вместе с окном."""
        self.setFixedHeight(max(36, round(54 * scale)))
        self._layout.setContentsMargins(
            max(4, round(10 * scale)),
            max(8, round(20 * scale)),
            0,
            max(2, round(4 * scale)),
        )
        self._layout.setSpacing(max(2, round(6 * scale)))
        for button in (
            self.settings_button,
            self.close_button,
        ):
            button.apply_scale(scale)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        # startSystemMove — нативный механизм перетаскивания безрамочных окон.
        handle = self._window.windowHandle()
        if handle is not None and handle.startSystemMove():
            event.accept()
            return
        # Запасной вариант (например, платформа без поддержки startSystemMove).
        self._drag_offset = (
            event.globalPosition().toPoint() - self._window.frameGeometry().topLeft()
        )
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)


class ResizeHandle(QWidget):
    """Прозрачная полоса у края окна для ручного изменения размера.

    Не использует WinAPI: двигает QMainWindow через setGeometry, поэтому
    одинаково работает на Windows и в тестах под offscreen-платформой.
    """

    def __init__(self, window: QWidget, edges: Qt.Edge, cursor: Qt.CursorShape):
        super().__init__(window)
        self._window = window
        self._edges = edges
        self._start_geometry: QRect | None = None
        self._start_global: QPoint | None = None
        self.setCursor(cursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("background: transparent;")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start_geometry = self._window.geometry()
            self._start_global = event.globalPosition().toPoint()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._start_geometry is None or self._start_global is None:
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        delta = event.globalPosition().toPoint() - self._start_global
        geometry = self._resized_geometry(self._start_geometry, delta)
        if geometry != self._window.geometry():
            self._window.setGeometry(geometry)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._start_geometry = None
        self._start_global = None
        event.accept()

    def _resized_geometry(self, start: QRect, delta: QPoint) -> QRect:
        left, top = start.left(), start.top()
        right, bottom = start.right(), start.bottom()
        min_width = max(1, self._window.minimumWidth())
        min_height = max(1, self._window.minimumHeight())

        if self._edges & Qt.Edge.LeftEdge:
            left = min(left + delta.x(), right - min_width + 1)
        if self._edges & Qt.Edge.RightEdge:
            right = max(right + delta.x(), left + min_width - 1)
        if self._edges & Qt.Edge.TopEdge:
            top = min(top + delta.y(), bottom - min_height + 1)
        if self._edges & Qt.Edge.BottomEdge:
            bottom = max(bottom + delta.y(), top + min_height - 1)

        return QRect(QPoint(left, top), QPoint(right, bottom))


class MainDashboard(QMainWindow):
    """Главное окно: адаптивная сетка карточек и общий масштаб интерфейса."""

    def __init__(self):
        super().__init__()
        self.setObjectName("dashboard")
        self.setWindowTitle("Liquid Glass Dashboard")
        # Tool + StaysOnTop: окно не попадает в панель задач и всегда сверху;
        # Frameless убирает системную рамку. Сворачивание откатывает changeEvent.
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        # Прозрачность на всех уровнях: само окно, central widget и layout.
        self.setStyleSheet(
            "QMainWindow { background: transparent; } "
            "QWidget { background: transparent; }"
        )
        # Минимум небольшой: при нехватке места появляется прокрутка, а не обрезка.
        self.setMinimumSize(520, 420)

        self._blur_applied = False
        self._blur_hwnd = 0
        self._mask_size = None
        self._mode = "wide"
        self._scale = 1.0

        # QMainWindow без central widget на Windows может заливать фон чёрным.
        self.central_widget = QWidget(self)
        self.central_widget.setObjectName("centralWidget")
        self.central_widget.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )
        self.central_widget.setAutoFillBackground(False)
        self.central_widget.setStyleSheet("background: transparent;")
        self.setCentralWidget(self.central_widget)

        self.main_layout = QVBoxLayout(self.central_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        self._root = self.main_layout

        self.title_bar = TitleBar(self)
        self._root.addWidget(self.title_bar)

        # Прокрутка вместо обрезки: если окно меньше минимальных размеров сетки,
        # карточки остаются целыми, а не сжимаются до нечитаемого состояния.
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.viewport().setAutoFillBackground(False)
        self._scroll.viewport().setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground
        )

        self._content = QWidget()
        self._content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._content.setAutoFillBackground(False)

        self._grid = QGridLayout(self._content)
        self._grid.setContentsMargins(20, 8, 20, 20)
        self._grid.setSpacing(20)

        self.clock = ClockWidget()
        self.finance = FinanceWidget()
        self.system = SystemWidget()
        self.temperature = TempWidget()
        self.launcher = LauncherWidget()

        self._scroll.setWidget(self._content)
        self._root.addWidget(self._scroll, 1)
        self._build_grid("wide")

        # Мини-меню настроек: автозапуск и «поверх всех окон». Это дочерний
        # overlay, а не отдельное окно, иначе activateWindow() в event()
        # мгновенно отбирал бы у него фокус.
        self.settings_popup = SettingsPopup(self.central_widget)
        self.settings_popup.hide()
        self.settings_popup.startup_changed.connect(self._on_startup_checked)
        self.settings_popup.on_top_changed.connect(self._on_on_top_checked)

        # Прозрачные полосы по периметру: тянут окно через setGeometry.
        # В отличие от WinAPI-хуков, это не может уронить приложение на старте.
        self._resize_handles = [
            ResizeHandle(self, Qt.Edge.LeftEdge, Qt.CursorShape.SizeHorCursor),
            ResizeHandle(self, Qt.Edge.RightEdge, Qt.CursorShape.SizeHorCursor),
            ResizeHandle(self, Qt.Edge.TopEdge, Qt.CursorShape.SizeVerCursor),
            ResizeHandle(self, Qt.Edge.BottomEdge, Qt.CursorShape.SizeVerCursor),
            ResizeHandle(
                self,
                Qt.Edge.LeftEdge | Qt.Edge.TopEdge,
                Qt.CursorShape.SizeFDiagCursor,
            ),
            ResizeHandle(
                self,
                Qt.Edge.RightEdge | Qt.Edge.TopEdge,
                Qt.CursorShape.SizeBDiagCursor,
            ),
            ResizeHandle(
                self,
                Qt.Edge.LeftEdge | Qt.Edge.BottomEdge,
                Qt.CursorShape.SizeBDiagCursor,
            ),
            ResizeHandle(
                self,
                Qt.Edge.RightEdge | Qt.Edge.BottomEdge,
                Qt.CursorShape.SizeFDiagCursor,
            ),
        ]
        for handle in self._resize_handles:
            handle.raise_()

        # resizeEvent приходит на каждый пиксель — пересчитываем адаптив с задержкой.
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.setInterval(60)
        self._layout_timer.timeout.connect(self._apply_responsive)

        # Стартовый размер задаём после создания таймера: resizeEvent уже может
        # планировать пересчёт раскладки.
        self.resize(DESIGN_WIDTH, DESIGN_HEIGHT)

    def _build_grid(self, mode: str) -> None:
        """Раскладывает карточки: широкая сетка 3×2 или вертикальный стек."""
        cards = (
            self.clock,
            self.temperature,
            self.finance,
            self.system,
            self.launcher,
        )
        for card in cards:
            self._grid.removeWidget(card)
        for column in range(3):
            self._grid.setColumnStretch(column, 0)
        for row in range(5):
            self._grid.setRowStretch(row, 0)

        if mode == "wide":
            self._grid.addWidget(self.clock, 0, 0, 1, 2)
            self._grid.addWidget(self.temperature, 0, 2)
            self._grid.addWidget(self.finance, 1, 0)
            self._grid.addWidget(self.system, 1, 1)
            self._grid.addWidget(self.launcher, 1, 2)
            # Одинаковые stretch-факторы: ячейки делят пространство поровну.
            for column in range(3):
                self._grid.setColumnStretch(column, 1)
            for row in range(2):
                self._grid.setRowStretch(row, 1)
        else:
            for row, card in enumerate(cards):
                self._grid.addWidget(card, row, 0)
                self._grid.setRowStretch(row, 1)
            self._grid.setColumnStretch(0, 1)

    @staticmethod
    def _layout_mode(width: int, height: int) -> str:
        """Широкая сетка только для достаточно большого ландшафтного окна."""
        return "wide" if width >= 980 and width >= height * 1.15 else "stacked"

    @staticmethod
    def _compute_scale(width: int, height: int) -> float:
        """Коэффициент масштаба интерфейса относительно базовых 1240×800."""
        scale = min(width / DESIGN_WIDTH, height / DESIGN_HEIGHT)
        return max(MIN_SCALE, min(MAX_SCALE, scale))

    def _apply_responsive(self) -> None:
        width, height = self.width(), self.height()

        mode = self._layout_mode(width, height)
        if mode != self._mode:
            self._mode = mode
            self._build_grid(mode)
            # После смены раскладки возвращаемся к началу, чтобы не оказаться
            # в середине списка карточек.
            self._scroll.verticalScrollBar().setValue(0)

        scale = self._compute_scale(width, height)
        if abs(scale - self._scale) >= 0.02:
            self._scale = scale
            app = QApplication.instance()
            if app is not None:
                # Один пересчёт QSS масштабирует шрифты, отступы и радиусы.
                app.setStyleSheet(scaled_stylesheet(scale))
            self._apply_widget_scale(scale)

        # Часы: шрифт зависит от окна, а не от карточки, поэтому нет обратной
        # связи «шрифт → минимальная высота → шрифт».
        clock_px = max(30, min(160, int(min(width * 0.09, height * 0.13))))
        self.clock.set_time_font(clock_px)

    def _apply_widget_scale(self, scale: float) -> None:
        # Внешний layout строго без отступов: прозрачность не должна упираться
        # в цветную полосу по краям окна.
        self._root.setContentsMargins(0, 0, 0, 0)
        self._root.setSpacing(0)
        self._grid.setContentsMargins(
            max(8, round(20 * scale)),
            max(4, round(8 * scale)),
            max(8, round(20 * scale)),
            max(8, round(20 * scale)),
        )
        self._grid.setSpacing(max(8, round(20 * scale)))
        self.title_bar.apply_scale(scale)
        for card in (
            self.clock,
            self.finance,
            self.system,
            self.temperature,
            self.launcher,
        ):
            card.apply_scale(scale)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # После смены WindowStaysOnTopHint Qt пересоздаёт нативное окно,
        # поэтому акрил включаем заново, если handle изменился.
        hwnd = int(self.winId())
        if not self._blur_applied or hwnd != self._blur_hwnd:
            self._blur_applied = True
            self._blur_hwnd = hwnd
            enable_native_blur(self)
            self.update()
        # Первичная раскладка/масштаб после того, как окно получило размер.
        self._apply_responsive()

    def show_settings(self) -> None:
        """Показывает/скрывает меню под шестерёнкой как дочерний overlay."""
        popup = self.settings_popup
        if popup.isVisible():
            self.hide_settings()
            return

        on_top = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        popup.refresh(is_startup_enabled(), on_top)
        popup.adjustSize()

        gear = self.title_bar.settings_button
        # Позиция считается внутри central_widget: popup — его дочерний виджет.
        anchor = gear.mapTo(
            self.central_widget, QPoint(gear.width(), gear.height() + 8)
        )
        x = anchor.x() - popup.width()
        y = anchor.y()
        area = self.central_widget.rect()
        x = max(8, min(x, area.right() - popup.width() - 8))
        y = max(8, min(y, area.bottom() - popup.height() - 8))
        popup.move(x, y)
        popup.show()
        popup.raise_()

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def hide_settings(self) -> None:
        self.settings_popup.hide()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        """Закрывает меню кликом мимо него; шестерёнка закрывает его сама."""
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and self.settings_popup.isVisible()
            and hasattr(event, "globalPosition")
        ):
            point = event.globalPosition().toPoint()
            popup = self.settings_popup
            in_popup = popup.rect().contains(popup.mapFromGlobal(point))
            gear = self.title_bar.settings_button
            in_gear = gear.rect().contains(gear.mapFromGlobal(point))
            if not in_popup and not in_gear:
                self.hide_settings()
        return super().eventFilter(obj, event)

    def _on_startup_checked(self, enabled: bool) -> None:
        """Пишет/удаляет запись в реестре; при ошибке возвращает галочку."""
        if set_startup_enabled(enabled):
            return
        self.settings_popup.set_startup_checked(not enabled)

    def _on_on_top_checked(self, enabled: bool) -> None:
        self.set_always_on_top(enabled)

    def set_always_on_top(self, enabled: bool) -> None:
        """Включает/выключает WindowStaysOnTopHint, сохраняя позицию окна."""
        current = bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        if current == enabled:
            return
        self.hide_settings()
        geometry = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        # Смена флагов пересоздаёт нативное окно: сбрасываем кэш акрила/маски.
        self._blur_applied = False
        self._blur_hwnd = 0
        self._mask_size = None
        self.show()
        self.setGeometry(geometry)
        self.raise_()

    def changeEvent(self, event):
        # Запрещаем сворачивание: состояние Minimized не применяется.
        if event.type() == QEvent.Type.WindowStateChange:  # noqa: SIM102 — структура из ТЗ
            if self.windowState() & Qt.WindowState.WindowMinimized:
                event.ignore()
                # event.ignore() сам по себе не откатывает уже применённое
                # состояние, поэтому принудительно возвращаем Normal.
                self.setWindowState(
                    self.windowState() & ~Qt.WindowState.WindowMinimized
                )
                self.showNormal()
                self.raise_()
                self.activateWindow()
                return
        super().changeEvent(event)

    def event(self, event):
        # Клик по рабочему столу/другому окну присылает WindowDeactivate.
        # Возвращаем окно наверх и фокус, чтобы оно не исчезало и не терялось.
        if event.type() == QEvent.Type.WindowDeactivate:
            self.raise_()
            self.activateWindow()
            return True
        return super().event(event)

    def _position_resize_handles(self) -> None:
        """Раскладывает прозрачные полосы по краям и углам окна."""
        if not hasattr(self, "_resize_handles"):
            return
        width, height = self.width(), self.height()
        edge = 6
        corner = 10
        geometries = (
            (0, corner, edge, max(0, height - 2 * corner)),  # left
            (width - edge, corner, edge, max(0, height - 2 * corner)),  # right
            (corner, 0, max(0, width - 2 * corner), edge),  # top
            (corner, height - edge, max(0, width - 2 * corner), edge),  # bottom
            (0, 0, corner, corner),  # top-left
            (width - corner, 0, corner, corner),  # top-right
            (0, height - corner, corner, corner),  # bottom-left
            (width - corner, height - corner, corner, corner),  # bottom-right
        )
        for handle, geometry in zip(self._resize_handles, geometries):
            handle.setGeometry(*geometry)
            handle.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_resize_handles()
        # Меню позиционируется относительно шестерёнки: при resize прячем,
        # чтобы оно не оказалось в случайном месте.
        if hasattr(self, "settings_popup") and self.settings_popup.isVisible():
            self.hide_settings()
        # На Windows 10 окно скруглено маской — её нужно пересчитать под новый размер.
        radius = self.property("_roundMaskRadius")
        if radius and self._mask_size != self.size():
            self._mask_size = self.size()
            _apply_round_mask(self, int(radius))
        if hasattr(self, "_layout_timer"):
            self._layout_timer.start()

    def paintEvent(self, event) -> None:
        # Главное окно полностью прозрачное: фон не заливается цветом.
        # Размытие рабочего стола делает DWM (акрил), а "стекло" рисуют карточки.
        return

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        self.hide_settings()
        self.temperature.stop()
        super().closeEvent(event)

    def mousePressEvent(self, event) -> None:
        # Клик по пустому прозрачному месту окна не закрывает и не сворачивает
        # дашборд: событие просто поглощается, никаких действий не выполняем.
        event.accept()


def main() -> int:
    # Автозапуск можно включить/выключить без открытия окна — удобно для
    # установщика, ярлыка или скрипта первоначальной настройки.
    if "--install-autostart" in sys.argv:
        ok = add_to_startup()
        print("Автозапуск включён." if ok else "Не удалось включить автозапуск.")
        return 0 if ok else 1
    if "--remove-autostart" in sys.argv:
        ok = remove_from_startup()
        print("Автозапуск отключён." if ok else "Не удалось отключить автозапуск.")
        return 0 if ok else 1

    app = QApplication(sys.argv)
    app.setApplicationName("Liquid Glass Dashboard")
    app.setStyle("Fusion")

    # Иконка лежит в assets/; внутри .exe PyInstaller распаковывает её
    # в sys._MEIPASS, поэтому путь строится через resource_path().
    icon_path = resource_path("assets/app.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    if sys.platform == "win32":
        # Свой AppUserModelID — иначе Windows может показать иконку Python
        # вместо иконки приложения на панели задач.
        with contextlib.suppress(Exception):
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_NAME)

    font = QFont()
    font.setFamilies(["Segoe UI", "Inter", "Noto Sans", "DejaVu Sans"])
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(APP_QSS)

    window = MainDashboard()
    # Страховка: останавливаем поток температуры и при выходе без closeEvent.
    app.aboutToQuit.connect(window.temperature.stop)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
