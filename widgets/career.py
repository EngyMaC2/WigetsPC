"""Карьерный трек: живые топ-10 востребованных и дефицитных профессий."""

import json
import urllib.parse
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

from liquid_api import GlassCard
from PyQt6.QtCore import QSettings, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
)

WIDGET_ID = "career"
WIDGET_NAME = "Карьерный трек"
DEFAULT_SIZE = (400, 380)
MIN_SIZE = (300, 300)

# Общий пул профессий, а не захардкоженный рейтинг. Рейтинг строится по
# количеству вакансий, которые API «Работа России» отдаёт в реальном времени.
PROFESSIONS = [
    "Водитель",
    "Учитель",
    "Продавец",
    "Бухгалтер",
    "Медсестра",
    "Программист",
    "Слесарь",
    "Электрик",
    "Сварщик",
    "Повар",
    "Охранник",
    "Курьер",
    "Инженер",
    "Дизайнер",
    "Аналитик",
    "Юрист",
    "Экономист",
    "Маркетолог",
    "Строитель",
    "Токарь",
]

API_URL = "https://opendata.trudvsem.ru/api/v1/vacancies?text={}&limit=1"
USER_AGENT = "LiquidGlassWidgets/1.0 (Windows; career widget)"

_ORPHAN_WORKERS: set[QThread] = set()


class _CareerWorker(QThread):
    ready = pyqtSignal(list, str)
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancelled = False

    def stop(self) -> None:
        self._cancelled = True
        self.requestInterruption()

    def run(self) -> None:
        result: list[tuple[str, int]] = []
        last_error = ""

        def fetch(profession: str) -> tuple[str, int]:
            url = API_URL.format(urllib.parse.quote(profession))
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8", "replace"))
            return profession, int(payload.get("meta", {}).get("total", 0))

        # 20 запросов параллельно: последовательный обход занимал десятки секунд.
        # wait(timeout=...) позволяет быстро выйти из цикла при закрытии виджета,
        # не дожидаясь всех сетевых таймаутов.
        pool = ThreadPoolExecutor(max_workers=20)
        futures = [pool.submit(fetch, name) for name in PROFESSIONS]
        pending = set(futures)
        try:
            while pending and not self._cancelled:
                done, pending = wait(
                    pending, timeout=0.2, return_when=FIRST_COMPLETED
                )
                for future in done:
                    try:
                        result.append(future.result())
                    except Exception as exc:  # noqa: BLE001 — один запрос не ломает рейтинг
                        last_error = str(exc)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if self._cancelled:
            return
        if len(result) < 5:
            self.failed.emit(last_error or "API не вернул данные")
            return
        self.ready.emit(result, datetime.now().isoformat(timespec="minutes"))


class CareerWidget(GlassCard):
    """Топ-10 нужных и топ-10 ненужных профессий по числу вакансий."""

    def __init__(self, parent=None):
        super().__init__("Карьерный трек", parent)
        self.body.setSpacing(6)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        self._data: list[tuple[str, int]] = []
        self._mode = "need"
        self._worker = None

        top = QHBoxLayout()
        top.setSpacing(6)
        self._updated = QLabel("Загрузка…")
        self._updated.setObjectName("caption")
        top.addWidget(self._updated, 1)
        self._refresh_button = QPushButton("Обновить")
        self._refresh_button.setObjectName("calendarNav")
        self._refresh_button.clicked.connect(self._refresh)
        top.addWidget(self._refresh_button)
        self.body.addLayout(top)

        tabs = QHBoxLayout()
        tabs.setSpacing(5)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._need_button = self._tab("Нужны", "need")
        self._unneed_button = self._tab("Не нужны", "unneed")
        tabs.addWidget(self._need_button)
        tabs.addWidget(self._unneed_button)
        tabs.addStretch(1)
        self.body.addLayout(tabs)

        self._summary = QLabel("Топ-10 по числу открытых вакансий")
        self._summary.setObjectName("dataCaption")
        self.body.addWidget(self._summary)

        self._list = QListWidget()
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setMinimumHeight(150)
        self._list.setStyleSheet(
            "QListWidget { background: transparent; border: none; color: #E0E0E0; }"
            "QListWidget::item { border-bottom: 1px solid rgba(255,255,255,0.06); "
            "padding: 1px 0px; }"
            "QScrollBar:vertical { background: transparent; width: 4px; margin: 0; }"
            "QScrollBar::handle:vertical { background: rgba(255,255,255,0.20); "
            "border-radius: 2px; min-height: 18px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self.body.addWidget(self._list, 1)

        self._caption = QLabel("Источник: «Работа России» · данные обновляются автоматически")
        self._caption.setObjectName("caption")
        self._caption.setWordWrap(True)
        self.body.addWidget(self._caption)

        self._need_button.setChecked(True)
        self._list.addItem("Загрузка рейтинга…")
        self._load_cache()
        self._timer = QTimer(self)
        self._timer.setInterval(30 * 60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def _tab(self, text: str, mode: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("careerChip")
        button.setCheckable(True)
        button.clicked.connect(lambda checked=False, value=mode: self._set_mode(value))
        self._group.addButton(button)
        return button

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        self._need_button.setChecked(mode == "need")
        self._unneed_button.setChecked(mode == "unneed")
        self._summary.setText(
            "Топ-10 по числу открытых вакансий"
            if mode == "need"
            else "Топ-10 с наименьшим числом вакансий"
        )
        self._render()

    def _load_cache(self) -> None:
        raw = self._settings.value("widgets/career/cache", "")
        if not raw:
            return
        try:
            data = json.loads(str(raw))
            self._data = [(str(name), int(count)) for name, count in data]
            updated = str(self._settings.value("widgets/career/updated", ""))
            self._updated.setText(self._format_updated(updated))
            self._render()
        except (TypeError, ValueError, json.JSONDecodeError):
            self._data = []

    @staticmethod
    def _format_updated(value: str) -> str:
        try:
            moment = datetime.fromisoformat(value)
            return f"Обновлено {moment:%d.%m %H:%M}"
        except ValueError:
            return "Последние данные"

    def _refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._updated.setText("Обновление…")
        self._worker = _CareerWorker(self)
        self._worker.ready.connect(self._apply)
        self._worker.failed.connect(self._failed)
        self._worker.finished.connect(self._worker_done)
        self._worker.start()

    def _worker_done(self) -> None:
        self._worker = None

    def stop(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is None or not worker.isRunning():
            return
        worker.stop()
        if worker.wait(3000):
            return
        worker.setParent(None)
        _ORPHAN_WORKERS.add(worker)
        worker.finished.connect(lambda w=worker: _ORPHAN_WORKERS.discard(w))

    def _apply(self, data: list, updated: str) -> None:
        self._data = [(str(name), int(count)) for name, count in data]
        self._settings.setValue("widgets/career/cache", json.dumps(self._data))
        self._settings.setValue("widgets/career/updated", updated)
        self._updated.setText(self._format_updated(updated))
        self._updated.setToolTip("")
        self._render()

    def _render(self) -> None:
        self._list.clear()
        if not self._data:
            item = QListWidgetItem("Нет данных. Нажмите «Обновить».")
            item.setForeground(QColor("#98A0AA"))
            self._list.addItem(item)
            return
        ordered = sorted(
            self._data,
            key=lambda item: item[1],
            reverse=self._mode == "need",
        )[:10]
        color = "#34D399" if self._mode == "need" else "#F87171"
        for index, (name, count) in enumerate(ordered, 1):
            item = QListWidgetItem(
                f"{index:2d}.  {name}  ·  {count:,}".replace(",", " ")
            )
            item.setForeground(QColor(color))
            item.setToolTip(f"{name}: {count:,} вакансий".replace(",", " "))
            item.setSizeHint(QSize(0, 19))
            self._list.addItem(item)

    def _failed(self, message: str) -> None:
        if self._data:
            self._updated.setText("Нет соединения · последние данные")
        else:
            self._updated.setText("Нет данных API")
            self._list.clear()
            self._list.addItem("Не удалось загрузить рейтинг")
        self._updated.setToolTip(message)
        self._caption.setText("Источник: «Работа России» · повторите обновление")


def create_widget(parent=None):
    return CareerWidget(parent)
