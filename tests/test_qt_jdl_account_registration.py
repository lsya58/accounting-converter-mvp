"""JDL への科目追加の準備と照合の画面: 実際のクリック、架空データのみ.

PDF の読み取りは tests.test_jdl_account_registration と同じ架空の観測で置き換える（PDF の解析は別のテストで確認済み）。
Skipped without PySide6.
"""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt import jdl_account_registration_dialog as rd

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False

from accounting_converter.application import jdl_account_registration as reg
from tests import test_jdl_account_registration as base

master = base.master
_sheet = base.DraftPlanFromSheetTest._sheet

BEFORE = master([("8621", "消耗品費", True), ("8461", "外注費", True)], [("8621", "消耗品費", "0001", "既存補助")])
AFTER_OK = master(
    [("8621", "消耗品費", True), ("8461", "外注費", True), ("8462", "車両関係費", True)],
    [("8621", "消耗品費", "0001", "既存補助"), ("8621", "消耗品費", "0002", "パソコン周辺")],
)
AFTER_NG = master(
    [("8621", "消耗品費", True), ("8461", "外注費", True), ("8462", "車両関係費X", True)],
    [("8621", "消耗品費", "0001", "既存補助"), ("8621", "消耗品費", "0002", "パソコン周辺")],
)


def listing(root: Path) -> dict:
    return {p.name: p.read_bytes() for p in sorted(root.iterdir()) if p.is_file()}


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class JdlAccountRegistrationDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        QCoreApplication.processEvents()

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.sheet = self.dir / "sheet.csv"
        self.sheet.write_text(_sheet(None, [
            ("消耗品", "消耗品費", "消耗品費", "", ""),
            ("社長車両費", "外注費", "車両関係費", "", "はい"),
            ("備品", "消耗品費", "消耗品費", "パソコン周辺", ""),
        ]), encoding="utf-8-sig")
        self.before_pdf = self.dir / "before.pdf"
        self.after_pdf = self.dir / "after.pdf"
        self.bad_pdf = self.dir / "after_ng.pdf"
        for path in (self.before_pdf, self.after_pdf, self.bad_pdf):
            path.write_bytes(b"%PDF fictitious")
        masters = {self.before_pdf: BEFORE, self.after_pdf: AFTER_OK, self.bad_pdf: AFTER_NG}
        self.dialog = rd.JdlAccountRegistrationDialog()
        self.addCleanup(self.dialog.deleteLater)
        self.dialog.show()
        QApplication.processEvents()
        self.opens: list[Path | None] = []
        self.saves: list[Path | None] = []
        self.dialog.ask_open = lambda caption, file_filter: self.opens.pop(0)
        self.dialog.ask_save = lambda caption, file_filter, suffix: self.saves.pop(0)
        self.dialog.read_master = lambda pdf: masters[pdf]

    def click(self, widget) -> None:
        self.assertTrue(widget.isVisible(), widget.text())
        self.assertTrue(widget.isEnabled(), widget.text())
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
        QApplication.processEvents()

    def choose_inputs(self) -> None:
        self.opens = [self.sheet, self.before_pdf]
        self.click(self.dialog.sheet_button)
        self.click(self.dialog.before_button)

    def test_steps_stay_disabled_until_their_inputs_are_chosen(self) -> None:
        self.assertFalse(self.dialog.draft_button.isEnabled())
        self.assertFalse(self.dialog.guide_button.isEnabled())
        self.assertFalse(self.dialog.verify_button.isEnabled())
        self.choose_inputs()
        self.assertTrue(self.dialog.draft_button.isEnabled())
        self.assertFalse(self.dialog.guide_button.isEnabled())

    def test_full_cycle_draft_guide_verify(self) -> None:
        self.choose_inputs()
        plan = self.dir / "plan.csv"
        self.saves = [plan]
        self.click(self.dialog.draft_button)
        self.assertEqual("plan.csv", self.dialog.plan_label.text())
        accounts, subs = reg.parse_plan(plan.read_text(encoding="utf-8-sig"))
        self.assertEqual([("8461", "車両関係費")], [(a.parent_code, a.name) for a in accounts])
        self.assertEqual([("8621", "0002", "パソコン周辺")], [(s.parent_code, s.saved_code, s.name) for s in subs])

        guide = self.dir / "guide.txt"
        self.saves = [guide]
        self.click(self.dialog.guide_button)
        self.assertIn("Enter を押すとその場で確定", guide.read_text(encoding="utf-8-sig"))
        self.assertIn("入力手順書を保存しました", self.dialog.message.text())

        self.opens = [self.after_pdf]
        self.click(self.dialog.verify_button)
        self.assertTrue(self.dialog.last_check.passed, self.dialog.last_check.problems)
        self.assertIn("照合 OK", self.dialog.message.text())

        self.opens = [self.bad_pdf]
        self.click(self.dialog.verify_button)
        self.assertFalse(self.dialog.last_check.passed)
        self.assertIn("照合 NG", self.dialog.message.text())

    def test_existing_files_are_never_overwritten_and_inputs_are_only_read(self) -> None:
        self.choose_inputs()
        plan = self.dir / "plan.csv"
        plan.write_text("前からあるファイル", encoding="utf-8")
        before = listing(self.dir)
        self.saves = [plan]  # ask_save が既存チェックを通しても、書き込み自体が "x" で拒否する
        self.click(self.dialog.draft_button)
        self.assertEqual(before, listing(self.dir))
        self.assertIn("保存できませんでした", self.dialog.message.text())

    def test_plan_problems_block_the_guide(self) -> None:
        self.choose_inputs()
        plan = self.dir / "plan_edit.csv"
        plan.write_text(",".join(reg.PLAN_HEADER) + "\r\n科目,9999,無い親,新しい科目,,\r\n", encoding="utf-8-sig")
        self.opens = [plan]
        self.click(self.dialog.plan_button)
        files = listing(self.dir)
        self.saves = [self.dir / "guide.txt"]
        self.click(self.dialog.guide_button)
        self.assertEqual(files, listing(self.dir))
        self.assertIn("手順書は作っていません", self.dialog.message.text())
        self.assertIn("親科目 9999", self.dialog.report.toPlainText())

    def test_nothing_to_add_saves_nothing(self) -> None:
        self.sheet.write_text(_sheet(None, [("消耗品", "消耗品費", "消耗品費", "", "")]),
                              encoding="utf-8-sig")
        self.choose_inputs()
        files = listing(self.dir)
        self.click(self.dialog.draft_button)
        self.assertEqual(files, listing(self.dir))
        self.assertIn("追加が必要な科目・補助はありません", self.dialog.message.text())


if __name__ == "__main__":
    unittest.main()
