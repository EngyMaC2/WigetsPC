"""Цены на недвижимость: живые объявления Яндекс Недвижимости."""

import json
import re
import urllib.request
from datetime import datetime
from statistics import mean

from liquid_api import GlassCard, MiniChart
from PyQt6.QtCore import QSettings, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton

WIDGET_ID = "real_estate"
WIDGET_NAME = "Цены на недвижимость"
DEFAULT_SIZE = (400, 320)
MIN_SIZE = (300, 240)

NEW_URL = "https://realty.yandex.ru/chelyabinsk/kupit/kvartira/novostroyki/"
OLD_URL = "https://realty.yandex.ru/chelyabinsk/kupit/kvartira/vtorichniy-rynok/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
)


def _fetch_page(url: str) -> dict:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=25) as response:
        html = response.read().decode("utf-8", "replace")

    prices = [
        int(value)
        for value in re.findall(r'"price":\{"currency":"RUR","value":(\d+)', html)
    ]
    areas = [
        float(value)
        for value in re.findall(r'"area":\{"value":([\d.]+)', html)
    ]
    if not prices:
        raise ValueError("no offers")

    square_meters = [
        price / area
        for price, area in zip(prices, areas)
        if area > 1
    ]
    if not square_meters:
        raise ValueError("no area")

    count_match = re.search(r'"offerCount":(\d+)', html)
    return {
        "avg_price": mean(prices),
        "avg_sqm": mean(square_meters),
        "min_sqm": min(square_meters),
        "max_sqm": max(square_meters),
        "sample": len(prices),
        "count": int(count_match.group(1)) if count_match else 0,
    }


class _RealEstateWorker(QThread):
    ready = pyqtSignal(dict, str)
    failed = pyqtSignal(str)

    def run(self) -> None:
        try:
            data = {
                "new": _fetch_page(NEW_URL),
                "old": _fetch_page(OLD_URL),
            }
            self.ready.emit(data, datetime.now().isoformat(timespec="minutes"))
        except Exception as exc:  # noqa: BLE001 — вёрстка/сеть могут меняться
            self.failed.emit(str(exc))


class RealEstateWidget(GlassCard):
    """Средние цены по новостройкам и вторичке Челябинска."""

    def __init__(self, parent=None):
        super().__init__("Цены на недвижимость", parent)
        self.body.setSpacing(7)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        self._worker = None
        self._data: dict = {}
        self._history: list[dict] = []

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

        self._hint = QLabel("Яндекс Недвижимость · Челябинск · средняя по объявлениям")
        self._hint.setObjectName("caption")
        self._hint.setWordWrap(True)
        self.body.addWidget(self._hint)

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
        if self._worker is not None and self._worker.isRunning():
            return
        self._updated.setText("Обновление…")
        self._worker = _RealEstateWorker(self)
        self._worker.ready.connect(self._apply)
        self._worker.failed.connect(self._failed)
        self._worker.finished.connect(self._worker_done)
        self._worker.start()

    def _worker_done(self) -> None:
        self._worker = None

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
        self._new_detail.setText(
            f"{new['sample']} объявл. · {new['count']:,} всего".replace(",", " ")
        )
        self._old_detail.setText(
            f"{old['sample']} объявл. · {old['count']:,} всего".replace(",", " ")
        )
        if len(self._history) < 2:
            self._chart.set_series(
                [
                    {
                        "label": "Новостройки",
                        "values": [new.get("min_sqm", new["avg_sqm"]), new.get("max_sqm", new["avg_sqm"])],
                        "color": "#7DD3FC",
                        "fill": True,
                    },
                    {
                        "label": "Вторичка",
                        "values": [old.get("min_sqm", old["avg_sqm"]), old.get("max_sqm", old["avg_sqm"])],
                        "color": "#FCD34D",
                    },
                ],
                labels=["мин", "макс"],
                show_legend=True,
            )
            self._hint.setText(
                "Яндекс Недвижимость · Челябинск · диапазон цен по объявлениям"
            )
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
        self._hint.setText("Яндекс Недвижимость · Челябинск · средняя по объявлениям")

    @staticmethod
    def _price(value: float) -> str:
        formatted = f"{round(value):,}".replace(",", " ")
        return f"{formatted} ₽/м²"

    def _failed(self, message: str) -> None:
        if self._data:
            self._updated.setText("Нет соединения · последние данные")
        else:
            self._updated.setText("Нет данных Яндекс Недвижимости")
        self._updated.setToolTip(message)


def create_widget(parent=None):
    return RealEstateWidget(parent)
