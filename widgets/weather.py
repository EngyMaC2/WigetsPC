"""Погода в Челябинске через Open-Meteo (без API-ключа)."""

import json
from datetime import datetime

from liquid_api import GlassCard, TextFetcher
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout

WIDGET_ID = "weather"
WIDGET_NAME = "Погода · Челябинск"
DEFAULT_SIZE = (380, 300)
MIN_SIZE = (280, 250)

API_URL = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude=55.1644&longitude=61.4368"
    "&current=temperature_2m,relative_humidity_2m,apparent_temperature,"
    "weather_code,wind_speed_10m"
    "&daily=temperature_2m_max,temperature_2m_min,weather_code"
    "&timezone=Asia%2FYekaterinburg&forecast_days=3"
)

WEATHER_CODES = {
    0: ("Ясно", "☀"),
    1: ("Почти ясно", "🌤"),
    2: ("Переменная облачность", "⛅"),
    3: ("Пасмурно", "☁"),
    45: ("Туман", "🌫"),
    48: ("Изморозь", "🌫"),
    51: ("Морось", "🌦"),
    53: ("Морось", "🌦"),
    55: ("Сильная морось", "🌧"),
    61: ("Дождь", "🌧"),
    63: ("Дождь", "🌧"),
    65: ("Сильный дождь", "🌧"),
    71: ("Снег", "🌨"),
    73: ("Снег", "🌨"),
    75: ("Сильный снег", "❄"),
    77: ("Снежная крупа", "🌨"),
    80: ("Ливень", "🌦"),
    81: ("Ливень", "🌧"),
    82: ("Сильный ливень", "⛈"),
    85: ("Снегопад", "🌨"),
    86: ("Снегопад", "❄"),
    95: ("Гроза", "⛈"),
    96: ("Гроза с градом", "⛈"),
    99: ("Гроза с градом", "⛈"),
}


def _weather_text(code: int) -> tuple[str, str]:
    return WEATHER_CODES.get(int(code), ("Облачно", "☁"))


class WeatherWidget(GlassCard):
    """Текущая погода и короткий прогноз на три дня."""

    def __init__(self, parent=None):
        super().__init__("Погода · Челябинск", parent)
        self.body.setSpacing(8)

        current_row = QHBoxLayout()
        current_row.setSpacing(10)
        temp_box = QVBoxLayout()
        temp_box.setSpacing(0)
        self._temperature = QLabel("—")
        self._temperature.setObjectName("bigValue")
        self._description = QLabel("Загрузка…")
        self._description.setObjectName("caption")
        temp_box.addWidget(self._temperature)
        temp_box.addWidget(self._description)
        current_row.addLayout(temp_box, 1)
        self.body.addLayout(current_row)

        self._details = QLabel("")
        self._details.setObjectName("caption")
        self._details.setWordWrap(True)
        self.body.addWidget(self._details)

        self._forecast = QGridLayout()
        self._forecast.setHorizontalSpacing(8)
        self._forecast.setVerticalSpacing(2)
        for column in range(3):
            self._forecast.setColumnStretch(column, 1)
        self.body.addLayout(self._forecast)

        self._status = QLabel("")
        self._status.setObjectName("caption")
        self._status.setWordWrap(True)
        self.body.addWidget(self._status)
        self.body.addStretch(1)

        self._fetcher = TextFetcher(self)
        self._fetcher.text_ready.connect(self._apply)
        self._fetcher.failed.connect(self._failed)
        self._timer = QTimer(self)
        self._timer.setInterval(15 * 60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def _refresh(self) -> None:
        if not self._status.text() or self._status.text() == "Нет соединения":
            self._status.setText("Обновление…")
        self._fetcher.get(API_URL)

    def _apply(self, text: str) -> None:
        try:
            data = json.loads(text)
            current = data["current"]
            daily = data["daily"]
            code = int(current.get("weather_code", 0))
            description, _ = _weather_text(code)
            self._temperature.setText(f"{current['temperature_2m']:+.0f}°C")
            self._description.setText(description)
            feels = current.get("apparent_temperature", 0)
            humidity = current.get("relative_humidity_2m", 0)
            wind = current.get("wind_speed_10m", 0)
            self._details.setText(
                f"Ощущается {feels:+.0f}° · влажность {humidity:.0f}% · "
                f"ветер {wind:.1f} м/с"
            )

            while self._forecast.count():
                item = self._forecast.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()

            dates = daily.get("time", [])[:3]
            for column, date_text in enumerate(dates):
                day = datetime.strptime(date_text, "%Y-%m-%d")
                day_name = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")[day.weekday()]
                block = QLabel(
                    f"{day_name}\n"
                    f"{daily['temperature_2m_max'][column]:+.0f}° / "
                    f"{daily['temperature_2m_min'][column]:+.0f}°"
                )
                block.setObjectName("caption")
                block.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self._forecast.addWidget(block, 0, column)
            self._status.setText("Open-Meteo · обновлено только что")
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            self._failed("Некорректный ответ погоды")

    def _failed(self, message: str) -> None:
        if self._temperature.text() == "—":
            self._status.setText("Нет соединения")
        else:
            self._status.setText("Не удалось обновить, показаны старые данные")
        self._status.setToolTip(message)


def create_widget(parent=None):
    return WeatherWidget(parent)
