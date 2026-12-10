"""MF→JDL 税抜・一括比例の軽減8%: 往復で一致した分だけ書き、ほかは止まることを確かめる.

根拠: EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001（tests/evidence/mf_jdl_reduced8_0002_t1、Reo の例外決定で1回だけ）。
開けるのは README の「PASS したあとに開けるもの」だけ。
"""
from __future__ import annotations

import dataclasses
import unittest
from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.output.jdl import JdlTaxRounding
from accounting_converter.adapters.output.jdl.tax_semantics import JdlTaxSemantic
from accounting_converter.application import moneyforward_tax_excluded_evidence as ev
from accounting_converter.application.moneyforward_conversion_workflow import (
    REDUCED8_ROUNDING_REASON,
    REDUCED8_SHAPE_REASON,
)
from accounting_converter.domain.journal import JournalLine, Side, SourceReference, TaxInfo
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import ACCOUNTS, P8, P10, S8, SETTING, SUBACCOUNTS, _row

MORE_ACCOUNTS = {
    **ACCOUNTS,
    "8571": ("保険料", "保険料", "保険料"),
    "9111": ("受取利息", "受取利息", "受取利息"),
    "8621": ("消耗品費", "消耗品費", "消耗品費"),
}
SALES_SUB = (SUBACCOUNTS[1],)
PURCHASE_SUB = (("消耗品費", "テスト補助01", "0001"),)


def _run(*rows, subaccounts=(), rounding=None):
    # 補助は、その仕訳で使うものだけを科目一覧に入れる（使わない補助があると「科目一覧が更新」で止まる）
    return table.run_mf_journals(
        SETTING, (), accounts=MORE_ACCOUNTS, mf_rows=rows, subaccounts=subaccounts, rounding=rounding
    )


class Reduced8OpenTest(unittest.TestCase):
    def test_purchase_on_any_account_without_subaccount_is_written(self) -> None:
        # 3科目で一致したので科目を問わない（10% と同じ決まり）。8571 は往復に入っていない科目
        run = _run(_row("1", "2027/03/01", "保険料", P8, 1080, "現金", "対象外", 1080, "架空"))
        self.assertEqual((), run.blocking_reasons)
        line = run.output.decode("cp932").splitlines()[1].split(",")
        self.assertEqual(("8571", "仕　入", "軽減8%", "内税", "80"), (line[3], line[8], line[9], line[10], line[12]))

    def test_purchase_with_subaccount_on_the_taxed_side_stops_except_8621(self) -> None:
        # 税のある側の補助は 8621 だけ往復で一致（2026-12-09、tests/evidence/mf_jdl_batch_20261209 の a）
        run = _run(_row("1", "2027/03/01", "消耗品費", P8, 1080, "現金", "対象外", 1080, "架空", debit_sub="テスト補助01"),
                   subaccounts=PURCHASE_SUB)
        self.assertEqual((), run.blocking_reasons)
        run = _run(_row("1", "2027/03/01", "保険料", P8, 1080, "現金", "対象外", 1080, "架空", debit_sub="テスト補助01"),
                   subaccounts=(("保険料", "テスト補助01", "0001"),))
        self.assertIsNone(run.output)

    def test_sales_only_on_the_round_tripped_accounts(self) -> None:
        run = _run(_row("1", "2027/03/04", "普通預金", "対象外", 1080, "受取利息", S8, 1080, "架空"))
        self.assertIsNone(run.output)
        run = _run(_row("1", "2027/03/04", "普通預金", "対象外", 1080, "雑収入", S8, 1080, "架空"))
        self.assertEqual((), run.blocking_reasons)

    def test_sales_amount_where_floor_and_half_up_differ_only_on_6121(self) -> None:
        # 3,334 → 246.96（切捨て 246・四捨五入 247）。9251 は分かれない金額でしか確かめていない
        run = _run(_row("1", "2027/03/04", "普通預金", "対象外", 3334, "雑収入", S8, 3334, "架空"))
        self.assertIsNone(run.output)
        run = _run(_row("1", "2027/03/05", "普通預金", "対象外", 3334, "売上高", S8, 3334, "架空",
                        credit_sub="テスト売上補助01"), subaccounts=SALES_SUB)
        self.assertEqual((), run.blocking_reasons)

    def test_compound_only_in_the_round_tripped_order(self) -> None:
        reversed_order = (
            _row("1", "2027/03/06", "事務用品費", P10, 1100, "現金", "対象外", 3260, "架空"),
            _row("1", "2027/03/06", "会議費", P8, 2160, "", "", "", "架空"),
        )
        run = _run(*reversed_order)
        self.assertIsNone(run.output)
        self.assertIn(REDUCED8_SHAPE_REASON, run.blocking_reasons)
        two_reduced = (
            _row("1", "2027/03/06", "会議費", P8, 2160, "現金", "対象外", 3240, "架空"),
            _row("1", "2027/03/06", "事務用品費", P8, 1080, "", "", "", "架空"),
        )
        self.assertIsNone(_run(*two_reduced).output)

    def test_fractional_tax_needs_a_floor_company(self) -> None:
        context = table._probe_context(SETTING, accounts=MORE_ACCOUNTS)
        line = JournalLine(side=Side.DEBIT, account="会議費", amount=Decimal("3334"), source_reference=SourceReference("synthetic.csv"),
                           tax_info=TaxInfo(category=P8))
        semantic = ev.JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value
        self.assertEqual((), ev.reduced8_tax_gaps(line, "DEBIT", semantic, "8521", context))
        # 仕入の四捨五入は 0009 で確かめた（会社の端数で書く）。仕入の切上げはまだ
        half_up = dataclasses.replace(context, purchase_tax_rounding=JdlTaxRounding.HALF_UP)
        self.assertEqual((), ev.reduced8_tax_gaps(line, "DEBIT", semantic, "8521", half_up))
        ceiling = dataclasses.replace(context, purchase_tax_rounding=JdlTaxRounding.CEILING)
        self.assertEqual(
            ("EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED",),
            ev.reduced8_tax_gaps(line, "DEBIT", semantic, "8521", ceiling),
        )
        # 端数が出ない金額（1,080 → 80）は、どの端数処理でも同じなので通る
        even = dataclasses.replace(line, amount=Decimal("1080"))
        self.assertEqual((), ev.reduced8_tax_gaps(even, "DEBIT", semantic, "8521", ceiling))
        self.assertIn("切捨て", REDUCED8_ROUNDING_REASON)

    def test_half_up_company_stops_fractional_reduced8_through_the_screen_path(self) -> None:
        # 画面と同じ道すじ（analyze → 保存 → prepare → execute）で、JDL の会社の端数処理が仕入 切上げ（未確認）のとき
        fractional = _row("1", "2027/03/02", "会議費", P8, 3334, "現金", "対象外", 3334, "架空")  # 246.96
        run = _run(fractional, rounding=JdlTaxRounding.CEILING)
        self.assertIsNone(run.output)
        self.assertIn(REDUCED8_ROUNDING_REASON, run.blocking_reasons)
        # 売上の四捨五入（未確認）でも止まる
        sales = _row("1", "2027/03/02", "普通預金", "対象外", 3334, "売上高", S8, 3334, "架空")  # 246.96
        run = _run(sales, rounding=JdlTaxRounding.HALF_UP)
        self.assertIsNone(run.output)
        self.assertIn(REDUCED8_ROUNDING_REASON, run.blocking_reasons)
        # 仕入 四捨五入の会社（0009 で確かめた）では 247 を書く
        run = _run(fractional, rounding=JdlTaxRounding.HALF_UP)
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual("247", run.output.decode("cp932").splitlines()[1].split(",")[12])
        # 端数が出ない金額（11,880 → 880）は、四捨五入の会社でも通る
        even = _row("1", "2027/03/04", "普通預金", "対象外", 11880, "雑収入", S8, 11880, "架空")
        run = _run(even, rounding=JdlTaxRounding.HALF_UP)
        self.assertEqual((), run.blocking_reasons)
        line = run.output.decode("cp932").splitlines()[1].split(",")
        self.assertEqual(("9251", "売　上", "軽減8%", "外税", "880"), (line[13], line[18], line[19], line[20], line[22]))

    def test_other_sources_do_not_use_the_mf_round_trip(self) -> None:
        # 弥生などの対応（根拠IDが違う）には広げない
        line = JournalLine(side=Side.DEBIT, account="会議費", amount=Decimal("1080"), source_reference=SourceReference("synthetic.csv"),
                           tax_info=TaxInfo(category="課対仕入8%（軽）"))
        self.assertFalse(ev.is_mf_reduced8_line(line, None))
        # 軽減8%の税区分は、MF の移行の画面で確認した行（is_mf_reduced8_line）でなければ組み立てに入らない
        self.assertNotIn(JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value, ev.COMPOSABLE_TAX_IDENTITIES)
        self.assertNotIn(JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value, ev.COMPOSABLE_TAX_IDENTITIES)
        # 税のある側の補助を許すプロフィールは、MF の根拠の表（と定義・出力前の検査）からしか使わない
        src = Path(__file__).resolve().parents[1] / "src" / "accounting_converter"
        users = {
            path.relative_to(src).as_posix()
            for path in src.rglob("*.py")
            for name in ("MF_REDUCED8_PURCHASE_EXCLUDED_PROPORTIONAL_1111", "MF_REDUCED8_SALES_EXCLUDED_PROPORTIONAL_1111")
            if name in path.read_text(encoding="utf-8")
        }
        self.assertEqual({
            "adapters/output/jdl/models.py",
            "adapters/output/jdl/preflight.py",
            "application/moneyforward_tax_excluded_evidence.py",
        }, users)


if __name__ == "__main__":
    unittest.main()
