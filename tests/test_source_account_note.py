"""顧問先の独自科目を既存科目にまとめ、元の科目名を摘要に残す（架空データ）."""
import csv
import io
import unittest
from datetime import date

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.application import freee_target as ft
from accounting_converter.application.source_account_note import with_source_account_notes
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal_rows import LINE_ROW_DESCRIPTION_KEY
from tests.test_freee_generic_import_output import simple


def custom_entries():
    return [
        simple("C1", date(2026, 11, 20), "社長車両費", "現金", "1100", "課対仕入10%", "対象外", "100", "ガソリン"),
        simple("C2", date(2026, 11, 21), "消耗品費", "現金", "550", "課対仕入10%", "対象外", "50", "文具"),
    ]


class SourceAccountNoteTest(unittest.TestCase):
    def test_prefix_only_kept_accounts_and_leave_input_unchanged(self) -> None:
        entries = custom_entries()
        noted = with_source_account_notes(entries, {("社長車両費", None)})
        self.assertEqual("【社長車両費】ガソリン", noted[0].lines[0].metadata[LINE_ROW_DESCRIPTION_KEY])
        self.assertEqual("【社長車両費】ガソリン", noted[0].lines[1].metadata[LINE_ROW_DESCRIPTION_KEY])
        self.assertEqual("文具", noted[1].lines[0].metadata[LINE_ROW_DESCRIPTION_KEY])
        self.assertEqual("ガソリン", entries[0].lines[0].metadata[LINE_ROW_DESCRIPTION_KEY])

    def test_sheet_merges_custom_account_into_existing_one(self) -> None:
        entries = custom_entries()
        accounts = ("車両費", "消耗品費", "現金")
        sheet = ft.build_account_sheet(entries, accounts)
        rows = list(csv.reader(io.StringIO(sheet)))
        self.assertEqual(ft.KEEP_NAME_COLUMN, rows[0][12])
        for row in rows[1:]:
            row[9] = {"社長車両費": "車両費"}.get(row[0], row[0])
            if row[0] == "社長車両費":
                row[12] = "はい"
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\r\n").writerows(rows)
        text = buffer.getvalue()
        mapping = ft.load_account_sheet(text, accounts)
        keep = ft.load_keep_names(text)
        self.assertEqual(fg.FreeeAccount("車両費"), mapping[("社長車両費", None)])
        self.assertEqual({("社長車両費", None)}, keep)
        plans = fg.plan_entries(with_source_account_notes(entries, keep), ct.FREEE, mapping, amounts_include_tax=True)
        self.assertTrue(all(plan.ready for plan in plans))
        out = list(csv.reader(io.StringIO(fg.render(plans))))
        self.assertEqual(("車両費", "【社長車両費】ガソリン"), (out[1][4], out[1][-1]))
        # 翌月: 前回のシートを渡すと、まとめ先と「残す」がそのまま引き継がれる
        again = ft.build_account_sheet(entries, accounts, confirmed=mapping, keep_names=keep)
        again_rows = {row[0]: row for row in csv.reader(io.StringIO(again))}
        self.assertEqual(("車両費", "はい"), (again_rows["社長車両費"][9], again_rows["社長車両費"][12]))


if __name__ == "__main__":
    unittest.main()
