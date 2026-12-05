"""初回起動のときだけ出る案内（1画面・ボタン1つ）.

架空のサンプル（MF→JDL）へ誘導する。閉じても、ホームの「はじめての方へ」からいつでも同じサンプルを開ける。
出したかどうかだけをこの PC の画面設定に覚える（ほかには何も書かない）。
"""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout

from . import components as ui

SHOWN_KEY = "first_run/guide_shown_v1"
TITLE = "はじめに（5分）"
TEXT = (
    "仕訳コンバーターは、顧問先の会計ソフトから出した仕訳を、事務所の会計ソフトに取り込める形にします。\n\n"
    "まずは架空のデータで、最後まで試してみてください（お手元のデータや設定には触れません）。\n"
    "・顧問先が独自に作った科目が、JDL にない科目として1件出ます\n"
    "・既存の科目にまとめれば、そのまま JDL の取込用ファイルになります\n"
    "・JDL に追加したい場合は、手順書を出せます（追加して科目一覧を読み直すと、その科目を選べます）\n\n"
    "この案内は今回だけ表示します。ホームの「はじめての方へ」から、いつでも同じサンプルを開けます。"
)


def already_shown() -> bool:
    from .review_layout import app_settings

    return str(app_settings().value(SHOWN_KEY, "false")).lower() == "true"


def mark_shown() -> None:
    from .review_layout import app_settings

    app_settings().setValue(SHOWN_KEY, "true")


class FirstRunGuideDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("firstRunGuideDialog")
        self.setAccessibleName(TITLE)
        self.start_requested = False
        layout = QVBoxLayout(self)
        body = QLabel(TEXT)
        body.setWordWrap(True)
        layout.addWidget(body)
        row = QHBoxLayout()
        row.addStretch(1)
        self.later_button = ui.make_button("あとで")
        self.later_button.clicked.connect(lambda _checked=False: self.reject())
        self.start_button = ui.make_button("サンプルで試す（架空データ・MF→JDL）", "primary")
        self.start_button.clicked.connect(lambda _checked=False: self._start())
        row.addWidget(self.later_button)
        row.addWidget(self.start_button)
        layout.addLayout(row)
        self.resize(560, 320)

    def _start(self) -> None:
        self.start_requested = True
        self.accept()
