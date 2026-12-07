"""科目追加の照合: 選択肢から外している行（名前が重なる科目・その補助・コードの印字がない科目）の変化も FAIL にする.

G6 の必須確認②（2026-12-07 全体レビュー）: 科目一覧 PDF の読み取りは、名前が重なる科目（0002 では貸倒引当金など7件）を
選択肢から外すため、照合でもその中の変化が見えていなかった。PDF の文字（架空）から読んで、照合まで通して確かめる。
"""
from __future__ import annotations

import unittest
from dataclasses import replace

from accounting_converter.application import jdl_account_registration as reg
from accounting_converter.application.jdl_account_list_pdf import JdlAccountListPdfTextParser, JdlAccountListTextPage

HEADER = "科        目        一         覧\n頁\n1\n令和 8年12月31日決算\n勘 定 科 目  略名称 使用 課区 税区 入力 固変 比率 説明\n"
SETTING = "仕 入 内税 固定"


def coded(code: str, name: str, abbreviation: str, use: str = "○", balance: str = "借", setting: str = SETTING) -> str:
    return f"         {code}  {name}                    {balance}{abbreviation}  {use} {setting}\n"


def parent(code: str, name: str, abbreviation: str, use: str = "○", balance: str = "貸") -> str:
    return f"         {code}- {name}                    {balance}{abbreviation}  {use}\n"


def sub(code: str, name: str, balance: str = "貸") -> str:
    return f"               -{code} {name}       {balance}\n"


def uncoded(name: str, abbreviation: str, use: str = "○") -> str:
    return f"               {name}                 借{abbreviation} {use}\n"


BEFORE_ROWS = [
    coded("8621", "消耗品費", "消耗品費"),
    coded("8461", "外注費", "外注費"),
    coded("1621", "貸倒引当金", "貸倒引当", balance="貸", setting=""),
    parent("2081", "貸倒引当金", "貸倒引当"),
    sub("0001", "架空補助"),
    uncoded("架空予備科目", "架空予備"),
]
NEW = coded("8622", "テスト追加科目０１", "テスト追")
REQUEST = reg.AccountRequest("8621", "消耗品費", "テスト追加科目01")


def read(rows: list[str]):
    page = JdlAccountListTextPage(page_number=1, text=HEADER + "".join(rows))
    return JdlAccountListPdfTextParser().parse_pages(
        (page,), source_sha256="a" * 64, acquisition_method="synthetic test", human_observed=True)


def after_with(*changes: tuple[int, str], extra: tuple[str, ...] = ()) -> list[str]:
    rows = list(BEFORE_ROWS)
    for index, row in changes:
        rows[index] = row
    return [rows[0], NEW, *rows[1:], *extra]


class HiddenRowsVerifyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.before = read(BEFORE_ROWS)

    def verify(self, after_rows, accounts=(REQUEST,), subaccounts=()):
        return reg.verify_registration(self.before, read(after_rows), list(accounts), list(subaccounts))

    def test_reader_keeps_the_rows_it_does_not_offer_as_choices(self) -> None:
        names = {item.name for item in self.before.printed_accounts}
        self.assertNotIn("貸倒引当金", names)  # 変換の選択肢からは今までどおり外す（推測でコードを選ばない）
        self.assertEqual({"1621", "2081"}, {item.code for item in self.before.name_duplicate_printed_accounts})
        self.assertEqual([("2081", "0001")], [(item.parent_account_code, item.code)
                                              for item in self.before.name_duplicate_subaccounts])
        self.assertEqual(1, len(self.before.uncoded_printed_rows))
        self.assertNotIn("貸倒引当金", str(self.before.privacy_safe_summary()))

    def test_planned_addition_still_passes(self) -> None:
        # 0002 の G2 のペアと同じ形: 名前が重なる科目・コードの印字がない科目があっても、予定どおりの追加は PASS
        result = self.verify(after_with())
        self.assertTrue(result.passed, result.problems)

    def test_change_inside_a_name_duplicate_account_fails(self) -> None:
        cases = {
            "使用しない": after_with((2, coded("1621", "貸倒引当金", "貸倒引当", "×", "貸", ""))),
            "略名称": after_with((3, parent("2081", "貸倒引当金", "別略名"))),
            "印字": after_with((2, coded("1621", "貸倒引当金", "貸倒引当", balance="貸", setting="売 上"))),
        }
        for label, rows in cases.items():
            with self.subTest(label):
                result = self.verify(rows)
                self.assertFalse(result.passed)
                self.assertTrue(any("名前が重なる科目" in problem for problem in result.problems), result.problems)

    def test_extra_account_with_an_existing_duplicate_name_fails(self) -> None:
        # 予定どおりの追加に加えて、3つ目の「貸倒引当金」が誤って入った（以前は読み取りで外れて見えなかった）
        result = self.verify(after_with(extra=(coded("2082", "貸倒引当金", "貸倒引当", balance="貸", setting=""),)))
        self.assertFalse(result.passed)
        self.assertTrue(any("2082" in problem for problem in result.problems), result.problems)

    def test_new_account_that_kept_the_parents_name_fails(self) -> None:
        rows = [BEFORE_ROWS[0], coded("8622", "消耗品費", "消耗品費"), *BEFORE_ROWS[1:]]
        result = self.verify(rows)
        self.assertFalse(result.passed)

    def test_subaccount_under_a_name_duplicate_parent_fails(self) -> None:
        rows = after_with()
        rows.insert(rows.index(sub("0001", "架空補助")) + 1, sub("0002", "架空補助２"))
        result = self.verify(rows)
        self.assertFalse(result.passed)
        self.assertTrue(any("補助" in problem for problem in result.problems), result.problems)

    def test_change_in_an_uncoded_row_fails(self) -> None:
        result = self.verify(after_with((5, uncoded("架空予備科目", "架空予備", "×"))))
        self.assertFalse(result.passed)
        self.assertTrue(any("コードの印字がない科目「架空予備科目」" in problem for problem in result.problems),
                        result.problems)
        result = self.verify(after_with(extra=(uncoded("架空予備科目２", "架空予備"),)))
        self.assertFalse(result.passed)
        self.assertTrue(any("行の数が 1 → 2" in problem for problem in result.problems), result.problems)

    def test_observation_without_the_hidden_rows_cannot_pass(self) -> None:
        # 名前の重なりがあるのに外した科目を持っていない（古い読み方の結果など）なら、照合できないとして止める
        stripped = replace(self.before, name_duplicate_printed_accounts=(), name_duplicate_subaccounts=())
        result = reg.verify_registration(stripped, read(after_with()), [REQUEST], [])
        self.assertFalse(result.passed)
        self.assertTrue(any("読み直して" in problem for problem in result.problems), result.problems)

    def test_only_counts_when_row_texts_are_missing(self) -> None:
        before = replace(self.before, uncoded_printed_rows=())
        result = reg.verify_registration(before, read(after_with()), [REQUEST], [])
        self.assertTrue(result.passed, result.problems)
        self.assertIn("行の数だけ照合しました", result.summary())


if __name__ == "__main__":
    unittest.main()
