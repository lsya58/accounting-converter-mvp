"""0009（顧問先 B と同じ設定）で、給与 1対3・源泉 1対2・支払利息の非課税仕入を確かめるパック（2026-12-10、PASS）.

A・B の月次で出そうな形のうち、今は止めているもの（PR 160 の調べ）。すべて架空の仕訳。
パックは「この形を開けたら今の経路が書く出力」そのもの: 形と科目の止まりだけをテストの中で外して作る
（税額・課区・並びは今の経路のまま）。B の端数（売上 切上げ・仕入 四捨五入）で作る。

作り直し: REGENERATE_0009_PAYROLL_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_0009_payroll_pack
"""
from __future__ import annotations

import csv
import dataclasses
import io
import os
import unittest
from contextlib import contextmanager
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path
from unittest import mock

from accounting_converter.adapters.output.jdl.models import JdlTaxRounding
from accounting_converter.application import moneyforward_tax_excluded_evidence as ev
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import P10, SETTING, _row, mf_csv

ROOT = Path(__file__).resolve().parent / "evidence" / "mf_jdl_0009_payroll_withholding"
B_ROUNDING = (JdlTaxRounding.CEILING, JdlTaxRounding.HALF_UP)  # (売上, 仕入) = 0009・顧問先 B
N, NTP = "対象外", "非課税仕入"

# 0009 の科目一覧 PDF（before、SHA a68a1215…0fed）の名前どおり
ACCOUNTS = {
    "1311": ("普通預金", "普通預金", "普通預金"),
    "3271": ("預り金", "預り金", "預り金"),
    "8321": ("給与手当", "給与手当", "給与手当"),
    "8681": ("支払手数料", "支払手数", "支払手数料"),
    "9261": ("支払利息", "支払利息", "支払利息"),
}

ROWS = (
    # 1: 給与 1対3、すべて対象外
    _row("1", "2027/03/29", "給与手当", N, 300000, "預り金", N, 30000, "架空09 給与"),
    _row("1", "2027/03/29", "", "", "", "預り金", N, 20000, "架空09 給与"),
    _row("1", "2027/03/29", "", "", "", "普通預金", N, 250000, "架空09 給与"),
    # 2: 源泉 1対2、借方 課税仕入10%、端数なし（110,000 → 10,000）
    _row("2", "2027/03/30", "支払手数料", P10, 110000, "預り金", N, 10210, "架空09 源泉 端数なし"),
    _row("2", "2027/03/30", "", "", "", "普通預金", N, 99790, "架空09 源泉 端数なし"),
    # 3: 源泉 1対2、端数あり（55,006 → 5,000.54…、四捨五入 5,001・切捨て 5,000）
    _row("3", "2027/03/30", "支払手数料", P10, 55006, "預り金", N, 5105, "架空09 源泉 端数あり"),
    _row("3", "2027/03/30", "", "", "", "普通預金", N, 49901, "架空09 源泉 端数あり"),
    # 4: 支払利息の非課税仕入 1対1
    _row("4", "2027/03/31", "支払利息", NTP, 5000, "普通預金", N, 5000, "架空09 利息"),
)
_NTP_KEY = ("DEBIT", "JDL_NON_TAXABLE_PURCHASE")


@contextmanager
def _pack_patch():
    # 形 (1,3)・(1,2) と、非課税仕入の 9261 だけを、パックを作るあいだ外す
    capability = ev.LINE_CAPABILITIES[_NTP_KEY]
    widened = dataclasses.replace(capability, verified_accounts=capability.verified_accounts | {"9261"})
    with mock.patch.dict(ev.VERIFIED_COMPOUND_SHAPES, {(1, 3): "PACK", (1, 2): "PACK"}), \
            mock.patch.dict(ev.LINE_CAPABILITIES, {_NTP_KEY: widened}):
        yield


def _run(rows=ROWS, rounding=B_ROUNDING):
    return table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=rows, rounding=rounding)


def build() -> tuple[bytes, bytes]:
    with _pack_patch():
        run = _run()
    if run.blocking_reasons:
        raise AssertionError(run.blocking_reasons)
    return mf_csv(ROWS), run.output


def _data(output: bytes):
    return [r for r in csv.reader(io.StringIO(output.decode("cp932"), newline="")) if r and not r[0].startswith("//")]


class Pack0009PayrollTest(unittest.TestCase):
    def test_pack_matches_generated_bytes(self) -> None:
        source, pack = build()
        if os.environ.get("REGENERATE_0009_PAYROLL_PACK"):
            ROOT.mkdir(parents=True, exist_ok=True)
            (ROOT / "mf_source_synthetic.csv").write_bytes(source)
            (ROOT / "jdl_import_pack_cp932.csv").write_bytes(pack)
        self.assertEqual((ROOT / "mf_source_synthetic.csv").read_bytes(), source)
        self.assertEqual((ROOT / "jdl_import_pack_cp932.csv").read_bytes(), pack)

    def test_pack_rows(self) -> None:
        rows = _data(build()[1])
        # (識別フラグ, 借方, 借方課区, 借方税区, 借方金額, 借方消費税, 貸方, 貸方課区, 貸方金額)
        self.assertEqual([
            ("1110", "8321", "", "", "300000", "", "3271", "", "30000"),
            ("1100", "", "", "", "0", "", "3271", "", "20000"),
            ("1101", "", "", "", "0", "", "1311", "", "250000"),
            ("1110", "8681", "仕　入", "10%", "110000", "10000", "3271", "", "10210"),
            ("1101", "", "", "", "0", "", "1311", "", "99790"),
            ("1110", "8681", "仕　入", "10%", "55006", "5001", "3271", "", "5105"),
            ("1101", "", "", "", "0", "", "1311", "", "49901"),
            ("1111", "9261", "非仕入", "", "5000", "", "1311", "", "5000"),
        ], [(r[0], r[3], r[8], r[9], r[11], r[12], r[13], r[18], r[21]) for r in rows])
        raw = Decimal(55006) * 10 / 110
        self.assertEqual((5001, 5000), (int(raw.quantize(Decimal(1), ROUND_HALF_UP)), int(raw.quantize(Decimal(1), ROUND_DOWN))))

    def test_journals_balance(self) -> None:
        for no in ("1", "2", "3", "4"):
            lines = [r for r in ROWS if r[0] == no]
            debit = sum(int(r[8] or 0) for r in lines)
            credit = sum(int(r[15] or 0) for r in lines)
            with self.subTest(no):
                self.assertEqual(debit, credit)

    def test_reexport_matches_sent_pack(self) -> None:
        # 0009 の書き出し（2026-12-10）: 空欄→0（伝番・税のない側の消費税・部門）以外は送ったとおり
        sent = _data((ROOT / "jdl_import_pack_cp932.csv").read_bytes())
        back = _data((ROOT / "reexport_cp932.csv").read_bytes())
        self.assertEqual(len(sent), len(back))
        for s_row, b_row in zip(sent, back, strict=True):
            for index, (s_cell, b_cell) in enumerate(zip(s_row, b_row, strict=False)):
                if s_cell != b_cell:
                    self.assertEqual(("", "0"), (s_cell, b_cell), (index, s_row))
        self.assertEqual("5001", back[5][12])


class After0009PayrollPassTest(unittest.TestCase):
    """PASS（2026-12-10）のあと: 往復した形・課税行の組み合わせ・科目だけを書く."""

    def test_pack_writes_without_patch(self) -> None:
        run = _run()
        self.assertEqual((), tuple(run.blocking_reasons))
        self.assertEqual((ROOT / "jdl_import_pack_cp932.csv").read_bytes(), run.output)

    def test_floor_company_writes_floor_tax(self) -> None:
        run = _run(tuple(r for r in ROWS if r[0] == "3"), JdlTaxRounding.FLOOR)
        self.assertEqual("5000", _data(run.output)[0][12])

    def _stops(self, rows) -> str:
        run = _run(rows)
        self.assertIsNone(run.output)
        return " ".join(run.blocking_reasons)

    def test_1d3c_with_a_taxed_line_stops(self) -> None:
        rows = (
            _row("1", "2027/03/29", "支払手数料", P10, 300000, "預り金", N, 30000, "架空"),
            _row("1", "2027/03/29", "", "", "", "預り金", N, 20000, "架空"),
            _row("1", "2027/03/29", "", "", "", "普通預金", N, 250000, "架空"),
        )
        self.assertIn("すべての行が対象外", self._stops(rows))

    def test_1d2c_other_combinations_stop(self) -> None:
        cases = {
            "untaxed": ("給与手当", N),
            "reduced8": ("支払手数料", "課税仕入 (軽)8%"),
            "nontaxable": ("支払利息", NTP),
        }
        for name, (account, tax) in cases.items():
            rows = (
                _row("2", "2027/03/30", account, tax, 110000, "預り金", N, 10210, "架空"),
                _row("2", "2027/03/30", "", "", "", "普通預金", N, 99790, "架空"),
            )
            with self.subTest(name):
                self._stops(rows)
        rows = (
            _row("2", "2027/03/30", "普通預金", N, 110000, "預り金", N, 10210, "架空"),
            _row("2", "2027/03/30", "", "", "", "支払手数料", P10, 99790, "架空"),
        )
        with self.subTest("credit_taxed"):
            self._stops(rows)

    def test_partner_on_narrow_shapes_stops(self) -> None:
        # 取引先つきは TRADE_PARTNER_DESCRIPTION_EVIDENCE に (1,2)・(1,3) がないため止まる（摘要の書き方を確かめていない）
        for no in ("1", "3"):
            rows = tuple(r for r in ROWS if r[0] == no)
            first = list(rows[0])
            first[5] = "架空商事"
            with self.subTest(no):
                self._stops((tuple(first), *rows[1:]))

    def test_nontaxable_purchase_opens_only_9261(self) -> None:
        accounts = dict(ACCOUNTS, **{"9271": ("手形売却損", "手形売却", "手形売却損")})
        row = _row("4", "2027/03/31", "手形売却損", NTP, 5000, "普通預金", N, 5000, "架空")
        run = table.run_mf_journals(SETTING, (), accounts=accounts, mf_rows=(row,), rounding=B_ROUNDING)
        self.assertIsNone(run.output)
        self.assertFalse(ev.LINE_CAPABILITIES[_NTP_KEY].account_independent)
        self.assertEqual(frozenset({"8571", "9261"}), ev.LINE_CAPABILITIES[_NTP_KEY].verified_accounts)


if __name__ == "__main__":
    unittest.main()
