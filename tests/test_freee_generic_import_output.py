import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry, JournalLine, Side, SourceReference, TaxInfo
from accounting_converter.domain.journal_rows import (
    LINE_COUNTERPARTY_KEY,
    LINE_ROW_DESCRIPTION_KEY,
    LINE_ROW_KEY,
    ROW_ORDER_KEY,
)
from accounting_converter.domain.source_information import ENTRY_CLOSING_ADJUSTMENT_KEY

EVIDENCE = Path(__file__).parent / "evidence" / "freee_target_import_t1" / "probe_A_utf8.csv"
REF = SourceReference("synthetic.csv")
ACCOUNTS = {
    (name, None): fg.FreeeAccount(name)
    for name in ("消耗品費", "会議費", "現金", "売上高")
}


def line(side, account, amount, row, description, tax=None, tax_amount=None, **metadata):
    return JournalLine(
        side=side,
        account=account,
        amount=Decimal(amount),
        source_reference=REF,
        tax_info=TaxInfo(category=tax, tax_amount=None if tax_amount is None else Decimal(tax_amount)),
        metadata={LINE_ROW_KEY: row, LINE_ROW_DESCRIPTION_KEY: description, **metadata},
    )


def entry(entry_id, day, lines, rows=(1,), **metadata):
    return JournalEntry(
        id=entry_id,
        source_reference=REF,
        date=day,
        lines=lines,
        metadata={ROW_ORDER_KEY: tuple(rows), **metadata},
    )


def simple(entry_id, day, debit, credit, amount, debit_tax, credit_tax, tax_amount, description, taxed_side=Side.DEBIT):
    return entry(entry_id, day, [
        line(Side.DEBIT, debit, amount, 1, description, debit_tax, tax_amount if taxed_side is Side.DEBIT else None),
        line(Side.CREDIT, credit, amount, 1, description, credit_tax, tax_amount if taxed_side is Side.CREDIT else None),
    ])


def probe_a_entries():
    d = date
    return [
        simple("F01", d(2026, 11, 20), "消耗品費", "現金", "1099", "課対仕入10%", "対象外", "99", "CC-FRT-F01 税額99(切捨て値)"),
        simple("F02", d(2026, 11, 20), "消耗品費", "現金", "1099", "課対仕入10%", "対象外", "100", "CC-FRT-F02 税額100(切上げ値)"),
        simple("F03", d(2026, 11, 21), "現金", "売上高", "1099", "対象外", "課税売上10%", "100", "CC-FRT-F03 売上 税額100(切上げ値)", Side.CREDIT),
        simple("F04", d(2026, 11, 21), "消耗品費", "現金", "1100", "課対仕入10%", "対象外", "0", "CC-FRT-F04 税額0"),
        entry("F05", d(2026, 11, 22), [
            line(Side.DEBIT, "消耗品費", "1100", 1, "CC-FRT-F05-L1 複合10%", "課対仕入10%", "100"),
            line(Side.CREDIT, "現金", "2180", 1, "CC-FRT-F05-L1 複合10%", "対象外"),
            line(Side.DEBIT, "会議費", "1080", 2, "CC-FRT-F05-L2 複合軽減8%", "課対仕入8%（軽）", "80"),
        ], rows=(1, 2)),
    ]


class FreeeGenericImportOutputTest(unittest.TestCase):
    def test_reproduces_the_file_imported_on_the_real_freee_target(self) -> None:
        plans = fg.plan_entries(probe_a_entries(), ct.FREEE, ACCOUNTS, amounts_include_tax=True, first_voucher_number=9201)
        self.assertTrue(all(plan.ready for plan in plans), [p.blockers for p in plans])
        # The probe file used the half-width 課対仕入8%(軽), which freee did not
        # match (O3, mapped by hand on the screen); the writer uses the name
        # freee registered. Everything else is byte-identical to the file
        # imported on the real target.
        expected = EVIDENCE.read_bytes().replace("課対仕入8%(軽)".encode(), "課対仕入8%（軽）".encode())
        self.assertEqual(expected, fg.render(plans).encode("utf-8"))

    def test_mf_source_names_translate(self) -> None:
        source = simple("M1", date(2026, 11, 20), "消耗品費", "現金", "1100", "課仕 10%", "対象外", "100", "x")
        source.lines[0].tax_info = TaxInfo(category="課仕 10%", invoice_classification="適格", tax_amount=Decimal("100"))
        plan, = fg.plan_entries([source], ct.MF, ACCOUNTS, amounts_include_tax=True)
        self.assertTrue(plan.ready, plan.blockers)
        self.assertEqual("課対仕入10%", plan.rows[0][16])

    def assert_blocked(self, entries, code, **kwargs) -> None:
        options = {"amounts_include_tax": True, **kwargs}
        plans = fg.plan_entries(entries, ct.FREEE, ACCOUNTS, **options)
        self.assertTrue(any(code in b for p in plans for b in p.blockers), [p.blockers for p in plans])
        with self.assertRaises(fg.FreeeGenericImportError):
            fg.render(plans)

    def test_missing_tax_amount_stops(self) -> None:
        self.assert_blocked([simple("X", date(2026, 11, 20), "消耗品費", "現金", "1100", "課対仕入10%", "対象外", None, "x")], "FREEE_TAX_AMOUNT_MISSING")

    def test_unobserved_tax_name_stops(self) -> None:
        self.assert_blocked([simple("X", date(2026, 11, 20), "消耗品費", "現金", "1100", "課対仕返10%", "対象外", "100", "x")], "FREEE_TAX_NAME_UNVERIFIED")

    def test_blank_source_tax_stops(self) -> None:
        self.assert_blocked([simple("X", date(2026, 11, 20), "現金", "現金", "1100", None, None, None, "x")], "FREEE_SOURCE_TAX_BLANK")

    def test_unmapped_account_stops(self) -> None:
        self.assert_blocked([simple("X", date(2026, 11, 20), "旅費交通費", "現金", "1100", "課対仕入10%", "対象外", "100", "x")], "ACCOUNT_MAPPING")

    def test_tax_exclusive_amounts_stop(self) -> None:
        self.assert_blocked(probe_a_entries()[:1], "FREEE_TAX_EXCLUSIVE_AMOUNTS", amounts_include_tax=False)

    def test_unverified_fields_stop(self) -> None:
        closing = probe_a_entries()[0]
        closing.metadata[ENTRY_CLOSING_ADJUSTMENT_KEY] = "本決"
        self.assert_blocked([closing], "FREEE_CLOSING_UNVERIFIED")
        partner = probe_a_entries()[0]
        partner.lines[0].metadata[LINE_COUNTERPARTY_KEY] = "取引先A"
        self.assert_blocked([partner], "FREEE_COUNTERPARTY_UNVERIFIED")
        long_text = simple("X", date(2026, 11, 20), "消耗品費", "現金", "1100", "課対仕入10%", "対象外", "100", "あ" * 1025)
        self.assert_blocked([long_text], "DESCRIPTION_TOO_LONG")
        newline = simple("X", date(2026, 11, 20), "消耗品費", "現金", "1100", "課対仕入10%", "対象外", "100", "a\nb")
        self.assert_blocked([newline], "FREEE_DESCRIPTION_NEWLINE")
        negative = simple("X", date(2026, 11, 20), "消耗品費", "現金", "-1100", "課対仕入10%", "対象外", "100", "x")
        self.assert_blocked([negative], "AMOUNT_NOT_POSITIVE")

    def test_write_refuses_overwrite(self) -> None:
        plans = fg.plan_entries(probe_a_entries(), ct.FREEE, ACCOUNTS, amounts_include_tax=True)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            fg.write(plans, path)
            with self.assertRaises(fg.FreeeGenericImportError):
                fg.write(plans, path)


if __name__ == "__main__":
    unittest.main()


class MfDescriptionNewlineTest(unittest.TestCase):
    """MF rejects the whole file when a 摘要 holds a line break (probe U-C04, 2026-12-05)."""

    def test_newline_in_description_stops_mf(self) -> None:
        from accounting_converter.adapters.output.moneyforward import journal_import as mfi

        accounts = {(name, None): fg.FreeeAccount(name) for name in ("消耗品費", "現金")}
        ok = simple("X", date(2026, 11, 20), "消耗品費", "現金", "1100", "課対仕入10%", "対象外", "100", "ab")
        broken = simple("Y", date(2026, 11, 20), "消耗品費", "現金", "1100", "課対仕入10%", "対象外", "100", "a\nb")
        plans = mfi.plan_entries([ok, broken], ct.FREEE, accounts, rounding="切り捨て")
        self.assertNotIn("HUMAN:MF_DESCRIPTION_NEWLINE", plans[0].blockers)
        self.assertIn("HUMAN:MF_DESCRIPTION_NEWLINE", plans[1].blockers)
