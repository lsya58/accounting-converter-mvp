from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import unittest
from types import SimpleNamespace

from accounting_converter.ui.view_models import TaxContextSaveStatus
from unittest.mock import patch

from accounting_converter.adapters.output.jdl import (
    JdlContextConfirmationState,
    JdlContextProvenance,
    JdlInputTaxCreditMethod,
    JdlSimplifiedBusinessCategory,
    JdlTaxationMethod,
)
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QDialog

    from accounting_converter.ui_qt.main_window import (
        JdlTaxContextConfirmationDialog,
    )

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False


class _Controller:
    def __init__(self, *, succeeds: bool, context=None) -> None:
        self.succeeds = succeeds
        self.calls = 0
        self.context = context
        self.selection = None

    def confirm_company_tax_context(
        self, company_setting_id: str, *, explicitly_confirmed: bool, **selection
    ):
        self.calls += 1
        self.selection = selection
        assert company_setting_id == "company-1"
        assert explicitly_confirmed
        return SimpleNamespace(
            user_message=(
                "JDL税設定を保存しました。税区分を確認してください。"
                if self.succeeds
                else "JDL税設定を保存できませんでした。科目対応を確認してください。"
            ),
            developer_error=None if self.succeeds else "SyntheticError",
            # Same contract as AccountingConverterController.confirm_company_tax_context.
            tax_context_save_status=(
                TaxContextSaveStatus.SAVED if self.succeeds else TaxContextSaveStatus.NOT_SAVED
            ),
        )

    def company_tax_context(self, company_setting_id: str):
        return self.context


def pick(combo, value) -> None:
    index = combo.findData(value)
    assert index >= 0, value
    combo.setCurrentIndex(index)


def fill_standard(dialog, *, mode=JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED,
                  credit=JdlInputTaxCreditMethod.INDIVIDUAL) -> None:
    """課税・税込・原則・個別 を人が1つずつ選んだ状態にする（最初は全部「選んでください」）."""
    pick(dialog.taxable_status, "TAXABLE")
    pick(dialog.accounting_method, mode.value)
    pick(dialog.taxation_method, JdlTaxationMethod.STANDARD.value)
    pick(dialog.credit_method, credit.value)


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class JdlTaxContextConfirmationDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_save_button_stays_on_screen_when_the_window_is_short(self) -> None:
        # 1366×768・150% の作業領域は高さ約 480: 中身はスクロールし、ボタン行は下に残る。
        from PySide6.QtCore import QPoint

        dialog = JdlTaxContextConfirmationDialog(_Controller(succeeds=True), "company-1")
        self.addCleanup(dialog.deleteLater)
        dialog.resize(900, 420)
        dialog.show()
        self.app.processEvents()
        self.assertLessEqual(dialog.height(), 420)
        corner = dialog.save_button.mapTo(dialog, QPoint(dialog.save_button.width(), dialog.save_button.height()))
        self.assertLessEqual(corner.y(), dialog.height())
        self.assertTrue(dialog._body_scroll.verticalScrollBar().isVisible())
        dialog.close()

    def test_checkbox_controls_save_and_success_accepts(self) -> None:
        controller = _Controller(succeeds=True)
        dialog = JdlTaxContextConfirmationDialog(controller, "company-1")

        self.assertFalse(dialog.save_button.isEnabled())
        dialog.save_button.click()
        self.assertEqual(controller.calls, 0)
        fill_standard(dialog)

        dialog.confirmed.setChecked(True)
        self.assertTrue(dialog.save_button.isEnabled())
        dialog.save_button.click()

        self.assertEqual(controller.calls, 1)
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)

    def test_simplified_first_category_is_submitted_explicitly(self) -> None:
        controller = _Controller(succeeds=True)
        dialog = JdlTaxContextConfirmationDialog(controller, "company-1")
        self.assertFalse(dialog.credit_method.isHidden())
        self.assertTrue(dialog.business_category.isHidden())
        fill_standard(dialog)
        pick(dialog.taxation_method, JdlTaxationMethod.SIMPLIFIED.value)
        self.assertTrue(dialog.credit_method.isHidden())
        self.assertFalse(dialog.credit_method.isEnabled())
        self.assertFalse(dialog.business_category.isHidden())
        self.assertTrue(dialog.business_category.isEnabled())
        self.assertFalse(dialog.confirmed.isChecked())
        self.assertFalse(dialog.confirmed.isEnabled())       # 事業区分がまだ「選んでください」
        pick(dialog.business_category, JdlSimplifiedBusinessCategory.FIRST.value)
        dialog.confirmed.setChecked(True)
        dialog.save_button.click()
        self.assertEqual(controller.calls, 1)
        self.assertIs(
            controller.selection["taxation_method"],
            JdlTaxationMethod.SIMPLIFIED,
        )
        self.assertIs(
            controller.selection["input_tax_credit_method"],
            JdlInputTaxCreditMethod.UNCONFIRMED,
        )
        self.assertIs(
            controller.selection["simplified_business_category"],
            JdlSimplifiedBusinessCategory.FIRST,
        )

    def test_standard_proportional_method_is_visible_and_submitted(self) -> None:
        controller = _Controller(succeeds=True)
        dialog = JdlTaxContextConfirmationDialog(controller, "company-1")
        proportional = dialog.credit_method.findData(
            JdlInputTaxCreditMethod.PROPORTIONAL.value
        )
        self.assertGreaterEqual(proportional, 0)
        fill_standard(dialog, mode=JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED,
                      credit=JdlInputTaxCreditMethod.PROPORTIONAL)
        dialog.confirmed.setChecked(True)
        dialog.save_button.click()

        self.assertIs(
            controller.selection["tax_processing_mode"],
            JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED,
        )
        self.assertIs(
            controller.selection["taxation_method"],
            JdlTaxationMethod.STANDARD,
        )
        self.assertIs(
            controller.selection["input_tax_credit_method"],
            JdlInputTaxCreditMethod.PROPORTIONAL,
        )

    def test_changing_credit_method_resets_confirmation(self) -> None:
        dialog = JdlTaxContextConfirmationDialog(
            _Controller(succeeds=True), "company-1"
        )
        fill_standard(dialog)
        dialog.confirmed.setChecked(True)
        pick(dialog.credit_method, JdlInputTaxCreditMethod.PROPORTIONAL.value)
        self.assertFalse(dialog.confirmed.isChecked())
        self.assertFalse(dialog.save_button.isEnabled())

    def test_confirmed_context_reopens_checked_and_change_resets_confirmation(self) -> None:
        context = SimpleNamespace(
            tax_processing_mode=JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED,
            effective_taxation_method=JdlTaxationMethod.SIMPLIFIED,
            effective_input_tax_credit_method=JdlInputTaxCreditMethod.UNCONFIRMED,
            simplified_business_category=JdlSimplifiedBusinessCategory.FIRST,
            confirmation_state=JdlContextConfirmationState.CONFIRMED,
            provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
        )
        dialog = JdlTaxContextConfirmationDialog(
            _Controller(succeeds=True, context=context), "company-1"
        )

        self.assertTrue(dialog.confirmed.isChecked())
        self.assertTrue(dialog.save_button.isEnabled())
        self.assertEqual(
            dialog.taxation_method.currentData(),
            JdlTaxationMethod.SIMPLIFIED.value,
        )
        self.assertEqual(
            dialog.business_category.currentData(),
            JdlSimplifiedBusinessCategory.FIRST.value,
        )

        pick(dialog.business_category, JdlSimplifiedBusinessCategory.SECOND.value)
        self.assertFalse(dialog.confirmed.isChecked())
        self.assertFalse(dialog.save_button.isEnabled())

    def test_unconfirmed_context_reopens_unchecked(self) -> None:
        context = SimpleNamespace(
            tax_processing_mode=JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED,
            effective_taxation_method=JdlTaxationMethod.SIMPLIFIED,
            effective_input_tax_credit_method=JdlInputTaxCreditMethod.UNCONFIRMED,
            simplified_business_category=JdlSimplifiedBusinessCategory.FIRST,
            confirmation_state=JdlContextConfirmationState.UNCONFIRMED,
            provenance=JdlContextProvenance.UNCONFIRMED,
        )
        dialog = JdlTaxContextConfirmationDialog(
            _Controller(succeeds=True, context=context), "company-1"
        )

        self.assertFalse(dialog.confirmed.isChecked())
        self.assertFalse(dialog.save_button.isEnabled())

    def test_switching_back_to_standard_removes_hidden_business_category(self) -> None:
        controller = _Controller(succeeds=True)
        dialog = JdlTaxContextConfirmationDialog(controller, "company-1")
        fill_standard(dialog)
        pick(dialog.taxation_method, JdlTaxationMethod.SIMPLIFIED.value)
        pick(dialog.business_category, JdlSimplifiedBusinessCategory.FOURTH.value)
        pick(dialog.taxation_method, JdlTaxationMethod.STANDARD.value)
        self.assertFalse(dialog.credit_method.isHidden())
        self.assertTrue(dialog.business_category.isHidden())
        dialog.confirmed.setChecked(True)
        dialog.save_button.click()
        self.assertIs(
            controller.selection["taxation_method"],
            JdlTaxationMethod.STANDARD,
        )
        self.assertIs(
            controller.selection["input_tax_credit_method"],
            JdlInputTaxCreditMethod.INDIVIDUAL,
        )
        self.assertIsNone(controller.selection["simplified_business_category"])

    def test_persistence_failure_stays_open_and_shows_error(self) -> None:
        controller = _Controller(succeeds=False)
        dialog = JdlTaxContextConfirmationDialog(controller, "company-1")
        fill_standard(dialog)
        dialog.confirmed.setChecked(True)

        with patch(
            "accounting_converter.ui_qt.main_window.QMessageBox.warning"
        ) as warning:
            dialog.save_button.click()

        self.assertEqual(controller.calls, 1)
        self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
        warning.assert_called_once_with(
            dialog,
            "JDL税設定を保存できませんでした",
            "JDL税設定を保存できませんでした。科目対応を確認してください。",
        )

    def test_every_choice_starts_unselected_and_blocks_saving(self) -> None:
        controller = _Controller(succeeds=True)
        dialog = JdlTaxContextConfirmationDialog(controller, "company-1")
        for combo in (dialog.taxable_status, dialog.accounting_method, dialog.taxation_method,
                      dialog.credit_method):
            self.assertEqual(combo.currentText(), "選んでください")
        self.assertFalse(dialog.confirmed.isEnabled())
        self.assertIn("消費税処理", dialog.missing_label.text())
        pick(dialog.taxable_status, "TAXABLE")
        pick(dialog.accounting_method, JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED.value)
        pick(dialog.taxation_method, JdlTaxationMethod.STANDARD.value)
        self.assertEqual(dialog.missing_choices(), ["仕入税額控除"])
        self.assertFalse(dialog.confirmed.isEnabled())
        dialog.show()
        QApplication.processEvents()
        before = (dialog.confirmed.mapTo(dialog, dialog.confirmed.rect().topLeft()), dialog.credit_method.geometry())
        pick(dialog.credit_method, JdlInputTaxCreditMethod.INDIVIDUAL.value)
        QApplication.processEvents()
        self.assertTrue(dialog.confirmed.isEnabled())
        # 選んだ設定を1文で見せる。最後の項目を選んでも、欄とチェックの場所は動かない（下見 12/18: 隣を押しやすかった）
        self.assertIn("選んだ設定: 課税・税込・原則課税・個別対応方式", dialog.missing_label.text())
        after = (dialog.confirmed.mapTo(dialog, dialog.confirmed.rect().topLeft()), dialog.credit_method.geometry())
        self.assertEqual(before, after)
        pick(dialog.taxation_method, JdlTaxationMethod.SIMPLIFIED.value)      # 簡易: 同じ行が「主たる事業区分」になる
        QApplication.processEvents()
        self.assertEqual(dialog.business_category.geometry().top(), before[1].top())
        pick(dialog.taxation_method, JdlTaxationMethod.STANDARD.value)
        pick(dialog.credit_method, JdlInputTaxCreditMethod.INDIVIDUAL.value)
        dialog.close()
        pick(dialog.taxable_status, "EXEMPT")                   # 免税なら他の項目は聞かない
        self.assertEqual(dialog.missing_choices(), [])


if __name__ == "__main__":
    unittest.main()
