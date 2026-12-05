import unittest
from datetime import date

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.application import freee_target as ft
from accounting_converter.domain import canonical_tax as ct
from tests.test_freee_generic_import_output import probe_a_entries, simple

FREEE_ACCOUNTS = ("消耗品費", "会議費", "現金", "売上高", "旅費交通費")


class FreeeTargetTest(unittest.TestCase):
    def test_every_writer_blocker_has_japanese_text(self) -> None:
        import inspect
        source = inspect.getsource(fg)
        import re
        codes = set(re.findall(r'"(?:HUMAN|SYSTEM_EVIDENCE|SYSTEM_IMPLEMENTATION):([A-Z_]+)', source))
        self.assertTrue(codes)
        self.assertEqual(set(), codes - set(ft.BLOCKER_TEXTS))

    def test_report_groups_reasons_with_next_action(self) -> None:
        entries = probe_a_entries()
        entries.append(simple("X1", date(2026, 11, 20), "交通費", "現金", "1100", "課対仕入10%", "対象外", "100", "x"))
        entries.append(simple("X2", date(2026, 11, 20), "消耗品費", "現金", "1100", "課対仕入10%", "対象外", None, "x"))
        accounts = {(n, None): fg.FreeeAccount(n) for n in ("消耗品費", "会議費", "現金", "売上高")}
        plans = fg.plan_entries(entries, ct.FREEE, accounts, amounts_include_tax=True)
        report = ft.render_report(plans)
        self.assertIn("仕訳 7 件のうち、変換できる仕訳 5 件・止まった仕訳 2 件", report)
        self.assertIn("すべてを1つのファイルにはしません", report)
        self.assertIn("科目対応の確認シート", report)
        self.assertIn("交通費/（1）", report)
        self.assertIn("0 円で登録してしまいます", report)
        self.assertNotIn("HUMAN:", report)

    def test_unknown_blocker_is_shown_not_hidden(self) -> None:
        text = ft.describe_blocker("SYSTEM_EVIDENCE:SOMETHING_NEW")
        self.assertIn("SOMETHING_NEW", text.reason)

    def test_sheet_round_trip(self) -> None:
        entries = probe_a_entries()
        entries.append(simple("X1", date(2026, 11, 20), "交通費", "現金", "1100", "課対仕入10%", "対象外", "100", "x"))
        sheet = ft.build_account_sheet(entries, FREEE_ACCOUNTS)
        rows = [line.split(",") for line in sheet.strip().split("\r\n")]
        self.assertEqual(list(ft.SHEET_HEADER), rows[0])
        by_name = {row[0]: row for row in rows[1:]}
        self.assertEqual("旅費交通費", by_name["交通費"][3])  # alias suggestion
        self.assertEqual("", by_name["交通費"][9])  # never pre-confirmed
        self.assertEqual("消耗品費", by_name["消耗品費"][3])
        # Nothing confirmed yet -> nothing loaded.
        self.assertEqual({}, ft.load_account_sheet(sheet, FREEE_ACCOUNTS))
        # The person confirms two rows.
        filled = []
        for row in rows:
            if row[0] == "交通費":
                row[9] = "旅費交通費"
            if row[0] == "現金":
                row[9] = "現金"
            filled.append(",".join(row))
        loaded = ft.load_account_sheet("﻿" + "\r\n".join(filled), FREEE_ACCOUNTS)
        self.assertEqual({("交通費", None): fg.FreeeAccount("旅費交通費"), ("現金", None): fg.FreeeAccount("現金")}, loaded)

    def test_sheet_refuses_unknown_target_without_permission(self) -> None:
        sheet = ft.build_account_sheet(probe_a_entries()[:1], FREEE_ACCOUNTS)
        rows = [line.split(",") for line in sheet.strip().split("\r\n")]
        rows[1][9] = "存在しない科目"
        with self.assertRaises(ft.AccountSheetError) as caught:
            ft.load_account_sheet("\r\n".join(",".join(r) for r in rows), FREEE_ACCOUNTS)
        self.assertIn("新規作成", str(caught.exception))
        rows[1][11] = "はい"
        loaded = ft.load_account_sheet("\r\n".join(",".join(r) for r in rows), FREEE_ACCOUNTS)
        self.assertEqual("存在しない科目", next(iter(loaded.values())).account)

    def test_sheet_with_wrong_header_is_rejected(self) -> None:
        with self.assertRaises(ft.AccountSheetError):
            ft.load_account_sheet("a,b\r\n", FREEE_ACCOUNTS)

    def test_candidate_provider_can_be_swapped(self) -> None:
        calls = []

        def provider(source_name, targets, **kwargs):
            calls.append(source_name)
            return ()

        ft.build_account_sheet(probe_a_entries()[:1], FREEE_ACCOUNTS, candidates=provider)
        self.assertEqual({"消耗品費", "現金"}, set(calls))


if __name__ == "__main__":
    unittest.main()
