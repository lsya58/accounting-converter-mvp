"""C4 パック: freee → JDL 0009（税抜・原則・一括比例、売上切上げ・仕入四捨五入）で PR 188 を実機確認する.

架空 5 仕訳（2027-03-15〜17。0009 の 03-22〜31 は使用済み）。全体レビューの OK のあとで PC に移す（AGENTS.md 2026-12-13）。
送るファイルは、このテストが元から作り直したバイトと同じであることを確かめる。
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.application.freee_source import load_freee_entries
from accounting_converter.domain import canonical_tax as ct
from tests.test_freee_e5b2 import journal, side, tax_row
from tests.test_freee_journal_csv import _csv

PACK = Path(__file__).parent / "evidence" / "freee_jdl_rounding_0009_t1"
ROUNDING = "売上切上げ・仕入四捨五入"
ACCOUNTS = {("架空仕入", None): FreeeAccount("8661 事務用品費", None),
            ("架空売上", None): FreeeAccount("6121 売上高", None),
            ("架空現金", None): FreeeAccount("1111 現金", None),
            ("架空預金", None): FreeeAccount("1311 普通預金", None)}


def _purchase(no, day, base, tax, category, rate, memo):
    return journal(no, f"88000093{no}", day=day, rows=[
        {**side("借方", "架空仕入", str(base), category, rate, "610", memo),
         **side("貸方", "架空現金", str(base + tax), memo=memo)},
        tax_row("借方", str(tax), category, rate=rate),
    ])


def _sale(no, day, base, tax, category, rate, memo):
    return journal(no, f"88000093{no}", day=day, rows=[
        {**side("借方", "架空預金", str(base + tax), memo=memo),
         **side("貸方", "架空売上", str(base), category, rate, "500", memo)},
        tax_row("貸方", str(tax), category, rate=rate),
    ])


def source_rows():
    return [row for j in (
        _purchase("31", "2027-03-15", 1005, 101, "課対仕入10%", "10", "C4-1 仕入10% 1106 四捨五入101"),
        _purchase("32", "2027-03-15", 1005, 100, "課対仕入10%", "10", "C4-2 仕入10% 1105 四捨五入100"),
        _sale("33", "2027-03-16", 1004, 101, "課税売上10%", "10", "C4-3 売上10% 1105 切上げ101"),
        _purchase("34", "2027-03-17", 3087, 247, "課対仕入8%（軽）", "8", "C4-4 仕入8%軽 3334 四捨五入247"),
        _sale("35", "2027-03-17", 3087, 247, "課税売上8%（軽）", "8", "C4-5 売上8%軽 3334 切上げ247"),
    ) for row in j]


class Freee0009RoundingPackTest(unittest.TestCase):
    def build(self, tmp: Path) -> tuple[bytes, bytes]:
        source = _csv(NEW_CSV_97_HEADER, source_rows())
        path = tmp / "freee.csv"
        path.write_bytes(source)
        plans = jdi.plan_entries(load_freee_entries(path), ct.FREEE, ACCOUNTS, tax_method="一括比例配分",
                                 rounding=ROUNDING)
        self.assertEqual([[]] * 5, [p.blockers for p in plans])
        return source, jdi.render(plans).encode("cp932")

    def test_pack_is_the_writer_output(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            source, pack = self.build(Path(tmp))
        self.assertEqual(source, (PACK / "freee_source_synthetic.csv").read_bytes())
        self.assertEqual(pack, (PACK / "jdl_import_pack_cp932.csv").read_bytes())
        self.assertEqual(hashlib.sha256(pack).hexdigest(), (PACK / "SHA256.txt").read_text().split()[0])


if __name__ == "__main__":
    unittest.main()
