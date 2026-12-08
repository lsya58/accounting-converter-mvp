"""freee 簡易課税の事業区分つきの売上（課売上一10% など、E6 S）→ JDL 簡易課税の会社の 売N種（行ごと）.

合成データだけ（税区分の名前は E6 S の取込・出力で観測したもの）。どの事業区分かは元の会社が付けた値をそのまま運び、
こちらでは決めない。簡易課税でない JDL の会社へは書かない。
"""
from __future__ import annotations

import unittest

from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.application.freee_source import load_freee_entries
from accounting_converter.application.freee_tax_hint import tax_hint
from accounting_converter.domain import canonical_tax as ct
from tests.test_freee_journal_csv import _new, _new_side
from tests.test_freee_to_jdl import FreeeToJdlCase

ACCOUNTS = {("合成売上", None): FreeeAccount("6121 売上高", None), ("合成現金", None): FreeeAccount("1111 現金", None)}


def simplified_sale(no, jid, category, amount, tax, rate, reduced="0"):  # 税込経理: 1行に 税込金額＋税金額＋内税
    return _new(no, jid, 1, 1, "2026-12-09", 消費税経理処理方法="税込経理",
                **_new_side("借方", "合成現金", amount),
                **{**_new_side("貸方", "合成売上", amount, category, tax, rate), "貸方軽減税率有無": reduced})


ROWS = (
    simplified_sale("1", "8800000901", "課売上一10%", "11000", "1000", "10"),
    simplified_sale("2", "8800000902", "課売上五10%", "5500", "500", "10"),
    simplified_sale("3", "8800000903", "課売上四8%（軽）", "1080", "80", "8", "1"),
)


class HintTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(("SALES_TAXABLE", "10", False, "第一種"),
                         (lambda h: (h.kind, h.rate, h.reduced, h.business_category))(tax_hint("課売上一10%")))
        self.assertEqual("第四種", tax_hint("課売上四8%（軽）").business_category)
        self.assertEqual("UNKNOWN", tax_hint("課売上七10%").kind)
        self.assertIsNone(tax_hint("課税売上10%").business_category)


class ToJdlTest(FreeeToJdlCase):
    def plans(self, company):
        source = self.dir / "freee.csv"
        from tests.test_freee_journal_csv import _csv
        source.write_bytes(_csv(NEW_CSV_97_HEADER, list(ROWS)))
        entries = load_freee_entries(source)
        return jdi.plan_entries(entries, ct.FREEE, ACCOUNTS, tax_method="一括比例配分", rounding="切捨て",
                                company=company, simplified_category="第五種")

    def test_each_line_keeps_its_business_category(self):
        for company in jdi.SIMPLIFIED_COMPANIES:
            with self.subTest(company=company):
                plans = self.plans(company)
                self.assertEqual([[], [], []], [p.blockers for p in plans])
                self.assertEqual(["売一種", "売五種", "売四種"], [p.rows[0][18] for p in plans])
                self.assertEqual(["10%", "10%", "軽減8%"], [p.rows[0][19] for p in plans])

    def test_general_company_stops(self):
        plans = self.plans("税込経理・原則課税")
        self.assertTrue(all(any(b.startswith("HUMAN:JDL_SIMPLIFIED_SALES_TO_GENERAL_COMPANY") for b in p.blockers)
                            for p in plans))


if __name__ == "__main__":
    unittest.main()


class ReasonTextTest(unittest.TestCase):
    def test_reason_text_exists(self):
        from accounting_converter.application import freee_target as ft
        self.assertIn("JDL_SIMPLIFIED_SALES_TO_GENERAL_COMPANY", ft.BLOCKER_TEXTS)
