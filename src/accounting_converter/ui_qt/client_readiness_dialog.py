"""「この顧問先は今すぐ使えるか」30秒チェックの画面（読むだけ・何も保存しない）.

判定は application.client_readiness（＝「JDL の会社設定 × 経路」表と同じコード）に任せる。
選ぶたびに答えが変わる。ボタンを押して保存するものはない。
"""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QGridLayout, QLabel, QPushButton, QVBoxLayout

from accounting_converter.application import client_readiness as cr

from .widgets import WheelSafeComboBox

CHOOSE = "選んでください"


class ClientReadinessDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("この顧問先で使えるか確かめる（保存しません）")
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(10)
        lead = QLabel("顧問先の会計ソフトと、事務所の JDL のその顧問先の会社の設定を選んでください。"
                      "JDL の設定は、JDL の「会社設定」の画面に出ている言葉で選びます。何も保存しません。")
        lead.setWordWrap(True)
        layout.addWidget(lead)
        form = QGridLayout()
        self.source = self._combo([(label, key) for key, label in cr.SOURCES.items()])
        self.accounting = self._combo([("税抜経理", False), ("税込経理", True)])
        self.taxation = self._combo([("原則課税", False), ("簡易課税", True)])
        # 「JDL税設定」の画面と同じ2つ（全額控除は JDL の会社設定の項目として確かめていない。U2）
        self.credit = self._combo([("一括比例配分方式", "一括比例配分"),
                                   ("個別対応方式", "個別対応"), (cr.UNKNOWN, cr.UNKNOWN)])
        self.credit_label = QLabel("控除方式（仕入税額控除）")
        for row, (label, combo) in enumerate((
                (QLabel("顧問先の会計ソフト"), self.source), (QLabel("JDL の経理方式"), self.accounting),
                (QLabel("JDL の課税方式"), self.taxation), (self.credit_label, self.credit))):
            form.addWidget(label, row, 0)
            form.addWidget(combo, row, 1)
        layout.addLayout(form)
        self.answer = QLabel()
        self.answer.setObjectName("sectionTitle")
        self.answer.setWordWrap(True)
        layout.addWidget(self.answer)
        self.details = QLabel()
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        close = QPushButton("閉じる")
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        for combo in (self.source, self.accounting, self.taxation, self.credit):
            combo.currentIndexChanged.connect(lambda _index: self._refresh())
        self._refresh()

    @staticmethod
    def _combo(items) -> WheelSafeComboBox:
        combo = WheelSafeComboBox()
        combo.addItem(CHOOSE, None)
        for label, value in items:
            combo.addItem(label, value)
        return combo

    def readiness(self) -> cr.Readiness:
        simplified = self.taxation.currentData()
        return cr.check(self.source.currentData(), self.accounting.currentData(), simplified,
                        None if simplified else self.credit.currentData())

    def _refresh(self) -> None:
        simplified = self.taxation.currentData() is True
        self.credit.setVisible(not simplified)
        self.credit_label.setVisible(not simplified)
        answer = self.readiness()
        mark = {True: "○ ", False: "× ", None: ""}[answer.usable]
        self.answer.setText(mark + answer.headline)
        self.details.setText("\n".join(f"・{line}" for line in answer.details))
        self.details.setVisible(bool(answer.details))
