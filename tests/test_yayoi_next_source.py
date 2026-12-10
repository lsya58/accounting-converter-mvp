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


    def test_transitional_80_full_tax_is_not_copied_to_freee_or_jdl(self) -> None:
        # Next の「課対仕入内10%区分80%」は 1,100／税額 100（10% の全額、T2 の B6）。freee の（控80）・JDL の免80 は
        # 控除できる額（80）を持つので、そのまま写さずに止める
        t2 = (EVIDENCE / "yayoi_next_target_t2" / "next_reexport_desktop.csv").read_bytes().decode("cp932")
        lines = [line for line in t2.splitlines() if "区分80" in line]
        self.assertEqual(1, len(lines))
        self.assertIn(",課対仕入内10%区分80%,1100,100,", lines[0])
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "next80.csv"
            source.write_bytes((lines[0] + "\r\n").encode("cp932"))
            (base / "acc.txt").write_text("現金\n消耗品費\n", encoding="utf-8")
            for target, extra in (("freee", ()), ("jdl", ("--jdl-tax-method", "一括比例配分", "--jdl-rounding", "切捨て",
                                                           "--jdl-company", "税抜経理・原則課税"))):
                with self.subTest(target=target):
                    accounts = base / "acc.txt"
                    if target == "jdl":
                        accounts = base / "acc_jdl.txt"
                        accounts.write_text("1111 現金\n8661 消耗品費\n", encoding="utf-8")
                    sheet = base / f"sheet_{target}.csv"
                    code, text = _run("sheet", "--from", "yayoi_next", "--to", target, str(source),
                                      "--target-accounts", str(accounts), *extra, "--out", str(sheet))
                    self.assertEqual(code, 0, text)
                    rows = list(csv.reader(io.StringIO(sheet.read_text(encoding="utf-8-sig"))))
                    column = rows[0].index("確定する科目")
                    names = {"現金": "1111 現金", "消耗品費": "8661 消耗品費"} if target == "jdl" else {}
                    for row in rows[1:]:
                        row[column] = names.get(row[0], row[0])
                    with sheet.open("w", encoding="utf-8-sig", newline="") as handle:
                        csv.writer(handle).writerows(rows)
                    code, text = _run("convert", "--from", "yayoi_next", "--to", target, str(source),
                                      "--target-accounts", str(accounts), *extra, "--sheet", str(sheet),
                                      "--out", str(base / f"out_{target}.csv"))
                    self.assertNotEqual(code, 0, text)
                    self.assertIn("税額の意味が違います", text)
                    self.assertFalse((base / f"out_{target}.csv").exists())

    def test_only_full_tax_vendors_are_marked(self) -> None:
        deduct = ct.purchase("10", invoice=ct.Invoice.DEDUCT_80)
        self.assertTrue(ct.transitional_full_tax(ct.YAYOI_NEXT, deduct))
        for vendor in (ct.FREEE, ct.JDL):
            self.assertFalse(ct.transitional_full_tax(vendor, deduct))
        self.assertFalse(ct.transitional_full_tax(ct.YAYOI_NEXT, ct.purchase("10")))


if __name__ == "__main__":
    unittest.main()
