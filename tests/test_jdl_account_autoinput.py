import unittest
from unittest import mock

from accounting_converter.application import jdl_account_autoinput as auto
from accounting_converter.application import jdl_account_registration as reg
from accounting_converter.application.jdl_master_observation import (
    JdlMasterObservation,
    JdlObservedSubaccount,
    JdlPrintedAccount,
)
from accounting_converter.infrastructure.jdl_ui_driver import JdlUiDriver, escape_send_keys, foreground_problem, pick_dialog_button

BEFORE = JdlMasterObservation(
    accounts=(), departments=(), sources=(),
    printed_accounts=(
        JdlPrintedAccount("8621", "消耗品費", "消耗品", "DEBIT", True),
        JdlPrintedAccount("8461", "外注費", "外注費", "DEBIT", True),
    ),
    subaccounts=(JdlObservedSubaccount("8621", "消耗品費", "0005", "既存の補助"),),  # 補助がもうある科目（初めての補助ではない）
)
REQUEST = reg.AccountRequest("8621", "消耗品費", "テスト追加科目01")
SUB = reg.SubaccountRequest("8621", "消耗品費", "1", "テスト補助01")
MAIN, PID = 100, 7

from accounting_converter.application import jdl_autoinput_environment as env  # noqa: E402

FINGERPRINT = env.EnvironmentFingerprint("JDL IBEX出納帳", "39.0.0.3", True, False, "10.0.22631.4460", 144, "Microsoft IME", "04110411")


class FakeWin32:
    def __init__(self, foreground=MAIN, pid=PID, owner=MAIN):
        self._foreground, self._pid, self._owner = foreground, pid, owner

    def foreground(self):
        return self._foreground

    def process_id(self, _hwnd):
        return self._pid

    def root_owner(self, _hwnd):
        return self._owner

    def set_foreground(self, hwnd):
        self.restored = hwnd

    def focus(self):
        return getattr(self, "_focus", 1)

    def is_window(self, _hwnd):
        return True

    def root(self, hwnd):
        # 入力位置は、いま前面にある窓（開いている画面）の中にある、とみなす
        return getattr(self, "_root", None) or self._foreground

    def class_name(self, _hwnd):
        return "TestClass"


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
    driver.pause = lambda _seconds: None
    driver.self_check = lambda _window: ["stub"]  # type: ignore[method-assign]
    driver._window = lambda: window  # type: ignore[method-assign]
    def fake_do(_window, action):
        done.append(action)
        if action.kind == "expect_dialog":  # 本物と同じく、開いた画面（ここでは今の前面）を入力の画面として覚える
            driver._expected_front = driver.win32.foreground()

    driver.cancelled = []
    driver._cancel = lambda title: driver.cancelled.append(title)  # type: ignore[method-assign]
    driver._capture = lambda _dialog, _number: None  # type: ignore[method-assign]
    driver._do = fake_do if done is not None else (lambda *_: (_ for _ in ()).throw(AssertionError("操作してはいけない")))  # type: ignore[method-assign]
    return driver


class JdlAccountAutoInputTest(unittest.TestCase):
    def test_parent_room_warns_but_does_not_stop(self) -> None:
        """2026-12-07 0002: 8621 の下（8622〜8629）が埋まり JDL が断った。予定の時点で注意するだけ（仮説のため止めない）。"""
        full = JdlMasterObservation(
            accounts=(), departments=(), sources=(),
            printed_accounts=tuple(JdlPrintedAccount(f"862{d}", f"科目{d}", "", "DEBIT", True) for d in range(1, 10)),
            subaccounts=(),
        )
        self.assertEqual(reg.parent_room("8621", full), 0)
        self.assertEqual(reg.parent_room("8621", BEFORE), 8)
        self.assertIsNone(reg.parent_room("8621", None))
        plan = auto.build_actions([REQUEST], [], full, "0002")  # 止めない
        self.assertTrue(plan.notes)
        self.assertIn("空きが少ないかもしれません", plan.render())
        self.assertIn("別の親科目", plan.render())
        self.assertEqual(auto.build_actions([REQUEST], [], BEFORE, "0002").notes, ())
        self.assertIn("空きが少ないかもしれません", reg.render_entry_guide([REQUEST], [], before=full))
        self.assertIn("保存先のフォルダ", plan.render())

    def test_self_check_selects_first_account_parent(self) -> None:
        """2026-12-07 G2c: 自己点検はカーソルのある科目でなく、予定の最初の親科目を選んでから科目追加を試す。"""
        other = reg.AccountRequest("8461", "外注費", "テスト追加科目02")
        self.assertEqual(auto.first_account_parent(auto.build_actions([REQUEST, other], [], BEFORE, "0002")), "8621")
        self.assertEqual(auto.first_account_parent(auto.build_actions([other], [SUB], BEFORE, "0002")), "8461")
        self.assertIsNone(auto.first_account_parent(auto.build_actions([], [SUB], BEFORE, "0002")))

    def test_first_subaccount_on_a_parent_is_not_auto_input(self) -> None:
        """2026-12-07 実機: 補助のない科目に初めて補助を足すと、過去の仕訳が全部その補助に移った。自動入力では行わず、手順書で注意する。"""
        first = reg.SubaccountRequest("8461", "外注費", "1", "テスト補助")
        with self.assertRaises(ValueError) as caught:
            auto.build_actions([], [first], BEFORE, "0002")
        self.assertIn("今までの仕訳", str(caught.exception))
        auto.build_actions([], [SUB], BEFORE, "0002")  # 補助がもうある科目は今までどおり
        guide = reg.render_entry_guide([], [first, SUB], before=BEFORE)
        self.assertEqual(1, guide.count("今までの仕訳"))
        self.assertIn("税理士に確認", guide)

    def test_known_jdl_message_is_named_in_stop(self) -> None:
        self.assertIn("親科目の下に空きがありません", auto.known_jdl_message(["", "同一性質の科目はこれ以上追加できません"]))
        self.assertIsNone(auto.known_jdl_message(["科目追加"]))

    def test_inherited_settings_are_shown_before_typing(self) -> None:
        """G4: 親科目から引き継ぐ課区・入力方法などを、1件の確認の一覧に出す（決めずに、税理士に確認する案内だけ）。"""
        printed = JdlMasterObservation(
            accounts=(), departments=(), sources=(),
            printed_accounts=(JdlPrintedAccount("8621", "消耗品費", "消耗品", "DEBIT", True, setting_text="仕 入 内税 固定 少額の物品"),),
            subaccounts=(),
        )
        plan = auto.build_actions([REQUEST], [], printed, "0002")
        add = next(a for a in plan.actions if a.kind == "press_button" and a.value == auto.BUTTON_ACCOUNT_ADD)
        self.assertIn("仕 入 内税 固定 少額の物品", add.describe())
        self.assertIn("税理士に確認", add.describe())
        # 印字が読めないときは、読めなかったと言う（空のまま黙らない）
        add = next(a for a in auto.build_actions([REQUEST], [], BEFORE, "0002").actions if a.value == auto.BUTTON_ACCOUNT_ADD)
        self.assertIn("読めませんでした", add.describe())

    def test_short_name_field_is_left_with_tab_before_save(self) -> None:
        """2026-12-06 8624・8625: 略名称の欄にいるまま確定すると親の略名称で保存された。打ったあと TAB で欄を出てから確定する。"""
        actions = auto.build_actions([REQUEST], [], BEFORE, "0002").actions
        save = next(i for i, a in enumerate(actions) if a.value == "科目追加|確定")
        self.assertEqual(("type_text", "テスト追"), (actions[save - 2].kind, actions[save - 2].value))
        self.assertEqual(("key", "TAB"), (actions[save - 1].kind, actions[save - 1].value))

    def test_actions_are_deterministic_and_use_saved_names(self) -> None:
        first = auto.build_actions([REQUEST], [SUB], BEFORE, "0002")
        second = auto.build_actions([REQUEST], [SUB], BEFORE, "0002")
        self.assertEqual(first, second)
        typed = [a.value for a in first.actions if a.kind == "type_text"]
        self.assertEqual(["8621", "テスト追加科目０１", "テスト追", "8621", "1", "テスト補助01"], typed)
        keys = [a.value for a in first.actions if a.kind == "key"]
        # 科目: 検索 Enter×2 → TAB（科目コード→正式名称）→ 全部選ぶ → TAB → 全部選ぶ → TAB（略名称を出る）→ Enter
        self.assertEqual(["ENTER", "ENTER", "TAB", "CLEAR", "TAB", "CLEAR", "TAB", "ENTER", "ENTER"], keys[:9])
        saves = [a.value for a in first.actions if a.kind == "press_dialog_button"]
        self.assertEqual(["科目追加|確定", "補助追加|実行"], saves)
        self.assertNotIn("ESC", keys)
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
        self.assertEqual("0002", auto.company_code_from_title("JDL IBEX出納帳 ［0002］エビデンス用テスト01 （令和 9年 3月31日決算）"))
        self.assertEqual("0002", auto.company_code_from_title("JDL IBEX出納帳 ［０００２］エビデンス用テスト01"))
        self.assertIsNone(auto.check_company("JDL IBEX出納帳 ［0002］エビデンス用テスト01", "0002", evidence_only=True))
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
        self.assertNotIn("（未確認）", text)

    def test_send_keys_escaping(self) -> None:
        self.assertEqual("A{(}B{)}{+}{%}", escape_send_keys("A(B)+%"))

    def test_driver_stops_on_wrong_company_before_any_action(self) -> None:
        driver = driver_with(FakeWindow("JDL IBEX 出納帳 [0514]"), confirm=lambda _p: True)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        with self.assertRaisesRegex(RuntimeError, "違います"):
            driver.run(plan, step=True, evidence_only=True)

    def test_driver_stops_when_person_declines(self) -> None:
        done: list = []
        driver = driver_with(FakeWindow(), confirm=lambda _p: False, done=done)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(0, driver.run(plan, step=True, evidence_only=True))
        self.assertEqual([], done)

    def test_confirms_once_per_item_and_again_just_before_save(self) -> None:
        """1件ぶんは1回の確認のあと続けて打ち（端末との行き来をしない）、確定・実行の直前にもう1回確認する。"""
        done: list = []
        prompts: list = []

        def confirm(prompt):
            prompts.append((len(done), prompt))
            return True

        driver = driver_with(FakeWindow(), confirm=confirm, done=done)
        plan = auto.build_actions([REQUEST], [SUB], BEFORE, "0002")
        self.assertEqual(len(plan.actions), driver.run(plan, step=True, evidence_only=True))
        self.assertEqual(4, len(prompts))  # 科目: 1件+確定前、補助: 1件+実行前
        saves = [i for i, a in enumerate(plan.actions) if a.kind == "press_dialog_button"]
        self.assertEqual([0, saves[0], saves[0] + 1, saves[1]], [count for count, _ in prompts])
        self.assertIn("目で確かめて", prompts[1][1].replace("確かめてください", "目で確かめて"))
        self.assertIn("テスト追加科目０１", prompts[0][1])
        self.assertIn("JDL の画面のボタン（確定・実行・キャンセル）は押さないでください", prompts[1][1])

    def test_decline_just_before_save_cancels_and_does_not_save(self) -> None:
        done: list = []
        prompts: list = []

        def confirm(prompt):
            prompts.append(prompt)
            return len(prompts) < 2  # 1件の確認は OK、確定の前の目視で「違う」

        driver = driver_with(FakeWindow(), confirm=confirm, done=done)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(len(plan.actions) - 1, driver.run(plan, step=True, evidence_only=True))
        self.assertNotIn("press_dialog_button", [a.kind for a in done])
        self.assertEqual(["科目追加"], driver.cancelled)

    def test_decline_on_account_add_presses_no_button_and_waits_for_person(self) -> None:
        """科目追加（ボタンの名前が読めない）で q: どのボタンも押さず、人がキャンセルで閉じるのを待つ。"""
        from collections import namedtuple

        R = namedtuple("R", "left top right bottom")
        win32 = FakeWin32()
        closed = {"now": False}
        win32.is_window = lambda _hwnd: not closed["now"]  # type: ignore[method-assign]
        driver = JdlUiDriver(win32=win32)
        driver.pause = lambda _s: None
        clicks: list = []
        driver._click = lambda handle, target: clicks.append(target)  # type: ignore[method-assign]
        unnamed = [("ＪＤＬボタン", R(1146, 846, 1290, 891)), ("ＪＤＬボタン", R(1302, 846, 1446, 891))]
        driver._dialog_buttons = lambda _t: (300, unnamed, R(761, 216, 1469, 927))  # type: ignore[method-assign]

        def wait(condition, _seconds):
            closed["now"] = True  # 人がキャンセルを押して閉じた
            return condition()

        driver._wait = wait  # type: ignore[method-assign]
        driver._cancel("科目追加")
        self.assertEqual([], clicks)
        # 閉じられなければ止める（ボタンは押さない）
        driver._wait = lambda condition, _seconds: condition()  # type: ignore[method-assign]
        closed["now"] = False
        with self.assertRaisesRegex(RuntimeError, "閉じられていません"):
            driver._cancel("科目追加")
        self.assertEqual([], clicks)

    def test_decline_on_named_dialog_presses_the_named_cancel(self) -> None:
        from collections import namedtuple

        R = namedtuple("R", "left top right bottom")
        win32 = FakeWin32(foreground=300)
        win32.is_window = lambda _hwnd: not clicks  # type: ignore[method-assign]
        driver = JdlUiDriver(win32=win32)
        driver.pause = lambda _s: None
        clicks: list = []
        cancel = R(1302, 846, 1446, 891)
        driver._click = lambda handle, target: clicks.append(target)  # type: ignore[method-assign]
        driver._dialog_buttons = lambda _t: (300, [("実行(改行)", R(1146, 846, 1290, 891)), ("キャンセル", cancel)], R(761, 216, 1469, 927))  # type: ignore[method-assign]
        driver._wait = lambda condition, _seconds: condition()  # type: ignore[method-assign]
        driver._cancel("補助追加")
        self.assertEqual([cancel], clicks)

    def test_subaccount_execute_also_gets_a_look_before(self) -> None:
        done: list = []
        prompts: list = []

        def confirm(prompt):
            prompts.append(prompt)
            return len(prompts) < 2

        driver = driver_with(FakeWindow(), confirm=confirm, done=done)
        plan = auto.build_actions([], [SUB], BEFORE, "0002")
        driver.run(plan, step=True, evidence_only=True)
        self.assertNotIn("press_dialog_button", [a.kind for a in done])
        self.assertEqual(["補助追加"], driver.cancelled)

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

    def test_driver_restores_jdl_window_after_terminal_confirm(self) -> None:
        class TerminalStealsFocus(FakeWin32):
            """確認のあいだ端末（別プロセス）が前面になり、set_foreground で JDL のダイアログへ戻る。"""

            def __init__(self):
                super().__init__(foreground=200, owner=MAIN)
                self.pids = {MAIN: PID, 200: PID, 999: 55}

            def process_id(self, hwnd):
                return self.pids[hwnd]

            def set_foreground(self, hwnd):
                self._foreground = hwnd

        win32 = TerminalStealsFocus()

        def confirm(_prompt):
            win32._foreground = 999  # 端末が前に出る
            return True

        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=confirm, done=done)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(len(plan.actions), driver.run(plan, step=True, evidence_only=True))

    def test_keys_stop_when_focus_is_outside_the_dialog(self) -> None:
        win32 = FakeWin32(foreground=200, owner=MAIN)
        win32._root = 300  # 前面は入力の画面だが、入力位置は別の窓の中
        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        with self.assertRaisesRegex(RuntimeError, "入力位置がありません"):
            driver.run(plan, step=True, evidence_only=True)
        self.assertNotIn("type_text", [a.kind for a in done])

    def test_typing_stops_if_ime_turns_on(self) -> None:
        """2026-12-06 G2 の5回目: 略名称の最後の文字が変換の途中で残った。打つ前・後に日本語入力が OFF のままかを確かめる。"""
        for when, states in (("前", [True]), ("後", [False, True])):
            win32 = FakeWin32()
            win32.ime_off_for_focus = lambda: True  # type: ignore[attr-defined]
            win32.ime_alphanumeric_for_focus = lambda: None  # type: ignore[attr-defined]
            reads = list(states)
            win32.ime_composes_for_focus = lambda reads=reads: reads.pop(0)  # type: ignore[attr-defined]
            win32.ime_open_for_focus = win32.ime_composes_for_focus  # type: ignore[attr-defined]  # 名前（全角）は ON/OFF で判断
            driver = JdlUiDriver(win32=win32)
            driver.pause = lambda _s: None
            sent: list = []
            with self.assertRaisesRegex(RuntimeError, "日本語入力"):
                driver._type_text("テスト自", lambda text, **_kw: sent.append(text))
            self.assertEqual([] if when == "前" else ["テスト自"], sent, when)

    def test_every_typed_name_goes_through_the_ime_check(self) -> None:
        """正式名称・略名称・補助名称は、欄ごとに別の type_text の手で、どれも _type_text（日本語入力の確認）を通る。"""
        plan = auto.build_actions([REQUEST], [SUB], BEFORE, "0002")
        typed = [a.value for a in plan.actions if a.kind == "type_text"]
        self.assertIn("テスト追加科目０１", typed)
        self.assertIn("テスト追", typed)
        self.assertIn("テスト補助01", typed)
        driver = JdlUiDriver(win32=FakeWin32())
        through: list = []
        driver._type_text = lambda text, _send: through.append(text)  # type: ignore[method-assign]
        import sys
        import types

        fake = types.ModuleType("pywinauto")
        fake.keyboard = types.ModuleType("pywinauto.keyboard")
        fake.keyboard.send_keys = lambda *_a, **_k: None
        with mock.patch.dict(sys.modules, {"pywinauto": fake, "pywinauto.keyboard": fake.keyboard}):
            for action in plan.actions:
                if action.kind == "type_text":
                    driver._do(None, action)
        self.assertEqual(typed, through)

    def test_short_name_field_ime_back_on_stops_before_save(self) -> None:
        """略名称の欄で日本語入力が ON に戻ったら、確定を押さずに止まる。"""
        win32 = FakeWin32()
        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)

        def do(_window, action):
            done.append(action)
            if action.kind == "expect_dialog":
                driver._expected_front = driver.win32.foreground()
            if action.kind == "type_text" and action.value == "テスト追":
                raise RuntimeError("「テスト追」を打ったあと、日本語入力が ON になっています")

        driver._do = do  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "日本語入力"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertNotIn("press_dialog_button", [a.kind for a in done])

    def test_ime_off_is_retried_and_reason_is_named(self) -> None:
        """6回目: 1回目の OFF が効かなくても、読み直して OFF になれば打つ。最後まで効かなければ理由を書き分けて止める。"""
        win32 = FakeWin32()
        tries = iter([False, False, True])
        win32.ime_off_for_focus = lambda: next(tries)  # type: ignore[attr-defined]
        win32.ime_alphanumeric_for_focus = lambda: None  # type: ignore[attr-defined]
        win32.ime_composes_for_focus = lambda: False  # type: ignore[attr-defined]
        driver = JdlUiDriver(win32=win32)
        driver.pause = lambda _s: None
        sent: list = []
        driver._type_text("8621", lambda text, **_kw: sent.append(text))
        self.assertEqual(["8621"], sent)
        win32.ime_off_for_focus = lambda: False  # type: ignore[attr-defined]
        for focus, why in ((1, "読み直すと ON のまま"), (0, "入力位置が取れません")):
            win32._focus = focus
            with self.assertRaisesRegex(RuntimeError, why):
                driver._type_text("8621", lambda text, **_kw: sent.append(text))
        self.assertEqual(["8621"], sent)

    def test_ime_composes_only_when_open_and_native_mode(self) -> None:
        """実験（2026-12-06）: 検索のコード欄は ON・半角英数（0x10）で数字は未確定にならない。名前の欄の ON は 0x19（ひらがな）。"""
        from accounting_converter.infrastructure.jdl_ui_driver import _Win32

        def make(open_status, conversion, focus=5, ime_window=9):
            win = object.__new__(_Win32)
            win.focus = lambda: focus  # type: ignore[method-assign]
            win._wintypes = type("W", (), {"HWND": staticmethod(lambda h: h)})
            win._imm32 = type("I", (), {"ImmGetDefaultIMEWnd": staticmethod(lambda _h: ime_window)})
            answers = {0x0005: open_status, 0x0001: conversion}
            win._user32 = type("U", (), {"SendMessageW": staticmethod(lambda _h, _m, w, _l: answers[w])})
            return win

        self.assertFalse(make(0, 0x19).ime_composes_for_focus())  # OFF
        self.assertFalse(make(1, 0x10).ime_composes_for_focus())  # ON でも半角英数（検索のコード欄）
        self.assertTrue(make(1, 0x19).ime_composes_for_focus())  # ON でひらがな（名前の欄）→ 打たない
        self.assertIsNone(make(1, 0x19, focus=0).ime_composes_for_focus())  # 入力位置が分からない → 止める側
        self.assertFalse(make(1, 0x19, ime_window=0).ime_composes_for_focus())  # 日本語入力のない欄

    def test_on_alphanumeric_allows_only_half_width_text(self) -> None:
        """ON・英数で打ってよいのは半角の数字・英字だけ。全角を含む名前は OFF のときだけ（全体レビュー 2026-12-06）。"""
        for text, should_type in (("8621", True), ("4", True), ("テスト自動入力０５", False), ("自動０５", False), ("テスト自動補助04", False)):
            win32 = FakeWin32()
            win32.ime_off_for_focus = lambda: True  # type: ignore[attr-defined]
            win32.ime_alphanumeric_for_focus = lambda: None  # type: ignore[attr-defined]
            win32.ime_composes_for_focus = lambda: False  # type: ignore[attr-defined]  # ON・英数
            win32.ime_open_for_focus = lambda: True  # type: ignore[attr-defined]
            driver = JdlUiDriver(win32=win32)
            driver.pause = lambda _s: None
            sent: list = []
            if should_type:
                driver._type_text(text, lambda t, **_kw: sent.append(t))
                self.assertEqual([text], sent)
            else:
                with self.assertRaisesRegex(RuntimeError, "日本語入力"):
                    driver._type_text(text, lambda t, **_kw: sent.append(t))
                self.assertEqual([], sent, text)

    def test_typing_passes_when_ime_stays_off(self) -> None:
        win32 = FakeWin32()
        win32.ime_off_for_focus = lambda: True  # type: ignore[attr-defined]
        win32.ime_alphanumeric_for_focus = lambda: None  # type: ignore[attr-defined]
        win32.ime_composes_for_focus = lambda: False  # type: ignore[attr-defined]
        win32.ime_open_for_focus = lambda: False  # type: ignore[attr-defined]
        driver = JdlUiDriver(win32=win32)
        driver.pause = lambda _s: None
        sent: list = []
        driver._type_text("テスト自", lambda text, **_kw: sent.append(text))
        self.assertEqual(["テスト自"], sent)

    def test_terminal_is_brought_to_front_before_every_question(self) -> None:
        """確認のたびに、始めた端末の窓を前に出す（JDL の画面で Enter を押させない）。確認のあとは JDL に戻す。"""
        TERMINAL = 999

        class Win(FakeWin32):
            def __init__(self):
                super().__init__(foreground=TERMINAL, owner=MAIN)
                self.calls = []

            def process_id(self, hwnd):
                return 55 if hwnd == TERMINAL else PID

            def set_foreground(self, hwnd):
                self.calls.append(hwnd)
                self._foreground = hwnd

        win32 = Win()
        fronts: list = []

        def confirm(prompt):
            fronts.append((win32.foreground(), "黒い窓をクリック" in prompt))
            return True

        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=confirm, done=done)
        original = driver._do

        def do(window, action):
            original(window, action)
            if action.kind == "expect_dialog":
                win32._foreground = 200
                driver._expected_front = 200

        driver._do = do  # type: ignore[method-assign]
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        driver.run(plan, step=True, evidence_only=True)
        self.assertEqual([(TERMINAL, False), (TERMINAL, False)], fronts)

    def test_question_says_click_terminal_when_it_cannot_come_front(self) -> None:
        prompts: list = []
        driver = driver_with(FakeWindow(), confirm=lambda p: prompts.append(p) or False, done=[])
        driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertIn("黒い窓をクリックしてから", prompts[0])

    def test_second_item_does_not_restore_to_the_closed_dialog(self) -> None:
        """2026-12-06 4回目: 1件目の確定で閉じた画面を戻す先にしたまま、2件目の確認のあと前面が端末のままで止まった。"""
        TERMINAL, DIALOGS = 999, iter([201, 202, 203, 204])
        alive: set = set()

        class Win(FakeWin32):
            def __init__(self):
                super().__init__(foreground=TERMINAL, owner=MAIN)

            def process_id(self, hwnd):
                return 55 if hwnd == TERMINAL else PID

            def set_foreground(self, hwnd):
                if hwnd == TERMINAL or hwnd == MAIN or hwnd in alive:
                    self._foreground = hwnd

            def is_window(self, hwnd):
                return hwnd in alive or hwnd in (MAIN, TERMINAL)

        win32 = Win()
        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)

        def do(_window, action):
            done.append(action)
            if action.kind == "expect_dialog":
                handle = next(DIALOGS)
                alive.add(handle)
                win32._foreground = handle
                driver._expected_front = handle
            elif action.kind == "press_dialog_button" or (action.kind == "key" and action.value == "ENTER" and len([a for a in done if a.kind == "key" and a.value == "ENTER"]) % 2 == 0):
                alive.discard(driver._expected_front)  # 画面が閉じる
                win32._foreground = MAIN

        driver._do = do  # type: ignore[method-assign]
        plan = auto.build_actions([REQUEST, reg.AccountRequest("8461", "外注費", "テスト外注")], [], BEFORE, "0002")
        self.assertEqual(len(plan.actions), driver.run(plan, step=True, evidence_only=True))
        self.assertEqual(len(plan.actions), driver.done)

    def _window_driver(self, win32, done, should_stop=None, confirm=lambda _p: True):
        driver = driver_with(FakeWindow(), win32=win32, confirm=confirm, done=done)
        driver.bring_terminal = False
        driver.should_stop = should_stop
        original = driver._do

        def do(window, action):
            original(window, action)
            if action.kind == "expect_dialog":
                driver._open_title = action.value

        driver._do = do  # type: ignore[method-assign]
        return driver

    def test_confirm_window_flow_does_not_switch_to_terminal(self) -> None:
        """確認の窓は前面を奪わない。端末を前に出さず、「黒い窓をクリック」とも言わない。"""
        TERMINAL = 999

        class Win(FakeWin32):
            def __init__(self):
                super().__init__(foreground=TERMINAL)
                self.calls = []

            def process_id(self, hwnd):
                return 55 if hwnd == TERMINAL else PID

            def set_foreground(self, hwnd):
                self.calls.append(hwnd)
                self._foreground = hwnd

        win32 = Win()
        prompts: list = []
        done: list = []
        driver = self._window_driver(win32, done, confirm=lambda p: prompts.append(p) or True)
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(len(plan.actions), driver.run(plan, step=True, evidence_only=True))
        self.assertNotIn(TERMINAL, win32.calls)
        self.assertFalse(any("黒い窓" in p for p in prompts))

    def test_confirm_window_flow_stops_if_front_changed_while_asking(self) -> None:
        win32 = FakeWin32()
        done: list = []

        def confirm(_prompt):
            win32._foreground = 555  # 確認のあいだに、ほかの窓が前に出た
            return True

        driver = self._window_driver(win32, done, confirm=confirm)
        with self.assertRaisesRegex(RuntimeError, "確認のあと、JDL の画面が前面から外れています"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertEqual([], done)

    def test_stop_before_first_step_types_nothing(self) -> None:
        done: list = []
        driver = self._window_driver(FakeWin32(), done, should_stop=lambda: "「止める」が押されました")
        with self.assertRaisesRegex(RuntimeError, "1 手目の前で止めました: 「止める」が押されました"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertEqual([], done)
        self.assertEqual([], driver.cancelled)

    def test_stop_inside_open_dialog_cancels_it_by_the_usual_rule(self) -> None:
        """入力画面が開いたまま止めるときは、今の決まりどおり _cancel（名前で読めるキャンセルだけ・科目追加は人が閉じる）。"""
        done: list = []
        flag: dict = {}

        def should_stop():
            return flag.get("reason")

        win32 = FakeWin32()
        driver = self._window_driver(win32, done, should_stop=should_stop)
        original = driver._do

        def do(window, action):
            original(window, action)
            if action.kind == "expect_dialog" and action.value == "科目追加":
                flag["reason"] = "キーボードが押されました"

        driver._do = do  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "キーボードが押されました（画面「科目追加」は保存せずに閉じました）"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertEqual(["科目追加"], driver.cancelled)
        self.assertEqual("expect_dialog", done[-1].kind)  # 開いたあとは1手も打っていない
        self.assertNotIn("press_dialog_button", [a.kind for a in done])

    def test_stop_while_asking_save_does_not_press_save(self) -> None:
        done: list = []
        driver = self._window_driver(FakeWin32(), done, confirm=lambda p: p.startswith("次の1件"))
        driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertNotIn("press_dialog_button", [a.kind for a in done])
        self.assertEqual(["科目追加"], driver.cancelled)

    def test_pick_dialog_button(self) -> None:
        from collections import namedtuple

        R = namedtuple("R", "left top right bottom")
        dialog = R(761, 216, 1469, 927)
        ok, cancel = R(1146, 846, 1290, 891), R(1302, 846, 1446, 891)
        # 科目追加: 名前が読めない2つ → 左が確定
        unnamed = [("ＪＤＬボタン", cancel), ("ＪＤＬボタン", ok), ("JButton50.OCX内部", ok), ("JButton50.OCX内部", cancel)]
        self.assertEqual(ok, pick_dialog_button(unnamed, "確定", dialog))
        # 名前があればそれ（検索・補助追加）
        named = [("確定(改行)", ok), ("キャンセル", cancel)]
        self.assertEqual(ok, pick_dialog_button(named, "確定", dialog))
        self.assertEqual(ok, pick_dialog_button([("実行(改行)", ok), ("キャンセル", cancel)], "実行", dialog))
        # キャンセル（目視で「違う」のとき）: 名前で読めるときだけ。名前のない2つでは位置で決めない
        self.assertEqual(cancel, pick_dialog_button(named, "キャンセル", dialog))
        self.assertIsInstance(pick_dialog_button(unnamed, "キャンセル", dialog), str)
        # 実行は名前で見つからなければ止める（位置では決めない）
        self.assertIsInstance(pick_dialog_button(unnamed, "実行", dialog), str)
        # 3つ・高さ違い・上の方にあると止める
        self.assertIsInstance(pick_dialog_button(unnamed + [("ＪＤＬボタン", R(800, 846, 900, 891))], "確定", dialog), str)
        self.assertIsInstance(pick_dialog_button([("ＪＤＬボタン", ok), ("ＪＤＬボタン", R(1302, 700, 1446, 745))], "確定", dialog), str)
        self.assertIsInstance(pick_dialog_button([("ＪＤＬボタン", R(1146, 300, 1290, 345)), ("ＪＤＬボタン", R(1302, 300, 1446, 345))], "確定", dialog), str)
        self.assertIsInstance(pick_dialog_button([("確定A", ok), ("確定B", cancel)], "確定", dialog), str)

    def test_driver_stops_when_focus_moves_inside_dialog(self) -> None:
        win32 = FakeWin32()
        done: list = []

        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)
        original = driver._step

        def step(number, action):
            if number == 4:  # 「8621」を打ったあと（次の手の前に）、人が同じ画面の中をクリックした
                win32._focus = 42
            original(number, action)

        driver._step = step  # type: ignore[method-assign]
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        with self.assertRaisesRegex(RuntimeError, "入力中の欄"):
            driver.run(plan, step=True, evidence_only=True)
        self.assertEqual(3, len(done))

    def test_focus_drift_before_save_stops_without_saving(self) -> None:
        """G2 の4回目と同じ形: 確定の前に入力位置が変わっていたら、目視で OK でも確定を押さない。"""
        win32 = FakeWin32()
        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)
        original = driver._step

        def step(number, action):
            if action.kind == "press_dialog_button":
                win32._focus = 43  # 略名称のあと、入力位置が先の欄（説明）へずれていた
            original(number, action)

        driver._step = step  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "入力中の欄"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertNotIn("press_dialog_button", [a.kind for a in done])

    def test_driver_runs_self_check_before_any_action(self) -> None:
        done: list = []
        driver = driver_with(FakeWindow(), confirm=lambda _p: True, done=done)

        def failing_check(_window):
            raise RuntimeError("自己点検: テスト")

        driver.self_check = failing_check  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "自己点検"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertEqual([], done)

    def test_keys_only_go_to_the_open_dialog(self) -> None:
        win32 = FakeWin32(foreground=MAIN)
        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)

        def do(_window, action):
            done.append(action)
            if action.kind == "expect_dialog":
                driver._expected_front = 200  # 検索の画面が開いた。前面は JDL 本体のまま（2026-12-06 実機と同じ形）

        driver._do = do  # type: ignore[method-assign]
        win32.set_foreground = lambda _hwnd: None  # 前に出せない
        with self.assertRaisesRegex(RuntimeError, "開いている入力の画面"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertEqual(["press_button", "expect_dialog"], [a.kind for a in done])

    def test_no_key_is_planned_for_the_main_window(self) -> None:
        """操作の列で、文字・キーの手の前には必ず「画面の確認」があり、その間に画面を閉じうる手（ボタン）がない。"""
        plan = auto.build_actions([REQUEST, reg.AccountRequest("8461", "外注費", "テスト外注")], [SUB], BEFORE, "0002")
        last_non_key = None
        for action in plan.actions:
            if action.kind in ("type_text", "key"):
                self.assertEqual("expect_dialog", last_non_key.kind, action.describe())
            else:
                last_non_key = action

    def test_keys_stop_when_dialog_closed_early(self) -> None:
        win32 = FakeWin32(foreground=MAIN)
        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)

        def do(_window, action):
            done.append(action)
            if action.kind == "expect_dialog":
                driver._expected_front = 200
                win32._foreground = 200

        driver._do = do  # type: ignore[method-assign]
        win32.set_foreground = lambda _hwnd: None
        closed = {"after": 3}  # 「8621」のあと、1回目の Enter で画面が閉じてしまった
        win32.is_window = lambda _hwnd: len(done) < closed["after"] + 1  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "JDL 本体にはキーを送らない"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertEqual(["press_button", "expect_dialog", "type_text", "key"], [a.kind for a in done])

    def test_foreground_allows_main_window_and_its_dialogs(self) -> None:
        self.assertIsNone(foreground_problem(FakeWin32(), MAIN, PID))
        self.assertIsNone(foreground_problem(FakeWin32(foreground=200, owner=MAIN), MAIN, PID))


class AutoInputCliTest(unittest.TestCase):
    def setUp(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest import mock

        from accounting_converter.tools import jdl_account_registration as cli

        self.cli = cli
        self.dir = Path(tempfile.mkdtemp())
        self.plan = self.dir / "plan.csv"
        self.plan.write_text("種類,親科目コード,親科目名,名前,略名称,補助コード\n科目,8621,消耗品費,テスト追加科目01,,\n", encoding="utf-8")
        self.pdf = self.dir / "before.pdf"
        self.pdf.write_bytes(b"pdf")
        patcher = mock.patch.object(cli, "read_master", lambda _p: BEFORE)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.calls: list = []
        # G5: 会社ごとの PASS の記録は一時フォルダへ。始める前の質問には、会社コードと y で答える
        env_patch = mock.patch.dict("os.environ", {"LOCALAPPDATA": str(self.dir / "appdata")})
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.answers = {"会社コード": "0002", "退避": "y"}
        ask_patch = mock.patch.object(
            cli, "_ask_line", lambda prompt: next(v for k, v in self.answers.items() if k in prompt)
        )
        ask_patch.start()
        self.addCleanup(ask_patch.stop)
        self.pdf_company = "エビデンス用テスト01"
        pdf_patch = mock.patch.object(cli, "_pdf_company_name", lambda _p: self.pdf_company)
        pdf_patch.start()
        self.addCleanup(pdf_patch.stop)

        test = self

        class FakeDriver:
            def __init__(self, confirm=None, confirm_save=None, image_dir=None, **kwargs):
                test.driver_kwargs = kwargs

            def run(self, plan, *, step, evidence_only, on_started=None):
                test.calls.append(plan)
                if test.fail_in_self_check:
                    raise RuntimeError(test.fail_in_self_check)  # 自己点検で止まる（on_started は呼ばれない）
                on_started()
                if test.fail_with:
                    raise RuntimeError(test.fail_with)
                return len(plan.actions)

        self.fail_with = ""
        self.fail_in_self_check = ""
        FakeDriver.fingerprint = lambda self: FINGERPRINT  # type: ignore[attr-defined]
        driver_patch = mock.patch("accounting_converter.infrastructure.jdl_ui_driver.JdlUiDriver", FakeDriver)
        driver_patch.start()
        self.addCleanup(driver_patch.stop)

    def args(self, *extra):
        # 既存のテストは黒い窓（端末）での確認。確認の窓のテストは window_args を使う
        return ["autoinput", str(self.plan), "--before", str(self.pdf), "--company", "0002", *extra, "--terminal-confirm"]

    def window_args(self):
        return ["autoinput", str(self.plan), "--before", str(self.pdf), "--company", "0002", "--run", "--step"]

    def run_window_flow(self, answers=(True, True)):
        """確認の窓の流れを、窓を出さずに（偽の窓で）その場で動かす。"""
        from unittest import mock

        test = self

        class FakeSession:
            def should_stop(self):
                return None

        class FakeWindow:
            session = FakeSession()

            def confirm(self, _prompt):
                return answers[0]

            def confirm_save(self, _prompt):
                return answers[1]

        def fake_run(work, win32=None):
            test.window_message = work(FakeWindow())

        with mock.patch.object(self.cli, "_run_with_confirm_window", lambda work: fake_run(work)):
            return self.cli.main(self.window_args())

    def test_verify_records_pass_only_when_both_pdfs_are_the_same_company(self) -> None:
        """別の会社の PDF で PASS を記録しない（全体レビュー 2026-12-08）。"""
        import contextlib
        import io
        from unittest import mock

        from accounting_converter.application.jdl_autoinput_guard import CompanyHistory, default_history_path

        after = self.dir / "after.pdf"
        after.write_bytes(b"pdf2")
        passed = mock.Mock(passed=True, problems=(), summary=lambda: "照合 PASS")
        names = {}
        args = ["verify", str(self.plan), "--before", str(self.pdf), "--after", str(after), "--company", "0002"]
        history = CompanyHistory(default_history_path())
        with mock.patch.object(self.cli.reg, "verify_registration", lambda *a: passed), \
                mock.patch.object(self.cli, "_pdf_company_name", lambda path: names.get(path.name)):
            for before_name, after_name in (("エビデンス用テスト01", "別の会社"), ("エビデンス用テスト01", None)):
                names.update({"before.pdf": before_name, "after.pdf": after_name})
                with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(1, self.cli.main(args))
                self.assertFalse(history.has_passed("0002"))
            names.update({"before.pdf": "エビ デンス用テスト01", "after.pdf": "エビデンス用テスト０１"})
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, self.cli.main(args))
        self.assertTrue(history.has_passed("0002"))

    def test_g5_preflight_stops_before_jdl(self) -> None:
        """G5: 会社コードの打ち間違い・退避の申告なし・初回の件数超えは、JDL に触る前に止まる。"""
        import contextlib
        import io

        for key, value in (("会社コード", "0003"), ("退避", "n")):
            self.answers = {"会社コード": "0002", "退避": "y", key: value}
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(1, self.cli.main(self.window_args()))
        self.assertEqual([], self.calls)
        self.answers = {"会社コード": "０００２", "退避": "y"}  # 全角の数字も受け付ける
        self.plan.write_text(
            "種類,親科目コード,親科目名,名前,略名称,補助コード\n科目,8621,消耗品費,テスト追加科目01,,\n科目,8461,外注費,テスト追加科目02,,\n",
            encoding="utf-8",
        )
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(1, self.cli.main(self.window_args()))  # PASS の記録がない会社は1件だけ
        self.assertIn("1回目は1件だけ", err.getvalue())
        # 照合 PASS を記録すると、まとめて入れられる
        from accounting_converter.application.jdl_autoinput_guard import CompanyHistory, default_history_path

        CompanyHistory(default_history_path()).record_pass("0002")
        self.assertEqual(0, self.run_window_flow())
        self.assertEqual(1, len(self.calls))

    def test_pdf_company_name_is_read_and_checked(self) -> None:
        """2026-12-08 実機の見出しの形: 1行目「科 目 一 覧」、2行目に会社名、3行目に決算日。"""
        from accounting_converter.application import jdl_autoinput_guard as guard

        page = "科 目 一 覧                1頁\nエビ デンス用テスト01\n令和 9年 3月31日決算\nコード 科目名\n"
        self.assertEqual("エビ デンス用テスト01", guard.company_name_from_pdf_first_page(page))
        self.assertIsNone(guard.company_name_from_pdf_first_page("科 目 一 覧\n令和 9年 3月31日決算\n"))
        self.assertIsNone(guard.company_name_from_pdf_first_page("別の帳票\n会社\n"))
        self.assertIsNone(guard.pdf_company_name_problem("エビ デンス用テスト０１", "エビデンス用テスト01"))
        self.assertIsNotNone(guard.pdf_company_name_problem("エビデンス用テスト02", "エビデンス用テスト01"))
        self.assertIsNotNone(guard.pdf_company_name_problem(None, "エビデンス用テスト01"))
        # CLI: --company-name を付けたら、PDF の会社名が違えば JDL に触る前に止まる
        import contextlib
        import io

        args = [*self.window_args(), "--company-name", "エビデンス用テスト01"]
        self.pdf_company = "別の会社"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(1, self.cli.main(args))
        self.assertIn("PDF の会社名", err.getvalue())
        self.pdf_company = None
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(1, self.cli.main(args))
        self.assertEqual([], self.calls)

    def test_company_name_is_checked_against_title(self) -> None:
        title = "JDL IBEX出納帳 ［0002］エビデンス用テスト01 （令和 9年 3月31日決算）"
        self.assertIsNone(auto.check_company(title, "0002", evidence_only=True, expected_name="エビデンス用テスト０１"))
        self.assertIn("違います", auto.check_company(title, "0002", evidence_only=True, expected_name="別の会社"))
        self.assertIsNone(auto.check_company(title, "0002", evidence_only=True))  # エビデンス用は名前なしでも動く
        reason = auto.check_company(title.replace("0002", "0514"), "0514", evidence_only=False)
        self.assertIn("会社名", reason)  # 顧問先の会社は会社名の指定が必須

    def test_window_flow_runs_driver_without_terminal_and_with_stop_check(self) -> None:
        self.assertEqual(0, self.run_window_flow())
        self.assertEqual(1, len(self.calls))
        self.assertFalse(self.driver_kwargs["bring_terminal"])
        self.assertTrue(callable(self.driver_kwargs["should_stop"]))
        self.assertIn("照合", self.window_message)
        log = self.plan.with_name(self.plan.name + ".autoinput_log.json").read_text(encoding="utf-8")
        self.assertIn("finished", log)
        self.assertNotIn(self.plan.name, log)  # 予定表のファイル名（顧問先名が入りうる）は残さない
        self.assertIn("plan_sha256", log)

    def test_window_flow_stop_is_logged_and_blocks_rerun(self) -> None:
        import contextlib
        import io

        self.fail_with = "1 手目の前で止めました: 「止める」が押されました"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(2, self.run_window_flow())
            self.assertEqual(1, self.run_window_flow())
        self.assertIn("止める", err.getvalue())
        self.assertEqual(1, len(self.calls))

    def test_display_only_without_run(self) -> None:
        self.assertEqual(0, self.cli.main(self.args()))
        self.assertEqual([], self.calls)

    def test_run_requires_step(self) -> None:
        self.assertEqual(1, self.cli.main(self.args("--run")))
        self.assertEqual([], self.calls)

    def test_second_run_with_same_plan_and_pdf_is_refused(self) -> None:
        import contextlib
        import io

        self.assertEqual(0, self.cli.main(self.args("--run", "--step")))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(1, self.cli.main(self.args("--run", "--step")))
        self.assertEqual(1, len(self.calls))
        self.assertIn("二重に登録しない", err.getvalue())
        self.assertIn("作り直す", err.getvalue())

    def test_unverified_environment_on_client_company_does_not_run(self) -> None:
        import contextlib
        import io

        self.answers = {"会社コード": "0514", "退避": "y"}
        self.pdf_company = "架空の会社"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = self.cli.main(
                ["autoinput", str(self.plan), "--before", str(self.pdf), "--company", "0514", "--company-name", "架空の会社", "--run", "--step"]
            )
        self.assertEqual(1, code)
        self.assertEqual([], self.calls)
        self.assertIn("手順書", err.getvalue())
        # 環境で止まったときは実行記録を残さない（JDL に何も打っていないので、同じ組でやり直せる）
        self.assertFalse(self.plan.with_name(self.plan.name + ".autoinput_log.json").exists())

    def test_stop_shows_recovery_and_blocks_rerun(self) -> None:
        import contextlib
        import io

        self.fail_with = "前面に JDL ではない窓があります。"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(2, self.cli.main(self.args("--run", "--step")))
            self.assertEqual(1, self.cli.main(self.args("--run", "--step")))
        self.assertIn("キャンセル", err.getvalue())
        self.assertIn("verify", err.getvalue())
        self.assertEqual(1, len(self.calls))

    def test_prompt_discards_keys_pressed_while_busy_and_shows_banners(self) -> None:
        import contextlib
        import io
        from unittest import mock

        discarded: list = []
        out = io.StringIO()
        with mock.patch.object(self.cli, "_discard_pending_keys", lambda: discarded.append(1)), contextlib.redirect_stdout(out):
            captured = {}

            class AskingDriver:
                def __init__(self, confirm=None, confirm_save=None, image_dir=None, **_kwargs):
                    captured["confirm"], captured["save"] = confirm, confirm_save

                def run(self, plan, *, step, evidence_only, on_started=None):
                    on_started()
                    with mock.patch("builtins.input", lambda _p: ""):
                        assert captured["confirm"]("次の1件")
                        # 確定・実行の前は、Enter だけでは進まない
                        assert not captured["save"]("確定の前")
                    with mock.patch("builtins.input", lambda _p: "y"):
                        assert captured["save"]("確定の前")
                    return len(plan.actions)

            AskingDriver.fingerprint = lambda self: FINGERPRINT  # type: ignore[attr-defined]
            with mock.patch("accounting_converter.infrastructure.jdl_ui_driver.JdlUiDriver", AskingDriver):
                self.assertEqual(0, self.cli.main(self.args("--run", "--step")))
        self.assertEqual([1, 1, 1], discarded)
        text = out.getvalue()
        self.assertIn("いま Enter を押してください", text)
        self.assertIn("y を押して Enter", text)
        self.assertIn("入力中です。マウスとキーボードに触らないでください", text)
        self.assertIn("もう触って大丈夫です", text)

    def test_self_check_stop_leaves_no_log_and_allows_rerun(self) -> None:
        import contextlib
        import io

        self.fail_in_self_check = "自己点検: 科目追加の画面が ESC で閉じません。"
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(2, self.cli.main(self.args("--run", "--step")))
        self.assertIn("キャンセル", err.getvalue())
        # 自己点検は何も保存しないので、記録を残さず、同じ予定表と PDF の組でやり直せる
        self.assertFalse(self.plan.with_name(self.plan.name + ".autoinput_log.json").exists())
        self.fail_in_self_check = ""
        self.assertEqual(0, self.cli.main(self.args("--run", "--step")))
        self.assertEqual(2, len(self.calls))




@unittest.skipUnless(__import__("sys").platform == "win32", "Windows だけ")
class Win32ReadTest(unittest.TestCase):
    def test_own_integrity_is_readable(self) -> None:
        from accounting_converter.infrastructure.jdl_ui_driver import _Win32

        win32 = _Win32()
        self.assertIsNotNone(win32.own_integrity())
        import os

        self.assertFalse(win32.runs_with_higher_privilege(os.getpid()))


class EnvironmentTest(unittest.TestCase):
    def entry(self, **change):
        item = {
            "key": FINGERPRINT.key(), "verified_on": "2026-12-06", "company_code": "0002",
            "before_pdf_sha256": "a" * 64, "after_pdf_sha256": "b" * 64, "verify_result": "PASS",
        }
        item.update(change)
        return item

    def load(self, *items):
        import json

        return env.load_verified(json.dumps({"environments": list(items)}))

    def test_granularity_ignores_monthly_windows_update_and_jdl_build(self) -> None:
        verified, _ = self.load(self.entry())
        later = env.EnvironmentFingerprint("JDL IBEX出納帳", "39.0.1.5", True, False, "10.0.22631.4890", 144, "Microsoft IME", "04110411")
        self.assertIsNotNone(env.match_environment(later, verified)[0])

    def test_any_real_difference_falls_back_to_guide(self) -> None:
        verified, _ = self.load(self.entry())
        for changed in (
            env.EnvironmentFingerprint("JDL IBEX出納帳", "40.0.0.1", True, False, "10.0.22631.4460", 144, "Microsoft IME", "04110411"),
            env.EnvironmentFingerprint("JDL IBEX出納帳", "39.0.0.3", True, False, "10.0.26100.1", 144, "Microsoft IME", "04110411"),
            env.EnvironmentFingerprint("JDL IBEX出納帳", "39.0.0.3", True, False, "10.0.22631.4460", 96, "Microsoft IME", "04110411"),
            env.EnvironmentFingerprint("JDL IBEX出納帳", "39.0.0.3", True, False, "10.0.22631.4460", 144, "ATOK", "04110411"),
        ):
            matched, differences = env.match_environment(changed, verified)
            self.assertIsNone(matched)
            self.assertEqual(1, len(differences))

    def test_entries_without_pass_evidence_are_not_loaded(self) -> None:
        verified, skipped = self.load(
            self.entry(before_pdf_sha256=""),
            self.entry(verify_result="FAIL"),
            self.entry(company_code="0514"),
            {"key": FINGERPRINT.key()},
            self.entry(key={"jdl_version": "39.0"}),
        )
        self.assertEqual([], verified)
        self.assertEqual(5, len(skipped))

    def test_empty_list_and_admin_jdl(self) -> None:
        matched, differences = env.match_environment(FINGERPRINT, [])
        self.assertIsNone(matched)
        self.assertIn("まだ1つも", differences[0])
        admin = env.EnvironmentFingerprint("JDL", "39.0.0.3", True, True, "10.0.22631.1", 144, "Microsoft IME", "04110411")
        self.assertIn("管理者", admin.blocking_problems()[0])

    def test_shipped_list_loads(self) -> None:
        from pathlib import Path

        text = Path(env.__file__).with_name("jdl_autoinput_verified_environments.json").read_text(encoding="utf-8")
        verified, skipped = env.load_verified(text)
        self.assertEqual([], skipped)


if __name__ == "__main__":
    unittest.main()
