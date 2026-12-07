from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .drop_policy import evaluate_csv_drop


class WheelSafeComboBox(QComboBox):
    """Do not change a mapping selection while the table is wheel-scrolled."""

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()


class WheelGuard(QObject):
    """アプリ全体で、プルダウン・数値・日付の欄がホイールで勝手に変わらないようにする（2026-12-06 Windows で発生）.

    クリックして選んでいる欄（フォーカスあり）だけはホイールで変えられる。それ以外のホイールはページのスクロールに回す。"""

    GUARDED = (QComboBox, QAbstractSpinBox)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if not isinstance(watched, self.GUARDED):
            return False
        if event.type() == QEvent.Type.Polish and watched.focusPolicy() == Qt.FocusPolicy.WheelFocus:
            watched.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # ホイールでフォーカスを取らない
        elif event.type() == QEvent.Type.Wheel and not watched.hasFocus():
            parent = watched.parentWidget()
            if parent is not None:
                QApplication.sendEvent(parent, event)  # ページ（スクロールの枠）に回す
            return True
        return False


def install_wheel_guard(app: QApplication) -> WheelGuard:
    guard = WheelGuard(app)
    app.installEventFilter(guard)
    return guard


# Title bar and borders before the window manager reports them (logical pixels, Windows 10/11 at 100-150%).
_FRAME_GUESS = (16, 40)


def fit_to_screen(window: QWidget) -> None:
    """窓（枠・タイトルバー込み）を作業領域に収める。画面が窓の最小サイズより小さいときは最小サイズを下げる.

    1366×768・150% では作業領域が約 911×480 しかなく、最小 1024×700 の窓や 820×560 の確認画面は
    下のボタンが画面の外に出ていた（2026-12-07 下見）。中身はスクロールするので、最小サイズを画面に合わせる。
    """
    screen = window.screen() or QApplication.primaryScreen()
    if screen is None:
        return
    available = screen.availableGeometry()
    frame = window.frameGeometry()
    extra_w = frame.width() - window.width()
    extra_h = frame.height() - window.height()
    if extra_w <= 0 and extra_h <= 0 and not window.isVisible():
        extra_w, extra_h = _FRAME_GUESS
    room_w = max(1, available.width() - max(0, extra_w))
    room_h = max(1, available.height() - max(0, extra_h))
    if window.minimumWidth() > room_w or window.minimumHeight() > room_h:
        window.setMinimumSize(min(window.minimumWidth(), room_w), min(window.minimumHeight(), room_h))
    width, height = min(window.width(), room_w), min(window.height(), room_h)
    if (width, height) != (window.width(), window.height()):
        window.resize(width, height)
    frame = window.frameGeometry()
    left = min(max(frame.left(), available.left()), max(available.left(), available.right() - frame.width() + 1))
    top = min(max(frame.top(), available.top()), max(available.top(), available.bottom() - frame.height() + 1))
    if (left, top) != (frame.left(), frame.top()):
        window.move(left, top)


def scrolling_dialog_body(dialog: QDialog, margins: tuple[int, int, int, int]) -> tuple[QVBoxLayout, QVBoxLayout]:
    """確認画面の中身をスクロールする枠に入れ、ボタン行だけは常に下に見えるようにする.

    Returns (body, outer): put the content in body and the action row in outer (after the scroll area). Call
    size_to_body(dialog) once the content is built so a large screen still opens it at full size.
    """
    outer = QVBoxLayout(dialog)
    outer.setContentsMargins(0, 0, 0, margins[3])
    outer.setSpacing(8)
    content = QWidget()
    body = QVBoxLayout(content)
    body.setContentsMargins(margins[0], margins[1], margins[2], 8)
    scroll = QScrollArea()
    scroll.setObjectName("dialogBodyScroll")
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(content)
    outer.addWidget(scroll, 1)
    dialog._body_scroll = scroll
    return body, outer


def size_to_body(dialog: QDialog) -> None:
    """Open the dialog big enough to show the whole body without scrolling (ScreenFit then caps it to the screen)."""
    scroll = dialog._body_scroll
    body = scroll.widget().sizeHint()
    rest = dialog.sizeHint().height() - scroll.sizeHint().height()
    dialog.resize(max(dialog.minimumWidth(), body.width() + scroll.verticalScrollBar().sizeHint().width()),
                  body.height() + max(0, rest) + 4)


class ScreenFit(QObject):
    """アプリ全体で、開いた窓と確認画面を作業領域に収める（小さい画面・150% 表示）."""

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, (QDialog, QMainWindow)) and watched.isWindow():
            fit_to_screen(watched)
            # The real frame is known only once the window is mapped: fit again with it.
            QTimer.singleShot(0, lambda window=watched: _fit_if_alive(window))
        return False


def _fit_if_alive(window: QWidget) -> None:
    try:
        if window.isVisible():
            fit_to_screen(window)
    except RuntimeError:  # deleted before the timer fired
        pass


def install_screen_fit(app: QApplication) -> ScreenFit:
    fit = ScreenFit(app)
    app.installEventFilter(fit)
    return fit


class CsvDropZone(QFrame):
    file_selected = Signal(object)
    rejected = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setProperty("dragActive", False)
        self.setMinimumHeight(190)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.prompt = QLabel("CSV / TXT をここにドロップ")
        self.prompt.setObjectName("sectionTitle")
        self.prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint = QLabel("または")
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.choose_button = QPushButton("ファイルを選択")
        self.choose_button.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.prompt)
        layout.addWidget(hint)
        layout.addWidget(self.choose_button, alignment=Qt.AlignmentFlag.AlignCenter)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            self._set_drag_active(True)
            self.prompt.setText("ここにドロップしてください")
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._reset_drag_state()
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = tuple(
            Path(url.toLocalFile())
            for url in event.mimeData().urls()
            if url.isLocalFile()
        )
        decision = evaluate_csv_drop(paths)
        self._reset_drag_state()
        if decision.accepted_path is not None:
            self.file_selected.emit(decision.accepted_path)
            event.acceptProposedAction()
        else:
            self.rejected.emit(decision.message)
            event.ignore()

    def _reset_drag_state(self) -> None:
        self.prompt.setText("CSV / TXT をここにドロップ")
        self._set_drag_active(False)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)
