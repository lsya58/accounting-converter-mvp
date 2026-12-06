import unittest

from accounting_converter.application import jdl_account_autoinput as auto
from accounting_converter.application import jdl_account_registration as reg
from accounting_converter.application.jdl_master_observation import (
    JdlMasterObservation,
    JdlObservedSubaccount,
    JdlPrintedAccount,
)
from accounting_converter.infrastructure.jdl_ui_driver import JdlUiDriver, escape_send_keys, foreground_problem

BEFORE = JdlMasterObservation(
    accounts=(), departments=(), sources=(),
    printed_accounts=(
        JdlPrintedAccount("8621", "消耗品費", "消耗品", "DEBIT", True),
        JdlPrintedAccount("8461", "外注費", "外注費", "DEBIT", True),
    ),
    subaccounts=(),
)
REQUEST = reg.AccountRequest("8621", "消耗品費", "テスト追加科目01")
SUB = reg.SubaccountRequest("8621", "消耗品費", "1", "テスト補助01")
MAIN, PID = 100, 7


class FakeWin32:
    def __init__(self, foreground=MAIN, pid=PID, owner=MAIN):
        self._foreground, self._pid, self._owner = foreground, pid, owner

    def foreground(self):
        return self._foreground

    def process_id(self, _hwnd):
        return self._pid

    def root_owner(self, _hwnd):
        return self._owner


class FakeWindow:
    handle = MAIN

    def __init__(self, title="JDL IBEX 出納帳 [0002]"):
        self.title = title

    def window_text(self):
        return self.title

    def process_id(self):
        return PID

    def set_focus(self):
        pass


def driver_with(window, win32=None, confirm=None, done=None):
    kwargs = {"win32": win32 or FakeWin32()}
    if confirm is not None:
        kwargs["confirm"] = confirm
    driver = JdlUiDriver(**kwargs)
    driver._window = lambda: window  # type: ignore[method-assign]
    driver._do = (lambda _w, action: done.append(action)) if done is not None else (lambda *_: (_ for _ in ()).throw(AssertionError("操作してはいけない")))  # type: ignore[method-assign]
    return driver


class JdlAccountAutoInputTest(unittest.TestCase):
    def test_actions_are_deterministic_and_use_saved_names(self) -> None:
        first = auto.build_actions([REQUEST], [SUB], BEFORE, "0002")
        second = auto.build_actions([REQUEST], [SUB], BEFORE, "0002")
        self.assertEqual(first, second)
        typed = [a.value for a in first.actions if a.kind == "type_text"]
        self.assertEqual(["8621", "テスト追加科目０１", "テスト追", "8621", "1", "テスト補助01"], typed)
        buttons = [a.value for a in first.actions if a.kind == "press_button"]
        self.assertEqual(["10007", "10006", "10007", "10003"], buttons)
        self.assertNotIn("10004", buttons)  # 訂正は押さない
        self.assertNotIn("10005", buttons)  # 削除は押さない

    def test_enter_never_inside_typed_text(self) -> None:
        plan = auto.build_actions([REQUEST], [SUB], BEFORE, "0002")
        for action in plan.actions:
            if action.kind == "type_text":
                self.assertNotIn("\n", action.value)
                self.assertNotIn("{ENTER}", action.value)

    def test_refuses_plan_with_problems(self) -> None:
        with self.assertRaisesRegex(ValueError, "直すところ"):
            auto.build_actions([reg.AccountRequest("8621", "消耗品費", "消耗品費")], [], BEFORE, "0002")
        with self.assertRaisesRegex(ValueError, "4桁"):
            auto.build_actions([REQUEST], [], BEFORE, "2")
        with self.assertRaisesRegex(ValueError, "ありません"):
            auto.build_actions([], [], BEFORE, "0002")
        many = [reg.AccountRequest("8621", "消耗品費", f"科目{n}") for n in range(auto.MAX_ITEMS_PER_RUN + 1)]
        with self.assertRaisesRegex(ValueError, "分けて"):
            auto.build_actions(many, [], BEFORE, "0002")

    def test_company_gate(self) -> None:
        self.assertEqual("0002", auto.company_code_from_title("JDL IBEX 出納帳 [0002] 何か"))
        self.assertIsNone(auto.company_code_from_title("JDL IBEX 出納帳"))
        self.assertIsNone(auto.company_code_from_title("[0002] [0514]"))
        self.assertIsNone(auto.check_company("出納帳 [0002]", "0002", evidence_only=True))
        self.assertIn("違います", auto.check_company("出納帳 [0514]", "0002", evidence_only=True))
        self.assertIn("エビデンス用", auto.check_company("出納帳 [0514]", "0514", evidence_only=True))
        self.assertIn("エビデンス用", auto.check_company("出納帳 [0001]", "0001", evidence_only=True))
        self.assertIn("読めません", auto.check_company("出納帳", "0002", evidence_only=True))

    def test_render_reminds_backup_and_verify(self) -> None:
        text = auto.build_actions([REQUEST], [], BEFORE, "0002").render()
        self.assertIn("退避", text)
        self.assertIn("verify", text)
        self.assertIn("（未確認）", text)

    def test_send_keys_escaping(self) -> None:
        self.assertEqual("A{(}B{)}{+}{%}", escape_send_keys("A(B)+%"))

    def test_driver_stops_on_wrong_company_before_any_action(self) -> None:
        driver = driver_with(FakeWindow("JDL IBEX 出納帳 [0514]"), confirm=lambda _p: True)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        with self.assertRaisesRegex(RuntimeError, "違います"):
            driver.run(plan, step=True, evidence_only=True)

    def test_driver_stops_when_person_declines(self) -> None:
        done: list = []
        driver = driver_with(FakeWindow(), confirm=lambda _p: len(done) < 2, done=done)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(2, driver.run(plan, step=True, evidence_only=True))
        self.assertEqual(2, len(done))

    def test_driver_refuses_by_default_without_confirm(self) -> None:
        done: list = []
        driver = driver_with(FakeWindow(), done=done)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(0, driver.run(plan, step=True, evidence_only=True))
        self.assertEqual([], done)

    def test_driver_requires_step_mode(self) -> None:
        driver = driver_with(FakeWindow(), confirm=lambda _p: True)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        with self.assertRaisesRegex(RuntimeError, "--step"):
            driver.run(plan, step=False, evidence_only=True)

    def test_driver_stops_when_another_window_comes_to_front(self) -> None:
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        for win32, message in (
            (FakeWin32(foreground=0), "分かりません"),
            (FakeWin32(foreground=200, pid=99), "JDL ではない"),
            (FakeWin32(foreground=200, owner=300), "ダイアログではありません"),
        ):
            driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True)
            with self.assertRaisesRegex(RuntimeError, message):
                driver.run(plan, step=True, evidence_only=True)

    def test_foreground_allows_main_window_and_its_dialogs(self) -> None:
        self.assertIsNone(foreground_problem(FakeWin32(), MAIN, PID))
        self.assertIsNone(foreground_problem(FakeWin32(foreground=200, owner=MAIN), MAIN, PID))

if __name__ == "__main__":
    unittest.main()
