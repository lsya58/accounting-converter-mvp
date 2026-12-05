"""弥生（仕訳日記帳 汎用形式）→ freee 取込用CSV、架空データのみ."""
from __future__ import annotations

import contextlib
import csv
import io
import tempfile
import unittest
from pathlib import Path

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.tools import yayoi_to_freee as tool
from tests.test_yayoi_journal_report_parser import build, detail, write

OUT = "対象外"


def details(calculation_override=None):
    rows = [
        detail("令和08年05月10日", 1, debit=("消耗品費", "", "課対仕入10%", 1100, 100), credit=("現金", "", OUT, 1100, None),
               description="架空 文具", number=1, invoice="適格", credit_ratio="100%"),
        detail("令和08年05月11日", 2, debit=("現金", "", OUT, 2200, None), credit=("売上高", "", "課税売上10%", 2200, 200),
               description="架空 売上", number=2),
        detail("令和08年05月12日", 3, debit=("会議費", "", "課対仕入8%（軽）", 1080, 80), credit=("現金", "", OUT, 1080, None),
               description="架空 弁当", number=3, invoice="適格", credit_ratio="100%"),
    ]
    if calculation_override:
        from accounting_converter.adapters.input.yayoi.journal_report_parser import HEADER
        rows[0][HEADER.index("借方税計算区分")] = calculation_override
    return rows


class YayoiToFreeeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.accounts = self.dir / "freee.txt"
        self.accounts.write_text("消耗品費\n会議費\n現金\n売上高\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_tool(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def confirm_all(self, sheet: Path) -> Path:
        text = sheet.read_text(encoding="utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        for row in rows[1:]:
            row[9] = row[0]
        filled = self.dir / "filled.csv"
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(rows)
        filled.write_text("﻿" + buffer.getvalue(), encoding="utf-8")
        return filled

    def test_yayoi_names_translate_to_observed_freee_names(self) -> None:
        cases = {
            "課対仕入10%｜適格｜100%": "課対仕入10%",
            "課対仕入8%（軽）｜適格｜100%": "課対仕入8%（軽）",
            "課税売上10%": "課税売上10%",
            "対象外": "対象外",
        }
        for source, expected in cases.items():
            self.assertEqual(expected, ct.translate(ct.YAYOI, source, ct.FREEE).name, source)
        # 経過措置80% など、表にない組合せは訳さない（止める）。
        self.assertIsNone(ct.translate(ct.YAYOI, "課対仕入10%｜区分記載｜80%", ct.FREEE))
        self.assertIsNone(ct.translate(ct.YAYOI, "課対仕入10%", ct.FREEE))

    def test_sheet_then_convert(self) -> None:
        source = write(self.dir, build(details()))
        sheet = self.dir / "sheet.csv"
        code, out, _ = self.run_tool("sheet", str(source), "--freee-accounts", str(self.accounts), "--out", str(sheet))
        self.assertEqual(0, code)
        self.assertIn("候補は提案", out)
        # 未確定のまま変換すると止まり、ファイルは作らない。
        target = self.dir / "freee.csv"
        code, out, _ = self.run_tool("convert", str(source), "--freee-accounts", str(self.accounts),
                                     "--sheet", str(sheet), "--out", str(target))
        self.assertEqual(1, code)
        self.assertIn("すべてを1つのファイルにはしません", out)
        self.assertFalse(target.exists())
        # 人が確定すると変換できる。
        filled = self.confirm_all(sheet)
        code, out, _ = self.run_tool("convert", str(source), "--freee-accounts", str(self.accounts),
                                     "--sheet", str(filled), "--out", str(target))
        self.assertEqual(0, code, out)
        self.assertIn("税額自動計算なし", out)
        rows = list(csv.reader(io.StringIO(target.read_text(encoding="utf-8"))))
        self.assertEqual(list(fg.HEADER), rows[0])
        taxes = [(r[4], r[15], r[16], r[17]) for r in rows[1:]]
        self.assertIn(("消耗品費", "1100", "課対仕入10%", "100"), taxes)
        self.assertIn(("会議費", "1080", "課対仕入8%（軽）", "80"), taxes)
        self.assertIn(("売上高", "2200", "課税売上10%", "200"), [(r[18], r[29], r[30], r[31]) for r in rows[1:]])
        # 2回目は上書きしない。
        code, _, err = self.run_tool("convert", str(source), "--freee-accounts", str(self.accounts),
                                     "--sheet", str(filled), "--out", str(target))
        self.assertEqual(2, code)
        self.assertIn("上書き", err)

    def test_tax_exclusive_source_line_stops(self) -> None:
        source = write(self.dir, build(details("外税")))
        sheet = self.dir / "sheet.csv"
        self.run_tool("sheet", str(source), "--freee-accounts", str(self.accounts), "--out", str(sheet))
        target = self.dir / "freee.csv"
        code, out, _ = self.run_tool("convert", str(source), "--freee-accounts", str(self.accounts),
                                     "--sheet", str(self.confirm_all(sheet)), "--out", str(target))
        self.assertEqual(1, code)
        self.assertIn("内税」ではありません", out)
        self.assertFalse(target.exists())

    def test_unreadable_source_stops_without_partial_output(self) -> None:
        source = write(self.dir, build(details(), report="総勘定元帳"))
        code, _, err = self.run_tool("sheet", str(source), "--freee-accounts", str(self.accounts),
                                     "--out", str(self.dir / "s.csv"))
        self.assertEqual(2, code)
        self.assertIn("一部だけの変換はしません", err)


if __name__ == "__main__":
    unittest.main()
