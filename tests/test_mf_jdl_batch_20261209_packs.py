"""PC 作業の1回分（2026-12-09）の MF→JDL 往復パック3つが、今の経路の出力と同じ形かを確かめる.

すべて架空の仕訳で、エビデンス用の会社だけで使う。どれも、今の MF→JDL の経路（画面と同じ道すじ）が
書ける「双子」の仕訳の出力から作り、変えてよい列だけを置き換える（PR 110・136 と同じ作り方）。

- A（0002 税抜・一括比例）: 軽減8%の仕入で、税のある側に補助（8621-0001）。双子は 10% の仕入（PR 113 で開けた形）。
  変えるのは借方の税区（10% → 軽減8%）と消費税（8/108 の切捨て）だけ。
- B（0003 税込・原則・個別）: 非課税売上。双子は同じ仕訳を税込・簡易（0008 型）の会社に書いた出力。
  非課税売上は課区「非売上」だけで税区・税入力方法・消費税は空欄なので、列は変えない（同じ文字列を 0003 で確かめる）。
- C（0004 税抜・簡易）: 仕入だけの 2D1C（軽減8%＋10%、10%＋10%）。双子は同じ仕訳を 0002 型に書いた出力。
  仕入の課区・税区・税入力方法・消費税は 0002 型と 0004 で同じなので、列は変えない。

作り直し: REGENERATE_BATCH_20261209=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_batch_20261209_packs
"""
from __future__ import annotations

import csv
import io
import os
import unittest
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import mf_csv, _row

ROOT = Path(__file__).resolve().parent / "evidence" / "mf_jdl_batch_20261209"
SETTINGS = {item.label: item for item in table.SETTINGS}
P8, P10 = "課税仕入 (軽)8%", "課税仕入 10%"

# A: 0002（補助は 8621-0001 テスト補助01 だけ使う。PR 110 で 3,300・5,500 の 10% を往復済み）
A_ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    "1311": ("普通預金", "普通預金", "普通預金"),
    "8621": ("消耗品費", "消耗品費", "消耗品費"),
}
A_SUBACCOUNTS = (("消耗品費", "テスト補助01", "0001"),)
A_ROWS = (
    _row("1", "2027/03/20", "消耗品費", P8, 1080, "現金", "対象外", 1080, "架空 軽減8%仕入 補助", debit_sub="テスト補助01"),
    _row("2", "2027/03/21", "消耗品費", P8, 3334, "普通預金", "対象外", 3334, "架空 軽減8%仕入 補助 端数",
         debit_sub="テスト補助01"),
)
A_TAX = (80, 246)

# B: 0003（科目は 0002 と同じコード体系の想定。PC の前に before.pdf で確かめる）
B_ACCOUNTS = {
    "1311": ("普通預金", "普通預金", "普通預金"),
    "9111": ("受取利息", "受取利息", "受取利息"),
    "9251": ("雑収入", "雑収入", "雑収入"),
}
B_ROWS = (
    _row("1", "2026/11/25", "普通預金", "対象外", 5000, "受取利息", "非課税売上", 5000, "架空 非課税売上 9111"),
    _row("2", "2026/11/26", "普通預金", "対象外", 3333, "雑収入", "非課税売上", 3333, "架空 非課税売上 9251"),
)

# C: 0004（8521・8661・1111 は 0004 の before.pdf で確認済み、2026-12-08）
C_ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    "8521": ("会議費", "会議費", "会議費"),
    "8661": ("事務用品費", "事務用品", "事務用品費"),
}
C_ROWS = (
    _row("1", "2027/03/20", "会議費", P8, 2160, "現金", "対象外", 3260, "架空 簡易 2D1C 軽減8%"),
    _row("1", "2027/03/20", "事務用品費", P10, 1100, "", "", "", "架空 簡易 2D1C 10%"),
    _row("2", "2027/03/21", "事務用品費", P10, 3334, "現金", "対象外", 4434, "架空 簡易 2D1C 10% 端数"),
    _row("2", "2027/03/21", "会議費", P10, 1100, "", "", "", "架空 簡易 2D1C 10% 2"),
)


def _run(label, accounts, rows, subaccounts=()):
    run = table.run_mf_journals(SETTINGS[label], (), accounts=accounts, mf_rows=rows, subaccounts=subaccounts)
    if run.blocking_reasons:
        raise AssertionError(f"双子の形でも今の経路で変換できません: {run.blocking_reasons}")
    return run.output


def _data(output: bytes):
    return [row for row in csv.reader(io.StringIO(output.decode("cp932"), newline="")) if row and not row[0].startswith("//")]


def _rewrite(output: bytes, edit) -> bytes:
    text = output.decode("cp932")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows = list(csv.reader(io.StringIO(text, newline="")))
    for row in rows:
        if row and not row[0].startswith("//"):
            edit(row)
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator=newline).writerows(rows)
    return buffer.getvalue().encode("cp932")


def pack_a() -> tuple[bytes, bytes]:
    twin = tuple(tuple(P10 if cell == P8 else cell for cell in row) for row in A_ROWS)
    output = _run("税抜・原則・一括比例配分", A_ACCOUNTS, twin, A_SUBACCOUNTS)

    def edit(row):
        assert row[9] == "10%", row
        row[9] = "軽減8%"
        row[12] = str((Decimal(row[11]) * 8 / 108).quantize(Decimal("1"), rounding=ROUND_DOWN))
    return mf_csv(A_ROWS), _rewrite(output, edit)


def pack_b() -> tuple[bytes, bytes]:
    return mf_csv(B_ROWS), _run("税込・簡易", B_ACCOUNTS, B_ROWS)


def pack_c() -> tuple[bytes, bytes]:
    return mf_csv(C_ROWS), _run("税抜・原則・一括比例配分", C_ACCOUNTS, C_ROWS)


PACKS = {"a_0002_reduced8_subaccount": pack_a, "b_0003_nontaxable_sales": pack_b, "c_0004_simplified_2d1c": pack_c}


class Batch20261209PacksTest(unittest.TestCase):
    def test_packs_match_generated_bytes(self) -> None:
        for name, build in PACKS.items():
            source, pack = build()
            folder = ROOT / name
            if os.environ.get("REGENERATE_BATCH_20261209"):
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "mf_source_synthetic.csv").write_bytes(source)
                (folder / "jdl_import_pack_cp932.csv").write_bytes(pack)
            with self.subTest(name):
                self.assertEqual((folder / "mf_source_synthetic.csv").read_bytes(), source)
                self.assertEqual((folder / "jdl_import_pack_cp932.csv").read_bytes(), pack)

    def test_a_changes_only_tax_category_and_amount(self) -> None:
        twin = tuple(tuple(P10 if cell == P8 else cell for cell in row) for row in A_ROWS)
        before = _data(_run("税抜・原則・一括比例配分", A_ACCOUNTS, twin, A_SUBACCOUNTS))
        after = _data((ROOT / "a_0002_reduced8_subaccount" / "jdl_import_pack_cp932.csv").read_bytes())
        for b, a, tax in zip(before, after, A_TAX, strict=True):
            self.assertEqual({9, 12}, {i for i, (x, y) in enumerate(zip(b, a)) if x != y})
            self.assertEqual(("8621", "0001", "仕　入", "軽減8%", "内税", str(tax)), (a[3], a[6], a[8], a[9], a[10], a[12]))
        self.assertEqual(247, int((Decimal(3334) * 8 / 108).quantize(Decimal("1"))))  # 四捨五入なら 247

    def test_a_opened_writes_the_round_tripped_bytes(self) -> None:
        # a は 2026-12-09 に 0002 で PASS（2件一致）。今の経路は、往復したパックと同じバイトを書く
        run = table.run_mf_journals(SETTINGS["税抜・原則・一括比例配分"], (), accounts=A_ACCOUNTS,
                                    mf_rows=A_ROWS, subaccounts=A_SUBACCOUNTS)
        self.assertEqual((), tuple(run.blocking_reasons))
        self.assertEqual(pack_a()[1], run.output)

    def test_a_opens_only_8621(self) -> None:
        # 往復した科目は 8621 だけ。ほかの科目の補助に軽減8%仕入を入れる形は止まったまま
        accounts = {**A_ACCOUNTS, "8661": ("事務用品費", "事務用品", "事務用品費")}
        rows = tuple(
            tuple("事務用品費" if cell == "消耗品費" else cell for cell in row) for row in A_ROWS
        )
        run = table.run_mf_journals(SETTINGS["税抜・原則・一括比例配分"], (), accounts=accounts, mf_rows=rows,
                                    subaccounts=(("事務用品費", "テスト補助01", "0001"),))
        self.assertIsNone(run.output)
        self.assertIn("補助科目つきで消費税のある仕訳は、まだ確かめていない", run.blocking_reasons[0])

    def test_c_opened_writes_the_round_tripped_bytes(self) -> None:
        # c は 2026-12-10 01:37 JST に 0004 で PASS（2仕訳4行、check-jdl 一致）。今の経路は往復したパックと同じバイトを書く
        run = table.run_mf_journals(SETTINGS["税抜・簡易"], (), accounts=C_ACCOUNTS, mf_rows=C_ROWS)
        self.assertEqual((), tuple(run.blocking_reasons))
        self.assertEqual(pack_c()[1], run.output)

    def test_c_opens_only_the_round_tripped_order_and_shape(self) -> None:
        def stops(rows, accounts=C_ACCOUNTS, subaccounts=()):
            run = table.run_mf_journals(SETTINGS["税抜・簡易"], (), accounts=accounts, mf_rows=rows, subaccounts=subaccounts)
            self.assertIsNone(run.output)
            return run.blocking_reasons
        # 並びが逆（10% のあとに軽減8%）
        reasons = stops((
            _row("1", "2027/03/20", "事務用品費", P10, 1100, "現金", "対象外", 3260, "架空"),
            _row("1", "2027/03/20", "会議費", P8, 2160, "", "", "", "架空"),
        ))
        self.assertIn("借方に仕入2行", reasons[0])
        # 売上を含む複合（借方 現金2行／貸方 売上1行 ではなく、借方 仕入＋貸方 売上の 1D2C 相当は別の形）
        accounts = {**C_ACCOUNTS, "6121": ("売上高", "売上高", "売上高")}
        stops((
            _row("1", "2027/03/20", "現金", "対象外", 1100, "売上高", "課税売上 10% 五種", 2200, "架空"),
            _row("1", "2027/03/20", "現金", "対象外", 1100, "", "", "", "架空"),
        ), accounts=accounts)
        # 補助のある科目
        reasons = stops(C_ROWS[:2], subaccounts=(("会議費", "テスト補助01", "0001"),))
        self.assertIn("補助科目", reasons[0])

    def test_b_opened_writes_the_round_tripped_bytes(self) -> None:
        # b は 2026-12-10 に 0003 で PASS（2仕訳、check-jdl 一致、集計表の非課税売上 +8,333）
        run = table.run_mf_journals(SETTINGS["税込・原則・個別対応"], (), accounts=B_ACCOUNTS, mf_rows=B_ROWS)
        self.assertEqual((), tuple(run.blocking_reasons))
        self.assertEqual(pack_b()[1], run.output)

    def test_b_opens_only_9111_and_9251(self) -> None:
        accounts = {**B_ACCOUNTS, "6121": ("売上高", "売上高", "売上高")}
        rows = (_row("1", "2026/11/25", "普通預金", "対象外", 5000, "売上高", "非課税売上", 5000, "架空"),)
        run = table.run_mf_journals(SETTINGS["税込・原則・個別対応"], (), accounts=accounts, mf_rows=rows)
        self.assertIsNone(run.output)
        self.assertIn("受取利息（9111）・雑収入（9251）だけ", run.blocking_reasons[0])

    def test_literals(self) -> None:
        b = _data((ROOT / "b_0003_nontaxable_sales" / "jdl_import_pack_cp932.csv").read_bytes())
        self.assertEqual([("非売上", "", "", "")] * 2, [(r[18], r[19], r[20], r[22]) for r in b])
        c = _data((ROOT / "c_0004_simplified_2d1c" / "jdl_import_pack_cp932.csv").read_bytes())
        self.assertEqual(["1110", "1101", "1110", "1101"], [r[0] for r in c])
        self.assertEqual([("仕　入", "軽減8%", "内税", "160"), ("仕　入", "10%", "内税", "100"),
                          ("仕　入", "10%", "内税", "303"), ("仕　入", "10%", "内税", "100")],
                         [(r[8], r[9], r[10], r[12]) for r in c])


if __name__ == "__main__":
    unittest.main()
