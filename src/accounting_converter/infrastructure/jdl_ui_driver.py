"""JDL IBEX 出納帳の画面を操作して、自動入力の操作の列を実行する（Windows・試作）.

pywinauto が必要（Windows だけ。パッケージの依存には入れていない）。
実行は必ず人が PC の前にいるときに行う。試作のあいだは人の確認を待つ（step 必須。1件ごとに1回と、確定・実行の直前に画面を見てもう1回）。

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
from pathlib import Path
from typing import Callable

from accounting_converter.application.jdl_account_autoinput import AutoInputPlan, UiAction, check_company, first_account_parent, known_jdl_message
from accounting_converter.application.jdl_autoinput_environment import EnvironmentFingerprint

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
        self._imm32 = ctypes.WinDLL("imm32")
        self._advapi = ctypes.WinDLL("advapi32")
        self._declare()

    def _declare(self) -> None:
        """64bit の Python では、型を指定しないとハンドル（GetCurrentProcess の -1 など）が 32bit に切られる。
        2026-12-06 実機: 自分の権限が読めず「JDL が管理者で動いている」と誤って止まった。すべて型を指定する。"""
        ctypes, w = self._ctypes, self._wintypes
        k, u, i, a = self._kernel32, self._user32, self._imm32, self._advapi
        k.GetCurrentProcess.restype = w.HANDLE
        k.GetCurrentProcess.argtypes = []
        k.OpenProcess.restype = w.HANDLE
        k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        k.CloseHandle.argtypes = [w.HANDLE]
        k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
        k.IsWow64Process.argtypes = [w.HANDLE, ctypes.POINTER(w.BOOL)]
        u.GetForegroundWindow.restype = w.HWND
        u.GetAncestor.restype = w.HWND
        u.GetAncestor.argtypes = [w.HWND, w.UINT]
        u.GetWindowThreadProcessId.restype = w.DWORD
        u.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        u.GetKeyboardLayout.restype = ctypes.c_void_p
        u.GetKeyboardLayout.argtypes = [w.DWORD]
        u.SendMessageW.restype = ctypes.c_ssize_t
        u.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        u.AttachThreadInput.argtypes = [w.DWORD, w.DWORD, w.BOOL]
        k.GetCurrentThreadId.restype = w.DWORD
        u.BringWindowToTop.argtypes = [w.HWND]
        u.SetForegroundWindow.argtypes = [w.HWND]
        u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
        i.ImmGetDefaultIMEWnd.restype = w.HWND
        i.ImmGetDefaultIMEWnd.argtypes = [w.HWND]
        i.ImmGetDescriptionW.argtypes = [ctypes.c_void_p, w.LPWSTR, w.UINT]
        a.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
        a.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD)]
        a.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
        a.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
        a.GetSidSubAuthority.restype = ctypes.POINTER(w.DWORD)
        a.GetSidSubAuthority.argtypes = [ctypes.c_void_p, w.DWORD]

    def own_integrity(self) -> int | None:
        return self._integrity(self._kernel32.GetCurrentProcess())

    def foreground(self) -> int:
        return int(self._user32.GetForegroundWindow() or 0)

    def input_ticks(self) -> tuple[int, int] | None:
        """(最後の入力の時刻, いまの時刻)。単位はミリ秒（GetTickCount、約49日で一周）。読めなければ None。
        キーもマウスも、自分で送ったものも含む。"""
        ctypes, w = self._ctypes, self._wintypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", w.UINT), ("dwTime", w.DWORD)]

        info = LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if not self._user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        return int(info.dwTime), int(self._kernel32.GetTickCount())

    def set_foreground(self, hwnd: int) -> None:
        """窓を前に出す。すでに前面なら何もしない（入力位置を動かさない）。

        2026-12-06 実機: pywinauto の set_focus は、すでに前面の画面にも働き、マウスを画面の外へ動かしてから
        前面を切り替える。そのあと入力位置がなくなり、ESC が届かない・日本語入力を OFF にできないことがあった。
        自前で、入力のつながりを一時的に結んでから前に出す（マウスは動かさない）。"""
        if self.foreground() == hwnd:
            return
        u, k = self._user32, self._kernel32
        current = k.GetCurrentThreadId()
        front_thread = u.GetWindowThreadProcessId(self.foreground(), None)
        target_thread = u.GetWindowThreadProcessId(hwnd, None)
        attached = []
        for thread in {front_thread, target_thread} - {current, 0}:
            if u.AttachThreadInput(current, thread, True):
                attached.append(thread)
        try:
            u.BringWindowToTop(self._wintypes.HWND(hwnd))
            u.SetForegroundWindow(self._wintypes.HWND(hwnd))
        finally:
            for thread in attached:
                u.AttachThreadInput(current, thread, False)

    def root(self, hwnd: int) -> int:
        """その部品が属する最上位の窓（GA_ROOT）。"""
        return int(self._user32.GetAncestor(self._wintypes.HWND(hwnd), 2) or 0)

    def class_name(self, hwnd: int) -> str:
        """窓の種類の名前（見出しは顧問先名を含みうるので使わない）。"""
        buffer = self._ctypes.create_unicode_buffer(256)
        self._user32.GetClassNameW(self._wintypes.HWND(hwnd), buffer, 256)
        return buffer.value

    def focus(self) -> int:
        """前面の窓のスレッドで、いま入力を受けている部品（hwndFocus）。分からなければ 0。"""
        wintypes = self._wintypes

        class GUITHREADINFO(self._ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND), ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT),
            ]

        thread_id = self._user32.GetWindowThreadProcessId(self.foreground(), None)
        info = GUITHREADINFO(cbSize=self._ctypes.sizeof(GUITHREADINFO))
        if not self._user32.GetGUIThreadInfo(thread_id, self._ctypes.byref(info)):
            return 0
        return int(info.hwndFocus or 0)

    def ime_off_for_focus(self) -> bool:
        """入力中の欄の日本語入力を OFF にし、OFF になったかを読み直す。

        JDL は名前の欄に移るたびに日本語入力を ON にする（2026-12-06 実機）。ON のまま送ると、文字が未確定のまま残る。"""
        focus = self.focus()
        if not focus:
            return False
        ime_window = self._imm32.ImmGetDefaultIMEWnd(self._wintypes.HWND(focus))
        if not ime_window:
            return True  # 日本語入力が付いていない欄
        WM_IME_CONTROL, IMC_GETOPENSTATUS, IMC_SETOPENSTATUS = 0x0283, 0x0005, 0x0006
        self._user32.SendMessageW(self._wintypes.HWND(ime_window), WM_IME_CONTROL, IMC_SETOPENSTATUS, 0)
        return self._user32.SendMessageW(self._wintypes.HWND(ime_window), WM_IME_CONTROL, IMC_GETOPENSTATUS, 0) == 0

    def ime_open_for_focus(self) -> bool | None:
        """入力中の欄の日本語入力が ON か。欄がなければ None（分からない＝止める側）。"""
        focus = self.focus()
        if not focus:
            return None
        ime_window = self._imm32.ImmGetDefaultIMEWnd(self._wintypes.HWND(focus))
        if not ime_window:
            return False
        return self._user32.SendMessageW(self._wintypes.HWND(ime_window), 0x0283, 0x0005, 0) != 0

    def ime_composes_for_focus(self) -> bool | None:
        """入力中の欄で、打った文字が変換の途中（未確定）になりうるか。

        日本語入力が OFF なら False。ON でも変換モードに「日本語（NATIVE）」がなければ（半角英数）False。
        2026-12-06 実験: JDL は検索のコード欄だけ、OFF にしても約 0.05 秒で ON に戻すが、変換モードは半角英数（0x10）のまま。
        名前の欄（正式名称・略名称）は、ON のとき変換モード 0x19（ひらがな）。欄がなければ None（分からない＝止める側）。"""
        focus = self.focus()
        if not focus:
            return None
        ime_window = self._imm32.ImmGetDefaultIMEWnd(self._wintypes.HWND(focus))
        if not ime_window:
            return False
        send = self._user32.SendMessageW
        if send(self._wintypes.HWND(ime_window), 0x0283, 0x0005, 0) == 0:  # IMC_GETOPENSTATUS
            return False
        conversion = send(self._wintypes.HWND(ime_window), 0x0283, 0x0001, 0)  # IMC_GETCONVERSIONMODE
        return bool(conversion & 0x0001)  # IME_CMODE_NATIVE

    def ime_alphanumeric_for_focus(self) -> None:
        """入力中の欄の変換モードを半角英数（0）にする（OFF に加えた二重の守り。JDL は名前の欄でこれを戻さなかった）。"""
        focus = self.focus()
        ime_window = self._imm32.ImmGetDefaultIMEWnd(self._wintypes.HWND(focus)) if focus else None
        if ime_window:
            self._user32.SendMessageW(self._wintypes.HWND(ime_window), 0x0283, 0x0002, 0)  # IMC_SETCONVERSIONMODE

    # --- 環境の指紋（読めないものは安全側の値にする） ---
    def process_path(self, pid: int) -> str:
        handle = self._kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ""
        try:
            size = self._wintypes.DWORD(1024)
            buffer = self._ctypes.create_unicode_buffer(size.value)
            if not self._kernel32.QueryFullProcessImageNameW(handle, 0, buffer, self._ctypes.byref(size)):
                return ""
            return buffer.value
        finally:
            self._kernel32.CloseHandle(handle)

    def file_version(self, path: str) -> tuple[str, str]:
        """(製品名, ファイルバージョン)。読めなければ空。"""
        version = self._ctypes.WinDLL("version")
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return "", ""
        data = self._ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, data):
            return "", ""
        pointer, length = self._ctypes.c_void_p(), self._wintypes.UINT()
        product = ""
        if version.VerQueryValueW(data, "\\VarFileInfo\\Translation", self._ctypes.byref(pointer), self._ctypes.byref(length)) and length.value >= 4:
            lang = self._ctypes.cast(pointer, self._ctypes.POINTER(self._wintypes.WORD * 2)).contents
            sub = f"\\StringFileInfo\\{lang[0]:04x}{lang[1]:04x}\\ProductName"
            if version.VerQueryValueW(data, sub, self._ctypes.byref(pointer), self._ctypes.byref(length)) and length.value:
                product = self._ctypes.wstring_at(pointer, length.value).rstrip("\x00")

        class VS_FIXEDFILEINFO(self._ctypes.Structure):
            _fields_ = [(name, self._wintypes.DWORD) for name in (
                "sig", "struc", "ms", "ls", "pms", "pls", "mask", "flags", "os", "type", "subtype", "dms", "dls")]

        if not version.VerQueryValueW(data, "\\", self._ctypes.byref(pointer), self._ctypes.byref(length)):
            return product, ""
        info = self._ctypes.cast(pointer, self._ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        return product, f"{info.ms >> 16}.{info.ms & 0xFFFF}.{info.ls >> 16}.{info.ls & 0xFFFF}"

    def is_32bit_process(self, pid: int) -> bool:
        handle = self._kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            wow = self._wintypes.BOOL()
            return bool(self._kernel32.IsWow64Process(handle, self._ctypes.byref(wow)) and wow.value)
        finally:
            self._kernel32.CloseHandle(handle)

    def _integrity(self, process_handle) -> int | None:
        advapi = self._advapi
        token = self._wintypes.HANDLE()
        if not advapi.OpenProcessToken(process_handle, 0x0008, self._ctypes.byref(token)):  # TOKEN_QUERY
            return None
        try:
            needed = self._wintypes.DWORD()
            advapi.GetTokenInformation(token, 25, None, 0, self._ctypes.byref(needed))  # TokenIntegrityLevel
            buffer = self._ctypes.create_string_buffer(needed.value)
            if not advapi.GetTokenInformation(token, 25, buffer, needed, self._ctypes.byref(needed)):
                return None
            sid = self._ctypes.cast(buffer, self._ctypes.POINTER(self._ctypes.c_void_p))[0]
            return int(advapi.GetSidSubAuthority(sid, advapi.GetSidSubAuthorityCount(sid)[0] - 1)[0])
        finally:
            self._kernel32.CloseHandle(token)

    def runs_with_higher_privilege(self, pid: int) -> bool:
        """JDL のプロセスが自分より高い整合性レベルか。読めなければ「高い」とみなす（止まる側）。"""
        own = self.own_integrity()
        handle = self._kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return True
        try:
            other = self._integrity(handle)
        finally:
            self._kernel32.CloseHandle(handle)
        return own is None or other is None or other > own

    def windows_version(self) -> str:
        import platform
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
                ubr = winreg.QueryValueEx(key, "UBR")[0]
        except OSError:
            ubr = 0
        return f"{platform.version()}.{ubr}"

    def dpi(self, hwnd: int) -> int:
        try:
            return int(self._user32.GetDpiForWindow(self._wintypes.HWND(hwnd)))
        except AttributeError:
            return 0

    def ime_and_layout(self, hwnd: int) -> tuple[str, str]:
        thread_id = self._user32.GetWindowThreadProcessId(hwnd, None)
        layout = self._user32.GetKeyboardLayout(thread_id) or 0
        buffer = self._ctypes.create_unicode_buffer(256)
        self._imm32.ImmGetDescriptionW(layout, buffer, 256)
        return buffer.value, f"{int(layout or 0) & 0xFFFFFFFF:08x}"

    def is_window(self, hwnd: int) -> bool:
        return bool(self._user32.IsWindow(self._wintypes.HWND(hwnd)))

    def root_owner(self, hwnd: int) -> int:
        return int(self._user32.GetAncestor(self._wintypes.HWND(hwnd), self.GA_ROOTOWNER) or 0)

    def process_id(self, hwnd: int) -> int:
        pid = self._wintypes.DWORD()
        self._user32.GetWindowThreadProcessId(hwnd, self._ctypes.byref(pid))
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
        # キャンセルは位置で決めない（並びが違えば確定を押してしまう。人が「違う」と言った件を保存することになる）
        return f"ボタン「{prefix}」が見つかりません"
    unnamed = {(rect.left, rect.top, rect.right, rect.bottom): rect for text, rect in items if text == JDL_UNNAMED_BUTTON}
    if len(unnamed) != 2:
        return f"名前のないボタンが {len(unnamed)} 個で、確定ボタンを決められません"
    left, right = sorted(unnamed.values(), key=lambda rect: rect.left)
    height = dialog_rect.bottom - dialog_rect.top
    if abs(left.top - right.top) > 3 or left.top < dialog_rect.top + height * 0.75 or left.right > right.left:
        return "名前のないボタン2つの並びが想定（下の方に横に2つ）と違います"
    return left


def _item_groups(actions):
    """操作の列を、1件（科目・補助）ごとに分ける。各組は確定・実行のボタン（press_dialog_button）で終わる。"""
    groups, current = [], []
    for action in actions:
        current.append(action)
        if action.kind == "press_dialog_button":
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


class JdlUiDriver:
    def __init__(
        self,
        title_pattern: str = ".*出納帳.*",
        confirm: Callable[[str], bool] = _refuse,
        confirm_save: Callable[[str], bool] | None = None,
        process_names: frozenset[str] = JDL_PROCESS_NAMES,
        win32=None,
        image_dir: Path | None = None,
        should_stop: Callable[[], str | None] | None = None,
        bring_terminal: bool = True,
    ) -> None:
        self.title_pattern = title_pattern
        self.image_dir = image_dir  # 確定の前の画面の写しを置く場所（この PC の中だけ）
        self.confirm = confirm  # 既定は「拒否」。渡さなければ1手も打たない（fail-closed）
        # 取り消せない確定・実行の前の確認（CLI では Enter だけでなく y を打たせる）。渡さなければ confirm を使う
        self.confirm_save = confirm_save or confirm
        self.process_names = process_names
        # 確認の窓（マウスで押す）から「止める」を受ける。理由の文を返したら、次の手を打たずに止める
        self.should_stop = should_stop
        # True: 確認のたびに端末を前に出す（黒い窓で答える）。False: 前面を奪わない確認の窓で答える（前面は入れ替えない）
        self.bring_terminal = bring_terminal
        self._win32 = win32
        self._input_baseline: int | None = None  # 最後に自分が打ち終えた時刻（人の入力の見張り。確認の窓のときだけ）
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

    def run(self, plan: AutoInputPlan, *, step: bool, evidence_only: bool, on_started: Callable[[], None] | None = None) -> int:
        """人の確認を受けながら打つ。確認は「1件（科目・補助）ごとに1回」と「確定・実行の直前に1回」。

        2026-12-06 G2 の4回目: 1手ごとに端末と JDL の間で前面を行き来すると、正式名称の文字が欄に入らず、
        入力位置だけが先へ進んだ（入力位置の確認が確定の前に止めた）。そのため、1件の入力は確認のあと
        JDL を前面にしたまま続けて打ち、人が目で確かめる場所を、取り消せない確定・実行の直前にした。
        機械のチェック（会社・前面・入力位置・本体にキーを送らない・自己点検・二重登録の防止）は毎手そのまま行う。
        """
        if not step:
            raise RuntimeError("試作のあいだは人が確認しながら動かす（--step）ときだけ動かします。")
        # 始めた時に前面にある窓（確認を打つ端末）を覚えておき、確認のたびに前に出す。
        # 2026-12-06 G2: 確認を待つあいだ端末が JDL の後ろに隠れ、人が JDL の画面で Enter を押しかけた（JDL の中で欄が進む・補助は登録される）
        self._terminal = self.win32.foreground() if self.bring_terminal else 0
        self._open_title = ""
        window = self._window()
        main_handle, main_pid = window.handle, window.process_id()
        self._main_handle, self._main_pid = main_handle, main_pid
        if self._terminal and self.win32.process_id(self._terminal) == main_pid:
            self._terminal = 0  # JDL の窓は端末ではない
        self._plan, self._evidence_only, self._run_window = plan, evidence_only, window
        reason = check_company(window.window_text(), plan.company_code, evidence_only=evidence_only, expected_name=plan.company_name)
        if reason:
            raise RuntimeError(reason)
        self.win32.set_foreground(window.handle)
        self.pause(0.3)
        # 入力前の自己点検（保存しない操作だけ）。1つでも違えば何もしないで止める
        self.self_check(window)
        if on_started:
            on_started()  # 自己点検に合格してから、実行記録（二重登録の防止）を残す
        self.win32.set_foreground(window.handle)
        self.pause(0.3)
        self._expected_focus = self.win32.focus()
        self._focus_may_move = False
        self._expected_front = 0  # 開いている画面（検索・科目追加・補助追加）。キー入力はこの画面が前面のときだけ
        number = 0
        for group in _item_groups(plan.actions):
            save = group[-1] if group[-1].kind == "press_dialog_button" else None
            body = group[:-1] if save else group
            # 1件ぶんの手をまとめて見せて、1回だけ確認する（このあと確定の前までは端末に戻らない）
            listing = "\n".join(f"  {number + offset}. {action.describe()}" for offset, action in enumerate(body, start=1))
            if not self._ask(number + 1, f"次の1件を入力します（確定・実行の前に、もう一度確認します）:\n{listing}"):
                reason = self.should_stop() if self.should_stop else None
                print(f"{number + 1} 手目の前で止めました{f'（{reason}）' if reason else ''}。ここまでの登録は、科目一覧 PDF の照合で確かめてください。")
                return number
            for action in body:
                number += 1
                self._check_stop(number)
                self._step(number, action)
            if save is None:
                continue
            # 取り消せない確定・実行の直前に、人が画面を目で確かめる
            dialog_title = save.value.split("|", 1)[0]
            image = self._capture(self._expected_front, number + 1)
            where = f"画面の写し: {image}（この PC の中だけに保存）" if image else "画面の写しは保存できませんでした。JDL の画面を直接見てください"
            question = (
                f"JDL の「{dialog_title}」の画面を見て、名前・コードが予定どおりか確かめてください。{where}\n"
                "JDL の画面のボタン（確定・実行・キャンセル）は押さないでください。キーも押さないでください。"
                + (
                    "予定どおりなら、この黒い窓で答えてください。プログラムが JDL のボタンを押して保存します。\n"
                    if self.bring_terminal
                    else "予定どおりなら、この確認の窓の「保存する」を押してください。プログラムが JDL のボタンを押して保存します。\n"
                )
                + "違っていたら止めます（保存しません）。\n"
                f"（このあとプログラムがすること: {number + 1}. {save.describe()}）"
            )
            if not self._ask(number + 1, question, save=True):
                self._cancel(dialog_title)
                print(f"{number + 1} 手目（{dialog_title}）の前で、キャンセルして止めました。この1件は保存していません。")
                return number
            number += 1
            self._check_stop(number)
            self._step(number, save)
        return len(plan.actions)

    def _check_stop(self, number: int) -> None:
        """「止める」が押された・人のキーがあった・確認の窓が閉じた、なら次の手を打たずに止める。

        開いている入力の画面は、今の決まりどおり閉じる（名前で読めるキャンセルだけを押す。読めない科目追加は
        人に閉じてもらい、閉じたことを確かめる）。"""
        reason = self.should_stop() if self.should_stop else None
        if not reason:
            return
        front = getattr(self, "_expected_front", 0)
        if front and self.win32.is_window(front) and self._open_title:
            self._cancel(self._open_title)
            reason += f"（画面「{self._open_title}」は保存せずに閉じました）"
        raise RuntimeError(f"{number} 手目の前で止めました: {reason}")

    def _ask(self, number: int, prompt: str, save: bool = False) -> bool:
        """端末で確認を受ける。確認のあいだは端末が前面になるので、確認のあとに JDL の窓を前に戻す。"""
        reason = foreground_problem(self.win32, self._main_handle, self._main_pid)
        if reason:
            raise RuntimeError(f"{number} 手目の確認の前: {reason}")
        # 前の件の確定・実行で閉じた画面を、戻す先として覚えたままにしない（2026-12-06 4回目: 2件目の頭で止まった）
        if self._expected_front and not self.win32.is_window(self._expected_front):
            self._expected_front = 0
        jdl_front = self._expected_front or self.win32.foreground()
        if not self.bring_terminal:
            # 確認の窓は前面を奪わない。答えたあとも JDL が前面のままかを確かめる（違えば止める）
            self._input_baseline = None  # 確認のあいだは、人がマウスで窓を押す
            if not (self.confirm_save if save else self.confirm)(prompt):
                return False
            if self.win32.foreground() != jdl_front:
                # 確認の窓は前面を奪わない。外れていたら想定外（人が JDL の画面を押したなど）なので戻さずに止める
                # （2026-12-07 実機 A: 人が JDL の「確定」を押して保存された。ドライバーはこれで気づいて止まった）
                raise RuntimeError(
                    f"{number} 手目: 確認のあと、JDL の画面が前面から外れています。{self._where()}何もしないで止めます。"
                )
            # 押した直後の手の動き（マウスを少し動かす）を人の入力と数えないよう、少し待ってから基準を取る
            self.pause(self.AFTER_ANSWER_SECONDS)
            self._mark_input_baseline()
            return True
        if getattr(self, "_terminal", 0):
            self.win32.set_foreground(self._terminal)
            self.pause(0.2)
        if not getattr(self, "_terminal", 0) or self.win32.foreground() != self._terminal:
            prompt = "（この黒い窓をクリックしてから答えてください。JDL の画面では Enter を押さないでください）\n" + prompt
        if not (self.confirm_save if save else self.confirm)(prompt):
            return False
        self.win32.set_foreground(jdl_front)
        self.pause(0.3)
        return True

    def _step(self, number: int, action: UiAction) -> None:
        """1手を打つ。打つ直前に、会社・前面・入力位置・割り込みを確かめる（1つでも違えば止める）。"""
        if self._expected_front and not self.win32.is_window(self._expected_front):
            self._expected_front = 0  # 画面が閉じた（確定・Enter のあと）
        window = self._run_window
        reason = check_company(window.window_text(), self._plan.company_code, evidence_only=self._evidence_only, expected_name=self._plan.company_name)
        reason = reason or foreground_problem(self.win32, self._main_handle, self._main_pid)
        # 文字・キーは、開いている入力の画面（検索・科目追加・補助追加）が前面のときだけ送る。JDL 本体には1つも送らない
        if not reason and action.kind in ("type_text", "key"):
            if not self._expected_front:
                reason = "入力の画面が開いていません（思ったより早く閉じた可能性）。JDL 本体にはキーを送らないので止めます。"
            elif self.win32.foreground() != self._expected_front:
                reason = "前面が、開いている入力の画面ではありません。" + self._where() + "何もしないで止めます。"
            elif not self._focus_inside(self._expected_front):
                reason = "入力の画面に入力位置がありません。" + self._where() + "何もしないで止めます。"
        # 割り込みの検知: 入力を受けている部品が、前の手のあとと同じか（同じ画面の中でクリックされた場合を止める）
        if not reason and not self._focus_may_move and self.win32.focus() != self._expected_focus:
            reason = "入力中の欄が、前の手のあとから変わっています（画面に触れませんでしたか）。何もしないで止めます。"
        # 人の入力の検知（キーもマウスも）: 自分が打ち終えたあとに入力があれば止める。
        # キーの見張り（フック）が Windows に黙って外されても、これで止まる（PC なし磨きスレッドの指摘 2026-12-07）
        if not reason:
            reason = self._human_input_since_baseline()
        if reason:
            raise RuntimeError(f"{number} 手目の前: {reason}")
        self._do(window, action)
        self._mark_input_baseline()
        self.done = number  # 止まったときの記録に使う（実行した手の数）
        # ボタン・Enter のあとは画面が開いたり閉じたりするので、次の手（画面の確認など）で覚え直す
        self._focus_may_move = action.kind in ("press_button", "press_dialog_button") or (action.kind == "key" and action.value == "ENTER")
        self._expected_focus = self.win32.focus()

    AFTER_ANSWER_SECONDS = 1.2  # 確認の窓で押したあと、手がマウスから離れるまで
    INPUT_MARGIN_MS = 100  # 自分が送った入力の時刻の揺れ（GetTickCount の刻みは約 16ms）

    def _mark_input_baseline(self) -> None:
        if self.bring_terminal:
            return  # 黒い窓の確認では、Enter を離した時刻があとに来るので使わない
        ticks = getattr(self.win32, "input_ticks", lambda: None)()
        self._input_baseline = ticks[1] if ticks else None

    def _human_input_since_baseline(self) -> str | None:
        if self.bring_terminal or self._input_baseline is None:
            return None
        ticks = getattr(self.win32, "input_ticks", lambda: None)()
        if ticks is None:
            return "最後の入力の時刻が読めません。何もしないで止めます。"
        last_input = ticks[0]
        if ((last_input - self._input_baseline) & 0xFFFFFFFF) < 0x80000000 and (
            (last_input - self._input_baseline) & 0xFFFFFFFF
        ) > self.INPUT_MARGIN_MS:
            return "入力のあいだに、キーボードかマウスが使われました（画面に触れませんでしたか）。何もしないで止めます。"
        return None

    def _capture(self, dialog: int, number: int) -> str | None:
        """確定の前の画面の写しを、この PC の中（image_dir）だけに保存する。保存できなければ None。

        製品では顧問先の科目名が写るので、リポジトリ・報告・Claude には送らない。"""
        if not dialog or self.image_dir is None:
            return None
        try:
            from pywinauto import Desktop

            self.image_dir.mkdir(parents=True, exist_ok=True)
            path = self.image_dir / f"確定前_{time.strftime('%Y%m%d-%H%M%S')}_{number:03d}.png"
            Desktop(backend="win32").window(handle=dialog).capture_as_image().save(path)
            return str(path)
        except Exception:  # noqa: BLE001 - 写しが撮れなくても、人が画面を直接見れば確かめられる
            return None

    def _cancel(self, dialog_title: str) -> None:
        """目視で「違う」となったとき、保存せずに画面を閉じる。

        キャンセルのボタンを名前で読める画面（補助追加など）だけ、自動で押す。名前の読めない画面（科目追加）では
        どのボタンも押さず、人に「キャンセル」を押してもらい、閉じたことを確かめる（全体レビュー 2026-12-06:
        位置で選ぶと、並びが違う版では確定を押してしまうため）。"""
        handle, items, rect = self._dialog_buttons(dialog_title)
        target = pick_dialog_button(items, "キャンセル", rect)
        if isinstance(target, str):
            print(
                f"画面「{dialog_title}」の「キャンセル」ボタンを、手で押して閉じてください（Enter・確定は押さないでください）。"
                "閉じるまで待ちます。"
            )
            if not self._wait(lambda: not self.win32.is_window(handle), 300):
                raise RuntimeError(f"画面「{dialog_title}」が閉じられていません。その画面の「キャンセル」を押して閉じてください。止めます。")
            return
        self.win32.set_foreground(handle)
        self.pause(0.3)
        if self.win32.foreground() != handle:
            raise RuntimeError(f"画面「{dialog_title}」が前面にならないので、キャンセルを押さずに止めます。その画面の「キャンセル」を押して閉じてください。")
        self._click(handle, target)
        if not self._wait(lambda: not self.win32.is_window(handle), 3):
            raise RuntimeError(f"キャンセルを押しましたが、画面「{dialog_title}」が閉じません。その画面の「キャンセル」を押して閉じてください。")

    def _dialog_buttons(self, dialog_title: str):
        """主な窓が持つその画面（1つだけ）の handle と、子孫の (名前, 位置) と、画面の位置。"""
        from pywinauto import Desktop

        dialogs = [
            candidate
            for candidate in Desktop(backend="win32").windows(title_re=f".*{dialog_title}.*", visible_only=True)
            if self.win32.root_owner(candidate.handle) == self._main_handle
        ]
        if len(dialogs) != 1:
            raise RuntimeError(f"画面「{dialog_title}」が1つに決まりません（{len(dialogs)} 個）。何も押さずに止めます。その画面があれば「キャンセル」を押して閉じてください。")
        spec = Desktop(backend="uia").window(handle=dialogs[0].handle)
        return dialogs[0].handle, [(item.window_text(), item.rectangle()) for item in spec.descendants()], spec.rectangle()

    def _click(self, handle: int, target) -> None:
        from pywinauto import Desktop

        spec = Desktop(backend="uia").window(handle=handle)
        [item for item in spec.descendants() if item.rectangle() == target][0].click_input()

    def _focus_inside(self, dialog: int) -> bool:
        focus = self.win32.focus()
        return bool(focus) and (focus == dialog or self.win32.root(focus) == dialog)

    def _wait_focus_inside(self, dialog: int, seconds: float = 2) -> bool:
        return self._wait(lambda: self.win32.foreground() == dialog and self._focus_inside(dialog), seconds)

    def _where(self) -> str:
        """止まったときの手がかり（窓の種類の名前だけ。見出しの文字は出さない）。"""
        front, focus = self.win32.foreground(), self.win32.focus()
        front_kind = "JDL 本体" if front == getattr(self, "_main_handle", -1) else self.win32.class_name(front) if front else "なし"
        return f"（前面: {front_kind}、入力位置: {self.win32.class_name(focus) if focus else 'なし'}）"

    def fingerprint(self) -> EnvironmentFingerprint:
        """この PC と JDL の環境の指紋。読めない値は、一覧に合わない（＝手順書になる）側に倒れる。"""
        window = self._window()
        pid = window.process_id()
        product, file_version = self.win32.file_version(self.win32.process_path(pid))
        ime_name, layout = self.win32.ime_and_layout(window.handle)
        return EnvironmentFingerprint(
            jdl_product=product,
            jdl_file_version=file_version,
            jdl_is_32bit=self.win32.is_32bit_process(pid),
            jdl_runs_with_higher_privilege=self.win32.runs_with_higher_privilege(pid),
            windows_version=self.win32.windows_version(),
            dpi=self.win32.dpi(window.handle),
            ime_name=ime_name,
            keyboard_layout=layout,
        )

    def _owned_dialogs(self, title: str):
        from pywinauto import Desktop

        return [
            candidate
            for candidate in Desktop(backend="win32").windows(title_re=f".*{title}.*", visible_only=True)
            if self.win32.root_owner(candidate.handle) == self._main_handle
        ]

    def _owned_texts(self) -> list[str]:
        """JDL が持つ、見えている窓とその中の文字（知らせの見分けだけに使う。記録には残さない）。"""
        try:
            from pywinauto import Desktop

            texts: list[str] = []
            for candidate in Desktop(backend="win32").windows(visible_only=True):
                if self.win32.root_owner(candidate.handle) != self._main_handle:
                    continue
                texts.append(candidate.window_text())
                texts += [child.window_text() for child in candidate.children()]
            return texts
        except Exception:  # noqa: BLE001 - 読めなければ、ふつうの「出ません」で止める
            return []

    def _wait(self, condition, seconds: float = 5) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if condition():
                return True
            self.pause(0.2)
        return False

    def self_check(self, window) -> list[str]:
        """入力前の自己点検（保存しない操作だけ）。違えば RuntimeError。確かめた項目の一覧を返す。

        docs/development/jdl_account_autoinput_environment_guard.md の 3。"""
        from pywinauto import Desktop

        passed: list[str] = []
        spec = Desktop(backend="uia").window(handle=window.handle)
        for auto_id in ("10003", "10004", "10005", "10006", "10007"):
            found = [item for item in spec.descendants(control_type="Button") if item.element_info.automation_id == auto_id]
            if len(found) != 1:
                raise RuntimeError(f"自己点検: 「科目設定・残高入力」の画面のボタン {auto_id} が {len(found)} 個です。画面の作りが確かめた版と違うため止めます。")
        passed.append("科目設定・残高入力のボタン")
        # 検索の画面: 名前付きの確定・キャンセルを確かめ、名前付きのキャンセルで閉じる
        self._do(window, UiAction("press_button", "10007", "自己点検"))
        if not self._wait(lambda: len(self._owned_dialogs("勘定科目選択")) == 1):
            raise RuntimeError("自己点検: 検索の画面が出ません。止めます。")
        dialog = Desktop(backend="uia").window(handle=self._owned_dialogs("勘定科目選択")[0].handle)
        items = [(item.window_text(), item.rectangle()) for item in dialog.descendants()]
        for prefix in ("確定", "キャンセル"):
            if isinstance(pick_dialog_button(items, prefix, dialog.rectangle()), str):
                raise RuntimeError(f"自己点検: 検索の画面に「{prefix}」のボタンが1つだけありません。止めます。")
        cancel_rect = pick_dialog_button(items, "キャンセル", dialog.rectangle())
        [item for item in dialog.descendants() if item.rectangle() == cancel_rect][0].click_input()
        if not self._wait(lambda: not self._owned_dialogs("勘定科目選択")):
            raise RuntimeError("自己点検: 検索の画面が閉じません。画面の「キャンセル」を押してから、もう一度始めてください。")
        passed.append("検索の画面")
        # 2026-12-07 G2c: 一覧のカーソルが枠いっぱいの親科目（8621）に残っていて、自己点検の「科目追加」を JDL が断った。
        # 予定の最初の親科目を検索で選んでから科目追加を試す（検索の画面の Enter は選ぶだけで保存しない。2026-12-06 実機）
        parent = first_account_parent(self._plan) if getattr(self, "_plan", None) else None
        if parent:
            self._self_check_select_parent(window, parent)
            passed.append(f"親科目 {parent} を検索で選んだ")
        # 科目追加の画面: 部品とボタン2つ、日本語入力の OFF を確かめ、科目コードの欄から ESC 1回で閉じる（保存しない）
        self._do(window, UiAction("press_button", "10006", "自己点検"))
        if not self._wait(lambda: len(self._owned_dialogs("科目追加")) == 1):
            known = known_jdl_message(self._owned_texts())
            raise RuntimeError(f"自己点検: 科目追加の画面が出ません。{known + '。' if known else ''}止めます。")
        add_handle = self._owned_dialogs("科目追加")[0].handle
        add = Desktop(backend="uia").window(handle=add_handle)
        items = [(item.window_text(), item.rectangle()) for item in add.descendants()]
        # 2026-12-06 実機: 前面が JDL 本体のまま ESC を送り、本体の画面が閉じた（科目追加は残った）。
        # 科目追加の画面が前面で、入力位置がその画面の中にあることを確かめてから、日本語入力の確認と ESC を行う
        self.win32.set_foreground(add_handle)
        if not self._wait_focus_inside(add_handle):
            raise RuntimeError("自己点検: 科目追加の画面が前面で入力位置がその中にある、を確かめられません。" + self._where() + "その画面の「キャンセル」を押して閉じてください。止めます。")
        problem = None
        if not any(text == "KamokuAddInputCtrl" for text, _ in items):
            problem = "科目追加の画面の部品が確かめた版と違います"
        elif isinstance(pick_dialog_button(items, "確定", add.rectangle()), str):
            problem = "科目追加の画面の確定ボタンを決められません"
        elif not self.win32.ime_off_for_focus():
            problem = "日本語入力を OFF にできません" + self._where()
        from pywinauto.keyboard import send_keys

        if not (self.win32.foreground() == add_handle and self._focus_inside(add_handle)):
            raise RuntimeError("自己点検: ESC の直前に、前面か入力位置が科目追加の画面ではなくなりました。" + self._where() + "その画面の「キャンセル」を押して閉じてください。止めます。")
        send_keys("{ESC}")
        if not self._wait(lambda: not self._owned_dialogs("科目追加")):
            raise RuntimeError("自己点検: 科目追加の画面が ESC で閉じません。" + self._where() + "画面の「キャンセル」を押して閉じてください。止めます。")
        if problem:
            raise RuntimeError(f"自己点検: {problem}。止めます。")
        passed.append("科目追加の画面（保存せずに閉じた）")
        return passed

    def _self_check_select_parent(self, window, parent: str) -> None:
        """自己点検の中で、検索の画面から親科目を選ぶ（保存しない）。前面・入力位置を確かめてからだけキーを送る。"""
        from pywinauto.keyboard import send_keys

        self._do(window, UiAction("press_button", "10007", "自己点検"))
        if not self._wait(lambda: len(self._owned_dialogs("勘定科目選択")) == 1):
            raise RuntimeError("自己点検: 検索の画面が出ません。止めます。")
        handle = self._owned_dialogs("勘定科目選択")[0].handle
        self.win32.set_foreground(handle)

        def ready() -> bool:
            return self.win32.foreground() == handle and self._focus_inside(handle)

        if not self._wait_focus_inside(handle) or not ready():
            raise RuntimeError("自己点検: 検索の画面が前面で入力位置がその中にある、を確かめられません。" + self._where() + "その画面の「キャンセル」を押して閉じてください。止めます。")
        self._type_text(parent, send_keys)
        for _ in range(2):  # 1回目で一覧を絞り、2回目で選んで閉じる（_select_parent と同じ）
            if self.win32.is_window(handle) and not ready():
                raise RuntimeError("自己点検: 親科目を選ぶ途中で、前面か入力位置が検索の画面ではなくなりました。" + self._where() + "その画面の「キャンセル」を押して閉じてください。止めます。")
            send_keys("{ENTER}")
            self.pause(0.3)
        if not self._wait(lambda: not self._owned_dialogs("勘定科目選択")):
            raise RuntimeError("自己点検: 親科目を選んだあと、検索の画面が閉じません。画面の「キャンセル」を押して閉じてください。止めます。")
        self.win32.set_foreground(window.handle)
        self.pause(0.3)

    def _type_text(self, text: str, send_keys) -> None:
        """入力欄に文字を打つ。打つ前と後に、日本語入力が OFF のままかを確かめる。

        入力欄は画面に1つの独自部品が動く作りで、コントロールを特定して打てない。そのため send_keys（前面の窓へ）を使い、
        直前に前面の窓と入力位置を確かめている。
        2026-12-06 G2 の5回目: 略名称の最後の1文字が変換の途中のまま残り、確定で捨てられて親の略名称のまま保存された
        （JDL は欄に移ると少し遅れて日本語入力を ON にする）。欄に移ってから少し待って OFF にし、OFF のままかを
        読み直してから打つ。打ったあとも、変換の途中になりうる状態（ON かつ日本語の変換モード）なら確定の前に止める。"""
        # 2026-12-06 G2 の6回目: 検索のコード欄で、待ったあとの1回目の OFF が効かず止まった（5回目は待たずに通っていた）。
        # 読み直して OFF になるまで、少し間をおいて数回試す（OFF を読み直せたときだけ進む）。だめなら理由を書き分けて止める
        self.pause(0.3)
        for _attempt in range(5):
            if self.win32.ime_off_for_focus():
                break
            self.pause(0.2)
        else:
            why = "入力位置が取れません" if not self.win32.focus() else "OFF にしても読み直すと ON のままです"
            raise RuntimeError(
                f"入力欄の日本語入力を OFF にできません（{why}。文字が未確定のまま残るおそれ）。{self._where()}何もしないで止めます。"
            )
        self.win32.ime_alphanumeric_for_focus()
        self.pause(0.3)
        # 2026-12-06 5件テスト2回目と実験: 検索のコード欄は JDL が ON に戻すが、変換モードは半角英数で、数字は未確定にならない。
        # 「ON かどうか」ではなく「打った文字が変換の途中になりうるか」（ON かつ日本語の変換モード）で判断する
        # ON・英数でも打ってよいのは、半角の数字・英字だけのとき（実験で確かめたのは検索のコード欄の数字だけ。全体レビュー）。
        # 全角を含む文字（名前）は、日本語入力が OFF のときだけ打つ
        def unsafe() -> bool:
            if text.isascii():
                return self.win32.ime_composes_for_focus() is not False
            return self.win32.ime_open_for_focus() is not False

        if unsafe():
            raise RuntimeError("入力欄の日本語入力が、OFF にしたあとまた ON に戻りました（文字が未確定のまま残るおそれ）。何もしないで止めます。")
        send_keys(escape_send_keys(text), with_spaces=True, pause=0.02)
        self.pause(0.3)
        if unsafe():
            raise RuntimeError(
                f"「{text}」を打ったあと、日本語入力が ON になっています（変換の途中の文字が残り、確定で捨てられるおそれ）。"
                "確定・実行は押さずに止めます。"
            )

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
            self._type_text(action.value, send_keys)
        elif action.kind == "key":
            send_keys({"TAB": "{TAB}", "ENTER": "{ENTER}", "CLEAR": "{HOME}+{END}"}[action.value])
        elif action.kind == "expect_dialog":
            # 検索・科目追加・補助追加の画面は子ではなく、JDL のウィンドウが持つ独立した窓（2026-12-06 実機）
            from pywinauto import Desktop

            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                for candidate in Desktop(backend="win32").windows(title_re=f".*{action.value}.*", visible_only=True):
                    if self.win32.root_owner(candidate.handle) == self._main_handle:
                        # この画面を前に出し、前面になったことを確かめる（以後のキー入力はこの画面だけに送る）
                        self._expected_front = candidate.handle
                        self._open_title = action.value
                        self.win32.set_foreground(candidate.handle)
                        if not self._wait_focus_inside(candidate.handle):
                            raise RuntimeError(f"画面「{action.value}」が前面になり入力位置がそこにある、を確かめられません。{self._where()}何もしないで止めます。")
                        return
                time.sleep(0.2)
            known = known_jdl_message(self._owned_texts())
            if known:
                raise RuntimeError(f"画面「{action.value}」が出ません。{known}。何もしないで止めます。")
            raise RuntimeError(f"画面「{action.value}」が出ません。何もしないで止めます。")
        else:
            raise ValueError(f"知らない操作です: {action.kind}")
        time.sleep(0.3)
