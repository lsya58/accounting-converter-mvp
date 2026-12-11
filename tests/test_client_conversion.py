"""freee・弥生 Next → JDL を、登録した顧問先の質問カードで作る（すべて架空のデータ）."""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401

import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace as NS

from accounting_converter.adapters.output.jdl import (
    JdlAccountIdentity, JdlContextConfirmationState, JdlContextProvenance, JdlInputTaxCreditMethod,
    JdlSubaccountIdentity, JdlTargetContext, JdlTaxationMethod, JdlTaxRounding,
)
from accounting_converter.application import client_conversion as ccv
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
from accounting_converter.ui import question_flow as qf

try:
    from PySide6.QtWidgets import QApplication, QWidget
    PYSIDE6 = True
except ImportError:  # pragma: no cover
    PYSIDE6 = False

EVIDENCE = Path(__file__).parent / "evidence"
FREEE_T2 = EVIDENCE / "freee_to_jdl_t2" / "freee_source_synthetic.csv"


def context(**changes) -> JdlTargetContext:
    accounts = (("1111", "現金"), ("6121", "売上高"), ("8661", "事務用品費"), ("8621", "消耗品費"), ("7651", "消耗品費"),
                ("1131", "普通預金"))
    values = dict(
        product="JDL", version="35.5", accounts=frozenset(name for _, name in accounts),
        tax_processing_mode=JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED,
        account_master=tuple(JdlAccountIdentity(name, code, name[:4], name) for code, name in accounts),
        subaccounts=(JdlSubaccountIdentity("普通預金", "架空銀行", "0001", "0001", "架空銀行", True, "1131", "架空銀行"),),
        standard_taxation_confirmed=True, taxation_method=JdlTaxationMethod.STANDARD,
        input_tax_credit_method=JdlInputTaxCreditMethod.PROPORTIONAL,
        confirmation_state=JdlContextConfirmationState.CONFIRMED,
        provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
        sales_tax_rounding=JdlTaxRounding.FLOOR, purchase_tax_rounding=JdlTaxRounding.FLOOR,
    )
    values.update(changes)
    return JdlTargetContext(**values)


class SetupTest(unittest.TestCase):
    def test_reads_the_registered_client(self):
        setup = ccv.setup_from_context(context())
        self.assertEqual(setup.problems, ())
        self.assertEqual((setup.jdl_company, setup.jdl_tax_method, setup.jdl_rounding),
                         ("税抜経理・原則課税", "一括比例配分", "切捨て"))
        self.assertIn("1131-0001 架空銀行", setup.choosable)
        self.assertNotIn("1131 普通預金", setup.choosable)          # 補助のある科目は補助つきでだけ選べる
        self.assertEqual(setup.same_name_target("現金"), "1111 現金")
        self.assertIsNone(setup.same_name_target("消耗品費"))       # JDL に同じ名前が2つ（7651/8621）
        self.assertEqual(setup.row_limit, 16)

    def test_stops_with_a_reason_instead_of_guessing(self):
        cases = {
            "端数処理": dict(sales_tax_rounding=JdlTaxRounding.CEILING),
            "確かめられていません": dict(purchase_tax_rounding=JdlTaxRounding.UNCONFIRMED),
            "部門": dict(department_processing_enabled=True),
            "控除の方式": dict(input_tax_credit_method=JdlInputTaxCreditMethod.UNCONFIRMED),
            "課税方式": dict(standard_taxation_confirmed=False),
            "確かめ終わっていません": dict(confirmation_state=JdlContextConfirmationState.UNCONFIRMED),
        }
        for word, change in cases.items():
            with self.subTest(word):
                problems = ccv.setup_from_context(context(**change)).problems
                self.assertTrue(any(word in text for text in problems), problems)
        self.assertTrue(ccv.setup_from_context(None).problems)

    def test_old_individual_flag_is_used(self):
        setup = ccv.setup_from_context(context(input_tax_credit_method=JdlInputTaxCreditMethod.UNCONFIRMED,
                                               individual_credit_method_confirmed=True))
        self.assertEqual(setup.jdl_tax_method, "個別対応方式")
        self.assertTrue(setup.individual)


class RouteTest(unittest.TestCase):
    def test_file_must_match_the_registered_source(self):
        self.assertEqual(ccv.route("freee", "freee"), ("freee", ""))
        self.assertEqual(ccv.route("弥生会計 Next", "yayoi_next"), ("yayoi_next", ""))
        self.assertEqual(ccv.route("Money Forward", None), (None, ""))       # MF のファイル: 今までの流れ
        self.assertEqual(ccv.route("弥生", "yayoi_next"), (None, ""))        # 弥生デスクトップのインポート形式は今までの流れへ
        route, text = ccv.route("Money Forward", "freee")
        self.assertIsNone(route)
        self.assertEqual(text, "この顧問先は MF で登録しています。選んだファイルは freee のようです。ファイルを選び直してください。")
        self.assertIn("弥生会計 Next", ccv.route("freee", "yayoi_next")[1])
        self.assertIn("freee のファイルではない", ccv.route("freee", None)[1])
        route, text = ccv.route("弥生会計 Next", None)                       # Next で登録 × MF のファイル → 止まる
        self.assertIsNone(route)
        self.assertIn("弥生会計 Next で登録しています", text)


class QuestionsTest(unittest.TestCase):
    def test_options_are_asked_once_and_accounts_one_by_one(self):
        setup = ccv.setup_from_context(context(input_tax_credit_method=JdlInputTaxCreditMethod.INDIVIDUAL))
        rows = [ccv.AccountRow(0, "現金", "", 3, "", ()), ccv.AccountRow(1, "合成仕入", "", 2, "", (("8661 事務用品費", "名前が近い"),)),
                ccv.AccountRow(2, "普通預金", "架空銀行", 1, "", ())]
        facts = ccv.FileFacts(3, has_reference_numbers=True, has_descriptions=True)
        plan = qf.build_conversion_questions(rows, setup, source="freee", answers=ccv.ClientAnswers(), facts=facts)
        kinds = [q.kind for q in plan.questions]
        self.assertEqual(kinds, [qf.DESCRIPTION_OPTION, qf.DROP_MANAGEMENT_NO, qf.INDIVIDUAL_METHOD,
                                 qf.NEW_ACCOUNT, qf.NEW_ACCOUNT, qf.SAME_NAME])
        same = plan.questions[-1]
        self.assertEqual(same.rows, (("0", "現金", "1111 現金", 3),))
        remembered = ccv.ClientAnswers(carry_description=True, drop_reference=False, individual_confirmed=True)
        plan = qf.build_conversion_questions(rows, setup, source="freee", answers=remembered, facts=facts)
        self.assertNotIn(qf.DESCRIPTION_OPTION, [q.kind for q in plan.questions])   # 2か月目からは聞かない
        self.assertEqual(qf.option_lines("freee", remembered, facts),
                         (("摘要: 取引先・取引内容を入れる（前回どおり）", "carry_description"),
                          ("管理番号: 外さない（前回どおり）", "drop_reference")))

    def test_yayoi_next_asks_where_the_file_came_from(self):
        setup = ccv.setup_from_context(context())
        plan = qf.build_conversion_questions([], setup, source="yayoi_next", answers=ccv.ClientAnswers(),
                                             facts=ccv.FileFacts(1))
        self.assertEqual([q.kind for q in plan.questions], [qf.SOURCE_SOFTWARE])


class KeepNameTest(unittest.TestCase):
    def test_same_name_jdl_account_with_code_does_not_add_the_name_to_the_description(self):
        from accounting_converter.application import sheet_choices as sc

        sheet = "\ufeff" + ",".join(["h"] * 14) + "\r\n" + "雑収入,,1" + "," * 11 + "\r\n" + "架空費,,1" + "," * 11 + "\r\n"
        out = sc.apply_choices(sheet, {0: sc.Choice("9251 雑収入", keep_name=True), 1: sc.Choice("8681 支払手数料", keep_name=True)},
                               ("9251 雑収入", "8681 支払手数料"))
        rows = sc.read_rows(out)
        # 修正前は「9251 雑収入」と「雑収入」を違う名前と見て、1行目にも「はい」が付き、摘要に【雑収入】が足されていた
        self.assertEqual([row.keep_name for row in rows], [False, True])
        plain = sc.apply_choices(sheet, {0: sc.Choice("雑収入", keep_name=True)}, ("雑収入",))   # freee・MF（コードなし）も同じ
        self.assertFalse(sc.read_rows(plain)[0].keep_name)
        sub = sc.apply_choices(sheet, {0: sc.Choice("1311-0001 雑収入", keep_name=True)}, ("1311-0001 雑収入",))
        self.assertFalse(sc.read_rows(sub)[0].keep_name)


class ConversionTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_freee_file_to_jdl_with_answers(self):
        self.assertEqual(ccv.detect_source(FREEE_T2), "freee")
        setup = ccv.setup_from_context(context())
        request = ccv.request_for(setup, "freee", FREEE_T2, ccv.ClientAnswers())
        inspection = ccv.inspect(setup, request)
        self.assertEqual((inspection.total, inspection.makeable, inspection.stops), (3, 3, ()))
        sheet, carried = ccv.build_sheet(request, None)
        self.assertFalse(carried)
        from accounting_converter.application import sheet_choices as sc
        targets = {"合成現金": "1111 現金", "合成仕入": "8661 事務用品費", "合成売上": "6121 売上高"}
        rows = ccv.sheet_rows(sheet)
        sheet = sc.apply_choices(sheet, {row.index: sc.Choice(targets[row.source]) for row in rows}, setup.accounts)
        result = ccv.convert(setup, request, sheet)
        self.assertTrue(result.complete)
        expected = (EVIDENCE / "freee_to_jdl_t2" / "freee_to_jdl_import_0002.csv").read_bytes()
        self.assertEqual(result.output_text.encode("cp932"), expected)     # 今の変換の窓と同じバイト
        # 行数を超える仕訳は出力に入れず、作れない仕訳として「1件ずつ確かめて外す」へ（MF と同じ決まり。自動では外さない）
        first = ccv.over_row_limit(request, 0)[0]
        partial = ccv.convert(setup, request, sheet, (first,))
        self.assertFalse(partial.complete)
        self.assertEqual((partial.total, partial.ready), (3, 2))
        self.assertIn((first, (ccv.ROW_LIMIT_CODE,)), partial.blocked)
        plan = ccv.exclusion_plan(request, partial)
        self.assertEqual((len(plan.items), plan.limit, plan.allowed), (1, 1, True))
        item = plan.items[0]
        self.assertTrue(item.source_row and item.description)          # 手入力一覧に元の行と摘要
        from accounting_converter.application import journal_conversion as jc
        out = ccv.excluded_output_path(self.folder, "架空商事", date(2027, 2, 10), 1)
        self.assertIn("_一部_外した1件", out.name)
        with self.assertRaises(jc.JournalConversionError):
            ccv.write_excluded(out, partial, plan, [], client="架空商事", source_name="freee")   # 確かめていない
        self.assertFalse(out.exists())
        html = ccv.write_excluded(out, partial, plan, [first], client="架空商事", source_name="freee")
        self.assertIn("1 件分足りません", html.read_text(encoding="utf-8"))
        self.assertIn(item.description, jc.stopped_list_path(out).read_text(encoding="utf-8-sig"))
        self.assertEqual(len(out.read_bytes().decode("cp932").strip().splitlines()),
                         len(expected.decode("cp932").strip().splitlines()) - 1)

    def test_exclusion_rules_match_mf(self):
        from accounting_converter.application import journal_conversion as jc

        def plan(codes, total=30, ready=20):
            result = jc.ConversionResult(total, ready, "", None, blocked=tuple((f"j{i}", c) for i, c in enumerate(codes)))
            return ccv.ExclusionPlan(total, ready, tuple(
                ccv.StoppedItem(f"j{i}", "", "", "", "", "", "", "", (), all(x.startswith("SYSTEM_EVIDENCE:") for x in c))
                for i, c in enumerate(codes)), ccv.exclusion_limit(total))

        self.assertTrue(plan([("SYSTEM_EVIDENCE:X",)] * 3).allowed)              # 30件の1割 = 3件まで
        self.assertFalse(plan([("SYSTEM_EVIDENCE:X",)] * 4).allowed)             # 上限を超える
        self.assertIn("上限", plan([("SYSTEM_EVIDENCE:X",)] * 4).refusal())
        self.assertFalse(plan([("HUMAN:JDL_DESCRIPTION_TOO_LONG",)]).allowed)     # 直せば作れる止まりは外さない
        self.assertEqual(ccv.exclusion_limit(500), 10)

    def test_row_limit_moves_journals_to_the_stopped_list(self):
        from dataclasses import replace

        setup = replace(ccv.setup_from_context(context(voucher_row_limit=16)), row_limit=0)
        request = ccv.request_for(setup, "freee", FREEE_T2, ccv.ClientAnswers())
        inspection = ccv.inspect(setup, request)
        self.assertEqual(len(inspection.over_limit), 3)
        self.assertEqual(inspection.makeable, 0)
        self.assertIn("16行" if setup.row_limit == 16 else "0行", inspection.stops[-1].reason)

    def test_answers_are_remembered_per_client(self):
        store = ccv.ClientStore(self.folder)
        self.assertEqual(store.load_answers("架空商事", "freee"), ccv.ClientAnswers())
        store.save_answers("架空商事", "freee", ccv.ClientAnswers(carry_description=True))
        self.assertTrue(store.load_answers("架空商事", "freee").carry_description)
        self.assertIsNone(store.load_answers("架空商事", "yayoi_next").carry_description)


class YayoiNextTest(unittest.TestCase):
    def test_transitional_80_percent_still_stops(self):
        """弥生 Next の区分80% は税額が 10% 全額（PR 157）: JDL へはそのまま書かずに止める."""
        source = EVIDENCE / "yayoi_next_target_t2" / "next_reexport_desktop.csv"
        self.assertEqual(ccv.detect_source(source), "yayoi_next")
        setup = ccv.setup_from_context(context())
        request = ccv.request_for(setup, "yayoi_next", source, ccv.ClientAnswers(from_yayoi_next=True))
        from accounting_converter.application import journal_conversion as jc
        sheet, _ = ccv.build_sheet(request, None)
        rows = ccv.sheet_rows(sheet)
        from accounting_converter.application import sheet_choices as sc
        sheet = sc.apply_choices(sheet, {row.index: sc.Choice("1111 現金") for row in rows}, setup.accounts)
        result = jc.convert(request, sheet)
        codes = [code for _, found in result.blocked for code in found]
        self.assertTrue(any("TRANSITIONAL_TAX_MEANING_DIFFERS" in code for code in codes), codes)


class FakeController:
    def __init__(self, ctx):
        self.ctx = ctx
        self.state = NS()

    def company_tax_context(self, company_id):
        return self.ctx

    def company_tax_context_pending(self, company_id):
        return False

    def record_month_status(self, company_id, state, **counts):
        self.recorded = getattr(self, "recorded", [])
        self.recorded.append((company_id, state, counts))


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class DialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def dialog(self, ctx=None, *, path=FREEE_T2, source="freee"):
        from accounting_converter.ui_qt.conversion_question_dialog import ConversionQuestionFlowDialog

        window = QWidget()
        window.controller = FakeController(ctx or context())
        window._refresh_current_csv_readiness = lambda: None
        self.addCleanup(window.deleteLater)
        return ConversionQuestionFlowDialog(
            window, company_id="c1", client="架空商事", path=path, source=source, output_folder=self.folder,
            store=ccv.ClientStore(self.folder / "memory"), today=date(2027, 2, 10))

    def test_answer_three_accounts_and_make(self):
        dialog = self.dialog()
        targets = {"合成現金": "1111 現金", "合成仕入": "8661 事務用品費", "合成売上": "6121 売上高"}
        for _ in range(3):
            self.assertIn("質問", dialog.progress.text())
            self.assertFalse(dialog.answer_button.isEnabled())     # 何も選ばれていない（選ぶのは人）
            source = next(name for name in targets if name in dialog.body.findChildren(type(dialog.progress))[1].text())
            dialog.other_combo.setCurrentIndex(dialog.other_combo.findData(targets[source]))
            dialog.answer_button.click()
        self.assertEqual(dialog.progress.text(), "質問は終わりました")
        self.assertIn("3仕訳の取込ファイルを作る", dialog.make_button.text())
        dialog.make_button.click()
        self.assertTrue(dialog.made)
        self.assertTrue((self.folder / "架空商事_JDL取込用_20270210.csv").exists())
        # 2か月目: 覚えた対応で、質問なしで作るカードへ
        again = self.dialog()
        self.assertEqual(again.progress.text(), "質問は終わりました")
        self.assertIn("_2.csv", again.output.name)                 # 上書きしない

    def test_stopped_journals_are_excluded_only_after_ticking_each(self):
        from unittest import mock

        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDialog
        from accounting_converter.ui_qt import conversion_question_dialog as cqd

        first = ccv.over_row_limit(ccv.request_for(ccv.setup_from_context(context()), "freee", FREEE_T2,
                                                   ccv.ClientAnswers()), 0)[0]
        with mock.patch.object(ccv, "over_row_limit", return_value=(first,)):
            dialog = self.dialog()
            targets = {"合成現金": "1111 現金", "合成仕入": "8661 事務用品費", "合成売上": "6121 売上高"}
            while dialog.progress.text() != "質問は終わりました":
                if dialog.progress.text() == "点検の結果":
                    dialog._stops_ok()
                    continue
                q = dialog._remaining()[0]
                target = next(v for k, v in targets.items() if k in q.title)
                dialog.other_combo.setCurrentIndex(dialog.other_combo.findData(target))
                dialog.answer_button.click()
            self.assertIn("1件ずつ確かめる", dialog.make_button.text())
            dialog.make_button.click()                                  # 外す仕訳のカード（同じ窓の中）
            self.assertEqual(dialog.progress.text(), "外す仕訳を1件ずつ確かめる")
            self.assertFalse(dialog.made)
            self.assertFalse(dialog.make_button.isEnabled())           # 全部にチェックするまで作れない
            dialog.footer.back_button.click()                          # 作るカードへ戻る（何も作らない）
            self.assertEqual(dialog.progress.text(), "質問は終わりました")
            self.assertEqual(list(self.folder.glob("*.csv")), [])
            dialog.make_button.click()
            dialog.exclude_table.item(0, 0).setCheckState(Qt.CheckState.Checked)
            self.assertTrue(dialog.make_button.isEnabled())
            dialog.make_button.click()
        self.assertTrue(dialog.made)
        self.assertIn("_一部_外した1件", dialog.saved_path.name)
        recorded = dialog.controller.recorded[-1]
        self.assertEqual(recorded[1], "DONE_WITH_EXCLUDED")
        self.assertEqual(recorded[2]["excluded"], 1)

    def test_over_the_limit_month_has_no_exclude_card(self):
        """外す仕訳が上限（1割・最大10件）を超える月: 外す確認のカードは出さず、作れない理由だけを出す."""
        from unittest import mock

        found = ccv.over_row_limit(ccv.request_for(ccv.setup_from_context(context()), "freee", FREEE_T2,
                                                   ccv.ClientAnswers()), 0)
        self.assertGreater(len(found), ccv.exclusion_limit(3))
        with mock.patch.object(ccv, "over_row_limit", return_value=tuple(found[:2])):
            dialog = self.dialog()
            targets = {"合成現金": "1111 現金", "合成仕入": "8661 事務用品費", "合成売上": "6121 売上高"}
            while dialog.progress.text() != "質問は終わりました":
                if dialog.progress.text() == "点検の結果":
                    dialog._stops_ok()
                    continue
                q = dialog._remaining()[0]
                self._answer(dialog, next(v for k, v in targets.items() if k in q.title))
        self.assertFalse(dialog.exclusion.allowed)
        self.assertNotEqual(dialog.screen, "make")
        self.assertTrue(dialog.footer.primary_button.isHidden())       # 作る・外すのボタンなし
        dialog._show_exclude()                                         # 呼ばれても何も作らない
        self.assertNotEqual(dialog.progress.text(), "外す仕訳を1件ずつ確かめる")
        self.assertFalse(dialog.made)
        self.assertEqual(list(self.folder.glob("*.csv")), [])

    def _answer(self, dialog, target):
        dialog.other_combo.setCurrentIndex(dialog.other_combo.findData(target))
        dialog.answer_button.click()

    def test_back_shows_previous_answer_and_saves_only_the_new_one(self):
        """A と答えて戻り、B にして次へ: 覚えるのは B だけ（保存は「次へ」のときだけ）."""
        dialog = self.dialog()
        self.assertFalse(dialog.footer.back_button.isEnabled())       # 最初の問い: 戻れない
        first = dialog._remaining()[0]
        self._answer(dialog, "1111 現金")
        self.assertTrue(dialog.footer.back_button.isEnabled())
        dialog.footer.back_button.click()
        self.assertEqual(dialog._id(dialog.current), dialog._id(first))
        self.assertEqual(dialog._chosen_target(), "1111 現金")         # 前の答えを選んだ状態
        self._answer(dialog, "8661 事務用品費")
        rows = {row.source: row for row in ccv.sheet_rows(dialog.store.load_sheet("架空商事", "freee"))}
        chosen = [row for row in rows.values() if row.target]
        self.assertEqual(len(chosen), 1)
        self.assertIn("8661", chosen[0].target)

    def test_back_to_preliminary_question_resets_it(self):
        source = EVIDENCE / "yayoi_next_target_t2" / "next_reexport_desktop.csv"
        dialog = self.dialog(path=source, source="yayoi_next")
        self.assertEqual(dialog.progress.text(), "はじめに：このファイルの読み方を1つ決めます（この顧問先で1回だけ）")
        self.assertTrue(dialog.footer.primary_button.isHidden())      # 2択のカード: 次へ は出さない
        dialog._save_answers(from_yayoi_next=True)
        self.assertNotIn("はじめに", dialog.progress.text())
        dialog.footer.back_button.click()
        while dialog.screen == "stops":                                # 点検の結果を通って戻る
            dialog.footer.back_button.click()
        self.assertIn("はじめに", dialog.progress.text())
        self.assertIsNone(dialog.store.load_answers("架空商事", "yayoi_next").from_yayoi_next)

    def test_closing_with_questions_left_counts_them(self):
        dialog = self.dialog()
        self.assertEqual(dialog.questions_left(), 3)

    def test_unusable_client_setting_shows_the_reason(self):
        dialog = self.dialog(context(sales_tax_rounding=JdlTaxRounding.HALF_UP))
        self.assertEqual(dialog.progress.text(), "まだ作れません")


if __name__ == "__main__":
    unittest.main()
