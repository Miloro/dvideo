"""Motor de descargas: envuelve yt-dlp y no depende de la interfaz."""
import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import yt_dlp
from yt_dlp.utils import DownloadCancelled

BROWSERS = ["firefox", "chrome", "chromium", "brave", "edge", "opera", "vivaldi"]
GENERIC_QUALITIES = [(f"{r}p", r) for r in (2160, 1440, 1080, 720, 480, 360)]
AUDIO_FORMATS = {
    "MP3 320 kbps": ("mp3", "320"),
    "MP3 192 kbps": ("mp3", "192"),
    "MP3 128 kbps": ("mp3", "128"),
    "M4A (AAC)": ("m4a", "0"),
    "Original (sin convertir)": ("best", "0"),
}


class Cancelled(Exception):
    pass


@dataclass
class MediaInfo:
    url: str
    title: str
    site: str = ""
    uploader: str = ""
    duration: int | None = None
    thumbnail: str | None = None
    count: int = 1
    qualities: list = field(default_factory=list)  # [(etiqueta, resolución)]
    has_video: bool = True


class _QuietLogger:
    def debug(self, msg): pass
    info = warning = error = debug


class _ErrorLogger(_QuietLogger):
    """Guarda los errores: con `ignoreerrors`, yt-dlp los anuncia en vez de lanzarlos."""

    def __init__(self):
        self.errors = []

    def error(self, msg):
        msg = re.sub(r"^ERROR:\s*", "", str(msg)).strip()
        if msg and msg not in self.errors:
            self.errors.append(msg)


@dataclass
class DownloadResult:
    files: list
    errors: list = field(default_factory=list)  # un mensaje por cada video que falló


def _ffmpeg_path():
    system = shutil.which("ffmpeg")
    if system and shutil.which("ffprobe"):
        return system
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _deno_path():
    if getattr(sys, "frozen", False):
        name = "deno.exe" if sys.platform == "win32" else "deno"
        return str(Path(sys._MEIPASS) / "bin" / name)
    try:
        import deno
        return str(deno.find_deno_bin())
    except (ImportError, FileNotFoundError):
        return shutil.which("deno")


def base_options(browser=None):
    deno = _deno_path()
    opts = {
        "logger": _QuietLogger(),
        "quiet": True,
        "noprogress": True,
        "color": "never",
        "noplaylist": True,
        "ffmpeg_location": _ffmpeg_path(),
        "js_runtimes": {"deno": {"path": deno} if deno else {}, "node": {}},
        "socket_timeout": 30,
    }
    if browser:
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def normalize_url(text):
    text = text.strip()
    if text and "://" not in text:
        text = "https://" + text
    if not re.match(r"https?://[^/\s]+\.[^/\s]+\S*$", text):
        raise ValueError("Eso no parece un enlace válido.")
    return text


def qualities_from_formats(formats):
    """Resoluciones disponibles, de mayor a menor.

    Se usa el lado más corto para que los videos verticales (Reels, Shorts)
    aparezcan como 1080p y no como 1920p.
    """
    found = {}
    for f in formats or []:
        if f.get("vcodec") == "none" or not f.get("height"):
            continue
        res = min(f["height"], f.get("width") or f["height"])
        note = re.match(r"\d{3,4}p", f.get("format_note") or "")
        label = note.group() if note else f"{res}p"
        found[label] = max(res, found.get(label, 0))
    return sorted(found.items(), key=lambda q: q[1], reverse=True)


def analyze(url, browser=None):
    url = normalize_url(url)
    opts = base_options(browser) | {"extract_flat": "in_playlist"}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    entries = None
    if info.get("entries") is not None:
        entries = [e for e in info["entries"] if e]
        if not entries:
            raise ValueError("No se encontró ningún video en ese enlace.")
        if len(entries) == 1 and entries[0].get("formats"):
            info, entries = entries[0], None
    formats = info.get("formats")
    thumbs = info.get("thumbnails") or (entries and entries[0].get("thumbnails")) or []
    return MediaInfo(
        url=url,
        title=info.get("title") or "Sin título",
        site=(info.get("extractor_key") or "").removesuffix("Tab"),
        uploader=info.get("uploader") or info.get("channel") or "",
        duration=info.get("duration"),
        thumbnail=info.get("thumbnail") or (thumbs[-1].get("url") if thumbs else None),
        count=len(entries) if entries else 1,
        qualities=GENERIC_QUALITIES if entries else qualities_from_formats(formats),
        has_video=bool(entries) or not formats
        or any(f.get("vcodec") != "none" for f in formats),
    )


def download_options(dest, resolution=None, audio=None):
    """`audio` es una clave de AUDIO_FORMATS; si es None se descarga video."""
    name = "%(title).120B [%(id)s]"
    if audio:
        codec, quality = AUDIO_FORMATS[audio]
        opts = {
            "format": "ba/b",
            "outtmpl": name + ".%(ext)s",
            "postprocessors": [
                {"key": "FFmpegExtractAudio", "preferredcodec": codec,
                 "preferredquality": quality},
                {"key": "FFmpegMetadata"},
            ],
        }
        if codec == "m4a":
            opts["format_sort"] = ["lang", "acodec:aac"]
    else:
        # "lang" va primero para no elegir un doblaje en vez del audio original.
        # H.264 + AAC se prefieren a igual resolución: se ven en cualquier equipo.
        res = f"res:{resolution}" if resolution else "res"
        opts = {
            "format": "bv*+ba/b",
            "format_sort": ["lang", res, "fps", "hdr:SDR", "vcodec:h264", "acodec:aac"],
            "merge_output_format": "mp4",
            "outtmpl": name + " %(resolution|)s.%(ext)s",
            "postprocessors": [{"key": "FFmpegMetadata"}],
        }
    opts["paths"] = {"home": str(dest)}
    opts["overwrites"] = True
    return opts


def download(url, dest, resolution=None, audio=None, browser=None,
             on_progress=lambda pct, text: None, is_cancelled=lambda: False):
    """Descarga y devuelve un DownloadResult.

    En una lista, un video que falla no detiene a los demás. Si no se pudo
    descargar ninguno, lanza una excepción con el primer error.
    """
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    log = _ErrorLogger()

    def check():
        if is_cancelled():
            raise DownloadCancelled()

    def progress(d):
        check()
        if d["status"] != "downloading":
            return
        info = d.get("info_dict") or {}
        kind = "audio" if info.get("vcodec") == "none" else "video"
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        done = d.get("downloaded_bytes") or 0
        if total:
            pct = min(100, int(done * 100 / total))
        elif d.get("fragment_count"):
            pct = int((d.get("fragment_index") or 0) * 100 / d["fragment_count"])
        else:
            pct = -1
        parts = [f"Descargando {kind}"]
        if (info.get("n_entries") or 1) > 1:
            parts[0] += f" {info.get('playlist_index')} de {info['n_entries']}"
        if d.get("speed"):
            parts.append(f"{d['speed'] / 1048576:.1f} MB/s")
        if d.get("eta") is not None:
            parts.append(f"faltan {format_duration(d['eta'])}")
        on_progress(pct, " · ".join(parts))

    def before_each(info, *, incomplete):
        check()  # permite cancelar entre videos aunque ninguno llegue a descargarse

    def postprocess(d):
        check()
        if d["status"] == "started" and d["postprocessor"] != "MoveFiles":
            on_progress(-1, "Procesando…")

    # Los parciales van a una carpeta propia, que se borra pase lo que pase.
    temp = tempfile.mkdtemp(prefix=".guardaclip-", dir=dest)
    try:
        opts = base_options(browser) | download_options(dest, resolution, audio)
        opts["paths"]["temp"] = temp
        opts["logger"] = log
        opts["ignoreerrors"] = True
        opts["match_filter"] = before_each
        opts["progress_hooks"] = [progress]
        opts["postprocessor_hooks"] = [postprocess]
        opts["post_hooks"] = [files.append]
        check()
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.extract_info(url, download=True)
    except DownloadCancelled:
        raise Cancelled() from None
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    files = [f for f in files if Path(f).exists()]
    if not files:
        raise RuntimeError(log.errors[0] if log.errors else "No se descargó ningún archivo.")
    return DownloadResult(files, log.errors)


def format_duration(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def friendly_error(exc):
    msg = re.sub(r"^ERROR:\s*", "", str(exc)).strip()
    low = msg.lower()
    hints = [
        (("could not find", "cookies database"), "No encontré las cookies de ese navegador. Elige otro en Ajustes, «Usar sesión de»."),
        (("failed to decrypt", "could not copy"), "No se pudieron leer las cookies de ese navegador. Ciérralo o prueba con Firefox."),
        (("unsupported url",), "Ese enlace no es compatible."),
        (("drm",), "Ese contenido está protegido con DRM y no se puede descargar."),
        (("no video could be found", "there is no video"), "Esa publicación no contiene video."),
        (("no video found",), "No se encontró el video: puede estar borrado o ser privado. Si lo ves en tu navegador, elígelo en Ajustes, «Usar sesión de»."),
        (("log in", "login", "sign in", "cookies", "private", "empty media response", "nsfw"),
         "El sitio pide iniciar sesión. Entra con tu cuenta en el navegador y elígelo en Ajustes, «Usar sesión de»."),
        (("resolve host", "name resolution", "getaddrinfo", "timed out", "unreachable"),
         "No hay conexión con el sitio. Revisa tu internet."),
        (("no space left",), "No queda espacio en el disco."),
    ]
    for keys, text in hints:
        if any(k in low for k in keys):
            return f"{text}\n\nDetalle: {msg[:300]}"
    return msg[:400] or type(exc).__name__


def errors_summary(errors, limit=8):
    """Texto breve con los motivos de los videos que fallaron en una lista."""
    lines = [e.splitlines()[0][:160] for e in errors[:limit]]
    if len(errors) > limit:
        lines.append(f"… y {len(errors) - limit} más")
    return "\n".join(lines)
