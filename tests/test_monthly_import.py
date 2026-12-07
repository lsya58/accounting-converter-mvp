"""毎月の取込: 保存先の名前は上書きしない形で決める（架空の名前のみ）."""
from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from accounting_converter.application import monthly_import as mi


class MonthlyImportTests(unittest.TestCase):
    def test_output_name_is_safe_and_dated(self) -> None:
        self.assertEqual(mi.output_name("架空 商事/本店", date(2026, 12, 7)), "架空_商事_本店_JDL取込用_20261207.csv")
        self.assertEqual(mi.output_name("  ", date(2026, 1, 2)), "顧問先_JDL取込用_20260102.csv")

    def test_existing_files_are_never_reused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            first = mi.new_output_path(folder, "架空商事", date(2026, 12, 7))
            self.assertEqual(first.name, "架空商事_JDL取込用_20261207.csv")
            first.write_text("x", encoding="utf-8")
            self.assertEqual(mi.new_output_path(folder, "架空商事", date(2026, 12, 7)).name,
                             "架空商事_JDL取込用_20261207_2.csv")
            # 一緒に作られる記録ファイルが残っていても避ける
            related = lambda path: (path, path.with_suffix(".audit.json"))  # noqa: E731
            (folder / "架空商事_JDL取込用_20261207_2.audit.json").write_text("x", encoding="utf-8")
            self.assertEqual(mi.new_output_path(folder, "架空商事", date(2026, 12, 7), related).name,
                             "架空商事_JDL取込用_20261207_3.csv")


if __name__ == "__main__":
    unittest.main()
