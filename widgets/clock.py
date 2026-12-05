"""Виджет часов и даты."""

from liquid_api import ClockWidget

WIDGET_ID = "clock"
WIDGET_NAME = "Часы и дата"
DEFAULT_SIZE = (520, 300)
MIN_SIZE = (280, 180)


def create_widget(parent=None):
    return ClockWidget(parent)
