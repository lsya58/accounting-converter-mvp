"""MF→JDL 税抜・簡易（0004、第五種）の往復パック（2027-03、架空8仕訳）が、今の経路の出力と同じ形かを確かめる.

Reo さんの判断（2026-12-08 19:22 JST、0004 の税抜・簡易を1回だけ実機で確かめる）で作るパック。AGENTS.md の
「MF→JDL の新しい probe は作らない」の例外で、往復は1回だけ。今の MF→JDL は税抜・簡易の会社に書けないので、
パックの JDL 取込ファイルは、同じ仕訳を税抜・原則・一括比例（0002 型）の会社に書いたときに今の経路（画面と同じ道すじ）が
出す本物の行の、「課区」「税区」「消費税」だけを、0004 で通る形（売上は売N種、0004 は端数切捨て）に置き換えたもの。
MF の元CSVは、簡易課税の MF の事業者の書き出しと同じく、売上の税区分名に事業区分が付く（`課税売上 10% 五種`、PR 124）。
詳細は tests/evidence/mf_jdl_simplified_0004_t1/README.md。

作り直し: REGENERATE_SIMPLIFIED_0004_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_simplified_0004_pack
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

PACK = Path(__file__).resolve().parent / "evidence" / "mf_jdl_simplified_0004_t1"
SOURCE = PACK / "mf_source_synthetic.csv"
IMPORT = PACK / "jdl_import_pack_cp932.csv"
TWIN_SETTING = next(item for item in table.SETTINGS if item.label == "税抜・原則・一括比例配分")
SIMPLIFIED_SETTING = next(item for item in table.SETTINGS if item.label == "税抜・簡易")

# 0004 エビデンス用テスト04簡易（税抜・簡易・第五種・切捨て、補助なし）の科目。コードは 0002 と同じ（coverage_jdl_pc3_settings）。
# 略名称・正式名称と 8571 の有無は、PC の前に 0004 の科目一覧PDF（before）で確かめる
ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    "1311": ("普通預金", "普通預金", "普通預金"),
    "6121": ("売上高", "売上高", "売上高"),
    "8521": ("会議費", "会議費", "会議費"),
    "8571": ("保険料", "保険料", "保険料"),
    "8661": ("事務用品費", "事務用品", "事務用品費"),
    "9111": ("受取利息", "受取利息", "受取利息"),
    "9251": ("雑収入", "雑収入", "雑収入"),
}


def _row(no, day, debit, debit_tax, credit, credit_tax, amount, memo):
    return (no, day, debit, "", "", "", debit_tax, "", str(amount), credit, "", "", "", credit_tax, "", str(amount),
            memo, "", "")


# (MF の行, 10% にした同じ行の税区分, JDL で置き換える側, 課区, 税区, 税率%)。置き換えない行は側を None
CASES = (
    (_row("1", "2027/03/10", "普通預金", "対象外", "売上高", "課税売上 10% 五種", 11111, "架空 簡易 売上10% 五種"),
     "課税売上 10%", "C", "売五種", "10%", 10),
    (_row("2", "2027/03/11", "普通預金", "対象外", "売上高", "課税売上 (軽)8% 五種", 3334, "架空 簡易 売上軽減8% 五種"),
     "課税売上 10%", "C", "売五種", "軽減8%", 8),
    (_row("3", "2027/03/12", "事務用品費", "課税仕入 10%", "現金", "対象外", 3334, "架空 簡易 仕入10%"),
     "課税仕入 10%", None, None, None, None),
    (_row("4", "2027/03/13", "会議費", "課税仕入 (軽)8%", "現金", "対象外", 1111, "架空 簡易 仕入軽減8%"),
     "課税仕入 10%", "D", "仕　入", "軽減8%", 8),
    (_row("5", "2027/03/14", "保険料", "非課税仕入", "現金", "対象外", 5000, "架空 簡易 非課税仕入"),
     "非課税仕入", None, None, None, None),
    (_row("6", "2027/03/15", "普通預金", "対象外", "現金", "対象外", 7700, "架空 簡易 対象外"),
     "対象外", None, None, None, None),
    (_row("7", "2027/03/16", "普通預金", "対象外", "雑収入", "課税売上 10% 二種", 11000, "架空 簡易 売上10% 二種"),
     "課税売上 10%", "C", "売二種", "10%", 10),
    (_row("8", "2027/03/17", "普通預金", "対象外", "受取利息", "非課税売上", 5000, "架空 簡易 非課税売上"),
     "非課税売上", None, None, None, None),
)
ROWS = tuple(case[0] for case in CASES)
DEBIT = {"scope": 8, "category": 9, "amount": 11, "tax": 12}
CREDIT = {"scope": 18, "category": 19, "amount": 21, "tax": 22}
EXPECTED = (  # (側, 課区, 税区, 消費税)
    ("C", "売五種", "10%", "1010"),
    ("C", "売五種", "軽減8%", "246"),
    ("D", "仕　入", "10%", "303"),
    ("D", "仕　入", "軽減8%", "82"),
    ("D", "非仕入", "", ""),
    (None, "", "", ""),
    ("C", "売二種", "10%", "1000"),
    ("C", "非売上", "", ""),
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


def simplified_pack(output: bytes) -> bytes:
    text = output.decode("cp932")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows, data = _data(output)
    if len(data) != len(CASES):
        raise AssertionError("JDL の行の数が想定と違います")
    for row, (_mf, _twin, side, scope, category, rate) in zip(data, CASES):
        if side is None:
            continue
        columns = DEBIT if side == "D" else CREDIT
        row[columns["scope"]] = scope
        row[columns["category"]] = category
        row[columns["tax"]] = str(
            (Decimal(row[columns["amount"]]) * rate / (100 + rate)).quantize(Decimal("1"), rounding=ROUND_DOWN)
        )
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator=newline).writerows(rows)
    return buffer.getvalue().encode("cp932")


class Simplified0004PackTest(unittest.TestCase):
    def test_pack_is_the_route_output_with_tax_columns_replaced(self) -> None:
        source = mf_csv(ROWS)
        pack = simplified_pack(twin_route_output())
        if os.environ.get("REGENERATE_SIMPLIFIED_0004_PACK"):
            SOURCE.write_bytes(source)
            IMPORT.write_bytes(pack)
        self.assertEqual(SOURCE.read_bytes(), source)
        self.assertEqual(IMPORT.read_bytes(), pack)

    def test_only_scope_category_and_tax_differ_from_the_route_output(self) -> None:
        _rows, route = _data(twin_route_output())
        _rows, pack = _data(IMPORT.read_bytes())
        self.assertEqual(8, len(pack))
        for before, after, case in zip(route, pack, CASES):
            self.assertEqual(30, len(after))
            changed = {index for index, (a, b) in enumerate(zip(before, after)) if a != b}
            side = case[2]
            if side is None:
                self.assertEqual(set(), changed)
            else:
                columns = DEBIT if side == "D" else CREDIT
                self.assertLessEqual(changed, {columns["scope"], columns["category"], columns["tax"]})

    def test_rows_have_the_literals_0004_accepts(self) -> None:
        _rows, pack = _data(IMPORT.read_bytes())
        for row, (side, scope, category, tax) in zip(pack, EXPECTED):
            with self.subTest(row=row[23]):
                self.assertEqual("1111", row[0])
                self.assertTrue(row[2].startswith("202703"))
                self.assertEqual(("", "", "", ""), (row[6], row[7], row[16], row[17]))  # 0004 は補助なし
                if side is None:
                    self.assertEqual(("", "", "", ""), (row[8], row[9], row[18], row[19]))
                    continue
                columns = DEBIT if side == "D" else CREDIT
                self.assertEqual((scope, category, tax),
                                 (row[columns["scope"]], row[columns["category"]], row[columns["tax"]]))
        # 「売　上」は 0004 でファイルごと拒否される（coverage_jdl_pc3_settings）。パックに入れない
        self.assertFalse(any("売　上" in cell for row in pack for cell in row))
        # 11,111 の 10% は 1010.09（MF の値 1,010 と同じ）、3,334 の 8% は 246.96（切捨て 246・四捨五入 247）
        self.assertEqual(Decimal("1010"), (Decimal(11111) * 10 / 110).quantize(Decimal("1"), rounding=ROUND_DOWN))

    def test_route_now_writes_exactly_the_round_tripped_pack(self) -> None:
        # 往復 PASS（EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001）のあと、今の経路（画面と同じ道すじ）が
        # 税抜・簡易の会社に、実機で一致したパックと1バイトも違わない取込ファイルを書く
        run = table.run_mf_journals(SIMPLIFIED_SETTING, (), accounts=ACCOUNTS, mf_rows=ROWS)
        self.assertEqual((), run.blocking_reasons)
        self.assertEqual(IMPORT.read_bytes(), run.output)


if __name__ == "__main__":
    unittest.main()
