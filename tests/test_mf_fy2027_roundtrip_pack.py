"""FY2027-05 round-trip pack: static check, work folder, verify verdicts, record checkpoints, Evidence writing.

Synthetic data only (the Phase 2 test environment's own formal output). The Evidence documents are COPIES in a
temporary repository; the real documents are never written.
"""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401

import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from accounting_converter.tools import mf_fy2027_roundtrip_pack as pack
from tests.test_mf_roundtrip_review import Env, sha

REPO = Path(__file__).resolve().parents[1]
DOCS = ("tests/evidence/e2e/mf_482_full_roundtrip/README.md", "docs/development/jdl_real_evidence_log.md",
        "docs/development/current_evidence_status.md")


def pending_docs() -> dict[str, str]:
    """Minimal copies of the three documents in their pre-PASS shape (the real ones are recorded now)."""
    return {
        DOCS[0]: "# MF 482 full real round-trip\n\n## FY2026-05 (378 journals): `" + pack.FY2026_EVIDENCE_ID
                 + "`\n\nStatus: VERIFIED.\n\n" + pack.README_FY2027_HEADING + "\n\nStatus: PENDING.\n",
        DOCS[1]: "# JDL実機検証履歴\n\n| a | b |\n| --- | --- |\n" + pack.FY2026_LOG_ANCHOR + " | x | NO |\n| 次 | NO |\n",
        DOCS[2]: "# Current Evidence Status\n\n最終更新: 2026-12-05（前の更新）\n前回: 2026-11-22（さらに前）\n\n"
                 + pack.STATUS_FY2027_PENDING + "\n" + pack.STATUS_FULL_PENDING + "\n",
    }


class PackTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = Env(self.root)
        self.candidate = self.env.candidates()["2027-05"]
        facts = pack.inspect(self.candidate)
        self.expected = replace(pack.FY2027, candidate_sha256=facts["sha256"], journals=facts["journals"],
                                physical_rows=facts["physical_rows"], first_date=facts["first_date"],
                                last_date=facts["last_date"], total=facts["debit_total"])
        self.work = self.root / "data" / "private" / "fy2027_pack"

    def prepared(self):
        pack.prepare(self.candidate, self.work, self.expected)
        return self.work

    def fill_record(self, **override):
        record = json.loads((self.work / pack.RECORD_NAME).read_text(encoding="utf-8-sig"))
        record.update({"jdl_company_code": "9999", "operation_date": "2026-12-10",
                       "reexport_file_name": "reexport.csv", "jdl_period_label": "令和9年5月期"})
        record["checkpoints"] = {key: True for key in pack.CHECKPOINTS}
        record.update(override)
        # PowerShell 5 Set-Content -Encoding UTF8 writes a BOM; the record must still be read.
        (self.work / pack.RECORD_NAME).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8-sig")
        return record

    def test_constants_match_the_canonical_status(self):
        status = (REPO / "docs/development/current_evidence_status.md").read_text(encoding="utf-8")
        self.assertIn("104 journals / 160 rows、2026-06-01〜2026-10-30、借方=貸方=4,053,397", status)
        # Recorded on 2026-12-05 (real round trip PASS): the pending rows are gone, the Evidence is written once.
        self.assertNotIn(pack.STATUS_FY2027_PENDING, status)
        self.assertNotIn(pack.STATUS_FULL_PENDING, status)
        self.assertEqual(status.count(f"| FY2027-05 real JDL round-trip | **VERIFIED**（`{pack.EVIDENCE_ID}`"), 1)
        self.assertIn("| Full 482 real E2E | **FULL 482 REAL E2E COMPLETE**", status)
        log = (REPO / "docs/development/jdl_real_evidence_log.md").read_text(encoding="utf-8").split("\n")
        anchor = [i for i, line in enumerate(log) if line.startswith(pack.FY2026_LOG_ANCHOR)]
        self.assertEqual(len(anchor), 1)
        self.assertIn(pack.EVIDENCE_ID, log[anchor[0] + 1])
        readme = (REPO / DOCS[0]).read_text(encoding="utf-8")
        self.assertIn(f"## FY2027-05 (104 journals): `{pack.EVIDENCE_ID}`", readme)
        self.assertNotIn("PENDING", readme)
        self.assertIn(pack.FY2027.candidate_sha256, (REPO / "tests/test_mf_roundtrip_review.py").read_text(
            encoding="utf-8"))

    def test_missing_files_give_a_japanese_message_not_a_traceback(self):
        with self.assertRaisesRegex(pack.PackError, "正式CSVが見つかりません"):
            pack.prepare(self.root / "none.csv", self.work, self.expected)
        self.assertFalse(self.work.exists())
        self.prepared()
        with self.assertRaisesRegex(pack.PackError, "再Exportしたファイルが見つかりません"):
            pack.verify(self.work, self.root / "none.csv", self.expected)

    def test_prepare_copies_the_exact_file_and_refuses_anything_else(self):
        self.prepared()
        self.assertEqual(sha(self.work / pack.IMPORT_NAME), sha(self.candidate))
        self.assertTrue((self.work / pack.CHECKLIST_NAME).is_file())
        record = json.loads((self.work / pack.RECORD_NAME).read_text(encoding="utf-8"))
        self.assertEqual(set(record["checkpoints"]), set(pack.CHECKPOINTS))
        with self.assertRaises(pack.PackError):               # never overwrites
            pack.prepare(self.candidate, self.work, self.expected)
        with self.assertRaises(pack.PackError):               # outside data/private
            pack.prepare(self.candidate, self.root / "public", self.expected)
        with self.assertRaises(pack.PackError):               # the default FY2027 SHA does not match synthetic data
            pack.prepare(self.candidate, self.root / "data" / "private" / "other", pack.FY2027)

    def test_pass_needs_the_strict_comparison_and_every_checkpoint(self):
        self.prepared()
        reexport = self.env.reexport(self.candidate)
        result = pack.verify(self.work, reexport, self.expected)
        self.assertEqual(result["verdict"], "PASS_RECORD_INCOMPLETE")
        self.assertEqual(result["acceptance_problems"], [])
        self.assertEqual(len(result["record_problems"]), 3 + 1 + len(pack.CHECKPOINTS))
        self.fill_record()
        result = pack.verify(self.work, reexport, self.expected)
        self.assertEqual((result["verdict"], result["evidence_id"]), ("PASS", pack.EVIDENCE_ID))
        self.assertGreater(result["canonical_normalizations"], 0)
        self.assertTrue((self.work / pack.UPDATE_NAME).is_file())
        self.fill_record(checkpoints={**{k: True for k in pack.CHECKPOINTS}, "no_journals_before_import": False})
        self.assertEqual(pack.verify(self.work, reexport, self.expected)["verdict"], "PASS_RECORD_INCOMPLETE")

    def test_content_change_extra_journal_or_other_candidate_fail(self):
        self.prepared()
        self.fill_record()

        def amount(rows):
            row = rows[1]
            row[11] = str(int(row[11]) + 1)
            row[21] = str(int(row[21]) + 1)
        changed = pack.verify(self.work, self.env.reexport(self.candidate, "changed.csv", amount), self.expected)
        self.assertEqual(changed["verdict"], "FAIL")
        self.assertIsNone(changed["evidence_id"])

        def extra(rows):
            rows.append(list(rows[1]))
        extra_result = pack.verify(self.work, self.env.reexport(self.candidate, "extra.csv", extra), self.expected)
        self.assertEqual(extra_result["verdict"], "FAIL")
        self.assertTrue(any("EXTRA_ROW" in p or "仕訳数" in p for p in extra_result["acceptance_problems"]))
        (self.work / pack.IMPORT_NAME).write_bytes((self.work / pack.IMPORT_NAME).read_bytes() + b"\r\n")
        tampered = pack.verify(self.work, self.env.reexport(self.candidate), self.expected)
        self.assertEqual(tampered["verdict"], "FAIL")

    def test_master_difference_needs_a_human_note(self):
        self.prepared()
        self.fill_record()
        diff = {"coded_accounts": {"old": 1, "new": 2}, "added": [{"code": "1"}], "removed": [], "changed": [],
                "uncoded": {"appeared": [], "disappeared": []},
                "subaccounts": {"added": [], "removed": [], "renamed": []}}
        self.assertEqual(pack.master_summary(diff, "a", "b", self.work)["difference_total"], 1)
        reexport = self.env.reexport(self.candidate)
        self.assertEqual(pack.verify(self.work, reexport, self.expected)["verdict"], "PASS_RECORD_INCOMPLETE")
        self.fill_record(notes="追加科目は今回の104仕訳で使わないことを確認")
        self.assertEqual(pack.verify(self.work, reexport, self.expected)["verdict"], "PASS")

    def test_apply_docs_writes_only_after_pass_once_and_without_customer_values(self):
        repo = self.root / "repo"
        for doc, text in pending_docs().items():                       # the documents as they were before the PASS
            (repo / doc).parent.mkdir(parents=True, exist_ok=True)
            (repo / doc).write_text(text, encoding="utf-8")
        self.prepared()
        reexport = self.env.reexport(self.candidate)
        incomplete = pack.verify(self.work, reexport, self.expected)
        with self.assertRaises(pack.PackError):
            pack.apply_docs(repo, incomplete, {}, self.expected)
        record = self.fill_record()
        result = pack.verify(self.work, reexport, self.expected)
        self.assertEqual(sorted(pack.apply_docs(repo, result, record, self.expected)), sorted(DOCS))
        status = (repo / DOCS[2]).read_text(encoding="utf-8")
        self.assertIn("**FULL 482 REAL E2E COMPLETE**（FY2026-05 + FY2027-05）", status)
        self.assertNotIn(pack.STATUS_FY2027_PENDING, status)
        self.assertTrue(status.split("\n")[2].startswith("最終更新: 2026-12-10（MF FY2027-05 実機往復 PASS"))
        previous = next(
            line for line in pending_docs()[DOCS[2]].split("\n") if line.startswith("最終更新: ")
        )[len("最終更新: "):]
        self.assertTrue(status.split("\n")[3].startswith("前回: " + previous))
        log = (repo / DOCS[1]).read_text(encoding="utf-8").split("\n")
        index = next(i for i, line in enumerate(log) if line.startswith(pack.FY2026_LOG_ANCHOR))
        self.assertIn(pack.EVIDENCE_ID, log[index + 1])
        readme = (repo / DOCS[0]).read_text(encoding="utf-8")
        self.assertIn(pack.FY2026_EVIDENCE_ID, readme.split("## FY2027-05")[0])   # FY2026 section untouched
        self.assertNotIn("PENDING", readme.split("## FY2027-05")[1])
        self.assertNotIn("MF-JDL-SYNTHETIC", "".join((repo / d).read_text(encoding="utf-8") for d in DOCS))
        with self.assertRaises(pack.PackError):
            pack.apply_docs(repo, result, record, self.expected)


if __name__ == "__main__":
    unittest.main()
