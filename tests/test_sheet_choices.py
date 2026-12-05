"""科目対応を画面で決めるときの、シートの読み取りと書き戻し."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from accounting_converter.application import freee_target as ft
from accounting_converter.application import journal_conversion as jc
from accounting_converter.application import sample_data as sd
from accounting_converter.application import sheet_choices as sc


class SheetChoicesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = sd.write_sample(Path(self.tmp.name))
        self.sheet = jc.build_sheet(self.paths.request)
        self.rows = {row.source: row for row in sc.read_rows(self.sheet)}

    def test_rows_start_undecided_with_candidates_only_as_suggestions(self) -> None:
        row = self.rows["7399 社長車両費"]
        self.assertFalse(row.decided)
        self.assertEqual(("車両費",), row.candidates)

    def test_choices_written_back_convert_like_an_excel_sheet(self) -> None:
        choices = {row.index: sc.Choice(target, keep_name=True) for row in self.rows.values()
                   for target in [sd.SAMPLE_DECISIONS[row.source][0]]}
        text = sc.apply_choices(self.sheet, choices, sd.TARGET_ACCOUNTS)
        result = jc.convert(self.paths.request, text)
        self.assertTrue(result.complete, result.report)
        # 元の名前を残すのは、別の名前にまとめた社長車両費だけ
        self.assertEqual({("7399 社長車両費", None)}, ft.load_keep_names(text))

    def test_empty_choice_stays_undecided_and_stops(self) -> None:
        choices = {row.index: sc.Choice(sd.SAMPLE_DECISIONS[row.source][0]) for row in self.rows.values()}
        choices[self.rows["7312 会議費"].index] = sc.Choice("")
        result = jc.convert(self.paths.request, sc.apply_choices(self.sheet, choices, sd.TARGET_ACCOUNTS))
        self.assertFalse(result.complete)
        self.assertEqual(1, result.stopped)

    def test_only_listed_accounts_and_new_only_when_allowed(self) -> None:
        index = self.rows["7399 社長車両費"].index
        with self.assertRaises(ValueError):
            sc.apply_choices(self.sheet, {index: sc.Choice("一覧にない科目")}, sd.TARGET_ACCOUNTS)
        with self.assertRaises(ValueError):
            sc.apply_choices(self.sheet, {index: sc.Choice(create_new=True)}, sd.TARGET_ACCOUNTS)
        text = sc.apply_choices(self.sheet, {index: sc.Choice(create_new=True, keep_name=True)},
                                sd.TARGET_ACCOUNTS, allow_new=True)
        row = next(row for row in sc.read_rows(text) if row.index == index)
        self.assertEqual(("社長車両費", True, False), (row.target, row.create_new, row.keep_name))

    def test_tax_usage_is_shown_as_is(self) -> None:
        usage = sc.tax_usage(jc.load_entries(self.paths.request))
        self.assertEqual("仕入 10% 内税×2", usage[("7399 社長車両費", "")])
        self.assertEqual("なし×5", usage[("1111 現金", "")])


if __name__ == "__main__":
    unittest.main()
