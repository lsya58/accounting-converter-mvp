"""freee・弥生 Next など → JDL（変換画面の書き出し）: 切捨て以外の端数処理の会社.

JDL は送った消費税をどの端数設定でもそのまま保持する（0005 四捨五入／四捨五入: tests/evidence/coverage_jdl_pc3_settings §4、
0009 売上切上げ／仕入四捨五入: tests/evidence/mf_jdl_0009_manufacturing_rounding）。書き出しは、元の税額が会社の端数処理での
計算と一致するときだけ書き、違えば止める。合成データだけ。
"""
from __future__ import annotations

import unittest

from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.adapters.output.jdl.models import (
    JdlInputTaxCreditMethod, JdlSimplifiedBusinessCategory, JdlTaxationMethod, JdlTaxRounding,
)
from accounting_converter.application import client_conversion as ccv
from accounting_converter.application.freee_source import load_freee_entries
from accounting_converter.domain import canonical_tax as ct
from tests.test_client_conversion import context
from tests.test_freee_e5b2 import journal, side, tax_row
from tests.test_freee_to_jdl import FreeeToJdlCase, _transitional


def _sale(base, tax, no="41", jid="8800000141"):
    return journal(no, jid, [
        {**side("借方", "合成現金", str(base + tax)), **side("貸方", "合成売上", str(base), "課税売上10%", "10", "500")},
        tax_row("貸方", str(tax), "課税売上10%"),
    ])


def _purchase(base, tax, no="42", jid="8800000142"):
    return journal(no, jid, [
        {**side("借方", "合成仕入", str(base), "課対仕入10%", "10", "610"), **side("貸方", "合成現金", str(base + tax))},
        tax_row("借方", str(tax), "課対仕入10%"),
    ])


class RoundingTest(FreeeToJdlCase):
    def plans(self, *journals, rounding, company=jdi.TAX_EXCLUSIVE, method="一括比例配分"):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        accounts = {("合成仕入", None): FreeeAccount("8661 事務用品費", None),
                    ("合成売上", None): FreeeAccount("6121 売上高", None),
                    ("合成現金", None): FreeeAccount("1111 現金", None)}
        entries = load_freee_entries(self.source(*journals))
        return jdi.plan_entries(entries, ct.FREEE, accounts, tax_method=method, rounding=rounding, company=company,
                                simplified_category="第五種")

    def test_half_up_company_keeps_half_up_tax(self):
        # 税込 1,106: 100.54… → 四捨五入 101（切捨てなら 100）
        plan = self.plans(_sale(1005, 101), _purchase(1005, 101, "43", "8800000143"), rounding="四捨五入")
        self.assertEqual([[], []], [p.blockers for p in plan])
        self.assertEqual(["売　上", "10%", "101"], [plan[0].rows[0][i] for i in (18, 19, 22)])
        self.assertEqual(["仕　入", "10%", "内税", "1106", "101"], plan[1].rows[0][8:13])

    def test_floor_tax_in_half_up_company_stops(self):
        plan = self.plans(_sale(1006, 100), rounding="四捨五入")
        self.assertIn("HUMAN:JDL_TAX_WOULD_CHANGE:100→101", plan[0].blockers)

    def test_sales_ceiling_purchase_half_up(self):
        # 税込 1,105: 100.45… → 売上 切上げ 101、仕入 四捨五入 100
        name = "売上切上げ・仕入四捨五入"
        plan = self.plans(_sale(1004, 101), _purchase(1005, 100, "43", "8800000143"), rounding=name)
        self.assertEqual([[], []], [p.blockers for p in plan])
        self.assertEqual("101", plan[0].rows[0][22])
        self.assertEqual("100", plan[1].rows[0][12])
        plan = self.plans(_sale(1005, 100), rounding=name)       # 切捨ての税額のまま → 止める
        self.assertIn("HUMAN:JDL_TAX_WOULD_CHANGE:100→101", plan[0].blockers)

    def test_transitional_stays_floor_only(self):
        plan = self.plans(_transitional("課対仕入（控80）10%", "1020", "80"), rounding="四捨五入")
        self.assertIn("SYSTEM_EVIDENCE:JDL_TRANSITIONAL_TAX_ROUNDING_UNVERIFIED", plan[0].blockers)

    def test_non_floor_only_for_verified_company(self):
        for company, method in ((jdi.TAX_INCLUSIVE, "個別対応方式"), (jdi.SIMPLIFIED_EXCLUSIVE, ""),
                                (jdi.TAX_EXCLUSIVE, "個別対応方式")):
            with self.subTest(company=company, method=method), self.assertRaises(jdi.JdlJournalImportError):
                self.plans(_sale(1005, 101), rounding="四捨五入", company=company, method=method)

    def test_negative_amount_stops_in_non_floor_company(self):
        # 切上げ・四捨五入でマイナスの金額がどう丸まるかは JDL で確かめていない。マイナスの行は書かない:
        # freee の元ではファイルごと止まり、書き出しでも 0 以下の金額は端数の計算の前に止める（どの元でも同じ）
        from accounting_converter.application.freee_source import FreeeSourceError
        with self.assertRaises(FreeeSourceError):
            self.plans(_sale(-1005, -101), rounding="売上切上げ・仕入四捨五入")
        from decimal import Decimal
        from accounting_converter.domain.journal import JournalLine, Side, SourceReference, TaxInfo
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        blockers: list[str] = []
        line = JournalLine(side=Side.CREDIT, account="合成売上", amount=Decimal("-1106"),
                           source_reference=SourceReference("synthetic.csv"),
                           tax_info=TaxInfo(category="課税売上10%", tax_amount=Decimal("-101")))
        row = jdi._side(line, ct.FREEE, {("合成売上", None): FreeeAccount("6121 売上高", None)}, blockers,
                        rounding="売上切上げ・仕入四捨五入")
        self.assertIn("SYSTEM_EVIDENCE:JDL_TARGET_AMOUNT_NOT_POSITIVE_INTEGER", blockers)
        self.assertEqual("0", row[9])

    def test_unknown_rounding_stops(self):
        with self.assertRaises(jdi.JdlJournalImportError):
            self.plans(_sale(1005, 101), rounding="切上げ")


class ClientSetupRoundingTest(unittest.TestCase):
    def test_verified_combinations(self):
        for (sales, purchase), name in {
            (JdlTaxRounding.HALF_UP, JdlTaxRounding.HALF_UP): "四捨五入",
            (JdlTaxRounding.CEILING, JdlTaxRounding.HALF_UP): "売上切上げ・仕入四捨五入",
        }.items():
            with self.subTest(name):
                setup = ccv.setup_from_context(context(sales_tax_rounding=sales, purchase_tax_rounding=purchase))
                self.assertEqual(setup.problems, ())
                self.assertEqual(setup.jdl_rounding, name)

    def test_other_combination_stops(self):
        setup = ccv.setup_from_context(context(sales_tax_rounding=JdlTaxRounding.CEILING))
        self.assertIsNone(setup.jdl_rounding)
        self.assertTrue(any("組み合わせ" in text for text in setup.problems), setup.problems)

    def test_non_floor_on_other_company_stops(self):
        setup = ccv.setup_from_context(context(
            sales_tax_rounding=JdlTaxRounding.HALF_UP, purchase_tax_rounding=JdlTaxRounding.HALF_UP,
            input_tax_credit_method=JdlInputTaxCreditMethod.INDIVIDUAL))
        self.assertIsNone(setup.jdl_rounding)
        self.assertTrue(any("一括比例配分の会社だけ" in text for text in setup.problems), setup.problems)
        setup = ccv.setup_from_context(context(
            sales_tax_rounding=JdlTaxRounding.HALF_UP, purchase_tax_rounding=JdlTaxRounding.HALF_UP,
            taxation_method=JdlTaxationMethod.SIMPLIFIED,
            simplified_business_category=JdlSimplifiedBusinessCategory.FIFTH))
        self.assertIsNone(setup.jdl_rounding)


if __name__ == "__main__":
    unittest.main()
