"""科目の自動入力の確認の窓: 置き方（計算だけ）と、窓の押し方・止め方（PySide6 があるときだけ）。"""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import threading
import time
import unittest

from accounting_converter.application.jdl_autoinput_placement import overlaps, place, placement_problem

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt import jdl_autoinput_confirm_window as cw

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False

SCREEN = (0, 0, 1920, 1160)  # 作業領域（タスクバーを除く）
SECOND = (1920, 0, 3840, 1040)  # 右に2台目
SIZE = (460, 260)


class PlacementTest(unittest.TestCase):
    def test_right_of_dialog_when_room(self) -> None:
        dialog = (600, 200, 1300, 900)
        rect = place(SIZE, dialog, [SCREEN])
        self.assertIsNotNone(rect)
        self.assertFalse(overlaps(rect, dialog))
        self.assertGreaterEqual(rect[0], dialog[2])

    def test_left_then_below_then_above(self) -> None:
        right_edge = (1300, 200, 1920, 700)
        rect = place(SIZE, right_edge, [SCREEN])
        self.assertLessEqual(rect[2], right_edge[0])
        wide = (0, 0, 1920, 600)
        rect = place(SIZE, wide, [SCREEN])
        self.assertGreaterEqual(rect[1], wide[3])
        wide_bottom = (0, 500, 1920, 1160)
        rect = place(SIZE, wide_bottom, [SCREEN])
        self.assertLessEqual(rect[3], wide_bottom[1])

    def test_no_room_returns_none(self) -> None:
        self.assertIsNone(place(SIZE, (100, 100, 1820, 1060), [SCREEN]))

    def test_dialog_spanning_two_monitors_stops(self) -> None:
        """複数モニター（拡大率が違ってもよい）をまたぐ JDL の画面は、どちらのモニターにも収まらないので止める側。"""
        self.assertIsNone(place(SIZE, (1700, 200, 2400, 900), [SCREEN, SECOND]))

    def test_window_stays_on_the_dialogs_monitor(self) -> None:
        dialog = (1920 + 600, 200, 1920 + 1300, 900)
        rect = place(SIZE, dialog, [SCREEN, SECOND])
        self.assertTrue(SECOND[0] <= rect[0] and rect[2] <= SECOND[2])

    def test_no_dialog_goes_bottom_right(self) -> None:
        rect = place(SIZE, None, [SCREEN])
        self.assertEqual((SCREEN[2] - 8, SCREEN[3] - 8), (rect[2], rect[3]))

    def test_problem_after_move(self) -> None:
        dialog = (600, 200, 1300, 900)
        self.assertIsNone(placement_problem((1308, 200, 1768, 460), dialog, [SCREEN]))
        # 拡大率の違うモニターへ移って大きくなり、重なった
        self.assertIn("重なって", placement_problem((1200, 200, 1900, 600), dialog, [SCREEN]))
        # 2台のモニターをまたいだ
        self.assertIn("収まって", placement_problem((1700, 200, 2160, 460), None, [SCREEN, SECOND]))
        # JDL の画面と別のモニター
        self.assertIn("別のモニター", placement_problem((2000, 100, 2460, 360), dialog, [SCREEN, SECOND]))


class PlacementEdgeTest(unittest.TestCase):
    """モニターの並び方・大きさの端のケース（PC なしで足したテスト。2026-12-07）."""

    def test_monitors_stacked_vertically(self) -> None:
        top = (0, -1080, 1920, -40)  # 上に2台目（主モニターより上は負の座標）
        dialog = (600, -900, 1400, -300)
        rect = place(SIZE, dialog, [SCREEN, top])
        self.assertIsNotNone(rect)
        self.assertTrue(top[0] <= rect[0] and top[1] <= rect[1] and rect[2] <= top[2] and rect[3] <= top[3])
        self.assertFalse(overlaps(rect, dialog))
        self.assertIsNone(placement_problem(rect, dialog, [SCREEN, top]))
        # 上下のモニターをまたぐ入力画面では置かない（止める側）
        self.assertIsNone(place(SIZE, (600, -300, 1400, 300), [SCREEN, top]))

    def test_monitor_left_of_primary_has_negative_origin(self) -> None:
        left = (-1920, 0, 0, 1040)
        dialog = (-1800, 100, -1100, 700)
        rect = place(SIZE, dialog, [SCREEN, left])
        self.assertEqual((-1100 + 8, 100, -1100 + 8 + 460, 100 + 260), rect)  # 右に置く
        # 右に入らなければ左、左にも入らなければ下（負の座標でも同じ順）
        wide = (-1700, 100, -300, 600)
        rect = place(SIZE, wide, [SCREEN, left])
        self.assertIsNotNone(rect)
        self.assertGreaterEqual(rect[1], 600 + 8)
        self.assertTrue(left[0] <= rect[0] and rect[2] <= left[2])
        # 主モニターへはみ出さない
        self.assertIsNone(placement_problem(rect, wide, [SCREEN, left]))

    def test_window_larger_than_screen_never_placed(self) -> None:
        small = (0, 0, 800, 600)
        self.assertIsNone(place((900, 200), None, [small]))
        self.assertIsNone(place((300, 700), None, [small]))
        self.assertIsNone(place((900, 700), (100, 100, 300, 300), [small]))
        self.assertIsNone(place((0, 260), None, [SCREEN]))
        self.assertIsNone(place(SIZE, None, []))

    def test_fallback_area_must_be_a_real_work_area(self) -> None:
        # 入力画面がないとき: 指定の作業領域が今のモニターの中にあればそこ、なければ最初の作業領域の右下
        rect = place(SIZE, None, [SCREEN, SECOND], fallback_area=SECOND)
        self.assertEqual((3840 - 8 - 460, 1040 - 8 - 260, 3840 - 8, 1040 - 8), rect)
        rect = place(SIZE, None, [SCREEN, SECOND], fallback_area=(5000, 0, 6000, 1000))
        self.assertEqual((1920 - 8 - 460, 1160 - 8 - 260, 1920 - 8, 1160 - 8), rect)

    def test_dialog_touching_the_edge_still_counts_as_inside(self) -> None:
        dialog = (0, 0, 900, 700)  # 作業領域の角にぴったり
        rect = place(SIZE, dialog, [SCREEN])
        self.assertEqual((908, 8, 908 + 460, 8 + 260), rect)


class SessionTest(unittest.TestCase):
    def setUp(self) -> None:
        if not PYSIDE6_AVAILABLE:
            self.skipTest("PySide6 がない")

    def test_answer_timeout_and_stop(self) -> None:
        session = cw.ConfirmSession(timeout=0.3)
        session.begin_question()
        self.assertFalse(session.wait_answer())  # 答えが来ない → 止める
        self.assertIn("答えがありませんでした", session.should_stop())
        session = cw.ConfirmSession()
        session.begin_question()
        threading.Timer(0.1, lambda: session.stop("確認の窓が閉じられました")).start()
        self.assertFalse(session.wait_answer())
        # 止めたあとの「はい」は効かない
        session.begin_question()
        session.answer(True)
        self.assertFalse(session.wait_answer())


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 がない")
class ConfirmWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def make(self, delay=200):
        session = cw.ConfirmSession(timeout=5)
        window = cw.ConfirmWindow(session, win32=None, press_delay_ms=delay)
        window.show()
        self.addCleanup(window.deleteLater)
        return session, window

    def ask_in_thread(self, window, kind="ask"):
        result: dict = {}

        def worker():
            result["answer"] = (window.confirm_save if kind == "save" else window.confirm)("次の1件")

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.wait_until(lambda: window.state == kind)
        return thread, result

    def wait_until(self, condition, seconds=3):
        deadline = time.monotonic() + seconds
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(condition())

    def finish(self, thread):
        deadline = time.monotonic() + 3
        while thread.is_alive() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(thread.is_alive())

    def test_window_never_takes_focus_and_buttons_have_no_focus(self) -> None:
        _session, window = self.make()
        self.assertTrue(window.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.assertTrue(window.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertTrue(window.testAttribute(Qt.WA_ShowWithoutActivating))
        for button in (window.primary, window.cancel, window.stop_button, window.close_button):
            self.assertEqual(Qt.NoFocus, button.focusPolicy())

    def test_keys_never_answer(self) -> None:
        _session, window = self.make(delay=0)
        thread, result = self.ask_in_thread(window)
        self.wait_until(lambda: window.primary.isEnabled())
        for key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Y, Qt.Key_Escape, Qt.Key_Tab):
            QTest.keyClick(window, key)
            QTest.keyClick(window.primary, key)
        self.app.processEvents()
        self.assertNotIn("answer", result)
        self.assertEqual("ask", window.state)
        QTest.mouseClick(window.primary, Qt.LeftButton)
        self.finish(thread)
        self.assertTrue(result["answer"])
        self.assertEqual("busy", window.state)

    def test_buttons_wait_one_delay_before_they_work(self) -> None:
        _session, window = self.make(delay=300)
        thread, result = self.ask_in_thread(window)
        self.assertFalse(window.primary.isEnabled())
        window._clicked(True)  # 出てすぐのクリック（前の操作の残り）は効かない
        self.app.processEvents()
        self.assertNotIn("answer", result)
        self.wait_until(lambda: window.primary.isEnabled())
        QTest.mouseClick(window.cancel, Qt.LeftButton)
        self.finish(thread)
        self.assertFalse(result["answer"])

    def test_save_button_only_in_save_state(self) -> None:
        _session, window = self.make(delay=0)
        thread, _result = self.ask_in_thread(window)
        self.assertEqual("進める", window.primary.text())
        self.wait_until(lambda: window.cancel.isEnabled())
        QTest.mouseClick(window.cancel, Qt.LeftButton)
        self.finish(thread)
        thread, result = self.ask_in_thread(window, kind="save")
        self.assertEqual("保存する", window.primary.text())
        self.assertIn("マウス", window.note.text())
        self.wait_until(lambda: window.primary.isEnabled())
        QTest.mouseClick(window.primary, Qt.LeftButton)
        self.finish(thread)
        self.assertTrue(result["answer"])
        # 入力中（赤）には「保存する」も「進める」もない。あるのは「止める」だけ
        self.assertFalse(window.primary.isVisible())
        self.assertTrue(window.stop_button.isVisible())
        self.assertIn("マウスとキーボードに触らない", window.body.text())

    def test_closing_window_stops(self) -> None:
        session, window = self.make(delay=0)
        thread, result = self.ask_in_thread(window)
        window.close()  # × や Alt+F4
        self.finish(thread)
        self.assertFalse(result["answer"])
        self.assertIn("閉じられました", session.should_stop())
        # 閉じたあとの確認は聞かずに「やめる」
        self.assertFalse(window.confirm("次"))

    def test_stop_button_while_busy(self) -> None:
        session, window = self.make(delay=0)
        QTest.mouseClick(window.stop_button, Qt.LeftButton)
        self.assertEqual("「止める」が押されました", session.should_stop())

    def test_placement_failure_disables_buttons_and_stops(self) -> None:
        class NoRoom:
            def __init__(self):
                self.watching = False

            def input_dialog_rect(self):
                return (10, 10, 1910, 1150)

            def work_areas(self):
                return [(0, 0, 1920, 1160)]

            def window_rect(self, _hwnd):
                return (0, 0, 460, 260)

            def move(self, *_):
                raise AssertionError("置けないのに動かした")

            def make_no_activate(self, _hwnd):
                pass

        session = cw.ConfirmSession(timeout=5)
        window = cw.ConfirmWindow(session, win32=NoRoom(), press_delay_ms=0, poll_ms=50)
        window.show()
        self.addCleanup(window.deleteLater)
        thread, result = self.ask_in_thread(window)
        self.wait_until(lambda: session.should_stop() is not None)
        self.assertFalse(window.primary.isEnabled())
        self.finish(thread)
        self.assertFalse(result["answer"])
        self.assertIn("重ならない場所に置けません", session.should_stop())

    def test_key_watcher_is_removed_when_done_and_on_close(self) -> None:
        class Watch:
            def __init__(self):
                self.events = []

            def input_dialog_rect(self):
                return None

            def work_areas(self):
                return [(0, 0, 1920, 1160)]

            def window_rect(self, _hwnd):
                return (1452, 892, 1912, 1152)

            def move(self, *_):
                pass

            def make_no_activate(self, _hwnd):
                pass

            def watch_keys(self, on_human_key):
                self.events.append("on")
                self.on_key = on_human_key

            def stop_watching_keys(self):
                self.events.append("off")

        win32 = Watch()
        session = cw.ConfirmSession(timeout=5)
        window = cw.ConfirmWindow(session, win32=win32, press_delay_ms=0)
        window.show()
        self.addCleanup(window.deleteLater)
        window.start_watching_keys()
        win32.on_key()  # 人のキー（どのキーかは渡されない）
        self.assertIn("キーボードが押されました", session.should_stop())
        window.show_done("止まりました")
        self.assertEqual(["on", "off"], win32.events)
        window.close()
        self.assertEqual(["on", "off"], win32.events)  # 二重に外さない

    def test_run_with_confirm_window_reraises_and_removes_watcher(self) -> None:
        events: list = []

        class Watch:
            def input_dialog_rect(self):
                return None

            def work_areas(self):
                return [(0, 0, 1920, 1160)]

            def window_rect(self, _hwnd):
                return (1452, 892, 1912, 1152)

            def move(self, *_):
                pass

            def make_no_activate(self, _hwnd):
                pass

            def watch_keys(self, _cb):
                events.append("on")

            def stop_watching_keys(self):
                events.append("off")

        def work(window):
            # 終わりの窓を、人が「閉じる」を押したことにする
            from PySide6.QtCore import QMetaObject

            QMetaObject.invokeMethod(window, "close", Qt.QueuedConnection)
            raise RuntimeError("3 手目の前で止めました: テスト")

        with self.assertRaisesRegex(RuntimeError, "テスト"):
            cw.run_with_confirm_window(work, win32=Watch())
        self.assertEqual("on", events[0])
        self.assertEqual("off", events[-1])


if __name__ == "__main__":
    unittest.main()
