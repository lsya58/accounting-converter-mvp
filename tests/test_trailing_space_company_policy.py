"""Once-per-company acceptance of the Evidence-backed 摘要 trailing-space loss. Synthetic data only."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from accounting_converter.application import jdl_description_trailing_space as trailing
from accounting_converter.tools import jdl_description_trailing_space_company_policy as policy_tool
from accounting_converter.tools import yayoi_roundtrip_check as rc
from tests import test_pilot1_roundtrip_finalization as pilot1

BOTH = [trailing.EVIDENCE.evidence_id, trailing.EVIDENCE_PILOT2.evidence_id]


def _payload(company_id, context, ids=BOTH, **overrides):
    values = dict(accepted_by="架空の記録者", tax_accountant="架空の税理士", reference="架空の確認記録",
                  accepted_on=date(2026, 12, 5))
    values.update(overrides)
    return trailing.company_policy_payload(company_setting_id=company_id, context=context, evidence_ids=ids, **values)


class CompanyPolicyRoundTripTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.private = self.root / "data" / "private"
        self.private.mkdir(parents=True)
        self.addCleanup(self._tmp.cleanup)
        patcher = mock.patch.object(trailing, "scope_problems", return_value=())
        patcher.start()
        self.addCleanup(patcher.stop)

    def _round(self, tail=" "):
        folder = self.root / f"r{len(list(self.root.iterdir()))}"
        folder.mkdir()
        return pilot1.TrailingSpaceRoundTripTest._round(self, folder, tail)

    def _write(self, name, payload):
        path = self.private / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def _check(self, company, resolved, output, reexport, **kwargs):
        kwargs.setdefault("company_setting_id", company.company_id)
        return rc.check(company.source, resolved.profile, resolved.context, output, reexport, **kwargs)

    def test_without_a_policy_the_round_stays_pending(self):
        company, resolved, output, reexport = self._round()
        result = self._check(company, resolved, output, reexport)
        self.assertEqual(result["verdict"], "NORMALIZATION_ACCEPTANCE_PENDING")
        self.assertEqual(result["description_trailing_space_loss"]["acceptance"], {"state": "NOT_RECORDED"})

    def test_one_policy_accepts_every_later_round_of_the_company(self):
        first = self._round(" ")
        policy = self._write("policy.json", _payload(first[0].company_id, first[1].context))
        for tail in (" ", "  ", "　", "   "):
            with self.subTest(tail=tail):
                company, resolved, output, reexport = self._round(tail)
                result = self._check(company, resolved, output, reexport, company_policy=policy)
                self.assertEqual(result["verdict"], "PASS_WITH_ACCEPTED_NORMALIZATION")
                acceptance = result["description_trailing_space_loss"]["acceptance"]
                self.assertEqual((acceptance["state"], acceptance["basis"]), ("ACCEPTED", "COMPANY_POLICY"))
                self.assertEqual(acceptance["tax_accountant"], "架空の税理士")
                # The row-level record is still produced for this round.
                self.assertEqual(len(result["description_trailing_space_loss"]["rows"]), 1)

    def test_a_policy_never_covers_evidence_it_did_not_name(self):
        company, resolved, output, reexport = self._round("   ")  # rests on the Pilot-2 entry
        policy = self._write("p1only.json", _payload(company.company_id, resolved.context,
                                                     ids=[trailing.EVIDENCE.evidence_id]))
        result = self._check(company, resolved, output, reexport, company_policy=policy)
        self.assertEqual(result["verdict"], "NORMALIZATION_ACCEPTANCE_PENDING")
        self.assertEqual(result["description_trailing_space_loss"]["acceptance"]["state"], "INVALID")
        self.assertIn("COMPANY_POLICY:rows_covered", result["description_trailing_space_loss"]["acceptance"]["problems"])

    def test_tampered_or_foreign_policies_are_invalid(self):
        company, resolved, output, reexport = self._round()
        good = _payload(company.company_id, resolved.context)
        changes = (
            {"company_setting_id": "company-other"}, {"decision": "REJECTED"}, {"statement": "許容する"},
            {"schema": "other"}, {"tax_accountant": " "}, {"accepted_by": ""}, {"reference": None},
            {"accepted_on": "someday"}, {"evidence_ids": ["EVID-UNKNOWN"]}, {"evidence_ids": []},
            {"evidence_ids": list(reversed(BOTH))}, {"scope_id": "OTHER"},
            {"evidence_runs": {**good["evidence_runs"], trailing.EVIDENCE.evidence_id: ["H1", "H2", "H9", "I1"]}},
        )
        for change in changes:
            with self.subTest(change=change):
                path = self._write("bad.json", {**good, **change})
                result = self._check(company, resolved, output, reexport, company_policy=path)
                self.assertEqual(result["verdict"], "NORMALIZATION_ACCEPTANCE_PENDING")
                self.assertEqual(result["description_trailing_space_loss"]["acceptance"]["state"], "INVALID")
        unreadable = self.private / "broken.json"
        unreadable.write_text("{", encoding="utf-8")
        result = self._check(company, resolved, output, reexport, company_policy=unreadable)
        self.assertEqual(result["verdict"], "NORMALIZATION_ACCEPTANCE_PENDING")

    def test_a_policy_for_another_company_or_without_a_company_id_never_applies(self):
        company, resolved, output, reexport = self._round()
        path = self._write("policy.json", _payload(company.company_id, resolved.context))
        for company_id in ("company-other", None):
            with self.subTest(company_id=company_id):
                result = self._check(company, resolved, output, reexport, company_policy=path,
                                     company_setting_id=company_id)
                self.assertEqual(result["description_trailing_space_loss"]["acceptance"]["state"], "INVALID")
                self.assertEqual(result["verdict"], "NORMALIZATION_ACCEPTANCE_PENDING")

    def test_an_invalid_record_given_alongside_a_valid_one_keeps_the_round_pending(self):
        company, resolved, output, reexport = self._round()
        good = self._write("policy.json", _payload(company.company_id, resolved.context))
        bad = self._write("bad_round.json", {"schema": "nope"})
        result = self._check(company, resolved, output, reexport, company_policy=good, acceptance=bad)
        self.assertEqual(result["verdict"], "NORMALIZATION_ACCEPTANCE_PENDING")
        self.assertEqual(result["description_trailing_space_loss"]["acceptance"]["state"], "INVALID")

    def test_other_differences_still_fail_under_a_policy(self):
        company, resolved, output, reexport = self._round()
        path = self._write("policy.json", _payload(company.company_id, resolved.context))
        worse = reexport.with_name("worse.csv")
        worse.write_bytes(reexport.read_bytes().replace("売上3".encode("cp932"), "売上X".encode("cp932"), 1))
        self.assertEqual(self._check(company, resolved, output, worse, company_policy=path)["verdict"], "FAIL")


class CompanyPolicyRecordingTest(unittest.TestCase):
    def test_the_payload_refuses_incomplete_or_out_of_scope_decisions(self):
        from tests.test_yayoi_scoped_workflow import scoped_context

        company = next(iter(trailing.EVIDENCE.company_setting_ids))
        payload = _payload(company, scoped_context())
        self.assertEqual(payload["evidence_ids"], sorted(BOTH))
        self.assertEqual(payload["evidence_runs"], {trailing.EVIDENCE.evidence_id: ["H1", "H2", "I1"],
                                                    trailing.EVIDENCE_PILOT2.evidence_id: ["H3"]})
        for kwargs in ({"ids": []}, {"ids": ["EVID-UNKNOWN"]}, {"tax_accountant": " "}, {"accepted_by": ""},
                       {"reference": ""}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                _payload(company, scoped_context(), **kwargs)
        with self.assertRaises(ValueError):  # the Evidence is this company's only
            _payload("company-other", scoped_context())
        with self.assertRaises(ValueError):  # and only for the 16-row JDL setting
            _payload(company, scoped_context(limit=64))

    def test_the_payload_checks_against_the_real_scope(self):
        from tests.test_yayoi_scoped_workflow import scoped_context

        company = next(iter(trailing.EVIDENCE.company_setting_ids))
        rows = [{"evidence_id": trailing.EVIDENCE.evidence_id}]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "policy.json"
            path.write_text(json.dumps(_payload(company, scoped_context())), encoding="utf-8")
            ok = trailing.check_company_policy(path, company_setting_id=company, context=scoped_context(), rows=rows)
            self.assertEqual(ok["state"], "ACCEPTED")
            moved = trailing.check_company_policy(path, company_setting_id=company, context=scoped_context(limit=64),
                                                  rows=rows)
            self.assertEqual((moved["state"], moved["problems"]), ("INVALID", ["scope"]))
            self.assertEqual(trailing.check_company_policy(None, company_setting_id=company, context=None, rows=rows),
                             {"state": "NOT_RECORDED"})

    def test_the_tool_writes_only_under_data_private_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(SystemExit):
                policy_tool.write_policy({"x": 1}, root / "policy.json")
            private = root / "data" / "private"
            private.mkdir(parents=True)
            policy_tool.write_policy({"x": 1}, private / "policy.json")
            with self.assertRaises(FileExistsError):
                policy_tool.write_policy({"x": 2}, private / "policy.json")

    def test_the_tool_refuses_without_the_explicit_confirmation_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "data" / "private" / "policy.json"
            completed = subprocess.run(
                [sys.executable, "-m", "accounting_converter.tools.jdl_description_trailing_space_company_policy",
                 "--company-store", directory, "--company-id", "company-x", "--evidence-id", BOTH[0],
                 "--accepted-by", "a", "--tax-accountant", "b", "--reference", "c", "--accepted-on", "2026-12-05",
                 "--out", str(out)],
                capture_output=True, text=True, env={"PYTHONPATH": "src", "PATH": ""}, cwd=Path(__file__).parents[1])
            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("--i-accept-trailing-space-loss", completed.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
