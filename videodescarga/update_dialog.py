"""Ventana que ofrece la versión nueva y muestra el avance de la actualización."""
import threading

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

from . import updater
from .version import VERSION

MAX_NOTES = 600


class UpdateDialog(QDialog):
    progress = Signal(int)
    prepared = Signal(object)
    failed = Signal(str)
    ready = Signal(object)  # carpeta temporal con la versión nueva ya comprobada

    def __init__(self, parent, update, open_page=None):
        super().__init__(parent)
        self.update_info = update
        self.open_page = open_page or (lambda: QDesktopServices.openUrl(QUrl(updater.PAGE)))
        self.cancel_event = threading.Event()
        self.automatic = updater.can_install(update)
        self.setWindowTitle("Actualización disponible")
        self.setMinimumWidth(440)

        heading = QLabel(f"Ya está Guardaclip {update.version}")
        heading.setObjectName("video")
        size = f" Se descargan {update.size / 1048576:.0f} MB." if self.automatic and update.size else ""
        text = f"Tienes la versión {VERSION}. Te recomendamos actualizar." + (
            f"{size} Al terminar, la app se cierra y se vuelve a abrir sola." if self.automatic
            else " Descárgala desde la página de GitHub.")
        self.text = self._label(text)
        notes = update.notes if len(update.notes) <= MAX_NOTES else update.notes[:MAX_NOTES].rstrip() + "…"
        self.notes = self._label(notes, "muted")
        self.notes.setVisible(bool(notes))
        self.bar = QProgressBar(textVisible=False)
        self.bar.hide()
        self.later_btn = QPushButton("Ahora no")
        self.later_btn.clicked.connect(self.reject)
        self.action_btn = QPushButton("Actualizar" if self.automatic else "Ver descarga")
        self.action_btn.setObjectName("primary")
        self.action_btn.setDefault(True)
        self.action_btn.clicked.connect(self._on_action)

        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.later_btn)
        buttons.addWidget(self.action_btn)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)
        for w in (heading, self.text, self.notes, self.bar):
            layout.addWidget(w)
        layout.addLayout(buttons)

        self.progress.connect(self._on_progress)
        self.prepared.connect(self._on_prepared)
        self.failed.connect(self._on_failed)

    @staticmethod
    def _label(text, name=""):
        w = QLabel(text)
        w.setObjectName(name)
        w.setTextFormat(Qt.PlainText)  # las notas vienen de internet
        w.setWordWrap(True)
        return w

    def _on_action(self):
        if not self.automatic:
            self.open_page()
            self.accept()
            return
        self.action_btn.hide()
        self.notes.hide()
        self.later_btn.setText("Cancelar")
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.show()
        self.text.setText("Descargando la versión nueva…")
        self.adjustSize()
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        try:
            stage = updater.prepare(self.update_info, updater.app_dir(), self.progress.emit,
                                    self.cancel_event.is_set)
        except updater.UpdateCancelled:
            return
        except updater.UpdateError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            self.failed.emit(f"No se pudo descargar la actualización.\n\nDetalle: {str(exc)[:200]}")
        else:
            self.prepared.emit(stage)

    def _on_progress(self, pct):
        if pct < 0:
            self.bar.setRange(0, 0)
            self.text.setText("Comprobando la versión nueva…")
        else:
            self.bar.setValue(pct)
            self.text.setText(f"Descargando la versión nueva… {pct}%")

    def _on_prepared(self, stage):
        if self.cancel_event.is_set():
            return  # se canceló en el último momento; la limpieza se hace otro día
        self.later_btn.setEnabled(False)
        self.text.setText("Reiniciando Guardaclip…")
        self.ready.emit(stage)

    def _on_failed(self, text):
        self.show_error(text)

    def show_error(self, text):
        self.bar.hide()
        self.text.setText(text)
        self.automatic = False  # el botón pasa a abrir la página de descarga
        self.action_btn.setText("Ver descarga")
        self.action_btn.show()
        self.later_btn.setText("Cerrar")
        self.later_btn.setEnabled(True)
        self.adjustSize()

    def reject(self):
        if not self.later_btn.isEnabled():
            return  # ya se está reiniciando
        self.cancel_event.set()
        super().reject()
