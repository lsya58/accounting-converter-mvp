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
