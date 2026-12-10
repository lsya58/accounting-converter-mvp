"""MF→JDL の税込の会社で、補助のない科目の 1対1 を書く（全体レビュー 2026-12-08 の A 案）.

- 会社の種類ごとの往復だけを根拠にする: 0003（原則・税込・個別、TIM 28件）と 0008（簡易・税込、TIS 34件）
- 足すのは、その往復で一致した 税区分×側 だけ（0003 は非課税売上を確かめていない）
- 税込の会社で、補助のある科目に売上を入れる形は理由を示して止める
- 画面（科目一覧の読込 → 設定の保存）と同じ道すじで作った設定で確かめる。すべて架空データ
"""
from __future__ import annotations

import csv
import io
import unittest
from dataclasses import replace

from accounting_converter.adapters.output.jdl.preflight import (
    TAX_INCLUDED_MULTIGROUP_EVIDENCE_ID,
    TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID,
    TAX_INCLUDED_SIMPLIFIED_EVIDENCE_ID,
)
from accounting_converter.application import moneyforward_conversion_workflow as wf
from accounting_converter.domain.journal import Side
from accounting_converter.tools import jdl_company_route_table as table

STANDARD = next(item for item in table.SETTINGS if item.label == "税込・原則・個別対応")
SIMPLIFIED = next(item for item in table.SETTINGS if item.label == "税込・簡易")
PROBES = {journal[0]: journal for journal in table.PROBE_JOURNALS}


def _rows(output: bytes) -> list[list[str]]:
    rows = [row for row in csv.reader(io.StringIO(output.decode("cp932"), newline="")) if row]
    return rows[1:]  # 1行目は見出し


def _tax_cells(row: list[str]) -> tuple[str, ...]:
    # 借方 課区・税区・税入力方法・消費税、貸方 課区・税区・税入力方法・消費税
    return (row[8], row[9], row[10], row[12], row[18], row[19], row[20], row[22])


class TaxIncludedNoSubaccountTests(unittest.TestCase):
    def test_standard_company_writes_each_tim_category(self) -> None:
        expected = {
            "課税仕入10%": ("仕　入", "10%", "", "", "", "", "", ""),
            "課税仕入 軽減8%": ("仕　入", "軽減8%", "", "", "", "", "", ""),
            "課税売上10%": ("", "", "", "", "売　上", "10%", "", ""),
            "課税売上 軽減8%": ("", "", "", "", "売　上", "軽減8%", "", ""),
            "非課税仕入": ("非仕入", "", "", "", "", "", "", ""),
            "対象外どうし": ("", "", "", "", "", "", "", ""),
        }
        for label, cells in expected.items():
            with self.subTest(label=label):
                run = table.run_mf_journals(STANDARD, (PROBES[label],))
                self.assertEqual((), run.blocking_reasons)
                self.assertEqual(cells, _tax_cells(_rows(run.output)[0]))

    def test_standard_company_writes_non_taxable_sales_only_on_round_tripped_accounts(self) -> None:
        # 0003 の TIM には非課税売上がなかった。2026-12-10 の 0003 の往復（9111・9251）で一致した科目だけ書く
        run = table.run_mf_journals(STANDARD, (PROBES["非課税売上"],))
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual(("", "", "", "", "非売上", "", "", ""), _tax_cells(_rows(run.output)[0]))
        journal = ("非課税 売上高", "普通預金", "対象外", "売上高", "非課税売上")
        run = table.run_mf_journals(STANDARD, (journal,))
        self.assertIsNone(run.output)
        self.assertIn(wf.INCLUDED_NONSALE_ACCOUNT_REASON, run.blocking_reasons)

    def test_simplified_company_writes_each_tis_category_with_the_main_business(self) -> None:
        run = table.run_mf_journals(SIMPLIFIED, table.PROBE_JOURNALS)
        self.assertEqual((), run.blocking_reasons)
        rows = _rows(run.output)
        self.assertEqual(len(table.PROBE_JOURNALS), len(rows))  # 1ファイルに混ぜても書ける（0008 の 34件と同じ）
        cells = [_tax_cells(row) for row in rows]
        self.assertIn(("", "", "", "", "売一種", "10%", "", ""), cells)
        self.assertIn(("", "", "", "", "売一種", "軽減8%", "", ""), cells)
        self.assertIn(("", "", "", "", "非売上", "", "", ""), cells)

    def test_simplified_mf_business_category_is_carried_as_is(self) -> None:
        # MF の簡易課税の事業者は「課税売上 10% 五種」と書き出す（PR 125）。元の事業区分の売五種のまま
        journal = ("五種", "普通預金", "対象外", "売上高", "課税売上 10% 五種")
        run = table.run_mf_journals(SIMPLIFIED, (journal,))
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual(("", "", "", "", "売五種", "10%", "", ""), _tax_cells(_rows(run.output)[0]))

    def test_sales_on_an_account_with_subaccounts_stop_with_a_reason(self) -> None:
        for setting in (STANDARD, SIMPLIFIED):
            for label in ("課税売上10%", "課税売上 軽減8%"):
                with self.subTest(setting=setting.label, label=label):
                    run = table.run_mf_journals(setting, (PROBES[label],), subaccounts=(("売上高", "補助甲"),))
                    self.assertIsNone(run.output)
                    self.assertIn(wf.INCLUDED_SALES_SUBACCOUNT_REASON, run.blocking_reasons)

    def test_company_evidence_is_used_only_for_its_own_company_kind(self) -> None:
        standard = table._probe_context(STANDARD)
        simplified = table._probe_context(SIMPLIFIED)
        self.assertEqual(TAX_INCLUDED_MULTIGROUP_EVIDENCE_ID,
                         wf._included_company_route(standard, Side.CREDIT, "課税売上 10%", False)[1])
        self.assertEqual(TAX_INCLUDED_SIMPLIFIED_EVIDENCE_ID,
                         wf._included_company_route(simplified, Side.CREDIT, "課税売上 10%", False)[1])
        self.assertEqual(TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID,
                         wf._included_company_route(standard, Side.CREDIT, "非課税売上", False)[1])
        self.assertIsNone(wf._included_company_route(standard, Side.CREDIT, "非課税売上", True))
        self.assertIsNone(wf._included_company_route(standard, Side.CREDIT, "課税売上 10%", True))
        self.assertIsNone(wf._included_company_route(standard, Side.DEBIT, "課税売上 10%", False))
        # 税込・原則でも、個別対応と確かめていない会社（一括比例など）には使わない
        from accounting_converter.adapters.output.jdl.models import JdlInputTaxCreditMethod

        proportional = replace(standard, input_tax_credit_method=JdlInputTaxCreditMethod.PROPORTIONAL)
        self.assertIsNone(wf._included_company_route(proportional, Side.DEBIT, "課税仕入 10%", False))
        # 税抜の会社には使わない
        excluded = table._probe_context(next(item for item in table.SETTINGS if item.label == "税抜・原則・一括比例配分"))
        self.assertIsNone(wf._included_company_route(excluded, Side.DEBIT, "課税仕入 10%", False))

    def test_a_mapping_confirmed_for_the_other_company_kind_is_refused(self) -> None:
        # 0003 の会社で、税区分の確認が 0008 の根拠（簡易）になっていたら止める（逆も同じ）
        from accounting_converter.application.moneyforward_conversion_workflow import _saved_evidence_id

        standard = table._probe_context(STANDARD)
        self.assertNotEqual(TAX_INCLUDED_SIMPLIFIED_EVIDENCE_ID, _saved_evidence_id("課税売上 10%", standard))
        simplified = table._probe_context(SIMPLIFIED)
        self.assertNotEqual(TAX_INCLUDED_MULTIGROUP_EVIDENCE_ID, _saved_evidence_id("課税売上 10%", simplified))


if __name__ == "__main__":
    unittest.main()
