import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QSettings
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from videodescarga import engine, theme, ui
from videodescarga.history import History

app = QApplication.instance() or QApplication([])


def wait(condition, seconds=5):
    end = time.time() + seconds
    while not condition() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    return condition()


class UiTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        settings = QSettings(str(self.dir / "ajustes.ini"), QSettings.IniFormat)
        settings.setValue("folder", str(self.dir))
        self.win = ui.MainWindow(settings, History(self.dir / "historial.json"))
        self.win.url.setText("https://youtu.be/abc")
        self.win._on_analyzed(self.win.request_id, engine.MediaInfo(
            url="https://youtu.be/abc", title="Prueba", qualities=[("1080p", 1080), ("720p", 720)]), b"")

    def test_success_goes_to_history(self):
        target = self.dir / "video.mp4"
        target.write_bytes(b"x")
        self.win.quality.buttons()[2].click()
        with mock.patch.object(engine, "download", return_value=engine.DownloadResult([str(target)])) as download:
            self.win.start_download()
            self.assertTrue(wait(lambda: self.win.history.items))
        self.assertEqual(download.call_args.kwargs["resolution"], 720)
        self.assertEqual(self.win.rows, [])
        self.assertEqual(History(self.dir / "historial.json").items[0]["choice"], "Video 720p")

    def test_error_then_retry(self):
        with mock.patch.object(engine, "download", side_effect=[RuntimeError("raro"), engine.DownloadResult(["/no/existe.mp4"])]):
            self.win.start_download()
            row = self.win.rows[0]
            self.assertTrue(wait(lambda: not row.active))
            self.assertEqual(row.status.text(), "raro")
            row.retry_btn.click()
            self.assertTrue(wait(lambda: self.win.history.items))

    def test_partial_list(self):
        result = engine.DownloadResult(["/no/a.mp4", "/no/b.mp4"], ["[youtube] x: unavailable"])
        with mock.patch.object(engine, "download", return_value=result):
            self.win.start_download()
            self.assertTrue(wait(lambda: self.win.history.items))
        texts = [w.text() for w in self.win.done_list.itemAt(0).widget().findChildren(ui.QLabel)]
        self.assertIn("No se pudo descargar 1 video de la lista", texts)

    def test_cancel_and_remove(self):
        def slow(is_cancelled, **_):
            while not is_cancelled():
                time.sleep(0.01)
            raise engine.Cancelled()
        with mock.patch.object(engine, "download", side_effect=slow):
            self.win.start_download()
            row = self.win.rows[0]
            row.close_btn.click()
            self.assertTrue(wait(lambda: not row.active))
        row.close_btn.click()
        self.assertEqual(self.win.rows, [])
        self.assertEqual(self.win.history.items, [])

    def test_audio_choice(self):
        self.win.audio_btn.click()
        self.assertEqual([b.value for b in self.win.quality.buttons()], list(engine.AUDIO_FORMATS))

    def test_changing_url_hides_result(self):
        self.win.url.setText("https://youtu.be/otro")
        self.assertIsNone(self.win.info)
        self.assertTrue(self.win.result.isHidden())

    def test_damaged_history(self):
        path = self.dir / "malo.json"
        for text in ("{", "[1, {}]", "3"):
            path.write_text(text)
            self.assertEqual(History(path).items, [])

    @unittest.skipIf(sys.platform == "win32", "en Windows los ajustes van al registro")
    def test_settings_from_old_name(self):
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, str(self.dir))
        old = QSettings(ui.OLD_NAME, ui.OLD_NAME)
        old.setValue("browser", "firefox")
        old.sync()
        self.assertEqual(ui.load_settings().value("browser"), "firefox")

    def test_app_icon(self):
        path = self.dir / "icono.ico"
        theme.write_ico(path)
        data = path.read_bytes()
        self.assertEqual(int.from_bytes(data[4:6], "little"), len(theme.APP_ICON_SIZES))
        for i, size in enumerate(theme.APP_ICON_SIZES):
            entry = data[6 + 16 * i:22 + 16 * i]
            length, offset = int.from_bytes(entry[8:12], "little"), int.from_bytes(entry[12:16], "little")
            image = QImage.fromData(data[offset:offset + length], "PNG")
            self.assertEqual((image.width(), image.height()), (size, size))
        self.assertFalse(theme.app_icon().isNull())

    def test_themes(self):
        for mode in ("light", "dark", "auto"):
            theme.apply(app, mode)


if __name__ == "__main__":
    unittest.main()
