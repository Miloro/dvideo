import functools
import http.server
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from videodescarga import engine


class EngineTest(unittest.TestCase):
    def test_urls(self):
        self.assertEqual(engine.normalize_url(" youtu.be/abc "), "https://youtu.be/abc")
        for bad in ("", "hola", "file:///etc/passwd", "hola mundo.com"):
            with self.assertRaises(ValueError):
                engine.normalize_url(bad)

    def test_vertical_and_labels(self):
        formats = [
            {"vcodec": "avc1", "width": 1080, "height": 1920},
            {"vcodec": "avc1", "width": 1280, "height": 536, "format_note": "720p"},
            {"vcodec": "none", "height": None},
            {"vcodec": None, "height": None},
        ]
        self.assertEqual(engine.qualities_from_formats(formats), [("1080p", 1080), ("720p", 536)])

    def test_friendly_error(self):
        self.assertIn("iniciar sesión", engine.friendly_error(Exception("ERROR: login required")))
        self.assertEqual(engine.friendly_error(Exception("ERROR: raro")), "raro")

    def test_duration(self):
        self.assertEqual(engine.format_duration(3661), "1:01:01")


class ListTest(unittest.TestCase):
    """Descarga de un servidor local una lista cuyo segundo video no existe."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.web, self.dest = self.dir / "web", self.dir / "dest"
        self.web.mkdir()
        subprocess.run([engine._ffmpeg_path(), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:duration=0.2",
                        str(self.web / "uno.mp4")], check=True)
        shutil.copy(self.web / "uno.mp4", self.web / "tres.mp4")

        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args): pass
        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Handler, directory=str(self.web)))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def feed(self, *names):
        base = f"http://127.0.0.1:{self.server.server_port}/"
        items = "".join(f"<item><title>{n}</title><link>{base}{n}.mp4</link></item>" for n in names)
        (self.web / "feed.xml").write_text(
            f'<?xml version="1.0"?><rss version="2.0"><channel><title>L</title>{items}</channel></rss>')
        return base + "feed.xml"

    def test_dead_video_does_not_stop_the_rest(self):
        result = engine.download(self.feed("uno", "dos", "tres"), self.dest)
        self.assertEqual(len(result.files), 2)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(len(list(self.dest.iterdir())), 2)  # sin restos

    def test_all_dead_raises(self):
        with self.assertRaisesRegex(RuntimeError, "404"):
            engine.download(self.feed("dos", "cuatro"), self.dest)

    def test_cancel_between_videos(self):
        done = []
        with self.assertRaises(engine.Cancelled):
            engine.download(self.feed("dos", "uno", "tres"), self.dest,
                            on_progress=lambda *a: done.append(a), is_cancelled=lambda: bool(done))
        self.assertEqual(list(self.dest.glob(".guardaclip-*")), [])


if __name__ == "__main__":
    unittest.main()
