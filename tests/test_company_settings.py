from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from accounting_converter.application.company_settings import CompanySettingStatus
from accounting_converter.domain.conversion_profile import ConversionProfile
from accounting_converter.adapters.output.jdl import (
    JdlContextConfirmationState,
    JdlContextProvenance,
)
from accounting_converter.domain.mapping import MappingStatus, MappingValue
from accounting_converter.infrastructure.application_preferences import (
    ApplicationPreferences,
    ApplicationPreferencesStore,
)
from accounting_converter.ui.controllers import AccountingConverterController
from accounting_converter.ui.view_models import RecognizedFormat
from accounting_converter.infrastructure.company_setting_store import (
    CompanySettingStore,
    CorruptCompanySettingError,
    DuplicateCompanySettingError,
)
from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
from accounting_converter.profiles.known_formats import (
    jdl_ibex_cashbook_migration_input_schema_definition,
    jdl_ibex_cashbook_official_journal_import_schema_definition,
    moneyforward_cloud_journal_export_observed_schema,
    yayoi_ae19_direct_export_observed_schema,
)


class CompanySettingStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.profile_store = ConversionProfileStore(self.root / "profiles")
        self.company_store = CompanySettingStore(self.root / "companies", self.profile_store)
        self.context_source = self.root / "source-context.json"
        self._write_context(self.context_source)
        self.profile_store.create(self._profile())

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_create_load_list_and_atomic_layout(self) -> None:
        setting = self._create()
        loaded = self.company_store.get(setting.company_setting_id)
        self.assertEqual(loaded, setting)
        self.assertEqual(self.company_store.list(), (setting,))
        directory = self.root / "companies" / setting.company_setting_id
        self.assertTrue((directory / "company.json").exists())
        self.assertTrue((directory / "jdl-context.json").exists())
        self.assertFalse(any(path.name.endswith(".tmp") for path in directory.iterdir()))

    def test_duplicate_id_is_blocked_without_replacing_files(self) -> None:
        setting = self._create()
        path = self.root / "companies" / setting.company_setting_id / "company.json"
        before = path.read_bytes()
        with self.assertRaises(DuplicateCompanySettingError):
            self._create()
        self.assertEqual(path.read_bytes(), before)

    def test_rename_changes_only_display_metadata(self) -> None:
        original = self._create()
        renamed = self.company_store.rename(original.company_setting_id, "新しい表示名")
        self.assertEqual(renamed.display_name, "新しい表示名")
        self.assertEqual(renamed.profile_fingerprint, original.profile_fingerprint)
        self.assertEqual(renamed.context_fingerprint, original.context_fingerprint)
        self.assertEqual(renamed.created_at, original.created_at)

    def test_delete_removes_only_company_copy(self) -> None:
        setting = self._create()
        original_context = self.context_source.read_bytes()
        self.company_store.delete(setting.company_setting_id)
        self.assertFalse((self.root / "companies" / setting.company_setting_id).exists())
        self.assertEqual(self.context_source.read_bytes(), original_context)
        self.assertIsNotNone(self.profile_store.get("profile-1"))

    def test_corrupt_json_is_explicit(self) -> None:
        setting = self._create()
        path = self.root / "companies" / setting.company_setting_id / "company.json"
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(CorruptCompanySettingError):
            self.company_store.get(setting.company_setting_id)

    def test_valid_profile_and_context_resolve(self) -> None:
        setting = self._create()
        resolved = self.company_store.resolve(setting.company_setting_id)
        self.assertTrue(resolved.available)
        self.assertIsNotNone(resolved.profile)
        self.assertIsNotNone(resolved.context)

    def test_replace_profile_allows_unresolved_tax_while_confirmed_mapping_matches(self) -> None:
        setting = self._create()
        old = self.profile_store.get(setting.conversion_profile_id)
        partial = replace(
            old,
            profile_id="profile-partial-review",
            tax_mappings={
                "unresolved-tax": MappingValue(
                    "unresolved-tax", None, MappingStatus.UNRESOLVED
                )
            },
        )
        self.profile_store.create(partial)

        updated = self.company_store.replace_profile(
            setting.company_setting_id, partial.profile_id
        )

        self.assertEqual(updated.conversion_profile_id, partial.profile_id)
        resolved = self.company_store.resolve(setting.company_setting_id)
        self.assertTrue(resolved.available)
        self.assertIs(
            resolved.context.confirmation_state,
            JdlContextConfirmationState.CONFIRMED,
        )
        self.assertIs(
            resolved.context.provenance,
            JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
        )

    def test_missing_profile_or_context_is_stale(self) -> None:
        setting = self._create()
        self.profile_store.delete(setting.conversion_profile_id)
        self.assertEqual(self.company_store.resolve(setting.company_setting_id).status, CompanySettingStatus.STALE)

        self.profile_store.create(self._profile())
        self.company_store.context_path(setting).unlink()
        self.assertEqual(self.company_store.resolve(setting.company_setting_id).status, CompanySettingStatus.STALE)

    def test_changed_profile_or_context_fingerprint_is_stale(self) -> None:
        setting = self._create()
        profile = self.profile_store.get(setting.conversion_profile_id)
        self.profile_store.update(replace(profile, notes="changed", updated_at=datetime.now(timezone.utc)))
        resolved = self.company_store.resolve(setting.company_setting_id)
        self.assertEqual(resolved.status, CompanySettingStatus.STALE)
        self.assertIn("PROFILE_CHANGED", resolved.reason_codes)

        self.profile_store.update(profile)
        context_path = self.company_store.context_path(setting)
        context_path.write_bytes(context_path.read_bytes() + b"\n")
        resolved = self.company_store.resolve(setting.company_setting_id)
        self.assertEqual(resolved.status, CompanySettingStatus.STALE)
        self.assertIn("CONTEXT_CHANGED", resolved.reason_codes)

    def test_expected_format_identity_mismatch_is_incompatible(self) -> None:
        setting = self._create()
        path = self.root / "companies" / setting.company_setting_id / "company.json"
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["expected_source_format_key"] = "different"
        path.write_text(json.dumps(payload), encoding="utf-8")
        self.assertEqual(self.company_store.resolve(setting.company_setting_id).status, CompanySettingStatus.INCOMPATIBLE)

    def test_context_master_mismatch_blocks_creation(self) -> None:
        profile = self.profile_store.get("profile-1")
        changed_mapping = MappingValue(
            "現金", "現金", MappingStatus.USER_CONFIRMED,
            metadata={"target_code": "9999", "target_formal_name": "現金"},
        )
        self.profile_store.update(replace(profile, account_mappings={"現金": changed_mapping}))
        with self.assertRaisesRegex(ValueError, "incompatible"):
            self._create()

    def test_application_service_rejects_wrong_exact_source(self) -> None:
        from accounting_converter.application.company_settings import CompanySettingService

        setting = self._create()
        result = CompanySettingService(self.company_store).resolve_for_source(
            setting.company_setting_id,
            moneyforward_cloud_journal_export_observed_schema().identity.stable_key,
        )
        self.assertEqual(result.status, CompanySettingStatus.INCOMPATIBLE)
        self.assertIn("SOURCE_FORMAT_MISMATCH", result.reason_codes)

    def test_controller_auto_selects_single_exact_setting(self) -> None:
        setting = self._create()
        preferences = ApplicationPreferencesStore(self.root / "preferences.json")
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=preferences,
        )
        controller.load_profiles()
        controller.load_company_settings()
        state = controller.select_file(Path("tests/fixtures/yayoi/ae19_observed_single_synthetic.txt"))
        self.assertEqual(state.selected_company_setting_id, setting.company_setting_id)
        self.assertEqual(state.selected_profile_id, setting.conversion_profile_id)
        self.assertIsNotNone(state.selected_context_file)

    def test_multiple_settings_do_not_auto_select_without_preference(self) -> None:
        self._create()
        self.company_store.create(
            company_setting_id="company-2", display_name="別の架空設定",
            conversion_profile_id="profile-1", context_source=self.context_source,
        )
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )
        controller.load_profiles()
        controller.load_company_settings()
        state = controller.select_file(Path("tests/fixtures/yayoi/ae19_observed_single_synthetic.txt"))
        self.assertIsNone(state.selected_company_setting_id)

    def test_recognizing_file_preserves_explicit_company_id_over_preference(self) -> None:
        first = self._create()
        second = self.company_store.create(
            company_setting_id="company-2",
            display_name="架空会社設定",
            conversion_profile_id="profile-1",
            context_source=self.context_source,
        )
        preferences = ApplicationPreferencesStore(self.root / "preferences.json")
        preferences.save(ApplicationPreferences(first.company_setting_id))
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=preferences,
        )
        controller.load_profiles()
        controller.load_company_settings()
        controller.select_company_setting(second.company_setting_id)
        # Simulate an older persisted preference. Explicit UI selection must be
        # authoritative for the current session even when this file is stale.
        preferences.save(ApplicationPreferences(first.company_setting_id))

        state = controller.select_file(
            Path("tests/fixtures/yayoi/ae19_observed_single_synthetic.txt")
        )

        self.assertEqual(state.selected_company_setting_id, second.company_setting_id)
        self.assertEqual(state.selected_profile_id, second.conversion_profile_id)

    def test_company_repopulation_restores_selection_by_id(self) -> None:
        self._create()
        second = self.company_store.create(
            company_setting_id="company-2",
            display_name="架空会社設定",
            conversion_profile_id="profile-1",
            context_source=self.context_source,
        )
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )
        controller.load_profiles()
        controller.load_company_settings()
        controller.select_company_setting(second.company_setting_id)
        controller.select_file(
            Path("tests/fixtures/yayoi/ae19_observed_single_synthetic.txt")
        )

        state = controller.load_company_settings()

        self.assertEqual(state.selected_company_setting_id, second.company_setting_id)

    def test_removed_selected_company_does_not_fall_back_to_another_company(self) -> None:
        self._create()
        second = self.company_store.create(
            company_setting_id="company-2",
            display_name="別の架空設定",
            conversion_profile_id="profile-1",
            context_source=self.context_source,
        )
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )
        controller.load_profiles()
        controller.load_company_settings()
        controller.select_company_setting(second.company_setting_id)
        controller.select_file(
            Path("tests/fixtures/yayoi/ae19_observed_single_synthetic.txt")
        )
        self.company_store.delete(second.company_setting_id)

        state = controller.load_company_settings()

        self.assertIsNone(state.selected_company_setting_id)

    def test_controller_blocks_stale_setting(self) -> None:
        setting = self._create()
        profile = self.profile_store.get(setting.conversion_profile_id)
        self.profile_store.update(replace(profile, notes="changed", updated_at=datetime.now(timezone.utc)))
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=ApplicationPreferencesStore(self.root / "preferences.json"),
        )
        controller.load_profiles()
        controller.load_company_settings()
        state = controller.select_company_setting(setting.company_setting_id)
        self.assertFalse(state.conversion_available)
        self.assertIsNone(state.selected_profile_id)
        self.assertIn("会社設定を確認", state.user_message)

    def test_controller_creates_and_reopens_jdl_to_jdl_company_identity(self) -> None:
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=ApplicationPreferencesStore(
                self.root / "preferences.json"
            ),
        )
        controller.load_profiles()
        profile = controller.create_jdl_migration_company_draft_profile(
            "架空JDL移行会社"
        )
        self.assertEqual(
            profile.source_format_identity.stable_key,
            jdl_ibex_cashbook_migration_input_schema_definition().identity.stable_key,
        )
        self.assertEqual(
            profile.target_format_identity.stable_key,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity.stable_key,
        )
        self.assertEqual(
            [item.profile_id for item in controller.profiles_for_source("JDL")],
            [profile.profile_id],
        )

        state = controller.add_company_setting(
            display_name="架空JDL移行会社",
            source_label="JDL",
            conversion_profile_id=profile.profile_id,
            context_source=self.context_source,
        )
        setting = self.company_store.get(state.selected_company_setting_id)
        reopened = self.profile_store.get(setting.conversion_profile_id)
        self.assertEqual(
            setting.expected_source_format_key,
            jdl_ibex_cashbook_migration_input_schema_definition().identity.stable_key,
        )
        self.assertEqual(
            setting.expected_target_format_key,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity.stable_key,
        )
        self.assertEqual(reopened.source_format_identity, profile.source_format_identity)
        self.assertEqual(reopened.target_format_identity, profile.target_format_identity)
        self.assertFalse(state.conversion_available)

        source = Path("tests/fixtures/jdl/padded_diagnostic.csv")
        recognized = controller.select_file(source)
        self.assertIs(recognized.file_recognition.format, RecognizedFormat.JDL)
        self.assertEqual(recognized.file_recognition.journal_count, 1)
        inspected = controller.inspect_selected_jdl_migration()
        self.assertIn(
            inspected.preflight_status,
            {"REQUIRES_CONFIRMATION", "BLOCKED", "ADAPTER_UNAVAILABLE"},
        )
        if inspected.preflight_status == "REQUIRES_CONFIRMATION":
            self.assertIn("JDL移行内容を確認", inspected.user_message)
            self.assertNotIn("0件の", inspected.user_message)
        self.assertFalse(inspected.conversion_available)

        prepared = controller.prepare_conversion()
        self.assertNotEqual(prepared.preflight_status, "FORMAT_MISMATCH")
        self.assertNotIn("形式が一致しません", prepared.user_message)
        self.assertIn(
            prepared.preflight_status,
            {"REQUIRES_CONFIRMATION", "BLOCKED", "ADAPTER_UNAVAILABLE"},
        )
        self.assertFalse(prepared.conversion_available)

        malformed = controller.select_file(
            Path("tests/fixtures/jdl/malformed_columns.csv")
        )
        self.assertIs(malformed.file_recognition.format, RecognizedFormat.UNKNOWN)

    def test_jdl_input_is_not_dispatched_for_moneyforward_company(self) -> None:
        setting = self._create()
        controller = AccountingConverterController(
            profile_store=self.profile_store,
            company_store=self.company_store,
            preferences_store=ApplicationPreferencesStore(
                self.root / "preferences.json"
            ),
        )
        controller.load_profiles()
        controller.load_company_settings()
        controller.select_company_setting(setting.company_setting_id)
        state = controller.select_file(Path("tests/fixtures/jdl/valid_simple.csv"))
        self.assertIs(state.file_recognition.format, RecognizedFormat.UNKNOWN)

    def _create(self):
        return self.company_store.create(
            company_setting_id="company-1",
            display_name="架空会社設定",
            conversion_profile_id="profile-1",
            context_source=self.context_source,
        )

    @staticmethod
    def _profile() -> ConversionProfile:
        now = datetime(2026, 10, 8, tzinfo=timezone.utc)
        return ConversionProfile(
            profile_id="profile-1",
            profile_name="架空対応設定",
            source_format_identity=yayoi_ae19_direct_export_observed_schema().identity,
            target_format_identity=jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
            account_mappings={
                "現金": MappingValue(
                    "現金", "現金", MappingStatus.USER_CONFIRMED,
                    metadata={"target_code": "1001", "target_formal_name": "現金"},
                )
            },
            created_at=now,
            updated_at=now,
        )

    @staticmethod
    def _write_context(path: Path) -> None:
        payload = {
            "schema_version": "1", "product": "JDL IBEX 出納帳", "version": "35.5",
            "account_master": [{"mapping_value": "現金", "target_master_code": "1001", "target_name": "現金", "target_formal_name": "現金"}],
            "subaccounts": [], "departments": [], "tax_processing_mode": "EXEMPT",
            "department_processing_enabled": False, "standard_taxation_confirmed": False,
            "individual_credit_method_confirmed": False, "confirmation_state": "CONFIRMED",
            "provenance": "USER_CONFIRMED_RUNTIME_SNAPSHOT", "no_fuzzy_matching": True,
            "no_automatic_replacement": True,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class ApplicationPreferencesStoreTests(unittest.TestCase):
    def test_save_load_deleted_id_and_corrupt_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preferences.json"
            store = ApplicationPreferencesStore(path)
            store.save(ApplicationPreferences("company-1"))
            self.assertEqual(store.load({"company-1"}).last_company_setting_id, "company-1")
            self.assertIsNone(store.load(set()).last_company_setting_id)
            path.write_text("broken", encoding="utf-8")
            self.assertEqual(store.load(), ApplicationPreferences())


if __name__ == "__main__":
    unittest.main()


class ContextOnlyClientRegistrationTest(unittest.TestCase):
    """freee・弥生会計 Next の顧問先: JDL の科目一覧と税の設定だけを登録する（2026-12-11）."""

    def setUp(self) -> None:
        base = CompanySettingStoreTests()
        base.setUp()
        self.addCleanup(base.tearDown)
        self.base = base
        self.controller = AccountingConverterController(
            profile_store=base.profile_store,
            company_store=base.company_store,
            preferences_store=ApplicationPreferencesStore(base.root / "preferences.json"),
        )
        self.controller.load_profiles()

    def _register(self, label: str):
        profile = self.controller.create_context_only_company_draft_profile("架空商事", label)
        state = self.controller.add_company_setting(
            display_name="架空商事",
            source_label=label,
            conversion_profile_id=profile.profile_id,
            context_source=self.base.context_source,
        )
        return profile, state

    def test_freee_and_yayoi_next_register_without_any_mapping(self) -> None:
        from accounting_converter.ui import settings_view as sv

        for label, kind in (("freee", sv.FREEE), ("弥生会計 Next", sv.YAYOI_NEXT)):
            with self.subTest(label=label):
                profile, state = self._register(label)
                company_id = state.selected_company_setting_id
                self.assertIsNotNone(company_id)
                self.assertEqual(profile.account_mappings, {})
                self.assertEqual(profile.tax_mappings, {})
                self.assertEqual(profile.subaccount_context_mappings, {})
                option = next(item for item in state.companies if item.company_setting_id == company_id)
                self.assertEqual(option.source_label, label)
                facts = self.controller.company_settings_facts(company_id)
                self.assertEqual(facts.source_kind, kind)
                self.assertIn(label, sv.SOURCE_NAMES[kind])
                self.assertIsNotNone(self.controller.company_tax_context(company_id))

    def test_source_labels_do_not_collide_with_existing_sources(self) -> None:
        freee, _ = self._register("freee")
        nxt, _ = self._register("弥生会計 Next")
        keys = {
            freee.source_format_identity.stable_key,
            nxt.source_format_identity.stable_key,
            moneyforward_cloud_journal_export_observed_schema().identity.stable_key,
            jdl_ibex_cashbook_migration_input_schema_definition().identity.stable_key,
            yayoi_ae19_direct_export_observed_schema().identity.stable_key,
        }
        self.assertEqual(len(keys), 5)
        self.assertEqual(
            [item.profile_id for item in self.controller.profiles_for_source("freee")], [freee.profile_id])

    def test_mismatched_label_is_refused(self) -> None:
        profile = self.controller.create_context_only_company_draft_profile("架空商事", "freee")
        state = self.controller.add_company_setting(
            display_name="架空商事",
            source_label="Money Forward",
            conversion_profile_id=profile.profile_id,
            context_source=self.base.context_source,
        )
        self.assertIsNone(state.selected_company_setting_id)

    def test_money_forward_file_does_not_convert_on_freee_client(self) -> None:
        _, state = self._register("freee")
        state = self.controller.select_file(Path("tests/fixtures/moneyforward/mf_six_tax_cases.csv"))
        self.assertFalse(state.conversion_available)


class RegistrationIdentityIsNotARouteTest(unittest.TestCase):
    """登録専用の名札は「確かめた経路」ではない: 経路表・30秒チェック・読み方の一覧のどれにも出てこない（全体レビュー 2026-12-11）."""

    def test_route_table_and_readiness_never_read_the_registration_identities(self) -> None:
        from accounting_converter.application import client_readiness
        from accounting_converter.profiles import known_formats as kf
        from accounting_converter.tools import jdl_company_route_table

        keys = {
            kf.freee_client_registration_source_identity().stable_key,
            kf.yayoi_next_client_registration_source_identity().stable_key,
        }
        for module in (jdl_company_route_table, client_readiness):
            text = Path(module.__file__).read_text(encoding="utf-8")
            self.assertNotIn("client_registration_source_identity", text, module.__name__)
            for key in keys:
                self.assertNotIn(key, text, module.__name__)
        registered = {schema.identity.stable_key for schema in kf.default_format_schemas()}
        self.assertFalse(keys & registered)
