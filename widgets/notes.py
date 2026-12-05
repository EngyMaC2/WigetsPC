"""Быстрая заметка: сохранить мысль, продиктовать, отправить дальше."""

import subprocess
import sys
import time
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

# Параметры захвата повторяют прежний listen(timeout=6, phrase_time_limit=20)
# и стандартную паузу SpeechRecognition 0.8 с.
AUDIO_RATE = 16000
AUDIO_CHANNELS = 1
AUDIO_SAMPLE_WIDTH = 2
AUDIO_BLOCK_MS = 30
AUDIO_LISTEN_TIMEOUT = 6.0
AUDIO_PHRASE_LIMIT = 20.0
AUDIO_PAUSE_THRESHOLD = 0.8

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
            sr, sd, np = self._load_audio_stack()
        except Exception as exc:  # noqa: BLE001 — установка/PortAudio могут падать
            if not self._cancelled:
                self.failed.emit(str(exc))
            return
        if self._cancelled:
            return
        try:
            recognizer = sr.Recognizer()
            audio = self._record(recognizer, sr, sd, np)
            if audio is None or self._cancelled:
                return
            text = recognizer.recognize_google(audio, language="ru-RU")
            if not self._cancelled:
                self.recognized.emit(text)
        except Exception as exc:  # noqa: BLE001 — микрофон/сеть могут быть недоступны
            if not self._cancelled:
                self.failed.emit(str(exc))

    def _load_audio_stack(self):
        """Импортирует sounddevice для захвата; при отсутствии — ставит pip."""
        try:
            import numpy as np
            import sounddevice as sd
            import speech_recognition as sr

            return sr, sd, np
        except (ImportError, OSError):
            self.status.emit("Устанавливаю SpeechRecognition, sounddevice и numpy…")
            command = [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                "SpeechRecognition>=3.10",
                "sounddevice>=0.4",
                "numpy",
            ]
            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=180,
                    check=False,
                )
            except Exception as exc:
                raise RuntimeError(f"Не удалось запустить pip: {exc}") from exc
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "").strip()[-500:]
                raise RuntimeError(
                    "Не удалось установить зависимости для микрофона. " + detail
                )
            try:
                import numpy as np
                import sounddevice as sd
                import speech_recognition as sr

                return sr, sd, np
            except (ImportError, OSError) as exc:
                raise RuntimeError(
                    f"Зависимости установлены, но микрофон недоступен: {exc}"
                ) from exc

    def _record(self, recognizer, sr, sd, np):
        """Пишет фразу через sounddevice и возвращает готовый sr.AudioData.

        Аналог recognizer.listen: до 6 с ждём начало речи, затем пишем не
        дольше 20 с и останавливаемся после 0.8 с тишины. RMS считается по
        блокам 30 мс, поэтому GUI-поток не блокируется.
        """
        if self._cancelled:
            return None
        threshold = float(getattr(recognizer, "energy_threshold", 300.0) or 300.0)
        block_frames = max(1, int(AUDIO_RATE * AUDIO_BLOCK_MS / 1000))
        chunks = []
        pending_silence = []
        speech_started = False
        speech_started_at = 0.0
        silence_since = None
        started_at = time.monotonic()

        stream = sd.InputStream(
            samplerate=AUDIO_RATE,
            channels=AUDIO_CHANNELS,
            dtype="int16",
            blocksize=block_frames,
        )
        with stream:
            while not self._cancelled:
                block, _overflowed = stream.read(block_frames)
                if self._cancelled:
                    return None
                samples = np.asarray(block, dtype=np.int16)
                if samples.size:
                    rms = float(
                        np.sqrt(np.mean(np.square(samples.astype(np.float64))))
                    )
                else:
                    rms = 0.0
                now = time.monotonic()

                if not speech_started:
                    if rms >= threshold:
                        speech_started = True
                        speech_started_at = now
                        chunks.append(samples.copy())
                    elif now - started_at >= AUDIO_LISTEN_TIMEOUT:
                        raise sr.WaitTimeoutError("Речь не обнаружена")
                    continue

                if rms < threshold:
                    if silence_since is None:
                        silence_since = now
                    pending_silence.append(samples.copy())
                    if now - silence_since >= AUDIO_PAUSE_THRESHOLD:
                        break
                else:
                    if pending_silence:
                        chunks.extend(pending_silence)
                        pending_silence.clear()
                    silence_since = None
                    chunks.append(samples.copy())
                if now - speech_started_at >= AUDIO_PHRASE_LIMIT:
                    break

        if not chunks:
            raise sr.WaitTimeoutError("Речь не обнаружена")
        recording = np.concatenate(chunks, axis=0)
        return sr.AudioData(recording.tobytes(), AUDIO_RATE, AUDIO_SAMPLE_WIDTH)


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
        # Микрофон/PortAudio не всегда прерывается сразу. Отвязываем поток от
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
