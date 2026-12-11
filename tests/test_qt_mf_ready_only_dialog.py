"""MF→JDL 止まった仕訳を外して残りだけで作る dialog (skipped where PySide6 is not installed). Synthetic data."""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt.mf_ready_only_dialog import COLUMNS, MfReadyOnlyDialog

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False

from accounting_converter.application import mf_jdl_ready_only as ro
from tests.test_mf_jdl_ready_only import BASE, EXPORT, RETURN, _Fixture, _ok


class _Controller:
    """The real plan / write on a synthetic company (tests.test_mf_jdl_ready_only fixture)."""

    def __init__(self, fx):
        self.fx = fx
        self.writes = 0

    def plan_mf_ready_only(self, company_id, source_path):
        return self.fx.plan()

    def execute_mf_ready_only(self, company_id, source_path, plan, confirmation, output_path, company_name=""):
        self.writes += 1
        return ro.execute_ready_only(self.fx.source, self.fx.profile, self.fx.context, plan, confirmation,
                                     Path(output_path), company_name=company_name)


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class MfReadyOnlyDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _dialog(self, rows=BASE):
        fx = _Fixture(rows)
        self.addCleanup(fx.close)
        controller = _Controller(fx)
        dialog = MfReadyOnlyDialog(controller, "company-mf", fx.source)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        return dialog, controller, fx

    def test_every_excluded_journal_must_be_ticked_before_writing(self):
        dialog, controller, fx = self._dialog()
        self.assertEqual(dialog.table.rowCount(), 2)
        self.assertIn("14件", dialog.counts.text())
        self.assertIn("止まりの種類ごとの件数: 返品・値引き 1件", dialog.counts.text())
        self.assertNotIn("UNVERIFIED", dialog.counts.text())
        self.assertFalse(dialog.write_button.isEnabled())       # nothing pre-ticked
        dialog.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        self.assertFalse(dialog.write_button.isEnabled())
        self.assertIn("あと 1件", dialog.status.text())
        dialog.table.item(1, 0).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(dialog.write_button.isEnabled())
        # the MF original row and 摘要 are on screen
        texts = [dialog.table.item(r, c).text() for r in range(2) for c in range(dialog.table.columnCount())]
        self.assertIn("架空 返品", texts)
        self.assertIn("2027/02/26", texts)                    # MF の表記のまま
        header = dialog.table.horizontalHeader()
        self.assertEqual(header.sectionResizeMode(2), header.ResizeMode.ResizeToContents)
        self.assertEqual(header.sectionResizeMode(len(COLUMNS) - 1), header.ResizeMode.Stretch)
        dialog.write(fx.out / "B社.csv")
        self.assertEqual(controller.writes, 1)
        self.assertIn("2 件分足りません", dialog.status.text())
        self.assertFalse(dialog.write_button.isEnabled())
        self.assertTrue(dialog.result.output_path.exists())
        # 確認表: 外した件数と「全件の取込ではない」が表に出る
        self.assertTrue(dialog.sheet_button.isVisibleTo(dialog))
        dialog.open_files = False
        sheet = dialog.make_check_sheet()
        text = sheet.read_text(encoding="utf-8")
        self.assertIn("全件の取込ではありません。この月 14件のうち 2件を外しています", text)
        self.assertIn("2 件分足りません", text)
        self.assertIn("外して手で入力する仕訳", text)
        self.assertIn("一部を外して作成", text)

    def test_second_write_the_same_day_shifts_the_name_and_keeps_the_first(self):
        """同じ日に2回作っても行き止まりにしない: 上書きせずに _2 を付ける（2026-12-11）."""
        from unittest import mock

        from PySide6.QtWidgets import QMessageBox

        from accounting_converter.ui_qt import mf_ready_only_dialog as mod

        dialog, controller, fx = self._dialog()
        for row in range(dialog.table.rowCount()):
            dialog.table.item(row, 0).setCheckState(Qt.CheckState.Checked)
        first = fx.out / "B社.csv"
        dialog.write(first)
        written = dialog.result.output_path
        before = written.read_bytes()
        dialog.result = None
        dialog2, controller2 = dialog, controller
        starts, questions = [], []

        def choose(parent, caption, file_filter, *, related_paths, start=""):
            starts.append(start)
            return first, tuple(p.name for p in related_paths(first) if p.exists())

        def ask(parent, title, text, *args):
            questions.append(text)
            return QMessageBox.StandardButton.Yes

        dialog2.plan = controller2.plan_mf_ready_only("company-mf", fx.source)
        with mock.patch.object(mod, "choose_new_file", choose), \
                mock.patch.object(mod.QMessageBox, "question", ask), \
                mock.patch.object(dialog2, "ready_to_write", lambda: True):
            dialog2._write()
        self.assertEqual(controller2.writes, 2)
        self.assertEqual(dialog2.result.output_path.name, "B社_2_一部_外した2件.csv")
        self.assertEqual(written.read_bytes(), before)                   # 前のファイルはそのまま
        self.assertIn("「B社_2_一部_外した2件.csv」にします", questions[0])
        self.assertTrue(starts[0].endswith(".csv"))                        # 最初から空いている名前を出す
        # 手入力の一覧・控え・manifest も同じ _2 の組でそろい、前の回の組はそのまま
        second = dialog2.result
        stem = "B社_2_一部_外した2件"
        for path in (second.manual_csv_path, second.manual_html_path, second.note_path, second.manifest_path):
            self.assertTrue(path.name.startswith(stem), path.name)
            self.assertTrue(path.exists(), path.name)
        firsts = ro.output_paths(first, 2)
        self.assertTrue(all(path.exists() for path in firsts.values()))
        self.assertTrue(all(not path.name.startswith("B社_2") for path in firsts.values()))

    def test_refused_month_has_no_checkboxes_and_no_write(self):
        many = tuple(_ok(str(n)) for n in range(1, 4)) + (EXPORT, RETURN)   # 5件 → 上限1件、止まり2件
        dialog, controller, _fx = self._dialog(many)
        self.assertFalse(dialog.plan.allowed)
        self.assertTrue(dialog.refusal.isVisible() or dialog.refusal.text())
        self.assertFalse(dialog.write_button.isEnabled())
        flags = dialog.table.item(0, 0).flags()
        self.assertFalse(flags & Qt.ItemFlag.ItemIsUserCheckable)
        self.assertEqual(controller.writes, 0)


if __name__ == "__main__":
    unittest.main()
