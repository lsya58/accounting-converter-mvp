"""JDL に科目・補助を追加する準備と、追加後の照合（画面版）.

application.jdl_account_registration を画面から使う。変換エンジン・会社設定・承認には触れない。
JDL には科目のファイル取込がないため、追加そのものは担当者が JDL の画面で行う。この画面がするのは次の3つだけ:

1. 確定した科目対応シートと、追加前の科目一覧PDF（JDL の「科目印刷」）から、追加の予定表（下書き）を作る
2. 人が確かめた予定表から、JDL での入力手順書を作る（予定表に問題があれば作らない）
3. 追加後の科目一覧PDFと比べ、予定どおりのものだけが増えたかを照合する（PASS / FAIL）

作るファイルは予定表と手順書だけ。どちらも既存のファイルは上書きしない。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget,
)

from accounting_converter.application import jdl_account_registration as reg
from accounting_converter.application.jdl_master_observation import JdlMasterObservation

from . import components as ui
from .file_dialogs import choose_new_file

TITLE = "JDL に科目・補助を追加する準備と照合"
NOTE = (
    "JDL には科目をファイルで登録する機能がありません。追加は JDL の「科目追加」「補助追加」で行います。\n"
    "この画面では、追加が必要なものの予定表と入力手順書を作り、追加した後に科目一覧PDFで照合します。\n"
    "変換の結果はこの画面の操作で変わりません（変換先の科目が完全に一致しなければ、変換は止まります）。"
)
PDF_HINT = "科目一覧PDFは、JDL の「科目印刷」で「Microsoft Print to PDF」を選んで保存します。"


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"文字コードを読めません: {path.name}")


def _write_new(path: Path, text: str) -> None:
    with path.open("x", encoding="utf-8-sig", newline="") as handle:  # "x": 既存のファイルは上書きしない
        handle.write(text)


class JdlAccountRegistrationDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("jdlAccountRegistrationDialog")
        self.setAccessibleName(TITLE)
        self.sheet_path: Path | None = None
        self.before_path: Path | None = None
        self.plan_path: Path | None = None
        self.last_check: reg.RegistrationCheck | None = None
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setSpacing(12)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        layout.addWidget(ui.ModeBanner("trial", "JDL・会社設定・承認・変換の結果は変更しません。"))
        note = ui.WrappingLabel(NOTE)
        note.setObjectName("muted")
        layout.addWidget(note)

        form = QFormLayout()
        self.sheet_label = QLabel("未選択")
        self.sheet_button = ui.make_button(
            "確定した科目対応シートを選ぶ…", description="「確定する科目」を記入済みの科目対応シート（CSV）を選びます（読むだけです）")
        self.sheet_button.clicked.connect(self._choose_sheet)
        self.before_label = QLabel("未選択")
        self.before_button = ui.make_button(
            "追加前の科目一覧PDFを選ぶ…", description="科目を追加する前に JDL の「科目印刷」で保存したPDFを選びます")
        self.before_button.clicked.connect(self._choose_before)
        self.plan_label = QLabel("未選択（① で保存すると自動で選ばれます）")
        self.plan_button = ui.make_button("予定表を選ぶ…", description="確かめた（必要なら直した）予定表（CSV）を選びます")
        self.plan_button.clicked.connect(self._choose_plan)
        form.addRow("科目対応シート", self._row(self.sheet_label, self.sheet_button))
        form.addRow("追加前の科目一覧PDF", self._row(self.before_label, self.before_button))
        form.addRow("予定表", self._row(self.plan_label, self.plan_button))
        layout.addLayout(form)
        pdf_hint = ui.WrappingLabel(PDF_HINT)
        pdf_hint.setObjectName("muted")
        layout.addWidget(pdf_hint)

        steps = QHBoxLayout()
        self.draft_button = ui.make_button(
            "① 予定表を作る…", description="科目対応シートのうち、JDL にまだ無い科目・補助を予定表（CSV）にします")
        self.draft_button.clicked.connect(self._draft)
        self.guide_button = ui.make_button(
            "② 入力手順書を作る…", description="予定表を確かめてから、JDL での入力手順書（テキスト）を作ります")
        self.guide_button.clicked.connect(self._guide)
        self.verify_button = ui.make_button(
            "③ 追加後のPDFで照合する…", "primary",
            description="追加した後の科目一覧PDFを選び、予定どおりのものだけが増えたかを確かめます")
        self.verify_button.clicked.connect(self._verify)
        for button in (self.draft_button, self.guide_button, self.verify_button):
            steps.addWidget(button)
        steps.addStretch(1)
        layout.addLayout(steps)
        self.message = ui.MessageBar()
        layout.addWidget(self.message)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName("予定表・手順書・照合の結果")
        self.report.setPlaceholderText("予定表の問題、入力手順書、照合の結果がここに表示されます。")
        self.report.setMinimumHeight(240)
        layout.addWidget(self.report, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.close_button = ui.make_button("閉じる")
        self.close_button.clicked.connect(self.accept)
        buttons.addWidget(self.close_button)
        outer.addLayout(buttons)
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

    def _refresh(self) -> None:
        self.draft_button.setEnabled(self.sheet_path is not None and self.before_path is not None)
        self.guide_button.setEnabled(self.plan_path is not None and self.before_path is not None)
        self.verify_button.setEnabled(self.plan_path is not None and self.before_path is not None)

    # ------------------------------------------------------------------ file access (tests replace these)
    def ask_open(self, caption: str, file_filter: str) -> Path | None:
        chosen, _ = QFileDialog.getOpenFileName(self, caption, "", file_filter)
        return Path(chosen) if chosen else None

    def ask_save(self, caption: str, file_filter: str, suffix: str) -> Path | None:
        path, existing = choose_new_file(self, caption, file_filter, suffix=suffix)
        if path is not None and existing:
            self.message.show_message("warning", f"同じ名前のファイルがあるため保存しません。別の名前にしてください: {path.name}")
            return None
        return path

    def read_master(self, pdf: Path) -> JdlMasterObservation:
        from accounting_converter.tools.jdl_account_registration import read_master

        return read_master(pdf)

    def _choose_sheet(self) -> None:
        path = self.ask_open("確定した科目対応シートを選択", "CSV (*.csv);;All files (*)")
        if path is not None:
            self.sheet_path = path
            self.sheet_label.setText(path.name)
            self._refresh()

    def _choose_before(self) -> None:
        path = self.ask_open("追加前の科目一覧PDFを選択", "PDF (*.pdf)")
        if path is not None:
            self.before_path = path
            self.before_label.setText(path.name)
            self._refresh()

    def _choose_plan(self) -> None:
        path = self.ask_open("予定表を選択", "CSV (*.csv);;All files (*)")
        if path is not None:
            self._set_plan(path)

    def _set_plan(self, path: Path) -> None:
        self.plan_path = path
        self.plan_label.setText(path.name)
        self._refresh()

    # ------------------------------------------------------------------ actions
    def _draft(self) -> None:
        self.message.clear_message()
        assert self.sheet_path is not None and self.before_path is not None
        try:
            draft = reg.draft_plan_from_sheet(_read_text(self.sheet_path), self.read_master(self.before_path))
        except Exception as error:  # noqa: BLE001 - shown to the person, never hidden
            self.message.show_message("error", f"予定表を作れませんでした。ファイルは作っていません。\n{error}")
            return
        if not draft.accounts and not draft.subaccounts:
            self.report.setPlainText("\n".join(draft.problems))
            self.message.show_message("success", "JDL に追加が必要な科目・補助はありません。予定表は作っていません。")
            return
        path = self.ask_save("追加の予定表を保存", "CSV (*.csv)", ".csv")
        if path is None:
            return
        try:
            _write_new(path, draft.render())
        except OSError as error:
            self.message.show_message("error", f"保存できませんでした: {error}")
            return
        self._set_plan(path)
        lines = [f"予定表: 科目 {len(draft.accounts)} 件・補助 {len(draft.subaccounts)} 件"]
        lines += [f"・{item.parent_code or '（親科目未定）'} {item.parent_name} の下に 科目「{item.saved_name}」"
                  for item in draft.accounts]
        lines += [f"・{item.parent_code} {item.parent_name} の下に 補助 {item.saved_code}「{item.saved_name}」"
                  for item in draft.subaccounts]
        if draft.problems:
            lines += ["", "予定表で直すところ:"] + [f"・{problem}" for problem in draft.problems]
        self.report.setPlainText("\n".join(lines))
        level = "warning" if draft.problems else "success"
        self.message.show_message(
            level,
            f"予定表（下書き）を保存しました: {path.name}\n"
            + ("直すところがあります。Excel で直して保存してから、② で手順書を作ってください。"
               if draft.problems else "内容を確かめてから、② で入力手順書を作ってください。"),
        )

    def _load_plan(self):
        assert self.plan_path is not None and self.before_path is not None
        accounts, subs = reg.parse_plan(_read_text(self.plan_path))
        return accounts, subs, self.read_master(self.before_path)

    def _guide(self) -> None:
        self.message.clear_message()
        try:
            accounts, subs, before = self._load_plan()
        except Exception as error:  # noqa: BLE001
            self.message.show_message("error", f"予定表を読めませんでした。手順書は作っていません。\n{error}")
            return
        problems = reg.check_requests(accounts, subs, before)
        if problems:
            self.report.setPlainText("予定表で直すところ:\n" + "\n".join(f"・{p}" for p in problems))
            self.message.show_message("warning", "予定表に直すところがあるため、手順書は作っていません。")
            return
        guide = reg.render_entry_guide(accounts, subs, before=before)
        self.report.setPlainText(guide)
        path = self.ask_save("入力手順書を保存", "テキスト (*.txt)", ".txt")
        if path is None:
            self.message.show_message("info", "手順書を下に表示しています。保存はしていません。")
            return
        try:
            _write_new(path, guide)
        except OSError as error:
            self.message.show_message("error", f"保存できませんでした: {error}")
            return
        self.message.show_message(
            "success",
            f"入力手順書を保存しました: {path.name}（科目 {len(accounts)} 件・補助 {len(subs)} 件）\n"
            "JDL で追加した後、「科目印刷」で追加後のPDFを保存し、③ で照合してください。",
        )

    def _verify(self) -> None:
        self.message.clear_message()
        after_path = self.ask_open("追加後の科目一覧PDFを選択", "PDF (*.pdf)")
        if after_path is None:
            return
        try:
            accounts, subs, before = self._load_plan()
            result = reg.verify_registration(before, self.read_master(after_path), accounts, subs)
        except Exception as error:  # noqa: BLE001
            self.message.show_message("error", f"照合できませんでした。\n{error}")
            return
        self.last_check = result
        self.report.setPlainText("\n".join([result.summary(), *(f"・{p}" for p in result.problems)]))
        if result.passed:
            self.message.show_message("success", "照合 OK: 予定どおりの科目・補助だけが追加されています。")
        else:
            self.message.show_message(
                "error", "照合 NG: 予定と違う変化があります。下の内容を確かめ、JDL で直してから、もう一度照合してください。")
