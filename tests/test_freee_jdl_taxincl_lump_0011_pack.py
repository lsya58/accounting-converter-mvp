"""C6 パック: freee → JDL 0011（税込・原則・一括比例・切捨て）で、軽い書き出しの「税込・一括」を実機確認する.

経路表では 0003（税込・個別）の結果から「書ける（見込み）」としていた。0011 で 5 区分を取り込み、消費税集計表で
JDL が切捨てで計算し直した税額が元の税額と同じかを見る（税込の会社は再Exportで税額が 0 になるため）。
架空 5 仕訳、2027-03-15〜17。全体レビューの OK のあとで PC に移す（AGENTS.md 2026-12-13、C0〜C5 の続き）。
"""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.application.freee_source import load_freee_entries
from accounting_converter.domain import canonical_tax as ct
from tests.test_freee_e5b2 import journal, side, tax_row
from tests.test_freee_journal_csv import _csv

PACK = Path(__file__).parent / "evidence" / "freee_jdl_taxincl_lump_0011_t1"
ACCOUNTS = {("架空仕入", None): FreeeAccount("8661 事務用品費", None),
            ("架空売上", None): FreeeAccount("6121 売上高", None),
            ("架空現金", None): FreeeAccount("1111 現金", None),
            ("架空預金", None): FreeeAccount("1311 普通預金", None)}


def _purchase(no, day, base, tax, category, rate, memo):
    rows = [{**side("借方", "架空仕入", str(base), category, rate, "610", memo),
             **side("貸方", "架空現金", str(base + tax), memo=memo)}]
    if tax:
        rows.append(tax_row("借方", str(tax), category, rate=rate))
    return journal(no, f"88000110{no}", day=day, rows=rows)


def _sale(no, day, base, tax, category, rate, memo):
    return journal(no, f"88000110{no}", day=day, rows=[
        {**side("借方", "架空預金", str(base + tax), memo=memo),
         **side("貸方", "架空売上", str(base), category, rate, "500", memo)},
        tax_row("貸方", str(tax), category, rate=rate),
    ])


def source_rows():
    return [row for j in (
        _purchase("61", "2027-03-15", 1006, 100, "課対仕入10%", "10", "C6-1 仕入10% 1106 切捨て100"),
        _purchase("62", "2027-03-15", 3088, 246, "課対仕入8%（軽）", "8", "C6-2 仕入8%軽 3334 切捨て246"),
        _sale("63", "2027-03-16", 3031, 303, "課税売上10%", "10", "C6-3 売上10% 3334 切捨て303"),
        _sale("64", "2027-03-16", 1024, 81, "課税売上8%（軽）", "8", "C6-4 売上8%軽 1105 切捨て81"),
        journal("65", "8800011065", day="2027-03-17", rows=[
            {**side("借方", "架空預金", "5000", memo="C6-5 対象外 振替 5000"),
             **side("貸方", "架空現金", "5000", memo="C6-5 対象外 振替 5000")}]),
    ) for row in j]


def build() -> tuple[bytes, bytes, list]:
    source = _csv(NEW_CSV_97_HEADER, source_rows())
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "freee.csv"
        path.write_bytes(source)
        plans = jdi.plan_entries(load_freee_entries(path), ct.FREEE, ACCOUNTS, tax_method="一括比例配分",
                                 rounding="切捨て", company=jdi.TAX_INCLUSIVE)
    return source, jdi.render(plans).encode("cp932"), plans


class Freee0011TaxInclusiveLumpPackTest(unittest.TestCase):
    def test_pack_is_the_writer_output(self):
        source, pack, plans = build()
        self.assertEqual([[]] * 5, [p.blockers for p in plans])
        self.assertEqual(source, (PACK / "freee_source_synthetic.csv").read_bytes())
        self.assertEqual(pack, (PACK / "jdl_import_pack_cp932.csv").read_bytes())
        self.assertEqual(hashlib.sha256(pack).hexdigest(), (PACK / "SHA256.txt").read_text().split()[0])


if __name__ == "__main__":
    unittest.main()
