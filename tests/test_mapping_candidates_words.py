"""新しい科目に候補が出ないとき（疑似体験 2026-12-10）: 同じ語・よくある付け先。表示だけで、選ぶのは人（AIなし）."""
from __future__ import annotations

import unittest

from accounting_converter.application import mapping_candidates as mc
from accounting_converter.application.review_bulk import PRE_TICKED_KINDS

TARGETS = tuple(mc.TargetAccount(code, name, normal_balance=side) for code, name, side in (
    ("8541", "広告宣伝費", "DEBIT"), ("8571", "通信費", "DEBIT"), ("8681", "支払手数料", "DEBIT"),
    ("1311", "普通預金", "DEBIT"), ("8661", "事務用品費", "DEBIT"), ("3271", "預り金", "CREDIT"),
    ("9261", "支払利息", "DEBIT"), ("8411", "旅費交通費", "DEBIT"), ("6121", "売上高", "CREDIT"),
))


def _names(source, **kwargs):
    return [(c.name, c.kind) for c in mc.rank_candidates(source, TARGETS, **kwargs)]


class SharedWordTest(unittest.TestCase):
    def test_net_ad_cost_finds_advertising(self):
        self.assertEqual([("広告宣伝費", "SHARED_WORD")], _names("ネット広告費"))
        basis = mc.rank_candidates("ネット広告費", TARGETS)[0].basis
        self.assertIn("「広告」", basis)

    def test_generic_words_do_not_count(self):
        # 支払・未払・長期 などはどの科目にもあるので、それだけでは候補にしない
        self.assertEqual([], _names("支払家賃"))
        self.assertEqual([], _names("長期未払金"))

    def test_order_between_contains_and_similar(self):
        self.assertLess(mc._KIND_RANK["SIMILAR"], mc._KIND_RANK["USAGE_HINT"])
        self.assertLess(mc._KIND_RANK["USAGE_HINT"], mc._KIND_RANK["SHARED_WORD"])
        self.assertLess(mc._KIND_RANK["SHARED_WORD"], mc._KIND_RANK["CONTAINS"])


class UsageHintTest(unittest.TestCase):
    def test_subscription_lists_both_usual_accounts(self):
        self.assertEqual([("通信費", "USAGE_HINT"), ("支払手数料", "USAGE_HINT")], _names("サブスク利用料"))

    def test_hint_is_reference_only_and_never_pre_ticked(self):
        for kind in ("SHARED_WORD", "USAGE_HINT"):
            self.assertNotIn(kind, PRE_TICKED_KINDS)
            self.assertIn(kind, mc.KIND_LABEL)
        self.assertEqual("よくある付け先（参考）", mc.KIND_LABEL["USAGE_HINT"])

    def test_side_conflict_is_warned_not_hidden(self):
        found = mc.rank_candidates("サブスク利用料", TARGETS, tax_usage=("JDL_SALES_10_EXTERNAL",))
        self.assertTrue(found and all(c.warning for c in found))

    def test_exact_still_wins(self):
        self.assertEqual(("通信費", "EXACT"), _names("通信費")[0])


if __name__ == "__main__":
    unittest.main()
