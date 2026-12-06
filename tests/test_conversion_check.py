"""変換チェック（読むだけ・何も保存しない）。架空データのみ."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from accounting_converter.application import conversion_check as cc
from accounting_converter.application import journal_conversion as jc
from tests.test_convert_journals import jdl_rows, jdl_text


class ConversionCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.source = self.dir / "jdl.csv"
        self.source.write_bytes(jdl_text(jdl_rows()))

    def request(self, target="freee", accounts=("現金", "消耗品費", "売上高"), **kw):
        return jc.ConversionRequest(source="jdl", target=target, source_path=self.source,
                                    target_accounts=tuple(accounts), jdl_tax_method="一括比例配分", **kw)

    def listing(self):
        return sorted((p.name, p.read_bytes()) for p in self.dir.iterdir())

    def test_counts_and_accounts_to_decide_without_writing_anything(self) -> None:
        before = self.listing()
        result = cc.check(self.request())
        self.assertEqual(before, self.listing())
        self.assertEqual(3, result.total)
        self.assertEqual(3, result.ready_if_accounts_decided)
        self.assertEqual(2, result.ready_now)  # 仕訳3 は会議費（変換先に同じ名前がない）
        self.assertEqual(("会議費",), result.to_decide)
        self.assertEqual(3, result.same_name_accounts)
        text = result.render()
        self.assertIn("新しく登録が必要な科目: 1 件", text)
        self.assertIn("何も保存していません", text)

    def test_other_reasons_are_counted_like_the_real_conversion(self) -> None:
        rows = jdl_rows()
        rows[0][11], rows[0][12] = "1099", "100"  # MF は 99 と計算する → MF_TAX_WOULD_CHANGE
        self.source.write_bytes(jdl_text(rows))
        result = cc.check(self.request("mf", mf_rounding="切り捨て"))
        self.assertEqual(2, result.ready_if_accounts_decided)
        self.assertEqual(1, result.stopped_by_other_reasons)
        self.assertEqual(1, result.other_reasons[0].journals)
        self.assertIn("MF", result.other_reasons[0].reason)

    def test_no_target_list_means_every_account_is_to_decide(self) -> None:
        result = cc.check(self.request(accounts=()))
        self.assertEqual(0, result.ready_now)
        self.assertEqual(4, len(result.to_decide))
        self.assertEqual(3, result.ready_if_accounts_decided)

    def test_mf_needs_rounding(self) -> None:
        with self.assertRaises(jc.JournalConversionError):
            cc.check(self.request("mf"))

    def test_account_name_drops_leading_code(self) -> None:
        self.assertEqual("消耗品費", cc.account_name("7311 消耗品費"))
        self.assertEqual("社長車両費", cc.account_name("社長車両費"))


if __name__ == "__main__":
    unittest.main()

    def test_jdl_target_counts_like_the_real_conversion(self) -> None:
        """JDL の科目一覧は「1111 現金」の形。決まっていない科目があっても「0件見込み」と言わない（2026-12-06 画面確認）."""
        from accounting_converter.application import freee_target as ft

        evidence = Path(__file__).parent / "evidence" / "freee_to_jdl_t2"
        request = jc.ConversionRequest(
            source="freee", target="jdl", source_path=evidence / "freee_source_synthetic.csv",
            target_accounts=jc.read_account_list(evidence / "jdl_accounts_0002_min.txt"),
            jdl_tax_method="一括比例配分", jdl_rounding="切捨て", jdl_company="税抜経理・原則課税")
        result = cc.check(request)
        self.assertEqual(3, result.ready_if_accounts_decided)
        self.assertEqual(0, result.ready_now)
        self.assertEqual(3, len(result.to_decide))
        sheet = (evidence / "freee_to_jdl_sheet_0002.csv").read_text(encoding="utf-8-sig")
        decided = jc.confirmed_accounts(request, sheet)
        self.assertEqual(ft.FreeeAccount("1111 現金", None), decided[("合成現金", None)])
        result = cc.check(request, decided)
        self.assertEqual((), result.to_decide)
        self.assertEqual(3, result.ready_now)
        self.assertEqual(3, result.decided_on_screen)
        self.assertIn("画面の表で変換先を選んだ科目: 3 件", result.render())

    def test_jdl_same_name_matches_without_the_code(self) -> None:
        request = self.request("jdl", accounts=("1111 現金", "8621 消耗品費", "6121 売上高"), jdl_rounding="切捨て", jdl_company="税抜経理・原則課税")
        result = cc.check(request)
        self.assertNotIn("現金", result.to_decide)
        self.assertIn("会議費", result.to_decide)


class CheckCommandTest(unittest.TestCase):
    def test_check_command_prints_and_writes_nothing(self) -> None:
        import contextlib
        import io

        from accounting_converter.tools import convert_journals as tool

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "jdl.csv"
            source.write_bytes(jdl_text(jdl_rows()))
            before = sorted(p.name for p in root.iterdir())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = tool.main(["check", "--from", "jdl", "--to", "freee", str(source),
                                  "--jdl-tax-method", "一括比例配分"])
            self.assertEqual(0, code)
            self.assertIn("科目の対応を決めれば変換できる見込み: 3 件", out.getvalue())
            self.assertEqual(before, sorted(p.name for p in root.iterdir()))
