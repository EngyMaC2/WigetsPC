"""Ключевая ставка Банка России с мини-графиком."""

import re
from itertools import pairwise

from liquid_api import GlassCard, MiniChart, TextFetcher
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton

WIDGET_ID = "key_rate"
WIDGET_NAME = "Ключевая ставка ЦБ"
DEFAULT_SIZE = (380, 300)
MIN_SIZE = (280, 220)

KEY_RATE_URL = "https://www.cbr.ru/hd_base/KeyRate/"


class KeyRateWidget(GlassCard):
    """Текущая ключевая ставка и история её изменений."""

    def __init__(self, parent=None):
        super().__init__("Ключевая ставка ЦБ", parent)
        self.body.setSpacing(6)

        hero = QHBoxLayout()
        hero.setSpacing(8)
        self._rate = QLabel("—")
        self._rate.setObjectName("bigValue")
        hero.addWidget(self._rate)
        right = QHBoxLayout()
        right.setSpacing(6)
        self._change = QLabel("")
        self._change.setObjectName("dataCaption")
        right.addWidget(self._change)
        self._refresh_button = QPushButton("↻")
        self._refresh_button.setObjectName("calendarNav")
        self._refresh_button.setFixedWidth(30)
        self._refresh_button.setToolTip("Обновить ключевую ставку")
        self._refresh_button.clicked.connect(self._refresh)
        right.addWidget(self._refresh_button)
        hero.addLayout(right)
        hero.addStretch(1)
        self.body.addLayout(hero)

        self._date = QLabel("Загрузка…")
        self._date.setObjectName("caption")
        self.body.addWidget(self._date)

        self._forecast = QLabel("")
        self._forecast.setObjectName("dataCaption")
        self._forecast.setWordWrap(True)
        self.body.addWidget(self._forecast)

        self._chart = MiniChart()
        self._chart.setMinimumHeight(80)
        self.body.addWidget(self._chart, 1)

        self._status = QLabel("")
        self._status.setObjectName("caption")
        self.body.addWidget(self._status)

        self._fetcher = TextFetcher(self)
        self._fetcher.text_ready.connect(self._apply)
        self._fetcher.failed.connect(self._failed)
        self._timer = QTimer(self)
        self._timer.setInterval(60 * 60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        self._chart.set_theme(theme)

    def _refresh(self) -> None:
        self._status.setText("Обновление…")
        self._fetcher.get(KEY_RATE_URL, timeout_ms=15000)

    def _apply(self, text: str) -> None:
        try:
            settings_match = re.search(r"var settings = (\{.*?\});", text, re.DOTALL)
            if settings_match is None:
                raise ValueError("settings not found")
            settings = settings_match.group(1)
            categories_match = re.search(r'"categories":\[(.*?)\]', settings, re.DOTALL)
            data_match = re.search(r'"data":\[(.*?)\]', settings, re.DOTALL)
            if categories_match is None or data_match is None:
                raise ValueError("series not found")
            categories = re.findall(r'"([^"]+)"', categories_match.group(1))
            values = [
                float(value)
                for value in re.findall(
                    r"-?\d+(?:\.\d+)?", data_match.group(1)
                )
            ]
            if len(categories) < 2 or len(values) < 2:
                raise ValueError("empty series")

            # Оставляем только моменты изменения ставки: так график читается.
            history: list[tuple[str, float]] = []
            for date, value in zip(categories, values):
                if not history or abs(history[-1][1] - value) > 1e-9:
                    history.append((date, value))
            if len(history) < 2:
                history = list(zip(categories[-12:], values[-12:]))

            current = history[-1][1]
            previous = history[-2][1]
            delta = current - previous
            self._rate.setText(f"{current:.2f}%".replace(".", ","))
            self._date.setText(f"Действует с {history[-1][0]}")
            if abs(delta) < 1e-9:
                self._change.setText("без изменений")
                self._change.setObjectName("dataCaption")
            else:
                sign = "+" if delta > 0 else "−"
                number = f"{abs(delta):.2f}".replace(".", ",")
                self._change.setText(f"{sign}{number} п.п.")
                self._change.setObjectName("positive" if delta < 0 else "negative")
            self._change.style().unpolish(self._change)
            self._change.style().polish(self._change)

            up, down, hold = self._rate_outlook(history)
            self._forecast.setText(
                f"Оценка: повышение {up}% · понижение {down}% · пауза {hold}%"
            )
            self._forecast.setToolTip(
                "Эвристика по последним изменениям ключевой ставки ЦБ. "
                "Это не официальный прогноз Банка России."
            )

            points = history[-10:]
            self._chart.set_series(
                [
                    {
                        "label": "Ключевая ставка",
                        "values": [value for _, value in points],
                        "color": "#7DD3FC",
                        "fill": True,
                    }
                ],
                labels=[date[:5] for date, _ in points],
            )
            self._status.setText(f"ЦБ РФ · точек: {len(points)}")
        except (ValueError, TypeError):
            self._failed("Не удалось разобрать страницу ЦБ")

    @staticmethod
    def _rate_outlook(history: list[tuple[str, float]]) -> tuple[int, int, int]:
        """Оценка направления ставки по последним изменениям.

        Это не прогноз ЦБ и не рыночная котировка: модель смотрит на знак
        последнего шага, импульс последних изменений и их волатильность.
        Чем сильнее и свежее движение, тем выше вероятность продолжения.
        """
        values = [value for _, value in history]
        changes = [
            current - previous
            for previous, current in pairwise(values)
            if abs(current - previous) > 1e-9
        ]
        recent = changes[-8:]
        if not recent:
            return 5, 5, 90

        last = recent[-1]
        weights = range(1, len(recent) + 1)
        momentum = sum(
            weight * change for weight, change in zip(weights, recent)
        ) / sum(weights)
        average = sum(abs(change) for change in recent) / len(recent)
        direction = 1 if last > 0 else -1
        if abs(momentum) > average * 0.15:
            direction = 1 if momentum > 0 else -1

        move = min(
            0.72,
            0.18 + 0.10 * average + 0.15 * abs(last) / max(average, 0.25),
        )
        if direction > 0:
            up, down = move * 0.75, move * 0.25
        else:
            up, down = move * 0.25, move * 0.75
        up_percent = round(up * 100)
        down_percent = round(down * 100)
        return up_percent, down_percent, max(0, 100 - up_percent - down_percent)

    def _failed(self, message: str) -> None:
        if self._rate.text() == "—":
            self._rate.setText("N/A")
            self._date.setText("Нет данных ЦБ")
        self._status.setText("Не удалось обновить")
        self._status.setToolTip(message)


def create_widget(parent=None):
    return KeyRateWidget(parent)
