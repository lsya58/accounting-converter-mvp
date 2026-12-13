"""C7 パック: JDL 0002（税抜・原則・一括比例・切捨て）に、課区 売上返・仕入返・貸倒 の行を取り込めるか確かめる.

返品・値引き・貸倒は、まだ共通の税区分（canonical_tax）に「返還・貸倒」の次元がなく、どの経路でも書けない。
実装の前に、JDL がこの課区を CSV でどう受け取り、どう書き出すかを確かめる（0002 の課区一覧は 2026-12-13 に確認済み）。
課区の名前が違うとファイル全体が拒否されるので、課区ごとに別のファイルにする。貸倒は全角空白ありとなしの 2 案を作り、
a が拒否されたとき（1 件も入らなかったとき）だけ b を送る。
架空の仕訳、2027-02-10〜12。行の形は軽い書き出しと同じ（売上は外税・税込金額、仕入は内税）。
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

from accounting_converter.adapters.output.jdl import journal_import as jdi

PACK = Path(__file__).parent / "evidence" / "jdl_returns_baddebt_0002_t1"


def _row(day, debit, credit, memo):
    """debit/credit: (科目, 課区, 税区, 税入力方法, 金額, 消費税)."""
    def side(code, scope="", rate="", method="", amount="", tax="0"):
        return [code, "", "", "", "", scope, rate, method, amount, tax]
    return ["1111", "", day, *side(*debit), *side(*credit), memo, "", "", "", "", "", ""]


def _with_debit_sub(row, sub):
    row[6] = sub
    return row


FILES = {
    "r1_sales_return_cp932.csv": [
        _row("20270210", ("6121", "売上返", "10%", "外税", "1100", "100"), ("1311", "", "", "", "1100"),
             "C7-R1-1 売上返 10% 1100 税100"),
        _row("20270210", ("6121", "売上返", "軽減8%", "外税", "1080", "80"), ("1311", "", "", "", "1080"),
             "C7-R1-2 売上返 軽減8% 1080 税80"),
    ],
    # r1 は 6121 に補助があるため丸ごと拒否された（2026-12-13、ログ「科目に補助が設定されています」）。補助 0001 をつけた版
    "r1b_sales_return_sub_cp932.csv": [
        _with_debit_sub(_row("20270210", ("6121", "売上返", "10%", "外税", "1100", "100"), ("1311", "", "", "", "1100"),
                             "C7-R1-1 売上返 10% 1100 税100"), "0001"),
        _with_debit_sub(_row("20270210", ("6121", "売上返", "軽減8%", "外税", "1080", "80"), ("1311", "", "", "", "1080"),
                             "C7-R1-2 売上返 軽減8% 1080 税80"), "0001"),
    ],
    "r2_purchase_return_cp932.csv": [
        _row("20270211", ("1311", "", "", "", "1100"), ("8661", "仕入返", "10%", "内税", "1100", "100"),
             "C7-R2-1 仕入返 10% 1100 税100"),
        _row("20270211", ("1311", "", "", "", "1080"), ("8661", "仕入返", "軽減8%", "内税", "1080", "80"),
             "C7-R2-2 仕入返 軽減8% 1080 税80"),
    ],
    "r3a_bad_debt_cp932.csv": [
        _row("20270212", ("8681", "貸　倒", "10%", "内税", "1100", "100"), ("1111", "", "", "", "1100"),
             "C7-R3 貸倒 10% 1100 税100"),
    ],
    "r3b_bad_debt_cp932.csv": [
        _row("20270212", ("8681", "貸倒", "10%", "内税", "1100", "100"), ("1111", "", "", "", "1100"),
             "C7-R3 貸倒 10% 1100 税100"),
    ],
}


def header() -> str:
    return (PACK.parent / "freee_jdl_rounding_0009_t1" / "jdl_import_pack_cp932.csv").read_bytes().decode(
        "cp932").split("\r\n")[0]


def build(name: str) -> bytes:
    lines = [header(), *(",".join(row) for row in FILES[name])]
    return ("\r\n".join(lines) + "\r\n").encode("cp932")


class Jdl0002ReturnsPackTest(unittest.TestCase):
    def test_files_and_sha(self):
        sums = dict(line.split()[::-1] for line in (PACK / "SHA256.txt").read_text().splitlines())
        for name in FILES:
            data = build(name)
            self.assertEqual(data, (PACK / name).read_bytes(), name)
            self.assertEqual(hashlib.sha256(data).hexdigest(), sums[name], name)
            for line in data.decode("cp932").split("\r\n")[1:-1]:
                self.assertEqual(jdi.COLUMN_COUNT, len(line.split(",")))
                self.assertIsNone(jdi.description_problem(line.split(",")[23]))


if __name__ == "__main__":
    unittest.main()
