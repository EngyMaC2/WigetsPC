"""Виджет часов и даты."""

from liquid_api import ClockWidget

WIDGET_ID = "clock"
WIDGET_NAME = "Часы и дата"
DEFAULT_SIZE = (620, 380)
MIN_SIZE = (240, 160)


def create_widget(parent=None):
    return ClockWidget(parent)
