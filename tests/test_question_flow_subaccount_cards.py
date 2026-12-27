"""12/19 パイロット: 補助科目・摘要を質問カードで答える（古い確認画面へ送らない）.

本物のコントローラと、架空の MF 仕訳・エビデンス用 JDL 会社 0009 の科目一覧（架空の補助を足したもの）で通す。
- MF の補助「架空銀行」（普通預金）→ JDL の補助に合わせる
- MF で補助なしの普通預金 → JDL の普通預金に補助があるので、どれか1つを選ぶ
- MF の補助「架空カード」（未払金）→ JDL の未払金に補助がないので「補助なしで、親科目だけで入れる」
- 長すぎる摘要 → 案を確かめて直す
どれも古い確認画面（OTHER_SCREEN）を出さず、答えるたびに保存される（×で閉じても残る）。
"""

from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import csv
import io
import unittest
from unittest import mock

from tests import test_ui_flow_month_status as base

PYSIDE6 = base.PYSIDE6
if PYSIDE6:
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from accounting_converter.ui import question_flow as qf

LONG = "架空の摘要です。これはとても長い摘要で、JDLの摘要欄には入りきらない長さの文です。"
ROWS = [
    ["15", "2027/02/27", "普通預金", "架空銀行", "", "", "対象外", "", "3000", "売掛金", "", "", "", "対象外", "",
     "3000", "架空 入金", "", ""],
    ["16", "2027/02/27", "事務用品費", "", "", "", "課税仕入 10%", "", "1100", "未払金", "架空カード", "", "", "対象外",
     "", "1100", "架空 文具 カード", "", ""],
    ["17", "2027/02/28", "事務用品費", "", "", "", "課税仕入 10%", "", "2200", "現金", "", "", "", "対象外", "",
     "2200", LONG, "", ""],
]


def _kamoku_pages() -> tuple[str, ...]:
    """0009 の科目一覧に、普通預金（1311）の架空の補助を2つ足す（JDL の科目印刷の形: 親科目の行は「1311-」）."""
    pages = base._pages((base.FIXTURES / "jdl_0009_kamoku_list.txt").read_text("utf-8"))
    out = []
    for page in pages:
        lines = []
        for line in page.splitlines():
            if line.startswith("1311  普通預金"):
                lines += [line.replace("1311  ", "1311-  ", 1),
                          "             -0001 架空銀行                借",
                          "             -0002 架空信金                借"]
            else:
                lines.append(line)
        out.append("\n".join(lines))
    return tuple(out)


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class SubaccountCardFlowTest(base.RealFlowMonthStatusTest):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(base.pdfmod.PypdfTextExtractor, "extract_pages",
                                  lambda _self, _path: _kamoku_pages())
        patch.start()
        self.addCleanup(patch.stop)
        data = (base.FIXTURES / "mf_journal_fictitious.csv").read_bytes().decode("cp932")
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL).writerows(ROWS)
        self.csv.write_bytes((data.rstrip("\n") + "\n" + buffer.getvalue()).encode("cp932"))
        self.seen: list = []
        self.guides: list = []

    def _answer_cards(self, d):
        self.flow = d
        d.ask_guide_path = lambda: self.work / f"手順書{len(self.guides) + 1}.txt"
        for _step in range(60):
            QApplication.processEvents()
            if d.progress.text() == "点検の結果":
                d._stops_ok()
                continue
            remaining = d._remaining()
            if not remaining:
                break
            question = remaining[0]
            self.seen.append(question)
            if question.kind == qf.NEW_ACCOUNT:
                want = next(v for k, v in base.TARGET.items() if k in question.title)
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
            elif question.kind == qf.SUBACCOUNT:
                if question.source_value == "架空カード" and not self.guides:
                    d._register_guide(question)          # 手順書を作ってみる（最初の補助の警告に「はい」）
                    self.guides.append(sorted(self.work.glob("手順書*.txt")))
                    self.assertIn(d._id(question), d.skipped)     # 手順書を作った問いは「あとで」に回る
                    d.skipped.discard(d._id(question))           # この試験では、JDL に足さずに補助なしで答える
                    d.next_step()
                    continue
                pick = qf.PARENT_ONLY if question.source_value == "架空カード" else (
                    "架空銀行" if question.source_value == "架空銀行" else "架空信金")
                radio = next(r for r, t in d.choice_buttons if t == pick)
                radio.setChecked(True)
                d.answer_button.click()
            elif question.kind == qf.DESCRIPTION:
                self.suggestion = question.suggestion
                d.description_edit.setText("架空の長い摘要（短くした）")
                d.answer_button.click()
            else:
                d._skip(question)
        stops = d._stops()
        self.stop_kinds = {getattr(row, "kind", "") for row in getattr(stops, "rows", ())}
        self.make_enabled = getattr(d, "make_button", None) is not None and d.make_button.isEnabled()
        return 1

    def test_subaccounts_and_descriptions_are_answered_on_cards(self):
        self.scripts["QuestionFlowDialog"] = self._answer_cards
        window, company_id = self._run()
        kinds = [q.kind for q in self.seen]
        self.assertNotIn(qf.OTHER_SCREEN, kinds)
        subs = {q.source_value: q for q in self.seen if q.kind == qf.SUBACCOUNT}
        self.assertIn("架空銀行", subs)
        self.assertIn("架空カード", subs)
        self.assertTrue(any(q.default_sub for q in subs.values()), subs)
        card = subs["架空カード"]
        self.assertFalse(card.parent_has_subs)
        self.assertIn(qf.PARENT_ONLY, [c.target for c in card.choices])
        bank = subs["架空銀行"]
        self.assertNotIn(qf.PARENT_ONLY, [c.target for c in bank.choices])   # JDL の普通預金には補助がある
        self.assertIn(qf.DESCRIPTION, kinds)
        self.assertTrue(self.suggestion)
        # 手順書: 未払金（補助なし）に補助を足す手順と、最初の補助の警告
        guide = self.guides[0][0].read_text("utf-8-sig")
        self.assertIn("架空カード", guide)
        self.assertIn("3181", guide)
        # 補助・摘要で止まる仕訳は残らない（架空ファイルの「仕入の返品」1件だけが、確かめていない形で止まる）
        self.assertEqual(self.stop_kinds, {"UNVERIFIED_SHAPE"})
        self.assertTrue(self.make_enabled)
        # 答えた分は保存済み: もう一度作り直すと、補助・摘要の問いは出ない
        self.flow._reload()
        left = [q for q in self.flow.plan.questions if q.kind in (qf.SUBACCOUNT, qf.DESCRIPTION, qf.OTHER_SCREEN)]
        self.assertEqual(left, [])


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class HomeAfterRegistrationTest(base.RealFlowMonthStatusTest):
    """下見（12/18）: 登録して開き直したあと、いちばん大きいボタンが「新しい顧問先を登録する」のままだった."""

    def test_the_big_button_imports_this_month_for_the_only_client(self):
        from accounting_converter.ui_qt import main_window as mw

        self.scripts["QuestionFlowDialog"] = lambda _d: 0
        first, company_id = self._run()
        window = mw.AccountingConverterMainWindow()        # 開き直す（顧問先はまだ選んでいない）
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.home_task.shutdown)
        window.show()
        window.show_page(mw.hv.NAV_HOME)
        QApplication.processEvents()
        self.assertIsNone(window.controller.state.selected_company_setting_id)
        big = window.home_page.action_buttons[0]
        self.assertEqual(big.text(), "顧問先B（架空） の今月分を取り込む  →")
        with mock.patch.object(window, "start_monthly_import") as started:
            big.click()
            QApplication.processEvents()
        self.assertEqual(window.controller.state.selected_company_setting_id, company_id)
        started.assert_called_once()


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class TaxSettingMismatchTest(base.RealFlowMonthStatusTest):
    """12/19 パイロット: 「対象外仕入」で止まった。JDL は 税抜・原則・一括比例配分 なのに、アプリの JDL税設定が
    違っていた（と思われる）。最後のカードで「JDL税設定を確かめる」から直すと、そのまま作れる."""

    credit = "個別対応方式"

    def _tax_context(self, d):
        base._pick(d.taxable_status, "課税")
        base._pick(d.accounting_method, "税抜")
        base._pick(d.taxation_method, "原則課税")
        base._pick(d.credit_method, self.credit)
        base._pick(d.sales_rounding, "切り上げ")
        base._pick(d.purchase_rounding, "四捨五入")
        d.confirmed.setChecked(True)
        d._save()
        return d.result()

    def setUp(self):
        super().setUp()
        self.scripts["JdlTaxContextConfirmationDialog"] = self._tax_context
        row = ["15", "2027/02/27", "支払手数料", "", "", "", "対象外仕入", "", "1000", "現金", "", "", "", "対象外", "",
               "1000", "架空 印紙", "", ""]
        data = (base.FIXTURES / "mf_journal_fictitious.csv").read_bytes().decode("cp932")
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL).writerow(row)
        self.csv.write_bytes((data.rstrip("\n") + "\n" + buffer.getvalue()).encode("cp932"))
        self.seen, self.guides = [], []

    def test_wrong_setting_shows_what_to_do_and_fixing_it_lets_the_month_through(self):
        def script(d):
            SubaccountCardFlowTest._answer_cards(self, d)
            self.blocked = d.plan.blocked_tax
            texts = [label.text() for label in d.findChildren(QLabel)
                     if not label.isHidden()]
            self.card = "\n".join(texts)
            check = next(b for b in d.findChildren(QPushButton) if b.text() == "JDL税設定を確かめる" and not b.isHidden())
            self.credit = "一括比例配分方式"                      # JDL の会社設定のとおりに直す
            check.click()
            QApplication.processEvents()
            SubaccountCardFlowTest._answer_cards(self, d)
            self.after = d.plan.blocked_tax
            return 1

        self.scripts["QuestionFlowDialog"] = script
        self._run()
        self.assertIn("対象外仕入", self.blocked)
        self.assertIn("先生がやること", self.card)
        self.assertIn("JDL の会社設定", self.card)
        self.assertNotIn("対象外仕入", self.after)               # 一括比例配分では、対象外仕入は止まらない
        self.assertTrue(self.make_enabled)


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class ChangedMfFileTest(base.RealFlowMonthStatusTest):
    """PC での通し確認（2026-12-27）: 改行の形が混ざった MF のファイルで、カードを出さずに「準備ができました」へ進んでいた."""

    def test_a_file_changed_after_export_stops_on_home_with_the_reason(self):
        raw = (base.FIXTURES / "mf_journal_fictitious.csv").read_bytes().replace(b"\n", b"\r\n")
        extra = io.StringIO()
        csv.writer(extra, lineterminator="\n", quoting=csv.QUOTE_ALL).writerow(ROWS[0])
        self.csv.write_bytes(raw + extra.getvalue().encode("cp932"))
        self.scripts["QuestionFlowDialog"] = lambda _d: self.fail("質問カードは開かない")
        window, _company_id = self._run()
        from accounting_converter.ui_qt import main_window as mw

        self.assertEqual(window.nav.current, mw.hv.NAV_HOME)
        notice = window.home_page.notice.accessibleDescription()
        self.assertIn("MF から書き出したままの形ではありません", notice)
        self.assertIn("書き出し直し", notice)


for _name in [n for n in dir(base.RealFlowMonthStatusTest) if n.startswith("test_")]:
    setattr(SubaccountCardFlowTest, _name, None)        # 元の3つのテストはここでは動かさない
    setattr(HomeAfterRegistrationTest, _name, None)
    setattr(TaxSettingMismatchTest, _name, None)
    setattr(ChangedMfFileTest, _name, None)


if __name__ == "__main__":
    unittest.main()
