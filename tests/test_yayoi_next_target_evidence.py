"""弥生会計 Next への実機取込 T1（2026-12-10）の記録を固定する.

JDL（架空）→ 弥生インポート形式（検証用出力）を Next の検証用データに取り込み、
Next の「エクスポート」で書き出したファイルと突き合わせた。架空データのみ。
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import tempfile
import unittest
from pathlib import Path

from accounting_converter.application.yayoi_target_check import check
from accounting_converter.tools import convert_journals as tool

EVIDENCE = Path(__file__).resolve().parent / "evidence" / "yayoi_next_target_t1"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class YayoiNextTargetEvidenceTest(unittest.TestCase):
    def test_tool_output_is_the_file_sent_to_next(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "yayoi_import.txt"
            stdout, stderr = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = tool.main([
                    "convert", "--from", "jdl", "--to", "yayoi", str(EVIDENCE / "jdl_source.csv"),
                    "--target-accounts", str(EVIDENCE / "yayoi_accounts.txt"), "--jdl-tax-method", "一括比例配分",
                    "--sheet", str(EVIDENCE / "sheet_filled.csv"), "--out", str(out),
                    "--yayoi-accounting", "税抜経理", "--probe-unverified-target",
                ])
            self.assertEqual(0, code, stdout.getvalue() + stderr.getvalue())
            self.assertEqual((EVIDENCE / "yayoi_import.txt").read_bytes(), out.read_bytes())

    def test_recorded_hashes(self) -> None:
        self.assertEqual("4b666252a5aaa90bd6d88ca1c227eedd1def23f63066106ccf5506fe3d16c8ca",
                         sha256(EVIDENCE / "yayoi_import.txt"))
        self.assertEqual("432a581fe9da0bd0517e2a70019457793f810ceac3298568a2f592559bae8cc2",
                         sha256(EVIDENCE / "next_reexport_desktop.csv"))
        self.assertEqual("ac56b5ac018c807f21b866ad3683f32b35be5969e06e6051b335d3e0fac08727",
                         sha256(EVIDENCE / "next_reexport_online27.csv"))

    def test_next_desktop_export_matches_what_was_sent(self) -> None:
        result = check(EVIDENCE / "yayoi_import.txt", EVIDENCE / "next_reexport_desktop.csv")
        self.assertTrue(result.passed, result.text())
        self.assertEqual((6, 6), (result.sent, result.found))

    def test_next_only_blanks_the_two_adjustment_columns(self) -> None:
        sent = (EVIDENCE / "yayoi_import.txt").read_bytes()
        self.assertEqual(sent.replace(b",0,0,no\r\n", b",,,no\r\n"), (EVIDENCE / "next_reexport_desktop.csv").read_bytes())
        self.assertEqual(sent.replace(b",0,0,no\r\n", b",,,no,,\r\n"), (EVIDENCE / "next_reexport_online27.csv").read_bytes())

    def test_27_column_export_is_not_read_yet(self) -> None:
        result = check(EVIDENCE / "yayoi_import.txt", EVIDENCE / "next_reexport_online27.csv")
        self.assertFalse(result.passed)
        self.assertIn("デスクトップソフト", result.text())


if __name__ == "__main__":
    unittest.main()


EVIDENCE_T2 = Path(__file__).resolve().parent / "evidence" / "yayoi_next_target_t2"


class YayoiNextTargetEvidenceT2Test(unittest.TestCase):
    def test_recorded_hashes(self) -> None:
        self.assertEqual("9cfcb9fae94a4a4d11adbcfbb9df836c6ab3bdac1657bda3c54b7342b977bf73",
                         sha256(EVIDENCE_T2 / "probe_b.txt"))
        self.assertEqual("0e74862fb3764f96d7f6eec01f19e50cfa855933631bf544f4f18b6bf8fa93ff",
                         sha256(EVIDENCE_T2 / "next_reexport_desktop.csv"))

    def test_next_renumbers_vouchers_and_blanks_tags_only(self) -> None:
        t1 = (EVIDENCE / "yayoi_import.txt").read_bytes()
        rows = (EVIDENCE_T2 / "probe_b.txt").read_bytes().split(b"\r\n")[:-1]
        renumbered = b"".join(
            row.replace(b"2000,%d,," % (index + 1), b"2000,%d,," % (index + 7), 1) + b"\r\n"
            for index, row in enumerate(rows)
        )
        expected = (t1 + renumbered).replace(b",0,0,no\r\n", b",,,no\r\n")
        self.assertEqual(expected, (EVIDENCE_T2 / "next_reexport_desktop.csv").read_bytes())

    def test_check_yayoi_matches_all_13(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sent = Path(tmp) / "sent.txt"
            sent.write_bytes((EVIDENCE / "yayoi_import.txt").read_bytes() + (EVIDENCE_T2 / "probe_b.txt").read_bytes())
            result = check(sent, EVIDENCE_T2 / "next_reexport_desktop.csv")
        self.assertTrue(result.passed, result.text())
        self.assertEqual((13, 13), (result.sent, result.found))
