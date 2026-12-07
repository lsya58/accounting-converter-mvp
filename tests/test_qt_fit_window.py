"""最初の表示で窓を作業領域に収める（150% 表示で下がタスクバーに隠れていた）."""
from __future__ import annotations

import unittest

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QWidget

    from accounting_converter.ui_qt.main_window import fit_window_to_screen

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:  # CI の一部は PySide6 なし
    PYSIDE6_AVAILABLE = False


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class FitWindowTests(unittest.TestCase):
    def test_large_window_is_shrunk_and_moved_into_available_area(self) -> None:
        app = QApplication.instance() or QApplication([])
        available = app.primaryScreen().availableGeometry()
        window = QWidget()
        window.setMinimumSize(100, 100)
        window.resize(available.width() + 400, available.height() + 300)
        window.move(available.left() + 200, available.top() + 200)
        window.show()
        fit_window_to_screen(window)
        frame = window.frameGeometry()
        self.assertTrue(available.contains(frame), (available, frame))
        window.close()

    def test_minimum_size_is_kept(self) -> None:
        app = QApplication.instance() or QApplication([])
        available = app.primaryScreen().availableGeometry()
        window = QWidget()
        window.setMinimumSize(available.width() + 50, 100)
        window.show()
        fit_window_to_screen(window)
        self.assertGreaterEqual(window.width(), available.width() + 50)
        window.close()


if __name__ == "__main__":
    unittest.main()
