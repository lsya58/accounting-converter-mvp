"""JDL IBEX 出納帳の画面を操作して、自動入力の操作の列を実行する（Windows・試作）.

pywinauto が必要（Windows だけ。パッケージの依存には入れていない）。
実行は必ず人が PC の前にいるときに行う。試作のあいだは1手ずつ確認を待つ（--step）。
"""
from __future__ import annotations

import time
from typing import Callable

from accounting_converter.application.jdl_account_autoinput import AutoInputPlan, UiAction, check_company

_SEND_KEYS_SPECIAL = set("{}+^%~()")


def escape_send_keys(text: str) -> str:
    """pywinauto の send_keys で特別な意味を持つ文字を、文字そのものとして送る形にする。"""
    return "".join("{" + char + "}" if char in _SEND_KEYS_SPECIAL else char for char in text)


class JdlUiDriver:
    def __init__(self, title_pattern: str = ".*出納帳.*", confirm: Callable[[str], bool] | None = None) -> None:
        self.title_pattern = title_pattern
        self.confirm = confirm or (lambda _prompt: True)

    def _window(self):
        from pywinauto import Desktop  # Windows だけ

        windows = Desktop(backend="uia").windows(title_re=self.title_pattern, visible_only=True)
        if len(windows) != 1:
            raise RuntimeError(f"JDL のウィンドウが1つに決まりません（{len(windows)} 個）。何もしないで止めます。")
        return windows[0]

    def run(self, plan: AutoInputPlan, *, step: bool, evidence_only: bool) -> int:
        window = self._window()
        reason = check_company(window.window_text(), plan.company_code, evidence_only=evidence_only)
        if reason:
            raise RuntimeError(reason)
        window.set_focus()
        for number, action in enumerate(plan.actions, start=1):
            if step or not action.confirmed_on_device:
                if not self.confirm(f"{number}. {action.describe()}"):
                    print(f"{number} 手目の前で止めました。ここまでの登録は、科目一覧 PDF の照合で確かめてください。")
                    return number - 1
            # 打つ直前にも、開いている会社をもう一度確かめる
            reason = check_company(window.window_text(), plan.company_code, evidence_only=evidence_only)
            if reason:
                raise RuntimeError(f"{number} 手目の前: {reason}")
            self._do(window, action)
        return len(plan.actions)

    def _do(self, window, action: UiAction) -> None:
        from pywinauto.keyboard import send_keys

        if action.kind == "press_button":
            window.child_window(auto_id=action.value, control_type="Button").click_input()
        elif action.kind == "type_text":
            send_keys(escape_send_keys(action.value), with_spaces=True, pause=0.02)
        elif action.kind == "key":
            send_keys({"TAB": "{TAB}", "ENTER": "{ENTER}", "ESC": "{ESC}"}[action.value])
        elif action.kind == "expect_dialog":
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if window.child_window(title_re=f".*{action.value}.*").exists(timeout=0.2):
                    return
            raise RuntimeError(f"画面「{action.value}」が出ません。何もしないで止めます。")
        else:
            raise ValueError(f"知らない操作です: {action.kind}")
        time.sleep(0.3)
