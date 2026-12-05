import csv
import io
import tempfile
import unittest
from datetime import date
from pathlib import Path

from accounting_converter.tools import evidence_coverage_probes as ecp

JDL_MAP = {
    role: {"code": str(9000 + i), "name": role}
    for i, role in enumerate(
        ["CASH", "BANK", "SALES", "SUPPLIES", "MEETING", "AR", "AP", "INTEREST_INCOME", "INTEREST_EXPENSE",
         "TAXES", "COMMUNICATION", "FEES", "MISC_INCOME"]
    )
}


def settings(**kw):
    base = dict(base_date=date(2026, 12, 11), fy_start=date(2026, 1, 1), fy_end=date(2026, 12, 31))
    base.update(kw)
    return ecp.Settings(**base)


class CatalogTest(unittest.TestCase):
    def test_every_case_balances_and_ids_are_unique(self):
        ids = [c.case_id for c in ecp.CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        for case in ecp.CATALOG:
            d = sum(r.debit.amount for r in case.rows if r.debit)
            c = sum(r.credit.amount for r in case.rows if r.credit)
            self.assertEqual(d, c, case.case_id)

    def test_every_literal_has_a_status_and_observed_ones_a_reference(self):
        for vendor, table in ecp.TAX_LITERALS.items():
            for key, (literal, status, ref) in table.items():
                self.assertIn(status, (ecp.OBSERVED, ecp.CANDIDATE), (vendor, key))
                if status == ecp.OBSERVED:
                    self.assertTrue(ref, (vendor, key))

    def test_symbolic_days(self):
        s = settings()
        by_id = {c.case_id: c for c in ecp.CATALOG}
        self.assertEqual(ecp.resolve_day(by_id["U-D01"], s), date(2026, 1, 1))
        self.assertEqual(ecp.resolve_day(by_id["U-D04"], s), date(2025, 12, 31))
        self.assertEqual(ecp.resolve_day(by_id["U-T10"], s), date(2026, 10, 1))


class WriterTest(unittest.TestCase):
    def _rows(self, text):
        return list(csv.reader(io.StringIO(text)))

    def test_freee_one_voucher_per_case_and_cc_id_in_description(self):
        cases = ecp.cases_for("freee")
        rows = self._rows(ecp.write_freee(cases, settings()))
        self.assertEqual(rows[0], ecp.FREEE_HEADER)
        vouchers = {r[2] for r in rows[1:]}
        self.assertEqual(len(vouchers), len(cases))
        for r in rows[1:]:
            self.assertTrue(r[-1].startswith("U-"), r[-1])
        closing = [r for r in rows[1:] if r[-1].startswith("U-D03")]
        self.assertEqual(closing[0][3], "1")

    def test_freee_out_of_scope_side_has_blank_tax_amount(self):
        rows = self._rows(ecp.write_freee(ecp.cases_for("freee"), settings()))
        first = rows[1]
        self.assertEqual(first[16], "対象外")
        self.assertEqual(first[17], "")
        self.assertEqual(first[31], "1010")

    def test_mf_tax_amount_cells_are_blank(self):
        rows = self._rows(ecp.write_mf(ecp.cases_for("mf"), settings()))
        self.assertEqual(rows[0], ecp.MF_HEADER)
        for r in rows[1:]:
            self.assertEqual((r[9], r[17]), ("", ""))

    def test_jdl_refuses_without_account_codes(self):
        with self.assertRaises(ecp.ProbeError):
            ecp.write_jdl([c for c in ecp.CATALOG if ecp.jdl_writable(c)], settings())

    def test_jdl_common_set_excludes_dimensions_utf8_and_company_specific_tax(self):
        cases = [c for c in ecp.CATALOG if ecp.jdl_writable(c)]
        ids = {c.case_id for c in cases}
        for excluded in ("U-X01", "U-X02", "U-C02", "U-T11", "U-T12", "U-T13"):
            self.assertNotIn(excluded, ids)
        text = ecp.write_jdl(cases, settings(jdl_accounts=JDL_MAP))
        text.encode("cp932")
        rows = self._rows(text)
        flags = [r[0] for r in rows[1:] if r[23].startswith("U-S01")]
        self.assertEqual(flags, ["1110", "1100", "1101"])

    def test_write_vendor_files_are_encodable(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            paths = ecp.write_vendor("mf", out, settings())
            paths += ecp.write_vendor("freee", out, settings())
            paths += ecp.write_vendor("jdl", out, settings(jdl_accounts=JDL_MAP))
            names = {p.name for p in paths}
            self.assertIn("mf_journal_import_cp932.csv", names)
            (out / "mf_journal_import_cp932.csv").read_bytes().decode("cp932")
            self.assertTrue(ecp.write_manifest(out).exists())


if __name__ == "__main__":
    unittest.main()
