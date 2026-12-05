"""Виджет температуры процессора."""

from liquid_api import TempWidget

WIDGET_ID = "temperature"
WIDGET_NAME = "Температура CPU"
DEFAULT_SIZE = (360, 230)
MIN_SIZE = (300, 190)


def create_widget(parent=None):
    return TempWidget(parent)
