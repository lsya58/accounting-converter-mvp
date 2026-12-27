from __future__ import annotations

from collections import Counter
from dataclasses import replace
from html import escape
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from accounting_converter.application.company_mapping_update import (
    PARENT_ONLY_SELECTION,
)
from accounting_converter.application.company_review_state import (
    build_company_review_work_queue,
)
from accounting_converter.application.description_replacement import (
    replacement_is_valid,
)
from accounting_converter.application.moneyforward_description_replacement import (
    description_issues,
    description_replacement_candidate,
    observed_jdl_description,
    recommended_description_replacement,
    unsafe_description_positions,
)
from accounting_converter.application.jdl_migration_review import (
    JdlMigrationReviewError,
)
from accounting_converter.domain.mapping import SubaccountPolicy
from accounting_converter.adapters.output.jdl import (
    JdlContextConfirmationState,
    JdlContextProvenance,
    JdlInputTaxCreditMethod,
    JdlSimplifiedBusinessCategory,
    JdlTaxRounding,
    JdlTaxationMethod,
)
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
from accounting_converter.ui.controllers import AccountingConverterController
from accounting_converter.ui.output_conflicts import conversion_output_paths, refusal_message
from accounting_converter.ui.view_models import (
    AppState,
    RecognizedFormat,
    present_main_screen,
    support_diagnostic_text,
    TaxContextSaveStatus,
    UserFacingStatus,
)
from accounting_converter.application.build_identity import current_build_identity
from accounting_converter.infrastructure.local_diagnostic_log import (
    log_local_exception,
)

from accounting_converter.ui import home_view as hv
from accounting_converter.ui import mapping_review_view as mv
from accounting_converter.ui import settings_view as sv
from accounting_converter.ui import freee_trial_view as fv

from . import components as ui
from .bulk_review import BulkCandidateDialog, DescriptionRulesDialog
from .file_dialogs import choose_new_file
from .roundtrip_card import RoundTripCard
from .freee_trial_dialog import FreeeTrialDiagnosisDialog
from .jdl_account_registration_dialog import JdlAccountRegistrationDialog
from .sample_mf_jdl_dialog import SampleMfJdlDialog
from .journal_conversion_dialog import JournalConversionDialog
from .flow_parts import show_notice
from .navigation import NavigationRail
from .pages import scroll_page
from .pages.home import HomePage
from .pages.mapping_review import MappingReviewPanel
from .pages.settings import SettingsPage
from .resolution_center import ResolutionPanel, VoucherSplitApprovalDialog, report_company_name, report_source_label
from .review_layout import (
    CollapsibleSection,
    app_settings,
    checkbox_cell,
    count_item,
    dense_table,
    column_content_width,
    grow_column_to_fit,
    remembered_toggle,
    stretch_with_floor,
    text_item,
)
from .theme import COLORS, OWNER_VISUALS, pill_style, status_visual
from accounting_converter.application.review_bulk import (
    account_bulk_row,
    duplicate_name_note,
    description_rules,
    subaccount_bulk_row,
)
from accounting_converter.application.opening_balance_check import ACKNOWLEDGE_TEXT as OPENING_ACKNOWLEDGE_TEXT

from .widgets import CsvDropZone, WheelSafeComboBox, scrolling_dialog_body, size_to_body

CHOOSE_PLEASE = "選んでください"
# 「JDLへの取り込み方」（パイロット下見 2026-12-07 の JDL IBEX 出納帳 35.5 の画面に合わせた）
JDL_IMPORT_HELP = (
    "1. JDL で、取り込み先の会社を開きます（会社名と会計期間を確かめます）。\n"
    "2. メニューの「データ管理・選択」から「CSV入力」を開き、② で作ったファイルを選びます。\n"
    "3. 「出納帳ファイルを退避しますか」と聞かれたら、退避します。"
    "この会社だけのバックアップになります（顧問先の一覧が出る「退避」画面を別に開く必要はありません）。\n"
    "4. 件数を確かめてから実行します。\n"
    "5. 取り込んだら「JDLと見比べる確認表を作る（印刷用）」を印刷し、JDL の集計と件数・金額を見比べます。\n\n"
    "画面の言葉がこの説明と違うときや、エラーが出たとき、一部だけ入ったかもしれないときは、"
    "続けて取り込まずにご連絡ください（3 で退避したデータに戻せます）。"
)
NO_SUBACCOUNT_NEEDED = "この科目には補助科目がないので、選ぶ必要はありません"
CLIENT_NAME_LABEL = "顧問先の名前（このアプリの中だけで使います）"
PDF_BUTTON_LABEL = "科目一覧PDFを選ぶ…"
PDF_HOW_TO = ("科目一覧PDFの作り方: JDLの「科目設定・残高入力」で「科目印刷」を押し、"
              "プリンターに「Microsoft Print to PDF」を選んで保存します。")
SAME_NAME_STATUS = "名前が同じ（確認してください）"
UNDECIDED_STATUS = "決めてください"
DUPLICATE_UNDECIDED_STATUS = "決めてください（同じ名前の科目が2つ以上あります）"
MANUFACTURING_STATUS = "製造原価の科目です（確認してください）"


def keyed_target_code(value) -> str:
    """名前が重なる JDL 科目は「7651 消耗品費」の形で来る（PR 155）。そのときだけコードを返す（ほかは空）."""
    import re

    match = re.match(r"^(\d+) \S", value) if isinstance(value, str) else None
    return match.group(1) if match else ""


def target_label(value: str) -> str:
    """一覧の表示: キーの科目は名前をそのまま使い（コードを二重にしない）、製造原価なら〔製造原価〕を付ける.
    区分の判定は製品化の is_manufacturing_cost_account をそのまま使う（画面では判定しない）."""
    from accounting_converter.application.moneyforward_tax_excluded_evidence import is_manufacturing_cost_account

    code = keyed_target_code(value)
    return f"{value}〔製造原価〕" if code and is_manufacturing_cost_account(code) else value


def has_same_name_candidate(item) -> bool:
    """表示だけの区分: 名前が同じ候補が対応先の一覧にあり、最初から選ばれている行（確認のチェックは人が付ける）."""
    return bool(getattr(item, "exact_candidate", None)) and item.exact_candidate in getattr(item, "available_targets", ())


def save_label(confirmed: int) -> str:
    """保存ボタン: 0件のとき押せない理由が分かる言い方にする."""
    return f"確認した科目を保存（いま{confirmed}件）"


def _same_account_name(source, target) -> bool:
    """元の科目と選ばれている対応先が、コードを除いて同じ名前か（「7311 消耗品費」と「消耗品費」は同じ）."""
    if not isinstance(source, str) or not isinstance(target, str):
        return False
    from accounting_converter.application.conversion_check import account_name

    return bool(account_name(source)) and account_name(source) == account_name(target)


def _restore_dialog_geometry(
    dialog: QDialog,
    settings_key: str,
    *,
    width_ratio: float,
    height_ratio: float,
) -> None:
    """Restore a dialog inside a currently available screen."""
    settings = app_settings()
    saved_geometry = settings.value(settings_key)
    if saved_geometry is not None:
        dialog.restoreGeometry(saved_geometry)
    screen = dialog.screen() or QApplication.primaryScreen()
    if screen is None:
        return
    available = screen.availableGeometry()
    frame = dialog.frameGeometry()
    if saved_geometry is None:
        dialog.resize(
            max(dialog.minimumWidth(), int(available.width() * width_ratio)),
            max(dialog.minimumHeight(), int(available.height() * height_ratio)),
        )
        frame = dialog.frameGeometry()
    if not available.contains(frame):
        width = min(max(dialog.minimumWidth(), frame.width()), available.width())
        height = min(max(dialog.minimumHeight(), frame.height()), available.height())
        left = min(max(frame.left(), available.left()), available.right() - width + 1)
        top = min(max(frame.top(), available.top()), available.bottom() - height + 1)
        dialog.setGeometry(left, top, width, height)


def _wide_screen(min_width: int = 1200) -> bool:
    """作業領域が広いか（論理ピクセル）。狭い画面では、右側の「候補と根拠」を最初は閉じておく（選んだら覚える）."""
    screen = QApplication.primaryScreen()
    return screen is None or screen.availableGeometry().width() >= min_width


def fit_window_to_screen(window) -> None:
    """最初の表示で、窓（枠・タイトルバー込み）を作業領域に収める.

    150% 表示などで 1280×800 の窓がタスクバーの下に隠れていた（パイロット下見 2026-12-07）。
    画面が最小サイズより小さいときは最小サイズも下げる（widgets.fit_to_screen）。
    """
    from .widgets import fit_to_screen

    fit_to_screen(window)


class AccountingConverterMainWindow(QMainWindow):
    """Left navigation + pages (Phase 3A, docs/development/ui_ux_renewal_plan.md 2).

    The existing widgets and handlers are kept as they were and only placed on pages: the company and the source
    live in the controller's AppState (one state for every page), so switching pages never loses them and never
    reads or writes a setting. The home page's Yayoi counts come from a read-only background diagnosis
    (controller.home_yayoi_overview) whose result is shown only if its request key still matches the screen."""

    def __init__(self, controller: AccountingConverterController | None = None) -> None:
        super().__init__()
        self.controller = controller or AccountingConverterController()
        self.profile_ids: list[str] = []
        self.setWindowTitle("仕訳コンバーター")
        self.resize(1280, 800)
        self.setMinimumSize(1024, 700)
        self.home_task = ui.BackgroundTask(self)
        self.home_task.finished.connect(self._on_home_finished)
        self.home_task.failed.connect(self._on_home_failed)
        self.home_task.busy_changed.connect(lambda _busy: self._render_home())
        self._home_result: tuple | None = None      # (request key, overview)
        self._home_error: tuple | None = None       # (request key, message)
        self._home_pending = False
        self.reasons_task = ui.BackgroundTask(self)
        self.reasons_task.finished.connect(self._on_reasons_finished)
        self.reasons_task.failed.connect(self._on_reasons_failed)
        self.reasons_task.busy_changed.connect(lambda _busy: self._render_reasons_state())
        self._reasons_key = None                    # request key of the report the panel shows
        self._reasons_error_key = None              # request key whose diagnosis failed (the error stays shown)
        self._reasons_pending = False
        self.mapping_task = ui.BackgroundTask(self)  # 対応の確認 (read-only review of the selected company + source)
        self.mapping_task.finished.connect(self._on_mapping_finished)
        self.mapping_task.failed.connect(self._on_mapping_failed)
        self.mapping_task.busy_changed.connect(lambda _busy: self._render_mapping_state())
        self._mapping_key = None                    # request key of the review the panel shows
        self._mapping_pending = False
        self._settings_stale = True                 # the settings page is rebuilt when it is shown / after a change
        self._build()
        self.controller.load_profiles()
        self._render(self.controller.load_company_settings())

    # ------------------------------------------------------------------ layout: navigation + pages
    def _build(self) -> None:
        root = QWidget()
        root.setObjectName("appRoot")
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.nav = NavigationRail(hv.NAV_ITEMS, self, compact_items=hv.NAV_COMPACT, pending_mark=hv.NAV_PENDING_MARK,
                                  sections=hv.NAV_SECTIONS)
        row.addWidget(self.nav)
        right = QWidget()
        right.setObjectName("page")
        column = QVBoxLayout(right)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        row.addWidget(right, 1)
        self.setCentralWidget(root)

        # Context bar (every page): which company and which source the pages work on.
        context = QFrame()
        context.setObjectName("contextBar")
        context.setAccessibleName("作業中の会社と仕訳データ")
        bar = QHBoxLayout(context)
        bar.setContentsMargins(24, 10, 24, 10)
        bar.setSpacing(12)
        company_caption = QLabel("会社")
        company_caption.setObjectName("metricLabel")
        self.company_combo = QComboBox()
        self.company_combo.setPlaceholderText("会社設定を選択")
        self.company_combo.setAccessibleName("作業する会社")
        self.company_combo.setMinimumContentsLength(16)
        self.company_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.company_combo.currentIndexChanged.connect(self._select_company)
        company_caption.setBuddy(self.company_combo)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        self.context_file_label = QLabel("仕訳データ: 未選択")
        self.context_file_label.setObjectName("sectionTitle")
        self.context_file_label.setAccessibleName("作業中の仕訳データ")
        self.subtitle = QLabel("顧問先の仕訳を、事務所の会計ソフトに取り込めるファイルにします（元のファイルは変えません）")
        self.subtitle.setObjectName("subtitle")
        self.subtitle.setWordWrap(True)
        texts.addWidget(self.context_file_label)
        texts.addWidget(self.subtitle)
        bar.addWidget(company_caption)
        bar.addWidget(self.company_combo)
        bar.addLayout(texts, 1)
        column.addWidget(context)

        # ナビの「更新を確認」と、新しい版のお知らせ（モーダル）。更新は「更新する」を選んだときだけ（update_panel.py）
        from accounting_converter.ui_qt.update_panel import install_update_ui

        install_update_ui(self, self.nav)

        self.stack = QStackedWidget()
        self.stack.setAccessibleName("ページ")
        column.addWidget(self.stack, 1)
        self.pages: dict[str, QWidget] = {}

        # ホーム
        self.home_page = HomePage()
        self.home_page.navigate.connect(self.show_page)
        self.home_page.sample_requested.connect(self.open_sample_conversion)
        self.home_page.sample_mf_jdl_requested.connect(self.open_sample_mf_jdl)
        self.home_page.readiness_requested.connect(self.open_client_readiness)
        self.home_page.monthly_requested.connect(self.start_monthly_import)
        self.home_page.client_month_requested.connect(self.start_client_month)
        self.home_page.refresh_requested.connect(lambda: self._start_home_overview(force=True))
        self._add_page(hv.NAV_HOME, self.home_page)

        # データ取込
        scroll, layout = scroll_page(
            "① ファイルを入れる", "顧問先の会計ソフトから出力した仕訳データ（CSV / TXT）を選びます。形式は中身から判定し、元のファイルは変更しません。",
            name="importContent")
        file_card, file_layout = self._card("仕訳データを選ぶ（CSV / TXT）")
        self.drop_zone = CsvDropZone()
        self.drop_zone.choose_button.setToolTip("仕訳データのファイルを選びます（Ctrl+O）")
        self.drop_zone.choose_button.setAccessibleName("仕訳データのファイルを選ぶ")
        self.drop_zone.choose_button.clicked.connect(self._choose_input)
        self.drop_zone.file_selected.connect(self._select_input)
        self.drop_zone.rejected.connect(self._show_drop_error)
        file_layout.addWidget(self.drop_zone)
        layout.addWidget(file_card)
        self.recognition_card, recognition_layout = self._card("認識結果")
        self.file_name_label = QLabel("ファイルはまだ選択されていません")
        self.file_name_label.setObjectName("sectionTitle")
        self.recognition_label = QLabel("")
        self.recognition_label.setObjectName("muted")
        self.recognition_label.setWordWrap(True)
        recognition_layout.addWidget(self.file_name_label)
        recognition_layout.addWidget(self.recognition_label)
        self.recognition_card.setObjectName("recognitionPanel")  # inset panel, not a nested card
        self.recognition_card.hide()
        file_layout.addWidget(self.recognition_card)
        self.import_scope_label = ui.WrappingLabel("対応範囲\n" + "\n".join(f"・{line}" for line in fv.SCOPE_LINES))
        self.import_scope_label.setObjectName("muted")
        self.import_scope_label.setAccessibleName("対応範囲")
        file_layout.addWidget(self.import_scope_label)
        # freee: an independent trial path (E5A). It never selects the file in the main flow, never selects or
        # touches a company setting and never enables any output.
        freee_card, freee_layout = self._card(f"freee会計の仕訳帳CSV（{fv.TRIAL_BADGE}）")
        freee_card.setAccessibleName(f"freee会計（{fv.TRIAL_BADGE}）")
        self.freee_trial_card = freee_card
        self.freee_trial_note = ui.WrappingLabel(fv.TRIAL_NOTE + "\n" + fv.PARSED_IS_NOT_READY)
        self.freee_trial_note.setObjectName("muted")
        freee_layout.addWidget(self.freee_trial_note)
        freee_row = QHBoxLayout()
        self.freee_trial_button = ui.make_button(
            "freeeの仕訳帳CSVを試験診断する…",
            description="freeeの仕訳帳CSV（新CSV・旧CSV）を選び、読み取りの診断結果を表示します（保存・出力しません）")
        self.freee_trial_button.clicked.connect(self._choose_freee_trial)
        freee_row.addWidget(self.freee_trial_button)
        freee_row.addStretch(1)
        freee_layout.addLayout(freee_row)
        self.freee_trial_message = ui.MessageBar()
        freee_layout.addWidget(self.freee_trial_message)
        layout.addWidget(freee_card)
        # 他の会計ソフト向け（弥生・JDL・freee → freee・MF・JDL、試行版）: an independent dialog; the main flow is untouched.
        convert_card, convert_layout = self._card("他の会計ソフト向けに変換（試行版）")
        self.journal_conversion_card = convert_card
        convert_note = ui.WrappingLabel(
            "弥生・JDL・freee の仕訳を、freee・MF・JDL の取込用CSVにします。会社設定・承認は変更しません。"
            "MF の仕訳は、この上の「仕訳データを選ぶ」から JDL へ変換します。")
        convert_note.setObjectName("muted")
        convert_layout.addWidget(convert_note)
        convert_row = QHBoxLayout()
        self.journal_conversion_button = ui.make_button(
            "freee・MF・JDL 向けに変換する…", description="弥生・JDL・freee の仕訳を freee・MF・JDL の取込用CSVにする画面を開きます")
        self.journal_conversion_button.clicked.connect(self.open_journal_conversion)
        convert_row.addWidget(self.journal_conversion_button)
        convert_row.addStretch(1)
        convert_layout.addLayout(convert_row)
        layout.addWidget(convert_card)
        # JDL に科目・補助を追加する準備と照合: an independent dialog; JDL and the conversion are untouched.
        registration_card, registration_layout = self._card("JDL に科目・補助を追加する（準備と照合）")
        registration_note = ui.WrappingLabel(
            "顧問先の科目が JDL に無いとき、追加の予定表と入力手順書を作り、追加後に科目一覧PDFで照合します。")
        registration_note.setObjectName("muted")
        registration_layout.addWidget(registration_note)
        registration_row = QHBoxLayout()
        self.jdl_account_registration_button = ui.make_button(
            "JDL への科目追加を準備する…", description="追加の予定表・入力手順書を作り、追加後に照合する画面を開きます")
        self.jdl_account_registration_button.clicked.connect(self.open_jdl_account_registration)
        registration_row.addWidget(self.jdl_account_registration_button)
        registration_row.addStretch(1)
        registration_layout.addLayout(registration_row)
        layout.addWidget(registration_card)
        next_row = QHBoxLayout()
        next_row.addStretch(1)
        self.import_next_button = ui.make_button(
            "詳しい点検を開く", description="読み込んだ仕訳データの実行前チェックの結果を表示します")
        self.import_next_button.clicked.connect(lambda _checked=False: self.show_page(hv.NAV_DIAGNOSIS))
        next_row.addWidget(self.import_next_button)
        layout.addLayout(next_row)
        layout.addStretch(1)
        self._add_page(hv.NAV_IMPORT, scroll)

        # 変換診断
        scroll, layout = scroll_page(
            "詳しい点検", "実行前チェックの結果です。表示しても設定・承認は変わりません。", name="diagnosisContent")
        overview = QGridLayout()
        overview.setHorizontalSpacing(12)
        overview.setVerticalSpacing(12)
        self.metric_source = self._metric_tile("入力元")
        self.metric_format = self._metric_tile("読み込んだ形式")
        self.metric_company = self._metric_tile("会社設定")
        self.metric_check = self._metric_tile("実行前チェック")
        for index, (tile, _value, _hint) in enumerate(
            (self.metric_source, self.metric_format, self.metric_company, self.metric_check)
        ):
            overview.addWidget(tile, 0, index)
        layout.addLayout(overview)
        status_card, status_layout = self._card("実行前チェック")
        status_row = QHBoxLayout()
        self.status_title = QLabel("仕訳データ（CSV / TXT）を選択してください")
        self.status_title.setObjectName("statusTitle")
        self.status_title.setWordWrap(True)
        self.status_badge = QLabel("未準備")
        self.status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_badge.setContentsMargins(10, 5, 10, 5)
        status_row.addWidget(self.status_title, 1)
        status_row.addWidget(self.status_badge)
        self.status_detail = QLabel("変換する仕訳データ（CSV / TXT）を選択してください。")
        self.status_detail.setObjectName("muted")
        self.status_detail.setWordWrap(True)
        # Owners of what still blocks conversion, as labelled pills (not color alone).
        self.owner_row = QHBoxLayout()
        self.owner_row.setSpacing(8)
        self.owner_pills: dict[str, QLabel] = {}
        for owner in ("READY", "HUMAN", "SYSTEM_EVIDENCE", "SYSTEM_IMPLEMENTATION"):
            pill = QLabel()
            pill.setObjectName("pill")
            pill.hide()
            self.owner_pills[owner] = pill
            self.owner_row.addWidget(pill)
        self.owner_row.addStretch(1)
        action_row = QHBoxLayout()
        self.copy_guidance_button = QPushButton("確認項目をコピー")
        self.copy_guidance_button.clicked.connect(self._copy_guidance)
        self.copy_diagnostics_button = QPushButton("診断情報をコピー")
        self.copy_diagnostics_button.clicked.connect(self._copy_diagnostics)
        action_row.addStretch(1)
        action_row.addWidget(self.copy_guidance_button)
        action_row.addWidget(self.copy_diagnostics_button)
        self.readiness_scope_label = QLabel("理由別の診断（変換の準備状況）は弥生のデータで使えます。")
        self.readiness_scope_label.setObjectName("muted")
        self.readiness_scope_label.setWordWrap(True)
        status_layout.addLayout(status_row)
        status_layout.addLayout(self.owner_row)
        status_layout.addWidget(self.status_detail)
        status_layout.addLayout(action_row)
        status_layout.addWidget(self.readiness_scope_label)
        layout.addWidget(status_card)
        # 変換の準備状況 (reason by reason), shown on the page itself: the same panel as the dialog, loaded in the
        # background (read-only). Its buttons open the existing screens; nothing is saved by viewing.
        self.reasons_card, reasons_layout = self._card("変換できない理由と担当（理由別）")
        self.reasons_mode = ui.ModeBanner("view", "保存済みの設定による正式な判定です。各項目のボタンは既存の確認画面を開きます。")
        reasons_layout.addWidget(self.reasons_mode)
        self.reasons_message = ui.MessageBar()
        reasons_layout.addWidget(self.reasons_message)
        self.reasons_panel = ResolutionPanel(self._reason_can_do)
        self.reasons_panel.setMinimumHeight(560)
        # On the page the list sits above the detail (the page is narrower than the dialog): the detail keeps the
        # full width, so nothing is clipped and nothing scrolls sideways at 1024 px.
        self.reasons_panel.splitter.setOrientation(Qt.Orientation.Vertical)
        self.reasons_panel.splitter.setSizes([180, 380])
        self.reasons_panel.item_list.setMinimumHeight(120)
        self.reasons_panel.action_button.setAccessibleName("選んだ理由の対応画面を開く")
        self.reasons_panel.action_requested.connect(self._reason_action)
        self.reasons_panel.compare_requested.connect(self._reason_compare)
        reasons_layout.addWidget(self.reasons_panel, 1)
        reasons_footer = QHBoxLayout()
        reasons_footer.addWidget(self.reasons_panel.action_button)
        reasons_footer.addStretch(1)
        self.reasons_to_output = ui.make_button(
            "③ 取込ファイルを作るへ（変換できる仕訳だけ出力）", "subtle", description="③ 取込ファイルを作る ページを表示します（ページの切り替えのみ）")
        self.reasons_to_output.clicked.connect(lambda _checked=False: self.show_page(hv.NAV_OUTPUT))
        self.reasons_to_review = ui.make_button(
            "② 科目を合わせるへ（税理士の判断・未移行）", "subtle", description="② 科目を合わせる ページを表示します（ページの切り替えのみ）")
        self.reasons_to_review.clicked.connect(lambda _checked=False: self.show_page(hv.NAV_REVIEW))
        self.reasons_refresh_button = ui.make_button(
            "理由別の診断をやり直す", description="保存済みの設定で正式診断をやり直します（保存しません）")
        self.reasons_refresh_button.clicked.connect(lambda _checked=False: self._start_reasons(force=True))
        reasons_footer.addWidget(self.reasons_refresh_button)
        reasons_layout.addLayout(reasons_footer)
        links = QHBoxLayout()                        # a second row: the page stays inside 1024 px at every scale
        links.addStretch(1)
        links.addWidget(self.reasons_to_output)
        links.addWidget(self.reasons_to_review)
        reasons_layout.addLayout(links)
        layout.addWidget(self.reasons_card, 1)
        self._add_page(hv.NAV_DIAGNOSIS, scroll)

        # 要確認
        scroll, layout = scroll_page(
            "② 科目を合わせる（顧問先の科目を、事務所の科目に合わせる）", "人の確認が必要な項目を開きます。保存を伴う確認は、各画面の確認ダイアログでだけ保存します。",
            name="reviewContent")
        self.review_counts_label = QLabel()
        self.review_counts_label.setObjectName("muted")
        self.review_counts_label.setWordWrap(True)
        self.review_counts_label.setAccessibleName("要確認の件数（単位つき）")
        layout.addWidget(self.review_counts_label)
        mapping_card, mapping_layout = self._card("対応の確認（科目・補助科目・税区分・摘要）")
        self.review_status_label = QLabel()
        self.review_status_label.setWordWrap(True)
        mapping_layout.addWidget(self.review_status_label)
        mapping_row = QHBoxLayout()
        self.settings_action = QPushButton("② 顧問先の科目を、事務所の科目に合わせる")
        self.settings_action.setObjectName("primaryButton")
        self.settings_action.clicked.connect(self._confirm_current_csv)
        mapping_row.addWidget(self.settings_action)
        mapping_row.addStretch(1)
        self.review_to_diagnosis = ui.make_button(
            "詳しい点検へ（理由別）", "subtle", description="詳しい点検のページを表示します（ページの切り替えのみ。保存しません）")
        self.review_to_diagnosis.clicked.connect(lambda _checked=False: self.show_page(hv.NAV_DIAGNOSIS))
        mapping_row.addWidget(self.review_to_diagnosis)
        mapping_layout.addLayout(mapping_row)
        # 対応の確認 on the page (Phase 3C-2): the same review the confirmation screens use, shown read-only and loaded
        # in the background. Its buttons open the existing screens directly (no intermediate dialog).
        self.mapping_panel = MappingReviewPanel()
        self.mapping_panel.open_group.connect(self._open_mapping_group)
        self.mapping_panel.reload_requested.connect(lambda: self._start_mapping(force=True))
        mapping_layout.addWidget(self.mapping_panel)
        layout.addWidget(mapping_card)
        decision_card, decision_layout = self._card("税理士の判断・未移行の仕訳（弥生）")
        self.decision_status_label = QLabel()
        self.decision_status_label.setObjectName("muted")
        self.decision_status_label.setWordWrap(True)
        decision_layout.addWidget(self.decision_status_label)
        decision_row = QHBoxLayout()
        self.migration_status_button = ui.make_button(
            "税理士の判断・未移行の仕訳を開く…",
            description="承認待ちの項目の試算と、未移行の仕訳の一覧を表示します（閲覧・試算のみ。承認の記録は画面ではできず、開発側で記録します）")
        self.migration_status_button.clicked.connect(self._open_migration_status)
        decision_row.addWidget(self.migration_status_button)
        decision_row.addStretch(1)
        decision_layout.addLayout(decision_row)
        layout.addWidget(decision_card)
        layout.addStretch(1)
        self._add_page(hv.NAV_REVIEW, scroll)

        # 出力・照合
        scroll, layout = scroll_page(
            "③ 取込ファイルを作る（JDLに取り込むファイルを作り、取り込み後に照合する）", "JDL用CSVを作成します。作成前に確認画面を表示し、既存のファイルは上書きしません。", name="outputContent")
        self.output_message = ui.MessageBar()    # 毎月の取込で、自動で決めた保存先を知らせる
        layout.addWidget(self.output_message)
        # D4: 「保存先を選ぶ → 作る」を1枚のカードで上から順に。押せない理由はボタンの横に1行で
        convert_card, convert_layout = self._card("JDLに取り込むファイルを作る")
        output_step = QLabel("1. 保存先を選ぶ")
        output_step.setObjectName("stepHeading")
        convert_layout.addWidget(output_step)
        output_row = QHBoxLayout()
        self.output_label = QLabel("保存先はまだ選択されていません")
        self.output_label.setWordWrap(True)
        output_button = ui.make_button("保存先を選ぶ…", description="JDL用CSVの保存先を選びます（ファイルはまだ作成しません）")
        output_button.clicked.connect(self._choose_output)
        output_row.addWidget(self.output_label, 1)
        output_row.addWidget(output_button)
        convert_layout.addLayout(output_row)
        make_step = QLabel("2. ファイルを作る")
        make_step.setObjectName("stepHeading")
        convert_layout.addWidget(make_step)
        self.output_status_label = QLabel()
        self.output_status_label.setWordWrap(True)
        convert_layout.addWidget(self.output_status_label)
        # MF→JDL: 開始残高の仕訳かもしれない仕訳があるときだけ出す。その回だけ有効で、保存しない（全体レビュー 2026-12-08）
        self.opening_balance_check = QCheckBox(OPENING_ACKNOWLEDGE_TEXT)
        self.opening_balance_check.setVisible(False)
        self.opening_balance_check.setToolTip(
            "JDL に期首残高をまだ入れておらず、この仕訳で入れる場合などに選びます。"
            "期首残高を入れてあるなら、この仕訳を除いた CSV を使ってください。")
        self.opening_balance_check.toggled.connect(self._opening_balance_toggled)
        convert_layout.addWidget(self.opening_balance_check)
        convert_row = QHBoxLayout()
        self.ready_only_button = ui.make_button(
            "変換できる仕訳だけを出力…",
            description="弥生のデータで、変換できる仕訳だけを出力します（3つの了承と確認者名の入力が必要です）")
        self.ready_only_button.clicked.connect(self._open_ready_only)
        self.convert_button = QPushButton("③ JDLに取り込むファイルを作る")
        self.convert_button.setObjectName("primaryButton")
        self.convert_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.convert_button.setAccessibleName("③ JDLに取り込むファイルを作る（全件）")
        self.convert_button.clicked.connect(self._convert)
        self.convert_reason_label = QLabel()
        self.convert_reason_label.setObjectName("muted")
        self.convert_reason_label.setWordWrap(True)
        # 押せない理由は、ボタンの並びの上に1行で（ボタンの間に挟むと細長く折り返して読めない。疑似体験2回目）
        self.stops_button = ui.make_button(
            "作れない仕訳の一覧を見る", "secondary",
            description="このアプリでは作れない仕訳を、日付・金額・理由つきで並べます（印刷できます。何も保存しません）")
        self.stops_button.clicked.connect(lambda _checked=False: self.open_month_stops())
        self.stops_button.hide()
        convert_row.addWidget(self.stops_button)
        convert_row.addWidget(self.ready_only_button)
        convert_row.addStretch(1)
        convert_row.addWidget(self.convert_button)
        convert_layout.addWidget(self.convert_reason_label)
        convert_layout.addLayout(convert_row)
        self.mf_ready_only_button = ui.make_button(
            "止まった仕訳を外して、残りだけで作る…",
            description="作れない仕訳を1件ずつ確かめて外し、残りだけで JDL に取り込むファイルを作ります。"
                        "外した仕訳は、JDL に手で入力する一覧（印刷用）にします")
        self.mf_ready_only_button.clicked.connect(self._open_mf_ready_only)
        self.mf_ready_only_button.setVisible(False)
        convert_row.insertWidget(3, self.mf_ready_only_button)   # 全件を作れないときは、これが次に押すボタン（③の手前）
        self.ready_only_scope_label = QLabel("変換できる仕訳だけの出力は弥生と Money Forward のデータで使えます。")
        self.ready_only_scope_label.setObjectName("muted")
        self.ready_only_scope_label.setWordWrap(True)
        convert_layout.addWidget(self.ready_only_scope_label)
        layout.addWidget(convert_card)
        # JDL往復照合 (Phase 1: 弥生インポート形式 only; read-only, existing check, no acceptance / approval)
        self.roundtrip_card = RoundTripCard(
            self.controller, base_key=self.roundtrip_request_key, selection=self._roundtrip_selection,
            lock_selection=lambda locked: self.company_combo.setEnabled(not locked))
        self.runs_card, runs_layout = self._card("変換できる仕訳だけの出力（この元データ）")
        self.runs_message = QLabel()
        self.runs_message.setObjectName("muted")
        self.runs_message.setWordWrap(True)
        runs_layout.addWidget(self.runs_message)
        self.runs_box = QVBoxLayout()
        self.runs_box.setSpacing(8)
        runs_layout.addLayout(self.runs_box)
        self.run_cards: list = []
        self.runs_note = QLabel(
            "「現在の正式診断との照合」はこの画面で毎回確認します（保存しません）。「実機での確認」はこの出力と同じ内容"
            "（SHA-256）について記録された実機の結果だけを表示し、似た名前の別の出力の結果は使いません。"
            "部分集合照合はそのCSV自体をJDLへ取り込んだ確認（実機E2E）ではありません。")
        self.runs_note.setObjectName("muted")
        self.runs_note.setWordWrap(True)
        runs_layout.addWidget(CollapsibleSection("この一覧の見方（確かめ方の詳しい説明）", self.runs_note))
        self.runs_card.hide()
        layout.addWidget(self.runs_card)
        self.result_card, result_layout = self._card("変換結果")
        self.result_label = QLabel()
        self.result_label.setWordWrap(True)
        result_layout.addWidget(self.result_label)
        self.work_saved_label = QLabel()
        self.work_saved_label.setWordWrap(True)
        self.work_saved_label.hide()
        result_layout.addWidget(self.work_saved_label)
        result_actions = QHBoxLayout()
        open_button = QPushButton("保存先を開く")
        open_button.clicked.connect(self._open_output_folder)
        help_button = QPushButton("JDLへの取り込み方")
        help_button.clicked.connect(self._show_jdl_help)
        report_button = QPushButton("検証レポート")
        report_button.clicked.connect(self._show_report)
        self.check_sheet_button = QPushButton("JDLと見比べる確認表を作る（印刷用）")
        self.check_sheet_button.setToolTip(
            "保存したファイルの仕訳の数・貸借の合計・税区分ごとの金額を1枚にまとめ、JDL の集計と見比べる欄をつけます"
            "（保存したファイルと同じフォルダに作ります。外へは送りません）")
        self.check_sheet_button.clicked.connect(self._make_check_sheet)
        self.check_sheet_button.hide()
        result_actions.addWidget(open_button)
        result_actions.addWidget(self.check_sheet_button)
        result_actions.addStretch(1)
        result_actions.addWidget(help_button)
        result_actions.addWidget(report_button)
        result_layout.addLayout(result_actions)
        self.result_card.hide()
        layout.addWidget(self.result_card)
        # 照合は取り込んだあとに使う。変換結果・確認表・取り込み方のボタンより下に置く（下見で、大きな空の照合欄の
        # 下にボタンが隠れていた）
        layout.addWidget(self.roundtrip_card)
        layout.addStretch(1)
        self._add_page(hv.NAV_OUTPUT, scroll)

        # 設定 (Phase 3C-1): the selected company's settings in six sections, view only. Each button opens the
        # existing screen for that setting directly; they save only on their own confirmation.
        self.settings_page = SettingsPage()
        self.settings_page.action_requested.connect(self._settings_action)
        self.settings_page.diagnosis_requested.connect(lambda: self.show_page(hv.NAV_DIAGNOSIS))
        self.settings_page.legacy_requested.connect(self._open_settings)
        self.settings_button = self.settings_page.legacy_button
        self._add_page(hv.NAV_SETTINGS, self.settings_page)

        self.nav.current_changed.connect(self._on_page_changed)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self._choose_input)
        QShortcut(QKeySequence("F5"), self, activated=lambda: self._start_home_overview(force=True))
        self.nav.set_current(hv.NAV_HOME)

    def _add_page(self, key: str, widget: QWidget) -> None:
        self.pages[key] = widget
        self.stack.addWidget(widget)

    def show_page(self, key: str) -> None:
        """Switch the visible page (view only: nothing is read, diagnosed or saved by switching)."""
        if key == "new_client":             # 「新しい顧問先を登録する」: 会社を追加 → JDL税設定 → 今月のファイル を続けて
            self.start_new_client()
            return
        if key == hv.CLIENT_MONTH:          # 顧問先が1件だけ: その行の「今月分を取り込む」と同じ
            companies = self.controller.state.companies
            if len(companies) == 1:
                self.start_client_month(companies[0].company_setting_id)
            return
        if key == hv.CLIENT_LIST:           # 顧問先が2件以上: 一覧の最初の「今月分を取り込む」へ
            buttons = list(self.home_page.client_buttons.values())
            if buttons:
                buttons[0].setFocus()
            return
        if key == "questions":              # 「質問に答える」: 1問ずつの質問カード（MF→JDL）
            self.open_question_flow()
            return
        if key == "stops":                  # 「作れない仕訳の一覧を見る」: ページではなく一覧の窓を開く
            self.open_month_stops()
            return
        if key == "ready_only":             # 「N件を外して、残りで作る」: 1件ずつ確かめる窓（製品化）
            self._open_mf_ready_only()
            return
        if key == "manual_list":            # 「手で入力する仕訳の一覧を開く」: 作ったときの HTML を開く
            partial = hv.partial_output(self.controller.state)
            if partial is not None:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(partial.manual_html_path)))
            return
        self.nav.set_current(key)

    def _month_statuses(self, state) -> dict:
        """顧問先の一覧の「前回の作業」: 今月の記録を読むだけ（表示にだけ使う。判定には使わない）."""
        reader = getattr(self.controller, "read_month_status", None)
        statuses = {}
        for company in state.companies:
            try:
                statuses[company.company_setting_id] = reader(company.company_setting_id) if reader else None
            except Exception as exc:      # 記録が読めなくても一覧は出す
                log_local_exception("month_status_read", exc)
        return statuses

    def start_client_month(self, company_id: str) -> None:
        """顧問先の一覧の「今月分を取り込む」: その顧問先を選んでから、今までの毎月の取込（ファイルを選ぶ）へ."""
        if self.controller.state.selected_company_setting_id != company_id:
            index = self.company_combo.findData(company_id)
            if index < 0:
                return
            self.company_combo.setCurrentIndex(index)       # 今の選び方（_select_company）と同じ口
            if self.controller.state.selected_company_setting_id != company_id:
                return
        self.start_monthly_import()

    def start_new_client(self) -> None:
        """初めての顧問先を1本の流れで登録する（疑似体験: 9つのボタンが並ぶ会社設定の窓を通らない）.

        使う窓は今までと同じ（会社を追加・JDL税設定の確認）。保存はそれぞれの窓の確認でだけ行う。どこでやめてもよい."""
        before = {item.company_setting_id for item in self.controller.state.companies}
        if CompanyAddDialog(self.controller, self).exec() != QDialog.DialogCode.Accepted:
            self._render(self.controller.state)
            return
        state = self.controller.state
        company_id = state.selected_company_setting_id
        if not company_id or company_id in before:
            self._render(state)
            return
        if self.controller.company_tax_context_pending(company_id):
            QMessageBox.information(
                self, "続けて JDL の税の設定を選びます",
                "顧問先を登録しました。続けて、この顧問先の JDL の会社設定（課税方式・税込/税抜・端数処理など）を、"
                "JDL の画面を見ながら選んでください。あとで「顧問先の設定」から選んでもかまいません。")
            JdlTaxContextConfirmationDialog(self.controller, company_id, self).exec()
        self._render(self.controller.state)
        self._prepare_if_complete()
        self.start_monthly_import()         # 今月の仕訳のファイルを選び、質問カードへ（やめてもよい）

    def open_question_flow(self) -> None:
        """今月の取込の質問カード（MF→JDL）. 判定・保存・出力は今の口を呼ぶだけ."""
        from .question_dialog import QuestionFlowDialog

        state = self.controller.state
        if not state.selected_company_setting_id or state.selected_file is None:
            return
        dialog = QuestionFlowDialog(self, labeler=target_label)
        dialog.exec()
        if not dialog.made:
            left = len(dialog.plan.questions)      # 「あとで」にした問いも残りに数える
            if left:      # 質問を残して閉じた: ホームの一覧に「前回の作業: 聞きたいことが残っています」
                self.controller.record_month_status(
                    state.selected_company_setting_id, "QUESTIONS_LEFT", questions_left=left)
        self._refresh_current_csv_readiness()
        # 全件作った: 結果の画面（確認表のボタンがある）。外して作った・やめた: ホームの一覧（前回の作業が出る）
        # （外して作ったあとに ③ を開くと「変換できません」と出て、作れなかったように見えた）
        full = dialog.made and hv.partial_output(self.controller.state) is None
        self.show_page(hv.NAV_OUTPUT if full else hv.NAV_HOME)

    def open_month_stops(self) -> None:
        """この月の止まり一覧（表示と印刷だけ。判定・保存・出力には触れない）."""
        from accounting_converter.ui import month_stops_view as msv
        from .month_stops_dialog import MonthStopsDialog

        state = self.controller.state
        stops = state.month_stops
        if stops is None or getattr(stops, "source", None) != state.selected_file:
            stops = msv.MonthStops(source=state.selected_file, notes=(
                "仕訳ごとの一覧はまだ出せません。「② 科目を合わせる」の税区分タブで、作れない税区分を確かめてください。",))
        company = self.company_combo.currentText().split("  /  ", 1)[0]
        recognition = state.file_recognition
        total = recognition.journal_count if recognition is not None else None
        MonthStopsDialog(stops, company=company, source=state.selected_file, total_journals=total, parent=self).exec()

    def current_page(self) -> str:
        return self.nav.current

    def _on_page_changed(self, key: str) -> None:
        self.stack.setCurrentWidget(self.pages[key])
        scroll = self.page_scroll(key)
        if scroll is not None:
            scroll.verticalScrollBar().setValue(0)    # a page always opens at its title (never under the header)
        if key == hv.NAV_HOME and hasattr(self, "home_page"):
            self._start_home_overview()       # read-only; reuses the result while the request key is unchanged
            self._render_home()
        if key == hv.NAV_DIAGNOSIS and hasattr(self, "reasons_panel"):
            self._start_reasons()
        if key == hv.NAV_REVIEW and hasattr(self, "mapping_panel"):
            self._start_mapping()
        if key == hv.NAV_SETTINGS and hasattr(self, "settings_page"):
            self._render_settings()

    def page_scroll(self, key: str):
        page = self.pages.get(key)
        if isinstance(page, QScrollArea):
            return page
        return page.findChild(QScrollArea, "pageScroll") if page is not None else None

    @staticmethod
    def _card(title_text: str, step: str | None = None) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(24, 20, 24, 22)
        layout.setSpacing(12)
        heading = QHBoxLayout()
        heading.setSpacing(10)
        if step is not None:
            badge = QLabel(step)
            badge.setObjectName("stepBadge")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            heading.addWidget(badge)
        title = QLabel(title_text)
        title.setObjectName("sectionTitle")
        heading.addWidget(title, 1)
        layout.addLayout(heading)
        return card, layout

    @staticmethod
    def _metric_tile(label_text: str) -> tuple[QFrame, QLabel, QLabel]:
        tile = QFrame()
        tile.setObjectName("metricTile")
        tile_layout = QVBoxLayout(tile)
        tile_layout.setContentsMargins(18, 14, 18, 14)
        tile_layout.setSpacing(4)
        label = QLabel(label_text)
        label.setObjectName("metricLabel")
        value = QLabel("—")
        value.setObjectName("metricValue")
        value.setWordWrap(True)
        hint = QLabel("")
        hint.setObjectName("metricHint")
        hint.setWordWrap(True)
        tile_layout.addWidget(label)
        tile_layout.addWidget(value)
        tile_layout.addWidget(hint)
        return tile, value, hint

    def _choose_input(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "変換する仕訳データを選択（CSV / TXT）",
            "",
            "仕訳データ (*.csv *.txt);;CSV files (*.csv);;Text files (*.txt);;All files (*)",
        )
        if filename:
            self._select_input(Path(filename))

    def start_monthly_import(self, path: Path | None = None) -> None:
        """毎月の取込: 選んでいる顧問先で今月のファイルを選び、保存先も決めて ② の手前（または ① 要確認）へ."""
        from datetime import date

        from accounting_converter.application import monthly_import as mi

        company_id = self.controller.state.selected_company_setting_id
        if not company_id:
            self.show_page(hv.NAV_HOME)
            show_notice(self.home_page.notice, "warning", "顧問先が選ばれていません",
                        "どの顧問先のファイルか分からないと、科目の対応を使えないためです。",
                        "下の一覧で、顧問先の行の「今月分を取り込む」を押してください。初めての顧問先は「＋ 新しい顧問先を登録する」から。")
            return
        settings = app_settings()
        if path is None:
            start = str(settings.value(mi.settings_key(company_id, "input"), "") or "")
            filename, _ = QFileDialog.getOpenFileName(
                self, f"{report_company_name(self.controller, company_id)} の今月の仕訳データを選択（CSV / TXT）", start,
                "仕訳データ (*.csv *.txt);;CSV files (*.csv);;Text files (*.txt);;All files (*)",
            )
            if not filename:
                return
            path = Path(filename)
        settings.setValue(mi.settings_key(company_id, "input"), str(path.parent))
        from accounting_converter.application import client_conversion as ccv

        registered = next((item.source_label for item in self.controller.state.companies
                           if item.company_setting_id == company_id), None)
        source, mismatch = ccv.route(registered, ccv.detect_source(path))
        if mismatch:                    # 登録と違う種類のファイル: 進まずに選び直してもらう（デザイナー 2026-12-11）
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle("ファイルを選び直してください")
            box.setText(mismatch)
            again = box.addButton("ファイルを選び直す", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("やめる", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is again:
                self.start_monthly_import()
            return
        if source is not None:          # freee・弥生 Next: 同じ質問カードの窓で JDL 取込ファイルまで（2026-12-11）
            self.open_conversion_questions(company_id, path, source)
            return
        self._select_input(path)
        state = self.controller.state
        if state.selected_file is None or state.selected_company_setting_id != company_id:
            # 読めない形式など: 理由はホームの知らせにも出す（① の画面に出るだけだと、ホームでは何も起きないように見える）
            self.show_page(hv.NAV_HOME)
            show_notice(self.home_page.notice, "error", f"{path.name} を読めませんでした",
                        state.user_message or "仕訳のファイルの形が、このアプリで読める形ではありませんでした。",
                        "顧問先の会計ソフトから「仕訳帳」の CSV を出し直して、もう一度「今月分を取り込む」を押してください。"
                        "元のファイルは変えていません。")
            return
        if registered == "Money Forward" and not hv.is_moneyforward(state):
            # PC での通し確認（2026-12-27）: MF の形から変わったファイル（改行の混ざり、Excel で保存し直した等）を選ぶと、
            # 質問カードを出さずに「準備ができました」→「変換できません」へ進んでいた。ここで止めて、理由を出す
            self.show_page(hv.NAV_HOME)
            show_notice(self.home_page.notice, "error", f"{path.name} は、MF から書き出したままの形ではありません",
                        "MF の「仕訳帳」の CSV と形が違います（Excel などで開いて保存した、別の画面から書き出した、別のソフトのファイル、など）。",
                        "MF の「仕訳帳」から CSV を書き出し直し、開かずにそのまま「今月分を取り込む」で選んでください。"
                        "元のファイルは変えていません。")
            return
        self.home_page.notice.clear_message()
        folder = Path(str(settings.value(mi.settings_key(company_id, "output"), "") or path.parent))
        if not folder.is_dir():
            folder = path.parent
        output = mi.new_output_path(
            folder, report_company_name(self.controller, company_id), date.today(), conversion_output_paths)
        settings.setValue(mi.settings_key(company_id, "output"), str(folder))
        self._render(self.controller.select_output_file(output))
        self._refresh_current_csv_readiness()
        state = self.controller.state
        if hv.is_moneyforward(state):
            self.open_question_flow()      # 質問カード: 1問ずつ答えて、最後に「作る」（2026-12-10）
            return
        pending = (state.pending_account_confirmations + state.pending_subaccount_confirmations
                   + state.pending_tax_confirmations)
        self.show_page(hv.NAV_REVIEW if pending else hv.NAV_OUTPUT)
        if pending:
            QMessageBox.information(
                self, "今月分のファイルを選ぶ",
                f"今月新しく出た科目などの確認が {pending}件あります。「② 科目を合わせる」で確認してから、"
                "「③ JDLに取り込むファイルを作る」を押してください（先月までに決めた対応はそのまま使います）。")
        else:
            self.output_message.show_message(
                "info",
                f"今月分の準備ができました。保存先は自動で決めました: {output.name}（{output.parent}）。"
                "変えるときは「保存先を選ぶ…」。内容を確かめて「③ JDLに取り込むファイルを作る」を押してください。")

    def open_conversion_questions(self, company_id: str, path: Path, source: str) -> None:
        """freee・弥生 Next の今月のファイル → 質問カード → JDL 取込ファイル（判定・出力は今の変換の口のまま）."""
        from accounting_converter.application import monthly_import as mi
        from .conversion_question_dialog import ConversionQuestionFlowDialog

        settings = app_settings()
        folder = Path(str(settings.value(mi.settings_key(company_id, "output"), "") or path.parent))
        if not folder.is_dir():
            folder = path.parent
        dialog = ConversionQuestionFlowDialog(
            self, company_id=company_id, client=report_company_name(self.controller, company_id), path=path,
            source=source, output_folder=folder, labeler=target_label)
        dialog.exec()
        if dialog.made and dialog.saved_path is not None:
            settings.setValue(mi.settings_key(company_id, "output"), str(dialog.saved_path.parent))
        elif dialog.questions_left():   # 質問を残して閉じた: ホームの一覧に「前回の作業: 聞きたいことが残っています」
            self.controller.record_month_status(company_id, "QUESTIONS_LEFT", questions_left=dialog.questions_left())
        self.show_page(hv.NAV_HOME)

    def _select_input(self, path: Path) -> None:
        self.output_message.clear_message()
        self._render(self.controller.select_file(path))
        self._refresh_current_csv_readiness()
        self._hint_freee_trial(path)

    # ------------------------------------------------------------------ freee 試験診断 (E5A, independent)
    def _hint_freee_trial(self, path: Path) -> None:
        """A freee 仕訳帳CSV given to the main flow stays 未対応 there; only a hint to the trial path is added."""
        state = self.controller.state
        if (
            state.file_recognition is not None
            and state.file_recognition.format is RecognizedFormat.UNKNOWN
            and fv.detect_freee_variant(path) is not None
        ):
            self.recognition_label.setText(
                self.recognition_label.text()
                + "\nfreeeの仕訳帳CSVのようです。JDL へ変換するときは、「今月の取込」で顧問先の行の「今月分を取り込む」を押し、"
                "「今月分のファイルを選ぶ…」からこのファイルを選んでください（質問に答えると JDL 取込ファイルを作れます）。"
            )

    def _choose_freee_trial(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "試験診断するfreeeの仕訳帳CSVを選択", "", "freee 仕訳帳CSV (*.csv);;All files (*)",
        )
        if filename:
            self.open_freee_trial(Path(filename))

    def open_journal_conversion(self) -> None:
        self.journal_conversion_dialog = JournalConversionDialog(self)
        self.journal_conversion_dialog.exec()

    def open_sample_conversion(self) -> None:
        """架空のサンプルで、変換を最後まで見せる（お手元のデータ・会社設定には触れない）."""
        self.journal_conversion_dialog = JournalConversionDialog(self)
        self.journal_conversion_dialog.run_sample()
        self.journal_conversion_dialog.exec()

    def maybe_show_first_run_guide(self) -> bool:
        """初回起動のときだけ案内を出す（モーダルにしない。閉じても、ホームからいつでもサンプルを開ける）."""
        from . import first_run_guide as frg

        if frg.already_shown():
            return False
        frg.mark_shown()
        self.first_run_guide = frg.FirstRunGuideDialog(self)
        self.first_run_guide.accepted.connect(
            lambda: self.open_sample_mf_jdl() if self.first_run_guide.start_requested else None)
        self.first_run_guide.open()
        return True

    def open_sample_mf_jdl(self) -> None:
        """架空のサンプルで、MF→JDL の流れ（JDL にない科目の扱いを含む）を見せる（お手元のデータには触れない）."""
        self.sample_mf_jdl_dialog = SampleMfJdlDialog(self)
        self.sample_mf_jdl_dialog.exec()

    def open_jdl_account_registration(self) -> None:
        self.jdl_account_registration_dialog = JdlAccountRegistrationDialog(self)
        self.jdl_account_registration_dialog.exec()

    def freee_trial_view(self, path: Path) -> fv.FreeeTrialView:
        """Reads the file only (application.freee_diagnosis). No controller state, no company setting."""
        from accounting_converter.application.freee_diagnosis import diagnose_freee_journal_csv

        return fv.present(diagnose_freee_journal_csv(path), path.name)

    def open_freee_trial(self, path: Path) -> None:
        self.freee_trial_message.clear_message()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            view = self.freee_trial_view(path)
        except Exception as exc:  # the diagnosis is read-only; any failure is shown, nothing changed
            log_local_exception("freee_trial_diagnosis", exc)
            self.freee_trial_message.show_message(
                "error", "freeeの試験診断を実行できませんでした。ファイル・設定は変更していません。")
            return
        finally:
            QApplication.restoreOverrideCursor()
        self.freee_trial_message.show_message(
            "info" if view.readable else "warning",
            f"{path.name}: {view.headline}",
        )
        self.freee_trial_dialog = FreeeTrialDiagnosisDialog(view, self)
        self.freee_trial_dialog.exec()

    def _confirm_current_csv(self, *, only: str | None = None, initial_tab: str | None = None) -> None:
        """The existing confirmation flow (saves only on its own confirmation). `only` narrows it for a deep link
        from the 要確認 page: "mapping" = the accounts / subaccounts / descriptions dialog, "tax" = the tax
        confirmation. None = the whole flow, exactly as before."""
        state = self.controller.state
        company_id = state.selected_company_setting_id
        path = state.selected_file
        if not company_id:
            self._open_settings()
            return
        if path is None:
            return
        if (
            state.file_recognition is not None
            and state.file_recognition.format is RecognizedFormat.JDL
        ):
            try:
                review = self.controller.current_jdl_migration_review(company_id)
            except Exception as exc:
                log_local_exception("jdl_migration_review_load", exc)
                QMessageBox.warning(
                    self,
                    "移行内容を確認できませんでした",
                    exc.user_message
                    if isinstance(exc, JdlMigrationReviewError)
                    else "会社設定とJDL仕訳データを確認してください。",
                )
                return
            dialog = JdlMigrationHumanReviewDialog(self.controller, review, self)
            dialog.exec()
            self._refresh_current_csv_readiness()
            return
        try:
            review = self.controller.review_company_mapping_updates(company_id, path)
        except Exception:
            QMessageBox.warning(
                self,
                "確認できませんでした",
                "会社設定とCSVを確認してください。",
            )
            return
        tax_review = None
        if review.observed_tax_categories or review.tax_categories:
            saved = self.controller.ensure_selected_tax_requirements(review)
            if saved.developer_error is not None:
                self._render(saved)
                return
            tax_review = self.controller.company_tax_mapping_review(
                company_id, affected_counts=dict(review.tax_category_counts),
                observed_source_values=review.observed_tax_categories or review.tax_categories,
            )
        if only != "tax" and (review.items or review.descriptions or (tax_review and tax_review.items)):
            dialog = CompanyMappingUpdateDialog(
                self.controller, review, self, tax_review=tax_review, initial_tab=initial_tab
            )
            if dialog.exec() != QDialog.DialogCode.Accepted:
                self._refresh_current_csv_readiness()
                return
            review = self.controller.review_company_mapping_updates(company_id, path)
        if only == "mapping":
            self._refresh_current_csv_readiness()
            return
        if review.observed_tax_categories or review.tax_categories:
            tax_review = tax_review or self.controller.company_tax_mapping_review(
                company_id, affected_counts=dict(review.tax_category_counts),
                observed_source_values=review.observed_tax_categories or review.tax_categories,
            )
            if tax_review.items:
                dialog = TaxMappingConfirmationDialog(
                    self.controller, company_id, self, review=tax_review
                )
                if dialog.exec() != QDialog.DialogCode.Accepted:
                    self._refresh_current_csv_readiness()
                    return
            elif tax_review.user_message and not tax_review.context_compatible:
                if self.controller.company_tax_context_pending(company_id):
                    context_dialog = JdlTaxContextConfirmationDialog(
                        self.controller, company_id, self
                    )
                    if context_dialog.exec() != QDialog.DialogCode.Accepted:
                        self._refresh_current_csv_readiness()
                        return
                    tax_review = self.controller.company_tax_mapping_review(
                        company_id,
                        affected_counts=dict(review.tax_category_counts),
                        observed_source_values=review.observed_tax_categories or review.tax_categories,
                    )
                    if tax_review.items:
                        dialog = TaxMappingConfirmationDialog(
                            self.controller, company_id, self, review=tax_review
                        )
                        if dialog.exec() != QDialog.DialogCode.Accepted:
                            self._refresh_current_csv_readiness()
                            return
                else:
                    QMessageBox.information(
                        self,
                        "税区分の確認",
                        "税区分を確認するには、この会社のJDL税設定の登録が必要です。\n"
                        "現在の科目一覧は読み込み済みですが、課税方式と税込・税抜の"
                        "設定がまだ確認されていません。",
                    )
        self._refresh_current_csv_readiness()

    def _refresh_current_csv_readiness(self) -> None:
        recognition = self.controller.state.file_recognition
        state = (
            self.controller.inspect_selected_jdl_migration()
            if recognition is not None
            and recognition.format is RecognizedFormat.JDL
            else self.controller.inspect_selected_moneyforward_confirmations()
        )
        self._render(state)
        if (
            recognition is not None
            and recognition.format is not RecognizedFormat.JDL
            and not (
                state.pending_account_confirmations
                or state.pending_subaccount_confirmations
                or state.pending_tax_confirmations
                or (
                    state.review_work_queue.tax_evidence_settings
                    if state.review_work_queue else 0
                )
            )
        ):
            self._prepare_if_complete()

    def _choose_output(self) -> None:
        # No OS "replace?" question: conversions never overwrite (overwrite=False), so an existing CSV or audit
        # record is refused here, once, and the previous choice is kept. The conversion still refuses it too.
        output, existing = choose_new_file(
            self, "JDL用CSVの保存先", "CSV files (*.csv)", related_paths=conversion_output_paths, suffix=".csv",
        )
        if output is not None and existing:
            QMessageBox.warning(self, "JDL用CSVの保存先", refusal_message(existing))
            return
        if output is not None:
            self.output_message.clear_message()
            self._render(self.controller.select_output_file(output))
            if self.controller.state.selected_file:
                self._refresh_current_csv_readiness()
            else:
                self._prepare_if_complete()

    def _prepare_if_complete(self) -> None:
        state = self.controller.state
        if (
            state.selected_file
            and state.selected_output_file
            and state.selected_profile_id
            and state.selected_context_file
            and not state.pending_account_confirmations
            and not state.pending_subaccount_confirmations
            and not state.pending_tax_confirmations
        ):
            self._render(self.controller.prepare_conversion())

    def _opening_balance_toggled(self, checked: bool) -> None:
        if checked == self.controller.state.opening_balance_acknowledged:
            return
        self.controller.set_opening_balance_acknowledged(checked)
        self._refresh_current_csv_readiness()

    def _convert(self) -> None:
        summary = self.controller.state.conversion_summary
        if summary is None:
            return
        answer = QMessageBox.question(
            self,
            "変換の確認",
            "JDLに取り込むファイルを作ります。\n\n"
            f"入力仕訳: {summary.simple_journal_count + summary.compound_journal_count}件\n"
            f"保存先: {summary.output_path}\n\n"
            "入力ファイルは変更せず、既存ファイルは上書きしません。",
        )
        self._render(self.controller.execute_conversion(answer == QMessageBox.StandardButton.Yes))

    def _yayoi_selected(self) -> bool:
        return hv.is_yayoi(self.controller.state)

    def _open_migration_status(self) -> None:
        """税理士の判断・未移行の仕訳 (D0 / D2): the existing view-and-trial dialog, opened directly (1 click)."""
        from .migration_status_dialog import MigrationStatusDialog

        state = self.controller.state
        if not self._yayoi_selected():
            return
        MigrationStatusDialog(self.controller, state.selected_company_setting_id, state.selected_file, self).exec()
        self._after_dialog()

    def _open_ready_only(self) -> None:
        """変換できる仕訳だけを出力: the existing dialog with its own confirmations (unchanged)."""
        from .ready_only_dialog import ReadyOnlyConversionDialog

        state = self.controller.state
        if not self._yayoi_selected():
            return
        ReadyOnlyConversionDialog(self.controller, state.selected_company_setting_id, state.selected_file, self).exec()
        self._after_dialog()

    def _open_mf_ready_only(self) -> None:
        """MF→JDL: 止まった仕訳を外して残りだけで作る（1件ずつの確認つき）."""
        from .mf_ready_only_dialog import MfReadyOnlyDialog

        state = self.controller.state
        if not hv.is_moneyforward(state):
            return
        dialog = MfReadyOnlyDialog(self.controller, state.selected_company_setting_id, state.selected_file, self)
        dialog.exec()
        self.last_mf_ready_only = dialog       # 質問カードの最後の画面から、同じ確認表を作れるように
        if getattr(dialog, "result", None) is not None:   # 作ったときだけ。全件の取込ではないので「一部」として覚える（表示だけ）
            self.controller.state = replace(self.controller.state, partial_output=(state.selected_file, dialog.result))
        self._after_dialog()

    def _after_dialog(self) -> None:
        """A dialog may have saved something (only through its own confirmation): show the current state again."""
        self._render(self.controller.state)

    # ------------------------------------------------------------------ 変換診断: reasons (read-only background)
    _REVIEW_ACTIONS = ("ACCOUNTS_TAB", "SUBACCOUNTS_TAB", "DESCRIPTION_TAB", "TAX_REVIEW", "ROW_LIMIT",
                       "INFORMATION_POLICY", "COMPANY_SETTING")

    def _reason_can_do(self, item) -> bool:
        """Same rule as the dialog opened from the main window: the split approval screen, or the existing
        confirmation flow (対応の確認) for the items that flow resolves."""
        from accounting_converter.application import resolution_report as rr

        return item.action == rr.ACT_SPLIT or item.action in self._REVIEW_ACTIONS

    def _reason_action(self, item) -> None:
        from accounting_converter.application import resolution_report as rr

        state = self.controller.state
        if not hv.is_yayoi(state) or not self._reason_can_do(item):
            return
        if item.action == rr.ACT_SPLIT:
            dialog = VoucherSplitApprovalDialog(self.controller, state.selected_company_setting_id,
                                                state.selected_file, item.journals, self)
            dialog.exec()
            if getattr(dialog, "saved", False):
                self._after_saved_change()
            return
        # The existing confirmation flow (saves only on its own confirmation), opened at the tab the reason names,
        # like the 要確認 page. The other reasons (row limit, information policy, company setting) use the whole flow.
        tab = {"ACCOUNTS_TAB": "accounts", "SUBACCOUNTS_TAB": "subaccounts",
               "DESCRIPTION_TAB": "descriptions"}.get(item.action)
        if tab is not None:
            self._confirm_current_csv(only="mapping", initial_tab=tab)
        elif item.action == "TAX_REVIEW":
            self._confirm_current_csv(only="tax")
        else:
            self._confirm_current_csv()
        # Re-diagnosed every time: not every save changes the request key, so the result is never assumed current.
        self._after_saved_change()

    def _reason_compare(self) -> None:
        comparison = self.reasons_panel.comparison
        if comparison is None:
            return
        from .voucher_limit_comparison import VoucherLimitComparisonDialog

        VoucherLimitComparisonDialog(comparison, self).exec()

    # ------------------------------------------------------------------ 設定 (Phase 3C-1): view + direct entries
    def _render_settings(self, force: bool = False) -> None:
        """Rebuild the settings page from the saved company setting (read-only)."""
        if not hasattr(self, "settings_page") or not (self._settings_stale or force):
            return
        self._settings_stale = False
        company_id = self.controller.state.selected_company_setting_id
        try:
            facts = self.controller.company_settings_facts(company_id)
        except Exception as error:  # noqa: BLE001 - shown on the page (never an empty page)
            log_local_exception("company_settings_facts", error)
            self.settings_page.render(sv.build_settings_overview(None))
            self.settings_page.message.show_message(
                "error", f"設定を読み込めませんでした（{type(error).__name__}）。何も変更していません。"
                "会社設定を確認するか、診断情報をコピーして連絡してください。")
            return
        self.settings_page.render(sv.build_settings_overview(facts))

    def _settings_facts_now(self):
        try:
            return self.controller.company_settings_facts(self.controller.state.selected_company_setting_id)
        except Exception:  # noqa: BLE001 - the caller treats None as "not known"
            return None

    def _settings_action(self, action: str) -> None:
        """One setting's existing screen, opened directly. Nothing is saved here: each screen saves only on its
        own confirmation. Afterwards the page is rebuilt and, if a setting changed, the way to the diagnosis is shown."""
        state = self.controller.state
        company_id = state.selected_company_setting_id
        before = self.settings_page.overview
        if action == sv.ACT_ADD_COMPANY:
            CompanyAddDialog(self.controller, self).exec()
        elif action in (sv.ACT_MAPPING, sv.ACT_JDL_MIGRATION, sv.ACT_TAX_MAPPING, sv.ACT_INFORMATION):
            self.show_page(hv.NAV_REVIEW)           # page switch only; the review itself is loaded read-only
            return
        elif not company_id:
            self.settings_page.message.show_message("warning", "会社を選んでから操作してください。")
            return
        elif action == sv.ACT_RENAME_COMPANY:
            current = next((c.display_name for c in state.companies if c.company_setting_id == company_id), "")
            dialog = CompanyRenameDialog(current, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.controller.rename_company_setting(company_id, dialog.display_name)
        elif action == sv.ACT_DELETE_COMPANY:
            if confirm_company_deletion(self, self.controller, company_id):
                self.controller.delete_company_setting(company_id)
        elif action == sv.ACT_TAX_CONTEXT:
            JdlTaxContextConfirmationDialog(self.controller, company_id, self).exec()
        elif action == sv.ACT_TRADE_PARTNER:
            TradePartnerPolicyDialog(self.controller, company_id, self).exec()
        elif action == sv.ACT_ROW_LIMIT:
            from .voucher_row_limit import VoucherRowLimitDialog

            facts = self._settings_facts_now()
            VoucherRowLimitDialog(self.controller, company_id, (), facts.voucher_row_limit if facts else None,
                                  self).exec()
        elif action == sv.ACT_REFRESH_MASTER:
            self._refresh_master_from_page(company_id)
        self._after_settings_dialog(before)

    def _refresh_master_from_page(self, company_id: str) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "新しいJDL科目一覧PDFを選択", "", "PDF files (*.pdf)")
        if not filename:
            return
        try:
            plan = self.controller.plan_company_master_refresh(company_id, Path(filename))
        except Exception as exc:  # noqa: BLE001
            log_local_exception("jdl_account_master_refresh_plan", exc)
            self.settings_page.message.show_message(
                "error", "JDL科目一覧を確認できませんでした。何も保存していません。PDFを確認してやり直してください。")
            return
        CompanyMasterRefreshDialog(self.controller, plan, self).exec()

    def _after_settings_dialog(self, before) -> None:
        """A screen may have saved a setting (only through its own confirmation): show the current state again."""
        self._render(self.controller.state)
        self._settings_stale = True
        self._render_settings(force=True)
        # A saved setting changes the overview (values, counts, fingerprints); opening and closing does not.
        changed = before is not None and before.has_company and before != self.settings_page.overview
        self.settings_page.show_saved(changed)
        if changed:                                  # nothing is recomputed when the screen was only opened and closed
            self._prepare_if_complete()

    # ------------------------------------------------------------------ 対応の確認 (Phase 3C-2): read-only background
    def mapping_request_key(self):
        """(company, source path + size + mtime, saved-setting fingerprints) or None when there is nothing to review
        (no company / source, or a JDL migration source, which has its own review)."""
        state = self.controller.state
        recognition = state.file_recognition
        if (state.selected_company_setting_id is None or state.selected_file is None or recognition is None
                or recognition.format in (RecognizedFormat.JDL, RecognizedFormat.UNKNOWN)):
            return None
        path = Path(state.selected_file)
        try:
            stat = path.stat()
            source = (str(path), stat.st_size, stat.st_mtime_ns)
        except OSError:
            source = (str(path), None, None)
        fingerprint = None
        store = getattr(self.controller, "company_store", None)
        if store is not None:
            try:
                setting = store.get(state.selected_company_setting_id)
                fingerprint = (setting.conversion_profile_id, setting.profile_fingerprint, setting.context_fingerprint)
            except Exception:  # noqa: BLE001 - an unreadable setting makes the key differ (result dropped)
                fingerprint = ("UNREADABLE",)
        return ("mapping", state.selected_company_setting_id, source, fingerprint)

    def _start_mapping(self, force: bool = False) -> None:
        key = self.mapping_request_key()
        if key is None or not hasattr(self.controller, "company_mapping_review_snapshot"):
            self._render_mapping_state()
            return
        if not force and key == self._mapping_key:
            return                                  # the same company, source and settings: not read again
        if self.mapping_task.busy:
            if force or self.mapping_task._current != key:
                self.mapping_task.invalidate()      # the running result is for another selection: dropped on arrival
                self._mapping_pending = True
            return
        controller, company, source = self.controller, key[1], Path(key[2][0])
        self._mapping_key = None
        self.mapping_panel.show_loading()
        self.mapping_task.start(key, lambda: controller.company_mapping_review_snapshot(company, source))

    def _on_mapping_finished(self, key, snapshot) -> None:
        if key != self.mapping_request_key():
            return                                  # company / source / setting changed meanwhile: never shown
        self._mapping_key = key
        self.mapping_panel.show_view(mv.build_mapping_review(snapshot))
        self._render_pages(self.controller.state, present_main_screen(self.controller.state))
        self._render_mapping_state()

    def _on_mapping_failed(self, key, error) -> None:
        log_local_exception("company_mapping_review_snapshot", error)
        if key != self.mapping_request_key():
            return
        self._mapping_key = None
        self.mapping_panel.show_error(
            f"対応の確認を読み込めませんでした（{type(error).__name__}: {error}）。何も保存していません。"
            "仕訳データと会社設定を確認して、「対応の確認を再読込」を押してください。")
        self._render_mapping_state()

    def _render_mapping_state(self) -> None:
        if not hasattr(self, "mapping_panel"):
            return
        busy = self.mapping_task.busy
        if not busy and self._mapping_pending:
            self._mapping_pending = False
            self._start_mapping(force=True)
            busy = self.mapping_task.busy
        self.mapping_panel.reload_button.setEnabled(not busy and self.mapping_request_key() is not None)
        key = self.mapping_request_key()
        if key is None:
            state = self.controller.state
            recognition = state.file_recognition
            self._mapping_key = None
            if recognition is not None and recognition.format is RecognizedFormat.JDL:
                self.mapping_panel.show_idle(
                    "JDL仕訳データ（JDL→JDL移行）の対応は「① JDL移行内容を確かめる」で確認します。")
            else:
                self.mapping_panel.show_idle("会社と仕訳データを選ぶと、対応の確認の内容がここに表示されます。")

    def _open_mapping_group(self, group: str) -> None:
        """A group's button: the EXISTING confirmation screen for it, opened directly (no intermediate dialog).
        It saves only on its own confirmation; afterwards the page and the diagnosis keys follow the new setting."""
        before = self.mapping_request_key()
        if group == mv.G_TAX:
            self._confirm_current_csv(only="tax")
        else:
            tab = {mv.G_ACCOUNT: "accounts", mv.G_SUBACCOUNT: "subaccounts", mv.G_DESCRIPTION: "descriptions",
                   mv.G_RETENTION: "other"}.get(group)
            self._confirm_current_csv(only="mapping", initial_tab=tab)
        if self.mapping_request_key() != before:     # a setting was saved: the diagnosis keys changed with it
            self._after_saved_change()
        else:
            self._render(self.controller.state)      # nothing saved: no diagnosis is repeated

    def _after_saved_change(self) -> None:
        """A dialog may have saved a setting: the diagnosis is recomputed (keys change with the setting fingerprint)."""
        self._render(self.controller.state)
        self._start_reasons(force=True)

    def _start_reasons(self, force: bool = False) -> None:
        key = self.home_request_key()
        if key is None or not hasattr(self.controller, "company_resolution_report"):
            return
        key = ("reasons", *key[1:])
        if not force and key in (self._reasons_key, self._reasons_error_key):
            return                                 # shown already (or failed: the user retries by the button)
        if not force and self.reasons_task.busy and self.reasons_task._current == key:
            return                                 # the same selection is being diagnosed: never run it twice
        if force:
            self._reasons_key = None               # the shown result may predate a save: shown as 診断中, not current
        self._reasons_error_key = None
        if self.reasons_task.busy:
            self.reasons_task.invalidate()
            self._reasons_pending = True
            return
        controller, company, source = self.controller, key[1], Path(key[2][0])

        def job():
            report, comparison = controller.company_resolution_report(company, source)
            return report, comparison, report_source_label(source), report_company_name(controller, company)

        self.reasons_task.start(key, job)
        self._render_reasons_state()

    def _current_reasons_key(self):
        key = self.home_request_key()
        return ("reasons", *key[1:]) if key is not None else None

    def _on_reasons_finished(self, key, result) -> None:
        if key != self._current_reasons_key():
            return                                # the company / source / setting changed: never shown
        report, comparison, source_label, company_name = result
        self._reasons_key = key
        self.reasons_panel.show_report(report, comparison, source_label=source_label, company_name=company_name)
        self.reasons_message.show_message(
            "success", f"正式診断を表示しています（変換できる {report.ready:,}仕訳 / 止まっている {report.blocked:,}仕訳 / "
            f"全 {report.total:,}仕訳）。")
        self._render_reasons_state()

    def _on_reasons_failed(self, key, error) -> None:
        log_local_exception("company_resolution_report", error)
        if key != self._current_reasons_key():
            return
        self._reasons_key = None
        self._reasons_error_key = key
        self.reasons_panel.show_error()
        self.reasons_message.show_message(
            "error", f"理由別の診断ができませんでした（{type(error).__name__}: {error}）。何も保存していません。"
            "入力ファイルと会社設定を確認して、やり直してください。")
        self._render_reasons_state()

    def _render_reasons_state(self) -> None:
        if not hasattr(self, "reasons_panel"):
            return
        busy = self.reasons_task.busy
        if not busy and self._reasons_pending:
            self._reasons_pending = False
            self._start_reasons(force=True)
            busy = self.reasons_task.busy
        yayoi = hv.is_yayoi(self.controller.state)
        self.reasons_card.setVisible(yayoi)
        self.reasons_refresh_button.setEnabled(yayoi and not busy)
        current = self._current_reasons_key()
        if yayoi and self._reasons_key != current:
            # the panel shows nothing current: 診断中 / 失敗 / 未診断 are told apart (never an old result, never 0)
            if busy:
                self.reasons_panel.show_loading()
                self.reasons_message.show_message("info", "理由別に診断しています…（全仕訳を正式診断します。保存はしません）")
            elif self._reasons_error_key is not None and self._reasons_error_key == current:
                pass                                   # the failure and its cause stay on screen
            else:
                self.reasons_panel.show_idle("未診断です。「理由別の診断をやり直す」を押すと診断します。")
                self.reasons_message.clear_message()

    # ------------------------------------------------------------------ home (read-only background diagnosis)
    def home_request_key(self):
        """(company, source path, source size + mtime, saved-setting fingerprints) or None when not a Yayoi source."""
        if not hv.is_yayoi(self.controller.state):
            return None
        return self._selection_request_key()

    def roundtrip_request_key(self):
        """The same key for the JDL roundtrip card, for any source format (Money Forward pilot included).

        Whether a format can be checked is decided by the controller's route (and again by the service), not here.
        """
        if not self.controller.state.selected_file:
            return None
        return self._selection_request_key()

    def _selection_request_key(self):
        state = self.controller.state
        path = Path(state.selected_file)
        try:
            stat = path.stat()
            source = (str(path), stat.st_size, stat.st_mtime_ns)
        except OSError:
            source = (str(path), None, None)
        fingerprint = None
        store = getattr(self.controller, "company_store", None)
        if store is not None:
            try:
                setting = store.get(state.selected_company_setting_id)
                fingerprint = (setting.conversion_profile_id, setting.profile_fingerprint, setting.context_fingerprint)
            except Exception:  # noqa: BLE001 - an unreadable setting makes the key differ (result dropped)
                fingerprint = ("UNREADABLE",)
        return ("home", state.selected_company_setting_id, source, fingerprint)

    def _start_home_overview(self, force: bool = False) -> None:
        key = self.home_request_key()
        if key is None or not hasattr(self.controller, "home_yayoi_overview"):
            return
        if not force and ((self._home_result and self._home_result[0] == key)
                          or (self._home_error and self._home_error[0] == key)):
            return
        if self.home_task.busy:
            if force or self.home_task._current != key:
                self.home_task.invalidate()      # the running result is for another selection: drop it
                self._home_pending = True
            return
        if force:
            self._home_result = self._home_error = None
        controller, company, source = self.controller, key[1], Path(key[2][0])
        self.home_task.start(key, lambda: controller.home_yayoi_overview(company, source))

    def _on_home_finished(self, key, result) -> None:
        if key != self.home_request_key():
            return                                # company / source / setting changed meanwhile: never shown
        self._home_result, self._home_error = (key, result), None
        self._render_home()

    def _on_home_failed(self, key, error) -> None:
        log_local_exception("home_yayoi_overview", error)
        if key != self.home_request_key():
            return
        self._home_result, self._home_error = None, (key, f"{type(error).__name__}: {error}")
        self._render_home()

    def _render_home(self) -> None:
        if not hasattr(self, "home_page"):
            return
        state = self.controller.state
        key = self.home_request_key()
        result = self._home_result[1] if self._home_result and self._home_result[0] == key else None
        error = self._home_error[1] if self._home_error and self._home_error[0] == key else None
        busy = self.home_task.busy
        if not busy and self._home_pending:
            self._home_pending = False
            self._start_home_overview()
            busy = self.home_task.busy
        presentation = hv.build_home(state, tax_context_text=self._tax_context_text(state), yayoi=result,
                                     yayoi_busy=busy and result is None, yayoi_error=error)
        self.home_page.render(presentation, busy=busy)
        label, description = hv.review_nav_text(presentation.review_settings, presentation.review_journals)
        self.nav.set_status(hv.NAV_REVIEW, label, description)
        self.review_counts_label.setText(description)
        rows = hv.run_rows(result) if hv.is_yayoi(state) else ()
        self._render_run_cards(hv.run_cards(result) if rows else ())
        self.runs_card.setVisible(hv.is_yayoi(state))
        self.runs_message.setText(
            "この元データと同じフォルダにある、変換できる仕訳だけの出力です。ファイル名ではなく中身で見分けます。"
            "古い出力やファイルは削除・上書きしません。" if rows else
            "診断中です…" if busy and result is None else
            "この元データと同じフォルダに変換できる仕訳だけの出力はありません。")

    def _render_run_cards(self, cards) -> None:
        """One card per READY-only output. Plain-text labels, one per fact, so long lines wrap without clipping."""
        if [card.property("facts") for card in self.run_cards] == [(title, lines) for title, lines in cards]:
            return
        for card in self.run_cards:
            self.runs_box.removeWidget(card)
            card.deleteLater()
        self.run_cards = []
        for title, lines in cards:
            card = QFrame()
            card.setObjectName("detailCard")
            card.setProperty("facts", (title, lines))
            card.setAccessibleName(title)
            card.setAccessibleDescription(" ".join(lines))
            box = QVBoxLayout(card)
            box.setContentsMargins(12, 10, 12, 10)
            box.setSpacing(2)
            heading = QLabel(title)
            heading.setObjectName("detailCardTitle")
            heading.setWordWrap(True)
            box.addWidget(heading)
            # 本文は「いつ・何件・確かめ済みか・止まる理由」だけ。識別用の SHA-256 と記録の転記は「詳しく」にたたむ
            technical = [line for line in lines if line.startswith(("出力のSHA-256", "記録（"))]
            for line in lines:
                if line not in technical:
                    box.addWidget(ui.WrappingLabel("・" + line))
            if technical:
                detail = QWidget()
                detail_box = QVBoxLayout(detail)
                detail_box.setContentsMargins(12, 0, 0, 0)
                detail_box.setSpacing(2)
                for line in technical:
                    detail_box.addWidget(ui.WrappingLabel("・" + line))
                box.addWidget(CollapsibleSection("詳しく（識別用の値・記録）", detail))
            self.runs_box.addWidget(card)
            self.run_cards.append(card)

    def _tax_context_text(self, state: AppState) -> str:
        company_id = state.selected_company_setting_id
        context = None
        if company_id and hasattr(self.controller, "company_tax_context"):
            try:
                context = self.controller.company_tax_context(company_id)
            except Exception:  # noqa: BLE001 - shown as 確認が必要 (never guessed)
                context = None
        return SettingsDialog._tax_context_summary(context)

    def resizeEvent(self, event) -> None:
        """A narrow window gets the compact navigation (view only: the page, selection and settings stay)."""
        super().resizeEvent(event)
        if hasattr(self, "nav"):
            self.nav.follow_width(self.width())

    def _roundtrip_selection(self):
        state = self.controller.state
        source = Path(state.selected_file) if state.selected_file else None
        company = state.selected_company_setting_id
        text = self.company_combo.currentText() if company else ""
        return company, text, source

    def closeEvent(self, event) -> None:
        if hasattr(self, "roundtrip_card"):
            self.roundtrip_card.release()           # its check is dropped, never blocks; joined below
        self.home_task.shutdown()
        self.reasons_task.shutdown()
        self.mapping_task.shutdown()
        if hasattr(self, "update_manager"):
            self.update_manager.shutdown()
        ui.shutdown_running_tasks()                 # e.g. a closed 変換診断 dialog's diagnosis: joined, never killed
        super().closeEvent(event)

    def _open_settings(self) -> None:
        dialog = SettingsDialog(self.controller, self)
        dialog.exec()
        self._render(self.controller.state)
        self._prepare_if_complete()

    def _select_company(self, index: int) -> None:
        company_id = self.company_combo.itemData(index) if index >= 0 else None
        self.settings_page.show_saved(False)      # a notice about another company's change must not stay
        self._render(self.controller.select_company_setting(company_id))
        if self.controller.state.selected_file:
            self._refresh_current_csv_readiness()
        else:
            self._prepare_if_complete()

    def _show_drop_error(self, message: str) -> None:
        QMessageBox.warning(self, "ファイルを確認してください", message)

    def _copy_guidance(self) -> None:
        presentation = present_main_screen(self.controller.state)
        QApplication.clipboard().setText(presentation.guidance)

    def _copy_diagnostics(self) -> None:
        build = current_build_identity()
        QApplication.clipboard().setText(
            support_diagnostic_text(
                self.controller.state,
                build.version,
                build_commit=build.commit,
                build_identifier=build.identifier,
            )
        )

    def _show_report(self) -> None:
        QMessageBox.information(
            self,
            "検証レポート",
            self.controller.state.verification_report or "検証レポートはまだありません。",
        )

    def _show_jdl_help(self) -> None:
        QMessageBox.information(
            self,
            "JDLへの取り込み",
            JDL_IMPORT_HELP,
        )

    def open_client_readiness(self) -> None:
        """30秒チェック（読むだけ）: 顧問先の会計ソフト × JDL の会社の設定で、いま使えるか."""
        from .client_readiness_dialog import ClientReadinessDialog

        ClientReadinessDialog(self).exec()

    def _make_check_sheet(self) -> None:
        """取込前チェック表（A4 1枚）: 保存した JDL のファイルを読み直して数える。同じフォルダに作って開く."""
        from accounting_converter.application import import_check_sheet as ics

        state = getattr(self, "_shown_state", None) or self.controller.state
        result = state.result_presentation
        if not (result and result.successful and result.output_path):
            return
        company = next((item for item in state.companies
                        if item.company_setting_id == state.selected_company_setting_id), None)
        source = hv.FORMAT_LABELS.get(hv.source_format(state), "入力").split("（")[0]
        data = ics.CheckSheetInput(
            Path(result.output_path), f"{source} → JDL", client=company.display_name if company else "",
            stopped=ics.stopped_from_counts(result.input_journal_count, result.output_journal_count,
                                            "変換の前の確認で止めた仕訳（理由は検証レポート）"))
        try:
            path = ics.write_sheet(data)
        except (OSError, ValueError, UnicodeDecodeError) as error:
            QMessageBox.warning(self, "確認表を作れませんでした", str(error))
            return
        self.result_label.setToolTip(f"JDLと見比べる確認表: {path}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_output_folder(self) -> None:
        result = self.controller.state.result_presentation
        if result and result.output_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(result.output_path.parent)))

    def _render_overview(self, state: AppState, selected_company, badge: str) -> None:
        _render_overview_for(self, state, selected_company, badge)

    def _render(self, state: AppState) -> None:
        presentation = present_main_screen(state)
        selected_company = next(
            (
                item
                for item in state.companies
                if item.company_setting_id == state.selected_company_setting_id
            ),
            None,
        )
        # 毎月の取込ボタンに顧問先名を出す（別の顧問先を選んだまま押す取り違えに気付けるように）
        self.home_page.monthly_button.setText(
            f"{selected_company.display_name} の今月分のファイルを選ぶ…" if selected_company is not None
            else "今月分のファイルを選ぶ（先に顧問先を選んでください）…")
        self.home_page.monthly_button.setAccessibleName(self.home_page.monthly_button.text())
        self.subtitle.setText(
            "JDLの仕訳データを別のJDL会社用CSVへ安全に移行します"
            if selected_company is not None and selected_company.source_label == "JDL"
            else "顧問先の仕訳を、事務所の会計ソフトに取り込めるファイルにします（元のファイルは変えません）"
        )
        self.company_combo.blockSignals(True)
        self.company_combo.clear()
        for item in state.companies:
            self.company_combo.addItem(item.display_name, item.company_setting_id)
        selected_index = next(
            (
                index
                for index in range(self.company_combo.count())
                if self.company_combo.itemData(index) == state.selected_company_setting_id
            ),
            -1,
        )
        self.company_combo.setCurrentIndex(selected_index)
        self.company_combo.blockSignals(False)
        if hasattr(self, "home_page"):
            manual_for = state.selected_company_setting_id if hv.partial_output(state) is not None else None
            self.home_page.render_clients(
                state.companies, state.selected_company_setting_id, self._month_statuses(state), manual_for)
        self.file_name_label.setText(state.selected_file.name if state.selected_file else "")
        self.recognition_label.setText(presentation.recognition_text)
        self.recognition_card.setVisible(state.selected_file is not None)
        self.output_label.setText(str(state.selected_output_file) if state.selected_output_file else "保存先はまだ選択されていません")
        self.status_title.setText(presentation.status_text)
        self.status_detail.setText(presentation.guidance)
        self.status_detail.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        badge, foreground, background = status_visual(presentation.status)
        self.status_badge.setText(badge)
        self.status_badge.setStyleSheet(
            f"color: {foreground}; background: {background}; border-radius: 10px; font-weight: 700;"
        )
        self._render_overview(state, selected_company, badge)
        self.convert_button.setEnabled(presentation.conversion_enabled)
        self.convert_reason_label.setText(hv.convert_button_reason(state, presentation.conversion_enabled))
        self.stops_button.setVisible(bool(hv.blocked_journals(state)[0]))
        summary = state.conversion_summary
        show_opening = bool(summary is not None and getattr(summary, "opening_balance_candidates", ()))
        self.opening_balance_check.setVisible(show_opening)
        self.opening_balance_check.blockSignals(True)
        self.opening_balance_check.setChecked(show_opening and state.opening_balance_acknowledged)
        self.opening_balance_check.blockSignals(False)
        self.copy_guidance_button.setVisible(
            state.selected_file is not None
            and presentation.status.value in {"CONFIRM", "BLOCKED"}
        )
        self.copy_diagnostics_button.setVisible(state.selected_file is not None)
        self._render_pages(state, presentation)
        result = state.result_presentation
        self.result_card.setVisible(result is not None)
        if result is not None:
            balance = "一致" if result.debit_total == result.credit_total else "不一致"
            self.result_label.setText(
                "\n".join(
                    (
                        f"入力仕訳    {result.input_journal_count}件",
                        f"出力仕訳    {result.output_journal_count}件",
                        f"貸借合計    {balance}",
                        f"エラー      {result.error_count}件",
                        f"出力検証    {'成功' if result.output_validation_success else '未完了'}",
                        f"保存先      {result.output_path or '生成されていません'}",
                    )
                )
            )
            self.work_saved_label.setText(result.work_saved)
            self.work_saved_label.setVisible(bool(result.work_saved))
            self.check_sheet_button.setVisible(bool(result.successful and result.output_path))
        self._shown_state = state          # 取込前チェック表は、画面に出ている結果から作る
        if self.nav.current == hv.NAV_HOME:
            self._start_home_overview()
        if self.nav.current == hv.NAV_DIAGNOSIS:
            self._start_reasons()
        self._render_home()
        self._render_reasons_state()
        self._render_mapping_state()
        if hasattr(self, "roundtrip_card"):
            self.roundtrip_card.refresh()          # a result for another company / source is no longer shown

    def _render_pages(self, state: AppState, presentation) -> None:
        """The page-specific texts and which Yayoi-only actions are usable (others say why they are not)."""
        fmt = hv.source_format(state)
        yayoi = hv.is_yayoi(state)
        has_input = state.selected_file is not None and state.selected_company_setting_id is not None
        self.context_file_label.setText(
            f"仕訳データ: {state.selected_file.name}" if state.selected_file else "仕訳データ: 未選択")
        self.readiness_scope_label.setVisible(not yayoi)
        pending = (state.pending_account_confirmations + state.pending_subaccount_confirmations
                   + state.pending_tax_confirmations)
        if fmt is RecognizedFormat.JDL:
            self.settings_action.setText("① JDL移行内容を確かめる")
        else:
            self.settings_action.setText("② 顧問先の科目を、事務所の科目に合わせる")
        self.settings_action.setAccessibleName(self.settings_action.text())
        self.settings_action.setEnabled(has_input)
        view = (self.mapping_panel.view if has_input and self._mapping_key is not None
                and self._mapping_key == self.mapping_request_key() else None)
        self.review_status_label.setText(
            f"一覧の読み込み結果: 人の確認が必要 {sum(g.count(mv.UNCONFIRMED) + g.count(mv.WAITING_PARENT) for g in view.groups):,}件"
            f" / JDL側の登録・確認待ち {sum(g.count(mv.NEEDS_JDL) + g.count(mv.NEEDS_EVIDENCE) for g in view.groups):,}件"
            "（下の一覧。内容の見直しや変更もここから開けます）。" if view is not None else
            "会社と仕訳データを選ぶと確認できます。" if not has_input else
            f"未確認: 科目 {state.pending_account_confirmations:,}件 / 補助科目 "
            f"{state.pending_subaccount_confirmations:,}件 / 税区分 {state.pending_tax_confirmations:,}件"
            if pending else "未確認の対応はありません（内容の見直しや変更もここから開けます）。")
        self.migration_status_button.setEnabled(yayoi)
        self.decision_status_label.setText(
            "承認待ちの項目の試算と未移行の仕訳の一覧を表示します（閲覧・試算のみ。承認の記録は画面ではできず、開発側で記録します）。"
            if yayoi else "弥生のデータでだけ使えます（Money Forward・JDL移行には税理士の判断・未移行の管理はありません）。")
        self.ready_only_button.setVisible(yayoi)
        mf = hv.is_moneyforward(state)
        # 全件で作れないときだけ出す（作れるなら全件で作る）
        self.mf_ready_only_button.setVisible(mf and not presentation.conversion_enabled
                                             and presentation.status is not UserFacingStatus.SUCCESS)
        # 外せば作れるときは、これが次に押すボタン（青）。それ以外はふつうのボタン
        primary = bool(getattr(state.month_stops, "can_exclude", False) and hv.blocked_journals(state)[0])
        if (self.mf_ready_only_button.objectName() == "primaryButton") != primary:
            self.mf_ready_only_button.setObjectName("primaryButton" if primary else "")
            self.mf_ready_only_button.style().unpolish(self.mf_ready_only_button)
            self.mf_ready_only_button.style().polish(self.mf_ready_only_button)
        self.ready_only_scope_label.setVisible(not yayoi and not mf and state.selected_file is not None)
        self.output_status_label.setText(
            f"{presentation.status_text}。" + (
                "保存したファイルをJDLで読み込んでください。"
                if presentation.status is UserFacingStatus.SUCCESS
                else "全件を変換できます。" if presentation.conversion_enabled
                else ""))   # 押せない理由はボタンの横の1行に出す（D4）
        self._settings_stale = True
        if self.nav.current == hv.NAV_SETTINGS:
            self._render_settings()
        if self.nav.current == hv.NAV_REVIEW:
            self._start_mapping()


def _combo_targets(combo) -> set:
    return {combo.itemData(i) for i in range(combo.count())} - {None}


def _tab_label(label: str, total: int, remaining: int) -> str:
    """Short tab text that does not rely on colour: 残りN / ✓完了 / なし."""
    if total == 0:
        return f"{label} なし"
    return f"{label} 残り{remaining}" if remaining else f"{label} ✓完了"


_SUBACCOUNT_STATUS_TEXT = {
    "親科目の確認待ち": "親科目の確認待ち（登録要否は未判定）",
    "JDL側で登録が必要": "JDL側で登録が必要",
}
_SUBACCOUNT_STATUS_HELP = {
    "親科目の確認待ち": "親科目を確定すると、JDLの補助の候補と、JDL側で登録が必要かどうかを判定します。",
    "JDL側で登録が必要": "確定した親科目の下に、同じ名前のJDL補助がありません。JDLで登録するか、別の補助を選んでください。",
}


# 科目の表で「JDLに新しく登録する」を選んだ行（保存はしない。登録の手順書に載せる）
REGISTER_SELECTION = "__JDL_REGISTER__"
REGISTER_LABEL = "JDLに新しく登録する（手順書に載せる）"


def _set_confirmation_text(checkbox: QCheckBox, selection) -> None:
    """Short label in the table; the full meaning stays in the tooltip."""
    # The column header says 確認; the state column says what is confirmed.
    checkbox.setText("")
    if selection == PARENT_ONLY_SELECTION:
        checkbox.setToolTip("この補助情報をJDLへ引き継がず、親科目のみで変換することを確認しました")
    else:
        checkbox.setToolTip("選んだ対応先を確認しました。チェックした行だけが保存されます。")


def _subaccount_category(item, combo, checkbox) -> str:
    if checkbox.isChecked():
        return "確認済み"
    targets = _combo_targets(combo) - {PARENT_ONLY_SELECTION}
    if not targets:
        return "親科目の確認待ち"
    if item.mapping_type == "SUBACCOUNT" and item.source_value not in targets:
        return "JDL側で登録が必要"
    return "判断できる項目"


def _set_metric(metric, value: str, hint: str = "") -> None:
    _tile, value_label, hint_label = metric
    value_label.setText(value)
    hint_label.setText(hint)
    hint_label.setVisible(bool(hint))


def _render_overview_for(window, state: AppState, selected_company, badge: str) -> None:
    recognition = state.file_recognition
    source = {
        RecognizedFormat.MONEYFORWARD: "Money Forward",
        RecognizedFormat.YAYOI: "弥生会計",
        RecognizedFormat.JDL: "JDL",
    }.get(recognition.format, "未対応") if recognition else "未選択"
    _set_metric(window.metric_source, source,
                selected_company.source_label + "の会社設定" if selected_company else "")
    _set_metric(window.metric_format, recognition.display_name if recognition else "—",
                f"{recognition.journal_count}仕訳" if recognition and recognition.journal_count else "")
    _set_metric(window.metric_company, selected_company.display_name if selected_company else "未選択",
                selected_company.status_label if selected_company else "")
    summary = state.formal_ready_summary
    _set_metric(window.metric_check,
                f"{summary[0]:,} / {summary[1]:,} 仕訳" if summary else badge,
                "正式変換できる仕訳数" if summary else "")
    owners = dict(state.blocker_owner_counts)
    counts = {"READY": summary[0] if summary else 0, **owners}
    for owner, pill in window.owner_pills.items():
        count = counts.get(owner, 0)
        label, foreground, background = OWNER_VISUALS[owner]
        pill.setVisible(bool(count))
        pill.setText(f"{label}  {count:,}")
        pill.setStyleSheet(pill_style(foreground, background))


class SettingsDialog(QDialog):
    def __init__(self, controller: AccountingConverterController, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.profile_ids = [item.profile_id for item in controller.state.profiles]
        self.setWindowTitle("設定")
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(16)
        title = QLabel("会社設定")
        title.setObjectName("title")
        layout.addWidget(title)

        company_row = QHBoxLayout()
        company_row.addWidget(QLabel("会社設定"))
        self.company_combo = QComboBox()
        for item in controller.state.companies:
            self.company_combo.addItem(
                f"{item.display_name}  /  {item.source_label} → JDL  /  {item.status_label}",
                item.company_setting_id,
            )
        company_row.addWidget(self.company_combo, 1)
        layout.addLayout(company_row)
        company_actions = QGridLayout()
        add_company = QPushButton("会社を追加")
        add_company.clicked.connect(self._add_company)
        rename_company = QPushButton("名前を変更")
        rename_company.clicked.connect(self._rename_company)
        delete_company = QPushButton("削除")
        delete_company.clicked.connect(self._delete_company)
        confirm_tax = QPushButton("対応内容を確認・変更")
        confirm_tax.clicked.connect(self._review_settings)
        refresh_master = QPushButton("JDL科目一覧を更新")
        refresh_master.clicked.connect(self._refresh_master)
        self.tax_context_button = QPushButton("JDL税設定を確認・変更")
        self.tax_context_button.clicked.connect(self._confirm_tax_context)
        trade_partner_button = QPushButton("取引先情報の扱い")
        trade_partner_button.clicked.connect(self._confirm_trade_partner_policy)
        migration_review_button = QPushButton("JDL移行内容を確認")
        migration_review_button.clicked.connect(self._review_jdl_migration)
        refresh_master.setMinimumWidth(refresh_master.sizeHint().width() + 12)
        self.tax_context_button.setMinimumWidth(
            self.tax_context_button.sizeHint().width() + 12
        )
        company_actions.addWidget(add_company, 0, 0)
        company_actions.addWidget(rename_company, 0, 1)
        company_actions.addWidget(delete_company, 0, 2)
        company_actions.addWidget(confirm_tax, 1, 0)
        company_actions.addWidget(refresh_master, 1, 1)
        company_actions.addWidget(self.tax_context_button, 1, 2)
        company_actions.addWidget(trade_partner_button, 2, 0)
        company_actions.addWidget(migration_review_button, 2, 1)
        for column in range(3):
            company_actions.setColumnStretch(column, 1)
        layout.addLayout(company_actions)

        profile_row = QHBoxLayout()
        profile_label = QLabel("対応設定")
        profile_label.hide()
        profile_row.addWidget(profile_label)
        self.profile_combo = QComboBox()
        self.profile_combo.hide()
        self.profile_combo.addItems([item.profile_name for item in controller.state.profiles])
        if controller.state.selected_profile_id in self.profile_ids:
            self.profile_combo.setCurrentIndex(
                self.profile_ids.index(controller.state.selected_profile_id)
            )
        else:
            self.profile_combo.setCurrentIndex(-1)
        self.profile_combo.currentIndexChanged.connect(self._select_profile)
        profile_row.addWidget(self.profile_combo, 1)
        import_button = QPushButton("追加")
        import_button.hide()
        import_button.clicked.connect(self._import_profile)
        profile_row.addWidget(import_button)
        layout.addLayout(profile_row)

        context_row = QHBoxLayout()
        context_row.addWidget(QLabel("JDL科目一覧"))
        self.context_label = QLabel(
            "科目一覧設定済み"
            if controller.state.selected_context_file
            else "未設定"
        )
        context_row.addWidget(self.context_label, 1)
        context_button = QPushButton("選択")
        context_button.hide()
        context_button.clicked.connect(self._select_context)
        context_row.addWidget(context_button)
        layout.addLayout(context_row)
        self.environment_label = QLabel()
        self.environment_label.setWordWrap(True)
        layout.addWidget(self.environment_label)
        self.tax_context_label = QLabel()
        self.tax_context_label.setWordWrap(True)
        layout.addWidget(self.tax_context_label)
        note = QLabel("科目構成が変わった場合は「JDL科目一覧を更新」を使用してください。")
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.message_label = QLabel(controller.state.user_message)
        self.message_label.setWordWrap(True)
        layout.addWidget(self.message_label)
        close_button = QPushButton("閉じる")
        close_button.clicked.connect(self.accept)
        layout.addWidget(close_button, alignment=Qt.AlignmentFlag.AlignRight)
        self.company_combo.currentIndexChanged.connect(self._company_changed)
        selected_index = self.company_combo.findData(
            controller.state.selected_company_setting_id
        )
        if selected_index >= 0:
            self.company_combo.setCurrentIndex(selected_index)
        self._refresh_selected_setting(controller.state)

    def _select_profile(self, index: int) -> None:
        profile_id = self.profile_ids[index] if 0 <= index < len(self.profile_ids) else None
        self.controller.select_profile(profile_id)
        self.message_label.setText(self.controller.state.user_message)

    def _import_profile(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "初期設定ファイルを追加", "", "JSON files (*.json)")
        if filename:
            state = self.controller.import_profile(Path(filename))
            self.profile_ids = [item.profile_id for item in state.profiles]
            self.profile_combo.blockSignals(True)
            self.profile_combo.clear()
            self.profile_combo.addItems([item.profile_name for item in state.profiles])
            if state.selected_profile_id in self.profile_ids:
                self.profile_combo.setCurrentIndex(self.profile_ids.index(state.selected_profile_id))
            self.profile_combo.blockSignals(False)
            self.message_label.setText(state.user_message)

    def _select_context(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "会社専用のJDL設定を選択", "", "JSON files (*.json)")
        if filename:
            state = self.controller.select_context_file(Path(filename))
            self.context_label.setText(
                "科目一覧設定済み" if state.selected_context_file else "未設定"
            )
            self.message_label.setText(state.user_message)

    def _add_company(self) -> None:
        dialog = CompanyAddDialog(self.controller, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(self.controller.state)

    def _company_changed(self, _index: int) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            return
        state = self.controller.select_company_setting(company_id)
        self._refresh_selected_setting(state)

    def _rename_company(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            return
        current = self.company_combo.currentText().split("  /  ", 1)[0]
        dialog = CompanyRenameDialog(current, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(
                self.controller.rename_company_setting(company_id, dialog.display_name)
            )

    def _delete_company(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            return
        if confirm_company_deletion(self, self.controller, company_id):
            self._reload_companies(self.controller.delete_company_setting(company_id))

    def _confirm_tax(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            self.message_label.setText("会社設定を選択してください。")
            return
        dialog = TaxMappingConfirmationDialog(self.controller, company_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(self.controller.state)

    def _confirm_tax_context(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            self.message_label.setText("会社設定を選択してください。")
            return
        dialog = JdlTaxContextConfirmationDialog(self.controller, company_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(self.controller.state)

    def _confirm_trade_partner_policy(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            self.message_label.setText("会社設定を選択してください。")
            return
        dialog = TradePartnerPolicyDialog(self.controller, company_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(self.controller.state)

    def _review_jdl_migration(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            self.message_label.setText("会社設定を選択してください。")
            return
        try:
            review = self.controller.current_jdl_migration_review(company_id)
        except Exception as exc:
            log_local_exception("jdl_migration_review_load", exc)
            QMessageBox.warning(
                self, "移行内容を確認できませんでした",
                exc.user_message
                if isinstance(exc, JdlMigrationReviewError)
                else "確認ファイルと会社設定を確認してください。",
            )
            return
        dialog = JdlMigrationHumanReviewDialog(self.controller, review, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(self.controller.state)

    def _review_settings(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            self.message_label.setText("会社設定を選択してください。")
            return
        try:
            review = self.controller.review_company_settings_with_current_source(
                company_id
            )
            tax_review = self.controller.company_tax_mapping_review(
                company_id, affected_counts=dict(review.tax_category_counts),
                observed_source_values=review.observed_tax_categories or review.tax_categories,
            )
        except Exception as exc:
            log_local_exception("company_mapping_update_review", exc)
            self.message_label.setText("現在の対応内容を確認できませんでした。")
            return
        dialog = CompanyMappingUpdateDialog(
            self.controller, review, self, tax_review=tax_review, tax_message=(
                "税設定の確認が必要です。CSV読込時に確認できます。"
                if not tax_review.context_compatible
                else tax_review.user_message
                if not tax_review.items
                else f"未確認の税区分が{len(tax_review.items)}件あります。"
            )
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._reload_companies(self.controller.state)
        if tax_review.items:
            self._confirm_tax()
        else:
            self.accept()

    def _refresh_master(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            self.message_label.setText("会社設定を選択してください。")
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, "新しいJDL科目一覧PDFを選択", "", "PDF files (*.pdf)"
        )
        if not filename:
            return
        try:
            plan = self.controller.plan_company_master_refresh(
                company_id, Path(filename)
            )
        except Exception as exc:
            log_local_exception("jdl_account_master_refresh_plan", exc)
            self.message_label.setText("JDL科目一覧を確認できませんでした。")
            return
        dialog = CompanyMasterRefreshDialog(self.controller, plan, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(self.controller.state)

    def _review_new_accounts(self) -> None:
        company_id = self.company_combo.currentData()
        if not company_id:
            self.message_label.setText("会社設定を選択してください。")
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, "Money Forwardの仕訳CSVを選択", "", "CSV files (*.csv)"
        )
        if not filename:
            return
        try:
            review = self.controller.review_company_mapping_updates(
                company_id, Path(filename)
            )
        except Exception as exc:
            log_local_exception("company_mapping_update_review", exc)
            self.message_label.setText("CSVと現在の会社設定を確認できませんでした。")
            return
        if not review.items and not review.descriptions and not review.observed_tax_categories and not review.tax_categories:
            self.message_label.setText("追加確認が必要な科目はありません。")
            return
        tax_review = None
        if review.observed_tax_categories or review.tax_categories:
            state = self.controller.ensure_selected_tax_requirements(review)
            if state.developer_error is not None:
                self.message_label.setText(state.user_message)
                return
            tax_review = self.controller.company_tax_mapping_review(
                company_id, affected_counts=dict(review.tax_category_counts),
                observed_source_values=review.observed_tax_categories or review.tax_categories,
            )
        dialog = CompanyMappingUpdateDialog(
            self.controller, review, self, tax_review=tax_review
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._reload_companies(self.controller.state)

    def _reload_companies(self, state: AppState) -> None:
        self.profile_ids = [item.profile_id for item in state.profiles]
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        self.profile_combo.addItems([item.profile_name for item in state.profiles])
        self.profile_combo.blockSignals(False)
        self.company_combo.blockSignals(True)
        self.company_combo.clear()
        for item in state.companies:
            self.company_combo.addItem(
                f"{item.display_name}  /  {item.source_label} → JDL  /  {item.status_label}",
                item.company_setting_id,
            )
        selected_index = self.company_combo.findData(state.selected_company_setting_id)
        self.company_combo.setCurrentIndex(selected_index)
        self.company_combo.blockSignals(False)
        self._refresh_selected_setting(state)

    def _refresh_selected_setting(self, state: AppState) -> None:
        company_id = state.selected_company_setting_id
        self.context_label.setText(
            "JDL IBEX 出納帳 35.5 / 科目一覧設定済み"
            if state.selected_context_file
            else "未設定"
        )
        self.environment_label.setText(
            "\n".join(
                (
                    f"JDL環境: {state.jdl_environment_label}",
                    f"科目一覧: {state.jdl_master_state}",
                    f"最終更新日: {state.jdl_master_updated_at or '未確認'}",
                )
            )
        )
        self.tax_context_button.setVisible(bool(company_id))
        context = None
        if company_id:
            try:
                context = self.controller.company_tax_context(company_id)
            except Exception:
                context = None
        self.tax_context_label.setText(self._tax_context_summary(context))
        if state.selected_profile_id in self.profile_ids:
            self.profile_combo.blockSignals(True)
            self.profile_combo.setCurrentIndex(
                self.profile_ids.index(state.selected_profile_id)
            )
            self.profile_combo.blockSignals(False)
        self.message_label.setText(
            self.controller.company_setting_status_reason(company_id)
            if company_id
            else state.user_message
        )

    @staticmethod
    def _tax_context_summary(context) -> str:
        if context is None:
            return "JDL税設定: 確認が必要です"
        if context.tax_processing_mode is JdlTaxProcessingMode.EXEMPT:
            return "JDL税設定: 免税 / 確認済み"
        processing = (
            "税抜"
            if context.tax_processing_mode
            is JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
            else "税込"
        )
        if context.effective_taxation_method is JdlTaxationMethod.SIMPLIFIED:
            category_labels = {
                JdlSimplifiedBusinessCategory.FIRST: "第一種事業",
                JdlSimplifiedBusinessCategory.SECOND: "第二種事業",
                JdlSimplifiedBusinessCategory.THIRD: "第三種事業",
                JdlSimplifiedBusinessCategory.FOURTH: "第四種事業",
                JdlSimplifiedBusinessCategory.FIFTH: "第五種事業",
                JdlSimplifiedBusinessCategory.SIXTH: "第六種事業",
            }
            category = category_labels.get(
                context.simplified_business_category, "事業区分未確認"
            )
            return f"JDL税設定: 課税 / {processing} / 簡易課税 / {category} / 確認済み"
        credit_labels = {
            JdlInputTaxCreditMethod.INDIVIDUAL: "個別対応方式",
            JdlInputTaxCreditMethod.PROPORTIONAL: "一括比例配分方式",
        }
        credit_method = credit_labels.get(
            context.effective_input_tax_credit_method, "控除方式未確認"
        )
        return f"JDL税設定: 課税 / {processing} / 原則課税 / {credit_method} / 確認済み"


class JdlMigrationHumanReviewDialog(QDialog):
    def __init__(self, controller, review, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.review = review
        self.account_controls = {}
        self.subaccount_controls = {}
        self.tax_controls = {}
        self.description_controls = {}
        self.setWindowTitle("JDL移行内容を確認")
        self.resize(920, 680)
        self.setMinimumSize(700, 480)
        outer = QVBoxLayout(self)
        outer.addWidget(QLabel("JDL移行内容を確認"))
        guidance = QLabel(
            "候補は自動確定されません。選択した項目だけを確認済みとして保存します。"
        )
        guidance.setWordWrap(True)
        outer.addWidget(guidance)

        source_label = QLabel(f"対象ファイル: {review.source_path.name}")
        source_label.setObjectName("muted")
        outer.addWidget(source_label)

        summary = QLabel(
            f"既存対応: 科目 {review.reused_account_count}件 / "
            f"補助科目 {review.reused_subaccount_count}件 / "
            f"税区分 {review.reused_tax_count}件\n"
            f"今回の確認: 科目 {len(review.accounts)}件 / "
            f"補助科目 {len(review.subaccounts)}件 / "
            f"税区分 {len(review.taxes)}件 / 摘要 {len(review.descriptions)}件"
        )
        summary.setWordWrap(True)
        outer.addWidget(summary)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("muted")
        outer.addWidget(self.progress_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("page")
        layout = QVBoxLayout(content)
        layout.setSpacing(14)

        account_title = QLabel(f"科目の確認（{len(review.accounts)}件）")
        account_title.setObjectName("sectionTitle")
        layout.addWidget(account_title)
        account_table = QTableWidget(len(review.accounts), 6)
        account_table.setHorizontalHeaderLabels(
            ("入力元コード", "入力元科目", "差異", "影響", "JDLの科目", "確認")
        )
        account_table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.ResizeMode.Stretch
        )
        classification_labels = {
            "SAME_CODE_NAME_CHANGED": "同じコード・名称変更",
            "SAME_NAME_CODE_CHANGED": "同じ名称・コード変更",
            "AMBIGUOUS": "候補が複数あります",
            "NONE": "推奨候補なし",
        }
        for row, item in enumerate(review.accounts):
            account_table.setItem(row, 0, QTableWidgetItem(item.source_code))
            account_table.setItem(row, 1, QTableWidgetItem(item.source_name))
            account_table.setItem(row, 2, QTableWidgetItem(
                classification_labels.get(item.classification, "確認が必要")
            ))
            account_table.setItem(row, 3, QTableWidgetItem(
                f"{item.affected_journal_count}仕訳"
            ))
            combo = WheelSafeComboBox()
            combo.addItem("未選択", None)
            if item.recommended_targets:
                heading_index = combo.count()
                combo.addItem("推奨候補", None)
                combo.model().item(heading_index).setEnabled(False)
            for code, name in item.recommended_targets:
                combo.addItem(f"{code} {name}", (code, name))
            other_targets = tuple(
                target for target in item.targets
                if target not in item.recommended_targets
            )
            if other_targets:
                heading_index = combo.count()
                combo.addItem("その他のJDL科目", None)
                combo.model().item(heading_index).setEnabled(False)
                for code, name in other_targets:
                    combo.addItem(f"{code} {name}", (code, name))
            if not item.targets:
                combo.addItem("対応する利用可能なJDL科目がありません", None)
                combo.setToolTip(
                    "JDL側で科目を使用可能にして、JDL科目一覧を更新してください。"
                )
            elif not item.recommended_targets:
                combo.setToolTip(
                    "変換先で自動的に対応できる科目が見つかりません。現在のJDL科目一覧から対応先を選択してください。"
                )
            if item.disabled_name_match:
                combo.setToolTip(
                    "同名科目はJDL側で使用不可です。使用可能にしてJDL科目一覧を更新するか、他のJDL科目を明示選択してください。"
                )
            confirmed = QCheckBox("確認しました")
            confirmed.setEnabled(False)
            combo.currentIndexChanged.connect(
                lambda _index, box=combo, check=confirmed: (
                    check.setChecked(False),
                    check.setEnabled(box.currentData() is not None),
                    self._refresh_save_state(),
                )
            )
            confirmed.toggled.connect(self._refresh_save_state)
            account_table.setCellWidget(row, 4, combo)
            account_table.setCellWidget(row, 5, confirmed)
            self.account_controls[item.key] = (combo, confirmed)
        account_table.resizeRowsToContents()
        account_table.setMinimumHeight(min(260, 62 + len(review.accounts) * 38))
        layout.addWidget(account_table)
        if any(not item.targets for item in review.accounts):
            unavailable = QLabel(
                "対応する利用可能なJDL科目がありません。JDL側で科目を使用可能にした後、会社設定の「JDL科目一覧を更新」を実行してください。"
            )
            unavailable.setWordWrap(True)
            layout.addWidget(unavailable)
        elif any(not item.recommended_targets for item in review.accounts):
            no_recommendation = QLabel(
                "推奨候補がない科目があります。下の一覧から変換先科目を選ぶか、"
                "JDL側で科目を追加した後に「JDL科目一覧を更新」してください。"
            )
            no_recommendation.setObjectName("muted")
            no_recommendation.setWordWrap(True)
            layout.addWidget(no_recommendation)

        subaccount_title = QLabel(f"補助科目の確認（{len(review.subaccounts)}件）")
        subaccount_title.setObjectName("sectionTitle")
        layout.addWidget(subaccount_title)
        sub_table = QTableWidget(len(review.subaccounts), 4)
        sub_table.setHorizontalHeaderLabels(("親科目", "入力元補助", "処理方法", "確認"))
        sub_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for row, item in enumerate(review.subaccounts):
            sub_table.setItem(row, 0, QTableWidgetItem(
                f"{item.parent_code} {item.parent_name}"
            ))
            sub_table.setItem(row, 1, QTableWidgetItem(
                f"{item.source_code} {item.source_name}（{item.affected_journal_count}仕訳）"
            ))
            combo = WheelSafeComboBox()
            combo.addItem("未選択", None)
            for code, name in item.targets:
                combo.addItem(f"JDL補助科目へ対応: {code} {name}", (code, name))
            combo.addItem(
                "親科目のみで変換する",
                SubaccountPolicy.PARENT_ONLY_CONFIRMED.value,
            )
            if not item.targets:
                combo.setToolTip(
                    "補助を保持するにはJDL側で補助科目を作成し、科目一覧を更新してください。"
                )
                sub_table.item(row, 1).setToolTip(
                    "補助を保持するにはJDL側で補助科目を作成し、科目一覧を更新してください。親科目のみを選ぶと補助情報は引き継がれません。"
                )
            confirmed = QCheckBox("確認しました")
            confirmed.setEnabled(False)
            combo.currentIndexChanged.connect(
                lambda _index, box=combo, check=confirmed: (
                    check.setChecked(False),
                    check.setEnabled(box.currentData() is not None),
                    self._refresh_save_state(),
                )
            )
            confirmed.toggled.connect(self._refresh_save_state)
            sub_table.setCellWidget(row, 2, combo)
            sub_table.setCellWidget(row, 3, confirmed)
            self.subaccount_controls[item.key] = (combo, confirmed)
        sub_table.resizeRowsToContents()
        sub_table.setMinimumHeight(min(230, 62 + len(review.subaccounts) * 38))
        layout.addWidget(sub_table)
        if any(not item.targets for item in review.subaccounts):
            subaccount_note = QLabel(
                "変換先JDLにはこの補助科目がありません。補助科目を保持する場合は、"
                "JDL側で対象の親科目に補助科目を作成してから「JDL科目一覧を更新」してください。"
                "親科目のみで変換する場合、補助情報は引き継がれません。"
            )
            subaccount_note.setObjectName("muted")
            subaccount_note.setWordWrap(True)
            layout.addWidget(subaccount_note)

        tax_title = QLabel(f"税設定（{len(review.taxes)}件）")
        tax_title.setObjectName("sectionTitle")
        layout.addWidget(tax_title)
        tax_context = QLabel(
            "JDL Version / 課税事業者・免税 / 税込・税抜 / 課税方式 / 対応方式を"
            "既存の「JDL税設定を確認」から確認してください。"
        )
        tax_context.setWordWrap(True)
        layout.addWidget(tax_context)
        for item in review.taxes:
            tax_state = (
                "実機確認済み・この税区分の確認が必要"
                if item.evidence_status == "VERIFIED_BY_REAL_IMPORT"
                else "実機確認済みですが、現在のJDL税設定と一致しません"
                if item.evidence_status == "VERIFIED_CONTEXT_MISMATCH"
                else "実機確認済みですが、確認に使用したJDL科目の条件と一致しません"
                if item.evidence_status == "VERIFIED_MASTER_MISMATCH"
                else "実機確認が不足しているため変換できません"
            )
            label = QLabel(
                f"{item.label or '税区分'}: {item.row_count}行 / "
                f"{tax_state}"
                + (f"（{item.dependency_detail}）" if item.dependency_detail else "")
            )
            label.setWordWrap(True)
            layout.addWidget(label)
            if (
                item.evidence_status == "VERIFIED_BY_REAL_IMPORT"
                and item.status == "HUMAN_CONFIRMATION_REQUIRED"
            ):
                confirmation = QCheckBox("この税区分を確認しました")
                confirmation.toggled.connect(self._refresh_save_state)
                layout.addWidget(confirmation)
                self.tax_controls[item.source_key] = confirmation

        description_title = QLabel(f"摘要の確認（{len(review.descriptions)}件）")
        description_title.setObjectName("sectionTitle")
        layout.addWidget(description_title)
        for item in review.descriptions:
            length_text = (
                f"{item.current_length}文字"
                if item.current_length
                else "文字数詳細なし"
            )
            layout.addWidget(QLabel(
                f"{item.journal_identifier}: {length_text} / "
                "32文字を超えるため変換できません。"
            ))
            current = QLabel(f"現在の摘要: {item.current_description}")
            current.setWordWrap(True)
            layout.addWidget(current)
            replacement = QLineEdit()
            replacement.setPlaceholderText("置換後の摘要（1〜32文字）")
            confirmation = QCheckBox("この摘要への置換を確認しました")
            confirmation.setEnabled(False)
            replacement.textChanged.connect(
                lambda text, field=replacement, check=confirmation: (
                    check.setChecked(False),
                    check.setEnabled(self._valid_description_replacement(text)),
                    self._refresh_save_state(),
                )
            )
            confirmation.toggled.connect(self._refresh_save_state)
            layout.addWidget(replacement)
            layout.addWidget(confirmation)
            self.description_controls[item.row_key] = (
                replacement,
                confirmation,
            )
        description_note = QLabel(
            "切り捨ては行いません。変換するには、確認済みの置換ルールが必要です。"
        )
        description_note.setWordWrap(True)
        layout.addWidget(description_note)
        layout.addStretch(1)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        self.status_label = QLabel(
            "未確認または実機確認が不足している項目がある間は変換できません。"
        )
        self.status_label.setWordWrap(True)
        outer.addWidget(self.status_label)
        footer = QFrame()
        footer.setObjectName("dialogFooter")
        actions = QHBoxLayout(footer)
        actions.setContentsMargins(0, 8, 0, 0)
        cancel = QPushButton("キャンセル")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("確認済み0件を保存")
        self.save_button.setObjectName("primaryButton")
        self.save_button.setAutoDefault(False)
        self.save_button.setDefault(False)
        self.save_button.clicked.connect(self._save)
        actions.addStretch(1)
        actions.addWidget(cancel)
        actions.addWidget(self.save_button)
        outer.addLayout(actions)
        self._refresh_save_state()

    def _confirmed_count(self) -> int:
        return sum(
            check.isChecked() and combo.currentData() is not None
            for combo, check in (
                *self.account_controls.values(),
                *self.subaccount_controls.values(),
            )
        ) + sum(
            check.isChecked() for check in self.tax_controls.values()
        ) + sum(
            check.isChecked() and self._valid_description_replacement(field.text())
            for field, check in self.description_controls.values()
        )

    def _refresh_save_state(self, _checked=None) -> None:
        confirmed = self._confirmed_count()
        total = (
            len(self.account_controls)
            + len(self.subaccount_controls)
            + len(self.tax_controls)
            + len(self.description_controls)
        )
        self.progress_label.setText(
            f"この画面で確認済み: {confirmed}件 / 未確認: {total - confirmed}件"
        )
        self.save_button.setText(f"確認済み{confirmed}件を保存")
        self.save_button.setEnabled(confirmed > 0)

    def _save(self) -> None:
        account_selections = {
            key: combo.currentData()
            for key, (combo, _check) in self.account_controls.items()
            if combo.currentData() is not None
        }
        account_confirmed = {
            key for key, (_combo, check) in self.account_controls.items()
            if check.isChecked()
        }
        subaccount_selections = {
            key: combo.currentData()
            for key, (combo, _check) in self.subaccount_controls.items()
            if combo.currentData() is not None
        }
        subaccount_confirmed = {
            key for key, (_combo, check) in self.subaccount_controls.items()
            if check.isChecked()
        }
        tax_confirmed = {
            key for key, check in self.tax_controls.items() if check.isChecked()
        }
        description_replacements = {
            key: field.text()
            for key, (field, _check) in self.description_controls.items()
            if field.text()
        }
        description_confirmed = {
            key
            for key, (_field, check) in self.description_controls.items()
            if check.isChecked()
        }
        saved_count = (
            len(account_confirmed)
            + len(subaccount_confirmed)
            + len(tax_confirmed)
            + len(description_confirmed)
        )
        remaining_count = (
            len(self.account_controls)
            + len(self.subaccount_controls)
            + len(self.tax_controls)
            + len(self.description_controls)
            - saved_count
        )
        try:
            self.controller.save_jdl_migration_review(
                self.review, account_selections, account_confirmed,
                subaccount_selections, subaccount_confirmed, tax_confirmed,
                description_replacements, description_confirmed,
            )
        except Exception as exc:
            log_local_exception("jdl_migration_review_save", exc)
            reason = (
                exc.user_message
                if isinstance(exc, JdlMigrationReviewError)
                else "会社設定の保存に失敗しました。再試行してください。"
            )
            self.status_label.setText(f"確認結果を保存できませんでした。{reason}")
            QMessageBox.warning(
                self, "確認結果を保存できませんでした",
                reason,
            )
            return
        QMessageBox.information(
            self,
            "確認結果を保存しました",
            f"{saved_count}件を保存しました。未確認{remaining_count}件が残っています。",
        )
        self.accept()

    @staticmethod
    def _valid_description_replacement(value: str) -> bool:
        if not 1 <= len(value) <= 32:
            return False
        try:
            value.encode("cp932", errors="strict")
        except UnicodeEncodeError:
            return False
        return True


class TradePartnerPolicyDialog(QDialog):
    def __init__(self, controller, company_id: str, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.company_id = company_id
        self.setWindowTitle("取引先情報の扱い")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        title = QLabel("Money Forwardの取引先情報")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        explanation = QLabel(
            "JDLには取引先専用のCSV項目がないため、この会社では取引先名を"
            "摘要へ追加して記録します。摘要が32文字を超える場合やJDLで表現"
            "できない文字がある場合は、情報を省略せず変換を停止します。"
        )
        explanation.setWordWrap(True)
        layout.addWidget(explanation)
        state = controller.company_trade_partner_policy_state(company_id)
        self.confirmed = QCheckBox(
            "取引先名を摘要に引き継ぐ"
        )
        self.confirmed.setChecked(state.confirmed)
        self.confirmed.setEnabled(state.context_compatible and not state.confirmed)
        layout.addWidget(self.confirmed)
        self.message = QLabel(
            "設定済みです。"
            if state.confirmed
            else "JDL設定の確認後に明示的な確認が必要です。"
            if not state.context_compatible
            else "自動では有効になりません。内容を確認してください。"
        )
        self.message.setObjectName("muted")
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("保存")
        self.save_button.setObjectName("primaryButton")
        self.save_button.setEnabled(
            state.context_compatible and not state.confirmed and self.confirmed.isChecked()
        )
        self.confirmed.toggled.connect(
            lambda checked: self.save_button.setEnabled(
                state.context_compatible and not state.confirmed and checked
            )
        )
        self.save_button.clicked.connect(self._save)
        actions.addStretch(1)
        actions.addWidget(cancel)
        actions.addWidget(self.save_button)
        layout.addLayout(actions)

    def _save(self) -> None:
        state = self.controller.confirm_company_trade_partner_policy(
            self.company_id, explicitly_confirmed=self.confirmed.isChecked()
        )
        if state.developer_error is not None:
            self.message.setText("保存できませんでした。JDL設定を確認してください。")
            return
        self.accept()


class CompanyMasterRefreshDialog(QDialog):
    def __init__(self, controller, plan, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.plan = plan
        self.controls: list[tuple[str, QComboBox, QCheckBox]] = []
        self.setWindowTitle("JDL科目一覧を更新")
        self.resize(860, 620)
        self.setMinimumSize(720, 500)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("JDL科目一覧の変更を確認"))
        note = QLabel(
            "同じコードと名称の科目対応は保持します。"
            "変更または削除された対応だけ再確認してください。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(("入力元の科目", "JDLの科目", "確認"))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        stale = tuple(item for item in plan.items if not item.preserved)
        self.table.setRowCount(len(stale))
        for row, item in enumerate(stale):
            self.table.setItem(row, 0, QTableWidgetItem(item.source_value))
            target = WheelSafeComboBox()
            target.addItem("未選択", None)
            for value in item.available_targets:
                target.addItem(value, value)
            confirmed = QCheckBox("確認しました")
            confirmed.setEnabled(False)
            target.currentIndexChanged.connect(
                lambda _index, combo=target, checkbox=confirmed: (
                    checkbox.setChecked(False),
                    checkbox.setEnabled(combo.currentData() is not None),
                    self._update_action(),
                )
            )
            confirmed.stateChanged.connect(self._update_action)
            self.table.setCellWidget(row, 1, target)
            self.table.setCellWidget(row, 2, confirmed)
            self.controls.append((item.source_value, target, confirmed))
        layout.addWidget(self.table, 1)
        self.status_label = QLabel(
            f"保持: {len(plan.items) - len(stale)}件 / 再確認: {len(stale)}件"
        )
        layout.addWidget(self.status_label)
        self.preserve_context_check = QCheckBox(
            "同じJDL会社で、税設定・振替伝票入力行数を変更していないことを確認しました"
        )
        self.preserve_context_check.setEnabled(plan.confirmed_context_preservable)
        self.preserve_context_check.setToolTip(
            "確認した場合のみ、追加後の科目一覧へ税設定と入力行数の確認結果を引き継ぎます。"
        )
        layout.addWidget(self.preserve_context_check)
        preserve_note = QLabel(
            "チェックしない場合は、更新後に「JDL税設定を確認・変更」で税設定（6項目）をもう一度保存する必要があります。"
            "JDL側で変更のなかった科目・補助科目・税区分の承認は、どちらの場合も保持されます。"
            if plan.confirmed_context_preservable else
            "更新後の科目一覧に、これまでの科目・補助科目がすべては含まれていないため、税設定は引き継げません。"
            "更新後に「JDL税設定を確認・変更」で税設定（6項目）をもう一度保存してください。"
        )
        preserve_note.setWordWrap(True)
        layout.addWidget(preserve_note)
        actions = QHBoxLayout()
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.apply_button = QPushButton("更新を保存")
        self.apply_button.setObjectName("primaryButton")
        self.apply_button.clicked.connect(self._apply)
        actions.addStretch(1)
        actions.addWidget(cancel)
        actions.addWidget(self.apply_button)
        layout.addLayout(actions)
        self._update_action()

    def _update_action(self, *_args) -> None:
        self.apply_button.setEnabled(
            all(
                combo.currentData() is not None and checkbox.isChecked()
                for _, combo, checkbox in self.controls
            )
        )

    def _apply(self) -> None:
        selections = {
            source: str(combo.currentData())
            for source, combo, _ in self.controls
            if combo.currentData() is not None
        }
        confirmed = {
            source for source, _, checkbox in self.controls if checkbox.isChecked()
        }
        try:
            self.controller.apply_company_master_refresh(
                self.plan, selections, confirmed,
                preserve_confirmed_context=self.preserve_context_check.isChecked(),
            )
        except Exception as exc:
            log_local_exception("jdl_account_master_refresh_apply", exc)
            message = (
                "既存の科目対応が新しい科目一覧と一致しません。"
                "科目対応を確認してください。"
                if isinstance(exc, ValueError)
                else "科目一覧を保存できませんでした。保存先を確認してください。"
            )
            self.status_label.setText(message)
            QMessageBox.warning(self, "更新を保存できませんでした", message)
            return
        self.accept()


class CompanyMappingUpdateDialog(QDialog):
    # v2: the table-centred layout opens taller; older saved sizes are not reused.
    _GEOMETRY_KEY = "company_mapping_update_dialog/geometry_v2"

    def __init__(
        self, controller, review, parent=None, *, tax_review=None, tax_message: str = "",
        initial_tab: str | None = None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.review = review
        self.tax_review = tax_review
        self.controls: list[tuple[str, QComboBox, QCheckBox]] = []
        self.account_controls: dict[str, tuple[QComboBox, QCheckBox]] = {}
        self.subaccount_controls: list[tuple[object, QComboBox, QCheckBox]] = []
        self.subaccount_parent_cells: dict[str, QTableWidgetItem] = {}
        self.description_controls: dict[str, tuple[QLineEdit, QCheckBox]] = {}
        self._row_filters: list = []
        self._subaccount_rows: list[tuple[object, QComboBox, QCheckBox, QTableWidgetItem]] = []
        self.register_items: dict[str, tuple[object, QComboBox]] = {}
        self.register_button: QPushButton | None = None
        self.tax_completed = not bool(review.observed_tax_categories or review.tax_categories)
        if tax_review is not None:
            self.tax_completed = not bool(tax_review.items)
        self.is_yayoi = bool(getattr(review, "source_is_yayoi", False))
        self.information_fields = tuple(getattr(review, "information_fields", ()))
        self.voucher_row_limit = getattr(review, "voucher_row_limit", None)
        self.voucher_row_counts = tuple(getattr(review, "voucher_row_counts", ()))
        self.scoped_evidence_state = getattr(review, "scoped_evidence_state", "")
        if self.is_yayoi:
            # Yayoi has no trade-partner field. What needs a decision here is
            # 部門・生成元・付箋 etc. (descriptions are handled on their own tab).
            self.retention_completed = all(field.confirmed for field in self.information_fields)
        else:
            policy_getter = getattr(controller, "company_trade_partner_policy_state", None)
            policy_state = (
                policy_getter(review.company_setting_id)
                if policy_getter is not None and review.optional_field_blocker_count
                else None
            )
            self.retention_completed = bool(
                not review.optional_field_blocker_count
                or (policy_state is not None and policy_state.confirmed)
            )
        self.setWindowTitle("② 科目を合わせる（新しい科目を確認）")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        # Small enough for 1366x768 at 125% (about 1093x566 usable).
        self.setMinimumSize(760, 480)
        _restore_dialog_geometry(
            self, self._GEOMETRY_KEY, width_ratio=0.9, height_ratio=0.92
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        # One compact line of counts; the long explanations fold away so the
        # tables get the height.
        header = QFrame()
        header.setObjectName("reviewHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(12, 6, 12, 6)
        header_layout.setSpacing(4)
        self.status_strip = QLabel()
        self.status_strip.setObjectName("statusStrip")
        self.status_strip.setWordWrap(True)
        self.status_strip.setTextFormat(Qt.TextFormat.RichText)
        header_layout.addWidget(self.status_strip)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 0, 2)
        details_layout.setSpacing(6)
        note = QLabel(
            "保存済みの対応は再利用し、新規または再確認が必要な項目だけ表示しています。"
        )
        note.setObjectName("hintLine")
        note.setWordWrap(True)
        details_layout.addWidget(note)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("detailText")
        self.summary_label.setWordWrap(True)
        details_layout.addWidget(self.summary_label)
        # What a person actually has to decide, separated from what is shown.
        self.triage_label = QLabel()
        self.triage_label.setObjectName("detailText")
        self.triage_label.setWordWrap(True)
        details_layout.addWidget(self.triage_label)
        # Long notes scroll inside a capped area, so expanding them can never push the tabs
        # and the footer out of a small window.
        details_scroll = QScrollArea()
        details_scroll.setObjectName("detailsScroll")
        details_scroll.setWidgetResizable(True)
        details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        details_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        details_scroll.setMaximumHeight(self._DETAILS_MAX_HEIGHT)
        details_scroll.setWidget(details)
        self.details_section = CollapsibleSection("件数の内訳と数え方", details_scroll)
        header_layout.addWidget(self.details_section)
        layout.addWidget(header)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("muted")
        self.tabs = QTabWidget()
        self.tabs.setObjectName("reviewTabs")
        self.tabs.setDocumentMode(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.category_tabs: dict[str, int] = {}
        account_items = tuple(
            item for item in review.items if item.mapping_type == "ACCOUNT"
        )
        subaccount_items = tuple(
            item for item in review.items if item.mapping_type != "ACCOUNT"
        )
        self._add_tab("accounts", "科目", self._build_mapping_tab(account_items, "accounts"))
        self._add_tab(
            "subaccounts", "補助科目", self._build_mapping_tab(subaccount_items, "subaccounts")
        )
        self._add_tab("descriptions", "摘要・文字置換", self._description_tab())
        self._add_tab("tax", "税区分", self._tax_tab(tax_message))
        self._add_tab("other", "その他", self._scrollable_page(self._other_tab()))
        layout.addWidget(self.tabs, 1)
        footer = QFrame()
        footer.setObjectName("dialogFooter")
        # 進み具合は1行目、ボタンは2行目: 1366×768・150% では横に並べると保存ボタンの文字が切れていた。
        footer_rows = QVBoxLayout(footer)
        footer_rows.setContentsMargins(4, 6, 0, 0)
        footer_rows.setSpacing(4)
        self.progress_label.setWordWrap(True)
        footer_rows.addWidget(self.progress_label)
        actions = QHBoxLayout()
        footer_rows.addLayout(actions)
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton(save_label(0))
        self.save_button.setObjectName("primaryButton")
        self.save_button.clicked.connect(self._save)
        actions.addStretch(1)
        self.readiness_button = None
        if self.is_yayoi:
            # Kept as a dialog on purpose: it opens ON this dialog, so unsaved choices stay here (the page would
            # require closing this dialog first). It diagnoses the SAVED settings only and says so.
            self.readiness_button = QPushButton("詳しい点検（理由別）…")
            self.readiness_button.setToolTip(
                "保存済みの設定で、変換できない仕訳の理由と対応方法を確認します（設定や承認は変更しません）。"
                "この画面の未保存の変更は残り、診断には含まれません")
            self.readiness_button.clicked.connect(self._open_resolution_center)
            actions.addWidget(self.readiness_button)
        if self.register_items:
            self.register_button = QPushButton("JDLに登録する科目の手順書を作る…")
            self.register_button.setToolTip(
                "「JDLに新しく登録する」を選んだ科目について、JDLの「科目追加」の手順書を保存します。"
                "設定は保存しません。登録後に科目一覧（PDF）を読み直すと、その科目を対応先に選べます")
            self.register_button.clicked.connect(self._save_registration_guide)
            actions.addWidget(self.register_button)
        actions.addWidget(cancel)
        actions.addWidget(self.save_button)
        layout.addWidget(footer, 0)
        for source_value in self.account_controls:
            self._refresh_subaccounts(source_value)
        self._update_action()
        self._select_first_unresolved_tab()
        if initial_tab in self.category_tabs:          # a deep link from the 要確認 page: open that tab directly
            self.tabs.setCurrentIndex(self.category_tabs[initial_tab])
        self._initial_review_state = self._review_state()

    def _review_state(self) -> tuple:
        return (
            tuple((key, combo.currentData(), check.isChecked())
                  for key, combo, check in self.controls),
            tuple((key, field.text(), check.isChecked())
                  for key, (field, check) in self.description_controls.items()),
        )

    def done(self, result: int) -> None:
        if (
            result == QDialog.DialogCode.Rejected
            and self._review_state() != self._initial_review_state
        ):
            pending = sum(check.isChecked() for _, _, check in self.controls)
            pending += sum(check.isChecked() for _, check in self.description_controls.values())
            # 12/19 パイロット: ×で閉じて作業が消えた。閉じる前に「保存」を選べるようにする（既定は保存）。
            # ボタンは日本語訳（app.install_japanese_buttons）で「保存」「変更を破棄」「キャンセル」
            answer = QMessageBox.question(
                self,
                "未保存の確認があります",
                (f"確認した{pending}件をまだ保存していません。"
                 if pending else "未保存の選択変更があります。")
                + "保存してから閉じますか？",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if answer == QMessageBox.StandardButton.Save:
                self._save()             # 保存できたら閉じる（できなければ開いたまま）
                return
            if answer != QMessageBox.StandardButton.Discard:
                return
        app_settings().setValue(
            self._GEOMETRY_KEY, self.saveGeometry()
        )
        super().done(result)

    # Logical pixels (Qt scales for 125% / 150% displays).
    _DETAILS_MAX_HEIGHT = 200
    _TARGET_COLUMN_FLOOR = 220

    @staticmethod
    def _scrollable_page(page: QWidget) -> QScrollArea:
        """A tab page that scrolls instead of squeezing its labels when the tab area is short."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def _add_tab(self, key: str, label: str, widget: QWidget) -> None:
        self.category_tabs[key] = self.tabs.addTab(widget, label)

    def _build_mapping_tab(self, items, kind: str = "") -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 6, 0, 0)
        page_layout.setSpacing(6)
        if not items:
            empty = QLabel("このカテゴリで確認することはありません ✓")
            empty.setObjectName("muted")
            page_layout.addWidget(empty)
            page_layout.addStretch(1)
            return page
        same_name_count = 0
        if kind == "accounts":
            # 決めることが要る行を上に、名前が同じ行を下に（並べ替えるだけ。選択・確認・保存の扱いは変えない）
            items = sorted(items, key=has_same_name_candidate)
            same_name_count = sum(1 for item in items if has_same_name_candidate(item))
        filter_bar = QHBoxLayout()
        filter_bar.setSpacing(8)
        search = QLineEdit()
        search.setPlaceholderText("科目名・補助名で絞り込み")
        search.setClearButtonEnabled(True)
        unconfirmed_only = QCheckBox("未確認のみ")
        view = QComboBox()
        for label, value in (
            ("判断できる項目", "判断できる項目"),
            ("親科目の確認待ち", "親科目の確認待ち"),
            ("JDL側で登録が必要（判定済みのみ）", "JDL側で登録が必要"),
            ("すべて", "すべて"),
        ):
            view.addItem(label, value)
        view.setToolTip(
            "JDL側で補助の登録が必要かどうかは、親科目を確定した後に判定します。"
            "親科目の確認待ちの行は、まだ判定していません。"
        )
        view.setVisible(kind == "subaccounts")
        bulk_button = QPushButton(
            (f"候補のある科目をまとめて確認（名前が同じ {same_name_count}件・似ている）…" if same_name_count
             else "候補のある科目をまとめて確認（名前が同じ・似ている）…")
            if kind == "accounts" else "同じ名前の補助をまとめて確認…"
        )
        bulk_button.setObjectName("primaryButton")
        bulk_button.setVisible(kind in {"accounts", "subaccounts"})
        bulk_button.clicked.connect(lambda _checked=False, k=kind: self._open_bulk(k))
        parent_policy_button = QPushButton("親科目ごとに扱いを選ぶ…")
        parent_policy_button.setToolTip(
            "親科目単位で「補助を保持」または「親科目のみ」を選びます。"
            "選んだ親科目だけが対象で、保存はこの画面の保存ボタンで行います。"
        )
        parent_policy_button.setVisible(kind == "subaccounts")
        parent_policy_button.clicked.connect(lambda _checked=False: self._open_parent_policy())
        detail_toggle = remembered_toggle(
            "候補と根拠", "company_mapping_update_dialog/show_detail", _wide_screen()
        )
        detail_toggle.setToolTip("右側の「候補と根拠」の表示・非表示を切り替えます。")
        tick_all_button = QPushButton("表示中の行をまとめてチェック")
        tick_all_button.setToolTip(
            "今この表に出ている行のうち、対応先を選んである行に「確認」のチェックを付けます。"
            "対応先が空の行と、JDLに同じ名前の科目が複数ある行には付けません。保存はこの画面の保存ボタンです。"
        )
        tick_all_button.setVisible(kind in {"accounts", "subaccounts"})
        tick_none_button = QPushButton("チェックを全部外す")
        tick_none_button.setVisible(kind in {"accounts", "subaccounts"})
        tick_note = QLabel("")
        tick_note.setObjectName("detailText")
        tick_note.setVisible(False)          # 押したあとだけ出す（表の行数を減らさない）
        filter_bar.addWidget(bulk_button)
        filter_bar.addWidget(tick_all_button)
        filter_bar.addWidget(tick_none_button)
        filter_bar.addWidget(parent_policy_button)
        filter_bar.addWidget(view)
        filter_bar.addWidget(search, 1)
        filter_bar.addWidget(unconfirmed_only)
        filter_bar.addWidget(detail_toggle)
        page_layout.addLayout(filter_bar)
        if kind == "accounts":
            undecided = len(items) - same_name_count
            triage = QLabel(
                f"決めてください {undecided}件（上に並べています）　／　名前が同じ {same_name_count}件"
                + ("（1件ずつチェックしなくても、左上の青いボタン「候補のある科目をまとめて確認」で"
                   "一覧にして、中身を見ながらまとめて確認できます）" if same_name_count else "")
            )
            triage.setObjectName("triageLine")
            triage.setWordWrap(True)
            triage.setAccessibleName(f"決めてください {undecided}件、名前が同じ {same_name_count}件")
            page_layout.addWidget(triage)
        notes = QLabel(
            "候補は名前の一致・類似から機械的に表示しています（確定ではありません）。"
            "対応先を選んで「確認」列にチェックした行だけが保存されます。"
            "1行の確認は、同じ科目・補助を使うすべての仕訳と次回以降のファイルに使われます。"
            + (
                "\n\n「親科目のみで変換する」は、補助科目をJDLへ引き継がない"
                "ことを明示的に選ぶ操作です。入力元の補助科目情報はJDLへ"
                "引き継がれません。取引先別や税・社会保険料別の残高を"
                "JDLでも管理する場合は、次の順に進めてください。\n"
                "1. JDLで補助科目を追加\n"
                "2. このアプリへ戻る\n"
                "3. 「JDL科目一覧を更新」\n"
                "4. この確認画面を開き直す\n"
                "5. 新しい補助科目を対応先として選択"
                if any(item.parent_only_available for item in items) else ""
            )
        )
        notes.setObjectName("detailText")
        notes.setWordWrap(True)
        page_layout.addWidget(CollapsibleSection(
            "使い方と注意" + ("（親科目のみで変換する場合を含む）"
                          if any(item.parent_only_available for item in items) else ""),
            notes,
        ))
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        headers = ("確認", "入力元の親科目", "入力元の科目・補助", "JDLの親科目", "JDLでの対応先", "状態", "仕訳数")
        table = dense_table(QTableWidget(len(items), len(headers)))
        table.setHorizontalHeaderLabels(headers)
        table.horizontalHeaderItem(0).setToolTip("チェックした行だけが保存されます。")
        table.horizontalHeaderItem(6).setToolTip("この科目・補助を使う仕訳の数です。")
        header_view = table.horizontalHeader()
        header_view.setMinimumSectionSize(48)
        for column, mode in (
            (0, QHeaderView.ResizeMode.ResizeToContents),
            (1, QHeaderView.ResizeMode.Interactive),
            (2, QHeaderView.ResizeMode.Interactive),       # 元の科目名は短い: 対応先（候補と理由つき）に幅を回す
            (3, QHeaderView.ResizeMode.Interactive),
            (4, QHeaderView.ResizeMode.Stretch),
            (5, QHeaderView.ResizeMode.Interactive),      # 状態: 隠れた行も含めて幅を合わせる（ResizeToContents は隠れた行を見ない）
            (6, QHeaderView.ResizeMode.ResizeToContents),
        ):
            header_view.setSectionResizeMode(column, mode)
        table.setColumnWidth(1, 150)
        table.setColumnWidth(2, 200)
        table.setColumnWidth(3, 150)
        if kind != "subaccounts":
            # Accounts have no parent; hide the empty parent columns.
            table.setColumnHidden(1, True)
            table.setColumnHidden(3, True)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        row_controls: list[tuple[object, QCheckBox, QComboBox, QTableWidgetItem]] = []
        detail_stack = QStackedWidget()
        detail_stack.setObjectName("reviewDetailPane")
        detail_stack.setMinimumWidth(280)
        for row, item in enumerate(items):
            values = {
                1: item.parent_account or "-",
                2: item.source_value,
                3: item.confirmed_parent_target or (
                    "-" if item.mapping_type == "ACCOUNT" else "親科目の確認後に表示"
                ),
            }
            for column, value in values.items():
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                table.setItem(row, column, cell)
                if column == 3 and item.mapping_type != "ACCOUNT":
                    self.subaccount_parent_cells[item.key] = cell
            table.setItem(row, 6, count_item(item.affected_journal_count))
            target = WheelSafeComboBox()
            target.addItem("未選択", None)
            ranked = tuple(
                candidate for candidate in getattr(item, "candidates", ())
                if candidate.name in item.available_targets and candidate.name != item.exact_candidate
            )
            if ranked:
                # Suggestions only: never pre-selected; the Human picks and confirms.
                target.addItem("候補（名前の一致・類似。確定ではありません）", None)
                for candidate in ranked:
                    warning = f"・注意: {candidate.warning}" if candidate.warning else ""
                    target.addItem(f"{candidate.name}（{candidate.label}{warning}）", candidate.name)
                target.addItem("すべてのJDL科目", None)
            if item.mapping_type == "ACCOUNT" and item.exact_candidate:
                target.addItem("おすすめ", None)
                target.addItem(
                    f"{item.exact_candidate}（{item.recommended_reason}）",
                    item.exact_candidate,
                )
                target.addItem("その他のJDL科目", None)
            for value in item.available_targets:
                if item.mapping_type == "ACCOUNT" and value == item.exact_candidate:
                    continue
                if any(candidate.name == value for candidate in ranked):
                    continue
                target.addItem(target_label(value), value)
                target.setItemData(
                    target.count() - 1, target_label(value), Qt.ItemDataRole.ToolTipRole
                )
            if item.mapping_type == "SUBACCOUNT" and item.parent_only_available:
                target.addItem("親科目のみで変換する", PARENT_ONLY_SELECTION)
            if item.mapping_type == "ACCOUNT" and kind == "accounts":
                # まとめる（上の科目を選ぶ）か、JDL に登録するかを同じ表で選ぶ
                target.addItem(REGISTER_LABEL, REGISTER_SELECTION)
                target.setItemData(
                    target.count() - 1,
                    "JDLの「科目追加」で登録する手順書に載せます。登録して科目一覧を読み直すと、その科目を選べます",
                    Qt.ItemDataRole.ToolTipRole,
                )
                self.register_items[item.source_value] = (item, target)
            if (
                target.count() == 1
                and item.blocker_reason
            ):
                target.addItem(item.blocker_reason, None)
            if item.exact_candidate in item.available_targets:
                target.setCurrentIndex(target.findData(item.exact_candidate))
            elif item.exact_candidate == PARENT_ONLY_SELECTION:
                target.setCurrentIndex(target.findData(PARENT_ONLY_SELECTION))
            # 切れても全文が読めるように（「会議費（表示名が一致し…」）
            target.setToolTip(target.currentText())
            target.currentTextChanged.connect(target.setToolTip)
            confirmed = QCheckBox()
            _set_confirmation_text(confirmed, target.currentData())
            confirmed.setEnabled(target.currentData() is not None)
            confirmed.setChecked(
                item.already_confirmed and target.currentData() is not None
            )
            if item.mapping_type == "ACCOUNT":
                target.setProperty("source_name", item.source_value)
                target.setProperty("duplicate_name", bool(getattr(item, "duplicate_name_in_jdl", False)))
            status_cell = QTableWidgetItem("未確認")
            status_cell.setToolTip("対応先を選択し、内容を確認してください。")
            table.setCellWidget(row, 0, checkbox_cell(confirmed))
            table.setCellWidget(row, 4, target)
            table.setItem(row, 5, status_cell)
            target.currentIndexChanged.connect(
                lambda _index, combo=target, checkbox=confirmed,
                review_item=item, status=status_cell:
                self._mapping_target_changed(combo, checkbox, review_item, status)
            )
            confirmed.stateChanged.connect(
                lambda _state, combo=target, checkbox=confirmed, status=status_cell:
                self._mapping_confirmation_changed(combo, checkbox, status)
            )
            self.controls.append((item.key, target, confirmed))
            row_controls.append((item, confirmed, target, status_cell))
            if kind == "subaccounts":
                self._subaccount_rows.append((item, target, confirmed, status_cell))
            if item.mapping_type == "ACCOUNT":
                self.account_controls[item.source_value] = (target, confirmed)
                target.currentIndexChanged.connect(
                    lambda _index, source=item.source_value: self._refresh_subaccounts(
                        source
                    )
                )
                confirmed.stateChanged.connect(
                    lambda _state, source=item.source_value: self._refresh_subaccounts(
                        source
                    )
                )
            else:
                self.subaccount_controls.append((item, target, confirmed))
            self._update_mapping_status(target, confirmed, status_cell)
        # 名前の列は中身に合わせて狭め（上限は従来幅）、対応先の列には最低幅を残す。狭い画面では横にスクロールする。
        for column, cap in ((1, 150), (2, 200), (3, 150)):
            table.setColumnWidth(column, max(
                table.horizontalHeader().sectionSizeHint(column),
                min(column_content_width(table, column), cap),
            ))
        stretch_with_floor(table, 4, self._TARGET_COLUMN_FLOOR)
        # Detail pages are built when a row is first selected: building
        # hundreds up front makes a large review slow to open.
        detail_pages: dict[int, QWidget] = {}

        def show_detail(row: int) -> None:
            if not 0 <= row < len(row_controls):
                return
            if row not in detail_pages:
                review_item, checkbox, _combo, _status = row_controls[row]
                detail_pages[row] = self._mapping_detail_page(review_item, checkbox)
                detail_stack.addWidget(detail_pages[row])
            detail_stack.setCurrentWidget(detail_pages[row])

        table.currentCellChanged.connect(
            lambda current_row, _current_column, _previous_row, _previous_column:
            show_detail(current_row)
        )

        def apply_filter(*_args) -> None:
            text = search.text().strip()
            wanted = view.currentData() if kind == "subaccounts" else "すべて"
            for row_index, (review_item, checkbox, combo, status) in enumerate(row_controls):
                matches = not text or any(
                    text in (value or "")
                    for value in (review_item.source_value, review_item.parent_account)
                )
                category = _subaccount_category(review_item, combo, checkbox) if kind == "subaccounts" else ""
                if kind == "subaccounts" and not checkbox.isChecked() and category in {
                    "親科目の確認待ち", "JDL側で登録が必要"
                }:
                    status.setText(_SUBACCOUNT_STATUS_TEXT[category])
                    status.setToolTip(_SUBACCOUNT_STATUS_HELP[category])
                    grow_column_to_fit(status)
                in_view = wanted == "すべて" or category in {wanted, "確認済み"}
                hide = not matches or not in_view or (unconfirmed_only.isChecked() and checkbox.isChecked())
                table.setRowHidden(row_index, hide)

        search.textChanged.connect(apply_filter)
        unconfirmed_only.toggled.connect(apply_filter)
        view.currentIndexChanged.connect(apply_filter)
        self._row_filters.append(apply_filter)

        def tick_visible(_checked=False) -> None:
            """表示中で、名前が一致した行か人が選んだ行だけにまとめてチェックを付ける（再確認・親科目のみ・同名は除く）."""
            ticked = skipped = 0
            for row_index, (review_item, checkbox, combo, _status) in enumerate(row_controls):
                if table.isRowHidden(row_index) or checkbox.isChecked() or not checkbox.isEnabled():
                    continue
                chosen = combo.currentData()
                if getattr(review_item, "duplicate_name_in_jdl", False) or chosen == REGISTER_SELECTION:
                    skipped += 1
                    continue
                if chosen == getattr(review_item, "exact_candidate", None):
                    # アプリが初めから入れた候補のまま: 名前が一致した行だけ。
                    # 前回の対応先（再確認）と親科目だけは、1つずつ確認してもらう。
                    if getattr(review_item, "recommendation_kind", "") not in ("NAME", "FORMAL_NAME"):
                        skipped += 1
                        continue
                checkbox.setChecked(True)
                ticked += 1
            tick_note.setVisible(True)
            tick_note.setText(
                f"{ticked}件にチェックを付けました。" + (f"（{skipped}件は1つずつ確認してください）" if skipped else "")
                + "中身を見てから保存してください。"
            )

        def untick_visible(_checked=False) -> None:
            for row_index, (_item, checkbox, _combo, _status) in enumerate(row_controls):
                if not table.isRowHidden(row_index) and checkbox.isChecked() and checkbox.isEnabled():
                    checkbox.setChecked(False)
            tick_note.setVisible(True)
            tick_note.setText("チェックを外しました。")

        tick_all_button.clicked.connect(tick_visible)
        tick_none_button.clicked.connect(untick_visible)
        page_layout.addWidget(tick_note)
        if items:
            table.selectRow(0)
            show_detail(0)
        splitter.addWidget(table)
        splitter.addWidget(detail_stack)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes((900, 340))
        detail_stack.setVisible(detail_toggle.isChecked())
        detail_toggle.toggled.connect(detail_stack.setVisible)
        page_layout.addWidget(splitter, 1)
        return page

    def _mapping_detail_page(self, item, confirmation: QCheckBox) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        page = QFrame()
        page.setObjectName("card")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 10, 14, 10)
        heading = QLabel("この設定の確認内容")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        if item.mapping_type == "ACCOUNT":
            details = (
                ("推奨", "JDLで使用する科目を選択"),
                ("理由", "入力元の科目を、今回のJDL会社で使用する科目へ対応させます。"),
                ("影響する仕訳", f"{item.affected_journal_count}件（ここで1回確認すれば、すべての仕訳と次回以降のCSVに使われます）"),
            )
        else:
            details = (
                ("推奨", f"{item.recommendation_code}: {item.recommendation_label}"),
                ("理由", (
                    "入力元では補助科目がありませんが、JDLではこの科目に"
                    "補助が設定されているため、補助なしでは取り込めません。"
                    "JDLでまとめ先となる補助科目を選択してください。"
                    if item.blank_rejection_evidence_id else
                    "入力元では補助科目がありません。このJDL親科目で補助空欄を"
                    "取り込めるか未確認です。現時点では、取引をまとめる"
                    "既存のJDL補助を選ぶ場合のみ確認できます。"
                    if item.mapping_type == "DEFAULT_SUBACCOUNT"
                    else item.recommendation_detail
                )),
                ("影響する仕訳", f"{item.affected_journal_count}件"),
                ("JDLの既存補助", "、".join(item.available_targets) or "既存候補なし"),
                ("親科目のみの場合", item.parent_only_loss),
                *(
                    (("実機確認の記録", item.blank_rejection_evidence_id),)
                    if item.blank_rejection_evidence_id else ()
                ),
            )
        candidates = tuple(getattr(item, "candidates", ()))
        if candidates:
            details = (*details, (
                "候補と根拠",
                "\n".join(
                    f"・{candidate.code} {candidate.name}：{candidate.label}（{candidate.basis}）"
                    + (f"\n　注意：{candidate.warning}" if candidate.warning else "")
                    for candidate in candidates
                )
                + "\n候補は名前の一致・類似から機械的に作ったもので、会計上の正しさは保証しません。",
            ))
        for label, value in details:
            title = QLabel(label)
            title.setObjectName("muted")
            body = QLabel(value)
            body.setWordWrap(True)
            body.setToolTip(value)
            layout.addWidget(title)
            layout.addWidget(body)
        if item.mapping_type != "ACCOUNT":
            if (
                item.mapping_type == "SUBACCOUNT"
                and any(
                    candidate.prefix_collision
                    for parent_target, _targets in item.subaccount_targets_by_parent
                    for candidate in item.ranked_subaccount_targets_for(parent_target)
                )
            ):
                collision = QLabel(
                    "入力元の複数の補助が同じ先頭10文字になります。JDL側で識別できる"
                    "別の補助名を設定し、対応先を個別に確認してください。"
                )
                collision.setObjectName("warningCard")
                collision.setWordWrap(True)
                layout.addWidget(collision)
            limit = QLabel(
                "JDL IBEX 出納帳35.5の補助名称は全角10文字相当（CP932で20バイト以内）です。"
                "候補は選択後に確認が必要です。"
            )
            limit.setObjectName("muted")
            limit.setWordWrap(True)
            layout.addWidget(limit)
            steps = QLabel(
                "JDL側に補助を作る場合\n"
                "1. JDLで補助科目を追加\n"
                "2. アプリへ戻る\n"
                "3. JDL科目一覧を更新\n"
                "4. この画面を開き直す\n"
                "5. 新しい補助科目を選択"
            )
            steps.setObjectName("warningCard")
            steps.setWordWrap(True)
            layout.addWidget(steps)
        hint = QLabel("確認は左の表の「確認」列で行います。チェックした行だけが保存されます。")
        hint.setObjectName("hintLine")
        hint.setWordWrap(True)
        layout.addStretch(1)
        layout.addWidget(hint)
        scroll.setWidget(page)
        return scroll

    @staticmethod
    def _update_mapping_status(combo, checkbox, status_cell) -> None:
        if combo.currentData() is None:
            text = DUPLICATE_UNDECIDED_STATUS if combo.property("duplicate_name") else UNDECIDED_STATUS
        elif combo.currentData() == REGISTER_SELECTION:
            text = "JDLに登録が必要（手順書へ）"
        elif combo.currentData() == PARENT_ONLY_SELECTION:
            # Explicit: the subaccount information is not carried into JDL.
            text = "親科目のみ（補助を引き継がない）・" + ("確認済み" if checkbox.isChecked() else "要確認")
        elif checkbox.isChecked():
            text = "確認済み"
        elif target_label(combo.currentData()) != combo.currentData():
            text = MANUFACTURING_STATUS
        elif _same_account_name(combo.property("source_name"), combo.currentData()):
            text = SAME_NAME_STATUS
        else:
            text = "要確認"
        status_cell.setText(text)
        status_cell.setToolTip(text)
        # 決めることが残る行だけ黄（要確認の色）。色は補助で、意味は文字で伝える
        status_cell.setForeground(QBrush(QColor(COLORS["confirm"])) if text in (UNDECIDED_STATUS, DUPLICATE_UNDECIDED_STATUS) else QBrush())
        grow_column_to_fit(status_cell)

    def _mapping_confirmation_changed(self, combo, checkbox, status_cell) -> None:
        self._update_mapping_status(combo, checkbox, status_cell)
        self._update_action()

    def _mapping_target_changed(self, combo, checkbox, item, status_cell=None) -> None:
        checkbox.setChecked(False)
        # 「JDLに登録する」は保存しない（登録して科目一覧を読み直してから選ぶ）
        checkbox.setEnabled(combo.currentData() not in (None, REGISTER_SELECTION))
        _set_confirmation_text(checkbox, combo.currentData())
        if status_cell is not None:
            self._update_mapping_status(combo, checkbox, status_cell)
        self._update_action()

    @staticmethod
    def _mapping_guidance(item) -> str:
        if item.mapping_type == "ACCOUNT":
            return "JDLで使用する科目を選び、内容を確認してください。"
        if item.available_targets:
            return "確認済みのJDL親科目の直下から補助科目を選んでください。"
        if item.parent_only_available:
            return "親科目のみでよいか確認するか、JDL側へ補助科目を追加してください。"
        return item.blocker_reason or "先に親科目の対応を確認してください。"

    def _description_tab(self) -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 6, 0, 0)
        page_layout.setSpacing(6)
        self.description_bulk_candidates: dict[str, str] = {}
        if not self.review.descriptions:
            empty = QLabel("摘要・文字置換の確認はありません。")
            empty.setObjectName("muted")
            page_layout.addWidget(empty)
            page_layout.addStretch(1)
            return page
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        rules_button = QPushButton("共通ルールでまとめて処理…")
        rules_button.setObjectName("primaryButton")
        rules_button.setToolTip("ルールの承認と全件プレビューの後で、当てはまる摘要の入力欄に反映します。")
        rules_button.clicked.connect(self._open_description_rules)
        bulk = QPushButton("安全な候補をまとめて確認")
        bulk.setToolTip(
            "意味が変わらない候補（改行→空白・確認済み文字置換）だけを確認済みにします。"
            "先頭32文字で切った候補は対象外です。1件ずつ確認してください。"
        )
        bulk.clicked.connect(self._confirm_safe_description_candidates)
        search = QLineEdit()
        search.setPlaceholderText("摘要で絞り込み")
        search.setClearButtonEnabled(True)
        unconfirmed_only = QCheckBox("未確認のみ")
        detail_toggle = remembered_toggle(
            "摘要の詳細", "company_mapping_update_dialog/show_description_detail", True
        )
        detail_toggle.setToolTip("右側に、選んだ摘要の全文と変換結果を表示します。")
        toolbar.addWidget(rules_button)
        toolbar.addWidget(bulk)
        toolbar.addWidget(search, 1)
        toolbar.addWidget(unconfirmed_only)
        toolbar.addWidget(detail_toggle)
        page_layout.addLayout(toolbar)
        intro = QLabel(
            f"元の摘要ごとに1回確認すると、同じ摘要を使うすべての仕訳に適用します"
            f"（{len(self.review.descriptions)}種類 / "
            f"{sum(item.affected_journal_count for item in self.review.descriptions)}仕訳）。"
            "候補は自動保存されません。"
        )
        intro.setObjectName("hintLine")
        intro.setWordWrap(True)
        page_layout.addWidget(intro)
        ordered = sorted(
            self.review.descriptions,
            key=lambda item: (-item.affected_journal_count, item.key),
        )
        headers = ("確認", "仕訳数", "元の摘要", "置き換え後（JDLに出力）", "文字数・状態")
        table = dense_table(QTableWidget(len(ordered), len(headers)))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header_view = table.horizontalHeader()
        for column, mode in (
            (0, QHeaderView.ResizeMode.ResizeToContents),
            (1, QHeaderView.ResizeMode.ResizeToContents),
            (2, QHeaderView.ResizeMode.Stretch),
            (3, QHeaderView.ResizeMode.Stretch),
            (4, QHeaderView.ResizeMode.ResizeToContents),
        ):
            header_view.setSectionResizeMode(column, mode)
        rows: list[tuple[object, QLineEdit, QCheckBox, object]] = []
        for row, item in enumerate(ordered):
            replacement = QLineEdit()
            replacement.setPlaceholderText("置き換え後の摘要（全角32文字・半角64文字（CP932で64バイト）以内、改行なし）")
            recommended = recommended_description_replacement(
                item.current_description
            )
            candidate = description_replacement_candidate(item.current_description)
            if recommended is not None:
                replacement.setText(recommended)
                replacement.setToolTip("実機確認済みの推奨候補です。保存には確認が必要です。")
            elif candidate is not None:
                replacement.setText(candidate.value)
                replacement.setToolTip(candidate.label)
            if candidate is not None and candidate.bulk_confirmable:
                self.description_bulk_candidates[item.key] = candidate.value
            replacement.setCursorPosition(0)  # show the start of long text
            confirmation = QCheckBox()
            confirmation.setToolTip("この置き換え内容を確認しました")
            state = QTableWidgetItem()
            shown = item.current_description.replace("\r\n", "⏎").replace("\n", "⏎")
            table.setCellWidget(row, 0, checkbox_cell(confirmation))
            table.setItem(row, 1, count_item(item.affected_journal_count))
            table.setItem(row, 2, text_item(shown))
            table.setCellWidget(row, 3, replacement)
            table.setItem(row, 4, state)

            def refresh(_text="", field=replacement, check=confirmation, cell=state):
                value = field.text()
                valid = replacement_is_valid(value) and not unsafe_description_positions(value)
                cell.setText(f"{len(value)}文字" if valid else "要修正")
                cell.setToolTip(
                    f"JDLに出力される摘要: {value}（{len(value)}文字）"
                    if valid else "全角32文字・半角64文字（CP932で64バイト）以内・改行なし・JDLで保持できる文字で入力してください"
                )
                check.setEnabled(valid)

            refresh()
            replacement.textChanged.connect(
                lambda text, check=confirmation, update=refresh, index=row: (
                    check.setChecked(False),
                    update(),
                    self._update_action(),
                    show_detail(index) if table.currentRow() == index else None,
                )
            )
            confirmation.stateChanged.connect(self._update_action)
            self.description_controls[item.key] = (replacement, confirmation)
            rows.append((item, replacement, confirmation, candidate))

        detail_scroll = QScrollArea()
        detail_scroll.setObjectName("reviewDetailPane")
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        detail_scroll.setMinimumWidth(280)
        detail = QFrame()
        detail.setObjectName("card")
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(14, 10, 14, 10)
        detail_heading = QLabel()
        detail_heading.setObjectName("sectionTitle")
        detail_heading.setWordWrap(True)
        detail_affected = QLabel()
        detail_affected.setObjectName("muted")
        detail_original_title = QLabel("元の摘要（全文）")
        detail_original_title.setObjectName("muted")
        detail_original = QLabel()
        detail_original.setWordWrap(True)
        detail_original.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_observed = QLabel()
        detail_observed.setObjectName("warningCard")
        detail_observed.setWordWrap(True)
        detail_guidance = QLabel(
            "JDLで文字が変わることを実機で確認しています。意味を保つ"
            "置き換え内容を確認してください。変換を保留する場合は未確認のまま閉じます。"
        )
        detail_guidance.setObjectName("muted")
        detail_guidance.setWordWrap(True)
        detail_candidate = QLabel()
        detail_candidate.setWordWrap(True)
        detail_output = QLabel()
        detail_output.setObjectName("detailText")
        detail_output.setWordWrap(True)
        for widget in (
            detail_heading, detail_affected, detail_original_title, detail_original,
            detail_observed, detail_guidance, detail_candidate, detail_output,
        ):
            detail_layout.addWidget(widget)
        detail_layout.addStretch(1)
        detail_scroll.setWidget(detail)

        def show_detail(row: int) -> None:
            if not 0 <= row < len(rows):
                return
            item, field, _check, candidate = rows[row]
            issues = description_issues(item.current_description)
            detail_heading.setText(" / ".join(issues) or "JDLでは正しく保存できない文字があります")
            detail_affected.setText(f"この摘要を使う仕訳: {item.affected_journal_count}件")
            detail_original.setText(item.current_description)
            unsafe = bool(item.unsafe_positions)
            if unsafe:
                detail_observed.setText(
                    f"このままJDLへ変換すると: {observed_jdl_description(item.current_description)}"
                )
            detail_observed.setVisible(unsafe)
            detail_guidance.setVisible(unsafe)
            detail_candidate.setText(f"候補: {candidate.label}" if candidate is not None else "")
            detail_candidate.setObjectName(
                "muted" if candidate is None or candidate.bulk_confirmable else "warningCard"
            )
            detail_candidate.style().unpolish(detail_candidate)
            detail_candidate.style().polish(detail_candidate)
            detail_candidate.setVisible(candidate is not None)
            value = field.text()
            valid = replacement_is_valid(value) and not unsafe_description_positions(value)
            detail_output.setText(
                f"JDLに出力される摘要: {value}（{len(value)}文字）"
                if valid else "全角32文字・半角64文字（CP932で64バイト）以内・改行なし・JDLで保持できる文字で入力してください"
            )

        table.currentCellChanged.connect(
            lambda current_row, _c, _pr, _pc: show_detail(current_row)
        )

        def apply_filter(*_args) -> None:
            text = search.text().strip()
            for row_index, (item, field, check, _candidate) in enumerate(rows):
                matches = not text or text in item.current_description or text in field.text()
                table.setRowHidden(
                    row_index, not matches or (unconfirmed_only.isChecked() and check.isChecked())
                )

        search.textChanged.connect(apply_filter)
        unconfirmed_only.toggled.connect(apply_filter)
        self._row_filters.append(apply_filter)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(table)
        splitter.addWidget(detail_scroll)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes((900, 340))
        detail_scroll.setVisible(detail_toggle.isChecked())
        detail_toggle.toggled.connect(detail_scroll.setVisible)
        page_layout.addWidget(splitter, 1)
        if rows:
            table.selectRow(0)
            show_detail(0)
        return page

    def _confirm_safe_description_candidates(self) -> None:
        """Check only untouched candidates that cannot drop meaning."""
        for key, value in self.description_bulk_candidates.items():
            field, check = self.description_controls[key]
            if field.text() == value and check.isEnabled():
                check.setChecked(True)
        self._update_action()

    def _tax_tab(self, tax_message: str) -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(0, 6, 0, 0)
        page_layout.setSpacing(6)
        tax_items = (
            self.tax_review.items
            if self.tax_review is not None
            else tuple(self.review.tax_categories)
        )
        if tax_items:
            guidance = QLabel(
                "入力元の税区分ごとに、JDLでの扱いを初回だけ確認します。"
                "既に有効な確認結果は再表示されません。科目対応を保存した後、"
                "税区分の確認画面へ進みます。"
            )
            guidance.setObjectName("hintLine")
            guidance.setWordWrap(True)
            page_layout.addWidget(guidance)
            table = dense_table(QTableWidget(len(tax_items), 3))
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setHorizontalHeaderLabels(("入力元の税区分", "JDL候補", "確認が必要な理由"))
            table.horizontalHeader().setSectionResizeMode(
                0, QHeaderView.ResizeMode.Stretch
            )
            table.horizontalHeader().setSectionResizeMode(
                1, QHeaderView.ResizeMode.Stretch
            )
            table.horizontalHeader().setSectionResizeMode(
                2, QHeaderView.ResizeMode.Stretch
            )
            table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            for row, review_item in enumerate(tax_items):
                source_value = (
                    review_item
                    if isinstance(review_item, str)
                    else review_item.source_value
                )
                target_display = (
                    "次の画面で表示します"
                    if isinstance(review_item, str)
                    else ("まだ対応していません" if review_item.target_display == "未確定"
                          else review_item.target_display)
                )
                reason = (
                    "この会社では初回確認または再確認が必要です"
                    if isinstance(review_item, str)
                    else review_item.reason
                )
                for column, value in enumerate(
                    (source_value, target_display, reason)
                ):
                    cell = QTableWidgetItem(value)
                    cell.setToolTip(value)
                    table.setItem(row, column, cell)
            page_layout.addWidget(table, 1)
            self.tax_review_button = QPushButton(
                f"{len(tax_items)}件の税区分を確認する"
            )
            self.tax_review_button.setObjectName("primaryButton")
            self.tax_review_button.clicked.connect(self._open_tax_review)
        else:
            page_layout.addWidget(QLabel("税区分の追加確認はありません。"))
            self.tax_review_button = None
        tax_status = QLabel(
            tax_message or "税区分はCSV読込時に必要なものだけ確認します。"
        )
        tax_status.setObjectName("warningCard" if tax_message else "muted")
        tax_status.setWordWrap(True)
        bottom = QHBoxLayout()
        bottom.addWidget(tax_status, 1)
        if self.tax_review_button is not None:
            bottom.addWidget(self.tax_review_button, 0, Qt.AlignmentFlag.AlignTop)
        page_layout.addLayout(bottom)
        if not tax_items:
            page_layout.addStretch(1)
        return page

    def _open_tax_review(self) -> None:
        state = self.controller.ensure_selected_tax_requirements(self.review)
        if state.developer_error is not None:
            QMessageBox.warning(
                self, "税区分を確認できませんでした", state.user_message
            )
            return
        self.tax_review = self.controller.company_tax_mapping_review(
            self.review.company_setting_id,
            affected_counts=dict(self.review.tax_category_counts),
            observed_source_values=self.review.observed_tax_categories or self.review.tax_categories,
        )
        dialog = TaxMappingConfirmationDialog(
            self.controller,
            self.review.company_setting_id,
            self,
            review=self.tax_review,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        remaining = self.controller.company_tax_mapping_review(
            self.review.company_setting_id,
            affected_counts=dict(self.review.tax_category_counts),
            observed_source_values=self.review.observed_tax_categories or self.review.tax_categories,
        )
        self.tax_review = remaining
        self.tax_completed = not remaining.items
        self._update_action()

    def _other_tab(self) -> QWidget:
        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(4, 8, 4, 8)
        title = QLabel("変換できる状態までに残っている確認")
        title.setObjectName("sectionTitle")
        page_layout.addWidget(title)
        unsupported = QLabel(
            "未対応の仕訳構成: "
            f"{'完了' if self.review.unsupported_shape_count == 0 else f'{self.review.unsupported_shape_count}仕訳'}\n"
            + (
                "推測変換せず、対応する実機確認または実装が必要です。"
                if self.review.unsupported_shape_count else ""
            )
        )
        unsupported.setObjectName(
            "warningCard" if self.review.unsupported_shape_count else "muted"
        )
        unsupported.setWordWrap(True)
        page_layout.addWidget(unsupported)
        self.retention_status_label = QLabel()
        self.retention_status_label.setWordWrap(True)
        page_layout.addWidget(self.retention_status_label)
        if self.is_yayoi:
            if self.information_fields:
                self.policy_button = QPushButton("JDLに保持されない情報の扱いを確認…")
                self.policy_button.setObjectName("primaryButton")
                self.policy_button.clicked.connect(self._open_yayoi_information_policy)
                page_layout.addWidget(self.policy_button, 0, Qt.AlignmentFlag.AlignLeft)
            else:
                self.policy_button = None
        elif self.review.optional_field_blocker_count:
            self.policy_button = QPushButton("取引先情報の扱いを確認")
            self.policy_button.clicked.connect(self._open_trade_partner_policy)
            page_layout.addWidget(self.policy_button)
        else:
            self.policy_button = None
        self.voucher_status_label = QLabel()
        self.voucher_status_label.setWordWrap(True)
        self.voucher_button = None
        if self.is_yayoi and self.voucher_row_counts:
            page_layout.addWidget(self.voucher_status_label)
            self.voucher_button = QPushButton("振替伝票入力行数を入力…")
            self.voucher_button.clicked.connect(self._open_voucher_row_limit)
            page_layout.addWidget(self.voucher_button, 0, Qt.AlignmentFlag.AlignLeft)
            compare_button = QPushButton("16行・64行を比較…")
            compare_button.clicked.connect(self._compare_voucher_limits)
            page_layout.addWidget(compare_button, 0, Qt.AlignmentFlag.AlignLeft)
        note = QLabel(
            "ここに表示する件数は影響する仕訳数です。上部タブの件数は"
            "人が確認する設定項目数なので、同じ数になるとは限りません。"
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        page_layout.addWidget(note)
        page_layout.addStretch(1)
        self._refresh_retention_status()
        self._refresh_voucher_status()
        return page

    def _refresh_voucher_status(self) -> None:
        """振替伝票入力行数 and whether the registered JDL Evidence applies (never mixed with Human tasks)."""
        if not self.is_yayoi or not self.voucher_row_counts:
            return
        from .voucher_row_limit import journals_over_limit

        longest = max(rows for rows, _ in self.voucher_row_counts)
        limit = self.voucher_row_limit
        lines = ["振替伝票入力行数（JDLの会社設定）"]
        if limit is None:
            lines.append(f"・未確認（この会社の仕訳は最長{longest}行）。JDLの会社設定を見て入力してください。")
        else:
            over = journals_over_limit(self.voucher_row_counts, limit)
            lines.append(f"・{limit}行以内（確認済み）")
            lines.append(
                f"・{limit}行を超える仕訳: {over}仕訳。JDLは行数が多すぎる伝票をCSVでも取り込めません。"
                "分割するか、JDLで手入力してください（アプリは自動で分割しません。この仕訳は変換されません）。"
                if over else f"・{limit}行を超える仕訳はありません。"
            )
        state = self.scoped_evidence_state
        applies = {
            "IN_SCOPE": "実機で確認済みの会社設定（端数処理 売上=切上げ・仕入=四捨五入、振替伝票入力行数16行）に一致します。"
                        "登録済みの実機確認の記録を使えます。",
            "VOUCHER_ROW_LIMIT_UNCONFIRMED": "登録済みの実機確認の記録は、振替伝票入力行数を入力すると使えます"
                        "（端数処理は確認済みの設定と一致）。",
            "VOUCHER_ROW_LIMIT_SETTING_UNVERIFIED": f"振替伝票入力行数{limit}行はJDL実機でまだ確認していない設定です。"
                        "実機確認が済むまで、この会社の仕訳は変換されません（16行で確認した実機確認の記録をそのまま使いません）。",
            "OUT_OF_SCOPE": "この会社の設定は、実機で確認した範囲（端数処理 売上=切上げ・仕入=四捨五入、"
                        "振替伝票入力行数16行）と異なります。新しい実機確認の記録は使えません。",
        }.get(state)
        if applies:
            lines.append("実機確認の記録（2026-11-05）: " + applies)
        self.voucher_status_label.setText("\n".join(lines))
        needs_human = (limit is None and state == "VOUCHER_ROW_LIMIT_UNCONFIRMED") or state == "VOUCHER_ROW_LIMIT_SETTING_UNVERIFIED"
        has_over = limit is not None and journals_over_limit(self.voucher_row_counts, limit) > 0
        self.voucher_status_label.setObjectName("warningCard" if needs_human or has_over else "muted")
        self.voucher_status_label.style().unpolish(self.voucher_status_label)
        self.voucher_status_label.style().polish(self.voucher_status_label)
        if self.voucher_button is not None:
            self.voucher_button.setText(
                "振替伝票入力行数を入力…" if limit is None else "振替伝票入力行数を確認・変更…"
            )

    def _open_resolution_center(self) -> None:
        from .resolution_center import ResolutionCenterDialog

        callbacks = {
            "ACCOUNTS_TAB": "accounts", "SUBACCOUNTS_TAB": "subaccounts", "DESCRIPTION_TAB": "descriptions",
            "TAX_REVIEW": self._open_tax_review, "ROW_LIMIT": self._open_voucher_row_limit,
            "COMPARE": self._compare_voucher_limits,
        }
        if self.is_yayoi and self.information_fields:
            callbacks["INFORMATION_POLICY"] = self._open_yayoi_information_policy
        dialog = ResolutionCenterDialog(
            self.controller, self.review.company_setting_id, self.review.source_path, callbacks, self,
            unsaved_changes=self._review_state() != self._initial_review_state)
        dialog.exec()
        if dialog.goto and dialog.goto in self.category_tabs:
            self.tabs.setCurrentIndex(self.category_tabs[dialog.goto])

    def _compare_voucher_limits(self) -> None:
        from .voucher_limit_comparison import VoucherLimitComparisonDialog

        try:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                report = self.controller.compare_company_voucher_limits(
                    self.review.company_setting_id, self.review.source_path)
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as exc:
            log_local_exception("voucher_limit_comparison", exc)
            QMessageBox.critical(self, "比較できませんでした", "入力ファイルと会社設定を確認してください。")
            return
        VoucherLimitComparisonDialog(report, self).exec()

    def _open_voucher_row_limit(self) -> None:
        from .voucher_row_limit import VoucherRowLimitDialog

        dialog = VoucherRowLimitDialog(
            self.controller, self.review.company_setting_id, self.voucher_row_counts,
            self.voucher_row_limit, self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.saved is None:
            return
        self.voucher_row_limit = dialog.saved
        from accounting_converter.adapters.output.jdl.scoped_evidence import verified_row_limits

        same_settings = {"VOUCHER_ROW_LIMIT_UNCONFIRMED", "IN_SCOPE", "VOUCHER_ROW_LIMIT_SETTING_UNVERIFIED"}
        self.scoped_evidence_state = (
            self.scoped_evidence_state if self.scoped_evidence_state not in same_settings
            else "IN_SCOPE" if dialog.saved in verified_row_limits()
            else "VOUCHER_ROW_LIMIT_SETTING_UNVERIFIED"
        )
        self._refresh_voucher_status()
        QMessageBox.information(
            self,
            "振替伝票入力行数を保存しました",
            "会社設定に保存しました（JDLの設定は変更していません）。この画面の確認項目を保存後、"
            "CSVを再確認すると最新状態が反映されます。",
        )
        self._update_action()

    def _refresh_retention_status(self) -> None:
        if self.is_yayoi:
            self._refresh_yayoi_information_status()
            return
        if self.review.optional_field_blocker_count == 0:
            text = "保持方法の確認が必要な仕訳: 完了"
            pending = False
        elif self.retention_completed:
            text = (
                "保持方法の確認が必要な仕訳: 完了\n"
                f"確認した会社方針を{self.review.optional_field_blocker_count}仕訳へ適用します。"
            )
            pending = False
        else:
            text = (
                "保持方法の確認が必要な仕訳: "
                f"{self.review.optional_field_blocker_count}仕訳\n"
                "取引先などの保持方法を会社設定で確認してください。"
            )
            pending = True
        self.retention_status_label.setText(text)
        self.retention_status_label.setObjectName(
            "warningCard" if pending else "muted"
        )
        self.retention_status_label.style().unpolish(self.retention_status_label)
        self.retention_status_label.style().polish(self.retention_status_label)
        if self.policy_button is not None and self.retention_completed:
            self.policy_button.setText("取引先情報の扱いは確認済みです")
            self.policy_button.setEnabled(False)

    def _refresh_yayoi_information_status(self) -> None:
        pending = [field for field in self.information_fields if not field.confirmed]
        description_journals = dict(self.review.optional_field_counts).get("description_character", 0)
        lines = ["JDLに保持されない情報（JDLへは出さず、変換の控えに残す）"]
        if not self.information_fields:
            lines.append("該当する項目はありません。")
        for field in self.information_fields:
            lines.append(
                f"・{field.field}: {field.journals}仕訳 — "
                + (f"確認済み（意味: {field.meaning}）" if field.confirmed else "未確認")
            )
        if description_journals:
            lines.append(
                f"摘要の文字（{description_journals}仕訳）は「摘要」タブで確認します。"
            )
        self.retention_status_label.setText("\n".join(lines))
        self.retention_status_label.setObjectName("warningCard" if pending else "muted")
        self.retention_status_label.style().unpolish(self.retention_status_label)
        self.retention_status_label.style().polish(self.retention_status_label)
        if self.policy_button is not None:
            self.policy_button.setEnabled(bool(pending))
            if not pending:
                self.policy_button.setText("JDLに保持されない情報の扱いは確認済みです")

    def _open_yayoi_information_policy(self) -> None:
        from .information_policy import YayoiInformationPolicyDialog

        dialog = YayoiInformationPolicyDialog(
            self.controller, self.review.company_setting_id, self.information_fields, self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.information_fields = tuple(
            replace(field, meaning=dialog.saved[field.field]) if field.field in dialog.saved else field
            for field in self.information_fields
        )
        self.retention_completed = all(field.confirmed for field in self.information_fields)
        self._refresh_retention_status()
        QMessageBox.information(
            self,
            "扱いを保存しました",
            "JDLに保持されない情報の扱いを保存しました。この画面の確認項目を保存後、"
            "CSVを再確認すると最新状態が反映されます。",
        )
        self._update_action()

    def _open_trade_partner_policy(self) -> None:
        dialog = TradePartnerPolicyDialog(
            self.controller, self.review.company_setting_id, self
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.retention_completed = True
            self._refresh_retention_status()
            QMessageBox.information(
                self,
                "保持方法を保存しました",
                "取引先情報の扱いを保存しました。この画面の確認項目を保存後、"
                "CSVを再確認すると最新状態が反映されます。",
            )
            self._update_action()

    def _refresh_subaccounts(self, source_account: str) -> None:
        account_control = self.account_controls.get(source_account)
        if account_control is None:
            return
        account_combo, account_confirmed = account_control
        parent_target = account_combo.currentData()
        parent_is_confirmed = bool(
            parent_target is not None and account_confirmed.isChecked()
        )
        for item, combo, checkbox in self.subaccount_controls:
            if item.parent_account != source_account:
                continue
            parent_cell = self.subaccount_parent_cells.get(item.key)
            if parent_cell is not None:
                parent_label = (
                    "親科目をJDLに登録してから選んでください"
                    if parent_target == REGISTER_SELECTION
                    else str(parent_target)
                    if parent_target is not None
                    else "親科目を先に確認してください"
                )
                parent_cell.setText(parent_label)
                parent_cell.setToolTip(parent_label)
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("未選択", None)
            if parent_is_confirmed:
                targets = item.subaccount_targets_for(str(parent_target))
                for candidate in item.ranked_subaccount_targets_for(
                    str(parent_target)
                ):
                    label = (
                        f"{candidate.target_name}（{candidate.reason}）"
                        if candidate.priority < 4
                        else candidate.target_name
                    )
                    combo.addItem(label, candidate.target_name)
                    combo.setItemData(
                        combo.count() - 1,
                        candidate.target_name + "。同じ親科目のJDL補助です。人が確認した後だけ保存します。"
                        + (
                            " 先頭10文字が複数の入力元の補助で重複しています。"
                            if candidate.prefix_collision else ""
                        ),
                        Qt.ItemDataRole.ToolTipRole,
                    )
                if (
                    item.mapping_type == "SUBACCOUNT"
                    and item.allows_parent_only_for(str(parent_target))
                ):
                    combo.addItem(
                        "親科目のみで変換する", PARENT_ONLY_SELECTION
                    )
                elif not targets and item.mapping_type == "DEFAULT_SUBACCOUNT":
                    # 行き先の科目に補助が無ければ、補助を選ぶ必要はない（保存すると、この行は消える）
                    combo.addItem(NO_SUBACCOUNT_NEEDED, None)
                elif not targets:
                    combo.addItem(
                        "候補を生成できません。科目一覧を再確認してください。",
                        None,
                    )
            restore_saved_selection = (
                parent_is_confirmed
                and str(parent_target) == item.confirmed_parent_target
            )
            if restore_saved_selection and item.exact_candidate in targets:
                combo.setCurrentIndex(combo.findData(item.exact_candidate))
            elif (
                restore_saved_selection
                and item.exact_candidate == PARENT_ONLY_SELECTION
            ):
                combo.setCurrentIndex(combo.findData(PARENT_ONLY_SELECTION))
            else:
                combo.setCurrentIndex(0)
            combo.blockSignals(False)
            checkbox.setChecked(
                bool(
                    restore_saved_selection
                    and item.already_confirmed
                    and combo.currentData() is not None
                )
            )
            checkbox.setEnabled(combo.currentData() is not None)
            _set_confirmation_text(checkbox, combo.currentData())
        self._update_action()

    def registration_requests(self) -> list:
        """「JDLに新しく登録する」を選んだ科目（親科目は一番上の候補。候補がなければ空欄で、手順書で選んでもらう）."""
        from accounting_converter.application.jdl_account_registration import AccountRequest

        requests = []
        for source_value, (item, combo) in self.register_items.items():
            if combo.currentData() != REGISTER_SELECTION:
                continue
            candidates = tuple(getattr(item, "candidates", ()))
            parent = candidates[0] if candidates else None
            requests.append(AccountRequest(
                parent.code if parent else "", parent.name if parent else "", source_value))
        return requests

    def registration_guide_text(self) -> str:
        from accounting_converter.application.jdl_account_registration import render_entry_guide

        return render_entry_guide(self.registration_requests(), [], parent_is_suggestion=True)

    def ask_guide_path(self) -> Path | None:
        """手順書の保存先（テストは置き換える）."""
        from .file_dialogs import choose_new_file

        path, existing = choose_new_file(self, "JDLに登録する科目の手順書を保存", "テキスト (*.txt)", suffix=".txt")
        if path is not None and existing:
            QMessageBox.warning(self, "保存できません", "同じ名前のファイルがあります。別の名前を選んでください。")
            return None
        return path

    def _save_registration_guide(self) -> None:
        if not self.registration_requests():
            return
        path = self.ask_guide_path()
        if path is None:
            return
        try:
            with path.open("x", encoding="utf-8-sig", newline="") as handle:  # 既存のファイルは上書きしない
                handle.write(self.registration_guide_text())
        except OSError as error:
            QMessageBox.warning(self, "保存できません", f"手順書を保存できませんでした: {error}")
            return
        self.progress_label.setText(f"手順書を保存しました: {path.name}（{len(self.registration_requests())}科目）")

    def _update_action(self, *_args) -> None:
        if self.register_button is not None:
            self.register_button.setEnabled(bool(self.registration_requests()))
        queue = build_company_review_work_queue(
            self.review,
            self.tax_review,
            trade_partner_confirmed=self.retention_completed,
        )
        confirmed = sum(
            combo.currentData() is not None and check.isChecked()
            for _, combo, check in self.controls
        )
        confirmed += sum(
            check.isChecked()
            and replacement_is_valid(field.text())
            and not unsafe_description_positions(field.text())
            for field, check in self.description_controls.values()
        )
        self.progress_label.setText(
            f"確認済み（保存待ち）{confirmed}件 ／ この画面の確認行 全"
            f"{len(self.controls) + len(self.description_controls)}件"
        )
        self.progress_label.setToolTip(
            "確認行＝科目・補助・摘要の行数です（1行＝1つの対応設定）。"
            "税区分は別の確認画面で数えます。"
        )
        category_counts = {
            "accounts": (
                sum(
                    key.startswith(("ACCOUNT|", "ACCOUNT:"))
                    for key, _, _ in self.controls
                ),
                sum(
                    key.startswith(("ACCOUNT|", "ACCOUNT:"))
                    and combo.currentData() is not None
                    and check.isChecked()
                    for key, combo, check in self.controls
                ),
            ),
            "subaccounts": (
                sum(
                    not key.startswith(("ACCOUNT|", "ACCOUNT:"))
                    for key, _, _ in self.controls
                ),
                sum(
                    not key.startswith(("ACCOUNT|", "ACCOUNT:"))
                    and combo.currentData() is not None
                    and check.isChecked()
                    for key, combo, check in self.controls
                ),
            ),
            "descriptions": (
                len(self.description_controls),
                sum(
                    check.isChecked()
                    and replacement_is_valid(field.text())
                    and not unsafe_description_positions(field.text())
                    for field, check in self.description_controls.values()
                ),
            ),
        }
        labels = {
            "accounts": "科目",
            "subaccounts": "補助",
            "descriptions": "摘要",
        }
        for key, (total, done) in category_counts.items():
            remaining = total - done
            self.tabs.setTabText(
                self.category_tabs[key],
                _tab_label(labels[key], total, remaining),
            )
            self.tabs.setTabToolTip(
                self.category_tabs[key],
                f"未確認 {remaining}件（確認済み{done} / 全{total}件）",
            )
            self.tabs.setTabEnabled(self.category_tabs[key], total > 0)
        tax_count = queue.tax_observed
        tax_pending = len(self.tax_review.items) if self.tax_review is not None else tax_count
        tax_done = max(0, tax_count - tax_pending)
        tax_human_pending = queue.tax_human_settings if self.tax_review is not None else tax_pending
        tax_system_pending = queue.tax_system_settings
        tax_parts = []
        if tax_human_pending:
            tax_parts.append(f"残り{tax_human_pending}")
        if tax_system_pending:
            tax_parts.append(f"作れない{tax_system_pending}")
        self.tabs.setTabText(
            self.category_tabs["tax"],
            "税区分 " + ("・".join(tax_parts) if tax_parts else "✓完了" if tax_count else "なし"),
        )
        self.tabs.setTabToolTip(
            self.category_tabs["tax"],
            f"人が確認できる残り {tax_human_pending}種類 ／ JDLへの書き方をまだ確かめていない {tax_system_pending}種類（このアプリでは作れません）"
            f"（確認済み{tax_done} / 全{tax_count}種類）",
        )
        self.tabs.setTabEnabled(self.category_tabs["tax"], tax_count > 0)
        if self.tax_review_button is not None:
            self.tax_review_button.setEnabled(
                bool(self.tax_review and self.tax_review.confirmable_items)
            )
            if self.tax_review and self.tax_review.confirmable_items:
                self.tax_review_button.setText(
                    f"税区分を確認する（{len(self.tax_review.confirmable_items)}種類）")
            elif tax_system_pending:
                # P3: 押せないのに押せそうな文にしない。残っているのは「このアプリでは作れない」税区分だけ
                self.tax_review_button.setText("残りはこのアプリでは作れない税区分です（JDLに手で入力）")
            elif self.tax_completed:
                self.tax_review_button.setText("税区分の確認は完了しました")
        voucher_limit_pending = int(
            self.is_yayoi and self.voucher_row_limit is None
            and self.scoped_evidence_state == "VOUCHER_ROW_LIMIT_UNCONFIRMED"
        )
        retention_pending = (
            sum(not field.confirmed for field in self.information_fields) + voucher_limit_pending
            if self.is_yayoi else queue.trade_partner_policy_settings
        )
        other_status = (
            "要確認" if retention_pending else
            "未対応あり" if (
                self.review.unsupported_shape_count
                or queue.other_optional_field_occurrences
            ) else "完了"
        )
        self.tabs.setTabText(
            self.category_tabs["other"],
            f"その他 {'✓' if other_status == '完了' else ''}{other_status}",
        )
        # Always clickable: a greyed-out 「その他 ✓完了」 looked like a tab that ignores clicks (pilot walk).
        # The page itself says that nothing is left to check.
        self.tabs.setTabEnabled(self.category_tabs["other"], True)
        pending_accounts = category_counts["accounts"][0] - category_counts["accounts"][1]
        pending_subaccounts = (
            category_counts["subaccounts"][0]
            - category_counts["subaccounts"][1]
        )
        pending_descriptions = (
            category_counts["descriptions"][0]
            - category_counts["descriptions"][1]
        )
        self.summary_label.setText(
            "人が確認できる残り設定\n"
            f"科目: {pending_accounts}設定 / "
            f"補助科目: {pending_subaccounts}設定 / "
            f"税区分: {tax_human_pending}設定 / "
            f"摘要: {pending_descriptions}設定 / "
            + (f"JDLに保持されない情報・振替伝票入力行数: {retention_pending}項目\n" if self.is_yayoi
               else f"取引先情報: {retention_pending}設定\n")
            + "実機確認・実装対応待ち\n"
            f"仕訳の形が未検証: {self.review.unsupported_shape_count}仕訳 / "
            f"税区分: {queue.tax_evidence_settings}種類 / "
            f"JDLに入らない情報（付箋など・摘要は除く）: {self._information_outside_jdl_journals()}仕訳"
            + (
                f" / 振替伝票入力行数を超える仕訳: "
                f"{sum(j for r, j in self.voucher_row_counts if r > self.voucher_row_limit)}仕訳"
                "（JDLに1伝票として取り込めません。分割または手入力が必要）"
                if self.is_yayoi and self.voucher_row_limit is not None
                and any(r > self.voucher_row_limit for r, _ in self.voucher_row_counts) else ""
            )
        )
        for apply_filter in self._row_filters:
            apply_filter()
        self._refresh_triage()
        self.summary_label.setToolTip(
            "残りは人が次に確認する設定数です。確認済み・全設定数も併記しています。"
        )
        self.save_button.setText(save_label(confirmed))
        self.save_button.setEnabled(confirmed > 0)
        # Kept visible (disabled) so the footer never jumps.
        self.save_button.setToolTip(
            "確認済みにした行だけを保存します。保存時に元ファイルと現在のJDL科目一覧をもう一度照合します。"
            if confirmed else "保存する行がまだありません。表の「確認」列にチェックした行だけが保存されます。"
        )

    def _information_outside_jdl_journals(self) -> int:
        return sum(
            count for field, count in self.review.optional_field_counts
            if field not in {"description", "description_character", "trade_partner"}
        )

    def _refresh_triage(self) -> None:
        """Counts by what is needed next; candidates are never counted as READY."""
        accounts = [(item, combo, check) for item, (combo, check) in (
            (next(i for i in self.review.items if i.mapping_type == "ACCOUNT" and i.source_value == source), control)
            for source, control in self.account_controls.items()
        ) if not check.isChecked()]
        account_bulk = sum(1 for item, _c, _k in accounts if item.exact_candidate)
        account_individual = len(accounts) - account_bulk
        categories = Counter(
            _subaccount_category(item, combo, check) for item, combo, check, _status in self._subaccount_rows
        )
        sub_same = sum(
            1 for item, combo, check, _status in self._subaccount_rows
            if not check.isChecked() and item.source_value in _combo_targets(combo)
        )
        waiting_parent = categories.get("親科目の確認待ち", 0)
        registration = categories.get("JDL側で登録が必要", 0)
        registration_parents = len({
            item.parent_account for item, combo, check, _s in self._subaccount_rows
            if not check.isChecked() and _subaccount_category(item, combo, check) == "JDL側で登録が必要"
        })
        sub_individual = max(categories.get("判断できる項目", 0) - sub_same, 0)
        descriptions_open = sum(1 for _field, check in self.description_controls.values() if not check.isChecked())
        if self.tax_review is not None:
            tax_human = 0 if self.tax_completed else len(self.tax_review.confirmable_items)
            tax_evidence = len(self.tax_review.blocked_items)
            tax_total = len(self.tax_review.items)
        else:
            # Not reviewed yet: every observed category still needs a person.
            tax_total = len(self.review.observed_tax_categories or self.review.tax_categories)
            tax_human = 0 if self.tax_completed else tax_total
            tax_evidence = 0
        rows_total = len(self.controls) + len(self.description_controls)
        rows_open = sum(not check.isChecked() for _k, _c, check in self.controls) + descriptions_open
        units = (
            (1 if account_bulk else 0) + account_individual
            + (1 if sub_same else 0) + sub_individual
            + registration_parents
            + (1 if descriptions_open else 0) + tax_human
        )
        information = self._information_outside_jdl_journals()
        not_by_people = []
        if tax_evidence:
            not_by_people.append(f"税区分 {tax_evidence}種類")
        if self.review.unsupported_shape_count:
            not_by_people.append(f"まだ確かめていない形 {self.review.unsupported_shape_count:,}仕訳")
        if information:
            not_by_people.append(f"JDLに入らない情報 {information:,}仕訳")
        later = f"＋親科目確定後に再計算（補助{waiting_parent}件）" if waiting_parent else ""
        self.status_strip.setText(
            f"<b>人が判断する回数（目安） {units}回</b>{later}"
            f"　｜　未確認の行 {rows_open:,} / {rows_total:,}"
            + (f"　｜　税区分 人が確認{tax_human}" + (f"・作れない{tax_evidence}" if tax_evidence else "")
               if tax_total else "")
            + (f"　｜　人の確認では解消しない: {'、'.join(not_by_people)}" if not_by_people else "")
        )
        self.status_strip.setToolTip(
            "「人が判断する回数」は、まとめて確認できる行を1回と数えた目安です。"
            "「未確認の行」は科目・補助・摘要の行数（1行＝1つの対応設定）です。詳しくは「件数の内訳と数え方」を開いてください。"
        )
        registration_text = (
            f"判定済み {registration}件（親科目{registration_parents}件分）"
            + (f"／未判定 {waiting_parent}件（親科目の確定後に判定）" if waiting_parent else "")
        )
        self.triage_label.setText(
            f"人が判断する回数（目安） {units}回：まとめて確認できる行は1回、JDL登録は親科目ごとに1回と数えています。"
            + (f"親科目の確認待ちの補助{waiting_parent}件は含みません（親科目を確定すると候補が出て、再計算します）。"
               if waiting_parent else "")
            + f"\n未確認の行 {rows_open:,}件 / 全{rows_total:,}件：科目・補助・摘要の行数です。"
            "1行の確認は、同じ科目・補助・摘要を使うすべての仕訳に使われます。"
            + (f"\n税区分 {tax_total}種類：別の確認画面で確認します（行数には含みません）。" if tax_total else "")
            + f"\n・一括確認できる候補: 科目 {account_bulk}件・補助 {sub_same}件（それぞれ1回の確認）"
            f"\n・個別の会計判断: 科目 {account_individual}件・補助 {sub_individual}件・税区分 {tax_human}件"
            f"\n・親科目の確認待ち: 補助 {waiting_parent}件（JDL側で登録が必要かどうかも、親科目の確定後に判定します）"
            f"\n・JDL側で登録が必要: 補助 {registration_text}"
            f"\n・摘要: 未確認 {descriptions_open}件（共通ルールでまとめて処理できます）"
            f"\n・人の確認では解消しないもの: 実機確認が足りない税区分 {tax_evidence}種類 ／ "
            f"仕訳の形が未検証（実機確認または実装待ち） {self.review.unsupported_shape_count:,}仕訳 ／ "
            f"JDLに入らない情報 {information:,}仕訳"
        )

    def _open_bulk(self, kind: str) -> None:
        if kind == "accounts":
            pairs = []
            for source, (combo, check) in self.account_controls.items():
                if check.isChecked():
                    continue
                item = next(i for i in self.review.items if i.mapping_type == "ACCOUNT" and i.source_value == source)
                row = account_bulk_row(len(pairs), item)
                if row is not None and combo.findData(row.target) >= 0:
                    pairs.append((row, combo, check))
            title = "科目の候補をまとめて確認"
            note = duplicate_name_note(i for i in self.review.items if i.mapping_type == "ACCOUNT")
        else:
            pairs = []
            for item, combo, check, _status in self._subaccount_rows:
                if check.isChecked():
                    continue
                options = [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())
                           if combo.itemData(i) not in {None, PARENT_ONLY_SELECTION}]
                row = subaccount_bulk_row(len(pairs), item, options)
                if row is not None:
                    pairs.append((row, combo, check))
            title = "補助科目の候補をまとめて確認（親科目を確定した補助だけ）"
            note = ""
        if not pairs:
            QMessageBox.information(self, title, "\n\n".join(filter(None, ("まとめて確認できる候補はありません。", note))))
            return
        dialog = BulkCandidateDialog(title, [row for row, _c, _k in pairs], self, note=note)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = {row.index for row in dialog.selected()}
        for row, combo, check in pairs:
            if row.index in chosen:
                combo.setCurrentIndex(combo.findData(row.target))
                check.setChecked(True)
        self._update_action()

    def _open_parent_policy(self) -> None:
        from accounting_converter.application import parent_subaccount_policy as policy

        from .parent_policy_dialog import PARENT_ONLY, ParentPolicyDialog

        controls = {item.key: (combo, check) for item, combo, check, _status in self._subaccount_rows}

        def free(item) -> bool:
            return item.key in controls and not controls[item.key][1].isChecked()

        rows = policy.policy_rows(
            policy.parent_groups(self.review),
            lambda item: free(item) and controls[item.key][0].findData(PARENT_ONLY_SELECTION) >= 0,
            lambda item: free(item) and controls[item.key][0].findData(item.source_value) >= 0,
        )
        if not rows:
            QMessageBox.information(self, "親科目ごとに扱いを選ぶ", "親科目単位で選べる補助科目はありません。")
            return
        dialog = ParentPolicyDialog(rows, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        choices = dialog.choices()
        for row in rows:
            choice = choices.get(row.group.source_parent)
            if choice is None:
                continue
            for member in row.group.unconfirmed:
                if member.item.mapping_type != "SUBACCOUNT" or not free(member.item):
                    continue
                if choice == PARENT_ONLY:
                    value = PARENT_ONLY_SELECTION
                elif member.klass == policy.PRESERVE_READY:
                    value = member.item.source_value
                else:
                    continue
                combo, check = controls[member.item.key]
                index = combo.findData(value)
                if index < 0:
                    continue
                combo.setCurrentIndex(index)
                check.setChecked(True)
        self._update_action()

    def _open_description_rules(self) -> None:
        descriptions = [
            (item.key, item.current_description) for item in self.review.descriptions
            if item.key in self.description_controls and not self.description_controls[item.key][1].isChecked()
        ]
        if not descriptions:
            return
        dialog = DescriptionRulesDialog(descriptions, description_rules(text for _key, text in descriptions), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        for key, replacement in dialog.result.items():
            field, check = self.description_controls[key]
            field.setText(replacement)
            if check.isEnabled():
                check.setChecked(True)
        self._update_action()

    def _select_first_unresolved_tab(self) -> None:
        candidates = (
            ("accounts", any(key.startswith(("ACCOUNT|", "ACCOUNT:")) for key, _, _ in self.controls)),
            ("subaccounts", any(not key.startswith(("ACCOUNT|", "ACCOUNT:")) for key, _, _ in self.controls)),
            ("descriptions", bool(self.description_controls)),
            ("tax", bool(self.review.observed_tax_categories or self.review.tax_categories) and not self.tax_completed),
            (
                "other",
                bool(
                    self.review.optional_field_blocker_count
                    or self.review.unsupported_shape_count
                ),
            ),
        )
        for key, unresolved in candidates:
            if unresolved:
                self.tabs.setCurrentIndex(self.category_tabs[key])
                return

    def _save(self) -> None:
        confirmed = {
            key
            for key, combo, check in self.controls
            if combo.currentData() not in (None, REGISTER_SELECTION) and check.isChecked()
        }
        selections = {
            key: str(combo.currentData())
            for key, combo, _check in self.controls
            if key in confirmed
        }
        description_confirmed = {
            key
            for key, (field, check) in self.description_controls.items()
            if check.isChecked()
            and replacement_is_valid(field.text())
            and not unsafe_description_positions(field.text())
        }
        description_replacements = {
            key: field.text()
            for key, (field, _check) in self.description_controls.items()
            if key in description_confirmed
        }
        try:
            saved_count = self.controller.apply_company_mapping_updates(
                self.review,
                selections,
                confirmed,
                description_replacements,
                description_confirmed,
            )
        except Exception as exc:
            log_local_exception("company_mapping_update_apply", exc)
            QMessageBox.warning(
                self,
                "確認結果を保存できませんでした",
                "会社設定を保存できませんでした。設定を開き直して再試行してください。",
            )
            return
        remaining = len(self.controls) + len(self.description_controls) - saved_count
        QMessageBox.information(
            self,
            "確認結果を保存しました",
            f"{saved_count}件を保存しました。未確認{remaining}件が残っています。",
        )
        self.accept()


class CompanyAddDialog(QDialog):
    """Small, explicit four-step flow using the shared Qt light theme."""

    def __init__(self, controller: AccountingConverterController, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.context_path: Path | None = None
        self.yayoi_sample_path: Path | None = None
        self.profile_ids: list[str] = []
        self.initial_company_ids = {
            item.company_setting_id for item in controller.state.companies
        }
        self.setWindowTitle("会社を追加")
        self.setMinimumSize(640, 430)

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 26)
        root.setSpacing(18)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._name_page())
        self.pages.addWidget(self._source_page())
        self.pages.addWidget(self._settings_page())
        self.pages.addWidget(self._confirmation_page())
        root.addWidget(self.pages, 1)

        self.error_label = QLabel("")
        self.error_label.setObjectName("muted")
        self.error_label.setWordWrap(True)
        root.addWidget(self.error_label)

        actions = QHBoxLayout()
        self.back_button = QPushButton("戻る")
        self.back_button.clicked.connect(self._back)
        cancel_button = QPushButton("キャンセル")
        cancel_button.clicked.connect(self.reject)
        self.next_button = QPushButton("次へ")
        self.next_button.setObjectName("primaryButton")
        self.next_button.clicked.connect(self._next)
        actions.addWidget(self.back_button)
        actions.addStretch(1)
        actions.addWidget(cancel_button)
        actions.addWidget(self.next_button)
        root.addLayout(actions)
        self._update_actions()

    def _page(self, title_text: str, description: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        title = QLabel(title_text)
        title.setObjectName("sectionTitle")
        explanation = QLabel(description)
        explanation.setObjectName("muted")
        explanation.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(explanation)
        return page, layout

    def _name_page(self) -> QWidget:
        page, layout = self._page(
            "顧問先の名前を入れる",
            "顧問先の名前を入力してください。\nこの名前はこのアプリの中で顧問先を見分けるためだけに使います（JDL には送りません）。",
        )
        layout.addWidget(QLabel(CLIENT_NAME_LABEL))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例: サンプル株式会社")
        layout.addWidget(self.name_edit)
        layout.addStretch(1)
        return page

    def _source_page(self) -> QWidget:
        page, layout = self._page(
            "入力元を選択",
            "この会社で使用している会計ソフトを選択してください。",
        )
        layout.addWidget(QLabel("入力元"))
        self.source_combo = QComboBox()
        # freee・弥生会計 Next は JDL の科目一覧と税の設定だけを登録する（変換はファイルの形式で見分ける）
        self.source_combo.addItems(("Money Forward", "弥生", "JDL", "freee", "弥生会計 Next"))
        layout.addWidget(self.source_combo)
        # 弥生: one sample CSV decides which export the company uses
        # (仕訳日記帳 汎用形式 / インポート形式). It is only read, never changed.
        self.yayoi_sample_button = QPushButton("弥生の仕訳データを選ぶ（CSV / TXT・形式の判定に使います）")
        self.yayoi_sample_button.clicked.connect(self._choose_yayoi_sample)
        self.yayoi_sample_label = QLabel("未選択")
        self.yayoi_sample_label.setObjectName("muted")
        layout.addWidget(self.yayoi_sample_button)
        layout.addWidget(self.yayoi_sample_label)
        self.source_combo.currentTextChanged.connect(self._source_changed)
        layout.addWidget(QLabel("変換先"))
        self.target_combo = QComboBox()
        self.target_combo.addItem("JDL")
        layout.addWidget(self.target_combo)
        layout.addStretch(1)
        self._source_changed(self.source_combo.currentText())
        return page

    def _source_changed(self, source: str) -> None:
        is_yayoi = source == "弥生"
        self.yayoi_sample_button.setVisible(is_yayoi)
        self.yayoi_sample_label.setVisible(is_yayoi)

    def _choose_yayoi_sample(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "弥生の仕訳データを選択（CSV / TXT）", "", "仕訳データ (*.csv *.txt)"
        )
        if filename:
            self.yayoi_sample_path = Path(filename)
            self.yayoi_sample_label.setText(Path(filename).name)

    def _settings_page(self) -> QWidget:
        page, layout = self._page(
            "JDL科目一覧を設定",
            "この会社のJDLから印刷した科目一覧PDFを読み込んでください。",
        )
        self.profile_label = QLabel("対応設定")
        layout.addWidget(self.profile_label)
        self.profile_combo = QComboBox()
        layout.addWidget(self.profile_combo)
        self.no_profile_message = QLabel(
            "この入力元の対応設定がまだありません。\n"
            "Money Forwardの仕訳CSVから対応設定を作成します。\n"
            "JDL設定を読み込み、必要な科目対応を確認して新しい対応設定を作成できます。"
        )
        self.no_profile_message.setObjectName("muted")
        self.no_profile_message.setWordWrap(True)
        self.no_profile_message.hide()
        layout.addWidget(self.no_profile_message)
        self.create_profile_button = QPushButton("対応設定を作成")
        self.create_profile_button.clicked.connect(self._create_moneyforward_profile)
        self.create_profile_button.hide()
        layout.addWidget(self.create_profile_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(QLabel("JDLの科目設定"))
        context_row = QHBoxLayout()
        self.context_label = QLabel("ファイルはまだ選択されていません")
        self.context_label.setObjectName("muted")
        self.context_button = QPushButton(PDF_BUTTON_LABEL)
        self.context_button.clicked.connect(self._choose_context)
        context_row.addWidget(self.context_label, 1)
        context_row.addWidget(self.context_button)
        layout.addLayout(context_row)
        how_to = QLabel(PDF_HOW_TO)
        how_to.setObjectName("muted")
        how_to.setWordWrap(True)
        layout.addWidget(how_to)
        layout.addStretch(1)
        return page

    def _confirmation_page(self) -> QWidget:
        page, layout = self._page(
            "会社設定を確認",
            "内容を確認して保存してください。",
        )
        self.confirmation_label = QLabel()
        self.confirmation_label.setWordWrap(True)
        layout.addWidget(self.confirmation_label)
        layout.addStretch(1)
        return page

    def _choose_context(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "JDLの科目一覧PDFを選択", "", "PDF files (*.pdf)"
        )
        if filename:
            try:
                self.context_path = self.controller.import_jdl_account_pdf(
                    Path(filename)
                )
            except Exception as exc:
                log_local_exception("jdl_account_pdf_import", exc)
                self.context_path = None
                self.context_label.setText("読み込めませんでした")
                self.error_label.setText(
                    "JDLの科目一覧PDFを確認してください。"
                )
                return
            # 下見（12/18）: どの PDF を読んだかが出なかった。ファイル名を出す
            self.context_label.setText(f"科目一覧を読み込みました（{Path(filename).name}）")
            self.context_file_name = Path(filename).name
            self.error_label.setText(
                "科目対応を保存できます。JDL設定の確認が完了するまで変換はできません。"
            )

    def _back(self) -> None:
        if self.pages.currentIndex() > 0:
            self.pages.setCurrentIndex(self.pages.currentIndex() - 1)
            self.error_label.clear()
            self._update_actions()

    def _next(self) -> None:
        index = self.pages.currentIndex()
        self.error_label.clear()
        if index == 0 and not self.name_edit.text().strip():
            self.error_label.setText("顧問先の名前を入力してください。")
            return
        if index == 1:
            if self.source_combo.currentText() == "弥生" and self.yayoi_sample_path is None:
                self.error_label.setText("形式の判定に使う弥生のCSVを選んでください。")
                return
            if self.source_combo.currentText() in {"Money Forward", "JDL", "弥生", "freee", "弥生会計 Next"}:
                self.profile_ids = []
                self.profile_combo.clear()
                self.profile_combo.hide()
                self.profile_label.hide()
                self.no_profile_message.hide()
                self.create_profile_button.hide()
                self.pages.setCurrentIndex(index + 1)
                self._update_actions()
                return
            candidates = list(self.controller.profiles_for_source(self.source_combo.currentText()))
            if not candidates:
                if self.source_combo.currentText() != "Money Forward":
                    self.error_label.setText("選択した入力元で利用できる対応設定がありません。")
                    return
                self.profile_ids = []
                self.profile_combo.clear()
                self.profile_combo.hide()
                self.profile_label.hide()
                self.no_profile_message.show()
                self.create_profile_button.show()
            else:
                self.profile_combo.show()
                self.profile_label.show()
                self.no_profile_message.hide()
                self.profile_ids = [item.profile_id for item in candidates]
                self.profile_combo.clear()
                self.profile_combo.addItems([item.profile_name for item in candidates])
                self.create_profile_button.setVisible(
                    self.source_combo.currentText() == "Money Forward"
                )
                self.create_profile_button.setText("新しい対応設定を作成")
        if index == 2:
            if (
                self.source_combo.currentText() not in {"Money Forward", "JDL", "弥生", "freee", "弥生会計 Next"}
                and self.profile_combo.currentIndex() < 0
            ):
                self.error_label.setText("対応設定を選択してください。")
                return
            if self.context_path is None:
                self.error_label.setText("JDLの科目一覧を読み込んでください。")
                return
            self._render_confirmation()
        if index == 3:
            self._save()
            return
        self.pages.setCurrentIndex(index + 1)
        self._update_actions()

    def _create_moneyforward_profile(self) -> None:
        dialog = MoneyForwardProfileSetupDialog(
            self.controller, self.name_edit.text().strip(), self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.profile_ids = [dialog.profile_id]
        self.profile_combo.clear()
        self.profile_combo.addItem(dialog.profile_name)
        self.profile_combo.show()
        self.profile_label.show()
        self.no_profile_message.hide()
        self.create_profile_button.hide()
        self.context_path = dialog.context_path
        self.context_label.setText(dialog.context_display)
        self.context_button.setEnabled(False)
        self.context_button.setToolTip(
            "対応設定の確認に使用したJDL設定が引き継がれています。"
        )
        self.error_label.setText("対応設定を保存しました。次へ進んでください。")

    def _render_confirmation(self) -> None:
        setup_summary = (
            "CSV読込後に必要な対応だけ確認します"
            if self.source_combo.currentText() in {"Money Forward", "JDL"}
            else "毎月のファイルを選んだあと、質問に答えて確かめます"
            if self.source_combo.currentText() in self.controller.CONTEXT_ONLY_SOURCES
            else self.profile_combo.currentText()
        )
        self.confirmation_label.setText(
            "\n".join(
                (
                    f"顧問先の名前    {self.name_edit.text().strip()}",
                    f"入力元        {self.source_combo.currentText()}",
                    f"変換先        {self.target_combo.currentText()}",
                    f"対応内容      {setup_summary}",
                    # 下見（12/18）: 税の設定を選ぶ前から「設定済み」と出ていた。ここで済んでいるのは科目一覧だけ
                    f"科目一覧      {getattr(self, 'context_file_name', '') or '読み込み済み'}"
                    if self.context_path
                    else "科目一覧      未選択",
                    "JDLの税の設定  まだ選んでいません（このあとで選びます）",
                    "状態           保存時に安全確認します",
                )
            )
        )

    def _save(self) -> None:
        assert self.context_path is not None
        source = self.source_combo.currentText()
        if source == "Money Forward" and not self.profile_ids:
            try:
                profile = self.controller.create_moneyforward_company_draft_profile(
                    self.name_edit.text().strip(), self.context_path
                )
            except Exception:
                self.error_label.setText("会社設定を作成できませんでした。科目一覧を確認してください。")
                return
            self.profile_ids = [profile.profile_id]
            profile_id = profile.profile_id
        elif source == "弥生" and not self.profile_ids:
            try:
                profile = self.controller.create_yayoi_company_draft_profile(
                    self.name_edit.text().strip(), self.yayoi_sample_path
                )
            except Exception as exc:
                log_local_exception("yayoi_profile_create", exc)
                self.error_label.setText("弥生の仕訳データを読み込めませんでした。ファイルを確認してください。")
                return
            self.profile_ids = [profile.profile_id]
            profile_id = profile.profile_id
        elif source in self.controller.CONTEXT_ONLY_SOURCES and not self.profile_ids:
            try:
                profile = self.controller.create_context_only_company_draft_profile(
                    self.name_edit.text().strip(), source
                )
            except Exception as exc:
                log_local_exception("context_only_profile_create", exc)
                self.error_label.setText("会社設定を作成できませんでした。科目一覧を確認してください。")
                return
            self.profile_ids = [profile.profile_id]
            profile_id = profile.profile_id
        elif source == "JDL" and not self.profile_ids:
            try:
                profile = self.controller.create_jdl_migration_company_draft_profile(
                    self.name_edit.text().strip()
                )
            except Exception as exc:
                log_local_exception("jdl_migration_profile_create", exc)
                self.error_label.setText(
                    "JDL移行用の会社設定を作成できませんでした。"
                )
                return
            self.profile_ids = [profile.profile_id]
            profile_id = profile.profile_id
        else:
            profile_id = self.profile_ids[self.profile_combo.currentIndex()]
        state = self.controller.add_company_setting(
            display_name=self.name_edit.text().strip(),
            source_label=self.source_combo.currentText(),
            conversion_profile_id=profile_id,
            context_source=self.context_path,
        )
        if (
            state.selected_company_setting_id is None
            or state.selected_company_setting_id in self.initial_company_ids
        ):
            self.error_label.setText(state.user_message)
            return
        self.accept()

    def _update_actions(self) -> None:
        index = self.pages.currentIndex()
        self.back_button.setVisible(index > 0)
        self.next_button.setText("保存" if index == self.pages.count() - 1 else "次へ")


class MoneyForwardProfileSetupDialog(QDialog):
    def __init__(
        self,
        controller: AccountingConverterController,
        company_display_name: str,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.company_display_name = company_display_name
        self.source_path: Path | None = None
        self.context_path: Path | None = None
        self.analysis = None
        self.profile_id = ""
        self.profile_name = ""
        self.context_display = "未選択"
        self.row_controls: list[tuple[str, QComboBox, QCheckBox]] = []
        self.setWindowTitle("Money Forwardの対応設定を作成")
        self.resize(1080, 700)
        self.setMinimumSize(820, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)
        title = QLabel("Money Forwardの対応設定を作成")
        title.setObjectName("sectionTitle")
        description = QLabel(
            "Money Forwardの仕訳CSVとJDL設定を読み込み、必要な科目対応を確認します。\n"
            "完全一致する科目も、自動確定せず確認が必要です。"
        )
        description.setObjectName("muted")
        description.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(description)

        source_row = QHBoxLayout()
        source_row.addWidget(QLabel("Money Forwardの仕訳CSV"))
        self.source_label = QLabel("未選択")
        self.source_label.setObjectName("muted")
        source_button = QPushButton("CSVを選択")
        source_button.clicked.connect(self._choose_source)
        source_row.addWidget(self.source_label, 1)
        source_row.addWidget(source_button)
        layout.addLayout(source_row)

        context_row = QHBoxLayout()
        context_row.addWidget(QLabel("JDLの科目設定"))
        self.context_label = QLabel("未選択")
        self.context_label.setObjectName("muted")
        context_button = QPushButton(PDF_BUTTON_LABEL)
        context_button.clicked.connect(self._choose_context)
        context_row.addWidget(self.context_label, 1)
        context_row.addWidget(context_button)
        layout.addLayout(context_row)
        how_to = QLabel(PDF_HOW_TO)
        how_to.setObjectName("muted")
        how_to.setWordWrap(True)
        layout.addWidget(how_to)

        analyze_button = QPushButton("科目を確認")
        analyze_button.clicked.connect(self._analyze)
        layout.addWidget(analyze_button, alignment=Qt.AlignmentFlag.AlignLeft)

        guidance = QLabel(
            "Money Forwardの各科目に対応するJDL科目を確認してください。\n"
            "同じ名称の科目は候補として表示しています。内容を確認して「確認しました」を選択してください。"
        )
        guidance.setObjectName("muted")
        guidance.setWordWrap(True)
        layout.addWidget(guidance)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(
            ("Money Forwardの科目", "JDLの科目", "確認")
        )
        self.table.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.table.setMinimumHeight(260)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(150)
        self.table.setColumnWidth(2, 168)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setMinimumSectionSize(40)
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.verticalHeader().hide()
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setAlternatingRowColors(True)

        self.tax_card = QFrame()
        self.tax_card.setObjectName("card")
        tax_layout = QVBoxLayout(self.tax_card)
        tax_layout.setContentsMargins(18, 16, 18, 16)
        tax_title = QLabel("税区分を確認")
        tax_title.setObjectName("sectionTitle")
        tax_layout.addWidget(tax_title)
        self.tax_source_label = QLabel("Money Forward: 課税仕入 10%")
        self.tax_target_label = QLabel("JDL: 仕入 / 10%")
        self.tax_status_label = QLabel("状態: 確認してください")
        self.tax_confirmed = QCheckBox("確認しました")
        self.tax_confirmed.stateChanged.connect(
            lambda: self.tax_status_label.setText(
                "状態: 確認済み"
                if self.tax_confirmed.isChecked()
                else "状態: 確認してください"
            )
        )
        tax_layout.addWidget(self.tax_source_label)
        tax_layout.addWidget(self.tax_target_label)
        tax_layout.addWidget(self.tax_status_label)
        tax_layout.addWidget(self.tax_confirmed)
        self.tax_card.hide()

        self.progress_label = QLabel("0 / 0 件確認済み")
        self.progress_label.setObjectName("muted")

        self.message_label = QLabel("")
        self.message_label.setObjectName("muted")
        self.message_label.setWordWrap(True)

        mapping_area = QHBoxLayout()
        mapping_area.setSpacing(16)
        mapping_area.addWidget(self.table, 1)
        mapping_sidebar = QWidget()
        mapping_sidebar.setMinimumWidth(260)
        mapping_sidebar.setMaximumWidth(320)
        mapping_sidebar.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
        )
        sidebar_layout = QVBoxLayout(mapping_sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(12)
        sidebar_layout.addWidget(self.tax_card)
        sidebar_layout.addWidget(self.progress_label)
        sidebar_layout.addWidget(self.message_label)
        sidebar_layout.addStretch(1)
        mapping_area.addWidget(mapping_sidebar)
        layout.addLayout(mapping_area, 1)
        layout.setStretchFactor(mapping_area, 1)

        actions = QHBoxLayout()
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("対応設定を保存")
        self.save_button.setObjectName("primaryButton")
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self._save)
        actions.addStretch(1)
        actions.addWidget(cancel)
        actions.addWidget(self.save_button)
        layout.addLayout(actions)

    def _choose_source(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "Money Forwardの仕訳CSVを選択", "", "CSV files (*.csv)"
        )
        if filename:
            self.source_path = Path(filename)
            self.source_label.setText(self.source_path.name)
            self._clear_analysis()

    def _choose_context(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self, "JDLの科目一覧PDFを選択", "", "PDF files (*.pdf)"
        )
        if filename:
            try:
                self.context_path = self.controller.import_jdl_account_pdf(
                    Path(filename)
                )
            except Exception as exc:
                log_local_exception("jdl_account_pdf_import", exc)
                self.context_path = None
                self.context_label.setText("読み込めませんでした")
                self.message_label.setText(
                    "JDLの科目一覧PDFを確認してください。"
                )
                return
            # 下見（12/18）: どの PDF を読んだかが出なかった。ファイル名を出す
            self.context_label.setText(f"科目一覧を読み込みました（{Path(filename).name}）")
            self.context_file_name = Path(filename).name
            self._clear_analysis()

    def _clear_analysis(self) -> None:
        self.analysis = None
        self.row_controls.clear()
        self.table.setRowCount(0)
        self.save_button.setEnabled(False)
        self.progress_label.setText("0 / 0 件確認済み")
        self.message_label.clear()
        self.tax_confirmed.setChecked(False)
        self.tax_card.hide()

    def _analyze(self) -> None:
        if self.source_path is None:
            self.message_label.setText("Money Forwardの仕訳CSVを選択してください。")
            return
        if self.context_path is None:
            self.message_label.setText("JDLの科目一覧を読み込んでください。")
            return
        try:
            analysis = self.controller.analyze_moneyforward_profile_setup(
                self.source_path, self.context_path
            )
        except Exception:
            self._clear_analysis()
            self.message_label.setText(
                "CSVまたはJDL設定を確認できませんでした。対応するファイルを選択してください。"
            )
            return
        self.analysis = analysis
        self.table.setRowCount(0)
        self.row_controls.clear()
        for row_index, item in enumerate(analysis.account_items):
            self.table.insertRow(row_index)
            self.table.setRowHeight(row_index, 40)
            source_item = QTableWidgetItem(item.source_value)
            source_item.setToolTip(item.source_value)
            self.table.setItem(row_index, 0, source_item)
            target = WheelSafeComboBox()
            target.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
            )
            target.setMinimumHeight(34)
            target.addItem("未選択", None)
            for available_target in item.available_targets:
                target.addItem(available_target, available_target)
            if item.exact_candidate in item.available_targets:
                target.setCurrentIndex(
                    item.available_targets.index(item.exact_candidate) + 1
                )
            else:
                target.setCurrentIndex(0)
            confirmed = QCheckBox("確認しました")
            confirmed.setMinimumHeight(34)
            confirmed.stateChanged.connect(self._update_confirmation_progress)
            confirmed.setEnabled(target.currentData() is not None)
            target.currentIndexChanged.connect(
                lambda _index, combo=target, checkbox=confirmed: (
                    self._mapping_target_changed(combo, checkbox)
                )
            )
            self.table.setCellWidget(row_index, 1, target)
            confirmation_cell = QWidget()
            confirmation_layout = QHBoxLayout(confirmation_cell)
            confirmation_layout.setContentsMargins(8, 0, 8, 0)
            confirmation_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            confirmation_layout.addWidget(confirmed)
            self.table.setCellWidget(row_index, 2, confirmation_cell)
            self.row_controls.append((item.source_value, target, confirmed))
        self.tax_confirmed.setChecked(False)
        self.tax_card.setVisible(bool(analysis.tax_items))
        messages = []
        if analysis.unsupported_field_types:
            messages.append(
                "まだ設定が必要な項目があります: "
                + "、".join(analysis.unsupported_field_types)
            )
            messages.append(
                "科目対応は先に設定できます。未設定項目が残っている間は変換できません。"
            )
        if analysis.tax_context_message:
            messages.append(analysis.tax_context_message)
        messages.append(
            "完全一致する候補は初期表示されていますが、まだ確定していません。"
        )
        self.message_label.setText("\n".join(messages))
        self.message_label.setObjectName(
            "warningCard" if analysis.unsupported_field_types else "muted"
        )
        self._update_confirmation_progress()

    def _mapping_target_changed(
        self, target: QComboBox, checkbox: QCheckBox
    ) -> None:
        selected = target.currentData() is not None
        if not selected:
            checkbox.setChecked(False)
        checkbox.setEnabled(selected)
        self._update_confirmation_progress()

    def _update_confirmation_progress(self, *_args) -> None:
        total = len(self.row_controls)
        confirmed = sum(
            checkbox.isChecked() and target.currentData() is not None
            for _, target, checkbox in self.row_controls
        )
        self.progress_label.setText(f"{confirmed} / {total} 件確認済み")
        self.save_button.setEnabled(total > 0 and confirmed == total)

    def _save(self) -> None:
        if self.analysis is None:
            return
        selections: dict[str, str] = {}
        confirmed: set[str] = set()
        for source_value, target, checkbox in self.row_controls:
            selected_target = target.currentData()
            if selected_target is not None:
                selections[source_value] = str(selected_target)
            if checkbox.isChecked() and selected_target is not None:
                confirmed.add(source_value)
        try:
            profile = self.controller.create_moneyforward_profile(
                company_display_name=self.company_display_name,
                analysis=self.analysis,
                selections=selections,
                explicitly_confirmed=confirmed,
                explicitly_confirmed_tax=(
                    {self.analysis.tax_items[0].source_value}
                    if self.analysis.tax_items and self.tax_confirmed.isChecked()
                    else set()
                ),
            )
        except Exception:
            self.message_label.setText("すべての科目対応を選択し、明示的に確認してください。")
            return
        self.profile_id = profile.profile_id
        self.profile_name = profile.profile_name
        self.context_display = (
            f"{self.analysis.context.product} {self.analysis.context.version} / 設定済み"
        )
        self.accept()


class JdlTaxContextConfirmationDialog(QDialog):
    def __init__(self, controller, company_setting_id: str, parent=None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.company_setting_id = company_setting_id
        self._loading_context = True
        self._loaded_context_confirmed = False
        self.setWindowTitle("JDL税設定を確認")
        self.setMinimumWidth(520)
        # 中身はスクロール、ボタン行は常に下に見える（1366×768・150% では「確認して保存」が画面の外に出ていた）。
        layout, outer = scrolling_dialog_body(self, (28, 24, 28, 20))
        layout.setSpacing(12)
        title = QLabel("JDL税設定を確認")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        guidance = QLabel(
            "JDL本体の会社設定を見ながら選択してください。"
            "この画面からJDL本体の設定を変更することはありません。"
        )
        guidance.setWordWrap(True)
        layout.addWidget(guidance)
        product = QLabel("製品: JDL IBEX 出納帳\nVersion: 35.5")
        product.setObjectName("card")
        layout.addWidget(product)
        self.pending_master_label = QLabel(
            "税設定の確認内容は保留保存済みです。補助科目の条件が未解決のため、"
            "正式なJDL環境確認と変換はまだできません。"
        )
        self.pending_master_label.setWordWrap(True)
        self.pending_master_label.hide()
        layout.addWidget(self.pending_master_label)

        form = QGridLayout()
        # 最初は全部「選んでください」: JDL の画面と見比べて1つずつ選ぶまで保存できない（思い込みの初期値で進ませない）
        self.taxable_status = WheelSafeComboBox()
        self.taxable_status.addItem(CHOOSE_PLEASE, None)
        self.taxable_status.addItem("課税", "TAXABLE")
        self.taxable_status.addItem("免税", "EXEMPT")
        self.accounting_method = WheelSafeComboBox()
        self.accounting_method.addItem(CHOOSE_PLEASE, None)
        self.accounting_method.addItem(
            "税込", JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED.value
        )
        self.accounting_method.addItem(
            "税抜", JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED.value
        )
        self.taxation_method = WheelSafeComboBox()
        self.taxation_method.addItem(CHOOSE_PLEASE, None)
        self.taxation_method.addItem("原則課税", JdlTaxationMethod.STANDARD.value)
        self.taxation_method.addItem("簡易課税", JdlTaxationMethod.SIMPLIFIED.value)
        self.credit_method = WheelSafeComboBox()
        self.credit_method.addItem(CHOOSE_PLEASE, None)
        self.credit_method.addItem(
            "個別対応方式", JdlInputTaxCreditMethod.INDIVIDUAL.value
        )
        self.credit_method.addItem(
            "一括比例配分方式", JdlInputTaxCreditMethod.PROPORTIONAL.value
        )
        self.business_category = WheelSafeComboBox()
        self.business_category.addItem(CHOOSE_PLEASE, None)
        for label, value in (
            ("第一種事業", JdlSimplifiedBusinessCategory.FIRST),
            ("第二種事業", JdlSimplifiedBusinessCategory.SECOND),
            ("第三種事業", JdlSimplifiedBusinessCategory.THIRD),
            ("第四種事業", JdlSimplifiedBusinessCategory.FOURTH),
            ("第五種事業", JdlSimplifiedBusinessCategory.FIFTH),
            ("第六種事業", JdlSimplifiedBusinessCategory.SIXTH),
        ):
            self.business_category.addItem(label, value.value)
        self.credit_label = QLabel("仕入税額控除")
        self.business_label = QLabel("主たる事業区分")
        # JDL 端数処理 (売上・仕入): decides which explicit Yayoi tax amounts are safe.
        self.sales_rounding = WheelSafeComboBox()
        self.purchase_rounding = WheelSafeComboBox()
        for combo in (self.sales_rounding, self.purchase_rounding):
            for label, value in (
                ("未確認", JdlTaxRounding.UNCONFIRMED),
                ("切り捨て", JdlTaxRounding.FLOOR),
                ("四捨五入", JdlTaxRounding.HALF_UP),
                ("切り上げ", JdlTaxRounding.CEILING),
            ):
                combo.addItem(label, value.value)
        self.sales_rounding_label = QLabel("売上の端数処理")
        self.purchase_rounding_label = QLabel("仕入の端数処理")
        # 下見（12/18）: 最後の項目を選ぶと中身がずれて、隣を押しやすかった。
        # 「仕入税額控除」と「主たる事業区分」は同じ行に重ね（どちらか一方だけ見える）、隠した欄も場所を残す。
        rows = (
            (0, QLabel("消費税処理"), self.taxable_status),
            (1, QLabel("経理処理"), self.accounting_method),
            (2, QLabel("課税方式"), self.taxation_method),
            (3, self.credit_label, self.credit_method),
            (3, self.business_label, self.business_category),
            (4, self.sales_rounding_label, self.sales_rounding),
            (5, self.purchase_rounding_label, self.purchase_rounding),
        )
        for row, label, control in rows:
            form.addWidget(label, row, 0)
            form.addWidget(control, row, 1)
            for widget in (label, control):
                policy = widget.sizePolicy()
                policy.setRetainSizeWhenHidden(True)
                widget.setSizePolicy(policy)
        layout.addLayout(form)
        self.missing_label = QLabel()
        self.missing_label.setObjectName("muted")
        self.missing_label.setWordWrap(True)
        self.missing_label.setMinimumHeight(self.missing_label.fontMetrics().lineSpacing() * 3)   # 文が変わっても高さは同じ
        layout.addWidget(self.missing_label)
        self.confirmed = QCheckBox("JDL側が上記の設定であることを確認しました")
        layout.addWidget(self.confirmed)
        self.taxable_status.currentIndexChanged.connect(self._refresh_fields)
        self.accounting_method.currentIndexChanged.connect(self._refresh_fields)
        self.taxation_method.currentIndexChanged.connect(self._refresh_fields)
        self.credit_method.currentIndexChanged.connect(self._refresh_fields)
        self.business_category.currentIndexChanged.connect(self._refresh_fields)
        self.sales_rounding.currentIndexChanged.connect(self._refresh_fields)
        self.purchase_rounding.currentIndexChanged.connect(self._refresh_fields)
        self._load_current_context()
        self._refresh_fields()
        actions = QHBoxLayout()
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("確認して保存")
        self.save_button.setObjectName("primaryButton")
        self.save_button.setEnabled(False)
        self.confirmed.toggled.connect(lambda _checked: self._refresh_save())
        self.save_button.clicked.connect(self._save)
        actions.addStretch(1)
        actions.addWidget(cancel)
        actions.addWidget(self.save_button)
        actions.setContentsMargins(28, 0, 28, 0)
        outer.addLayout(actions)
        size_to_body(self)
        self._loading_context = False
        self.confirmed.setChecked(self._loaded_context_confirmed and not self.missing_choices())
        self._refresh_save()

    def missing_choices(self) -> list[str]:
        """まだ「選んでください」のままの項目名（表示中の項目だけ）."""
        rows = (
            ("消費税処理", self.taxable_status),
            ("経理処理", self.accounting_method),
            ("課税方式", self.taxation_method),
            ("仕入税額控除", self.credit_method),
            ("主たる事業区分", self.business_category),
        )
        return [name for name, combo in rows if not combo.isHidden() and combo.currentData() is None]

    def chosen_summary(self) -> str:
        """選んだ JDL の税の設定（見えている項目だけ、画面の言葉のまま）."""
        parts = [combo.currentText() for combo in (
            self.taxable_status, self.accounting_method, self.taxation_method, self.credit_method,
            self.business_category) if not combo.isHidden() and combo.currentData() is not None]
        if not self.sales_rounding.isHidden():
            parts.append(f"売上 {self.sales_rounding.currentText()}")
            parts.append(f"仕入 {self.purchase_rounding.currentText()}")
        return "・".join(parts)

    def _refresh_save(self) -> None:
        missing = self.missing_choices()
        # 選び終えたら、選んだ設定を1文で見せる（12/19: アプリの設定が JDL の会社設定と違っていたらしい）
        self.missing_label.setText(
            "まだ選んでいない項目: " + "、".join(missing) + "（JDLの会社設定を見て選んでください）" if missing else
            "選んだ設定: " + self.chosen_summary() + "。JDL の会社設定と同じか、もう一度見比べてください。")
        self.confirmed.setEnabled(not missing)
        if missing and self.confirmed.isChecked():
            self.confirmed.setChecked(False)
        if hasattr(self, "save_button"):
            self.save_button.setEnabled(self.confirmed.isChecked() and not missing)

    def _save(self) -> None:
        if not self.confirmed.isChecked() or self.missing_choices():
            return
        taxable = self.taxable_status.currentData() == "TAXABLE"
        tax_mode = (
            JdlTaxProcessingMode(str(self.accounting_method.currentData()))
            if taxable
            else JdlTaxProcessingMode.EXEMPT
        )
        taxation = (
            JdlTaxationMethod(str(self.taxation_method.currentData()))
            if taxable
            else JdlTaxationMethod.UNCONFIRMED
        )
        state = self.controller.confirm_company_tax_context(
            self.company_setting_id,
            explicitly_confirmed=True,
            tax_processing_mode=tax_mode,
            taxation_method=taxation,
            input_tax_credit_method=(
                JdlInputTaxCreditMethod(str(self.credit_method.currentData()))
                if taxation is JdlTaxationMethod.STANDARD
                else JdlInputTaxCreditMethod.UNCONFIRMED
            ),
            simplified_business_category=(
                JdlSimplifiedBusinessCategory(
                    str(self.business_category.currentData())
                )
                if taxation is JdlTaxationMethod.SIMPLIFIED
                else None
            ),
            sales_tax_rounding=JdlTaxRounding(str(self.sales_rounding.currentData())),
            purchase_tax_rounding=JdlTaxRounding(str(self.purchase_rounding.currentData())),
        )
        if state.tax_context_save_status is TaxContextSaveStatus.SAVED:
            self.accept()
            return
        if state.tax_context_save_status is TaxContextSaveStatus.SAVED_REFRESH_WARNING:
            QMessageBox.warning(self, "保存済み・表示更新待ち", state.user_message)
            self.accept()
            return
        if state.tax_context_save_status is TaxContextSaveStatus.SAVED_MASTER_BLOCKED:
            QMessageBox.warning(self, "確認内容は保存済み・変換不可", state.user_message)
            self.accept()
            return
        QMessageBox.warning(
            self,
            "JDL税設定を保存できませんでした",
            state.user_message,
        )

    def _refresh_fields(self) -> None:
        taxable = self.taxable_status.currentData() != "EXEMPT"     # 未選択でも課税側の項目は見せておく
        simplified = (
            taxable
            and self.taxation_method.currentData()
            == JdlTaxationMethod.SIMPLIFIED.value
        )
        self.accounting_method.setVisible(taxable)
        self.accounting_method.setEnabled(taxable)
        self.taxation_method.setVisible(taxable)
        self.taxation_method.setEnabled(taxable)
        self.credit_label.setVisible(taxable and not simplified)
        self.credit_method.setVisible(taxable and not simplified)
        self.credit_method.setEnabled(taxable and not simplified)
        self.business_label.setVisible(simplified)
        self.business_category.setVisible(simplified)
        self.business_category.setEnabled(simplified)
        for widget in (self.sales_rounding_label, self.sales_rounding,
                       self.purchase_rounding_label, self.purchase_rounding):
            widget.setVisible(taxable)
        if not self._loading_context:
            self.confirmed.setChecked(False)
        self._refresh_save()

    def _load_current_context(self) -> None:
        getter = getattr(self.controller, "company_tax_context", None)
        context = getter(self.company_setting_id) if getter is not None else None
        if context is None:
            pending = getattr(self.controller, "pending_company_tax_context", None)
            context = pending(self.company_setting_id) if pending is not None else None
            if context is None:
                return
            self.pending_master_label.show()
            self._loaded_context_confirmed = True
            tax_mode = context.tax_processing_mode
            taxation_method = context.taxation_method
            credit_method = context.input_tax_credit_method
            business_category = context.simplified_business_category
        else:
            self._loaded_context_confirmed = (
                context.confirmation_state is JdlContextConfirmationState.CONFIRMED
                and context.provenance
                is JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT
            )
            tax_mode = context.tax_processing_mode
            taxation_method = context.effective_taxation_method
            credit_method = context.effective_input_tax_credit_method
            business_category = context.simplified_business_category
        if tax_mode is JdlTaxProcessingMode.EXEMPT:
            self.taxable_status.setCurrentIndex(self.taxable_status.findData("EXEMPT"))
        elif tax_mode in (JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED, JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED):
            self.taxable_status.setCurrentIndex(self.taxable_status.findData("TAXABLE"))
            self.accounting_method.setCurrentIndex(self.accounting_method.findData(tax_mode.value))
        method_index = self.taxation_method.findData(
            taxation_method.value
        )
        if method_index >= 0:
            self.taxation_method.setCurrentIndex(method_index)
        credit_index = self.credit_method.findData(
            credit_method.value
        )
        if credit_index >= 0:
            self.credit_method.setCurrentIndex(credit_index)
        if business_category is not None:
            category_index = self.business_category.findData(
                business_category.value
            )
            if category_index >= 0:
                self.business_category.setCurrentIndex(category_index)
        for combo, value in (
            (self.sales_rounding, getattr(context, "sales_tax_rounding", JdlTaxRounding.UNCONFIRMED)),
            (self.purchase_rounding, getattr(context, "purchase_tax_rounding", JdlTaxRounding.UNCONFIRMED)),
        ):
            index = combo.findData(value.value)
            if index >= 0:
                combo.setCurrentIndex(index)


class TaxMappingConfirmationDialog(QDialog):
    _GEOMETRY_KEY = "tax_mapping_confirmation_dialog/geometry"

    def __init__(
        self,
        controller: AccountingConverterController,
        company_setting_id: str,
        parent=None,
        *,
        review=None,
    ) -> None:
        super().__init__(parent)
        self.controller = controller
        self.company_setting_id = company_setting_id
        self.review = review or controller.company_tax_mapping_review(company_setting_id)
        self.setWindowTitle("税区分を確認")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setMinimumSize(640, 500)
        _restore_dialog_geometry(
            self, self._GEOMETRY_KEY, width_ratio=0.62, height_ratio=0.72
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        title = QLabel("税区分を確認")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.confirmations: dict[str, QCheckBox] = {}
        if self.review.items:
            guidance = QLabel(
                "税区分ごとに現在の状態を表示します。確認可能な項目だけ明示確認できます。"
            )
            guidance.setObjectName("muted")
            guidance.setWordWrap(True)
            layout.addWidget(guidance)

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            cards = QWidget()
            cards_layout = QVBoxLayout(cards)
            cards_layout.setContentsMargins(0, 0, 0, 0)
            cards_layout.setSpacing(10)
            for item in self.review.items:
                card = QFrame()
                card.setObjectName("card")
                card_layout = QVBoxLayout(card)
                card_layout.addWidget(QLabel(f"入力元の税区分: {item.source_value}"))
                card_layout.addWidget(QLabel(f"JDLでの扱い: {item.target_display}"))
                if item.evidence_id:
                    # 記録の番号は利用者には要らない（問い合わせ用にツールチップにだけ残す）
                    evidence = QLabel("JDLで取り込みを確かめた扱いです")
                    evidence.setObjectName("muted")
                    evidence.setToolTip(f"確認の記録番号: {item.evidence_id}")
                    card_layout.addWidget(evidence)
                if item.affected_row_count:
                    card_layout.addWidget(
                        QLabel(f"この税区分を使う入力行: {item.affected_row_count}行")
                    )
                state_label = QLabel(
                    "状態: 確認できます"
                    if item.human_confirmable
                    else "状態: まだ使えません（この扱いはJDLで確かめていません）"
                )
                state_label.setObjectName(
                    "muted" if item.human_confirmable else "warningCard"
                )
                state_label.setWordWrap(True)
                card_layout.addWidget(state_label)
                reason = QLabel(item.reason)
                reason.setObjectName("muted")
                reason.setWordWrap(True)
                reason.setToolTip(f"{item.blocker_code} / owner={item.action_owner}")
                card_layout.addWidget(reason)
                if item.human_confirmable:
                    confirmed = QCheckBox("この税区分のJDLでの扱いを確認しました")
                    confirmed.stateChanged.connect(self._update_save_enabled)
                    card_layout.addWidget(confirmed)
                    self.confirmations[item.source_value] = confirmed
                else:
                    next_action = QLabel(
                        "次の対応: 実機検証済みの完全一致の実機確認または対応実装が必要です。"
                    )
                    next_action.setWordWrap(True)
                    card_layout.addWidget(next_action)
                cards_layout.addWidget(card)
            if self.review.user_message:
                warning = QLabel(self.review.user_message)
                warning.setObjectName("warningCard")
                warning.setWordWrap(True)
                cards_layout.addWidget(warning)
            cards_layout.addStretch(1)
            scroll.setWidget(cards)
            layout.addWidget(scroll, 1)
        else:
            message = QLabel(
                self.review.user_message
                or "確認できる未設定の税区分はありません。"
            )
            message.setObjectName("warningCard")
            message.setWordWrap(True)
            layout.addWidget(message)
        footer = QFrame()
        footer.setObjectName("dialogFooter")
        actions = QHBoxLayout(footer)
        actions.setContentsMargins(0, 8, 0, 0)
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        self.save_button = QPushButton("確認を保存")
        self.save_button.setObjectName("primaryButton")
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self._save)
        actions.addStretch(1)
        actions.addWidget(cancel)
        actions.addWidget(self.save_button)
        layout.addWidget(footer, 0)

    def done(self, result: int) -> None:
        app_settings().setValue(
            self._GEOMETRY_KEY, self.saveGeometry()
        )
        super().done(result)

    def _update_save_enabled(self) -> None:
        self.save_button.setEnabled(
            bool(self.confirmations)
            and all(item.isChecked() for item in self.confirmations.values())
        )

    def _save(self) -> None:
        if not self.confirmations or not all(
            item.isChecked() for item in self.confirmations.values()
        ):
            return
        state = self.controller.confirm_company_tax_mappings(
            self.company_setting_id, tuple(self.confirmations)
        )
        if state.user_message == "税区分の確認を保存しました。":
            self.accept()


class CompanyDeleteDialog(QDialog):
    """会社設定の削除 (irreversible): the company is named, what is deleted / kept is listed, and the delete button is
    enabled only while the typed name equals the company name EXACTLY (no trimming, no width / case folding, so a
    similar name never matches). Cancel is the default button; Enter never deletes. The dialog deletes nothing itself:
    the caller deletes `company_id` (fixed when the dialog opened) only after exec() returned Accepted."""

    DELETED = ("この会社設定（会社名と、使用する対応設定の指定）",
               "会社設定に保存したJDL設定のコピー（会社の追加時に作成した jdl-context.json）")
    KEPT = ("対応設定（科目・補助科目・税区分などの変換プロファイル）",
            "承認台帳の記録",
            "JDL側の会社・データと、取込に使った元のJDL設定ファイル",
            "仕訳データ（CSV）と、作成済みのJDL用CSV・変換の控え",
            "ほかの会社の設定")

    def __init__(self, company_id: str, display_name: str, parent=None) -> None:
        super().__init__(parent)
        self.company_id, self.display_name = company_id, display_name
        self.setWindowTitle("会社設定を削除")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 24)
        layout.setSpacing(12)
        title = QLabel("会社設定を削除します（取り消せません）")
        title.setObjectName("dangerZoneTitle")
        layout.addWidget(title)
        target = QLabel(f"<b>削除する会社:</b> {escape(display_name)}<br>"
                        f"<span>会社設定ID: {escape(company_id)}</span>")
        target.setTextFormat(Qt.TextFormat.RichText)
        target.setWordWrap(True)
        target.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        target.setAccessibleName(f"削除する会社: {display_name}")
        layout.addWidget(target)
        scope = QLabel(
            "<b>削除されるもの</b><ul style='margin:0'>" + "".join(f"<li>{escape(t)}</li>" for t in self.DELETED)
            + "</ul><b>削除されないもの</b><ul style='margin:0'>" + "".join(f"<li>{escape(t)}</li>" for t in self.KEPT)
            + "</ul>この会社を選んでいる場合は選択が解除されます。次回起動時に選ぶ会社の記録（最後に選んだ会社）は、"
            "どの会社を削除した場合も消えます。")
        scope.setTextFormat(Qt.TextFormat.RichText)
        scope.setWordWrap(True)
        scope.setAccessibleName("削除の影響範囲")
        layout.addWidget(scope)
        prompt = QLabel("確認のため、会社名をそのまま入力してください（前後の空白・全角半角の違いも一致が必要です）。")
        prompt.setWordWrap(True)
        layout.addWidget(prompt)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(display_name)
        self.name_edit.setAccessibleName("確認のための会社名")
        self.name_edit.setAccessibleDescription(f"「{display_name}」と入力すると削除できます")
        self.name_edit.textChanged.connect(self._update)
        prompt.setBuddy(self.name_edit)
        layout.addWidget(self.name_edit)
        self.state_label = QLabel()
        self.state_label.setObjectName("muted")
        self.state_label.setWordWrap(True)
        layout.addWidget(self.state_label)
        actions = QHBoxLayout()
        self.cancel_button = QPushButton("キャンセル")
        self.cancel_button.setDefault(True)        # Enter = cancel (never delete)
        self.cancel_button.clicked.connect(self.reject)
        self.delete_button = ui.make_button(
            "この会社設定を削除する", "danger", description="入力した会社名が一致したときだけ押せます（取り消せません）")
        self.delete_button.setAutoDefault(False)
        self.delete_button.setDefault(False)
        self.delete_button.clicked.connect(self._confirm)
        actions.addStretch(1)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.delete_button)
        layout.addLayout(actions)
        self._update()
        self.name_edit.setFocus()

    def matches(self) -> bool:
        return bool(self.display_name) and self.name_edit.text() == self.display_name

    def _update(self, _text: str = "") -> None:
        ok = self.matches()
        self.delete_button.setEnabled(ok)
        if ok:
            self.state_label.setText("会社名が一致しました。削除ボタンで確定します（Enterキーでは削除しません）。")
        elif self.name_edit.text():
            self.state_label.setText("会社名が一致しません。削除できません。")
        else:
            self.state_label.setText("会社名が未入力です。削除できません。")

    def _confirm(self, _checked: bool = False) -> None:
        if self.matches():                      # re-checked at the click (never accepted on a stale state)
            self.accept()


def confirm_company_deletion(parent, controller, company_id: str) -> bool:
    """Open the deletion confirmation for `company_id`; True only when the user typed the exact name and pressed
    delete. The name comes from the saved company list (never from what is displayed elsewhere)."""
    name = next((c.display_name for c in controller.state.companies if c.company_setting_id == company_id), None)
    if not name:
        QMessageBox.warning(parent, "会社設定を削除", "削除する会社設定が見つかりません。何も削除していません。")
        return False
    dialog = CompanyDeleteDialog(company_id, name, parent)
    return dialog.exec() == QDialog.DialogCode.Accepted and dialog.matches() and dialog.company_id == company_id


class CompanyRenameDialog(QDialog):
    def __init__(self, current_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("顧問先の名前を変更")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 24)
        layout.setSpacing(14)
        title = QLabel("顧問先の名前を変更")
        title.setObjectName("sectionTitle")
        description = QLabel("このアプリの中で表示する顧問先の名前を入力してください。")
        description.setObjectName("muted")
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addWidget(QLabel(CLIENT_NAME_LABEL))
        self.name_edit = QLineEdit(current_name)
        layout.addWidget(self.name_edit)
        actions = QHBoxLayout()
        cancel = QPushButton("キャンセル")
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("primaryButton")
        save.clicked.connect(self._accept_valid)
        actions.addStretch(1)
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)

    @property
    def display_name(self) -> str:
        return self.name_edit.text().strip()

    def _accept_valid(self) -> None:
        if self.display_name:
            self.accept()
