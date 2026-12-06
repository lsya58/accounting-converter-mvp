"""「JDL の会社設定 × 経路」表（current_evidence_status.md）がコードの判定と同じかを確かめる.

どのスレッドが journal_import や MF→JDL の判定を変えても、docs の表を直し忘れたらここで気づく（全体レビュー 2026-12-06）。
"""
from __future__ import annotations

import unittest

from accounting_converter.tools import jdl_company_route_table as table


class JdlCompanyRouteTableTest(unittest.TestCase):
    def test_status_doc_matches_code(self) -> None:
        problems = table.compare(table.STATUS_DOC.read_text(encoding="utf-8"))
        self.assertEqual(
            [], problems,
            "docs/development/current_evidence_status.md の「JDL の会社設定 × 経路」表がコードと違います。"
            "`PYTHONPATH=src python3 -m accounting_converter.tools.jdl_company_route_table` の出力に合わせて直してください",
        )

    def test_mismatch_is_reported(self) -> None:
        text = table.STATUS_DOC.read_text(encoding="utf-8")
        start = text.index(table.TABLE_HEADING)
        row = "| 税抜・簡易 | 0004 | **書けない** |"
        self.assertIn(row, text[start:])
        broken = text[:start] + text[start:].replace(row, "| 税抜・簡易 | 0004 | 書ける |", 1)
        problems = table.compare(broken)
        self.assertEqual(1, len(problems))
        self.assertIn("税抜・簡易", problems[0])
        self.assertIn("MF→JDL", problems[0])

    def test_missing_and_unknown_rows_are_reported(self) -> None:
        text = table.STATUS_DOC.read_text(encoding="utf-8")
        start = text.index(table.TABLE_HEADING)
        tail = text[start:]
        line = next(item for item in tail.splitlines() if item.startswith("| 税込・簡易 |"))
        broken = text[:start] + tail.replace(line, line.replace("税込・簡易", "免税事業者"), 1)
        problems = table.compare(broken)
        self.assertTrue(any("「税込・簡易」の行がありません" in problem for problem in problems))
        self.assertTrue(any("免税事業者" in problem for problem in problems))

    def test_every_blocked_setting_tells_the_user_why(self) -> None:
        # 書けない組み合わせは、画面に理由が出る（理由のない止まり方をしない）
        for setting in table.SETTINGS:
            for route in (table.mf_route, table.conversion_route):
                verdict, reason = route(setting)
                if verdict == table.NOT_WRITABLE:
                    self.assertTrue(reason, (setting.label, route.__name__))

    def test_cell_verdict_reads_bold_and_notes(self) -> None:
        self.assertEqual("書けない", table.cell_verdict("**書けない**"))
        self.assertEqual("書ける", table.cell_verdict("書ける（482件の実データ往復）"))
        self.assertEqual("", table.cell_verdict("未確認"))


if __name__ == "__main__":
    unittest.main()
