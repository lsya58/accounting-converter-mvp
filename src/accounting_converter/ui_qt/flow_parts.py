"""質問カードの窓で共通に使う部品（表示だけ。判定・保存・出力には触れない）.

- FlowFooter: 窓の下に固定する帯。左に「← 戻る」、右に「あとで答える」「ここでやめる」と主ボタン。
  主ボタンはカードごとに文言と押したときの動きを差し替える。2択のカード（どちらも答え）では主ボタンを隠す。
- show_notice: 窓の中に出す知らせ。何が起きたか（太字）・なぜ・どうすれば、の3行（別窓にしない）。

docs/design/ui_ux_research_20261211.md の R2（帯）・R3（知らせ）。
"""

from __future__ import annotations

from html import escape

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QPushButton, QTextBrowser, QVBoxLayout, QWidget

from accounting_converter.ui import jdl_help

from .components import MessageBar

BACK_TEXT = "← 戻る"
LATER_TEXT = "あとで答える"
STOP_TEXT = "ここでやめる"


class FlowFooter(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("flowFooter")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 8, 0, 0)
        row.setSpacing(8)
        self.back_button = QPushButton(BACK_TEXT)
        self.back_button.setMinimumHeight(40)
        self.back_button.setAccessibleName("前の質問に戻る")
        row.addWidget(self.back_button)
        row.addStretch(1)
        self.later_button = QPushButton(LATER_TEXT)
        self.later_button.setObjectName("subtleButton")
        self.later_button.setMinimumHeight(40)
        row.addWidget(self.later_button)
        self.stop_button = QPushButton(STOP_TEXT)
        self.stop_button.setMinimumHeight(40)
        row.addWidget(self.stop_button)
        self.primary_button = QPushButton("次へ →")
        self.primary_button.setObjectName("primaryButton")
        self.primary_button.setMinimumHeight(44)
        self.primary_button.setDefault(False)
        self.primary_button.setAutoDefault(False)
        row.addWidget(self.primary_button)
        self._slots: dict[QPushButton, object] = {}

    def _connect(self, button: QPushButton, slot) -> None:
        if button in self._slots:
            try:
                button.clicked.disconnect()
            except (RuntimeError, TypeError):
                pass
            del self._slots[button]
        if slot is not None:
            button.clicked.connect(lambda _checked=False, s=slot: s())
            self._slots[button] = slot

    def set_primary(self, text: str | None, slot=None, *, enabled: bool = True) -> None:
        """主ボタン（右端）. text=None で隠す（2択のカードなど、答えのボタンがカードの中にあるとき）."""
        button = self.primary_button
        if text is None:
            button.setVisible(False)
            self._connect(button, None)
            return
        button.setText(text)
        button.setAccessibleName(text)
        button.setEnabled(enabled)
        button.setVisible(True)
        self._connect(button, slot)

    def set_back(self, slot=None) -> None:
        """戻れるときだけ押せる（最初の質問・作り終えたあとは押せない）."""
        self.back_button.setEnabled(slot is not None)
        self._connect(self.back_button, slot)

    def set_later(self, slot=None) -> None:
        self.later_button.setVisible(slot is not None)
        self._connect(self.later_button, slot)

    def set_stop(self, text: str, slot) -> None:
        self.stop_button.setText(text)
        self._connect(self.stop_button, slot)


def notice_html(what: str, why: str = "", how: str = "") -> str:
    lines = [f"<b>{escape(what)}</b>"]
    if why:
        lines.append(f"なぜ: {escape(why)}")
    if how:
        lines.append(f"どうすれば: {escape(how)}")
    return "<br>".join(lines)


def show_notice(bar: MessageBar, level: str, what: str, why: str = "", how: str = "") -> None:
    """3行の知らせ（MessageBar の見た目のまま）. level は info / success / warning / error."""
    bar.show_message(level, notice_html(what, why, how), html=True)
    bar.setAccessibleDescription(" ".join(filter(None, (what, why, how))))


HELP_BUTTON_TEXT = "JDL での手順を見る"


class JdlHelpDialog(QDialog):
    """JDL での操作手順（仕訳の取込・売掛先/買掛先の取込・科目一覧PDF）. 読むだけ."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(jdl_help.TITLE)
        self.resize(820, 680)
        layout = QVBoxLayout(self)
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setMarkdown(jdl_help.MARKDOWN)
        layout.addWidget(self.browser, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("閉じる")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def help_button(parent) -> QPushButton:
    """どの画面からでも同じ手順を開くボタン."""
    button = QPushButton(HELP_BUTTON_TEXT)
    button.setObjectName("subtleButton")
    button.setAccessibleName(HELP_BUTTON_TEXT)
    button.clicked.connect(lambda _checked=False: JdlHelpDialog(parent).exec())
    return button
