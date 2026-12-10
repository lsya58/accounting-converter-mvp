"""0009（顧問先 B と同じ設定・製造原価あり）の MF→JDL 往復パック（2026-12-10、Reo の例外決定で1回だけ）.

0009: 税抜・原則・一括比例、端数 売上切上げ・仕入四捨五入、製造原価 使用する（科目は 7231〜7931 が製造原価の区分）。
すべて架空の仕訳。今の経路が書ける「双子」（切捨ての会社 0002 型の出力）から作り、消費税の列だけを置き換える。

- part1: 会社の端数で計算した税額（四捨五入・切上げ）と、切捨ての税額を両方送る。製造原価の科目（7241・7481）への仕入も入れる。
- part2: 消費税の列を空欄にした2件（JDL が会社の端数で計算するか）。ファイルごと拒否されてもよいように part1 と分ける。

作り直し: REGENERATE_0009_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_0009_pack
"""
from __future__ import annotations

import csv
import io
import os
import unittest
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path

from accounting_converter.adapters.output.jdl.models import JdlTaxRounding
from accounting_converter.application import moneyforward_conversion_workflow as wf
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import P8, P10, S8, S10, SETTING, _row, mf_csv

ROOT = Path(__file__).resolve().parent / "evidence" / "mf_jdl_0009_manufacturing_rounding"
DEBIT_TAX, CREDIT_TAX = 12, 22

# 0009 の科目一覧 PDF（before、SHA a68a1215…0fed）の名前どおり
ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    "1311": ("普通預金", "普通預金", "普通預金"),
    "6121": ("売上高", "売上高", "売上高"),
    "7241": ("主要材料費", "主要材料", "主要材料費"),
    "7481": ("外注加工費", "外注加工", "外注加工費"),
    "7651": ("消耗品費", "消耗品費", "消耗品費"),
    "8661": ("事務用品費", "事務用品", "事務用品費"),
}

# (MF の行, 税のある側, 送る税額の決め方)。決め方: company = 0009 の端数（仕入 四捨五入・売上 切上げ）、floor = 切捨て
PART1 = (
    (_row("1", "2027/03/22", "事務用品費", P10, 1106, "現金", "対象外", 1106, "架空09 仕入10% 四捨五入"), "D", "company"),
    (_row("2", "2027/03/22", "事務用品費", P10, 1106, "現金", "対象外", 1106, "架空09 仕入10% 切捨て"), "D", "floor"),
    (_row("3", "2027/03/23", "普通預金", "対象外", 1105, "売上高", S10, 1105, "架空09 売上10% 切上げ"), "C", "company"),
    (_row("4", "2027/03/23", "普通預金", "対象外", 1105, "売上高", S10, 1105, "架空09 売上10% 切捨て"), "C", "floor"),
    (_row("5", "2027/03/24", "事務用品費", P8, 3334, "現金", "対象外", 3334, "架空09 軽減8%仕入 四捨五入"), "D", "company"),
    (_row("6", "2027/03/24", "普通預金", "対象外", 3334, "売上高", S8, 3334, "架空09 軽減8%売上 切上げ"), "C", "company"),
    (_row("7", "2027/03/25", "主要材料費", P10, 1106, "現金", "対象外", 1106, "架空09 製造 材料10% 四捨五入"), "D", "company"),
    (_row("8", "2027/03/25", "外注加工費", P10, 1100, "現金", "対象外", 1100, "架空09 製造 外注10%"), "D", "company"),
    (_row("9", "2027/03/25", "主要材料費", P8, 1080, "現金", "対象外", 1080, "架空09 製造 材料軽減8%"), "D", "company"),
    (_row("10", "2027/03/25", "消耗品費", P10, 1100, "現金", "対象外", 1100, "架空09 製造 消耗品10%"), "D", "company"),
)
PART2 = (
    (_row("11", "2027/03/26", "事務用品費", P10, 1106, "現金", "対象外", 1106, "架空09 仕入10% 税空欄"), "D", "blank"),
    (_row("12", "2027/03/26", "普通預金", "対象外", 1105, "売上高", S10, 1105, "架空09 売上10% 税空欄"), "C", "blank"),
)


def _tax(amount: Decimal, rate: Decimal, side: str, how: str) -> str:
    if how == "blank":
        return ""
    raw = amount * rate / (Decimal(100) + rate)
    if how == "floor":
        mode = ROUND_DOWN
    else:
        mode = ROUND_HALF_UP if side == "D" else ROUND_CEILING
    return str(raw.quantize(Decimal("1"), rounding=mode))


def _twin_output(rows) -> bytes:
    # 双子: 切捨ての会社（0002 型）で今の経路が書く出力
    run = table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=rows, rounding=JdlTaxRounding.FLOOR)
    if run.blocking_reasons:
        raise AssertionError(f"双子の形でも今の経路で変換できません: {run.blocking_reasons}")
    return run.output


def build(spec) -> tuple[bytes, bytes]:
    rows = tuple(row for row, _side, _how in spec)
    text = _twin_output(rows).decode("cp932")
    newline = "\r\n" if "\r\n" in text else "\n"
    table_rows = list(csv.reader(io.StringIO(text, newline="")))
    data = [row for row in table_rows if row and not row[0].startswith("//")]
    assert len(data) == len(spec), (len(data), len(spec))
    for row, (_mf, side, how) in zip(data, spec, strict=True):
        column = DEBIT_TAX if side == "D" else CREDIT_TAX
        rate = Decimal(8) if row[column - 3] == "軽減8%" else Decimal(10)
        amount = Decimal(row[column - 1])
        row[column] = _tax(amount, rate, side, how)
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator=newline).writerows(table_rows)
    return mf_csv(rows), buffer.getvalue().encode("cp932")


PACKS = {"part1": PART1, "part2": PART2}


class Pack0009Test(unittest.TestCase):
    def test_pack_matches_generated_bytes(self) -> None:
        for name, spec in PACKS.items():
            source, pack = build(spec)
            if os.environ.get("REGENERATE_0009_PACK"):
                ROOT.mkdir(parents=True, exist_ok=True)
                (ROOT / f"{name}_mf_source_synthetic.csv").write_bytes(source)
                (ROOT / f"{name}_jdl_import_pack_cp932.csv").write_bytes(pack)
            with self.subTest(name):
                self.assertEqual((ROOT / f"{name}_mf_source_synthetic.csv").read_bytes(), source)
                self.assertEqual((ROOT / f"{name}_jdl_import_pack_cp932.csv").read_bytes(), pack)

    def test_tax_values(self) -> None:
        def data(pack: bytes):
            return [r for r in csv.reader(io.StringIO(pack.decode("cp932"), newline="")) if r and not r[0].startswith("//")]
        part1 = data(build(PART1)[1])
        # (借方科目, 貸方科目, 借方 税区・税, 貸方 税区・税)
        self.assertEqual([
            ("8661", "1111", "10%", "101", "", ""), ("8661", "1111", "10%", "100", "", ""),
            ("1311", "6121", "", "", "10%", "101"), ("1311", "6121", "", "", "10%", "100"),
            ("8661", "1111", "軽減8%", "247", "", ""), ("1311", "6121", "", "", "軽減8%", "247"),
            ("7241", "1111", "10%", "101", "", ""), ("7481", "1111", "10%", "100", "", ""),
            ("7241", "1111", "軽減8%", "80", "", ""), ("7651", "1111", "10%", "100", "", ""),
        ], [(r[3], r[13], r[9], r[DEBIT_TAX], r[19], r[CREDIT_TAX]) for r in part1])
        self.assertEqual(247, int((Decimal(3334) * 8 / 108).quantize(Decimal("1"), rounding=ROUND_CEILING)))
        part2 = data(build(PART2)[1])
        self.assertEqual([("10%", "", "", ""), ("", "", "10%", "")],
                         [(r[9], r[DEBIT_TAX], r[19], r[CREDIT_TAX]) for r in part2])


B_ROUNDING = (JdlTaxRounding.CEILING, JdlTaxRounding.HALF_UP)  # (売上, 仕入) = 0009・顧問先 B


class After0009PassTest(unittest.TestCase):
    """0009 の PASS（2026-12-10）のあと: 一致した範囲だけ書く."""

    def _run(self, rows, rounding=B_ROUNDING):
        return table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=rows, rounding=rounding)

    def test_b_company_writes_what_jdl_kept(self) -> None:
        # 送る税額が会社の端数どおり（part1 の PASS 行）なら、パックと同じ税額を書く
        expected = {"1": "101", "3": "101", "5": "247", "6": "247", "7": "101", "8": "100", "9": "80", "10": "100"}
        for row, side, _how in PART1:
            if row[0] not in expected:
                continue
            with self.subTest(row[0]):
                run = self._run((row,))
                self.assertEqual((), tuple(run.blocking_reasons))
                data = [r for r in csv.reader(io.StringIO(run.output.decode("cp932"), newline="")) if r and not r[0].startswith("//")]
                self.assertEqual(expected[row[0]], data[0][DEBIT_TAX if side == "D" else CREDIT_TAX])

    def test_manufacturing_reduced8_other_than_7241_stops(self) -> None:
        row = _row("1", "2027/03/25", "外注加工費", P8, 1080, "現金", "対象外", 1080, "架空")
        run = self._run((row,), JdlTaxRounding.FLOOR)
        self.assertIsNone(run.output)
        self.assertIn(wf.MANUFACTURING_COST_PURCHASE_REASON, run.blocking_reasons)

    def test_manufacturing_ten_percent_opens_section_wide(self) -> None:
        for name in ("主要材料費", "外注加工費", "消耗品費"):
            row = _row("1", "2027/03/25", name, P10, 1100, "現金", "対象外", 1100, "架空")
            with self.subTest(name):
                self.assertEqual((), tuple(self._run((row,), JdlTaxRounding.FLOOR).blocking_reasons))

    def test_existing_accounts_still_write(self) -> None:
        # 0002 型の 8661 仕入・6121 売上は切捨ての会社で今までどおり
        for row, _side, _how in (PART1[1], PART1[3]):
            with self.subTest(row[0]):
                self.assertEqual((), tuple(self._run((row,), JdlTaxRounding.FLOOR).blocking_reasons))

if __name__ == "__main__":
    unittest.main()
