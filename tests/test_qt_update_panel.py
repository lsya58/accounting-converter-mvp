"""アプリ内の更新の画面（ui_qt/update_panel.py）. 偽の確認・ダウンロードで動かす（ネットにはつながない）."""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    from accounting_converter.infrastructure import app_update as au
    from accounting_converter.ui_qt import update_panel as up

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False


def info(version="0.2.0"):
    return au.UpdateInfo(version=version, installer_url="https://github.com/x", sha256="0" * 64, size_bytes=10,
                         notes=("速くなりました",))


def wait_until(condition, timeout_ms=3000):
    waited = 0
    while not condition() and waited < timeout_ms:
        QTest.qWait(20)
        waited += 20
    return condition()


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class UpdatePanelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"ACCOUNTING_CONVERTER_SETTINGS_FILE": str(Path(self.temp.name) / "s.ini")})
        self.env.start()
        self.events = []

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def manager(self, result, *, can_update=True, download_error=None):
        def check(_version):
            if isinstance(result, Exception):
                raise result
            return result

        def download(item, directory, progress):
            self.events.append(("download", item.version))
            progress(5, 10)
            if download_error:
                raise download_error
            return Path(directory) / item.installer_name

        return up.UpdateManager(
            None, current_version="0.1.0", check=check, download=download,
            launch=lambda path, sha: self.events.append(("launch", Path(path).name, sha)),
            can_self_update=lambda: can_update, quit_app=lambda: self.events.append(("quit",)))

    def setup_prompt(self, manager):
        parent = QWidget()
        parent.show()
        self.addCleanup(parent.close)
        return up.UpdatePrompt(manager, parent)

    def test_modal_asks_with_notes_and_update_needs_a_yes(self):
        manager = self.manager(info())
        prompt = self.setup_prompt(manager)
        asked = []
        with mock.patch.object(up, "ask_update", side_effect=lambda parent, item, current: asked.append(item) or False):
            manager.check()
            self.assertTrue(wait_until(lambda: asked))
        self.assertEqual(asked[0].version, "0.2.0")
        QTest.qWait(50)
        self.assertEqual(self.events, [])                                   # 「あとで」なら何もしない
        with mock.patch.object(up, "ask_update", return_value=True):
            prompt.offer(info())
            self.assertTrue(wait_until(lambda: ("quit",) in self.events))
        self.assertEqual(self.events, [("download", "0.2.0"), ("launch", "ShiwakeConverter-Setup-0.2.0.exe", "0" * 64),
                                       ("quit",)])
        self.assertIsNone(prompt.progress_dialog)
        manager.shutdown()

    def test_same_version_is_asked_once_per_run(self):
        manager = self.manager(info())
        self.setup_prompt(manager)
        asked = []
        with mock.patch.object(up, "ask_update", side_effect=lambda *a: asked.append(1) or False):
            for _ in range(2):
                manager.check()
                QTest.qWait(200)
        self.assertEqual(len(asked), 1)
        manager.shutdown()

    def test_waits_while_another_modal_is_open(self):
        manager = self.manager(info())
        prompt = self.setup_prompt(manager)
        asked = []
        blocker = QWidget()
        with mock.patch.object(up, "ask_update", side_effect=lambda *a: asked.append(1) or False):
            with mock.patch.object(up, "_active_modal", return_value=blocker):
                manager.check()
                QTest.qWait(300)
                self.assertEqual(asked, [])               # 別のモーダルが開いている間は出さない
            self.assertTrue(wait_until(lambda: asked, 2500))  # 閉じたら出す
        manager.shutdown()

    def test_up_to_date_and_offline_ask_nothing(self):
        for result in (None, au.UpdateError("インターネットにつながらないため")):
            with self.subTest(result=result):
                manager = self.manager(result)
                self.setup_prompt(manager)
                done = []
                manager.up_to_date.connect(lambda: done.append(1))
                manager.check_failed.connect(lambda _m: done.append(1))
                with mock.patch.object(up, "ask_update") as ask:
                    manager.check()
                    self.assertTrue(wait_until(lambda: done))
                ask.assert_not_called()
                manager.shutdown()

    def test_failed_download_keeps_the_app_and_says_so(self):
        manager = self.manager(info(), download_error=au.UpdateError("指紋が違う"))
        prompt = self.setup_prompt(manager)
        with mock.patch.object(up, "ask_update", return_value=True), \
                mock.patch.object(up.QMessageBox, "warning") as warning:
            prompt.offer(info())
            self.assertTrue(wait_until(lambda: warning.called))
        self.assertIn("指紋が違う", warning.call_args[0][2])
        self.assertNotIn(("quit",), self.events)
        self.assertIsNone(prompt.progress_dialog)
        manager.shutdown()

    def test_zip_or_dev_build_points_to_the_download_page(self):
        manager = self.manager(info(), can_update=False)
        prompt = self.setup_prompt(manager)
        with mock.patch.object(up, "ask_update", return_value=True), \
                mock.patch.object(up, "show_manual_update") as manual:
            prompt.offer(info())
        manual.assert_called_once()
        self.assertEqual(self.events, [])
        manager.shutdown()

    def test_dialog_shows_version_and_notes_with_later_focused(self):
        dialog = up.UpdateAvailableDialog(info(), "0.1.0")
        dialog.show()
        self.addCleanup(dialog.close)
        self.assertIn("・速くなりました", dialog.notes_label.text())
        self.assertFalse(dialog.update_button.isDefault())          # Enter だけで更新が始まらない
        self.assertTrue(dialog.later_button.isDefault())

    def test_startup_setting_defaults_on_and_can_be_turned_off(self):
        self.assertTrue(up.check_on_startup_enabled())
        up.set_check_on_startup(False)
        self.assertFalse(up.check_on_startup_enabled())
        up.set_check_on_startup(True)
        self.assertTrue(up.check_on_startup_enabled())

    def test_install_does_not_check_outside_the_packaged_app(self):
        from accounting_converter.ui_qt.navigation import NavigationRail

        window = QWidget()
        nav = NavigationRail([("home", "ホーム")], window)
        with mock.patch.object(up.UpdateManager, "check") as check, mock.patch.object(up, "STARTUP_DELAY_MS", 0):
            manager = up.install_update_ui(window, nav)
            QTest.qWait(50)
        check.assert_not_called()
        self.assertIsInstance(window.update_prompt, up.UpdatePrompt)
        self.assertEqual(len(nav.footer_widgets), 1)
        nav.set_compact(True)
        self.assertTrue(nav.footer_widgets[0].isHidden())
        manager.shutdown()


if __name__ == "__main__":
    unittest.main()
