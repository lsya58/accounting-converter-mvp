"""freee 税抜経理: 税区分ごとに消費税の行がある仕訳（E5C-02、E6 T 9801・9802・9806）を、組ごとに本体に戻す.

合成データだけ。組にするのは「本体1行＋消費税の行1行」が税区分ごとにそろうときだけ。按分はしない。
"""
from __future__ import annotations

import csv
import io
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.application.freee_source import (
    FreeeSourceError,
    load_freee_entries,
    merge_tax_rows_per_category,
)
from accounting_converter.application.freee_tax_lines import pair_tax_rows_per_category
from tests.test_freee_e5b import parse
from tests.test_freee_e5b2 import journal, side, tax_row
from tests.test_freee_e5c import deduction_row_sale, mixed_rate_purchase
from tests.test_freee_journal_csv import _csv
from tests.test_freee_to_jdl import FreeeToJdlCase

R8 = {"借方軽減税率有無": "1"}
R8C = {"貸方軽減税率有無": "1"}


def mixed_sale(no="1", jid="8800000801"):  # 9801 form: 売上 10%・8%（軽）、消費税の行は逆順（8% → 10%）
    return journal(no, jid, [
        {**side("借方", "合成現金", "3280", memo="合成"), **side("貸方", "合成売上", "2000", "課税売上10%", "10", "500", "合成")},
        {**side("貸方", "合成売上", "1000", "課税売上8%（軽）", "8", "500"), **R8C},
        {**tax_row("貸方", "80", "課税売上8%（軽）", rate="8"), **R8C},
        tax_row("貸方", "200", "課税売上10%"),
    ], day="2026-12-11")


def sale_and_purchase(no="2", jid="8800000802"):  # 9806 form: 仮受は貸方・仮払は借方
    return journal(no, jid, [
        {**side("借方", "合成仕入", "1000", "課対仕入10%", "10", "610", "合成"),
         **side("貸方", "合成売上", "2000", "課税売上10%", "10", "500", "合成")},
        {**side("借方", "合成現金", "1100")},
        tax_row("借方", "100", "課対仕入10%"),
        tax_row("貸方", "200", "課税売上10%"),
    ], day="2026-12-11")


def entry_of(rows):
    return parse(NEW_CSV_97_HEADER, list(rows)).entries[0]


class PairTest(unittest.TestCase):
    def test_observed_forms_pair_by_category(self):
        for rows in (mixed_rate_purchase(), mixed_sale()):
            with self.subTest():
                pairs = pair_tax_rows_per_category(entry_of(rows))
                self.assertIsNotNone(pairs)
                self.assertEqual(2, len(pairs))

    def test_merged_amounts(self):
        merged = merge_tax_rows_per_category(entry_of(mixed_sale()))
        got = sorted((l.account, l.amount, l.tax_info.tax_amount if l.tax_info else None) for l in merged.lines)
        self.assertEqual([("合成売上", Decimal("1080"), Decimal("80")), ("合成売上", Decimal("2200"), Decimal("200")),
                          ("合成現金", Decimal("3280"), None)], got)
        self.assertTrue(merged.is_balanced())
        self.assertNotIn("仮受消費税", {l.account for l in merged.lines})

    def test_unsafe_forms_are_not_paired(self):
        two_bases_one_row = journal("3", "8800000803", [  # 10% の本体が2行で消費税の行は1行（まとめ）＋ 8% 1組
            {**side("借方", "合成現金", "3280"), **side("貸方", "合成売上", "1000", "課税売上10%", "10")},
            side("貸方", "合成売上", "1000", "課税売上10%", "10"),
            {**side("貸方", "合成売上", "1000", "課税売上8%（軽）", "8"), **R8C},
            {**tax_row("貸方", "80", "課税売上8%（軽）", rate="8"), **R8C},
            tax_row("貸方", "200", "課税売上10%"),
        ])
        too_big = journal("5", "8800000805", [  # 消費税の行 ≥ 本体
            {**side("借方", "合成現金", "5080"), **side("貸方", "合成売上", "2000", "課税売上10%", "10")},
            {**side("貸方", "合成売上", "1000", "課税売上8%（軽）", "8"), **R8C},
            {**tax_row("貸方", "80", "課税売上8%（軽）", rate="8"), **R8C},
            tax_row("貸方", "2000", "課税売上10%"),
        ])
        no_partner = journal("4", "8800000804", [  # 8% の消費税の行に本体がない
            {**side("借方", "合成現金", "2280"), **side("貸方", "合成売上", "2000", "課税売上10%", "10")},
            {**tax_row("貸方", "80", "課税売上8%（軽）", rate="8"), **R8C},
            tax_row("貸方", "200", "課税売上10%"),
        ])
        for rows in (two_bases_one_row, too_big, no_partner, deduction_row_sale()):
            with self.subTest():
                self.assertIsNone(pair_tax_rows_per_category(entry_of(rows)))

    def test_single_tax_row_is_left_to_the_single_rule(self):
        from tests.test_freee_e5b2 import purchase
        self.assertIsNone(pair_tax_rows_per_category(entry_of(purchase())))


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def load(self, *journals):
        path = Path(self.tmp.name) / "freee.csv"
        path.write_bytes(_csv(NEW_CSV_97_HEADER, [row for j in journals for row in j]))
        return load_freee_entries(path)

    def test_mixed_rates_load(self):
        entries = self.load(mixed_rate_purchase(), mixed_sale(), sale_and_purchase())
        self.assertEqual(3, len(entries))
        self.assertTrue(all(e.is_balanced() for e in entries))

    def test_deduction_row_still_stops(self):
        with self.assertRaises(FreeeSourceError):
            self.load(deduction_row_sale())


class MixedRatesToJdlTest(FreeeToJdlCase):
    def test_checked_shape_writes_to_jdl(self):
        """売上の税率混在 1D2C は 0002 の実機往復で確かめた形（tests/evidence/freee_jdl_mixed_rate_0002_t1）."""
        code, report, out = self.run_convert(self.source(mixed_sale()))
        self.assertEqual(0, code, report)
        body = list(csv.reader(io.StringIO(out.read_bytes().decode("cp932"))))[1:]
        self.assertEqual([("10%", "2200", "200"), ("軽減8%", "1080", "80")],
                         [(row[19], row[21], row[22]) for row in body if row[21] != "0"])


class MergeMarkTest(unittest.TestCase):
    def test_merge_marks_the_entry_and_the_reason_has_text(self):
        from accounting_converter.application import freee_target as ft
        self.assertIn("JDL_MIXED_TAX_COMPOUND_UNVERIFIED", ft.BLOCKER_TEXTS)
        merged = merge_tax_rows_per_category(entry_of(mixed_sale()))
        self.assertTrue(merged.metadata["freee_tax_rows_merged_per_category"])
