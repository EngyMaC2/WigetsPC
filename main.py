#!/usr/bin/env python3
"""Liquid Glass Dashboard — единый дашборд для Windows на PyQt6.

Стиль "Liquid Glass": безрамочное окно с прозрачным фоном, системное размытие
(acrylic/DWM) и карточки из матового тёмного стекла со скруглёнными углами,
мягкими тенями и светлой рамкой-бликом.

Интерфейс адаптивный: широкая сетка 3×2 перестраивается в вертикальный стек,
шрифты/отступы/кнопки масштабируются вместе с окном, а при нехватке места
включается прозрачная прокрутка вместо обрезки карточек.

Дополнительно:
    * автозапуск через HKEY_CURRENT_USER\\...\\Run (переключатель в шапке);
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
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QRegularExpression,
    Qt,
    QThread,
    QTimer,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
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
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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

# Вся стилизация вынесена в QSS: карточки — полупрозрачное тёмное стекло
# (rgba(25, 25, 25, 0.65)), тонкие границы, крупные радиусы скругления.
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

/* Карточка из матового стекла: полупрозрачный фон, блик по рамке, радиус 20px */
QFrame#card {
    background-color: rgba(25, 25, 25, 0.65);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 20px;
}

QLabel#startupLabel {
    color: rgba(255, 255, 255, 0.45);
    font-size: 11px;
    font-weight: 500;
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

QPushButton#primaryButton {
    background-color: rgba(255, 255, 255, 0.14);
    border: 1px solid rgba(255, 255, 255, 0.20);
    border-radius: 12px;
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 600;
    padding: 10px 16px;
}
QPushButton#primaryButton:hover {
    background-color: rgba(255, 255, 255, 0.20);
}
QPushButton#primaryButton:pressed {
    background-color: rgba(255, 255, 255, 0.10);
}

QPushButton#windowButton {
    background: transparent;
    border: none;
    border-radius: 12px;
    color: #C8CFD8;
    font-size: 15px;
}
QPushButton#windowButton:hover {
    background-color: rgba(255, 255, 255, 0.12);
    color: #FFFFFF;
}
QPushButton#closeButton {
    background: transparent;
    border: none;
    border-radius: 12px;
    color: #C8CFD8;
    font-size: 17px;
}
QPushButton#closeButton:hover {
    background-color: #E5484D;
    color: #FFFFFF;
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
    """Windows 11: системный материал окна (acrylic) как запасной вариант."""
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

    # DWMWA_SYSTEMBACKDROP_TYPE = 38, DWMSBT_TRANSIENTWINDOW = 3 (акрил).
    # На Windows 10 такой атрибут неизвестен — DwmSetWindowAttribute вернёт ошибку.
    backdrop = ctypes.c_int(3)
    result = dwmapi.DwmSetWindowAttribute(
        ctypes.c_void_p(hwnd), 38, ctypes.byref(backdrop), ctypes.sizeof(backdrop)
    )
    return result == 0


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
    # alpha 0xC7 (~78%) и тёмно-серый тон 0x1E1E1E дают эффект матового стекла.
    policy = _AccentPolicy(4, 2, 0xC71E1E1E, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND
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
    """Включает настоящее размытие фона. Возвращает True при успехе.

    Если эффект недоступен (не Windows, старая сборка, отключён композитор),
    дашборд отрисует собственный градиентный фон — см. MainDashboard.paintEvent.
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
    """Карточка из матового стекла с мягкой тенью и заголовком."""

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._radius = 20

        # Тень чёрного цвета с размытием 20px и смещением 0,0: карточка "парит"
        # над рабочим столом, не смещаясь визуально ни в одну сторону.
        apply_shadow(self, blur=20, offset=(0, 0), alpha=160)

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

    def apply_scale(self, scale: float) -> None:
        """Масштабирует внутренние отступы карточки под размер окна."""
        self._radius = max(10, round(20 * scale))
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
        # Здесь добавляем полупрозрачный градиент-блик: верх карточки светлее,
        # к середине он растворяется — это и даёт ощущение объёмного стекла.
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        radius = max(6.0, self._radius - 1.0)
        path.addRoundedRect(
            QRectF(self.rect()).adjusted(1, 1, -1, -1), radius, radius
        )
        sheen = QLinearGradient(0, 0, 0, self.height())
        sheen.setColorAt(0.0, QColor(255, 255, 255, 16))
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
        self.setFixedSize(50, 50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tooltip)
        self.clicked.connect(callback)

    def apply_scale(self, scale: float) -> None:
        """Круглая кнопка и её иконка масштабируются вместе с окном."""
        size = max(30, round(50 * scale))
        self.setFixedSize(size, size)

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

        elif self._kind == "terminal":  # терминал
            body = QRectF(r.left() + w * 0.10, r.top() + h * 0.12, w * 0.80, h * 0.76)
            painter.drawRoundedRect(body, 3.0, 3.0)
            painter.drawLine(
                QPointF(body.left() + w * 0.20, cy - h * 0.12),
                QPointF(body.left() + w * 0.33, cy),
            )
            painter.drawLine(
                QPointF(body.left() + w * 0.20, cy + h * 0.12),
                QPointF(body.left() + w * 0.33, cy),
            )
            painter.drawLine(
                QPointF(body.left() + w * 0.43, cy + h * 0.14),
                QPointF(body.right() - w * 0.16, cy + h * 0.14),
            )


class ToggleSwitch(QAbstractButton):
    """Компактный переключатель-пилюля (автозапуск) с анимацией бегунка."""

    def __init__(self, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._offset = 1.0 if checked else 0.0

        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        super().setChecked(checked)

    def apply_scale(self, scale: float) -> None:
        """Переключатель уменьшается/увеличивается вместе с шапкой."""
        self.setFixedSize(
            max(30, round(42 * scale)), max(18, round(24 * scale))
        )

    def setChecked(self, checked: bool) -> None:
        super().setChecked(checked)
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = max(0.0, min(1.0, float(value)))
        self.update()

    offset = pyqtProperty(float, fget=_get_offset, fset=_set_offset)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.35)

        width, height = self.width(), self.height()
        radius = height / 2.0
        track = QColor(52, 211, 153) if self.isChecked() else QColor(255, 255, 255, 34)
        painter.setPen(QPen(QColor(255, 255, 255, 46), 1))
        painter.setBrush(track)
        painter.drawRoundedRect(
            QRectF(0.5, 0.5, width - 1, height - 1), radius, radius
        )

        margin = 3.0
        knob_size = height - margin * 2
        knob_x = margin + self._offset * (width - margin * 2 - knob_size)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.drawEllipse(QRectF(knob_x, margin, knob_size, knob_size))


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

        self._button = QPushButton("Рассчитать")
        self._button.setObjectName("primaryButton")
        self._button.setCursor(Qt.CursorShape.PointingHandCursor)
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


def open_terminal() -> None:
    if sys.platform == "win32":
        # Windows Terminal есть не везде — откатываемся на классический cmd.
        if not _spawn(["wt.exe"]):
            _spawn(["cmd.exe"])
    else:
        _spawn(["x-terminal-emulator"])


# ---------------------------------------------------------------------------
# Автозапуск в Windows (реестр HKCU\...\Run)
# ---------------------------------------------------------------------------

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_REG_VALUE_NAME = "LiquidGlassWidget"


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
        ("terminal", "Терминал", open_terminal),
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

        # Переключатель автозапуска: состояние читаем прямо из реестра.
        self.startup_label = QLabel("Автозапуск")
        self.startup_label.setObjectName("startupLabel")
        apply_shadow(self.startup_label, blur=8, alpha=170)
        self.startup_toggle = ToggleSwitch(is_startup_enabled())
        apply_shadow(self.startup_toggle, blur=8, alpha=120)
        self.startup_toggle.setAccessibleName("Автозапуск")
        if winreg is None:
            self.startup_toggle.setEnabled(False)
            self.startup_label.setEnabled(False)
            self.startup_toggle.setToolTip("Автозапуск доступен только в Windows")
        else:
            self.startup_toggle.setToolTip(
                "Запускать дашборд при входе в Windows (HKCU\\...\\Run)"
            )
            self.startup_toggle.toggled.connect(self._on_startup_toggled)
        layout.addWidget(self.startup_label)
        layout.addWidget(self.startup_toggle)

        minimize = QPushButton("—")
        minimize.setObjectName("windowButton")
        minimize.setFixedSize(32, 26)
        minimize.setCursor(Qt.CursorShape.PointingHandCursor)
        minimize.setToolTip("Свернуть")
        minimize.clicked.connect(self._window.showMinimized)
        layout.addWidget(minimize)
        self._minimize = minimize

        close = QPushButton("×")
        close.setObjectName("closeButton")
        close.setFixedSize(32, 26)
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.setToolTip("Закрыть")
        close.clicked.connect(self._window.close)
        layout.addWidget(close)
        self._close = close

    def apply_scale(self, scale: float) -> None:
        """Шапка, переключатель и кнопки масштабируются вместе с окном."""
        self.setFixedHeight(max(36, round(54 * scale)))
        self._layout.setContentsMargins(
            max(4, round(10 * scale)),
            max(8, round(20 * scale)),
            0,
            max(2, round(4 * scale)),
        )
        self._layout.setSpacing(max(2, round(6 * scale)))
        width = max(22, round(32 * scale))
        height = max(18, round(26 * scale))
        self._minimize.setFixedSize(width, height)
        self._close.setFixedSize(width, height)
        self.startup_toggle.apply_scale(scale)

    def _on_startup_toggled(self, enabled: bool) -> None:
        """Пишет/удаляет запись в реестре и откатывает переключатель при ошибке."""
        if set_startup_enabled(enabled):
            return
        self.startup_toggle.blockSignals(True)
        self.startup_toggle.setChecked(not enabled)
        self.startup_toggle.blockSignals(False)
        self.startup_toggle.setToolTip("Не удалось изменить автозапуск")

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


class MainDashboard(QWidget):
    """Главное окно: адаптивная сетка карточек и общий масштаб интерфейса."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Liquid Glass Dashboard")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # Минимум небольшой: при нехватке места появляется прокрутка, а не обрезка.
        self.setMinimumSize(520, 420)

        self._blur_applied = False
        self._mask_size = None
        self._mode = "wide"
        self._scale = 1.0

        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(28, 0, 28, 28)
        self._root.setSpacing(18)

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
        self._grid.setContentsMargins(10, 10, 10, 10)
        self._grid.setSpacing(20)

        self.clock = ClockWidget()
        self.finance = FinanceWidget()
        self.system = SystemWidget()
        self.temperature = TempWidget()
        self.launcher = LauncherWidget()

        self._scroll.setWidget(self._content)
        self._root.addWidget(self._scroll, 1)
        self._build_grid("wide")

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
        self._root.setContentsMargins(
            max(10, round(28 * scale)),
            0,
            max(10, round(28 * scale)),
            max(10, round(28 * scale)),
        )
        self._root.setSpacing(max(6, round(18 * scale)))
        self._grid.setContentsMargins(
            *([max(4, round(10 * scale))] * 4)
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
        if not self._blur_applied:
            self._blur_applied = True
            # Вызывается после создания нативного окна (winId уже существует).
            enable_native_blur(self)
            self.update()
        # Первичная раскладка/масштаб после того, как окно получило размер.
        self._apply_responsive()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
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
        self.temperature.stop()
        super().closeEvent(event)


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
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "LiquidGlassWidget"
            )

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
