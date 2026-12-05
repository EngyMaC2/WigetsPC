"""Виджет мониторинга CPU и RAM."""

from liquid_api import SystemWidget

WIDGET_ID = "system"
WIDGET_NAME = "Система"
DEFAULT_SIZE = (360, 250)
MIN_SIZE = (180, 170)


def create_widget(parent=None):
    return SystemWidget(parent)
