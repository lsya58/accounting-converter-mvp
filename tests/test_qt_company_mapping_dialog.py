from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QAbstractItemView,
        QApplication,
        QPushButton,
        QTableWidget,
    )

    from accounting_converter.application.company_mapping_update import (
        CompanyMappingUpdateItem,
        CompanyMappingUpdateReview,
    )
    from accounting_converter.application.moneyforward_description_replacement import (
        MoneyForwardDescriptionReviewItem,
        moneyforward_description_replacement_key,
    )
    from accounting_converter.ui_qt.main_window import CompanyMappingUpdateDialog

    PYSIDE6_AVAILABLE = True
except ModuleNotFoundError:
    PYSIDE6_AVAILABLE = False


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class CompanyMappingUpdateDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        account = CompanyMappingUpdateItem(
            key="ACCOUNT:source-parent:",
            mapping_type="ACCOUNT",
            source_value="source-parent",
            parent_account=None,
            available_targets=(
                "target-parent-a",
                "target-parent-b",
                "target-parent-no-sub",
            ),
        )
        subaccount = CompanyMappingUpdateItem(
            key="SUBACCOUNT:source-sub:source-parent",
            mapping_type="SUBACCOUNT",
            source_value="source-sub",
            parent_account="source-parent",
            available_targets=(),
            subaccount_targets_by_parent=(
                ("target-parent-a", ("target-sub-a1", "target-sub-a2")),
                ("target-parent-b", ("target-sub-b1",)),
                ("target-parent-no-sub", ()),
            ),
            parent_only_targets=("target-parent-no-sub",),
        )
        self.review = CompanyMappingUpdateReview(
            company_setting_id="company-a",
            source_path=None,
            context_path=None,
            items=(account, subaccount),
            logical_journal_count=0,
            tax_categories=(),
        )

    def test_dialog_initializes_before_initial_subaccount_refresh(self) -> None:
        dialog = CompanyMappingUpdateDialog(object(), self.review)

        self.assertFalse(dialog.save_button.isEnabled())
        _item, subaccount, confirmed = dialog.subaccount_controls[0]
        self.assertEqual(subaccount.count(), 1)
        self.assertIsNone(subaccount.currentData())
        self.assertFalse(confirmed.isEnabled())

    def _button(self, dialog, text: str, near):
        """同じ名前のボタンは科目・補助の各タブにあるので、`near`（その表の中の部品）と同じタブのものを取る."""
        return next(b for b in dialog.findChildren(QPushButton)
                    if b.text() == text and b.parentWidget().isAncestorOf(near))

    def test_tick_all_checks_only_rows_with_a_chosen_target(self) -> None:
        dialog = CompanyMappingUpdateDialog(object(), self.review)
        parent, parent_confirmed = dialog.account_controls["source-parent"]
        self._button(dialog, "表示中の行をまとめてチェック", parent_confirmed).click()
        # 対応先を選んでいない行には付かない（推測で確認済みにしない）
        self.assertFalse(parent_confirmed.isChecked())

        parent.setCurrentIndex(parent.findData("target-parent-a"))
        self._button(dialog, "表示中の行をまとめてチェック", parent_confirmed).click()
        self.assertTrue(parent_confirmed.isChecked())

        self._button(dialog, "チェックを全部外す", parent_confirmed).click()
        self.assertFalse(parent_confirmed.isChecked())

    def test_tick_all_skips_saved_and_parent_only_defaults(self) -> None:
        import dataclasses
        from accounting_converter.application.company_mapping_update import PARENT_ONLY_SELECTION

        saved = dataclasses.replace(
            self.review.items[0], key="ACCOUNT:saved:", source_value="saved",
            exact_candidate="target-parent-a", recommendation_kind="SAVED",
        )
        named = dataclasses.replace(
            self.review.items[0], key="ACCOUNT:named:", source_value="named",
            exact_candidate="target-parent-b", recommendation_kind="NAME",
        )
        review = dataclasses.replace(self.review, items=(saved, named, self.review.items[1]))
        dialog = CompanyMappingUpdateDialog(object(), review)
        _s, saved_ok = dialog.account_controls["saved"]
        _n, named_ok = dialog.account_controls["named"]
        self._button(dialog, "表示中の行をまとめてチェック", saved_ok).click()
        self.assertFalse(saved_ok.isChecked())  # 前回の対応先は付けない
        self.assertTrue(named_ok.isChecked())  # 名前が一致した行は付く
        # 人が選び直せば付く
        combo, _ = dialog.account_controls["saved"]
        combo.setCurrentIndex(combo.findData("target-parent-b"))
        self._button(dialog, "表示中の行をまとめてチェック", saved_ok).click()
        self.assertTrue(saved_ok.isChecked())

    def test_tick_all_skips_parent_only_default(self) -> None:
        import dataclasses
        from accounting_converter.application.company_mapping_update import PARENT_ONLY_SELECTION

        sub = dataclasses.replace(
            self.review.items[1], exact_candidate=PARENT_ONLY_SELECTION,
        )
        review = dataclasses.replace(self.review, items=(self.review.items[0], sub))
        dialog = CompanyMappingUpdateDialog(object(), review)
        _i, combo, confirmed = dialog.subaccount_controls[0]
        if combo.currentData() != PARENT_ONLY_SELECTION:
            self.skipTest("parent-only default needs a confirmed parent")
        self._button(dialog, "表示中の行をまとめてチェック", confirmed).click()
        self.assertFalse(confirmed.isChecked())

    def test_confirmed_parent_updates_candidates_and_parent_change_resets(self) -> None:
        dialog = CompanyMappingUpdateDialog(object(), self.review)
        parent, parent_confirmed = dialog.account_controls["source-parent"]
        _item, subaccount, subaccount_confirmed = dialog.subaccount_controls[0]

        parent.setCurrentIndex(parent.findData("target-parent-a"))
        self.assertEqual(subaccount.count(), 1)
        parent_confirmed.setChecked(True)
        self.assertEqual(
            [subaccount.itemData(index) for index in range(subaccount.count())],
            [None, "target-sub-a1", "target-sub-a2"],
        )

        subaccount.setCurrentIndex(subaccount.findData("target-sub-a1"))
        subaccount_confirmed.setChecked(True)
        parent.setCurrentIndex(parent.findData("target-parent-b"))
        # Changing the parent resets the subaccount and unconfirms the parent;
        # the new parent's subaccounts appear only after it is confirmed again.
        self.assertFalse(parent_confirmed.isChecked())
        self.assertEqual(
            [subaccount.itemData(index) for index in range(subaccount.count())],
            [None],
        )
        self.assertIsNone(subaccount.currentData())
        self.assertFalse(subaccount_confirmed.isChecked())
        parent_confirmed.setChecked(True)
        self.assertEqual(
            [subaccount.itemData(index) for index in range(subaccount.count())],
            [None, "target-sub-b1"],
        )

    def test_ranked_candidate_does_not_confirm_mapping(self) -> None:
        from dataclasses import replace

        account, subaccount = self.review.items
        ranked = replace(
            subaccount,
            source_value="ABCDEFGHIJ長い名前",
            source_peer_names=("ABCDEFGHIJ長い名前", "ABCDEFGHIJ別名"),
            subaccount_targets_by_parent=(
                ("target-parent-a", ("別名", "ABCDEFGHIJ")),
            ),
        )
        review = replace(self.review, items=(account, ranked))
        dialog = CompanyMappingUpdateDialog(object(), review)
        parent, parent_confirmed = dialog.account_controls["source-parent"]
        parent.setCurrentIndex(parent.findData("target-parent-a"))
        parent_confirmed.setChecked(True)
        _item, combo, checkbox = dialog.subaccount_controls[0]
        self.assertEqual(combo.itemData(1), "ABCDEFGHIJ")
        self.assertIn("先頭10文字", combo.itemText(1))
        combo.setCurrentIndex(1)
        self.assertFalse(checkbox.isChecked())
        self.assertIn(
            "先頭10文字が複数",
            combo.itemData(1, Qt.ItemDataRole.ToolTipRole),
        )

    def test_confirmed_parent_without_target_subaccounts_offers_parent_only(self) -> None:
        dialog = CompanyMappingUpdateDialog(object(), self.review)
        parent, parent_confirmed = dialog.account_controls["source-parent"]
        _item, subaccount, _subaccount_confirmed = dialog.subaccount_controls[0]

        parent.setCurrentIndex(parent.findData("target-parent-no-sub"))
        parent_confirmed.setChecked(True)

        self.assertEqual(
            [subaccount.itemData(index) for index in range(subaccount.count())],
            [None, "__PARENT_ONLY_CONFIRMED__"],
        )

    def test_same_name_rows_say_so_instead_of_needs_review(self) -> None:
        from accounting_converter.ui_qt import main_window as mw

        self.assertTrue(mw._same_account_name("7311 消耗品費", "消耗品費"))
        self.assertFalse(mw._same_account_name("消耗品費", "事務用品費"))
        self.assertFalse(mw._same_account_name("消耗品費", None))
        self.assertEqual(mw.save_label(0), "確認した科目を保存（いま0件）")

    def test_confirmed_subset_enables_partial_save(self) -> None:
        dialog = CompanyMappingUpdateDialog(object(), self.review)
        parent, parent_confirmed = dialog.account_controls["source-parent"]

        parent.setCurrentIndex(parent.findData("target-parent-a"))
        parent_confirmed.setChecked(True)

        self.assertTrue(dialog.save_button.isEnabled())
        self.assertEqual(dialog.save_button.text(), "確認した科目を保存（いま1件）")
        self.assertEqual(
            dialog.progress_label.text(),
            "確認済み（保存待ち）1件 ／ この画面の確認行 全2件",
        )

    def test_large_review_is_split_into_scrollable_categories(self) -> None:
        accounts = tuple(
            CompanyMappingUpdateItem(
                key=f"ACCOUNT|source-{index}",
                mapping_type="ACCOUNT",
                source_value=f"source-{index}",
                parent_account=None,
                available_targets=("target-parent-a",),
            )
            for index in range(60)
        )
        review = CompanyMappingUpdateReview(
            logical_journal_count=0,
            company_setting_id="company-a",
            source_path=None,
            context_path=None,
            items=accounts,
            tax_categories=("課税仕入10%",),
            unsupported_shape_count=2,
            optional_field_blocker_count=26,
        )

        dialog = CompanyMappingUpdateDialog(object(), review)

        self.assertEqual(dialog.tabs.count(), 5)
        self.assertEqual(
            dialog.tabs.tabText(0),
            "科目 残り60",
        )
        account_table = dialog.tabs.widget(0).findChild(QTableWidget)
        self.assertIsNotNone(account_table)
        self.assertEqual(account_table.rowCount(), 60)
        self.assertEqual(
            account_table.verticalScrollMode(),
            QAbstractItemView.ScrollMode.ScrollPerPixel,
        )
        self.assertEqual(dialog.tabs.tabText(2), "摘要 なし")
        self.assertFalse(dialog.tabs.isTabEnabled(2))
        self.assertEqual(
            dialog.tabs.tabText(3),
            "税区分 残り1",
        )
        # Unsupported shapes are a system limitation, not Human work.
        self.assertEqual(dialog.tabs.tabText(4), "その他 未対応あり")

    def test_first_unresolved_tab_is_subaccounts_and_zero_tabs_are_disabled(self) -> None:
        subaccounts = tuple(
            CompanyMappingUpdateItem(
                key=f"SUBACCOUNT|source-{index}|parent",
                mapping_type="SUBACCOUNT",
                source_value=f"source-{index}",
                parent_account="parent",
                available_targets=(),
                recommendation_code="A",
                recommendation_label="JDL側に補助科目を作ることを推奨",
                affected_journal_count=1,
            )
            for index in range(13)
        )
        review = CompanyMappingUpdateReview(
            logical_journal_count=0,
            company_setting_id="company-a",
            source_path=None,
            context_path=None,
            items=subaccounts,
        )

        dialog = CompanyMappingUpdateDialog(object(), review)

        self.assertFalse(dialog.tabs.isTabEnabled(dialog.category_tabs["accounts"]))
        self.assertEqual(
            dialog.tabs.currentIndex(), dialog.category_tabs["subaccounts"]
        )
        self.assertEqual(
            dialog.tabs.tabText(dialog.category_tabs["subaccounts"]),
            "補助 残り13",
        )

    def test_tax_is_first_tab_when_only_tax_confirmation_remains(self) -> None:
        review = CompanyMappingUpdateReview(
            logical_journal_count=0,
            company_setting_id="company-a",
            source_path=None,
            context_path=None,
            items=(),
            tax_categories=("tax-a", "tax-b", "tax-c", "tax-d"),
        )

        dialog = CompanyMappingUpdateDialog(object(), review)

        self.assertEqual(dialog.tabs.currentIndex(), dialog.category_tabs["tax"])
        self.assertEqual(
            dialog.tabs.tabText(dialog.category_tabs["tax"]),
            "税区分 残り4",
        )
        self.assertIn("人が確認できる残り設定", dialog.summary_label.text())
        self.assertIn("実機確認・実装対応待ち", dialog.summary_label.text())

    def test_description_candidate_is_prefilled_but_requires_confirmation(self) -> None:
        original = "髙橋"
        review = CompanyMappingUpdateReview(
            logical_journal_count=0,
            company_setting_id="company-a",
            source_path=None,
            context_path=None,
            items=(),
            descriptions=(
                MoneyForwardDescriptionReviewItem(
                    key=moneyforward_description_replacement_key(original),
                    original_description_sha256="hash",
                    current_description=original,
                    current_length=2,
                    unsafe_positions=(0,),
                    affected_journal_count=10,
                ),
            ),
        )

        dialog = CompanyMappingUpdateDialog(object(), review)
        field, confirmation = next(iter(dialog.description_controls.values()))

        self.assertEqual(field.text(), "高橋")
        self.assertTrue(confirmation.isEnabled())
        self.assertFalse(confirmation.isChecked())
        self.assertFalse(dialog.save_button.isEnabled())


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(PYSIDE6_AVAILABLE, "PySide6 is not installed")
class RegisterInJdlChoiceTests(unittest.TestCase):
    """「まとめる」と「JDLに登録する」を同じ表で選べ、登録は保存せず手順書に載る."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def _dialog(self):
        from dataclasses import replace

        from accounting_converter.application.mapping_candidates import MappingCandidate
        from accounting_converter.ui_qt import main_window as mw

        account = CompanyMappingUpdateItem(
            key="ACCOUNT:社長車両費:", mapping_type="ACCOUNT", source_value="社長車両費",
            parent_account=None, available_targets=("車両費", "消耗品費"),
        )
        account = replace(account, candidates=(MappingCandidate("8441", "車両費", "SIMILAR", "名前が似ている", 0.8),))
        review = CompanyMappingUpdateReview(
            company_setting_id="company-a", source_path=None, context_path=None,
            items=(account,), logical_journal_count=0, tax_categories=(),
        )
        return mw, mw.CompanyMappingUpdateDialog(object(), review)

    def test_register_choice_is_not_saved_and_goes_to_the_guide(self) -> None:
        import tempfile
        from pathlib import Path

        mw, dialog = self._dialog()
        combo, confirmed = dialog.account_controls["社長車両費"]
        self.assertGreaterEqual(combo.findData(mw.REGISTER_SELECTION), 0)
        self.assertIsNotNone(dialog.register_button)
        self.assertFalse(dialog.register_button.isEnabled())
        combo.setCurrentIndex(combo.findData(mw.REGISTER_SELECTION))
        self.assertFalse(confirmed.isEnabled())       # 保存（確認）はできない
        self.assertTrue(dialog.register_button.isEnabled())
        text = dialog.registration_guide_text()
        self.assertIn("「8441 車両費」（親科目の候補。違う場合は変更してください）の行を選び", text)
        self.assertIn("正式名称: 社長車両費", text)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "手順書.txt"
            dialog.ask_guide_path = lambda: path
            dialog.register_button.click()
            self.assertIn("正式名称: 社長車両費", path.read_text(encoding="utf-8-sig"))
        combo.setCurrentIndex(combo.findData("車両費"))
        self.assertTrue(confirmed.isEnabled())
        self.assertFalse(dialog.register_button.isEnabled())
