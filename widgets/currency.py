"""Курсы валют ЦБ РФ с выбором закреплённых валют."""

import json
import xml.etree.ElementTree as ET

from liquid_api import GlassCard, GlassCheckBox, TextFetcher
from PyQt6.QtCore import QSettings, Qt, QTimer
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

WIDGET_ID = "currency"
WIDGET_NAME = "Курсы валют"
DEFAULT_SIZE = (380, 300)
MIN_SIZE = (280, 250)

# Основной источник отдаёт готовый JSON с Previous. Официальный XML ЦБ —
# резерв: он в windows-1251 и не содержит Previous, зато доступен без CDN.
JSON_URL = "https://www.cbr-xml-daily.ru/daily_json.js"
XML_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
DEFAULT_CODES = ["USD", "EUR", "CNY"]
ALL_CODES = ["USD", "EUR", "CNY", "GBP", "JPY", "TRY", "KZT", "BYN"]


class CurrencyWidget(GlassCard):
    """Курсы ЦБ с закреплением нужных валют."""

    def __init__(self, parent=None):
        super().__init__("Курсы валют", parent)
        self.body.setSpacing(7)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        stored = self._settings.value("widgets/currency/pinned", DEFAULT_CODES)
        if isinstance(stored, str):
            stored = stored.split(",")
        self._selected = {
            str(code).upper() for code in (stored or DEFAULT_CODES)
            if str(code).upper() in ALL_CODES
        } or set(DEFAULT_CODES)
        self._rows: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
        self._fallback = False

        top = QHBoxLayout()
        top.setSpacing(6)
        self._updated = QLabel("Загрузка…")
        self._updated.setObjectName("caption")
        top.addWidget(self._updated, 1)
        self._choose_button = QPushButton("Выбрать")
        self._choose_button.setObjectName("calendarNav")
        self._choose_button.setToolTip("Какие валюты закрепить")
        self._choose_button.clicked.connect(self._toggle_choices)
        top.addWidget(self._choose_button)
        self._refresh_button = QPushButton("↻")
        self._refresh_button.setObjectName("calendarNav")
        self._refresh_button.setFixedWidth(30)
        self._refresh_button.setToolTip("Обновить курсы сейчас")
        self._refresh_button.clicked.connect(self._refresh)
        top.addWidget(self._refresh_button)
        self.body.addLayout(top)

        self._rows_box = QWidget()
        self._rows_layout = QGridLayout(self._rows_box)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setHorizontalSpacing(8)
        self._rows_layout.setVerticalSpacing(5)
        self._rows_layout.setColumnStretch(1, 1)
        self.body.addWidget(self._rows_box)

        self._choices = QWidget()
        choices_layout = QGridLayout(self._choices)
        choices_layout.setContentsMargins(0, 4, 0, 0)
        choices_layout.setHorizontalSpacing(10)
        choices_layout.setVerticalSpacing(2)
        for index, code in enumerate(ALL_CODES):
            checkbox = GlassCheckBox(code)
            checkbox.setChecked(code in self._selected)
            checkbox.toggled.connect(
                lambda checked, value=code: self._set_selected(value, checked)
            )
            choices_layout.addWidget(checkbox, index // 4, index % 4)
        self._choices.hide()
        self.body.addWidget(self._choices)
        self.body.addStretch(1)

        self._rebuild_rows()
        self._fetcher = TextFetcher(self)
        self._fetcher.text_ready.connect(self._apply)
        self._fetcher.failed.connect(self._failed)
        self._timer = QTimer(self)
        self._timer.setInterval(30 * 60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def _toggle_choices(self) -> None:
        self._choices.setVisible(not self._choices.isVisible())

    def _set_selected(self, code: str, checked: bool) -> None:
        if checked:
            self._selected.add(code)
        else:
            self._selected.discard(code)
        if not self._selected:
            self._selected = {"USD"}
        self._settings.setValue(
            "widgets/currency/pinned", ",".join(sorted(self._selected))
        )
        self._rebuild_rows()

    def _rebuild_rows(self) -> None:
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._rows.clear()

        for row, code in enumerate(sorted(self._selected)):
            code_label = QLabel(code)
            code_label.setObjectName("dataValue")
            name_label = QLabel("")
            name_label.setObjectName("dataCaption")
            value_label = QLabel("—")
            value_label.setObjectName("dataValue")
            value_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            delta_label = QLabel("")
            delta_label.setObjectName("dataCaption")
            delta_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self._rows_layout.addWidget(code_label, row, 0)
            self._rows_layout.addWidget(name_label, row, 1)
            self._rows_layout.addWidget(value_label, row, 2)
            self._rows_layout.addWidget(delta_label, row, 3)
            self._rows[code] = (name_label, value_label, delta_label)

    def _refresh(self) -> None:
        self._fallback = False
        self._updated.setText("Загрузка…")
        self._fetcher.get(JSON_URL, timeout_ms=15000)

    def _apply(self, text: str) -> None:
        if self._fallback:
            self._apply_xml(text)
            return
        try:
            data = json.loads(text)
            valute = data["Valute"]
            for code, (name_label, value_label, delta_label) in self._rows.items():
                item = valute.get(code)
                if item is None:
                    name_label.setText("нет в источнике")
                    continue
                nominal = float(item.get("Nominal", 1)) or 1.0
                value = float(item["Value"]) / nominal
                previous = float(item.get("Previous", value)) / nominal
                delta = value - previous
                name_label.setText(str(item.get("Name", code)))
                value_label.setText(self._format_rate(value))
                self._set_delta(delta_label, delta)
            self._updated.setText(f"ЦБ РФ · {self._format_date(data.get('Date', ''))}")
            self._updated.setToolTip("")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            self._failed("Некорректный JSON ЦБ")

    def _apply_xml(self, text: str) -> None:
        try:
            root = ET.fromstring(text)
            valute = {item.findtext("CharCode"): item for item in root.findall("Valute")}
            for code, (name_label, value_label, delta_label) in self._rows.items():
                item = valute.get(code)
                if item is None:
                    name_label.setText("нет в источнике")
                    continue
                nominal = float((item.findtext("Nominal") or "1").replace(",", "."))
                value = float((item.findtext("Value") or "0").replace(",", "."))
                value /= nominal or 1.0
                name_label.setText(item.findtext("Name") or code)
                value_label.setText(self._format_rate(value))
                # В официальном XML нет Previous: не показываем выдуманную дельту.
                delta_label.setText("—")
                delta_label.setObjectName("dataCaption")
                delta_label.style().unpolish(delta_label)
                delta_label.style().polish(delta_label)
            self._updated.setText(f"ЦБ РФ · {root.get('Date', '')} · XML")
            self._updated.setToolTip("Резервный источник ЦБ РФ")
        except (ET.ParseError, TypeError, ValueError):
            self._failed("Не удалось разобрать XML ЦБ")

    @staticmethod
    def _format_rate(value: float) -> str:
        return f"{value:,.2f} ₽".replace(",", " ").replace(".", ",")

    @staticmethod
    def _format_date(value: str) -> str:
        parts = str(value)[:10].split("-")
        return ".".join(reversed(parts)) if len(parts) == 3 else str(value)[:10]

    @staticmethod
    def _set_delta(label: QLabel, delta: float) -> None:
        if abs(delta) < 0.005:
            label.setText("0,00")
            label.setObjectName("dataCaption")
        else:
            sign = "+" if delta > 0 else "−"
            label.setText(f"{sign}{abs(delta):.2f}".replace(".", ","))
            label.setObjectName("positive" if delta > 0 else "negative")
        label.style().unpolish(label)
        label.style().polish(label)

    def _failed(self, message: str) -> None:
        if not self._fallback:
            self._fallback = True
            self._updated.setText("Пробую официальный ЦБ…")
            self._fetcher.get(XML_URL, timeout_ms=15000, encoding="cp1251")
            return
        self._updated.setText("Нет соединения с ЦБ")
        self._updated.setToolTip(message)


def create_widget(parent=None):
    return CurrencyWidget(parent)
