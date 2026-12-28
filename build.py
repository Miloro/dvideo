"""Crea la versión portable en dist/Guardaclip para el sistema actual."""
import os
import sys

import deno
import PyInstaller.__main__
from PySide6.QtGui import QGuiApplication

from videodescarga import theme

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # dibujar el icono no necesita pantalla
app = QGuiApplication([])
os.makedirs("build", exist_ok=True)
ICON = os.path.abspath(os.path.join("build", "icono.ico"))
theme.write_ico(ICON)

PyInstaller.__main__.run([
    "main.py", "--name=Guardaclip", "--windowed", "--noconfirm", "--clean",
    f"--icon={ICON}",
    f"--add-binary={deno.find_deno_bin()}{os.pathsep}bin",
    "--collect-all=yt_dlp_ejs", "--collect-all=curl_cffi",
    "--collect-binaries=imageio_ffmpeg", "--collect-data=imageio_ffmpeg",
    "--copy-metadata=imageio_ffmpeg",
])
print("Listo:", os.path.join("dist", "Guardaclip"), "en", sys.platform)
