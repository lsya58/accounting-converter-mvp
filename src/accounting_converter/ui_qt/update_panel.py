"""アプリ内の更新の画面: 新しい版のお知らせ（モーダル: 変わること＋「更新する／あとで」）と、ナビの「更新を確認」.

更新は押したときだけ（勝手には入れない）。確認で仕訳・会社設定・顧問先の情報は送らない（infrastructure/app_update.py）。
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QLabel, QMessageBox, QProgressDialog,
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
    launching = Signal()                # インストーラーを開いた（このあとアプリを閉じる）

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
        self.launching.emit()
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


def notes_text(info: au.UpdateInfo, limit: int = 10) -> str:
    if not info.notes:
        return ""
    return "\n".join(f"・{note}" for note in info.notes[:limit])


def show_manual_update(parent: QWidget) -> None:
    QMessageBox.information(
        parent, "手で入れ替える版です",
        "この仕訳コンバーターはインストーラーで入れた版ではないため、アプリから更新できません。\n"
        "新しい版のインストーラーを、ブラウザで開くページからダウンロードして入れてください。"
        "設定・顧問先の記憶はそのまま残ります。")
    QDesktopServices.openUrl(QUrl(RELEASES_PAGE))


class UpdateAvailableDialog(QDialog):
    """新しい版のお知らせ（モーダル）: 版・この版で変わること・設定が残ること. 「更新する」か「あとで」を選ぶ（Reo 2026-12-13）."""

    def __init__(self, info: au.UpdateInfo, current_version: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新しい版があります")
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        title = QLabel(f"新しい版 {info.version} があります（今は {current_version}）")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        caption = QLabel("この版で変わること")
        caption.setStyleSheet("font-weight: 600;")
        layout.addWidget(caption)
        self.notes_label = QLabel(notes_text(info) or "・細かな改善")
        self.notes_label.setWordWrap(True)
        self.notes_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.notes_label.setAccessibleName("この版で変わること")
        layout.addWidget(self.notes_label)
        size_mb = max(1, round(info.size_bytes / (1024 * 1024)))
        how = QLabel(
            "更新すると:\n"
            "・設定・会社設定・顧問先の記憶・科目の対応は、そのまま残ります。\n"
            f"・ダウンロード（約 {size_mb} MB）のあと、このアプリは閉じて、インストーラーが開きます。"
            "「次へ」→「インストール」→「完了」で終わり、新しい版が開きます。\n"
            "・作業の途中なら「あとで」を選んでください。左下の「更新を確認」から、いつでも更新できます。")
        how.setObjectName("muted")
        how.setWordWrap(True)
        layout.addWidget(how)
        buttons = QDialogButtonBox()
        self.update_button = ui.make_button("更新する", "primary", description="新しい版をダウンロードして入れ替えます")
        self.later_button = ui.make_button("あとで", description="今は更新しません（次に開いたとき、また確かめます）")
        buttons.addButton(self.update_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.later_button, QDialogButtonBox.ButtonRole.RejectRole)
        self.update_button.clicked.connect(self.accept)
        self.later_button.clicked.connect(self.reject)
        layout.addWidget(buttons)
        self.update_button.setDefault(False)
        self.later_button.setDefault(True)
        self.later_button.setFocus()             # Enter だけで更新が始まらないように
        for label in (title, self.notes_label, how):
            label.setFixedWidth(500)             # 折り返しの高さを正しく出すため、幅を決める
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)


def _active_modal():
    return QApplication.activeModalWidget()


def ask_update(parent: QWidget, info: au.UpdateInfo, current_version: str) -> bool:
    return UpdateAvailableDialog(info, current_version, parent).exec() == QDialog.DialogCode.Accepted


class UpdatePrompt(QObject):
    """新しい版が見つかったらモーダルで聞き、「更新する」ならダウンロードの進み具合を出して入れ替える."""

    def __init__(self, manager: UpdateManager, parent_widget: QWidget) -> None:
        super().__init__(parent_widget)
        self.manager, self.parent_widget = manager, parent_widget
        self.progress_dialog: QProgressDialog | None = None
        self.pending: au.UpdateInfo | None = None
        self.asked_versions: set[str] = set()
        self.manual_check = False                 # 「更新を確認」から: その画面が案内するので、ここでは聞かない
        manager.available.connect(self._on_available)
        manager.progress.connect(self._on_progress)
        manager.download_failed.connect(self._on_failed)
        manager.launching.connect(self._close_progress)

    def _on_available(self, info: au.UpdateInfo) -> None:
        if self.manual_check or info.version in self.asked_versions:
            return
        self.pending = info
        self._show_when_free()

    def _show_when_free(self) -> None:
        # 利用条件・はじめての案内などの別のモーダルが開いている間は待つ（重ねない）
        if self.pending is None:
            return
        if _active_modal() is not None or not self.parent_widget.isVisible():
            QTimer.singleShot(1000, self._show_when_free)
            return
        info, self.pending = self.pending, None
        self.asked_versions.add(info.version)
        self.offer(info)

    def offer(self, info: au.UpdateInfo) -> None:
        if not ask_update(self.parent_widget, info, self.manager.current_version):
            return
        self.start(info)

    def start(self, info: au.UpdateInfo) -> None:
        if not self.manager.can_self_update:
            show_manual_update(self.parent_widget)
            return
        self.manager.latest = info
        if not self.manager.start_update():
            return
        dialog = QProgressDialog("新しい版をダウンロードしています…\n終わるとアプリが閉じて、インストーラーが開きます。",
                                 "", 0, 0, self.parent_widget)
        dialog.setWindowTitle("更新しています")
        dialog.setCancelButton(None)
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.show()
        self.progress_dialog = dialog

    def _on_progress(self, received: int, total: int) -> None:
        if self.progress_dialog is not None and total > 0:
            self.progress_dialog.setRange(0, 1000)
            self.progress_dialog.setValue(int(received * 1000 / total))

    def _close_progress(self) -> None:
        if self.progress_dialog is not None:
            self.progress_dialog.close()
            self.progress_dialog.deleteLater()
            self.progress_dialog = None

    def _on_failed(self, message: str) -> None:
        self._close_progress()
        QMessageBox.warning(self.parent_widget, "更新できませんでした",
                            f"{message}\n今の版はそのまま使えます。")


class UpdateDialog(QDialog):
    """ナビの「更新を確認」: 今の版、確認の結果、起動時に確かめるかの切り替え."""

    def __init__(self, manager: UpdateManager, prompt: UpdatePrompt, parent=None) -> None:
        super().__init__(parent)
        self.manager, self.prompt = manager, prompt
        self.found: au.UpdateInfo | None = None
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
        self.update_button = ui.make_button("更新する…", "primary", description="変わることを確かめてから更新します")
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
        self.prompt.manual_check = True
        if self.manager.check():
            self.retry_button.setEnabled(False)
            self.status.show_message("info", "新しい版があるか確かめています…")

    def _on_available(self, info: au.UpdateInfo) -> None:
        self.found = info
        self.retry_button.setEnabled(True)
        notes = notes_text(info, limit=3)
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
        info = self.found
        self.accept()
        if info is not None:
            self.prompt.offer(info)              # 同じモーダルで、変わることを見せてから選んでもらう

    def done(self, result: int) -> None:  # noqa: D401 - Qt override
        self.prompt.manual_check = False
        for signal, slot in ((self.manager.available, self._on_available),
                             (self.manager.up_to_date, self._on_up_to_date),
                             (self.manager.check_failed, self._on_failed)):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        super().done(result)


class UpdateFooter(QWidget):
    """ナビの下: 「版 0.2.0」と「更新を確認」（新しい版が見つかっていれば「新しい版があります」）."""

    def __init__(self, manager: UpdateManager, prompt: UpdatePrompt, parent=None) -> None:
        super().__init__(parent)
        self.manager, self.prompt = manager, prompt
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(2)
        self.version_label = QLabel(f"版 {manager.current_version}")
        self.version_label.setObjectName("muted")
        self.button = ui.make_button("更新を確認", "subtle", description="新しい版があるか確かめます（仕訳・顧問先の情報は送りません）")
        self.button.clicked.connect(self.open_dialog)
        layout.addWidget(self.version_label)
        layout.addWidget(self.button, 0, Qt.AlignmentFlag.AlignLeft)
        manager.available.connect(lambda info: self.button.setText(f"● 新しい版 {info.version} があります"))
        manager.up_to_date.connect(lambda: self.button.setText("更新を確認"))

    def open_dialog(self) -> None:
        dialog = UpdateDialog(self.manager, self.prompt, self.window())
        QTimer.singleShot(0, dialog.check)
        dialog.exec()


def install_update_ui(window, nav) -> UpdateManager:
    """主画面にナビの「更新を確認」を付け、設定がオンなら少し待ってから1回だけ確かめる（見つかればモーダルで聞く）."""
    manager = UpdateManager(window)
    prompt = UpdatePrompt(manager, window)
    nav.add_footer_widget(UpdateFooter(manager, prompt))
    window.update_manager, window.update_prompt = manager, prompt
    if _is_packaged_app() and check_on_startup_enabled():   # 開発中・テストでは勝手にネットを見ない
        QTimer.singleShot(STARTUP_DELAY_MS, manager.check)
    return manager


def _is_packaged_app() -> bool:
    import sys

    return bool(getattr(sys, "frozen", False))
