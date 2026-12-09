"""初回起動のときに、利用条件（ソフトの役割・事務所の役割・責任の範囲）に同意してもらう画面.

文面は application/terms_text.py にあり、docs/product/利用条件.md と同じ（覚書とも揃える。正本はパイロット条件の2章・4章）。
責任の範囲の文面は Reo が 2026-12-08 に確認済み。文面を変えたら TERMS_VERSION を上げて、もう一度同意を聞く。
同意したことと日時だけを、この PC の画面設定（app_settings）に残す。外へは何も送らない。
同意しないときは、アプリを終了する。
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel

from accounting_converter.application.terms_text import ACCEPTED_KEY, SECTIONS, TERMS_VERSION, TITLE  # noqa: F401

from . import components as ui
from .widgets import scrolling_dialog_body, size_to_body

AGREE_TEXT = "上の内容を読み、同意します"


def terms_html() -> str:
    parts = []
    for heading, lines in SECTIONS:
        items = "".join(f"<li>{line}</li>" for line in lines)
        parts.append(f"<p><b>{heading}</b></p><ul>{items}</ul>")
    return "".join(parts)


def already_accepted() -> bool:
    from .review_layout import app_settings

    return bool(str(app_settings().value(ACCEPTED_KEY, "") or "").strip())


def record_acceptance(now: datetime | None = None) -> None:
    from .review_layout import app_settings

    app_settings().setValue(ACCEPTED_KEY, (now or datetime.now()).isoformat(timespec="seconds"))


class TermsConsentDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setObjectName("termsConsentDialog")
        self.setAccessibleName(TITLE)
        self.setModal(True)
        body, outer = scrolling_dialog_body(self, (20, 16, 20, 12))
        lead = QLabel("はじめて使う前に、次の内容をご確認ください。")
        lead.setWordWrap(True)
        body.addWidget(lead)
        text = QLabel(terms_html())
        text.setWordWrap(True)
        text.setObjectName("termsText")
        body.addWidget(text)
        self.agree_check = QCheckBox(AGREE_TEXT)
        # チェックは自分の行に置く（ボタンと同じ行だと、標準の幅で文言が切れてボタンと重なった。2026-12-09 Windows）
        check_row = QHBoxLayout()
        check_row.setContentsMargins(20, 4, 20, 0)
        check_row.addWidget(self.agree_check)
        check_row.addStretch(1)
        outer.addLayout(check_row)
        row = QHBoxLayout()
        row.setContentsMargins(20, 0, 20, 0)
        row.addStretch(1)
        self.decline_button = ui.make_button("同意しない（終了する）")
        self.decline_button.clicked.connect(lambda _checked=False: self.reject())
        self.accept_button = ui.make_button("同意して始める", "primary")
        self.accept_button.setEnabled(False)
        self.agree_check.toggled.connect(self.accept_button.setEnabled)
        self.accept_button.clicked.connect(lambda _checked=False: self.accept())
        row.addWidget(self.decline_button)
        row.addWidget(self.accept_button)
        outer.addLayout(row)
        self.setMinimumWidth(560)
        size_to_body(self)


def ensure_consent(parent=None) -> bool:
    """同意済みなら True。まだなら同意画面を出し、同意したら記録して True、しなければ False（アプリを終了する）."""
    if already_accepted():
        return True
    dialog = TermsConsentDialog(parent)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        record_acceptance()
        return True
    return False
