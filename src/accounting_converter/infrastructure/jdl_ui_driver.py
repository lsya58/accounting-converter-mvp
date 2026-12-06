"""JDL IBEX 出納帳の画面を操作して、自動入力の操作の列を実行する（Windows・試作）.

pywinauto が必要（Windows だけ。パッケージの依存には入れていない）。
実行は必ず人が PC の前にいるときに行う。試作のあいだは1手ずつ人の確認を待つ（step 必須）。

止める条件（どれか1つでも当てはまれば、その手を打たずに止める）:
- JDL のウィンドウが1つに決まらない（見出しとプロセス名の両方で探す）
- 見出しの会社コードが指定と違う、またはエビデンス用の会社（0002〜0008）でない
- いま前面にある窓が、確かめた JDL のウィンドウ自身か、そのウィンドウが持つダイアログでない
  （キー入力は前面の窓に届くので、途中で別の窓が前に出ると、確かめていない窓に打ってしまう）
- 確認の前に前面が JDL でない（確認を待つあいだは端末が前に出るので、確認の前に前面の JDL の窓を覚え、確認のあとその窓を前に戻してから確かめる）
- 文字を打つ前に、入力欄の日本語入力を OFF にできない
- 人が確認で「止める」を選んだ（確認の関数を渡さないときは、何もしない）
"""
from __future__ import annotations

import time
from typing import Callable

from accounting_converter.application.jdl_account_autoinput import AutoInputPlan, UiAction, check_company

_SEND_KEYS_SPECIAL = set("{}+^%~()")

# JDL IBEX 出納帳のプロセス（2026-12-05 の PC 操作の許可で出た名前。窓を持つのがどれかは初回の実機で確かめる）
JDL_PROCESS_NAMES = frozenset({"suito.exe", "xjobmenu.exe"})


def escape_send_keys(text: str) -> str:
    """pywinauto の send_keys で特別な意味を持つ文字を、文字そのものとして送る形にする。"""
    return "".join("{" + char + "}" if char in _SEND_KEYS_SPECIAL else char for char in text)


def _refuse(_prompt: str) -> bool:
    return False


class _Win32:
    """前面の窓とプロセスを調べる（ctypes。Windows だけ）。テストでは差し替える。"""

    GA_ROOTOWNER = 3

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._wintypes = wintypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def foreground(self) -> int:
        return int(self._user32.GetForegroundWindow() or 0)

    def set_foreground(self, hwnd: int) -> None:
        # SetForegroundWindow だけでは端末から戻らなかった（2026-12-06 実機）。pywinauto の set_focus では戻った
        from pywinauto.controls.hwndwrapper import HwndWrapper

        HwndWrapper(hwnd).set_focus()

    def ime_off_for_focus(self) -> bool:
        """前面の窓のスレッドで入力中の欄の日本語入力を OFF にし、OFF になったかを読み直す。

        JDL は名前の欄に移るたびに日本語入力を ON にする（2026-12-06 実機）。ON のまま送ると、文字が未確定のまま残る。"""
        wintypes = self._wintypes

        class GUITHREADINFO(self._ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT),
            ]

        foreground = self.foreground()
        thread_id = self._user32.GetWindowThreadProcessId(wintypes.HWND(foreground), None)
        info = GUITHREADINFO(cbSize=self._ctypes.sizeof(GUITHREADINFO))
        if not self._user32.GetGUIThreadInfo(thread_id, self._ctypes.byref(info)) or not info.hwndFocus:
            return False
        imm32 = self._ctypes.WinDLL("imm32")
        ime_window = imm32.ImmGetDefaultIMEWnd(info.hwndFocus)
        if not ime_window:
            return True  # 日本語入力が付いていない欄
        WM_IME_CONTROL, IMC_GETOPENSTATUS, IMC_SETOPENSTATUS = 0x0283, 0x0005, 0x0006
        self._user32.SendMessageW(wintypes.HWND(ime_window), WM_IME_CONTROL, IMC_SETOPENSTATUS, 0)
        return self._user32.SendMessageW(wintypes.HWND(ime_window), WM_IME_CONTROL, IMC_GETOPENSTATUS, 0) == 0

    def root_owner(self, hwnd: int) -> int:
        return int(self._user32.GetAncestor(self._wintypes.HWND(hwnd), self.GA_ROOTOWNER) or 0)

    def process_id(self, hwnd: int) -> int:
        pid = self._wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(self._wintypes.HWND(hwnd), self._ctypes.byref(pid))
        return int(pid.value)

    def process_name(self, pid: int) -> str:
        handle = self._kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            size = self._wintypes.DWORD(1024)
            buffer = self._ctypes.create_unicode_buffer(size.value)
            if not self._kernel32.QueryFullProcessImageNameW(handle, 0, buffer, self._ctypes.byref(size)):
                return ""
            return buffer.value.replace("/", "\\").rsplit("\\", 1)[-1].lower()
        finally:
            self._kernel32.CloseHandle(handle)


def foreground_problem(win32, main_handle: int, main_pid: int) -> str | None:
    """前面の窓が、確かめた JDL のウィンドウ自身か、それが持つダイアログか。違えば理由を返す。"""
    hwnd = win32.foreground()
    if not hwnd:
        return "前面の窓が分かりません。何もしないで止めます。"
    if win32.process_id(hwnd) != main_pid:
        return "前面に JDL ではない窓があります。何もしないで止めます。"
    if hwnd != main_handle and win32.root_owner(hwnd) != main_handle:
        return "前面の窓が、確かめた JDL のウィンドウとそのダイアログではありません。何もしないで止めます。"
    return None


JDL_UNNAMED_BUTTON = "ＪＤＬボタン"


def pick_dialog_button(items, prefix: str, dialog_rect):
    """押すボタンの位置（rectangle）を決める。決まらなければ理由（str）を返す。

    items: (名前, rectangle) の一覧（画面の子孫すべて）。
    1. 名前（空白を除く）が prefix で始まるものがちょうど1つなら、それ（検索・補助追加の画面）。
    2. 名前で見つからないときは、名前のない「ＪＤＬボタン」がちょうど2つ、同じ高さで画面の下の方に並ぶ場合だけ、
       左を「確定」とみなす（科目追加の画面。2026-12-06 実機: 左が確定(改行)、右がキャンセル）。
       もう一方はキャンセルなので、見分けを誤っても保存されない側に倒れる。結果は必ず PDF の照合で確かめる。
    """
    named = {(rect.left, rect.top, rect.right, rect.bottom): rect for text, rect in items if text.replace(" ", "").replace("\u3000", "").startswith(prefix)}
    if len(named) == 1:
        return next(iter(named.values()))
    if len(named) > 1:
        return f"ボタン「{prefix}」が {len(named)} 個あります"
    if prefix != "確定":
        return f"ボタン「{prefix}」が見つかりません"
    unnamed = {(rect.left, rect.top, rect.right, rect.bottom): rect for text, rect in items if text == JDL_UNNAMED_BUTTON}
    if len(unnamed) != 2:
        return f"名前のないボタンが {len(unnamed)} 個で、確定ボタンを決められません"
    left, right = sorted(unnamed.values(), key=lambda rect: rect.left)
    height = dialog_rect.bottom - dialog_rect.top
    if abs(left.top - right.top) > 3 or left.top < dialog_rect.top + height * 0.75 or left.right > right.left:
        return "名前のないボタン2つの並びが想定（下の方に横に2つ）と違います"
    return left


class JdlUiDriver:
    def __init__(
        self,
        title_pattern: str = ".*出納帳.*",
        confirm: Callable[[str], bool] = _refuse,
        process_names: frozenset[str] = JDL_PROCESS_NAMES,
        win32=None,
    ) -> None:
        self.title_pattern = title_pattern
        self.confirm = confirm  # 既定は「拒否」。渡さなければ1手も打たない（fail-closed）
        self.process_names = process_names
        self._win32 = win32
        self.pause = time.sleep

    @property
    def win32(self):
        if self._win32 is None:
            self._win32 = _Win32()
        return self._win32

    def _window(self):
        from pywinauto import Desktop  # Windows だけ

        candidates = [
            window
            for window in Desktop(backend="uia").windows(title_re=self.title_pattern, visible_only=True)
            if self.win32.process_name(window.process_id()) in self.process_names
        ]
        if len(candidates) != 1:
            raise RuntimeError(f"JDL のウィンドウが1つに決まりません（{len(candidates)} 個）。何もしないで止めます。")
        return candidates[0]

    def run(self, plan: AutoInputPlan, *, step: bool, evidence_only: bool) -> int:
        if not step:
            raise RuntimeError("試作のあいだは1手ずつ確認する（--step）ときだけ動かします。")
        window = self._window()
        main_handle, main_pid = window.handle, window.process_id()
        self._main_handle = main_handle
        reason = check_company(window.window_text(), plan.company_code, evidence_only=evidence_only)
        if reason:
            raise RuntimeError(reason)
        window.set_focus()
        self.pause(0.3)
        for number, action in enumerate(plan.actions, start=1):
            # 確認を待つあいだは端末が前面になる。いま前面の JDL の窓（main かそのダイアログ）を覚えておき、確認のあとに戻す
            reason = foreground_problem(self.win32, main_handle, main_pid)
            if reason:
                raise RuntimeError(f"{number} 手目の確認の前: {reason}")
            jdl_front = self.win32.foreground()
            if not self.confirm(f"{number}. {action.describe()}"):
                print(f"{number} 手目の前で止めました。ここまでの登録は、科目一覧 PDF の照合で確かめてください。")
                return number - 1
            self.win32.set_foreground(jdl_front)
            self.pause(0.3)
            # 打つ直前に、開いている会社と前面の窓をもう一度確かめる（確認を待つあいだに変わることがある）
            reason = check_company(window.window_text(), plan.company_code, evidence_only=evidence_only)
            reason = reason or foreground_problem(self.win32, main_handle, main_pid)
            if reason:
                raise RuntimeError(f"{number} 手目の前: {reason}")
            self._do(window, action)
        return len(plan.actions)

    def _do(self, window, action: UiAction) -> None:
        from pywinauto.keyboard import send_keys

        if action.kind == "press_button":
            # Desktop().windows() が返す UIAWrapper には child_window がないので、handle で窓を指定し直す（2026-12-06 実機）
            from pywinauto import Desktop

            spec = Desktop(backend="uia").window(handle=window.handle)
            spec.child_window(auto_id=action.value, control_type="Button").click_input()
        elif action.kind == "press_dialog_button":
            dialog_title, button_prefix = action.value.split("|", 1)
            from pywinauto import Desktop

            dialogs = [
                candidate
                for candidate in Desktop(backend="win32").windows(title_re=f".*{dialog_title}.*", visible_only=True)
                if self.win32.root_owner(candidate.handle) == self._main_handle
            ]
            if len(dialogs) != 1:
                raise RuntimeError(f"画面「{dialog_title}」が1つに決まりません（{len(dialogs)} 個）。何もしないで止めます。")
            spec = Desktop(backend="uia").window(handle=dialogs[0].handle)
            target = pick_dialog_button(
                [(item.window_text(), item.rectangle()) for item in spec.descendants()],
                button_prefix,
                spec.rectangle(),
            )
            if isinstance(target, str):
                raise RuntimeError(f"画面「{dialog_title}」: {target}。何もしないで止めます。")
            matches = [item for item in spec.descendants() if item.rectangle() == target]
            matches[0].click_input()
        elif action.kind == "type_text":
            # 入力欄は画面に1つの独自部品が動く作りで、コントロールを特定して打てない。
            # そのため send_keys（前面の窓へ）を使い、直前に foreground_problem で前面の窓を確かめている。
            if not self.win32.ime_off_for_focus():
                raise RuntimeError("入力欄の日本語入力を OFF にできません（文字が未確定のまま残るおそれ）。何もしないで止めます。")
            send_keys(escape_send_keys(action.value), with_spaces=True, pause=0.02)
        elif action.kind == "key":
            send_keys({"TAB": "{TAB}", "ENTER": "{ENTER}", "CLEAR": "{HOME}+{END}"}[action.value])
        elif action.kind == "expect_dialog":
            # 検索・科目追加・補助追加の画面は子ではなく、JDL のウィンドウが持つ独立した窓（2026-12-06 実機）
            from pywinauto import Desktop

            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                for candidate in Desktop(backend="win32").windows(title_re=f".*{action.value}.*", visible_only=True):
                    if self.win32.root_owner(candidate.handle) == self._main_handle:
                        return
                time.sleep(0.2)
            raise RuntimeError(f"画面「{action.value}」が出ません。何もしないで止めます。")
        else:
            raise ValueError(f"知らない操作です: {action.kind}")
        time.sleep(0.3)
