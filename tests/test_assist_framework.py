"""AI assist framework: OFF by default, names-only boundary, AI never confirms, conversion never imports it."""
from __future__ import annotations

import dataclasses
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from accounting_converter.application import assist
from accounting_converter.application.assist import boundary, settings as settings_mod
from accounting_converter.application.assist.audit import AuditError, ConfirmationRecord, SuggestionAuditLog
from accounting_converter.application.assist.providers import ProviderCandidate, ProviderRegistry
from accounting_converter.application.assist.service import SuggestionAssistant
from accounting_converter.application.assist.settings import AssistSettings, AssistSettingsStore
from accounting_converter.application.mapping_candidates import TargetAccount, rank_candidates

SRC = Path(__file__).resolve().parents[1] / "src" / "accounting_converter"

TARGETS = (
    TargetAccount("6121", "売上高", "売上", "CREDIT"),
    TargetAccount("8681", "支払手数料", "手数料", "DEBIT"),
    TargetAccount("1311", "普通預金", "普通", "DEBIT"),
    TargetAccount("8491", "消耗品費", "消耗品", "DEBIT"),
    TargetAccount("8331", "接待交際費", "交際費", "DEBIT"),
    TargetAccount("8411", "荷造運賃", "荷造運賃", "DEBIT"),
)


class FakeCloudProvider:
    provider_id = "fake-cloud"
    display_name = "テスト用AI"
    sends_data_off_device = True

    def __init__(self, answer=(), error=None):
        self.answer, self.error, self.seen = tuple(answer), error, []

    def suggest(self, request):
        self.seen.append(request)
        if self.error:
            raise self.error
        return self.answer


def assistant_with(provider, company="company-a", **overrides):
    registry = ProviderRegistry()
    registry.register(provider)
    base = AssistSettings(external_provider_enabled=True, provider_id=provider.provider_id).with_consent(company, "税理士 山田")
    return SuggestionAssistant(dataclasses.replace(base, **overrides), registry)


class DefaultIsOffTest(unittest.TestCase):
    def test_default_plug_in_point_equals_existing_ranking(self):
        for name in ("売上高", "売上金", "手数料収入", "事務消耗品費", "交際費", "発送費", "全く別", "費"):
            for usage in ((), ("JDL_SALES_10_EXTERNAL",), ("JDL_PURCHASE_10_INTERNAL",)):
                self.assertEqual(
                    assist.account_candidates(name, TARGETS, tax_usage=usage, approved_code=None),
                    rank_candidates(name, TARGETS, tax_usage=usage),
                )
        self.assertEqual(assist.account_candidates("売上高", TARGETS, approved_code="8681"),
                         rank_candidates("売上高", TARGETS, approved_code="8681"))

    def test_registered_provider_is_not_called_without_all_three_switches(self):
        provider = FakeCloudProvider([ProviderCandidate("8681", "x")])
        registry = ProviderRegistry()
        registry.register(provider)
        consented = AssistSettings().with_consent("company-a", "山田")
        for cfg, company in (
            (AssistSettings(), "company-a"),                                                   # all off
            (dataclasses.replace(consented, provider_id="fake-cloud"), "company-a"),          # not enabled
            (dataclasses.replace(consented, external_provider_enabled=True), "company-a"),   # no provider
            (AssistSettings(True, "fake-cloud"), "company-a"),                                # no consent
            (AssistSettings(True, "fake-cloud", consented.consents), "company-b"),           # other company
        ):
            outcome = SuggestionAssistant(cfg, registry).suggest(
                boundary.SuggestionRequest(boundary.SuggestionKind.ACCOUNT, "売上高", ()), company_id=company)
            self.assertFalse(outcome.data_left_device)
        self.assertEqual(provider.seen, [])

    def test_kill_switch_wins(self):
        provider = FakeCloudProvider()
        with mock.patch.dict(os.environ, {settings_mod.KILL_SWITCH_ENV: "1"}):
            assistant_with(provider).account_candidates("売上高", TARGETS, company_id="company-a")
        self.assertEqual(provider.seen, [])

    def test_settings_file_missing_or_broken_is_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "assist_settings.json"
            store = AssistSettingsStore(path)
            self.assertEqual(store.load(), settings_mod.OFF)
            for broken in ("{", "[]", json.dumps({"schema": "other", "external_provider_enabled": True}),
                           json.dumps({"schema": settings_mod.SETTINGS_SCHEMA, "external_provider_enabled": "yes"}),
                           json.dumps({"schema": settings_mod.SETTINGS_SCHEMA, "external_provider_enabled": True,
                                       "consents": [{"company_id": "a"}]})):
                path.write_text(broken, encoding="utf-8")
                self.assertEqual(store.load(), settings_mod.OFF, broken)
            saved = AssistSettings(True, "fake-cloud").with_consent("company-a", "山田")
            store.save(saved)
            self.assertEqual(store.load(), saved)
            self.assertFalse(store.load().without_consent("company-a").external_allowed_for("company-a"))


class BoundaryTest(unittest.TestCase):
    def test_request_shape_is_names_only(self):
        # Adding a field here must be a deliberate, reviewed change of the boundary.
        self.assertEqual({f.name for f in dataclasses.fields(boundary.SuggestionRequest)},
                         {"kind", "source_name", "targets", "parent_name", "usage_hints"})
        self.assertEqual({f.name for f in dataclasses.fields(boundary.TargetOption)},
                         {"code", "name", "abbreviation", "normal_balance"})
        payload = boundary.outbound_payload(boundary.SuggestionRequest(
            boundary.SuggestionKind.ACCOUNT, "売上高", (boundary.TargetOption("6121", "売上高", "売上", "CREDIT"),),
            usage_hints=frozenset({boundary.USAGE_SALES})))
        self.assertEqual(set(payload), boundary.ALLOWED_PAYLOAD_KEYS)
        self.assertNotIn("CREDIT", json.dumps(payload))  # normal balance stays local

    def test_values_that_are_not_names_are_refused(self):
        for value in ("12,345", "¥1,000", "2026/12/05", "03-1234-5678", "a@example.com",
                      "https://example.com", "請求書番号123456", "x" * 61, "売上\n高"):
            with self.subTest(value=value), self.assertRaises(boundary.BoundaryViolation):
                boundary.outbound_payload(boundary.SuggestionRequest(boundary.SuggestionKind.ACCOUNT, value, ()))
        for value in ("売上高", "仮払消費税等", "減価償却費（建物）", "車両費2"):
            self.assertIsNone(boundary.name_problem(value), value)

    def test_extra_payload_key_is_refused(self):
        payload = boundary.outbound_payload(boundary.SuggestionRequest(boundary.SuggestionKind.ACCOUNT, "売上高", ()))
        payload["amount"] = "1000"
        with self.assertRaises(boundary.BoundaryViolation):
            boundary.check_outbound(payload)


class ExternalProviderTest(unittest.TestCase):
    def test_provider_sees_only_payload_and_ai_is_listed_last(self):
        provider = FakeCloudProvider([
            ProviderCandidate("8331", "会議の飲食は交際費の可能性", 0.7),
            ProviderCandidate("9999", "存在しない科目"),
            ProviderCandidate("6121", "売上"),
        ])
        outcome = assistant_with(provider).suggest(
            boundary.SuggestionRequest(boundary.SuggestionKind.ACCOUNT, "会議飲食費",
                                       tuple(boundary.TargetOption(t.code, t.name, t.abbreviation, t.normal_balance)
                                             for t in TARGETS)),
            company_id="company-a")
        seen = provider.seen[0]
        self.assertTrue(all(t.normal_balance == "" for t in seen.targets))
        self.assertTrue(outcome.data_left_device)
        ai = [c.code for c in outcome.candidates if c.kind == "AI"]
        self.assertEqual(ai, ["8331", "6121"])  # in the provider's order, after every local candidate
        self.assertEqual([c.kind for c in outcome.candidates[-2:]], ["AI", "AI"])
        self.assertNotIn("9999", [c.code for c in outcome.candidates])
        self.assertIn("1件", outcome.notice)
        self.assertIn("送信", outcome.summary)

    def test_ai_agreeing_with_local_is_annotated_not_duplicated(self):
        provider = FakeCloudProvider([ProviderCandidate("6121", "同じ")])
        result = assistant_with(provider).account_candidates("売上高", TARGETS, company_id="company-a")
        self.assertEqual([c.code for c in result].count("6121"), 1)
        self.assertEqual(result[0].kind, "EXACT")
        self.assertIn("AIも同じ候補", result[0].basis)

    def test_failure_falls_back_to_local(self):
        provider = FakeCloudProvider(error=TimeoutError("slow"))
        outcome = assistant_with(provider).suggest(
            boundary.SuggestionRequest(boundary.SuggestionKind.ACCOUNT, "売上高",
                                       (boundary.TargetOption("6121", "売上高", "売上"),)), company_id="company-a")
        self.assertEqual([c.kind for c in outcome.candidates], ["EXACT"])
        self.assertIn("TimeoutError", outcome.notice)

    def test_boundary_violation_means_nothing_is_sent(self):
        provider = FakeCloudProvider()
        outcome = assistant_with(provider).suggest(
            boundary.SuggestionRequest(boundary.SuggestionKind.ACCOUNT, "2026/12/05 振込 12,000円", ()),
            company_id="company-a")
        self.assertEqual(provider.seen, [])
        self.assertFalse(outcome.data_left_device)
        self.assertIn("送りませんでした", outcome.notice)

    def test_local_provider_cannot_be_replaced(self):
        fake = FakeCloudProvider()
        fake.provider_id = assist.LOCAL_PROVIDER_ID
        with self.assertRaises(ValueError):
            ProviderRegistry().register(fake)
        with self.assertRaises(TypeError):
            ProviderRegistry().register(object())


class AuditTest(unittest.TestCase):
    def record(self, chosen="8331", by="税理士 山田"):
        return ConfirmationRecord("company-a", "ACCOUNT", "会議飲食費", "", (("8491", "SIMILAR"), ("8331", "AI")),
                                  "fake-cloud", True, chosen, by)

    def test_chain_records_who_chose_what_and_detects_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = SuggestionAuditLog(Path(tmp) / "log.jsonl")
            self.assertEqual(log.record(self.record())["chosen_from"], "AI")
            self.assertEqual(log.record(self.record("8491"))["chosen_from"], "LOCAL")
            self.assertEqual(log.record(self.record("1311"))["chosen_from"], "MANUAL")
            self.assertEqual(log.verify(), [])
            lines = log.path.read_text(encoding="utf-8").splitlines()
            log.path.write_text("\n".join([lines[0].replace("8331", "8681")] + lines[1:]) + "\n", encoding="utf-8")
            self.assertTrue(log.verify())
            with self.assertRaises(AuditError):
                log.record(self.record())

    def test_confirmer_is_required(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(AuditError):
            SuggestionAuditLog(Path(tmp) / "log.jsonl").record(self.record(by="  "))


class ConversionNeverUsesAssistTest(unittest.TestCase):
    ALLOWED = {"application/company_mapping_update.py"}

    def test_only_the_settings_screen_path_imports_assist(self):
        pattern = re.compile(r"^\s*(?:from|import)\s+[\w.]*\bassist\b|^\s*from\s+[\w.]+\s+import\s+[^\n]*\bassist\b", re.M)
        offenders = []
        for path in SRC.rglob("*.py"):
            rel = path.relative_to(SRC).as_posix()
            if rel.startswith("application/assist/") or rel in self.ALLOWED:
                continue
            if pattern.search(path.read_text(encoding="utf-8")):
                offenders.append(rel)
        self.assertEqual(offenders, [])

    def test_no_network_library_in_assist(self):
        for path in (SRC / "application" / "assist").glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for banned in ("urllib", "http.client", "requests", "socket", "anthropic", "openai", "API_KEY"):
                self.assertNotIn(banned, text, f"{path.name}: {banned}")


class CandidateQualityTest(unittest.TestCase):
    def kinds(self, name, **kw):
        return [(c.code, c.kind) for c in rank_candidates(name, TARGETS, **kw)]

    def test_one_character_name_is_not_a_contains_match(self):
        self.assertNotIn("CONTAINS", [k for _, k in self.kinds("費")])

    def test_new_general_synonyms(self):
        self.assertEqual(self.kinds("交際費")[0], ("8331", "EXACT"))  # abbreviation
        self.assertEqual(self.kinds("発送費")[0], ("8411", "ALIAS"))

    def test_export_sales_usage_warns_against_debit_account(self):
        fee = next(c for c in rank_candidates("手数料収入", TARGETS, tax_usage=("JDL_EXPORT_SALES",)) if c.code == "8681")
        self.assertIn("逆", fee.warning)


if __name__ == "__main__":
    unittest.main()
