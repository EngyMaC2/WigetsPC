"""Виджет калькулятора вкладов."""

from liquid_api import FinanceWidget

WIDGET_ID = "finance"
WIDGET_NAME = "Калькулятор вкладов"
DEFAULT_SIZE = (360, 430)
MIN_SIZE = (320, 380)


def create_widget(parent=None):
    return FinanceWidget(parent)
