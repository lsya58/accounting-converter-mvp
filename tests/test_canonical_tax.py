import unittest

from accounting_converter.domain import canonical_tax as ct


class CanonicalTaxTest(unittest.TestCase):
    def test_codes_are_unique_per_vendor_table(self) -> None:
        for vendor, entries in ct.TAX_NAME_TABLES.items():
            names = [(e.name, e.invoice_column) for e in entries]
            self.assertEqual(len(names), len(set(names)), vendor)
            codes = [e.tax.code for e in entries]
            self.assertEqual(len(codes), len(set(codes)), vendor)

    def test_mf_to_freee_translation(self) -> None:
        cases = {
            ("課仕 10%", "適格"): "課対仕入10%",
            ("課仕 (軽)8%", "適格"): "課対仕入8%（軽）",
            ("課売 10%", None): "課税売上10%",
            ("対象外", None): "対象外",
        }
        for (name, invoice), expected in cases.items():
            entry = ct.translate(ct.MF, name, ct.FREEE, invoice)
            self.assertIsNotNone(entry, name)
            self.assertEqual(expected, entry.name)

    def test_blank_mf_invoice_on_purchase_does_not_match(self) -> None:
        self.assertIsNone(ct.lookup(ct.MF, "課仕 10%", None))
        self.assertIsNone(ct.lookup(ct.MF, "課仕 10%", ""))

    def test_unobserved_target_name_stops(self) -> None:
        # MF 70%控除 has only been seen in freee's MF-template export, never imported into MF.
        self.assertIsNone(ct.translate(ct.FREEE, "課対仕入（控70）10%", ct.MF))
        # freee 共対仕入10% was imported by the 2026-12-05 probe set.
        self.assertEqual("共対仕入10%", ct.translate(ct.MF, "共-課仕 10%", ct.FREEE, "適格").name)

    def test_freee_probe_names_are_observed(self) -> None:
        for name in ("共対仕入10%", "非対仕入10%", "課対仕入（控80）10%", "課対仕入（控70）10%", "非課仕入"):
            entry = ct.lookup(ct.FREEE, name)
            self.assertIsNotNone(entry, name)
            self.assertEqual(ct.EvidenceLevel.OBSERVED_IMPORT, entry.evidence)
        self.assertIsNone(ct.lookup(ct.FREEE, "非課税売上"))  # freee's name is 非課売上

    def test_exact_match_only(self) -> None:
        self.assertIsNone(ct.lookup(ct.FREEE, "課対仕入8%(軽)"))  # half-width parentheses
        self.assertIsNone(ct.lookup(ct.FREEE, "課対仕入 10%"))
        self.assertIsNone(ct.lookup(ct.FREEE, None))
        self.assertIsNone(ct.lookup("unknown-vendor", "対象外"))

    def test_freee_to_mf_writes_blank_invoice_for_qualified(self) -> None:
        entry = ct.translate(ct.FREEE, "課対仕入10%", ct.MF)
        self.assertEqual("課仕 10%", entry.name)
        self.assertEqual("", entry.output_invoice)


if __name__ == "__main__":
    unittest.main()
