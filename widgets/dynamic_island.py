"""Dynamic Island для Windows: глаза, музыка, файлы и локальный ассистент."""

import os
import subprocess

from liquid_api import GlassCard
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

WIDGET_ID = "dynamic_island"
WIDGET_NAME = "Dynamic Island"
DEFAULT_SIZE = (420, 230)
MIN_SIZE = (300, 64)
WIDGET_CHROME = False
WIDGET_ANCHOR = "top-center"


class EyesWidget(QWidget):
    """Пара глаз: зрачки следят за курсором, есть моргание и эмоции."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mood = "idle"
        self._blink = False
        self._look = QPointF(0, 0)
        self.setFixedSize(58, 28)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._timer = QTimer(self)
        self._timer.setInterval(45)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(2800)
        self._blink_timer.timeout.connect(self._blink_once)
        self._blink_timer.start()

    def set_mood(self, mood: str) -> None:
        self._mood = mood
        self.update()

    def _tick(self) -> None:
        local = self.mapFromGlobal(QCursor.pos())
        center = QPointF(self.width() / 2, self.height() / 2)
        delta = QPointF(local.x(), local.y()) - center
        length = max(1.0, (delta.x() ** 2 + delta.y() ** 2) ** 0.5)
        radius = 4.0 if self._mood == "surprised" else 3.0
        self._look = QPointF(
            delta.x() / length * radius,
            delta.y() / length * radius,
        )
        self.update()

    def _blink_once(self) -> None:
        self._blink = True
        self.update()
        QTimer.singleShot(110, self._end_blink)

    def _end_blink(self) -> None:
        self._blink = False
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        eye_w, eye_h = 21.0, 15.0
        centers = [QPointF(14, 14), QPointF(40, 14)]
        for index, center in enumerate(centers):
            if self._mood == "happy":
                painter.setPen(QPen(QColor(240, 248, 255, 235), 2.2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawArc(
                    int(center.x() - eye_w / 2),
                    int(center.y() - 5),
                    int(eye_w),
                    int(eye_h),
                    0,
                    180 * 16,
                )
                continue
            height = 2.0 if self._blink else eye_h
            painter.setPen(QPen(QColor(255, 255, 255, 150), 1.0))
            painter.setBrush(QColor(245, 250, 255, 235))
            painter.drawEllipse(
                QPointF(center.x(), center.y() - (eye_h - height) / 2),
                eye_w / 2,
                height / 2,
            )
            if not self._blink:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(20, 26, 38, 245))
                offset = self._look
                if index == 1:
                    offset = QPointF(-offset.x(), offset.y())
                painter.drawEllipse(
                    QPointF(center.x() + offset.x(), center.y() + offset.y()),
                    4.0,
                    4.0,
                )
                painter.setBrush(QColor(255, 255, 255, 220))
                painter.drawEllipse(
                    QPointF(
                        center.x() + offset.x() - 1.2,
                        center.y() + offset.y() - 1.3,
                    ),
                    1.1,
                    1.1,
                )


class AlbumArt(QWidget):
    """Обложка демо-трека без внешних картинок."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(46, 46)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        gradient = QLinearGradient(
            QPointF(rect.topLeft()), QPointF(rect.bottomRight())
        )
        gradient.setColorAt(0.0, QColor(125, 211, 252, 240))
        gradient.setColorAt(1.0, QColor(192, 132, 252, 230))
        painter.setPen(QPen(QColor(255, 255, 255, 80), 1))
        painter.setBrush(gradient)
        painter.drawRoundedRect(rect, 11, 11)
        painter.setPen(QColor(255, 255, 255, 235))
        font = QFont("Segoe UI", 18)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "♫")


class FileDropList(QListWidget):
    """Список файлов, который принимает перетаскивание из Проводника."""

    files_dropped = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.DragDropMode.DropOnly)
        self.setMaximumHeight(42)
        self.setStyleSheet(
            "QListWidget { background: rgba(255,255,255,0.04); "
            "border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; "
            "color: #E6E8EB; font-size: 11px; padding: 3px; }"
        )

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        paths = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
        ]
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)


class DynamicIslandCard(GlassCard):
    """Сворачиваемая «пилюля» с музыкой, файлами и командами."""

    def __init__(self, parent=None):
        super().__init__("Dynamic Island", parent)
        self.header.hide()
        self.body.setContentsMargins(12, 7, 12, 8)
        self.body.setSpacing(6)
        self._expanded = False
        self._playing = True
        self._progress = 37
        self._clipboard_files: list[str] = []
        self._mood_timer = QTimer(self)
        self._mood_timer.setSingleShot(True)
        self._mood_timer.timeout.connect(lambda: self._eyes.set_mood("idle"))

        self._top = _TopBar(self)
        top_layout = QHBoxLayout(self._top)
        top_layout.setContentsMargins(2, 0, 2, 0)
        top_layout.setSpacing(8)
        self._eyes = EyesWidget()
        top_layout.addWidget(self._eyes)
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        title = QLabel("LIQUID ISLAND")
        title.setObjectName("cardTitle")
        self._subtitle = QLabel("готов · файлы можно бросить сюда")
        self._subtitle.setObjectName("dataCaption")
        title_box.addWidget(title)
        title_box.addWidget(self._subtitle)
        top_layout.addLayout(title_box, 1)
        self._expand_button = QPushButton("⌄")
        self._expand_button.setObjectName("calendarNav")
        self._expand_button.setFixedSize(24, 24)
        self._expand_button.setToolTip("Развернуть")
        self._expand_button.clicked.connect(self._toggle)
        top_layout.addWidget(self._expand_button)
        close_button = QPushButton("×")
        close_button.setObjectName("calendarNav")
        close_button.setFixedSize(24, 24)
        close_button.setToolTip("Скрыть остров")
        close_button.clicked.connect(lambda: self.window().close())
        top_layout.addWidget(close_button)
        self._top.toggled.connect(self._toggle)
        self.body.addWidget(self._top)

        self._details = QWidget()
        details = QVBoxLayout(self._details)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(5)

        music = QHBoxLayout()
        music.setSpacing(8)
        music.addWidget(AlbumArt())
        track_box = QVBoxLayout()
        track_box.setSpacing(1)
        track = QLabel("Liquid Dreams")
        track.setObjectName("dataValue")
        artist = QLabel("Glass Sessions · демо-трек")
        artist.setObjectName("dataCaption")
        track_box.addWidget(track)
        track_box.addWidget(artist)
        music.addLayout(track_box, 1)
        self._play_button = QPushButton("Ⅱ")
        self._play_button.setObjectName("calendarNav")
        self._play_button.setFixedSize(28, 28)
        self._play_button.setToolTip("Пауза")
        self._play_button.clicked.connect(self._toggle_play)
        music.addWidget(self._play_button)
        details.addLayout(music)

        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(self._progress)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(4)
        self._progress_bar.setStyleSheet(
            "QProgressBar { background: rgba(255,255,255,0.10); border: none; "
            "border-radius: 2px; } QProgressBar::chunk { background: #7DD3FC; "
            "border-radius: 2px; }"
        )
        details.addWidget(self._progress_bar)

        files_row = QHBoxLayout()
        files_row.setSpacing(6)
        self._files_list = FileDropList()
        self._files_list.files_dropped.connect(self._add_files)
        files_row.addWidget(self._files_list, 1)
        copy_button = QPushButton("C")
        copy_button.setObjectName("calendarNav")
        copy_button.setFixedSize(26, 26)
        copy_button.setToolTip("Скопировать файлы в буфер обмена")
        copy_button.clicked.connect(self._copy_files)
        files_row.addWidget(copy_button)
        details.addLayout(files_row)

        assistant = QHBoxLayout()
        assistant.setSpacing(5)
        self._assistant_edit = QLineEdit()
        self._assistant_edit.setPlaceholderText(
            "Команда: открой блокнот / заметка …"
        )
        self._assistant_edit.returnPressed.connect(self._run_assistant)
        assistant.addWidget(self._assistant_edit, 1)
        mic = QPushButton("M")
        mic.setObjectName("calendarNav")
        mic.setFixedSize(28, 28)
        mic.setToolTip("Голосовая команда (нужен SpeechRecognition)")
        mic.clicked.connect(self._voice_hint)
        assistant.addWidget(mic)
        run = QPushButton("→")
        run.setObjectName("calendarNav")
        run.setFixedSize(28, 28)
        run.setToolTip("Выполнить локальную команду")
        run.clicked.connect(self._run_assistant)
        assistant.addWidget(run)
        details.addLayout(assistant)

        self._assistant_status = QLabel("Локальный ассистент: без облака")
        self._assistant_status.setObjectName("dataCaption")
        self._assistant_status.setWordWrap(True)
        details.addWidget(self._assistant_status)
        self.body.addWidget(self._details)

        self._music_timer = QTimer(self)
        self._music_timer.setInterval(1000)
        self._music_timer.timeout.connect(self._tick_music)
        self._music_timer.start()
        QTimer.singleShot(0, self._apply_expanded)

    def notify(self, text: str) -> None:
        """Показать уведомление и развернуть остров."""
        self._subtitle.setText(text)
        self._eyes.set_mood("surprised")
        self._mood_timer.start(1400)
        if not self._expanded:
            self._set_expanded(True)
        self._assistant_status.setText(text)

    def _toggle(self) -> None:
        self._set_expanded(not self._expanded)

    def _set_expanded(self, expanded: bool) -> None:
        self._expanded = expanded
        self._apply_expanded()

    def _apply_expanded(self) -> None:
        self._details.setVisible(self._expanded)
        self._expand_button.setText("⌃" if self._expanded else "⌄")
        self._expand_button.setToolTip(
            "Свернуть" if self._expanded else "Развернуть"
        )
        self._subtitle.setText(
            "музыка · файлы · ассистент"
            if self._expanded
            else "готов · файлы можно бросить сюда"
        )
        self._eyes.set_mood("happy" if self._expanded else "idle")
        window = self.window()
        if window is not None and window is not self:
            target = 230 if self._expanded else 64
            window.resize(window.width(), target + 36)

    def _toggle_play(self) -> None:
        self._playing = not self._playing
        self._play_button.setText("Ⅱ" if self._playing else "▶")
        self._play_button.setToolTip("Пауза" if self._playing else "Играть")

    def _tick_music(self) -> None:
        if self._playing:
            self._progress = (self._progress + 1) % 101
            self._progress_bar.setValue(self._progress)

    def _add_files(self, paths: list[str]) -> None:
        for path in paths:
            if path not in self._clipboard_files:
                self._clipboard_files.append(path)
                self._files_list.addItem(os.path.basename(path))
        self._subtitle.setText(f"файлов в буфере: {len(self._clipboard_files)}")

    def _copy_files(self) -> None:
        if not self._clipboard_files:
            self._assistant_status.setText("Сначала перетащите файлы в остров")
            return
        mime = QMimeData()
        mime.setUrls(
            [QUrl.fromLocalFile(path) for path in self._clipboard_files]
        )
        QApplication.clipboard().setMimeData(mime)
        self._assistant_status.setText(
            f"Скопировано файлов: {len(self._clipboard_files)}"
        )

    def _run_assistant(self) -> None:
        command = self._assistant_edit.text().strip()
        if not command:
            return
        lowered = command.lower()
        if lowered.startswith("открой "):
            target = command[7:].strip().lower()
            apps = {
                "блокнот": "notepad.exe",
                "калькулятор": "calc.exe",
                "проводник": "explorer.exe",
                "браузер": "msedge.exe",
            }
            executable = apps.get(target)
            if executable:
                try:
                    if os.name == "nt":
                        os.startfile(executable)  # type: ignore[attr-defined]
                    else:
                        subprocess.Popen([executable])
                    self._assistant_status.setText(f"Открываю: {target}")
                except OSError as exc:
                    self._assistant_status.setText(
                        f"Не удалось открыть: {exc}"
                    )
            else:
                self._assistant_status.setText(
                    "Понимаю: блокнот, калькулятор, проводник, браузер"
                )
        elif lowered.startswith("заметка "):
            text = command[8:].strip()
            self._assistant_status.setText(f"Заметка: {text[:90]}")
        elif lowered in {"привет", "hello"}:
            self._assistant_status.setText("Привет! Я работаю локально.")
        else:
            self._assistant_status.setText(
                "Попробуйте: «открой блокнот» или «заметка купить хлеб»"
            )
        self._assistant_edit.clear()

    def _voice_hint(self) -> None:
        try:
            import speech_recognition  # noqa: F401
        except ImportError:
            self._assistant_status.setText(
                "Голос: установите SpeechRecognition и PyAudio"
            )
            return
        self._assistant_status.setText(
            "Микрофон доступен: подключите распознавание в Notes-виджете"
        )


class _TopBar(QWidget):
    """Верхняя полоса: перетаскивание окна и клик для раскрытия."""

    toggled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._press_global: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._moved = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setMinimumHeight(40)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._press_global = event.globalPosition().toPoint()
        self._drag_offset = (
            event.globalPosition().toPoint()
            - self.window().frameGeometry().topLeft()
        )
        self._moved = False
        event.accept()

    def mouseMoveEvent(self, event) -> None:
        if (
            self._drag_offset is not None
            and event.buttons() & Qt.MouseButton.LeftButton
        ):
            if (
                self._press_global is not None
                and (
                    event.globalPosition().toPoint()
                    - self._press_global
                ).manhattanLength()
                > 4
            ):
                self._moved = True
            self.window().move(
                event.globalPosition().toPoint() - self._drag_offset
            )
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if self._drag_offset is not None and not self._moved:
            self.toggled.emit()
        self._press_global = None
        self._drag_offset = None
        super().mouseReleaseEvent(event)


def create_widget(parent=None):
    return DynamicIslandCard(parent)
