"""MF→JDL 税抜（0002）の軽減8%の往復パック（2027-03、架空6仕訳）が、今の経路の出力と同じ形かを確かめる.

Reo さんの判断（2026-12-08 19:42 JST「例外として1回だけやる」）で作るパック。AGENTS.md の「MF→JDL の新しい probe は
作らない」の例外で、往復は1回だけ。今の経路は軽減8%を出せないので、パックの JDL 取込ファイルは、同じ仕訳を 10% にしたときに
今の MF→JDL の経路（画面と同じ道すじ: analyze → save_confirmed_profile → prepare → execute）が出す本物の行の、
「税区」を「軽減8%」に、「消費税」を 0002 の端数処理（切捨て）の 8/108 に置き換えたもの（ほかの列は1文字も変えない）。
軽減8%は、往復が一致したあと製品化の PR で、一致した税区分×側×科目（形）だけ開ける。
詳細は tests/evidence/mf_jdl_reduced8_0002_t1/README.md。

パックを作り直すとき（中身を変えたときだけ）:
  REGENERATE_REDUCED8_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_reduced8_pack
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

PACK = Path(__file__).resolve().parent / "evidence" / "mf_jdl_reduced8_0002_t1"
SOURCE = PACK / "mf_source_synthetic.csv"
IMPORT = PACK / "jdl_import_pack_cp932.csv"
SETTING = next(item for item in table.SETTINGS if item.label == "税抜・原則・一括比例配分")

# 0002 エビデンス用テスト01 の科目（コード → MF の科目名, JDL の略名称, 正式名称）。補助は 1551-0001・6121-0001 だけ使う
ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    "1311": ("普通預金", "普通預金", "普通預金"),
    "1551": ("売掛金", "売掛金", "売掛金"),
    "6121": ("売上高", "売上高", "売上高"),
    "8521": ("会議費", "会議費", "会議費"),
    "8661": ("事務用品費", "事務用品", "事務用品費"),
    "8681": ("支払手数料", "支払手数", "支払手数料"),
    "9251": ("雑収入", "雑収入", "雑収入"),
}
SUBACCOUNTS = (("売掛金", "架空商事テスト", "0001"), ("売上高", "テスト売上補助01", "0001"))
P8, S8, P10, S10 = "課税仕入 (軽)8%", "課税売上 (軽)8%", "課税仕入 10%", "課税売上 10%"


def _row(no, day, debit, debit_tax, debit_amount, credit, credit_tax, credit_amount, memo, debit_sub="", credit_sub=""):
    return (no, day, debit, debit_sub, "", "", debit_tax, "", str(debit_amount) if debit_amount != "" else "",
            credit, credit_sub, "", "", credit_tax, "", str(credit_amount) if credit_amount != "" else "", memo, "", "")


# 軽減8%の MF の仕訳帳（このパックで確かめたい形）。金額は端数が出るもの（3,334: 切捨て 246・四捨五入 247）
ROWS = (
    _row("1", "2027/03/01", "事務用品費", P8, 1111, "現金", "対象外", 1111, "架空 軽減8%仕入 科目1"),
    _row("2", "2027/03/02", "会議費", P8, 3334, "現金", "対象外", 3334, "架空 軽減8%仕入 科目2"),
    _row("3", "2027/03/03", "支払手数料", P8, 5000, "普通預金", "対象外", 5000, "架空 軽減8%仕入 科目3"),
    _row("4", "2027/03/04", "普通預金", "対象外", 11880, "雑収入", S8, 11880, "架空 軽減8%売上 9251"),
    _row("5", "2027/03/05", "売掛金", "対象外", 3334, "売上高", S8, 3334, "架空 軽減8%売上 6121補助",
         debit_sub="架空商事テスト", credit_sub="テスト売上補助01"),
    _row("6", "2027/03/06", "会議費", P8, 2160, "現金", "対象外", 3260, "架空 2D1C 軽減8%"),
    _row("6", "2027/03/06", "事務用品費", P10, 1100, "", "", "", "架空 2D1C 10%"),
)
# 10% にした同じ仕訳（今の経路が書ける形）
TWIN = tuple(tuple({P8: P10, S8: S10}.get(cell, cell) for cell in row) for row in ROWS)
# JDL の行ごとに、軽減8%へ置き換える側（D/C）。2D1C の2行目は 10% のまま
REDUCED_SIDE = ("D", "D", "D", "C", "C", "D", None)
DEBIT_CATEGORY, DEBIT_TAX, CREDIT_CATEGORY, CREDIT_TAX = 9, 12, 19, 22
EXPECTED_TAX = (82, 246, 370, 880, 246, 160)


def mf_csv(rows) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL)
    writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
    writer.writerows(rows)
    return buffer.getvalue().encode("cp932")


def twin_route_output() -> bytes:
    run = table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=TWIN, subaccounts=SUBACCOUNTS)
    if run.blocking_reasons:
        raise AssertionError(f"10% の形でも今の経路で変換できません: {run.blocking_reasons}")
    return run.output


def reduced8_pack(output: bytes) -> bytes:
    text = output.decode("cp932")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows = list(csv.reader(io.StringIO(text, newline="")))
    data = [row for row in rows if row and not row[0].startswith("//")]
    if len(data) != len(REDUCED_SIDE):
        raise AssertionError("JDL の行の数が想定と違います")
    for row, side in zip(data, REDUCED_SIDE):
        if side is None:
            continue
        category, tax, amount = (
            (DEBIT_CATEGORY, DEBIT_TAX, 11) if side == "D" else (CREDIT_CATEGORY, CREDIT_TAX, 21)
        )
        if row[category] != "10%":
            raise AssertionError(f"10% の行ではありません: {row}")
        row[category] = "軽減8%"
        row[tax] = str((Decimal(row[amount]) * 8 / 108).quantize(Decimal("1"), rounding=ROUND_DOWN))
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator=newline).writerows(rows)
    return buffer.getvalue().encode("cp932")


class Reduced8PackTest(unittest.TestCase):
    def test_pack_is_the_ten_percent_route_output_with_two_columns_replaced(self) -> None:
        source = mf_csv(ROWS)
        pack = reduced8_pack(twin_route_output())
        if os.environ.get("REGENERATE_REDUCED8_PACK"):
            SOURCE.write_bytes(source)
            IMPORT.write_bytes(pack)
        self.assertEqual(SOURCE.read_bytes(), source)
        self.assertEqual(IMPORT.read_bytes(), pack)

    def test_only_tax_category_and_tax_amount_differ_from_the_route_output(self) -> None:
        route = [row for row in csv.reader(io.StringIO(twin_route_output().decode("cp932"), newline=""))
                 if row and not row[0].startswith("//")]
        pack = [row for row in csv.reader(io.StringIO(IMPORT.read_bytes().decode("cp932"), newline=""))
                if row and not row[0].startswith("//")]
        self.assertEqual(7, len(pack))
        taxes = []
        for before, after, side in zip(route, pack, REDUCED_SIDE):
            self.assertEqual(30, len(after))
            changed = {index for index, (a, b) in enumerate(zip(before, after)) if a != b}
            if side is None:
                self.assertEqual(set(), changed)
                continue
            columns = {DEBIT_CATEGORY, DEBIT_TAX} if side == "D" else {CREDIT_CATEGORY, CREDIT_TAX}
            self.assertLessEqual(changed, columns)
            self.assertEqual("軽減8%", after[min(columns)])
            taxes.append(int(after[max(columns)]))
        self.assertEqual(list(EXPECTED_TAX), taxes)
        # 3,334 は切捨て（0002）で 246。四捨五入なら 247 になる金額
        self.assertEqual(247, int((Decimal(3334) * 8 / 108).quantize(Decimal("1"))))

    def test_shapes_and_accounts(self) -> None:
        pack = [row for row in csv.reader(io.StringIO(IMPORT.read_bytes().decode("cp932"), newline=""))
                if row and not row[0].startswith("//")]
        self.assertEqual(["1111"] * 5 + ["1110", "1101"], [row[0] for row in pack])
        self.assertEqual(["8661", "8521", "8681"], [row[3] for row in pack[:3]])           # 仕入は3科目
        self.assertEqual([("仕　入", "内税")] * 3, [(row[8], row[10]) for row in pack[:3]])
        self.assertEqual(["9251", "6121"], [row[13] for row in pack[3:5]])                  # 売上は 9251 と 6121
        self.assertEqual([("売　上", "外税")] * 2, [(row[18], row[20]) for row in pack[3:5]])
        self.assertEqual(("0001", "テスト売上補助01"), (pack[4][16], pack[4][17]))            # 税のある側に補助
        self.assertEqual(("0001", "架空商事テスト"), (pack[4][6], pack[4][7]))
        self.assertEqual(("仕　入", "10%", "内税", "100"), tuple(pack[6][8:11] + [pack[6][12]]))
        self.assertTrue(all(row[2].startswith("202703") for row in pack))

    def test_route_now_writes_exactly_the_round_tripped_pack(self) -> None:
        # 往復 PASS（EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001）のあと、今の経路（画面と同じ道すじ）が
        # 実機で一致したパックと1バイトも違わない取込ファイルを書く
        run = table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=ROWS, subaccounts=SUBACCOUNTS)
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual(IMPORT.read_bytes(), run.output)

if __name__ == "__main__":
    unittest.main()
