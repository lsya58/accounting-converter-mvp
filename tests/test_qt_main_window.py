"""メイン画面の骨格 (Phase 3A): left navigation, pages, home, and the entries into the existing screens.

Skipped without PySide6 (run on Windows). Every navigation item and entry button is pressed with a real mouse click
(QTest), never by calling the slot. Modal dialogs are replaced by recorders so a test never waits on a screen.
Set ACCOUNTING_CONVERTER_SCREENSHOT_DIR to save a PNG of every page (QT_SCALE_FACTOR gives 125/150/200%).
"""
from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QShortcut
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QScrollArea

    from accounting_converter.ui import home_view as hv
    from accounting_converter.ui.view_models import FileRecognition, RecognizedFormat
    from accounting_converter.ui_qt import components as ui_components
    from accounting_converter.ui_qt import main_window as mw

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False

COMPANY = "company-yayoi"


def listing(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class MainWindowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from accounting_converter.ui_qt.theme import APP_STYLE_SHEET

        cls.app = QApplication.instance() or QApplication([])
        cls._previous_sheet = cls.app.styleSheet()
        cls.app.setStyleSheet(APP_STYLE_SHEET)

    @classmethod
    def tearDownClass(cls):
        cls.app.setStyleSheet(cls._previous_sheet)

    # ---------------------------------------------------------------- helpers
    def _window(self, directory, write=False, select=True):
        from tests.test_unmigrated_view import Env

        env = Env(directory, write=write)
        window = mw.AccountingConverterMainWindow(env.controller)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.home_task.shutdown)
        window.resize(1024, 700)
        window.show()
        QApplication.processEvents()
        if select:
            index = window.company_combo.findData(COMPANY)
            self.assertGreaterEqual(index, 0)
            window.company_combo.setCurrentIndex(index)           # the user's own selection path
            window._select_input(env.run.source)                  # the path the drop zone and file picker share
            self._idle(window)
        return env, window

    def _idle(self, window, timeout_ms=120000):
        from tests.test_qt_components import wait_until

        self.assertTrue(wait_until(lambda: not window.home_task.busy, timeout_ms))
        QApplication.processEvents()

    def _click(self, widget):
        self.assertTrue(widget.isVisible(), widget.accessibleName() or widget.text())
        self.assertTrue(widget.isEnabled(), widget.accessibleName() or widget.text())
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
        QApplication.processEvents()

    def _value(self, window, label):
        return window.home_page.metric_cards[label].value.text()

    # ---------------------------------------------------------------- navigation
    def test_every_navigation_item_is_clicked_and_keeps_the_company_and_source(self):
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory)
            state = window.controller.state
            selected = (state.selected_company_setting_id, state.selected_file, state.file_recognition)
            self.assertEqual(selected[0], COMPANY)
            before = listing(Path(directory))
            for key, label in hv.NAV_ITEMS:
                with self.subTest(page=label):
                    self._click(window.nav.buttons[key])
                    self.assertEqual(window.current_page(), key)
                    self.assertIs(window.stack.currentWidget(), window.pages[key])
                    self.assertTrue(window.nav.buttons[key].isChecked())
                    self.assertEqual(sum(b.isChecked() for b in window.nav.buttons.values()), 1)
                    state = window.controller.state
                    self.assertEqual((state.selected_company_setting_id, state.selected_file, state.file_recognition),
                                     selected)
                    self.assertEqual(window.company_combo.currentData(), COMPANY)
                    self.assertIn(env.run.source.name, window.context_file_label.text())
            self._click(window.nav.buttons[hv.NAV_HOME])
            self._idle(window)
            self.assertEqual(listing(Path(directory)), before)          # switching pages wrote nothing

    def test_keyboard_shortcuts_and_arrow_keys_move_between_pages(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory, select=False)
            shortcuts = {s.key().toString(): s for s in window.findChildren(QShortcut)}
            for number, (key, _label) in enumerate(hv.NAV_ITEMS, start=1):
                self.assertIn(f"Ctrl+{number}", shortcuts)
                shortcuts[f"Ctrl+{number}"].activated.emit()
                self.assertEqual(window.current_page(), key)
            self.assertIn("Ctrl+O", shortcuts)
            self.assertIn("F5", shortcuts)
            window.show_page(hv.NAV_HOME)
            window.nav.buttons[hv.NAV_HOME].setFocus()
            QTest.keyClick(window.nav.buttons[hv.NAV_HOME], Qt.Key.Key_Down)
            self.assertEqual(window.current_page(), hv.NAV_SETTINGS)
            QTest.keyClick(window.nav.buttons[hv.NAV_SETTINGS], Qt.Key.Key_Up)
            self.assertEqual(window.current_page(), hv.NAV_HOME)
            if window.nav.buttons[hv.NAV_HOME].hasFocus():          # focus follows a page switched by shortcut
                window.show_page(hv.NAV_OUTPUT)
                self.assertTrue(window.nav.buttons[hv.NAV_OUTPUT].hasFocus())
            for key, label in hv.NAV_ITEMS:
                button = window.nav.buttons[key]
                # exclusive group (like radio buttons): Tab reaches the current item, Up/Down move (tested above)
                self.assertTrue(button.focusPolicy() & Qt.FocusPolicy.ClickFocus)
                self.assertTrue(button.accessibleName().startswith(label))
                self.assertIn("Ctrl+", button.toolTip())
            self.assertTrue(window.company_combo.accessibleName())

    # ---------------------------------------------------------------- home
    def test_home_shows_the_production_counts_and_never_a_completed_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory)
            d2 = env.overview()
            self.assertEqual(self._value(window, "元仕訳"), f"{d2['total']:,}")
            self.assertEqual(self._value(window, "変換可能"), f"{d2['ready']:,}")
            self.assertEqual(self._value(window, "止まっている"), f"{d2['blocked']:,}")
            self.assertEqual(self._value(window, "承認済み"), "0")
            self.assertEqual(self._value(window, "移行全体"), "未完了")
            self.assertIn("＝", window.home_page.counts_label.text())
            self.assertTrue(window.home_page.action_buttons)
            self.assertFalse(list(Path(directory).rglob("*migration_tracker*")))   # never created by viewing
            # a next-action button only switches the page
            target = window.home_page.presentation.next_actions[0].target
            self._click(window.home_page.action_buttons[0])
            self.assertEqual(window.current_page(), target)

    def test_new_client_button_opens_company_add_and_cancel_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            env, window = self._window(Path(tmp), select=False)
            before = list(window.controller.state.companies)
            opened = []
            with mock.patch.object(mw.CompanyAddDialog, "exec",
                                   lambda dialog: (opened.append(type(dialog).__name__), QDialog.DialogCode.Rejected)[-1]), \
                    mock.patch.object(mw.AccountingConverterMainWindow, "_choose_input") as choose:
                window.show_page("new_client")
                QApplication.processEvents()
            self.assertEqual(opened, ["CompanyAddDialog"])         # 9つのボタンの会社設定を通らない
            self.assertEqual(list(window.controller.state.companies), before)
            choose.assert_not_called()                              # やめたら、ファイル選びにも進まない

    def test_company_add_dialog_registers_freee_and_yayoi_next_with_context_only(self):
        """freee・弥生会計 Next の顧問先は、JDL の科目一覧だけで登録でき、一覧に入力元の名前が出る（2026-12-11）."""
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory, select=False)
            controller = window.controller
            context = controller.company_store.context_path(controller.company_store.get(COMPANY))
            for label in ("freee", "弥生会計 Next"):
                with self.subTest(label=label):
                    dialog = mw.CompanyAddDialog(controller, window)
                    self.addCleanup(dialog.deleteLater)
                    items = [dialog.source_combo.itemText(i) for i in range(dialog.source_combo.count())]
                    self.assertIn(label, items)
                    dialog.name_edit.setText(f"架空商事 {label}")
                    dialog._next()
                    dialog.source_combo.setCurrentText(label)
                    self.assertFalse(dialog.yayoi_sample_button.isVisibleTo(dialog))
                    dialog._next()
                    self.assertTrue(dialog.profile_combo.isHidden())
                    dialog.context_path = context
                    dialog._next()
                    self.assertIn("質問に答えて確かめます", dialog.confirmation_label.text())
                    dialog._next()
                    self.assertEqual(dialog.error_label.text(), "")
                    company_id = controller.state.selected_company_setting_id
                    option = next(c for c in controller.state.companies if c.company_setting_id == company_id)
                    self.assertEqual((option.display_name, option.source_label), (f"架空商事 {label}", label))
                    profile = controller.profile_store.get(controller.company_store.get(company_id).conversion_profile_id)
                    self.assertEqual((profile.account_mappings, profile.tax_mappings), ({}, {}))

    def test_home_sample_button_opens_the_conversion_with_the_sample(self):
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory, select=False)   # the samples are for before a file is chosen
            opened = []
            window.open_sample_conversion = lambda: opened.append(True)
            window.home_page.sample_requested.disconnect()
            window.home_page.sample_requested.connect(window.open_sample_conversion)
            self.assertTrue(window.home_page.sample_button.isVisible())
            self._click(window.home_page.sample_button)
            self.assertEqual([True], opened)
            self.assertIn("サンプル", window.home_page.first_run_card.body.text())

    def test_home_mf_jdl_sample_is_the_first_button(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory, select=False)
            opened = []
            window.open_sample_mf_jdl = lambda: opened.append(True)
            window.home_page.sample_mf_jdl_requested.disconnect()
            window.home_page.sample_mf_jdl_requested.connect(window.open_sample_mf_jdl)
            first, second = window.home_page.sample_mf_jdl_button, window.home_page.sample_button
            self.assertTrue(first.isVisible())
            self.assertLess(first.x(), second.x())
            self.assertIn("MF→JDL", first.text())
            self._click(first)
            self.assertEqual([True], opened)

    def test_first_run_guide_shows_once_and_leads_to_the_sample(self):
        from accounting_converter.ui_qt import first_run_guide as frg
        from accounting_converter.ui_qt.review_layout import app_settings

        app_settings().remove(frg.SHOWN_KEY)
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory, select=False)
            opened = []
            window.open_sample_mf_jdl = lambda: opened.append(True)
            self.assertTrue(window.maybe_show_first_run_guide())
            guide = window.first_run_guide
            self.assertTrue(guide.isVisible())
            self.assertIn("JDL にない科目", frg.TEXT)
            self.assertIn("ホームの「はじめての方へ」から、いつでも", frg.TEXT)
            self._click(guide.start_button)
            self.assertEqual([True], opened)
            self.assertFalse(window.maybe_show_first_run_guide())   # 2回目は出さない

    def test_home_with_a_ready_only_run_still_says_incomplete(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory, write=True)
            self.assertEqual(self._value(window, "移行全体"), "未完了")
            self.assertIn("管理表は未作成", window.home_page.metric_cards["移行全体"].hint.text())
            self.assertFalse(list(Path(directory).rglob("*migration_tracker*")))

    def test_home_without_a_source_and_a_stale_result_is_dropped(self):
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory, select=False)
            self.assertEqual(self._value(window, "元仕訳"), "—")
            self.assertEqual(window.home_page.presentation.next_actions[-1].target, hv.NAV_IMPORT)
            index = window.company_combo.findData(COMPANY)
            window.company_combo.setCurrentIndex(index)
            window._select_input(env.run.source)
            self.assertTrue(window.home_task.busy)                  # background, the window stays responsive
            key = window.home_request_key()
            window._on_home_finished(("home", "another-company", key[2], key[3]), {"total": 1})   # foreign result
            self.assertNotEqual(window.home_page.presentation.metrics[0].value, "1")
            self._idle(window)
            self.assertEqual(self._value(window, "元仕訳"), f"{env.overview()['total']:,}")

    def test_result_card_shows_the_journals_not_typed_by_hand(self):
        from accounting_converter.ui.view_models import ConversionResultPresentation

        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            result = ConversionResultPresentation(True, 3, 3, "100", "100", 0, True, Path("out.csv"),
                                                  work_saved="手で入力せずに済んだ仕訳: 3件（約2分の目安）")
            window._render(replace(window.controller.state, result_presentation=result))
            window.show_page(hv.NAV_OUTPUT)
            QApplication.processEvents()
            self.assertTrue(window.work_saved_label.isVisible())
            self.assertIn("手で入力せずに済んだ仕訳: 3件", window.work_saved_label.text())
            window._render(replace(window.controller.state, result_presentation=replace(result, work_saved="")))
            self.assertFalse(window.work_saved_label.isVisible())
            self.assertEqual(window.convert_button.text(), "③ JDLに取り込むファイルを作る")

    def test_client_list_row_selects_the_client_then_picks_this_months_file(self):
        """今月の取込の顧問先の一覧: 行の「今月分を取り込む」でその顧問先を選び、今までの毎月の取込へ（R1 2026-12-11）."""
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory, select=False)
            page = window.home_page
            self.assertIn(COMPANY, page.client_buttons)
            self.assertEqual(page.clients_table.item(0, 0).text(), mw.report_company_name(window.controller, COMPANY))
            with mock.patch.object(window, "start_monthly_import") as monthly:
                self._click(page.client_buttons[COMPANY])
            monthly.assert_called_once_with()
            self.assertEqual(window.controller.state.selected_company_setting_id, COMPANY)

    def test_monthly_import_picks_the_file_sets_a_new_output_and_opens_the_next_page(self):
        """毎月の取込: 顧問先を選んだまま、今月のファイルを選ぶだけ。保存先は上書きしない名前で自動で決める."""
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory)
            self.assertTrue(window.home_page.monthly_button.isVisible())
            self.assertIn(mw.report_company_name(window.controller, COMPANY), window.home_page.monthly_button.text())
            source = env.run.source
            with mock.patch.object(mw.QFileDialog, "getOpenFileName", return_value=(str(source), "")) as picker:
                self._click(window.home_page.monthly_button)
            picker.assert_called_once()
            self.assertIn(mw.report_company_name(window.controller, COMPANY), picker.call_args.args[1])  # 取り違え防止
            state = window.controller.state
            self.assertEqual(state.selected_company_setting_id, COMPANY)
            self.assertEqual(state.selected_file, source)
            output = state.selected_output_file
            self.assertIsNotNone(output)
            self.assertEqual(output.parent, source.parent)
            self.assertIn("_JDL取込用_", output.name)
            self.assertFalse(output.exists())                               # nothing is written by choosing
            self.assertIn(window.current_page(), (hv.NAV_REVIEW, hv.NAV_OUTPUT))
            # 2回目: 同じ名前が既にあれば別の名前にする（上書きしない）
            output.write_text("x", encoding="utf-8")
            window.start_monthly_import(source)
            self.assertNotEqual(window.controller.state.selected_output_file, output)

    def test_monthly_import_asks_for_a_company_first(self):
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory, select=False)
            window.company_combo.setCurrentIndex(window.company_combo.findData(None))
            QApplication.processEvents()
            if window.controller.state.selected_company_setting_id:
                self.skipTest("この環境では会社が自動で選ばれる")
            with mock.patch.object(mw.QMessageBox, "information") as told, \
                    mock.patch.object(mw.QFileDialog, "getOpenFileName") as picker:
                window.start_monthly_import()
            told.assert_not_called()                                    # 別窓にしない（画面の中の知らせ）
            picker.assert_not_called()
            self.assertEqual(window.current_page(), hv.NAV_HOME)
            self.assertEqual(window.home_page.notice.level, "warning")
            self.assertIn("顧問先が選ばれていません", window.home_page.notice.text())
            self.assertIn("どうすれば", window.home_page.notice.text())

    def test_check_sheet_is_made_next_to_the_saved_jdl_file(self):
        import shutil

        from accounting_converter.ui.view_models import ConversionResultPresentation

        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            output = Path(directory) / "out.csv"
            shutil.copyfile(Path("tests/evidence/freee_to_jdl_t2/freee_to_jdl_import_0002.csv"), output)
            result = ConversionResultPresentation(True, 3, 3, "2749", "2749", 0, True, output)
            window._render(replace(window.controller.state, result_presentation=result))
            window.show_page(hv.NAV_OUTPUT)
            QApplication.processEvents()
            with mock.patch.object(mw.QDesktopServices, "openUrl") as opened:
                self._click(window.check_sheet_button)
            made = Path(directory) / "JDLと見比べる確認表_out.html"
            self.assertTrue(made.exists())
            opened.assert_called_once()
            self.assertIn("→ JDL", made.read_text(encoding="utf-8"))
            window._render(replace(window.controller.state, result_presentation=None))
            self.assertFalse(window.check_sheet_button.isVisible())

    # ---------------------------------------------------------------- the existing screens stay reachable
    def test_each_existing_screen_opens_from_its_page(self):
        from accounting_converter.ui_qt import migration_status_dialog, ready_only_dialog

        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            opened = []

            def recorder(name):
                def exec_(dialog):
                    opened.append(name)
                    return QDialog.DialogCode.Rejected
                return exec_

            entries = (
                (hv.NAV_REVIEW, window.migration_status_button, migration_status_dialog.MigrationStatusDialog, "D0D2"),
                (hv.NAV_OUTPUT, window.ready_only_button, ready_only_dialog.ReadyOnlyConversionDialog, "READY-only"),
                (hv.NAV_SETTINGS, window.settings_button, mw.SettingsDialog, "設定"),
            )
            for page, button, dialog_class, name in entries:
                with self.subTest(name), mock.patch.object(dialog_class, "exec", recorder(name)):
                    window.show_page(page)
                    QApplication.processEvents()
                    self._click(button)
                    self.assertEqual(opened[-1], name)
                    self.assertEqual(window.controller.state.selected_company_setting_id, COMPANY)
            # 対応の確認: the existing confirmation flow (dialogs replaced; the handler must not fail silently)
            window.show_page(hv.NAV_REVIEW)
            QApplication.processEvents()
            with mock.patch.object(mw.CompanyMappingUpdateDialog, "exec", recorder("対応の確認")), \
                    mock.patch.object(mw.TaxMappingConfirmationDialog, "exec", recorder("税区分")), \
                    mock.patch.object(mw.JdlTaxContextConfirmationDialog, "exec", recorder("税設定")), \
                    mock.patch.object(mw.QMessageBox, "information"), mock.patch.object(mw.QMessageBox, "warning") as warn:
                self._click(window.settings_action)
                self.assertFalse(warn.called)
            for button in (window.copy_guidance_button, window.copy_diagnostics_button, window.convert_button,
                           window.drop_zone.choose_button):
                self.assertTrue(button.text())                        # the old entries still exist
            self.assertEqual(window.controller.state.selected_company_setting_id, COMPANY)

    # ---------------------------------------------------------------- 変換診断: the reasons on the page itself
    def _reasons(self, window, timeout_ms=180000):
        from tests.test_qt_components import wait_until

        self._click(window.nav.buttons[hv.NAV_DIAGNOSIS])
        self.assertTrue(wait_until(lambda: not window.reasons_task.busy, timeout_ms))
        QApplication.processEvents()

    def test_the_reasons_are_shown_on_the_diagnosis_page_with_the_dialog_numbers(self):
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory)
            before = listing(Path(directory))
            self._reasons(window)
            panel = window.reasons_panel
            self.assertTrue(window.reasons_card.isVisible())
            report, _comparison = env.controller.company_resolution_report(COMPANY, env.run.source)
            self.assertEqual(panel.item_list.count(), len(report.items))
            self.assertIn(f"変換できる {report.ready:,} / {report.total:,}件", panel.summary.text())
            self.assertIn(f"止まっている {report.blocked:,}件", panel.summary.text())
            self.assertEqual(window.reasons_message.level, "success")
            if report.items:
                panel.item_list.setCurrentRow(len(report.items) - 1)
                self.assertIn(panel.report.items[-1].todo[:10], panel.detail_text.text())
            self.assertEqual(listing(Path(directory)), before)           # viewing wrote nothing
            # re-diagnose by a real click; same numbers
            self._click(window.reasons_refresh_button)
            self.assertTrue(window.reasons_task.busy or window._reasons_key is not None)
            self._reasons(window)
            self.assertEqual(panel.item_list.count(), len(report.items))
            # switching pages and back does not recompute (same request key)
            self._click(window.nav.buttons[hv.NAV_HOME])
            self._click(window.nav.buttons[hv.NAV_DIAGNOSIS])
            self.assertFalse(window.reasons_task.busy)

    def test_the_reason_buttons_open_the_existing_screens(self):
        from accounting_converter.application import resolution_report as rr
        from accounting_converter.ui_qt import voucher_limit_comparison

        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            self._reasons(window)
            panel = window.reasons_panel
            opened = []
            usable = [i for i, item in enumerate(panel.report.items) if window._reason_can_do(item)]
            for index in usable:
                item = panel.report.items[index]
                panel.item_list.setCurrentRow(index)
                QApplication.processEvents()
                target = (mw.VoucherSplitApprovalDialog if item.action == rr.ACT_SPLIT
                          else mw.CompanyMappingUpdateDialog)
                with mock.patch.object(target, "exec", lambda dialog, n=item.key: opened.append(n) or 0), \
                        mock.patch.object(window, "_confirm_current_csv",
                                          lambda *a, n=item.key, **k: opened.append(n)):
                    self._click(panel.action_button)
                self.assertEqual(opened[-1], item.key)
            if panel.compare_button.isVisible():
                with mock.patch.object(voucher_limit_comparison.VoucherLimitComparisonDialog, "exec",
                                       lambda dialog: opened.append("compare") or 0):
                    self._click(panel.compare_button)
                self.assertEqual(opened[-1], "compare")
            self._click(window.reasons_to_review)
            self.assertEqual(window.current_page(), hv.NAV_REVIEW)
            window.show_page(hv.NAV_DIAGNOSIS)
            self._click(window.reasons_to_output)
            self.assertEqual(window.current_page(), hv.NAV_OUTPUT)

    def test_a_reasons_result_for_another_selection_is_never_shown(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            window.show_page(hv.NAV_DIAGNOSIS)
            self.assertTrue(window.reasons_task.busy)
            key = window._current_reasons_key()
            window._on_reasons_finished(("reasons", "another-company", key[2], key[3]), (None, None, "", ""))
            self.assertIsNone(window.reasons_panel.report)
            self._reasons(window)
            self.assertIsNotNone(window.reasons_panel.report)

    # ---------------------------------------------------------------- counts, scrolling, outputs
    def test_the_review_navigation_never_adds_settings_and_journals(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            presentation = window.home_page.presentation
            button = window.nav.buttons[hv.NAV_REVIEW]
            label, description = hv.review_nav_text(presentation.review_settings, presentation.review_journals)
            # the window may start narrow (compact rail: symbol + short name); the full words are always read aloud
            self.assertEqual(button.accessibleName(), label.replace("\n", " "))
            window.nav.set_compact(False, user=True)
            self.assertEqual(button.text(), label)
            self.assertIn("合計していません", button.toolTip())
            total = (presentation.review_settings or 0) + (presentation.review_journals or 0)
            if presentation.review_settings and presentation.review_journals:
                self.assertNotIn(f"{total:,}", button.text())
            self.assertEqual(window.review_counts_label.text(), description)
            self.assertLessEqual(button.width(), 220)
            self.assertGreaterEqual(button.width(), button.minimumSizeHint().width())

    def test_pages_open_at_their_title_and_a_re_render_keeps_the_reader_position(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            window.resize(1024, 700)
            QApplication.processEvents()
            for key, _label in hv.NAV_ITEMS:
                scroll = window.page_scroll(key)
                window.show_page(key)
                QApplication.processEvents()
                bar = scroll.verticalScrollBar()
                if bar.maximum() > 0:
                    bar.setValue(bar.maximum())
                    window.show_page(hv.NAV_IMPORT if key != hv.NAV_IMPORT else hv.NAV_HOME)
                    window.show_page(key)
                    QApplication.processEvents()
                    self.assertEqual(bar.value(), 0, key)
                title = scroll.widget().findChild(mw.QLabel, "pageTitle")
                self.assertIsNotNone(title, key)
                top = title.mapTo(scroll.viewport(), QPoint(0, 0)).y()
                self.assertGreaterEqual(top, 0, key)                       # the title is inside the visible area,
                self.assertLess(top + title.height(), scroll.viewport().height(), key)   # not under the header
            window.show_page(hv.NAV_HOME)
            QApplication.processEvents()
            bar = window.page_scroll(hv.NAV_HOME).verticalScrollBar()
            if bar.maximum() > 0:
                bar.setValue(bar.maximum() // 2)
                kept = bar.value()
                window._render_home()                                  # e.g. a background result arrives
                QApplication.processEvents()
                self.assertEqual(bar.value(), kept)

    def test_home_action_buttons_are_unique_and_prioritized(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            texts = [b.text() for b in window.home_page.action_buttons]
            self.assertEqual(len(texts), len(set(texts)))
            priorities = [a.priority for a in window.home_page.presentation.next_actions]
            self.assertEqual(priorities, sorted(priorities))
            primaries = [b for b in window.home_page.action_buttons if b.objectName() == "primaryButton"]
            self.assertEqual(len(primaries), 1)

    def test_the_output_page_lists_runs_by_content(self):
        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory, write=True)
            window.show_page(hv.NAV_OUTPUT)
            QApplication.processEvents()
            self.assertTrue(window.runs_card.isVisible())
            self.assertEqual(len(window.run_cards), 1)
            card = window.run_cards[0].accessibleName() + "\n" + window.run_cards[0].accessibleDescription()
            self.assertTrue(card.startswith(env.run.output.name))
            self.assertIn("一致（検証PASS）", card)
            self.assertIn("実機での確認: 実機での確認記録なし", card)
            self.assertIn("管理表: 未作成", card)
            self.assertIn(hv.run_rows(window._home_result[1])[0][4].rstrip("…"), card)   # the full SHA-256
            self.assertIn("中身で見分け", window.runs_message.text())   # identified by content (SHA-256 is in 詳しく)
            QTest.qWait(200)
            for label in window.run_cards[0].findChildren(ui_components.WrappingLabel):   # no shown line is clipped
                self.assertGreaterEqual(label.height(), label.heightForWidth(label.width()), label.text())

    def test_the_d2_list_still_works_when_opened_from_the_review_page(self):
        from accounting_converter.ui_qt import migration_status_dialog
        from tests.test_qt_components import wait_until

        with tempfile.TemporaryDirectory() as directory:
            env, window = self._window(directory)
            seen = {}

            def exec_(dialog):
                dialog.tabs.setCurrentIndex(1)
                self.assertTrue(wait_until(lambda: not dialog.task.busy, 120000))
                seen["rows"] = dialog.tracker_table.rowCount()
                seen["blocked"] = dialog.metric_blocked.value.text()
                dialog.task.shutdown()
                return QDialog.DialogCode.Rejected

            window.show_page(hv.NAV_REVIEW)
            with mock.patch.object(migration_status_dialog.MigrationStatusDialog, "exec", exec_):
                self._click(window.migration_status_button)
            self.assertEqual(seen["rows"], env.overview()["blocked"])
            self.assertEqual(seen["blocked"], f"{env.overview()['blocked']:,}")

    def test_yayoi_only_functions_are_not_offered_for_other_formats(self):
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            for fmt in (RecognizedFormat.MONEYFORWARD, RecognizedFormat.JDL):
                with self.subTest(fmt):
                    state = replace(window.controller.state,
                                    file_recognition=FileRecognition(fmt, "テスト", 10, None, None))
                    window.controller.state = state
                    window._render(state)
                    window.show_page(hv.NAV_OUTPUT)
                    QApplication.processEvents()
                    self.assertFalse(window.ready_only_button.isVisible())
                    # MF has its own 「止まった仕訳を外して、残りだけで作る…」 (shown only when the whole month stops)
                    self.assertEqual(window.ready_only_scope_label.isVisible(), fmt is RecognizedFormat.JDL)
                    self.assertEqual(window.mf_ready_only_button.isVisible(), fmt is RecognizedFormat.MONEYFORWARD)
                    window.show_page(hv.NAV_REVIEW)
                    QApplication.processEvents()
                    self.assertFalse(window.migration_status_button.isEnabled())
                    self.assertIn("弥生のデータでだけ", window.decision_status_label.text())
                    window.show_page(hv.NAV_DIAGNOSIS)
                    QApplication.processEvents()
                    self.assertFalse(window.reasons_card.isVisible())          # no Yayoi reasons for MF / ACT
                    self.assertFalse(window.reasons_task.busy)
                    self.assertTrue(window.readiness_scope_label.isVisible())
                    self.assertEqual(window.home_page.metric_cards["税理士の判断"].value.text(), "対象外")
                    self.assertEqual(window.home_page.metric_cards["移行全体"].value.text(), "対象外")
                    self.assertFalse(window.home_task.busy)            # no Yayoi diagnosis for another format
            window.show_page(hv.NAV_REVIEW)
            self.assertEqual(window.settings_action.text(), "① JDL移行内容を確かめる")

    # ---------------------------------------------------------------- layout: 1024 x 700 (and QT_SCALE_FACTOR)
    def test_every_page_fits_1024_by_700_without_sideways_scrolling(self):
        shots = os.environ.get("ACCOUNTING_CONVERTER_SCREENSHOT_DIR")
        with tempfile.TemporaryDirectory() as directory:
            _env, window = self._window(directory)
            self.assertEqual((window.minimumWidth(), window.minimumHeight()), (1024, 700))
            window.resize(1024, 700)
            for key, label in hv.NAV_ITEMS:
                with self.subTest(page=label):
                    window.show_page(key)
                    QApplication.processEvents()
                    page = window.pages[key]
                    scroll = page if isinstance(page, QScrollArea) else page.findChild(QScrollArea)
                    self.assertIsNotNone(scroll)
                    self.assertFalse(scroll.horizontalScrollBar().isVisible())
                    self.assertLessEqual(scroll.widget().width(), scroll.viewport().width())
                    for button in scroll.widget().findChildren(mw.QPushButton):
                        if not button.isVisible():
                            continue
                        corner = button.mapTo(window, QPoint(button.width(), button.height()))
                        self.assertLessEqual(corner.x(), window.width(), button.text())
                        self.assertGreaterEqual(button.width(), button.minimumSizeHint().width(), button.text())
                    if shots:
                        scale = os.environ.get("QT_SCALE_FACTOR", "1")
                        Path(shots).mkdir(parents=True, exist_ok=True)
                        window.grab().save(str(Path(shots) / f"{key}_x{scale}.png"))
            self.assertLessEqual(window.nav.width(), 220)


if __name__ == "__main__":
    unittest.main()
