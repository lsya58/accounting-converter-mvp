"""freee E6 R (2026-12-08): 自動で経理・請求書・口座振替 など、振替伝票以外の登録方法の仕訳を観測どおりに読む.

合成データだけ（列名・列挙値は tests/evidence/freee_e6_t1/README.md と freee スレッドの集計どおり、値は架空）。
登録方法を観測済みにしても、変換先に列のない情報（取引内容・取引先名）や決算整理の印は、これまでどおり止める。
"""
from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.input.freee import journal_csv as jc
from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.application.freee_source import FreeeSourceError, load_freee_entries, merge_tax_line
from accounting_converter.application.freee_tax_lines import BLOCKER_UNIDENTIFIED, TaxLineStatus, classify_tax_lines
from tests.test_freee_e5b import parse
from tests.test_freee_e5b2 import UNOBSERVED, diagnose, journal, side, tax_row
from tests.test_freee_journal_csv import _csv

REGISTRATION = "SYSTEM_EVIDENCE:FREEE_REGISTRATION_SOURCE_UNOBSERVED"
NON_RETAINED = "HUMAN:NON_RETAINED_INFORMATION"
COUNTERPARTY = "HUMAN:COUNTERPARTY_POLICY"
CLOSING = "SYSTEM_EVIDENCE:FREEE_CLOSING_MARKER_UNVERIFIED"
INCL = "内税・外税"


def by_deal(method, **extra):
    """取引ベースの登録方法: 取引ID あり・振替伝票ID なし（E6 R）。"""
    return {"登録した方法": method, "振替伝票ID": "", "取引ID": "6600000001", "取引支払日": "", **extra}


def auto_purchase(**extra):  # 自動で経理: 1D1C + 借方の消費税の行、取引内容に明細の文言、備考なし
    return journal("1", "8800000601", [
        {**side("借方", "合成費用", "1000", "課対仕入10%", "10", "610"), **side("貸方", "合成口座", "1100")},
        tax_row("借方", "100", "課対仕入10%"),
    ], day="2026-12-10", **by_deal("自動で経理", **extra))


def invoice_sale(**extra):  # 請求書: 本体 外税・消費税の行 内税、管理番号 INV-…、取引先名
    return journal("2", "8800000602", [
        {**side("借方", "合成売掛", "11000"),
         **side("貸方", "合成売上", "10000", "課税売上10%", "10", "500"), f"貸方{INCL}": "外税"},
        tax_row("貸方", "1000", "課税売上10%"),
    ], day="2026-12-10", **by_deal("請求書", **extra))


def transfer(transfer_id="5500000001"):  # 口座振替: 1行・両側 対象外、口座振替ID だけ（取引ID・振替伝票ID・取引支払日は空）、借方備考
    return journal("3", "8800000603", [{**side("借方", "合成現金", "10000", memo="合成 振替"), **side("貸方", "合成口座", "10000")}],
                   day="2026-12-11", 登録した方法="口座振替", 振替伝票ID="", 取引支払日="", 口座振替ID=transfer_id)


def household_split():  # 家事按分: 決算整理 1、控70 の仕入を逆向き（貸方に仕入の消費税の行）
    return journal("4", "8800000604", [
        {**side("借方", "合成事業主貸", "4400"),
         **side("貸方", "合成光熱費", "4120", "課対仕入（控70）10%", "10")},
        tax_row("貸方", "280", "課対仕入（控70）10%", account="仮払消費税", code="181"),
    ], day="2026-12-31", 決算整理仕訳="1", 期末日取引フラグ="1", **by_deal("家事按分", 取引支払日="2026-12-31"))


class E6ObservationTest(unittest.TestCase):
    def test_registration_sources_are_bound_to_e6(self):
        for source in (("自動で経理", False, True), ("請求書", False, True), ("家事按分", False, True),
                       ("減価償却", False, True), ("口座振替", False, False)):
            with self.subTest(source=source):
                self.assertEqual(jc.evidence_for_registration_source(source), (jc.E6R_EVIDENCE_ID,))
        # Never exported: 振替伝票ID on a 取引-based method, both IDs, 経費精算.
        for source in (("自動で経理", True, False), ("請求書", True, True), ("経費精算", False, True)):
            self.assertNotIn(source, jc.OBSERVED_REGISTRATION_SOURCES)

    def test_multi_tax_row_layouts_are_not_registered(self):
        # T (9801–9806): several tax rows, reverse order. Left out on the safe side.
        self.assertEqual(jc.E6R_OBSERVATION.tax_line_layouts, {((True, True), (True, False)), ((True, True), (False, True))})


class E6ReadTest(unittest.TestCase):
    def journal_blockers(self, rows):
        result, diagnosis = diagnose(list(rows))
        self.assertEqual(1, len(result.entries))
        return set(diagnosis.journal_blockers[result.entries[0].id])

    def test_auto_registered_journal_is_observed_but_statement_text_still_stops(self):
        found = self.journal_blockers(auto_purchase(取引内容="E6 合成 デンキダイ"))
        self.assertFalse({REGISTRATION, UNOBSERVED, BLOCKER_UNIDENTIFIED} & found)
        self.assertIn(NON_RETAINED, found)  # 取引内容 has no JDL column: a person decides

    def test_auto_registered_journal_without_statement_text_has_no_evidence_blocker(self):
        found = self.journal_blockers(auto_purchase())
        self.assertFalse({REGISTRATION, UNOBSERVED, NON_RETAINED, BLOCKER_UNIDENTIFIED} & found)

    def test_invoice_sale_is_identified_and_counterparty_still_stops(self):
        found = self.journal_blockers(invoice_sale(管理番号="INV-1", 貸方取引先名="合成商事"))
        self.assertFalse({REGISTRATION, UNOBSERVED, BLOCKER_UNIDENTIFIED} & found)
        self.assertIn(COUNTERPARTY, found)

    def test_transfer_is_observed(self):
        found = self.journal_blockers(transfer())
        self.assertFalse({REGISTRATION, UNOBSERVED, NON_RETAINED} & found)

    def test_household_split_still_stops(self):
        found = self.journal_blockers(household_split())
        self.assertFalse({REGISTRATION, UNOBSERVED} & found)
        self.assertTrue({CLOSING, BLOCKER_UNIDENTIFIED} <= found)

    def test_transfer_id_must_match_the_method(self):
        # 観測は「口座振替 のときだけ 口座振替ID がある」。ID が全部空の口座振替、口座振替ID のある他の方法は止める。
        self.assertIn(REGISTRATION, self.journal_blockers(transfer(transfer_id="")))
        self.assertIn(REGISTRATION, self.journal_blockers(auto_purchase(口座振替ID="5500000002")))

    def test_unobserved_method_still_blocks(self):
        rows = journal("5", "8800000605", [{**side("借方", "合成費用", "500"), **side("貸方", "合成現金", "500")}],
                       **by_deal("経費精算"))
        self.assertIn(REGISTRATION, self.journal_blockers(rows))


class OuterTaxMergeTest(unittest.TestCase):
    """外税の本体＋内税の消費税の行（請求書・外税で入力した取引）も本体に戻す。freee 自身の JDL・弥生形式が
    E5C-06 を 税込 11,000・税額 1,000 で出したのと同じ形にする。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def load(self, *journals):
        path = Path(self.tmp.name) / "freee.csv"
        path.write_bytes(_csv(NEW_CSV_97_HEADER, [row for j in journals for row in j]))
        return load_freee_entries(path)

    def test_outer_tax_base_is_merged_as_tax_included(self):
        entry = parse(NEW_CSV_97_HEADER, list(invoice_sale())).entries[0]
        self.assertIs(classify_tax_lines(entry).status, TaxLineStatus.IDENTIFIED)
        merged = merge_tax_line(entry)
        sale = next(line for line in merged.lines if line.account == "合成売上")
        self.assertEqual((Decimal("11000"), Decimal("1000")), (sale.amount, sale.tax_info.tax_amount))
        self.assertEqual("内税", sale.tax_info.metadata["freee_tax_inclusion_raw"])
        self.assertEqual("外税", sale.tax_info.metadata["freee_tax_inclusion_before_merge"])
        self.assertTrue(merged.is_balanced())

    def test_invoice_and_auto_journals_load_when_nothing_else_stops(self):
        entries = self.load(invoice_sale(), auto_purchase(), transfer())
        self.assertEqual(3, len(entries))
        self.assertTrue(all(e.is_balanced() for e in entries))

    def test_outer_tax_row_pair_never_seen_still_stops(self):
        rows = list(invoice_sale())
        rows[1] = tuple(rows[1])  # tax row 外税 (外税/外税 never exported)
        index = NEW_CSV_97_HEADER.index(f"貸方{INCL}")
        rows[1] = tuple("外税" if i == index else v for i, v in enumerate(rows[1]))
        with self.assertRaises(FreeeSourceError):
            self.load(tuple(rows))

    def test_invoice_with_several_lines_and_one_tax_row_stops(self):
        # 請求書の明細が複数行で消費税が1行にまとまっている形は按分しない（AGGREGATED で止める）。
        rows = journal("6", "8800000606", [
            {**side("借方", "合成売掛", "16500"),
             **side("貸方", "合成売上", "10000", "課税売上10%", "10", "500"), f"貸方{INCL}": "外税"},
            {**side("貸方", "合成売上", "5000", "課税売上10%", "10", "500"), f"貸方{INCL}": "外税"},
            tax_row("貸方", "1500", "課税売上10%"),
        ], day="2026-12-10", **by_deal("請求書"))
        entry = parse(NEW_CSV_97_HEADER, list(rows)).entries[0]
        self.assertIsNone(merge_tax_line(entry))
        with self.assertRaises(FreeeSourceError) as caught:
            self.load(rows)
        self.assertIn("按分しない", str(caught.exception))

    def test_statement_text_or_counterparty_stops_the_file(self):
        for journal_rows in (auto_purchase(取引内容="E6 合成 デンキダイ"), invoice_sale(貸方取引先名="合成商事")):
            with self.subTest(), self.assertRaises(FreeeSourceError) as caught:
                self.load(journal_rows)
            self.assertIn("変換できません", str(caught.exception))


if __name__ == "__main__":
    unittest.main()


class CarryDescriptionTest(OuterTaxMergeTest):
    """取引先名・明細の文言を摘要に入れる（Reo の判断 2026-12-08、MF→JDL の取引先の引き継ぎと同じ形）。"""

    def load_carry(self, *journals, carried=None):
        path = Path(self.tmp.name) / "freee.csv"
        path.write_bytes(_csv(NEW_CSV_97_HEADER, [row for j in journals for row in j]))
        return load_freee_entries(path, carry_to_description=True, carried=carried)

    @staticmethod
    def descriptions(entry):
        return {line.metadata["journal_row_description"] for line in entry.lines}

    def test_statement_text_becomes_the_description(self):
        carried = []
        (entry,) = self.load_carry(auto_purchase(取引内容="E6 合成 デンキダイ"), carried=carried)
        self.assertEqual({"E6 合成 デンキダイ"}, self.descriptions(entry))
        self.assertEqual("E6 合成 デンキダイ", entry.description)
        self.assertEqual([entry.id], carried)

    def test_counterparty_is_appended_like_mf(self):
        (entry,) = self.load_carry(invoice_sale(貸方取引先名="合成商事"))
        self.assertEqual({"取引先:合成商事"}, self.descriptions(entry))
        rows = journal("7", "8800000607", [{**side("借方", "合成現金", "500", memo="合成 入金"),
                                            **side("貸方", "合成売掛", "500", memo="合成 入金"), "貸方取引先名": "合成商事"}],
                       **by_deal("請求書"))
        (entry,) = self.load_carry(rows)
        self.assertEqual({"合成 入金 / 取引先:合成商事"}, self.descriptions(entry))

    def test_both_remark_and_statement_text_stop(self):
        rows = journal("8", "8800000608", [{**side("借方", "合成費用", "500", memo="合成 備考"),
                                            **side("貸方", "合成口座", "500", memo="合成 備考")}],
                       **by_deal("自動で経理", 取引内容="E6 合成 明細"))
        with self.assertRaises(FreeeSourceError) as caught:
            self.load_carry(rows)
        self.assertIn("摘要に入れられない形", str(caught.exception))

    def test_reference_number_is_never_dropped_silently(self):
        with self.assertRaises(FreeeSourceError) as caught:
            self.load_carry(invoice_sale(管理番号="INV-1", 貸方取引先名="合成商事"))
        self.assertIn("管理番号がある", str(caught.exception))

    def test_without_the_choice_it_still_stops_with_the_option_named(self):
        with self.assertRaises(FreeeSourceError) as caught:
            self.load(invoice_sale(貸方取引先名="合成商事"))
        self.assertIn("摘要に入れる", str(caught.exception))


from tests.test_freee_to_jdl import FreeeToJdlCase  # noqa: E402


class CarryDescriptionToJdlTest(FreeeToJdlCase):
    def test_jdl_description_and_report(self):
        import csv as _csv_module
        import io

        rows = journal("9", "8800000609", [
            {**side("借方", "合成現金", "11000"),
             **side("貸方", "合成売上", "10000", "課税売上10%", "10", "500"), f"貸方{INCL}": "外税", "貸方取引先名": "合成商事"},
            tax_row("貸方", "1000", "課税売上10%"),
        ], day="2026-11-21", **by_deal("請求書"))
        from tests.test_freee_to_jdl import FREEE_TO_JDL, JDL_ACCOUNTS

        common = ("--from", "freee", "--to", "jdl", str(self.source(rows)), "--target-accounts",
                  str(self.accounts(*JDL_ACCOUNTS)), "--jdl-tax-method", "一括比例配分", "--jdl-rounding", "切捨て",
                  "--jdl-company", "税抜経理・原則課税", "--carry-freee-description")
        sheet = self.dir / "sheet.csv"
        code, report, err = self.run_tool("sheet", *common, "--out", str(sheet))
        self.assertEqual(0, code, report + err)
        out = self.dir / "jdl.csv"
        code, report, err = self.run_tool("convert", *common, "--sheet", str(self.fill(sheet, FREEE_TO_JDL)),
                                          "--out", str(out))
        self.assertEqual(0, code, report + err)
        self.assertIn("摘要に入れた仕訳 1 件", report)
        body = list(_csv_module.reader(io.StringIO(out.read_bytes().decode("cp932"))))[1:]
        self.assertEqual(1, len(body))
        self.assertEqual(["11000", "1000"], body[0][21:23])
        self.assertEqual("取引先:合成商事", body[0][23])
