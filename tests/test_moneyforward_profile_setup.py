from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import csv
import io
import json
from dataclasses import replace
import tempfile
import unittest
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import (
    MONEYFORWARD_OBSERVED_HEADER,
    MoneyForwardInputAdapter,
)
from accounting_converter.application.moneyforward_profile_setup import (
    EVIDENCE_ID_MF_JDL_PURCHASE_10_ROUNDTRIP,
    MoneyForwardProfileSetupError,
    MoneyForwardProfileSetupService,
    profile_pending_setup_field_types,
)
from accounting_converter.application.profile_preflight import (
    ConversionPreflightService,
    ProfilePreflightStatus,
)
from accounting_converter.application.mapping_review import (
    MappingRequirementExtractor,
    mapping_requirements_to_observed_preflight,
)
from accounting_converter.domain.mapping import MappingStatus, MappingValue
from accounting_converter.domain.profile import FormatProfile
from accounting_converter.infrastructure.company_setting_store import CompanySettingStore
from accounting_converter.infrastructure.company_setting_store import CompanySettingStoreError
from accounting_converter.infrastructure.application_preferences import (
    ApplicationPreferencesStore,
)
from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
from accounting_converter.ui.controllers import AccountingConverterController
from accounting_converter.profiles.known_formats import (
    jdl_ibex_cashbook_official_journal_import_schema_definition,
    moneyforward_cloud_journal_export_observed_schema,
)
from accounting_converter.infrastructure.adapter_registry import (
    AdapterAvailabilityStatus,
    production_adapter_registry,
)


class MoneyForwardProfileSetupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.profile_store = ConversionProfileStore(self.root / "profiles")
        self.service = MoneyForwardProfileSetupService(self.profile_store)
        self.source = self.root / "mf.csv"
        self.context = self.root / "jdl.json"
        self._write_source(self.source)
        self._write_context(self.context)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_valid_csv_extracts_accounts_and_exact_match_is_candidate_only(self) -> None:
        before = self.source.read_bytes()
        analysis = self.service.analyze(self.source, self.context)
        self.assertTrue(analysis.can_configure_accounts)
        self.assertEqual(len(analysis.account_items), 2)
        self.assertTrue(all(item.exact_candidate for item in analysis.account_items))
        self.assertEqual(self.profile_store.list(), ())
        self.assertEqual(self.source.read_bytes(), before)

    def test_company_draft_profile_requires_only_observed_master(self) -> None:
        draft = self.root / "jdl-account-draft.json"
        from accounting_converter.infrastructure.jdl_account_pdf_draft import (
            JdlAccountPdfDraftStore,
        )

        class Extractor:
            def extract_pages(self, _path):
                return (
                    "科 目 一 覧\n1\n"
                    "勘定科目 略名称 使用 課区 税区 入力 固変 比率 説明\n"
                    "  1001  架空科目  借架空 ○\n",
                )

        pdf = self.root / "master.pdf"
        pdf.write_bytes(b"synthetic")
        JdlAccountPdfDraftStore(Extractor()).import_pdf(pdf, draft)

        profile = self.service.create_company_draft_profile("架空会社", draft)

        self.assertEqual(profile.account_mappings, {})
        self.assertEqual(profile.subaccount_context_mappings, {})
        self.assertEqual(profile.tax_mappings, {})
        self.assertEqual(self.profile_store.get(profile.profile_id), profile)

    def test_invalid_non_moneyforward_csv_is_blocked(self) -> None:
        self.source.write_bytes(b"not,moneyforward\n")
        with self.assertRaisesRegex(MoneyForwardProfileSetupError, "確認できません"):
            self.service.analyze(self.source, self.context)

    def test_invalid_jdl_context_is_blocked(self) -> None:
        self.context.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.service.analyze(self.source, self.context)

    def test_tax_allows_account_setup_but_remains_unresolved(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")
        analysis = self.service.analyze(self.source, self.context)
        self.assertTrue(analysis.can_configure_accounts)
        self.assertTrue(analysis.requires_additional_setup)
        self.assertEqual(analysis.unsupported_field_types, ("税区分",))
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        self.assertTrue(
            all(item.status is MappingStatus.USER_CONFIRMED for item in profile.account_mappings.values())
        )
        self.assertEqual(
            profile.tax_mappings["課税仕入 10%"].status,
            MappingStatus.UNRESOLVED,
        )
        self.assertIsNone(profile.tax_mappings["課税仕入 10%"].target_value)
        self.assertEqual(profile_pending_setup_field_types(profile), ("税区分",))

        entries = MoneyForwardInputAdapter().read(
            self.source,
            FormatProfile(
                software="Money Forward",
                product="Money Forward クラウド会計",
                version="UNKNOWN",
                format_id=moneyforward_cloud_journal_export_observed_schema().identity.stable_key,
                encoding="cp932",
            ),
        )
        requirements = MappingRequirementExtractor().extract(entries, profile)
        preflight = ConversionPreflightService().check(
            profile.source_format_identity,
            profile.target_format_identity,
            mapping_requirements_to_observed_preflight(requirements),
            profile,
        )
        self.assertEqual(preflight.status, ProfilePreflightStatus.REQUIRES_MAPPING)
        self.assertEqual(preflight.unknown_tax_categories, ("課税仕入 10%",))

        company_store = CompanySettingStore(self.root / "companies", self.profile_store)
        setting = company_store.create(
            company_setting_id="company-tax-pending",
            display_name="架空会社",
            conversion_profile_id=profile.profile_id,
            context_source=self.context,
        )
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )
        option = controller._company_option(setting.company_setting_id)
        self.assertEqual(option.status_label, "確認が必要")

    def test_verified_purchase_tax_candidate_requires_exact_taxable_context(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")
        self._write_context(self.context, taxable_included=True)

        analysis = self.service.analyze(self.source, self.context)

        self.assertTrue(analysis.tax_context_compatible)
        self.assertEqual(len(analysis.tax_items), 1)
        self.assertEqual(analysis.tax_items[0].target_display, "仕入 / 10%")
        self.assertEqual(
            analysis.tax_items[0].evidence_id,
            EVIDENCE_ID_MF_JDL_PURCHASE_10_ROUNDTRIP,
        )

    def test_purchase_tax_candidate_is_visible_but_blocked_for_context_mismatch(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")

        analysis = self.service.analyze(self.source, self.context)

        self.assertEqual(len(analysis.tax_items), 1)
        self.assertFalse(analysis.tax_items[0].human_confirmable)
        self.assertEqual(
            analysis.tax_items[0].blocker_code,
            "MF-JDL-TAX-CONTEXT-CONFIRMATION-REQUIRED",
        )
        self.assertFalse(analysis.tax_context_compatible)
        self.assertEqual(
            analysis.tax_context_message,
            "現在のJDL設定ではこの税区分を確認できません",
        )

    def test_missing_purchase_tax_requirement_is_reported_without_inference(self) -> None:
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )

        review = self.service.tax_mapping_review(
            profile,
            analysis.context,
        )

        self.assertTrue(review.context_compatible)
        self.assertFalse(review.items)
        self.assertIn("未設定要件がありません", review.user_message)
        self.assertNotIn("課税仕入 10%", profile.tax_mappings)

    def test_resolved_purchase_tax_is_not_offered_for_confirmation_again(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
            explicitly_confirmed_tax={"課税仕入 10%"},
        )

        review = self.service.tax_mapping_review(profile, analysis.context)

        self.assertFalse(review.items)
        self.assertEqual(review.user_message, "税区分はすべて確認済みです。")

    def test_saved_mapping_does_not_hide_missing_exact_tax_evidence(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
            explicitly_confirmed_tax={"課税仕入 10%"},
        )
        review = self.service.tax_mapping_review(
            profile, analysis.context,
            observed_source_values=("課税仕入 10%", "未観測税区分"),
        )
        self.assertEqual(tuple(item.source_value for item in review.blocked_items),
                         ("未観測税区分",))
        self.assertEqual(review.blocked_items[0].action_owner, "SYSTEM_EVIDENCE")
        self.assertEqual(review.blocked_items[0].blocker_code,
                         "MF-JDL-TAX-EVIDENCE-MISSING-EXACT")

        saved_without_exact_evidence = replace(profile, tax_mappings={
            **profile.tax_mappings,
            "未観測税区分": MappingValue(
                "未観測税区分", "未確認target", MappingStatus.USER_CONFIRMED
            ),
        })
        saved_review = self.service.tax_mapping_review(
            saved_without_exact_evidence, analysis.context,
            observed_source_values=("未観測税区分",),
        )
        self.assertEqual(len(saved_review.blocked_items), 1)
        self.assertFalse(saved_review.confirmable_items)

        four = self.service.tax_mapping_review(
            profile, analysis.context,
            observed_source_values=("未観測A", "未観測B", "未観測C", "未観測D"),
        )
        self.assertEqual(len(four.confirmable_items), 0)
        self.assertEqual(len(four.blocked_items), 4)
        self.assertTrue(all(item.action_owner == "SYSTEM_EVIDENCE" for item in four.items))

    def test_tax_is_saved_only_after_explicit_confirmation(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }

        unconfirmed = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        self.assertIs(
            unconfirmed.tax_mappings["課税仕入 10%"].status,
            MappingStatus.UNRESOLVED,
        )

        second_store = ConversionProfileStore(self.root / "profiles-2")
        confirmed_service = MoneyForwardProfileSetupService(second_store)
        confirmed = confirmed_service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
            explicitly_confirmed_tax={"課税仕入 10%"},
        )
        mapping = confirmed.tax_mappings["課税仕入 10%"]
        self.assertIs(mapping.status, MappingStatus.USER_CONFIRMED)
        self.assertEqual(mapping.target_value, "10%")
        self.assertEqual(
            mapping.metadata["jdl_evidence_id"],
            EVIDENCE_ID_MF_JDL_PURCHASE_10_ROUNDTRIP,
        )
        self.assertNotIn("税区分", profile_pending_setup_field_types(confirmed))

    def test_existing_company_tax_confirmation_refreshes_bundle_safely(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        company_store = CompanySettingStore(self.root / "companies", self.profile_store)
        setting = company_store.create(
            company_setting_id="company-tax-confirm",
            display_name="架空会社",
            conversion_profile_id=profile.profile_id,
            context_source=self.context,
        )
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )
        controller.load_profiles()
        controller.load_company_settings()

        review = controller.company_tax_mapping_review(setting.company_setting_id)
        self.assertEqual(len(review.items), 1)
        state = controller.confirm_company_tax_mapping(
            setting.company_setting_id, "課税仕入 10%"
        )

        saved = self.profile_store.get(profile.profile_id)
        self.assertEqual(state.user_message, "税区分の確認を保存しました。")
        self.assertIs(
            saved.tax_mappings["課税仕入 10%"].status,
            MappingStatus.USER_CONFIRMED,
        )
        self.assertTrue(company_store.resolve(setting.company_setting_id).available)

    def test_other_verified_tax_category_is_offered_but_registry_stays_unavailable(self) -> None:
        self._write_source(self.source, debit_tax="課税売上 10%")
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)

        self.assertEqual(len(analysis.tax_items), 1)
        self.assertEqual(analysis.tax_items[0].target_display, "売上 / 10%")
        self.assertIn("課税売上 10%", analysis.unresolved_tax_categories)
        registry = production_adapter_registry()
        source = moneyforward_cloud_journal_export_observed_schema().identity
        target = jdl_ibex_cashbook_official_journal_import_schema_definition().identity
        self.assertEqual(
            registry.get_exact_input(source).status,
            AdapterAvailabilityStatus.UNAVAILABLE,
        )
        self.assertFalse(registry.has_conversion_pair(source, target))

    def test_all_seven_verified_literals_require_explicit_confirmation(self) -> None:
        self._write_context(self.context, taxable_included=True)
        context = self.service.context_loader.load(self.context)
        source_values = (
            "課税仕入 10%",
            "課税売上 10%",
            "課税仕入 (軽)8%",
            "課税売上 (軽)8%",
            "非課税仕入",
            "非課税売上",
            "対象外",
        )

        items = self.service._tax_items(source_values, context)

        self.assertEqual(tuple(item.source_value for item in items), source_values)
        self.assertEqual(
            tuple((item.target_scope, item.target_value) for item in items),
            (("仕　入", "10%"), ("売\u3000上", "10%"), ("仕　入", "軽減8%"),
             ("売\u3000上", "軽減8%"), ("非仕入", ""), ("非売上", ""),
             ("", "")),
        )

    def test_unknown_tax_and_blank_do_not_infer_out_of_scope(self) -> None:
        self._write_context(self.context, taxable_included=True)
        context = self.service.context_loader.load(self.context)

        self.assertEqual(self.service._tax_items(("",), context), ())
        unknown = self.service._tax_items(("未観測税区分",), context)
        self.assertEqual(len(unknown), 1)
        self.assertFalse(unknown[0].human_confirmable)
        self.assertEqual(
            unknown[0].blocker_code,
            "MF-JDL-TAX-EVIDENCE-MISSING-EXACT",
        )
        self.assertIn(
            "確認できない税区分",
            self.service._tax_context_message(("未観測税区分",), context),
        )

    def test_partial_tax_failure_keeps_every_identity_visible(self) -> None:
        self._write_context(self.context, taxable_included=True)
        context = self.service.context_loader.load(self.context)
        source_values = (
            "対象外仕入",
            "課税売上 10%",
            "非課税仕入",
            "非課税売上",
        )

        items = self.service._tax_items(source_values, context)

        self.assertEqual(tuple(item.source_value for item in items), source_values)
        self.assertEqual(len(items), 4)
        self.assertEqual(len(tuple(item for item in items if item.human_confirmable)), 3)
        blocked = tuple(item for item in items if not item.human_confirmable)
        self.assertEqual(tuple(item.source_value for item in blocked), ("対象外仕入",))
        self.assertEqual(
            blocked[0].blocker_code,
            "MF-JDL-TAX-EVIDENCE-MISSING-EXACT",
        )

    def test_all_seven_tax_mappings_are_saved_only_as_user_confirmed(self) -> None:
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        source_values = (
            "課税仕入 10%",
            "課税売上 10%",
            "課税仕入 (軽)8%",
            "課税売上 (軽)8%",
            "非課税仕入",
            "非課税売上",
            "対象外",
        )
        for source_value in source_values:
            profile.tax_mappings[source_value] = MappingValue(
                source_value=source_value,
                target_value=None,
                status=MappingStatus.UNRESOLVED,
            )
        self.profile_store.update(profile)
        context = self.service.context_loader.load(self.context)

        for source_value in source_values:
            self.service.confirm_evidence_backed_tax_mapping(
                profile_id=profile.profile_id,
                context=context,
                source_value=source_value,
            )

        saved = self.profile_store.get(profile.profile_id)
        self.assertTrue(
            all(
                saved.tax_mappings[value].status is MappingStatus.USER_CONFIRMED
                for value in source_values
            )
        )
        self.assertEqual(saved.tax_mappings["対象外"].target_value, "")
        self.assertEqual(saved.tax_mappings["対象外"].metadata["jdl_tax_scope"], "")
        self.assertEqual(
            saved.tax_mappings["非課税仕入"].metadata["jdl_tax_scope"],
            "非仕入",
        )
        self.assertEqual(
            saved.tax_mappings["非課税売上"].metadata["jdl_tax_scope"],
            "非売上",
        )

    def test_empty_target_remains_forbidden_outside_evidence_backed_tax(self) -> None:
        from accounting_converter.application.mapping_review import (
            MappingConfirmationService,
        )
        from accounting_converter.domain.mapping import MappingKey, MappingType

        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        confirmation = MappingConfirmationService(self.profile_store)

        with self.assertRaisesRegex(ValueError, "target_value"):
            confirmation.confirm_mapping(
                profile.profile_id,
                MappingKey(MappingType.ACCOUNT, "架空科目"),
                "",
                allow_empty_tax_target=True,
            )
        with self.assertRaisesRegex(ValueError, "target_value"):
            confirmation.confirm_mapping(
                profile.profile_id,
                MappingKey(MappingType.TAX_CATEGORY, "架空税区分"),
                "",
                allow_empty_tax_target=True,
            )

    def test_unresolved_or_unconfirmed_account_cannot_save(self) -> None:
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        with self.assertRaisesRegex(MoneyForwardProfileSetupError, "明示確認"):
            self.service.save_confirmed_profile(
                company_display_name="架空会社", analysis=analysis,
                selections=selections, explicitly_confirmed=set(),
            )
        self.assertEqual(self.profile_store.list(), ())

    def test_explicit_confirmation_saves_schema_v3_and_company_setting(self) -> None:
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社", analysis=analysis,
            selections=selections, explicitly_confirmed=set(selections),
        )
        self.assertEqual(profile.schema_version, "3")
        self.assertTrue(profile.account_mappings)
        self.assertTrue(
            all(item.status is MappingStatus.USER_CONFIRMED for item in profile.account_mappings.values())
        )
        company_store = CompanySettingStore(self.root / "companies", self.profile_store)
        setting = company_store.create(
            company_setting_id="company-mf", display_name="架空会社",
            conversion_profile_id=profile.profile_id, context_source=self.context,
        )
        self.assertTrue(company_store.resolve(setting.company_setting_id).available)

    def test_profile_setup_context_cannot_be_silently_substituted(self) -> None:
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        replacement = self.root / "different-jdl.json"
        payload = json.loads(self.context.read_text(encoding="utf-8"))
        payload["account_master"].append(
            {
                "mapping_value": "架空追加科目",
                "target_master_code": "1999",
                "target_name": "架空追加科目",
                "target_formal_name": "架空追加科目",
            }
        )
        replacement.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        company_store = CompanySettingStore(self.root / "companies", self.profile_store)

        with self.assertRaisesRegex(CompanySettingStoreError, "different JDL"):
            company_store.create(
                company_setting_id="company-substitution",
                display_name="架空会社",
                conversion_profile_id=profile.profile_id,
                context_source=replacement,
            )

        self.assertFalse((self.root / "companies" / "company-substitution").exists())

    def test_controller_reports_profile_context_mismatch_without_weakening_block(self) -> None:
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="以前の架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        replacement = self.root / "taxable-jdl.json"
        self._write_context(replacement, taxable_included=True)
        company_store = CompanySettingStore(self.root / "companies", self.profile_store)
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )

        state = controller.add_company_setting(
            display_name="新しい架空会社",
            source_label="Money Forward",
            conversion_profile_id=profile.profile_id,
            context_source=replacement,
        )

        self.assertIsNone(state.selected_company_setting_id)
        self.assertIn("組み合わせが一致していません", state.user_message)
        self.assertEqual(state.developer_error, "CompanySettingStoreError")
        self.assertEqual(company_store.list(), ())

    def test_new_profile_and_same_context_save_company_setting(self) -> None:
        self._write_source(self.source, debit_tax="課税仕入 10%")
        self._write_context(self.context, taxable_included=True)
        analysis = self.service.analyze(self.source, self.context)
        selections = {
            item.source_value: item.exact_candidate
            for item in analysis.account_items
            if item.exact_candidate
        }
        profile = self.service.save_confirmed_profile(
            company_display_name="新しい架空会社",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
        )
        company_store = CompanySettingStore(self.root / "companies", self.profile_store)
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )

        state = controller.add_company_setting(
            display_name="新しい架空会社",
            source_label="Money Forward",
            conversion_profile_id=profile.profile_id,
            context_source=self.context,
        )

        self.assertIsNotNone(state.selected_company_setting_id)
        setting = company_store.get(state.selected_company_setting_id)
        self.assertEqual(setting.conversion_profile_id, profile.profile_id)
        self.assertEqual(profile.profile_name, "新しい架空会社 Money Forward → JDL")

    @staticmethod
    def _write_source(path: Path, *, debit_tax: str = "") -> None:
        text = io.StringIO(newline="")
        writer = csv.writer(text, lineterminator="\n", quoting=csv.QUOTE_ALL)
        writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
        writer.writerow((
            "1", "2026/10/20", "現金", "", "", "", debit_tax, "", "700",
            "普通預金", "", "", "", "", "", "700", "架空摘要", "", "",
        ))
        path.write_bytes(text.getvalue().encode("cp932"))

    @staticmethod
    def _write_context(path: Path, *, taxable_included: bool = False) -> None:
        accounts = (("現金", "1001"), ("普通預金", "1002"), ("雑収入", "1003"))
        payload = {
            "schema_version": "1", "product": "JDL IBEX 出納帳", "version": "35.5",
            "account_master": [
                {"mapping_value": name, "target_master_code": code, "target_name": name, "target_formal_name": name}
                for name, code in accounts
            ],
            "subaccounts": [], "departments": [], "tax_processing_mode": (
                "TAXABLE_TAX_INCLUDED" if taxable_included else "EXEMPT"
            ),
            "department_processing_enabled": False,
            "standard_taxation_confirmed": taxable_included,
            "individual_credit_method_confirmed": taxable_included,
            "confirmation_state": "CONFIRMED",
            "provenance": "USER_CONFIRMED_RUNTIME_SNAPSHOT", "no_fuzzy_matching": True,
            "no_automatic_replacement": True,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
