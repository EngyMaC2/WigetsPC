"""Шаблон нового виджета. Скопируйте файл, переименуйте и измените метаданные.

Файлы, начинающиеся с "_", загрузчик не показывает в меню.
"""

from liquid_api import GlassCard
from PyQt6.QtWidgets import QLabel

WIDGET_ID = "my_widget"
WIDGET_NAME = "Мой виджет"
DEFAULT_SIZE = (360, 220)
MIN_SIZE = (220, 140)


class MyWidget(GlassCard):
    def __init__(self, parent=None):
        super().__init__("Мой виджет", parent)
        self.body.addWidget(QLabel("Здесь может быть ваш контент"))
        self.body.addStretch(1)


def create_widget(parent=None):
    return MyWidget(parent)
