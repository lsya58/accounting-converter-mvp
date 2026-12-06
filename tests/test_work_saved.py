"""手作業が減った件数の記録（このPCの中だけ・件数と日付だけ）."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from accounting_converter.application import work_saved as ws


class WorkSavedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.log = ws.WorkLog(Path(self.tmp.name) / "app" / ws.FILE_NAME)

    def test_records_only_counts_and_sums_by_month(self) -> None:
        self.log.record("jdl→freee", 40, 90, today=date(2026, 11, 30))
        self.log.record("MF→JDL", 120, 250, today=date(2026, 12, 5))
        self.log.record("MF→JDL", 0, today=date(2026, 12, 5))  # 0件は記録しない
        totals = self.log.totals(today=date(2026, 12, 20))
        self.assertEqual(ws.Totals(160, 120, 2), totals)
        text = self.log.path.read_text(encoding="utf-8-sig")
        self.assertEqual("日付,変換,仕訳数,行数", text.splitlines()[0])
        self.assertEqual(3, len(text.splitlines()))

    def test_message_shows_the_basis_of_the_time(self) -> None:
        first = ws.saved_message(120, ws.Totals(120, 120, 1))
        self.assertIn("手で入力せずに済んだ仕訳: 120件（約60分の目安）", first)
        self.assertNotIn("これまでの合計", first)
        self.assertIn("1仕訳30秒で計算した控えめな目安", first)
        later = ws.saved_message(10, ws.Totals(1000, 250, 5))
        self.assertIn("これまでの合計 1,000件（約8.3時間）", later)
        self.assertEqual("", ws.saved_message(0, ws.Totals(0, 0, 0)))

    def test_merged_accounts_line(self) -> None:
        self.assertEqual(2, ws.merged_count([
            ("7399 社長車両費", "車両費"), ("7311 消耗品費", "消耗品費"), ("社長交際費", "交際費"), ("1111 現金", ""),
        ]))
        text = ws.saved_message(5, ws.Totals(5, 5, 1), 2, "（この会社設定の合計）")
        self.assertIn("今ある科目を選んで、新しく登録せずに済んだ科目: 2件（この会社設定の合計）", text)
        self.assertNotIn("省けた科目", ws.saved_message(5, ws.Totals(5, 5, 1)))

    def test_broken_rows_are_skipped_and_a_failed_write_still_reports(self) -> None:
        self.log.record("MF→JDL", 5, today=date(2026, 12, 1))
        with self.log.path.open("a", encoding="utf-8") as handle:
            handle.write("壊れた行\r\n")
        self.assertEqual(5, self.log.totals(today=date(2026, 12, 2)).journals)
        blocked = ws.WorkLog(Path(self.tmp.name) / "file-not-dir")
        Path(self.tmp.name, "file-not-dir").write_text("x", encoding="utf-8")
        blocked.path = blocked.path / "sub" / ws.FILE_NAME
        self.assertIn("手で入力せずに済んだ仕訳: 3件", ws.record_and_message("MF→JDL", 3, log=blocked))


if __name__ == "__main__":
    unittest.main()
