"""取込前チェック表: JDL に取り込むファイルを読み直して数える（変換・税の結果は変えない）."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from accounting_converter.application import import_check_sheet as sheet

EVIDENCE = Path("tests/evidence/freee_to_jdl_t2/freee_to_jdl_import_0002.csv")


class ImportCheckSheetTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "顧問先A_JDL取込用.csv"
        shutil.copyfile(EVIDENCE, self.output)

    def test_counts_come_from_the_written_jdl_file(self):
        summary = sheet.summarize_jdl_file(self.output)
        self.assertEqual((summary.journals, summary.rows), (3, 3))
        self.assertEqual((summary.debit_total, summary.credit_total), (Decimal(2749), Decimal(2749)))
        self.assertTrue(summary.balanced)
        by_class = {(row.tax_class, row.tax_rate, row.method): row for row in summary.tax_rows}
        purchase = by_class[("仕　入", "10%", "内税")]
        self.assertEqual((purchase.lines, purchase.amount, purchase.tax), (2, Decimal(1649), Decimal(149)))
        self.assertEqual(by_class[("売　上", "10%", "外税")].tax, Decimal(100))
        self.assertEqual(summary.tax_rows[-1].tax_class, "")          # 税区分なしは最後

    def test_multi_row_journals_are_counted_once(self):
        lines = EVIDENCE.read_bytes().decode("cp932").splitlines()
        body = [line.split(",") for line in lines[1:3]]
        body[0][0], body[1][0] = "1110", "1101"
        self.output.write_bytes(("\r\n".join([lines[0]] + [",".join(row) for row in body]) + "\r\n").encode("cp932"))
        self.assertEqual(sheet.summarize_jdl_file(self.output).journals, 1)

    def test_sheet_is_written_next_to_the_output_without_overwriting(self):
        data = sheet.CheckSheetInput(self.output, "freee → JDL", client="架空商事<b>",
                                     new_accounts=("雑費",), stopped=(("科目が決まっていない", 2),))
        first = sheet.write_sheet(data, created=datetime(2026, 12, 7, 13, 0))
        second = sheet.write_sheet(data)
        self.assertEqual(first.parent, self.output.parent)
        self.assertEqual(first.name, "JDLと見比べる確認表_顧問先A_JDL取込用.html")
        self.assertEqual(second.name, "JDLと見比べる確認表_顧問先A_JDL取込用_2.html")
        text = first.read_text(encoding="utf-8")
        for expected in ("仕訳の数", "2,749", "JDLの集計（記入）", "1件: 雑費", "科目が決まっていない",
                         "架空商事&lt;b&gt;", "2026/11/21 〜 2026/11/21", "このパソコンの中だけ"):
            self.assertIn(expected, text)
        self.assertNotIn("架空商事<b>", text)                              # 文字はすべてエスケープ

    def test_unknown_new_accounts_and_no_stops_are_said_plainly(self):
        text = sheet.render_html(sheet.summarize_jdl_file(self.output),
                                 sheet.CheckSheetInput(self.output, "Money Forward → JDL"))
        self.assertIn("この画面では数えていません", text)
        self.assertIn("すべての仕訳がこのファイルに入っています", text)

    def test_stopped_reasons_are_grouped_per_journal(self):
        csv_text = ("仕訳,止まった理由,担当,次にやること\r\n"
                    "J1,科目が決まっていない（雑費）,人,選ぶ\r\nJ1,科目が決まっていない（交際費）,人,選ぶ\r\n"
                    "J2,科目が決まっていない（雑費）,人,選ぶ\r\nJ3,摘要が長い,人,直す\r\n")
        self.assertEqual(sheet.stopped_reasons(csv_text), (("科目が決まっていない", 2), ("摘要が長い", 1)))
        self.assertEqual(sheet.stopped_from_counts(5, 3, "理由"), (("理由", 2),))
        self.assertEqual(sheet.stopped_from_counts(3, 3, "理由"), ())


if __name__ == "__main__":
    unittest.main()
