"""本物の流れで「今月の記録」が書かれ、ホームの顧問先一覧に出ること（全体レビューの条件 2026-12-11）.

架空の MF 仕訳（tests/fixtures/ui_flow/mf_journal_fictitious.csv）と、エビデンス用の JDL 会社 0009 の科目一覧
（架空の会社・製品の画面の文字だけ）で、新しい顧問先の登録 → 質問カード → 作る、を本物のコントローラで通す。
窓（QDialog.exec）だけを台本で動かす。判定・保存・出力は本物。

1. 質問を残して閉じる → QUESTIONS_LEFT
2. 作れない仕訳を外して作る → DONE_WITH_EXCLUDED
3. 外す仕訳がないファイルで作る（変換の保存） → DONE
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import _appdata_guard  # noqa: F401

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox

    from accounting_converter.infrastructure import jdl_account_pdf_draft as pdfmod
    from accounting_converter.ui import question_flow as qf
    from accounting_converter.ui_qt import main_window as mw
    PYSIDE6 = True
except ModuleNotFoundError:
    PYSIDE6 = False

FIXTURES = Path(__file__).parent / "fixtures" / "ui_flow"
TARGET = {"ネット広告費": "広告宣伝費", "サブスク利用料": "通信費"}


def _pages(text: str) -> tuple[str, ...]:
    """科目一覧の文字を、PDF から読んだページの形にする（tests の外では使わない）."""
    out = []
    for part in text.split("科 目 一 覧")[1:]:
        lines = ("科 目 一 覧" + part).splitlines()
        number = re.match(r"科 目 一 覧 (\d+)", lines[0])
        lines[0:1] = ["科 目 一 覧", number.group(1)]
        fixed = []
        for line in lines:
            m = re.match(r"^(\d{3,4}) (\S+) ([借貸]) (\S+) ([○×])(.*)$", line)
            if m:
                line = f"{m[1]}  {m[2]}  {m[3]}{m[4]} {m[5]}{m[6]}"
            fixed.append(line)
        out.append("\n".join(fixed))
    return tuple(out)


def _pick(combo, text: str) -> None:
    index = combo.findText(text)
    assert index >= 0, text
    combo.setCurrentIndex(index)


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class RealFlowMonthStatusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patches = [
            mock.patch.dict(os.environ, {
                "LOCALAPPDATA": str(self.tmp / "local"), "APPDATA": str(self.tmp / "roam"),
                "ACCOUNTING_CONVERTER_SETTINGS_FILE": str(self.tmp / "ui.ini")}),
            mock.patch.object(pdfmod.PypdfTextExtractor, "extract_pages",
                              lambda _self, _path: _pages((FIXTURES / "jdl_0009_kamoku_list.txt").read_text("utf-8"))),
            mock.patch.object(QDialog, "exec", lambda dialog: self._exec(dialog)),
            mock.patch.object(QFileDialog, "getOpenFileName", staticmethod(self._open)),
            mock.patch.object(QFileDialog, "getSaveFileName",
                              staticmethod(lambda *a, **k: (str(self.work / "顧問先B_JDL取込用.csv"), ""))),
            mock.patch.object(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)),
            mock.patch.object(QMessageBox, "warning", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)),
            mock.patch.object(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.csv = self.work / "顧問先B_2027年2月_仕訳帳.csv"
        shutil.copyfile(FIXTURES / "mf_journal_fictitious.csv", self.csv)
        self.pdf = self.work / "科目一覧.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake")
        self.scripts = {
            "CompanyAddDialog": self._add_company,
            "JdlTaxContextConfirmationDialog": self._tax_context,
            "MonthStopsDialog": lambda _d: 1,
        }

    # ------------------------------------------------------------------ the scripted windows
    def _exec(self, dialog):
        dialog.show()
        QApplication.processEvents()
        script = self.scripts.get(type(dialog).__name__)
        return 0 if script is None else script(dialog)

    def _open(self, *args, **_kwargs):
        title = args[1] if len(args) > 1 else ""
        return (str(self.pdf), "") if "PDF" in title else (str(self.csv), "")

    @staticmethod
    def _add_company(d):
        d.name_edit.setText("顧問先B（架空）")
        d._next()
        _pick(d.source_combo, "Money Forward")
        d._next()
        d._choose_context()
        d._next()
        d._save()
        return d.result()

    @staticmethod
    def _tax_context(d):
        _pick(d.taxable_status, "課税")
        _pick(d.accounting_method, "税抜")
        _pick(d.taxation_method, "原則課税")
        _pick(d.credit_method, "一括比例配分方式")
        _pick(d.sales_rounding, "切り上げ")
        _pick(d.purchase_rounding, "四捨五入")
        d.confirmed.setChecked(True)
        d._save()
        return d.result()

    def _answer_all(self, d):
        self.flow = d
        for _step in range(40):
            QApplication.processEvents()
            if d.progress.text() == "点検の結果":
                d._stops_ok()
                continue
            remaining = d._remaining()
            if not remaining:
                break
            question = remaining[0]
            if question.kind == qf.NEW_ACCOUNT:
                want = next(v for k, v in TARGET.items() if k in question.title)
                hit = [radio for radio, target in d.choice_buttons if want in target]
                if hit:
                    hit[0].setChecked(True)
                else:
                    d.other_combo.setCurrentIndex(
                        next(i for i in range(d.other_combo.count()) if want in d.other_combo.itemText(i)))
                d.answer_button.click()
            elif question.kind in (qf.SAME_NAME, qf.TAX_VERIFIED):
                d.list_button.click()
            elif question.kind == qf.TAX:
                d._answer_tax(question)
            else:
                d._skip(question)
        if getattr(d, "make_button", None) is not None and d.make_button.isEnabled():
            d.make_button.click()
            QApplication.processEvents()
        if d.made:     # 最後の画面から確認表を作れる（戻り先に確認表のボタンがなくても迷わない）
            from PySide6.QtGui import QDesktopServices

            with mock.patch.object(QDesktopServices, "openUrl") as opened:
                d.sheet_button.click()
            self.sheet_opened = opened.call_count
            self.close_text = d.footer.primary_button.text()
        return 1

    def _ready_only(self, d):
        for row in range(d.table.rowCount()):
            item = d.table.item(row, 0)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(Qt.CheckState.Checked)
        QApplication.processEvents()
        if d.ready_to_write():
            d.write(self.work / "顧問先B_JDL取込用.csv")
        return 1

    def _run(self):
        window = mw.AccountingConverterMainWindow()
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.home_task.shutdown)
        window.resize(1280, 820)
        window.show()
        QApplication.processEvents()
        window.show_page("new_client")          # 登録 → JDL の税の設定 → 今月のファイル → 質問カード
        QApplication.processEvents()
        company_id = window.controller.state.selected_company_setting_id
        self.assertTrue(company_id)
        return window, company_id

    def _shown(self, window, company_id) -> str:
        window.show_page(mw.hv.NAV_HOME)
        QApplication.processEvents()
        return dict(zip(window.home_page.client_buttons, window.home_page.client_rows))[company_id][3]

    # ------------------------------------------------------------------ the three moments
    def test_closing_with_questions_left_is_recorded_and_shown(self):
        self.scripts["QuestionFlowDialog"] = lambda _d: 0          # 1問も答えずに「ここでやめる」
        window, company_id = self._run()
        status = window.controller.read_month_status(company_id)
        self.assertEqual(status.state, "QUESTIONS_LEFT")
        self.assertGreater(status.questions_left, 0)
        self.assertIn("聞きたいことが", self._shown(window, company_id))

    def test_making_with_excluded_journals_is_recorded_and_shown(self):
        self.scripts["QuestionFlowDialog"] = self._answer_all
        self.scripts["MfReadyOnlyDialog"] = self._ready_only
        window, company_id = self._run()
        status = window.controller.read_month_status(company_id)
        self.assertEqual(status.state, "DONE_WITH_EXCLUDED")
        self.assertGreater(status.made, 0)
        self.assertGreater(status.excluded, 0)
        shown = self._shown(window, company_id)
        self.assertIn(f"{status.made}仕訳", shown)
        self.assertIn(f"手入力 {status.excluded}", shown)
        self.assertEqual(self.sheet_opened, 1)
        self.assertEqual(self.close_text, "閉じる（今月の取込へ）")
        page = window.home_page                                         # 手入力を忘れないように（全体レビュー）
        self.assertTrue(page.manual_notes[company_id].isVisible())
        self.assertIn(f"JDL の残高は {status.excluded} 件分足りません", page.manual_notes[company_id].text())
        self.assertTrue(page.manual_buttons[company_id].isVisible())
        with mock.patch.object(mw.QDesktopServices, "openUrl") as opened:
            page.manual_buttons[company_id].click()
        opened.assert_called_once()

    def test_saving_a_conversion_is_recorded_and_shown(self):
        # 外す仕訳がないファイル: まだ作れない形の仕訳（取引No 14: 貸方の仕入＝返品の形）を除いた架空のファイル
        lines = (FIXTURES / "mf_journal_fictitious.csv").read_bytes().split(b"\n")
        kept = [line for line in lines if not line.startswith(b'"14",')]
        self.assertEqual(len(kept), len(lines) - 1)
        self.csv.write_bytes(b"\n".join(kept))
        self.scripts["QuestionFlowDialog"] = self._answer_all
        window, company_id = self._run()
        status = window.controller.read_month_status(company_id)
        self.assertEqual(status.state, "DONE")
        self.assertEqual(status.excluded, 0)
        self.assertEqual(self.sheet_opened, 1)
        self.assertEqual(self.close_text, "閉じる（結果の画面へ）")
        self.assertTrue(list(self.work.glob("JDLと見比べる確認表_*.html")))
        self.assertIn(f"{status.made}仕訳", self._shown(window, company_id))


if __name__ == "__main__":
    unittest.main()
