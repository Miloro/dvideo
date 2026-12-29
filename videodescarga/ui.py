import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QSettings, QSize, QStandardPaths, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar,
    QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from . import engine, theme, updater
from .history import History
from .system import FROZEN, clean_env, open_url
from .update_dialog import UpdateDialog
from .version import VERSION

APP_NAME = "Guardaclip"
OLD_NAME = "VideoDescarga"  # nombre de la app hasta el 28-12-2026
MAX_PARALLEL = 2
SITES = {"Youtube": "YouTube", "Twitter": "X"}
CHIP_COLUMNS = 4
NEW, ACTIVE, DONE, SETTINGS = range(4)
MONTHS = "ene feb mar abr may jun jul ago sep oct nov dic".split()


def load_settings():
    """Ajustes guardados; la primera vez copia los que tenía la app con su nombre anterior."""
    settings = QSettings(APP_NAME, APP_NAME)
    settings.setFallbacksEnabled(False)
    if not settings.allKeys():
        old = QSettings(OLD_NAME, OLD_NAME)
        old.setFallbacksEnabled(False)
        for key in old.allKeys():
            settings.setValue(key, old.value(key))
    return settings


def open_path(path):
    """Abre una carpeta, un archivo o una página con el programa del sistema."""
    url = path if str(path).startswith("https://") else QUrl.fromLocalFile(str(path)).toString()
    if sys.platform.startswith("linux") and FROZEN:
        subprocess.Popen(["xdg-open", str(path)], env=clean_env())
    else:
        QDesktopServices.openUrl(QUrl(url))


def button(text="", icon=None, name="", tip="", on_click=None):
    b = QPushButton(text)
    b.setObjectName(name)
    if icon:
        theme.set_icon(b, icon, on_accent=name == "primary")
        b.setIconSize(QSize(18, 18))
    if tip:
        b.setToolTip(tip)
        b.setAccessibleName(tip)
    if on_click:
        b.clicked.connect(lambda: on_click())
    return b


def label(text="", name="", wrap=False):
    w = QLabel(text)
    w.setObjectName(name)
    w.setTextFormat(Qt.PlainText)  # los títulos vienen de internet
    w.setWordWrap(wrap)
    return w


class ElidedLabel(QLabel):
    """Una sola línea que se recorta con «…» si no cabe."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setToolTip(text if len(text) > 40 else "")

    def paintEvent(self, event):
        painter = QPainter(self)
        text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, self.width())
        painter.setPen(self.palette().windowText().color())
        painter.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, text)


class Thumb(QWidget):
    """Miniatura con esquinas redondeadas, o un icono si no hay imagen."""

    def __init__(self, width, height, icon="video"):
        super().__init__()
        self.setFixedSize(width, height)
        self.icon, self.image = icon, QPixmap()

    def set_image(self, image):
        self.image = image
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 8, 8)
        painter.fillPath(path, QColor(theme.colors["thumb"]))
        if self.image.isNull():
            size = min(24, self.height() - 12)
            painter.drawPixmap((self.width() - size) // 2, (self.height() - size) // 2,
                               theme.pixmap(self.icon, theme.colors["accent"], size))
            return
        painter.setClipPath(path)
        size = self.image.size().scaled(self.size(), Qt.KeepAspectRatioByExpanding)
        painter.drawPixmap(QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2,
                                  size.width(), size.height()), self.image, QRectF(self.image.rect()))


class RangeSlider(QWidget):
    """Línea de tiempo con dos manijas para elegir un fragmento, en segundos."""
    changed = Signal(int, int)
    MARGIN = 10

    def __init__(self):
        super().__init__()
        self.total, self.start, self.end = 1, 0, 1
        self.handle = 1  # manija activa: 0 inicio, 1 fin
        self.setFixedHeight(28)
        self.setMinimumWidth(120)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Fragmento del video")
        self.setToolTip("Arrastra las puntas para elegir un fragmento. Con las flechas del teclado se ajusta de a un segundo.")

    def set_total(self, total):
        self.total = max(1, total)
        self.handle = 1
        self.set_range(0, self.total)

    def set_range(self, start, end):
        """Acomoda los valores para que siempre quede al menos un segundo."""
        self.start = max(0, min(start, self.total - 1))
        self.end = max(self.start + 1, min(end, self.total))
        self.update()
        self.changed.emit(self.start, self.end)

    def _move(self, value):
        if self.handle == 0:
            self.set_range(min(value, self.end - 1), self.end)
        else:
            self.set_range(self.start, max(value, self.start + 1))

    def _x(self, value):
        return self.MARGIN + (self.width() - 2 * self.MARGIN) * value / self.total

    def _value(self, x):
        return round((x - self.MARGIN) * self.total / max(1, self.width() - 2 * self.MARGIN))

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        x = event.position().x()
        to_start, to_end = abs(x - self._x(self.start)), abs(x - self._x(self.end))
        # Si están encimadas, decide el lado en el que se hizo clic.
        self.handle = int(x > self._x(self.end)) if to_start == to_end else int(to_end < to_start)
        self._move(self._value(x))

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self._move(self._value(event.position().x()))

    def keyPressEvent(self, event):
        step = {Qt.Key_Left: -1, Qt.Key_Right: 1, Qt.Key_PageDown: -10, Qt.Key_PageUp: 10}.get(event.key())
        if step:
            self._move((self.end if self.handle else self.start) + step)
        elif event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.handle = 1 - self.handle
            self.update()
        else:
            super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.update()

    focusOutEvent = focusInEvent

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        middle, left, right = self.height() / 2, self._x(self.start), self._x(self.end)
        painter.setBrush(QColor(theme.colors["line"]))
        painter.drawRoundedRect(QRectF(self.MARGIN, middle - 3, self.width() - 2 * self.MARGIN, 6), 3, 3)
        painter.setBrush(QColor(theme.colors["accent"]))
        painter.drawRect(QRectF(left, middle - 3, right - left, 6))
        for i, x in enumerate((left, right)):
            active = self.hasFocus() and i == self.handle
            painter.setPen(QPen(QColor(theme.colors["text" if active else "bg"]), 2))
            painter.drawEllipse(QRectF(x - 8, middle - 8, 16, 16))


class AnalyzeSignals(QObject):
    done = Signal(int, object, bytes)
    failed = Signal(int, str)


class UpdateSignals(QObject):
    found = Signal(object)


class DownloadRow(QFrame):
    """Una descarga en curso o fallida. Las señales llevan los datos al hilo de Qt."""
    progress = Signal(int, str)
    finished = Signal(str, str, object)  # estado, mensaje, DownloadResult
    updated = Signal()
    completed = Signal(object, object)
    removed = Signal(object)
    retried = Signal(object)

    def __init__(self, title, choice, dest, kwargs, image):
        super().__init__(objectName="row")
        self.title, self.choice, self.dest, self.kwargs = title, choice, dest, kwargs
        self.cancel_event = threading.Event()
        self.active = True
        self.percent = -1

        thumb = Thumb(80, 45, "audio" if kwargs.get("audio") else "video")
        thumb.set_image(image)
        self.status = label(name="muted", wrap=True)
        self.bar = QProgressBar(textVisible=False)
        self.retry_btn = button("Reintentar", "retry", on_click=lambda: self.retried.emit(self))
        self.close_btn = button(icon="x", name="tool", on_click=self._on_close)

        text = QVBoxLayout()
        text.setSpacing(6)
        text.addWidget(ElidedLabel(title))
        text.addWidget(self.bar)
        text.addWidget(self.status)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 14)
        layout.setSpacing(14)
        layout.addWidget(thumb, 0, Qt.AlignTop)
        layout.addLayout(text, 1)
        layout.addWidget(self.retry_btn, 0, Qt.AlignTop)
        layout.addWidget(self.close_btn, 0, Qt.AlignTop)

        self.progress.connect(self._on_progress)
        self.finished.connect(self._on_finished)
        self.reset()

    def reset(self):
        self.cancel_event.clear()
        self.active, self.percent = True, -1
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.show()
        self.retry_btn.hide()
        self.close_btn.setEnabled(True)
        self._set_close_tip("Cancelar descarga")
        self._set_status(f"{self.choice} · En cola…")

    def run(self):
        try:
            result = engine.download(
                dest=self.dest, on_progress=self.progress.emit,
                is_cancelled=self.cancel_event.is_set, **self.kwargs)
            self.finished.emit("ok", "", result)
        except engine.Cancelled:
            self.finished.emit("cancelled", "Cancelada", None)
        except Exception as exc:
            self.finished.emit("error", engine.friendly_error(exc), None)

    def _set_close_tip(self, text):
        self.close_btn.setToolTip(text)
        self.close_btn.setAccessibleName(text)

    def _set_status(self, text, name="muted"):
        self.status.setObjectName(name)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)

    def _on_close(self):
        if self.active:
            self.cancel_event.set()
            self.close_btn.setEnabled(False)
            self._set_status("Cancelando…")
        else:
            self.removed.emit(self)

    def _on_progress(self, pct, text):
        if self.cancel_event.is_set():
            return
        self.percent = pct
        self.bar.setRange(0, 0 if pct < 0 else 100)
        self.bar.setValue(max(pct, 0))
        self._set_status(f"{self.choice} · {text}")
        self.updated.emit()

    def _on_finished(self, state, text, result):
        self.active = False
        if state == "ok":
            self.completed.emit(self, result)
            return
        self.bar.hide()
        self.retry_btn.show()
        self.close_btn.setEnabled(True)
        self._set_close_tip("Quitar de la lista")
        self._set_status(text, "error" if state == "error" else "muted")
        self.updated.emit()


class HistoryRow(QFrame):
    removed = Signal(object)

    def __init__(self, item):
        super().__init__(objectName="row")
        self.item = item
        files = [Path(f) for f in item["files"]]
        exists = files[0].exists()
        meta = [item.get("choice", ""), self._date(item.get("date"))]
        if len(files) > 1:
            meta.insert(0, f"{len(files)} archivos")
        meta.append(Path(item["folder"]).name if exists else "El archivo ya no está en su carpeta")
        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(ElidedLabel(item["title"]))
        text.addWidget(label(" · ".join(m for m in meta if m), "muted", wrap=True))
        errors = item.get("errors") or []
        if errors:
            count = "1 video" if len(errors) == 1 else f"{len(errors)} videos"
            note = label(f"No se pudo descargar {count} de la lista", "error", wrap=True)
            note.setToolTip(engine.errors_summary(errors))
            text.addWidget(note)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 12)
        layout.setSpacing(12)
        layout.addWidget(Thumb(56, 36, "audio" if item.get("audio") else "video"))
        layout.addLayout(text, 1)
        if exists and len(files) == 1:
            layout.addWidget(button("Abrir", on_click=lambda: open_path(files[0])))
        if Path(item["folder"]).is_dir():
            layout.addWidget(button(icon="folder", name="tool", tip="Abrir carpeta",
                                    on_click=lambda: open_path(item["folder"])))
        layout.addWidget(button(icon="x", name="tool", tip="Quitar de la lista (no borra el archivo)",
                                on_click=lambda: self.removed.emit(self)))

    @staticmethod
    def _date(text):
        try:
            d = datetime.fromisoformat(text)
        except (TypeError, ValueError):
            return ""
        return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


class MainWindow(QMainWindow):
    def __init__(self, settings=None, history=None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(860, 620)
        self.setMinimumSize(680, 460)
        self.settings = settings or load_settings()
        data = Path(QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
        self.history = history or History(data / "historial.json")
        self.info = None
        self.image = QPixmap()
        self.request_id = 0
        self.rows = []
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(MAX_PARALLEL)
        self.signals = AnalyzeSignals()
        self.signals.done.connect(self._on_analyzed)
        self.signals.failed.connect(self._on_analyze_failed)

        self.update_signals = UpdateSignals()
        self.update_signals.found.connect(self._on_update_found)
        self.pending_update = None
        self.update_dialog = None

        self.pages = QStackedWidget()
        for page in (self._new_page(), self._active_page(), self._done_page(), self._settings_page()):
            self.pages.addWidget(page)
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(self.pages, 1)
        right.addWidget(self._strip())

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._sidebar())
        layout.addLayout(right, 1)
        self.setCentralWidget(root)

        self._reset_info()
        self._fill_history()
        self.show_page(NEW)
        self.url.setFocus()

    # --- Construcción -----------------------------------------------------

    def _sidebar(self):
        side = QFrame(objectName="sidebar")
        side.setFixedWidth(190)
        layout = QVBoxLayout(side)
        layout.setContentsMargins(12, 20, 12, 12)
        layout.setSpacing(4)
        brand = label(APP_NAME, "brand")
        brand.setContentsMargins(10, 0, 0, 14)
        layout.addWidget(brand)
        self.nav = QButtonGroup(self)
        for i, (text, icon) in enumerate((("Nueva", "plus"), ("En curso", "download"),
                                          ("Terminadas", "check"), ("Ajustes", "settings"))):
            b = button(text, icon, "nav")
            b.setCheckable(True)
            self.nav.addButton(b, i)
            layout.addWidget(b)
        self.nav.idClicked.connect(self.show_page)
        layout.addStretch()
        return side

    def _page(self, title=None, action=None):
        """Devuelve (página con desplazamiento, su layout vertical)."""
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(0)
        if title:
            head = QHBoxLayout()
            head.addWidget(label(title, "heading"))
            head.addStretch()
            if action:
                head.addWidget(action)
            layout.addLayout(head)
            layout.addSpacing(12)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)
        return scroll, layout

    def _new_page(self):
        page, layout = self._page()
        self.url = QLineEdit(placeholderText="Enlace de YouTube, Facebook, Instagram o X")
        self.url.setAccessibleName("Enlace del video")
        self.url.setClearButtonEnabled(True)
        self.url.returnPressed.connect(self.analyze)
        self.url.textChanged.connect(self._on_url_changed)
        self.search_btn = button("Pegar", on_click=self._paste_or_search)
        self.search_btn.setMinimumWidth(104)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self.url, 1)
        top.addWidget(self.search_btn)
        layout.addLayout(top)
        layout.addSpacing(20)

        self.message = label(wrap=True)
        layout.addWidget(self.message)

        self.result = QWidget()
        result = QVBoxLayout(self.result)
        result.setContentsMargins(0, 0, 0, 0)
        result.setSpacing(18)
        self.thumb = Thumb(176, 99)
        self.video_title = label(name="video", wrap=True)
        self.video_meta = label(name="muted", wrap=True)
        text = QVBoxLayout()
        text.setSpacing(6)
        text.addStretch()
        text.addWidget(self.video_title)
        text.addWidget(self.video_meta)
        text.addStretch()
        preview = QHBoxLayout()
        preview.setSpacing(16)
        preview.addWidget(self.thumb)
        preview.addLayout(text, 1)
        result.addLayout(preview)
        result.addWidget(self._timeline())
        result.addWidget(QFrame(objectName="line"))

        self.video_btn = self._chip("Video")
        self.audio_btn = self._chip("Solo audio")
        self.video_btn.setChecked(True)
        kinds = QButtonGroup(self)
        kinds.addButton(self.video_btn)
        kinds.addButton(self.audio_btn)
        self.video_btn.toggled.connect(self._fill_qualities)
        kind = QHBoxLayout()
        kind.setSpacing(8)
        for b in (self.video_btn, self.audio_btn):
            b.setMinimumWidth(110)
            kind.addWidget(b)
        kind.addStretch()

        self.quality_grid = QGridLayout()
        self.quality_grid.setSpacing(8)
        self.quality = QButtonGroup(self)

        default = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation) or str(Path.home())
        self.folder = self.settings.value("folder", default)
        self.folder_label = ElidedLabel(self.folder)
        folder = QHBoxLayout()
        folder.addWidget(self.folder_label, 1)
        folder.addWidget(button("Cambiar…", on_click=self._choose_folder))

        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(16)
        form.setColumnMinimumWidth(0, 72)
        form.setColumnStretch(1, 1)
        for i, (name, field) in enumerate((("Formato", kind), ("Calidad", self.quality_grid),
                                           ("Carpeta", folder))):
            form.addWidget(label(name, "muted"), i, 0, Qt.AlignVCenter)
            form.addLayout(field, i, 1)
        result.addLayout(form)
        self.download_btn = button("Descargar", "download", "primary", on_click=self.start_download)
        result.addWidget(self.download_btn, 0, Qt.AlignRight)
        layout.addWidget(self.result)
        layout.addStretch()
        return page

    def _timeline(self):
        self.timeline = QWidget()
        self.slider = RangeSlider()
        self.slider.changed.connect(self._on_section)
        self.section_label = label(name="muted")
        self.whole_btn = button("Todo el video", on_click=lambda: self.slider.set_range(0, self.slider.total))
        self.start_edit, self.end_edit = QLineEdit(), QLineEdit()
        for edit, name in ((self.start_edit, "Inicio"), (self.end_edit, "Fin")):
            edit.setFixedWidth(84)
            edit.setAlignment(Qt.AlignCenter)
            edit.setAccessibleName(f"{name} del fragmento")
            edit.setToolTip(f"{name} del fragmento, por ejemplo 1:23")
            edit.editingFinished.connect(self._on_time_typed)
        track = QHBoxLayout()
        track.setSpacing(10)
        track.addWidget(self.start_edit)
        track.addWidget(self.slider, 1)
        track.addWidget(self.end_edit)
        foot = QHBoxLayout()
        foot.addWidget(self.section_label, 1)
        foot.addWidget(self.whole_btn)
        policy = self.whole_btn.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # que no salte lo de abajo al aparecer
        self.whole_btn.setSizePolicy(policy)
        layout = QVBoxLayout(self.timeline)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addLayout(track)
        layout.addLayout(foot)
        return self.timeline

    def _active_page(self):
        page, layout = self._page("En curso")
        self.active_empty = label("No hay descargas en curso.", "muted")
        layout.addWidget(self.active_empty)
        self.active_list = QVBoxLayout()
        self.active_list.setSpacing(0)
        layout.addLayout(self.active_list)
        layout.addStretch()
        return page

    def _done_page(self):
        self.clear_btn = button("Vaciar lista", tip="Vacía la lista; no borra los archivos",
                                on_click=self._clear_history)
        page, layout = self._page("Terminadas", self.clear_btn)
        self.done_empty = label("Aquí aparecerá lo que descargues.", "muted")
        layout.addWidget(self.done_empty)
        self.done_list = QVBoxLayout()
        self.done_list.setSpacing(0)
        layout.addLayout(self.done_list)
        layout.addStretch()
        return page

    def _settings_page(self):
        page, layout = self._page("Ajustes")
        self.theme_box = QComboBox()
        for text, value in (("Igual que el sistema", "auto"), ("Claro", "light"), ("Oscuro", "dark")):
            self.theme_box.addItem(text, value)
        self.theme_box.setCurrentIndex(max(0, self.theme_box.findData(self.settings.value("theme"))))
        self.theme_box.currentIndexChanged.connect(self._on_theme)
        self.browser = QComboBox()
        self.browser.addItem("Ninguna", None)
        for b in engine.BROWSERS:
            self.browser.addItem(b.capitalize(), b)
        self.browser.setCurrentIndex(max(0, self.browser.findData(self.settings.value("browser"))))
        self.browser.currentIndexChanged.connect(
            lambda: self.settings.setValue("browser", self.browser.currentData()))
        for title, box, hint in (
            ("Tema", self.theme_box, ""),
            ("Usar sesión de", self.browser,
             "Usa la sesión que ya tienes abierta en ese navegador. Suele hacer falta en "
             "Instagram y para contenido privado o con límite de edad."),
        ):
            box.setAccessibleName(title)
            box.setMinimumSize(220, 34)
            row = QHBoxLayout()
            row.addWidget(label(title), 1)
            row.addWidget(box)
            layout.addSpacing(8)
            layout.addLayout(row)
            if hint:
                layout.addSpacing(6)
                layout.addWidget(label(hint, "muted", wrap=True))
            layout.addSpacing(12)
        layout.addWidget(label(f"Versión {VERSION}", "muted"))
        layout.addStretch()
        return page

    def _strip(self):
        self.strip = QFrame(objectName="strip")
        self.strip_title = ElidedLabel()
        self.strip_bar = QProgressBar(textVisible=False)
        self.strip_pct = label(name="muted")
        text = QVBoxLayout()
        text.setSpacing(6)
        text.addWidget(self.strip_title)
        text.addWidget(self.strip_bar)
        layout = QHBoxLayout(self.strip)
        layout.setContentsMargins(28, 10, 28, 10)
        layout.setSpacing(14)
        layout.addLayout(text, 1)
        layout.addWidget(self.strip_pct)
        layout.addWidget(button("Ver", on_click=lambda: self.show_page(ACTIVE)))
        return self.strip

    @staticmethod
    def _chip(text):
        b = button(text, name="chip")
        b.setCheckable(True)
        return b

    # --- Navegación -------------------------------------------------------

    def show_page(self, index):
        self.nav.button(index).setChecked(True)
        self.pages.setCurrentIndex(index)
        if index == DONE:
            self._fill_history()  # por si se movieron o borraron archivos
        self._refresh_active()

    def _refresh_active(self):
        active = [r for r in self.rows if r.active]
        self.nav.button(ACTIVE).setText(f"En curso ({len(active)})" if active else "En curso")
        self.active_empty.setVisible(not self.rows)
        self.strip.setVisible(bool(active) and self.pages.currentIndex() != ACTIVE)
        if active:
            row = next((r for r in active if r.percent >= 0), active[0])
            extra = f" y {len(active) - 1} más" if len(active) > 1 else ""
            self.strip_title.setText(row.title + extra)
            self.strip_title.setToolTip(row.title)
            self.strip_bar.setRange(row.bar.minimum(), row.bar.maximum())
            self.strip_bar.setValue(row.bar.value())
            self.strip_pct.setText(f"{row.percent}%" if row.percent >= 0 else "")
        elif self.pending_update:
            QTimer.singleShot(0, self._offer_update)

    # --- Actualizaciones --------------------------------------------------

    def check_updates(self):
        def worker():
            try:
                update = updater.check()
            except Exception:
                return  # sin internet o sin versiones publicadas: no se molesta
            if update:
                self.update_signals.found.emit(update)
        threading.Thread(target=worker, daemon=True).start()

    def _on_update_found(self, update):
        self.pending_update = update
        self._offer_update()

    def _offer_update(self):
        # Con descargas en curso se espera: actualizar obligaría a cancelarlas.
        if not self.pending_update or any(r.active for r in self.rows):
            return
        self.update_dialog = UpdateDialog(self, self.pending_update, lambda: open_path(updater.PAGE))
        self.pending_update = None
        self.update_dialog.ready.connect(self._install_update)
        self.update_dialog.open()

    def _install_update(self, stage):
        try:
            updater.launch_installer(stage, updater.app_dir())
        except OSError as exc:
            self.update_dialog.show_error(f"No se pudo iniciar la actualización.\n\nDetalle: {exc}")
            return
        self.update_dialog.accept()
        self.close()

    def _on_theme(self):
        mode = self.theme_box.currentData()
        self.settings.setValue("theme", mode)
        theme.apply(QApplication.instance(), mode)

    # --- Nueva descarga ---------------------------------------------------

    def _paste_or_search(self):
        if not self.url.text().strip():
            self.url.setText(QApplication.clipboard().text().strip())
        self.analyze()

    def _choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Guardar en", self.folder)
        if path:
            self.folder = path
            self.folder_label.setText(path)
            self.folder_label.setToolTip(path)
            self.settings.setValue("folder", path)

    def _show_message(self, text, name="muted"):
        self.message.setObjectName(name)
        self.message.style().unpolish(self.message)
        self.message.style().polish(self.message)
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def _reset_info(self):
        self.info = None
        self.image = QPixmap()
        self.result.hide()
        self.search_btn.setEnabled(True)
        self.search_btn.setText("Buscar" if self.url.text().strip() else "Pegar")
        self._show_message("Pega un enlace para elegir formato y calidad.")

    def _on_url_changed(self):
        # Invalida lo encontrado para no descargar un enlace distinto al visible.
        self.request_id += 1
        self._reset_info()

    def analyze(self):
        self._reset_info()
        self.request_id += 1
        if not self.url.text().strip():
            self._show_message("Copia primero el enlace de un video.", "error")
            return
        self.search_btn.setEnabled(False)
        self.search_btn.setText("Buscando…")
        self._show_message("Buscando el video…")
        args = (self.request_id, self.url.text(), self.browser.currentData())
        threading.Thread(target=self._analyze_worker, args=args, daemon=True).start()

    def _analyze_worker(self, request_id, url, browser):
        try:
            info = engine.analyze(url, browser)
        except Exception as exc:
            self.signals.failed.emit(request_id, engine.friendly_error(exc))
            return
        image = b""
        if info.thumbnail:
            try:
                with open_url(info.thumbnail, timeout=10) as r:
                    image = r.read(10_000_000)
            except Exception:
                pass  # sin miniatura se puede descargar igual
        self.signals.done.emit(request_id, info, image)

    def _on_analyzed(self, request_id, info, image):
        if request_id != self.request_id:
            return
        self.info = info
        self.video_title.setText(info.title)
        meta = [info.uploader, SITES.get(info.site, info.site)]
        if info.duration:
            meta.append(engine.format_duration(info.duration))
        if info.count > 1:
            meta.append(f"{info.count} videos (se descargan todos)")
        self.video_meta.setText(" · ".join(x for x in meta if x))
        pix = QPixmap()
        if image:
            pix.loadFromData(image)
        if not pix.isNull():
            pix = pix.scaled(704, 396, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.image = pix
        self.thumb.set_image(pix)
        self.video_btn.setEnabled(info.has_video)
        if not info.has_video:
            self.audio_btn.setChecked(True)
        self._fill_qualities()
        # Una lista no tiene una sola línea de tiempo, y un directo no tiene duración.
        duration = int(info.duration or 0) if info.count == 1 else 0
        self.slider.set_total(duration)
        self.timeline.setVisible(duration > 1)
        self._show_message("")
        self.search_btn.setEnabled(True)
        self.search_btn.setText("Buscar")
        self.result.show()

    def _section(self):
        """El fragmento elegido, o None si es el video entero."""
        s = self.slider
        if self.timeline.isHidden() or (s.start, s.end) == (0, s.total):
            return None
        return s.start, s.end

    def _on_section(self, start, end):
        self.start_edit.setText(engine.format_duration(start))
        self.end_edit.setText(engine.format_duration(end))
        whole = (start, end) == (0, self.slider.total)
        self.whole_btn.setVisible(not whole)
        self.section_label.setText("Se descarga todo. Arrastra las puntas para elegir un fragmento." if whole
                                   else f"Se descarga solo un fragmento de {engine.format_duration(end - start)}.")

    def _on_time_typed(self):
        s = self.slider
        start, end = engine.parse_time(self.start_edit.text()), engine.parse_time(self.end_edit.text())
        start, end = s.start if start is None else start, s.end if end is None else end
        if self.sender() is self.start_edit:
            start = min(start, s.end - 1)
        else:
            end = max(end, s.start + 1)
        s.set_range(start, end)

    def _on_analyze_failed(self, request_id, text):
        if request_id != self.request_id:
            return
        self._show_message(text, "error")
        self.search_btn.setEnabled(True)
        self.search_btn.setText("Buscar")

    def _fill_qualities(self):
        for b in self.quality.buttons():
            self.quality.removeButton(b)
            self.quality_grid.removeWidget(b)
            b.hide()
            b.deleteLater()
        if self.audio_btn.isChecked():
            options = [(k.split(" (")[0], k) for k in engine.AUDIO_FORMATS]
        else:
            options = [("Mejor", None)] + list(self.info.qualities if self.info else [])
        # Los nombres de audio son más largos: caben mejor de tres en tres.
        columns = CHIP_COLUMNS - 1 if self.audio_btn.isChecked() else CHIP_COLUMNS
        for col in range(CHIP_COLUMNS):
            self.quality_grid.setColumnStretch(col, int(col < columns))
        for i, (text, value) in enumerate(options):
            b = self._chip(text)
            b.value = value
            b.setToolTip(value if isinstance(value, str) else
                         "La mejor calidad disponible" if value is None else "")
            self.quality.addButton(b)
            self.quality_grid.addWidget(b, i // columns, i % columns)
        self.quality.buttons()[0].setChecked(True)

    # --- Descargas --------------------------------------------------------

    def start_download(self):
        if not self.info:
            return
        chip = self.quality.checkedButton()
        audio = self.audio_btn.isChecked()
        kwargs = {"url": self.info.url, "browser": self.browser.currentData(),
                  "audio" if audio else "resolution": chip.value}
        choice = f"Audio {chip.text()}" if audio else f"Video {chip.text() if chip.value else 'en la mejor calidad'}"
        section = self._section()
        if section:
            kwargs["section"] = section
            choice += " · {} a {}".format(*map(engine.format_duration, section))
        row = DownloadRow(self.info.title, choice, self.folder, kwargs, self.image)
        row.updated.connect(self._refresh_active)
        row.completed.connect(self._on_completed)
        row.removed.connect(self._remove_row)
        row.retried.connect(self._retry)
        self.rows.append(row)
        self.active_list.insertWidget(0, row)
        self.pool.start(row.run)
        self._refresh_active()
        self.url.clear()  # deja todo listo para el siguiente enlace
        self._show_message("Descarga agregada. Puedes pegar otro enlace.")
        self.url.setFocus()

    def _retry(self, row):
        row.kwargs["browser"] = self.browser.currentData()  # pudo cambiar en Ajustes
        row.reset()
        self.pool.start(row.run)
        self._refresh_active()

    def _remove_row(self, row):
        self.rows.remove(row)
        self.active_list.removeWidget(row)
        row.hide()
        row.deleteLater()
        self._refresh_active()

    def _on_completed(self, row, result):
        self.history.add({
            "title": row.title, "choice": row.choice, "audio": bool(row.kwargs.get("audio")),
            "folder": str(row.dest), "files": [str(f) for f in result.files],
            "errors": result.errors,
            "date": datetime.now().isoformat(timespec="seconds"),
        })
        self._remove_row(row)
        self._fill_history()

    def _fill_history(self):
        while self.done_list.count():
            w = self.done_list.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        for item in self.history.items:
            row = HistoryRow(item)
            row.removed.connect(self._remove_history)
            self.done_list.addWidget(row)
        self.done_empty.setVisible(not self.history.items)
        self.clear_btn.setVisible(bool(self.history.items))

    def _remove_history(self, row):
        self.history.remove(row.item)
        self._fill_history()

    def _clear_history(self):
        answer = QMessageBox.question(
            self, "Vaciar lista", "¿Vaciar la lista de terminadas? Los archivos descargados no se borran.")
        if answer == QMessageBox.Yes:
            self.history.clear()
            self._fill_history()

    def closeEvent(self, event):
        active = [r for r in self.rows if r.active]
        if active:
            answer = QMessageBox.question(
                self, "Descargas en curso", "Hay descargas en curso. ¿Cancelarlas y salir?")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            for r in active:
                r.cancel_event.set()
            self.hide()
            self.pool.waitForDone(15000)
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    app.setWindowIcon(theme.app_icon())
    window = MainWindow()
    window._on_theme()
    app.styleHints().colorSchemeChanged.connect(lambda: window._on_theme())
    window.show()
    threading.Thread(target=updater.clean_leftovers, daemon=True).start()  # son cientos de MB
    window.check_updates()
    code = app.exec()
    sys.stdout and sys.stdout.flush()
    os._exit(code)  # no esperar a hilos de red que hayan quedado colgados
