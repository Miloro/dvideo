"""Comprueba la versión portable ya creada, en Windows o Linux, sin depender de internet.

Uso: python tests/probar_portable.py [URL]
Con una URL, prueba solo la descarga de ese enlace.
"""
import functools
import hashlib
import http.server
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from videodescarga import engine, updater

WINDOWS = sys.platform == "win32"
APP = ROOT / "dist" / "Guardaclip"
EXE = APP / ("Guardaclip.exe" if WINDOWS else "Guardaclip")
DENO = APP / "_internal" / "bin" / ("deno.exe" if WINDOWS else "deno")


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def download(url, folder):
    # Sin el PATH habitual: así se nota si faltara incluir ffmpeg o deno.
    env = dict(os.environ)
    env["PATH"] = os.path.join(os.environ["SystemRoot"], "System32") if WINDOWS else "/nada"
    code = subprocess.run([EXE, "--autoprueba", url, folder], env=env, timeout=120).returncode
    report = Path(folder) / "autoprueba.txt"
    print(report.read_text(encoding="utf-8") if report.exists() else "sin informe")
    songs = list(Path(folder).glob("*.mp3"))
    assert code == 0 and songs and songs[0].stat().st_size > 1000, f"falló la descarga (código {code})"


def check_update():
    """Actualiza una copia de la app con el archivo de Releases, mientras está abierta."""
    archive = ROOT / "dist" / updater.ASSET
    if not archive.exists():
        print("AVISO: sin probar la actualización; ejecuta antes empaquetar.py")
        return
    with tempfile.TemporaryDirectory(dir=ROOT / "build", ignore_cleanup_errors=True) as temp:
        app = Path(temp) / "mi app ñ"
        shutil.copytree(APP, app, symlinks=True)
        old_mark, user_file = app / "_internal" / "vieja.txt", app / "mi video.mp4"
        old_mark.touch()
        user_file.touch()
        with open(archive, "rb") as f:
            sha256 = hashlib.file_digest(f, "sha256").hexdigest()
        stage = updater.prepare(
            updater.Update("9.9.9", url=archive.as_uri(), size=archive.stat().st_size, sha256=sha256), app)
        window = subprocess.Popen([str(app / EXE.name)])
        time.sleep(3)
        installer = updater.launch_installer(stage, app, window.pid)
        time.sleep(2)
        assert old_mark.exists(), "no esperó a que la app se cerrara"
        window.kill()
        window.wait()
        installer.wait(60)
        log = updater.LOG.read_text(encoding="utf-8", errors="replace")
        print(log)
        reopened = re.search(r"REABIERTA (\d+)", log)
        assert reopened, "la app no se volvió a abrir"
        end = time.time() + 60  # la app reabierta borra la versión anterior, y puede tardar
        while time.time() < end and (list(app.glob(updater.STAGE_PREFIX + "*"))):
            time.sleep(1)
        time.sleep(5)
        os.kill(int(reopened[1]), signal.SIGTERM)  # falla si la app ya no estaba abierta
        time.sleep(2)
        assert "ACTUALIZADA" in log and not old_mark.exists(), "no se reemplazó la app"
        assert user_file.exists(), "se perdió un archivo del usuario"
        assert not list(app.glob(updater.STAGE_PREFIX + "*")), "quedaron restos de la actualización"
    print("OK actualización: cierra, reemplaza, reabre y limpia")


def main():
    with tempfile.TemporaryDirectory() as temp:
        temp = Path(temp)
        if len(sys.argv) > 1:
            download(sys.argv[1], str(temp / "salida"))
            print("OK descarga de", sys.argv[1])
            return

        print(subprocess.run([DENO, "--version"], check=True, capture_output=True, text=True).stdout)
        print("OK deno")

        web = temp / "web"
        web.mkdir()
        subprocess.run([engine._ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "sine=duration=2",
                        str(web / "prueba.m4a")], check=True)
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(QuietHandler, directory=str(web)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        download(f"http://127.0.0.1:{server.server_port}/prueba.m4a", str(temp / "salida ñ"))
        server.shutdown()
        server.server_close()
        print("OK descarga y conversión a MP3")

        window = subprocess.Popen([EXE])
        try:
            time.sleep(8)
            assert window.poll() is None, f"la ventana se cerró sola (código {window.returncode})"
        finally:
            window.kill()
            window.wait()
        print("OK la ventana abre y sigue abierta")
    check_update()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if os.environ.get("GITHUB_ACTIONS"):
            # Deja el motivo a la vista en el resumen de la ejecución.
            text = f"{type(exc).__name__}: {exc}".replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print(f"::error title=Prueba de la app::{text[:1500]}", flush=True)
        raise
