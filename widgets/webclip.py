"""Веб-клип: превращает выбранный элемент страницы в живой виджет."""

import json
import re
from html.parser import HTMLParser

from liquid_api import AnimatedButton, GlassCard, TextFetcher
from PyQt6.QtCore import QSettings, QTimer, QUrl
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

WIDGET_ID = "webclip"
WIDGET_NAME = "Веб-клип"
DEFAULT_SIZE = (400, 360)
MIN_SIZE = (300, 250)

try:  # QtWebEngine не обязателен: без него работает разбор статического HTML.
    from PyQt6.QtWebEngineWidgets import QWebEnginePage

    WEBENGINE_AVAILABLE = True
except ImportError:
    QWebEnginePage = None
    WEBENGINE_AVAILABLE = False


class _Node:
    __slots__ = ("attrs", "children", "parent", "tag", "text")

    def __init__(self, tag: str, attrs: dict, parent: "_Node | None"):
        self.tag = tag
        self.attrs = attrs
        self.children: list[_Node] = []
        self.parent = parent
        self.text = ""

    def inner_text(self) -> str:
        parts = [self.text]
        for child in self.children:
            if child.tag not in {"script", "style", "noscript"}:
                parts.append(child.inner_text())
        return " ".join(part.strip() for part in parts if part.strip())


class _TreeParser(HTMLParser):
    VOID = frozenset({
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    })

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", {}, None)
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(tag.lower(), dict(attrs), self.stack[-1])
        self.stack[-1].children.append(node)
        if tag.lower() not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                self.stack = self.stack[:index]
                break

    def handle_data(self, data):
        self.stack[-1].text += data


def _matches(node: _Node, selector: str) -> bool:
    selector = selector.strip()
    if not selector or node.tag == "root":
        return False
    attr_match = re.fullmatch(r"\[([\w-]+)(?:=[\"']?([^\"'\]]+)[\"']?)?\]", selector)
    if attr_match:
        name, value = attr_match.groups()
        if name not in node.attrs:
            return False
        return value is None or node.attrs.get(name) == value

    tag = None
    ident = None
    classes: list[str] = []
    token = ""
    index = 0
    while index < len(selector):
        char = selector[index]
        if char in "#.":
            if token:
                tag = token
                token = ""
            index += 1
            start = index
            while index < len(selector) and selector[index] not in "#.":
                index += 1
            value = selector[start:index]
            if char == "#":
                ident = value
            else:
                classes.append(value)
            continue
        token += char
        index += 1
    if token:
        tag = token
    if tag and tag != "*" and node.tag != tag:
        return False
    if ident and node.attrs.get("id") != ident:
        return False
    node_classes = set((node.attrs.get("class") or "").split())
    return all(item in node_classes for item in classes)


def _find_all(node: _Node, selector: str) -> list[_Node]:
    found = []
    for child in node.children:
        if _matches(child, selector):
            found.append(child)
        found.extend(_find_all(child, selector))
    return found


def _select(root: _Node, selector: str) -> _Node | None:
    parts = [part for part in selector.replace(">", " ").split() if part]
    if not parts:
        return None
    candidates = _find_all(root, parts[-1])
    if len(parts) == 1:
        return candidates[0] if candidates else None
    for candidate in candidates:
        parent = candidate.parent
        matched = True
        for part in reversed(parts[:-1]):
            while parent is not None and not _matches(parent, part):
                parent = parent.parent
            if parent is None:
                matched = False
                break
            parent = parent.parent
        if matched:
            return candidate
    return None


class WebClipWidget(GlassCard):
    """Живой фрагмент сайта по CSS-селектору."""

    def __init__(self, parent=None):
        super().__init__("Веб-клип", parent)
        self.body.setSpacing(7)
        self._settings = QSettings("LiquidGlass", "Dashboard")
        self._url = str(self._settings.value("widgets/webclip/url", "https://example.com"))
        self._selector = str(
            self._settings.value("widgets/webclip/selector", "p")
        )
        self._page = None

        top = QHBoxLayout()
        top.setSpacing(6)
        self._status = QLabel("Настройте URL и CSS-селектор")
        self._status.setObjectName("caption")
        self._status.setWordWrap(True)
        top.addWidget(self._status, 1)
        self._settings_button = QPushButton("Настроить")
        self._settings_button.setObjectName("calendarNav")
        self._settings_button.clicked.connect(self._toggle_settings)
        top.addWidget(self._settings_button)
        self.body.addLayout(top)

        self._content = QTextBrowser()
        self._content.setOpenExternalLinks(True)
        self._content.setMinimumHeight(70)
        self._content.setStyleSheet(
            "QTextBrowser { background: transparent; border: none; "
            "color: #E6E8EB; padding: 0px; }"
        )
        self._content.setPlainText("Здесь появится фрагмент страницы.")
        self.body.addWidget(self._content, 1)

        self._settings_box = QWidget()
        settings_layout = QVBoxLayout(self._settings_box)
        settings_layout.setContentsMargins(0, 2, 0, 0)
        settings_layout.setSpacing(5)
        self._url_edit = QLineEdit(self._url)
        self._url_edit.setPlaceholderText("https://example.com")
        self._selector_edit = QLineEdit(self._selector)
        self._selector_edit.setPlaceholderText("CSS-селектор, например h1 или #score")
        settings_layout.addWidget(self._url_edit)
        settings_layout.addWidget(self._selector_edit)
        apply_row = QHBoxLayout()
        apply_row.setSpacing(6)
        self._hint = QLabel(
            "Статический HTML — без JS. Для JS-сайтов установите PyQt6-WebEngine."
        )
        self._hint.setObjectName("caption")
        self._hint.setWordWrap(True)
        apply_row.addWidget(self._hint, 1)
        apply_button = AnimatedButton("Применить")
        apply_button.clicked.connect(self._save_settings)
        apply_row.addWidget(apply_button)
        settings_layout.addLayout(apply_row)
        self._settings_box.hide()
        self.body.addWidget(self._settings_box)

        self._fetcher = TextFetcher(self)
        self._fetcher.text_ready.connect(self._apply_html)
        self._fetcher.failed.connect(self._failed)
        self._timer = QTimer(self)
        self._timer.setInterval(60 * 1000)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()
        QTimer.singleShot(50, self._refresh)

    def _toggle_settings(self) -> None:
        self._settings_box.setVisible(not self._settings_box.isVisible())

    def _save_settings(self) -> None:
        url = self._url_edit.text().strip()
        selector = self._selector_edit.text().strip() or "body"
        if not url.startswith(("http://", "https://")):
            self._status.setText("URL должен начинаться с http:// или https://")
            return
        self._url = url
        self._selector = selector
        self._settings.setValue("widgets/webclip/url", url)
        self._settings.setValue("widgets/webclip/selector", selector)
        self._settings_box.hide()
        self._refresh()

    def _refresh(self) -> None:
        self._status.setText("Обновление…")
        if WEBENGINE_AVAILABLE:
            self._refresh_webengine()
            return
        self._fetcher.get(self._url, timeout_ms=15000)

    def _refresh_webengine(self) -> None:
        if self._page is None:
            self._page = QWebEnginePage(self)
            self._page.loadFinished.connect(self._webengine_loaded)
        self._page.load(QUrl(self._url))

    def _webengine_loaded(self, ok: bool) -> None:
        if not ok or self._page is None:
            self._failed("Не удалось загрузить страницу")
            return
        script = (
            "(() => { const node = document.querySelector("
            + json.dumps(self._selector)
            + "); return node ? node.innerText : ''; })()"
        )
        self._page.runJavaScript(script, self._webengine_text)

    def _webengine_text(self, text) -> None:
        text = (text or "").strip()
        if text:
            self._show_text(text)
        else:
            self._status.setText("Элемент не найден по селектору")

    def _apply_html(self, text: str) -> None:
        parser = _TreeParser()
        try:
            parser.feed(text)
        except Exception:  # noqa: BLE001 — HTML с сайта может быть любым
            self._failed("Не удалось разобрать HTML")
            return
        node = _select(parser.root, self._selector)
        if node is None:
            self._status.setText("Элемент не найден по селектору")
            return
        content = re.sub(r"\s+", " ", node.inner_text()).strip()
        if not content:
            self._status.setText("Элемент пустой")
            return
        self._show_text(content)

    def _show_text(self, text: str) -> None:
        self._content.setPlainText(text)
        self._status.setText(f"{self._selector} · {self._url.split('//')[-1][:42]}")

    def _failed(self, message: str) -> None:
        self._status.setText("Не удалось загрузить страницу")
        self._status.setToolTip(message)


def create_widget(parent=None):
    return WebClipWidget(parent)
