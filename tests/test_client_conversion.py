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
                         ("摘要: 取引先・取引内容を入れる（前回どおり）", "管理番号: 外さない（前回どおり）"))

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
        self.assertEqual([row.keep_name for row in rows], [False, True])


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
        # 行数を超える仕訳は外して、止まった仕訳の一覧へ（残りは「外して作る」）
        first = ccv.over_row_limit(request, 0)[0]
        partial = ccv.convert(setup, request, sheet, (first,))
        self.assertFalse(partial.complete)
        self.assertEqual((partial.total, partial.ready), (3, 2))
        self.assertIn(first, partial.stopped_csv)
        self.assertTrue(partial.stopped_csv.startswith("仕訳,止まった理由"))
        out = self.folder / "out.csv"
        from accounting_converter.application import journal_conversion as jc
        jc.write_partial(out, partial)
        self.assertEqual(len(out.read_bytes().decode("cp932").strip().splitlines()) < len(expected.decode("cp932").strip().splitlines()), True)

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


class FakeController:
    def __init__(self, ctx):
        self.ctx = ctx
        self.state = NS()

    def company_tax_context(self, company_id):
        return self.ctx

    def company_tax_context_pending(self, company_id):
        return False


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class DialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def dialog(self, ctx=None):
        from accounting_converter.ui_qt.conversion_question_dialog import ConversionQuestionFlowDialog

        window = QWidget()
        window.controller = FakeController(ctx or context())
        window._refresh_current_csv_readiness = lambda: None
        self.addCleanup(window.deleteLater)
        return ConversionQuestionFlowDialog(
            window, company_id="c1", client="架空商事", path=FREEE_T2, source="freee", output_folder=self.folder,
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

    def test_unusable_client_setting_shows_the_reason(self):
        dialog = self.dialog(context(sales_tax_rounding=JdlTaxRounding.HALF_UP))
        self.assertEqual(dialog.progress.text(), "まだ作れません")


if __name__ == "__main__":
    unittest.main()
