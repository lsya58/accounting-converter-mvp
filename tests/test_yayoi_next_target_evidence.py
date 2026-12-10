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

from accounting_converter.adapters.input.yayoi.import_format_parser import (
    LINE_COUNTERPARTY_SAME_AS_SUB_KEY,
    YayoiImportFormatParser,
)
from accounting_converter.application.yayoi_target_check import check
from accounting_converter.domain.journal_rows import LINE_COUNTERPARTY_KEY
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

    def test_27_column_export_also_matches(self) -> None:
        result = check(EVIDENCE / "yayoi_import.txt", EVIDENCE / "next_reexport_online27.csv")
        self.assertTrue(result.passed, result.text())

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


EVIDENCE_T3 = Path(__file__).resolve().parent / "evidence" / "yayoi_next_target_t3"


class YayoiNextSourceT3Test(unittest.TestCase):
    """Next の書き出し（27列）を変換元として読む。取引先名・部門・仕訳メモ・付箋・本決."""

    def test_recorded_hashes(self) -> None:
        self.assertEqual("230cb70a72db6c77d00fb3f244f68712f3dfe1b2f2b930a5db7701c376c60d84",
                         sha256(EVIDENCE_T3 / "probe_c.txt"))
        self.assertEqual("c125d2d48966dc4040cd5fe7b8aee520f1cce1393f936fd9d036e25a807d2c76",
                         sha256(EVIDENCE_T3 / "next_reexport_desktop.csv"))
        self.assertEqual("c7684fa80d5ae8d28302b14fdade94c8712344ca9e956d4c88c0fdf15014748a",
                         sha256(EVIDENCE_T3 / "next_reexport_online27.csv"))

    def test_desktop_export_drops_partner_names_but_keeps_the_rest(self) -> None:
        rows = (EVIDENCE_T3 / "next_reexport_desktop.csv").read_bytes().decode("cp932").split("\r\n")[:-1]
        self.assertTrue(all(len(row.split(",")) == 25 for row in rows))
        self.assertIn(",架空部門X,", rows[19])
        self.assertIn(",架空メモ,3,,no", rows[20])
        self.assertTrue(rows[21].startswith("2000,18,本決,2027/03/31,"))

    def test_27_columns_are_read_with_partners(self) -> None:
        result = YayoiImportFormatParser().diagnose(EVIDENCE_T3 / "next_reexport_online27.csv")
        self.assertTrue(result.ok, result.issues)
        self.assertEqual(18, len(result.entries))
        c1, c2, c3, c4, c5 = result.entries[13:]
        debit, credit = c1.lines
        self.assertEqual("架空取引先甲", debit.metadata.get(LINE_COUNTERPARTY_KEY))
        self.assertNotIn(LINE_COUNTERPARTY_KEY, credit.metadata)  # 補助科目と同じ名前
        self.assertEqual("架空商店C", credit.metadata.get(LINE_COUNTERPARTY_SAME_AS_SUB_KEY))
        # Next が売掛金の補助科目から自動で付けた借方の取引先は、補助科目で表せる
        self.assertEqual("架空商事B", c2.lines[0].metadata.get(LINE_COUNTERPARTY_SAME_AS_SUB_KEY))
        self.assertEqual("架空商事B", c2.lines[1].metadata.get(LINE_COUNTERPARTY_KEY))
        # 記録だけにした取引先名は、JDLに入らない情報として件数と値が残る
        self.assertEqual({"取引先名（補助科目と同じ）(CREDIT)": 1}, c1.metadata["yayoi_optional_fields"])
        self.assertEqual(((18, "取引先名（補助科目と同じ）(CREDIT)", "架空商店C"),), c1.metadata["yayoi_optional_values"])
        self.assertEqual("架空部門X", c3.lines[0].department)
        self.assertEqual({"仕訳メモ": 1, "付箋1": 1}, c4.metadata["yayoi_optional_fields"])
        self.assertEqual("本決", c5.metadata["yayoi_closing"])

    def test_25_and_27_column_exports_read_the_same_journals_except_partners(self) -> None:
        def key(entry):
            return (entry.date, tuple((l.side, l.account, l.sub_account, l.department, l.amount,
                                       l.tax_info.category, l.tax_info.tax_amount) for l in entry.lines))
        parser = YayoiImportFormatParser()
        desktop = parser.diagnose(EVIDENCE_T3 / "next_reexport_desktop.csv").entries
        cloud = parser.diagnose(EVIDENCE_T3 / "next_reexport_online27.csv").entries
        self.assertEqual([key(e) for e in desktop], [key(e) for e in cloud])

    def test_mixed_widths_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mixed = Path(tmp) / "mixed.txt"
            rows = (EVIDENCE_T3 / "next_reexport_online27.csv").read_bytes().split(b"\r\n")
            rows[0] = rows[0][: rows[0].rindex(b",no,") + 3]
            mixed.write_bytes(b"\r\n".join(rows))
            result = YayoiImportFormatParser().diagnose(mixed)
        self.assertFalse(result.ok)


class YayoiNextPartnerExactMatchTest(unittest.TestCase):
    def test_partner_differing_only_by_space_is_passed_as_counterparty(self) -> None:
        rows = (EVIDENCE_T3 / "next_reexport_online27.csv").read_bytes().decode("cp932").split("\r\n")
        rows[17] = rows[17].replace(",no,架空取引先甲,架空商店C", ",no,架空取引先甲,架空商店C ")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "space.txt"
            path.write_bytes("\r\n".join(rows).encode("cp932"))
            result = YayoiImportFormatParser().diagnose(path)
        self.assertTrue(result.ok, result.issues)
        credit = result.entries[13].lines[1]
        self.assertEqual("架空商店C ", credit.metadata.get(LINE_COUNTERPARTY_KEY))
        self.assertNotIn(LINE_COUNTERPARTY_SAME_AS_SUB_KEY, credit.metadata)
