"""はじめての方向けサンプル（画面版）: 顧問先の MF の仕訳を、事務所の JDL に取り込む流れを架空データで試す.

application.sample_mf_jdl を画面から使う。お手元のデータ・会社設定・承認には触れない。
ファイルは新しく作る一時フォルダにだけ書く。
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QVBoxLayout

from accounting_converter.application import sample_mf_jdl as sm

from . import components as ui

TITLE = "サンプルで試す（架空データ・MF→JDL）"
INTRO = (
    f"架空の顧問先「{sm.SAMPLE_CLIENT}」が MF で付けた仕訳を、事務所の JDL に取り込む流れを試します。\n"
    f"顧問先が独自に作った科目「{sm.CUSTOM_ACCOUNT}」が1つあり、事務所の JDL にはありません。\n"
    "お手元のデータや会社設定には触れません。ファイルは一時フォルダにだけ作ります。"
)


class SampleMfJdlDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("sampleMfJdlDialog")
        self.setAccessibleName(TITLE)
        self.resize(760, 620)
        self.session: sm.SampleSession | None = None
        self.result: sm.SampleResult | None = None
        self.sections: dict[str, str] = {}  # ① / ② A / ② B の結果。あとから押したボタンで前の結果を消さない

        layout = QVBoxLayout(self)
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.message = ui.MessageBar()
        layout.addWidget(self.message)

        self.check_button = ui.make_button(
            "① 架空の仕訳を読んでチェックする", "primary",
            description="JDL にそのまま入る科目と、JDL にない科目を数えます")
        self.check_button.clicked.connect(lambda _checked=False: self.run_check())
        self.merge_button = ui.make_button(
            f"② A. {sm.CUSTOM_ACCOUNT}を{sm.MERGE_INTO}にまとめて、JDL 取込用にする", "secondary",
            description="準備なしで、すべての仕訳を JDL 取込用CSVにします")
        self.merge_button.clicked.connect(lambda _checked=False: self.run_merge())
        self.guide_button = ui.make_button(
            "② B. JDL に科目を追加する手順を見る", "secondary",
            description="JDL の画面で科目を追加するときの手順書を表示します")
        self.guide_button.clicked.connect(lambda _checked=False: self.show_guide())
        self.folder_button = ui.make_button("作ったファイルのフォルダを開く", "subtle")
        self.folder_button.clicked.connect(lambda _checked=False: self.open_folder())
        for button in (self.merge_button, self.guide_button, self.folder_button):
            button.setEnabled(False)

        layout.addWidget(self.check_button)
        row = QHBoxLayout()
        row.addWidget(self.merge_button)
        row.addWidget(self.guide_button)
        row.addStretch(1)
        layout.addLayout(row)

        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setAccessibleName("サンプルの結果")
        layout.addWidget(self.report, 1)

        bottom = QHBoxLayout()
        bottom.addWidget(self.folder_button)
        bottom.addStretch(1)
        close = ui.make_button("閉じる", "secondary")
        close.clicked.connect(lambda _checked=False: self.accept())
        bottom.addWidget(close)
        layout.addLayout(bottom)

    def sample_folder(self) -> Path:
        """サンプルを作る空の一時フォルダ（テストは置き換える）."""
        return Path(tempfile.mkdtemp(prefix="仕訳コンバーター_サンプル_"))

    def run_check(self) -> None:
        self.message.clear_message()
        try:
            self.session = sm.start_sample(self.sample_folder())
        except (ValueError, OSError) as error:
            self.message.show_message("error", f"サンプルを作れませんでした。\n{error}")
            return
        self.result = None
        self.check_button.setEnabled(False)
        for button in (self.merge_button, self.guide_button, self.folder_button):
            button.setEnabled(True)
        self.sections = {"check": "【① チェック（架空データ）】\n" + self.session.check.render()}
        self._show_sections()
        self.message.show_message("info", "チェックしました。② で A か B を選んでください。")

    def run_merge(self) -> None:
        if self.session is None:
            return
        if self.result is None:
            try:
                self.result = sm.finish_sample(self.session)
            except (ValueError, OSError) as error:
                self.message.show_message("error", f"サンプルを変換できませんでした。\n{error}")
                return
        self.merge_button.setEnabled(False)
        self.sections["merge"] = "【② A. まとめた結果】\n" + self.result.render()
        self._show_sections("merge")
        if self.result.ok:
            self.message.show_message(
                "success",
                f"サンプルを最後まで変換しました（{self.result.output_journals} 件）。"
                f"作ったファイルは一時フォルダにあります: {self.session.folder}",
            )
        else:
            self.message.show_message("warning", self.result.render())

    def show_guide(self) -> None:
        if self.session is None:
            return
        self.sections["guide"] = (
            "【② B. JDL に科目を追加する場合（架空データ）】\n"
            "追加したあとで科目一覧PDFを読み直すと、追加した科目をそのまま対応先に選べます。\n\n"
            + self.session.guide.read_text(encoding="utf-8"))
        self._show_sections("guide")
        self.message.show_message("info", f"手順書は {self.session.guide.name} として保存してあります。")

    def _show_sections(self, focus: str = "check") -> None:
        """結果を ①・A・B の順に並べ、いま押したボタンの結果の見出しを欄の上端に出す."""
        parts = [self.sections[key] for key in ("check", "merge", "guide") if key in self.sections]
        self.report.setPlainText("\n\n".join(parts))
        heading = self.sections.get(focus, "").split("\n", 1)[0]
        position = self.report.toPlainText().find(heading) if heading else -1
        if position > 0:
            cursor = self.report.textCursor()
            cursor.setPosition(position)
            self.report.setTextCursor(cursor)
            bar = self.report.verticalScrollBar()
            bar.setValue(bar.maximum())  # いったん最後まで動かしてから戻すと、見出しが上端に来る
            self.report.ensureCursorVisible()

    def open_folder(self) -> None:
        if self.session is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.session.folder)))
