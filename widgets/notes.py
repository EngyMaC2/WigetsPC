"""Быстрая заметка: сохранить мысль, продиктовать, отправить дальше."""

import subprocess
import sys
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from liquid_api import GlassCard
from PyQt6.QtCore import QSettings, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QGridLayout,
    QLabel,
    QPushButton,
    QTextEdit,
)

WIDGET_ID = "notes"
WIDGET_NAME = "Быстрая заметка"
DEFAULT_SIZE = (380, 360)
MIN_SIZE = (300, 260)

# Если микрофон не успел остановиться за отведённое время, поток нельзя
# удалять вместе с окном: QThread упадёт с «Destroyed while running».
_ORPHAN_WORKERS: set[QThread] = set()


class _SpeechWorker(QThread):
    recognized = pyqtSignal(str)
    failed = pyqtSignal(str)
    status = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._cancelled = False

    def stop(self) -> None:
        self._cancelled = True
        self.requestInterruption()

    def run(self) -> None:
        try:
            import pyaudio  # проверяем, что есть доступ к микрофону
            import speech_recognition as sr
        except (ImportError, OSError):
            self.status.emit("Устанавливаю SpeechRecognition и PyAudio…")
            command = [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "SpeechRecognition",
                "PyAudio",
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
            except Exception as exc:  # noqa: BLE001 — pip может зависнуть/не запуститься
                self.failed.emit(f"Не удалось запустить pip: {exc}")
                return
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip()[-500:]
                self.failed.emit(
                    "Не удалось установить зависимости для микрофона. "
                    + detail
                )
                return
            try:
                import pyaudio  # noqa: F401
                import speech_recognition as sr
            except (ImportError, OSError) as exc:
                self.failed.emit(f"Зависимости установлены, но микрофон недоступен: {exc}")
                return

        if self._cancelled:
            return
        try:
            recognizer = sr.Recognizer()
            with sr.Microphone() as source:
                audio = recognizer.listen(source, timeout=6, phrase_time_limit=20)
            text = recognizer.recognize_google(audio, language="ru-RU")
            if not self._cancelled:
                self.recognized.emit(text)
        except Exception as exc:  # noqa: BLE001 — микрофон/сеть могут быть недоступны
            if not self._cancelled:
                self.failed.emit(str(exc))


class NotesWidget(GlassCard):
    """Одна быстрая заметка с экспортом в письмо, напоминание или документ."""

    def __init__(self, parent=None):
        super().__init__("Быстрая заметка", parent)
        self.body.setSpacing(6)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        self._worker = None

        self._editor = QTextEdit()
        self._editor.setAcceptRichText(False)
        self._editor.setPlaceholderText("Что нужно запомнить?")
        self._editor.setPlainText(str(self._settings.value("widgets/notes/text", "")))
        self._editor.setMinimumHeight(100)
        self._editor.setStyleSheet(
            "QTextEdit { background: rgba(255,255,255,0.04); "
            "border: 1px solid rgba(255,255,255,0.08); border-radius: 12px; "
            "color: #FFFFFF; padding: 8px; font-size: 13px; }"
            "QTextEdit:focus { border: 1px solid rgba(130,180,255,0.55); }"
        )
        self.body.addWidget(self._editor, 1)

        actions = QGridLayout()
        actions.setHorizontalSpacing(6)
        actions.setVerticalSpacing(5)
        self._mic_button = self._action_button("Голос")
        self._mic_button.clicked.connect(self._dictate)
        email_button = self._action_button("Письмо")
        email_button.clicked.connect(self._make_email)
        reminder_button = self._action_button("Напоминание")
        reminder_button.clicked.connect(self._make_reminder)
        document_button = self._action_button("Документ")
        document_button.clicked.connect(self._make_document)
        actions.addWidget(self._mic_button, 0, 0)
        actions.addWidget(email_button, 0, 1)
        actions.addWidget(reminder_button, 1, 0)
        actions.addWidget(document_button, 1, 1)
        self.body.addLayout(actions)

        self._status = QLabel("Заметка сохраняется автоматически")
        self._status.setObjectName("caption")
        self._status.setWordWrap(True)
        self.body.addWidget(self._status)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._save)
        self._editor.textChanged.connect(self._save_timer.start)

    def _action_button(self, text: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("calendarNav")
        button.setMinimumHeight(28)
        return button

    def _save(self) -> None:
        self._settings.setValue("widgets/notes/text", self._editor.toPlainText())

    def _dictate(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self._mic_button.setEnabled(False)
        self._status.setText("Слушаю…")
        self._worker = _SpeechWorker(self)
        self._worker.recognized.connect(self._on_speech)
        self._worker.failed.connect(self._on_speech_failed)
        self._worker.status.connect(self._on_speech_status)
        self._worker.finished.connect(lambda: self._mic_button.setEnabled(True))
        self._worker.start()

    def _on_speech_status(self, message: str) -> None:
        self._status.setText(message)

    def _on_speech(self, text: str) -> None:
        prefix = "\n" if self._editor.toPlainText().strip() else ""
        self._editor.setPlainText(self._editor.toPlainText() + prefix + text)
        self._status.setText("Распознано и сохранено")

    def _on_speech_failed(self, message: str) -> None:
        self._status.setText("Не удалось распознать речь")
        self._status.setToolTip(message)

    def stop(self) -> None:
        """Не даём QThread остаться живым при закрытии виджета."""
        worker = self._worker
        self._worker = None
        if worker is None or not worker.isRunning():
            return
        worker.stop()
        if worker.wait(1500):
            return
        # Микрофон/PyAudio не всегда прерывается сразу. Отвязываем поток от
        # окна и держим ссылку до finished, иначе Qt уничтожит работающий QThread.
        worker.setParent(None)
        _ORPHAN_WORKERS.add(worker)
        worker.finished.connect(lambda w=worker: _ORPHAN_WORKERS.discard(w))

    def _note_text(self) -> str:
        text = self._editor.toPlainText().strip()
        return text or "Быстрая заметка"

    def _make_email(self) -> None:
        text = self._note_text()
        subject = text.splitlines()[0][:80]
        webbrowser.open(
            "mailto:?subject=" + quote(subject) + "&body=" + quote(text)
        )
        self._status.setText("Открыто письмо с текстом заметки")

    def _make_reminder(self) -> None:
        text = self._note_text()
        due = (datetime.now() + timedelta(days=1)).strftime("%Y%m%dT090000")
        content = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Liquid Glass//Notes//RU\r\n"
            "BEGIN:VEVENT\r\n"
            f"UID:{datetime.now().timestamp()}@liquid-glass\r\n"
            f"DTSTART:{due}\r\n"
            f"SUMMARY:{text.splitlines()[0][:80]}\r\n"
            f"DESCRIPTION:{text.replace(chr(10), ' ')[:500]}\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        path = self._export_file("reminder.ics", content)
        self._status.setText(f"Напоминание: {path.name}")

    def _make_document(self) -> None:
        text = self._note_text()
        path = self._export_file(
            f"note-{datetime.now():%Y%m%d-%H%M%S}.md",
            f"# Быстрая заметка\n\n{text}\n",
        )
        self._status.setText(f"Документ: {path.name}")

    def _export_file(self, name: str, content: str) -> Path:
        documents = Path.home() / "Documents"
        folder = documents if documents.exists() else Path.home()
        path = folder / name
        path.write_text(content, encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        return path


def create_widget(parent=None):
    return NotesWidget(parent)
