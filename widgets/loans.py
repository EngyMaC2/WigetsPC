"""Ставки по ипотеке и потребительским кредитам."""

from liquid_api import GlassCard, MiniChart
from PyQt6.QtWidgets import QGridLayout, QLabel

WIDGET_ID = "loans"
WIDGET_NAME = "Ставки по кредитам"
DEFAULT_SIZE = (400, 310)
MIN_SIZE = (300, 230)

MONTHS = ["Янв", "Фев", "Мар", "Апр", "Май", "Июн", "Июл"]
MORTGAGE = [20.25, 20.10, 19.80, 19.50, 19.20, 18.90, 18.73]
CONSUMER = [28.70, 28.40, 27.90, 27.40, 26.90, 26.50, 26.10]


class LoansWidget(GlassCard):
    """Две линии: ипотека и потребительские кредиты."""

    def __init__(self, parent=None):
        super().__init__("Ставки по кредитам", parent)
        self.body.setSpacing(7)

        values = QGridLayout()
        values.setHorizontalSpacing(14)
        values.setVerticalSpacing(1)
        mortgage_title = QLabel("Ипотека")
        mortgage_title.setObjectName("caption")
        mortgage_value = QLabel("18,73%")
        mortgage_value.setObjectName("heroValue")
        mortgage_detail = QLabel("первичка · вторичка 18,68%")
        mortgage_detail.setObjectName("dataCaption")
        consumer_title = QLabel("Потребкредит")
        consumer_title.setObjectName("caption")
        consumer_value = QLabel("26,10%")
        consumer_value.setObjectName("heroValue")
        consumer_detail = QLabel("наличными · средняя")
        consumer_detail.setObjectName("dataCaption")
        values.addWidget(mortgage_title, 0, 0)
        values.addWidget(consumer_title, 0, 1)
        values.addWidget(mortgage_value, 1, 0)
        values.addWidget(consumer_value, 1, 1)
        values.addWidget(mortgage_detail, 2, 0)
        values.addWidget(consumer_detail, 2, 1)
        self.body.addLayout(values)

        self._chart = MiniChart()
        self._chart.setMinimumHeight(90)
        self._chart.set_series(
            [
                {
                    "label": "Ипотека",
                    "values": MORTGAGE,
                    "color": "#7DD3FC",
                    "fill": True,
                },
                {
                    "label": "Потребкредит",
                    "values": CONSUMER,
                    "color": "#F0ABFC",
                },
            ],
            labels=MONTHS,
            show_legend=True,
        )
        self.body.addWidget(self._chart, 1)

        hint = QLabel("Динамика 2026 · ориентир по рынку")
        hint.setObjectName("caption")
        self.body.addWidget(hint)

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        self._chart.set_theme(theme)


def create_widget(parent=None):
    return LoansWidget(parent)
