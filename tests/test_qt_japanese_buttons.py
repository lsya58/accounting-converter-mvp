"""Qt の標準ボタン（はい・いいえ・キャンセル・破棄）を日本語で出す（パイロット下見で英語が出た）."""
from __future__ import annotations

import unittest

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

from PySide6.QtWidgets import QApplication, QMessageBox

from accounting_converter.ui_qt.app import install_japanese_buttons


class JapaneseButtonTests(unittest.TestCase):
    def test_standard_buttons_are_japanese_when_translation_is_bundled(self) -> None:
        app = QApplication.instance() or QApplication([])
        translator = install_japanese_buttons(app)
        if translator is None:
            self.skipTest("Qt の日本語訳ファイルがこの環境にありません")
        try:
            box = QMessageBox()
            box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel)
            texts = [button.text() for button in box.buttons()]
            self.assertFalse(any(text in {"&Yes", "Yes", "Cancel"} for text in texts), texts)
        finally:
            app.removeTranslator(translator)


if __name__ == "__main__":
    unittest.main()
