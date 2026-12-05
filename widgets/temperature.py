"""Виджет температуры процессора."""

from liquid_api import TempWidget

WIDGET_ID = "temperature"
WIDGET_NAME = "Температура CPU"
DEFAULT_SIZE = (360, 210)
MIN_SIZE = (230, 110)


def create_widget(parent=None):
    return TempWidget(parent)
