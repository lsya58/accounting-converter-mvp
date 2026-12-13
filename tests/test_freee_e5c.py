"""freee E5C (2026-12-05): 外税, 輸出売上, 個別対応 and longer 税抜経理 journals, registered on the safe side.

Synthetic fixtures (observed column NAMES, invented values "合成…"). The private originals are only read by the
opt-in E5CRealEvidenceTest, which finds them by SHA-256 under data/private/freee_e5c_20261205/.
Spec: docs/research/freee_journal_csv_public_spec.md §12–§13.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import unittest
from collections import Counter
from pathlib import Path

from accounting_converter.adapters.input.freee import journal_csv as jc
from accounting_converter.adapters.input.freee.journal_csv import (
    E5C1_EVIDENCE_ID,
    E5C2_EVIDENCE_ID,
    NEW_CSV_97_HEADER,
    FreeeJournalCsvParser,
    FreeeJournalVariant,
)
from accounting_converter.application.freee_diagnosis import diagnose_parse_result
from accounting_converter.application.freee_tax_lines import (
    BLOCKER_AGGREGATED,
    BLOCKER_JDL_UNVERIFIED,
    BLOCKER_UNIDENTIFIED,
    TaxLineStatus,
    classify_tax_lines,
)
from accounting_converter.domain.journal_rows import journal_physical_rows
from tests.test_freee_e5b import BOTH, CREDIT_ONLY, DEBIT_ONLY
from tests.test_freee_e5b2 import SHAPE, UNOBSERVED, diagnose, journal, side, tax_row

INCLUSION_UNVERIFIED = "SYSTEM_EVIDENCE:FREEE_TAX_INCLUSION_MAPPING_UNVERIFIED"
TAX_MAPPING = "HUMAN:TAX_MAPPING"
INCL = "内税・外税"


def outer_tax_sale(base="外税", tax="内税", no="1", jid="8800000501"):  # E5C-06 form: 1D1C + credit tax row
    return journal(no, jid, [
        {**side("借方", "合成現金", "1100", memo="合成"),
         **side("貸方", "合成売上", "1000", "課税売上10%", "10", "500", "合成"), f"貸方{INCL}": base},
        {**tax_row("貸方", "100", "課税売上10%"), f"貸方{INCL}": tax},
    ], day="2026-12-06")


def three_line_purchase(no="1", jid="8800000502"):  # E5C-01 form: 3 rows (row 3 debit only) + one debit tax row
    return journal(no, jid, [
        {**side("借方", "合成費用A", "300", "課対仕入10%", "10", "710", "合成"), **side("貸方", "合成現金", "400", memo="合成")},
        {**side("借方", "合成費用B", "200", "課対仕入10%", "10", "711"), **side("貸方", "合成預金", "160")},
        side("借方", "合成費用C", "10", "課対仕入10%", "10", "712"),
        tax_row("借方", "50", "課対仕入10%"),
    ], day="2026-12-01")


def mixed_rate_purchase(no="1", jid="8800000503"):  # E5C-02 form: one tax row PER 税区分 (8% first)
    return journal(no, jid, [
        {**side("借方", "合成消耗品", "1000", "課対仕入10%", "10", "720", "合成"), **side("貸方", "合成現金", "2180", memo="合成")},
        {**side("借方", "合成食料", "1000", "課対仕入8%（軽）", "8", "721"), "借方軽減税率有無": "1"},
        {**tax_row("借方", "80", "課対仕入8%（軽）", rate="8"), "借方軽減税率有無": "1"},
        tax_row("借方", "100", "課対仕入10%"),
    ], day="2026-12-02")


def deduction_row_sale(no="1", jid="8800000504"):  # E5C-07b form: 取引 with a 控除・マイナス行
    return journal(no, jid, [
        {**side("借方", "合成手数料", "300", "課対仕入10%", "10", "730", "合成"),
         **side("貸方", "合成売上", "10000", "課税売上10%", "10", "500", "合成")},
        {**side("借方", "合成口座", "10670"), **tax_row("貸方", "1000", "課税売上10%")},
        tax_row("借方", "30", "課対仕入10%"),
    ], day="2026-12-07", 登録した方法="手動", 振替伝票ID="", 取引ID="9900000504")


def export_sale(no="1", jid="8800000505"):  # E5C-05 form: 輸出売上, one row, no tax row
    return journal(no, jid, [
        {**side("借方", "合成売掛金", "5000", memo="合成"), **side("貸方", "合成売上", "5000", "輸出売上", "0", "500", "合成")},
    ], day="2026-12-05")


def allocated_purchase(category, no="1", jid="8800000506"):  # E5C-09〜11 form under 個別対応方式
    return journal(no, jid, [
        {**side("借方", "合成仕入", "1000", category, "10", "610", "合成"), **side("貸方", "合成現金", "1100", memo="合成")},
        tax_row("借方", "100", category),
    ], day="2026-12-09")


def layout(entry):
    return tuple((r.debit is not None, r.credit is not None) for r in journal_physical_rows(entry))


class EvidenceBindingTest(unittest.TestCase):
    def test_e5c_ids_and_bindings(self):
        self.assertEqual(jc.OBSERVATION_EVIDENCE_IDS[-5:], (E5C1_EVIDENCE_ID, E5C2_EVIDENCE_ID, jc.E6R_EVIDENCE_ID, jc.E6S_EVIDENCE_ID,
                                                         jc.G13_EVIDENCE_ID))
        self.assertEqual(jc.evidence_for_tax_line_inclusion_pair(("外税", "内税")), (E5C1_EVIDENCE_ID, jc.E6R_EVIDENCE_ID))
        self.assertEqual(jc.evidence_for_tax_line_inclusion_pair(("内税", "外税")), ())
        self.assertEqual(jc.evidence_for_tax_line_inclusion_pair(("外税", "外税")), ())
        self.assertEqual(jc.evidence_for_tax_line_layout((BOTH, BOTH, DEBIT_ONLY, DEBIT_ONLY)), (E5C1_EVIDENCE_ID,))
        self.assertEqual(jc.evidence_for_layout((BOTH,))[-3:], (E5C1_EVIDENCE_ID, jc.E6R_EVIDENCE_ID, jc.E6S_EVIDENCE_ID))
        # Safe side: the E5C-02 / 07b layouts are NOT registered anywhere.
        for unregistered in ((BOTH, BOTH, DEBIT_ONLY, DEBIT_ONLY), (BOTH, BOTH, DEBIT_ONLY)):
            self.assertNotIn(unregistered, jc.OBSERVED_ROW_LAYOUTS)
        self.assertNotIn((BOTH, BOTH, DEBIT_ONLY), jc.OBSERVED_TAX_LINE_LAYOUTS)
        self.assertTrue(jc.UNTAXED_TAX_EXCLUSIVE_JOURNAL_OBSERVED)

    def test_new_csv_columns_are_the_tax_exclusive_columns(self):
        new, old = FreeeJournalVariant.NEW_CSV, FreeeJournalVariant.OLD_CSV
        e5b2b = jc.E5B2B_OBSERVATION.columns_with_values
        self.assertEqual(jc.E5C1_OBSERVATION.columns_with_values[new] - e5b2b[new], {"取引ID"})
        self.assertEqual(jc.E5C1_OBSERVATION.columns_with_values[old], e5b2b[old])
        # C2: no credit-side freee code was filled (checked against the originals).
        self.assertEqual(e5b2b[new] - jc.E5C2_OBSERVATION.columns_with_values[new],
                         {"貸方勘定科目ショートカット２（勘定科目コード）"})
        self.assertEqual(e5b2b[old] - jc.E5C2_OBSERVATION.columns_with_values[old], {"貸方勘定科目コード"})


class OuterTaxTest(unittest.TestCase):
    def test_observed_pair_is_identified_but_still_blocks(self):
        result, diagnosis = diagnose(outer_tax_sale())
        entry = result.entries[0]
        classification = classify_tax_lines(entry)
        self.assertIs(classification.status, TaxLineStatus.IDENTIFIED)
        self.assertEqual((classification.tax_line, classification.base_lines), (2, (1,)))
        blockers = set(diagnosis.journal_blockers[entry.id])
        self.assertFalse({UNOBSERVED, SHAPE, BLOCKER_UNIDENTIFIED} & blockers)
        # 外税 -> JDL 税入力方法 and the tax row -> JDL are still unverified; tax mapping stays Human.
        self.assertTrue({BLOCKER_JDL_UNVERIFIED, INCLUSION_UNVERIFIED, TAX_MAPPING} <= blockers)
        self.assertEqual(diagnosis.formal_ready, 0)

    def test_unobserved_pairs_stay_unidentified(self):
        for base, tax in (("内税", "外税"), ("外税", "外税")):
            with self.subTest(base=base, tax=tax):
                result, diagnosis = diagnose(outer_tax_sale(base, tax))
                classification = classify_tax_lines(result.entries[0])
                self.assertIs(classification.status, TaxLineStatus.UNIDENTIFIED)
                self.assertIn("SAME_SIDE_LINE_WITH_OTHER_TAX", classification.reasons)
                self.assertIn(BLOCKER_UNIDENTIFIED, diagnosis.journal_blockers[result.entries[0].id])


class LongerJournalsTest(unittest.TestCase):
    def test_three_line_purchase_is_identified_and_aggregated(self):
        result, diagnosis = diagnose(three_line_purchase())
        entry = result.entries[0]
        classification = classify_tax_lines(entry)
        self.assertIs(classification.status, TaxLineStatus.IDENTIFIED)
        self.assertEqual(classification.base_lines, (0, 2, 4))
        self.assertEqual(layout(entry), (BOTH, BOTH, DEBIT_ONLY, DEBIT_ONLY))
        blockers = set(diagnosis.journal_blockers[entry.id])
        self.assertTrue({BLOCKER_JDL_UNVERIFIED, BLOCKER_AGGREGATED} <= blockers)
        self.assertFalse({SHAPE, UNOBSERVED, BLOCKER_UNIDENTIFIED} & blockers)

    def test_one_tax_row_per_category_stays_unidentified(self):
        result, diagnosis = diagnose(mixed_rate_purchase())
        entry = result.entries[0]
        classification = classify_tax_lines(entry)
        self.assertIs(classification.status, TaxLineStatus.UNIDENTIFIED)
        self.assertIn("SECOND_TAX_ACCOUNT_LINE", classification.reasons)
        blockers = set(diagnosis.journal_blockers[entry.id])
        self.assertTrue({BLOCKER_UNIDENTIFIED, SHAPE} <= blockers)
        self.assertNotIn("separate_tax_lines", diagnosis.tax)

    def test_deduction_row_transaction_stays_unidentified(self):
        result, diagnosis = diagnose(deduction_row_sale())
        entry = result.entries[0]
        self.assertEqual(layout(entry), (BOTH, BOTH, DEBIT_ONLY))
        self.assertIs(classify_tax_lines(entry).status, TaxLineStatus.UNIDENTIFIED)
        self.assertTrue({BLOCKER_UNIDENTIFIED, SHAPE} <= set(diagnosis.journal_blockers[entry.id]))


class CategoriesTest(unittest.TestCase):
    def test_export_sale_has_no_tax_row(self):
        result, diagnosis = diagnose(export_sale())
        entry = result.entries[0]
        self.assertIs(classify_tax_lines(entry).status, TaxLineStatus.NOT_APPLICABLE)
        blockers = set(diagnosis.journal_blockers[entry.id])
        self.assertFalse({UNOBSERVED, SHAPE, BLOCKER_UNIDENTIFIED} & blockers)
        self.assertIn(TAX_MAPPING, blockers)  # 輸出売上 -> JDL 課区/税区 is a Human decision
        self.assertEqual(diagnosis.formal_ready, 0)

    def test_individual_allocation_categories(self):
        for category in ("課対仕入10%", "共対仕入10%", "非対仕入10%"):
            with self.subTest(category=category):
                result, diagnosis = diagnose(allocated_purchase(category))
                entry = result.entries[0]
                self.assertIs(classify_tax_lines(entry).status, TaxLineStatus.IDENTIFIED)
                blockers = set(diagnosis.journal_blockers[entry.id])
                self.assertFalse({UNOBSERVED, SHAPE} & blockers)
                self.assertIn(TAX_MAPPING, blockers)
                self.assertEqual(diagnosis.formal_ready, 0)

    def test_other_allocation_names_stay_unobserved(self):
        result, diagnosis = diagnose(allocated_purchase("共対仕入8%（軽）"))
        self.assertIn(UNOBSERVED, diagnosis.journal_blockers[result.entries[0].id])


# ----------------------------------------------------------------------------- real Evidence (opt-in, read-only)

E5C_DIR = Path(__file__).resolve().parents[1] / "data" / "private" / "freee_e5c_20261205"
E5C_FILES = {  # key -> SHA-256 (spec §12.1). Files are found by digest, whatever their names.
    "c1_new_sjis": "78003ebd6b385b3c3dc0e580702584b20a48c343f2d183be8f1b3ad96f60971a",
    "c1_new_utf8": "f6d06d99421e2a3e0826df823f41adc52f2ba2ce8db1c04d8a68758cde4cf5e6",
    "c1_old_sjis": "efe2ab5fc34f37791966be8f5860e3f576d9353d68446add8190cadecfb10124",
    "c1_old_utf8": "e1df515c19968ba8c6986f40afcc30113389378fa73d4e765c1cafe4db731833",
    "c2_new_utf8": "527f7fc7e7571016699ec41a6cf51d617e9d1ab3d184a34c3b5337a86aa4cfc4",
    "c2_old_utf8": "1cc1aa492df56ff4ee7af1abc9834baf7870389df24776833c79f3ef6b8ac621",
}


def _find_originals() -> dict[str, Path]:
    if not E5C_DIR.is_dir():
        return {}
    by_digest = {hashlib.sha256(p.read_bytes()).hexdigest(): p for p in E5C_DIR.rglob("*.csv")}
    return {key: by_digest[digest] for key, digest in E5C_FILES.items() if digest in by_digest}


_ORIGINALS = _find_originals()


def _decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp932")


@unittest.skipUnless(len(_ORIGINALS) == len(E5C_FILES), "freee E5C originals not present (data/private)")
class E5CRealEvidenceTest(unittest.TestCase):
    """Reads the private originals (bytes only) and checks the registered observations against them."""

    def _parse(self, key):
        path = _ORIGINALS[key]
        return FreeeJournalCsvParser().parse_bytes(path.read_bytes(), path.name)

    def test_registered_observations_equal_the_files(self):
        for observation, keys in (
            (jc.E5C1_OBSERVATION, ("c1_new_sjis", "c1_new_utf8", "c1_old_sjis", "c1_old_utf8")),
            (jc.E5C2_OBSERVATION, ("c2_new_utf8", "c2_old_utf8")),
        ):
            seen_values: dict[str, set[str]] = {}
            plain_layouts, tax_layouts, sources, accounts, pairs = set(), set(), set(), set(), set()
            for key in keys:
                result = self._parse(key)
                variant = result.header.variant
                self.assertIn(result.header.fingerprint, observation.header_fingerprints)
                columns = {name for e in result.entries for name, _ in e.metadata[jc.NONBLANK_COLUMNS_KEY]}
                self.assertEqual(columns, observation.columns_with_values[variant], key)
                rows = list(csv.reader(io.StringIO(_decode(_ORIGINALS[key].read_bytes()), newline="")))
                for record in (dict(zip(rows[0], row)) for row in rows[1:]):
                    for name, value in record.items():
                        base = name[2:] if name[:2] in {"借方", "貸方"} else name
                        if value and base in observation.value_sets:
                            seen_values.setdefault(base, set()).add(value)
                if variant is not FreeeJournalVariant.NEW_CSV:
                    continue
                for entry in result.entries:
                    classification = classify_tax_lines(entry)
                    sources.add(entry.metadata[jc.REGISTRATION_SOURCE_KEY])
                    if classification.status is TaxLineStatus.IDENTIFIED:
                        tax_layouts.add(layout(entry))
                        tax = entry.lines[classification.tax_line]
                        accounts.add((tax.side.value, tax.account, tax.metadata[jc.LINE_ACCOUNT_CODE_KEY]))
                        pairs.update((entry.lines[i].tax_info.metadata["freee_tax_inclusion_raw"],
                                      tax.tax_info.metadata["freee_tax_inclusion_raw"])
                                     for i in classification.base_lines)
                    elif classification.status is TaxLineStatus.NOT_APPLICABLE:
                        plain_layouts.add(layout(entry))
            self.assertEqual({k: set(v) for k, v in observation.value_sets.items()}, seen_values, observation.evidence_id)
            self.assertEqual(tax_layouts, set(observation.tax_line_layouts), observation.evidence_id)
            self.assertEqual(plain_layouts, set(observation.row_layouts), observation.evidence_id)
            self.assertEqual(sources, set(observation.registration_sources), observation.evidence_id)
            self.assertTrue(accounts <= observation.tax_line_accounts)
            self.assertEqual(pairs, set(observation.tax_line_inclusion_pairs), observation.evidence_id)

    def test_diagnosis_of_the_new_csv(self):
        for key, rows, journals, statuses, separate in (
            ("c1_new_sjis", 18, 7, {"IDENTIFIED": 4, "AGGREGATED": 1, "UNIDENTIFIED": 2, "NOT_APPLICABLE": 1}, 4),
            ("c1_new_utf8", 18, 7, {"IDENTIFIED": 4, "AGGREGATED": 1, "UNIDENTIFIED": 2, "NOT_APPLICABLE": 1}, 4),
            ("c2_new_utf8", 6, 3, {"IDENTIFIED": 3}, 3),
        ):
            with self.subTest(key):
                result = self._parse(key)
                self.assertEqual((result.data_rows, result.accepted_rows, len(result.entries), result.issues),
                                 (rows, rows, journals, ()))
                diagnosis = diagnose_parse_result(result)
                self.assertEqual(dict(diagnosis.tax_lines), statuses)
                self.assertEqual(diagnosis.tax.get("separate_tax_lines", 0), separate)
                self.assertEqual(diagnosis.formal_ready, 0)
                blockers = Counter(code for codes in diagnosis.journal_blockers.values() for code in codes)
                self.assertNotIn(UNOBSERVED, blockers)
                # Only the E5C-02 / 07b journals (unidentified, unregistered layouts) stop on shape.
                self.assertEqual(blockers[SHAPE], statuses.get("UNIDENTIFIED", 0))
                self.assertEqual(blockers[BLOCKER_UNIDENTIFIED], statuses.get("UNIDENTIFIED", 0))
                self.assertEqual(blockers[BLOCKER_JDL_UNVERIFIED], statuses["IDENTIFIED"])
                self.assertEqual(blockers["SYSTEM_IMPLEMENTATION:DIRECTION_NOT_PRODUCTION"], journals)
                self.assertNotIn("@", json.dumps(diagnosis.to_dict(), ensure_ascii=False))
                if key.startswith("c1"):
                    reasons = dict(diagnosis.tax_line_reasons)
                    self.assertIn("SECOND_TAX_ACCOUNT_LINE", reasons)  # E5C-02 and 07b

    def test_old_csv_never_identifies_tax_rows(self):
        for key in ("c1_old_sjis", "c1_old_utf8", "c2_old_utf8"):
            with self.subTest(key):
                diagnosis = diagnose_parse_result(self._parse(key))
                self.assertEqual(diagnosis.formal_ready, 0)
                self.assertNotIn("IDENTIFIED", diagnosis.tax_lines)
                self.assertGreater(diagnosis.tax_lines["UNDETERMINABLE"], 0)
                blockers = Counter(code for codes in diagnosis.journal_blockers.values() for code in codes)
                self.assertNotIn(UNOBSERVED, blockers)


if __name__ == "__main__":
    unittest.main()
