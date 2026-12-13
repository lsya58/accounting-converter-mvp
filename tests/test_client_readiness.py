"""30秒チェック: 判定は「JDL の会社設定 × 経路」表と同じコードを呼ぶ（二重に持たない）."""
from __future__ import annotations

import unittest
from unittest import mock

from accounting_converter.application import client_readiness as cr
from accounting_converter.tools import jdl_company_route_table as table


class ClientReadinessTest(unittest.TestCase):
    def test_every_answer_matches_the_route_table(self):
        for setting in table.SETTINGS:
            credit = None if setting.simplified else setting.credit_method.replace("個別対応方式", "個別対応")
            self.assertEqual(cr.setting_label(setting.inclusive, setting.simplified, credit), setting.label)
            for source in cr.SOURCES:
                with self.subTest(setting=setting.label, source=source):
                    route = table.mf_route if source == "mf" else table.conversion_route
                    expected = route(setting)[0] in (table.WRITABLE, table.PARTIAL)
                    answer = cr.check(source, setting.inclusive, setting.simplified, credit)
                    self.assertIs(answer.usable, expected, answer.headline)
                    self.assertIn(setting.label, answer.headline)
                    self.assertTrue(answer.details)

    def test_known_rows(self):
        self.assertTrue(cr.check("mf", False, False, "一括比例配分").usable)
        self.assertTrue(cr.check("mf", False, True, None).usable)     # MF→JDL 税抜・簡易（0004 の往復）
        # MF→JDL 税抜・個別対応は 0007 の往復（2026-12-13）で一部（軽減8%の売上は止まる）
        individual = cr.check("mf", False, False, "個別対応")
        self.assertTrue(individual.usable)
        self.assertIn("一部", individual.headline)
        no = cr.check("mf", True, False, "一括比例配分")              # MF→JDL 税込・一括比例は書けない
        self.assertFalse(no.usable)
        self.assertIn("いまはまだ使えません", no.headline)
        self.assertTrue(cr.check("freee", False, True, None).usable)

    def test_partial_rows_say_which_tax_categories_stop(self):
        # 2026-12-10 の 0003 の往復で非課税売上を開けたので、いま「一部」の行はない。表が「一部」を返したときの
        # 見せ方は、表の答えを差し替えて確かめる
        self.assertNotIn("一部", cr.check("mf", True, False, "個別対応").headline)
        self.assertNotIn("一部", cr.check("mf", False, False, "一括比例配分").headline)
        with mock.patch.object(table, "mf_route", return_value=(table.PARTIAL, "非課税売上は止まります")):
            answer = cr.check("mf", True, False, "個別対応")
        self.assertTrue(answer.usable)
        self.assertIn("一部の税区分は止まります", answer.headline)
        self.assertTrue(any("非課税売上" in line for line in answer.details))

    def test_missing_or_unknown_choices_give_no_answer(self):
        self.assertIsNone(cr.check(None, False, False, "一括比例配分").usable)
        self.assertIn("控除方式", cr.check("mf", False, False, None).headline)
        unknown = cr.check("mf", True, False, cr.UNKNOWN)
        self.assertIsNone(unknown.usable)
        self.assertIn("会社設定", unknown.details[0])
        self.assertIsNotNone(cr.check("mf", True, True, None).usable)  # 簡易課税には控除方式を聞かない
        # 課税方式も控除方式も未選択なら、両方を「まだ選んでいない」に並べる（下見で控除方式が抜けていた）
        both = cr.check("mf", False, None, None).headline
        self.assertIn("課税方式", both)
        self.assertIn("控除方式", both)
        self.assertNotIn("全額控除", cr.CREDIT_METHODS)  # 「JDL税設定」の画面と同じ選択肢


if __name__ == "__main__":
    unittest.main()
