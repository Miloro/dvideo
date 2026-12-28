"""Diferencias entre ejecutar el código y ejecutar la versión portable."""
import os
import ssl
import sys
import urllib.request

import certifi

FROZEN = getattr(sys, "frozen", False)


def clean_env():
    """Entorno para abrir otros programas, sin lo que añade PyInstaller."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEIPASS"))}
    if FROZEN:
        # PyInstaller cambia LD_LIBRARY_PATH y eso rompe los programas del sistema.
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        env.pop("LD_LIBRARY_PATH", None)
        if original is not None:
            env["LD_LIBRARY_PATH"] = original
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def open_url(url, timeout=15, headers=None):
    # Los certificados van incluidos: su ubicación cambia de una distribución a otra.
    context = ssl.create_default_context(cafile=certifi.where())
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"} | (headers or {}))
    return urllib.request.urlopen(request, timeout=timeout, context=context)
