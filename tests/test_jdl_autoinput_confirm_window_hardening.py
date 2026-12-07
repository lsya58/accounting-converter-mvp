"""確認の窓と人の入力の見張りの直し（PC なし磨きスレッドの指摘 2026-12-07）。"""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import time
import unittest

from accounting_converter.application import jdl_account_autoinput as auto
from tests.test_jdl_account_autoinput import BEFORE, REQUEST, FakeWin32, FakeWindow, driver_with

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt import jdl_autoinput_confirm_window as cw

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False


class HumanInputDetectionTest(unittest.TestCase):
    """キーの見張り（フック）が黙って外されても、最後の入力の時刻で人の入力に気づいて止める。"""

    def make(self, human_at_step=None):
        clock = {"now": 1000, "last": 900}
        win32 = FakeWin32()
        win32.input_ticks = lambda: (clock["last"], clock["now"])  # type: ignore[attr-defined]
        done: list = []
        driver = driver_with(FakeWindow(), win32=win32, confirm=lambda _p: True, done=done)
        driver.bring_terminal = False
        original = driver._do

        def do(window, action):
            original(window, action)
            clock["now"] += 500
            clock["last"] = clock["now"] - 20  # 自分の入力（打ち終えた直前）
            if human_at_step is not None and len(done) == human_at_step:
                clock["last"] = clock["now"] + 400  # 打ち終えたあとに人の入力

        driver._do = do  # type: ignore[method-assign]
        return driver, done

    def test_own_input_does_not_stop(self) -> None:
        driver, _done = self.make()
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(len(plan.actions), driver.run(plan, step=True, evidence_only=True))

    def test_human_input_between_steps_stops(self) -> None:
        driver, done = self.make(human_at_step=3)
        with self.assertRaisesRegex(RuntimeError, "キーボードかマウスが使われました"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertEqual(3, len(done))

    def test_waits_after_answer_before_taking_baseline(self) -> None:
        """押した直後の手の動きで止めないよう、答えのあと少し待ってから基準を取る。"""
        driver, _done = self.make()
        pauses: list = []
        driver.pause = pauses.append
        driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertIn(driver.AFTER_ANSWER_SECONDS, pauses)

    def test_terminal_flow_does_not_use_it(self) -> None:
        driver, _done = self.make(human_at_step=3)
        driver.bring_terminal = True
        driver.win32._foreground = 100  # noqa: SLF001
        self.assertIsNone(driver._human_input_since_baseline())  # noqa: SLF001

    def test_unreadable_input_time_stops(self) -> None:
        driver, _done = self.make()
        driver.bring_terminal = False
        driver._input_baseline = 1000  # noqa: SLF001
        driver.win32.input_ticks = lambda: None  # type: ignore[attr-defined]
        self.assertIn("読めません", driver._human_input_since_baseline())  # noqa: SLF001


class FrontRestoreAfterAnswerTest(unittest.TestCase):
    """2026-12-07 実機: 保存の確認を押したあと、科目追加の画面が前面から外れ JDL 本体が前に来て止まった。
    同じ画面が開いていて、前に戻すと入力位置も確認の前と同じなら続ける。違えば止める。"""

    DIALOG = 200

    def make(self, focus_after_restore=None):
        test = self

        class Win(FakeWin32):
            def set_foreground(self, hwnd):
                self._foreground = hwnd
                if focus_after_restore is not None and hwnd == test.DIALOG:
                    self._focus = focus_after_restore

        win32 = Win()
        win32._focus = 7  # noqa: SLF001
        done: list = []

        def confirm(prompt):
            if not prompt.startswith("次の1件"):
                win32._foreground = 100  # 押したあと JDL 本体が前に来た
            return True

        driver = driver_with(FakeWindow(), win32=win32, confirm=confirm, done=done)
        driver.bring_terminal = False
        original = driver._do

        def do(window, action):
            original(window, action)
            if action.kind == "expect_dialog":
                win32._foreground = self.DIALOG
                driver._expected_front = self.DIALOG  # noqa: SLF001

        driver._do = do  # type: ignore[method-assign]
        return driver, done

    def test_restores_and_saves_when_same_dialog_and_field(self) -> None:
        driver, done = self.make()
        plan = auto.build_actions([REQUEST], [], BEFORE, "0002")
        self.assertEqual(len(plan.actions), driver.run(plan, step=True, evidence_only=True))
        self.assertEqual("press_dialog_button", done[-1].kind)

    def test_stops_when_field_changed(self) -> None:
        driver, done = self.make(focus_after_restore=99)
        with self.assertRaisesRegex(RuntimeError, "入力中の欄が確認の前と違います"):
            driver.run(auto.build_actions([REQUEST], [], BEFORE, "0002"), step=True, evidence_only=True)
        self.assertNotIn("press_dialog_button", [a.kind for a in done])


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 がない")
class SessionRaceTest(unittest.TestCase):
    def test_stop_before_question_returns_at_once(self) -> None:
        session = cw.ConfirmSession(timeout=30)
        session.stop("「止める」が押されました")
        session.begin_question()  # 止めたあとは待たない
        started = time.monotonic()
        self.assertFalse(session.wait_answer())
        self.assertLess(time.monotonic() - started, 1)


class _Screen:
    def __init__(self, avoid=(10, 10, 1910, 1150), rect=(0, 0, 460, 260)):
        self.avoid, self.rect = avoid, rect

    def input_dialog_rect(self):
        if isinstance(self.avoid, Exception):
            raise self.avoid
        return self.avoid

    def work_areas(self):
        return [(0, 0, 1920, 1160)]

    def window_rect(self, _hwnd):
        return self.rect

    def move(self, *_):
        pass

    def make_no_activate(self, _hwnd):
        pass


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 がない")
class ConfirmWindowHardeningTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def make(self, screen):
        session = cw.ConfirmSession(timeout=5)
        window = cw.ConfirmWindow(session, win32=screen, press_delay_ms=0, poll_ms=10_000)
        window.show()
        self.addCleanup(window.deleteLater)
        return session, window

    def test_question_never_hides_the_plan_to_fit(self) -> None:
        _session, window = self.make(_Screen())
        window.show_question("save", "科目「テスト」略名称「テス」")
        self.assertTrue(window.body.isVisible())  # 予定を隠して置くことはしない
        self.assertFalse(window._placement_ok)  # noqa: SLF001
        self.assertFalse(window.primary.isEnabled())

    def test_size_does_not_change_between_states(self) -> None:
        """2026-12-07 実機: 保存を押したあと窓の大きさが変わり、続けてのクリックが JDL の「確定」に当たったとみられる。"""
        _session, window = self.make(_Screen(avoid=None, rect=(1432, 712, 1912, 1152)))
        sizes = set()
        for show in (window.show_busy, lambda: window.show_question("ask", "一覧\n" * 40), lambda: window.show_question("save", "短い"), window.show_busy):
            show()
            self.app.processEvents()
            sizes.add((window.width(), window.height()))
        self.assertEqual({cw.WINDOW_SIZE}, sizes)

    def test_does_not_move_right_after_a_click(self) -> None:
        moves: list = []

        class Moves(_Screen):
            def move(self, *args):
                moves.append(args)

        screen = Moves(avoid=None, rect=(0, 0, 480, 440))  # いまは左上、置くべきは右下
        _session, window = self.make(screen)
        window._last_click = time.monotonic()  # noqa: SLF001 - 押した直後
        window._place_once()  # noqa: SLF001
        self.assertEqual([], moves)
        window._last_click = 0.0  # noqa: SLF001
        window._place_once()  # noqa: SLF001
        self.assertEqual(1, len(moves))

    def test_busy_may_fold_the_text(self) -> None:
        _session, window = self.make(_Screen())
        window.show_busy()
        self.assertTrue(window.stop_button.isVisible())

    def test_unreadable_rects_are_problems(self) -> None:
        _session, window = self.make(_Screen(rect=None))
        self.assertIn("読めません", window._place_once())  # noqa: SLF001
        _session, window = self.make(_Screen(avoid=RuntimeError("JDL の画面の位置が読めません")))
        self.assertIn("読めません", window._place_once())  # noqa: SLF001

    def test_known_jdl_root_is_used_for_avoiding(self) -> None:
        roots: list = []

        class Rooted(_Screen):
            def input_dialog_rect(self, root=0):
                roots.append(root)
                return None

        _session, window = self.make(Rooted(rect=(1452, 892, 1912, 1152)))
        window.jdl_root = lambda: 4242
        window._place_once()  # noqa: SLF001
        self.assertEqual(4242, roots[-1])

    def test_watcher_failure_is_reported_as_is(self) -> None:
        class Fails(_Screen):
            def __init__(self):
                super().__init__(avoid=None, rect=(1452, 892, 1912, 1152))

            def watch_keys(self, _cb):
                raise RuntimeError("人のキーの見張りを始められません。自動入力はしないで止めます。")

            def stop_watching_keys(self):
                pass

        with self.assertRaisesRegex(RuntimeError, "見張りを始められません"):
            cw.run_with_confirm_window(lambda _w: "x", win32=Fails())


if __name__ == "__main__":
    unittest.main()
