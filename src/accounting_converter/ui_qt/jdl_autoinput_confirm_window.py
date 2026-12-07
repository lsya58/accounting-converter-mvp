"""科目の自動入力の確認の窓（マウスだけで押す）。設計: docs/development/jdl_account_autoinput_confirm_window.md

- 前面を奪わない最前面の小さい窓。JDL の入力画面には重ねない（重ならない場所がなければ止める）。
- ボタンはマウスでしか押せない（窓は入力を受け取らない・ボタンは NoFocus・キーは捨てる）。
- 緑・黄のボタンは、出てから 1 秒は押せない。「保存する」は黄のときだけ。
- 実行のあいだ、人のキーがあったら次の手の前で止める（どのキーかは記録しない）。
- 窓が閉じられた・アプリが終わった・答えが来ない、はどれも「止める」。

ドライバーは別のスレッドで動き、ConfirmSession を通してこの窓に聞く。
"""

from __future__ import annotations

import threading
import time
from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from accounting_converter.application.jdl_autoinput_placement import place, placement_problem

ANSWER_TIMEOUT_SECONDS = 30 * 60
# 窓の大きさは状態が変わっても変えない。押したあとしばらくは動かさない（2026-12-07 実機: 保存を押したあと、
# 窓の大きさ・位置が変わり、続けてのクリックが下の JDL の「確定」に当たったとみられる）
WINDOW_SIZE = (480, 440)
NO_MOVE_AFTER_CLICK_SECONDS = 2.0
JOIN_TIMEOUT_SECONDS = 330
PRESS_DELAY_MS = 1000

STYLES = {
    "busy": ("#c62828", "white"),
    "ask": ("#2e7d32", "white"),
    "save": ("#f9a825", "black"),
    "done": ("#eeeeee", "black"),
}
BUSY_TEXT = "入力中です。マウスとキーボードに触らないでください。\nJDL の画面をクリックしたり、キーを押したりすると、そこで止まります。"
MOUSE_ONLY = "ボタンはマウスで押してください（キーボードは使いません。キーを押すと止まります）。押したら、マウスから手を離してください。"


class ConfirmSession:
    """ドライバーのスレッドと窓のあいだの答えの受け渡し（スレッドをまたいで安全）。"""

    def __init__(self, timeout: float = ANSWER_TIMEOUT_SECONDS) -> None:
        self._lock = threading.Lock()
        self._answered = threading.Event()
        self._answer = False
        self._stop_reason: str | None = None
        self.timeout = timeout

    def stop(self, reason: str) -> None:
        with self._lock:
            if self._stop_reason is None:
                self._stop_reason = reason
            self._answer = False
            self._answered.set()  # 待っている確認は「やめる」で返す

    def should_stop(self) -> str | None:
        with self._lock:
            return self._stop_reason

    def begin_question(self) -> None:
        with self._lock:
            self._answer = False
            if self._stop_reason is None:  # 止めたあとは、待たずに「やめる」で返す
                self._answered.clear()

    def answer(self, value: bool) -> None:
        with self._lock:
            if self._stop_reason is not None:
                value = False
            self._answer = value
            self._answered.set()

    def wait_answer(self) -> bool:
        deadline = time.monotonic() + self.timeout
        while not self._answered.wait(0.2):
            if self.should_stop():
                return False
            if time.monotonic() > deadline:
                self.stop(f"{int(self.timeout // 60)} 分のあいだ答えがありませんでした")
                return False
        with self._lock:
            return self._answer and self._stop_reason is None


class _Bridge(QObject):
    """別のスレッドから窓へ頼むためのシグナル（窓のスレッドで受ける）。"""

    question = Signal(str, str)
    busy = Signal()
    finished = Signal(str)


class ConfirmWindow(QWidget):
    closed = Signal()

    def __init__(self, session: ConfirmSession, win32=None, press_delay_ms: int = PRESS_DELAY_MS, poll_ms: int = 300) -> None:
        super().__init__(
            None,
            Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.FramelessWindowHint,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWindowTitle("自動入力の確認")
        self.session = session
        self.win32 = win32
        self.press_delay_ms = press_delay_ms
        self.state = "busy"
        self._token = 0
        self._delay_passed = False
        self._placement_ok = win32 is None  # Windows でなければ置き方は確かめない（テスト）
        self._placement_failures = 0
        self._watching = False
        self.jdl_root: Callable[[], int] | None = None  # JDL 本体の窓（分かれば、その画面だけを避ける）

        self.title = QLabel()
        self.body = QLabel()
        self.body.setWordWrap(True)
        self.note = QLabel()
        self.note.setWordWrap(True)
        self.primary = QPushButton()
        self.cancel = QPushButton("やめる")
        self.stop_button = QPushButton("止める")
        self.close_button = QPushButton("閉じる")
        for button in (self.primary, self.cancel, self.stop_button, self.close_button):
            button.setFocusPolicy(Qt.NoFocus)
            button.setAutoDefault(False)
            button.setDefault(False)
            button.setMinimumHeight(40)
            button.installEventFilter(self)  # ボタンに届いたキー（Space など）も捨てる
        self.primary.clicked.connect(lambda: self._clicked(True))
        self.cancel.clicked.connect(lambda: self._clicked(False))
        self.stop_button.clicked.connect(lambda: self.session.stop("「止める」が押されました"))
        self.close_button.clicked.connect(self._close_after_done)
        buttons = QHBoxLayout()
        buttons.addWidget(self.primary)
        buttons.addStretch(1)  # 「やめる」は保存する側から離す
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        self.body_area = QScrollArea()
        self.body_area.setWidget(self.body)
        self.body_area.setWidgetResizable(True)
        self.body_area.setFocusPolicy(Qt.NoFocus)
        layout.addWidget(self.body_area, 1)
        layout.addWidget(self.note)
        layout.addLayout(buttons)
        self.setFixedSize(*WINDOW_SIZE)
        self._last_click = 0.0

        self.bridge = _Bridge()
        self.bridge.question.connect(self.show_question)
        self.bridge.busy.connect(self.show_busy)
        self.bridge.finished.connect(self.show_done)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._keep_placed)
        self._timer.start(poll_ms)
        self.show_busy()

    # --- ドライバーのスレッドから呼ぶ ---
    def confirm(self, prompt: str) -> bool:
        return self._ask("ask", prompt)

    def confirm_save(self, prompt: str) -> bool:
        return self._ask("save", prompt)

    def _ask(self, kind: str, prompt: str) -> bool:
        if self.session.should_stop():
            return False
        self.session.begin_question()
        self.bridge.question.emit(kind, prompt)
        answer = self.session.wait_answer()
        self.bridge.busy.emit()
        return answer

    # --- 窓のスレッド ---
    def show_busy(self) -> None:
        self._set_state("busy", "入力中", BUSY_TEXT, "")

    def show_question(self, kind: str, prompt: str) -> None:
        if kind == "save":
            title = "保存の確認（取り消せません）"
            note = (
                "JDL の画面で名前と略名称を見て、予定どおりなら、この窓の「保存する」を押してください。"
                "JDL の画面のボタン（確定など）は押さないでください。プログラムが押します。\n" + MOUSE_ONLY
            )
        else:
            title = "次の1件の確認"
            note = MOUSE_ONLY
        self._set_state(kind, title, prompt, note)

    def show_done(self, message: str) -> None:
        self.stop_watching_keys()
        self._set_state("done", "終わりました（止まりました）。もう触って大丈夫です", message, "")

    def _set_state(self, state: str, title: str, body: str, note: str) -> None:
        self.state = state
        self._token += 1
        self._delay_passed = False
        background, foreground = STYLES[state]
        self.setStyleSheet(f"QWidget {{ background: {background}; color: {foreground}; font-size: 14px; }} QPushButton {{ background: white; color: black; }}")
        self.title.setText(f"<b>{title}</b>")
        self.body.setText(body)
        self.body.setVisible(True)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.primary.setText("保存する" if state == "save" else "進める")
        self.primary.setVisible(state in ("ask", "save"))
        self.cancel.setVisible(state in ("ask", "save"))
        self.stop_button.setVisible(state == "busy")
        self.close_button.setVisible(state == "done")
        self._refresh_enabled()
        token = self._token
        QTimer.singleShot(self.press_delay_ms, lambda: self._delay_done(token))
        self._keep_placed()

    def _delay_done(self, token: int) -> None:
        if token == self._token:
            self._delay_passed = True
            self._refresh_enabled()

    def _refresh_enabled(self) -> None:
        asking = self.state in ("ask", "save")
        ready = asking and self._delay_passed and self._placement_ok
        self.primary.setEnabled(ready)
        self.cancel.setEnabled(asking and self._delay_passed)
        self.stop_button.setEnabled(True)
        self.close_button.setEnabled(True)

    def _clicked(self, value: bool) -> None:
        self._last_click = time.monotonic()
        if self.state not in ("ask", "save") or not self._delay_passed:
            return
        if value and not self._placement_ok:
            return
        self.show_busy()
        self.session.answer(value)

    def _close_after_done(self) -> None:
        self.close()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() in (QEvent.KeyPress, QEvent.KeyRelease, QEvent.ShortcutOverride, QEvent.Shortcut):
            return True  # キーでは押せない
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - キーでは何も押さない
        event.accept()

    def keyReleaseEvent(self, event) -> None:  # noqa: N802
        event.accept()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.state != "done":
            self.session.stop("確認の窓が閉じられました")
        self.stop_watching_keys()
        event.accept()
        self.closed.emit()

    # --- 置き方 ---
    def _keep_placed(self) -> None:
        if self.win32 is None or not self.isVisible():
            return
        problem = self._place_once()
        self._placement_ok = problem is None
        self._placement_failures = 0 if problem is None else self._placement_failures + 1
        self._refresh_enabled()
        # 拡大率の違うモニターへ移った直後は大きさが追いつかないことがあるので、2回続けて駄目なら止める
        if problem and self._placement_failures >= 2 and self.state != "done":
            self.session.stop(problem + "（画面が狭いか、モニターをまたいでいます）")

    def _place_once(self) -> str | None:
        hwnd = int(self.winId())
        root = self.jdl_root() if self.jdl_root else 0
        try:
            avoid = self.win32.input_dialog_rect(root) if root else self.win32.input_dialog_rect()
        except RuntimeError as error:
            return str(error)
        areas = self.win32.work_areas()
        current = self.win32.window_rect(hwnd)
        if current is None:
            return "確認の窓の位置が読めません"
        size = (current[2] - current[0], current[3] - current[1])
        target = place(size, avoid, areas)
        if target is None and self.state in ("ask", "save"):
            # 確認のときは本文（予定の一覧）を隠さない。見えないまま押せないよう、置けなければ止める側
            return "確認の窓を、予定が見える大きさで JDL の画面に重ならない場所に置けません"
        if target is None:
            return "確認の窓を JDL の画面に重ならない場所に置けません"
        if (target[0], target[1]) != (current[0], current[1]):
            if time.monotonic() - self._last_click < NO_MOVE_AFTER_CLICK_SECONDS:
                # 押した直後は動かさない（続けてのクリックが JDL に当たらないように）。今の位置で確かめる
                return placement_problem(current, avoid, areas)
            self.win32.move(hwnd, target[0], target[1])
        actual = self.win32.window_rect(hwnd)
        if actual is None:
            return "確認の窓の位置が読めません"
        return placement_problem(actual, avoid, areas)

    # --- 人のキーの見張り（Windows だけ） ---
    def start_watching_keys(self) -> None:
        if self.win32 is None or self._watching:
            return
        self.win32.watch_keys(lambda: self.session.stop("キーボードが押されました（入力のあいだはキーを押さないでください）"))
        self._watching = True

    def stop_watching_keys(self) -> None:
        if self.win32 is not None and self._watching:
            self.win32.stop_watching_keys()
        self._watching = False

    def nativeEvent(self, event_type, message):  # noqa: N802
        """Windows: 窓をクリックしても前面にしない（WM_MOUSEACTIVATE に MA_NOACTIVATE を返す）。
        2026-12-07 実機: 保存の確認で押したあと、JDL の科目追加の画面が前面から外れた。"""
        if self.win32 is not None and bytes(event_type) == b"windows_generic_MSG":
            try:
                import ctypes
                from ctypes import wintypes

                msg = wintypes.MSG.from_address(int(message))
                if msg.message == 0x0021:  # WM_MOUSEACTIVATE
                    return True, 3  # MA_NOACTIVATE
            except Exception:  # noqa: BLE001 - 読めなければ Qt に任せる（前面の確かめはドライバーが行う）
                pass
        return super().nativeEvent(event_type, message)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self.win32 is not None:
            self.win32.make_no_activate(int(self.winId()))


def run_with_confirm_window(work: Callable[[ConfirmWindow], str], win32=None) -> None:
    """確認の窓を出し、work(window) を別のスレッドで動かす。work が返した文を「終わり」に出す。

    work の中の例外は呼び出し側で扱う（ここでは窓に「止まりました」と出すだけ）。
    キーの見張りは窓を出しているあいだだけ。終わったら必ず外す。"""
    app = QApplication.instance() or QApplication([])
    session = ConfirmSession()
    window = ConfirmWindow(session, win32=win32)
    window.closed.connect(app.quit)
    window.show()
    result: dict[str, object] = {}

    def target() -> None:
        message = "終わりました。黒い窓の案内に沿って、科目一覧の PDF で照合してください。"
        try:
            message = work(window) or message
        except BaseException as error:  # noqa: BLE001 - 呼び出し側へ渡す
            result["error"] = error
            message = f"止まりました: {error}"
        finally:
            window.bridge.finished.emit(message)

    thread = threading.Thread(target=target, daemon=True)
    try:
        window.start_watching_keys()  # 始められなければ例外（入力は始めない）
        thread.start()
        app.exec()
    finally:
        window.stop_watching_keys()
        session.stop("確認の窓が閉じられました")
        if thread.is_alive():
            # 止めたあと、ドライバーは次の手の前で止まる（科目追加を人が閉じるのを待つときは最大 300 秒）
            thread.join(JOIN_TIMEOUT_SECONDS)
    if thread.is_alive():
        raise RuntimeError("入力の処理が止まりません。JDL の画面を確かめ、開いている画面はキャンセルで閉じてください。")
    if "error" in result:
        raise result["error"]  # type: ignore[misc]
