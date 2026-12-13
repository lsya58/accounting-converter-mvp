"""30秒チェックの画面: 選ぶたびに答えが変わり、何も保存しない."""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt.client_readiness_dialog import ClientReadinessDialog

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False


def pick(combo, value):
    combo.setCurrentIndex(combo.findData(value))


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class ClientReadinessDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_answer_follows_the_choices(self):
        dialog = ClientReadinessDialog()
        self.assertIn("まだ選んでいない項目", dialog.answer.text())
        pick(dialog.source, "mf")
        pick(dialog.accounting, False)
        pick(dialog.taxation, False)
        pick(dialog.credit, "一括比例配分")
        self.assertTrue(dialog.answer.text().startswith("○ 使えます"), dialog.answer.text())
        self.assertIn("JDLと見比べる確認表", dialog.details.text())
        self.assertIn("まず中身を見る", dialog.details.text())
        pick(dialog.credit, "個別対応")               # MF→JDL の税抜・個別対応は一部（0007 の往復）
        self.assertTrue(dialog.answer.text().startswith("○ 使えます。ただし一部"), dialog.answer.text())
        pick(dialog.accounting, True)
        pick(dialog.credit, "一括比例配分")           # MF→JDL の税込・一括比例はまだ書けない
        self.assertTrue(dialog.answer.text().startswith("× いまはまだ使えません"), dialog.answer.text())
        pick(dialog.accounting, False)
        pick(dialog.taxation, True)                  # MF→JDL の税抜・簡易は 0004 の往復で書ける
        self.assertTrue(dialog.credit.isHidden())
        self.assertTrue(dialog.answer.text().startswith("○ 使えます"), dialog.answer.text())
        pick(dialog.source, "freee")
        self.assertTrue(dialog.answer.text().startswith("○ 使えます"), dialog.answer.text())


if __name__ == "__main__":
    unittest.main()
