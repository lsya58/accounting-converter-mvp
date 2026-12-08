"""他の会計ソフト向けの変換（試行版）: 弥生・JDL・freee → freee・MF・JDL.

application.journal_conversion を画面から使う。元ファイルは読むだけで、会社設定・承認には触れない。
作るファイルは2つだけ（科目対応の確認シート、取込用CSV）。どちらも既存のファイルは上書きしない。
1件でも止まった仕訳があれば取込用CSVは作らず、理由・担当・次にやることを表示する。
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
    QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from accounting_converter.application import client_memory as cm
from accounting_converter.application import conversion_check as cc
from accounting_converter.application import format_fixes as ff
from accounting_converter.application import sample_data as sd
from accounting_converter.application import sheet_choices as sc
from accounting_converter.application import import_check_sheet as ics
from accounting_converter.application import work_saved as ws
from accounting_converter.application import journal_conversion as jc

from . import components as ui
from .file_dialogs import choose_new_file
from .widgets import WheelSafeComboBox

TITLE = "他の会計ソフト向けに変換（試行版）"
CHOOSE = "（選んでください）"
NOTE = (
    "弥生・JDL・freee の仕訳を、freee・MF・JDL の取込用CSVにします。元のファイルは読むだけで変更しません。\n"
    "科目の対応は、下の表で人が選んで確定します（候補は決まった規則で出す提案です。AI は使いません）。\n"
    "止まった仕訳があるときは、理由と次にやることを表示します。止まった仕訳を除いた「変換できる仕訳だけ」のファイルは、"
    "選んだときだけ作ります。\n"
    "MF の仕訳は、この画面ではなく「① ファイルを入れる」の「仕訳データを選ぶ」から JDL へ変換します。"
)
MF_ROUNDING_NOTE = "MF の「各種設定 → 事業者」で端数処理を確かめて選んでください。今は「切り捨て」だけ実機で確認済みです。"
JDL_METHOD_NOTE = "JDL の会社の仕入税額控除の方式です。個別対応方式の会社へ書き出すときは、元の会社も個別対応方式であることを確かめてください。"
JDL_ROUNDING_NOTE = ("JDL の会社の消費税の端数処理です。今は「切捨て」だけ実機で確認済みです。"
                     "freee から JDL へは、freee の仕訳帳を「新しいCSV形式」で出力したファイルを使います（税抜経理・税込経理のどちらでも）。")


PARTIAL_LABEL = "変換できる分だけ保存…"
STEP1_LABEL = "① 顧問先の科目を、事務所の科目に合わせる"
CHECK_LABEL = "まず中身を見る（保存しません）"


def step2_label(target_label: str) -> str:
    return f"② {target_label}に取り込むファイルを作る"


# 保存のあとの「次にやること」（1行）。くわしい取込設定は結果の欄に出す
NEXT_STEP = {
    "freee": "次は freee で: 振替伝票 → インポート → 他社会計ソフト仕訳のインポート → このファイルを選ぶ"
             "（税額は「税額自動計算なし」を選ぶ）",
    "mf": "次は MF で: 仕訳帳 → インポート → 仕訳帳（CSV） → このファイルを選ぶ",
    "yayoi": "【検証用】次は検証用の弥生データで: 仕訳日記帳 → ファイル → インポート → このファイルを選ぶ",
    "jdl": "次は JDL で: 退避してから、データ管理・選択 の CSV 入力（仕訳データ） → このファイルを選ぶ",
}


def check_message(result: cc.CheckResult, note: str = "") -> str:
    """変換チェックの一言。「科目を決めれば0件」のような読み違えやすい言い方をしない."""
    decide = len(result.to_decide)
    if result.total == 0:
        lead = "変換する仕訳が見つかりませんでした。"
    elif result.ready_if_accounts_decided == 0:
        lead = (f"{result.total:,}件のうち、今のままでは変換できる仕訳がありません。"
                "科目のほかにも止まる理由があります（下の結果をご覧ください）。")
    elif decide == 0:
        lead = f"{result.total:,}件のうち、{result.ready_if_accounts_decided:,}件を変換できる見込みです。"
    else:
        lead = (f"{result.total:,}件のうち、科目の対応を決めると{result.ready_if_accounts_decided:,}件を変換できる見込みです"
                f"（今のままで変換できるのは{result.ready_now:,}件）。")
    following = f"\n次は「{STEP1_LABEL}」で、科目を合わせてください。" if decide and result.total else ""
    return lead + f"決める必要がある科目は{decide:,}件です{note}。何も保存していません。" + following


class JournalConversionDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("journalConversionDialog")
        self.setAccessibleName(TITLE)
        self.source_path: Path | None = None
        self.accounts_path: Path | None = None
        self.previous_path: Path | None = None
        self.already_paths: list[Path] = []
        self.last_result: jc.ConversionResult | None = None
        self.last_check: cc.CheckResult | None = None
        self.memory = cm.ClientMemory()
        self.work_log = ws.WorkLog()
        self.last_sheet_text: str | None = None  # 変換に使った（人が確定した）シート。保存できたら顧問先ごとに覚える
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        layout.addWidget(ui.ModeBanner("trial", "会社設定・承認・元のファイルは変更しません。"))
        note = ui.WrappingLabel(NOTE)
        note.setObjectName("muted")
        layout.addWidget(note)

        form = QFormLayout()
        # 顧問先名: 入れておくと、確定した科目対応をこのPCに覚え、翌月は自動で引き継ぐ
        self.client_combo = WheelSafeComboBox()
        self.client_combo.setEditable(True)
        self.client_combo.setAccessibleName("顧問先名")
        self.client_combo.setToolTip(
            "顧問先名を入れておくと、確定した科目対応をこのPCの中に覚えます。"
            "翌月は自動で引き継ぎ、新しく出た科目だけを確認すればよくなります（任意）")
        self.client_combo.addItem("")
        for name in self.memory.clients():
            self.client_combo.addItem(name)
        self.client_combo.lineEdit().setPlaceholderText("例: 架空商事（任意・覚えておくときだけ）")
        form.addRow("顧問先名（任意）", self.client_combo)
        self.source_combo = WheelSafeComboBox()
        self.source_combo.setAccessibleName("入力元")
        for key, (_, label) in jc.SOURCES.items():
            self.source_combo.addItem(label, key)
        self.target_combo = WheelSafeComboBox()
        self.target_combo.setAccessibleName("変換先")
        for key in jc.VERIFIED_TARGETS:  # 実機で確かめた変換先だけ（弥生は検証用のコマンドのみ）
            self.target_combo.addItem(jc.TARGETS[key], key)
        self.jdl_method_combo = WheelSafeComboBox()
        self.jdl_method_combo.setAccessibleName("JDL の仕入税額控除の方式")
        self.jdl_method_combo.setToolTip(JDL_METHOD_NOTE)
        self.jdl_method_combo.addItem(CHOOSE, None)
        for method in jc.JDL_TAX_METHODS:
            self.jdl_method_combo.addItem(method, method)
        self.jdl_rounding_combo = WheelSafeComboBox()
        self.jdl_rounding_combo.setAccessibleName("JDL の端数処理")
        self.jdl_rounding_combo.setToolTip(JDL_ROUNDING_NOTE)
        self.jdl_rounding_combo.addItem(CHOOSE, None)
        for rounding in jc.JDL_ROUNDINGS:
            self.jdl_rounding_combo.addItem(rounding, rounding)
        self.jdl_company_combo = WheelSafeComboBox()
        self.jdl_company_combo.setAccessibleName("JDL の会社の経理方式・課税方式")
        self.jdl_company_combo.setToolTip(
            "JDL の会社の設定で確かめてください。税込経理の会社には税入力方法 空欄・消費税0 で書き、"
            "簡易課税の会社では課税売上を主たる事業区分の課区（売N種）で書きます")
        self.jdl_company_combo.addItem(CHOOSE, None)
        for company in jc.JDL_COMPANIES:
            self.jdl_company_combo.addItem(company, company)
        self.jdl_category_combo = WheelSafeComboBox()
        self.jdl_category_combo.setAccessibleName("JDL の会社の主たる事業区分")
        self.jdl_category_combo.setToolTip(
            "簡易課税の会社だけ。JDL の会社の設定で確かめてください。課税売上はすべてこの事業区分（売N種）で書きます。"
            "ほかの事業区分の売上があれば、取込のあと JDL で直してください（自動では分けません）")
        self.jdl_category_combo.addItem(CHOOSE, None)
        for category in jc.JDL_SIMPLIFIED_CATEGORIES:
            self.jdl_category_combo.addItem(category, category)
        self.jdl_individual_box = QCheckBox("元の会社も個別対応方式です（用途区分は元の税区分のまま使います）")
        self.jdl_individual_box.setAccessibleName("元の会社も個別対応方式です")
        self.jdl_individual_box.setToolTip(
            "JDL の会社が個別対応方式のときだけ。課税仕入は「仕　入」（課税売上対応）、共通対応は「仕共通」、"
            "非課税売上対応は「仕非売」で書きます。用途区分は自動では振り分けません")
        self.jdl_individual_box.toggled.connect(lambda _checked: self._settings_changed())
        self.mf_rounding_combo = WheelSafeComboBox()
        self.mf_rounding_combo.setAccessibleName("MF の端数処理")
        self.mf_rounding_combo.setToolTip(MF_ROUNDING_NOTE)
        self.mf_rounding_combo.addItem(CHOOSE, None)
        for rounding in jc.MF_ROUNDINGS:
            self.mf_rounding_combo.addItem(rounding, rounding)
        self.source_label = QLabel("未選択")
        self.source_button = ui.make_button("元のファイルを選ぶ…", description="変換する仕訳のファイルを選びます（読むだけです）")
        self.source_button.clicked.connect(self._choose_source)
        self.accounts_label = QLabel("未選択")
        self.accounts_button = ui.make_button(
            "科目一覧を選ぶ…", description="変換先の勘定科目名を1行に1つ書いたテキストを選びます")
        self.accounts_button.clicked.connect(self._choose_accounts)
        form.addRow("入力元", self.source_combo)
        form.addRow("変換先", self.target_combo)
        form.addRow("JDL の控除方式", self.jdl_method_combo)
        form.addRow("JDL の端数処理", self.jdl_rounding_combo)
        form.addRow("JDL の経理・課税方式", self.jdl_company_combo)
        form.addRow("JDL の主たる事業区分", self.jdl_category_combo)
        form.addRow("JDL の用途区分", self.jdl_individual_box)
        form.addRow("MF の端数処理", self.mf_rounding_combo)
        form.addRow("元のファイル", self._row(self.source_label, self.source_button))
        form.addRow("変換先の科目一覧", self._row(self.accounts_label, self.accounts_button))
        self.previous_label = QLabel("なし（初回）")
        self.previous_button = ui.make_button(
            "前回の確定シートを選ぶ…",
            description="同じ顧問先で前に確定した科目対応シートを選ぶと、確定済みの科目を引き継ぎます（任意）")
        self.previous_button.clicked.connect(self._choose_previous)
        form.addRow("前回の確定シート（任意）", self._row(self.previous_label, self.previous_button))
        self.already_label = QLabel("なし")
        self.already_button = ui.make_button(
            "前回の出力の記録を選ぶ…",
            description="止まった仕訳を直して残りだけを変換するとき、前回の「出力済み仕訳」の記録を選びます。"
                        "そこにある仕訳は除かれます（二重に取り込まないため）")
        self.already_button.clicked.connect(self._choose_already)
        form.addRow("前回の出力（残りだけ変換するとき）", self._row(self.already_label, self.already_button))
        layout.addLayout(form)
        fixes_note = ui.WrappingLabel(
            "形式だけの理由で止まった摘要は、選んだときだけ直します（金額・税・科目は変えません。"
            "元の摘要は出力と一緒に「_摘要を直した行.csv」に残します）。")
        fixes_note.setObjectName("muted")
        layout.addWidget(fixes_note)
        self.fix_boxes: dict[str, QCheckBox] = {}
        fixes_row = QHBoxLayout()
        for fix, label in ff.FIX_LABELS.items():
            box = QCheckBox(label)
            box.setAccessibleName(label)
            self.fix_boxes[fix] = box
            fixes_row.addWidget(box)
        # freee の管理番号は変換先に列がない。選んだときだけ外す（外した番号は記録に残す。Reo の判断 2026-12-06）
        self.drop_reference_box = QCheckBox("freee の管理番号を外して変換する")
        self.drop_reference_box.setAccessibleName("freee の管理番号を外して変換する")
        self.drop_reference_box.setToolTip(
            "変換先に管理番号の列がないため、選んだときだけ外します。外した番号は出力と一緒に「_管理番号を外した仕訳.csv」に残します")
        self.drop_reference_box.toggled.connect(lambda _checked: self._refresh())
        fixes_row.addStretch(1)
        layout.addLayout(fixes_row)
        # freee だけの選択は別の行に並べる（小さい画面で横にはみ出さないように）
        fixes_row = QHBoxLayout()
        fixes_row.addWidget(self.drop_reference_box)
        # freee の取引先名・明細の文言は変換先に列がない。選んだときだけ摘要に入れる（MF→JDL と同じ形。Reo の判断 2026-12-08）
        self.carry_description_box = QCheckBox("freee の取引先名・明細の文言を摘要に入れる")
        self.carry_description_box.setAccessibleName("freee の取引先名・明細の文言を摘要に入れる")
        self.carry_description_box.setToolTip(
            "取引先は「取引先:名前」を摘要の後ろにつなぎます。自動で経理の明細の文言は、備考が空の行だけ摘要にします。"
            "変換先に取引先の列があっても摘要に入れます。摘要が長すぎる（全角32文字を超える）仕訳は止まります")
        self.carry_description_box.toggled.connect(lambda _checked: self._refresh())
        fixes_row.addWidget(self.carry_description_box)
        fixes_row.addStretch(1)
        layout.addLayout(fixes_row)
        self.hint = ui.WrappingLabel("")
        self.hint.setObjectName("muted")
        layout.addWidget(self.hint)

        steps = QHBoxLayout()
        self.check_button = ui.make_button(
            CHECK_LABEL,
            description="元のファイルを選ぶと自動で読みます（もう一度見るときに押します）。元のファイルを読むだけで、何件変換できそうか・決める必要がある科目・止まる理由を表示します。"
                        "ファイルは作りません")
        self.check_button.clicked.connect(self._check)
        steps.addWidget(self.check_button)
        # 画面で決める（おすすめ）: ① 表を出す → ② 取り込むファイルを作る。Excel で記入する道は番号なしで別の行に分ける
        self.decide_button = ui.make_button(
            STEP1_LABEL, "primary",
            description="元のファイルの科目を表にします。変換先の科目をプルダウンで選び、そのまま変換できます（Excel は不要です）")
        self.decide_button.clicked.connect(self._show_choices)
        self.convert_choices_button = ui.make_button(
            step2_label("変換先"),
            description="表で選んだ内容で取込用CSVを作ります。選んでいない科目の仕訳は止まります（自動では決めません）")
        self.convert_choices_button.clicked.connect(self._convert_choices)
        self.convert_choices_button.setEnabled(False)
        self.partial_button = ui.make_button(
            PARTIAL_LABEL,
            description="止まった仕訳を除いて、変換できる仕訳だけの取込用CSVを保存します。止まった仕訳の一覧も横に保存します")
        self.partial_button.clicked.connect(self._save_partial)
        self.partial_button.setEnabled(False)
        self.sheet_button = ui.make_button(
            "確認シートを作る…",
            description="元のファイルの科目を一覧にし、候補を添えた確認シート（CSV）を保存します。Excel で記入するときに使います")
        self.sheet_button.clicked.connect(self._make_sheet)
        self.convert_button = ui.make_button(
            "記入したシートで変換する…",
            description="記入済みの確認シートを選び、取込用CSVを作ります。止まった仕訳があればファイルは作りません")
        self.convert_button.clicked.connect(self._convert)
        for button in (self.check_button, self.decide_button, self.convert_choices_button, self.partial_button,
                       self.sheet_button, self.convert_button):
            # 狭い画面や拡大表示でも、ボタンの文字が切れないようにする
            button.setMinimumWidth(button.sizeHint().width())
        steps.addStretch(1)
        layout.addLayout(steps)
        choose_steps = QHBoxLayout()
        choose_steps.addWidget(self.decide_button)
        choose_steps.addWidget(self.convert_choices_button)
        choose_steps.addWidget(self.partial_button)
        choose_steps.addStretch(1)
        layout.addLayout(choose_steps)
        excel_steps = QHBoxLayout()
        excel_label = QLabel("Excel で記入したいとき:")
        excel_label.setObjectName("muted")
        excel_steps.addWidget(excel_label)
        excel_steps.addWidget(self.sheet_button)
        excel_steps.addWidget(self.convert_button)
        excel_steps.addStretch(1)
        layout.addLayout(excel_steps)

        self.choices_note = ui.WrappingLabel(
            "候補は、名前の近さと以前に確定した内容から決まった規則で出しています（AI は使いません）。選ぶまでは空欄で、"
            "空欄の科目の仕訳は変換されずに止まります。科目を選んでも、税区分は元のまま変わりません。")
        self.choices_note.setObjectName("muted")
        self.choices_note.setVisible(False)
        layout.addWidget(self.choices_note)
        self.choices_table = QTableWidget(0, 5)
        self.choices_table.setAccessibleName("科目の対応を決める表")
        self.choices_table.setHorizontalHeaderLabels(
            ["元の科目", "行数", "元の税区分（変わりません）", "変換先の科目", "元の科目名を摘要に残す"])
        self.choices_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.choices_table.horizontalHeader().setStretchLastSection(True)
        self.choices_table.verticalHeader().setVisible(False)
        self.choices_table.setMinimumHeight(200)
        self.choices_table.setVisible(False)
        layout.addWidget(self.choices_table)
        self.choices_sheet: str | None = None
        self.choices_lead = ""
        self.choices_rows: list[sc.SheetRow] = []
        self.choice_widgets: list[tuple[QComboBox, QCheckBox]] = []
        self.message = ui.MessageBar()
        layout.addWidget(self.message)
        self.saved_folder: Path | None = None
        self.open_folder_button = ui.make_button("保存したフォルダを開く", description="保存したファイルのあるフォルダを開きます")
        self.open_folder_button.clicked.connect(lambda _checked=False: self._open_saved_folder())
        self.open_folder_button.setVisible(False)
        # 取込前チェック表（A4 1枚・印刷用）: JDL に取り込むファイルを保存したあとだけ。押したときに作って開く
        self.check_sheet_button = ui.make_button(
            "JDLと見比べる確認表を作る（印刷用）",
            description="保存したファイルの仕訳の数・貸借の合計・税区分ごとの金額を1枚にまとめ、JDL の集計と見比べる欄をつけます"
                        "（保存したファイルと同じフォルダに作ります。外へは送りません）")
        self.check_sheet_button.clicked.connect(lambda _checked=False: self._make_check_sheet())
        self.check_sheet_button.setVisible(False)
        self.saved_output: Path | None = None
        self.saved_stopped: tuple[tuple[str, int], ...] = ()
        self.new_account_names: tuple[str, ...] | None = None
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.open_folder_button)
        folder_row.addWidget(self.check_sheet_button)
        folder_row.addStretch(1)
        layout.addLayout(folder_row)
        self.suggested_fixes: tuple[str, ...] = ()
        self.retry_sheet_text = ""
        self.fix_retry_button = ui.make_button("摘要の形式だけ直して、もう一度変換する", "primary")
        self.fix_retry_button.clicked.connect(lambda _checked=False: self._retry_with_fixes())
        self.fix_retry_button.setVisible(False)
        layout.addWidget(self.fix_retry_button)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName("変換結果")
        self.report.setPlaceholderText("変換の結果（件数・止まった理由・次にやること）がここに表示されます。")
        self.report.setMinimumHeight(220)
        layout.addWidget(self.report, 1)
        # 結果が出たら、下へスクロールしなくても見えるようにする（メッセージと結果の先頭まで動かす）
        # 保存の窓を閉じた直後は画面の高さが変わり続けるので、少し待ってからもう一度合わせる
        self.report.textChanged.connect(self._reveal_soon)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = ui.make_button("閉じる")
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.close_button)
        outer.addLayout(buttons)
        for combo in (self.source_combo, self.target_combo, self.jdl_method_combo, self.jdl_rounding_combo,
                      self.jdl_company_combo, self.jdl_category_combo,
                      self.mf_rounding_combo):
            combo.currentIndexChanged.connect(lambda _index: self._settings_changed())
        self._refresh()
        ui.fit_to_screen(self, 860, 720)

    @staticmethod
    def _row(label: QLabel, button) -> QWidget:
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        label.setWordWrap(True)
        row.addWidget(label, 1)
        row.addWidget(button)
        return widget

    # ------------------------------------------------------------------ state
    @property
    def source(self) -> str:
        return self.source_combo.currentData()

    @property
    def target(self) -> str:
        return self.target_combo.currentData()

    @property
    def uses_jdl(self) -> bool:
        """JDL の控除方式を聞くか（入力元が JDL、または変換先が簡易課税でない JDL の会社）."""
        if self.source == "jdl":
            return True
        return self.target == "jdl" and not self.simplified_company

    def missing(self, *, for_convert: bool) -> list[str]:
        """まだ足りない入力（画面に出す文）."""
        items = []
        if self.source_path is None:
            items.append("元のファイル")
        if self.accounts_path is None:
            items.append("変換先の科目一覧")
        if self.uses_jdl and self.jdl_method_combo.currentData() is None:
            items.append("JDL の控除方式")
        if for_convert and self.target == "jdl" and self.jdl_rounding_combo.currentData() is None:
            items.append("JDL の端数処理")
        if for_convert and self.target == "jdl" and self.jdl_company_combo.currentData() is None:
            items.append("JDL の経理・課税方式")
        if for_convert and self.individual_company and not self.jdl_individual_box.isChecked():
            items.append("JDL の用途区分の確認")
        if for_convert and self.simplified_company and self.jdl_category_combo.currentData() is None:
            items.append("JDL の主たる事業区分")
        if for_convert and self.target == "mf" and self.mf_rounding_combo.currentData() is None:
            items.append("MF の端数処理")
        return items

    @property
    def individual_company(self) -> bool:
        """変換先が個別対応方式の JDL の会社（簡易課税でない）."""
        return (self.target == "jdl" and not self.simplified_company
                and self.jdl_method_combo.currentData() == jc.jdi.INDIVIDUAL)

    @property
    def simplified_company(self) -> bool:
        combo = getattr(self, "jdl_company_combo", None)
        return self.target == "jdl" and combo is not None and combo.currentData() in jc.JDL_SIMPLIFIED_COMPANIES

    def blocked_reason(self) -> str:
        """設定の組み合わせだけで先に進めない理由（なければ空）。押してから止まるより、選んだ時点で知らせる."""
        if self.source and self.source == self.target:
            return "入力元と変換先が同じソフトです。変換先を選び直してください。"
        if self.target == "jdl" and self.jdl_company_combo.currentData() is not None:
            if self.simplified_company and self.jdl_category_combo.currentData() is None:
                return ""  # まだ選んでいない欄として案内する
            try:
                jc.check_jdl_company(jc.ConversionRequest(
                    source=self.source, target="jdl", source_path=Path("."), target_accounts=(),
                    jdl_company=self.jdl_company_combo.currentData(),
                    jdl_simplified_category=self.jdl_category_combo.currentData()))
            except jc.JournalConversionError as error:
                return str(error)
        return ""

    def _settings_changed(self) -> None:
        """設定を変えたら、前の結果は消し（別の設定の結果を残さない）、選べていれば中身を見直す."""
        self._refresh()
        self.message.clear_message()
        self.report.clear()
        self.open_folder_button.setVisible(False)
        self.check_sheet_button.setVisible(False)
        self.partial_button.setEnabled(False)
        self.fix_retry_button.setVisible(False)
        reason = self.blocked_reason()
        if reason:
            self.message.show_message("warning", reason)
            # お知らせはボタンの下にあるので、画面の外なら見える位置まで動かす
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.message, 0, 16))
            return
        self._auto_check()

    def _refresh(self) -> None:
        self.jdl_method_combo.setEnabled(self.uses_jdl)
        self.jdl_rounding_combo.setEnabled(self.target == "jdl")
        if getattr(self, "jdl_company_combo", None) is not None:
            self.jdl_company_combo.setEnabled(self.target == "jdl")
            self.jdl_category_combo.setEnabled(self.simplified_company)
        if getattr(self, "jdl_individual_box", None) is not None:
            self.jdl_individual_box.setEnabled(self.individual_company)
        self.mf_rounding_combo.setEnabled(self.target == "mf")
        if getattr(self, "drop_reference_box", None) is not None:
            self.drop_reference_box.setEnabled(self.source == "freee")
        if getattr(self, "carry_description_box", None) is not None:
            self.carry_description_box.setEnabled(self.source == "freee")
        sheet_missing = self.missing(for_convert=False)
        convert_missing = self.missing(for_convert=True)
        self.sheet_button.setEnabled(not sheet_missing)
        self.decide_button.setEnabled(not convert_missing)
        # 入力が変わったら、前に出した表は使わない（もう一度 ① から）
        if getattr(self, "choices_table", None) is not None and self.choices_sheet is not None:
            self.choices_sheet = None
            self.choices_table.setRowCount(0)
            self.choices_table.setVisible(False)
            self.choices_note.setVisible(False)
            self.convert_choices_button.setEnabled(False)
        check_missing = [item for item in convert_missing if item != "変換先の科目一覧"]
        self.check_button.setEnabled(not check_missing)
        label = jc.TARGETS.get(self.target or "", "変換先")
        self.convert_choices_button.setText(step2_label(label))
        self.convert_choices_button.setMinimumWidth(self.convert_choices_button.sizeHint().width())
        self.convert_button.setEnabled(not convert_missing)
        if getattr(self, "jdl_company_combo", None) is not None and self.blocked_reason():
            for button in (self.sheet_button, self.decide_button, self.check_button, self.convert_button):
                button.setEnabled(False)  # 理由はお知らせに出す
        hints = []
        if convert_missing:
            hints.append("まだ選ばれていないもの: " + "、".join(convert_missing))
        if self.uses_jdl:
            hints.append(JDL_METHOD_NOTE)
        if self.target == "jdl":
            hints.append(JDL_ROUNDING_NOTE)
        if self.target == "mf":
            hints.append(MF_ROUNDING_NOTE)
        self.hint.setText("\n".join(hints))

    def request(self, *, accounts_optional: bool = False) -> jc.ConversionRequest:
        assert self.source_path is not None and (accounts_optional or self.accounts_path is not None)
        return jc.ConversionRequest(
            source=self.source,
            target=self.target,
            source_path=self.source_path,
            target_accounts=jc.read_account_list(self.accounts_path) if self.accounts_path is not None else (),
            jdl_tax_method=self.jdl_method_combo.currentData(),
            mf_rounding=self.mf_rounding_combo.currentData(),
            jdl_rounding=self.jdl_rounding_combo.currentData(),
            jdl_company=self.jdl_company_combo.currentData(),
            jdl_simplified_category=self.jdl_category_combo.currentData(),
            jdl_individual_confirmed=self.individual_company and self.jdl_individual_box.isChecked(),
            format_fixes=frozenset(fix for fix, box in self.fix_boxes.items() if box.isChecked()),
            drop_freee_reference=self.source == "freee" and self.drop_reference_box.isChecked(),
            carry_freee_description=self.source == "freee" and self.carry_description_box.isChecked(),
        )

    def _reveal_soon(self) -> None:
        # 保存の窓を閉じた直後や、お知らせが長くなった直後は画面の高さが変わり続けるので、少し待ってからもう一度合わせる
        QTimer.singleShot(0, self._reveal_result)
        QTimer.singleShot(200, self._reveal_result)

    def _reveal_result(self) -> None:
        if not self.report.toPlainText():
            return
        # お知らせ枠を画面の上端に合わせ、その下の結果をできるだけ多く見せる
        top = self.message.mapTo(self.scroll.widget(), self.message.rect().topLeft()).y()
        self.scroll.verticalScrollBar().setValue(max(0, top - 8))

    # ------------------------------------------------------------------ file choices (tests replace these)
    def start_folder(self) -> Path:
        """開く・保存の最初のフォルダ: 元のファイルのフォルダ、なければ「ドキュメント」（アプリを置いたフォルダにしない）."""
        if self.source_path is not None:
            return self.source_path.parent
        documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        return Path(documents) if documents else Path.home()

    def suggested_name(self, caption: str, suffix: str) -> str:
        """保存の名前の候補（例: 仕訳帳_JDL取込用.csv）。同じ名前があれば保存しないので、上書きにはならない."""
        stem = self.source_path.stem if self.source_path is not None else "仕訳"
        if "確認シート" in caption:
            return self._unused_name(f"{stem}_科目対応シート", suffix)
        short = jc.TARGETS.get(self.target_combo.currentData() or "", "")
        partial = "_変換できる分" if "変換できる分だけ" in caption else ""
        return self._unused_name(f"{stem}_{short}取込用{partial}", suffix)

    def _unused_name(self, base: str, suffix: str) -> str:
        """同じ名前がもうあれば「_2」「_3」…を付ける（2回目の保存で同じ名前を出さない）."""
        folder = self.start_folder()
        name, number = f"{base}{suffix}", 2
        while (folder / name).exists() and number < 100:
            name, number = f"{base}_{number}{suffix}", number + 1
        return name

    def ask_open(self, caption: str, file_filter: str) -> Path | None:
        chosen, _ = QFileDialog.getOpenFileName(self, caption, str(self.start_folder()), file_filter)
        return Path(chosen) if chosen else None

    def ask_save(self, caption: str, file_filter: str, suffix: str) -> Path | None:
        start = self.start_folder() / self.suggested_name(caption, suffix)
        path, existing = choose_new_file(self, caption, file_filter, suffix=suffix, start=str(start))
        if path is not None and existing:
            self.message.show_message("warning", f"同じ名前のファイルがあるため保存しません。別の名前にしてください: {path.name}")
            return None
        return path

    def _choose_source(self) -> None:
        path = self.ask_open("変換する仕訳のファイルを選択", "仕訳ファイル (*.txt *.csv);;All files (*)")
        if path is not None:
            self.source_path = path
            self.source_label.setText(path.name)
            self._refresh()
            self._auto_check()

    def _choose_previous(self) -> None:
        path = self.ask_open("同じ顧問先の前回の確定シートを選択", "CSV (*.csv);;All files (*)")
        if path is not None:
            self.previous_path = path
            self.previous_label.setText(path.name)

    def _choose_already(self) -> None:
        path = self.ask_open("前回の「出力済み仕訳」の記録を選択", "出力済み仕訳の記録 (*.txt);;All files (*)")
        if path is not None:
            self.already_paths.append(path)
            self.already_label.setText("、".join(item.name for item in self.already_paths))

    def _choose_accounts(self) -> None:
        path = self.ask_open("変換先の科目一覧を選択", "テキスト (*.txt *.csv);;All files (*)")
        if path is not None:
            self.accounts_path = path
            self.accounts_label.setText(path.name)
            self._refresh()
            self._auto_check()

    # ------------------------------------------------------------------ actions
    def _make_sheet(self) -> None:
        self.message.clear_message()
        try:
            request = self.request()
            previous, remembered = self._previous_sheet()
            text = jc.build_sheet(request, previous)
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"確認シートを作れませんでした。ファイルは作っていません。\n{error}")
            return
        path = self.ask_save("科目対応の確認シートを保存", "CSV (*.csv)", ".csv")
        if path is None:
            return
        try:
            jc.write_new_file(path, text, bom=True)
        except (OSError, FileExistsError) as error:
            self.message.show_message("error", f"保存できませんでした: {error}")
            return
        summary = jc.summarize_sheet(text)
        carried = f"、前回から引き継ぎ {summary.carried_over} 科目" if previous is not None else ""
        new = ""
        if remembered:
            undecided = cm.undecided_accounts(text)
            self.new_account_names = undecided.names
            new = f"\n顧問先「{self.client_name}」の前回の対応を使いました。" + undecided.render()
            self.report.setPlainText(new.strip())
        self.message.show_message(
            "success",
            f"確認シートを保存しました: {path.name}（{summary.accounts} 科目{carried}、確認が要る {summary.to_confirm} 科目）{new}\n"
            "Excel で開き「確定する科目」を記入して保存してから、「記入したシートで変換する…」で変換してください。候補は提案で、確定ではありません。",
        )

    def _convert(self) -> None:
        self.message.clear_message()
        sheet = self.ask_open("記入済みの科目対応シートを選択", "CSV (*.csv);;All files (*)")
        if sheet is None:
            return
        try:
            sheet_text = jc.read_text(sheet)
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"変換できませんでした。ファイルは作っていません。\n{error}")
            return
        self._run_conversion(sheet_text)

    def _run_conversion(self, sheet_text: str) -> None:
        """確定したシート（ファイルでも画面で決めたものでも同じ）で変換し、保存まで進める."""
        self.partial_button.setEnabled(False)
        self.fix_retry_button.setVisible(False)
        self.open_folder_button.setVisible(False)
        self.check_sheet_button.setVisible(False)
        self.saved_stopped = ()
        self.suggested_fixes = ()
        try:
            already: frozenset[str] = frozenset()
            for record in self.already_paths:
                already |= jc.read_output_ids(record)
            request = self.request()
            result = jc.convert(request, sheet_text, already_output=already)
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"変換できませんでした。ファイルは作っていません。\n{error}")
            return
        self.last_result = result
        self.last_sheet_text = sheet_text
        self.report.setPlainText(result.summary() + "\n\n" + result.report)
        if not result.complete:
            self.partial_button.setEnabled(result.partial_text is not None)
            more = ("「変換できる分だけ保存…」で、変換できる仕訳だけを先に保存できます（止まった仕訳の一覧も一緒に保存します）。"
                    if result.partial_text is not None else "")
            fix_note = self._offer_fixes(request, sheet_text, already)
            self.message.show_message(
                "warning",
                f"{result.summary()}。すべてを1つのファイルにはしていません。{more}\n"
                "止まった仕訳は、下の「次にやること」を確認してください。" + fix_note,
            )
            self._reveal_soon()
            return
        label = jc.TARGETS[self.target]
        path = self.ask_save(f"{label} 取込用CSVを保存", "CSV (*.csv)", ".csv")
        if path is None:
            self.message.show_message("info", "すべての仕訳を変換できます。保存はしていません。")
            self._reveal_soon()
            return
        try:
            jc.write_output(path, result)
        except (OSError, FileExistsError, ValueError) as error:
            self.message.show_message("error", f"保存できませんでした: {error}")
            return
        self._show_saved(path, f"保存しました: {path.name}（{result.total} 仕訳）", result.total,
                         [jc.IMPORT_SETTINGS[self.target], self._fixed_note(result), self._remember()])

    def _show_saved(self, path: Path, lead: str, journals: int, details: list[str]) -> None:
        """保存のあとのお知らせは3行（保存した・次にやること・済んだ件数）。くわしい内容は下の結果の欄の先頭に出す."""
        work = self._work_saved(journals).strip().splitlines()
        lines = [lead, NEXT_STEP[self.target]] + work[:1]
        fixed = self._fixed_note(self.last_result) if self.last_result is not None else ""
        if fixed:  # 摘要を直したことは、選んだ人にも必ず見えるようにお知らせに残す
            lines.append(fixed.strip())
            details = [text for text in details if text != fixed]
        category = self.last_result.business_category_note if self.last_result is not None else ""
        if category:  # 簡易課税の事業区分・個別対応方式の用途区分は税務の判断に関わるので、お知らせに必ず出す
            lines.append(category)
        more = [text.strip() for text in details + work[1:] if text and text.strip()]
        self.saved_folder = path.parent
        self.saved_output = path
        self.open_folder_button.setVisible(True)
        self.check_sheet_button.setVisible(self.target == "jdl")
        if more:
            lines.append("くわしい内容（取込の設定など）は下の結果の欄にあります。")
            self.report.setPlainText("■ 保存のくわしい内容\n" + "\n".join(more) + "\n\n" + self.report.toPlainText())
        self.message.show_message("success", "\n".join(lines))
        self._reveal_soon()

    def _make_check_sheet(self) -> None:
        if self.saved_output is None:
            return
        source = jc.SOURCES.get(self.source, ("", self.source))[1].split("（")[0]
        data = ics.CheckSheetInput(
            self.saved_output, f"{source} → {jc.TARGETS[self.target]}", client=self.client_name,
            new_accounts=self.new_account_names, stopped=self.saved_stopped,
            notes=(self.last_result.business_category_note,) if self.last_result is not None else ())
        try:
            path = ics.write_sheet(data)
        except (OSError, ValueError, UnicodeDecodeError) as error:
            self.message.show_message("error", f"確認表を作れませんでした: {error}")
            return
        self.message.show_message(
            "success", f"JDLと見比べる確認表を作りました: {path.name}（保存したファイルと同じフォルダ）。"
                       "ブラウザで開くので、印刷して JDL の集計と見比べてください。")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_saved_folder(self) -> None:
        if self.saved_folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.saved_folder)))

    def _save_partial(self) -> None:
        result = self.last_result
        if result is None or result.partial_text is None:
            return
        label = jc.TARGETS[self.target]
        path = self.ask_save(f"{label} 取込用CSV（変換できる分だけ）を保存", "CSV (*.csv)", ".csv")
        if path is None:
            return
        try:
            stopped, ids = jc.write_partial(path, result)
        except (OSError, FileExistsError, ValueError) as error:
            self.message.show_message("error", f"保存できませんでした。ファイルは作っていません。\n{error}")
            return
        self.partial_button.setEnabled(False)
        self.saved_stopped = ics.stopped_reasons(result.stopped_csv)
        self._show_saved(
            path, f"変換できる {result.ready} 仕訳だけを保存しました: {path.name}（止まった {result.stopped} 仕訳の一覧: {stopped.name}）",
            result.ready,
            [f"止まった仕訳を直したら、「前回の出力の記録を選ぶ…」で {ids.name} を選んで変換し直すと、残りの仕訳だけが出ます。",
             jc.IMPORT_SETTINGS[self.target], self._fixed_note(result), self._remember()])

    # ------------------------------------------------------------------ 顧問先ごとの記憶
    @property
    def client_name(self) -> str:
        return self.client_combo.currentText().strip()

    def _previous_sheet(self) -> tuple[str | None, bool]:
        """前回の確定シート: 選んだファイルがあればそれ、なければ顧問先名で覚えているもの（ある場合）."""
        if self.previous_path is not None:
            return jc.read_text(self.previous_path), False
        if not self.client_name:
            return None, False
        remembered = self.memory.load(self.client_name, self.source, self.target)
        return remembered, remembered is not None

    def _remember(self) -> str:
        """保存できた変換に使った確定シートを、顧問先ごとに覚える（顧問先名があるときだけ）."""
        if not self.client_name or self.last_sheet_text is None:
            return ""
        try:
            self.memory.save(self.client_name, self.source, self.target, self.last_sheet_text)
        except (ValueError, OSError) as error:
            return f"\n科目対応を覚えられませんでした（変換結果には影響しません）: {error}"
        if self.client_combo.findText(self.client_name) < 0:
            self.client_combo.addItem(self.client_name)
        return f"\n顧問先「{self.client_name}」の科目対応を覚えました。次回は自動で引き継ぎ、新しく出た科目だけ確認すれば済みます。"

    # ------------------------------------------------------------------ 画面で決める
    KEEP_DEFAULT_KEY = "journal_conversion/keep_name_default"

    def keep_default(self) -> bool:
        """「元の科目名を摘要に残す」の最初の状態（前回この画面で使った状態を覚える）."""
        from .review_layout import app_settings

        return str(app_settings().value(self.KEEP_DEFAULT_KEY, "true")).lower() == "true"

    def _remember_keep_default(self, value: bool) -> None:
        from .review_layout import app_settings

        app_settings().setValue(self.KEEP_DEFAULT_KEY, "true" if value else "false")

    NEW_ITEM = "（新しく作る）"

    def _show_choices(self) -> None:
        self.message.clear_message()
        try:
            request = self.request()
            previous, remembered = self._previous_sheet()
            text = jc.build_sheet(request, previous)
            usage = sc.tax_usage(jc.load_entries(request))
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"科目の表を作れませんでした。ファイルは作っていません。\n{error}")
            return
        targets = list(request.target_accounts)
        allow_new = self.target == "freee"
        keep_default = self.keep_default()
        self.choices_sheet = text
        self.choices_rows = sc.read_rows(text)
        self.choice_widgets = []
        table = self.choices_table
        table.setRowCount(len(self.choices_rows))
        for position, row in enumerate(self.choices_rows):
            table.setItem(position, 0, QTableWidgetItem(row.label))
            table.setItem(position, 1, QTableWidgetItem(row.count))
            table.setItem(position, 2, QTableWidgetItem(usage.get((row.source, row.source_sub), "")))
            combo = WheelSafeComboBox()
            combo.setAccessibleName(f"{row.label} の変換先の科目")
            combo.addItem("（選んでください）", "")
            listed = [name for name in row.candidates if name in targets]
            for name in listed:
                combo.addItem(f"候補: {name}", name)
            for name in targets:
                if name not in listed:
                    combo.addItem(name, name)
            if allow_new:
                combo.addItem(self.NEW_ITEM, self.NEW_ITEM)
            if row.create_new:
                combo.setCurrentIndex(combo.findData(self.NEW_ITEM))
            elif row.target:
                combo.setCurrentIndex(max(combo.findData(row.target), 0))
            # 文字が切れないよう、いちばん長い項目の幅に合わせる（長すぎる名前は 30 文字で止める）
            # 全角の文字は平均の文字幅より広いので、実際の文字の幅で測る（長すぎる名前は 30 文字分で止める）
            metrics = combo.fontMetrics()
            widest = max((metrics.horizontalAdvance(combo.itemText(i)[:30]) for i in range(combo.count())), default=0)
            combo.setMinimumWidth(widest + 64)  # ▼・枠・余白の分（全角の括弧が切れないよう広めに）
            combo.currentIndexChanged.connect(lambda _index: self._show_undecided())
            keep = QCheckBox()
            keep.setAccessibleName(f"{row.label} の元の科目名を摘要に残す")
            keep.setChecked(row.keep_name if row.decided else keep_default)
            keep.toggled.connect(self._remember_keep_default)
            keep_cell = QWidget()  # チェックを列の中央に置き、行からはみ出さないようにする
            keep_layout = QHBoxLayout(keep_cell)
            keep_layout.setContentsMargins(0, 0, 0, 0)
            keep_layout.addWidget(keep, 0, Qt.AlignmentFlag.AlignCenter)
            table.setCellWidget(position, 3, combo)
            table.setCellWidget(position, 4, keep_cell)
            self.choice_widgets.append((combo, keep))
        # プルダウンが上下の行に重ならないよう、行の高さをプルダウンに合わせる。列の幅はプルダウンの文字に合わせる
        table.resizeColumnsToContents()
        if self.choice_widgets:
            header = table.horizontalHeader()
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(3, max(combo.minimumWidth() for combo, _keep in self.choice_widgets) + 8)
        for position, (combo, _keep) in enumerate(self.choice_widgets):
            table.setRowHeight(position, max(table.rowHeight(position), combo.sizeHint().height() + 8))
        table.setVisible(True)
        self.choices_note.setVisible(True)
        self.convert_choices_button.setEnabled(True)
        undecided = cm.undecided_accounts(text)
        self.new_account_names = undecided.names if remembered else None
        self.choices_lead = (f"顧問先「{self.client_name}」の前回の対応を使いました。" + undecided.render()
                             if remembered else "")
        self._show_undecided()
        # 表の下のお知らせ（まだ決まっていない科目の数）が画面の下で切れないようにする
        QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.message, 0, 16))

    def undecided_count(self) -> int:
        return sum(1 for combo, _keep in self.choice_widgets if not combo.currentData())

    def _show_undecided(self) -> None:
        """科目を選ぶたびに「まだ決まっていない科目」の数を数え直す."""
        left = self.undecided_count()
        lead = self.choices_lead + ("\n" if self.choices_lead else "")
        if left:
            text = (f"{lead}{len(self.choices_rows)} 科目のうち、まだ決まっていない科目は {left} 件です。"
                    "\n変換先の科目を選んで「" + self.convert_choices_button.text() + "」を押してください。")
        else:
            text = f"{lead}すべての科目が決まりました。「{self.convert_choices_button.text()}」を押してください。"
        self.message.show_message("info", text)

    def current_choices_sheet(self) -> str:
        assert self.choices_sheet is not None
        choices = {}
        for row, (combo, keep) in zip(self.choices_rows, self.choice_widgets):
            value = combo.currentData() or ""
            choices[row.index] = sc.Choice(
                target="" if value == self.NEW_ITEM else value,
                keep_name=keep.isChecked(),
                create_new=value == self.NEW_ITEM,
            )
        return sc.apply_choices(
            self.choices_sheet, choices, self.request().target_accounts, allow_new=self.target == "freee")

    def _convert_choices(self) -> None:
        self.message.clear_message()
        if self.choices_sheet is None:
            return
        try:
            text = self.current_choices_sheet()
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"変換できませんでした。ファイルは作っていません。\n{error}")
            return
        self._run_conversion(text)

    # ------------------------------------------------------------------ 止まった仕訳をこの画面で直す
    def _offer_fixes(self, request, sheet_text: str, already: frozenset) -> str:
        """摘要の形式だけで止まった仕訳があれば、直して変換し直すボタンを出す（読むだけ。まだ何も直さない）."""
        try:
            fixes, gained = ff.suggest_fixes(request, sheet_text, already_output=already)
        except (ValueError, OSError):
            return ""
        if not fixes:
            return ""
        self.suggested_fixes = fixes
        self.retry_sheet_text = sheet_text
        labels = "・".join(ff.FIX_LABELS[fix] for fix in fixes)
        self.fix_retry_button.setText(f"摘要の形式だけ直して、もう一度変換する（{gained}件が変換できるようになります）")
        self.fix_retry_button.setToolTip(
            f"{labels}。金額・税・科目は変えません。元の摘要は出力と一緒に「_摘要を直した行.csv」に残します")
        self.fix_retry_button.setVisible(True)
        return f"\nこのうち {gained} 件は、摘要の形式（{labels}）を直せば変換できます。下のボタンで直して変換し直せます。"

    @staticmethod
    def _fixed_note(result) -> str:
        if not result.format_changes:
            return ""
        journals = len({change.entry_id for change in result.format_changes})
        return (f"\n摘要を直した仕訳 {journals} 件（元の摘要は「{jc.CHANGES_SUFFIX.lstrip('_')}」に残しています。"
                "一覧は下の結果にあります）")

    def _retry_with_fixes(self) -> None:
        for fix in self.suggested_fixes:
            self.fix_boxes[fix].setChecked(True)
        self._run_conversion(self.retry_sheet_text)

    def _merged_accounts(self) -> int:
        """今回のシートで、変換先の科目一覧にある「名前が違う科目」にまとめた科目の数（新しく作る科目は数えない）."""
        if self.last_sheet_text is None or self.accounts_path is None:
            return 0
        try:
            known = set(jc.read_account_list(self.accounts_path))
        except (ValueError, OSError):
            return 0
        rows = list(csv.reader(io.StringIO(self.last_sheet_text.lstrip("\ufeff"))))[1:]
        return ws.merged_count((row[0], row[9]) for row in rows if len(row) > 9 and row[9].strip() in known)

    def _work_saved(self, journals: int) -> str:
        text = ws.record_and_message(
            f"{self.source}→{self.target}", journals, log=self.work_log, merged_accounts=self._merged_accounts())
        return "\n" + text if text else ""

    def _check(self) -> None:
        """読むだけ。ファイルは作らない."""
        self.message.clear_message()
        try:
            request = self.request(accounts_optional=True)
            result = cc.check(request, self.screen_decisions(request))
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"変換チェックができませんでした。\n{error}")
            return
        self.last_check = result
        self.report.setPlainText(result.render())
        note = "" if self.accounts_path is not None else "（変換先の科目一覧を選ぶと、同じ名前の科目を数えます）"
        self.message.show_message("info", check_message(result, note))
        self._reveal_soon()

    def _auto_check(self) -> None:
        """元のファイルを選んだら、中身を自動で見る（読むだけ。設定が足りなければ何もしない）."""
        if self.source_path is not None and self.check_button.isEnabled() and not self.blocked_reason():
            self._check()

    def screen_decisions(self, request: jc.ConversionRequest) -> dict:
        """画面の表で選んだ科目（表を出していなければ空）。変換と同じ読み方をする."""
        if self.choices_sheet is None or not self.choice_widgets or self.choices_table.isHidden():
            return {}
        return jc.confirmed_accounts(request, self.current_choices_sheet())

    # ------------------------------------------------------------------ sample (架空データ)
    def sample_folder(self) -> Path:
        """サンプルを作る空の一時フォルダ（テストは置き換える）."""
        import tempfile

        return Path(tempfile.mkdtemp(prefix="仕訳コンバーター_サンプル_"))

    def run_sample(self) -> None:
        """架空の顧問先の JDL 仕訳を、事務所の freee の取込用CSVにするまでを一度に行う（一時フォルダだけに書く）."""
        self.message.clear_message()
        try:
            paths, result, output = sd.run_sample(self.sample_folder())
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"サンプルを作れませんでした。\n{error}")
            return
        self.select_choices(paths)
        self.last_result = result
        self.report.setPlainText(
            f"【サンプル（架空データ）】{sd.SAMPLE_CLIENT} の JDL の仕訳を、事務所の freee の取込用ファイルにしました。\n"
            "顧問先が独自に作った「社長車両費」は、事務所の「車両費」にまとめ、元の名前を摘要の先頭に残しています。\n"
            "サンプルでは科目の対応をこちらで記入しました。お手元のデータでは、確認シートに人が記入します。\n\n"
            + result.summary() + "\n\n" + result.report
        )
        self.message.show_message(
            "success",
            f"サンプルを最後まで変換しました（{result.summary()}）。\n"
            f"作ったファイルは一時フォルダにあります: {paths.folder}\n"
            f"freee 取込用: {output.name}　科目対応シート: {paths.sheet.name}",
        )

    def select_choices(self, paths: "sd.SamplePaths") -> None:
        self.source_combo.setCurrentIndex(self.source_combo.findData(paths.request.source))
        self.target_combo.setCurrentIndex(self.target_combo.findData(paths.request.target))
        self.jdl_method_combo.setCurrentIndex(self.jdl_method_combo.findData(paths.request.jdl_tax_method))
        self.source_path, self.accounts_path = paths.source, paths.accounts
        self.source_label.setText(paths.source.name)
        self.accounts_label.setText(paths.accounts.name)
        self._refresh()
