"""他の会計ソフト向けの変換ダイアログ（弥生・JDL → freee・MF）: 実際のクリック、架空データのみ.

Skipped without PySide6. File dialogs are replaced by recorders, so a test never waits on a dialog.
"""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import csv
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QCoreApplication, QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt import journal_conversion_dialog as jd
    from accounting_converter.application import journal_conversion as jc

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False

from tests.test_convert_journals import JDL_MAP, jdl_rows, jdl_text


def listing(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class JournalConversionDialogTest(unittest.TestCase):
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
        self.source = self.dir / "jdl.csv"
        self.source.write_bytes(jdl_text(jdl_rows()))
        self.accounts = self.dir / "accounts.txt"
        self.accounts.write_text("現金\n消耗品費\n会議費\n売上高\n", encoding="utf-8")
        self.dialog = jd.JournalConversionDialog()
        self.addCleanup(self.dialog.deleteLater)
        self.dialog.show()
        QApplication.processEvents()
        self.opens: list[Path | None] = []
        self.saves: list[Path | None] = []
        self.dialog.ask_open = lambda caption, file_filter: self.opens.pop(0)
        self.dialog.ask_save = lambda caption, file_filter, suffix: self.saves.pop(0)

    def click(self, widget) -> None:
        self.assertTrue(widget.isVisible(), widget.text())
        self.assertTrue(widget.isEnabled(), widget.text())
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
        QApplication.processEvents()

    def select(self, combo, data) -> None:
        combo.setCurrentIndex(combo.findData(data))
        QApplication.processEvents()

    def choose_files(self) -> None:
        self.opens = [self.source, self.accounts]
        self.click(self.dialog.source_button)
        self.click(self.dialog.accounts_button)

    def fill(self, sheet: Path, mapping: dict[str, str]) -> Path:
        rows = list(csv.reader(io.StringIO(sheet.read_text(encoding="utf-8-sig"))))
        for row in rows[1:]:
            row[9] = mapping.get(row[0], "")
        filled = self.dir / "filled.csv"
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(rows)
        filled.write_text("﻿" + buffer.getvalue(), encoding="utf-8")
        return filled

    def test_buttons_wait_for_required_choices(self) -> None:
        d = self.dialog
        self.assertFalse(d.sheet_button.isEnabled())
        self.assertFalse(d.convert_button.isEnabled())
        self.select(d.source_combo, "jdl")
        self.choose_files()
        self.assertFalse(d.sheet_button.isEnabled())  # JDL の控除方式が未選択
        self.assertIn("JDL の控除方式", d.hint.text())
        self.select(d.jdl_method_combo, "一括比例配分")
        self.assertTrue(d.sheet_button.isEnabled())
        self.select(d.target_combo, "mf")
        self.assertFalse(d.convert_button.isEnabled())  # MF の端数処理が未選択
        self.select(d.mf_rounding_combo, "切り捨て")
        self.assertTrue(d.convert_button.isEnabled())

    def test_jdl_to_freee_sheet_then_convert(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "freee")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        before = listing(self.dir)
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        self.assertEqual("success", d.message.level)
        self.assertEqual(set(before) | {"sheet.csv"}, set(listing(self.dir)))
        self.assertEqual(before["jdl.csv"], self.source.read_bytes())  # source untouched

        # 未記入のシートでは止まり、ファイルを作らない
        self.opens = [sheet]
        self.click(d.convert_button)
        self.assertEqual("warning", d.message.level)
        self.assertIn("まだ決まっていません", d.report.toPlainText())
        self.assertFalse(d.last_result.complete)

        filled = self.fill(sheet, {**JDL_MAP, "7312 会議費": "消耗品費"})  # 会議費は消耗品費にまとめる
        out = self.dir / "freee.csv"
        self.opens, self.saves = [filled], [out]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertIn("税額自動計算なし", d.message.text())
        self.assertIn("手で入力せずに済んだ仕訳", d.message.text())
        self.assertIn("今ある科目を選んで、新しく登録せずに済んだ科目: 1件", d.report.toPlainText())
        # 保存後のお知らせは短く（保存した・次にやること・済んだ件数・くわしくは下）。くわしい取込設定は結果の欄へ
        self.assertLessEqual(len(d.message.text().split("<br>")), 4)
        self.assertIn("次は freee で", d.message.text())
        self.assertIn("口座で管理する科目", d.report.toPlainText())
        self.assertTrue(d.open_folder_button.isVisible())
        self.assertTrue(out.read_text(encoding="utf-8").startswith("[表題行]"))

    def test_freee_to_simplified_jdl_company_shows_the_business_category(self) -> None:
        """簡易課税の会社: 控除方式は聞かず、課税売上を売N種で書いたことを保存のお知らせに出す."""
        evidence = Path(__file__).parent / "evidence" / "freee_to_jdl_t2"
        d = self.dialog
        self.select(d.source_combo, "freee")
        self.select(d.target_combo, "jdl")
        self.select(d.jdl_rounding_combo, "切捨て")
        self.select(d.jdl_company_combo, "税込経理・簡易課税")
        self.select(d.jdl_category_combo, "第一種")
        self.opens = [evidence / "freee_source_synthetic.csv", evidence / "jdl_accounts_0002_min.txt"]
        self.click(d.source_button)
        self.click(d.accounts_button)
        self.assertTrue(d.convert_button.isEnabled(), d.hint.text())
        out = self.dir / "jdl_simplified.csv"
        self.opens, self.saves = [evidence / "freee_to_jdl_sheet_0002.csv"], [out]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertIn("売一種", d.message.text())
        self.assertIn(",売一種,10%,,", out.read_bytes().decode("cp932"))

    def test_individual_jdl_company_asks_to_confirm_the_allocation(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "freee")
        self.select(d.target_combo, "jdl")
        self.select(d.jdl_rounding_combo, "切捨て")
        self.select(d.jdl_company_combo, "税抜経理・原則課税")
        self.assertFalse(d.jdl_individual_box.isEnabled())
        self.select(d.jdl_method_combo, "個別対応方式")
        self.assertTrue(d.jdl_individual_box.isEnabled())
        self.assertIn("JDL の用途区分の確認", d.missing(for_convert=True))
        d.jdl_individual_box.setChecked(True)
        self.assertNotIn("JDL の用途区分の確認", d.missing(for_convert=True))

    def test_freee_to_jdl_with_the_real_evidence_files(self) -> None:
        """2026-12-06 JDL 0002 で一致した入力から、画面でも同じバイト列の JDL 取込用CSVを作る."""
        evidence = Path(__file__).parent / "evidence" / "freee_to_jdl_t2"
        d = self.dialog
        self.select(d.source_combo, "freee")
        self.select(d.target_combo, "jdl")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.opens = [evidence / "freee_source_synthetic.csv", evidence / "jdl_accounts_0002_min.txt"]
        self.click(d.source_button)
        self.click(d.accounts_button)
        self.assertFalse(d.convert_button.isEnabled())  # JDL の端数処理が未選択
        self.assertIn("JDL の端数処理", d.hint.text())
        self.select(d.jdl_rounding_combo, "切捨て")
        # 最後の設定を選んだ時点で中身を見る（ファイルを選び直さなくてよい）
        self.assertFalse(d.jdl_category_combo.isEnabled())  # 事業区分は簡易課税の会社だけ
        self.select(d.jdl_company_combo, "税抜経理・簡易課税")
        self.assertTrue(d.jdl_category_combo.isEnabled())
        self.assertFalse(d.jdl_method_combo.isEnabled())  # 簡易課税には控除方式がない
        self.assertFalse(d.convert_button.isEnabled())  # 主たる事業区分が未選択
        self.assertIn("JDL の主たる事業区分", d.hint.text())
        self.assertNotIn("JDL の控除方式", d.hint.text().split("\n")[0])
        self.select(d.jdl_company_combo, "税抜経理・原則課税")
        self.assertEqual("info", d.message.level, d.message.text())  # 前の止まった知らせは残さない
        self.assertIn("変換できる見込み", d.report.toPlainText())
        self.assertTrue(d.decide_button.isEnabled())
        out = self.dir / "jdl_import.csv"
        self.opens, self.saves = [evidence / "freee_to_jdl_sheet_0002.csv"], [out]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertEqual((evidence / "freee_to_jdl_import_0002.csv").read_bytes(), out.read_bytes())
        # 取込前チェック表: JDL のファイルを保存したあとだけ。押すと同じフォルダに作って開く（上書きしない）
        self.assertTrue(d.check_sheet_button.isVisible())
        from unittest import mock

        with mock.patch("accounting_converter.ui_qt.journal_conversion_dialog.QDesktopServices.openUrl") as opened:
            self.click(d.check_sheet_button)
        made = self.dir / "JDLと見比べる確認表_jdl_import.html"
        self.assertTrue(made.exists(), d.message.text())
        opened.assert_called_once()
        self.assertIn("freee → JDL", made.read_text(encoding="utf-8"))
        # 保存のあとで変換先を変えたら、前の変換先の結果は消す。同じソフト同士は選んだ時点で知らせる
        self.select(d.target_combo, "freee")
        self.assertIn("同じソフト", d.message.text())
        self.assertNotIn("保存のくわしい内容", d.report.toPlainText())
        self.assertFalse(d.open_folder_button.isVisible())
        self.assertFalse(d.check_sheet_button.isVisible())
        self.assertFalse(d.decide_button.isEnabled())

    def test_freee_reference_number_box_only_for_freee(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.assertFalse(d.drop_reference_box.isEnabled())
        self.select(d.source_combo, "freee")
        self.select(d.target_combo, "jdl")
        self.assertTrue(d.drop_reference_box.isEnabled())
        self.opens = [Path(__file__).parent / "evidence" / "freee_taxincl_source_t1" / "freee_taxincl_970_masked.csv",
                      self.accounts]
        self.click(d.source_button)
        self.click(d.accounts_button)
        self.assertFalse(d.request().drop_freee_reference)
        d.drop_reference_box.setChecked(True)
        self.assertTrue(d.request().drop_freee_reference)

    def test_decide_on_screen_then_convert_without_excel(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "freee")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        before = listing(self.dir)
        self.click(d.decide_button)
        self.assertEqual(before, listing(self.dir))  # 表を出すだけ。ファイルは作らない
        self.assertTrue(d.choices_table.isVisible())
        self.assertIn("AI は使いません", d.choices_note.text())
        labels = [d.choices_table.item(i, 0).text() for i in range(d.choices_table.rowCount())]
        for position, (combo, _keep) in enumerate(d.choice_widgets):  # プルダウンが上下の行に重ならない
            self.assertGreaterEqual(d.choices_table.rowHeight(position), combo.sizeHint().height())
            self.assertGreaterEqual(d.choices_table.columnWidth(3), combo.minimumWidth())  # 列が狭くて文字が切れない
            widest = max(combo.fontMetrics().horizontalAdvance(combo.itemText(i)) for i in range(combo.count()))
            self.assertGreater(combo.minimumWidth(), widest)
        before_left = d.undecided_count()
        if before_left:
            combo = next(c for c, _k in d.choice_widgets if not c.currentData())
            combo.setCurrentIndex(combo.count() - 1)
            self.assertEqual(before_left - 1, d.undecided_count())  # 選ぶたびに数え直す
            self.assertIn(f"{before_left - 1} 件" if before_left > 1 else "すべての科目が決まりました", d.message.text())
            combo.setCurrentIndex(0)  # 元に戻す（このあとの確認は未選択の状態から）
            self.assertEqual(before_left, d.undecided_count())
        self.assertIn("7311 消耗品費", labels)
        self.assertTrue(all(combo.currentData() == "" for combo, _keep in d.choice_widgets))  # 自動では選ばない
        taxes = [d.choices_table.item(i, 2).text() for i in range(d.choices_table.rowCount())]
        self.assertTrue(any("仕入 10% 内税" in text for text in taxes))
        combo_texts = [d.choice_widgets[0][0].itemText(i) for i in range(d.choice_widgets[0][0].count())]
        self.assertIn("（新しく作る）", combo_texts)  # freee は取込時に作れる

        # 会議費だけ選ばない → 止まる
        for label, (combo, _keep) in zip(labels, d.choice_widgets):
            if label != "7312 会議費":
                combo.setCurrentIndex(combo.findData(JDL_MAP[label]))
        self.click(d.convert_choices_button)
        self.assertEqual("warning", d.message.level)
        self.assertFalse(d.last_result.complete)

        combo = d.choice_widgets[labels.index("7312 会議費")][0]
        combo.setCurrentIndex(combo.findData("会議費"))
        # 表で選んだ科目は、変換チェックでも「決まった」と数える（ファイルは作らない）
        before = listing(self.dir)
        self.click(d.check_button)
        self.assertEqual(before, listing(self.dir))
        self.assertIn("決める必要がある科目は0件", d.message.text())
        self.assertIn("画面の表で変換先を選んだ科目", d.report.toPlainText())
        out = self.dir / "freee_screen.csv"
        self.saves = [out]
        self.click(d.convert_choices_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertTrue(out.exists())

        # 入力が変わったら表は消える（古い表で変換しない）
        self.select(d.target_combo, "mf")
        self.assertFalse(d.choices_table.isVisible())
        self.assertFalse(d.convert_choices_button.isEnabled())

    def test_mouse_wheel_never_changes_a_choice(self) -> None:
        """ページをホイールで動かしているとき、ポインタの下の科目が勝手に変わらない（2026-12-06 Windows で発生）."""
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent

        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "freee")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        self.click(d.decide_button)
        combos = [combo for combo, _keep in d.choice_widgets] + [d.source_combo, d.target_combo]
        for combo in combos:
            combo.setCurrentIndex(1)
            for delta in (-120, 120):
                event = QWheelEvent(QPointF(5, 5), QPointF(combo.mapToGlobal(QPoint(5, 5))), QPoint(0, 0),
                                    QPoint(0, delta), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                    Qt.ScrollPhase.NoScrollPhase, False)
                QApplication.sendEvent(combo, event)
                self.assertFalse(event.isAccepted(), combo.accessibleName())  # ページのスクロールに回す
            self.assertEqual(1, combo.currentIndex(), combo.accessibleName())

    def test_ready_only_save_then_the_rest(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "freee")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        partial_map = {k: v for k, v in JDL_MAP.items() if k != "7312 会議費"}
        self.opens = [self.fill(sheet, partial_map)]
        self.click(d.convert_button)
        self.assertEqual("warning", d.message.level)
        self.assertIn("2件変換できます・1件は確認が必要です", d.message.text())
        out = self.dir / "freee.csv"
        self.saves = [out]
        self.click(d.partial_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertTrue(out.exists())
        self.assertTrue(jc.stopped_list_path(out).exists())
        self.assertFalse(d.partial_button.isEnabled())

        self.opens = [jc.output_ids_path(out)]
        self.click(d.already_button)
        rest = self.dir / "rest.csv"
        self.opens, self.saves = [self.fill(sheet, JDL_MAP)], [rest]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertIn("前回出力済みの2件は除きました", d.report.toPlainText())
        self.assertEqual(1, d.last_result.total)

    def test_client_memory_carries_over_and_lists_new_accounts(self) -> None:
        from accounting_converter.application import client_memory as cm

        memory = cm.ClientMemory(self.dir / "記憶")
        d = self.dialog
        d.memory = memory
        # 1か月目: 会議費の仕訳はまだない
        self.source.write_bytes(jdl_text(jdl_rows()[:2]))
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "freee")
        self.select(d.jdl_method_combo, "一括比例配分")
        d.client_combo.setEditText("架空商事")
        self.choose_files()
        sheet = self.dir / "sheet1.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        self.opens, self.saves = [self.fill(sheet, JDL_MAP)], [self.dir / "out1.csv"]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertIn("顧問先「架空商事」の科目対応を覚えました", d.report.toPlainText())
        self.assertEqual(("架空商事",), memory.clients())

        # 2か月目: 別の画面で、顧問先名を選ぶだけで引き継ぐ。新しく出た「会議費」だけが残る
        d2 = jd.JournalConversionDialog()
        self.addCleanup(d2.deleteLater)
        d2.memory = memory
        d2.ask_open = lambda caption, file_filter: self.opens.pop(0)
        d2.ask_save = lambda caption, file_filter, suffix: self.saves.pop(0)
        d2.show()
        self.source.write_bytes(jdl_text(jdl_rows()))
        self.select(d2.source_combo, "jdl")
        self.select(d2.target_combo, "freee")
        self.select(d2.jdl_method_combo, "一括比例配分")
        d2.client_combo.setEditText("架空商事")
        self.opens = [self.source, self.accounts]
        self.click(d2.source_button)
        self.click(d2.accounts_button)
        sheet2 = self.dir / "sheet2.csv"
        self.saves = [sheet2]
        self.click(d2.sheet_button)
        self.assertEqual("success", d2.message.level, d2.message.text())
        self.assertIn("今月新しく出た科目 1 件: 7312 会議費", d2.message.text())
        self.assertEqual(cm.undecided_accounts(sheet2.read_text(encoding="utf-8-sig")).names, ("7312 会議費",))

    def test_without_a_client_name_nothing_is_remembered(self) -> None:
        from accounting_converter.application import client_memory as cm

        memory = cm.ClientMemory(self.dir / "記憶")
        d = self.dialog
        d.memory = memory
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "freee")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        self.opens, self.saves = [self.fill(sheet, JDL_MAP)], [self.dir / "out.csv"]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertNotIn("覚えました", d.message.text())
        self.assertFalse((self.dir / "記憶").exists())

    def test_long_description_fix_only_when_ticked(self) -> None:
        d = self.dialog
        rows = jdl_rows()
        rows[1][23] = "長" * 250
        self.source.write_bytes(jdl_text(rows))
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "mf")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.select(d.mf_rounding_combo, "切り捨て")
        self.choose_files()
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        filled = self.fill(sheet, JDL_MAP)
        self.opens = [filled]
        self.click(d.convert_button)
        self.assertEqual("warning", d.message.level)
        d.fix_boxes["truncate"].setChecked(True)
        out = self.dir / "mf.csv"
        self.opens, self.saves = [filled], [out]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertTrue(jc.changes_path(out).exists())

    def test_stopped_by_description_form_offers_a_one_click_fix(self) -> None:
        d = self.dialog
        rows = jdl_rows()
        rows[1][23] = "長" * 250
        self.source.write_bytes(jdl_text(rows))
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "mf")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.select(d.mf_rounding_combo, "切り捨て")
        self.choose_files()
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        before = listing(self.dir)
        self.opens = [self.fill(sheet, JDL_MAP)]
        self.click(d.convert_button)
        self.assertEqual("warning", d.message.level)
        self.assertIn("摘要の形式", d.message.text())
        self.assertTrue(d.fix_retry_button.isVisible())
        self.assertIn("1件が変換できるようになります", d.fix_retry_button.text())
        self.assertFalse(d.fix_boxes["truncate"].isChecked())     # まだ何も直していない
        self.assertEqual(set(before) | {"filled.csv"}, set(listing(self.dir)))
        out = self.dir / "mf_fixed.csv"
        self.saves = [out]
        self.click(d.fix_retry_button)
        self.assertTrue(d.fix_boxes["truncate"].isChecked())
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertTrue(jc.changes_path(out).exists())               # 元の摘要は横に残る
        self.assertIn("摘要を直した仕訳 1 件", d.message.text())
        self.assertIn("・仕訳 ", d.report.toPlainText())
        self.assertFalse(d.fix_retry_button.isVisible())

    def test_quick_check_needs_no_account_list_and_writes_nothing(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "freee")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.assertFalse(d.check_button.isEnabled())
        before = listing(self.dir)
        self.opens = [self.source]
        self.click(d.source_button)
        # ファイルを選んだだけで中身を見る（ボタンを押さなくてよい）。次の手順も示す
        self.assertIn("変換できる見込み", d.report.toPlainText())
        self.assertIn(jd.STEP1_LABEL, d.message.text())
        self.assertEqual(before, listing(self.dir))
        self.assertEqual("③ freeeに取り込むファイルを作る", d.convert_choices_button.text())
        self.select(d.target_combo, "jdl")
        self.assertEqual("③ JDLに取り込むファイルを作る", d.convert_choices_button.text())
        self.select(d.target_combo, "freee")
        self.click(d.check_button)
        self.assertEqual("info", d.message.level, d.message.text())
        self.assertIn("何も保存していません", d.message.text())
        self.assertIn("変換できる見込み", d.report.toPlainText())
        self.assertEqual(before, listing(self.dir))

    def test_sample_runs_to_the_end_with_one_call(self) -> None:
        d = self.dialog
        sample = self.dir / "sample"
        sample.mkdir()
        d.sample_folder = lambda: sample
        before = listing(self.dir)
        d.run_sample()
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertIn("5件変換できます", d.message.text())
        self.assertIn("架空データ", d.report.toPlainText())
        self.assertEqual("jdl", d.source)
        self.assertTrue(d.check_button.isEnabled())
        self.assertEqual(before, {k: v for k, v in listing(self.dir).items() if not k.startswith("sample")})
        self.assertTrue(any(name.endswith("freee取込用.csv") for name in listing(sample)))

    def test_mf_tax_change_is_reported_and_nothing_written(self) -> None:
        d = self.dialog
        rows = jdl_rows()
        rows[0][11], rows[0][12] = "1099", "100"  # 元の税額 100（MF は 99 と計算する）
        self.source.write_bytes(jdl_text(rows))
        self.select(d.source_combo, "jdl")
        self.select(d.target_combo, "mf")
        self.select(d.jdl_method_combo, "全額控除")
        self.select(d.mf_rounding_combo, "切り捨て")
        self.choose_files()
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        filled = self.fill(sheet, JDL_MAP)
        before = listing(self.dir)
        self.opens = [filled]
        self.click(d.convert_button)
        self.assertEqual("warning", d.message.level)
        self.assertIn("元100円→MF99円", d.report.toPlainText())
        self.assertEqual(before, listing(self.dir))

    def test_previous_sheet_is_carried_over_for_the_same_client(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        first = self.dir / "first.csv"
        self.saves = [first]
        self.click(d.sheet_button)
        self.assertIn("確認が要る 4 科目", d.message.text())
        filled = self.fill(first, JDL_MAP)
        # 翌月: 同じ顧問先。前回の確定シートを選ぶと、確定済みの科目は引き継がれ、確認が要るのは 0 科目
        self.opens = [filled]
        self.click(d.previous_button)
        second = self.dir / "second.csv"
        self.saves = [second]
        self.click(d.sheet_button)
        self.assertIn("前回から引き継ぎ 4 科目、確認が要る 0 科目", d.message.text())

    def test_new_freee_accounts_are_listed(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        rows = list(csv.reader(io.StringIO(sheet.read_text(encoding="utf-8-sig"))))
        for row in rows[1:]:
            row[9] = JDL_MAP[row[0]] if row[0] != "7312 会議費" else "顧問先独自の会議費"
            row[11] = "はい" if row[0] == "7312 会議費" else ""
        filled = self.dir / "filled.csv"
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(rows)
        filled.write_text("\ufeff" + buffer.getvalue(), encoding="utf-8")
        self.opens, self.saves = [filled], [self.dir / "freee.csv"]
        self.click(d.convert_button)
        self.assertEqual(("顧問先独自の会議費",), d.last_result.new_accounts)
        self.assertIn("freee の科目一覧にない科目（1）: 顧問先独自の会議費", d.report.toPlainText())

    def test_kept_source_name_goes_to_the_description(self) -> None:
        d = self.dialog
        self.select(d.source_combo, "jdl")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        sheet = self.dir / "sheet.csv"
        self.saves = [sheet]
        self.click(d.sheet_button)
        rows = list(csv.reader(io.StringIO(sheet.read_text(encoding="utf-8-sig"))))
        for row in rows[1:]:
            # 独自の会議費を既存の消耗品費にまとめ、元の科目名を摘要に残す
            row[9] = "消耗品費" if row[0] == "7312 会議費" else JDL_MAP[row[0]]
            row[12] = "はい" if row[0] == "7312 会議費" else ""
        filled = self.dir / "filled.csv"
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(rows)
        filled.write_text("\ufeff" + buffer.getvalue(), encoding="utf-8")
        out = self.dir / "freee.csv"
        self.opens, self.saves = [filled], [out]
        self.click(d.convert_button)
        self.assertEqual("success", d.message.level, d.message.text())
        self.assertIn("【7312 会議費】架空 複合2", out.read_text(encoding="utf-8"))

        # 翌月: 前回のシートを引き継ぐと「残す」の指定も引き継がれる
        self.opens = [filled]
        self.click(d.previous_button)
        second = self.dir / "second.csv"
        self.saves = [second]
        self.click(d.sheet_button)
        kept = [row for row in csv.reader(io.StringIO(second.read_text(encoding="utf-8-sig"))) if row[0] == "7312 会議費"]
        self.assertEqual("はい", kept[0][12])

    def test_steps_have_one_numbering_and_names_are_suggested(self) -> None:
        d = self.dialog
        texts = [b.text() for b in (d.check_button, d.decide_button, d.convert_choices_button, d.partial_button,
                                    d.sheet_button, d.convert_button)]
        self.assertEqual(1, sum(t.startswith("②") for t in texts))
        self.assertEqual(1, sum(t.startswith("③") for t in texts))
        self.assertFalse(any(t.startswith(("①", "④")) for t in texts))
        for button in (d.decide_button, d.convert_choices_button, d.sheet_button, d.convert_button):
            self.assertGreaterEqual(button.width(), button.sizeHint().width(), button.text())  # 文字が切れない
        self.select(d.target_combo, "jdl")
        self.opens = [self.source]
        self.click(d.source_button)
        self.assertEqual(self.dir, d.start_folder())  # 元のファイルのフォルダから開く
        self.assertEqual("jdl_JDL取込用.csv", d.suggested_name("JDL 取込用CSVを保存", ".csv"))
        self.assertEqual("jdl_JDL取込用_変換できる分.csv",
                         d.suggested_name("JDL 取込用CSV（変換できる分だけ）を保存", ".csv"))
        self.assertEqual("jdl_科目対応シート.csv", d.suggested_name("科目対応の確認シートを保存", ".csv"))
        (self.dir / "jdl_JDL取込用.csv").write_text("", encoding="utf-8")  # 1回目に保存した名前は出さない
        self.assertEqual("jdl_JDL取込用_2.csv", d.suggested_name("JDL 取込用CSVを保存", ".csv"))

    def test_check_message_never_says_zero_if_decided(self) -> None:
        from accounting_converter.application import conversion_check as cc

        def result(total, ready_if, ready_now, decide):
            return cc.CheckResult("JDL", total, ready_if, ready_now, 3, 1, tuple(f"科目{i}" for i in range(decide)), ())

        self.assertNotIn("0件を変換", jd.check_message(result(3, 0, 0, 2)))
        self.assertIn("今のままでは変換できる仕訳がありません", jd.check_message(result(3, 0, 0, 2)))
        self.assertIn("科目の対応を決めると3件", jd.check_message(result(3, 3, 1, 2)))
        self.assertIn("今のままで変換できるのは1件", jd.check_message(result(3, 3, 1, 2)))
        self.assertIn("3件を変換できる見込み", jd.check_message(result(3, 3, 3, 0)))

    def test_unreadable_source_shows_error(self) -> None:
        d = self.dialog
        self.source.write_bytes(b"not a journal\r\n")
        self.select(d.source_combo, "jdl")
        self.select(d.jdl_method_combo, "一括比例配分")
        self.choose_files()
        self.saves = [self.dir / "sheet.csv"]
        self.click(d.sheet_button)
        self.assertEqual("error", d.message.level)
        self.assertIn("ファイルは作っていません", d.message.text())
        self.assertFalse((self.dir / "sheet.csv").exists())


if __name__ == "__main__":
    unittest.main()
