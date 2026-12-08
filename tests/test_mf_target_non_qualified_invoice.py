"""MF へ書くとき、適格以外のインボイス区分（freee の控80・控70、JDL の免80・免70 など）は止まる（回帰テスト）.

MF の帳簿ではインボイス欄の空欄が「適格」になる（mf_target_import_t1、PR 127）。だれかが MF の税区分の表に項目を
足したとき、80%控除などの仕訳が黙って適格（100%控除）にならないことを守る。全体レビュー 2026-12-08。
"""
from __future__ import annotations

import unittest
from decimal import Decimal

from accounting_converter.adapters.output.freee.generic_import import FreeeAccount
from accounting_converter.adapters.output.moneyforward import journal_import as mf
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalLine, Side, SourceReference, TaxInfo

NON_QUALIFIED = {ct.Invoice.DEDUCT_80, ct.Invoice.DEDUCT_70, ct.Invoice.DEDUCT_50, ct.Invoice.DEDUCT_30, ct.Invoice.NONE}


def _sources():
    for vendor, entries in ct.TAX_NAME_TABLES.items():
        if vendor == ct.MF:
            continue
        yield from entries


class MfTargetNonQualifiedInvoiceTest(unittest.TestCase):
    def test_non_qualified_source_names_have_no_mf_name(self) -> None:
        found = [entry for entry in _sources() if entry.tax.invoice in NON_QUALIFIED]
        names = {(entry.vendor, entry.name) for entry in found}
        # 今ある控80・控70（freee）と免80・免70（JDL）が、この表から外れていないこと
        self.assertTrue(any(vendor == ct.FREEE and "控80" in name for vendor, name in names), names)
        self.assertTrue(any(vendor == ct.FREEE and "控70" in name for vendor, name in names), names)
        self.assertTrue(any(vendor == ct.JDL and "免80" in name for vendor, name in names), names)
        self.assertTrue(any(vendor == ct.JDL and "免70" in name for vendor, name in names), names)
        for entry in found:
            with self.subTest(vendor=entry.vendor, name=entry.name):
                self.assertIsNone(ct.translate(entry.vendor, entry.name, ct.MF, entry.invoice_column))

    def test_mf_translation_never_changes_the_invoice_class(self) -> None:
        # MF の名前が見つかるときは、インボイス区分まで元と同じ税区分だけ（適格への読み替えをしない）
        for entry in _sources():
            target = ct.translate(entry.vendor, entry.name, ct.MF, entry.invoice_column)
            if target is None:
                continue
            with self.subTest(vendor=entry.vendor, name=entry.name):
                self.assertEqual(entry.tax, target.tax)
                self.assertEqual(entry.tax.invoice, target.tax.invoice)

    def test_mf_table_has_no_non_qualified_entry_without_review(self) -> None:
        # MF の空欄は適格。80%控除などを MF に足すなら、MF がその区分を保つ実機の根拠と、このテストの見直しが要る
        for entry in ct.TAX_NAME_TABLES.get(ct.MF, ()):
            with self.subTest(name=entry.name):
                self.assertNotIn(entry.tax.invoice, NON_QUALIFIED)

    def test_mf_writer_stops_a_deduct_80_line(self) -> None:
        entry = next(item for item in _sources() if item.vendor == ct.FREEE and item.tax.invoice is ct.Invoice.DEDUCT_80)
        line = JournalLine(
            Side.DEBIT, "消耗品費", Decimal("1100"), SourceReference("架空.csv", 1),
            tax_info=TaxInfo(category=entry.name, invoice_classification=entry.invoice_column, tax_amount=Decimal("80")),
        )
        blockers: list[str] = []
        values = mf._side(line, ct.FREEE, {("消耗品費", None): FreeeAccount("消耗品費")}, mf.OBSERVED_ROUNDINGS[0], blockers)
        self.assertIn(f"SYSTEM_EVIDENCE:MF_TAX_NAME_UNVERIFIED:{entry.name}", blockers)
        self.assertEqual(set(values), {""})


if __name__ == "__main__":
    unittest.main()
