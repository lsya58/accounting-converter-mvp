"""freee（新CSV・税抜経理）→ JDL（30列）: 消費税の行を本体に戻す（Reo の判断 2026-12-05）。検証用の書き出し.

合成データだけ（列名は実出力で観測したもの、値は架空）。
"""
from __future__ import annotations

import csv
import io
import unittest
from pathlib import Path
from decimal import Decimal

from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.application.freee_source import FreeeSourceError, load_freee_entries
from tests.test_convert_journals import ToolCase
from tests.test_freee_e5b2 import aggregated_purchase, journal, purchase, sale, side, tax_row
from tests.test_freee_e5b import e5b_like_rows
from tests.test_freee_journal_csv import _csv, _new, _new_side

JDL_ACCOUNTS = ("1111 現金", "6111 売上高", "7311 消耗品費")
FREEE_TO_JDL = {"合成現金": "1111 現金", "合成売上": "6111 売上高", "合成仕入": "7311 消耗品費"}


def odd_purchase(no="9", jid="8800000109"):  # 税込 1,099 → 本体 1,000・消費税 99（切り捨て）
    return journal(no, jid, [
        {**side("借方", "合成仕入", "1000", "課対仕入10%", "10", "610", "合成 端数"), **side("貸方", "合成現金", "1099", memo="合成 端数")},
        tax_row("借方", "99", "課対仕入10%"),
    ])


EVIDENCE = Path(__file__).parent / "evidence" / "freee_to_jdl_t2"


class FreeeToJdlCase(ToolCase):
    def source(self, *journals) -> object:
        rows = [row for j in journals for row in j]
        path = self.dir / "freee.csv"
        path.write_bytes(_csv(NEW_CSV_97_HEADER, rows))
        return path

    def run_convert(self, source, *extra):
        accounts = self.accounts(*JDL_ACCOUNTS)
        common = ("--from", "freee", "--to", "jdl", str(source), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "一括比例配分", "--jdl-rounding", "切捨て", "--jdl-company", "税抜経理・原則課税")
        sheet = self.dir / "sheet.csv"
        code, out, err = self.run_tool("sheet", *common, "--out", str(sheet))
        self.assertEqual(0, code, out + err)
        filled = self.fill(sheet, FREEE_TO_JDL)
        out_path = self.dir / "jdl.csv"
        code, report, err = self.run_tool("convert", *common, "--sheet", str(filled), "--out", str(out_path), *extra)
        return code, report + err, out_path


class FreeeSourceTest(FreeeToJdlCase):
    def test_tax_row_is_merged_into_its_base_line(self):
        entries = load_freee_entries(self.source(sale(), purchase()))
        self.assertEqual(2, len(entries))
        sale_lines = {(l.account, l.amount, l.tax_info.tax_amount) for l in entries[0].lines}
        self.assertEqual({("合成現金", Decimal("1100"), None), ("合成売上", Decimal("1100"), Decimal("100"))}, sale_lines)
        self.assertNotIn("仮払消費税", {l.account for l in entries[1].lines})
        self.assertTrue(all(e.is_balanced() for e in entries))

    def test_aggregated_tax_row_stops_everything(self):
        with self.assertRaises(FreeeSourceError) as caught:
            load_freee_entries(self.source(sale(), aggregated_purchase()))
        self.assertIn("1 件を変換できません", str(caught.exception))
        self.assertIn("按分しない", str(caught.exception))

    def inclusive(self, *rows):
        path = self.dir / "incl.csv"
        path.write_bytes(_csv(NEW_CSV_97_HEADER, list(rows)))
        return path

    def test_tax_inclusive_export_is_read_as_is(self):
        """税込経理: 消費税の行はなく、課税の行が 税込金額＋税金額＋内税 を1行で持つ（E4・E5B第1回の形）."""
        entries = load_freee_entries(self.inclusive(*e5b_like_rows()[2:6]))  # 2D2C 売上、軽減8% 仕入・売上
        lines = {(l.account, l.amount, l.tax_info.tax_amount if l.tax_info else None) for e in entries for l in e.lines}
        self.assertIn(("合成売上", Decimal("880"), Decimal("80")), lines)
        self.assertIn(("合成仕入", Decimal("108"), Decimal("8")), lines)
        self.assertTrue(all(e.is_balanced() for e in entries))

    def test_tax_inclusive_without_tax_amount_stops(self):
        row = _new("1", "8800000021", 1, 1, "2026-11-04", **_new_side("借方", "合成仕入", "110", "課対仕入10%", "", "10"),
                   **_new_side("貸方", "合成現金", "110"))
        with self.assertRaises(FreeeSourceError) as caught:
            load_freee_entries(self.inclusive(row))
        self.assertIn("課税の行に税額がない", str(caught.exception))

    def test_mixed_methods_stop_everything(self):
        rows = [*purchase(), *e5b_like_rows()[4:5]]
        with self.assertRaises(FreeeSourceError) as caught:
            load_freee_entries(self.inclusive(*rows))
        self.assertIn("混ざっています", str(caught.exception))


class FreeeToJdlTest(FreeeToJdlCase):
    def test_description_jdl_would_change_stops(self):
        for memo, reason in (("あ" * 33, "全角32文字"), ("髙橋", "置き換える"), ("合成 ", "末尾に空白")):
            with self.subTest(memo=memo):
                rows = journal("7", "8800000107", [
                    {**side("借方", "合成仕入", "500", "課対仕入10%", "10", "610", memo), **side("貸方", "合成現金", "550", memo=memo)},
                    tax_row("借方", "50", "課対仕入10%"),
                ])
                for name in ("jdl.csv", "sheet.csv"):
                    if (self.dir / name).exists():
                        (self.dir / name).unlink()
                code, report, out = self.run_convert(self.source(rows))
                self.assertEqual(1, code, report)
                self.assertFalse(out.exists())
                self.assertIn(reason, report)

    def test_tax_inclusive_export_to_jdl(self):
        rows = [
            _new("1", "8800000031", 1, 1, "2026-11-21", **{**_new_side("借方", "合成仕入", "550", "課対仕入10%", "50", "10"), "借方備考": "合成"},
                 **{**_new_side("貸方", "合成現金", "550"), "貸方備考": "合成"}),
            _new("2", "8800000032", 1, 1, "2026-11-21", **{**_new_side("借方", "合成現金", "1100"), "借方備考": "合成"},
                 **{**_new_side("貸方", "合成売上", "1100", "課税売上10%", "100", "10"), "貸方備考": "合成"}),
        ]
        source = self.dir / "incl.csv"
        source.write_bytes(_csv(NEW_CSV_97_HEADER, rows))
        code, report, out = self.run_convert(source)
        self.assertEqual(0, code, report)
        body = list(csv.reader(io.StringIO(out.read_bytes().decode("cp932"))))[1:]
        self.assertEqual(["7311", "", "", "", "", "仕　入", "10%", "内税", "550", "50"], body[0][3:13])
        self.assertEqual(["売　上", "10%", "外税", "1100", "100"], body[1][18:23])

    def test_output_layout(self):
        code, report, out = self.run_convert(self.source(sale(), purchase(), odd_purchase()))
        self.assertEqual(0, code, report)
        rows = list(csv.reader(io.StringIO(out.read_bytes().decode("cp932"))))
        self.assertEqual(30, len(rows[0]))
        body = rows[1:]
        self.assertEqual(["1111", "", "20261121", "1111", "", "", "", "", "", "", "", "1100", "0",
                          "6111", "", "", "", "", "売　上", "10%", "外税", "1100", "100"], body[0][:23])
        self.assertEqual(["7311", "", "", "", "", "仕　入", "10%", "内税", "550", "50"], body[1][3:13])
        self.assertEqual(["1099", "99"], body[2][11:13])
        self.assertEqual(3, len(body))
        # 科目はコードだけ（取扱説明書: コード・名称・正式名称のいずれか1つで取り込める）。名称は JDL の再Exportで付く
        self.assertTrue(all(row[4] == row[5] == "" for row in body))
        self.assertEqual({"1110", "1101", "1111"} & {row[0] for row in body}, {"1111"})

    def test_tax_that_jdl_would_recompute_stops(self):
        # 1,000 + 100 = 1,100 → floor(1,100×10/110) = 100: 一致するので、違う例を作る（税込 1,101・税 101）
        bad = journal("8", "8800000108", [
            {**side("借方", "合成仕入", "1000", "課対仕入10%", "10", "610", "合成"), **side("貸方", "合成現金", "1101", memo="合成")},
            tax_row("借方", "101", "課対仕入10%"),
        ])
        code, report, out = self.run_convert(self.source(bad))
        self.assertEqual(1, code, report)
        self.assertFalse(out.exists())
        self.assertIn("101→100", report)

    def reexport_of(self, sent, change=None):
        """JDL の再Exportを模す: 名称が付き、伝番が振られ、空欄の補助・消費税が 0 になる."""
        rows = list(csv.reader(io.StringIO(sent.read_bytes().decode("cp932"))))
        names = {"1111": ("現金", "現金"), "6111": ("売上", "売上高"), "7311": ("消耗品", "消耗品費")}
        for number, row in enumerate(rows[1:], 1):
            row[1] = str(number)
            for base in (3, 13):
                if row[base]:
                    row[base + 1], row[base + 2] = names[row[base]]
                    row[base + 3] = "0"
                if row[base + 9] == "":
                    row[base + 9] = "0"
        if change:
            change(rows)
        path = self.dir / "jdl_back.csv"
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(rows)
        path.write_bytes(buffer.getvalue().encode("cp932"))
        return path

    def test_check_jdl(self):
        code, report, out = self.run_convert(self.source(sale(), purchase()))
        self.assertEqual(0, code, report)
        code, text, err = self.run_tool("check-jdl", "--sent", str(out), "--reexport", str(self.reexport_of(out)))
        self.assertEqual(0, code, text + err)
        self.assertIn("結果: 一致", text)

        def tax_changed(rows):
            rows[2][12] = "49"
        code, text, err = self.run_tool("check-jdl", "--sent", str(out), "--reexport", str(self.reexport_of(out, tax_changed)))
        self.assertEqual(1, code, text + err)
        self.assertIn("JDL に見つからない仕訳", text)

    def test_jdl_reexport_with_comment_lines(self):
        code, report, out = self.run_convert(self.source(sale()))
        self.assertEqual(0, code, report)

        def with_comments(rows):
            rows[0:0] = [["// 0002 架空会社"], ["// 出力期間 ： 20260401 ～ 20270331 "]]
        code, text, err = self.run_tool("check-jdl", "--sent", str(out), "--reexport", str(self.reexport_of(out, with_comments)))
        self.assertEqual(0, code, text + err)

    def test_rounding_must_be_confirmed(self):
        accounts = self.accounts(*JDL_ACCOUNTS)
        code, out, err = self.run_tool("convert", "--from", "freee", "--to", "jdl", str(self.source(sale())),
                                       "--target-accounts", str(accounts), "--jdl-tax-method", "一括比例配分",
                                       "--sheet", str(accounts), "--out", str(self.dir / "x.csv"))
        self.assertEqual(2, code)
        self.assertIn("端数処理", err)


class FreeeToJdlEvidenceTest(ToolCase):
    """2026-12-06 JDL 0002 の実機: この出力を取り込み、再Exportが一致した（README）。同じ入力から同じバイト列を作ること."""

    def test_output_is_byte_for_byte_the_imported_file(self):
        out = self.dir / "jdl.csv"
        code, out_text, err = self.run_tool(
            "convert", "--from", "freee", "--to", "jdl", str(EVIDENCE / "freee_source_synthetic.csv"),
            "--target-accounts", str(EVIDENCE / "jdl_accounts_0002_min.txt"), "--jdl-tax-method", "一括比例配分",
            "--jdl-rounding", "切捨て", "--jdl-company", "税抜経理・原則課税", "--sheet", str(EVIDENCE / "freee_to_jdl_sheet_0002.csv"), "--out", str(out))
        self.assertEqual(0, code, out_text + err)
        self.assertEqual((EVIDENCE / "freee_to_jdl_import_0002.csv").read_bytes(), out.read_bytes())

    def test_real_reexport_matches(self):
        code, text, err = self.run_tool("check-jdl", "--sent", str(EVIDENCE / "freee_to_jdl_import_0002.csv"),
                                        "--reexport", str(EVIDENCE / "reexport_freee_to_jdl.csv"))
        self.assertEqual(0, code, text + err)
        self.assertIn("送った仕訳 3 件、JDL の書き出しで見つかった仕訳 3 件", text)


if __name__ == "__main__":
    unittest.main()


REAL_TAXINCL = Path(__file__).parent / "evidence" / "freee_taxincl_source_t1" / "freee_taxincl_970_masked.csv"


class FreeeTaxInclusiveRealExportTest(FreeeToJdlCase):
    """freee 税込経理の事業所から実際に出力した（新）CSV（Shift_JIS）。tests/evidence/freee_taxincl_source_t1."""

    def without_generic_stops(self, drop_account=None):
        rows = list(csv.reader(io.StringIO(REAL_TAXINCL.read_bytes().decode("cp932"))))
        header = rows[0]
        kept = [header]
        for row in rows[1:]:
            if drop_account and row[header.index("借方勘定科目")] == drop_account:
                continue
            row[header.index("管理番号")] = ""
            for side in ("借方", "貸方"):
                row[header.index(side + "決算書表示名")] = row[header.index(side + "勘定科目")]
            kept.append(row)
        out = io.StringIO()
        csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows(kept)
        path = self.dir / "variant.csv"
        path.write_bytes(out.getvalue().encode("cp932"))
        return path

    def test_real_export_stops_only_for_reasons_shared_with_tax_exclusive(self):
        with self.assertRaises(FreeeSourceError) as caught:
            load_freee_entries(REAL_TAXINCL)
        message = str(caught.exception)
        self.assertIn("9 件を変換できません", message)
        # 決算書表示名の違いでは止めない（Reo の判断 2026-12-06）。管理番号は選んだときだけ外す
        self.assertNotIn("勘定科目の表示名と科目名が違う", message)
        self.assertIn("管理番号がある（9 件）".replace("（9", "（変換先に列がありません。「freee の管理番号を外して変換する」を選ぶと、外して変換し、外した番号を記録に残します）（9"), message)
        self.assertNotIn("課税の行に税額がない", message)
        self.assertNotIn("外税", message)

    def test_tax_inclusive_lines_are_read_with_freee_tax(self):
        with self.assertRaises(FreeeSourceError) as caught:  # 非課仕入 は入力元の観測値にない
            load_freee_entries(self.without_generic_stops())
        self.assertIn("1 件を変換できません", str(caught.exception))
        entries = load_freee_entries(self.without_generic_stops(drop_account="支払利息"))
        self.assertEqual(8, len(entries))
        taxes = {(l.account, l.amount, l.tax_info.tax_amount) for e in entries for l in e.lines
                 if l.tax_info is not None and l.tax_info.tax_amount}
        self.assertEqual({("売上高", Decimal("11111"), Decimal("1010")), ("売上高", Decimal("10800"), Decimal("800")),
                          ("消耗品費", Decimal("3334"), Decimal("303")), ("会議費", Decimal("1234"), Decimal("91")),
                          ("消耗品費", Decimal("1100"), Decimal("80"))}, taxes)


class FreeeReferenceAndDisplayNameTest(FreeeToJdlCase):
    """実際の freee の出力で止まっていた2点の扱い（Reo の判断 2026-12-06）."""

    def test_drop_reference_numbers_only_when_chosen(self):
        dropped: list = []
        with self.assertRaises(FreeeSourceError) as caught:  # 非課仕入 の1仕訳はほかの理由で止まる
            load_freee_entries(REAL_TAXINCL, drop_reference_numbers=True, dropped=dropped)
        self.assertIn("1 件を変換できません", str(caught.exception))
        self.assertNotIn("管理番号", str(caught.exception))

    def real_without_unobserved(self):
        rows = list(csv.reader(io.StringIO(REAL_TAXINCL.read_bytes().decode("cp932"))))
        kept = [rows[0]] + [row for row in rows[1:] if row[rows[0].index("借方勘定科目")] != "支払利息"]
        out = io.StringIO()
        csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\n").writerows(kept)
        path = self.dir / "real8.csv"
        path.write_bytes(out.getvalue().encode("cp932"))
        return path

    def test_dropped_references_are_listed(self):
        dropped: list = []
        entries = load_freee_entries(self.real_without_unobserved(), drop_reference_numbers=True, dropped=dropped)
        self.assertEqual(8, len(entries))
        self.assertEqual({"9701", "9702", "9703", "9704", "9705", "9707", "9708", "9709"}, {ref for _, ref in dropped})

    def test_sheet_shows_display_name_and_cli_writes_reference_record(self):
        source = self.real_without_unobserved()
        accounts = self.accounts("1111 現金", "1311 普通預金", "6121 売上高", "8661 事務用品費", "8521 会議費",
                                 "8631 租税公課", "9111 受取利息", "1551 売掛金")
        common = ("--from", "freee", "--to", "jdl", str(source), "--target-accounts", str(accounts),
                  "--jdl-tax-method", "一括比例配分", "--jdl-rounding", "切捨て", "--jdl-company", "税抜経理・原則課税")
        sheet = self.dir / "sheet.csv"
        code, out, err = self.run_tool("sheet", *common, "--out", str(sheet))
        self.assertNotEqual(0, code, out + err)  # 管理番号を外すと選ばないと、シートも作らない
        self.assertIn("管理番号", out + err)
        code, out, err = self.run_tool("sheet", *common, "--drop-freee-reference-number", "--out", str(sheet))
        self.assertEqual(0, code, out + err)
        rows = list(csv.reader(io.StringIO(sheet.read_text(encoding="utf-8-sig"))))
        self.assertEqual("元の科目の決算書表示名（参考）", rows[0][-1])
        self.assertEqual("現金及び預金", {row[0]: row[-1] for row in rows[1:]}["現金"])
        self.assertEqual("", {row[0]: row[-1] for row in rows[1:]}["売上高"])
        filled = self.fill(sheet, {"現金": "1111 現金", "E5Dテスト口座": "1311 普通預金", "売上高": "6121 売上高",
                                   "消耗品費": "8661 事務用品費", "会議費": "8521 会議費", "受取利息": "9111 受取利息",
                                   "売掛金": "1551 売掛金", "租税公課": "8631 租税公課"})
        out_path = self.dir / "jdl.csv"
        code, report, err = self.run_tool("convert", *common, "--drop-freee-reference-number", "--sheet", str(filled),
                                          "--out", str(out_path), "--ready-only")
        self.assertIn("管理番号を外した仕訳 7 件", report + err)
        record = (self.dir / "jdl_管理番号を外した仕訳.csv").read_text(encoding="utf-8-sig").splitlines()
        self.assertEqual("仕訳,外した管理番号", record[0])
        self.assertEqual(7, len(record) - 1)  # 出力に入った仕訳だけ


class JdlSubaccountTest(FreeeToJdlCase):
    """補助コードの書き出し（2026-12-06 JDL 0002 で実機取込・再Export一致、tests/evidence/jdl_subaccount_freee_t1）."""

    def plan(self, choice, probe):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        entries = load_freee_entries(self.source(purchase()))
        accounts = {("合成仕入", None): choice, ("合成現金", None): FreeeAccount("1111 現金", None)}
        return jdi.plan_entries(entries, ct.FREEE, accounts, tax_method="一括比例配分", rounding="切捨て", probe=probe)[0]

    def test_subaccount_is_written(self):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        for choice in (FreeeAccount("8621 消耗品費", "0001 事務用"), FreeeAccount("8621-0001 消耗品費／事務用", None)):
            with self.subTest(choice=choice):
                plan = self.plan(choice, False)
                self.assertEqual([], plan.blockers)
                self.assertEqual(["8621", "", "", "0001", ""], plan.rows[0][3:8])
                self.assertEqual(["1111", "", "", "", ""], plan.rows[0][13:18])

    def test_unclear_subaccount_stops(self):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        for choice in (FreeeAccount("8621 消耗品費", "事務用"), FreeeAccount("8621-0001 消耗品費", "0002 別")):
            with self.subTest(choice=choice):
                self.assertIn("HUMAN:JDL_SUBACCOUNT_CODE_MISSING", self.plan(choice, True).blockers)

    def test_check_jdl_ignores_leading_zeros_of_subaccount(self):
        from accounting_converter.application.jdl_target_check import _row_key
        sent = ["1111", "", "20261121", "8621", "", "", "0001", "", "仕　入", "10%", "内税", "550", "50",
                "1111", "", "", "", "", "", "", "", "550", ""] + [""] * 7
        back = list(sent)
        back[6], back[22] = "1", "0"
        self.assertEqual(_row_key(sent), _row_key(back))


SUB_EVIDENCE = Path(__file__).parent / "evidence" / "jdl_subaccount_freee_t1"


class JdlSubaccountRealImportTest(FreeeToJdlCase):
    def test_output_is_the_imported_file_and_reexport_matches(self):
        out = self.dir / "jdl.csv"
        code, report, err = self.run_tool(
            "convert", "--from", "freee", "--to", "jdl", str(EVIDENCE / "freee_source_synthetic.csv"),
            "--target-accounts", str(SUB_EVIDENCE / "acc_sub.txt"), "--jdl-tax-method", "一括比例配分",
            "--jdl-rounding", "切捨て", "--jdl-company", "税抜経理・原則課税", "--sheet", str(SUB_EVIDENCE / "sheet_sub.csv"), "--out", str(out))
        self.assertEqual(0, code, report + err)
        self.assertEqual((SUB_EVIDENCE / "jdl_import_sub_probe.csv").read_bytes(), out.read_bytes())
        sent = self.dir / "sent.csv"  # 0002 の 11-21 には T2 の3仕訳も入っている
        t2 = (EVIDENCE / "freee_to_jdl_import_0002.csv").read_bytes().decode("cp932").split("\r\n")
        now = out.read_bytes().decode("cp932").split("\r\n")
        sent.write_bytes(("\r\n".join([t2[0], *[l for l in t2[1:] if l], *[l for l in now[1:] if l]]) + "\r\n").encode("cp932"))
        code, report, err = self.run_tool("check-jdl", "--sent", str(sent), "--reexport", str(SUB_EVIDENCE / "jdl_reexport_20261121.csv"))
        self.assertEqual(0, code, report + err)
        self.assertIn("一致", report)


def _sale8(no="21", jid="8800000121"):  # 軽減8% 売上 10,800（本体 10,000・仮受 800）
    return journal(no, jid, [
        {**side("借方", "合成現金", "10800"), **side("貸方", "合成売上", "10000", "課税売上8%（軽）", "8", "500")},
        tax_row("貸方", "800", "課税売上8%（軽）", rate="8"),
    ])


def _transitional(name, base, tax, no="22", jid="8800000122"):
    day = "2026-09-30" if "控80" in name else "2026-10-01"  # 80% は 2026-09-30 まで、70% は 2026-10-01 から
    return journal(no, jid, day=day, rows=[
        {**side("借方", "合成仕入", base, name, "10", "610"), **side("貸方", "合成現金", str(int(base) + int(tax)))},
        tax_row("借方", tax, name),
    ])


class JdlMoreTaxCategoriesTest(FreeeToJdlCase):
    """売上軽減8%・経過措置（0002 の共通Probe で実機取込・再Export済み、tests/evidence/coverage_jdl_pc3）."""

    def plans(self, *journals):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        entries = load_freee_entries(self.source(*journals))
        accounts = {("合成仕入", None): FreeeAccount("8661 事務用品費", None),
                    ("合成売上", None): FreeeAccount("6121 売上高", None),
                    ("合成現金", None): FreeeAccount("1111 現金", None)}
        return jdi.plan_entries(entries, ct.FREEE, accounts, tax_method="一括比例配分", rounding="切捨て")

    def test_written_as_imported_in_0002(self):
        plans = self.plans(_sale8(), _transitional("課対仕入（控80）10%", "1020", "80"),
                           _transitional("課対仕入（控70）10%", "1030", "70", "24", "8800000124"))
        self.assertEqual([[]] * 3, [p.blockers for p in plans])
        self.assertEqual(["売　上", "軽減8%", "内税", "10800", "800"], plans[0].rows[0][18:23])
        self.assertEqual(["仕　入", "10%免80", "内税", "1100", "80"], plans[1].rows[0][8:13])
        self.assertEqual(["仕　入", "10%免70", "内税", "1100", "70"], plans[2].rows[0][8:13])

    def test_transitional_tax_with_unclear_rounding_stops(self):
        # 1,011: 10%税額 91 → 80% は 72.8 → 72、まとめて掛けると 73.5… → 73。JDL の出し方が未確認なので止める
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        tax = ct.purchase("10", invoice=ct.Invoice.DEDUCT_80)
        self.assertIsNone(jdi.expected_tax(1011, tax))
        self.assertEqual(242, jdi.expected_tax(3334, tax))
        self.assertEqual(80, jdi.expected_tax(1100, tax))
        plans = self.plans(_transitional("課対仕入（控80）10%", "939", "72"))
        self.assertIn("SYSTEM_EVIDENCE:JDL_TRANSITIONAL_TAX_ROUNDING_UNVERIFIED", plans[0].blockers)

    def test_wrong_transitional_tax_stops(self):
        plans = self.plans(_transitional("課対仕入（控80）10%", "1000", "100"))
        self.assertIn("HUMAN:JDL_TAX_WOULD_CHANGE:100→80", plans[0].blockers)


EXPORT_EVIDENCE = Path(__file__).parent / "evidence" / "jdl_export_sales_t1"


class JdlExportSalesTest(FreeeToJdlCase):
    """輸出売上（2026-12-06 0002 で実機取込・再Export一致、tests/evidence/jdl_export_sales_t1）."""

    def test_writer_output_is_the_imported_file(self):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        export = journal("31", "8800000131", day="2026-11-22", rows=[
            {**side("借方", "合成預金", "50000", memo="EXP-01 輸出売上（架空）"),
             **side("貸方", "合成売上", "50000", "輸出売上", "0", "500", "EXP-01 輸出売上（架空）")},
        ])
        entries = load_freee_entries(self.source(export))
        accounts = {("合成預金", None): FreeeAccount("1311 普通預金", None),
                    ("合成売上", None): FreeeAccount("6121 売上高", None)}
        plans = jdi.plan_entries(entries, ct.FREEE, accounts, tax_method="一括比例配分", rounding="切捨て")
        self.assertEqual([], plans[0].blockers)
        sent = (EXPORT_EVIDENCE / "jdl_export_sales_probe_cp932.csv").read_bytes()
        self.assertEqual(sent, jdi.render(plans).encode("cp932"))

    def test_reexport_matches(self):
        code, report, err = self.run_tool(
            "check-jdl", "--sent", str(EXPORT_EVIDENCE / "jdl_export_sales_probe_cp932.csv"),
            "--reexport", str(EXPORT_EVIDENCE / "reexport_20261122.csv"))
        self.assertEqual(0, code, report + err)
        self.assertIn("一致", report)


class JdlCompanyKindTest(FreeeToJdlCase):
    """税込経理・簡易課税の会社には、JDL がファイル全体を拒否する書き方になるので最初から止める
    （0003・0004・0008 の実機、tests/evidence/jdl_taxincl_multigroup・jdl_taxincl_simplified）."""

    def test_only_tax_exclusive_principle_company_is_written(self):
        source = self.source(sale())
        accounts = self.accounts(*JDL_ACCOUNTS)
        base = ("--from", "freee", "--to", "jdl", str(source), "--target-accounts", str(accounts),
                "--jdl-tax-method", "一括比例配分", "--jdl-rounding", "切捨て")
        sheet = self.dir / "sheet.csv"
        code, out, err = self.run_tool("sheet", *base, "--out", str(sheet))
        self.assertEqual(0, code, out + err)
        filled = self.fill(sheet, FREEE_TO_JDL)
        for company in ("税抜経理・簡易課税", None):  # 簡易課税で事業区分なし・会社の設定なし
            with self.subTest(company=company):
                out_path = self.dir / "jdl.csv"
                extra = ("--jdl-company", company) if company else ()
                code, report, err = self.run_tool("convert", *base, *extra, "--sheet", str(filled), "--out", str(out_path))
                self.assertNotEqual(0, code)
                self.assertFalse(out_path.exists())
                self.assertIn("主たる事業区分" if company else "経理方式・課税方式", report + err)


TAXINCL_EVIDENCE = Path(__file__).parent / "evidence" / "jdl_taxincl_recompute_t1"


def _tir(no, debit, credit, base, tax, name, rate, memo, sales):
    total = str(int(base) + int(tax))
    if sales:
        rows = [{**side("借方", debit, total, memo=memo), **side("貸方", credit, base, name, rate, "500", memo)},
                tax_row("貸方", tax, name, rate=rate)]
    else:
        rows = [{**side("借方", debit, base, name, rate, "610", memo), **side("貸方", credit, total, memo=memo)},
                tax_row("借方", tax, name, rate=rate)]
    return journal(no, f"88000002{no}", day="2026-11-23", rows=rows)


class JdlTaxInclusiveCompanyTest(FreeeToJdlCase):
    """税込経理・原則課税の会社（0003）: 税入力方法 空欄・消費税 0 で書き、JDL が切捨てで計算し直す額と元の税額が
    同じ行だけ通す（tests/evidence/jdl_taxincl_recompute_t1）."""

    def plans(self, *journals):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        entries = load_freee_entries(self.source(*journals))
        accounts = {("合成仕入", None): FreeeAccount("8661 事務用品費", None),
                    ("合成売上", None): FreeeAccount("6121 売上高", None),
                    ("合成現金", None): FreeeAccount("1111 現金", None)}
        return jdi.plan_entries(entries, ct.FREEE, accounts, tax_method="一括比例配分", rounding="切捨て",
                                company=jdi.TAX_INCLUSIVE)

    def test_output_is_the_file_imported_into_0003(self):
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        plans = self.plans(
            _tir("41", "合成仕入", "合成現金", "1000", "99", "課対仕入10%", "10", "TIR-01 仕入10% 1099（切捨99/四捨五入100）", False),
            _tir("42", "合成仕入", "合成現金", "1013", "80", "課対仕入8%（軽）", "8", "TIR-02 仕入軽減8% 1093（切捨80/四捨五入81）", False),
            _tir("43", "合成現金", "合成売上", "1009", "100", "課税売上10%", "10", "TIR-03 売上10% 1109（切捨100/四捨五入101）", True),
            _tir("44", "合成現金", "合成売上", "1013", "80", "課税売上8%（軽）", "8", "TIR-04 売上軽減8% 1093（切捨80/四捨五入81）", True),
        )
        self.assertEqual([[]] * 4, [p.blockers for p in plans])
        sent = (TAXINCL_EVIDENCE / "taxincl_recompute_0003_cp932.csv").read_bytes()
        self.assertEqual(sent, jdi.render(plans).encode("cp932"))

    def test_tax_jdl_would_recompute_differently_stops(self):
        plans = self.plans(_tir("45", "合成仕入", "合成現金", "999", "100", "課対仕入10%", "10", "合成", False))
        self.assertIn("HUMAN:JDL_TAX_WOULD_CHANGE:100→99", plans[0].blockers)

    def test_unobserved_category_stops(self):
        plans = self.plans(_transitional("課対仕入（控80）10%", "1020", "80"))
        self.assertTrue(any(b.startswith("SYSTEM_EVIDENCE:JDL_TAX_INCLUSIVE_TAX_UNVERIFIED") for b in plans[0].blockers))

    def test_reexport_matches(self):
        code, report, err = self.run_tool(
            "check-jdl", "--sent", str(TAXINCL_EVIDENCE / "taxincl_recompute_0003_cp932.csv"),
            "--reexport", str(TAXINCL_EVIDENCE / "reexport_20261123.csv"))
        self.assertEqual(0, code, report + err)
        self.assertIn("一致", report)


class JdlSimplifiedCompanyTest(FreeeToJdlCase):
    """簡易課税の会社: 課税売上は利用者が確かめた主たる事業区分の売N種で書く（0004 簡易・税抜、0008 簡易・税込）."""

    def plans(self, company, *journals):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        entries = load_freee_entries(self.source(*journals))
        accounts = {("合成仕入", None): FreeeAccount("8661 事務用品費", None),
                    ("合成売上", None): FreeeAccount("6121 売上高", None),
                    ("合成現金", None): FreeeAccount("1111 現金", None)}
        return jdi.plan_entries(entries, ct.FREEE, accounts, tax_method="一括比例配分", rounding="切捨て",
                                company=company, simplified_category="第五種")

    def test_tax_exclusive_simplified_keeps_method_and_tax(self):
        plans = self.plans("税抜経理・簡易課税", sale(), purchase())
        self.assertEqual([[], []], [p.blockers for p in plans])
        self.assertEqual(["売五種", "10%", "外税", "1100", "100"], plans[0].rows[0][18:23])
        self.assertEqual(["仕　入", "10%", "内税", "550", "50"], plans[1].rows[0][8:13])

    def test_tax_inclusive_simplified_blank_method_and_zero_tax(self):
        plans = self.plans("税込経理・簡易課税", sale(), purchase())
        self.assertEqual([[], []], [p.blockers for p in plans])
        self.assertEqual(["売五種", "10%", "", "1100", "0"], plans[0].rows[0][18:23])
        self.assertEqual(["仕　入", "10%", "", "550", "0"], plans[1].rows[0][8:13])

    def test_category_is_required(self):
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        with self.assertRaises(jdi.JdlJournalImportError):
            jdi.plan_entries([], ct.FREEE, {}, tax_method="一括比例配分", rounding="切捨て", company="税抜経理・簡易課税")

    def test_cli_reports_the_business_category(self):
        source = self.source(sale())
        accounts = self.accounts(*JDL_ACCOUNTS)
        base = ("--from", "freee", "--to", "jdl", str(source), "--target-accounts", str(accounts),
                "--jdl-rounding", "切捨て",  # 簡易課税には控除方式がないので聞かない
                "--jdl-company", "税込経理・簡易課税", "--jdl-simplified-category", "第一種")
        sheet = self.dir / "sheet.csv"
        self.run_tool("sheet", *base, "--out", str(sheet))
        out_path = self.dir / "jdl.csv"
        code, report, err = self.run_tool("convert", *base, "--sheet", str(self.fill(sheet, FREEE_TO_JDL)), "--out", str(out_path))
        self.assertEqual(0, code, report + err)
        self.assertIn("課区「売一種」で書きました", report)
        self.assertIn(",売一種,10%,,1100,0,", out_path.read_bytes().decode("cp932"))


def _individual(no, base, tax, name, rate="10"):
    return journal(no, f"88000003{no}", day="2026-11-21", rows=[
        {**side("借方", "合成仕入", base, name, rate, "610"), **side("貸方", "合成現金", str(int(base) + int(tax)))},
        tax_row("借方", tax, name, rate=rate),
    ])


class JdlIndividualCompanyTest(FreeeToJdlCase):
    """個別対応方式の会社: 元の用途区分をそのまま課区に使う（0007 税抜・個別、0003 税込・個別）。利用者の確認が要る."""

    def plans(self, company, *journals, confirmed=True):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        entries = load_freee_entries(self.source(*journals))
        accounts = {("合成仕入", None): FreeeAccount("8661 事務用品費", None),
                    ("合成現金", None): FreeeAccount("1111 現金", None)}
        return jdi.plan_entries(entries, ct.FREEE, accounts, tax_method="個別対応方式", rounding="切捨て",
                                company=company, individual_confirmed=confirmed)

    def test_allocation_is_carried_as_the_jdl_class(self):
        plans = self.plans("税抜経理・原則課税", _individual("51", "1000", "100", "課対仕入10%"),
                           _individual("52", "1000", "100", "共対仕入10%"),
                           _individual("53", "1000", "100", "非対仕入10%"))
        self.assertEqual([[]] * 3, [p.blockers for p in plans])
        self.assertEqual(["仕　入", "10%", "内税", "1100", "100"], plans[0].rows[0][8:13])
        self.assertEqual(["仕共通", "10%", "内税", "1100", "100"], plans[1].rows[0][8:13])
        self.assertEqual(["仕非売", "10%", "内税", "1100", "100"], plans[2].rows[0][8:13])

    def test_tax_inclusive_individual_only_observed_classes(self):
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        plans = self.plans("税込経理・原則課税", _individual("54", "1000", "100", "共対仕入10%"))
        self.assertEqual([], plans[0].blockers)
        self.assertEqual(["仕共通", "10%", "", "1100", "0"], plans[0].rows[0][8:13])
        # 0003 で確かめた仕非売・仕共通は 10% だけ（軽減8% は税込の会社では未確認）
        self.assertNotIn(ct.purchase("8", True, allocation=ct.Allocation.COMMON), jdi._INDIVIDUAL_INCLUSIVE_SPLIT_OBSERVED)

    def test_confirmation_is_required(self):
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        with self.assertRaises(jdi.JdlJournalImportError):
            self.plans("税抜経理・原則課税", _individual("56", "1000", "100", "課対仕入10%"), confirmed=False)

    def test_common_still_stops_for_a_proportional_company(self):
        from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.domain import canonical_tax as ct
        entries = load_freee_entries(self.source(_individual("57", "1000", "100", "共対仕入10%")))
        accounts = {("合成仕入", None): FreeeAccount("8661 事務用品費", None),
                    ("合成現金", None): FreeeAccount("1111 現金", None)}
        plans = jdi.plan_entries(entries, ct.FREEE, accounts, tax_method="一括比例配分", rounding="切捨て")
        self.assertIn("SYSTEM_EVIDENCE:JDL_TAX_NAME_UNVERIFIED:共対仕入10%", plans[0].blockers)

    def test_cli_requires_the_confirmation(self):
        source = self.source(_individual("58", "1000", "100", "共対仕入10%"))
        accounts = self.accounts(*JDL_ACCOUNTS)
        base = ("--from", "freee", "--to", "jdl", str(source), "--target-accounts", str(accounts),
                "--jdl-tax-method", "個別対応方式", "--jdl-rounding", "切捨て", "--jdl-company", "税抜経理・原則課税")
        sheet = self.dir / "sheet.csv"
        self.run_tool("sheet", *base, "--out", str(sheet))
        filled = self.fill(sheet, FREEE_TO_JDL)
        out_path = self.dir / "jdl.csv"
        code, report, err = self.run_tool("convert", *base, "--sheet", str(filled), "--out", str(out_path))
        self.assertNotEqual(0, code)
        self.assertIn("用途区分", report + err)
        code, report, err = self.run_tool("convert", *base, "--jdl-individual-confirmed", "--sheet", str(filled),
                                          "--out", str(out_path))
        self.assertEqual(0, code, report + err)
        self.assertIn(",仕共通,10%,内税,1100,100,", out_path.read_bytes().decode("cp932"))
        self.assertIn("仕共通（共通対応） 1 行", report)
        self.assertNotIn("もう一度確かめてください", report)

    def test_usage_note_counts_classes_and_warns_when_only_taxable(self):
        from accounting_converter.application.journal_conversion import individual_usage_note
        plans = self.plans("税抜経理・原則課税", _individual("61", "1000", "100", "課対仕入10%"),
                           _individual("62", "1000", "100", "課対仕入10%"))
        note = individual_usage_note(plans)
        self.assertIn("仕　入（課税売上対応） 2 行・仕共通（共通対応） 0 行・仕非売（非課税売上対応） 0 行", note)
        self.assertIn("元の会社が個別対応方式か、もう一度確かめてください", note)
        mixed = self.plans("税抜経理・原則課税", _individual("63", "1000", "100", "課対仕入10%"),
                           _individual("64", "1000", "100", "非対仕入10%"))
        self.assertNotIn("もう一度確かめてください", individual_usage_note(mixed))
