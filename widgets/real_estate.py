"""Цены на недвижимость: новостройки и вторичка."""

from liquid_api import GlassCard, MiniChart
from PyQt6.QtWidgets import QGridLayout, QLabel

WIDGET_ID = "real_estate"
WIDGET_NAME = "Цены на недвижимость"
DEFAULT_SIZE = (400, 310)
MIN_SIZE = (300, 230)

MONTHS = ["Янв", "Фев", "Мар", "Апр", "Май", "Июн", "Июл"]
NEW_BUILD = [108.0, 109.2, 110.1, 110.8, 111.5, 111.9, 112.4]
SECONDARY = [96.1, 96.8, 97.2, 97.8, 98.1, 98.5, 98.7]


class RealEstateWidget(GlassCard):
    """Мини-график цен за квадратный метр."""

    def __init__(self, parent=None):
        super().__init__("Цены на недвижимость", parent)
        self.body.setSpacing(7)

        values = QGridLayout()
        values.setHorizontalSpacing(14)
        values.setVerticalSpacing(1)
        new_title = QLabel("Новостройки")
        new_title.setObjectName("caption")
        new_value = QLabel("112 400 ₽/м²")
        new_value.setObjectName("valueMedium")
        new_detail = QLabel("+3,9% с января")
        new_detail.setObjectName("positive")
        old_title = QLabel("Вторичка")
        old_title.setObjectName("caption")
        old_value = QLabel("98 700 ₽/м²")
        old_value.setObjectName("valueMedium")
        old_detail = QLabel("+2,7% с января")
        old_detail.setObjectName("positive")
        values.addWidget(new_title, 0, 0)
        values.addWidget(old_title, 0, 1)
        values.addWidget(new_value, 1, 0)
        values.addWidget(old_value, 1, 1)
        values.addWidget(new_detail, 2, 0)
        values.addWidget(old_detail, 2, 1)
        self.body.addLayout(values)

        self._chart = MiniChart()
        self._chart.setMinimumHeight(90)
        self._chart.set_series(
            [
                {
                    "label": "Новостройки",
                    "values": NEW_BUILD,
                    "color": "#7DD3FC",
                    "fill": True,
                },
                {
                    "label": "Вторичка",
                    "values": SECONDARY,
                    "color": "#FCD34D",
                },
            ],
            labels=MONTHS,
            show_legend=True,
        )
        self.body.addWidget(self._chart, 1)

        hint = QLabel("Челябинск · тыс. ₽/м² · демо-динамика")
        hint.setObjectName("caption")
        self.body.addWidget(hint)

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        self._chart.set_theme(theme)


def create_widget(parent=None):
    return RealEstateWidget(parent)
