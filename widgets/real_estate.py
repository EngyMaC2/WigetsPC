"""Цены на недвижимость: живые объявления с резервным источником.

Основной источник — Яндекс Недвижимость. Если он отдаёт капчу/403 или
вёрстка изменилась, виджет автоматически пробует мобильный Яндекс, затем
Этажи/Росриэлт. Данные не подставляются из демо-массивов: при отсутствии
сети показывается последний успешный кэш и явная ошибка.
"""

import json
import re
from datetime import datetime
from statistics import mean

from liquid_api import GlassCard, MiniChart, TextFetcher
from PyQt6.QtCore import QSettings, QTimer
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton

WIDGET_ID = "real_estate"
WIDGET_NAME = "Цены на недвижимость"
DEFAULT_SIZE = (400, 320)
MIN_SIZE = (300, 240)

CHROME_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
)

# Первый URL — основной, второй — мобильный Яндекс, третий — независимый
# резерв Этажи/Росриэлт. Для вторички те же три уровня.
NEW_URLS = (
    "https://realty.yandex.ru/chelyabinsk/kupit/kvartira/novostroyki/",
    "https://m.realty.yandex.ru/chelyabinsk/kupit/kvartira/novostroyki/",
    "https://chel.etagi.com/zastr/",
)
OLD_URLS = (
    "https://realty.yandex.ru/chelyabinsk/kupit/kvartira/vtorichniy-rynok/",
    "https://m.realty.yandex.ru/chelyabinsk/kupit/kvartira/vtorichniy-rynok/",
    "https://chel.etagi.com/vtorichnoe/",
)


def _parse_yandex(html: str) -> dict:
    """Достаёт цены и площади из начального JSON-состояния Яндекса."""
    prices = [
        int(value)
        for value in re.findall(
            r'"price":\{"currency":"RUR","value":(\d+)', html
        )
    ]
    if not prices:
        prices = [
            int(value)
            for value in re.findall(
                r'"price":\{"value":(\d+),"currency":"RUR"', html
            )
        ]
    areas = [
        float(value)
        for value in re.findall(r'"area":\{"value":([\d.]+)', html)
    ]
    pairs = [
        (price, area)
        for price, area in zip(prices, areas)
        if area > 1 and price > 0
    ]
    if not pairs:
        raise ValueError("Яндекс: в ответе нет объявлений")

    square_meters = [price / area for price, area in pairs]
    count_match = re.search(r'"offerCount":(\d+)', html)
    return {
        "avg_price": mean(price for price, _area in pairs),
        "avg_sqm": mean(square_meters),
        "min_sqm": min(square_meters),
        "max_sqm": max(square_meters),
        "sample": len(pairs),
        "count": int(count_match.group(1)) if count_match else 0,
        "source": "Яндекс Недвижимость",
    }


def _parse_etagi(html: str) -> dict:
    """Резервный источник: карточки Этажи/Росриэлт с ценой за м²."""
    prices = [
        float(value)
        for value in re.findall(r'"price_m2":"?([\d.]+)"?', html)
    ]
    prices = [value for value in prices if value > 10_000]
    if len(prices) < 3:
        raise ValueError("Этажи: в ответе нет цен за м²")

    # На странице есть основной список и похожие объекты. Первые 30 значений
    # относятся к текущей выдаче, остальные могут дублировать её.
    prices = prices[:30]
    count_match = re.search(
        r'data-testid="flats_listing_objects_count"[^>]*>([^<]+)', html
    )
    count = 0
    if count_match:
        digits = re.sub(r"\D", "", count_match.group(1))
        count = int(digits) if digits else 0
    return {
        "avg_price": 0,
        "avg_sqm": mean(prices),
        "min_sqm": min(prices),
        "max_sqm": max(prices),
        "sample": len(prices),
        "count": count,
        "source": "Этажи / Росриэлт",
    }


PARSERS = {
    "yandex": _parse_yandex,
    "etagi": _parse_etagi,
}


class RealEstateWidget(GlassCard):
    """Средние цены по новостройкам и вторичке Челябинска."""

    def __init__(self, parent=None):
        super().__init__("Цены на недвижимость", parent)
        self.body.setSpacing(7)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        self._data: dict = {}
        self._history: list[dict] = []
        self._queue: list[tuple[str, str, str]] = []
        self._current_kind = ""
        self._partial: dict[str, dict] = {}
        self._last_error = ""
        self._loading = False

        top = QHBoxLayout()
        top.setSpacing(6)
        self._updated = QLabel("Загрузка…")
        self._updated.setObjectName("caption")
        top.addWidget(self._updated, 1)
        self._refresh_button = QPushButton("↻")
        self._refresh_button.setObjectName("calendarNav")
        self._refresh_button.setFixedWidth(30)
        self._refresh_button.setToolTip("Обновить объявления")
        self._refresh_button.clicked.connect(self._refresh)
        top.addWidget(self._refresh_button)
        self.body.addLayout(top)

        values = QGridLayout()
        values.setHorizontalSpacing(14)
        values.setVerticalSpacing(1)
        new_title = QLabel("Новостройки")
        new_title.setObjectName("caption")
        self._new_value = QLabel("—")
        self._new_value.setObjectName("valueMedium")
        self._new_detail = QLabel("")
        self._new_detail.setObjectName("dataCaption")
        old_title = QLabel("Вторичка")
        old_title.setObjectName("caption")
        self._old_value = QLabel("—")
        self._old_value.setObjectName("valueMedium")
        self._old_detail = QLabel("")
        self._old_detail.setObjectName("dataCaption")
        values.addWidget(new_title, 0, 0)
        values.addWidget(old_title, 0, 1)
        values.addWidget(self._new_value, 1, 0)
        values.addWidget(self._old_value, 1, 1)
        values.addWidget(self._new_detail, 2, 0)
        values.addWidget(self._old_detail, 2, 1)
        self.body.addLayout(values)

        self._chart = MiniChart()
        self._chart.setMinimumHeight(90)
        self.body.addWidget(self._chart, 1)

        self._hint = QLabel("Живые объявления · Челябинск · средняя цена за м²")
        self._hint.setObjectName("caption")
        self._hint.setWordWrap(True)
        self.body.addWidget(self._hint)

        self._fetcher = TextFetcher(self)
        self._fetcher.text_ready.connect(self._on_text)
        self._fetcher.failed.connect(self._on_failed)

        self._load_cache()
        self._timer = QTimer(self)
        self._timer.setInterval(30 * 60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        self._chart.set_theme(theme)

    def _load_cache(self) -> None:
        raw_data = self._settings.value("widgets/real_estate/cache", "")
        raw_history = self._settings.value("widgets/real_estate/history", "")
        if raw_data:
            try:
                self._data = json.loads(str(raw_data))
            except (TypeError, ValueError, json.JSONDecodeError):
                self._data = {}
        if raw_history:
            try:
                self._history = list(json.loads(str(raw_history)))
            except (TypeError, ValueError, json.JSONDecodeError):
                self._history = []
        if self._data:
            self._render()
            self._updated.setText("Последние данные")

    def _refresh(self) -> None:
        if self._loading:
            return
        self._partial = {}
        self._last_error = ""
        self._queue = [
            ("new", url, "yandex" if "yandex" in url else "etagi")
            for url in NEW_URLS
        ] + [
            ("old", url, "yandex" if "yandex" in url else "etagi")
            for url in OLD_URLS
        ]
        self._updated.setText("Обновление…")
        self._next_request()

    def _next_request(self) -> None:
        while self._queue:
            kind, url, parser_name = self._queue.pop(0)
            if kind in self._partial:
                continue
            self._current_kind = kind
            self._loading = True
            self._fetcher.get(
                url,
                timeout_ms=25_000,
                user_agent=CHROME_UA,
            )
            self._last_parser = parser_name
            return
        self._loading = False
        self._finish()

    def _on_text(self, text: str) -> None:
        if not self._loading:
            return
        parser = PARSERS.get(getattr(self, "_last_parser", "yandex"), _parse_yandex)
        try:
            self._partial[self._current_kind] = parser(text)
        except (ValueError, TypeError) as exc:
            self._last_error = str(exc)
        self._loading = False
        self._next_request()

    def _on_failed(self, message: str) -> None:
        if not self._loading:
            return
        self._last_error = message
        self._loading = False
        self._next_request()

    def _finish(self) -> None:
        if "new" in self._partial and "old" in self._partial:
            self._apply(
                {"new": self._partial["new"], "old": self._partial["old"]},
                datetime.now().isoformat(timespec="minutes"),
            )
        else:
            self._failed(self._last_error or "Источники не вернули данные")

    def _apply(self, data: dict, updated: str) -> None:
        self._data = data
        self._settings.setValue("widgets/real_estate/cache", json.dumps(data))
        self._history.append(
            {
                "date": updated,
                "new": data["new"]["avg_sqm"],
                "old": data["old"]["avg_sqm"],
            }
        )
        self._history = self._history[-24:]
        self._settings.setValue(
            "widgets/real_estate/history", json.dumps(self._history)
        )
        self._updated.setText(f"Обновлено {updated[11:16]}")
        self._updated.setToolTip("")
        self._render()

    def _render(self) -> None:
        if not self._data:
            return
        new = self._data["new"]
        old = self._data["old"]
        self._new_value.setText(self._price(new["avg_sqm"]))
        self._old_value.setText(self._price(old["avg_sqm"]))
        self._new_detail.setText(self._detail(new))
        self._old_detail.setText(self._detail(old))
        sources = {
            new.get("source", "Яндекс Недвижимость"),
            old.get("source", "Яндекс Недвижимость"),
        }
        source = " + ".join(sorted(sources))
        if len(self._history) < 2:
            self._chart.set_series(
                [
                    {
                        "label": "Новостройки",
                        "values": [
                            new.get("min_sqm", new["avg_sqm"]),
                            new.get("max_sqm", new["avg_sqm"]),
                        ],
                        "color": "#7DD3FC",
                        "fill": True,
                    },
                    {
                        "label": "Вторичка",
                        "values": [
                            old.get("min_sqm", old["avg_sqm"]),
                            old.get("max_sqm", old["avg_sqm"]),
                        ],
                        "color": "#FCD34D",
                    },
                ],
                labels=["мин", "макс"],
                show_legend=True,
            )
            self._hint.setText(f"{source} · Челябинск · диапазон цен по объявлениям")
            return
        self._chart.set_series(
            [
                {
                    "label": "Новостройки",
                    "values": [item["new"] for item in self._history],
                    "color": "#7DD3FC",
                    "fill": True,
                },
                {
                    "label": "Вторичка",
                    "values": [item["old"] for item in self._history],
                    "color": "#FCD34D",
                },
            ],
            labels=[item["date"][5:10] for item in self._history],
            show_legend=True,
        )
        self._hint.setText(f"{source} · Челябинск · средняя по объявлениям")

    @staticmethod
    def _detail(item: dict) -> str:
        sample = int(item.get("sample", 0))
        count = int(item.get("count", 0))
        if count:
            return f"{sample} объявл. · {count:,} всего".replace(",", " ")
        return f"{sample} объявл."

    @staticmethod
    def _price(value: float) -> str:
        formatted = f"{round(value):,}".replace(",", " ")
        return f"{formatted} ₽/м²"

    def _failed(self, message: str) -> None:
        if self._data:
            self._updated.setText("Нет соединения · последние данные")
        else:
            self._updated.setText("Нет данных источников")
        self._updated.setToolTip(message)


def create_widget(parent=None):
    return RealEstateWidget(parent)
