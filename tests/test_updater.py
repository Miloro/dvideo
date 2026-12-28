import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QWidget

from videodescarga import updater
from videodescarga.update_dialog import UpdateDialog

LINUX = sys.platform.startswith("linux")


class Response(io.BytesIO):
    pass


def release(tag, digest="sha256:" + "a" * 64, url=None):
    return json.dumps({"tag_name": tag, "body": "Novedades", "assets": [{
        "name": updater.ASSET, "size": 10, "digest": digest,
        "browser_download_url": url or updater.DOWNLOADS + tag + "/" + updater.ASSET}]}).encode()


class CheckTest(unittest.TestCase):
    def check(self, data):
        with mock.patch.object(updater, "open_url", return_value=Response(data)), \
                mock.patch.object(updater, "VERSION", "1.9.0"):
            return updater.check()

    def test_versions(self):
        self.assertIsNone(self.check(release("v1.9.0")))
        self.assertIsNone(self.check(release("v1.8.9")))
        self.assertIsNone(self.check(release("prueba")))
        self.assertEqual(self.check(release("v1.10.0")).version, "1.10.0")

    def test_untrusted_assets_are_not_installed(self):
        for data in (release("v2.0.0", digest=None), release("v2.0.0", url="https://otro.sitio/x.zip")):
            update = self.check(data)
            self.assertEqual((update.version, update.url), ("2.0.0", ""))
            self.assertFalse(updater.can_install(update))


class LeftoversTest(unittest.TestCase):
    def test_only_finished_or_old_and_never_without_app(self):
        with tempfile.TemporaryDirectory() as temp:
            app = Path(temp)
            done, current, old, other = (app / n for n in (
                ".actualizacion-a", ".actualizacion-b", ".actualizacion-c", "mis videos"))
            for d in (done, current, old, other):
                d.mkdir()
            (done / updater.DONE).touch()
            os.utime(old, (time.time() - 200000,) * 2)
            updater.clean_leftovers(app)
            self.assertTrue(done.exists() and old.exists())  # falta la app: no se toca nada
            for part in updater.PARTS:
                (app / part).touch()
            updater.clean_leftovers(app)
            self.assertEqual([d.exists() for d in (done, current, old, other)], [False, True, False, True])


@unittest.skipUnless(LINUX, "usa una app falsa hecha con sh; Windows se prueba con probar_portable.py")
class InstallTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.app = self.dir / "mi app ñ"
        self.make_app(self.app, "vieja")
        (self.app / "mio.txt").write_text("no tocar")
        patch = mock.patch.object(updater, "LOG", self.dir / "log")
        patch.start()
        self.addCleanup(patch.stop)

    def make_app(self, folder, name, code=0):
        (folder / "_internal").mkdir(parents=True)
        (folder / "_internal" / "version").write_text(name)
        exe = folder / "Guardaclip"
        exe.write_text(f'#!/bin/sh\n[ "$1" = --comprobar ] && exit {code}\necho {name} > "$(dirname "$0")/abierta"\n')
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    def prepare(self, code=0, sha256=None, **kwargs):
        self.make_app(self.dir / "nueva" / "Guardaclip", "nueva", code)
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w:gz") as t:
            t.add(self.dir / "nueva" / "Guardaclip", "Guardaclip")
        data = data.getvalue()
        update = updater.Update("2.0.0", url="x", size=len(data), sha256=sha256 or hashlib.sha256(data).hexdigest())
        with mock.patch.object(updater, "open_url", return_value=Response(data)):
            return updater.prepare(update, self.app, **kwargs)

    def test_install_and_reopen(self):
        stage = self.prepare()
        running = subprocess.Popen(["sleep", "0.6"])
        installer = updater.launch_installer(stage, self.app, running.pid)
        time.sleep(0.3)
        self.assertEqual((self.app / "_internal/version").read_text(), "vieja")  # espera al cierre
        running.wait()
        installer.wait(20)
        time.sleep(0.3)
        self.assertEqual((self.app / "_internal/version").read_text(), "nueva")
        self.assertEqual((self.app / "abierta").read_text().strip(), "nueva")
        self.assertEqual((self.app / "mio.txt").read_text(), "no tocar")
        updater.clean_leftovers(self.app)
        self.assertFalse(stage.exists())

    def test_rollback(self):
        stage = self.prepare()
        (stage / "Guardaclip" / "Guardaclip").unlink()
        running = subprocess.Popen(["true"])
        running.wait()
        updater.launch_installer(stage, self.app, running.pid).wait(20)
        time.sleep(0.3)
        self.assertEqual((self.app / "_internal/version").read_text(), "vieja")
        self.assertEqual((self.app / "abierta").read_text().strip(), "vieja")

    def test_bad_downloads_leave_no_trace(self):
        import shutil
        for kwargs, error in (({"sha256": "0" * 64}, "dañada"), ({"code": 3}, "no funciona")):
            with self.assertRaisesRegex(updater.UpdateError, error):
                self.prepare(**kwargs)
            shutil.rmtree(self.dir / "nueva")
        with self.assertRaises(updater.UpdateCancelled):
            self.prepare(is_cancelled=lambda: True)
        self.assertEqual(list(self.app.glob(updater.STAGE_PREFIX + "*")), [])


class DialogTest(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.parent = QWidget()

    def test_manual_opens_page(self):
        opened = []
        dialog = UpdateDialog(self.parent, updater.Update("2.0.0"), lambda: opened.append(1))
        dialog.action_btn.click()
        self.assertEqual(opened, [1])

    def test_automatic_and_error(self):
        update = updater.Update("2.0.0", url="x", size=5, sha256="y")
        for effect, ready in (([Path("/etapa")], True), (updater.UpdateError("sin espacio"), False)):
            with mock.patch.object(updater, "can_install", return_value=True), \
                    mock.patch.object(updater, "prepare", side_effect=effect):
                dialog, got = UpdateDialog(self.parent, update), []
                dialog.ready.connect(got.append)
                dialog.action_btn.click()
                end = time.time() + 5
                while not got and dialog.text.text() != "sin espacio" and time.time() < end:
                    self.app.processEvents()
            self.assertEqual(bool(got), ready)
            self.assertEqual(dialog.later_btn.isEnabled(), not ready)


if __name__ == "__main__":
    unittest.main()
