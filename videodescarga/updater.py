"""Busca versiones nuevas en GitHub Releases y reemplaza la versión portable."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .system import FROZEN, clean_env, open_url
from .version import REPO, VERSION

WINDOWS = sys.platform == "win32"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
PAGE = f"https://github.com/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
ASSET = "Guardaclip-Windows.zip" if WINDOWS else "Guardaclip-Linux.tar.gz"
EXE = "Guardaclip.exe" if WINDOWS else "Guardaclip"
PARTS = ("_internal", EXE)  # lo único que se reemplaza de la carpeta de la app
STAGE_PREFIX = ".actualizacion-"
DONE = "terminada"  # el instalador deja este archivo cuando ya no usa la carpeta temporal
LOG = Path(tempfile.gettempdir()) / "guardaclip-actualizacion.log"


class UpdateError(Exception):
    """Un problema que se le puede contar al usuario tal cual."""


class UpdateCancelled(Exception):
    pass


@dataclass
class Update:
    version: str
    notes: str = ""
    url: str = ""
    size: int = 0
    sha256: str = ""


def parse_version(text):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(text).strip())
    return tuple(map(int, match.groups())) if match else None


def check():
    """Devuelve la versión publicada si es más nueva que esta, o None."""
    with open_url(API, headers={"Accept": "application/vnd.github+json"}) as r:
        data = json.loads(r.read(2_000_000))
    latest = parse_version(data.get("tag_name"))
    if not latest or latest <= parse_version(VERSION):
        return None
    update = Update(".".join(map(str, latest)), (data.get("body") or "").strip())
    for asset in data.get("assets") or []:
        digest = asset.get("digest") or ""
        if (asset.get("name") == ASSET and digest.startswith("sha256:")
                and asset.get("browser_download_url", "").startswith(DOWNLOADS)):
            update.url, update.size = asset["browser_download_url"], asset.get("size") or 0
            update.sha256 = digest.removeprefix("sha256:").lower()
    return update


def app_dir():
    return Path(sys.executable).resolve().parent


def is_complete(folder):
    return all((Path(folder) / part).exists() for part in PARTS)


def can_install(update):
    """Solo la versión portable se reemplaza sola, y si se puede escribir en su carpeta."""
    return bool(FROZEN and update.url and os.access(app_dir(), os.W_OK))


def prepare(update, folder, on_progress=lambda pct: None, is_cancelled=lambda: False):
    """Descarga y comprueba la versión nueva sin tocar la actual. Devuelve su carpeta temporal."""
    folder = Path(folder)
    if shutil.disk_usage(folder).free < update.size * 5:
        raise UpdateError("No hay espacio suficiente en el disco para actualizar.")
    stage = Path(tempfile.mkdtemp(prefix=STAGE_PREFIX, dir=folder))
    try:
        archive = stage / ASSET
        digest, done = hashlib.sha256(), 0
        with open_url(update.url, timeout=30) as r, open(archive, "wb") as f:
            while chunk := r.read(262_144):
                if is_cancelled():
                    raise UpdateCancelled()
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if update.size:
                    on_progress(min(100, done * 100 // update.size))
        if digest.hexdigest() != update.sha256:
            raise UpdateError("La descarga llegó incompleta o dañada. Inténtalo de nuevo.")
        on_progress(-1)
        if WINDOWS:
            with zipfile.ZipFile(archive) as z:
                z.extractall(stage)
        else:
            with tarfile.open(archive) as t:
                t.extractall(stage, filter="data")
        archive.unlink()
        new = stage / "Guardaclip"
        if not is_complete(new):
            raise UpdateError("El archivo descargado no contiene la aplicación.")
        try:
            code = subprocess.run([str(new / EXE), "--comprobar"], env=clean_env(), timeout=90).returncode
        except (OSError, subprocess.TimeoutExpired):
            code = -1
        if code != 0:
            raise UpdateError("La versión nueva no funciona en este equipo. Se conserva la actual.")
        if is_cancelled():
            raise UpdateCancelled()
        return stage
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def launch_installer(stage, folder, pid=None):
    """Deja un proceso aparte que espera a que la app se cierre, la reemplaza y la reabre."""
    stage = Path(stage)
    env = clean_env() | {
        "GC_PID": str(pid or os.getpid()), "GC_APP": str(folder), "GC_STAGE": str(stage),
        "GC_LOG": str(LOG),
    }
    LOG.write_text("", encoding="ascii")
    if WINDOWS:
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)  # PyInstaller la cambia y se hereda
        script = stage / "instalar.ps1"
        script.write_text(INSTALL_PS1, encoding="ascii")
        powershell = Path(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
        return subprocess.Popen(
            [str(powershell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
            env=env, cwd=tempfile.gettempdir(), creationflags=subprocess.CREATE_NO_WINDOW)
    script = stage / "instalar.sh"
    script.write_text(INSTALL_SH, encoding="ascii")
    return subprocess.Popen(["/bin/sh", str(script)], env=env, cwd="/", start_new_session=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def clean_leftovers(folder=None):
    """Borra las carpetas temporales de actualizaciones terminadas o abandonadas."""
    if folder is None:
        if not FROZEN:
            return
        folder = app_dir()
    if not is_complete(folder):
        return  # ahí podría estar la única copia de la app
    for stage in Path(folder).glob(STAGE_PREFIX + "*"):
        try:
            abandoned = time.time() - stage.stat().st_mtime > 86400
            if stage.is_dir() and not stage.is_symlink() and (abandoned or (stage / DONE).exists()):
                shutil.rmtree(stage, ignore_errors=True)
        except OSError:
            pass


# Los dos guiones hacen lo mismo: apartan la versión actual, ponen la nueva y,
# si algo falla, devuelven la anterior. Solo mueven esas partes dentro de la
# carpeta de la app; nunca borran. La limpieza la hace la app al reabrirse.
INSTALL_SH = r"""
: "${GC_PID:?}" "${GC_APP:?}" "${GC_STAGE:?}" "${GC_LOG:?}"
exec >>"$GC_LOG" 2>&1
i=0
while kill -0 "$GC_PID" 2>/dev/null && [ $i -lt 150 ]; do sleep 0.2; i=$((i+1)); done
old="$GC_STAGE/anterior"; new="$GC_STAGE/Guardaclip"; failed="$GC_STAGE/fallida"
mkdir -p "$old" "$failed"
ok=1
for n in _internal Guardaclip; do
  mv "$GC_APP/$n" "$old/$n" && mv "$new/$n" "$GC_APP/$n" || { ok=0; break; }
done
if [ $ok = 1 ]; then
  echo "ACTUALIZADA"
else
  echo "ERROR: se recupera la version anterior"
  for n in _internal Guardaclip; do
    if [ -e "$old/$n" ]; then
      [ ! -e "$GC_APP/$n" ] || mv "$GC_APP/$n" "$failed/$n"
      mv "$old/$n" "$GC_APP/$n"
    fi
  done
fi
: > "$GC_STAGE/terminada"
app="$GC_APP"
unset GC_PID GC_APP GC_STAGE GC_LOG
"$app/Guardaclip" >/dev/null 2>&1 &
echo "REABIERTA $!"
"""

INSTALL_PS1 = r"""
$ErrorActionPreference = 'Stop'
$app = $env:GC_APP; $stage = $env:GC_STAGE; $log = $env:GC_LOG
if (-not ($app -and $stage -and $log)) { exit 1 }
$old = "$stage\anterior"; $new = "$stage\Guardaclip"; $failed = "$stage\fallida"
$parts = '_internal', 'Guardaclip.exe'
function Log($text) { [IO.File]::AppendAllText($log, "$text`r`n") }
function Move-Part($from, $to) {
  # Windows tarda un momento en soltar los archivos de un programa cerrado.
  for ($i = 0; ; $i++) {
    try { [IO.Directory]::Move($from, $to); return }
    catch { if ($i -ge 40) { throw }; Start-Sleep -Milliseconds 500 }
  }
}
try { Wait-Process -Id ([int]$env:GC_PID) -Timeout 30 } catch { }
[void][IO.Directory]::CreateDirectory($old)
[void][IO.Directory]::CreateDirectory($failed)
try {
  foreach ($n in $parts) {
    Move-Part "$app\$n" "$old\$n"
    Move-Part "$new\$n" "$app\$n"
  }
  Log 'ACTUALIZADA'
} catch {
  Log "ERROR: $($_.Exception.Message)"
  foreach ($n in $parts) {
    if (Test-Path -LiteralPath "$old\$n") {
      try {
        if (Test-Path -LiteralPath "$app\$n") { Move-Part "$app\$n" "$failed\$n" }
        Move-Part "$old\$n" "$app\$n"
      } catch { Log "ERROR: $($_.Exception.Message)" }
    }
  }
}
[IO.File]::WriteAllText("$stage\terminada", '')
'GC_PID', 'GC_APP', 'GC_STAGE', 'GC_LOG' | ForEach-Object { [Environment]::SetEnvironmentVariable($_, $null) }
try {
  $info = New-Object Diagnostics.ProcessStartInfo "$app\Guardaclip.exe"
  $info.UseShellExecute = $false
  $info.WorkingDirectory = $app
  Log "REABIERTA $([Diagnostics.Process]::Start($info).Id)"
} catch { Log "ERROR: $($_.Exception.Message)" }
"""
