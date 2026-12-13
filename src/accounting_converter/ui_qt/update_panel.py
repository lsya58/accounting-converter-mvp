"""アプリ内の更新の画面: 上の帯（新しい版があります［更新する］）と、ナビの「更新を確認」の小窓.

更新は押したときだけ（勝手には入れない）。確認で仕訳・会社設定・顧問先の情報は送らない（infrastructure/app_update.py）。
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
    QPushButton, QVBoxLayout, QWidget,
)

from accounting_converter import __version__
from accounting_converter.infrastructure import app_update as au
from accounting_converter.ui_qt import components as ui

CHECK_ON_STARTUP_KEY = "updates/check_on_startup"
STARTUP_DELAY_MS = 3000
RELEASES_PAGE = f"https://github.com/{au.REPOSITORY}/releases/latest"
PRIVACY_LINE = "確かめるのは「最新の版番号」だけです。仕訳・会社設定・顧問先の情報は送りません。"


def check_on_startup_enabled() -> bool:
    from accounting_converter.ui_qt.review_layout import app_settings

    value = app_settings().value(CHECK_ON_STARTUP_KEY, True)
    return value not in (False, "false", "0", 0)


def set_check_on_startup(enabled: bool) -> None:
    from accounting_converter.ui_qt.review_layout import app_settings

    settings = app_settings()
    settings.setValue(CHECK_ON_STARTUP_KEY, bool(enabled))
    settings.sync()


class _Progress(QObject):
    """ダウンロードの進み具合を、作業のスレッドから画面のスレッドへ渡す（シグナルはスレッドをまたいで安全）."""
    changed = Signal(int, int)


class UpdateManager(QObject):
    """確認とダウンロードを1つずつ、画面を止めずに行う. 画面（帯・小窓）は状態のシグナルだけを見る."""

    available = Signal(object)          # UpdateInfo
    up_to_date = Signal()
    check_failed = Signal(str)
    progress = Signal(int, int)
    download_failed = Signal(str)
    busy_changed = Signal(bool)

    def __init__(self, parent=None, *, current_version: str = __version__,
                 check: Callable[[str], au.UpdateInfo | None] | None = None,
                 download: Callable | None = None,
                 launch: Callable | None = None,
                 can_self_update: Callable[[], bool] | None = None,
                 quit_app: Callable[[], None] | None = None) -> None:
        super().__init__(parent)
        self.current_version = current_version
        self._check = check or au.check_for_update
        self._download = download or au.download_installer
        self._launch = launch or au.launch_installer
        self._can_self_update = can_self_update or au.can_self_update
        self._quit = quit_app or _quit_application
        self.latest: au.UpdateInfo | None = None
        self.check_task = ui.BackgroundTask(self)
        self.check_task.finished.connect(self._on_checked)
        self.check_task.failed.connect(lambda _key, error: self.check_failed.emit(_message(error)))
        self.download_task = ui.BackgroundTask(self)
        self.download_task.finished.connect(self._on_downloaded)
        self.download_task.failed.connect(lambda _key, error: self._on_download_failed(_message(error)))
        self._progress = _Progress(self)
        self._progress.changed.connect(self.progress)
        for task in (self.check_task, self.download_task):
            task.busy_changed.connect(lambda _busy: self.busy_changed.emit(self.busy))

    @property
    def busy(self) -> bool:
        return self.check_task.busy or self.download_task.busy

    @property
    def can_self_update(self) -> bool:
        return self._can_self_update()

    def check(self) -> bool:
        version = self.current_version
        return self.check_task.start("check", lambda: self._check(version))

    def _on_checked(self, _key, info) -> None:
        self.latest = info
        if info is None:
            self.up_to_date.emit()
        else:
            self.available.emit(info)

    def start_update(self) -> bool:
        """「更新する」が押され、確認もできたあとだけ呼ぶ. ダウンロード → 指紋の照合 → インストーラーを開いて閉じる."""
        info = self.latest
        if info is None or not self.can_self_update:
            return False
        progress = self._progress.changed.emit
        directory = au.default_updates_dir()
        return self.download_task.start("download", lambda: self._download(info, directory, progress))

    def _on_downloaded(self, _key, path) -> None:
        info = self.latest
        try:
            self._launch(path, info.sha256)
        except (au.UpdateError, OSError) as error:
            self._on_download_failed(_message(error))
            return
        self._quit()

    def _on_download_failed(self, message: str) -> None:
        self.download_failed.emit(message)

    def shutdown(self) -> None:
        self.check_task.shutdown()
        self.download_task.shutdown()


def _message(error) -> str:
    if isinstance(error, au.UpdateError):
        return str(error)
    return "更新を確かめられませんでした。時間をおいて、もう一度お試しください。"


def _quit_application() -> None:
    app = QApplication.instance()
    if app is None:
        return
    for window in app.topLevelWidgets():
        if window.isWindow() and window.isVisible():
            window.close()
    app.quit()


def notes_text(info: au.UpdateInfo, limit: int = 5) -> str:
    if not info.notes:
        return ""
    return "\n".join(f"・{note}" for note in info.notes[:limit])


def confirm_update(parent: QWidget, info: au.UpdateInfo) -> bool:
    size_mb = max(1, round(info.size_bytes / (1024 * 1024)))
    lines = [
        f"仕訳コンバーターを {info.version} に更新します（今は {__version__}）。",
        "",
        "・設定・会社設定・顧問先の記憶・科目の対応は、そのまま残ります。",
        f"・ダウンロード（約 {size_mb} MB）のあと、このアプリは閉じて、インストーラーが開きます。",
        "　「次へ」→「インストール」→「完了」で終わり、新しい版が開きます。",
        "・作業の途中なら、先に終えてから更新してください。",
    ]
    notes = notes_text(info)
    if notes:
        lines += ["", "この版で変わること:", notes]
    box = QMessageBox(QMessageBox.Icon.Question, "更新する", "\n".join(lines), parent=parent)
    yes = box.addButton("更新する", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("やめる", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(yes)
    box.exec()
    return box.clickedButton() is yes


def show_manual_update(parent: QWidget) -> None:
    QMessageBox.information(
        parent, "手で入れ替える版です",
        "この仕訳コンバーターはインストーラーで入れた版ではないため、アプリから更新できません。\n"
        "新しい版のインストーラーを、ブラウザで開くページからダウンロードして入れてください。"
        "設定・顧問先の記憶はそのまま残ります。")
    QDesktopServices.openUrl(QUrl(RELEASES_PAGE))


class UpdateBanner(QFrame):
    """ページの上に出る帯. 新しい版があるときだけ見える. 押されるまで何もしない."""

    def __init__(self, manager: UpdateManager, parent=None) -> None:
        super().__init__(parent)
        self.manager = manager
        self.setObjectName("updateBanner")
        self.setAccessibleName("新しい版のお知らせ")
        self.setStyleSheet(
            "#updateBanner { background: #EAF2FF; border-bottom: 1px solid #B9D0F5; }"
            "#updateBanner QLabel { background: transparent; }")
        row = QHBoxLayout(self)
        row.setContentsMargins(24, 8, 24, 8)
        row.setSpacing(12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title = QLabel()
        self.title.setObjectName("sectionTitle")
        self.detail = QLabel()
        self.detail.setObjectName("muted")
        self.detail.setWordWrap(True)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setMaximumHeight(14)
        self.progress_bar.hide()
        texts.addWidget(self.title)
        texts.addWidget(self.detail)
        texts.addWidget(self.progress_bar)
        row.addLayout(texts, 1)
        self.update_button = ui.make_button(
            "更新する", "primary", description="新しい版をダウンロードし、確認のあとインストーラーを開きます")
        self.update_button.clicked.connect(self.request_update)
        self.later_button = ui.make_button("あとで", "subtle", description="このお知らせを閉じます（次に開いたとき、また出ます）")
        self.later_button.clicked.connect(self.hide)
        row.addWidget(self.update_button, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.later_button, 0, Qt.AlignmentFlag.AlignVCenter)
        manager.available.connect(self.show_available)
        manager.progress.connect(self._on_progress)
        manager.download_failed.connect(self._on_failed)
        self.hide()

    def show_available(self, info: au.UpdateInfo) -> None:
        self.title.setText(f"新しい版 {info.version} があります（今は {self.manager.current_version}）")
        first = info.notes[0] if info.notes else ""
        self.detail.setText((first + "\n" if first else "") + "押したときだけ更新します。設定・顧問先の記憶は残ります。")
        self.progress_bar.hide()
        self.update_button.setEnabled(True)
        self.later_button.setEnabled(True)
        self.show()

    def request_update(self) -> None:
        info = self.manager.latest
        if info is None:
            return
        if not self.manager.can_self_update:
            show_manual_update(self.window())
            return
        if not confirm_update(self.window(), info):
            return
        if self.manager.start_update():
            self.update_button.setEnabled(False)
            self.later_button.setEnabled(False)
            self.progress_bar.setRange(0, 0)
            self.progress_bar.show()
            self.detail.setText("ダウンロードしています。終わるとアプリが閉じて、インストーラーが開きます。")

    def _on_progress(self, received: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, 1000)
            self.progress_bar.setValue(int(received * 1000 / total))
            self.progress_bar.setFormat(f"{received * 100 // total}%")

    def _on_failed(self, message: str) -> None:
        self.progress_bar.hide()
        self.update_button.setEnabled(True)
        self.later_button.setEnabled(True)
        self.detail.setText(f"更新できませんでした: {message}（今の版はそのまま使えます）")
        self.show()


class UpdateDialog(QDialog):
    """ナビの「更新を確認」: 今の版、確認の結果、起動時に確かめるかの切り替え."""

    def __init__(self, manager: UpdateManager, banner: UpdateBanner, parent=None) -> None:
        super().__init__(parent)
        self.manager, self.banner = manager, banner
        self.setWindowTitle("更新を確認")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"今の版: {manager.current_version}"))
        self.status = ui.MessageBar()
        layout.addWidget(self.status)
        privacy = ui.WrappingLabel(PRIVACY_LINE + "更新は「更新する」を押したときだけです。")
        privacy.setObjectName("muted")
        layout.addWidget(privacy)
        self.startup_box = QCheckBox("開いたときに、新しい版があるか確かめる")
        self.startup_box.setChecked(check_on_startup_enabled())
        self.startup_box.toggled.connect(set_check_on_startup)
        layout.addWidget(self.startup_box)
        buttons = QDialogButtonBox()
        self.update_button = ui.make_button("更新する", "primary", description="新しい版に更新します")
        self.update_button.clicked.connect(self._update)
        self.update_button.hide()
        self.retry_button = ui.make_button("もう一度確かめる", description="新しい版があるか、もう一度確かめます")
        self.retry_button.clicked.connect(self.check)
        close = QPushButton("閉じる")
        close.clicked.connect(self.reject)
        buttons.addButton(self.update_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.retry_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(close, QDialogButtonBox.ButtonRole.RejectRole)
        layout.addWidget(buttons)
        manager.available.connect(self._on_available)
        manager.up_to_date.connect(self._on_up_to_date)
        manager.check_failed.connect(self._on_failed)
        self.resize(460, self.sizeHint().height())

    def check(self) -> None:
        if self.manager.check():
            self.retry_button.setEnabled(False)
            self.status.show_message("info", "新しい版があるか確かめています…")

    def _on_available(self, info: au.UpdateInfo) -> None:
        self.retry_button.setEnabled(True)
        notes = notes_text(info)
        self.status.show_message("success", f"新しい版 {info.version} があります。" + (f"\n{notes}" if notes else ""))
        self.update_button.show()

    def _on_up_to_date(self) -> None:
        self.retry_button.setEnabled(True)
        self.update_button.hide()
        self.status.show_message("success", "今の版が最新です。")

    def _on_failed(self, message: str) -> None:
        self.retry_button.setEnabled(True)
        self.status.show_message("warning", f"{message}\n今の版はそのまま使えます。")

    def _update(self) -> None:
        self.accept()
        self.banner.request_update()

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        for signal, slot in ((self.manager.available, self._on_available),
                             (self.manager.up_to_date, self._on_up_to_date),
                             (self.manager.check_failed, self._on_failed)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        super().done(result)


class UpdateFooter(QWidget):
    """ナビの下: 「版 0.1.0」と「更新を確認」."""

    def __init__(self, manager: UpdateManager, banner: UpdateBanner, parent=None) -> None:
        super().__init__(parent)
        self.manager, self.banner = manager, banner
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(2)
        self.version_label = QLabel(f"版 {manager.current_version}")
        self.version_label.setObjectName("muted")
        self.button = ui.make_button("更新を確認", "subtle", description="新しい版があるか確かめます（仕訳・顧問先の情報は送りません）")
        self.button.clicked.connect(self.open_dialog)
        layout.addWidget(self.version_label)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)

    def open_dialog(self) -> None:
        dialog = UpdateDialog(self.manager, self.banner, self.window())
        QTimer.singleShot(0, dialog.check)
        dialog.exec()


def install_update_ui(window, column_layout, nav) -> UpdateManager:
    """主画面に帯とナビの「更新を確認」を付け、設定がオンなら少し待ってから1回だけ確かめる."""
    manager = UpdateManager(window)
    banner = UpdateBanner(manager)
    column_layout.insertWidget(0, banner)
    nav.add_footer_widget(UpdateFooter(manager, banner))
    window.update_manager, window.update_banner = manager, banner
    if _is_packaged_app() and check_on_startup_enabled():   # 開発中・テストでは勝手にネットを見ない
        QTimer.singleShot(STARTUP_DELAY_MS, _quiet_startup_check(manager))
    return manager


def _is_packaged_app() -> bool:
    import sys

    return bool(getattr(sys, "frozen", False))


def _quiet_startup_check(manager: UpdateManager):
    # 起動時の確認は静か: 新しい版があるときだけ帯を出す。つながらない・最新のときは何も出さない
    return lambda: manager.check()
