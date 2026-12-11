from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any

from accounting_converter.application.work_saved import FILE_NAME as WORK_LOG_FILE_NAME
from accounting_converter.application.work_saved import WorkLog, merged_count, record_and_message
from accounting_converter.application.first_release_workflow import (
    FirstReleaseConversionWorkflow,
    FirstReleasePreparedConversion,
    conversion_result_message,
)
from accounting_converter.application.company_settings import (
    CompanySettingService,
    CompanySettingStatus,
)
from accounting_converter.application.company_master_refresh import (
    AccountMasterRefreshPlan,
    CompanyMasterRefreshService,
)
from accounting_converter.application.company_mapping_update import (
    CompanyMappingUpdateReview,
    CompanyMappingUpdateService,
)
from accounting_converter.application.company_tax_context_confirmation import (
    CompanyTaxContextConfirmationService,
    JdlTaxContextSelection,
    PendingTaxContextConfirmation,
)
from accounting_converter.application.company_review_state import (
    build_company_review_work_queue,
)
from accounting_converter.adapters.output.jdl.scoped_evidence import verified_row_limits
from accounting_converter.adapters.output.jdl import (
    JdlTaxRounding,
    JdlInputTaxCreditMethod,
    JdlSimplifiedBusinessCategory,
    JdlTaxationMethod,
)
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
from accounting_converter.application.company_trade_partner_policy import (
    CompanyTradePartnerPolicyService,
)
from accounting_converter.application.yayoi_information_policy import (
    YayoiInformationPolicyService,
)
from accounting_converter.application.company_voucher_row_limit import (
    CompanyVoucherRowLimitService,
)
from accounting_converter.application.moneyforward_profile_setup import (
    MoneyForwardProfileSetupAnalysis,
    MoneyForwardProfileSetupService,
    TaxMappingSetupReview,
    profile_pending_setup_field_types,
)
from accounting_converter.application.moneyforward_conversion_workflow import (
    MoneyForwardConversionWorkflow,
)
from accounting_converter.application.jdl_migration_review import (
    JdlMigrationHumanReviewService,
    JdlMigrationReviewError,
)

from accounting_converter.application.profile_preflight import (
    ConversionPreflightService,
    ObservedMappingRequirements,
    ProfilePreflightStatus,
)
from accounting_converter.application.conversion_preparation import (
    ConversionReadinessResult,
    ConversionReadinessStatus,
)
from accounting_converter.diagnostics.jdl_csv import JdlCsvStructuralAnalyzer
from accounting_converter.diagnostics.yayoi_csv import YayoiCsvAnalyzer
from accounting_converter.adapters.input.moneyforward import MoneyForwardInputAdapter
from accounting_converter.adapters.input.jdl import JdlMigrationInputAdapter
from accounting_converter.adapters.input.yayoi import YayoiInputAdapter
from accounting_converter.application.jdl_migration import JdlMigrationPreflight
from accounting_converter.application.jdl_migration_workflow import (
    JdlMigrationFormalWorkflow,
)
from accounting_converter.application.jdl_migration_tax_evidence import (
    verified_tax_keys_for_target_context,
)
from accounting_converter.domain.conversion_profile import (
    ConversionProfile,
    FormatIdentityMatchStatus,
)
from accounting_converter.domain.mapping import MappingStatus
from accounting_converter.domain.profile import FormatProfile
from accounting_converter.infrastructure.conversion_profile_store import (
    ConversionProfileStore,
    ConversionProfileStoreError,
    DuplicateProfileError,
    default_profile_store_dir,
)
from accounting_converter.infrastructure.jdl_target_context_loader import (
    JdlTargetContextLoadError,
    JdlTargetContextLoader,
)
from accounting_converter.infrastructure.jdl_account_pdf_draft import (
    JdlAccountPdfDraftStore,
)
from accounting_converter.infrastructure.local_diagnostic_log import (
    log_local_exception,
    log_local_event,
)
from accounting_converter.infrastructure.company_setting_store import (
    CompanySettingStore,
    CompanySettingStoreError,
    default_company_store_dir,
)
from accounting_converter.infrastructure.application_preferences import (
    ApplicationPreferences,
    ApplicationPreferencesStore,
    default_preferences_path,
)
from accounting_converter.profiles.known_formats import (
    freee_client_registration_source_identity,
    jdl_ibex_cashbook_35_5_observed_schema_definition,
    jdl_ibex_cashbook_migration_input_schema_definition,
    jdl_ibex_cashbook_official_journal_import_schema_definition,
    moneyforward_cloud_journal_export_observed_schema,
    yayoi_ae19_direct_export_observed_schema,
    yayoi_journal_report_generic_identity,
    yayoi_desktop_import_25_documented_schema,
    yayoi_next_client_registration_source_identity,
)

from .view_models import (
    AppState,
    DiagnosticKind,
    DiagnosticStatus,
    DiagnosticSummary,
    ConversionResultPresentation,
    CompanyOption,
    FileRecognition,
    ProfileOption,
    RecognizedFormat,
    TaxContextSaveStatus,
)


PREFLIGHT_MESSAGES = {
    ProfilePreflightStatus.READY: "変換準備ができています。",
    ProfilePreflightStatus.REQUIRES_MAPPING: "確認が必要な対応項目があります。",
    ProfilePreflightStatus.FORMAT_MISMATCH: "選択した変換設定とファイル形式が一致しません。",
    ProfilePreflightStatus.PROFILE_INVALID: "変換設定を確認してください。",
    ProfilePreflightStatus.UNSUPPORTED: "この変換設定のバージョンには対応していません。",
    ProfilePreflightStatus.UNKNOWN: "変換可否をまだ判定できません。",
}

READINESS_MESSAGES = {
    ConversionReadinessStatus.READY: "変換準備ができています。",
    ConversionReadinessStatus.REQUIRES_MAPPING: "確認が必要な対応項目があります。",
    ConversionReadinessStatus.REQUIRES_CONFIRMATION: "実行前に確認が必要です。",
    ConversionReadinessStatus.FORMAT_MISMATCH: "選択した変換設定とファイル形式が一致しません。",
    ConversionReadinessStatus.PROFILE_INVALID: "変換設定を確認してください。",
    ConversionReadinessStatus.ADAPTER_UNAVAILABLE: "現在この形式の正式変換Adapterは未登録です。",
    ConversionReadinessStatus.UNSUPPORTED_TRANSFORMATION: "現在未対応の変換手順があります。",
    ConversionReadinessStatus.LOSSY_CONFIRMATION_REQUIRED: "情報欠落の可能性があるため確認が必要です。",
    ConversionReadinessStatus.VALIDATION_FAILED: "検証で問題が検出されました。",
    ConversionReadinessStatus.UNKNOWN: "変換可否をまだ判定できません。",
}


class AccountingConverterController:
    def __init__(
        self,
        profile_store: ConversionProfileStore | None = None,
        preflight_service: ConversionPreflightService | None = None,
        formal_conversion_adapter_registered: bool = False,
        jdl_analyzer: JdlCsvStructuralAnalyzer | None = None,
        yayoi_analyzer: YayoiCsvAnalyzer | None = None,
        conversion_workflow: FirstReleaseConversionWorkflow | None = None,
        moneyforward_conversion_workflow: MoneyForwardConversionWorkflow | None = None,
        context_loader: JdlTargetContextLoader | None = None,
        company_store: CompanySettingStore | None = None,
        preferences_store: ApplicationPreferencesStore | None = None,
        account_pdf_draft_store: JdlAccountPdfDraftStore | None = None,
    ) -> None:
        self.profile_store = profile_store or ConversionProfileStore(
            default_profile_store_dir()
        )
        # 手作業が減った件数の記録は、会社設定（profiles）と同じアプリのフォルダに置く
        self.work_log = WorkLog(Path(self.profile_store.root_dir).parent / WORK_LOG_FILE_NAME)
        # 顧問先ごとの「今月の記録」（前回の作業の状態だけ。ファイルの判定はしない）
        from accounting_converter.application.month_status import FOLDER_NAME as MONTH_STATUS_FOLDER

        self.month_status_root = Path(self.profile_store.root_dir).parent / MONTH_STATUS_FOLDER
        self.preflight_service = preflight_service or ConversionPreflightService()
        self.formal_conversion_adapter_registered = formal_conversion_adapter_registered
        self.jdl_analyzer = jdl_analyzer or JdlCsvStructuralAnalyzer()
        self.yayoi_analyzer = yayoi_analyzer or YayoiCsvAnalyzer()
        self.conversion_workflow = conversion_workflow or FirstReleaseConversionWorkflow()
        self.moneyforward_conversion_workflow = (
            moneyforward_conversion_workflow or MoneyForwardConversionWorkflow()
        )
        self.jdl_migration_workflow = JdlMigrationFormalWorkflow()
        from accounting_converter.application.yayoi_jdl_workflow import YayoiJdlWorkflow

        self.yayoi_conversion_workflow = YayoiJdlWorkflow()
        self._active_conversion_workflow = self.conversion_workflow
        self.context_loader = context_loader or JdlTargetContextLoader()
        self.company_store = company_store or CompanySettingStore(
            default_company_store_dir(), self.profile_store
        )
        self.company_setting_service = CompanySettingService(self.company_store)
        self.company_master_refresh_service = CompanyMasterRefreshService(
            self.company_store, self.profile_store
        )
        self.company_mapping_update_service = CompanyMappingUpdateService(
            self.company_store, self.profile_store
        )
        self.jdl_migration_review_service = JdlMigrationHumanReviewService(
            self.company_store, self.profile_store
        )
        self.company_tax_context_confirmation_service = (
            CompanyTaxContextConfirmationService(
                self.company_store, self.profile_store
            )
        )
        self.company_trade_partner_policy_service = CompanyTradePartnerPolicyService(
            self.company_store, self.profile_store
        )
        self.yayoi_information_policy_service = YayoiInformationPolicyService(
            self.company_store, self.profile_store
        )
        self.company_voucher_row_limit_service = CompanyVoucherRowLimitService(
            self.company_store, self.profile_store
        )
        self.moneyforward_profile_setup_service = MoneyForwardProfileSetupService(
            self.profile_store
        )
        self.account_pdf_draft_store = (
            account_pdf_draft_store or JdlAccountPdfDraftStore()
        )
        self.preferences_store = preferences_store or ApplicationPreferencesStore(
            default_preferences_path()
        )
        self._target_context = None
        self._prepared: FirstReleasePreparedConversion | None = None
        self.state = AppState()

    def load_profiles(self) -> AppState:
        try:
            profiles = tuple(
                ProfileOption(profile.profile_id, profile.profile_name)
                for profile in self.profile_store.list()
            )
        except ConversionProfileStoreError as error:
            return self._fail_state(
                "変換設定を読み込めませんでした。",
                error,
                diagnostic_status=self.state.diagnostic_status,
            )
        selected_id = profiles[0].profile_id if len(profiles) == 1 else self.state.selected_profile_id
        self.state = replace(
            self.state,
            profiles=profiles,
            selected_profile_id=selected_id,
            user_message=(
                "まだ顧問先が登録されていません。「会社を追加」から登録してください。"
                if not profiles
                else "保存済み変換設定を読み込みました。"
            ),
            developer_error=None,
        )
        self._auto_select_company_for_recognized_file()
        return self.state

    def load_company_settings(self) -> AppState:
        previously_selected = self.state.selected_company_setting_id
        try:
            settings = self.company_store.list()
            options = tuple(self._company_option(item.company_setting_id) for item in settings)
        except (CompanySettingStoreError, OSError) as error:
            return self._fail_state(
                "会社設定を読み込めませんでした。",
                error,
                diagnostic_status=self.state.diagnostic_status,
            )
        known = {item.company_setting_id for item in options}
        selected = self.state.selected_company_setting_id
        if selected not in known:
            selected = None
        self.state = replace(self.state, companies=options, selected_company_setting_id=selected)
        # A removed company must become explicitly unselected. Never replace it
        # silently with another company just because a CSV is already loaded.
        if self.state.file_recognition is not None and not (
            previously_selected is not None and selected is None
        ):
            self._auto_select_company_for_recognized_file()
        return self.state

    def add_company_setting(
        self,
        *,
        display_name: str,
        source_label: str,
        conversion_profile_id: str,
        context_source: Path,
    ) -> AppState:
        import uuid

        try:
            profile = self.profile_store.get(conversion_profile_id)
            expected_label = self._source_label(profile.source_format_identity.stable_key)
            if expected_label != source_label:
                raise CompanySettingStoreError("selected source and profile do not match")
            setting = self.company_store.create(
                company_setting_id=f"company-{uuid.uuid4().hex}",
                display_name=display_name,
                conversion_profile_id=conversion_profile_id,
                context_source=context_source,
            )
        except (CompanySettingStoreError, ConversionProfileStoreError, OSError) as error:
            return self._fail_state(self._company_setting_save_message(error), error)
        self.load_company_settings()
        return self.select_company_setting(setting.company_setting_id)

    @staticmethod
    def _company_setting_save_message(error: Exception) -> str:
        reason = str(error)
        if reason in {
            "profile was confirmed against a different JDL setting",
            "profile and JDL setting are incompatible",
        }:
            return (
                "対応設定とJDL設定の組み合わせが一致していません。"
                "対応設定の作成時に使用したJDL設定を選択してください。"
            )
        if reason == "selected source and profile do not match":
            return "入力元と対応設定が一致していません。対応設定を選び直してください。"
        if isinstance(error, ConversionProfileStoreError):
            return "対応設定を読み込めませんでした。もう一度設定してください。"
        return "会社設定を保存できませんでした。JDL設定をもう一度選択してください。"

    def select_company_setting(self, company_setting_id: str | None) -> AppState:
        self._prepared = None
        if company_setting_id is None:
            self._target_context = None
            self.state = replace(
                self.state,
                selected_company_setting_id=None,
                selected_profile_id=None,
                selected_context_file=None,
                preflight_status=ProfilePreflightStatus.UNKNOWN.value,
                conversion_available=False,
                conversion_summary=None,
                result_presentation=None,
                pending_account_confirmations=0,
                pending_subaccount_confirmations=0,
                pending_tax_confirmations=0,
                review_work_queue=None,
                unsupported_shape_count=0,
                optional_field_blocker_count=0,
                user_message="会社設定を選択してください。",
                messages=(),
                jdl_environment_label="未設定",
                jdl_master_configured=False,
                jdl_master_state="未設定",
                jdl_master_updated_at=None,
            )
            return self.state
        resolved = self.company_setting_service.resolve_for_source(
            company_setting_id, self._recognized_source_key()
        )
        environment_label, master_state = self._jdl_environment_display(resolved)
        updated_at = resolved.setting.updated_at.astimezone().strftime("%Y/%m/%d")
        if not resolved.available or resolved.profile is None or resolved.context is None:
            self._target_context = None
            context_file = (
                self.company_store.context_path(resolved.setting)
                if resolved.profile is not None
                and "JDL_CONTEXT_DRAFT_UNCONFIRMED" in resolved.reason_codes
                else None
            )
            self.state = replace(
                self.state,
                selected_company_setting_id=company_setting_id,
                selected_profile_id=(
                    resolved.profile.profile_id if resolved.profile is not None else None
                ),
                selected_context_file=context_file,
                preflight_status=ProfilePreflightStatus.UNKNOWN.value,
                conversion_available=False,
                conversion_summary=None,
                result_presentation=None,
                pending_account_confirmations=0,
                pending_subaccount_confirmations=0,
                pending_tax_confirmations=0,
                review_work_queue=None,
                unsupported_shape_count=0,
                optional_field_blocker_count=0,
                user_message=resolved.user_message or "会社設定を確認してください。",
                messages=(
                    "JDLの科目構成が変更された可能性があります。最新の科目一覧PDFを読み込んでください。",
                ) if resolved.status is CompanySettingStatus.STALE else (),
                jdl_environment_label=environment_label,
                jdl_master_configured=self.company_store.context_path(
                    resolved.setting
                ).is_file(),
                jdl_master_state=master_state,
                jdl_master_updated_at=updated_at,
            )
            return self.state
        self._target_context = resolved.context
        self.preferences_store.save(ApplicationPreferences(company_setting_id))
        self.state = replace(
            self.state,
            selected_company_setting_id=company_setting_id,
            selected_profile_id=resolved.profile.profile_id,
            selected_context_file=self.company_store.context_path(resolved.setting),
            preflight_status=ProfilePreflightStatus.UNKNOWN.value,
            conversion_available=False,
            conversion_summary=None,
            result_presentation=None,
            pending_account_confirmations=0,
            pending_subaccount_confirmations=0,
            pending_tax_confirmations=0,
            review_work_queue=None,
            unsupported_shape_count=0,
            optional_field_blocker_count=0,
            user_message="会社設定を選択しました。",
            messages=(),
            jdl_environment_label=environment_label,
            jdl_master_configured=True,
            jdl_master_state=master_state,
            jdl_master_updated_at=updated_at,
        )
        return self.state

    def rename_company_setting(self, company_setting_id: str, display_name: str) -> AppState:
        try:
            self.company_store.rename(company_setting_id, display_name)
        except (CompanySettingStoreError, OSError) as error:
            return self._fail_state("会社設定の名前を変更できませんでした。", error)
        self.load_company_settings()
        self.state = replace(self.state, user_message="会社設定の名前を変更しました。")
        return self.state

    def profiles_for_source(self, source_label: str) -> tuple[ProfileOption, ...]:
        return tuple(
            item
            for item in self.state.profiles
            if self._source_label(
                self.profile_store.get(item.profile_id).source_format_identity.stable_key
            )
            == source_label
        )

    def analyze_moneyforward_profile_setup(
        self, source_path: Path, context_path: Path
    ) -> MoneyForwardProfileSetupAnalysis:
        return self.moneyforward_profile_setup_service.analyze(source_path, context_path)

    def import_jdl_account_pdf(self, source_path: Path) -> Path:
        import hashlib

        source_hash = hashlib.sha256(source_path.read_bytes()).hexdigest()
        destination = (
            self.profile_store.root_dir.parent
            / "jdl-account-drafts"
            / f"{source_hash}.json"
        )
        store = self.account_pdf_draft_store
        if destination.exists():
            store.load(destination)
            return destination
        store.import_pdf(source_path, destination)
        return destination

    def plan_company_master_refresh(
        self, company_setting_id: str, source_pdf: Path
    ) -> AccountMasterRefreshPlan:
        draft_path = self.import_jdl_account_pdf(source_pdf)
        return self.company_master_refresh_service.plan(
            company_setting_id, draft_path
        )

    def apply_company_master_refresh(
        self,
        plan: AccountMasterRefreshPlan,
        selections: dict[str, str],
        explicitly_confirmed: set[str],
        *,
        preserve_confirmed_context: bool = False,
    ) -> AppState:
        count = self.company_master_refresh_service.apply(
            plan, selections, explicitly_confirmed,
            preserve_confirmed_context=preserve_confirmed_context,
        )
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(plan.company_setting_id)
        self.state = replace(
            state,
            user_message=(
                f"JDL科目一覧を更新しました。{count}件の科目対応を再確認しました。"
            ),
        )
        return self.state

    def review_company_mapping_updates(
        self,
        company_setting_id: str,
        source_path: Path,
        *,
        include_confirmed: bool = False,
    ) -> CompanyMappingUpdateReview:
        return self.company_mapping_update_service.review(
            company_setting_id, source_path, include_confirmed=include_confirmed
        )

    def inspect_selected_moneyforward_confirmations(self) -> AppState:
        state = self.state
        if (
            state.file_recognition is None
            or not (
                state.file_recognition.format is RecognizedFormat.MONEYFORWARD
                or self._yayoi_route()
            )
            or state.selected_file is None
            or state.selected_company_setting_id is None
        ):
            return state
        try:
            review = self.review_company_mapping_updates(
                state.selected_company_setting_id, state.selected_file
            )
            tax_review = self.company_tax_mapping_review(
                state.selected_company_setting_id,
                affected_counts=dict(review.tax_category_counts),
                observed_source_values=review.observed_tax_categories,
            )
            partner_state = self.company_trade_partner_policy_state(
                state.selected_company_setting_id
            )
            queue = build_company_review_work_queue(
                review, tax_review, trade_partner_confirmed=partner_state.confirmed
            )
        except Exception as error:
            return self._fail_state(
                "会社設定とCSVを確認できませんでした。",
                error,
            )
        account_count = queue.account_settings
        subaccount_count = queue.subaccount_settings
        tax_count = queue.tax_human_settings
        month_stops = self._month_stops(state, tax_review, account_count + subaccount_count + tax_count)
        guidance: list[str] = []
        if any(
            item.mapping_type == "ACCOUNT" and not item.available_targets
            for item in review.items
        ):
            guidance.append(
                "JDL側に対応する科目が見つかりません。JDLで科目設定を確認し、必要なら科目を追加した後、「JDL科目一覧を更新」してください。"
            )
        if any(
            item.mapping_type == "SUBACCOUNT" and not item.available_targets
            for item in review.items
        ):
            guidance.append(
                "この親科目に対応する補助科目がJDL側にありません。JDLの補助科目設定を確認してください。"
            )
        if tax_count:
            guidance.append("税区分の確認が必要です。")
        if queue.tax_evidence_settings:
            guidance.append(
                f"税区分{queue.tax_evidence_settings}種類は、まだJDLで確かめていないため使えません。"
            )
        if account_count or subaccount_count or tax_count or queue.tax_evidence_settings:
            self._prepared = None
            self.state = replace(
                self.state,
                preflight_status="REQUIRES_CONFIRMATION",
                conversion_available=False,
                conversion_summary=None,
                pending_account_confirmations=account_count,
                pending_subaccount_confirmations=subaccount_count,
                pending_tax_confirmations=tax_count,
                unsupported_shape_count=review.unsupported_shape_count,
                optional_field_blocker_count=review.optional_field_blocker_count,
                review_work_queue=queue,
                month_stops=month_stops,
                messages=tuple(guidance),
                user_message="確認が必要な項目があります。",
                developer_error=None,
            )
        else:
            self.state = replace(
                self.state,
                preflight_status="UNKNOWN",
                conversion_available=False,
                conversion_summary=None,
                pending_account_confirmations=0,
                pending_subaccount_confirmations=0,
                pending_tax_confirmations=0,
                unsupported_shape_count=review.unsupported_shape_count,
                optional_field_blocker_count=review.optional_field_blocker_count,
                review_work_queue=queue,
                month_stops=month_stops,
                messages=(),
            )
        return self.state

    def inspect_selected_jdl_migration(self) -> AppState:
        state = self.state
        if (
            state.file_recognition is None
            or state.file_recognition.format is not RecognizedFormat.JDL
            or state.selected_file is None
            or state.selected_company_setting_id is None
        ):
            return state
        resolved = self.company_setting_service.resolve_for_source(
            state.selected_company_setting_id,
            jdl_ibex_cashbook_migration_input_schema_definition().identity.stable_key,
        )
        if not resolved.available or resolved.profile is None or resolved.context is None:
            return self._fail_state(
                resolved.user_message or "JDL移行の会社設定を確認してください。",
                JdlMigrationReviewError(
                    "JDL-MIGRATION-COMPANY-UNAVAILABLE",
                    "JDL移行の会社設定を確認してください。",
                ),
            )
        try:
            review = self.jdl_migration_review_service.derive(
                state.selected_company_setting_id, state.selected_file
            )
            profile = FormatProfile(
                software="JDL",
                product="JDL IBEX 出納帳",
                version="35.5",
                format_id=(
                    jdl_ibex_cashbook_migration_input_schema_definition()
                    .identity.stable_key
                ),
                encoding="cp932",
            )
            entries = JdlMigrationInputAdapter().read(state.selected_file, profile)
            verified_tax_keys = verified_tax_keys_for_target_context(
                resolved.context
            )
            preflight = JdlMigrationPreflight().evaluate(
                entries,
                resolved.profile,
                resolved.context,
                company_status=resolved.status,
                verified_tax_keys=verified_tax_keys,
                source_sha256=hashlib.sha256(
                    state.selected_file.read_bytes()
                ).hexdigest(),
            )
        except Exception as error:
            log_local_exception("jdl_migration_main_workflow", error)
            return self._fail_state(
                "JDL仕訳データを安全に確認できませんでした。",
                error,
            )
        pending = bool(review.accounts or review.subaccounts or review.taxes)
        blocker_messages = tuple(
            dict.fromkeys(item.message for item in preflight.validation_results)
        )
        if pending:
            status = "REQUIRES_CONFIRMATION"
            pending_labels = tuple(
                label
                for label, count in (
                    (f"{len(review.accounts)}件の科目", len(review.accounts)),
                    (f"{len(review.subaccounts)}件の補助科目", len(review.subaccounts)),
                    (f"{len(review.taxes)}件の税区分", len(review.taxes)),
                )
                if count
            )
            message = (
                "会社設定の「JDL移行内容を確認」で、"
                + "、".join(pending_labels)
                + "を確認してください。"
            )
        elif not preflight.output_allowed:
            status = "BLOCKED"
            message = "現在このJDL仕訳の一部は安全に変換できません。"
        else:
            prepared = self.jdl_migration_workflow.prepare(
                input_path=state.selected_file,
                output_path=state.selected_output_file,
                profile=resolved.profile,
                context=resolved.context,
                company_status=resolved.status,
                verified_tax_keys=verified_tax_keys,
            )
            if state.selected_output_file is None:
                status = "READY"
                message = "確認が完了しました。JDL用CSVの保存先を選択してください。"
                self._prepared = None
            elif prepared.summary.readiness.value == "READY":
                status = "READY"
                message = "変換を実行できます。内容を確認してください。"
                self._prepared = prepared
                self._active_conversion_workflow = self.jdl_migration_workflow
            else:
                status = "BLOCKED"
                message = prepared.summary.blocking_reasons[0]
                blocker_messages = prepared.summary.blocking_reasons
                self._prepared = None
        if pending or not preflight.output_allowed:
            self._prepared = None
        self.state = replace(
            self.state,
            preflight_status=status,
            conversion_available=(
                status == "READY"
                and state.selected_output_file is not None
                and self._prepared is not None
            ),
            conversion_summary=(
                self._prepared.summary if self._prepared is not None else None
            ),
            pending_account_confirmations=len(review.accounts),
            pending_subaccount_confirmations=len(review.subaccounts),
            pending_tax_confirmations=len(review.taxes),
            unsupported_shape_count=sum(
                item.rule_id == "JDL-MIGRATION-FLAGS"
                for item in preflight.validation_results
            ),
            optional_field_blocker_count=len(review.descriptions),
            messages=blocker_messages,
            user_message=message,
            developer_error=None,
        )
        return self.state

    def _month_stops(self, state, tax_review, answerable: int):
        """この月の止まり一覧（表示だけ）. 製品化の month_stops（仕訳1件ずつを prepare に当てる）を画面の形に直す."""
        from accounting_converter.ui import month_stops_view as msv

        if state.file_recognition is None or state.file_recognition.format is not RecognizedFormat.MONEYFORWARD:
            return None
        try:
            product = self.month_stops(state.selected_company_setting_id, state.selected_file)
        except Exception:                   # 会社設定がまだない等: 一覧は出さず、これまで通りの案内にする
            return None
        return msv.from_product(product, source=state.selected_file)

    @staticmethod
    def _jdl_environment_display(resolved) -> tuple[str, str]:
        if resolved.context is not None:
            label = f"{resolved.context.product} {resolved.context.version}"
        elif "JDL_CONTEXT_DRAFT_UNCONFIRMED" in resolved.reason_codes:
            label = "JDL IBEX 出納帳 35.5"
        else:
            label = "確認が必要"
        state = {
            CompanySettingStatus.AVAILABLE: "設定済み",
            CompanySettingStatus.REQUIRES_CONFIRMATION: (
                "設定済み（対応設定の確認が必要）"
                if resolved.context is not None
                else "JDL税設定の確認が必要"
            ),
            CompanySettingStatus.STALE: "科目一覧の更新が必要",
            CompanySettingStatus.INCOMPATIBLE: "このJDL環境は確認が必要です",
            CompanySettingStatus.MALFORMED: "このJDL環境は確認が必要です",
        }[resolved.status]
        if "JDL_TAX_SELECTION_SAVED_MASTER_BLOCKED" in resolved.reason_codes:
            state = "税設定の確認内容を保留保存済み・科目一覧の補助条件を確認してください"
        return label, state

    def ensure_selected_tax_requirements(
        self, review: CompanyMappingUpdateReview
    ) -> AppState:
        try:
            self.company_mapping_update_service.ensure_tax_requirements(review)
        except Exception as error:
            return self._fail_state(
                "税区分の確認内容を保存できませんでした。",
                error,
            )
        self.load_profiles()
        self.load_company_settings()
        return self.select_company_setting(review.company_setting_id)

    def review_saved_company_mappings(
        self, company_setting_id: str
    ) -> CompanyMappingUpdateReview:
        return self.company_mapping_update_service.review_saved(company_setting_id)

    def review_company_settings_with_current_source(
        self, company_setting_id: str
    ) -> CompanyMappingUpdateReview:
        """Include source-bound policies only for the active MF company/file."""
        if (
            self.state.selected_company_setting_id == company_setting_id
            and self.state.selected_file is not None
            and self.state.file_recognition is not None
            and self.state.file_recognition.format is RecognizedFormat.MONEYFORWARD
        ):
            return self.review_company_mapping_updates(
                company_setting_id,
                self.state.selected_file,
                include_confirmed=True,
            )
        return self.review_saved_company_mappings(company_setting_id)

    def load_jdl_migration_review(self, company_setting_id: str, path: Path):
        return self.jdl_migration_review_service.load(company_setting_id, path)

    def current_jdl_migration_review(self, company_setting_id: str):
        source_path = self.state.selected_file
        if source_path is None:
            raise JdlMigrationReviewError(
                "JDL-MIGRATION-REVIEW-SOURCE-NOT-SELECTED",
                "先にメイン画面で移行元のJDL仕訳ファイルを選択してください。",
            )
        return self.jdl_migration_review_service.derive(
            company_setting_id, source_path
        )

    def save_jdl_migration_review(
        self, review, account_selections, account_confirmed,
        subaccount_selections, subaccount_confirmed, tax_confirmed=None,
        description_replacements=None, description_confirmed=None,
    ) -> AppState:
        self.jdl_migration_review_service.save(
            review, account_selections, account_confirmed,
            subaccount_selections, subaccount_confirmed, tax_confirmed,
            description_replacements, description_confirmed,
        )
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(review.company_setting_id)
        self.state = replace(state, user_message="移行内容の確認結果を保存しました。")
        return self.state

    def apply_company_mapping_updates(
        self,
        review: CompanyMappingUpdateReview,
        selections: dict[str, str],
        explicitly_confirmed: set[str],
        description_replacements: dict[str, str] | None = None,
        description_confirmed: set[str] | None = None,
    ) -> int:
        saved_count = self.company_mapping_update_service.apply(
            review,
            selections,
            explicitly_confirmed,
            description_replacements,
            description_confirmed,
        )
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(review.company_setting_id)
        self.state = replace(state, user_message="追加の科目対応を保存しました。")
        return saved_count

    def create_moneyforward_profile(
        self,
        *,
        company_display_name: str,
        analysis: MoneyForwardProfileSetupAnalysis,
        selections: dict[str, str],
        explicitly_confirmed: set[str],
        explicitly_confirmed_tax: set[str] | None = None,
    ) -> ConversionProfile:
        profile = self.moneyforward_profile_setup_service.save_confirmed_profile(
            company_display_name=company_display_name,
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=explicitly_confirmed,
            explicitly_confirmed_tax=explicitly_confirmed_tax,
        )
        self.load_profiles()
        return profile

    def create_moneyforward_company_draft_profile(
        self, company_display_name: str, context_path: Path
    ) -> ConversionProfile:
        profile = self.moneyforward_profile_setup_service.create_company_draft_profile(
            company_display_name, context_path
        )
        self.load_profiles()
        return profile

    def create_jdl_migration_company_draft_profile(
        self, company_display_name: str
    ) -> ConversionProfile:
        import uuid
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        profile = ConversionProfile(
            profile_id=f"jdl-migration-{uuid.uuid4().hex}",
            profile_name=f"{company_display_name.strip()} JDL → JDL",
            source_format_identity=(
                jdl_ibex_cashbook_migration_input_schema_definition().identity
            ),
            target_format_identity=(
                jdl_ibex_cashbook_official_journal_import_schema_definition().identity
            ),
            created_at=now,
            updated_at=now,
            notes=(
                "JDL→JDL migration用の未確認会社設定。Human mapping、target税Context、"
                "tax Evidence、description policyが揃うまでformal output不可。"
            ),
        )
        self.profile_store.create(profile)
        self.load_profiles()
        return profile

    # 科目・税区分の対応を持たず、JDL の科目一覧と税の設定だけを持つ顧問先の入力元（画面の名前 → 名札）
    CONTEXT_ONLY_SOURCES = {
        "freee": freee_client_registration_source_identity,
        "弥生会計 Next": yayoi_next_client_registration_source_identity,
    }

    def create_context_only_company_draft_profile(
        self, company_display_name: str, source_label: str
    ) -> ConversionProfile:
        """freee・弥生会計 Next の顧問先用: 対応を何も持たない対応設定を作る（2026-12-11）.

        変換は client_conversion がファイルの形式で見分け、顧問先からは確認済みの JDL 設定だけを読む。
        ここでは何も承認しない（科目・税区分・補助の対応は空のまま）。"""
        import uuid
        from datetime import datetime, timezone

        identity = self.CONTEXT_ONLY_SOURCES[source_label]()
        now = datetime.now(timezone.utc)
        profile = ConversionProfile(
            profile_id=f"client-context-{uuid.uuid4().hex}",
            profile_name=f"{company_display_name.strip()} {source_label} → JDL",
            source_format_identity=identity,
            target_format_identity=(
                jdl_ibex_cashbook_official_journal_import_schema_definition().identity
            ),
            created_at=now,
            updated_at=now,
            notes=(
                f"{source_label}→JDL 顧問先の登録用。JDL の科目一覧と税の設定だけを持ち、"
                "科目・税区分の対応は持たない。"
            ),
        )
        self.profile_store.create(profile)
        self.load_profiles()
        return profile

    def company_tax_mapping_review(
        self,
        company_setting_id: str,
        *,
        affected_counts: dict[str, int] | None = None,
        observed_source_values: tuple[str, ...] = (),
    ) -> TaxMappingSetupReview:
        resolved = self.company_setting_service.resolve_for_source(company_setting_id)
        if not resolved.available or resolved.profile is None or resolved.context is None:
            return TaxMappingSetupReview(
                user_message="現在のJDL設定ではこの税区分を確認できません"
            )
        from accounting_converter.application.yayoi_review import yayoi_tax_mapping_review
        from accounting_converter.application.yayoi_sources import format_for_identity_key

        if format_for_identity_key(resolved.profile.source_format_identity.stable_key) is not None:
            return yayoi_tax_mapping_review(
                resolved.profile, resolved.context,
                affected_counts=affected_counts or {}, observed_source_values=observed_source_values,
                company_setting_id=company_setting_id,
            )
        review = self.moneyforward_profile_setup_service.tax_mapping_review(
            resolved.profile,
            resolved.context,
            affected_counts=affected_counts,
            observed_source_values=observed_source_values,
        )
        if review.blocked_items:
            log_local_event(
                "MF-JDL-TAX-REVIEW-BLOCKED",
                {
                    "profile_revision": resolved.profile.profile_id,
                    "tax_context_mode": resolved.context.tax_processing_mode.value,
                    "items": [
                        {
                            "source_identity": item.source_value,
                            "blocker_code": item.blocker_code,
                            "action_owner": item.action_owner,
                            "affected_row_count": item.affected_row_count,
                        }
                        for item in review.blocked_items
                    ],
                },
            )
        return review

    def company_trade_partner_policy_state(self, company_setting_id: str):
        return self.company_trade_partner_policy_service.state(company_setting_id)

    def confirm_company_trade_partner_policy(
        self, company_setting_id: str, *, explicitly_confirmed: bool
    ) -> AppState:
        if not explicitly_confirmed:
            return self._fail_state(
                "取引先情報の扱いを確認してください。",
                ValueError("explicit confirmation is required"),
            )
        try:
            self.company_trade_partner_policy_service.confirm(company_setting_id)
        except Exception as error:
            return self._fail_state(
                "取引先情報の扱いを保存できませんでした。JDL設定を確認してください。",
                error,
            )
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(company_setting_id)
        self.state = replace(
            state,
            user_message="取引先情報をJDLの摘要へ記録する設定を保存しました。",
        )
        return self.state

    def compare_company_voucher_limits(self, company_id, source_path):
        from accounting_converter.application.yayoi_sources import detect_format
        from accounting_converter.application.voucher_limit_comparison import compare_limits

        source = Path(source_path)
        source_format = detect_format(source)
        resolved = self.company_setting_service.resolve_for_source(company_id, source_format.identity().stable_key)
        if not resolved.available:
            raise ValueError("入力形式と会社設定の整合を確認してください。")
        return compare_limits(source, resolved.profile, resolved.context)

    def _resolved_for_yayoi_source(self, company_id, source_path):
        from accounting_converter.application.yayoi_sources import detect_format

        source = Path(source_path)
        resolved = self.company_setting_service.resolve_for_source(
            company_id, detect_format(source).identity().stable_key)
        if not resolved.available:
            raise ValueError("入力形式と会社設定の整合を確認してください。")
        return source, resolved

    def plan_yayoi_ready_only(self, company_id, source_path):
        """Read-only: which journals a READY-only output would write and which it would leave out (and why)."""
        from accounting_converter.application import yayoi_ready_only as ro

        source, resolved = self._resolved_for_yayoi_source(company_id, source_path)
        return ro.plan_ready_only(source, resolved.profile, resolved.context, company_id,
                                  self.yayoi_conversion_workflow)

    def _resolved_for_mf_source(self, company_id, source_path):
        from accounting_converter.profiles.known_formats import moneyforward_cloud_journal_export_observed_schema

        source = Path(source_path)
        resolved = self.company_setting_service.resolve_for_source(
            company_id, moneyforward_cloud_journal_export_observed_schema().identity.stable_key)
        if not resolved.available or resolved.profile is None or resolved.context is None:
            raise ValueError(resolved.user_message or "入力形式と会社設定の整合を確認してください。")
        return source, resolved

    def plan_mf_ready_only(self, company_id, source_path):
        """読むだけ: MF→JDL で、止まった仕訳を外して残りだけ出すときの計画（判定はふだんの変換と同じ）."""
        from accounting_converter.application import mf_jdl_ready_only as mro

        source, resolved = self._resolved_for_mf_source(company_id, source_path)
        return mro.plan_ready_only(
            source, resolved.profile, resolved.context,
            opening_balance_acknowledged=self.state.opening_balance_acknowledged,
            workflow=self.moneyforward_conversion_workflow,
        )

    def month_stops(self, company_id, source_path):
        """読むだけ: この月の止まりを仕訳1件ずつ一度に（画面の一覧用。判定は plan_mf_ready_only と同じ）."""
        from accounting_converter.application import mf_jdl_ready_only as mro

        return mro.month_stops(self.plan_mf_ready_only(company_id, source_path))

    def execute_mf_ready_only(self, company_id, source_path, plan, confirmation, output_path, company_name=""):
        """本人が確かめた plan のとおりに書く（書く前に判定し直す）."""
        from accounting_converter.application import mf_jdl_ready_only as mro

        source, resolved = self._resolved_for_mf_source(company_id, source_path)
        result = mro.execute_ready_only(
            source, resolved.profile, resolved.context, plan, confirmation, Path(output_path),
            company_name=company_name,
            opening_balance_acknowledged=self.state.opening_balance_acknowledged,
            workflow=self.moneyforward_conversion_workflow,
        )
        self.record_month_status(
            company_id, "DONE_WITH_EXCLUDED" if result.excluded_journals else "DONE",
            made=result.output_journals, excluded=result.excluded_journals)
        return result

    @staticmethod
    def journals_for_account(source_path, account, *, limit=3):
        """読むだけ: MF の科目を使う仕訳の最初の limit 件と総件数（質問カード用。摘要は表示だけ）."""
        from accounting_converter.application import mf_journal_lookup as lk

        return lk.journals_for_account(Path(source_path), account, limit=limit)

    @staticmethod
    def journals_for_tax_category(source_path, category, *, limit=3):
        """読むだけ: MF の税区分を使う仕訳の最初の limit 件と総件数."""
        from accounting_converter.application import mf_journal_lookup as lk

        return lk.journals_for_tax_category(Path(source_path), category, limit=limit)

    def record_month_status(self, company_id, state, *, made=0, excluded=0, questions_left=0, today=None) -> None:
        """顧問先ごとの「今月の記録」を書く（保存の瞬間だけ）. 書けなくても変換には影響しない."""
        from datetime import date

        from accounting_converter.application import month_status as ms

        if not company_id:
            return
        try:
            ms.record_month_status(
                company_id, (today or date.today()).strftime("%Y-%m"), state, made, excluded, questions_left,
                root=self.month_status_root)
        except Exception as error:
            log_local_exception("month_status_record", error)

    def read_month_status(self, company_id, *, today=None):
        """前回の作業の記録（記録が無ければ NOT_STARTED）. 読むだけ."""
        from datetime import date

        from accounting_converter.application import month_status as ms

        return ms.read_month_status(
            company_id, (today or date.today()).strftime("%Y-%m"), root=self.month_status_root)

    def _approval_inputs(self, company_id, source_path, trailing_space_record=None, catalog_path=None):
        """Read-only: (source, resolved, entries, pending items). The two optional private inputs are the 摘要末尾空白
        record and the operating-policy catalog; without them those two items are not listed (the screen says so)."""
        import json

        from accounting_converter.application import approval_ledger as al
        from accounting_converter.application.yayoi_sources import detect_format

        source, resolved = self._resolved_for_yayoi_source(company_id, source_path)
        policies = ()
        if catalog_path:
            catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
            if catalog.get("company_id") != company_id:
                raise ValueError("運用方針の定義ファイルは、別の会社のものです。")
            policies = tuple(catalog.get("policies") or ())
        entries = detect_format(source).diagnose(source).entries
        items = al.pending_items(entries, resolved.profile, resolved.context, company_id,
                                 trailing_space_record=Path(trailing_space_record) if trailing_space_record else None,
                                 policies=policies)
        return source, resolved, entries, items

    def _approval_ledger(self, company_id, ledger_path=None):
        from accounting_converter.application import approval_ledger as al

        return al.ApprovalLedger(
            Path(ledger_path) if ledger_path else al.default_ledger_path(Path(self.profile_store.root_dir).parent, company_id),
            company_id)

    def approval_items(self, company_id, source_path, ledger_path=None, trailing_space_record=None, catalog_path=None):
        """Read-only (D0): items waiting for the tax accountant and their ledger state. Nothing is recorded here."""
        _, _, _, items = self._approval_inputs(company_id, source_path, trailing_space_record, catalog_path)
        ledger = self._approval_ledger(company_id, ledger_path)
        return tuple((item, ledger.status(item.item_id)) for item in items)

    def approval_overview(self, company_id, source_path, ledger_path=None, trailing_space_record=None, catalog_path=None):
        """Read-only (D0): the items, their ledger state, a plain-language explanation of each and the guides for the
        decisions whose inputs are not loaded. A broken ledger is reported, never hidden and never repaired."""
        from accounting_converter.application import approval_ledger as al
        from accounting_converter.application import approval_explanation as ex

        _, resolved, entries, items = self._approval_inputs(company_id, source_path, trailing_space_record, catalog_path)
        ledger, ledger_error, states = self._approval_ledger(company_id, ledger_path), None, {}
        for item in items:
            try:
                states[item.item_id] = ledger.status(item.item_id)
            except al.ApprovalError as error:
                ledger_error = str(error)
                states[item.item_id] = "台帳を読めません"
        return {"items": tuple((item, states[item.item_id]) for item in items),
                "explanations": ex.explain_all(entries, items, resolved.profile, resolved.context, company_id),
                "guides": ex.guides_for(items), "ledger_error": ledger_error}

    def approval_preview(self, company_id, source_path, item_ids, trailing_space_record=None, catalog_path=None):
        """Read-only (D0): READY/BLOCK now and if the named items were approved (in-memory trial, never saved)."""
        return self.approval_preview_view(company_id, source_path, item_ids, trailing_space_record, catalog_path)[0]

    def approval_preview_view(self, company_id, source_path, item_ids, trailing_space_record=None, catalog_path=None):
        """(Preview, PreviewView): the trial and its plain-language form. Writes nothing (no setting, no ledger)."""
        from accounting_converter.application import approval_explanation as ex
        from accounting_converter.application import approval_ledger as al

        source, resolved, _, items = self._approval_inputs(company_id, source_path, trailing_space_record, catalog_path)
        by_id = {item.item_id: item for item in items}
        unknown = [i for i in item_ids if i not in by_id]
        if unknown:
            raise ValueError("承認待ちにない項目です: " + ", ".join(unknown))
        preview = al.preview(source, resolved.profile, resolved.context, company_id,
                             [(by_id[i], None) for i in item_ids], workflow=self.yayoi_conversion_workflow)
        return preview, ex.describe_preview(preview, items, resolved.context, company_id)

    def unmigrated_overview(self, company_id, source_path):
        """Read-only (D2): the journals a READY-only run leaves out, from the production diagnosis. Works with no
        tracker and no output file. Returns {plan, items, rows, ready, blocked, total}."""
        from accounting_converter.application import unmigrated_view as uv
        from accounting_converter.application import yayoi_ready_only as ro

        source, resolved, _, items = self._approval_inputs(company_id, source_path)
        plan = ro.plan_ready_only(source, resolved.profile, resolved.context, company_id, self.yayoi_conversion_workflow)
        return {"plan": plan, "items": items, "rows": uv.build_rows(plan, items), "ready": plan.ready_count,
                "blocked": plan.excluded_count, "total": plan.total_journals, "source": source}

    # ------------------------------------------------------------------ JDL round-trip check (Phase 1, read-only)
    def jdl_roundtrip_route(self, company_id) -> tuple[bool, str | None]:
        """(can this company use the screen's round-trip check, reason code when not). Reads the setting only."""
        from accounting_converter.application import jdl_roundtrip_review as rr

        if not company_id:
            return False, "COMPANY_SETTING_NOT_AVAILABLE"
        try:
            resolved = self.company_store.resolve(company_id)
        except Exception:  # noqa: BLE001 - an unreadable setting is simply not available here
            return False, "COMPANY_SETTING_NOT_AVAILABLE"
        from accounting_converter.application import mf_roundtrip_review as mf

        if (resolved.profile is not None and resolved.context is None
                and mf.is_moneyforward(resolved.profile)):
            # 税設定の確認前の MF の会社: 設定は壊れていない（「読み込めません」と言わない）
            return False, "JDL_TAX_CONTEXT_NOT_CONFIRMED"
        if not resolved.available or resolved.profile is None:
            return False, "COMPANY_SETTING_NOT_AVAILABLE"

        if mf.is_moneyforward(resolved.profile):  # Phase 2: only with an explicit pilot entry (disabled by default)
            entry, reason = mf.route_status(resolved, self._jdl_roundtrip_pilot_file())
            return (True, None) if entry is not None else (False, reason)
        if rr.route_of(resolved.profile, company_id) is None:
            return False, rr.unsupported_reason(resolved.profile)
        return True, None

    def _jdl_roundtrip_pilot_file(self) -> Path:
        from accounting_converter.application import jdl_roundtrip_pilot as pilot

        return pilot.pilot_path(self.company_store.root_dir)

    def jdl_roundtrip_period(self, company_id) -> str | None:
        """The fiscal year end (MM-DD) of an enabled Money Forward pilot company, else None (no period to choose)."""
        from accounting_converter.application import mf_roundtrip_review as mf

        try:
            resolved = self.company_store.resolve(company_id) if company_id else None
        except Exception:  # noqa: BLE001
            return None
        if resolved is None or not mf.is_moneyforward(resolved.profile):
            return None
        entry, _reason = mf.route_status(resolved, self._jdl_roundtrip_pilot_file())
        return entry.fiscal_year_end if entry is not None else None

    def jdl_roundtrip_review(self, company_id, source_path, candidate_path, reexport_path, *, period_end=None):
        """The existing round-trip check for the screen. Writes nothing.

        弥生インポート形式 (Phase 1): tools.yayoi_roundtrip_check.run_check. Money Forward pilot (Phase 2):
        regeneration binding + tools.mf_full_e2e_compare.compare, for the fiscal year ending on `period_end`."""
        from accounting_converter.application import jdl_roundtrip_review as rr
        from accounting_converter.application import mf_roundtrip_review as mf

        def resolve():
            try:
                return self.company_store.resolve(company_id)
            except Exception:  # noqa: BLE001
                return None

        resolved = resolve()
        if resolved is not None and resolved.available and mf.is_moneyforward(resolved.profile):
            return mf.review(resolve, company_id, Path(source_path), Path(candidate_path),
                             Path(reexport_path) if reexport_path else None, period_end,
                             self._jdl_roundtrip_pilot_file())
        return rr.review(resolved, company_id, Path(source_path), Path(candidate_path), Path(reexport_path))

    def home_yayoi_overview(self, company_id, source_path):
        """Read-only (ホーム): the counts and the migration state for one Yayoi source, from the same production paths
        the D2 screen uses (unmigrated_overview, the approval ledger, the READY-only run next to the source).

        Nothing is written: no tracker is created, no ledger line is appended, no setting is saved. The migration is
        reported complete only when an existing tracker's final reconciliation says MIGRATION_COMPLETE."""
        from accounting_converter.application import approval_ledger as al

        overview = self.unmigrated_overview(company_id, source_path)
        rows = overview["rows"]
        approvals_in_force, ledger_error = 0, None
        ledger = self._approval_ledger(company_id)
        try:
            latest: dict[str, str] = {}
            for entry in ledger.entries():
                if entry.get("type") == "DECISION":
                    latest[entry["item_id"]] = entry.get("decision")
            approvals_in_force = sum(1 for decision in latest.values() if decision == al.APPROVED)
        except (al.ApprovalError, ValueError, KeyError, OSError) as error:
            ledger_error = str(error)
        source = Path(source_path)
        runs = self._classify_ready_only_runs(company_id, source, overview["plan"])
        usable = [run for run in runs if run["usable"]]
        run_state = usable[0]["state"] if len(usable) == 1 else None
        final = usable[0]["final"] if len(usable) == 1 else None
        return {
            "total": overview["total"], "ready": overview["ready"], "blocked": overview["blocked"],
            "accountant_journals": sum(1 for row in rows if row.accountant),
            "pending_items": len(overview["items"]),
            "approvals_in_force": approvals_in_force, "ledger_error": ledger_error,
            "runs": tuple(runs),
            "runs_found": len(usable), "runs_rejected": len(runs) - len(usable),
            "run_state": run_state,
            "run_output": str(usable[0]["output"]) if len(usable) == 1 else None,
            "verdict": final["verdict"] if final else None,
            "final_reasons": tuple(final["reasons"]) if final else (),
        }

    def _classify_ready_only_runs(self, company_id, source: Path, plan) -> list[dict]:
        """Every READY-only run next to the source, identified by content (SHA-256), never by its file name.

        - not this company / not this exact source / unreadable: listed with the reason, not used;
        - made from a different plan than the current diagnosis (e.g. an older READY count): "OUTDATED", not used
          (the full verification would fail on exactly that check, so it is not repeated);
        - otherwise the existing full verification (migration_tracker.open_run): only PASS runs are usable.
        Read-only: nothing is created, repaired or overwritten."""
        import hashlib
        import json

        from accounting_converter.application import migration_tracker as mt
        from accounting_converter.ui.run_history import recorded_results

        def sha(path: Path):
            try:
                return hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                return None

        source_sha = sha(source)
        resolved = None
        out = []
        for candidate in mt.discover_runs(source.parent, company_id, source_sha or ""):
            try:
                manifest = json.loads(candidate.manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                manifest = {}
            output_sha = sha(candidate.output) if candidate.output.exists() else None
            record = {
                "output": candidate.output, "file": candidate.output.name, "counts": dict(candidate.counts),
                "created_at": manifest.get("created_at"), "output_sha256": output_sha,
                "manifest_output_sha256": (manifest.get("output") or {}).get("sha256"),
                "plan_fingerprint": manifest.get("plan_fingerprint"),
                "history": recorded_results(source_sha, output_sha, manifest=manifest, company_setting_id=company_id),
                "state": None, "final": None, "problems": [], "usable": False,
            }
            if not candidate.accepted:
                record.update(state="NOT_THIS_SOURCE", problems=[candidate.reason])
            elif output_sha != record["manifest_output_sha256"]:
                record.update(state="REJECTED", problems=["出力CSVの内容が記録（SHA-256）と一致しません"])
            elif record["plan_fingerprint"] != plan.fingerprint:
                record.update(state="OUTDATED", problems=[
                    "現在の正式診断と異なる計画で作成された出力です（"
                    f"出力 {record['counts'].get('output_journals', '—')}仕訳 / 現在のREADY {plan.ready_count:,}仕訳）"])
            else:
                if resolved is None:
                    _, resolved = self._resolved_for_yayoi_source(company_id, source)
                opened = mt.open_run(source, candidate.output, resolved.profile, resolved.context, company_id)
                record.update(state=opened["state"], final=opened.get("final"),
                              problems=list(opened.get("problems") or ()), usable=opened["state"] != "REJECTED")
            out.append(record)
        return out

    def find_ready_only_runs(self, company_id, source_path, folders):
        """Read-only (D2): READY-only runs in the given folders (the app's own `<csv>.ready_only.json` files only) that
        name this company and this exact source file. Others are returned as rejected, with the reason."""
        import hashlib

        from accounting_converter.application import migration_tracker as mt

        source, _ = self._resolved_for_yayoi_source(company_id, source_path)
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        found = []
        for folder in dict.fromkeys(Path(f) for f in folders):
            found.extend(mt.discover_runs(folder, company_id, sha))
        return tuple(found)

    def open_migration_run(self, company_id, source_path, output_path):
        """Read-only (D2): verify a READY-only run with the existing checks and load its tracker only if it belongs to
        exactly this run. Never creates, repairs or overwrites anything."""
        from accounting_converter.application import migration_tracker as mt

        source, resolved = self._resolved_for_yayoi_source(company_id, source_path)
        return mt.open_run(source, Path(output_path), resolved.profile, resolved.context, company_id)

    def start_migration_tracking(self, company_id, source_path, output_path, created_by, explicitly_confirmed=False):
        """The explicit start of status management: writes `<output>.migration_tracker.json` once (never overwrites).
        Changes no READY / BLOCK decision and records no approval."""
        from accounting_converter.application import migration_tracker as mt

        if explicitly_confirmed is not True:
            raise ValueError("管理表の作成には、明示的な確認が必要です。")
        source, resolved = self._resolved_for_yayoi_source(company_id, source_path)
        return mt.start_tracking(source, Path(output_path), resolved.profile, resolved.context, company_id,
                                 created_by=created_by)

    def execute_yayoi_ready_only(self, company_id, source_path, plan, confirmation, output_path):
        """Write the READY journals only, after the user's explicit confirmation of exactly `plan`.

        Re-diagnoses first (prepare_ready_only refuses any change). Returns (result or None, reasons)."""
        from accounting_converter.application import yayoi_ready_only as ro

        source, resolved = self._resolved_for_yayoi_source(company_id, source_path)
        prepared = ro.prepare_ready_only(
            plan, confirmation, input_path=source, output_path=Path(output_path), profile=resolved.profile,
            context=resolved.context, company_setting_validated=resolved.available,
            workflow=self.yayoi_conversion_workflow)
        if prepared.summary.readiness.value != "READY":
            return None, tuple(prepared.summary.blocking_reasons)
        return ro.execute_ready_only(prepared, plan, confirmation), ()

    def company_resolution_report(self, company_id, source_path):
        """Read-only: the formal diagnosis grouped into resolvable items (application/resolution_report).

        The READY / BLOCK decision is the production assessment; nothing is saved or approved here.
        Returns (report, comparison): the comparison is the existing 16/64 trial, used for the setting alternative.
        """
        from accounting_converter.application import resolution_report as rr
        from accounting_converter.application import voucher_split
        from accounting_converter.application.yayoi_sources import detect_format

        source = Path(source_path)
        source_format = detect_format(source)
        resolved = self.company_setting_service.resolve_for_source(company_id, source_format.identity().stable_key)
        if not resolved.available:
            raise ValueError("入力形式と会社設定の整合を確認してください。")
        comparison = self.compare_company_voucher_limits(company_id, source_path)
        saved = comparison.saved_limit
        entries = {entry.id: entry for entry in source_format.diagnose(source).entries}
        alternative = None
        other = {16: 64, 64: 16}.get(saved)
        if other is not None:
            trial = next(t for t in comparison.trials if t.limit == other)
            now = comparison.formal.journal_blockers
            released = tuple(sorted((rr.short_id(j) for j, found in trial.assessment.journal_blockers.items()
                                     if not found and now.get(j)), key=lambda x: (len(x), x)))
            lost = tuple(sorted((rr.short_id(j) for j, found in trial.assessment.journal_blockers.items()
                                 if found and not now.get(j)), key=lambda x: (len(x), x)))
            alternative = rr.SettingAlternative(
                other, trial.assessment.ready_journals, released, lost,
                len(trial.assessment.journal_blockers) - trial.assessment.ready_journals)
        report = rr.build_report(
            comparison.formal.journal_blockers, entries, saved_limit=saved, alternative=alternative,
            split_policy_problems=voucher_split.policy_problems(resolved.profile, resolved.context),
            tax_decision_trial=self._noncredit_decision_trial(company_id, source, resolved, comparison.formal, entries),
            noncredit_approvals=self._noncredit_journal_approvals(resolved, comparison.formal, entries))
        return report, comparison

    @staticmethod
    def _noncredit_journal_approvals(resolved, formal, entries):
        """journal id -> {identity: saved sign-off record that names THIS journal}. Read-only."""
        from accounting_converter.application import noncredit_approval as nc

        found = {}
        for jid in formal.journal_blockers:
            entry = entries.get(jid)
            if entry is not None:
                records = nc.journal_approval(entry, resolved.profile, resolved.context)
                if records:
                    found[jid] = records
        return found

    @staticmethod
    def _noncredit_decision_trial(company_id, source, resolved, formal, entries):
        """What-if for the 控除不可 journals: their blockers if the tax accountant's sign-off WERE recorded.

        The trial profile exists only in memory (the profile store refuses it); it never changes READY, never
        saves and is shown as a 試算. None when the technical Evidence does not cover this company / setting.
        """
        from accounting_converter.application import noncredit_approval as nc
        from accounting_converter.application import resolution_report as rr
        from accounting_converter.application.yayoi_jdl_workflow import YayoiJdlWorkflow

        flagged = [jid for jid, found in formal.journal_blockers.items() if found and rr.has_noncredit(entries.get(jid))]
        if not flagged:
            return None
        trial = nc.signoff_trial_profile(resolved.profile, resolved.context, company_id,
                                         [entries[jid] for jid in flagged if entries.get(jid) is not None])
        if trial is None:
            return None
        assessment = YayoiJdlWorkflow().assess(source, trial, resolved.context)
        return {jid: frozenset(assessment.journal_blockers.get(jid, ())) for jid in flagged}

    def voucher_split_briefs(self, company_id, source_path, journal_ids):
        """Read-only: what the approved split rule would write for the journals waiting for approval."""
        from accounting_converter.application.voucher_split_brief import brief
        from accounting_converter.application.yayoi_sources import detect_format

        source = Path(source_path)
        source_format = detect_format(source)
        resolved = self.company_setting_service.resolve_for_source(company_id, source_format.identity().stable_key)
        if not resolved.available or resolved.context is None or resolved.context.voucher_row_limit is None:
            raise ValueError("振替伝票入力行数が確認済みの会社設定が必要です。")
        wanted = set(journal_ids)
        limit = resolved.context.voucher_row_limit
        return limit, tuple(
            brief(entry, limit) for entry in source_format.diagnose(source).entries
            if entry.id.rsplit(":", 1)[-1] in wanted)

    def approve_voucher_split(
        self, company_setting_id: str, *, human_approver: str, tax_accountant: str,
        signoff_reference: str, signoff_date, explicitly_confirmed: bool, source_path=None, journal_ids=(),
    ) -> AppState:
        """Record, for this company and its CURRENT 振替伝票入力行数, that the tax accountant accepted the split rule.

        Scope: ONLY the journals the user reviewed (`journal_ids` of `source_path`, by content identity). The screen
        never records a company-wide or future-journal approval (that is an explicit CLI decision only).

        Only a user's explicit action calls this. It approves the rule (not an Evidence gap): the existing
        diagnosis still decides which journals become READY. A later row-limit change invalidates the approval.
        """
        from accounting_converter.application import voucher_split

        if not explicitly_confirmed:
            return self._fail_state("承認の記録には、税理士が了承したことの明示的な確認が必要です。", ValueError("confirmation missing"))
        try:
            resolved = self.company_store.resolve(company_setting_id)
            scope = None
            if source_path is not None and journal_ids:
                from accounting_converter.application.yayoi_sources import detect_format

                wanted = set(journal_ids)
                named = [entry for entry in detect_format(Path(source_path)).diagnose(Path(source_path)).entries
                         if entry.id.rsplit(":", 1)[-1] in wanted]
                if len(named) == len(wanted):
                    scope = voucher_split.SplitScope.for_journals(named)
            from accounting_converter.application import approval_ledger

            approval_ledger.approve_split_direct(
                self.profile_store, self.company_store, company_setting_id, resolved.profile.profile_id,
                resolved.context, human_approver=human_approver, tax_accountant=tax_accountant,
                signoff_reference=signoff_reference, signoff_date=signoff_date, scope=scope)
        except Exception as error:
            return self._fail_state(
                str(error) if isinstance(error, ValueError) else
                "伝票分割の承認を保存できませんでした。会社設定を確認してください。", error)
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(company_setting_id)
        self.state = replace(state, user_message="伝票分割の承認を記録しました。正式な診断で結果を確認してください。")
        return self.state

    def confirm_company_voucher_row_limit(
        self, company_setting_id: str, limit: int, *, explicitly_confirmed: bool
    ) -> AppState:
        """Save the 振替伝票入力行数 the Human read from the JDL company setting."""
        try:
            self.company_voucher_row_limit_service.set(
                company_setting_id, limit, confirmed=explicitly_confirmed
            )
        except Exception as error:
            return self._fail_state(
                str(error) if isinstance(error, ValueError) else
                "振替伝票入力行数を保存できませんでした。会社設定を確認してください。",
                error,
            )
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(company_setting_id)
        self.state = replace(
            state,
            user_message=f"振替伝票入力行数（{limit}行以内）を保存しました。JDLの会社設定は変更していません。"
            + ("" if limit in verified_row_limits() else
               f"{limit}行以内はJDL実機で未確認の設定のため、確認が済むまで変換されません。"),
        )
        return self.state

    def confirm_yayoi_information_policies(
        self, company_setting_id: str, meanings: dict[str, str]
    ) -> AppState:
        """Save the Human's audit-only policy for Yayoi fields JDL cannot hold."""
        try:
            self.yayoi_information_policy_service.confirm(company_setting_id, meanings)
        except Exception as error:
            return self._fail_state(
                str(error) if isinstance(error, ValueError) else
                "JDLに保持されない情報の扱いを保存できませんでした。会社設定を確認してください。",
                error,
            )
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(company_setting_id)
        self.state = replace(
            state,
            user_message=f"JDLに保持されない情報の扱いを{len(meanings)}項目保存しました（JDLへは出さず、変換の控えに残します）。",
        )
        return self.state

    def company_tax_context_pending(self, company_setting_id: str) -> bool:
        try:
            return self.company_tax_context_confirmation_service.is_pending(
                company_setting_id
            )
        except Exception:
            return False

    def company_tax_context(self, company_setting_id: str):
        return self.company_tax_context_confirmation_service.current_context(
            company_setting_id
        )

    def pending_company_tax_context(self, company_setting_id: str):
        return self.company_tax_context_confirmation_service.pending_selection(
            company_setting_id
        )

    @staticmethod
    def _tax_context_failure_message(error: Exception, *, kept: bool) -> str:
        """The real reason in plain words (details, with rule IDs, are in the local log)."""
        text = str(error)
        if "SUBACCOUNT-MAPPING-MISMATCH" in text or "ACCOUNT-MAPPING-MISMATCH" in text or "are incompatible" in text:
            reason = (
                "保存済みの科目・補助科目の対応が、読み込んだJDL科目一覧と一致しません。"
                "「対応内容を確認・変更」で対応を確認してください。"
            )
        elif "cannot be promoted safely" in text or "unresolved conflicts" in text:
            reason = "読み込んだJDL科目一覧に、安全に使えない補助科目の記載があります。JDL科目一覧を確認してください。"
        elif "requires explicit confirmation" in text:
            reason = "確認のチェックが入っていません。"
        else:
            reason = "設定内容を確認してください。"
        remembered = "入力した税設定は残してあります（次に開くと復元されます）。" if kept else ""
        return f"JDL税設定を保存できませんでした。{reason}{remembered}"

    def confirm_company_tax_context(
        self,
        company_setting_id: str,
        *,
        explicitly_confirmed: bool,
        tax_processing_mode: JdlTaxProcessingMode = JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED,
        taxation_method: JdlTaxationMethod = JdlTaxationMethod.STANDARD,
        input_tax_credit_method: JdlInputTaxCreditMethod = JdlInputTaxCreditMethod.INDIVIDUAL,
        simplified_business_category: JdlSimplifiedBusinessCategory | None = None,
        sales_tax_rounding: JdlTaxRounding = JdlTaxRounding.UNCONFIRMED,
        purchase_tax_rounding: JdlTaxRounding = JdlTaxRounding.UNCONFIRMED,
    ) -> AppState:
        try:
            result = self.company_tax_context_confirmation_service.confirm(
                company_setting_id,
                selection=JdlTaxContextSelection(
                    tax_processing_mode=tax_processing_mode,
                    taxation_method=taxation_method,
                    input_tax_credit_method=input_tax_credit_method,
                    simplified_business_category=simplified_business_category,
                    sales_tax_rounding=sales_tax_rounding,
                    purchase_tax_rounding=purchase_tax_rounding,
                ),
                confirmed=explicitly_confirmed,
            )
        except Exception as error:
            log_local_exception("company_tax_context_confirmation", error)
            service = self.company_tax_context_confirmation_service
            self.state = replace(
                self._fail_state(
                    self._tax_context_failure_message(error, kept=service.last_selection_kept),
                    error,
                ),
                tax_context_save_status=TaxContextSaveStatus.NOT_SAVED,
            )
            return self.state
        if isinstance(result, PendingTaxContextConfirmation):
            log_local_event(
                "JDL-TAX-CONTEXT-SAVED-MASTER-BLOCKED",
                {
                    "persistence_completed": True,
                    "failed_phase": "master_promotion",
                    "rule_ids": result.blocking_rule_ids,
                },
            )
            self._prepared = None
            try:
                state = self.select_company_setting(company_setting_id)
            except Exception as error:
                log_local_exception("company_tax_context_post_save_refresh", error)
                self.state = replace(
                    self.state,
                    conversion_available=False,
                    preflight_status="UNKNOWN",
                    tax_context_save_status=TaxContextSaveStatus.SAVED_REFRESH_WARNING,
                    user_message=(
                        "JDL税設定の確認内容は保存しましたが、表示更新に失敗しました。"
                        "会社設定を開き直してください。"
                    ),
                )
                return self.state
            self.state = replace(
                state,
                conversion_available=False,
                tax_context_save_status=TaxContextSaveStatus.SAVED_MASTER_BLOCKED,
                user_message=(
                    "JDL税設定の確認内容は保存しました。"
                    "ただし補助科目名称がJDL出力上限を超えるため、"
                    "科目一覧の確認・更新が必要です。正式変換はできません。"
                ),
            )
            return self.state
        try:
            self.load_profiles()
            self.load_company_settings()
            state = self.select_company_setting(company_setting_id)
        except Exception as error:
            log_local_exception("company_tax_context_post_save_refresh", error)
            self._prepared = None
            self.state = replace(
                self.state,
                conversion_available=False,
                conversion_summary=None,
                preflight_status="UNKNOWN",
                tax_context_save_status=TaxContextSaveStatus.SAVED_REFRESH_WARNING,
                user_message=(
                    "JDL税設定は保存されましたが、画面の更新に失敗しました。"
                    "会社設定を開き直してください。"
                ),
                developer_error=error.__class__.__name__,
            )
            return self.state
        returned = self.company_tax_context_confirmation_service.last_reconfirmation_required
        note = ""
        if returned:
            note = (
                f" 補助科目{len(returned)}件は、JDL側の名称が取込欄（20バイト）に入らないため確認前に戻しました"
                "（JDLで補助科目の名称を短くして科目一覧を更新し、あらためて確認してください）。"
                "ほかの承認は変更していません。"
            )
            log_local_event("JDL-TAX-CONTEXT-SUBACCOUNT-APPROVALS-RETURNED", {
                "count": len(returned), "jdl_codes": [f"{p}-{c}" for p, c in returned]})
        self.state = replace(
            state,
            tax_context_save_status=TaxContextSaveStatus.SAVED,
            user_message="JDL税設定を保存しました。税区分を確認してください。" + note,
        )
        return self.state

    def confirm_company_tax_mapping(
        self, company_setting_id: str, source_value: str
    ) -> AppState:
        return self.confirm_company_tax_mappings(company_setting_id, (source_value,))

    def confirm_company_tax_mappings(
        self, company_setting_id: str, source_values: tuple[str, ...]
    ) -> AppState:
        resolved = self.company_setting_service.resolve_for_source(company_setting_id)
        if not resolved.available or resolved.profile is None or resolved.context is None:
            return self._fail_state(
                "現在のJDL設定ではこの税区分を確認できません。",
                CompanySettingStoreError("company setting is unavailable"),
            )
        from accounting_converter.application.yayoi_review import candidate_semantic, confirm_tax_identity
        from accounting_converter.application.yayoi_sources import format_for_identity_key

        is_yayoi = format_for_identity_key(resolved.profile.source_format_identity.stable_key) is not None
        try:
            for source_value in source_values:
                if is_yayoi:
                    semantic = candidate_semantic(source_value)
                    if semantic is None:
                        raise ValueError("この税区分にはJDLでの書き方の候補がありません。")
                    # The Human confirms the shown candidate for this one identity.
                    confirm_tax_identity(self.profile_store, resolved.profile.profile_id,
                                         resolved.context, source_value, semantic)
                    continue
                self.moneyforward_profile_setup_service.confirm_evidence_backed_tax_mapping(
                    profile_id=resolved.profile.profile_id,
                    context=resolved.context,
                    source_value=source_value,
                )
            try:
                self.company_store.refresh_profile_fingerprint(company_setting_id)
            except Exception:
                self.profile_store.update(resolved.profile)
                raise
        except (CompanySettingStoreError, ConversionProfileStoreError, ValueError) as error:
            return self._fail_state(
                "税区分の設定を保存できませんでした。JDL設定を確認してください。",
                error,
            )
        self.load_profiles()
        self.load_company_settings()
        state = self.select_company_setting(company_setting_id)
        self.state = replace(state, user_message="税区分の確認を保存しました。")
        return self.state

    def delete_company_setting(self, company_setting_id: str) -> AppState:
        try:
            self.company_store.delete(company_setting_id)
        except (CompanySettingStoreError, OSError) as error:
            return self._fail_state("会社設定を削除できませんでした。", error)
        if self.state.selected_company_setting_id == company_setting_id:
            self._target_context = None
            self.state = replace(
                self.state,
                selected_company_setting_id=None,
                selected_profile_id=None,
                selected_context_file=None,
                conversion_available=False,
                conversion_summary=None,
            )
        self.preferences_store.save(ApplicationPreferences())
        self.load_company_settings()
        self.state = replace(self.state, user_message="会社設定を削除しました。")
        return self.state

    def import_profile(self, path: Path | str) -> AppState:
        source = Path(path)
        self._prepared = None
        try:
            profile = self.profile_store.from_json_text(
                source.read_text(encoding="utf-8")
            )
            self._validate_first_release_profile(profile)
            existing = self.profile_store.list()
            if any(item.profile_id == profile.profile_id for item in existing):
                raise DuplicateProfileError(
                    f"profile already exists: {profile.profile_id}"
                )
            if any(item.profile_name == profile.profile_name for item in existing):
                raise DuplicateProfileError(
                    f"profile name already exists: {profile.profile_name}"
                )
            imported = self.profile_store.import_profile(source)
        except DuplicateProfileError as error:
            return self._fail_state(
                "同じIDまたは名前の変換設定が既にあります。既存設定は上書きしません。",
                error,
                diagnostic_status=self.state.diagnostic_status,
            )
        except (ConversionProfileStoreError, OSError, UnicodeError) as error:
            return self._fail_state(
                "変換設定ファイルを追加できませんでした。内容とversionを確認してください。",
                error,
                diagnostic_status=self.state.diagnostic_status,
            )

        self.load_profiles()
        self.select_profile(imported.profile_id)
        self.state = replace(
            self.state,
            conversion_available=False,
            conversion_summary=None,
            result_presentation=None,
            user_message=f"変換設定を追加しました: {imported.profile_name}",
            developer_error=None,
        )
        return self.state

    def apply_readiness_result(
        self,
        readiness: ConversionReadinessResult,
    ) -> AppState:
        self.state = replace(
            self.state,
            preflight_status=readiness.status.value,
            conversion_available=readiness.conversion_enabled,
            user_message=READINESS_MESSAGES[readiness.status],
            developer_error=None,
            messages=readiness.blocking_reasons,
        )
        return self.state

    def select_profile(self, profile_id: str | None) -> AppState:
        known_ids = {profile.profile_id for profile in self.state.profiles}
        selected = profile_id if profile_id in known_ids else None
        self.state = replace(
            self.state,
            selected_profile_id=selected,
            preflight_status=ProfilePreflightStatus.UNKNOWN.value,
            conversion_available=False,
            result_presentation=None,
            conversion_summary=None,
            user_message=(
                "変換設定を選択しました。"
                if selected is not None
                else "変換設定が未選択です。"
            ),
            developer_error=None,
        )
        return self.state

    def select_file(self, path: Path | str | None) -> AppState:
        selected = Path(path) if path is not None else None
        recognition = self._recognize_file(selected) if selected is not None else None
        self.state = replace(
            self.state,
            selected_file=selected,
            opening_balance_acknowledged=False,
            diagnostic_status=DiagnosticStatus.NOT_RUN,
            diagnostic_summary=None,
            file_recognition=recognition,
            preflight_status=ProfilePreflightStatus.UNKNOWN.value,
            conversion_available=False,
            conversion_summary=None,
            result_presentation=None,
            user_message=(
                recognition.display_name + "を認識しました。"
                if recognition is not None and recognition.format is not RecognizedFormat.UNKNOWN
                else "このCSVは現在対応している仕訳形式ではありません。"
                if selected is not None
                else "入力ファイルが未選択です。"
            ),
            developer_error=None,
            pending_account_confirmations=0,
            pending_subaccount_confirmations=0,
            pending_tax_confirmations=0,
        )
        self._auto_select_company_for_recognized_file()
        return self.state

    def select_context_file(self, path: Path | str | None) -> AppState:
        selected = Path(path) if path is not None else None
        self._target_context = None
        self._prepared = None
        if selected is None:
            self.state = replace(
                self.state,
                selected_context_file=None,
                conversion_available=False,
                conversion_summary=None,
                user_message=(
                    "JDL設定が未選択です。管理者から受け取った、この会社専用の"
                    "確認済みJDL設定ファイルを選択してください。"
                ),
            )
            return self.state
        self.state = replace(
            self.state,
            selected_context_file=selected,
            conversion_available=False,
            conversion_summary=None,
            result_presentation=None,
            user_message=f"JDL設定を確認しています: {selected.name}",
            developer_error=None,
        )
        try:
            self._target_context = self.context_loader.load(selected)
        except JdlTargetContextLoadError as error:
            return self._fail_state(
                "JDL設定ファイルを確認できませんでした。",
                error,
                diagnostic_status=self.state.diagnostic_status,
            )
        self.state = replace(
            self.state,
            selected_context_file=selected,
            conversion_available=False,
            conversion_summary=None,
            result_presentation=None,
            user_message="確認済みJDL設定を読み込みました。",
            developer_error=None,
        )
        return self.state

    def select_output_file(self, path: Path | str | None) -> AppState:
        selected = Path(path) if path is not None else None
        self._prepared = None
        self.state = replace(
            self.state,
            selected_output_file=selected,
            opening_balance_acknowledged=False,
            conversion_available=False,
            conversion_summary=None,
            result_presentation=None,
            user_message=(
                "出力先を選択しました。" if selected else "出力先が未選択です。"
            ),
            developer_error=None,
        )
        return self.state

    def set_opening_balance_acknowledged(self, acknowledged: bool) -> AppState:
        """MF→JDL: 開始残高の仕訳かもしれない仕訳を、この回だけ「そのまま取り込む」とする（保存しない）."""
        self._prepared = None
        self.state = replace(
            self.state,
            opening_balance_acknowledged=bool(acknowledged),
            conversion_available=False,
        )
        return self.state

    def prepare_conversion(self) -> AppState:
        if (
            self.state.file_recognition is not None
            and self.state.file_recognition.format is RecognizedFormat.JDL
        ):
            # JDL migration has its own strict parser and fail-closed preflight.
            # The first-release workflow is the Yayoi route and must not be used
            # as a fallback for a recognized JDL source.
            return self.inspect_selected_jdl_migration()
        if self._yayoi_route():
            return self._prepare_yayoi_conversion()
        if (
            self.state.file_recognition is not None
            and self.state.file_recognition.format is RecognizedFormat.MONEYFORWARD
        ):
            inspected = self.inspect_selected_moneyforward_confirmations()
            if inspected.developer_error is not None or any(
                (
                    inspected.pending_account_confirmations,
                    inspected.pending_subaccount_confirmations,
                    inspected.pending_tax_confirmations,
                    inspected.review_work_queue.tax_evidence_settings
                    if inspected.review_work_queue else 0,
                )
            ):
                return inspected
        try:
            if (
                self.state.file_recognition is not None
                and self.state.file_recognition.format is RecognizedFormat.MONEYFORWARD
            ):
                resolved = self._resolved_selected_company_for_conversion()
                company_valid = bool(
                    resolved
                    and resolved.available
                    and resolved.profile is not None
                    and resolved.context is not None
                    and resolved.profile.profile_id == self.state.selected_profile_id
                )
                self._active_conversion_workflow = self.moneyforward_conversion_workflow
                self._prepared = self.moneyforward_conversion_workflow.prepare(
                    input_path=self.state.selected_file,
                    output_path=self.state.selected_output_file,
                    profile=resolved.profile if resolved is not None else None,
                    context=resolved.context if resolved is not None else None,
                    company_setting_validated=company_valid,
                    company_setting_error=(
                        None
                        if company_valid or resolved is None
                        else resolved.user_message
                        or "JDL科目一覧が更新されています。会社設定を確認してください。"
                    ),
                    opening_balance_acknowledged=self.state.opening_balance_acknowledged,
                )
            else:
                self._active_conversion_workflow = self.conversion_workflow
                self._prepared = self.conversion_workflow.prepare(
                    input_path=self.state.selected_file,
                    output_path=self.state.selected_output_file,
                    profile=self._selected_profile(),
                    context=self._target_context,
                )
        except Exception as error:
            self._prepared = None
            return self._fail_state(
                "実行前チェックを完了できませんでした。",
                error,
                diagnostic_status=self.state.diagnostic_status,
            )
        summary = self._prepared.summary
        self.state = replace(
            self.state,
            conversion_summary=summary,
            conversion_available=summary.readiness.value == "READY",
            preflight_status=summary.readiness.value,
            messages=summary.blocking_reasons,
            result_summary=None,
            verification_report=None,
            user_message=(
                "変換を実行できます。内容を確認してください。"
                if not summary.blocking_reasons
                else summary.blocking_reasons[0]
            ),
            developer_error=None,
        )
        return self.state

    def _prepare_yayoi_conversion(self) -> AppState:
        """Yayoi → JDL: same review screens as MF, then the Yayoi workflow decides.

        Blockers are shown per owner: HUMAN (choices), SYSTEM_EVIDENCE (real
        JDL checks still missing) and SYSTEM_IMPLEMENTATION. Output is allowed
        only when the workflow is READY.
        """
        from accounting_converter.application.yayoi_jdl_workflow import YayoiJdlWorkflow

        inspected = self.inspect_selected_moneyforward_confirmations()
        if inspected.developer_error is not None:
            return inspected
        workflow = self.yayoi_conversion_workflow
        try:
            resolved = self._resolved_selected_company_for_conversion()
            profile = resolved.profile if resolved is not None else None
            context = resolved.context if resolved is not None else None
            assessment = workflow.assess(self.state.selected_file, profile, context)
            self._active_conversion_workflow = workflow
            self._prepared = workflow.prepare(
                input_path=self.state.selected_file,
                output_path=self.state.selected_output_file,
                profile=profile,
                context=context,
                company_setting_validated=bool(resolved and resolved.available),
            )
        except Exception as error:
            self._prepared = None
            return self._fail_state("実行前チェックを完了できませんでした。", error)
        owners: dict[str, int] = {}
        for blockers in assessment.journal_blockers.values():
            for owner in {blocker.split(":", 1)[0] for blocker in blockers}:
                owners[owner] = owners.get(owner, 0) + 1
        owner_counts = tuple(
            (owner, owners.get(owner, 0))
            for owner in ("HUMAN", "SYSTEM_EVIDENCE", "SYSTEM_IMPLEMENTATION")
        )
        summary = self._prepared.summary
        ready = summary.readiness.value == "READY"
        lines = [
            f"正式変換できる仕訳: {assessment.ready_journals} / {assessment.entry_count}",
            f"人の確認が必要: {owners.get('HUMAN', 0)}仕訳",
            f"JDL実機での確認が不足: {owners.get('SYSTEM_EVIDENCE', 0)}仕訳",
            f"システム未対応: {owners.get('SYSTEM_IMPLEMENTATION', 0)}仕訳",
        ]
        likely = assessment.likely_blocker_counts()
        if likely:
            lines.append(
                "確認後に実機確認が必要になる見込み（現時点の候補による予測。確定ではありません）: "
                + f"{len(assessment.likely_blockers or {})}仕訳"
            )
        from accounting_converter.application import readiness_breakdown as breakdown

        lines.extend(breakdown.summary_lines(assessment.journal_blockers))
        if profile is not None and context is not None:
            lines.extend(breakdown.store_check(
                account_mappings=sum(1 for m in profile.account_mappings.values() if m.is_resolved),
                subaccount_mappings=sum(1 for m in profile.subaccount_context_mappings.values() if m.is_resolved),
                master_accounts=len(context.account_master),
                account_blocked_journals=sum(
                    "HUMAN:ACCOUNT_MAPPING" in blockers for blockers in assessment.journal_blockers.values()),
                voucher_row_limit=context.voucher_row_limit,
                confirmed_context=context.confirmation_state.value == "CONFIRMED",
            ))
        self.state = replace(
            self.state,
            conversion_summary=summary,
            conversion_available=ready,
            preflight_status=summary.readiness.value,
            blocker_owner_counts=owner_counts,
            formal_ready_summary=(assessment.ready_journals, assessment.entry_count),
            messages=tuple(lines) + tuple(summary.blocking_reasons),
            result_summary=None,
            verification_report=None,
            user_message=(
                "変換を実行できます。内容を確認してください。" if ready
                else summary.blocking_reasons[0] if summary.blocking_reasons
                else "確認が必要な項目があります。"
            ),
            developer_error=None,
        )
        return self.state

    def execute_conversion(self, confirmed: bool) -> AppState:
        if not confirmed:
            self.state = replace(self.state, user_message="変換をキャンセルしました。")
            return self.state
        if (
            self.state.file_recognition is not None
            and self.state.file_recognition.format is RecognizedFormat.JDL
        ):
            # Re-resolve the current CompanySetting/Profile/master immediately
            # before writing. A prepared migration must never outlive a source,
            # mapping, tax-context, or target-master change.
            refreshed = self.inspect_selected_jdl_migration()
            if not refreshed.conversion_available:
                return refreshed
        if self._prepared is None or not self.state.conversion_available:
            self.state = replace(
                self.state,
                conversion_available=False,
                user_message="実行前チェックを先に完了してください。",
            )
            return self.state
        prepared_summary = self._prepared.summary
        result = self._active_conversion_workflow.execute(self._prepared)
        if result is not None and getattr(prepared_summary, "opening_balance_acknowledged", False):
            # 事務所が「そのまま取り込む」を選んで出力した記録（件数だけ。内容は残さない）。選択はこの回限り
            log_local_event("MF-JDL-OPENING-BALANCE-IMPORTED-AS-IS", {
                "candidate_count": len(prepared_summary.opening_balance_candidates),
            })
            self.state = replace(self.state, opening_balance_acknowledged=False)
        if result is None:
            self.state = replace(
                self.state,
                conversion_available=False,
                user_message="変換条件が整っていないため停止しました。",
            )
            return self.state
        output_status = (
            "成功"
            if result.output_validation_result
            and result.output_validation_result.success
            else "未完了"
        )
        result_summary = "\n".join(
            (
                f"結果: {getattr(result.status, 'value', result.status)}",
                f"入力仕訳数: {result.input_journal_count}",
                f"出力レコード数: {result.output_record_count}",
                f"借方合計: {result.debit_total}",
                f"貸方合計: {result.credit_total}",
                f"未確認の対応: {result.unresolved_mapping_count}",
                f"出力検証: {output_status}",
                f"出力先: {result.output_path if result.output_path else '生成なし'}",
            )
        )
        work_saved = self._work_saved_message(result)
        if getattr(result.status, "value", result.status) == "SUCCESS" and result.output_journal_count:
            self.record_month_status(
                self.state.selected_company_setting_id, "DONE", made=result.output_journal_count)
        self.state = replace(
            self.state,
            conversion_available=False,
            preflight_status=getattr(result.status, "value", result.status),
            result_summary=result_summary,
            result_presentation=ConversionResultPresentation(
                successful=getattr(result.status, "value", result.status) == "SUCCESS",
                input_journal_count=result.input_journal_count,
                output_journal_count=result.output_journal_count,
                debit_total=str(result.debit_total),
                credit_total=str(result.credit_total),
                error_count=result.error_count,
                output_validation_success=bool(
                    result.output_validation_result
                    and result.output_validation_result.success
                ),
                output_path=result.output_path,
                work_saved=work_saved.strip(),
            ),
            verification_report=result.verification_report,
            user_message=conversion_result_message(result) + work_saved,
            messages=tuple(item.message for item in result.validation_results),
            developer_error=None,
        )
        return self.state

    def _work_saved_message(self, result) -> str:
        """保存できた変換の「手で入力せずに済んだ仕訳」を記録し、1〜3行で返す（記録できなくても変換には影響しない）."""
        if getattr(result.status, "value", result.status) != "SUCCESS" or not result.output_journal_count:
            return ""
        recognition = self.state.file_recognition
        source = getattr(getattr(recognition, "format", None), "value", "") or "入力"
        profile = getattr(getattr(self._prepared, "request", None), "conversion_profile", None)
        mappings = getattr(profile, "account_mappings", None) or {}
        merged = merged_count(
            (source_value, mapping.target_value) for source_value, mapping in mappings.items()
            if getattr(mapping.status, "value", mapping.status) == "USER_CONFIRMED"
        )
        text = record_and_message(
            f"{source}→JDL", result.output_journal_count, log=self.work_log,
            merged_accounts=merged, merged_scope="（この会社設定の合計）")
        return "\n" + text if text else ""

    def _resolved_selected_company_for_conversion(self):
        company_id = self.state.selected_company_setting_id
        source_key = self._recognized_source_key()
        if company_id is None or source_key is None:
            return None
        resolved = self.company_setting_service.resolve_for_source(company_id, source_key)
        return resolved

    def diagnose_selected(self, kind: DiagnosticKind) -> AppState:
        if self.state.selected_file is None:
            self.state = replace(
                self.state,
                diagnostic_status=DiagnosticStatus.NOT_RUN,
                diagnostic_summary=None,
                user_message="入力ファイルを選択してください。",
                developer_error=None,
            )
            return self.state
        try:
            summary = (
                self._diagnose_jdl(self.state.selected_file)
                if kind is DiagnosticKind.JDL
                else self._diagnose_yayoi(self.state.selected_file)
            )
        except Exception as error:
            return self._fail_state(
                "ファイルを解析できませんでした。",
                error,
                diagnostic_status=DiagnosticStatus.FAILED,
                diagnostic_kind=kind,
            )
        self.state = replace(
            self.state,
            diagnostic_kind=kind,
            diagnostic_status=DiagnosticStatus.SUCCESS,
            diagnostic_summary=summary,
            user_message="ファイル確認が完了しました。",
            developer_error=None,
        )
        return self.state

    def run_preflight(
        self,
        observed_mapping_requirements: ObservedMappingRequirements | None = None,
    ) -> AppState:
        if self.state.selected_file is None:
            self.state = replace(
                self.state,
                preflight_status=ProfilePreflightStatus.UNKNOWN.value,
                conversion_available=False,
                user_message="入力ファイルを選択してください。",
                developer_error=None,
            )
            return self.state
        try:
            profile = self._selected_profile()
            result = self.preflight_service.check(
                source_format_candidate=self._source_candidate_identity(),
                target_format_candidate=(
                    jdl_ibex_cashbook_35_5_observed_schema_definition().identity
                ),
                observed_mapping_requirements=(
                    observed_mapping_requirements or ObservedMappingRequirements()
                ),
                saved_profile=profile,
            )
        except Exception as error:
            return self._fail_state(
                "事前確認を実行できませんでした。",
                error,
                diagnostic_status=self.state.diagnostic_status,
            )
        conversion_available = (
            result.status is ProfilePreflightStatus.READY
            and self.formal_conversion_adapter_registered
        )
        message = PREFLIGHT_MESSAGES[result.status]
        if (
            result.status is ProfilePreflightStatus.REQUIRES_MAPPING
            and result.unknown_tax_categories
        ):
            message = (
                "会社設定に未確認の項目があります。"
                "税区分の設定が必要です。"
            )
        if result.status is ProfilePreflightStatus.READY and not conversion_available:
            message = "現在この形式の正式変換Adapterは未登録です。"
        self.state = replace(
            self.state,
            preflight_status=result.status.value,
            conversion_available=conversion_available,
            user_message=message,
            developer_error=None,
            messages=result.messages,
        )
        return self.state

    def _diagnose_jdl(self, path: Path) -> DiagnosticSummary:
        analysis = self.jdl_analyzer.analyze_path(path)
        return DiagnosticSummary(
            kind=DiagnosticKind.JDL,
            file_name=analysis.file_name,
            data_record_count=analysis.data_record_count,
            diagnostic_count=len(analysis.diagnostic_message_lines),
            error_count=len(analysis.analysis_errors),
            warning_count=len(analysis.analysis_warnings),
            structural_status=(
                "ERROR" if analysis.analysis_errors else "NO_STRUCTURAL_ERROR"
            ),
            format_candidate="JDL CSV candidate",
        )

    def _diagnose_yayoi(self, path: Path) -> DiagnosticSummary:
        analysis = self.yayoi_analyzer.analyze_path(path)
        return DiagnosticSummary(
            kind=DiagnosticKind.YAYOI,
            file_name=analysis.file_name,
            data_record_count=analysis.data_record_count,
            diagnostic_count=None,
            error_count=sum(
                1
                for result in analysis.validation_results
                if result.severity.value == "ERROR"
            ),
            warning_count=sum(
                1
                for result in analysis.validation_results
                if result.severity.value == "WARNING"
            ),
            structural_status=analysis.official_comparison.structural_match_status.value,
            format_candidate="Yayoi CSV candidate",
        )

    def _selected_profile(self) -> ConversionProfile | None:
        if self.state.selected_profile_id is None:
            return None
        return self.profile_store.get(self.state.selected_profile_id)

    def _company_option(self, company_setting_id: str) -> CompanyOption:
        resolved = self.company_setting_service.resolve_for_source(company_setting_id)
        requires_mapping = bool(
            resolved.profile
            and (
                profile_pending_setup_field_types(resolved.profile)
                or any(
                    not mapping.is_resolved
                    for mappings in (
                        resolved.profile.subaccount_mappings,
                        resolved.profile.subaccount_context_mappings,
                        resolved.profile.department_mappings,
                        resolved.profile.tax_mappings,
                    )
                    for mapping in mappings.values()
                )
            )
        )
        return CompanyOption(
            company_setting_id=company_setting_id,
            display_name=resolved.setting.display_name,
            source_label=self._source_label(resolved.setting.expected_source_format_key),
            status_label=(
                "利用可能"
                if resolved.available and not requires_mapping
                else "確認が必要"
            ),
        )

    def company_setting_status_reason(self, company_setting_id: str) -> str:
        resolved = self.company_setting_service.resolve_for_source(company_setting_id)
        if not resolved.available or resolved.profile is None:
            return resolved.user_message or "この会社設定は利用できません。"
        pending = list(profile_pending_setup_field_types(resolved.profile))
        if any(not item.is_resolved for item in resolved.profile.tax_mappings.values()):
            pending.append("税区分")
        if any(
            not item.is_resolved
            for item in (
                *resolved.profile.subaccount_mappings.values(),
                *resolved.profile.subaccount_context_mappings.values(),
            )
        ):
            pending.append("補助科目")
        if any(
            not item.is_resolved
            for item in resolved.profile.department_mappings.values()
        ):
            pending.append("部門")
        pending = list(dict.fromkeys(pending))
        if pending:
            return "設定が完了していません: " + "、".join(pending)
        return "会社設定を利用できます。"

    def company_settings_facts(self, company_setting_id: str | None):
        """設定ページ用 (read-only): what the saved company setting says, for ui.settings_view. Loads the saved
        setting, profile and JDL context and writes nothing (no draft is created, no confirmation is recorded).
        A value that cannot be read is left empty and named in `errors`, never replaced by a default."""
        from accounting_converter.adapters.output.jdl.scoped_evidence import verified_row_limits
        from accounting_converter.application.yayoi_review import confirmed_optional_fields
        from accounting_converter.ui import settings_view as sv

        if not company_setting_id:
            return None
        errors: list[str] = []
        try:
            resolved = self.company_setting_service.resolve_for_source(company_setting_id)
        except Exception as error:
            log_local_exception("company_settings_facts_resolve", error)
            return sv.SettingsFacts(
                company_setting_id, "", errors=("会社設定を読み込めませんでした",))
        setting, profile, context = resolved.setting, resolved.profile, resolved.context
        label = self._source_label(setting.expected_source_format_key)
        kind = {"弥生": sv.YAYOI, "Money Forward": sv.MONEYFORWARD, "JDL": sv.JDL,
                "freee": sv.FREEE, "弥生会計 Next": sv.YAYOI_NEXT}.get(label, sv.UNSUPPORTED)

        def stamp(value) -> str:
            return value.astimezone().strftime("%Y/%m/%d %H:%M")

        malformed = resolved.status.value == "MALFORMED"       # the store returns a placeholder setting: not real data
        if malformed:
            errors.append(resolved.user_message or "会社設定を読み込めませんでした")
        draft = "JDL_CONTEXT_DRAFT_UNCONFIRMED" in resolved.reason_codes
        try:
            draft = draft or self.account_pdf_draft_store.is_draft(self.company_store.context_path(setting))
        except Exception as error:
            log_local_exception("company_settings_facts_draft", error)
            errors.append("JDL設定の種類を判別できませんでした")

        def pair(*mappings):
            values = [item for group in mappings for item in group.values()]
            return (sum(1 for item in values if item.is_resolved), len(values))

        fields: dict = {}
        if context is not None:
            fields.update(
                context_loaded=True, product=context.product, version=context.version,
                context_confirmed=context.confirmation_state.value == "CONFIRMED",
                provenance=context.provenance.value, accounts=len(context.account_master),
                subaccounts=len(context.subaccounts), departments=len(context.departments),
                unusable_subaccounts=len(context.unusable_subaccounts),
                department_processing=bool(context.department_processing_enabled),
                tax_mode=context.tax_processing_mode.value,
                taxation_method=context.effective_taxation_method.value,
                credit_method=context.effective_input_tax_credit_method.value,
                simplified_category=(context.simplified_business_category.value
                                     if context.simplified_business_category else ""),
                sales_rounding=context.sales_tax_rounding.value,
                purchase_rounding=context.purchase_tax_rounding.value,
                voucher_row_limit=context.voucher_row_limit,
            )
        if profile is not None:
            fields.update(
                account_mappings=pair(profile.account_mappings),
                subaccount_mappings=pair(profile.subaccount_mappings, profile.subaccount_context_mappings),
                tax_mappings=pair(profile.tax_mappings),
                pending_field_types=tuple(profile_pending_setup_field_types(profile)),
                profile_id=profile.profile_id, profile_updated_at=stamp(profile.updated_at),
                target_format_key=profile.target_format_identity.stable_key,
                source_format_key=profile.source_format_identity.stable_key,
            )
            if kind == sv.YAYOI:
                fields["information_fields_confirmed"] = len(confirmed_optional_fields(profile))
        elif resolved.available:
            errors.append("対応設定を読み込めませんでした")
        if kind == sv.MONEYFORWARD and context is not None:
            try:
                fields["trade_partner_confirmed"] = bool(
                    self.company_trade_partner_policy_service.state(company_setting_id).confirmed)
            except Exception as error:
                log_local_exception("company_settings_facts_trade_partner", error)
                errors.append("取引先情報の扱いを読み込めませんでした")
        state = self.state
        if state.selected_company_setting_id == company_setting_id:
            fields.update(master_state=state.jdl_master_state, master_updated_at=state.jdl_master_updated_at or "")
        return sv.SettingsFacts(
            company_id=company_setting_id, display_name=setting.display_name, source_kind=kind,
            status=resolved.status.value, status_message=resolved.user_message, reason_codes=resolved.reason_codes,
            created_at="" if malformed else stamp(setting.created_at),
            updated_at="" if malformed else stamp(setting.updated_at), context_draft=draft and context is None,
            verified_row_limits=tuple(sorted(verified_row_limits())),
            profile_fingerprint=setting.profile_fingerprint, context_fingerprint=setting.context_fingerprint,
            errors=tuple(errors), **fields,
        )

    def company_mapping_review_snapshot(self, company_setting_id: str, source_path):
        """対応の確認ページ用 (read-only): the same review the confirmation screens compute, including the already
        confirmed items, for one company and one source. It never calls `ensure_selected_tax_requirements` (that
        registers tax placeholders in the profile): tax categories not yet registered are shown as unconfirmed and
        are registered only when the Human opens the confirmation screen. Runs off the UI thread; touches no widget."""
        from accounting_converter.ui.mapping_review_view import MappingSnapshot

        review = self.review_company_mapping_updates(company_setting_id, Path(source_path), include_confirmed=True)
        observed = review.observed_tax_categories or review.tax_categories
        counts = dict(review.tax_category_counts)
        resolved = self.company_setting_service.resolve_for_source(company_setting_id)
        ready = bool(resolved.available and resolved.profile is not None and resolved.context is not None)
        tax_review = saved = None
        if observed and ready:
            tax_review = self.company_tax_mapping_review(
                company_setting_id, affected_counts=counts, observed_source_values=observed)
            saved = tuple(
                (value, mapping.target_value or "")
                for value in observed
                if (mapping := resolved.profile.tax_mappings.get(value)) is not None and mapping.is_resolved)
        return MappingSnapshot(
            review=review, tax_review=tax_review, saved_tax=saved or (),
            observed_tax=tuple((value, counts.get(value, 0)) for value in observed), tax_context_ready=ready)

    def _auto_select_company_for_recognized_file(self) -> None:
        source_key = self._recognized_source_key()
        if source_key is None or not self.state.companies:
            return
        selected = self.state.selected_company_setting_id
        if selected is not None:
            known_ids = {item.company_setting_id for item in self.state.companies}
            if selected not in known_ids:
                self.select_company_setting(None)
                return
            # Refresh compatibility for the exact selected company. Source
            # mismatch remains an explicit BLOCK; it must never select another
            # company's profile or context as a fallback.
            self.select_company_setting(selected)
            return
        candidates = []
        for option in self.state.companies:
            resolved = self.company_setting_service.resolve_for_source(
                option.company_setting_id, source_key
            )
            if resolved.available and resolved.setting.expected_source_format_key == source_key:
                candidates.append(option.company_setting_id)
        preferences = self.preferences_store.load(set(candidates))
        selected = preferences.last_company_setting_id
        if selected is None and len(candidates) == 1:
            selected = candidates[0]
        if selected is not None:
            self.select_company_setting(selected)

    def _recognized_source_key(self) -> str | None:
        recognition = self.state.file_recognition
        if recognition is None:
            return None
        if recognition.format is RecognizedFormat.JDL:
            return jdl_ibex_cashbook_migration_input_schema_definition().identity.stable_key
        if recognition.format is RecognizedFormat.YAYOI:
            return recognition.source_format_key or yayoi_ae19_direct_export_observed_schema().identity.stable_key
        if recognition.format is RecognizedFormat.MONEYFORWARD:
            return moneyforward_cloud_journal_export_observed_schema().identity.stable_key
        return None

    @staticmethod
    def _source_label(source_key: str) -> str:
        if source_key in {
            yayoi_ae19_direct_export_observed_schema().identity.stable_key,
            yayoi_journal_report_generic_identity().stable_key,
        }:
            return "弥生"
        if source_key == moneyforward_cloud_journal_export_observed_schema().identity.stable_key:
            return "Money Forward"
        if source_key == jdl_ibex_cashbook_migration_input_schema_definition().identity.stable_key:
            return "JDL"
        if source_key == freee_client_registration_source_identity().stable_key:
            return "freee"
        if source_key == yayoi_next_client_registration_source_identity().stable_key:
            return "弥生会計 Next"
        return "未対応"

    @staticmethod
    def _validate_first_release_profile(profile: ConversionProfile) -> None:
        identity_status = profile.verify_format_identity(
            yayoi_ae19_direct_export_observed_schema().identity,
            jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
        )
        if identity_status not in {
            FormatIdentityMatchStatus.MATCH,
            FormatIdentityMatchStatus.COMPATIBLE_CANDIDATE,
        }:
            raise ConversionProfileStoreError(
                "profile format identity is outside the First Release route"
            )
        mappings = (
            *profile.account_mappings.values(),
            *profile.subaccount_mappings.values(),
            *profile.subaccount_context_mappings.values(),
            *profile.department_mappings.values(),
            *profile.tax_mappings.values(),
        )
        if any(
            mapping.status is not MappingStatus.USER_CONFIRMED
            or mapping.target_value is None
            for mapping in mappings
        ):
            raise ConversionProfileStoreError(
                "First Release profile contains unconfirmed or unresolved mappings"
            )

    def _source_candidate_identity(self) -> Any:
        if self.state.diagnostic_kind is DiagnosticKind.JDL:
            return jdl_ibex_cashbook_35_5_observed_schema_definition().identity
        return yayoi_desktop_import_25_documented_schema().identity

    def _recognize_file(self, path: Path) -> FileRecognition:
        jdl_source_key = (
            jdl_ibex_cashbook_migration_input_schema_definition().identity.stable_key
        )
        selected_setting = None
        if self.state.selected_company_setting_id is not None:
            try:
                selected_setting = self.company_store.get(
                    self.state.selected_company_setting_id
                )
            except CompanySettingStoreError:
                selected_setting = None
        if (
            selected_setting is not None
            and selected_setting.expected_source_format_key == jdl_source_key
        ):
            candidates = (
                (
                    RecognizedFormat.JDL,
                    "JDL IBEX 出納帳の仕訳データ",
                    JdlMigrationInputAdapter(),
                    jdl_ibex_cashbook_migration_input_schema_definition(),
                    "JDL",
                    "JDL IBEX 出納帳",
                    "35.5",
                ),
            )
        else:
            candidates = (
                (
                    RecognizedFormat.MONEYFORWARD,
                    "Money Forwardの仕訳帳CSV",
                    MoneyForwardInputAdapter(),
                    moneyforward_cloud_journal_export_observed_schema(),
                    "Money Forward",
                    "Money Forward クラウド会計",
                    "UNKNOWN",
                ),
                (
                    RecognizedFormat.YAYOI,
                    "弥生会計の仕訳データ",
                    YayoiInputAdapter(),
                    yayoi_ae19_direct_export_observed_schema(),
                    "Yayoi",
                    "Yayoi Accounting AE 19",
                    "19",
                ),
            )
        if not (
            selected_setting is not None
            and selected_setting.expected_source_format_key == jdl_source_key
        ):
            yayoi = self._recognize_yayoi(path)
            if yayoi is not None:
                return yayoi
            # Otherwise the older AE19 reader may still recognize it (legacy route).
        for kind, label, adapter, schema, software, product, version in candidates:
            profile = FormatProfile(
                software=software,
                product=product,
                version=version,
                format_id=schema.identity.stable_key,
                encoding="cp932",
            )
            try:
                entries = adapter.read(path, profile)
            except Exception:
                continue
            dates = sorted({entry.date for entry in entries})
            return FileRecognition(
                format=kind,
                display_name=label,
                journal_count=len(entries),
                period_start=dates[0].isoformat() if dates else None,
                period_end=dates[-1].isoformat() if dates else None,
            )
        return FileRecognition(
            format=RecognizedFormat.UNKNOWN,
            display_name="未対応のCSV",
        )

    @staticmethod
    def _recognize_yayoi(path: Path) -> FileRecognition | None:
        """Both Yayoi exports (仕訳日記帳 汎用形式 / インポート形式), strict readers."""
        from accounting_converter.application.yayoi_sources import IMPORT, detect_format

        source_format = detect_format(path)
        try:
            parsed = source_format.diagnose(path)
        except Exception:
            return None
        if not parsed.entries:
            return None
        dates = sorted({entry.date for entry in parsed.entries})
        label = "弥生会計 インポート形式" if source_format is IMPORT else "弥生会計 仕訳日記帳（汎用形式）"
        return FileRecognition(
            format=RecognizedFormat.YAYOI,
            display_name=label + ("" if parsed.ok else "（読めない仕訳があります）"),
            journal_count=len(parsed.entries) + parsed.rejected_journals,
            period_start=dates[0].isoformat(),
            period_end=dates[-1].isoformat(),
            source_format_key=source_format.identity().stable_key,
        )

    def _selected_company_is_yayoi(self) -> bool:
        """The selected CompanySetting uses one of the Yayoi → JDL workflow formats."""
        from accounting_converter.application.yayoi_sources import format_for_identity_key

        company_id = self.state.selected_company_setting_id
        if company_id is None:
            return False
        try:
            setting = self.company_store.get(company_id)
        except CompanySettingStoreError:
            return False
        return format_for_identity_key(setting.expected_source_format_key) is not None

    def _yayoi_route(self) -> bool:
        recognition = self.state.file_recognition
        return bool(
            recognition is not None
            and recognition.format is RecognizedFormat.YAYOI
            and self._selected_company_is_yayoi()
        )

    def create_yayoi_company_draft_profile(
        self, company_display_name: str, sample_source: Path
    ) -> ConversionProfile:
        """Company-scoped Yayoi → JDL profile; the sample CSV decides the Yayoi format."""
        from accounting_converter.application.yayoi_review import create_yayoi_profile
        from accounting_converter.application.yayoi_sources import detect_format

        source_format = detect_format(sample_source)
        parsed = source_format.diagnose(sample_source)
        if not parsed.ok:
            raise ValueError("弥生のCSVを安全に読み込めませんでした。")
        profile = create_yayoi_profile(self.profile_store, company_display_name, parsed.entries, source_format)
        self.load_profiles()
        return profile

    def _fail_state(
        self,
        user_message: str,
        error: Exception,
        diagnostic_status: DiagnosticStatus | None = None,
        diagnostic_kind: DiagnosticKind | None = None,
    ) -> AppState:
        self.state = replace(
            self.state,
            diagnostic_kind=diagnostic_kind or self.state.diagnostic_kind,
            diagnostic_status=diagnostic_status or self.state.diagnostic_status,
            conversion_available=False,
            user_message=user_message,
            developer_error=error.__class__.__name__,
        )
        return self.state
