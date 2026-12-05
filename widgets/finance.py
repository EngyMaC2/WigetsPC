"""Виджет калькулятора вкладов."""

from liquid_api import FinanceWidget

WIDGET_ID = "finance"
WIDGET_NAME = "Калькулятор вкладов"
DEFAULT_SIZE = (360, 380)
MIN_SIZE = (270, 300)


def create_widget(parent=None):
    return FinanceWidget(parent)
