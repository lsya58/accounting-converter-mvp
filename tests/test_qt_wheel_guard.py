"""どの画面でも、ホイールでプルダウン・数値・日付が勝手に変わらない（2026-12-06 Windows 画面確認で発生）."""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QComboBox, QDateEdit, QScrollArea, QSpinBox, QVBoxLayout, QWidget

    from accounting_converter.ui_qt.widgets import WheelGuard

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class WheelGuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wheel(self, widget) -> "QWheelEvent":
        return QWheelEvent(QPointF(5, 5), QPointF(widget.mapToGlobal(QPoint(5, 5))), QPoint(0, 0), QPoint(0, -120),
                           Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)

    def test_unfocused_fields_pass_the_wheel_to_the_page(self) -> None:
        guard = WheelGuard()
        scroll = QScrollArea()
        self.addCleanup(scroll.deleteLater)
        body = QWidget()
        layout = QVBoxLayout(body)
        combo, spin, date = QComboBox(), QSpinBox(), QDateEdit()
        combo.addItems(["8661 事務用品費", "6121 売上高"])
        for widget in (combo, spin, date):
            layout.addWidget(widget)
        scroll.setWidget(body)
        for widget in (combo, spin, date):
            self.assertTrue(guard.eventFilter(widget, self.wheel(widget)), type(widget).__name__)
        self.assertEqual(0, combo.currentIndex())
        self.assertEqual(0, spin.value())

    def test_focused_field_and_other_widgets_are_untouched(self) -> None:
        guard = WheelGuard()
        combo = QComboBox()
        self.addCleanup(combo.deleteLater)
        combo.show()
        combo.setFocus()
        QApplication.processEvents()
        if combo.hasFocus():  # offscreen でフォーカスが取れる環境だけ
            self.assertFalse(guard.eventFilter(combo, self.wheel(combo)))
        other = QWidget()
        self.addCleanup(other.deleteLater)
        self.assertFalse(guard.eventFilter(other, self.wheel(other)))


if __name__ == "__main__":
    unittest.main()
