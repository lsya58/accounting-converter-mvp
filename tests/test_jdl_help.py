import unittest
from pathlib import Path

from tests import _appdata_guard  # noqa: F401

from accounting_converter.ui import jdl_help


class JdlHelpTest(unittest.TestCase):
    def test_the_app_shows_the_same_text_as_the_document(self):
        doc = Path(__file__).resolve().parents[1] / "docs" / "product" / "JDLの操作手順.md"
        self.assertEqual(jdl_help.MARKDOWN, doc.read_text(encoding="utf-8"))

    def test_it_names_the_three_jdl_operations_and_the_irreversible_import(self):
        for words in ("「データ管理・選択」→「CSV入力」", "売掛先登録", "Microsoft Print to PDF", "元に戻すことはできない"):
            self.assertIn(words, jdl_help.MARKDOWN)

    def test_no_note_for_maintainers_on_screen(self):
        self.assertNotIn("文言を変えるときは", jdl_help.MARKDOWN)


try:
    from PySide6.QtWidgets import QApplication, QWidget

    from accounting_converter.ui_qt import flow_parts
    PYSIDE6 = True
except ModuleNotFoundError:
    PYSIDE6 = False


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class JdlHelpDialogTest(unittest.TestCase):
    def test_dialog_shows_the_text(self):
        app = QApplication.instance() or QApplication([])
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        dialog = flow_parts.JdlHelpDialog(parent)
        self.assertIn("CSV入力", dialog.browser.toPlainText())
        self.assertEqual(dialog.windowTitle(), jdl_help.TITLE)
        from PySide6.QtWidgets import QPushButton
        self.assertIn("閉じる", [b.text() for b in dialog.findChildren(QPushButton)])
        del app
