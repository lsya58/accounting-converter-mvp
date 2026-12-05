import unittest

from accounting_converter.application import jdl_account_registration as reg
from accounting_converter.application.jdl_master_observation import (
    JdlMasterObservation,
    JdlObservedSubaccount,
    JdlPrintedAccount,
)


def master(accounts, subs=()):
    return JdlMasterObservation(
        accounts=(), departments=(), sources=(),
        printed_accounts=tuple(JdlPrintedAccount(code, name, name[:4], "DEBIT", enabled) for code, name, enabled in accounts),
        subaccounts=tuple(JdlObservedSubaccount(parent, pname, code, name) for parent, pname, code, name in subs),
    )


BEFORE = master([("8621", "消耗品費", True), ("8461", "外注費", True)])
REQUEST = reg.AccountRequest("8621", "消耗品費", "テスト追加科目01")
SUB = reg.SubaccountRequest("8621", "消耗品費", "1", "テスト補助01")


class JdlAccountRegistrationTest(unittest.TestCase):
    def test_saved_names_follow_observed_jdl_behaviour(self) -> None:
        self.assertEqual("テスト追加科目０１", REQUEST.saved_name)
        self.assertEqual("テスト追", REQUEST.saved_short_name)
        self.assertEqual("0001", SUB.saved_code)
        self.assertEqual("テスト補助01", SUB.saved_name)  # 補助は半角のまま（実機で確認）

    def test_check_requests_catches_problems_before_entry(self) -> None:
        self.assertEqual([], reg.check_requests([REQUEST], [SUB], BEFORE))
        problems = reg.check_requests(
            [reg.AccountRequest("8621", "消耗品費", "消耗品費"), reg.AccountRequest("9999", "x", "新科目", "長すぎる略名")],
            [reg.SubaccountRequest("8621", "消耗品費", "0", "x")],
            BEFORE,
        )
        joined = "\n".join(problems)
        self.assertIn("もうあります", joined)
        self.assertIn("略名称", joined)
        self.assertIn("親科目 9999", joined)
        self.assertIn("補助コード", joined)

    def test_guide_mentions_enter_and_steps(self) -> None:
        guide = reg.render_entry_guide([REQUEST], [SUB])
        self.assertIn("Enter を押すとその場で確定", guide)
        self.assertIn("正式名称: テスト追加科目０１", guide)
        self.assertIn("コード: 1（0001 になります）", guide)

    def test_verify_pass_only_when_exactly_the_plan_was_added(self) -> None:
        after = master(
            [("8621", "消耗品費", True), ("8622", "テスト追加科目０１", True), ("8461", "外注費", True)],
            [("8621", "消耗品費", "0001", "テスト補助01")],
        )
        result = reg.verify_registration(BEFORE, after, [REQUEST], [SUB])
        self.assertTrue(result.passed, result.problems)
        self.assertEqual((("8622", "テスト追加科目０１"),), result.added_accounts)
        self.assertIn("科目 1 件・補助 1 件", result.summary())

    def test_verify_fails_on_any_unplanned_change(self) -> None:
        cases = {
            "名前違い": master([("8621", "消耗品費", True), ("8622", "テスト追加科目01", True), ("8461", "外注費", True)]),
            "予定外の追加": master([("8621", "消耗品費", True), ("8622", "テスト追加科目０１", True),
                                  ("8623", "別の科目", True), ("8461", "外注費", True)]),
            "削除": master([("8621", "消耗品費", True), ("8622", "テスト追加科目０１", True)]),
            "改名": master([("8621", "消耗品費", True), ("8622", "テスト追加科目０１", True), ("8461", "外注費A", True)]),
            "使用しない": master([("8621", "消耗品費", True), ("8622", "テスト追加科目０１", False), ("8461", "外注費", True)]),
        }
        for label, after in cases.items():
            result = reg.verify_registration(BEFORE, after, [REQUEST], [])
            self.assertFalse(result.passed, label)
            self.assertIn("FAIL", result.summary())


class JdlDefaultDuplicateNamesTest(unittest.TestCase):
    """JDL の初期の科目一覧には、同じ名前で別コードの科目がある（貸倒引当金 1621/2081/2841 など）。"""

    def _with_dupes(self, extra=()):
        return master([("8621", "消耗品費", True), ("1621", "貸倒引当金", True), ("2081", "貸倒引当金", True), *extra])

    def test_unchanged_duplicates_do_not_block(self) -> None:
        result = reg.verify_registration(
            self._with_dupes(), self._with_dupes([("8622", "テスト追加科目０１", True)]), [REQUEST], []
        )
        self.assertTrue(result.passed, result.problems)

    def test_new_duplicate_blocks(self) -> None:
        result = reg.verify_registration(
            self._with_dupes(), self._with_dupes([("8622", "貸倒引当金", True)]),
            [reg.AccountRequest("8621", "消耗品費", "貸倒引当金")], []
        )
        self.assertFalse(result.passed)


if __name__ == "__main__":
    unittest.main()
