"""freee → JDL の返還（返品・値引き）・貸倒.

元: freee G13（tests/evidence/returns_individual_sources_20261213）。返還・貸倒も本体＋同じ側の消費税の行で、売上の
返還・貸倒は借方の仮受消費税、仕入の返還は貸方の仮払消費税。
先: JDL 0002（税抜・原則・一括比例・切捨て）で取込・再Export が一致した形だけ（tests/evidence/jdl_returns_baddebt_0002_t1:
売上返は補助つきの借方、仕入返は貸方、貸倒は借方、どれも 1対1）。それ以外の会社・形は止める。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.application.freee_source import FreeeSourceError, load_freee_entries
from accounting_converter.application.freee_tax_hint import tax_hint
from accounting_converter.domain import canonical_tax as ct
from tests.test_freee_e5b2 import journal, side, tax_row
from tests.test_freee_journal_csv import _csv

PACK = Path(__file__).parent / "evidence" / "jdl_returns_baddebt_0002_t1"
ACCOUNTS = {("架空売上", None): FreeeAccount("6121 売上高", "0001 テスト売上補助01"),
            ("架空売上補助なし", None): FreeeAccount("6121 売上高", None),
            ("架空仕入", None): FreeeAccount("8661 事務用品費", None),
            ("架空貸倒", None): FreeeAccount("8681 支払手数料", None),
            ("架空現金", None): FreeeAccount("1111 現金", None),
            ("架空預金", None): FreeeAccount("1311 普通預金", None)}


def sales_return(no, base, tax, category="課税売返10%", rate="10", account="架空売上", memo="",
                 tax_account="仮受消費税", tax_code="361", day="2027-02-10"):
    return journal(no, f"88000130{no}", day=day, rows=[
        {**side("借方", account, str(base), category, rate, "500", memo),
         **side("貸方", "架空預金", str(base + tax), memo=memo)},
        tax_row("借方", str(tax), category, rate=rate, account=tax_account, code=tax_code),
    ])


def purchase_return(no, base, tax, category="課対仕返10%", rate="10", memo="", day="2027-02-11"):
    return journal(no, f"88000130{no}", day=day, rows=[
        {**side("借方", "架空預金", str(base + tax), memo=memo),
         **side("貸方", "架空仕入", str(base), category, rate, "610", memo)},
        tax_row("貸方", str(tax), category, rate=rate, account="仮払消費税", code="181"),
    ])


def bad_debt(no, base, tax, memo="", day="2027-02-12"):
    return journal(no, f"88000130{no}", day=day, rows=[
        {**side("借方", "架空貸倒", str(base), "課税売倒10%", "10", "700", memo),
         **side("貸方", "架空現金", str(base + tax), memo=memo)},
        tax_row("借方", str(tax), "課税売倒10%", account="仮受消費税", code="361"),
    ])


def load(*journals):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "freee.csv"
        path.write_bytes(_csv(NEW_CSV_97_HEADER, [row for j in journals for row in j]))
        return load_freee_entries(path)


def plan(entries, **company):
    options = {"tax_method": "一括比例配分", "rounding": "切捨て", **company}
    return jdi.plan_entries(entries, ct.FREEE, ACCOUNTS, **options)


def pack_rows(name):
    return [line.split(",") for line in (PACK / name).read_bytes().decode("cp932").split("\r\n")[1:-1]]


class FreeeReturnsToJdlTest(unittest.TestCase):
    def test_writes_exactly_the_rows_that_round_tripped_in_0002(self):
        entries = load(
            sales_return("1", 1000, 100, memo="C7-R1-1 売上返 10% 1100 税100"),
            sales_return("2", 1000, 80, "課税売返8%（軽）", "8", memo="C7-R1-2 売上返 軽減8% 1080 税80"),
            purchase_return("3", 1000, 100, memo="C7-R2-1 仕入返 10% 1100 税100"),
            purchase_return("4", 1000, 80, "課対仕返8%（軽）", "8", memo="C7-R2-2 仕入返 軽減8% 1080 税80"),
            bad_debt("5", 1000, 100, memo="C7-R3 貸倒 10% 1100 税100"),
        )
        plans = plan(entries)
        self.assertEqual([[]] * 5, [p.blockers for p in plans])
        sent = (pack_rows("r1b_sales_return_sub_cp932.csv") + pack_rows("r2_purchase_return_cp932.csv")
                + pack_rows("r3a_bad_debt_cp932.csv"))
        self.assertEqual(sent, [row for p in plans for row in p.rows])

    def test_sales_return_without_subaccount_stops(self):
        # 0002 で確かめたのは補助つきの売上科目だけ（補助のない 6121 は補助ありの科目なので丸ごと拒否された）
        plans = plan(load(sales_return("1", 1000, 100, account="架空売上補助なし")))
        self.assertEqual(["SYSTEM_EVIDENCE:JDL_ADJUSTMENT_SHAPE_UNVERIFIED:課税売返10%"], plans[0].blockers)

    def test_other_companies_and_roundings_stop(self):
        entries = load(purchase_return("1", 1000, 100))
        for company in (
            {"company": jdi.TAX_INCLUSIVE},
            {"tax_method": "個別対応方式", "individual_confirmed": True},
            {"rounding": "四捨五入"},
            {"company": jdi.SIMPLIFIED_EXCLUSIVE, "simplified_category": "第五種"},
        ):
            with self.subTest(company=company):
                self.assertIn("SYSTEM_EVIDENCE:JDL_ADJUSTMENT_COMPANY_UNVERIFIED:課対仕返10%", plan(entries, **company)[0].blockers)

    def test_tax_must_be_the_floor_tax(self):
        plans = plan(load(purchase_return("1", 1005, 101)))  # 1,106 → 切捨て 100
        self.assertEqual(["HUMAN:JDL_TAX_WOULD_CHANGE:101→100"], plans[0].blockers)

    def test_tax_row_on_the_ordinary_side_or_account_stops_in_the_source(self):
        for kwargs in ({"tax_account": "仮払消費税", "tax_code": "181"},):
            with self.subTest(**kwargs), self.assertRaises(FreeeSourceError):
                load(sales_return("1", 1000, 100, **kwargs))

    def test_unobserved_return_names_stop_in_the_source(self):
        with self.assertRaises(FreeeSourceError):  # 8% の貸倒は取り込んでいない
            load(journal("1", "8800013001", day="2027-02-12", rows=[
                {**side("借方", "架空貸倒", "1000", "課税売倒8%（軽）", "8", "700"), **side("貸方", "架空現金", "1080")},
                tax_row("借方", "80", "課税売倒8%（軽）", rate="8", account="仮受消費税", code="361")]))


class CanonicalAdjustmentTest(unittest.TestCase):
    def test_returns_never_match_ordinary_names(self):
        self.assertEqual("売　上｜10%｜外税", ct.target_entry(ct.JDL, ct.sales("10"), ct.EvidenceLevel.OBSERVED_EXPORT).name)
        self.assertEqual("売上返｜10%｜外税", ct.target_entry(ct.JDL, ct.sales_return("10"), ct.EvidenceLevel.OBSERVED_EXPORT).name)
        self.assertEqual("仕入返｜10%｜内税",
                         ct.target_entry(ct.JDL, ct.purchase_return("10"), ct.EvidenceLevel.OBSERVED_EXPORT).name)
        self.assertEqual("貸　倒｜10%｜内税", ct.target_entry(ct.JDL, ct.bad_debt("10"), ct.EvidenceLevel.OBSERVED_EXPORT).name)
        for vendor in (ct.MF, ct.YAYOI_IMPORT):  # MF・弥生への書き出しには返還・貸倒の名前はまだない
            with self.subTest(vendor=vendor):
                self.assertIsNone(ct.target_entry(vendor, ct.sales_return("10")))

    def test_codes_of_ordinary_taxes_are_unchanged(self):
        self.assertEqual("SALES/TAXABLE/10/NOT_APPLICABLE/NOT_APPLICABLE", ct.sales("10").code)
        self.assertEqual("SALES/TAXABLE/10/NOT_APPLICABLE/NOT_APPLICABLE/RETURN", ct.sales_return("10").code)

    def test_freee_hint_kinds(self):
        self.assertEqual(("SALES_RETURN", "10"), (tax_hint("課税売返10%").kind, tax_hint("課税売返10%").rate))
        self.assertEqual("PURCHASE_RETURN", tax_hint("課対仕返8%（軽）").kind)
        self.assertTrue(tax_hint("課対仕返8%（軽）").reduced)
        self.assertEqual("BAD_DEBT", tax_hint("課税売倒10%").kind)
        self.assertTrue(tax_hint("課税売倒10%").taxed)


if __name__ == "__main__":
    unittest.main()
