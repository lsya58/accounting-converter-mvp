"""MF→JDL 税抜・原則・個別対応（0007）の往復パック（2027-03、架空10仕訳）が、今の経路の出力と同じ形かを確かめる.

エビデンス取り切りの計画（/mnt/project-files/evidence_gaps_20261213/plan.md の C2、Reo の 2026-12-13 の指示）で作るパック。
AGENTS.md の「MF→JDL の新しい probe は作らない」の例外として、往復は1回だけ（全体レビューの OK のあと）。
今の MF→JDL は税抜・原則・個別対応の会社に書けない（会社ごと止まる）ので、パックの JDL 取込ファイルは、同じ仕訳を
税抜・原則・一括比例（0002 型）の会社に書いたときに今の経路（画面と同じ道すじ）が出す本物の行の、「課区」だけを
0007 の用途区分（仕　入＝課税売上対応 / 仕共通＝共通対応 / 仕非売＝非課税売上対応）に置き換えたもの。
0007 は端数切捨てで、0002 型と同じなので、税区・消費税は変えない。

MF の元CSVは、MF テスト03 を原則・個別対応にして書き出したときの正式名をそのまま使う
（`共通課税仕入 10%`・`非課税対応仕入 (軽)8%` など、tests/evidence/returns_individual_sources_20261213/、PR 188）。
詳細は tests/evidence/mf_jdl_individual_0007_t1/README.md。

作り直し: REGENERATE_INDIVIDUAL_0007_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_individual_0007_pack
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

PACK = Path(__file__).resolve().parent / "evidence" / "mf_jdl_individual_0007_t1"
SOURCE = PACK / "mf_source_synthetic.csv"
IMPORT = PACK / "jdl_import_pack_cp932.csv"
TWIN_SETTING = next(item for item in table.SETTINGS if item.label == "税抜・原則・一括比例配分")
INDIVIDUAL_SETTING = next(item for item in table.SETTINGS if item.label == "税抜・原則・個別対応")

# 0007 エビデンス用テスト07 個別税抜（原則・個別対応・税抜・切捨て）の科目。コードは 0002 と同じ前提（PR 40 で 8661・1111 は確認済み）。
# ほかの科目の有無・略名称・正式名称・補助がないことは、PC の前に 0007 の科目一覧PDF（before）で確かめる
ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    "1311": ("普通預金", "普通預金", "普通預金"),
    "6121": ("売上高", "売上高", "売上高"),
    "8521": ("会議費", "会議費", "会議費"),
    "8571": ("保険料", "保険料", "保険料"),
    "8661": ("事務用品費", "事務用品", "事務用品費"),
    "8681": ("支払手数料", "支払手数", "支払手数料"),
    "9111": ("受取利息", "受取利息", "受取利息"),
}


def _row(no, day, debit, debit_tax, credit, credit_tax, amount, memo):
    return (no, day, debit, "", "", "", debit_tax, "", str(amount), credit, "", "", "", credit_tax, "", str(amount),
            memo, "", "")


# (MF の行, 0002 型の同じ行の税区分, 置き換える課区（None は置き換えない）)
CASES = (
    (_row("1", "2027/03/10", "事務用品費", "課税仕入 10%", "現金", "対象外", 3334, "架空 個別 課税売上対応10%"),
     "課税仕入 10%", None),
    (_row("2", "2027/03/11", "会議費", "共通課税仕入 10%", "現金", "対象外", 2200, "架空 個別 共通対応10%"),
     "課税仕入 10%", "仕共通"),
    (_row("3", "2027/03/12", "支払手数料", "非課税対応仕入 10%", "現金", "対象外", 3300, "架空 個別 非課税売上対応10%"),
     "課税仕入 10%", "仕非売"),
    (_row("4", "2027/03/13", "事務用品費", "課税仕入 (軽)8%", "現金", "対象外", 3334, "架空 個別 課税売上対応8%軽"),
     "課税仕入 (軽)8%", None),
    (_row("5", "2027/03/14", "会議費", "共通課税仕入 (軽)8%", "現金", "対象外", 1111, "架空 個別 共通対応8%軽"),
     "課税仕入 (軽)8%", "仕共通"),
    (_row("6", "2027/03/15", "支払手数料", "非課税対応仕入 (軽)8%", "現金", "対象外", 1080, "架空 個別 非課税売上対応8%軽"),
     "課税仕入 (軽)8%", "仕非売"),
    (_row("7", "2027/03/16", "普通預金", "対象外", "売上高", "課税売上 10%", 11111, "架空 個別 売上10%"),
     "課税売上 10%", None),
    (_row("8", "2027/03/17", "保険料", "非課税仕入", "現金", "対象外", 5000, "架空 個別 非課税仕入"),
     "非課税仕入", None),
    (_row("9", "2027/03/18", "普通預金", "対象外", "受取利息", "非課税売上", 5000, "架空 個別 非課税売上"),
     "非課税売上", None),
    (_row("10", "2027/03/19", "普通預金", "対象外", "現金", "対象外", 7700, "架空 個別 対象外"),
     "対象外", None),
)
ROWS = tuple(case[0] for case in CASES)
DEBIT_SCOPE, CREDIT_SCOPE = 8, 18
EXPECTED = (  # (側, 課区, 税区, 税入力方法, 消費税)。0007 の書き出しで戻ってくるはずの値
    ("D", "仕　入", "10%", "内税", "303"),
    ("D", "仕共通", "10%", "内税", "200"),
    ("D", "仕非売", "10%", "内税", "300"),
    ("D", "仕　入", "軽減8%", "内税", "246"),
    ("D", "仕共通", "軽減8%", "内税", "82"),
    ("D", "仕非売", "軽減8%", "内税", "80"),
    ("C", "売　上", "10%", "外税", "1010"),
    ("D", "非仕入", "", "", ""),
    ("C", "非売上", "", "", ""),
    (None, "", "", "", ""),
)


def _twin_row(case):
    row, twin_tax = list(case[0]), case[1]
    if row[6] not in ("", "対象外"):
        row[6] = twin_tax
    if row[13] not in ("", "対象外"):
        row[13] = twin_tax
    return tuple(row)


def mf_csv(rows) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL)
    writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
    writer.writerows(rows)
    return buffer.getvalue().encode("cp932")


def twin_route_output() -> bytes:
    run = table.run_mf_journals(TWIN_SETTING, (), accounts=ACCOUNTS, mf_rows=tuple(_twin_row(case) for case in CASES))
    if run.blocking_reasons:
        raise AssertionError(f"0002 型の会社でも今の経路で変換できません: {run.blocking_reasons}")
    return run.output


def _data(output: bytes) -> tuple[list[list[str]], list[list[str]]]:
    rows = list(csv.reader(io.StringIO(output.decode("cp932"), newline="")))
    return rows, [row for row in rows if row and not row[0].startswith("//")]


def individual_pack(output: bytes) -> bytes:
    text = output.decode("cp932")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows, data = _data(output)
    if len(data) != len(CASES):
        raise AssertionError("JDL の行の数が想定と違います")
    for row, (_mf, _twin, scope) in zip(data, CASES):
        if scope is None:
            continue
        if row[DEBIT_SCOPE] != "仕　入":
            raise AssertionError("置き換える行の課区が「仕　入」ではありません")
        row[DEBIT_SCOPE] = scope
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator=newline).writerows(rows)
    return buffer.getvalue().encode("cp932")


class Individual0007PackTest(unittest.TestCase):
    def test_pack_is_the_route_output_with_only_the_scope_replaced(self) -> None:
        source = mf_csv(ROWS)
        pack = individual_pack(twin_route_output())
        if os.environ.get("REGENERATE_INDIVIDUAL_0007_PACK"):
            SOURCE.write_bytes(source)
            IMPORT.write_bytes(pack)
        self.assertEqual(SOURCE.read_bytes(), source)
        self.assertEqual(IMPORT.read_bytes(), pack)

    def test_only_the_debit_scope_differs_from_the_route_output(self) -> None:
        _rows, route = _data(twin_route_output())
        _rows, pack = _data(IMPORT.read_bytes())
        self.assertEqual(10, len(pack))
        for before, after, case in zip(route, pack, CASES):
            self.assertEqual(30, len(after))
            changed = {index for index, (a, b) in enumerate(zip(before, after)) if a != b}
            self.assertEqual(set() if case[2] is None else {DEBIT_SCOPE}, changed)

    def test_rows_have_the_literals_0007_should_keep(self) -> None:
        _rows, pack = _data(IMPORT.read_bytes())
        for row, (side, scope, category, method, tax) in zip(pack, EXPECTED):
            with self.subTest(row=row[23]):
                self.assertEqual("1111", row[0])
                self.assertTrue(row[2].startswith("202703"))
                self.assertEqual(("", "", "", ""), (row[6], row[7], row[16], row[17]))  # 補助なし
                if side is None:
                    self.assertEqual(("", "", "", ""), (row[8], row[9], row[18], row[19]))
                    continue
                base = 8 if side == "D" else 18
                self.assertEqual((scope, category, method, tax), tuple(row[base:base + 5][i] for i in (0, 1, 2, 4)))
        # 3,334 の 10% は 303.09・8% は 246.96（切捨て 303・246）。1,111 の 8% は 82.29
        self.assertEqual(Decimal("246"), (Decimal(3334) * 8 / 108).quantize(Decimal("1"), rounding=ROUND_DOWN))

    def test_the_route_still_stops_the_individual_company(self) -> None:
        # 往復が PASS するまで、今の経路は税抜・原則・個別対応の会社に書かない（会社ごと止まる）
        verdict, reason = table.mf_company_route(INDIVIDUAL_SETTING)
        self.assertEqual(table.NOT_WRITABLE, verdict)
        self.assertIn("個別対応方式", reason)


if __name__ == "__main__":
    unittest.main()
