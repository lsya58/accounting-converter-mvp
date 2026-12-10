"""MF→JDL 税抜・一括比例の 10% の行: MF の仕訳帳に税額がないので、出力は 10/110 の切捨てで税額を書く.

JDL は送った税額をそのまま保つ（0877、0009）。0009 の往復（2026-12-10）で確かめた「仕入 四捨五入」「売上 切上げ」の
会社では会社の端数で計算した税額を書く（売上は 6121 だけ）。ほかの組（仕入 切上げ、売上 四捨五入）で切捨てと
違う値になる仕訳は、黙って違う税額が入るので止める。
"""
from __future__ import annotations

import unittest

from accounting_converter.adapters.output.jdl.models import JdlTaxRounding
from accounting_converter.application.moneyforward_conversion_workflow import (
    TAX10_ROUNDING_REASON,
    TAX_ROUNDING_UNCONFIRMED_REASON,
)
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import ACCOUNTS, P10, S10, SETTING, _row

PURCHASE_FRACTION = _row("1", "2027/03/01", "事務用品費", P10, 1106, "現金", "対象外", 1106, "架空")  # 100.54…
PURCHASE_LOW_FRACTION = _row("1", "2027/03/01", "事務用品費", P10, 1105, "現金", "対象外", 1105, "架空")  # 100.45…
SALES_FRACTION = _row("1", "2027/03/01", "普通預金", "対象外", 1105, "売上高", S10, 1105, "架空")  # 100.45…
SALES_HALF_UP_FRACTION = _row("1", "2027/03/01", "普通預金", "対象外", 1106, "売上高", S10, 1106, "架空")  # 100.54…
EVEN = _row("1", "2027/03/01", "事務用品費", P10, 1100, "現金", "対象外", 1100, "架空")


def _run(row, rounding):
    return table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=(row,), rounding=rounding)


class Tax10RoundingStopTest(unittest.TestCase):
    def test_floor_company_writes_fractional_tax(self) -> None:
        for row in (PURCHASE_FRACTION, SALES_FRACTION):
            self.assertEqual((), _run(row, JdlTaxRounding.FLOOR).blocking_reasons)

    def test_verified_rounding_writes_the_company_value(self) -> None:
        def tax_cells(run):
            rows = [r for r in run.output.decode("cp932").splitlines() if r and not r.startswith("//")]
            cells = rows[0].split(",")
            return cells[12], cells[22]
        run = _run(PURCHASE_FRACTION, (JdlTaxRounding.CEILING, JdlTaxRounding.HALF_UP))  # 仕入 四捨五入 101
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual(("101", ""), tax_cells(run))
        run = _run(SALES_FRACTION, (JdlTaxRounding.CEILING, JdlTaxRounding.HALF_UP))  # 売上 切上げ 101（6121）
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual(("", "101"), tax_cells(run))

    def test_ceiling_sales_other_than_6121_stop(self) -> None:
        # 1105 は切捨て・四捨五入とも 100 で、9251 でも切捨ての会社なら書ける。切上げ（101）は 6121 でしか確かめていない
        row = _row("1", "2027/03/01", "普通預金", "対象外", 1105, "雑収入", S10, 1105, "架空")
        self.assertEqual((), _run(row, JdlTaxRounding.FLOOR).blocking_reasons)
        run = _run(row, (JdlTaxRounding.CEILING, JdlTaxRounding.HALF_UP))
        self.assertIsNone(run.output)
        self.assertTrue(run.blocking_reasons)

    def test_unverified_rounding_stops_only_when_the_company_value_differs(self) -> None:
        run = _run(PURCHASE_FRACTION, JdlTaxRounding.CEILING)  # 仕入 切上げ 101、書くのは切捨て 100
        self.assertIsNone(run.output)
        self.assertIn(TAX10_ROUNDING_REASON, run.blocking_reasons)
        run = _run(SALES_FRACTION, JdlTaxRounding.HALF_UP)  # 1105: 四捨五入 100 = 切捨て → 書ける
        self.assertEqual((), run.blocking_reasons)
        run = _run(SALES_HALF_UP_FRACTION, JdlTaxRounding.HALF_UP)  # 1106: 四捨五入 101、切捨て 100
        self.assertIsNone(run.output)
        self.assertIn(TAX10_ROUNDING_REASON, run.blocking_reasons)
        # 四捨五入でも切捨てと同じ値（100）になる金額は書ける
        self.assertEqual((), _run(PURCHASE_LOW_FRACTION, JdlTaxRounding.HALF_UP).blocking_reasons)

    def test_amounts_without_fraction_are_written_in_every_company(self) -> None:
        for rounding in (JdlTaxRounding.HALF_UP, JdlTaxRounding.CEILING):
            self.assertEqual((), _run(EVEN, rounding).blocking_reasons)

    def test_screen_path_stops_fractional_tax_when_rounding_is_not_chosen(self) -> None:
        # 画面の道（analyze → 保存 → prepare → execute）では、端数処理が未確認の会社に端数の出る 10% を書かない
        # （482件の会社は端数処理を記録していないため、組み立ての検査では今までどおり。全体レビュー 2026-12-10）
        for row in (PURCHASE_FRACTION, SALES_FRACTION):
            run = _run(row, JdlTaxRounding.UNCONFIRMED)
            self.assertIsNone(run.output)
            self.assertIn(TAX_ROUNDING_UNCONFIRMED_REASON, run.blocking_reasons)
        self.assertEqual((), _run(EVEN, JdlTaxRounding.UNCONFIRMED).blocking_reasons)


if __name__ == "__main__":
    unittest.main()
