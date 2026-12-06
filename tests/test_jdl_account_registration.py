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
        # 課区などの印字が前後とも空なら、黙って PASS にせず「照合していない」と添える
        self.assertIn("照合していません", result.summary())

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

    def test_verify_fails_when_short_name_stayed_the_parents(self) -> None:
        """2026-12-06 G2 の5回目: 正式名称は予定どおりでも、略名称が親科目のまま保存された。PASS にしない。"""
        after = JdlMasterObservation(
            accounts=(), departments=(), sources=(),
            printed_accounts=(
                JdlPrintedAccount("8621", "消耗品費", "消耗品費", "DEBIT", True),
                JdlPrintedAccount("8461", "外注費", "外注費", "DEBIT", True),
                JdlPrintedAccount("8622", "テスト追加科目０１", "消耗品費", "DEBIT", True),
            ),
            subaccounts=(),
        )
        before = JdlMasterObservation(
            accounts=(), departments=(), sources=(), printed_accounts=after.printed_accounts[:2], subaccounts=()
        )
        result = reg.verify_registration(before, after, [REQUEST], [])
        self.assertFalse(result.passed)
        self.assertIn("略名称が「消耗品費」", "\n".join(result.problems))


class JdlInheritedSettingsVerifyTest(unittest.TestCase):
    """自動入力が書いたものは、PDF に印字されるかぎり全部照合する（2026-12-06 全体レビュー）。"""

    SETTINGS = "仕入 内税 固定 椅子・机などの少額な物品に支出した費用"

    def _master(self, *rows):
        return JdlMasterObservation(
            accounts=(), departments=(), sources=(),
            printed_accounts=tuple(JdlPrintedAccount(c, n, a, "DEBIT", True, True, t) for c, n, a, t in rows),
            subaccounts=(),
        )

    def setUp(self) -> None:
        self.parent = ("8621", "消耗品費", "消耗品", self.SETTINGS)
        self.other = ("8461", "外注費", "外注費", "仕入 外税 変動")
        self.before = self._master(self.parent, self.other)

    def test_pass_when_inherited_settings_equal_parent(self) -> None:
        after = self._master(self.parent, self.other, ("8622", "テスト追加科目０１", "テスト追", self.SETTINGS))
        result = reg.verify_registration(self.before, after, [REQUEST], [])
        self.assertTrue(result.passed, result.problems)
        self.assertNotIn("照合していません", result.summary())

    def test_fail_when_inherited_settings_differ(self) -> None:
        after = self._master(self.parent, self.other, ("8622", "テスト追加科目０１", "テスト追", "売上 内税 固定 椅子・机などの少額な物品に支出した費用"))
        result = reg.verify_registration(self.before, after, [REQUEST], [])
        self.assertFalse(result.passed)
        self.assertIn("親科目 8621 と違います", "\n".join(result.problems))

    def test_fail_when_existing_account_short_name_or_settings_change(self) -> None:
        added = ("8622", "テスト追加科目０１", "テスト追", self.SETTINGS)
        for changed in (("8461", "外注費", "外注", "仕入 外税 変動"), ("8461", "外注費", "外注費", "仕入 内税 変動")):
            after = self._master(self.parent, changed, added)
            result = reg.verify_registration(self.before, after, [REQUEST], [])
            self.assertFalse(result.passed, changed)
            self.assertIn("科目 8461 の略名称か設定の印字", "\n".join(result.problems))


    def test_old_draft_without_printed_settings_asks_to_reread_pdf(self) -> None:
        old_draft = master([("8621", "消耗品費", True), ("8461", "外注費", True)])
        after = self._master(self.parent, self.other, ("8622", "テスト追加科目０１", "テスト追", self.SETTINGS))
        result = reg.verify_registration(old_draft, after, [REQUEST], [])
        self.assertFalse(result.passed)
        self.assertEqual(1, len(result.problems))
        self.assertIn("PDF から読み直して", result.problems[0])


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


class DraftPlanFromSheetTest(unittest.TestCase):
    def _sheet(self, rows):
        from accounting_converter.application.freee_target import sheet_header
        import csv as _csv, io as _io
        buffer = _io.StringIO()
        writer = _csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(sheet_header("JDL"))
        for source, candidate, target, sub, allow in rows:
            writer.writerow([source, "", "3", candidate, "", "", "", "", "", target, sub, allow, ""])
        return buffer.getvalue()

    def test_only_missing_items_become_plan_rows(self) -> None:
        before = master(
            [("8621", "消耗品費", True), ("8461", "外注費", True)],
            [("8621", "消耗品費", "0001", "既存補助")],
        )
        sheet = self._sheet([
            ("消耗品", "消耗品費", "消耗品費", "", ""),                 # 既存 → 何もしない
            ("社長車両費", "外注費", "車両関係費", "", "はい"),          # 新規科目（親は候補1）
            ("謎科目", "", "謎の新科目", "", "はい"),                    # 親が決まらない
            ("備品", "消耗品費", "消耗品費", "パソコン周辺", ""),        # 新しい補助
            ("備品2", "消耗品費", "消耗品費", "既存補助", ""),           # 既存の補助
            ("勝手な科目", "外注費", "許可なし科目", "", ""),            # 許可なし → 載せない
        ])
        draft = reg.draft_plan_from_sheet(sheet, before)
        self.assertEqual([("8461", "車両関係費"), ("", "謎の新科目")], [(a.parent_code, a.name) for a in draft.accounts])
        self.assertEqual([("8621", "0002", "パソコン周辺")], [(s.parent_code, s.saved_code, s.name) for s in draft.subaccounts])
        self.assertEqual(1, len(draft.problems))
        self.assertIn("親にする科目が決まりません", draft.problems[0])
        rendered = draft.render()
        self.assertTrue(rendered.startswith("種類,親科目コード,親科目名,名前,略名称,補助コード\r\n"))
        self.assertIn("補助,8621,消耗品費,パソコン周辺,,2", rendered)


class InheritedSettingsGuideTest(unittest.TestCase):
    def test_guide_shows_parent_settings_from_before_pdf(self) -> None:
        from accounting_converter.application.jdl_master_observation import JdlMasterObservation, JdlPrintedAccount

        before = JdlMasterObservation(
            accounts=(), departments=(), sources=(),
            printed_accounts=(JdlPrintedAccount("8621", "消耗品費", "消耗品", "DEBIT", True, setting_text="仕 入 内税 固定"),),
            subaccounts=(),
        )
        request = reg.AccountRequest("8621", "消耗品費", "テスト追加")
        guide = reg.render_entry_guide([request], [], before=before)
        self.assertIn("親科目から引き継ぐ設定（追加前の PDF の印字）: 仕 入 内税 固定", guide)
        self.assertIn("税理士に確認", guide)
        # before がなければ前と同じ文
        self.assertIn("親科目と同じ初期値のまま", reg.render_entry_guide([request], []))
