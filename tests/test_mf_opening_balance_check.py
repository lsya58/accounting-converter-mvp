"""MF→JDL: 開始残高の仕訳かもしれない仕訳は止め、その回だけ「そのまま取り込む」と選べば進む（全体レビュー案 A 2026-12-08）.

架空データのみ。形は tests/evidence/mf_simplified_source_t1（PR 124）の開始仕訳（期首日・摘要空欄・対象外・複合）に合わせた。
"""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import mock

import accounting_converter.application.sample_mf_jdl as sample
from accounting_converter.application.moneyforward_conversion_workflow import MoneyForwardConversionWorkflow
from accounting_converter.application.opening_balance_check import find_opening_balance_candidates
from accounting_converter.domain.journal import JournalEntry, JournalLine, Side, SourceReference, TaxInfo

OPENING = sample._row("0", "2026/11/01", "普通預金", "対象外", "現金", "対象外", 500000, "")


def _entry(day: date, *, memo: str = "", tax: str = "対象外", number: str = "1") -> JournalEntry:
    ref = SourceReference("x.csv", 2, number)
    lines = [
        JournalLine(Side.DEBIT, "現金", Decimal(100), ref, tax_info=TaxInfo(category=tax) if tax else None,
                    metadata={"journal_row_description": memo}),
        JournalLine(Side.CREDIT, "資本金", Decimal(100), ref, tax_info=None, metadata={"journal_row_description": memo}),
    ]
    return JournalEntry(id=number, source_reference=ref, date=day, lines=lines)


class CandidateRuleTests(unittest.TestCase):
    def test_all_four_conditions_are_needed(self) -> None:
        first = date(2026, 4, 1)
        later = _entry(date(2026, 4, 2), number="9")
        self.assertEqual(len(find_opening_balance_candidates([_entry(first), later])), 1)
        self.assertEqual(find_opening_balance_candidates([_entry(first, memo="期首"), later]), ())  # 摘要あり
        self.assertEqual(find_opening_balance_candidates([_entry(first, tax="課税仕入 10%"), later]), ())  # 税区分あり
        self.assertEqual(find_opening_balance_candidates([_entry(date(2026, 4, 2))]), ())  # 1日でない
        # 1日でも、ファイルの最初の日付でなければ対象外（月の途中から始まるファイルの翌月1日など）
        self.assertEqual(find_opening_balance_candidates([_entry(date(2026, 3, 31), number="8"), _entry(first)]), ())

    def test_candidate_is_described_by_date_number_rows_and_total(self) -> None:
        (candidate,) = find_opening_balance_candidates([_entry(date(2026, 4, 1), number="1047")])
        self.assertEqual(candidate.label(), "2026-04-01 取引No 1047（2行・借方合計 100円）")


class WorkflowTests(unittest.TestCase):
    def _prepare(self, rows, *, acknowledged: bool):
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(sample, "SAMPLE_ROWS", rows + sample.SAMPLE_ROWS):
            session = sample.start_sample(folder)
            analysis = session.analysis
            selections = {i.source_value: i.exact_candidate or sample.MERGE_INTO for i in analysis.account_items}
            profile = session.service.save_confirmed_profile(
                company_display_name="架空",
                analysis=analysis,
                selections=selections,
                explicitly_confirmed=set(selections),
                explicitly_confirmed_tax={i.source_value for i in analysis.tax_items if i.human_confirmable},
            )
            return MoneyForwardConversionWorkflow().prepare(
                input_path=session.source, output_path=folder / "o.csv", profile=profile,
                context=session.context, company_setting_validated=True,
                opening_balance_acknowledged=acknowledged,
            ).summary

    def test_opening_like_journal_stops_with_the_reason_and_is_never_dropped(self) -> None:
        summary = self._prepare((OPENING,), acknowledged=False)
        self.assertEqual(summary.readiness.value, "BLOCKED")
        (reason,) = summary.blocking_reasons
        self.assertIn("開始残高の仕訳かもしれない仕訳があります（2026-11-01 取引No 0", reason)
        self.assertIn("この仕訳を除いた CSV", reason)
        self.assertEqual(len(summary.opening_balance_candidates), 1)

    def test_importing_as_is_is_allowed_only_when_chosen_for_this_run(self) -> None:
        summary = self._prepare((OPENING,), acknowledged=True)
        self.assertEqual(summary.blocking_reasons, ())
        self.assertTrue(summary.opening_balance_acknowledged)
        self.assertEqual(summary.simple_journal_count + summary.compound_journal_count, 6)  # 除かずに全部出す

    def test_ordinary_files_are_unchanged(self) -> None:
        summary = self._prepare((), acknowledged=False)
        self.assertEqual(summary.blocking_reasons, ())
        self.assertEqual(summary.opening_balance_candidates, ())



class ControllerChoiceIsForThisRunOnlyTests(unittest.TestCase):
    def test_choosing_another_input_or_output_clears_the_choice(self) -> None:
        from tests.test_unmigrated_view import Env

        with tempfile.TemporaryDirectory() as directory:
            controller = Env(directory).controller
            controller.set_opening_balance_acknowledged(True)
            self.assertTrue(controller.state.opening_balance_acknowledged)
            controller.select_output_file(Path(directory) / "other.csv")
            self.assertFalse(controller.state.opening_balance_acknowledged)
            controller.set_opening_balance_acknowledged(True)
            controller.select_file(None)
            self.assertFalse(controller.state.opening_balance_acknowledged)


if __name__ == "__main__":
    unittest.main()
