"""MF→JDL（税抜・一括比例、パイロットの顧問先 A・B の設定）で、確かめていない形が止まるときの理由（2026-12-10）.

判定は変えない（止まるものは止まる）。理由の文だけを、利用者が次に何をすればよいか分かる言葉にする。
"""
from __future__ import annotations

import unittest

from accounting_converter.adapters.output.jdl.models import JdlTaxRounding as R
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import ACCOUNTS as BASE, P10, S10, SETTING, _row

ACCOUNTS = dict(BASE) | {
    "7121": ("仕入高", "仕入高", "仕入高"),
    "2111": ("買掛金", "買掛金", "買掛金"),
    "2141": ("預り金", "預り金", "預り金"),
    "8211": ("給料手当", "給料手当", "給料手当"),
    "8531": ("支払報酬", "支払報酬", "支払報酬"),
    "8571": ("保険料", "保険料", "保険料"),
    "9711": ("支払利息", "支払利息", "支払利息"),
}
N = "対象外"
B = (R.CEILING, R.HALF_UP)


def _one(debit, dtax, amount, credit, ctax):
    return (_row("1", "2027/03/10", debit, dtax, amount, credit, ctax, amount, "架空"),)


def _many(lines):
    return tuple(_row("1", "2027/03/10", d, dt, da, c, ct, ca, "架空") for d, dt, da, c, ct, ca in lines)


class StopReasonsTest(unittest.TestCase):
    def _reasons(self, rows, rounding=R.FLOOR):
        run = table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=rows, rounding=rounding)
        self.assertIsNone(run.output)
        text = " ".join(run.blocking_reasons)
        self.assertNotIn("実機確認済み範囲外", text)
        return text

    def test_unverified_shape_names_the_shape(self) -> None:
        text = self._reasons(_many([
            ("給料手当", N, 300000, "預り金", N, 30000), ("", "", "", "預り金", N, 20000),
            ("", "", "", "預り金", N, 10000), ("", "", "", "普通預金", N, 240000),
        ]))
        self.assertIn("借方1行・貸方4行の複合仕訳", text)

    def test_payroll_one_to_three_with_a_taxed_line_names_the_combination(self) -> None:
        # 1対3 はすべて対象外のときだけ書く（0009 往復 2026-12-10）
        text = self._reasons(_many([
            ("支払報酬", P10, 300000, "預り金", N, 30000), ("", "", "", "預り金", N, 20000), ("", "", "", "普通預金", N, 250000),
        ]))
        self.assertIn("借方1行・貸方3行の仕訳は、すべての行が対象外", text)

    def test_fee_with_withholding_other_combination_names_it(self) -> None:
        # 1対2 は借方1行だけが課税仕入10%のときだけ書く
        text = self._reasons(_many([("保険料", "非課税仕入", 110000, "預り金", N, 10210), ("", "", "", "普通預金", N, 99790)]))
        self.assertIn("借方1行・貸方2行の仕訳は、借方1行だけが10%の課税仕入", text)

    def test_returns_name_the_side(self) -> None:
        self.assertIn("貸方に課税仕入がある仕訳", self._reasons(_one("買掛金", N, 1100, "仕入高", P10)))
        text = self._reasons(_one("売上高", "課税売上-返還等 10%", 1100, "普通預金", N))
        self.assertIn("税区分の確認が必要です（課税売上-返還等 10%）", text)
        self.assertIn("まだ JDL への書き方を確かめていない税区分", text)

    def test_unknown_tax_category_is_named(self) -> None:
        # 輸出売上は 0009 の往復で書けるようになった（6121 の 1対1）。まだ確かめていない税区分の例
        text = self._reasons(_one("仕入高", "輸入仕入 10%", 1000, "普通預金", N))
        self.assertIn("税区分の確認が必要です（輸入仕入 10%）", text)
        self.assertIn("まだ JDL への書き方を確かめていない税区分", text)

    def test_account_not_verified_for_the_tax_is_named(self) -> None:
        text = self._reasons(_one("支払利息", "非課税仕入", 5000, "普通預金", N))
        self.assertIn("JDL の「支払利息」（9711）に非課税仕入を入れる形", text)
        self.assertNotIn("科目を合わせる", text)  # 通すためだけに別の科目を選ばせない

    def test_fractional_sales_on_other_accounts_in_b_company(self) -> None:
        text = self._reasons(_one("普通預金", N, 1105, "雑収入", S10), B)
        self.assertIn("「雑収入」（9251）", text)
        self.assertIn("端数", text)
        self.assertNotIn("6121", text)

    def test_reason_falls_back_to_generic_text_when_building_it_fails(self) -> None:
        from unittest import mock

        from accounting_converter.application import moneyforward_conversion_workflow as wf

        rows = _one("支払利息", "非課税仕入", 5000, "普通預金", N)
        with mock.patch.object(wf, "_unverified_shape_reason", side_effect=RuntimeError("boom")):
            run = table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=rows, rounding=R.FLOOR)
        self.assertIsNone(run.output)  # 止まる判定はそのまま
        self.assertIn(wf.UNVERIFIED_GENERIC_REASON, run.blocking_reasons)

    def test_common_shapes_still_write(self) -> None:
        for rows in (
            _one("事務用品費", P10, 1106, "現金", N),
            _one("保険料", "非課税仕入", 5000, "普通預金", N),
            _one("買掛金", N, 5000, "普通預金", N),
            _many([("事務用品費", P10, 1100, "現金", N, 3300), ("仕入高", P10, 2200, "", "", "")]),
        ):
            for rounding in (R.FLOOR, B):
                run = table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=rows, rounding=rounding)
                self.assertEqual((), tuple(run.blocking_reasons))


if __name__ == "__main__":
    unittest.main()
