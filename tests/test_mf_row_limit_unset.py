"""MF→JDL: 振替伝票入力行数が未入力でも、16行を超える仕訳があるときだけ止める（全体レビュー 2026-12-07）. 架空データのみ."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import accounting_converter.application.sample_mf_jdl as sample
from accounting_converter.application.moneyforward_conversion_workflow import (
    ROW_LIMIT_UNSET_REASON,
    MoneyForwardConversionWorkflow,
)


def _rows(count: int):
    return tuple(
        sample._row("9", "2026/11/25", "会議費", "対象外", "現金", "対象外", 100, f"架空 {i}")
        for i in range(count)
    )


class RowLimitUnsetTests(unittest.TestCase):
    def _reasons(self, rows) -> tuple[str, ...]:
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(sample, "SAMPLE_ROWS", sample.SAMPLE_ROWS + rows):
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
            self.assertIsNone(session.context.voucher_row_limit)
            return tuple(MoneyForwardConversionWorkflow().prepare(
                input_path=session.source, output_path=folder / "o.csv", profile=profile,
                context=session.context, company_setting_validated=True,
            ).summary.blocking_reasons)

    def test_more_than_16_rows_stops_until_the_row_limit_is_entered(self) -> None:
        self.assertIn(ROW_LIMIT_UNSET_REASON, self._reasons(_rows(17)))

    def test_16_rows_or_fewer_do_not_ask_for_the_row_limit(self) -> None:
        self.assertNotIn(ROW_LIMIT_UNSET_REASON, self._reasons(_rows(16)))
        self.assertEqual(self._reasons(()), ())  # 通常の5仕訳は、行数なしでそのまま変換できる


if __name__ == "__main__":
    unittest.main()
