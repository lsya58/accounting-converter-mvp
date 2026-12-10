"""JDL で名前が重なる科目を「コード 名前」のキーで選べるようにする（2026-12-10、全体レビューの条件 1〜4）."""
from __future__ import annotations

import csv
import io
import unittest

from accounting_converter.adapters.output.jdl.models import JdlTaxRounding
from accounting_converter.application.jdl_master_identity import observed_master_identity_sha256
from accounting_converter.application.jdl_master_observation import (
    JdlMasterObservation,
    JdlObservedSubaccount,
    JdlPrintedAccount,
    selectable_duplicate_originals,
    selectable_printed_accounts,
    with_selectable_duplicates,
)
from accounting_converter.application.moneyforward_profile_setup import MoneyForwardProfileSetupError
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_reduced8_pack import P10, SETTING, _row


def _printed(code, name, abbreviation="借" + "x"):
    return JdlPrintedAccount(code=code, name=name, abbreviation=abbreviation, normal_balance="DEBIT", enabled=True)


def _observation(printed, duplicates, subaccounts=(), duplicate_subaccounts=()):
    return JdlMasterObservation(
        accounts=(), subaccounts=tuple(subaccounts), departments=(), sources=(),
        printed_accounts=tuple(printed), name_duplicate_printed_accounts=tuple(duplicates),
        name_duplicate_subaccounts=tuple(duplicate_subaccounts),
    )


class SelectableDuplicatesTest(unittest.TestCase):
    def test_duplicates_get_code_name_keys(self) -> None:
        observation = _observation([_printed("1111", "現金")], [_printed("7651", "消耗品費"), _printed("8621", "消耗品費")])
        self.assertEqual(["現金", "7651 消耗品費", "8621 消耗品費"],
                         [item.name for item in selectable_printed_accounts(observation)])
        # 置き換えは1回だけ（二重に「7651 7651 消耗品費」にならない）
        wrapped = with_selectable_duplicates(observation)
        self.assertEqual(wrapped, with_selectable_duplicates(wrapped))
        # 科目追加の照合で使う元の観測は変えない
        self.assertEqual(("現金",), tuple(item.name for item in observation.printed_accounts))

    def test_key_colliding_with_a_real_name_is_not_selectable(self) -> None:
        # (3) 実在の科目名が、たまたま「7651 消耗品費」の形
        observation = _observation([_printed("9999", "7651 消耗品費")], [_printed("7651", "消耗品費"), _printed("8621", "消耗品費")])
        self.assertEqual(["8621"], [item.code for item in selectable_duplicate_originals(observation)])

    def test_duplicate_parent_with_subaccounts_is_not_selectable(self) -> None:
        # (4) 名前の重なる親の下の補助は読んでいない。補助なしで書くと JDL がファイルごと拒否するので選ばせない
        sub = JdlObservedSubaccount("8621", "消耗品費", "0001", "補助A")
        observation = _observation([], [_printed("7651", "消耗品費"), _printed("8621", "消耗品費")], duplicate_subaccounts=[sub])
        self.assertEqual(["7651"], [item.code for item in selectable_duplicate_originals(observation)])

    def test_master_identity_includes_selectable_duplicates_with_original_names(self) -> None:
        plain = _observation([_printed("1111", "現金")], [])
        with_dup = _observation([_printed("1111", "現金")], [_printed("7651", "消耗品費"), _printed("8621", "消耗品費")])
        self.assertNotEqual(observed_master_identity_sha256(plain), observed_master_identity_sha256(with_dup))


ACCOUNTS = {
    "1111": ("現金", "現金", "現金"),
    # JDL の確認済み設定では、名前が重なる科目の対応のキーは「コード 名前」、正式名は元の名前
    "7651": ("7651 消耗品費", "消耗品", "消耗品費"),
    "8621": ("8621 消耗品費", "消耗品", "消耗品費"),
}


class DuplicateNameOutputTest(unittest.TestCase):
    def _run(self, rows, selections=None):
        return table.run_mf_journals(SETTING, (), accounts=ACCOUNTS, mf_rows=rows,
                                     rounding=JdlTaxRounding.FLOOR, selections=selections)

    def test_each_key_writes_its_own_code(self) -> None:
        # (1) 書く科目コードは、保存したキーの科目のコード（名前で引き直さない）
        rows = (
            _row("1", "2027/03/25", "製造消耗品", P10, 1100, "現金", "対象外", 1100, "架空 製造"),
            _row("2", "2027/03/25", "消耗品費", P10, 1100, "現金", "対象外", 1100, "架空 販管"),
        )
        run = self._run(rows, {"製造消耗品": "7651 消耗品費", "消耗品費": "8621 消耗品費"})
        self.assertEqual((), tuple(run.blocking_reasons))
        data = [r for r in csv.reader(io.StringIO(run.output.decode("cp932"), newline="")) if r and not r[0].startswith("//")]
        self.assertEqual([("7651", "1111"), ("8621", "1111")], [(r[3], r[13]) for r in data])

    def test_name_alone_is_never_matched_to_a_duplicate(self) -> None:
        # 元の科目名が「消耗品費」でも、2つある JDL 科目のどちらかを自動では選ばない（人が選ぶまで保存できない）
        row = _row("1", "2027/03/25", "消耗品費", P10, 1100, "現金", "対象外", 1100, "架空")
        with self.assertRaises(MoneyForwardProfileSetupError):
            self._run((row,))


if __name__ == "__main__":
    unittest.main()
