"""Курсы валют ЦБ РФ, выбор валют и конвертер."""

import json
import xml.etree.ElementTree as ET

from liquid_api import GlassCard, GlassCheckBox, TextFetcher
from PyQt6.QtCore import QSettings, Qt, QTimer
from PyQt6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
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
DEFAULT_CODES = ["USD", "EUR", "CNY", "KZT"]
ALL_CODES = ["USD", "EUR", "CNY", "GBP", "JPY", "TRY", "KZT", "BYN"]
CONVERT_CODES = ["RUB", *ALL_CODES]
CURRENCY_NAMES = {
    "RUB": "Российский рубль",
    "USD": "Доллар США",
    "EUR": "Евро",
    "CNY": "Китайский юань",
    "GBP": "Фунт стерлингов",
    "JPY": "Японская иена",
    "TRY": "Турецкая лира",
    "KZT": "Казахстанский тенге",
    "BYN": "Белорусский рубль",
}


def _parse_number(text: str) -> float | None:
    normalized = str(text).replace(" ", "").replace(",", ".")
    try:
        value = float(normalized)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _format_amount(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",")


class CurrencyWidget(GlassCard):
    """Курсы ЦБ, закреплённые валюты и конвертер RUB/KZT/другие."""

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
        self._rates: dict[str, float] = {"RUB": 1.0}

        top = QHBoxLayout()
        top.setSpacing(6)
        self._updated = QLabel("Загрузка…")
        self._updated.setObjectName("caption")
        top.addWidget(self._updated, 1)
        self._converter_button = QPushButton("Конвертер")
        self._converter_button.setObjectName("calendarNav")
        self._converter_button.setToolTip("Открыть конвертер валют")
        self._converter_button.clicked.connect(self._toggle_converter)
        top.addWidget(self._converter_button)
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

        self._pages = QStackedWidget()
        self.body.addWidget(self._pages, 1)

        self._rates_page = QWidget()
        rates_layout = QVBoxLayout(self._rates_page)
        rates_layout.setContentsMargins(0, 0, 0, 0)
        rates_layout.setSpacing(7)
        self._rows_box = QWidget()
        self._rows_layout = QGridLayout(self._rows_box)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setHorizontalSpacing(8)
        self._rows_layout.setVerticalSpacing(5)
        self._rows_layout.setColumnStretch(1, 1)
        self._rows_layout.setColumnMinimumWidth(2, 72)
        self._rows_layout.setColumnMinimumWidth(3, 44)
        rates_layout.addWidget(self._rows_box)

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
        rates_layout.addWidget(self._choices)
        rates_layout.addStretch(1)
        self._pages.addWidget(self._rates_page)

        self._build_converter_page()
        self._rebuild_rows()
        self._fetcher = TextFetcher(self)
        self._fetcher.text_ready.connect(self._apply)
        self._fetcher.failed.connect(self._failed)
        self._timer = QTimer(self)
        self._timer.setInterval(30 * 60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def _build_converter_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)

        nav = QHBoxLayout()
        nav.setSpacing(6)
        back = QPushButton("Курсы")
        back.setObjectName("calendarClock")
        back.setToolTip("Вернуться к курсам")
        back.clicked.connect(self._show_rates)
        title = QLabel("Конвертер валют")
        title.setObjectName("calendarTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        swap = QPushButton("⇄")
        swap.setObjectName("calendarNav")
        swap.setFixedWidth(30)
        swap.setToolTip("Поменять валюты местами")
        swap.clicked.connect(self._swap_currencies)
        nav.addWidget(back)
        nav.addWidget(title, 1)
        nav.addWidget(swap)
        layout.addLayout(nav)

        amount_caption = QLabel("Сумма")
        amount_caption.setObjectName("caption")
        layout.addWidget(amount_caption)
        self._amount_edit = QLineEdit("10000")
        self._amount_edit.setPlaceholderText("Например, 10000")
        self._amount_edit.setClearButtonEnabled(True)
        self._amount_edit.textChanged.connect(self._recalculate)
        layout.addWidget(self._amount_edit)

        currencies = QHBoxLayout()
        currencies.setSpacing(6)
        self._from_combo = self._make_currency_combo()
        arrow = QLabel("→")
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._to_combo = self._make_currency_combo()
        currencies.addWidget(self._from_combo, 1)
        currencies.addWidget(arrow)
        currencies.addWidget(self._to_combo, 1)
        layout.addLayout(currencies)

        self._converter_result = QLabel("—")
        self._converter_result.setObjectName("valueMedium")
        self._converter_result.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._converter_result.setWordWrap(True)
        layout.addWidget(self._converter_result)
        self._converter_hint = QLabel("Курсы ЦБ РФ загрузятся автоматически")
        self._converter_hint.setObjectName("caption")
        self._converter_hint.setWordWrap(True)
        self._converter_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._converter_hint)
        layout.addStretch(1)

        self._converter_page = page
        self._pages.addWidget(page)
        self._from_combo.setCurrentIndex(CONVERT_CODES.index("RUB"))
        self._to_combo.setCurrentIndex(CONVERT_CODES.index("KZT"))

    def _make_currency_combo(self) -> QComboBox:
        combo = QComboBox()
        combo.blockSignals(True)
        for code in CONVERT_CODES:
            combo.addItem(code, code)
            combo.setItemData(
                combo.count() - 1,
                CURRENCY_NAMES[code],
                Qt.ItemDataRole.ToolTipRole,
            )
        combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        combo.setMinimumContentsLength(4)
        combo.blockSignals(False)
        combo.currentIndexChanged.connect(self._recalculate)
        return combo

    def _toggle_converter(self) -> None:
        if self._pages.currentWidget() is self._converter_page:
            self._show_rates()
        else:
            self._show_converter()

    def _show_converter(self) -> None:
        self._pages.setCurrentWidget(self._converter_page)
        self._converter_button.setVisible(False)
        self._choose_button.setVisible(False)
        self._recalculate()

    def _show_rates(self) -> None:
        self._pages.setCurrentWidget(self._rates_page)
        self._converter_button.setVisible(True)
        self._converter_button.setText("Конвертер")
        self._converter_button.setToolTip("Открыть конвертер валют")
        self._choose_button.setVisible(True)

    def _swap_currencies(self) -> None:
        from_index = self._from_combo.currentIndex()
        to_index = self._to_combo.currentIndex()
        self._from_combo.setCurrentIndex(to_index)
        self._to_combo.setCurrentIndex(from_index)
        self._recalculate()

    def _recalculate(self) -> None:
        amount = _parse_number(self._amount_edit.text())
        from_code = str(self._from_combo.currentData() or "RUB")
        to_code = str(self._to_combo.currentData() or "KZT")
        if amount is None:
            self._converter_result.setText("—")
            self._converter_hint.setText("Введите положительную сумму")
            return
        if from_code not in self._rates or to_code not in self._rates:
            self._converter_result.setText("—")
            self._converter_hint.setText("Курсы ещё загружаются…")
            return
        rubles = amount if from_code == "RUB" else amount * self._rates[from_code]
        converted = rubles if to_code == "RUB" else rubles / self._rates[to_code]
        self._converter_result.setText(f"{_format_amount(converted)} {to_code}")
        unit_rate = self._rates[from_code] / self._rates[to_code]
        self._converter_hint.setText(
            f"1 {from_code} = {_format_amount(unit_rate)} {to_code} · ЦБ РФ"
        )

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
            value_label.setMinimumWidth(72)
            value_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            delta_label = QLabel("")
            delta_label.setObjectName("dataCaption")
            delta_label.setMinimumWidth(44)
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

    def _update_rates(self, valute: dict) -> None:
        rates = {"RUB": 1.0}
        for code, item in valute.items():
            if code not in ALL_CODES:
                continue
            try:
                nominal = float(item.get("Nominal", 1)) or 1.0
                rates[code] = float(item["Value"]) / nominal
            except (KeyError, TypeError, ValueError):
                continue
        self._rates = rates
        self._recalculate()

    def _apply(self, text: str) -> None:
        if self._fallback:
            self._apply_xml(text)
            return
        try:
            data = json.loads(text)
            valute = data["Valute"]
            self._update_rates(valute)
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
            self._update_rates(
                {
                    code: {
                        "Nominal": item.findtext("Nominal") or "1",
                        "Value": (item.findtext("Value") or "0").replace(",", "."),
                    }
                    for code, item in valute.items()
                }
            )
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
