"""0009（顧問先 B と同じ設定）で、売上 1対2（10%＋軽減8%）と輸出売上 1対1 を確かめるパック（2026-12-10、売上の混在は PASS 後に開けた）.

すべて架空。行の書き方は往復済みのものだけを組み合わせて作る（今の経路はこの形を止めるので、双子は作れない）:
- 1対2 の並び（1行目 1110 に借方と貸方、2行目 1101 に貸方だけ、借方は空欄・金額0）= 0009 給与・源泉パック（PASS）
- 貸方 売　上/10%/外税・売　上/軽減8%/外税 の値（税込金額＋会社の端数の税額）= 0009 part1 #3・#6（PASS）
- 貸方 輸出売（税区・方法 空欄、消費税 0）= tests/evidence/jdl_export_sales_t1（0002、freee→JDL の書き手で PASS）

作り直し: REGENERATE_0009_MIXED_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_0009_mixed_sales_export_pack
"""
from __future__ import annotations

import csv
import io
import os
import unittest
from decimal import ROUND_CEILING, Decimal
from pathlib import Path

from accounting_converter.adapters.output.jdl.models import JdlTaxRounding
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_0009_payroll_pack import B_ROUNDING
from tests.test_mf_jdl_reduced8_pack import S8, S10, SETTING, _row, mf_csv

ROOT = Path(__file__).resolve().parent / "evidence" / "mf_jdl_0009_mixed_sales_export"
HEADER = (Path(__file__).resolve().parent / "evidence" / "mf_jdl_0009_payroll_withholding" / "jdl_import_pack_cp932.csv")
N = "対象外"
ACCOUNTS = {"1311": ("普通預金", "普通預金", "普通預金"), "6121": ("売上高", "売上高", "売上高")}
BANK = ("1311", "普通預金", "普通預金")
SALES = ("6121", "売上高", "売上高")


def _tax_ceiling(amount: int, rate: int) -> int:
    return int((Decimal(amount) * rate / (100 + rate)).quantize(Decimal(1), rounding=ROUND_CEILING))


def _line(flag, day, debit, debit_amount, credit, credit_class, credit_rate, credit_method, credit_amount, credit_tax, memo):
    d_code, d_abbr, d_name = debit if debit else ("", "", "")
    c_code, c_abbr, c_name = credit
    return [flag, "", day, d_code, d_abbr, d_name, "", "", "", "", "", str(debit_amount), "",
            c_code, c_abbr, c_name, "", "", credit_class, credit_rate, credit_method, str(credit_amount), credit_tax,
            memo, "", "", "", "", "", ""]


def _mixed(day, a10, a8, memo):
    return [
        _line("1110", day, BANK, a10 + a8, SALES, "売　上", "10%", "外税", a10, str(_tax_ceiling(a10, 10)), memo),
        _line("1101", day, None, 0, SALES, "売　上", "軽減8%", "外税", a8, str(_tax_ceiling(a8, 8)), memo),
    ]


JDL_ROWS = (
    _mixed("20270327", 1100, 1080, "架空09 売上10%+8% 端数なし")
    + _mixed("20270327", 1105, 3334, "架空09 売上10%+8% 端数あり")
    + [_line("1111", "20270328", BANK, 50000, SALES, "輸出売", "", "", 50000, "0", "架空09 輸出売上")]
)
MF_ROWS = (
    _row("1", "2027/03/27", "普通預金", N, 2180, "売上高", S10, 1100, "架空09 売上10%+8% 端数なし"),
    _row("1", "2027/03/27", "", "", "", "売上高", S8, 1080, "架空09 売上10%+8% 端数なし"),
    _row("2", "2027/03/27", "普通預金", N, 4439, "売上高", S10, 1105, "架空09 売上10%+8% 端数あり"),
    _row("2", "2027/03/27", "", "", "", "売上高", S8, 3334, "架空09 売上10%+8% 端数あり"),
    _row("3", "2027/03/28", "普通預金", N, 50000, "売上高", "輸出売上", 50000, "架空09 輸出売上"),
)


def build() -> tuple[bytes, bytes]:
    header = HEADER.read_bytes().decode("cp932").split("\r\n", 1)[0]
    buffer = io.StringIO(newline="")
    buffer.write(header + "\r\n")
    csv.writer(buffer, lineterminator="\r\n").writerows(JDL_ROWS)
    return mf_csv(MF_ROWS), buffer.getvalue().encode("cp932")


class PackTest(unittest.TestCase):
    def test_pack_matches_generated_bytes(self) -> None:
        source, pack = build()
        if os.environ.get("REGENERATE_0009_MIXED_PACK"):
            ROOT.mkdir(parents=True, exist_ok=True)
            (ROOT / "mf_source_synthetic.csv").write_bytes(source)
            (ROOT / "jdl_import_pack_cp932.csv").write_bytes(pack)
        self.assertEqual((ROOT / "mf_source_synthetic.csv").read_bytes(), source)
        self.assertEqual((ROOT / "jdl_import_pack_cp932.csv").read_bytes(), pack)

    def test_values(self) -> None:
        self.assertEqual([(101, 247), (100, 80)], [(_tax_ceiling(1105, 10), _tax_ceiling(3334, 8)), (_tax_ceiling(1100, 10), _tax_ceiling(1080, 8))])
        for no in ("1", "2", "3"):
            lines = [r for r in MF_ROWS if r[0] == no]
            with self.subTest(no):
                self.assertEqual(sum(int(r[8] or 0) for r in lines), sum(int(r[15] or 0) for r in lines))
        # 列の数は 30（ヘッダと同じ）
        self.assertTrue(all(len(r) == 30 for r in JDL_ROWS))

    def test_cells_match_round_tripped_rows(self) -> None:
        def rows(path):
            return [r for r in csv.reader(io.StringIO(path.read_bytes().decode("cp932"), newline="")) if r and not r[0].startswith("//")]
        base = Path(__file__).resolve().parent / "evidence"
        part1 = rows(base / "mf_jdl_0009_manufacturing_rounding" / "part1_jdl_import_pack_cp932.csv")
        payroll = rows(base / "mf_jdl_0009_payroll_withholding" / "jdl_import_pack_cp932.csv")
        # 貸方の売上の列（13〜22）は part1 #3（10% 1,105→101）・#6（軽減8% 3,334→247）と同じ
        self.assertEqual(part1[2][13:23], JDL_ROWS[2][13:23])
        self.assertEqual(part1[5][13:23], JDL_ROWS[3][13:23])
        # 2行目の借方（0〜12）は給与・源泉パックの 1101 行と同じ形（日付だけ違う）
        expected = payroll[4][:13]
        expected[2] = "20270327"
        self.assertEqual(expected, JDL_ROWS[1][:13])

    def test_reexport_matches_sent_pack(self) -> None:
        sent = _rows(ROOT / "jdl_import_pack_cp932.csv")
        back = _rows(ROOT / "reexport_cp932.csv")
        self.assertEqual(len(sent), len(back))
        for s_row, b_row in zip(sent, back, strict=True):
            for index, (s_cell, b_cell) in enumerate(zip(s_row, b_row, strict=False)):
                if s_cell != b_cell:
                    self.assertEqual(("", "0"), (s_cell, b_cell), (index, s_row))


def _rows(path):
    return [r for r in csv.reader(io.StringIO(path.read_bytes().decode("cp932"), newline="")) if r and not r[0].startswith("//")]


def _run(rows, rounding=B_ROUNDING, accounts=ACCOUNTS):
    return table.run_mf_journals(SETTING, (), accounts=accounts, mf_rows=rows, rounding=rounding)


class AfterMixedSalesPassTest(unittest.TestCase):
    """PASS（2026-12-10）のあと: 売上の混在 1対2 は 6121・この順・補助なしだけ。輸出売上は別の PR まで止めたまま."""

    def test_mixed_sales_write_the_round_tripped_rows(self) -> None:
        run = _run(MF_ROWS[:4])
        self.assertEqual((), tuple(run.blocking_reasons))
        self.assertEqual(_rows(ROOT / "jdl_import_pack_cp932.csv")[:4], _rows_from(run.output))

    def test_floor_company_writes_floor_tax(self) -> None:
        run = _run(MF_ROWS[2:4], JdlTaxRounding.FLOOR)
        self.assertEqual((), tuple(run.blocking_reasons))
        data = _rows_from(run.output)
        self.assertEqual(("100", "246"), (data[0][22], data[1][22]))

    def test_unverified_sales_rounding_stops_fractional(self) -> None:
        # 売上 四捨五入 の会社は確かめていない
        run = _run(MF_ROWS[2:4], (JdlTaxRounding.HALF_UP, JdlTaxRounding.HALF_UP))
        self.assertIsNone(run.output)

    def test_other_order_account_or_debit_stop(self) -> None:
        reversed_order = (
            _row("1", "2027/03/27", "普通預金", N, 2180, "売上高", S8, 1080, "架空"),
            _row("1", "2027/03/27", "", "", "", "売上高", S10, 1100, "架空"),
        )
        other_account = (
            _row("1", "2027/03/27", "普通預金", N, 2180, "売上高", S10, 1100, "架空"),
            _row("1", "2027/03/27", "", "", "", "雑収入", S8, 1080, "架空"),
        )
        accounts = dict(ACCOUNTS, **{"9251": ("雑収入", "雑収入", "雑収入")})
        for name, rows in (("order", reversed_order), ("account", other_account)):
            with self.subTest(name):
                self.assertIsNone(_run(rows, accounts=accounts).output)
        partner = list(MF_ROWS[0])
        partner[5] = "架空商事"
        with self.subTest("partner"):
            self.assertIsNone(_run((tuple(partner), MF_ROWS[1])).output)

    def test_export_writes_the_round_tripped_row(self) -> None:
        # 0009 #3 で往復した行と1文字も違わない（課区 輸出売、税区・方法 空欄、消費税 0）
        run = _run(MF_ROWS[4:])
        self.assertIsNotNone(run.output)
        self.assertEqual([JDL_ROWS[-1]], _rows_from(run.output))

    def test_export_other_shapes_still_stop(self) -> None:
        accounts = dict(ACCOUNTS, **{"9251": ("雑収入", "雑収入", "雑収入")})
        other_account = (_row("3", "2027/03/28", "普通預金", N, 50000, "雑収入", "輸出売上", 50000, "架空"),)
        partner = list(MF_ROWS[4])
        partner[5] = "架空商事"
        compound = (
            _row("3", "2027/03/28", "普通預金", N, 60000, "売上高", "輸出売上", 50000, "架空"),
            _row("3", "2027/03/28", "", "", "", "売上高", S10, 10000, "架空"),
        )
        for name, rows, kwargs in (("account", other_account, {"accounts": accounts}),
                                   ("partner", (tuple(partner),), {}), ("compound", compound, {})):
            with self.subTest(name):
                self.assertIsNone(_run(rows, **kwargs).output)


def _rows_from(output: bytes):
    return [r for r in csv.reader(io.StringIO(output.decode("cp932"), newline="")) if r and not r[0].startswith("//")]

if __name__ == "__main__":
    unittest.main()
