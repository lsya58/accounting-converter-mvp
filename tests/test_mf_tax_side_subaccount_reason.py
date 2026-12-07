"""補助のあるJDL科目へ課税仕入を入れると、要確認0件でも止まる（パイロット下見 2026-12-07）.

止めること自体は正しい（税のある側の補助は MF の税抜 1対1 で未確認）。
画面に出る理由が「税区分確認が必要です」だったので、本当の理由を出すことを確かめる。架空データのみ。
"""
from __future__ import annotations

import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import accounting_converter.application.sample_mf_jdl as sample
from accounting_converter.adapters.output.jdl import (
    JdlAccountIdentity,
    JdlContextConfirmationState,
    JdlContextProvenance,
    JdlInputTaxCreditMethod,
    JdlTargetContextBuilder,
    JdlTaxationMethod,
)
from accounting_converter.adapters.output.jdl.models import JdlSubaccountIdentity
from accounting_converter.application.moneyforward_conversion_workflow import (
    MoneyForwardConversionWorkflow,
)
from accounting_converter.domain.mapping import (
    DEFAULT_SUBACCOUNT_SOURCE_VALUE,
    MappingKey,
    MappingStatus,
    MappingType,
    MappingValue,
    SubaccountPolicy,
)
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
from accounting_converter.profiles.known_formats import (
    jdl_ibex_cashbook_official_journal_import_schema_definition,
)

ACCOUNTS = {"1111": "現金", "1311": "普通預金", "6121": "売上高", "8411": "会議費", "8441": "車両費", "8621": "消耗品費"}


def _context():
    built = JdlTargetContextBuilder().build(
        target_format_identity=jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
        product="JDL IBEX 出納帳",
        version="35.5",
        account_master=tuple(JdlAccountIdentity(n, c, n, n) for c, n in ACCOUNTS.items()),
        subaccounts=(JdlSubaccountIdentity("消耗品費", "テスト補助01", "0001", "0001", "テスト補助01", True, "8621", "テスト補助01"),),
        departments=(),
        tax_processing_mode=JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED,
        department_processing_enabled=False,
        standard_taxation_confirmed=True,
        individual_credit_method_confirmed=False,
        confirmation_state=JdlContextConfirmationState.CONFIRMED,
        provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
        no_fuzzy_matching=True,
        no_automatic_replacement=True,
        taxation_method=JdlTaxationMethod.STANDARD,
        input_tax_credit_method=JdlInputTaxCreditMethod.PROPORTIONAL,
    )
    assert built.context is not None
    return built.context


class TaxSideSubaccountReasonTests(unittest.TestCase):
    def _prepare(self, *, with_subaccount: bool):
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(sample, "SAMPLE_JDL_ACCOUNTS", ACCOUNTS), mock.patch.object(
            sample, "sample_context", _context
        ):
            session = sample.start_sample(folder)
        analysis = session.analysis
        selections = {i.source_value: i.exact_candidate or "車両費" for i in analysis.account_items}
        profile = session.service.save_confirmed_profile(
            company_display_name="架空",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
            explicitly_confirmed_tax={i.source_value for i in analysis.tax_items if i.human_confirmable},
        )
        if with_subaccount:
            key = MappingKey(MappingType.SUBACCOUNT, DEFAULT_SUBACCOUNT_SOURCE_VALUE, "消耗品費")
            subs = dict(profile.subaccount_context_mappings)
            subs[key] = MappingValue(
                DEFAULT_SUBACCOUNT_SOURCE_VALUE, "テスト補助01", MappingStatus.USER_CONFIRMED,
                parent_account="消耗品費",
                metadata={
                    "target_code": "0001", "output_code": "0001", "output_name": "テスト補助01",
                    "subaccount_policy": SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value,
                },
            )
            profile = dataclasses.replace(profile, subaccount_context_mappings=subs)
        return MoneyForwardConversionWorkflow().prepare(
            input_path=session.source, output_path=folder / "o.csv", profile=profile,
            context=session.context, company_setting_validated=True,
        ).summary

    def test_tax_side_subaccount_stops_with_true_reason(self) -> None:
        reasons = self._prepare(with_subaccount=True).blocking_reasons
        self.assertEqual(len(reasons), 1)
        self.assertIn("JDLの消耗品費には補助科目があります", reasons[0])
        self.assertIn("補助科目のない科目に合わせる", reasons[0])
        for word in ("税区分確認が必要", "実機", "Evidence", "経路"):
            self.assertNotIn(word, reasons[0])

    def test_blank_subaccount_on_parent_with_subaccounts_asks_to_choose(self) -> None:
        reasons = self._prepare(with_subaccount=False).blocking_reasons
        self.assertEqual(len(reasons), 1)
        self.assertIn("補助科目を選ぶ必要があります", reasons[0])

    def test_preflight_reasons_are_specific(self) -> None:
        reason = MoneyForwardConversionWorkflow._preflight_reason
        self.assertNotIn("税区分確認", reason("JDL-OUT-TAX-COMBINATION"))
        self.assertIn("補助科目", reason("JDL-OUT-TAX-SUBACCOUNT-MASTER"))
        self.assertIn("補助科目を選ぶ", reason("JDL-OUT-TARGET-SUBACCOUNT-REQUIRED"))
        self.assertIn("税区分", reason("JDL-OUT-TAX-LITERAL"))


if __name__ == "__main__":
    unittest.main()
