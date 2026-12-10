from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from accounting_converter.application.first_release_workflow import FirstReleaseSummary
from accounting_converter.application.company_review_state import CompanyReviewWorkQueue


class DiagnosticKind(str, Enum):
    JDL = "JDL"
    YAYOI = "YAYOI"


class DiagnosticStatus(str, Enum):
    NOT_RUN = "NOT_RUN"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class RecognizedFormat(str, Enum):
    NONE = "NONE"
    JDL = "JDL"
    YAYOI = "YAYOI"
    MONEYFORWARD = "MONEYFORWARD"
    UNKNOWN = "UNKNOWN"


class UserFacingStatus(str, Enum):
    NEEDS_INPUT = "NEEDS_INPUT"
    READY = "READY"
    CONFIRM = "CONFIRM"
    BLOCKED = "BLOCKED"
    SUCCESS = "SUCCESS"


class TaxContextSaveStatus(str, Enum):
    SAVED = "SAVED"
    SAVED_MASTER_BLOCKED = "SAVED_MASTER_BLOCKED"
    SAVED_REFRESH_WARNING = "SAVED_REFRESH_WARNING"
    NOT_SAVED = "NOT_SAVED"


@dataclass(frozen=True)
class ProfileOption:
    profile_id: str
    profile_name: str

    @property
    def label(self) -> str:
        return f"{self.profile_name} ({self.profile_id})"


@dataclass(frozen=True)
class DiagnosticSummary:
    kind: DiagnosticKind
    file_name: str
    data_record_count: int | None
    diagnostic_count: int | None
    error_count: int
    warning_count: int
    structural_status: str
    format_candidate: str


@dataclass(frozen=True)
class FileRecognition:
    format: RecognizedFormat
    display_name: str
    journal_count: int | None = None
    period_start: str | None = None
    period_end: str | None = None
    # Exact source format identity (e.g. which Yayoi export), when known.
    source_format_key: str | None = None


@dataclass(frozen=True)
class ConversionResultPresentation:
    successful: bool
    input_journal_count: int
    output_journal_count: int
    debit_total: str
    credit_total: str
    error_count: int
    output_validation_success: bool
    output_path: Path | None
    # 「手で入力せずに済んだ仕訳 N件」など（保存できた変換だけ。記録できなければ空）
    work_saved: str = ""


@dataclass(frozen=True)
class AppState:
    # Blockers per owner (HUMAN / SYSTEM_EVIDENCE / SYSTEM_IMPLEMENTATION), journals.
    blocker_owner_counts: tuple[tuple[str, int], ...] = ()
    # (formally READY journals, all journals) from the latest pre-run check, if known.
    formal_ready_summary: tuple[int, int] | None = None
    companies: tuple[CompanyOption, ...] = ()
    selected_company_setting_id: str | None = None
    profiles: tuple[ProfileOption, ...] = ()
    selected_profile_id: str | None = None
    selected_file: Path | None = None
    selected_context_file: Path | None = None
    selected_output_file: Path | None = None
    file_recognition: FileRecognition | None = None
    diagnostic_kind: DiagnosticKind = DiagnosticKind.YAYOI
    diagnostic_status: DiagnosticStatus = DiagnosticStatus.NOT_RUN
    diagnostic_summary: DiagnosticSummary | None = None
    preflight_status: str = "UNKNOWN"
    conversion_available: bool = False
    user_message: str = "入力ファイルと変換設定を選択してください。"
    developer_error: str | None = None
    messages: tuple[str, ...] = field(default_factory=tuple)
    conversion_summary: FirstReleaseSummary | None = None
    result_summary: str | None = None
    result_presentation: ConversionResultPresentation | None = None
    verification_report: str | None = None
    pending_account_confirmations: int = 0
    pending_subaccount_confirmations: int = 0
    pending_tax_confirmations: int = 0
    unsupported_shape_count: int = 0
    optional_field_blocker_count: int = 0
    jdl_environment_label: str = "未設定"
    jdl_master_configured: bool = False
    jdl_master_state: str = "未設定"
    jdl_master_updated_at: str | None = None
    tax_context_save_status: TaxContextSaveStatus | None = None
    review_work_queue: CompanyReviewWorkQueue | None = None
    # MF→JDL: 開始残高の仕訳かもしれない仕訳を「そのまま取り込む」と、この回だけ選んだか（入力・出力を変えると戻る）
    opening_balance_acknowledged: bool = False
    # この月の止まり一覧（ui/month_stops_view.MonthStops）。このアプリでは作れない仕訳。表示だけに使う（判定はしない）
    month_stops: object | None = None
    # 「外して残りだけで作る」で作った結果 (元ファイル, MfReadyOnlyResult)。全件の取込ではないので result_presentation とは別
    partial_output: tuple | None = None


@dataclass(frozen=True)
class CompanyOption:
    company_setting_id: str
    display_name: str
    source_label: str
    status_label: str


@dataclass(frozen=True)
class MainScreenPresentation:
    status: UserFacingStatus
    status_text: str
    guidance: str
    recognition_text: str
    conversion_enabled: bool
    settings_action_visible: bool


def present_main_screen(state: AppState) -> MainScreenPresentation:
    recognition = _recognition_text(state.file_recognition)
    result = state.result_presentation
    if result is not None and result.successful:
        return MainScreenPresentation(
            UserFacingStatus.SUCCESS,
            "変換が完了しました",
            "保存されたCSVをJDLで読み込んでください。",
            recognition,
            False,
            False,
        )
    if result is not None:
        return MainScreenPresentation(
            UserFacingStatus.BLOCKED,
            "変換できません",
            _friendly_guidance(state),
            recognition,
            False,
            False,
        )
    if state.conversion_available:
        return MainScreenPresentation(
            UserFacingStatus.READY,
            "変換できます",
            "入力内容と保存先を確認して、変換を開始してください。",
            recognition,
            True,
            False,
        )
    if state.file_recognition and state.file_recognition.format is RecognizedFormat.UNKNOWN:
        return MainScreenPresentation(
            UserFacingStatus.BLOCKED,
            "変換できません",
            (
                "このCSVは現在対応している仕訳形式ではありません。"
                "選択した会社設定の入力元とCSV形式を確認してください。"
            ),
            recognition,
            False,
            False,
        )
    confirm_statuses = {
        "REQUIRES_MAPPING",
        "REQUIRES_CONFIRMATION",
        "LOSSY_CONFIRMATION_REQUIRED",
    }
    if state.preflight_status in confirm_statuses:
        return MainScreenPresentation(
            UserFacingStatus.CONFIRM,
            "確認が必要です",
            _friendly_guidance(state),
            recognition,
            False,
            True,
        )
    blocked_statuses = {
        "BLOCKED",
        "FORMAT_MISMATCH",
        "PROFILE_INVALID",
        "ADAPTER_UNAVAILABLE",
        "UNSUPPORTED_TRANSFORMATION",
        "VALIDATION_FAILED",
        "SYSTEM_ERROR",
        "BLOCKED_BY_STRUCTURAL_VALIDATION",
        "BLOCKED_BY_MAPPING",
        "BLOCKED_BY_BUSINESS_VALIDATION",
        "BLOCKED_BY_TARGET_CONTEXT",
        "BLOCKED_BY_OUTPUT_PREFLIGHT",
        "OUTPUT_VALIDATION_FAILED",
        "OUTPUT_PATH_ALREADY_EXISTS",
        "INPUT_OUTPUT_PATH_CONFLICT",
    }
    if state.preflight_status in blocked_statuses:
        return MainScreenPresentation(
            UserFacingStatus.BLOCKED,
            "変換できません",
            _friendly_guidance(state),
            recognition,
            False,
            False,
        )
    if state.selected_file and (
        not state.selected_profile_id or not state.selected_context_file
    ):
        return MainScreenPresentation(
            UserFacingStatus.CONFIRM,
            "確認が必要です",
            _friendly_guidance(state),
            recognition,
            False,
            True,
        )
    if (
        state.selected_file
        and state.review_work_queue is not None
        and state.review_work_queue.awaiting_tax_context
        and state.review_work_queue.source_path == state.selected_file
    ):
        return MainScreenPresentation(
            UserFacingStatus.CONFIRM,
            "JDL税設定の確認が必要です",
            NEXT_ACTION_TAX_CONTEXT,
            recognition,
            False,
            True,
        )
    return MainScreenPresentation(
        UserFacingStatus.NEEDS_INPUT,
        "仕訳データ（CSV / TXT）を選択してください" if not state.selected_file else "保存先を選択してください",
        _friendly_guidance(state),
        recognition,
        False,
        bool(state.selected_file),
    )


def _recognition_text(recognition: FileRecognition | None) -> str:
    if recognition is None:
        return "ファイルはまだ選択されていません。"
    if recognition.format is RecognizedFormat.UNKNOWN:
        return "対応している仕訳形式として認識できませんでした。"
    details = [f"{recognition.display_name}を認識しました"]
    if recognition.journal_count is not None:
        details.append(f"{recognition.journal_count}仕訳")
    if recognition.period_start and recognition.period_end:
        details.append(f"{recognition.period_start} - {recognition.period_end}")
    return " / ".join(details)


def _friendly_guidance(state: AppState) -> str:
    if not state.selected_file:
        return "変換する仕訳データ（CSV / TXT）を選択してください。"
    pending = tuple(
        label
        for label, count in (
            (f"科目: {state.pending_account_confirmations}件", state.pending_account_confirmations),
            (f"補助科目: {state.pending_subaccount_confirmations}件", state.pending_subaccount_confirmations),
            (f"税区分: {state.pending_tax_confirmations}件", state.pending_tax_confirmations),
        )
        if count
    )
    if pending:
        details = ("確認が必要な項目があります。", *pending, *state.messages)
        return "\n".join(dict.fromkeys(details))
    if state.messages:
        return "\n".join(dict.fromkeys(state.messages))
    if not state.selected_profile_id or not state.selected_context_file:
        return "初回のみ、設定画面で会社設定とJDL設定を選択してください。"
    if not state.selected_output_file:
        return "変換後のCSVを保存する場所を選択してください。"
    return state.user_message


# "0" means evaluated with no problem; these mean "not judged yet" and say when.
NOT_EVALUATED_FORMAL = "未評価（保存先を選ぶと最終判定します）"
NOT_EVALUATED_REVIEW = "未評価（会社設定の確認を開くと集計します）"
# Yayoi: the JDL tax setting is saved as a PDF draft only. Structure and tax Evidence cannot be judged
# until the Human confirms it; these are NOT "0 problems" and NOT findings.
AWAITING_TAX_CONTEXT = "未評価（JDL税設定の確認が必要）"
NEXT_ACTION_TAX_CONTEXT = "JDL税設定: 設定 →「JDL税設定を確認・変更」で6項目を確認して保存してください（これが済むまで仕訳構成・税のEvidenceは判定されません）"


def _information_text(items) -> str:
    """Field names and journal counts only (部門・生成元・付箋 ... are labels, not accounting values)."""
    return "、".join(f"{field} {count}仕訳" for field, count in items) or "なし"


def _next_actions(state: AppState, queue, summary) -> tuple[str, ...]:
    """What the user does next, per area. Counts only, no accounting values."""
    def status(count: int | None, todo: str) -> str:
        if count is None:
            return "未評価"
        return "完了" if count == 0 else todo.format(count)

    awaiting = bool(queue is not None and getattr(queue, "awaiting_tax_context", False))
    lines = ([NEXT_ACTION_TAX_CONTEXT] if awaiting else []) + [
        f"科目: {status(state.pending_account_confirmations, '{}件の確認が必要')}",
        f"補助科目: {status(state.pending_subaccount_confirmations, '{}件の確認が必要')}",
        ("税区分: " + AWAITING_TAX_CONTEXT) if awaiting else
        f"税区分: {status(queue.tax_human_settings if queue else state.pending_tax_confirmations, '{}件の確認が必要')}",
        f"摘要: {status(queue.description_settings if queue else None, '{}種類の置換確認が必要')}",
        f"取引先: {status(queue.trade_partner_policy_settings if queue else None, '扱いの確認が必要')}",
        ("未対応の仕訳構成: " + AWAITING_TAX_CONTEXT) if awaiting else
        f"未対応の仕訳構成: {status(queue.unsupported_journals if queue else None, '{}仕訳（開発側の実機確認待ち。利用者の操作は不要）')}",
    ]
    if queue is not None and queue.information_pending:
        lines.append(
            "JDLに保持されない情報: " + _information_text(queue.information_pending)
            + "の扱いが未確認です。引継ぎ不要と判断済みの場合も、会社設定の確認画面の「JDLに保持されない情報の扱い」で"
            "意味を記入して保存してください（JDLへは出さず、変換の控えに原本の値を残します。未確認のまま変換はされません）"
        )
    if awaiting and summary is None:
        lines.append("最終判定: 未実行。まずJDL税設定を確認して保存してください（保存先の選択はその後）")
    elif summary is None:
        lines.append("最終判定: 未実行。上の確認が完了していれば、保存先を選ぶと最終判定します")
    elif summary.readiness.value == "READY":
        lines.append("最終判定: 変換できます")
    else:
        lines.append("最終判定: 変換できません。上記と「Formal出力条件未一致」を確認してください")
    return tuple(lines)


def support_diagnostic_text(
    state: AppState,
    app_version: str,
    *,
    build_commit: str = "不明",
    build_identifier: str | None = None,
) -> str:
    """Return a support-ready summary that cannot include accounting values."""
    recognition = state.file_recognition
    summary = state.conversion_summary
    queue = state.review_work_queue
    if queue is not None and (
        queue.source_path != state.selected_file
        or queue.company_setting_id != state.selected_company_setting_id
    ):
        queue = None
    tax_evidence_result = (
        AWAITING_TAX_CONTEXT if queue is not None and queue.awaiting_tax_context else
        "未評価（税の確認が必要）"
        if queue is not None
        and (queue.tax_human_settings or queue.tax_evidence_settings)
        else str(summary.tax_evidence_blocker_count) if summary else NOT_EVALUATED_FORMAL
    )
    awaiting = bool(queue is not None and queue.awaiting_tax_context)
    readiness = "JDL税設定の確認が必要です" if awaiting else present_main_screen(state).status_text
    error_category = (
        "確認が必要"
        if awaiting
        or state.pending_account_confirmations
        or state.pending_subaccount_confirmations
        or state.pending_tax_confirmations
        else "変換条件未対応"
        if readiness == "変換できません"
        else "なし"
    )
    source_format = {
        RecognizedFormat.JDL: "JDL IBEX 出納帳 仕訳CSV（30項目）",
        RecognizedFormat.MONEYFORWARD: "Money Forward 仕訳帳CSV（19項目）",
        RecognizedFormat.YAYOI: "弥生 仕訳データ",
        RecognizedFormat.UNKNOWN: "未対応CSV",
    }.get(recognition.format, "未選択") if recognition else "未選択"
    rows = (
        ("アプリ", app_version),
        ("Build commit", build_commit),
        ("Build identifier", build_identifier or f"{app_version}+unverified"),
        ("入力元", recognition.display_name if recognition else "未選択"),
        ("入力形式", source_format),
        ("仕訳数", str(recognition.journal_count) if recognition and recognition.journal_count is not None else "未確認"),
        ("科目確認", str(state.pending_account_confirmations)),
        ("補助科目確認（設定項目）", str(state.pending_subaccount_confirmations)),
        ("補助科目確認（影響仕訳）", str(queue.subaccount_affected_journals) if queue else NOT_EVALUATED_REVIEW),
        ("補助科目確認（識別子）", (", ".join(queue.subaccount_review_ids) or "なし") if queue else NOT_EVALUATED_REVIEW),
        ("税区分確認", AWAITING_TAX_CONTEXT if awaiting else str(queue.tax_human_settings if queue else state.pending_tax_confirmations)),
        ("税区分（入力で観測）", str(queue.tax_observed) if queue else NOT_EVALUATED_REVIEW),
        ("税区分（実機Evidence待ち）", str(queue.tax_evidence_settings) if queue else NOT_EVALUATED_REVIEW),
        ("税区分（Evidence待ち入力行）", str(queue.tax_evidence_rows) if queue else NOT_EVALUATED_REVIEW),
        ("未対応仕訳構成", AWAITING_TAX_CONTEXT if awaiting else str(summary.unsupported_shape_count if summary else state.unsupported_shape_count)),
        ("税Evidence条件未一致", tax_evidence_result),
        ("取引先保持方針（未確認設定）", str(queue.trade_partner_policy_settings) if queue else NOT_EVALUATED_REVIEW),
        ("取引先情報（未解決仕訳）", str(queue.trade_partner_affected_journals) if queue else NOT_EVALUATED_REVIEW),
        ("取引先情報（未解決入力物理行）", str(queue.trade_partner_affected_rows) if queue else NOT_EVALUATED_REVIEW),
        ("入力optional検出（仕訳）", str(queue.optional_detected_journals) if queue else NOT_EVALUATED_REVIEW),
        ("入力optional未解決（仕訳）", str(queue.optional_affected_journals) if queue else NOT_EVALUATED_REVIEW),
        ("保持方法未確認（formal判定）", str(summary.optional_field_blocker_count) if summary else NOT_EVALUATED_FORMAL),
        ("その他optional未解決（影響仕訳）", str(queue.other_optional_affected_journals) if queue else NOT_EVALUATED_REVIEW),
        ("その他optional未解決（入力物理行）", str(queue.other_optional_affected_rows) if queue else NOT_EVALUATED_REVIEW),
        ("その他optional（Human確認待ち設定）", str(queue.description_settings) if queue else NOT_EVALUATED_REVIEW),
        ("その他optional blocker（未解決件数）", str(queue.other_optional_field_occurrences) if queue else NOT_EVALUATED_REVIEW),
        ("JDLに保持されない情報（扱い未確認）", _information_text(queue.information_pending) if queue else NOT_EVALUATED_REVIEW),
        ("JDLに保持されない情報（扱い確認済み・変換の控えのみ）", _information_text(queue.information_confirmed) if queue else NOT_EVALUATED_REVIEW),
        ("Formal出力条件未一致", str(summary.formal_output_blocker_count) if summary else NOT_EVALUATED_FORMAL),
        ("最終判定（formal）", summary.readiness.value if summary else NOT_EVALUATED_FORMAL),
        ("JDL科目一覧", "設定済み" if state.jdl_master_configured else "未設定"),
        ("JDL科目一覧の状態", state.jdl_master_state),
        ("最終状態", readiness),
        ("分類", error_category),
    )
    details = (
        ("Evidence mismatch詳細:", *summary.tax_evidence_mismatch_details)
        if summary and summary.tax_evidence_mismatch_details
        else ()
    )
    formal_details = (
        ("Formal output blocker詳細:", *summary.formal_output_blocker_details)
        if summary and summary.formal_output_blocker_details
        else ()
    )
    next_actions = ("次の操作:", *(f"- {line}" for line in _next_actions(state, queue, summary)))
    return "会計データ変換 サポート診断\n" + "\n".join(
        f"{label}: {value}" for label, value in rows
    ) + ("\n" + "\n".join(details) if details else "") + (
        "\n" + "\n".join(formal_details) if formal_details else ""
    ) + "\n" + "\n".join(next_actions)
