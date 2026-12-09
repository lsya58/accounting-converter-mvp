"""freee（税抜経理）で 8%・10% が混ざった仕訳 → JDL 0002 の実機往復パック（架空データ、PC で1回）.

freee の読み取りは税区分ごとの消費税の行を本体に戻せる（PR 138）が、変換画面の JDL 書き出し（journal_import）は
税率の混ざった課税の行が複数ある複合仕訳を実機で確かめていないので JDL_MIXED_TAX_COMPOUND_UNVERIFIED で止めている。
このパックは、その止めだけを外したときに今の書き出しが出す行そのもの（ほかの判定はすべて通す）。

作り直し:
  REGENERATE_FREEE_MIXED_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_freee_jdl_mixed_rate_pack
"""
from __future__ import annotations

import os
from dataclasses import replace
import tempfile
import unittest
from pathlib import Path

from accounting_converter.adapters.input.freee.journal_csv import NEW_CSV_97_HEADER
from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.application.freee_source import PER_CATEGORY_MERGED_KEY as MERGED_KEY
from accounting_converter.application.freee_source import load_freee_entries
from accounting_converter.domain import canonical_tax as ct
from tests.test_freee_e5b2 import journal, side, tax_row
from tests.test_freee_journal_csv import _csv

PACK = Path(__file__).parent / "evidence" / "freee_jdl_mixed_rate_0002_t1"
SOURCE = PACK / "freee_source_synthetic.csv"
IMPORT = PACK / "jdl_import_pack_cp932.csv"
MIXED = "SYSTEM_EVIDENCE:JDL_MIXED_TAX_COMPOUND_UNVERIFIED"

# 0002 エビデンス用テスト01 の科目（補助のない科目だけ。6121 は 2026-12-07 に補助を足したので使わない）
ACCOUNTS = {
    ("架空現金", None): FreeeAccount("1111 現金"),
    ("架空預金", None): FreeeAccount("1311 普通預金"),
    ("架空雑収入", None): FreeeAccount("9251 雑収入"),
    ("架空事務用品", None): FreeeAccount("8661 事務用品費"),
    ("架空会議費", None): FreeeAccount("8521 会議費"),
    ("架空手数料", None): FreeeAccount("8681 支払手数料"),
}
R8D = {"借方軽減税率有無": "1"}
R8C = {"貸方軽減税率有無": "1"}
DAY = "2027-03-1{}"


def journals():
    return (
        # M1 売上 10%・8%（軽）、消費税の行は逆順（E6 T 9801 の形）→ JDL 1D2C
        journal("1", "8800009801", [
            {**side("借方", "架空現金", "3280", memo="M1 架空 売上混在"),
             **side("貸方", "架空雑収入", "2000", "課税売上10%", "10", "", "M1 架空 売上混在")},
            {**side("貸方", "架空雑収入", "1000", "課税売上8%（軽）", "8"), **R8C},
            {**tax_row("貸方", "80", "課税売上8%（軽）", rate="8"), **R8C},
            tax_row("貸方", "200", "課税売上10%"),
        ], day=DAY.format(1)),
        # M2 仕入 10%・8%（軽）、科目が違う → JDL 2D1C
        journal("2", "8800009802", [
            {**side("借方", "架空事務用品", "1000", "課対仕入10%", "10", "", "M2 架空 仕入混在"),
             **side("貸方", "架空現金", "2180", memo="M2 架空 仕入混在")},
            {**side("借方", "架空会議費", "1000", "課対仕入8%（軽）", "8"), **R8D},
            {**tax_row("借方", "80", "課対仕入8%（軽）", rate="8"), **R8D},
            tax_row("借方", "100", "課対仕入10%"),
        ], day=DAY.format(2)),
        # M3 端数が出る金額（切捨て）: 8% 本体 3,087＋246、10% 本体 1,234＋123
        journal("3", "8800009803", [
            {**side("借方", "架空会議費", "3087", "課対仕入8%（軽）", "8", "", "M3 架空 端数"), **R8D,
             **side("貸方", "架空預金", "4690", memo="M3 架空 端数")},
            side("借方", "架空手数料", "1234", "課対仕入10%", "10"),
            {**tax_row("借方", "246", "課対仕入8%（軽）", rate="8"), **R8D},
            tax_row("借方", "123", "課対仕入10%"),
        ], day=DAY.format(3)),
        # M4 売上と仕入が同じ仕訳（E6 T 9806 の形）: 仮払は借方・仮受は貸方 → JDL 2D1C の行＋借方だけの行
        journal("4", "8800009804", [
            {**side("借方", "架空事務用品", "1000", "課対仕入10%", "10", "", "M4 架空 売上仕入"),
             **side("貸方", "架空雑収入", "2000", "課税売上10%", "10", "", "M4 架空 売上仕入")},
            side("借方", "架空現金", "1100"),
            tax_row("借方", "100", "課対仕入10%"),
            tax_row("貸方", "200", "課税売上10%"),
        ], day=DAY.format(4)),
    )


def build() -> tuple[bytes, bytes, list]:
    source = _csv(NEW_CSV_97_HEADER, [row for j in journals() for row in j])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "freee.csv"
        path.write_bytes(source)
        entries = load_freee_entries(path)
    # 止めの印（税区分ごとに戻した仕訳）だけを外して書き出す。ほかの判定はそのまま
    unmarked = [replace(e, metadata={k: v for k, v in e.metadata.items() if k != MERGED_KEY}) for e in entries]
    plans = jdi.plan_entries(unmarked, ct.FREEE, ACCOUNTS, tax_method="一括比例配分", rounding="切捨て",
                             company="税抜経理・原則課税")
    return source, jdi.render(plans).encode("cp932"), plans


class PackTest(unittest.TestCase):
    def test_pack_is_the_writer_output_without_the_mixed_stop_only(self):
        source, pack, plans = build()
        self.assertEqual([[], [], [], []], [p.blockers for p in plans])
        if os.environ.get("REGENERATE_FREEE_MIXED_PACK"):
            PACK.mkdir(exist_ok=True)
            SOURCE.write_bytes(source)
            IMPORT.write_bytes(pack)
        self.assertEqual(SOURCE.read_bytes(), source)
        self.assertEqual(IMPORT.read_bytes(), pack)

    def test_checked_shapes_now_write_the_pack_itself(self):
        """PASS（2026-12-10）のあと: 止めの印があっても、確かめた4つの形は同じ行で書く."""
        source, pack, _ = build()
        plans = self.plans(source)
        self.assertEqual([[], [], [], []], [p.blockers for p in plans])
        self.assertEqual(pack, jdi.render(plans).encode("cp932"))

    def test_other_company_settings_still_stop(self):
        source, _, _ = build()
        # 四捨五入・個別対応は今の書き出しがそもそも受け付けない（plan_entries が止める）。税込の会社で確かめる
        for kwargs in ({"company": "税込経理・原則課税"},):
            with self.subTest(**kwargs):
                try:
                    plans = self.plans(source, **kwargs)
                except jdi.JdlJournalImportError:
                    continue
                self.assertTrue(all(MIXED in p.blockers for p in plans if p.blockers), [p.blockers for p in plans])
                self.assertTrue(any(MIXED in p.blockers for p in plans))

    def test_unchecked_order_still_stops(self):
        """M1 の売上 10%・8% の並びを入れ替えた形は確かめていない."""
        rows = journal("1", "8800009811", [
            {**side("借方", "架空現金", "3280", memo="架空"),
             **side("貸方", "架空雑収入", "1000", "課税売上8%（軽）", "8", "", "架空"), **R8C},
            side("貸方", "架空雑収入", "2000", "課税売上10%", "10"),
            tax_row("貸方", "200", "課税売上10%"),
            {**tax_row("貸方", "80", "課税売上8%（軽）", rate="8"), **R8C},
        ], day=DAY.format(5))
        plans = self.plans(_csv(NEW_CSV_97_HEADER, list(rows)))
        self.assertIn(MIXED, plans[0].blockers)

    def test_subaccount_on_any_line_stops(self):
        """往復した仕訳はどれも補助なし。書き出し先の科目に補助を付けた行が1つでもあれば止める."""
        source, _, _ = build()
        with_sub = {**ACCOUNTS, ("架空現金", None): FreeeAccount("1111 現金", "0001")}
        plans = self.plans(source, accounts=with_sub)
        # M1・M2・M4 は現金の行がある。M3（預金）は補助なしのまま通る
        self.assertEqual([True, True, False, True], [MIXED in p.blockers for p in plans])

    @staticmethod
    def plans(source, accounts=ACCOUNTS, **kwargs):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "freee.csv"
            path.write_bytes(source)
            entries = load_freee_entries(path)
        options = {"tax_method": "一括比例配分", "rounding": "切捨て", "company": "税抜経理・原則課税", **kwargs}
        return jdi.plan_entries(entries, ct.FREEE, accounts, **options)

if __name__ == "__main__":
    unittest.main()
