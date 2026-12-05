"""Веб-клип: живой фрагмент выбранного окна Windows.

Пользователь выбирает окно приложения, затем выделяет фрагмент на снимке
этого окна и включает «Следить». Виджет периодически снимает окно через
PrintWindow и показывает только выбранный прямоугольник. Если приложение
свёрнуто и Windows не отдаёт новый кадр, остаётся последний удачный кадр.
"""

import ctypes
import os
import sys
from ctypes import wintypes

from liquid_api import GlassCard, GlassCheckBox
from PyQt6.QtCore import QPoint, QRect, QSettings, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

WIDGET_ID = "webclip"
WIDGET_NAME = "Веб-клип"
DEFAULT_SIZE = (420, 380)
MIN_SIZE = (320, 280)

_ORPHAN_WORKERS: set[QThread] = set()

WINDOW_CAPTURE_AVAILABLE = False
if sys.platform == "win32":
    try:
        import win32gui
        import win32process
        import win32ui

        WINDOW_CAPTURE_AVAILABLE = True
    except ImportError:
        WINDOW_CAPTURE_AVAILABLE = False


def _process_name(pid: int) -> str:
    try:
        import psutil

        return psutil.Process(pid).name()
    except Exception:  # noqa: BLE001 — процесс мог завершиться
        return ""


def list_windows() -> list[tuple[int, str, str, bool]]:
    """Возвращает видимые окна: hwnd, заголовок, процесс, свёрнуто ли."""
    if not WINDOW_CAPTURE_AVAILABLE:
        return []
    own_pid = os.getpid()
    result: list[tuple[int, str, str, bool]] = []

    def callback(hwnd, _extra):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        title = win32gui.GetWindowText(hwnd).strip()
        if not title:
            return True
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
        except Exception:  # noqa: BLE001 — защитное окно могло закрыться
            return True
        if pid == own_pid:
            return True
        class_name = win32gui.GetClassName(hwnd)
        if class_name in {
            "Progman",
            "WorkerW",
            "Shell_TrayWnd",
            "Windows.UI.Core.CoreWindow",
        }:
            return True
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        if right - left < 60 or bottom - top < 40:
            return True
        result.append((hwnd, title, _process_name(pid), bool(win32gui.IsIconic(hwnd))))
        return True

    try:
        win32gui.EnumWindows(callback, None)
    except Exception:  # noqa: BLE001 — WinAPI может быть недоступен
        return []
    return sorted(result, key=lambda item: item[1].lower())


def find_window_by_title(title: str) -> int:
    for hwnd, window_title, _process, _minimized in list_windows():
        if window_title == title:
            return hwnd
    return 0


def _window_rect(hwnd: int) -> tuple[int, int, int, int]:
    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    if right - left < 2 or bottom - top < 2:
        _flags, _show, _min_pos, _max_pos, normal = win32gui.GetWindowPlacement(hwnd)
        left, top, right, bottom = normal
    return left, top, right, bottom


def _mostly_black(image: QImage) -> bool:
    if image.isNull():
        return True
    step_x = max(1, image.width() // 24)
    step_y = max(1, image.height() // 24)
    for y in range(0, image.height(), step_y):
        for x in range(0, image.width(), step_x):
            color = image.pixelColor(x, y)
            if max(color.red(), color.green(), color.blue()) > 12:
                return False
    return True


def capture_window(hwnd: int) -> QImage | None:
    """Снимает окно через PrintWindow, не поднимая его на передний план.

    PW_RENDERFULLCONTENT просит приложение отрисовать содержимое в память,
    поэтому окно может быть частично закрыто другим. Для свёрнутых окон
    Windows часто возвращает чёрный кадр — тогда виджет покажет последний
    удачный снимок, а не пустоту.
    """
    if not WINDOW_CAPTURE_AVAILABLE:
        return None
    try:
        hwnd = int(hwnd)
        if not win32gui.IsWindow(hwnd):
            return None
        left, top, right, bottom = _window_rect(hwnd)
        width, height = right - left, bottom - top
        if width < 2 or height < 2:
            return None

        hwnd_dc = win32gui.GetWindowDC(hwnd)
        mfc_dc = win32ui.CreateDCFromHandle(hwnd_dc)
        save_dc = mfc_dc.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        try:
            bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
            save_dc.SelectObject(bitmap)
            user32 = ctypes.windll.user32
            user32.PrintWindow.argtypes = [
                wintypes.HWND,
                wintypes.HDC,
                wintypes.UINT,
            ]
            user32.PrintWindow.restype = wintypes.BOOL

            for flag in (2, 0):  # PW_RENDERFULLCONTENT, затем обычный режим
                result = user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), flag)
                if not result:
                    continue
                info = bitmap.GetInfo()
                bits = bitmap.GetBitmapBits(True)
                image = QImage(
                    bits,
                    info["bmWidth"],
                    info["bmHeight"],
                    info["bmWidthBytes"],
                    QImage.Format.Format_RGB32,
                ).copy()
                if not _mostly_black(image):
                    return image
            return None
        finally:
            win32gui.DeleteObject(bitmap.GetHandle())
            save_dc.DeleteDC()
            mfc_dc.DeleteDC()
            win32gui.ReleaseDC(hwnd, hwnd_dc)
    except Exception:  # noqa: BLE001 — PrintWindow может отказать для защищённых окон
        return None


class WindowPickerDialog(QDialog):
    """Список верхнеуровневых окон Windows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Выбрать окно")
        self.resize(580, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        hint = QLabel("Выберите приложение, фрагмент которого нужно отслеживать:")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        self._list.itemDoubleClicked.connect(lambda _item: self.accept())
        layout.addWidget(self._list, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Выбрать")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._reload()

    def _reload(self) -> None:
        self._list.clear()
        windows = list_windows()
        if not windows:
            item = QListWidgetItem("Окна не найдены. Запустите приложение и повторите.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self._list.addItem(item)
            return
        for hwnd, title, process, minimized in windows:
            suffix = f"  ·  {process}" if process else ""
            if minimized:
                suffix += "  ·  свёрнуто"
            item = QListWidgetItem(f"{title}{suffix}")
            item.setData(Qt.ItemDataRole.UserRole, (hwnd, title))
            item.setToolTip(title)
            self._list.addItem(item)

    def selected_window(self) -> tuple[int, str] | None:
        item = self._list.currentItem()
        if item is None:
            return None
        data = item.data(Qt.ItemDataRole.UserRole)
        return tuple(data) if data else None


class _ImageCanvas(QWidget):
    """Показывает снимок окна и позволяет растянуть по нему рамку."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 300)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._image = QImage()
        self._scaled = QPixmap()
        self._offset = QPoint(0, 0)
        self._origin: QPoint | None = None
        self._selection = QRect()

    def set_image(self, image: QImage) -> None:
        self._image = image
        self._selection = QRect()
        self._rescale()
        self.update()

    def _rescale(self) -> None:
        if self._image.isNull() or self.width() < 2 or self.height() < 2:
            return
        self._scaled = QPixmap.fromImage(self._image).scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._offset = QPoint(
            (self.width() - self._scaled.width()) // 2,
            (self.height() - self._scaled.height()) // 2,
        )

    def selection_original(self) -> QRect:
        if self._selection.isEmpty() or self._scaled.isNull():
            return QRect()
        scale_x = self._image.width() / max(1, self._scaled.width())
        scale_y = self._image.height() / max(1, self._scaled.height())
        x = round((self._selection.x() - self._offset.x()) * scale_x)
        y = round((self._selection.y() - self._offset.y()) * scale_y)
        width = round(self._selection.width() * scale_x)
        height = round(self._selection.height() * scale_y)
        return QRect(x, y, width, height).intersected(
            QRect(0, 0, self._image.width(), self._image.height())
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(18, 18, 22))
        if self._scaled.isNull():
            painter.setPen(QColor("#98A0AA"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Снимок окна")
            return
        painter.drawPixmap(self._offset, self._scaled)
        if not self._selection.isEmpty():
            painter.setPen(QPen(QColor("#7DD3FC"), 2))
            painter.setBrush(QColor(125, 211, 252, 45))
            painter.drawRect(self._selection)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._scaled.isNull():
            return
        point = event.position().toPoint()
        image_rect = QRect(self._offset, self._scaled.size())
        if not image_rect.contains(point):
            return
        self._origin = point
        self._selection = QRect(point, point)
        self.update()

    def mouseMoveEvent(self, event) -> None:
        if self._origin is None:
            return
        image_rect = QRect(self._offset, self._scaled.size())
        point = event.position().toPoint()
        point.setX(max(image_rect.left(), min(image_rect.right(), point.x())))
        point.setY(max(image_rect.top(), min(image_rect.bottom(), point.y())))
        self._selection = QRect(self._origin, point).normalized()
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        self._origin = None
        self.update()


class RegionSelectorDialog(QDialog):
    """Диалог выделения фрагмента на снимке окна."""

    def __init__(self, image: QImage, window_title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Выбрать фрагмент")
        self.resize(920, 620)
        self._canvas = _ImageCanvas()
        self._canvas.set_image(image)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        hint = QLabel(
            f"Окно: {window_title}\n"
            "Обведите мышью фрагмент, который должен показываться в виджете."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addWidget(self._canvas, 1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Выбрать фрагмент")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def selected_crop(self) -> QRect:
        return self._canvas.selection_original()

    def accept(self) -> None:
        if self.selected_crop().width() < 3 or self.selected_crop().height() < 3:
            QMessageBox.information(
                self, "Фрагмент не выбран", "Обведите фрагмент мышью."
            )
            return
        super().accept()


class _CaptureWorker(QThread):
    """Непрерывно снимает окно в фоне, чтобы не блокировать интерфейс."""

    frame_ready = pyqtSignal(QImage)
    state_changed = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, hwnd: int, crop: QRect, parent=None):
        super().__init__(parent)
        self._hwnd = int(hwnd)
        self._crop = QRect(crop)
        self._last_state = ""

    def _state(self, text: str) -> None:
        if text != self._last_state:
            self._last_state = text
            self.state_changed.emit(text)

    def run(self) -> None:
        while not self.isInterruptionRequested():
            if not win32gui.IsWindow(self._hwnd):
                self.failed.emit("Окно закрыто. Выберите другое.")
                return
            image = capture_window(self._hwnd)
            if image is None:
                if win32gui.IsIconic(self._hwnd):
                    self._state("Свернуто · последний кадр")
                else:
                    self._state("Нет нового кадра · последний")
            else:
                crop = self._crop.intersected(
                    QRect(0, 0, image.width(), image.height())
                )
                if crop.isEmpty():
                    self.failed.emit("Фрагмент вне окна. Выберите его заново.")
                    return
                self.frame_ready.emit(image.copy(crop))
                self._state("Прямой эфир")
            # 30 мс — примерно 30 кадров/с; при этом PrintWindow успевает
            # отрисовать кадр и не загружает CPU на 100%.
            self.msleep(30)


class WebClipWidget(GlassCard):
    """Показывает выбранный фрагмент другого окна, даже если оно свёрнуто."""

    def __init__(self, parent=None):
        super().__init__("Веб-клип", parent)
        self.body.setSpacing(6)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        self._hwnd = int(self._settings.value("widgets/webclip/hwnd", 0) or 0)
        self._title = str(self._settings.value("widgets/webclip/title", ""))
        self._crop = self._read_crop()
        self._fragment: QImage | None = None

        top = QHBoxLayout()
        top.setSpacing(6)
        self._status = QLabel("Окно не выбрано")
        self._status.setObjectName("caption")
        self._status.setWordWrap(True)
        top.addWidget(self._status, 1)
        self._window_button = QPushButton("Окно")
        self._window_button.setObjectName("calendarNav")
        self._window_button.setToolTip("Выбрать любое окно приложения")
        self._window_button.clicked.connect(self._choose_window)
        top.addWidget(self._window_button)
        self.body.addLayout(top)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self._region_button = QPushButton("Фрагмент")
        self._region_button.setObjectName("calendarNav")
        self._region_button.setToolTip("Выделить область на снимке окна")
        self._region_button.clicked.connect(self._choose_region)
        actions.addWidget(self._region_button)
        self._refresh_button = QPushButton("↻")
        self._refresh_button.setObjectName("calendarNav")
        self._refresh_button.setFixedWidth(30)
        self._refresh_button.setToolTip("Обновить кадр сейчас")
        self._refresh_button.clicked.connect(self._tick)
        actions.addWidget(self._refresh_button)
        self._track = GlassCheckBox("Следить")
        self._track.setToolTip("Показывать фрагмент в реальном времени")
        self._track.toggled.connect(self._toggle_tracking)
        actions.addWidget(self._track)
        actions.addStretch(1)
        self.body.addLayout(actions)

        self._preview = QLabel("Выберите окно и фрагмент")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumHeight(100)
        self._preview.setStyleSheet(
            "QLabel { background: rgba(0,0,0,0.18); border-radius: 12px; "
            "color: #98A0AA; padding: 4px; }"
        )
        self.body.addWidget(self._preview, 1)

        self._hint = QLabel(
            "Непрерывный захват через PrintWindow (~30 кадров/с). "
            "Для свёрнутого окна показывается последний удачный кадр."
        )
        self._hint.setObjectName("caption")
        self._hint.setWordWrap(True)
        self.body.addWidget(self._hint)

        self._worker: _CaptureWorker | None = None
        if not WINDOW_CAPTURE_AVAILABLE:
            self._status.setText("Захват окон доступен только в Windows")
            self._window_button.setEnabled(False)
            self._region_button.setEnabled(False)
        QTimer.singleShot(50, self._restore)

    def _read_crop(self) -> QRect:
        raw = str(self._settings.value("widgets/webclip/crop", ""))
        parts = raw.split(",")
        if len(parts) == 4:
            try:
                return QRect(*(int(value) for value in parts))
            except ValueError:
                return QRect()
        return QRect()

    def _save_crop(self, crop: QRect) -> None:
        self._crop = crop
        self._settings.setValue(
            "widgets/webclip/crop",
            f"{crop.x()},{crop.y()},{crop.width()},{crop.height()}",
        )

    def _restore(self) -> None:
        if not WINDOW_CAPTURE_AVAILABLE:
            return
        if self._hwnd and not win32gui.IsWindow(self._hwnd):
            self._hwnd = find_window_by_title(self._title)
        if self._hwnd:
            self._status.setText(f"Окно: {self._title[:38]}")
        if self._crop.isValid() and not self._crop.isEmpty():
            self._tick()
        if bool(self._settings.value("widgets/webclip/tracking", False)):
            self._track.setChecked(True)

    def _choose_window(self) -> None:
        if not WINDOW_CAPTURE_AVAILABLE:
            self._status.setText("Захват окон доступен только в Windows")
            return
        dialog = WindowPickerDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected = dialog.selected_window()
        if selected is None:
            return
        self._stop_capture()
        self._hwnd, self._title = selected
        self._settings.setValue("widgets/webclip/hwnd", self._hwnd)
        self._settings.setValue("widgets/webclip/title", self._title)
        self._settings.setValue("widgets/webclip/crop", "")
        self._crop = QRect()
        self._status.setText(f"Окно: {self._title[:38]}")
        self._hint.setText("Теперь выделите фрагмент на снимке окна.")
        QTimer.singleShot(100, self._choose_region)

    def _choose_region(self) -> None:
        if not self._hwnd:
            self._status.setText("Сначала выберите окно")
            return
        was_tracking = self._track.isChecked()
        self._stop_capture()
        image = capture_window(self._hwnd)
        if image is None:
            self._status.setText("Не удалось получить кадр. Разверните окно и повторите.")
            if was_tracking and not self._crop.isEmpty():
                self._start_capture()
            return
        dialog = RegionSelectorDialog(image, self._title, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            if was_tracking and not self._crop.isEmpty():
                self._start_capture()
            return
        crop = dialog.selected_crop()
        if crop.isEmpty():
            if was_tracking and not self._crop.isEmpty():
                self._start_capture()
            return
        self._save_crop(crop)
        self._fragment = image.copy(crop)
        self._show_fragment(self._fragment)
        self._status.setText("Фрагмент выбран. Включите «Следить».")
        self._hint.setText("Галочка «Следить» включает непрерывный захват.")
        if was_tracking:
            self._start_capture()

    def _stop_capture(self) -> None:
        if self._worker is None:
            return
        worker = self._worker
        self._worker = None
        worker.requestInterruption()
        if worker.wait(2000):
            return
        worker.setParent(None)
        _ORPHAN_WORKERS.add(worker)
        worker.finished.connect(lambda w=worker: _ORPHAN_WORKERS.discard(w))

    def _start_capture(self) -> None:
        self._stop_capture()
        self._worker = _CaptureWorker(self._hwnd, self._crop, self)
        self._worker.frame_ready.connect(self._on_frame)
        self._worker.state_changed.connect(self._status.setText)
        self._worker.failed.connect(self._on_capture_failed)
        self._worker.start()

    def _on_frame(self, image: QImage) -> None:
        self._show_fragment(image)

    def _on_capture_failed(self, message: str) -> None:
        self._stop_capture()
        self._status.setText(message)
        self._track.blockSignals(True)
        self._track.setChecked(False)
        self._track.blockSignals(False)
        self._settings.setValue("widgets/webclip/tracking", False)

    def _toggle_tracking(self, checked: bool) -> None:
        self._settings.setValue("widgets/webclip/tracking", checked)
        if not checked:
            self._stop_capture()
            return
        if not self._hwnd or self._crop.isEmpty():
            self._track.blockSignals(True)
            self._track.setChecked(False)
            self._track.blockSignals(False)
            self._status.setText("Сначала выберите окно и фрагмент")
            return
        self._start_capture()

    def _tick(self) -> None:
        """Ручной одиночный кадр, когда непрерывное слежение выключено."""
        if self._worker is not None:
            self._start_capture()
            return
        if not WINDOW_CAPTURE_AVAILABLE or not self._hwnd:
            return
        if not win32gui.IsWindow(self._hwnd):
            self._status.setText("Окно закрыто. Выберите другое.")
            return
        image = capture_window(self._hwnd)
        if image is not None:
            crop = self._crop.intersected(
                QRect(0, 0, image.width(), image.height())
            )
            if crop.isEmpty():
                self._status.setText("Фрагмент вне окна. Выберите его заново.")
                return
            self._show_fragment(image.copy(crop))
            self._status.setText("Кадр обновлён")
            return

        if self._fragment is not None:
            self._show_fragment(self._fragment)
            if win32gui.IsIconic(self._hwnd):
                self._status.setText("Свернуто · последний кадр")
            else:
                self._status.setText("Нет нового кадра · последний")
        else:
            self._status.setText("Нет кадра. Разверните окно и нажмите ↻.")

    def stop(self) -> None:
        self._stop_capture()

    def _show_fragment(self, image: QImage) -> None:
        self._fragment = image
        self._fit_preview()

    def _fit_preview(self) -> None:
        if self._fragment is None or self._preview.width() < 2:
            return
        pixmap = QPixmap.fromImage(self._fragment).scaled(
            self._preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._preview.setPixmap(pixmap)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, self._fit_preview)


def create_widget(parent=None):
    return WebClipWidget(parent)
