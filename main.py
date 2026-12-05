#!/usr/bin/env python3
"""Liquid Glass Dashboard — набор независимых виджетов для Windows на PyQt6.

Стиль "Liquid Glass": каждое окно полностью прозрачное, безрамочное, с
системным размытием рабочего стола (Acrylic/Mica через ctypes/DWM). Карточки
из матового тёмного стекла имеют скруглённые углы, мягкую тень и светлую
рамку-блик.

Каждый виджет — отдельное окно: его можно двигать за шапку, закреплять поверх
остальных окон, растягивать за любой край или угол и скрывать. Список виджетов
читается из папки widgets/: новый .py-файл автоматически появляется в меню.
Главное меню позволяет включать виджеты, выбирать тему, обновлять папку и
уходить в системный трей.

Дополнительно:
    * автозапуск HKCU\\...\\Run и переключатель «поверх всех окон»;
    * потеря фокуса и клик по прозрачной области не закрывают окно;
    * сборка в один .exe через PyInstaller (см. build.bat), ресурсы ищутся
      с учётом sys._MEIPASS.
"""

from __future__ import annotations

import calendar as calendar_module
import contextlib
import ctypes
import importlib.util
import math
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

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
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QRegularExpression,
    QSettings,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QRadialGradient,
    QRegion,
    QRegularExpressionValidator,
)
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

# Плагины в папке widgets/ импортируют общий API по имени liquid_api.
# При запуске main.py как скрипта его модуль называется __main__, поэтому
# публикуем текущий модуль под стабильным именем — без второго экземпляра классов.
sys.modules.setdefault("liquid_api", sys.modules[__name__])

# ---------------------------------------------------------------------------
# Палитра и таблица стилей
# ---------------------------------------------------------------------------

COLOR_TEXT = "#E6E8EB"
COLOR_MUTED = "#98A0AA"
COLOR_GREEN = QColor(52, 211, 153)
COLOR_YELLOW = QColor(251, 191, 36)
COLOR_RED = QColor(248, 113, 113)


@dataclass(frozen=True)
class Theme:
    """Один современный стиль жидкого стекла.

    ``style`` отвечает за фактуру поверхности, ``hover_effect`` — за характер
    анимации при наведении. Цвета намеренно нейтральные: темы различаются
    материалом и движением, а не цветной заливкой.
    """

    id: str
    name: str
    text: str
    muted: str
    title: str
    secondary: str
    accent: str
    accent_border: str
    input_bg: str
    input_border: str
    card: QColor
    hover: QColor
    border: QColor
    hover_border: QColor
    sheen_alpha: int
    style: str = "frost"
    hover_effect: str = "sheen"
    hover_duration: int = 260


THEMES: dict[str, Theme] = {
    "frost": Theme(
        id="frost",
        name="Морозное стекло",
        text="#F2F5F8",
        muted="#A8B0BA",
        title="#FFFFFF",
        secondary="#D2D8E0",
        accent="#BFD8FF",
        accent_border="rgba(191, 216, 255, 0.78)",
        input_bg="rgba(255, 255, 255, 0.07)",
        input_border="rgba(255, 255, 255, 0.13)",
        card=QColor(18, 20, 26, 168),
        hover=QColor(44, 48, 58, 196),
        border=QColor(255, 255, 255, 38),
        hover_border=QColor(255, 255, 255, 64),
        sheen_alpha=24,
        style="frost",
        hover_effect="sheen",
        hover_duration=280,
    ),
    "crystal": Theme(
        id="crystal",
        name="Кристалл",
        text="#EFF7FF",
        muted="#A6B8CA",
        title="#FFFFFF",
        secondary="#D2E4F2",
        accent="#CFE6FF",
        accent_border="rgba(207, 230, 255, 0.82)",
        input_bg="rgba(210, 235, 255, 0.07)",
        input_border="rgba(220, 242, 255, 0.16)",
        card=QColor(12, 16, 24, 150),
        hover=QColor(34, 44, 58, 184),
        border=QColor(210, 230, 255, 52),
        hover_border=QColor(230, 244, 255, 96),
        sheen_alpha=30,
        style="crystal",
        hover_effect="glint",
        hover_duration=180,
    ),
    "smoke": Theme(
        id="smoke",
        name="Дымчатое стекло",
        text="#F5F1EC",
        muted="#B8AFA5",
        title="#FFFFFF",
        secondary="#DDD5CC",
        accent="#D8D0C4",
        accent_border="rgba(216, 208, 196, 0.76)",
        input_bg="rgba(255, 245, 235, 0.06)",
        input_border="rgba(255, 245, 235, 0.12)",
        card=QColor(20, 18, 20, 178),
        hover=QColor(46, 42, 44, 204),
        border=QColor(255, 245, 235, 34),
        hover_border=QColor(255, 245, 235, 70),
        sheen_alpha=18,
        style="smoke",
        hover_effect="glow",
        hover_duration=340,
    ),
    "ripple": Theme(
        id="ripple",
        name="Роса",
        text="#ECFFFF",
        muted="#A4C9C8",
        title="#FFFFFF",
        secondary="#C9E8E5",
        accent="#A8E4E0",
        accent_border="rgba(168, 228, 224, 0.78)",
        input_bg="rgba(190, 255, 250, 0.06)",
        input_border="rgba(200, 255, 250, 0.14)",
        card=QColor(12, 24, 28, 160),
        hover=QColor(32, 54, 60, 194),
        border=QColor(180, 235, 240, 44),
        hover_border=QColor(200, 255, 250, 78),
        sheen_alpha=22,
        style="ripple",
        hover_effect="ripple",
        hover_duration=430,
    ),
    "pearl": Theme(
        id="pearl",
        name="Перламутр",
        text="#F8F4FF",
        muted="#B8AFC8",
        title="#FFFFFF",
        secondary="#DDD4EA",
        accent="#E8E2F5",
        accent_border="rgba(232, 226, 245, 0.80)",
        input_bg="rgba(240, 235, 255, 0.07)",
        input_border="rgba(245, 240, 255, 0.15)",
        card=QColor(26, 24, 32, 162),
        hover=QColor(52, 48, 62, 196),
        border=QColor(240, 235, 255, 42),
        hover_border=QColor(250, 245, 255, 76),
        sheen_alpha=28,
        style="pearl",
        hover_effect="wave",
        hover_duration=360,
    ),
}

DEFAULT_THEME_ID = "frost"

# Имя приложения: значение в реестре автозапуска и AppUserModelID Windows.
# Сборка: pyinstaller --noconsole --onefile --name="LiquidWidgets" main.py
APP_NAME = "LiquidWidgets"

# Нативное размытие DWM на части сборок Windows заливает прозрачное окно
# чёрным прямоугольником. По умолчанию оставляем фон полностью прозрачным:
# стекло карточки и так полупрозрачное. Включить эксперимент можно явно:
#   set LIQUID_GLASS_BLUR=1
NATIVE_BLUR_ENABLED = os.environ.get("LIQUID_GLASS_BLUR", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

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
    font-size: 17px;
}
QLabel#bigValue {
    color: #FFFFFF;
    font-size: 40px;
    font-weight: 300;
}
QLabel#heroValue {
    color: #FFFFFF;
    font-size: 32px;
    font-weight: 300;
}
QLabel#valueMedium {
    color: #FFFFFF;
    font-size: 22px;
    font-weight: 300;
}
QLabel#heroUnit {
    color: #98A0AA;
    font-size: 12px;
}
QLabel#dataValue {
    color: #FFFFFF;
    font-size: 14px;
    font-weight: 600;
}
QLabel#dataCaption {
    color: #98A0AA;
    font-size: 11px;
}
QLabel#positive {
    color: #34D399;
    font-size: 12px;
    font-weight: 600;
}
QLabel#negative {
    color: #F87171;
    font-size: 12px;
    font-weight: 600;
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

QComboBox {
    background-color: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 10px;
    color: #FFFFFF;
    padding: 6px 10px;
    font-size: 13px;
}
QComboBox::drop-down {
    border: none;
    width: 20px;
}
QComboBox QAbstractItemView {
    background-color: rgba(24, 24, 28, 0.96);
    color: #E6E8EB;
    border: 1px solid rgba(255, 255, 255, 0.12);
    selection-background-color: rgba(120, 180, 255, 0.35);
    padding: 4px;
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

QLabel#calendarTitle {
    color: #FFFFFF;
    font-size: 17px;
    font-weight: 600;
}
QLabel#calendarWeekday {
    color: #98A0AA;
    font-size: 11px;
    font-weight: 600;
}
QPushButton#calendarNav,
QPushButton#calendarClock {
    background-color: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 8px;
    color: #E6E8EB;
    font-size: 12px;
    padding: 3px 8px;
}
QPushButton#calendarNav:hover,
QPushButton#calendarClock:hover {
    background-color: rgba(255, 255, 255, 0.12);
}
QPushButton#careerChip {
    background-color: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 9px;
    color: #C8CFD8;
    font-size: 11px;
    padding: 5px 8px;
}
QPushButton#careerChip:hover {
    background-color: rgba(255, 255, 255, 0.13);
}
QPushButton#careerChip:checked {
    background-color: rgba(140, 194, 255, 0.24);
    border: 1px solid rgba(140, 194, 255, 0.65);
    color: #FFFFFF;
}
QPushButton#calendarDay {
    background: transparent;
    border: none;
    border-radius: 8px;
    color: #E6E8EB;
    font-size: 12px;
    padding: 0px;
    min-width: 0px;
    min-height: 0px;
}
QPushButton#calendarDay:hover {
    background-color: rgba(255, 255, 255, 0.10);
}
QPushButton#calendarDay[selected="true"] {
    background-color: rgba(140, 194, 255, 0.28);
}
QPushButton#calendarDay[today="true"] {
    color: #8CC2FF;
    font-weight: 700;
    border: 1px solid rgba(140, 194, 255, 0.75);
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


def theme_stylesheet(scale: float, theme: Theme) -> str:
    """Масштабирует QSS и подменяет нейтральные цвета на цвета темы."""
    qss = scaled_stylesheet(scale)
    accent = QColor(theme.accent)
    accent_rgba = f"rgba({accent.red()}, {accent.green()}, {accent.blue()}, 0.28)"
    replacements = {
        "#E6E8EB": theme.text,
        "#F5F7FA": theme.title,
        "#98A0AA": theme.muted,
        "#C8CFD8": theme.secondary,
        "#A6AEB8": theme.muted,
        "#9AA3AE": theme.muted,
        "#FFFFFF": theme.title,
        "rgba(255, 255, 255, 0.06)": theme.input_bg,
        "rgba(255, 255, 255, 0.09)": theme.input_bg,
        "rgba(255, 255, 255, 0.10)": theme.input_border,
        "rgba(130, 180, 255, 0.65)": theme.accent_border,
        "rgba(120, 180, 255, 0.45)": theme.accent_border,
        "rgba(140, 194, 255, 0.28)": accent_rgba,
        "rgba(140, 194, 255, 0.75)": theme.accent_border,
        "#8CC2FF": theme.accent,
    }
    for source, target in replacements.items():
        qss = qss.replace(source, target)
    return qss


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


class TextFetcher(QObject):
    """Асинхронно скачивает текст по URL через QtNetwork.

    Сетевые виджеты не должны блокировать GUI-поток: QNetworkAccessManager
    отдаёт ответ через сигнал, а таймаут защищает от «зависшего» запроса.
    """

    text_ready = pyqtSignal(str)
    bytes_ready = pyqtSignal(bytes)
    failed = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._manager = QNetworkAccessManager(self)

    def get(
        self,
        url: str,
        timeout_ms: int = 12000,
        encoding: str = "utf-8",
        user_agent: str | None = None,
    ) -> None:
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(
            b"User-Agent",
            (
                user_agent
                or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "LiquidGlassWidgets/1.0"
            ).encode("utf-8"),
        )
        request.setAttribute(
            QNetworkRequest.Attribute.RedirectPolicyAttribute,
            QNetworkRequest.RedirectPolicy.NoLessSafeRedirectPolicy,
        )
        reply = self._manager.get(request)
        reply.setProperty("liquid_encoding", encoding)
        timer = QTimer(reply)
        timer.setSingleShot(True)
        timer.timeout.connect(reply.abort)
        timer.start(max(1000, timeout_ms))
        reply.finished.connect(lambda: self._finish(reply))

    def _finish(self, reply: QNetworkReply) -> None:
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.failed.emit(reply.errorString())
                return
            raw = bytes(reply.readAll())
            encoding = str(reply.property("liquid_encoding") or "utf-8")
            self.bytes_ready.emit(raw)
            self.text_ready.emit(raw.decode(encoding, "replace"))
        finally:
            reply.deleteLater()


class MiniChart(QWidget):
    """Компактный график без внешних зависимостей.

    Поддерживает одну или две линии, пунктирный прогноз, подписи по краям и
    лёгкую заливку под первой линией. Высота тянется, поэтому график не
    обрезается при изменении размера карточки.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._series: list[dict] = []
        self._labels: list[str] = []
        self._show_legend = False
        self._muted = QColor("#98A0AA")
        self._grid = QColor(255, 255, 255, 22)
        self.setMinimumHeight(72)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_theme(self, theme: Theme) -> None:
        self._muted = QColor(theme.muted)
        self.update()

    def set_series(
        self,
        series: list[dict],
        labels: list[str] | None = None,
        show_legend: bool = False,
    ) -> None:
        self._series = series
        self._labels = list(labels or [])
        self._show_legend = show_legend
        self.update()

    def paintEvent(self, event) -> None:
        if not self._series:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 4, -2, -2)
        legend_h = 16.0 if getattr(self, "_show_legend", False) else 0.0
        plot = rect.adjusted(0, legend_h, 0, -18)
        if plot.width() <= 4 or plot.height() <= 4:
            return

        values = [value for series in self._series for value in series["values"]]
        if not values:
            return
        low, high = min(values), max(values)
        if abs(high - low) < 1e-9:
            high += 1.0
            low -= 1.0
        padding = (high - low) * 0.12
        low -= padding
        high += padding

        # Горизонтальная сетка: 4 линии, без «тяжёлых» осей Qt.
        painter.setPen(QPen(self._grid, 1))
        for index in range(4):
            y = plot.top() + plot.height() * index / 3
            painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))

        count = max(len(series["values"]) for series in self._series)
        count = max(count, 2)

        def point(series_index: int, value_index: int, value: float) -> QPointF:
            x = plot.left() + plot.width() * value_index / (count - 1)
            y = plot.bottom() - plot.height() * (value - low) / (high - low)
            return QPointF(x, y)

        for series in self._series:
            values = series["values"]
            if not values:
                continue
            color = QColor(series["color"])
            path = QPainterPath()
            points = [point(0, index, value) for index, value in enumerate(values)]
            path.moveTo(points[0])
            for item in points[1:]:
                path.lineTo(item)

            if series.get("fill") and len(points) > 1:
                area = QPainterPath(path)
                area.lineTo(points[-1].x(), plot.bottom())
                area.lineTo(points[0].x(), plot.bottom())
                area.closeSubpath()
                top_color = QColor(color)
                top_color.setAlpha(60)
                bottom_color = QColor(color)
                bottom_color.setAlpha(0)
                gradient = QLinearGradient(0, plot.top(), 0, plot.bottom())
                gradient.setColorAt(0.0, top_color)
                gradient.setColorAt(1.0, bottom_color)
                painter.fillPath(area, gradient)

            pen = QPen(color, 2.0)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            if series.get("dashed"):
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

            painter.setPen(QPen(color, 1.5))
            painter.setBrush(color)
            painter.drawEllipse(points[-1], 2.5, 2.5)

        if self._labels:
            painter.setPen(self._muted)
            font = QFont(self.font())
            font.setPixelSize(9)
            painter.setFont(font)
            label_count = min(len(self._labels), count)
            for index in range(label_count):
                if label_count > 4 and index not in (0, label_count - 1):
                    continue
                x = plot.left() + plot.width() * index / max(1, count - 1)
                text = self._labels[index]
                if index == 0:
                    label_rect = QRectF(plot.left(), plot.bottom() + 2, 80, 14)
                    alignment = Qt.AlignmentFlag.AlignLeft
                elif index == label_count - 1:
                    label_rect = QRectF(plot.right() - 80, plot.bottom() + 2, 80, 14)
                    alignment = Qt.AlignmentFlag.AlignRight
                else:
                    label_rect = QRectF(x - 40, plot.bottom() + 2, 80, 14)
                    alignment = Qt.AlignmentFlag.AlignHCenter
                painter.drawText(
                    label_rect,
                    alignment | Qt.AlignmentFlag.AlignTop,
                    text,
                )

        if getattr(self, "_show_legend", False):
            x = plot.left()
            painter.setFont(QFont(self.font()))
            for series in self._series:
                color = QColor(series["color"])
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(color)
                painter.drawEllipse(QPointF(x + 3, rect.top() + 6), 3, 3)
                painter.setPen(self._muted)
                text = series.get("label", "")
                painter.drawText(
                    QRectF(x + 10, rect.top(), 90, 14),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    text,
                )
                x += 20 + painter.fontMetrics().horizontalAdvance(text)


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


def clear_window_background(window: QWidget) -> None:
    """Явно заливает фон top-level окна прозрачным цветом.

    На Windows одного WA_TranslucentBackground иногда недостаточно: если
    paintEvent ничего не рисует, непрозрачный буфер может остаться чёрным.
    CompositionMode_Source заменяет пиксели, а не смешивает их с чёрным.
    """
    painter = QPainter(window)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
    painter.fillRect(window.rect(), Qt.GlobalColor.transparent)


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

    # GradientColor задаётся в формате ABGR (0xAABBGGRR). Нулевая альфа и
    # ACCENT_ENABLE_BLURBEHIND дают только размытие без тёмного прямоугольника
    # вокруг карточки; сам тёмный тон рисует GlassCard.
    policy = _AccentPolicy(3, 2, 0x00000000, 0)  # ACCENT_ENABLE_BLURBEHIND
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

    По умолчанию выключено: на некоторых Windows-сборках DWM заливает
    прозрачное окно чёрным. Включается переменной окружения
    ``LIQUID_GLASS_BLUR=1``. При выключенном размытии окно остаётся полностью
    прозрачным, а тёмное стекло рисует только GlassCard.
    """
    if not NATIVE_BLUR_ENABLED or sys.platform != "win32":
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


_ORPHAN_THREADS: set[QThread] = set()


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
        if self.wait(3000):
            return
        # WMI иногда отвечает дольше таймаута. Не позволяем окну уничтожить
        # работающий QThread: отвязываем его и держим ссылку до finished.
        self.setParent(None)
        _ORPHAN_THREADS.add(self)
        self.finished.connect(lambda w=self: _ORPHAN_THREADS.discard(w))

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
    """Карточка из матового стекла с разными hover-анимациями.

    Темы различаются не цветом, а фактурой стекла (``style``) и характером
    движения при наведении (``hover_effect``). Общий прогресс ``hoverProgress``
    плавно меняется 0..1, а каждый стиль использует его по-своему: блик,
    кристаллический отблеск, мягкое свечение, круги на воде или волну.
    """

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._theme = THEMES[DEFAULT_THEME_ID]
        self._base_color = QColor(self._theme.card)
        self._hover_color = QColor(self._theme.hover)
        self._base_border = QColor(self._theme.border)
        self._hover_border = QColor(self._theme.hover_border)
        self._accent = QColor(self._theme.accent)
        self._style = self._theme.style
        self._hover_effect = self._theme.hover_effect
        self._radius = 20
        self._shadow_base = 30.0
        self._hover = 0.0
        self._hover_target = 0.0
        self._hover_pos = QPointF(-1.0, -1.0)

        # Чёрная тень с размытием 30px и смещением 0,0: карточка "парит"
        # над рабочим столом, не смещаясь визуально ни в одну сторону.
        self._shadow = QGraphicsDropShadowEffect(self)
        self._shadow.setBlurRadius(self._shadow_base)
        self._shadow.setOffset(0, 0)
        self._shadow.setColor(QColor(0, 0, 0, 170))
        self.setGraphicsEffect(self._shadow)

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(self._theme.hover_duration)
        self._hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 12, 20, 18)
        self.body.setSpacing(10)

        self.header = CardHeader(title, self)
        self.title_label = self.header.title_label
        self.body.addWidget(self.header)

    def set_theme(self, theme: Theme) -> None:
        """Применяет стиль стекла и длительность его hover-анимации."""
        self._theme = theme
        self._base_color = QColor(theme.card)
        self._hover_color = QColor(theme.hover)
        self._base_border = QColor(theme.border)
        self._hover_border = QColor(theme.hover_border)
        self._accent = QColor(theme.accent)
        self._style = theme.style
        self._hover_effect = theme.hover_effect
        self._hover_anim.setDuration(theme.hover_duration)
        self.update()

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
        elif event.type() == QEvent.Type.MouseMove:
            self._update_hover_pos()
            self.update()
        elif event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            # Ждём, пока Qt обновит положение курсора, и проверяем геометрию.
            QTimer.singleShot(0, self._sync_hover)
        return super().eventFilter(obj, event)

    def enterEvent(self, event) -> None:
        self._update_hover_pos()
        self._set_hover_target(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        QTimer.singleShot(0, self._sync_hover)
        super().leaveEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self._hover_pos = event.position()
        self.update()
        super().mouseMoveEvent(event)

    def _update_hover_pos(self) -> None:
        pos = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(pos):
            self._hover_pos = QPointF(pos)

    def _sync_hover(self) -> None:
        inside = self.rect().contains(self.mapFromGlobal(QCursor.pos()))
        if inside:
            self._update_hover_pos()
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
            max(8, round(20 * scale)),
            max(6, round(12 * scale)),
            max(8, round(20 * scale)),
            max(8, round(18 * scale)),
        )
        self.body.setSpacing(max(4, round(10 * scale)))
        self.header.apply_scale(scale)

    @staticmethod
    def _with_alpha(color: QColor, alpha: int) -> QColor:
        result = QColor(color)
        result.setAlpha(max(0, min(255, int(alpha))))
        return result

    def _hover_center(self, rect: QRectF) -> QPointF:
        if self._hover_pos.x() >= 0:
            return self._hover_pos
        return rect.center()

    def _paint_surface(
        self, painter: QPainter, rect: QRectF, path: QPainterPath, background: QColor
    ) -> None:
        painter.save()
        painter.setClipPath(path)

        if self._style == "crystal":
            glass = QLinearGradient(rect.topLeft(), rect.bottomRight())
            glass.setColorAt(0.0, background.lighter(132))
            glass.setColorAt(0.42, background)
            glass.setColorAt(1.0, background.darker(120))
            painter.fillRect(rect, glass)
            edge = QLinearGradient(rect.topLeft(), rect.bottomRight())
            edge.setColorAt(0.0, QColor(255, 255, 255, 0))
            edge.setColorAt(0.32, QColor(255, 255, 255, 28))
            edge.setColorAt(0.5, QColor(255, 255, 255, 0))
            painter.fillRect(rect, edge)
        elif self._style == "smoke":
            glass = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.72)
            glass.setColorAt(0.0, background.lighter(114))
            glass.setColorAt(0.55, background)
            glass.setColorAt(1.0, background.darker(116))
            painter.fillRect(rect, glass)
        elif self._style == "ripple":
            center = self._hover_center(rect)
            glass = QRadialGradient(center, max(rect.width(), rect.height()) * 0.8)
            glass.setColorAt(0.0, background.lighter(118))
            glass.setColorAt(0.6, background)
            glass.setColorAt(1.0, background.darker(108))
            painter.fillRect(rect, glass)
        elif self._style == "pearl":
            glass = QLinearGradient(rect.topLeft(), rect.bottomRight())
            glass.setColorAt(0.0, background.lighter(112))
            glass.setColorAt(0.38, background)
            glass.setColorAt(0.7, background.lighter(104))
            glass.setColorAt(1.0, background.darker(108))
            painter.fillRect(rect, glass)
            iridescence = QLinearGradient(rect.topLeft(), rect.bottomRight())
            iridescence.setColorAt(0.0, QColor(255, 238, 248, 10))
            iridescence.setColorAt(0.5, QColor(235, 245, 255, 8))
            iridescence.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, iridescence)
        else:
            glass = QLinearGradient(0.0, rect.top(), 0.0, rect.bottom())
            glass.setColorAt(0.0, background.lighter(112))
            glass.setColorAt(0.55, background)
            glass.setColorAt(1.0, background.darker(110))
            painter.fillRect(rect, glass)

        # Общий верхний блик: у всех стилей стекло чуть светлее сверху.
        sheen = QLinearGradient(0.0, rect.top(), 0.0, rect.bottom())
        sheen.setColorAt(
            0.0,
            QColor(255, 255, 255, round(self._theme.sheen_alpha + 10 * self._hover)),
        )
        sheen.setColorAt(0.48, QColor(255, 255, 255, 0))
        painter.fillRect(rect, sheen)
        painter.restore()

    def _paint_hover_effect(
        self, painter: QPainter, rect: QRectF, path: QPainterPath
    ) -> None:
        t = self._hover
        if t <= 0.002:
            return
        painter.save()
        painter.setClipPath(path)
        max_dim = max(rect.width(), rect.height())
        center = self._hover_center(rect)

        if self._hover_effect == "sheen":
            # Морозное стекло: по диагонали проходит мягкая световая полоса.
            pos = 0.12 + 0.76 * t
            band = QLinearGradient(rect.topLeft(), rect.bottomRight())
            band.setColorAt(0.0, QColor(255, 255, 255, 0))
            left = max(0.0, pos - 0.18)
            right = min(1.0, pos + 0.18)
            if left > 0.0:
                band.setColorAt(left, QColor(255, 255, 255, 0))
            band.setColorAt(pos, QColor(255, 255, 255, round(86 * t)))
            if right < 1.0:
                band.setColorAt(right, QColor(255, 255, 255, 0))
            band.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, band)

        elif self._hover_effect == "glint":
            # Кристалл: отблеск скользит по верхней кромке, кромка ярче.
            glint_center = QPointF(
                rect.left() + rect.width() * (0.12 + 0.72 * t),
                rect.top() + rect.height() * (0.12 + 0.08 * t),
            )
            glint = QRadialGradient(glint_center, max_dim * (0.1 + 0.46 * t))
            glint.setColorAt(0.0, QColor(255, 255, 255, round(110 * t)))
            glint.setColorAt(0.35, QColor(225, 242, 255, round(48 * t)))
            glint.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, glint)
            streak = QLinearGradient(rect.topLeft(), rect.bottomRight())
            streak.setColorAt(0.0, QColor(255, 255, 255, 0))
            streak.setColorAt(0.42, QColor(255, 255, 255, round(58 * t)))
            streak.setColorAt(0.55, QColor(255, 255, 255, 0))
            painter.fillRect(rect, streak)

        elif self._hover_effect == "glow":
            # Дым: мягкое облако света следует за курсором.
            glow = QRadialGradient(center, max_dim * (0.16 + 0.52 * t))
            glow.setColorAt(0.0, QColor(255, 245, 235, round(54 * t)))
            glow.setColorAt(0.42, self._with_alpha(self._accent, round(26 * t)))
            glow.setColorAt(1.0, QColor(255, 255, 255, 0))
            painter.fillRect(rect, glow)

        elif self._hover_effect == "ripple":
            # Роса: от курсора расходятся круги, как по воде.
            for index in range(3):
                radius = max_dim * (0.1 + 0.46 * t + index * 0.13)
                alpha = round(92 * t * (1.0 - index * 0.26))
                painter.setPen(QPen(QColor(220, 255, 252, max(0, alpha)), 1.2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(center, radius, radius)
            drop = QRadialGradient(center, max_dim * (0.08 + 0.18 * t))
            drop.setColorAt(0.0, QColor(235, 255, 253, round(74 * t)))
            drop.setColorAt(1.0, QColor(235, 255, 253, 0))
            painter.fillRect(rect, drop)

        elif self._hover_effect == "wave":
            # Перламутр: по поверхности прокатывается радужная волна.
            wave = QLinearGradient(0.0, 0.0, rect.width(), rect.height())
            stops = [
                (0.0, QColor(255, 255, 255, 0)),
                (0.22 + 0.18 * t, QColor(255, 235, 248, round(34 * t))),
                (0.46 + 0.18 * t, QColor(235, 245, 255, round(46 * t))),
                (0.7 + 0.18 * t, QColor(245, 235, 255, round(30 * t))),
                (1.0, QColor(255, 255, 255, 0)),
            ]
            for position, color in sorted(stops, key=lambda item: item[0]):
                wave.setColorAt(min(1.0, position), color)
            painter.fillRect(rect, wave)

        painter.restore()

    def paintEvent(self, event) -> None:
        # Фон и рамка рисуются вручную: QSS не умеет анимировать rgba.
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(6.0, float(self._radius))
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)

        background = _mix_color(self._base_color, self._hover_color, self._hover)
        border = _mix_color(self._base_border, self._hover_border, self._hover)
        self._paint_surface(painter, rect, path, background)
        self._paint_hover_effect(painter, rect, path)

        border_width = 1.0 + (0.6 * self._hover if self._style == "crystal" else 0.0)
        painter.setPen(QPen(border, border_width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)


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
        is_pin = self._kind == "pin"
        pinned = is_pin and self.isChecked()

        if self._hover or pinned:
            # Крестик при наведении становится красным, остальные — светлее.
            if is_close and self._hover:
                fill = QColor(229, 72, 77, 235)
            elif pinned:
                fill = QColor(140, 194, 255, 58)
            else:
                fill = QColor(255, 255, 255, 30)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, radius, radius)

        if pinned:
            color = QColor(140, 194, 255, 245)
        elif self._hover and is_close:
            color = QColor(255, 255, 255, 245)
        else:
            color = QColor(200, 207, 216)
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
        elif self._kind == "pin":
            # Канцелярская кнопка: шляпка, поперечина и игла.
            painter.drawEllipse(
                QPointF(cx, cy - size * 0.16), size * 0.13, size * 0.10
            )
            painter.drawLine(
                QPointF(cx - size * 0.18, cy - size * 0.24),
                QPointF(cx + size * 0.18, cy - size * 0.24),
            )
            painter.drawLine(
                QPointF(cx, cy - size * 0.06), QPointF(cx, cy + size * 0.26)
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


class CardHeader(QWidget):
    """Шапка карточки: заголовок, кнопки «закрепить»/«скрыть» и перетаскивание."""

    def __init__(self, title: str, card: QWidget):
        super().__init__(card)
        self._card = card
        self._drag_offset: QPoint | None = None
        self._full_title = title.upper()
        self.setFixedHeight(30)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._layout = layout

        self.title_label = QLabel(self._full_title)
        self.title_label.setObjectName("cardTitle")
        self.title_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.title_label.setMinimumWidth(0)
        self.title_label.setToolTip(self._full_title)
        layout.addWidget(self.title_label, 1)
        layout.addStretch(0)

        self.pin_button = HeaderButton("pin", "Закрепить поверх окон")
        self.pin_button.setCheckable(True)
        self.pin_button.toggled.connect(self._toggle_pin)
        layout.addWidget(self.pin_button)

        self.close_button = HeaderButton("close", "Скрыть виджет")
        self.close_button.clicked.connect(self._hide)
        layout.addWidget(self.close_button)

    def apply_scale(self, scale: float) -> None:
        self.setFixedHeight(max(22, round(30 * scale)))
        self._layout.setSpacing(max(2, round(6 * scale)))
        self.pin_button.apply_scale(scale)
        self.close_button.apply_scale(scale)
        self._update_title()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_title()

    def _update_title(self) -> None:
        available = self.title_label.width()
        if available <= 0:
            return
        metrics = QFontMetrics(self.title_label.font())
        self.title_label.setText(
            metrics.elidedText(
                self._full_title,
                Qt.TextElideMode.ElideRight,
                available,
            )
        )

    def set_pinned(self, pinned: bool) -> None:
        self.pin_button.blockSignals(True)
        self.pin_button.setChecked(bool(pinned))
        self.pin_button.blockSignals(False)

    def _toggle_pin(self, checked: bool) -> None:
        window = self.window()
        setter = getattr(window, "set_pinned", None)
        if setter is None:
            self.set_pinned(False)
            return
        setter(bool(checked))

    def _hide(self) -> None:
        self.window().close()

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        window = self.window()
        handle = window.windowHandle()
        if handle is not None and handle.startSystemMove():
            event.accept()
            return
        self._drag_offset = (
            event.globalPosition().toPoint() - window.frameGeometry().topLeft()
        )
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)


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

class ClickableFrame(QFrame):
    """Прозрачная область карточки, реагирующая на клик."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class ClockWidget(GlassCard):
    """Часы и дата; по клику карточка превращается в календарь месяца."""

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
    MONTHS_NOMINATIVE = (
        "Январь",
        "Февраль",
        "Март",
        "Апрель",
        "Май",
        "Июнь",
        "Июль",
        "Август",
        "Сентябрь",
        "Октябрь",
        "Ноябрь",
        "Декабрь",
    )
    WEEKDAY_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Часы и дата", parent)

        self._calendar_month = datetime.now().replace(day=1)
        self._selected_day: datetime | None = None

        # Страница часов: клик по любой точке открывает календарь.
        self._clock_page = ClickableFrame()
        self._clock_page.setToolTip("Нажмите, чтобы открыть календарь")
        clock_layout = QVBoxLayout(self._clock_page)
        clock_layout.setContentsMargins(0, 0, 0, 0)
        clock_layout.setSpacing(4)
        clock_layout.addStretch(1)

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
        clock_layout.addLayout(time_row)

        self._date = QLabel("")
        self._date.setObjectName("dateLabel")
        self._date.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        clock_layout.addWidget(self._date)
        clock_layout.addStretch(1)

        # Метки не перехватывают мышь: клик доходит до ClickableFrame.
        for label in (self._time, self._seconds, self._date):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.body.addWidget(self._clock_page, 1)

        # Страница календаря.
        self._calendar_page = QWidget()
        calendar_layout = QVBoxLayout(self._calendar_page)
        calendar_layout.setContentsMargins(0, 0, 0, 0)
        calendar_layout.setSpacing(6)

        nav = QHBoxLayout()
        nav.setSpacing(6)
        self._prev_button = QPushButton("‹")
        self._prev_button.setObjectName("calendarNav")
        self._prev_button.setToolTip("Предыдущий месяц")
        self._prev_button.clicked.connect(lambda: self._shift_month(-1))
        self._calendar_title = QLabel("")
        self._calendar_title.setObjectName("calendarTitle")
        self._calendar_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._next_button = QPushButton("›")
        self._next_button.setObjectName("calendarNav")
        self._next_button.setToolTip("Следующий месяц")
        self._next_button.clicked.connect(lambda: self._shift_month(1))
        self._clock_button = QPushButton("Часы")
        self._clock_button.setObjectName("calendarClock")
        self._clock_button.setToolTip("Вернуться к часам")
        self._clock_button.clicked.connect(self._show_clock)
        nav.addWidget(self._prev_button)
        nav.addWidget(self._calendar_title, 1)
        nav.addWidget(self._next_button)
        nav.addWidget(self._clock_button)
        calendar_layout.addLayout(nav)

        self._calendar_grid = QGridLayout()
        self._calendar_grid.setContentsMargins(0, 0, 0, 0)
        self._calendar_grid.setHorizontalSpacing(3)
        self._calendar_grid.setVerticalSpacing(2)
        for column in range(7):
            self._calendar_grid.setColumnStretch(column, 1)
        for row in range(7):
            self._calendar_grid.setRowStretch(row, 1)
        calendar_layout.addLayout(self._calendar_grid, 1)

        self._clock_page.clicked.connect(self._show_calendar)
        self.body.addWidget(self._calendar_page, 1)
        self._calendar_page.hide()
        self._build_calendar()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._update_time)
        self._update_time()
        # Первый тик выравниваем по границе секунды, чтобы не «прыгали» секунды.
        QTimer.singleShot(1000 - datetime.now().microsecond // 1000, self._timer.start)

    def _show_calendar(self) -> None:
        self._build_calendar()
        self._clock_page.hide()
        self._calendar_page.show()

    def _show_clock(self) -> None:
        self._calendar_page.hide()
        self._clock_page.show()

    def _shift_month(self, delta: int) -> None:
        month = self._calendar_month.month - 1 + delta
        year = self._calendar_month.year + month // 12
        month = month % 12 + 1
        self._calendar_month = datetime(year, month, 1)
        self._build_calendar()

    def _select_day(self, day: int) -> None:
        self._selected_day = datetime(
            self._calendar_month.year, self._calendar_month.month, day
        )
        self._build_calendar()

    def _build_calendar(self) -> None:
        while self._calendar_grid.count():
            item = self._calendar_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # Убираем сразу: deleteLater оставлял старые кнопки видимыми
                # поверх новых до следующего прохода цикла событий.
                widget.setParent(None)
                widget.deleteLater()

        year = self._calendar_month.year
        month = self._calendar_month.month
        title = f"{self.MONTHS_NOMINATIVE[month - 1]} {year}"
        self._calendar_title.setText(title)

        for column, name in enumerate(self.WEEKDAY_SHORT):
            label = QLabel(name)
            label.setObjectName("calendarWeekday")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._calendar_grid.addWidget(label, 0, column)

        weeks = calendar_module.Calendar(firstweekday=0).monthdayscalendar(year, month)
        today = datetime.now()
        for row in range(6):
            week = weeks[row] if row < len(weeks) else [0] * 7
            for column, day in enumerate(week):
                if day == 0:
                    empty = QLabel("")
                    empty.setObjectName("calendarEmpty")
                    self._calendar_grid.addWidget(empty, row + 1, column)
                    continue
                button = QPushButton(str(day))
                button.setObjectName("calendarDay")
                button.setMinimumSize(0, 0)
                button.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
                )
                is_today = (today.year, today.month, today.day) == (year, month, day)
                button.setProperty("today", is_today)
                button.setProperty(
                    "selected",
                    self._selected_day is not None
                    and (self._selected_day.year, self._selected_day.month, self._selected_day.day)
                    == (year, month, day),
                )
                button.clicked.connect(
                    lambda checked=False, d=day: self._select_day(d)
                )
                self._calendar_grid.addWidget(button, row + 1, column)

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

    def update_clock_font(self) -> None:
        """Подбирает размер времени под текущий размер отдельного окна часов."""
        px = int(min(self.width() * 0.24, self.height() * 0.46))
        self.set_time_font(max(24, min(180, px)))

    def apply_scale(self, scale: float) -> None:
        super().apply_scale(scale)
        self._calendar_grid.setHorizontalSpacing(max(1, round(3 * scale)))
        self._calendar_grid.setVerticalSpacing(max(1, round(2 * scale)))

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
        self.body.addStretch(1)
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

    Не использует WinAPI: двигает окно через setGeometry, поэтому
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


@dataclass(frozen=True)
class WidgetPlugin:
    """Описание плагина из папки widgets/."""

    id: str
    name: str
    default_size: tuple[int, int]
    min_size: tuple[int, int]
    factory: object
    source: str = ""
    chrome: bool = True
    anchor: str = ""


class WidgetWindow(QWidget):
    """Самостоятельное окно одного виджета.

    Окно полностью прозрачное; стекло рисует GlassCard, а тень карточки
    помещается в прозрачный отступ SHADOW_MARGIN. Поэтому виджеты не связаны
    общим окном: каждый можно двигать, закреплять и тянуть за любой край.
    """

    SHADOW_MARGIN = 18

    def __init__(self, plugin: WidgetPlugin, manager, geometry: QRect | None = None):
        super().__init__()
        self.plugin = plugin
        self._manager = manager
        self._theme = manager.theme
        self._scale = 0.0
        self._pinned = False
        self._mask_size = None
        self._blur_hwnd = 0
        self._blur_applied = False

        self.setWindowTitle(plugin.name)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("QWidget { background: transparent; }")

        margin = self.SHADOW_MARGIN
        self._root = QVBoxLayout(self)
        self._root.setContentsMargins(margin, margin, margin, margin)
        self._root.setSpacing(0)

        self.card = plugin.factory()
        self.card.set_theme(self._theme)
        if not plugin.chrome:
            self.card.header.hide()
            self._root.setContentsMargins(8, 8, 8, 8)
        self._root.addWidget(self.card)

        min_width, min_height = plugin.min_size
        self.setMinimumSize(min_width + margin * 2, min_height + margin * 2)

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

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(250)
        self._save_timer.timeout.connect(self._save_geometry)

        if geometry is not None and geometry.isValid():
            self.setGeometry(geometry)
        else:
            self.resize(
                plugin.default_size[0] + margin * 2,
                plugin.default_size[1] + margin * 2,
            )
        self.set_pinned(manager.is_pinned(plugin.id), save=False)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.card.set_theme(theme)
        self.card.setStyleSheet(theme_stylesheet(max(0.6, self._scale), theme))
        self.update()

    def set_pinned(self, pinned: bool, save: bool = True) -> None:
        pinned = bool(pinned)
        header = getattr(self.card, "header", None)
        if self._pinned == pinned:
            if header is not None:
                header.set_pinned(pinned)
            return
        self._pinned = pinned
        geometry = self.geometry()
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned)
        self._blur_applied = False
        self._blur_hwnd = 0
        self._mask_size = None
        if was_visible:
            self.show()
            self.setGeometry(geometry)
        if header is not None:
            header.set_pinned(pinned)
        if pinned and was_visible:
            self.raise_()
        if save:
            self._manager.save_pinned(self.plugin.id, pinned)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        hwnd = int(self.winId())
        if not self._blur_applied or hwnd != self._blur_hwnd:
            self._blur_applied = True
            self._blur_hwnd = hwnd
            enable_native_blur(self)
        self._apply_scale()
        header = getattr(self.card, "header", None)
        if header is not None:
            header.set_pinned(self._pinned)
        if self._pinned:
            self.raise_()

    def _apply_scale(self) -> None:
        available_w = max(1, self.width() - self.SHADOW_MARGIN * 2)
        available_h = max(1, self.height() - self.SHADOW_MARGIN * 2)
        design_w, design_h = self.plugin.default_size
        scale = min(available_w / design_w, available_h / design_h)
        scale = max(0.6, min(2.0, scale))
        if abs(scale - self._scale) < 0.01:
            return
        self._scale = scale
        self.card.apply_scale(scale)
        self.card.setStyleSheet(theme_stylesheet(scale, self._theme))
        update_clock = getattr(self.card, "update_clock_font", None)
        if update_clock is not None:
            update_clock()

    def _position_resize_handles(self) -> None:
        if not hasattr(self, "_resize_handles"):
            return
        width, height = self.width(), self.height()
        edge, corner = 6, 10
        geometries = (
            (0, corner, edge, max(0, height - 2 * corner)),
            (width - edge, corner, edge, max(0, height - 2 * corner)),
            (corner, 0, max(0, width - 2 * corner), edge),
            (corner, height - edge, max(0, width - 2 * corner), edge),
            (0, 0, corner, corner),
            (width - corner, 0, corner, corner),
            (0, height - corner, corner, corner),
            (width - corner, height - corner, corner, corner),
        )
        for handle, geometry in zip(self._resize_handles, geometries):
            handle.setGeometry(*geometry)
            handle.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_resize_handles()
        radius = self.property("_roundMaskRadius")
        if radius and self._mask_size != self.size():
            self._mask_size = self.size()
            _apply_round_mask(self, int(radius))
        self._apply_scale()
        if hasattr(self, "_save_timer"):
            self._save_timer.start()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        if hasattr(self, "_save_timer"):
            self._save_timer.start()

    def _save_geometry(self) -> None:
        self._manager.save_geometry(self.plugin.id, self.geometry())

    def closeEvent(self, event) -> None:
        self._save_geometry()
        stop = getattr(self.card, "stop", None)
        if stop is not None:
            stop()
        if getattr(self._manager, "quitting", False):
            super().closeEvent(event)
            return
        self.hide()
        self._manager.on_widget_hidden(self.plugin.id)
        event.ignore()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        # Фон окна не заливается: прозрачность нужна для рабочего стола.
        clear_window_background(self)

    def mousePressEvent(self, event) -> None:
        event.accept()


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
        # Стекло и тень рисуют только карточки.
        clear_window_background(self)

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


def widgets_directory() -> Path:
    """Папка с плагинами.

    В собранном .exe сначала ищем папку widgets рядом с исполняемым файлом:
    так пользователь может добавлять свои виджеты, не пересобирая архив.
    Если её нет — берём встроенную копию из sys._MEIPASS.
    """
    if getattr(sys, "frozen", False):
        external = Path(sys.executable).resolve().parent / "widgets"
        if external.is_dir():
            return external
    return Path(resource_path("widgets"))


class PluginManager:
    """Читает папку widgets/: каждый .py — отдельный независимый виджет."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.plugins: dict[str, WidgetPlugin] = {}
        self.errors: list[tuple[str, str]] = []

    def discover(self) -> dict[str, WidgetPlugin]:
        self.plugins = {}
        self.errors = []
        if not self.folder.is_dir():
            self.errors.append((str(self.folder), "Папка widgets/ не найдена"))
            return self.plugins

        for path in sorted(self.folder.glob("*.py")):
            if path.name.startswith("_"):
                continue
            module_name = f"liquid_plugin_{path.stem}_{abs(hash(path))}"
            try:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if spec is None or spec.loader is None:
                    raise ImportError("не удалось создать загрузчик")
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                spec.loader.exec_module(module)

                plugin_id = str(module.WIDGET_ID)
                name = str(module.WIDGET_NAME)
                default_size = tuple(int(v) for v in module.DEFAULT_SIZE)
                min_size = tuple(
                    int(v) for v in getattr(module, "MIN_SIZE", default_size)
                )
                if len(default_size) != 2 or len(min_size) != 2:
                    raise ValueError("DEFAULT_SIZE и MIN_SIZE должны содержать 2 числа")
                if min(default_size + min_size) <= 0:
                    raise ValueError("размеры виджета должны быть положительными")
                factory = module.create_widget
                if not callable(factory):
                    raise TypeError("create_widget не является функцией")
                if plugin_id in self.plugins:
                    raise ValueError(f"повторный WIDGET_ID: {plugin_id}")
                self.plugins[plugin_id] = WidgetPlugin(
                    id=plugin_id,
                    name=name,
                    default_size=default_size,
                    min_size=min_size,
                    factory=factory,
                    source=str(path),
                    chrome=bool(getattr(module, "WIDGET_CHROME", True)),
                    anchor=str(getattr(module, "WIDGET_ANCHOR", "")),
                )
            except Exception as exc:  # noqa: BLE001 — плагин не должен ронять приложение
                self.errors.append((path.name, str(exc)))
        return self.plugins


class WidgetManager:
    """Владелец открытых окон, темы, настроек и значка в трее."""

    def __init__(self, app: QApplication, plugins: dict[str, WidgetPlugin]):
        self.app = app
        self.plugins = plugins
        self.settings = QSettings("LiquidGlass", "Dashboard")
        self.windows: dict[str, WidgetWindow] = {}
        self.control: ControlCenter | None = None
        self.tray: QSystemTrayIcon | None = None
        self.tray_available = False
        self.quitting = False
        self.plugin_errors: list[tuple[str, str]] = []

        theme_id = str(self.settings.value("theme", DEFAULT_THEME_ID))
        self.theme_id = theme_id if theme_id in THEMES else DEFAULT_THEME_ID

    @property
    def theme(self) -> Theme:
        return THEMES[self.theme_id]

    def is_pinned(self, widget_id: str) -> bool:
        return bool(self.settings.value(f"pinned/{widget_id}", True, type=bool))

    def save_pinned(self, widget_id: str, pinned: bool) -> None:
        self.settings.setValue(f"pinned/{widget_id}", bool(pinned))

    def _load_geometry(self, widget_id: str) -> QRect | None:
        prefix = f"geometry/{widget_id}/"
        values = [
            self.settings.value(prefix + key, None)
            for key in ("x", "y", "w", "h")
        ]
        if any(value is None for value in values):
            return None
        with contextlib.suppress(TypeError, ValueError):
            rect = QRect(*(int(value) for value in values))
            if rect.width() > 0 and rect.height() > 0:
                return rect
        return None

    def save_geometry(self, widget_id: str, rect: QRect) -> None:
        prefix = f"geometry/{widget_id}/"
        for key, value in (
            ("x", rect.x()),
            ("y", rect.y()),
            ("w", rect.width()),
            ("h", rect.height()),
        ):
            self.settings.setValue(prefix + key, int(value))

    def _load_control_geometry(self) -> QRect | None:
        values = [
            self.settings.value("control/" + key, None)
            for key in ("x", "y", "w", "h")
        ]
        if any(value is None for value in values):
            return None
        with contextlib.suppress(TypeError, ValueError):
            return QRect(*(int(value) for value in values))
        return None

    def save_control_geometry(self, rect: QRect) -> None:
        for key, value in (
            ("x", rect.x()),
            ("y", rect.y()),
            ("w", rect.width()),
            ("h", rect.height()),
        ):
            self.settings.setValue("control/" + key, int(value))

    def is_control_pinned(self) -> bool:
        return bool(self.settings.value("control/pinned", True, type=bool))

    def save_control_pinned(self, pinned: bool) -> None:
        self.settings.setValue("control/pinned", bool(pinned))

    def _default_geometry(self, plugin: WidgetPlugin) -> QRect:
        screen = QApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
        index = list(self.plugins).index(plugin.id)
        width = plugin.default_size[0] + WidgetWindow.SHADOW_MARGIN * 2
        height = plugin.default_size[1] + WidgetWindow.SHADOW_MARGIN * 2
        if plugin.anchor == "top-center":
            x = area.center().x() - width // 2
            y = area.top() + 10
            return QRect(x, y, width, height)
        column = index % 2
        row = index // 2
        x = area.left() + 40 + column * (width + 24)
        y = area.top() + 40 + row * (height + 24)
        x = max(area.left() + 8, min(x, area.right() - width - 8))
        y = max(area.top() + 8, min(y, area.bottom() - height - 8))
        return QRect(x, y, width, height)

    def open_widget(self, widget_id: str, show: bool = True) -> None:
        plugin = self.plugins.get(widget_id)
        if plugin is None:
            return
        window = self.windows.get(widget_id)
        if window is not None:
            if show:
                window.show()
                window.raise_()
            self.sync_control()
            return

        geometry = self._load_geometry(widget_id) or self._default_geometry(plugin)
        try:
            window = WidgetWindow(plugin, self, geometry)
        except Exception as exc:  # noqa: BLE001 — ошибка плагина не должна ронять приложение
            self.plugin_errors.append((plugin.id, str(exc)))
            self.sync_control()
            return
        self.windows[widget_id] = window
        if show:
            window.show()
        self.save_open_widgets()
        self.sync_control()

    def close_widget(self, widget_id: str) -> None:
        window = self.windows.get(widget_id)
        if window is not None:
            window.close()

    def on_widget_hidden(self, widget_id: str) -> None:
        window = self.windows.pop(widget_id, None)
        if window is not None:
            window.deleteLater()
        self.save_open_widgets()
        self.sync_control()

    def set_widget_visible(self, widget_id: str, visible: bool) -> None:
        if visible:
            self.open_widget(widget_id, show=True)
        else:
            self.close_widget(widget_id)

    def show_all(self) -> None:
        for widget_id in self.plugins:
            self.open_widget(widget_id, show=True)

    def hide_all(self) -> None:
        for window in self.windows.values():
            window.hide()

    def save_open_widgets(self) -> None:
        self.settings.setValue("open_widgets", list(self.windows))

    def restore_open_widgets(self) -> None:
        saved = self.settings.value("open_widgets", None)
        if saved is None:
            ids = list(self.plugins)
        elif isinstance(saved, str):
            ids = [saved]
        else:
            ids = [str(value) for value in saved]
        for widget_id in ids:
            if widget_id in self.plugins:
                self.open_widget(widget_id)

    def set_theme(self, theme_id: str) -> None:
        if theme_id not in THEMES:
            return
        self.theme_id = theme_id
        self.settings.setValue("theme", theme_id)
        for window in self.windows.values():
            window.set_theme(self.theme)
        if self.control is not None:
            self.control.set_theme(self.theme)

    def reload_plugins(self) -> None:
        loader = PluginManager(widgets_directory())
        self.plugins = loader.discover()
        self.plugin_errors = loader.errors
        for widget_id in list(self.windows):
            if widget_id not in self.plugins:
                self.close_widget(widget_id)
        if self.control is not None:
            self.control.rebuild_rows()
        self.sync_control()

    def sync_control(self) -> None:
        if self.control is not None:
            self.control.sync_checks()

    def show_control(self) -> None:
        if self.control is not None:
            self.control.show()
            self.control.raise_()
            self.control.activateWindow()

    def hide_to_tray(self) -> None:
        if not self.tray_available:
            self.quit()
            return
        self.hide_all()
        if self.control is not None:
            self.control.hide()

    def setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_available = False
            return
        icon_path = resource_path("assets/app.ico")
        icon = QIcon(icon_path) if os.path.exists(icon_path) else self.app.windowIcon()
        self.tray = QSystemTrayIcon(icon, self.app)
        menu = QMenu()
        menu.addAction("Меню виджетов", self.show_control)
        menu.addAction("Показать все", self.show_all)
        menu.addAction("Скрыть все", self.hide_to_tray)
        menu.addSeparator()
        menu.addAction("Выход", self.quit)
        self.tray.setContextMenu(menu)
        self.tray_menu = menu
        self.tray.setToolTip("Liquid Glass")
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()
        self.tray_available = True

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_control()

    def open_widgets_folder(self) -> None:
        folder = widgets_directory()
        if sys.platform == "win32":
            subprocess.Popen(["explorer", str(folder)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def create_widget_plugin(self) -> str | None:
        """Создаёт новый файл виджета из шаблона и сразу открывает его."""
        folder = widgets_directory()
        template = folder / "_template.py"
        if not template.exists():
            self.plugin_errors.append(("widgets", "не найден _template.py"))
            self.sync_control()
            return None
        base = f"widget_{datetime.now():%Y%m%d_%H%M%S}"
        path = folder / f"{base}.py"
        suffix = 1
        while path.exists():
            suffix += 1
            path = folder / f"{base}_{suffix}.py"
        try:
            text = template.read_text(encoding="utf-8")
            text = text.replace('WIDGET_ID = "my_widget"', f'WIDGET_ID = "{path.stem}"')
            text = text.replace('WIDGET_NAME = "Мой виджет"', 'WIDGET_NAME = "Новый виджет"')
            text = text.replace(
                'super().__init__("Мой виджет", parent)',
                'super().__init__("Новый виджет", parent)',
            )
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            self.plugin_errors.append((path.name, str(exc)))
            self.sync_control()
            return None
        self.reload_plugins()
        self.open_widget(path.stem)
        return path.stem

    def quit(self) -> None:
        self.quitting = True
        self.save_open_widgets()
        if self.control is not None:
            self.control.close()
        for window in list(self.windows.values()):
            window.close()
        if self.tray is not None:
            self.tray.hide()
        self.settings.sync()
        self.app.quit()


class ControlCenter(QWidget):
    """Главное меню: список виджетов из папки, темы, запуск и трей."""

    SHADOW_MARGIN = 18

    def __init__(self, manager: WidgetManager):
        super().__init__()
        self._manager = manager
        self._theme = manager.theme
        self._scale = 0.0
        self._pinned = manager.is_control_pinned()
        self._mask_size = None
        self._blur_hwnd = 0
        self._blur_applied = False
        self._checks: dict[str, GlassCheckBox] = {}

        self.setWindowTitle("Liquid Glass — меню виджетов")
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.NoDropShadowWindowHint
        )
        if self._pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet("QWidget { background: transparent; }")

        margin = self.SHADOW_MARGIN
        root = QVBoxLayout(self)
        root.setContentsMargins(margin, margin, margin, margin)
        root.setSpacing(0)
        self.card = GlassCard("Меню виджетов")
        root.addWidget(self.card)

        self.card.header.close_button.setToolTip("Скрыть меню в трей")
        self.card.header.pin_button.setChecked(self._pinned)
        self.card.header.pin_button.toggled.connect(self.set_pinned)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        theme_label = QLabel("Стиль стекла")
        theme_label.setObjectName("caption")
        theme_row.addWidget(theme_label)
        self.theme_combo = QComboBox()
        for theme in THEMES.values():
            self.theme_combo.addItem(theme.name, theme.id)
        index = self.theme_combo.findData(manager.theme_id)
        self.theme_combo.setCurrentIndex(max(0, index))
        self.theme_combo.currentIndexChanged.connect(self._theme_changed)
        theme_row.addWidget(self.theme_combo, 1)
        self.card.body.addLayout(theme_row)

        self.autostart = GlassCheckBox("Автозапуск при входе")
        self.autostart.setChecked(is_startup_enabled())
        self.autostart.toggled.connect(self._toggle_autostart)
        self.card.body.addWidget(self.autostart)

        self.list_widget = QWidget()
        self.list_widget.setObjectName("widgetList")
        self.list_layout = QVBoxLayout(self.list_widget)
        self.list_layout.setContentsMargins(0, 4, 0, 4)
        self.list_layout.setSpacing(6)
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.list_scroll.setWidget(self.list_widget)
        self.list_scroll.setMinimumHeight(150)
        self.list_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.card.body.addWidget(self.list_scroll, 1)

        self.status_label = QLabel("")
        self.status_label.setObjectName("caption")
        self.status_label.setWordWrap(True)
        self.card.body.addWidget(self.status_label)

        row_one = QHBoxLayout()
        row_one.setSpacing(8)
        show_button = AnimatedButton("Показать все")
        show_button.clicked.connect(self._manager.show_all)
        hide_button = AnimatedButton("Скрыть все")
        hide_button.clicked.connect(self._manager.hide_all)
        row_one.addWidget(show_button)
        row_one.addWidget(hide_button)
        self.card.body.addLayout(row_one)

        row_two = QHBoxLayout()
        row_two.setSpacing(8)
        refresh_button = AnimatedButton("Обновить")
        refresh_button.clicked.connect(self.refresh_plugins)
        new_button = AnimatedButton("Новый")
        new_button.setToolTip("Создать файл нового виджета из шаблона")
        new_button.clicked.connect(self._create_widget)
        folder_button = AnimatedButton("Папка")
        folder_button.clicked.connect(self._manager.open_widgets_folder)
        row_two.addWidget(refresh_button)
        row_two.addWidget(new_button)
        row_two.addWidget(folder_button)
        self.card.body.addLayout(row_two)

        row_three = QHBoxLayout()
        row_three.setSpacing(8)
        tray_button = AnimatedButton("В трей")
        tray_button.clicked.connect(self._manager.hide_to_tray)
        quit_button = AnimatedButton("Выход")
        quit_button.clicked.connect(self._manager.quit)
        row_three.addWidget(tray_button)
        row_three.addWidget(quit_button)
        self.card.body.addLayout(row_three)

        self.setMinimumSize(360, 420)
        geometry = manager._load_control_geometry()
        if geometry is None:
            screen = QApplication.primaryScreen()
            area = screen.availableGeometry() if screen else QRect(0, 0, 1920, 1080)
            width, height = 420, 560
            geometry = QRect(
                max(area.left() + 12, area.right() - width - 40),
                max(area.top() + 40, area.top() + 60),
                width,
                height,
            )
        self.setGeometry(geometry)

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
        self.rebuild_rows()
        self.set_theme(self._theme)

    def _theme_changed(self, index: int) -> None:
        theme_id = self.theme_combo.itemData(index)
        if theme_id:
            self._manager.set_theme(str(theme_id))

    def _toggle_autostart(self, checked: bool) -> None:
        if not set_startup_enabled(checked):
            self.autostart.blockSignals(True)
            self.autostart.setChecked(not checked)
            self.autostart.blockSignals(False)

    def set_theme(self, theme: Theme) -> None:
        self._theme = theme
        self.card.set_theme(theme)
        self.card.setStyleSheet(theme_stylesheet(max(0.6, self._scale), theme))
        index = self.theme_combo.findData(theme.id)
        if index >= 0:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentIndex(index)
            self.theme_combo.blockSignals(False)
        self.update()

    def rebuild_rows(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._checks = {}
        for plugin in sorted(self._manager.plugins.values(), key=lambda p: p.name):
            checkbox = GlassCheckBox(plugin.name)
            checkbox.toggled.connect(
                lambda checked, pid=plugin.id: self._manager.set_widget_visible(
                    pid, checked
                )
            )
            self.list_layout.addWidget(checkbox)
            self._checks[plugin.id] = checkbox
        self.sync_checks()

    def sync_checks(self) -> None:
        for widget_id, checkbox in self._checks.items():
            checkbox.blockSignals(True)
            checkbox.setChecked(widget_id in self._manager.windows)
            checkbox.blockSignals(False)
        count = len(self._manager.windows)
        errors = getattr(self._manager, "plugin_errors", [])
        if errors:
            self.status_label.setText(
                "Ошибки плагинов: " + "; ".join(name for name, _ in errors)
            )
        else:
            self.status_label.setText(f"Открыто виджетов: {count}")

    def refresh_plugins(self) -> None:
        self._manager.reload_plugins()

    def _create_widget(self) -> None:
        self._manager.create_widget_plugin()

    def set_pinned(self, pinned: bool) -> None:
        pinned = bool(pinned)
        header = getattr(self.card, "header", None)
        if self._pinned == pinned:
            if header is not None:
                header.set_pinned(pinned)
            return
        self._pinned = pinned
        geometry = self.geometry()
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned)
        self._blur_applied = False
        self._blur_hwnd = 0
        self._mask_size = None
        if was_visible:
            self.show()
            self.setGeometry(geometry)
        if header is not None:
            header.set_pinned(pinned)
        if pinned and was_visible:
            self.raise_()
        self._manager.save_control_pinned(pinned)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        hwnd = int(self.winId())
        if not self._blur_applied or hwnd != self._blur_hwnd:
            self._blur_applied = True
            self._blur_hwnd = hwnd
            enable_native_blur(self)
        self._apply_scale()

    def _apply_scale(self) -> None:
        available_w = max(1, self.width() - self.SHADOW_MARGIN * 2)
        available_h = max(1, self.height() - self.SHADOW_MARGIN * 2)
        scale = min(available_w / 420, available_h / 560)
        scale = max(0.65, min(1.6, scale))
        if abs(scale - self._scale) < 0.01:
            return
        self._scale = scale
        self.card.apply_scale(scale)
        self.card.setStyleSheet(theme_stylesheet(scale, self._theme))

    def _position_resize_handles(self) -> None:
        if not hasattr(self, "_resize_handles"):
            return
        width, height = self.width(), self.height()
        edge, corner = 6, 10
        geometries = (
            (0, corner, edge, max(0, height - 2 * corner)),
            (width - edge, corner, edge, max(0, height - 2 * corner)),
            (corner, 0, max(0, width - 2 * corner), edge),
            (corner, height - edge, max(0, width - 2 * corner), edge),
            (0, 0, corner, corner),
            (width - corner, 0, corner, corner),
            (0, height - corner, corner, corner),
            (width - corner, height - corner, corner, corner),
        )
        for handle, geometry in zip(self._resize_handles, geometries):
            handle.setGeometry(*geometry)
            handle.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_resize_handles()
        radius = self.property("_roundMaskRadius")
        if radius and self._mask_size != self.size():
            self._mask_size = self.size()
            _apply_round_mask(self, int(radius))
        self._apply_scale()
        self._manager.save_control_geometry(self.geometry())

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._manager.save_control_geometry(self.geometry())

    def closeEvent(self, event) -> None:
        self._manager.save_control_geometry(self.geometry())
        if self._manager.quitting:
            super().closeEvent(event)
            return
        if self._manager.tray_available:
            self.hide()
            event.ignore()
            return
        self._manager.quit()
        event.ignore()

    def paintEvent(self, event) -> None:
        clear_window_background(self)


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
    app.setQuitOnLastWindowClosed(False)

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

    loader = PluginManager(widgets_directory())
    plugins = loader.discover()
    manager = WidgetManager(app, plugins)
    manager.plugin_errors = loader.errors
    manager.setup_tray()

    manager.control = ControlCenter(manager)
    manager.control.set_theme(manager.theme)
    manager.restore_open_widgets()
    # Меню — не фон интерфейса: при наличии трея оно открывается по клику
    # на иконку, а не висит отдельным окном поверх рабочего стола.
    if not manager.tray_available:
        manager.control.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
