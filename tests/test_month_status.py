from __future__ import annotations

from tests import _appdata_guard  # noqa: F401

import tempfile
import unittest
from datetime import date
from pathlib import Path

from accounting_converter.application import month_status as ms


class MonthStatusTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / ms.FOLDER_NAME

    def test_no_record_is_not_started(self) -> None:
        status = ms.read_month_status("company-abc", "2026-12", root=self.root)
        self.assertEqual((status.state, status.made, status.recorded_at), (ms.NOT_STARTED, 0, ""))

    def test_last_record_of_the_month_wins_and_months_are_separate(self) -> None:
        ms.record_month_status("company-abc", "2026-12", ms.QUESTIONS_LEFT, questions_left=3, root=self.root)
        ms.record_month_status("company-abc", "2026-12", ms.DONE_WITH_EXCLUDED, made=40, excluded=2, root=self.root)
        ms.record_month_status("company-abc", "2027-01", ms.DONE, made=5, root=self.root)
        dec = ms.read_month_status("company-abc", "2026-12", root=self.root)
        self.assertEqual((dec.state, dec.made, dec.excluded, dec.questions_left), (ms.DONE_WITH_EXCLUDED, 40, 2, 0))
        self.assertTrue(dec.recorded_at)
        self.assertEqual(ms.read_month_status("company-abc", "2027-01", root=self.root).made, 5)
        self.assertEqual(ms.read_month_status("company-other", "2026-12", root=self.root).state, ms.NOT_STARTED)

    def test_only_counts_are_stored(self) -> None:
        ms.record_month_status("company-abc", "2026-12", ms.DONE, made=7, root=self.root)
        text = (self.root / "company-abc.json").read_text(encoding="utf-8")
        for word in ("amount", "account", "description", "科目", "摘要", "金額"):
            self.assertNotIn(word, text)

    def test_inconsistent_or_unsafe_input_is_refused(self) -> None:
        bad = (
            ("company-abc", "2026-12", ms.NOT_STARTED, {}),
            ("company-abc", "2026-13", ms.DONE, {}),
            ("company-abc", "2026-12", ms.DONE, {"excluded": 1}),
            ("company-abc", "2026-12", ms.DONE_WITH_EXCLUDED, {"made": 3}),
            ("company-abc", "2026-12", ms.QUESTIONS_LEFT, {}),
            ("company-abc", "2026-12", ms.DONE, {"made": -1}),
            ("../escape", "2026-12", ms.DONE, {}),
        )
        for company, month, state, counts in bad:
            with self.subTest(company=company, month=month, state=state, counts=counts):
                with self.assertRaises(ValueError):
                    ms.record_month_status(company, month, state, root=self.root, **counts)
        self.assertFalse(self.root.exists())

    def test_broken_file_reads_as_not_started(self) -> None:
        self.root.mkdir(parents=True)
        (self.root / "company-abc.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(ms.read_month_status("company-abc", "2026-12", root=self.root).state, ms.NOT_STARTED)
        ms.record_month_status("company-abc", "2026-12", ms.DONE, made=1, root=self.root)
        self.assertEqual(ms.read_month_status("company-abc", "2026-12", root=self.root).state, ms.DONE)


class ControllerMonthStatusTest(unittest.TestCase):
    def test_controller_writes_next_to_company_settings_and_never_raises(self) -> None:
        from tests.test_unmigrated_view import Env, COMPANY

        with tempfile.TemporaryDirectory() as directory:
            controller = Env(directory, write=False).controller
            today = date(2026, 12, 11)
            controller.record_month_status(COMPANY, "QUESTIONS_LEFT", questions_left=2, today=today)
            status = controller.read_month_status(COMPANY, today=today)
            self.assertEqual((status.state, status.questions_left), (ms.QUESTIONS_LEFT, 2))
            self.assertEqual(controller.month_status_root.parent, Path(controller.profile_store.root_dir).parent)
            controller.record_month_status(COMPANY, "DONE", excluded=1, today=today)   # 矛盾: 書かない・止めない
            self.assertEqual(controller.read_month_status(COMPANY, today=today).state, ms.QUESTIONS_LEFT)
            controller.record_month_status(None, "DONE")                              # 顧問先なし: 何もしない


if __name__ == "__main__":
    unittest.main()


class DisplayOnlyTest(unittest.TestCase):
    """今月の記録は表示にだけ使う: 判定・保存・出力のコードは読まない（全体レビュー 2026-12-11）."""

    def test_only_the_controller_and_screens_use_it(self) -> None:
        root = Path("src/accounting_converter")
        users = sorted(
            path.relative_to(root).as_posix() for path in root.rglob("*.py")
            if "month_status" in path.read_text(encoding="utf-8") and path.name != "month_status.py")
        self.assertTrue(users)
        for name in users:
            self.assertTrue(name.startswith(("ui/", "ui_qt/")), name)

    def test_controller_reads_it_only_in_read_month_status(self) -> None:
        import inspect

        from accounting_converter.ui.controllers import AccountingConverterController as C

        readers = [name for name, member in inspect.getmembers(C, inspect.isfunction)
                   if "read_month_status" in inspect.getsource(member)]
        self.assertEqual(readers, ["read_month_status"])
