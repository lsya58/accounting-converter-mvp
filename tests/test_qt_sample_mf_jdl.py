"""MF→JDL サンプルの画面: 実際のクリック、架空データのみ. Skipped without PySide6."""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt import sample_mf_jdl_dialog as dialog_module

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class SampleMfJdlDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _dialog(self, folder: Path):
        dialog = dialog_module.SampleMfJdlDialog()
        dialog.sample_folder = lambda: folder
        dialog.open_folder = lambda: None
        dialog.show()
        self.addCleanup(dialog.close)
        return dialog

    def _click(self, button) -> None:
        self.assertTrue(button.isEnabled(), button.text())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)

    def test_check_then_merge_then_guide(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            dialog = self._dialog(folder)
            self.assertFalse(dialog.merge_button.isEnabled())
            self._click(dialog.check_button)
            self.assertIn("JDL にない科目: 1 件（社長車両費）", dialog.report.toPlainText())
            self.assertFalse(dialog.check_button.isEnabled())
            self._click(dialog.merge_button)
            self.assertIn("5 件すべてを JDL 取込用CSV", dialog.report.toPlainText())
            self.assertEqual("success", dialog.message.level)
            self.assertTrue((folder / "サンプル_JDL取込用.csv").exists())
            self._click(dialog.guide_button)
            self.assertIn("正式名称: 社長車両費", dialog.report.toPlainText())
            self.assertIn("5 件すべてを JDL 取込用CSV", dialog.report.toPlainText())  # B を押しても A の結果は消えない
            text = dialog.report.toPlainText()
            self.assertEqual(text.find("【② B."), dialog.report.textCursor().position())  # B の見出しへ移動する

    def test_a_folder_that_is_not_empty_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "mine.csv").write_text("x", encoding="utf-8")
            dialog = self._dialog(folder)
            self._click(dialog.check_button)
            self.assertEqual("error", dialog.message.level)
            self.assertFalse(dialog.merge_button.isEnabled())
            self.assertEqual(["mine.csv"], [p.name for p in folder.iterdir()])


if __name__ == "__main__":
    unittest.main()
