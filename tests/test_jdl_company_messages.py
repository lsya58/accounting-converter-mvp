"""JDL の会社の設定で止めるときの言葉が、MF→JDL と freee・JDL・弥生→JDL で同じ形かを確かめる（全体レビュー 2026-12-06）."""
from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

from accounting_converter.application import jdl_company_messages as messages
from accounting_converter.tools import jdl_company_route_table as table


class JdlCompanyMessagesTest(unittest.TestCase):
    def test_blocked_company_settings_use_one_wording(self) -> None:
        for setting in table.SETTINGS:
            for route in (table.mf_company_route, table.conversion_route):
                verdict, reason = route(setting)
                if verdict == table.NOT_WRITABLE:
                    with self.subTest(setting=setting.label, route=route.__name__):
                        self.assertTrue(reason.startswith("JDL の会社が「"), reason)
                        self.assertTrue(reason.endswith(messages.NEXT_STEP), reason)
                        for word in ("Evidence", "fail-closed", "READY", "BLOCK", "preflight"):
                            self.assertNotIn(word, reason)

    def test_mf_verified_list_matches_what_the_code_writes(self) -> None:
        from accounting_converter.application.moneyforward_profile_setup import MF_VERIFIED_COMPANIES

        # 会社の設定として通る数（税区分ごとの試し仕訳の結果は jdl_company_route_table のテストが見る）
        writable = [setting for setting in table.SETTINGS if table.mf_company_route(setting)[0] == table.WRITABLE]
        self.assertEqual(len(writable), len(MF_VERIFIED_COMPANIES.split("、")))

    def test_simplified_category_wording_is_the_same_on_both_routes(self) -> None:
        from accounting_converter.adapters.output.jdl import journal_import as jdi
        from accounting_converter.application.journal_conversion import ConversionRequest, check_jdl_company
        from accounting_converter.application.journal_conversion import JournalConversionError
        from accounting_converter.application.moneyforward_profile_setup import unverified_company_reason

        with self.assertRaises(jdi.JdlJournalImportError) as writer:
            jdi.plan_entries((), "freee", {}, tax_method="", rounding="切捨て",
                             company=jdi.SIMPLIFIED_INCLUSIVE, simplified_category=None)
        self.assertEqual(messages.SIMPLIFIED_CATEGORY_NEEDED, str(writer.exception))

        request = ConversionRequest("freee", "jdl", Path("unused.csv"), (), jdl_company=jdi.SIMPLIFIED_INCLUSIVE)
        with self.assertRaises(JournalConversionError) as screen:
            check_jdl_company(request)
        self.assertTrue(str(screen.exception).startswith(messages.SIMPLIFIED_CATEGORY_NEEDED))

        # MF→JDL: 税込・簡易で主たる事業区分が未確認
        context = _mf_context(table.SETTINGS[-1])
        self.assertEqual(messages.SIMPLIFIED_CATEGORY_NEEDED,
                         unverified_company_reason(replace(context, simplified_business_category=None)))


def _mf_context(setting):
    """table.mf_company_route と同じ文脈（税込・簡易）を作る."""
    from accounting_converter.adapters.output.jdl.models import (
        JdlContextConfirmationState, JdlContextProvenance, JdlSimplifiedBusinessCategory,
        JdlTargetContext, JdlTaxationMethod,
    )
    from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode

    assert setting.label == "税込・簡易"
    return JdlTargetContext(
        product="JDL IBEX 出納帳", version="35.5", accounts=frozenset(),
        tax_processing_mode=JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED,
        taxation_method=JdlTaxationMethod.SIMPLIFIED,
        simplified_business_category=JdlSimplifiedBusinessCategory.FIRST,
        confirmation_state=JdlContextConfirmationState.CONFIRMED,
        provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
    )


if __name__ == "__main__":
    unittest.main()
