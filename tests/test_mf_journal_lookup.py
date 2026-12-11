from __future__ import annotations

from tests import _appdata_guard  # noqa: F401

import hashlib
import unittest
from decimal import Decimal
from pathlib import Path

from accounting_converter.application import mf_journal_lookup as lk

SOURCE = Path("tests/fixtures/moneyforward/mf_six_tax_cases.csv")


class JournalLookupTest(unittest.TestCase):
    def test_first_three_and_total_for_an_account_in_file_order(self) -> None:
        found = lk.journals_for_account(SOURCE, "仕入乙")
        self.assertEqual(found.total, 4)
        self.assertEqual(found.more, 1)
        self.assertEqual([row.number for row in found.rows], ["1", "3", "5"])
        first = found.rows[0]
        self.assertEqual((first.date, first.side, first.amount), ("2026/11/06", lk.DEBIT, Decimal("1100")))
        self.assertEqual((first.debit_accounts, first.credit_accounts), ("仕入乙（補助甲）", "現金甲"))

    def test_side_shows_where_the_account_is_used(self) -> None:
        found = lk.journals_for_account(SOURCE, "現金甲", limit=10)
        self.assertEqual(found.total, 6)
        self.assertEqual({row.side for row in found.rows}, {lk.DEBIT, lk.CREDIT})

    def test_exact_name_only_and_limit_zero_counts_only(self) -> None:
        self.assertEqual(lk.journals_for_account(SOURCE, "仕入").total, 0)
        only = lk.journals_for_account(SOURCE, "売上甲", limit=0)
        self.assertEqual((only.total, only.rows), (2, ()))
        with self.assertRaises(ValueError):
            lk.journals_for_account(SOURCE, "売上甲", limit=-1)

    def test_tax_category_lookup(self) -> None:
        found = lk.journals_for_tax_category(SOURCE, "課税仕入 (軽)8%")
        self.assertEqual((found.total, [row.number for row in found.rows]), (1, ["3"]))

    def test_reading_changes_nothing(self) -> None:
        before = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
        lk.journals_for_account(SOURCE, "仕入乙")
        self.assertEqual(hashlib.sha256(SOURCE.read_bytes()).hexdigest(), before)




class ControllerLookupTest(unittest.TestCase):
    def test_controller_passes_through(self) -> None:
        from accounting_converter.ui.controllers import AccountingConverterController as C

        self.assertEqual(C.journals_for_account(SOURCE, "仕入乙").total, 4)
        self.assertEqual(C.journals_for_tax_category(SOURCE, "非課税仕入", limit=0).total, 1)
