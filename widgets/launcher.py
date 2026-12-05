"""Виджет быстрого запуска приложений."""

from liquid_api import LauncherWidget

WIDGET_ID = "launcher"
WIDGET_NAME = "Быстрый запуск"
DEFAULT_SIZE = (360, 210)
MIN_SIZE = (260, 120)


def create_widget(parent=None):
    return LauncherWidget(parent)
