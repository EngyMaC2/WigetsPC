"""Ставки по кредитам: живые средневзвешенные данные Банка России."""

import json
import re
import subprocess
import sys
import urllib.request
from io import BytesIO

from liquid_api import GlassCard, MiniChart
from PyQt6.QtCore import QSettings, QThread, QTimer, pyqtSignal
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton

WIDGET_ID = "loans"
WIDGET_NAME = "Ставки по кредитам"
DEFAULT_SIZE = (400, 320)
MIN_SIZE = (300, 240)

LOANS_URL = "https://www.cbr.ru/vfs/statistics/pdko/int_rat/loans_ind_new.xlsx"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) LiquidGlassWidgets/1.0"
MONTHS = {
    "Январь": "Янв", "Февраль": "Фев", "Март": "Мар", "Апрель": "Апр",
    "Май": "Май", "Июнь": "Июн", "Июль": "Июл", "Август": "Авг",
    "Сентябрь": "Сен", "Октябрь": "Окт", "Ноябрь": "Ноя", "Декабрь": "Дек",
}
MONTH_RE = re.compile(r"^(" + "|".join(MONTHS) + r")\s+\d{4}$")


class _LoansWorker(QThread):
    ready = pyqtSignal(list, str)
    failed = pyqtSignal(str)

    def run(self) -> None:
        try:
            try:
                from openpyxl import load_workbook
            except ImportError:
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pip",
                        "install",
                        "--disable-pip-version-check",
                        "openpyxl",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
                if result.returncode != 0:
                    raise RuntimeError("Не удалось установить openpyxl") from None
                from openpyxl import load_workbook

            request = urllib.request.Request(
                LOANS_URL, headers={"User-Agent": USER_AGENT}
            )
            with urllib.request.urlopen(request, timeout=25) as response:
                payload = response.read()
            workbook = load_workbook(
                BytesIO(payload), data_only=True, read_only=True
            )
            try:
                sheet = workbook["ставки_руб"]
                rows = list(sheet.iter_rows(values_only=True))
            finally:
                workbook.close()

            all_col = None
            auto_col = None
            for row in rows[:12]:
                for index, value in enumerate(row):
                    header = str(value or "").strip().lower()
                    if "все виды кредитов" in header:
                        all_col = index
                    if "автокредиты" in header:
                        auto_col = index
            if all_col is None or auto_col is None:
                raise ValueError("columns not found")

            data = []
            for row in rows:
                month = row[0]
                if not isinstance(month, str) or MONTH_RE.match(month.strip()) is None:
                    continue
                all_value = row[all_col] if all_col < len(row) else None
                auto_value = row[auto_col] if auto_col < len(row) else None
                if not isinstance(all_value, (int, float)):
                    continue
                if not isinstance(auto_value, (int, float)):
                    continue
                month_name = month.strip().split()[0]
                data.append(
                    (MONTHS[month_name], float(all_value), float(auto_value), month.strip())
                )
            if len(data) < 2:
                raise ValueError("not enough rows")
            self.ready.emit(data[-12:], data[-1][3])
        except Exception as exc:  # noqa: BLE001 — сеть/формат XLSX могут меняться
            self.failed.emit(str(exc))


class LoansWidget(GlassCard):
    """Две линии: все кредиты физлицам и автокредиты по данным ЦБ."""

    def __init__(self, parent=None):
        super().__init__("Ставки по кредитам", parent)
        self.body.setSpacing(7)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        self._worker = None
        self._data: list[tuple[str, float, float, str]] = []

        top = QHBoxLayout()
        top.setSpacing(6)
        self._updated = QLabel("Загрузка…")
        self._updated.setObjectName("caption")
        top.addWidget(self._updated, 1)
        self._refresh_button = QPushButton("↻")
        self._refresh_button.setObjectName("calendarNav")
        self._refresh_button.setFixedWidth(30)
        self._refresh_button.setToolTip("Обновить данные ЦБ")
        self._refresh_button.clicked.connect(self._refresh)
        top.addWidget(self._refresh_button)
        self.body.addLayout(top)

        values = QGridLayout()
        values.setHorizontalSpacing(14)
        values.setVerticalSpacing(1)
        all_title = QLabel("Все кредиты")
        all_title.setObjectName("caption")
        self._all_value = QLabel("—")
        self._all_value.setObjectName("heroValue")
        self._all_detail = QLabel("")
        self._all_detail.setObjectName("dataCaption")
        auto_title = QLabel("Автокредиты")
        auto_title.setObjectName("caption")
        self._auto_value = QLabel("—")
        self._auto_value.setObjectName("heroValue")
        self._auto_detail = QLabel("")
        self._auto_detail.setObjectName("dataCaption")
        values.addWidget(all_title, 0, 0)
        values.addWidget(auto_title, 0, 1)
        values.addWidget(self._all_value, 1, 0)
        values.addWidget(self._auto_value, 1, 1)
        values.addWidget(self._all_detail, 2, 0)
        values.addWidget(self._auto_detail, 2, 1)
        self.body.addLayout(values)

        self._chart = MiniChart()
        self._chart.setMinimumHeight(90)
        self.body.addWidget(self._chart, 1)

        self._hint = QLabel("ЦБ РФ · средневзвешенные ставки по кредитам физлицам")
        self._hint.setObjectName("caption")
        self._hint.setWordWrap(True)
        self.body.addWidget(self._hint)

        self._load_cache()
        self._timer = QTimer(self)
        self._timer.setInterval(12 * 60 * 60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def set_theme(self, theme) -> None:
        super().set_theme(theme)
        self._chart.set_theme(theme)

    def _load_cache(self) -> None:
        raw = self._settings.value("widgets/loans/cache", "")
        if not raw:
            return
        try:
            data = json.loads(str(raw))
            self._data = [
                (str(label), float(all_rate), float(auto_rate), str(month))
                for label, all_rate, auto_rate, month in data
            ]
            self._render()
            self._updated.setText(f"ЦБ РФ · {self._data[-1][3]}")
        except (TypeError, ValueError, json.JSONDecodeError):
            self._data = []

    def _refresh(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._updated.setText("Обновление…")
        self._worker = _LoansWorker(self)
        self._worker.ready.connect(self._apply)
        self._worker.failed.connect(self._failed)
        self._worker.finished.connect(self._worker_done)
        self._worker.start()

    def _worker_done(self) -> None:
        self._worker = None

    def _apply(self, data: list, month: str) -> None:
        self._data = [
            (str(label), float(all_rate), float(auto_rate), str(month_value))
            for label, all_rate, auto_rate, month_value in data
        ]
        self._settings.setValue("widgets/loans/cache", json.dumps(self._data))
        self._updated.setText(f"ЦБ РФ · {month}")
        self._updated.setToolTip("")
        self._render()

    def _render(self) -> None:
        if not self._data:
            return
        current = self._data[-1]
        previous = self._data[-2] if len(self._data) > 1 else current
        self._all_value.setText(self._percent(current[1]))
        self._auto_value.setText(self._percent(current[2]))
        self._all_detail.setText(self._delta(current[1] - previous[1]))
        self._auto_detail.setText(self._delta(current[2] - previous[2]))
        self._chart.set_series(
            [
                {
                    "label": "Все кредиты",
                    "values": [item[1] for item in self._data],
                    "color": "#7DD3FC",
                    "fill": True,
                },
                {
                    "label": "Автокредиты",
                    "values": [item[2] for item in self._data],
                    "color": "#F0ABFC",
                },
            ],
            labels=[item[0] for item in self._data],
            show_legend=True,
        )

    @staticmethod
    def _percent(value: float) -> str:
        return f"{value:.2f}%".replace(".", ",")

    @staticmethod
    def _delta(value: float) -> str:
        if abs(value) < 0.005:
            return "без изменений за месяц"
        sign = "+" if value > 0 else "−"
        number = f"{abs(value):.2f}".replace(".", ",")
        return f"{sign}{number} п.п. за месяц"

    def _failed(self, message: str) -> None:
        if self._data:
            self._updated.setText("Нет соединения · последние данные")
        else:
            self._updated.setText("Нет данных ЦБ")
        self._updated.setToolTip(message)


def create_widget(parent=None):
    return LoansWidget(parent)
