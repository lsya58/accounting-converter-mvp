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
from accounting_converter.application import journal_conversion as jc
from accounting_converter.application.yayoi_target_check import check
from accounting_converter.domain import canonical_tax as ct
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
                    "--yayoi-accounting", "税抜経理", "--yayoi-tax-system", "一般課税", "--probe-unverified-target",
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


T4 = Path(__file__).resolve().parent / "evidence" / "yayoi_next_target_t4"


def _t4_rows(name: str) -> list[list[str]]:
    text = (T4 / name).read_bytes().decode("cp932")
    return [line.split(",") for line in text.split("\r\n") if line]


def _t4_row(name: str, memo: str) -> list[str]:
    return next(row for row in _t4_rows(name) if row[16] == memo)


class YayoiNextTaxSettingsT4Test(unittest.TestCase):
    """T4: 消費税設定を変えたときの Next の書き出し（架空データ, 2026-12-10）."""

    def test_hashes(self) -> None:
        expected = {
            "probe_d.txt": "1b1b205e0a5a5634e45e481588d68d60e97324b5b904975709a6b7eec5aeb5c8",
            "probe_e.txt": "86d4cae03f0c2e55938070ce0f65eff224ed65c731833836a544f325c98ae7de",
            "next_online27_simplified.csv": "8ac478a79b62bdad3984daf14523b5ff5c83b63169b3bff9db5a1e042426094e",
            "next_online27_taxincl_individual.csv": "c49bd3101088cde1633fa577d974a93d4c1a9eaaebd63bf55ae368b4a5b47bfc",
            "next_online27_restored.csv": "9fb4a9a25c5bb550616db5288c443088c4b0bf5e24ac8952a220db2cfc132ddf",
        }
        for name, digest in expected.items():
            self.assertEqual(sha256(T4 / name), digest, name)

    def test_simplified_assigns_business_category_without_being_asked(self) -> None:
        name = "next_online27_simplified.csv"
        # 本則で入れてあった売上は第一種、種別なしで送った売上は事業所の既定（第五種）になる
        self.assertEqual(_t4_row(name, "架空 売上")[13], "課税売上内一10%")
        self.assertEqual(_t4_row(name, "架空D3 簡易 種別なし")[13], "課税売上内五10%")

    def test_tax_included_export_has_no_tax_amounts(self) -> None:
        rows = _t4_rows("next_online27_taxincl_individual.csv")
        self.assertEqual(len(rows), 32)  # 28 仕訳・32 行
        for row in rows:
            self.assertEqual((row[9], row[15]), ("0", "0"))
            self.assertNotIn("内", row[7] + row[13])
        self.assertEqual(_t4_row("next_online27_taxincl_individual.csv", "架空D1 簡易一種")[13], "課税売上込10%")

    def test_blank_tax_imported_while_tax_included_stays_zero(self) -> None:
        name = "next_online27_restored.csv"
        # 税込のときに税額空欄で入れた課税仕入は、税抜に戻しても 0 のまま
        self.assertEqual(_t4_row(name, "架空E1 共対 税額空欄")[7:10], ["共対仕入内10%適格", "1106", "0"])
        self.assertEqual(_t4_row(name, "架空E5 課対 税額空欄")[7:10], ["課対仕入内10%適格", "1106", "0"])
        # 税額を書いた行は書いた値のまま、簡易の種別は一般に戻すと消える
        self.assertEqual(_t4_row(name, "架空E3 税額切捨て値")[15], "100")
        self.assertEqual(_t4_row(name, "架空D1 簡易一種")[13], "課税売上内10%")

    def test_parser_reads_all_t4_exports(self) -> None:
        for name, count in (
            ("next_online27_simplified.csv", 23),
            ("next_online27_taxincl_individual.csv", 28),
            ("next_online27_restored.csv", 28),
        ):
            result = YayoiImportFormatParser().diagnose(T4 / name)
            self.assertTrue(result.ok, name)
            self.assertEqual(len(result.entries), count, name)


def _simplified_request(category: str | None) -> "jc.ConversionRequest":
    return jc.ConversionRequest(
        source="jdl", target="yayoi", source_path=EVIDENCE / "jdl_source.csv",
        target_accounts=jc.read_account_list(EVIDENCE / "yayoi_accounts.txt"), jdl_tax_method="一括比例配分",
        yayoi_accounting="税抜経理", yayoi_tax_system="簡易課税", yayoi_simplified_category=category, probe=True,
    )


class YayoiSimplifiedTargetTest(unittest.TestCase):
    """T4: 簡易課税の弥生の事業所へは、利用者が選んだ主たる事業区分を課税売上の税区分名に書く."""

    def test_simplified_needs_a_main_category(self) -> None:
        with self.assertRaises(jc.JournalConversionError) as caught:
            jc.convert(_simplified_request(None), (EVIDENCE / "sheet_filled.csv").read_text(encoding="utf-8-sig"))
        self.assertIn("黙って", str(caught.exception))

    def test_sales_carry_the_chosen_category_and_reduced_purchase_stops(self) -> None:
        result = jc.convert(_simplified_request("第三種"), (EVIDENCE / "sheet_filled.csv").read_text(encoding="utf-8-sig"))
        self.assertIsNone(result.output_text)
        partial = result.partial_text or ""
        self.assertIn(",課税売上内三10%,", partial)
        self.assertNotIn(",課税売上内10%,", partial)
        self.assertNotIn("軽減8%", partial)  # 簡易での課対仕入内軽減8%適格 は未確認なので止まる
        self.assertIn(",課対仕入内10%適格,", partial)


class YayoiNextT2NamesTest(unittest.TestCase):
    def test_t2_untaxed_names_are_registered_but_not_deduct_80(self) -> None:
        names = {entry.name for entry in ct.TAX_NAME_TABLES[ct.YAYOI_IMPORT]}
        self.assertTrue({"非課売上", "非課仕入", "輸出売上"} <= names)
        # 弥生の区分80% は税額に10%全額を書く形（T2 B6）。JDL 免80 の税額（控除できる額）と意味が違うので登録しない
        self.assertNotIn("課対仕入内10%区分80%", names)


class YayoiSimplifiedNoOverwriteTest(unittest.TestCase):
    """元の行が事業区分を持つ売上は、主たる事業区分で上書きしない（止まる）."""

    def test_source_names_with_business_category_are_not_mapped(self) -> None:
        for vendor, name in (
            (ct.FREEE, "課売上一10%"), (ct.FREEE, "課売上三10%"),
            (ct.YAYOI_NEXT, "課税売上内一10%"), (ct.YAYOI_NEXT, "課税売上内五軽減8%"),
            (ct.JDL, "売一種｜10%｜内税"), (ct.JDL, "売三種｜10%｜外税"),
        ):
            self.assertIsNone(ct.lookup(vendor, name), (vendor, name))

    def test_categorized_sales_stop_instead_of_taking_the_main_category(self) -> None:
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.yayoi import import_format as yif

        entries = YayoiImportFormatParser().diagnose(T4 / "next_online27_simplified.csv").entries
        d1 = [entry for entry in entries if entry.description == "架空D1 簡易一種"]
        self.assertEqual(len(d1), 1)
        accounts = {(line.account, line.sub_account or None): FreeeAccount(line.account, None)
                    for line in d1[0].lines}
        plan = yif.plan_entries(d1, ct.YAYOI_NEXT, accounts, accounting="税抜経理", tax_system="簡易課税",
                                simplified_category="第三種", probe=True)[0]
        self.assertFalse(plan.ready)
        self.assertIn("SYSTEM_EVIDENCE:YAYOI_TAX_NAME_UNVERIFIED:課税売上内一10%", plan.blockers)
