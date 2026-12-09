"""MF→JDL 税抜・簡易: 0004 の往復で一致した分だけ書き、ほかは理由を示して止まることを確かめる.

根拠: EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001（tests/evidence/mf_jdl_simplified_0004_t1、Reo の例外決定で1回だけ）。
開けるのは README の「PASS したあとに開けるもの」だけ: 補助なしの 1対1、科目は税抜の経路の科目ごとの決まりのまま、
売上は MF の N種のままの売N種、端数が出る消費税は切捨ての会社だけ。
"""
from __future__ import annotations

import unittest

from accounting_converter.adapters.output.jdl import JdlTaxRounding
from accounting_converter.application.moneyforward_conversion_workflow import (
    EXCLUDED_SIMPLIFIED_ACCOUNT_REASON,
    EXCLUDED_SIMPLIFIED_ROUNDING_REASON,
    EXCLUDED_SIMPLIFIED_SUBACCOUNT_REASON,
)
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import _row
from tests.test_mf_jdl_simplified_0004_pack import ACCOUNTS, SIMPLIFIED_SETTING

MORE_ACCOUNTS = {**ACCOUNTS, "8621": ("消耗品費", "消耗品費", "消耗品費")}
P10, S10 = "課税仕入 10%", "課税売上 10% 五種"


def _run(*rows, subaccounts=(), rounding=None):
    return table.run_mf_journals(
        SIMPLIFIED_SETTING, (), accounts=MORE_ACCOUNTS, mf_rows=rows, subaccounts=subaccounts, rounding=rounding,
    )


def _first_row(run):
    return run.output.decode("cp932").splitlines()[1].split(",")


class SimplifiedExcludedOpenTest(unittest.TestCase):
    def test_purchase_and_sales_literals(self) -> None:
        run = _run(_row("1", "2027/03/12", "消耗品費", P10, 1100, "現金", "対象外", 1100, "架空"))
        self.assertEqual((), run.blocking_reasons)
        line = _first_row(run)
        self.assertEqual(("8621", "仕　入", "10%", "内税", "100"), (line[3], line[8], line[9], line[10], line[12]))
        # 売上は MF の N種のまま。N種のない名前は主たる事業区分（試し仕訳の会社は第一種）
        for name, scope in ((S10, "売五種"), ("課税売上 10% 三種", "売三種"), ("課税売上 10%", "売一種")):
            run = _run(_row("1", "2027/03/10", "普通預金", "対象外", 1100, "売上高", name, 1100, "架空"))
            self.assertEqual((), run.blocking_reasons, name)
            line = _first_row(run)
            self.assertEqual(("6121", scope, "10%", "外税", "100"), (line[13], line[18], line[19], line[20], line[22]))

    def test_sales_only_on_accounts_of_the_existing_per_account_rules(self) -> None:
        run = _run(_row("1", "2027/03/10", "普通預金", "対象外", 1100, "受取利息", S10, 1100, "架空"))
        self.assertIsNone(run.output)
        self.assertIn(EXCLUDED_SIMPLIFIED_ACCOUNT_REASON, run.blocking_reasons)

    def test_sales_amount_where_floor_and_half_up_differ_only_on_6121(self) -> None:
        # 3,339 → 303.54（切捨て 303・四捨五入 304）
        self.assertIsNone(_run(_row("1", "2027/03/10", "普通預金", "対象外", 3339, "雑収入", S10, 3339, "架空")).output)
        run = _run(_row("1", "2027/03/10", "普通預金", "対象外", 3339, "売上高", S10, 3339, "架空"))
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual("303", _first_row(run)[22])

    def test_fractional_tax_needs_a_floor_company(self) -> None:
        fractional = _row("1", "2027/03/12", "消耗品費", P10, 3339, "現金", "対象外", 3339, "架空")
        run = _run(fractional, rounding=JdlTaxRounding.HALF_UP)
        self.assertIsNone(run.output)
        self.assertIn(EXCLUDED_SIMPLIFIED_ROUNDING_REASON, run.blocking_reasons)
        self.assertEqual((), _run(fractional).blocking_reasons)
        even = _row("1", "2027/03/12", "消耗品費", P10, 1100, "現金", "対象外", 1100, "架空")
        self.assertEqual((), _run(even, rounding=JdlTaxRounding.HALF_UP).blocking_reasons)

    def test_subaccounts_and_compound_journals_stop(self) -> None:
        run = _run(
            _row("1", "2027/03/12", "消耗品費", P10, 1100, "現金", "対象外", 1100, "架空", debit_sub="テスト補助01"),
            subaccounts=(("消耗品費", "テスト補助01", "0001"),),
        )
        self.assertIsNone(run.output)
        self.assertIn(EXCLUDED_SIMPLIFIED_SUBACCOUNT_REASON, run.blocking_reasons)
        compound = (
            _row("1", "2027/03/12", "消耗品費", P10, 3300, "現金", "対象外", 4400, "架空"),
            _row("1", "2027/03/12", "会議費", P10, 1100, "", "", "", "架空"),
        )
        # 仕入だけの 2D1C（10%＋10%）は 2026-12-10 の 0004 の往復（パック c）で一致したので書く
        self.assertEqual((), _run(*compound).blocking_reasons)
        # 並びが違う・3行以上などほかの複合は止まる
        reversed_order = (
            _row("1", "2027/03/12", "消耗品費", P10, 3300, "現金", "対象外", 4380, "架空"),
            _row("1", "2027/03/12", "会議費", "課税仕入 (軽)8%", 1080, "", "", "", "架空"),
        )
        run = _run(*reversed_order)
        self.assertIsNone(run.output)
        self.assertTrue(run.blocking_reasons)


if __name__ == "__main__":
    unittest.main()
