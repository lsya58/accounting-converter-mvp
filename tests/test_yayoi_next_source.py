"""弥生会計 Next の書き出しを変換元（--from yayoi_next）として読む."""
from __future__ import annotations

import contextlib
import csv
import io
import tempfile
import unittest
from pathlib import Path

from accounting_converter.application import journal_conversion as jc
from accounting_converter.application.yayoi_next_source import (
    TAX_INCLUDED_REASON,
    YayoiNextSourceError,
    load_yayoi_next_entries,
)
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.tools import convert_journals as tool

EVIDENCE = Path(__file__).resolve().parent / "evidence"
T1_27 = EVIDENCE / "yayoi_next_target_t1" / "next_reexport_online27.csv"
T1_25 = EVIDENCE / "yayoi_next_target_t1" / "next_reexport_desktop.csv"
T4 = EVIDENCE / "yayoi_next_target_t4"


def _request(path: Path, target: str = "mf") -> jc.ConversionRequest:
    return jc.ConversionRequest(source="yayoi_next", target=target, source_path=path, target_accounts=())


def _run(*args: str) -> tuple[int, str]:
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = tool.main(list(args))
    return code, out.getvalue()


class YayoiNextSourceTest(unittest.TestCase):
    def test_reads_25_and_27_column_exports_alike(self) -> None:
        wide = jc.load_entries(_request(T1_27))
        narrow = jc.load_entries(_request(T1_25))
        self.assertEqual(len(wide), 6)
        self.assertEqual(
            [[(l.account, l.amount, l.tax_info.category, l.tax_info.tax_amount) for l in e.lines] for e in wide],
            [[(l.account, l.amount, l.tax_info.category, l.tax_info.tax_amount) for l in e.lines] for e in narrow],
        )

    def test_tax_included_company_export_stops_the_whole_file(self) -> None:
        with self.assertRaises(jc.JournalConversionError) as caught:
            jc.load_entries(_request(T4 / "next_online27_taxincl_individual.csv"))
        self.assertEqual(str(caught.exception), TAX_INCLUDED_REASON)

    def test_taxable_line_with_zero_tax_stops_the_whole_file(self) -> None:
        with self.assertRaises(YayoiNextSourceError) as caught:
            load_yayoi_next_entries(T4 / "next_online27_restored.csv")
        # 税込のときに税額空欄で入れた E1（伝票No. 24）と E5（28）
        self.assertIn("伝票No. 24、28", str(caught.exception))

    def test_simplified_names_are_not_in_the_source_table(self) -> None:
        for name in ("課税売上内一10%", "課税売上内五10%", "課税売返内10%", "課税売上込10%", "課対仕入込10%適格"):
            self.assertIsNone(ct.lookup(ct.YAYOI_NEXT, name), name)

    def test_source_table_is_export_evidence_only(self) -> None:
        for entry in ct.TAX_NAME_TABLES[ct.YAYOI_NEXT]:
            self.assertEqual(entry.evidence, ct.EvidenceLevel.OBSERVED_EXPORT, entry.name)
            self.assertIn("yayoi_next_target", entry.evidence_ref)

    def test_next_to_yayoi_is_refused(self) -> None:
        with self.assertRaises(jc.JournalConversionError):
            jc.load_entries(_request(T1_27, target="yayoi"))

    def test_screen_source_list_is_unchanged(self) -> None:
        self.assertEqual(jc.SCREEN_SOURCES, ("yayoi", "jdl", "freee"))
        self.assertIn("yayoi_next", jc.SOURCES)

    def test_converts_t1_export_to_mf(self) -> None:
        accounts = ["現金", "消耗品費", "売上高", "会議費"]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "acc.txt").write_text("\n".join(accounts) + "\n", encoding="utf-8")
            code, _ = _run("sheet", "--from", "yayoi_next", "--to", "mf", str(T1_27),
                           "--target-accounts", str(base / "acc.txt"), "--out", str(base / "sheet.csv"))
            self.assertEqual(code, 0)
            rows = list(csv.reader((base / "sheet.csv").open(encoding="utf-8-sig")))
            column = rows[0].index("確定する科目")
            for row in rows[1:]:
                row[column] = row[0]
            with (base / "sheet_f.csv").open("w", encoding="utf-8-sig", newline="") as handle:
                csv.writer(handle).writerows(rows)
            code, text = _run("convert", "--from", "yayoi_next", "--to", "mf", str(T1_27),
                              "--target-accounts", str(base / "acc.txt"), "--sheet", str(base / "sheet_f.csv"),
                              "--mf-rounding", "切り捨て", "--out", str(base / "mf.csv"))
            self.assertEqual(code, 0, text)
            self.assertIn("変換できる仕訳 6 件・止まった仕訳 0 件", text)
            out = (base / "mf.csv").read_text(encoding="utf-8")
            self.assertIn("1,2026/11/10,消耗品費,,,,課仕 10%,,1099,", out)


if __name__ == "__main__":
    unittest.main()
