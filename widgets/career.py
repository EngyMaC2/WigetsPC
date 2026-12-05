"""Карьерный трек: спрос на профессию за 5 лет и прогноз."""

from liquid_api import GlassCard, MiniChart
from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton

WIDGET_ID = "career"
WIDGET_NAME = "Карьерный трек"
DEFAULT_SIZE = (400, 340)
MIN_SIZE = (300, 290)

PROFESSIONS = {
    "Python": {
        "name": "Python-разработчик",
        "history": [100, 108, 119, 131, 146],
        "forecast": 158,
    },
    "Data": {
        "name": "Аналитик данных",
        "history": [100, 112, 126, 145, 163],
        "forecast": 181,
    },
    "Design": {
        "name": "UX/UI-дизайнер",
        "history": [100, 104, 111, 116, 120],
        "forecast": 124,
    },
    "DevOps": {
        "name": "DevOps-инженер",
        "history": [100, 115, 133, 151, 171],
        "forecast": 193,
    },
}


class CareerWidget(GlassCard):
    """Интерактивный график спроса по профессиям."""

    def __init__(self, parent=None):
        super().__init__("Карьерный трек", parent)
        self.body.setSpacing(7)

        chips = QHBoxLayout()
        chips.setSpacing(5)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        for key, item in PROFESSIONS.items():
            button = QPushButton(key)
            button.setObjectName("careerChip")
            button.setCheckable(True)
            button.setToolTip(item["name"])
            button.clicked.connect(
                lambda checked=False, value=key: self._select(value)
            )
            self._group.addButton(button)
            self._buttons[key] = button
            chips.addWidget(button)
        chips.addStretch(1)
        self.body.addLayout(chips)

        self._title = QLabel("")
        self._title.setObjectName("dataValue")
        self._title.setWordWrap(True)
        self.body.addWidget(self._title)

        self._chart = MiniChart()
        self._chart.setMinimumHeight(100)
        self.body.addWidget(self._chart, 1)

        self._caption = QLabel("")
        self._caption.setObjectName("caption")
        self._caption.setWordWrap(True)
        self.body.addWidget(self._caption)

        self._select("Python")

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        self._chart.set_theme(theme)

    def _select(self, key: str) -> None:
        item = PROFESSIONS[key]
        self._buttons[key].setChecked(True)
        self._title.setText(item["name"])
        history = item["history"]
        forecast = item["forecast"]
        forecast_series = [history[-1]] * (len(history) - 1) + [forecast]
        growth = (forecast - history[0]) / history[0] * 100
        self._chart.set_series(
            [
                {
                    "label": "Спрос",
                    "values": history,
                    "color": "#7DD3FC",
                    "fill": True,
                },
                {
                    "label": "Прогноз",
                    "values": forecast_series,
                    "color": "#A7F3D0",
                    "dashed": True,
                },
            ],
            labels=["2022", "2023", "2024", "2025", "2026", "2027"],
            show_legend=True,
        )
        self._caption.setText(
            f"Индекс спроса 2022 = 100 · прогноз 2027: {forecast} "
            f"({growth:+.0f}% за 6 лет)"
        )


def create_widget(parent=None):
    return CareerWidget(parent)
