"""MF→JDL 税込・原則・一括比例（0011）の往復パック（2027-03-20〜26、架空7仕訳）が、今の経路の出力と同じ形かを確かめる.

エビデンス取り切りの計画（/mnt/project-files/evidence_gaps_20261213/plan.md の C1、Reo の 2026-12-13 の指示）で作るパック。
AGENTS.md の「MF→JDL の新しい probe は作らない」の例外として、往復は1回だけ（全体レビューの OK のあと）。
今の MF→JDL は税込・原則・一括比例の会社に書けない（会社ごと止まる）。パックの JDL 取込ファイルは、同じ仕訳を
税込・原則・個別対応（0003 型）の会社に書いたときに今の経路（画面と同じ道すじ）が出す本物の行を、そのまま使う。
税込の会社では、課区（仕　入・売　上・非仕入・非売上）・税区は同じで、税入力方法は空欄・消費税 0（JDL が会社の
端数処理で計算し直す）。0011 は切捨て。個別対応の「仕　入」は課税売上対応の意味だが、一括比例の会社でも課区の文字は同じ。
詳細は tests/evidence/mf_jdl_taxincl_lump_0011_t1/README.md。

作り直し: REGENERATE_TAXINCL_LUMP_0011_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_taxincl_lump_0011_pack
"""
from __future__ import annotations

import csv
import io
import os
import unittest
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import MONEYFORWARD_OBSERVED_HEADER
from accounting_converter.tools import jdl_company_route_table as table

PACK = Path(__file__).resolve().parent / "evidence" / "mf_jdl_taxincl_lump_0011_t1"
SOURCE = PACK / "mf_source_synthetic.csv"
IMPORT = PACK / "jdl_import_pack_cp932.csv"
TWIN_SETTING = next(item for item in table.SETTINGS if item.label == "税込・原則・個別対応")
LUMP_SETTING = next(item for item in table.SETTINGS if item.label == "税込・原則・一括比例配分")

# 0011 エビデンス用テスト11 税込一括 の科目（作成時の記録: 1111・1311・6121・8521・8661・8681・9111・9251、補助なし）。有無・略名称・正式名称・補助がないことは、
# PC の前に 0011 の科目一覧PDF（before）で確かめる
ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    "1311": ("普通預金", "普通預金", "普通預金"),
    "6121": ("売上高", "売上高", "売上高"),
    "8661": ("事務用品費", "事務用品", "事務用品費"),
    "9111": ("受取利息", "受取利息", "受取利息"),
    "8681": ("支払手数料", "支払手数", "支払手数料"),
}


def _row(no, day, debit, debit_tax, credit, credit_tax, amount, memo):
    return (no, day, debit, "", "", "", debit_tax, "", str(amount), credit, "", "", "", credit_tax, "", str(amount),
            memo, "", "")


ROWS = (
    _row("1", "2027/03/20", "事務用品費", "課税仕入 10%", "現金", "対象外", 2207, "架空 税込一括 仕入10%"),
    _row("2", "2027/03/21", "事務用品費", "課税仕入 (軽)8%", "現金", "対象外", 1111, "架空 税込一括 仕入8%軽"),
    _row("3", "2027/03/22", "普通預金", "対象外", "売上高", "課税売上 10%", 11111, "架空 税込一括 売上10%"),
    _row("4", "2027/03/23", "普通預金", "対象外", "売上高", "課税売上 (軽)8%", 2223, "架空 税込一括 売上8%軽"),
    _row("5", "2027/03/24", "支払手数料", "非課税仕入", "普通預金", "対象外", 5000, "架空 税込一括 非課税仕入"),
    _row("6", "2027/03/25", "普通預金", "対象外", "受取利息", "非課税売上", 5000, "架空 税込一括 非課税売上"),
    _row("7", "2027/03/26", "普通預金", "対象外", "現金", "対象外", 7700, "架空 税込一括 対象外"),
)
EXPECTED = (  # (側, 課区, 税区, JDL が切捨てで計算し直すはずの消費税（集計表で見る）)
    ("D", "仕　入", "10%", 200),
    ("D", "仕　入", "軽減8%", 82),
    ("C", "売　上", "10%", 1010),
    ("C", "売　上", "軽減8%", 164),
    ("D", "非仕入", "", None),
    ("C", "非売上", "", None),
    (None, "", "", None),
)


def mf_csv(rows) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL)
    writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
    writer.writerows(rows)
    return buffer.getvalue().encode("cp932")


def twin_route_output() -> bytes:
    run = table.run_mf_journals(TWIN_SETTING, (), accounts=ACCOUNTS, mf_rows=ROWS)
    if run.blocking_reasons:
        raise AssertionError(f"0003 型の会社でも今の経路で変換できません: {run.blocking_reasons}")
    return run.output


def _data(output: bytes) -> list[list[str]]:
    rows = list(csv.reader(io.StringIO(output.decode("cp932"), newline="")))
    return [row for row in rows if row and not row[0].startswith("//")]


class TaxInclLump0011PackTest(unittest.TestCase):
    def test_pack_is_the_route_output_as_is(self) -> None:
        source = mf_csv(ROWS)
        pack = twin_route_output()
        if os.environ.get("REGENERATE_TAXINCL_LUMP_0011_PACK"):
            SOURCE.write_bytes(source)
            IMPORT.write_bytes(pack)
        self.assertEqual(SOURCE.read_bytes(), source)
        self.assertEqual(IMPORT.read_bytes(), pack)

    def test_rows_have_the_literals_0011_should_keep(self) -> None:
        pack = _data(IMPORT.read_bytes())
        self.assertEqual(len(ROWS), len(pack))
        for row, (side, scope, category, _tax) in zip(pack, EXPECTED):
            with self.subTest(row=row[23]):
                self.assertEqual(30, len(row))
                self.assertEqual("1111", row[0])
                self.assertTrue(row[2].startswith("202703"))
                self.assertEqual(("", "", "", ""), (row[6], row[7], row[16], row[17]))  # 補助なし
                # 税込の会社: 税入力方法は空欄、消費税は 0（JDL が計算し直す）
                self.assertIn(row[10], ("",))
                self.assertIn(row[20], ("",))
                if side is None:
                    self.assertEqual(("", "", "", ""), (row[8], row[9], row[18], row[19]))
                    continue
                base = 8 if side == "D" else 18
                self.assertEqual((scope, category), (row[base], row[base + 1]))

    def test_no_individual_use_scopes_are_sent_to_the_lump_company(self) -> None:
        # 全体レビュー 2026-12-13: 一括比例の会社に個別対応の用途区分（仕共通・仕非売）を送ると、拒否されるか意味が変わる
        text = IMPORT.read_bytes().decode("cp932")
        for scope in ("仕共通", "仕非売"):
            self.assertNotIn(scope, text)

    def test_expected_recomputed_tax_is_the_floor(self) -> None:
        for row, (_side, _scope, category, tax) in zip(ROWS, EXPECTED):
            if tax is None:
                continue
            rate = Decimal("8") if category == "軽減8%" else Decimal("10")
            amount = Decimal(row[8])
            self.assertEqual(Decimal(tax), (amount * rate / (100 + rate)).quantize(Decimal("1"), rounding=ROUND_DOWN))
            # 端数が出る金額にしてある（切捨てと四捨五入・切上げで違う、または切上げと違う）
            self.assertNotEqual(amount * rate % (100 + rate), 0)

    def test_the_route_still_stops_the_lump_company(self) -> None:
        # 往復が PASS するまで、今の経路は税込・原則・一括比例の会社に書かない（会社ごと止まる）
        verdict, reason = table.mf_company_route(LUMP_SETTING)
        self.assertEqual(table.NOT_WRITABLE, verdict)
        self.assertIn("一括比例配分方式", reason)


if __name__ == "__main__":
    unittest.main()
