"""新しい変換の矢印（JDL→freee、弥生→MF、JDL→MF）。架空データのみ."""
from __future__ import annotations

import contextlib
import csv
import io
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.output.moneyforward import journal_import as mfi
from accounting_converter.application.jdl_source import JdlSourceError, load_jdl_entries
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.profiles.jdl_official import jdl_ibex_cashbook_official_journal_import_spec
from accounting_converter.tools import convert_journals as tool
from tests.test_yayoi_journal_report_parser import build, detail, write

HEADER = jdl_ibex_cashbook_official_journal_import_spec().column_names


def jdl_row(flag, voucher, day, debit=None, credit=None, description="", extra=None):
    """debit/credit: (code, name, 課区, 税区, 税入力方法, 金額, 消費税[, 補助コード, 補助名])."""
    row = [""] * 30
    row[0], row[1], row[2] = flag, voucher, day
    for base, side in ((3, debit), (13, credit)):
        if side is None:
            continue
        code, name, scope, cat, method, amount, tax, *sub = side
        row[base:base + 10] = [code, name, name, *(sub or ["", ""]), scope, cat, method, str(amount), str(tax)]
    row[23] = description
    for position, value in (extra or {}).items():
        row[position - 1] = value
    return row


def jdl_text(rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    return buffer.getvalue().encode("cp932")


CASH = ("1111", "現金", "", "", "", None, 0)


def side(base, amount, tax=0):
    code, name, scope, cat, method, _, _ = base
    return (code, name, scope, cat, method, amount, tax)


PURCHASE10 = ("7311", "消耗品費", "仕　入", "10%", "内税", None, None)
PURCHASE8 = ("7312", "会議費", "仕　入", "軽減8%", "内税", None, None)
SALES10 = ("6111", "売上高", "売　上", "10%", "外税", None, None)


def jdl_rows():
    return [
        jdl_row("1111", "1", "20261110", debit=side(PURCHASE10, 1099, 99), credit=side(CASH, 1099), description="架空 文具"),
        jdl_row("1111", "2", "20261110", debit=side(CASH, 3300), credit=side(SALES10, 3300, 300), description="架空 売上"),
        # 複合 2D1C: 行ごとの摘要
        jdl_row("1110", "3", "20261111", debit=side(PURCHASE10, 1100, 100), credit=side(CASH, 2180), description="架空 複合1"),
        jdl_row("1101", "3", "20261111", debit=side(PURCHASE8, 1080, 80), description="架空 複合2"),
    ]


class ToolCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def accounts(self, *names: str) -> Path:
        path = self.dir / "accounts.txt"
        path.write_text("\n".join(names) + "\n", encoding="utf-8")
        return path

    def run_tool(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def fill(self, sheet: Path, mapping: dict[str, str]) -> Path:
        rows = list(csv.reader(io.StringIO(sheet.read_text(encoding="utf-8-sig"))))
        for row in rows[1:]:
            row[9] = mapping.get(row[0], "")
        filled = self.dir / f"filled_{sheet.stem}.csv"
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(rows)
        filled.write_text("﻿" + buffer.getvalue(), encoding="utf-8")
        return filled


JDL_MAP = {"1111 現金": "現金", "7311 消耗品費": "消耗品費", "7312 会議費": "会議費", "6111 売上高": "売上高"}


class JdlSourceTest(ToolCase):
    def source(self, rows) -> Path:
        path = self.dir / "jdl.csv"
        path.write_bytes(jdl_text(rows))
        return path

    def test_normalized_names_rows_and_tax(self) -> None:
        entries = load_jdl_entries(self.source(jdl_rows()), tax_method="一括比例配分")
        self.assertEqual(3, len(entries))
        line = entries[0].lines[0]
        self.assertEqual("7311 消耗品費", line.account)
        self.assertEqual("仕　入｜10%｜内税", line.tax_info.category)
        self.assertEqual("｜｜", entries[0].lines[1].tax_info.category)
        self.assertEqual(ct.OUT_OF_SCOPE, ct.lookup(ct.JDL, "｜｜").tax)

    def test_individual_method_and_transaction_account_column_stop(self) -> None:
        with self.assertRaisesRegex(JdlSourceError, "対応"):
            load_jdl_entries(self.source(jdl_rows()), tax_method="簡易課税")
        rows = jdl_rows()
        rows[0][24] = "1234"
        with self.assertRaisesRegex(JdlSourceError, "取引科目"):
            load_jdl_entries(self.source(rows), tax_method="一括比例配分")

    def test_real_export_preamble_is_read(self) -> None:
        """JDL 35.5 の書き出しは見出しの前に1列のコメント行と空行が付く（coverage_jdl_pc3*、2026-12-06）."""
        path = self.dir / "jdl_export.csv"
        preamble = "// 0002 架空会社 令和 9年 3月31日決算\r\n// 出力期間 ： 20260401 ～ 20270331 \r\n\r\n".encode("cp932")
        path.write_bytes(preamble + jdl_text(jdl_rows()))
        self.assertEqual(3, len(load_jdl_entries(path, tax_method="一括比例配分")))

    def test_simplified_and_tax_inclusive_company_files_stop_whole(self) -> None:
        rows = jdl_rows()
        rows[1][18] = "売五種"  # 簡易課税の会社の売上の課区（0004 の実機の書き出し）
        with self.assertRaisesRegex(JdlSourceError, "簡易課税"):
            load_jdl_entries(self.source(rows), tax_method="一括比例配分")
        rows = jdl_rows()
        rows[0][10], rows[0][12] = "", "0"  # 税込経理の会社: 税入力方法が空欄・消費税 0（0003）
        with self.assertRaisesRegex(JdlSourceError, "税込経理"):
            load_jdl_entries(self.source(rows), tax_method="一括比例配分")

    def test_individual_method_real_export(self) -> None:
        """JDL 0007（原則・個別対応・税抜・切捨て）の実機の書き出し: 用途区分は課区（仕　入／仕非売／仕共通）."""
        path = Path(__file__).parent / "evidence" / "jdl_individual_source_t1" / "jdl_0007_reexport.csv"
        entries = load_jdl_entries(path, tax_method="個別対応方式")
        codes = [ct.lookup(ct.JDL, e.lines[0].tax_info.category).tax for e in entries]
        self.assertEqual(
            [ct.Allocation.TAXABLE, ct.Allocation.NON_TAXABLE, ct.Allocation.COMMON] * 2,
            [tax.allocation for tax in codes],
        )
        # 一括比例配分と申告したのに 仕非売・仕共通 がある → 全体を止める
        with self.assertRaisesRegex(JdlSourceError, "個別対応方式の課区"):
            load_jdl_entries(path, tax_method="一括比例配分")

    def test_individual_to_freee_all_allocations(self) -> None:
        path = Path(__file__).parent / "evidence" / "jdl_individual_source_t1" / "jdl_0007_reexport.csv"
        accounts = self.accounts("現金", "事務用品費")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "jdl", "--to", "freee", str(path), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "個別対応方式")
        code, _, err = self.run_tool("sheet", *common, "--out", str(sheet))
        self.assertEqual(0, code, err)
        filled = self.fill(sheet, {"1111 現金": "現金", "8661 事務用品費": "事務用品費"})
        out = self.dir / "freee.csv"
        code, report, err = self.run_tool("convert", *common, "--sheet", str(filled), "--out", str(out))
        self.assertEqual(0, code, report + err)
        text = out.read_text(encoding="utf-8")
        # freee で取込を確かめた名前（tests/evidence/freee_individual_reduced8_t1 ほか）
        for name in ("課対仕入10%", "非対仕入10%", "共対仕入10%", "課対仕入8%（軽）", "共対仕入8%（軽）", "非対仕入8%（軽）"):
            self.assertIn(name, text)

    def test_jdl_to_freee_round(self) -> None:
        source = self.source(jdl_rows())
        accounts = self.accounts("現金", "消耗品費", "会議費", "売上高")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "jdl", "--to", "freee", str(source), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "一括比例配分")
        code, _, err = self.run_tool("sheet", *common, "--out", str(sheet))
        self.assertEqual(0, code, err)
        out = self.dir / "freee.csv"
        code, report, _ = self.run_tool("convert", *common, "--sheet", str(self.fill(sheet, JDL_MAP)), "--out", str(out))
        self.assertEqual(0, code, report)
        rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
        self.assertEqual(5, len(rows))  # header + 4 physical rows
        self.assertEqual(["消耗品費", "1099", "課対仕入10%", "99"], [rows[1][4], rows[1][15], rows[1][16], rows[1][17]])
        self.assertEqual(["売上高", "3300", "課税売上10%", "300"], [rows[2][18], rows[2][29], rows[2][30], rows[2][31]])
        self.assertEqual(["1080", "課対仕入8%（軽）", "80", ""], [rows[4][15], rows[4][16], rows[4][17], rows[4][18]])
        self.assertEqual(rows[3][2], rows[4][2])
        self.assertEqual("架空 複合2", rows[4][-1])

    def test_jdl_to_freee_stops_on_unobserved_tax_and_hidden_tax(self) -> None:
        rows = jdl_rows()
        rows[0] = jdl_row("1111", "1", "20261110", debit=("7311", "消耗品費", "仕　入", "10%免50", "内税", 1100, 50),
                          credit=side(CASH, 1100))
        rows[1] = jdl_row("1111", "2", "20261110", debit=("7311", "消耗品費", "", "", "", 1100, 100),
                          credit=side(CASH, 1100))
        source = self.source(rows)
        accounts = self.accounts("現金", "消耗品費", "会議費", "売上高")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "jdl", "--to", "freee", str(source), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "全額控除")
        self.run_tool("sheet", *common, "--out", str(sheet))
        out = self.dir / "freee.csv"
        code, report, _ = self.run_tool("convert", *common, "--sheet", str(self.fill(sheet, JDL_MAP)), "--out", str(out))
        self.assertEqual(1, code)
        self.assertFalse(out.exists())
        self.assertIn("実機でまだ確認していません", report)
        self.assertIn("税額が消えます", report)

    def test_jdl_transitional_and_nontaxable_to_freee(self) -> None:
        # JDL 0002 で取り込んだ 10%免80・非仕入（coverage_jdl_pc3）→ freee の取込で一致した名前（共通Probe 9501–9539）
        rows = jdl_rows()
        rows[0] = jdl_row("1111", "1", "20261110", debit=("7311", "消耗品費", "仕　入", "10%免80", "内税", 1100, 80),
                          credit=side(CASH, 1100))
        rows[1] = jdl_row("1111", "2", "20261110", debit=("7311", "消耗品費", "非仕入", "", "", 1000, 0),
                          credit=side(CASH, 1000))
        source = self.source(rows)
        accounts = self.accounts("現金", "消耗品費", "会議費", "売上高")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "jdl", "--to", "freee", str(source), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "一括比例配分")
        self.run_tool("sheet", *common, "--out", str(sheet))
        out = self.dir / "freee.csv"
        code, report, _ = self.run_tool("convert", *common, "--sheet", str(self.fill(sheet, JDL_MAP)), "--out", str(out))
        self.assertEqual(0, code, report)
        rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
        self.assertEqual(["1100", "課対仕入（控80）10%", "80"], [rows[1][15], rows[1][16], rows[1][17]])
        self.assertEqual(["1000", "非課仕入"], [rows[2][15], rows[2][16]])

    def test_jdl_to_mf(self) -> None:
        source = self.source(jdl_rows())
        accounts = self.accounts("現金", "消耗品費", "会議費", "売上高")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "jdl", "--to", "mf", str(source), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "一括比例配分")
        code, _, err = self.run_tool("sheet", *common, "--out", str(sheet))
        self.assertEqual(0, code, err)
        out = self.dir / "mf.csv"
        code, report, err = self.run_tool(
            "convert", *common, "--sheet", str(self.fill(sheet, JDL_MAP)), "--out", str(out), "--mf-rounding", "切り捨て"
        )
        self.assertEqual(0, code, report + err)
        rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
        self.assertEqual(mfi.HEADER, tuple(rows[0]))
        self.assertEqual(["1", "2026/11/10", "消耗品費", "", "", "", "課仕 10%", "", "1099", ""], rows[1][:10])
        self.assertEqual("課売 10%", rows[2][14])
        self.assertEqual(["3", "3", "課仕 (軽)8%"], [rows[3][0], rows[4][0], rows[4][6]])


EVIDENCE = Path(__file__).resolve().parent / "evidence" / "jdl_to_freee_t3"


class JdlToFreeeEvidenceTest(ToolCase):
    def test_evidence_output_is_reproduced_byte_for_byte(self) -> None:
        out = self.dir / "out.csv"
        code, report, err = self.run_tool(
            "convert", "--from", "jdl", "--to", "freee", str(EVIDENCE / "jdl_source_cp932.csv"),
            "--target-accounts", str(EVIDENCE / "freee_accounts.txt"), "--jdl-tax-method", "一括比例配分",
            "--sheet", str(EVIDENCE / "account_sheet_filled.csv"), "--out", str(out), "--first-number", "9301",
        )
        self.assertEqual(0, code, report + err)
        self.assertEqual((EVIDENCE / "freee_output_utf8.csv").read_bytes(), out.read_bytes())


MF_EVIDENCE = Path(__file__).resolve().parent / "evidence" / "mf_target_writer_t2"


class JdlToMfEvidenceTest(ToolCase):
    def test_evidence_output_is_reproduced_byte_for_byte(self) -> None:
        out = self.dir / "out.csv"
        code, report, err = self.run_tool(
            "convert", "--from", "jdl", "--to", "mf", str(MF_EVIDENCE / "jdl_source_cp932.csv"),
            "--target-accounts", str(MF_EVIDENCE / "mf_accounts.txt"), "--jdl-tax-method", "一括比例配分",
            "--sheet", str(MF_EVIDENCE / "account_sheet_filled.csv"), "--out", str(out),
            "--first-number", "9401", "--mf-rounding", "切り捨て",
        )
        self.assertEqual(0, code, report + err)
        self.assertEqual((MF_EVIDENCE / "mf_output_utf8.csv").read_bytes(), out.read_bytes())


YAYOI_MF_EVIDENCE = Path(__file__).resolve().parent / "evidence" / "yayoi_to_mf_t3"


class YayoiToMfEvidenceTest(ToolCase):
    def test_evidence_output_is_reproduced_byte_for_byte(self) -> None:
        out = self.dir / "out.csv"
        code, report, err = self.run_tool(
            "convert", "--from", "yayoi", "--to", "mf", str(YAYOI_MF_EVIDENCE / "yayoi_source.txt"),
            "--target-accounts", str(YAYOI_MF_EVIDENCE / "mf_accounts.txt"),
            "--sheet", str(YAYOI_MF_EVIDENCE / "account_sheet_filled.csv"), "--out", str(out),
            "--first-number", "9501", "--mf-rounding", "切り捨て",
        )
        self.assertEqual(0, code, report + err)
        self.assertEqual((YAYOI_MF_EVIDENCE / "mf_output_utf8.csv").read_bytes(), out.read_bytes())


class MfTargetTest(ToolCase):
    def test_mf_tax_gate(self) -> None:
        self.assertEqual(99, mfi.mf_computed_tax(1099, "10", "切り捨て"))
        self.assertEqual(79, mfi.mf_computed_tax(1079, "8", "切り捨て"))
        with self.assertRaises(mfi.MfJournalImportError):
            mfi.mf_computed_tax(1099, "10", "四捨五入")

    def test_yayoi_to_mf_and_tax_change_stops(self) -> None:
        OUT = "対象外"
        good = [
            detail("令和08年05月10日", 1, debit=("消耗品費", "", "課対仕入10%", 1100, 100), credit=("現金", "", OUT, 1100, None),
                   description="架空 文具", number=1, invoice="適格", credit_ratio="100%"),
            detail("令和08年05月11日", 2, debit=("現金", "", OUT, 2200, None), credit=("売上高", "", "課税売上10%", 2200, 200),
                   description="架空 売上", number=2),
        ]
        source = write(self.dir, build(good))
        accounts = self.accounts("現金", "消耗品費", "売上高")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "yayoi", "--to", "mf", str(source), "--target-accounts", str(accounts))
        code, _, err = self.run_tool("sheet", *common, "--out", str(sheet))
        self.assertEqual(0, code, err)
        filled = self.fill(sheet, {"現金": "現金", "消耗品費": "消耗品費", "売上高": "売上高"})
        out = self.dir / "mf.csv"
        code, report, err = self.run_tool("convert", *common, "--sheet", str(filled), "--out", str(out))
        self.assertEqual(2, code)
        self.assertIn("--mf-rounding", err)
        code, report, err = self.run_tool(
            "convert", *common, "--sheet", str(filled), "--out", str(out), "--mf-rounding", "切り捨て"
        )
        self.assertEqual(0, code, report + err)
        rows = list(csv.reader(io.StringIO(out.read_text(encoding="utf-8"))))
        self.assertEqual(["課仕 10%", "", "1100"], rows[1][6:9])
        # 元の税額が MF の計算（切り捨て）と違うと止まる: 1,099 円に税額 100（切上げ）
        bad = [detail("令和08年05月10日", 1, debit=("消耗品費", "", "課対仕入10%", 1099, 100), credit=("現金", "", OUT, 1099, None),
                      description="架空 端数", number=1, invoice="適格", credit_ratio="100%")]
        bad_dir = self.dir / "bad"
        bad_dir.mkdir()
        source = write(bad_dir, build(bad))
        out2 = self.dir / "mf2.csv"
        code, report, _ = self.run_tool(
            "convert", "--from", "yayoi", "--to", "mf", str(source), "--target-accounts", str(accounts),
            "--sheet", str(filled), "--out", str(out2), "--mf-rounding", "切り捨て",
        )
        self.assertEqual(1, code)
        self.assertFalse(out2.exists())
        self.assertIn("MF の計算結果が元の税額と違う", report)
        self.assertIn("元100円→MF99円", report)

    def test_mf_refuses_unknown_accounts_and_long_description(self) -> None:
        OUT = "対象外"
        rows = [detail("令和08年05月11日", 2, debit=("現金", "", OUT, 2200, None), credit=("売上高", "", "課税売上10%", 2200, 200),
                       description="あ" * 201, number=2)]
        source = write(self.dir, build(rows))
        accounts = self.accounts("現金", "売上高")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "yayoi", "--to", "mf", str(source), "--target-accounts", str(accounts))
        self.run_tool("sheet", *common, "--out", str(sheet))
        unknown = self.fill(sheet, {"現金": "現金", "売上高": "雑収入"})
        out = self.dir / "mf.csv"
        code, _, err = self.run_tool("convert", *common, "--sheet", str(unknown), "--out", str(out), "--mf-rounding", "切り捨て")
        self.assertEqual(2, code)
        self.assertIn("先に MF で科目を作ってください", err)
        filled = self.fill(sheet, {"現金": "現金", "売上高": "売上高"})
        code, report, _ = self.run_tool("convert", *common, "--sheet", str(filled), "--out", str(out), "--mf-rounding", "切り捨て")
        self.assertEqual(1, code)
        self.assertIn("200 文字", report)


class YayoiTargetTest(ToolCase):
    """→ 弥生（弥生インポート形式）: 公式の記述形式だけが根拠。検証用（probe）のときだけ出力する."""

    def run_jdl_to_yayoi(self, *extra: str, rows=None):
        source = self.dir / "jdl.csv"
        source.write_bytes(jdl_text(rows or jdl_rows()))
        accounts = self.accounts("現金", "消耗品費", "会議費", "売上高")
        sheet = self.dir / "sheet.csv"
        common = ("--from", "jdl", "--to", "yayoi", str(source), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "一括比例配分")
        self.run_tool("sheet", *common, "--out", str(sheet))
        filled = self.fill(sheet, JDL_MAP)
        out = self.dir / "yayoi.txt"
        if out.exists():
            out.unlink()
        code, report, err = self.run_tool("convert", *common, "--sheet", str(filled), "--out", str(out), *extra)
        return code, report, err, out

    def test_not_written_without_probe(self) -> None:
        code, report, err, out = self.run_jdl_to_yayoi("--yayoi-accounting", "税抜経理", "--yayoi-tax-system", "一般課税")
        self.assertEqual(1, code, err)
        self.assertFalse(out.exists())
        self.assertIn("弥生への取込は、まだ実機で確認していません", report)

    def test_accounting_method_is_required(self) -> None:
        code, _, err, out = self.run_jdl_to_yayoi("--probe-unverified-target")
        self.assertEqual(2, code)
        self.assertIn("経理方式", err)

    def test_probe_output_follows_the_official_layout(self) -> None:
        code, report, err, out = self.run_jdl_to_yayoi("--yayoi-accounting", "税抜経理", "--yayoi-tax-system", "一般課税", "--probe-unverified-target")
        self.assertEqual(0, code, report + err)
        raw = out.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        rows = list(csv.reader(io.StringIO(raw.decode("cp932"))))
        self.assertTrue(all(len(row) == 25 for row in rows))
        self.assertEqual(4, len(rows))  # ヘッダーなし、4物理行
        self.assertEqual(["2000", "1", "", "2026/11/10", "消耗品費", "", "", "課対仕入内10%適格", "1099", "99",
                          "現金", "", "", "対象外", "1099", "0"], rows[0][:16])
        self.assertEqual(["課税売上内10%", "3300", "300"], rows[1][13:16])
        self.assertEqual(["2110", "2101"], [rows[2][0], rows[3][0]])
        self.assertEqual(["3", "3"], [rows[2][19], rows[3][19]])
        self.assertEqual(["課対仕入内軽減8%適格", "1080", "80"], rows[3][7:10])
        self.assertEqual(["", "", "", "対象外", "0", "0"], rows[3][10:16])
        self.assertEqual(["0", "0", "no"], rows[0][22:25])
        # 既存の弥生インポート形式の読み取り（実データで観測した形）で読み戻せ、金額・税額・税区分・行の並びが保たれる
        from accounting_converter.adapters.input.yayoi.import_format_parser import YayoiImportFormatParser

        parsed = YayoiImportFormatParser().diagnose(out)
        self.assertTrue(parsed.ok, parsed.issues)
        self.assertEqual(3, len(parsed.entries))
        back = [(line.account, line.amount, line.tax_info.category if line.tax_info else None,
                 line.tax_info.tax_amount if line.tax_info else None)
                for entry in parsed.entries for line in entry.lines]
        self.assertIn(("会議費", Decimal("1080"), "課対仕入内軽減8%適格", Decimal("80")), back)
        self.assertIn(("売上高", Decimal("3300"), "課税売上内10%", Decimal("300")), back)

    def test_long_description_stops(self) -> None:
        rows = jdl_rows()
        rows[0][23] = "あ" * 33  # 全角33文字 = 66バイト
        code, report, _, out = self.run_jdl_to_yayoi("--yayoi-accounting", "税抜経理", "--yayoi-tax-system", "一般課税", "--probe-unverified-target", rows=rows)
        self.assertEqual(1, code)
        self.assertFalse(out.exists())
        self.assertIn("半角64文字", report)

    def reexport(self, *, sales_tax=300):
        rows = build([
            detail("令和08年11月10日", 1, debit=("消耗品費", "", "課対仕入10%", 1099, 99), credit=("現金", "", "対象外", 1099, None),
                   description="架空 文具", number=1, invoice="適格", credit_ratio="100%"),
            detail("令和08年11月10日", 2, debit=("現金", "", "対象外", 3300, None), credit=("売上高", "", "課税売上10%", 3300, sales_tax),
                   description="架空 売上", number=2),
            detail("令和08年11月11日", 3, debit=("消耗品費", "", "課対仕入10%", 1100, 100), credit=("現金", "", "対象外", 2180, None),
                   description="架空 複合1", number=3, invoice="適格", credit_ratio="100%"),
            detail("令和08年11月11日", 3, debit=("会議費", "", "課対仕入8%（軽）", 1080, 80), description="架空 複合2", number=4,
                   invoice="適格", credit_ratio="100%"),
        ], period=("令和08年11月01日", "令和08年11月30日"))
        return write(self.dir, rows, name="yayoi_back.txt")

    def test_check_yayoi_passes_when_reexport_matches(self) -> None:
        code, report, err, out = self.run_jdl_to_yayoi("--yayoi-accounting", "税抜経理", "--yayoi-tax-system", "一般課税", "--probe-unverified-target")
        self.assertEqual(0, code, report + err)
        code, text, err = self.run_tool("check-yayoi", "--sent", str(out), "--reexport", str(self.reexport()))
        self.assertEqual(0, code, text + err)
        self.assertIn("結果: 一致", text)
        self.assertIn("送った仕訳 3 件、弥生の書き出しで見つかった仕訳 3 件", text)

    def test_check_yayoi_reports_changed_tax(self) -> None:
        code, report, err, out = self.run_jdl_to_yayoi("--yayoi-accounting", "税抜経理", "--yayoi-tax-system", "一般課税", "--probe-unverified-target")
        self.assertEqual(0, code, report + err)
        code, text, err = self.run_tool("check-yayoi", "--sent", str(out), "--reexport", str(self.reexport(sales_tax=299)))
        self.assertEqual(1, code, text + err)
        self.assertIn("結果: 不一致", text)
        self.assertIn("弥生に見つからない仕訳", text)


if __name__ == "__main__":
    unittest.main()
