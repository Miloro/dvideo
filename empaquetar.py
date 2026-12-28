"""Comprime dist/Guardaclip en el archivo que se publica en Releases."""
import os
import shutil
import sys

name, kind = ("Guardaclip-Windows", "zip") if sys.platform == "win32" else ("Guardaclip-Linux", "gztar")
print("Listo:", shutil.make_archive(os.path.join("dist", name), kind, "dist", "Guardaclip"))
