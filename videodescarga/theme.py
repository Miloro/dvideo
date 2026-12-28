"""Colores, iconos y hoja de estilo de la interfaz."""
import struct

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer

LIGHT = dict(bg="#FFFFFF", side="#F8F2F4", text="#26191D", muted="#6F5E64", line="#E6DCDF",
             accent="#A82A4B", accent_hover="#8E2040", on="#FFFFFF", sel="#FBEAF0",
             sel_text="#72243E", thumb="#F0DCE2", error="#A32D2D", disabled="#B9ABB0")
DARK = dict(bg="#1C1719", side="#241D20", text="#F4ECEE", muted="#B5A5AA", line="#40353A",
            accent="#E0708F", accent_hover="#EA8AA4", on="#2B0A14", sel="#472431",
            sel_text="#F9CEDA", thumb="#3A2A30", error="#F09595", disabled="#75666B")

# Trazos sobre una cuadrícula de 24x24.
ICONS = {
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "download": '<path d="M12 4v11M7 11l5 5 5-5M4 20h16"/>',
    "check": '<path d="M5 12.5l5 5L19.5 7"/>',
    "settings": '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "folder": '<path d="M3 18V6a1 1 0 0 1 1-1h5l2.5 3H20a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/>',
    "retry": '<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3L20 9.4M20 4.5v4.9h-4.9"/>',
    "video": '<path d="M8 5.5v13l10.5-6.5z"/>',
    "audio": '<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
}

APP_ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect x="2" y="2" width="60" height="60" rx="14" fill="#A82A4B"/>
<g stroke="#FFFFFF" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">
<path d="M21 17H43L32 34Z" fill="#FFFFFF"/>
<path d="M15 39v5a5 5 0 0 0 5 5h24a5 5 0 0 0 5-5v-5" fill="none"/>
</g></svg>"""
APP_ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)

colors = LIGHT


def _render(svg, size):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(pix.rect()))
    painter.end()
    return pix


def app_icon():
    icon = QIcon()
    for size in APP_ICON_SIZES:
        icon.addPixmap(_render(APP_ICON, size))
    return icon


def write_ico(path):
    """Escribe el icono de la app en formato .ico, para el ejecutable de Windows."""
    images = []
    for size in APP_ICON_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        _render(APP_ICON, size).save(buffer, "PNG")
        images.append(bytes(buffer.data()))
    offset = 6 + 16 * len(images)
    header = struct.pack("<HHH", 0, 1, len(images))
    for size, data in zip(APP_ICON_SIZES, images):
        side = size % 256  # en este formato, 256 se escribe como 0
        header += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    with open(path, "wb") as f:
        f.write(header + b"".join(images))


def pixmap(name, color, size=18):
    ratio = 2
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')
    pix = _render(svg, size * ratio)
    pix.setDevicePixelRatio(ratio)
    return pix


def set_icon(button, name, on_accent=False):
    """Pone un icono y lo recuerda para volver a teñirlo al cambiar de tema."""
    button.setProperty("icon_name", name)
    button.setProperty("icon_on_accent", on_accent)
    icon = QIcon(pixmap(name, colors["on"] if on_accent else colors["muted"]))
    icon.addPixmap(pixmap(name, colors["sel_text"]), QIcon.Normal, QIcon.On)
    button.setIcon(icon)


def apply(app, mode):
    """`mode` es "auto", "light" o "dark"."""
    global colors
    dark = mode == "dark" or (
        mode == "auto" and QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark)
    colors = c = DARK if dark else LIGHT
    pal = QPalette()
    for role, key in (
        (QPalette.Window, "bg"), (QPalette.Base, "bg"), (QPalette.AlternateBase, "side"),
        (QPalette.Button, "bg"), (QPalette.ToolTipBase, "side"), (QPalette.WindowText, "text"),
        (QPalette.Text, "text"), (QPalette.ButtonText, "text"), (QPalette.ToolTipText, "text"),
        (QPalette.PlaceholderText, "muted"), (QPalette.Highlight, "accent"),
        (QPalette.HighlightedText, "on"),
    ):
        pal.setColor(role, QColor(c[key]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(c["disabled"]))
    app.setPalette(pal)
    app.setStyleSheet(QSS % c)
    for w in app.allWidgets():
        name = w.property("icon_name")
        if name:
            set_icon(w, name, bool(w.property("icon_on_accent")))


QSS = """
QPushButton { border: 1px solid %(line)s; border-radius: 8px; padding: 7px 14px; background: %(bg)s; color: %(text)s; }
QPushButton:hover { background: %(side)s; }
QPushButton:focus { border-color: %(accent)s; }
QPushButton:disabled { color: %(disabled)s; }
QPushButton#primary { background: %(accent)s; border-color: %(accent)s; color: %(on)s; font-weight: 600; padding: 10px 24px; }
QPushButton#primary:hover, QPushButton#primary:focus { background: %(accent_hover)s; border-color: %(text)s; }
QPushButton#chip { padding: 7px 6px; }
QPushButton#chip:checked { background: %(sel)s; border-color: %(accent)s; color: %(sel_text)s; font-weight: 600; }
QPushButton#nav { border: 1px solid transparent; background: transparent; text-align: left; padding: 9px 10px; }
QPushButton#nav:hover { background: %(sel)s; }
QPushButton#nav:focus { border-color: %(accent)s; }
QPushButton#nav:checked { background: %(sel)s; color: %(sel_text)s; font-weight: 600; }
QPushButton#tool { border: 1px solid transparent; background: transparent; padding: 6px; }
QPushButton#tool:hover { background: %(sel)s; }
QPushButton#tool:focus { border-color: %(accent)s; }
QLineEdit { border: 1px solid %(line)s; border-radius: 8px; padding: 9px 12px; background: %(bg)s; color: %(text)s; }
QLineEdit:focus { border-color: %(accent)s; }
QFrame#sidebar { background: %(side)s; border: 0; border-right: 1px solid %(line)s; }
QFrame#strip { border: 0; border-top: 1px solid %(line)s; }
QFrame#row { border: 0; border-bottom: 1px solid %(line)s; }
QFrame#line { border: 0; background: %(line)s; max-height: 1px; min-height: 1px; }
QLabel#muted { color: %(muted)s; }
QLabel#error { color: %(error)s; }
QLabel#brand, QLabel#video { font-size: 16px; font-weight: 600; }
QLabel#heading { font-size: 20px; font-weight: 600; }
QProgressBar { border: 0; border-radius: 3px; background: %(line)s; min-height: 6px; max-height: 6px; }
QProgressBar::chunk { border-radius: 3px; background: %(accent)s; }
"""
