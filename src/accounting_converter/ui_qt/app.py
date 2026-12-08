from __future__ import annotations

import sys

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QApplication

from accounting_converter.ui_qt.main_window import AccountingConverterMainWindow, fit_window_to_screen
from accounting_converter.ui_qt.theme import apply_light_theme
from accounting_converter.ui_qt.widgets import install_screen_fit, install_wheel_guard


def _preferred_font() -> QFont:
    available = set(QFontDatabase.families())
    family = next(
        (name for name in ("Yu Gothic UI", "Meiryo UI", "Segoe UI") if name in available),
        QApplication.font().family(),
    )
    return QFont(family, 10)


def install_japanese_buttons(app: QApplication) -> QTranslator | None:
    """「はい」「いいえ」「キャンセル」など Qt の標準ボタンを日本語にする（下見で英語の Discard が出た）."""
    translator = QTranslator(app)
    if translator.load(QLocale(QLocale.Language.Japanese), "qtbase", "_",
                       QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
        return translator
    return None


def main() -> int:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("AccountingConverter")
    app.setOrganizationName("AccountingConverter")
    app.setFont(_preferred_font())
    install_japanese_buttons(app)
    apply_light_theme(app)  # light palette even when Windows is in dark mode
    install_wheel_guard(app)  # どの画面でも、ホイールで科目・数値・日付が勝手に変わらない
    install_screen_fit(app)  # 1366×768・150% でも、窓と確認画面の下のボタンが画面の外に出ない
    from accounting_converter.ui_qt.terms_consent import ensure_consent

    if not ensure_consent(None):  # 初回だけ利用条件に同意してもらう。同意しないときは窓を見せずに終了する
        return 0
    window = AccountingConverterMainWindow()
    window.show()
    fit_window_to_screen(window)  # 150% 表示などで窓の下がタスクバーに隠れないように
    window.maybe_show_first_run_guide()  # 初回だけ。架空のサンプルへ誘導
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
