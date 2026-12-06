"""確認の窓のための Windows の呼び出し（ctypes。Windows だけ）。テストでは偽物に差し替える。

- 画面の作業領域・窓の外枠（位置だけ。中身や見出しは読まない）
- 前面を奪わない最前面の窓にする（WS_EX_NOACTIVATE）
- 人のキーの見張り（WH_KEYBOARD_LL）: 「人のキーがあったか」だけを知る。どのキーかは記録も表示もしない。
  キーは横取りしない（次へ必ず渡す）。自分で送ったキー（LLKHF_INJECTED）は数えない。
"""

from __future__ import annotations

from typing import Callable

Rect = tuple[int, int, int, int]

GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOACTIVATE = 0x0001, 0x0010
WH_KEYBOARD_LL = 13
LLKHF_INJECTED = 0x10
GA_ROOTOWNER = 3


class Win32ForConfirmWindow:
    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._w = ctypes, wintypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u, w = self._user32, wintypes
        u.GetForegroundWindow.restype = w.HWND
        u.GetAncestor.argtypes = [w.HWND, w.UINT]
        u.GetAncestor.restype = w.HWND
        u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
        u.GetWindowRect.restype = w.BOOL
        u.IsWindowVisible.argtypes = [w.HWND]
        u.IsWindowVisible.restype = w.BOOL
        self._monitor_proc_type = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)
        self._enum_proc_type = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        u.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.POINTER(w.RECT), self._monitor_proc_type, w.LPARAM]
        u.EnumDisplayMonitors.restype = w.BOOL
        u.EnumWindows.argtypes = [self._enum_proc_type, w.LPARAM]
        u.EnumWindows.restype = w.BOOL
        u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.c_void_p]
        u.GetMonitorInfoW.restype = w.BOOL
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
        u.GetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int]
        u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        u.SetWindowLongPtrW.argtypes = [w.HWND, ctypes.c_int, ctypes.c_ssize_t]
        u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        self._hook = None
        self._hook_proc = None

    # --- 位置 ---
    def window_rect(self, hwnd: int) -> Rect | None:
        """窓の外枠。読めない・大きさが 0 なら None（呼び出し側は止める側に倒す）。"""
        rect = self._w.RECT()
        if not self._user32.GetWindowRect(self._w.HWND(hwnd), self._ctypes.byref(rect)):
            return None
        if rect.right <= rect.left or rect.bottom <= rect.top:
            return None
        return (rect.left, rect.top, rect.right, rect.bottom)

    def work_areas(self) -> list[Rect]:
        ctypes, w = self._ctypes, self._w

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

        areas: list[Rect] = []
        proc_type = self._monitor_proc_type

        def collect(monitor, _hdc, _rect, _data):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if self._user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                r = info.rcWork
                areas.append((r.left, r.top, r.right, r.bottom))
            return True

        self._user32.EnumDisplayMonitors(None, None, proc_type(collect), 0)
        return areas

    def input_dialog_rect(self, jdl_root: int = 0) -> Rect | None:
        """JDL 本体（jdl_root。分からなければ前面の窓の持ち主）が持つ、見えている画面（検索・科目追加・補助追加）すべてを囲む外枠。

        前面でない瞬間の画面も避ける（前面だけを見ると、その瞬間に重なる場所へ置いてしまう）。
        画面がなければ None。外枠が読めなければ RuntimeError（止める側）。"""
        u = self._user32
        root = int(jdl_root or 0)
        if not root:
            front = u.GetForegroundWindow()
            if not front:
                return None
            root = int(u.GetAncestor(front, GA_ROOTOWNER) or 0)
        if not root:
            return None
        pid = self._w.DWORD()
        u.GetWindowThreadProcessId(self._w.HWND(root), self._ctypes.byref(pid))
        if pid.value == self._kernel32.GetCurrentProcessId():
            return None  # 自分の窓
        owned: list[int] = []

        def collect(hwnd, _data):
            handle = int(hwnd or 0)
            if handle and handle != root and u.IsWindowVisible(hwnd) and int(u.GetAncestor(hwnd, GA_ROOTOWNER) or 0) == root:
                owned.append(handle)
            return True

        u.EnumWindows(self._enum_proc_type(collect), 0)
        rects = []
        for handle in owned:
            rect = self.window_rect(handle)
            if rect is None:
                raise RuntimeError("JDL の画面の位置が読めません")
            rects.append(rect)
        if not rects:
            return None
        return (min(r[0] for r in rects), min(r[1] for r in rects), max(r[2] for r in rects), max(r[3] for r in rects))

    def make_no_activate(self, hwnd: int) -> None:
        u, h = self._user32, self._w.HWND(hwnd)
        style = u.GetWindowLongPtrW(h, GWL_EXSTYLE)
        u.SetWindowLongPtrW(h, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOPMOST)

    def move(self, hwnd: int, left: int, top: int) -> None:
        self._user32.SetWindowPos(self._w.HWND(hwnd), self._w.HWND(HWND_TOPMOST), left, top, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE)

    # --- 人のキーの見張り ---
    def watch_keys(self, on_human_key: Callable[[], None]) -> None:
        """呼んだスレッド（メッセージを回している Qt の主スレッド）で見張りを始める。"""
        if self._hook:
            return
        ctypes, w = self._ctypes, self._w

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("vkCode", w.DWORD), ("scanCode", w.DWORD), ("flags", w.DWORD), ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        proc_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, w.WPARAM, w.LPARAM)
        u = self._user32
        u.CallNextHookEx.argtypes = [w.HHOOK, ctypes.c_int, w.WPARAM, w.LPARAM]
        u.CallNextHookEx.restype = ctypes.c_ssize_t
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, w.HINSTANCE, w.DWORD]
        u.SetWindowsHookExW.restype = w.HHOOK
        u.UnhookWindowsHookEx.argtypes = [w.HHOOK]

        def proc(code, wparam, lparam):
            if code >= 0:
                info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not info.flags & LLKHF_INJECTED:
                    on_human_key()  # どのキーかは渡さない
            return u.CallNextHookEx(None, code, wparam, lparam)  # 横取りしない

        self._hook_proc = proc_type(proc)
        self._hook = u.SetWindowsHookExW(WH_KEYBOARD_LL, self._hook_proc, None, 0)
        if not self._hook:
            self._hook_proc = None
            raise RuntimeError("人のキーの見張りを始められません。自動入力はしないで止めます。")

    def stop_watching_keys(self) -> None:
        if self._hook:
            self._user32.UnhookWindowsHookEx(self._hook)
        self._hook = None
        self._hook_proc = None
