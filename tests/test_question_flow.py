"""質問カード（ui/question_flow.py）: 止まりを1問ずつの問いに並べる。読むだけ（保存・判定はしない）."""

from __future__ import annotations

from tests import _appdata_guard  # noqa: F401  (keeps tests away from the real application data)

import unittest
from types import SimpleNamespace as NS

from accounting_converter.ui import question_flow as qf


def account(key, source, *, exact=None, kind="", dup=False, confirmed=False, targets=("8411 広告宣伝費", "普通預金"),
            candidates=(), journals=1, mapping_type="ACCOUNT"):
    return NS(key=key, mapping_type=mapping_type, source_value=source, available_targets=targets, exact_candidate=exact,
              recommendation_kind=kind, duplicate_name_in_jdl=dup, already_confirmed=confirmed,
              candidates=candidates, affected_journal_count=journals, recommended_reason="名前が同じ",
              blocker_reason=None)


def tax(source, *, confirmable=True, evidence="EVID-1", rows=3):
    return NS(source_value=source, target_display="仕入 / 10%（税抜）", human_confirmable=confirmable,
              evidence_id=evidence, affected_row_count=rows)


class QuestionFlowTest(unittest.TestCase):
    def test_order_and_same_name_rule(self):
        review = NS(items=(
            account("A1", "普通預金", exact="普通預金", kind="NAME", journals=9),
            account("A2", "ネット広告費", candidates=(NS(name="8411 広告宣伝費", label="名前が近い", warning=""),)),
            account("A3", "消耗品費", exact="普通預金", kind="SAVED"),            # 前回の対応先: まとめない
            account("A4", "事務用品費", exact="普通預金", kind="NAME", dup=True),   # JDL に同名が複数: まとめない
            account("A5", "現金", exact="普通預金", kind="NAME", confirmed=True),   # 確認済み: 聞かない
            account("S1", "普通預金/みずほ", mapping_type="SUBACCOUNT"),            # 親科目がまだ: 聞かない（親が先）
        ), descriptions=())
        plan = qf.build_questions(review, NS(items=(tax("課税仕入 10%"), tax("輸出売上", confirmable=False))),
                                  tax_context_pending=True)
        kinds = [q.kind for q in plan.questions]
        self.assertEqual(kinds, [qf.TAX_CONTEXT, qf.NEW_ACCOUNT, qf.NEW_ACCOUNT, qf.NEW_ACCOUNT, qf.SAME_NAME,
                                 qf.TAX_VERIFIED])
        same = next(q for q in plan.questions if q.kind == qf.SAME_NAME)
        self.assertEqual(same.keys, ("A1",))
        self.assertEqual(same.rows, (("A1", "普通預金", "普通預金", 9),))
        saved = next(q for q in plan.questions if q.keys == ("A3",))
        self.assertEqual(saved.choices[0].target, "普通預金")            # 前回の対応先は候補の先頭（選ばれてはいない）
        self.assertIn("確かめて", saved.choices[0].note)
        near = next(q for q in plan.questions if q.keys == ("A2",))
        self.assertEqual([c.target for c in near.choices], ["8411 広告宣伝費"])
        self.assertEqual(plan.blocked_tax, ("輸出売上",))

    def test_only_tax_verified_on_jdl_is_listed_together_the_rest_one_by_one(self):
        plan = qf.build_questions(NS(items=(), descriptions=()), NS(items=(
            tax("課税仕入 10%"), tax("対象外"), tax("課税売上 10%", evidence=None), tax("非課税売上", evidence=None))))
        self.assertEqual([q.kind for q in plan.questions], [qf.TAX_VERIFIED, qf.TAX, qf.TAX])
        self.assertEqual(plan.questions[0].keys, ("課税仕入 10%", "対象外"))
        self.assertEqual([q.source_value for q in plan.questions[1:]], ["課税売上 10%", "非課税売上"])
        self.assertFalse(any(q.verified for q in plan.questions[1:]))

    def test_subaccounts_are_cards_not_the_old_screen(self):
        def sub(key, source, *, parent_target, targets=(), default=False, parent_only=False, exact=None):
            ranked = tuple(NS(target_name=t, reason="名前が近い", priority=2) for t in targets)
            return NS(key=key, mapping_type="DEFAULT_SUBACCOUNT" if default else "SUBACCOUNT", source_value=source,
                      parent_account="普通預金", confirmed_parent_target=parent_target, exact_candidate=exact,
                      already_confirmed=False, affected_journal_count=2,
                      subaccount_targets_for=lambda _p: targets, ranked_subaccount_targets_for=lambda _p: ranked,
                      allows_parent_only_for=lambda _p: parent_only)
        review = NS(items=(
            sub("S1", "みずほ", parent_target="普通預金", targets=("みずほ銀行", "架空信金")),
            sub("S2", "カードA", parent_target="未払金", parent_only=True),
            sub("S3", "", parent_target="普通預金", targets=("みずほ銀行",), default=True),
            sub("S4", "まだ", parent_target=None, targets=("みずほ銀行",)),             # 親科目がまだ: 聞かない
            account("X1", "部門A", mapping_type="DEPARTMENT"),                          # カードにない種類だけ古い画面
        ), descriptions=())
        plan = qf.build_questions(review)
        self.assertEqual([q.kind for q in plan.questions], [qf.SUBACCOUNT, qf.SUBACCOUNT, qf.SUBACCOUNT, qf.OTHER_SCREEN])
        s1, s2, s3, other = plan.questions
        self.assertEqual([c.target for c in s1.choices], ["みずほ銀行", "架空信金"])
        self.assertTrue(s1.parent_has_subs)
        self.assertEqual([c.target for c in s2.choices], [qf.PARENT_ONLY])
        self.assertFalse(s2.parent_has_subs)
        self.assertTrue(s3.default_sub)
        self.assertNotIn(qf.PARENT_ONLY, [c.target for c in s3.choices])
        for text in (other.title, other.detail):                                  # 開発用の言葉は出さない
            for word in ("BLOCK", "Evidence", "SUBACCOUNT"):
                self.assertNotIn(word, text)

    def test_parent_only_is_not_offered_for_a_name_shared_by_two_jdl_accounts(self):
        """全体レビュー 2026-12-27: 名前で引くので、同じ名前の科目が2つあると、補助のない方の答えが混ざる."""
        from accounting_converter.application.company_mapping_update import CompanyMappingUpdateService

        accounts = (NS(code="7651", name="消耗品費"), NS(code="8621", name="消耗品費"), NS(code="3181", name="未払金"))
        subs = {"8621": ("架空補助",)}
        self.assertEqual(CompanyMappingUpdateService._parent_only_targets(accounts, subs), ("未払金",))
        self.assertEqual(CompanyMappingUpdateService._parent_only_targets(accounts[1:], subs), ("未払金",))
        self.assertEqual(CompanyMappingUpdateService._parent_only_targets(accounts[::2], {}), ("消耗品費", "未払金"))

    def test_descriptions_are_cards_with_a_suggestion(self):
        review = NS(items=(), descriptions=(NS(key="D1", current_description="架空" * 20, affected_journal_count=1),))
        plan = qf.build_questions(review)
        self.assertEqual([q.kind for q in plan.questions], [qf.DESCRIPTION])
        self.assertTrue(plan.questions[0].suggestion)
        self.assertLessEqual(len(plan.questions[0].suggestion), 32)

    def test_candidates_outside_the_jdl_list_are_not_offered(self):
        review = NS(items=(account("A", "雑費", candidates=(NS(name="ない科目", label="似ている", warning=""),)),),
                    descriptions=())
        self.assertEqual(qf.build_questions(review).questions[0].choices, ())

    def test_texts(self):
        self.assertEqual(qf.progress_text(1, 3, 14), "質問 2 / 3（あと 2問）　・　このファイル: 14仕訳")
        self.assertEqual(qf.make_title("顧問先B", "2027-02-01", "2027-02-28", 12),
                         "顧問先B ・ 2027-02-01〜2027-02-28 ・ 12仕訳 の JDL 取込ファイルを作ります")


if __name__ == "__main__":
    unittest.main()


try:
    from PySide6.QtWidgets import QApplication

    from accounting_converter.ui_qt import question_dialog as qd
    PYSIDE6 = True
except ModuleNotFoundError:
    PYSIDE6 = False


class FakeController:
    """今の口だけを持つ: 答えた key だけが確認済みになる."""

    def __init__(self):
        from pathlib import Path

        self.confirmed: dict[str, str] = {}
        self.tax_confirmed: list[str] = []
        self.state = NS(selected_company_setting_id="c1", selected_file=Path("/x/feb.csv"), month_stops=None,
                        file_recognition=NS(journal_count=3, period_start="2027-02-01", period_end="2027-02-28"),
                        conversion_summary=None, conversion_available=False, selected_output_file=None,
                        opening_balance_acknowledged=False, user_message="", result_presentation=None)

    def review_company_mapping_updates(self, company_id, path):
        items = (account("A", "ネット広告費", confirmed="A" in self.confirmed),)
        return NS(items=items, descriptions=(), observed_tax_categories=("課税仕入 10%",), tax_categories=(),
                  tax_category_counts=())

    def ensure_selected_tax_requirements(self, review):
        return NS(developer_error=None)

    def company_tax_mapping_review(self, company_id, **_kw):
        return NS(items=() if self.tax_confirmed else (tax("課税仕入 10%"),))

    def company_tax_context_pending(self, company_id):
        return False

    def apply_company_mapping_updates(self, review, selections, confirmed):
        assert set(selections) == confirmed
        self.confirmed.update(selections)
        return len(selections)

    def confirm_company_tax_mappings(self, company_id, sources):
        self.tax_confirmed.extend(sources)
        return NS(developer_error=None, user_message="")


@unittest.skipUnless(PYSIDE6, "PySide6 is not installed")
class QuestionDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_answers_are_saved_one_at_a_time_and_nothing_is_pre_selected(self):
        from unittest import mock

        from PySide6.QtWidgets import QWidget

        controller = FakeController()
        window = QWidget()
        window.controller = controller
        window._refresh_current_csv_readiness = lambda: None
        self.addCleanup(window.deleteLater)
        with mock.patch.object(qd, "report_company_name", return_value="顧問先B"):
            dialog = qd.QuestionFlowDialog(window)
        self.assertIn("質問 1 / 2", dialog.progress.text())
        self.assertFalse(dialog.answer_button.isEnabled())          # 何も選ばれていない（選ぶのは人）
        dialog.other_combo.setCurrentIndex(dialog.other_combo.findData("8411 広告宣伝費"))
        dialog.answer_button.click()
        self.assertEqual(controller.confirmed, {"A": "8411 広告宣伝費"})
        self.assertIn("質問 2 / 2", dialog.progress.text())        # 税区分は別の1問
        self.assertEqual(controller.tax_confirmed, [])
        self.assertIn("1種類をこの対応で覚えて", dialog.list_button.text())   # 確かめた税区分: 一覧1枚・件数つき
        dialog.list_button.click()
        self.assertEqual(controller.tax_confirmed, ["課税仕入 10%"])
        self.assertEqual(dialog.progress.text(), "質問は終わりました")
        self.assertFalse(dialog.made)                                # 作るのは「作る」を押したときだけ


    def _dialog(self, controller):
        from unittest import mock

        from PySide6.QtWidgets import QWidget

        window = QWidget()
        window.controller = controller
        window._refresh_current_csv_readiness = lambda: None
        self.addCleanup(window.deleteLater)
        with mock.patch.object(qd, "report_company_name", return_value="顧問先B"):
            return qd.QuestionFlowDialog(window)

    def test_back_shows_the_previous_answer_and_only_the_new_answer_is_kept(self):
        """全体レビューの条件: A と答える → 戻る → B に変える → 覚えているのは B だけ."""
        controller = FakeController()
        dialog = self._dialog(controller)
        self.assertFalse(dialog.footer.back_button.isEnabled())       # 最初の質問からは戻れない
        dialog.other_combo.setCurrentIndex(dialog.other_combo.findData("8411 広告宣伝費"))
        dialog.answer_button.click()
        self.assertEqual(controller.confirmed, {"A": "8411 広告宣伝費"})
        self.assertTrue(dialog.footer.back_button.isEnabled())
        dialog.footer.back_button.click()
        self.assertIn("質問 1 / 2", dialog.progress.text())
        self.assertTrue(dialog.other_radio.isChecked())                 # 前の答えを選んだ状態で出す
        self.assertEqual(dialog.other_combo.currentData(), "8411 広告宣伝費")
        self.assertFalse(dialog.footer.later_button.isVisible())        # 戻ったときは「あとで」を出さない
        self.assertEqual(controller.confirmed, {"A": "8411 広告宣伝費"})  # 戻るだけでは何も変えない
        dialog.other_combo.setCurrentIndex(dialog.other_combo.findData("普通預金"))
        dialog.answer_button.click()
        self.assertEqual(controller.confirmed, {"A": "普通預金"})
        self.assertIn("質問 2 / 2", dialog.progress.text())

    def test_later_saves_nothing_and_asks_again_at_the_end(self):
        controller = FakeController()
        dialog = self._dialog(controller)
        dialog.footer.later_button.click()
        self.assertEqual(controller.confirmed, {})
        dialog.list_button.click()                                      # 税区分の一覧
        self.assertEqual(dialog.progress.text(), "残りは「あとで」にした質問です")
        self.assertEqual(dialog.footer.primary_button.text(), "「あとで」にした質問に戻る →")


class DeclinedTest(unittest.TestCase):
    def test_rows_unticked_in_a_list_come_back_one_by_one(self):
        review = NS(items=(account("A1", "普通預金", exact="普通預金", kind="NAME"),), descriptions=())
        plan = qf.build_questions(review, NS(items=(tax("課税仕入 10%"),)), declined=frozenset({"A1", "課税仕入 10%"}))
        self.assertEqual([q.kind for q in plan.questions], [qf.NEW_ACCOUNT, qf.TAX])
        self.assertEqual(plan.questions[0].choices[0].target, "普通預金")
