"""初回起動の利用条件の同意（模擬商談 2026-12-07 の F3: 取込後の責任の分け方を示す）."""
from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QDialog

    from accounting_converter.ui_qt import terms_consent as tc
    from accounting_converter.ui_qt.review_layout import app_settings

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:  # CI の一部は PySide6 なし
    PYSIDE6_AVAILABLE = False

from accounting_converter.application import terms_text as tt  # noqa: E402

DOC = Path(__file__).resolve().parents[1] / "docs" / "product" / "利用条件.md"


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class TermsConsentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = QApplication.instance() or QApplication([])
        app_settings().remove(tc.ACCEPTED_KEY)

    def tearDown(self) -> None:
        app_settings().remove(tc.ACCEPTED_KEY)

    def test_accept_button_needs_the_check(self) -> None:
        dialog = tc.TermsConsentDialog()
        self.assertFalse(dialog.accept_button.isEnabled())
        dialog.agree_check.setChecked(True)
        self.assertTrue(dialog.accept_button.isEnabled())
        dialog.agree_check.setChecked(False)
        self.assertFalse(dialog.accept_button.isEnabled())

    def test_accepting_records_once_and_is_not_asked_again(self) -> None:
        with mock.patch.object(tc.TermsConsentDialog, "exec", return_value=QDialog.DialogCode.Accepted) as shown:
            self.assertTrue(tc.ensure_consent())
            self.assertTrue(tc.already_accepted())
            self.assertTrue(tc.ensure_consent())
        self.assertEqual(1, shown.call_count)

    def test_declining_records_nothing(self) -> None:
        with mock.patch.object(tc.TermsConsentDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            self.assertFalse(tc.ensure_consent())
        self.assertFalse(tc.already_accepted())

    def test_key_carries_the_version(self) -> None:
        self.assertTrue(tc.ACCEPTED_KEY.endswith(tc.TERMS_VERSION))


class TermsDocumentTests(unittest.TestCase):
    def test_document_matches_the_screen(self) -> None:
        text = DOC.read_text(encoding="utf-8")
        self.assertIn(f"版: {tt.TERMS_VERSION}", text)
        for heading, lines in tt.SECTIONS:
            self.assertIn(f"## {heading}", text)
            for line in lines:
                self.assertIn(f"- {line}", text)

    def test_terms_keep_the_safety_promises(self) -> None:
        joined = "".join(line for _h, lines in tt.SECTIONS for line in lines)
        for phrase in ("会計・税務の判断はしません", "バックアップ", "確認表", "外へ送りません", "AI は使いません"):
            self.assertIn(phrase, joined)


if __name__ == "__main__":
    unittest.main()
