from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Sequence

from accounting_converter.domain.journal import JournalEntry, JournalLine, Side, TaxInfo
from accounting_converter.domain.journal_identity import stable_journal_identity
from accounting_converter.domain.mf_outpur_scope import OUTPUR_SHAPE_EVIDENCE_IDS, outpur_target_signature
from accounting_converter.domain.profile import FormatProfile
from accounting_converter.domain.validation import Severity, ValidationResult
from accounting_converter.domain.journal_rows import has_counterparty, journal_physical_rows
from .row_evidence import jdl_row_description_rows
from . import scoped_evidence
from .tax_semantics import JDL_TAX_LITERALS, JdlTaxSemantic, semantic_for_target
from accounting_converter.profiles.jdl_official import (
    JdlTaxProcessingMode,
    jdl_description_fits,
    jdl_field_length_valid,
    jdl_replaced_characters,
    jdl_ibex_cashbook_official_journal_import_spec,
)

from .models import (
    JDL_OUTPUT_FORMAT_ID,
    JDL_OUTPUT_METADATA_KEY,
    JdlContextConfirmationState,
    JdlContextProvenance,
    JdlDepartmentIdentity,
    JdlEvidenceProfile,
    JdlInputTaxCreditMethod,
    JdlOutputPlan,
    JdlOutputRow,
    JdlSimplifiedBusinessCategory,
    JdlSubaccountIdentity,
    JdlTargetContext,
    JdlTaxationMethod,
    JdlTaxRounding,
)


TAX_SCOPE_PURCHASE = "仕　入"
TAX_SCOPE_SALES = "売一種"
# 原則課税の会社の売上の課区。0003（原則・税込）では「売一種」がファイルごと拒否され、「売　上」で
# 28 仕訳が入り書き出しで一致した（tests/evidence/jdl_taxincl_multigroup、2026-12-06）。税抜・原則の会社でも
# 「売一種」は拒否されている（tests/evidence/e2e/mf_tax_sales10_excluded_proportional_cash）。
TAX_SCOPE_SALES_STANDARD = "売\u3000上"
TAX_CATEGORY_TEN_PERCENT = "10%"
TAX_CATEGORY_REDUCED_EIGHT_PERCENT = "軽減8%"
TAX_SCOPE_NON_TAXABLE_PURCHASE = "非仕入"
TAX_SCOPE_NON_TAXABLE_SALES = "非売上"
TAX_SCOPE_EXPORT_SALES = "輸出売"
TAX_INPUT_METHOD_INTERNAL = "内税"
TAX_INPUT_METHOD_EXTERNAL = "外税"
# Current-company literal from self-export 0871, verified by 0872 round trip.
TAX_SCOPE_SALES_EXCLUDED = "売　上"
EVIDENCE_IDS = {
    JdlEvidenceProfile.BASIC_1111: "EVID-JDL-GENERATOR-1111-001",
    JdlEvidenceProfile.BASIC_1000: "EVID-JDL-GENERATOR-1000-001",
    JdlEvidenceProfile.SUBACCOUNT_1000: (
        "EVID-JDL-GENERATOR-1000-SUBACCOUNT-001"
    ),
    JdlEvidenceProfile.DEPARTMENT_1111: (
        "EVID-JDL-GENERATOR-1111-DEPARTMENT-001"
    ),
    JdlEvidenceProfile.TAX_INCLUDED_1111: (
        "EVID-JDL-GENERATOR-1111-TAX-INCLUSIVE-001"
    ),
    JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111: (
        "EVID-JDL-MF-TAX-PURCHASE-10-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_PURCHASE_REDUCED_8_INCLUDED_1111: (
        "EVID-JDL-MF-TAX-PURCHASE-REDUCED-8-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_SALES_10_INCLUDED_1111: (
        "EVID-JDL-TAX-SALES-10-INCLUSIVE-HAND-001"
    ),
    JdlEvidenceProfile.TAX_SALES_10_SUBACCOUNT_INCLUDED_1111: (
        "EVID-JDL-MF-TAX-SALES-10-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_SALES_REDUCED_8_SUBACCOUNT_INCLUDED_1111: (
        "EVID-JDL-MF-TAX-SALES-REDUCED-8-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_NON_TAXABLE_PURCHASE_SUBACCOUNT_INCLUDED_1111: (
        "EVID-JDL-MF-TAX-NONTAXABLE-PURCHASE-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_NON_TAXABLE_SALES_SUBACCOUNT_INCLUDED_1111: (
        "EVID-JDL-MF-TAX-NONTAXABLE-SALES-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_OUT_OF_SCOPE_SUBACCOUNT_INCLUDED_1111: (
        "EVID-JDL-MF-TAX-OUT-OF-SCOPE-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_INCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111: (
        "EVID-JDL-TAX-INCLUDED-MULTIGROUP-0003-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_INCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111: (
        "EVID-JDL-TAX-INCLUDED-SIMPLIFIED-0008-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_EXCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111: (
        "EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE: (
        "EVID-MF-JDL-35-5-SIMPLIFIED-2D1C-PURCHASE-0004-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_EXCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111: (
        "EVID-MF-JDL-35-5-INDIVIDUAL-0007-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.TAX_EXCLUDED_1111: (
        "EVID-JDL-GENERATOR-1111-TAX-EXCLUSIVE-001"
    ),
    JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111: (
        "EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-BATCH-001"
    ),
    JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111: (
        "EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-BATCH-001"
    ),
    JdlEvidenceProfile.MF_SALES10_EXCLUDED_PROPORTIONAL_1111: (
        "EVID-MF-JDL-35-5-SALES10-1111-6121-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111: (
        "EVID-MF-JDL-35-5-NONPUR-8571-3181-SUB0001-001"
    ),
    JdlEvidenceProfile.MF_NONSALE_PROPORTIONAL_1111: (
        "EVID-MF-JDL-35-5-NONSALE-1311-SUB0002-9111-001"
    ),
    JdlEvidenceProfile.MF_REDUCED8_PURCHASE_EXCLUDED_PROPORTIONAL_1111: (
        "EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.MF_REDUCED8_SALES_EXCLUDED_PROPORTIONAL_1111: (
        "EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.MF_EXPORT_SALES_PROPORTIONAL_1111: (
        "EVID-MF-JDL-35-5-MIXED-SALES-EXPORT-0009-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.COMPOUND_1D3C: (
        "EVID-JDL-GENERATOR-COMPOUND-1110-1100-1101-001"
    ),
    JdlEvidenceProfile.COMPOUND_1D3C_LINE_DESCRIPTIONS: (
        "EVID-JDL-COMPOUND-PER-ROW-DESCRIPTION-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.COMPOUND_2D2C_LINE_DESCRIPTIONS: (
        "EVID-JDL-COMPOUND-2D2C-PER-ROW-DESCRIPTION-001"
    ),
    JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE: (
        "EVID-JDL-COMPOUND-2D2C-PURCHASE-10-TAXABLE-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT: (
        "EVID-JDL-COMPOUND-2D2C-PURCHASE-10-TAXABLE-"
        "NO-SUBACCOUNT-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL: (
        "EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P01-2D2C-PURCHASE-10-001"
    ),
    JdlEvidenceProfile.MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL: (
        "EVID-MF-JDL-35-5-1D2C-REAL-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL: (
        "MF-JDL-35-5-TAX-EXCLUDED-PROPORTIONAL-CAPABILITY-COMPOSITION-V1"
    ),
    JdlEvidenceProfile.SCOPED_COMPOSED_TAX_EXCLUDED_PROPORTIONAL: (
        scoped_evidence.SCOPED_ROUTE_ID
    ),
    JdlEvidenceProfile.MF_OUTPUR_COMPOUND_4D6C: OUTPUR_SHAPE_EVIDENCE_IDS[(4, 6)],
    JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D7C: OUTPUR_SHAPE_EVIDENCE_IDS[(5, 7)],
    JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D8C: OUTPUR_SHAPE_EVIDENCE_IDS[(5, 8)],
    JdlEvidenceProfile.COMPOUND_2D1C_LINE_DESCRIPTIONS: (
        "EVID-JDL-COMPOUND-2D1C-PER-ROW-DESCRIPTION-001"
    ),
    JdlEvidenceProfile.COMPOUND_2D3C_LINE_DESCRIPTIONS: (
        "EVID-JDL-COMPOUND-2D3C-PER-ROW-DESCRIPTION-001"
    ),
    JdlEvidenceProfile.COMPOUND_4D6C_LINE_DESCRIPTIONS: (
        "EVID-JDL-COMPOUND-4D6C-PER-ROW-DESCRIPTION-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.COMPOUND_5D7C_LINE_DESCRIPTIONS: (
        "EVID-JDL-COMPOUND-5D7C-PER-ROW-DESCRIPTION-ROUNDTRIP-001"
    ),
    JdlEvidenceProfile.COMPOUND_5D8C_LINE_DESCRIPTIONS: (
        "EVID-JDL-COMPOUND-5D8C-PER-ROW-DESCRIPTION-ROUNDTRIP-001"
    ),
}
# Content identity of the real 1D2C journal behind EVID-MF-JDL-35-5-1D2C-...
# (file-name independent; the legacy id-hash was 6099ad2a…).
MF_1D2C_JOURNAL_IDENTITY = (
    "7580a0c6ea5bc10d613fa7c456702963a861da25f93839fa7037149b98c16047"
)
MULTIGROUP_EVIDENCE_ID = "EVID-JDL-GENERATOR-MULTIGROUP-SIMPLE-COMPOUND-001"
SIMPLE_PLUS_SIMPLE_EVIDENCE_ID = "EVID-JDL-SIMPLE-PLUS-SIMPLE-RUNTIME-001"
MIXED_BATCH_EVIDENCE_ID = "EVID-JDL-MIXED-BATCH-RUNTIME-001"
SIX_TAX_BATCH_EVIDENCE_ID = "EVID-JDL-MF-SIX-TAX-BATCH-FORMAL-E2E-001"
MF_TAX_EXCLUDED_PROPORTIONAL_13_SEQUENCE = (
    JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL,
    JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111,
    *(JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111 for _ in range(3)),
    JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111,
    *(JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111 for _ in range(4)),
)
MF_OUTPUR_COMPOUND_11_SEQUENCE = (
    *(JdlEvidenceProfile.MF_OUTPUR_COMPOUND_4D6C for _ in range(5)),
    JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D7C,
    *(JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D8C for _ in range(5)),
)
MF_OUTPUR_COMPOUND_PROFILES = {
    JdlEvidenceProfile.MF_OUTPUR_COMPOUND_4D6C: (4, 6),
    JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D7C: (5, 7),
    JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D8C: (5, 8),
}
MF_TAX_EXCLUDED_PROPORTIONAL_FAMILY = frozenset({
    JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_SALES10_EXCLUDED_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_NONSALE_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_REDUCED8_PURCHASE_EXCLUDED_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_REDUCED8_SALES_EXCLUDED_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_EXPORT_SALES_PROPORTIONAL_1111,
    JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL,
    JdlEvidenceProfile.MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL,
    JdlEvidenceProfile.MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL,
    JdlEvidenceProfile.SCOPED_COMPOSED_TAX_EXCLUDED_PROPORTIONAL,
    *MF_OUTPUR_COMPOUND_PROFILES,
})
MIXED_BATCH_PROFILE_SEQUENCE = (
    JdlEvidenceProfile.BASIC_1111,
    JdlEvidenceProfile.BASIC_1111,
    JdlEvidenceProfile.COMPOUND_1D3C,
    JdlEvidenceProfile.COMPOUND_1D3C,
    JdlEvidenceProfile.BASIC_1111,
    JdlEvidenceProfile.COMPOUND_1D3C,
    JdlEvidenceProfile.BASIC_1111,
    JdlEvidenceProfile.BASIC_1111,
    JdlEvidenceProfile.COMPOUND_1D3C,
    JdlEvidenceProfile.BASIC_1111,
    JdlEvidenceProfile.COMPOUND_1D3C,
    JdlEvidenceProfile.BASIC_1111,
)
# 税込経理の会社でも、JDL の CSV 取込は仕訳（group）を1件ずつ独立に受け付ける。税区分と日付を混ぜた
# 28 仕訳が1ファイルで入り、書き出しで同じ値に戻った（tests/evidence/jdl_taxincl_multigroup、0003、2026-12-06）。
TAX_INCLUDED_MULTIGROUP_EVIDENCE_ID = "EVID-JDL-TAX-INCLUDED-MULTIGROUP-0003-ROUNDTRIP-001"
# 税込・原則・個別（0003）の貸方 非課税売上（課区 非売上、税区・方法・税は空欄）。9111・9251 の補助なし 1対1 で一致
# （2026-12-10、Reo の例外決定で1回だけ。tests/evidence/mf_jdl_batch_20261209/b_0003_nontaxable_sales）。
# 科目は変換の流れの側で 9111・9251 に絞る
TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID = "EVID-MF-JDL-35-5-NONSALE-0003-ROUNDTRIP-001"
# 簡易課税・税込（0008、第一種）で売一種〜売六種・仕入・非課税・対象外の 34 仕訳が入り書き出しで一致
TAX_INCLUDED_SIMPLIFIED_EVIDENCE_ID = "EVID-JDL-TAX-INCLUDED-SIMPLIFIED-0008-ROUNDTRIP-001"
TAX_INCLUDED_FAMILY = frozenset({
    JdlEvidenceProfile.TAX_INCLUDED_1111,
    JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_PURCHASE_REDUCED_8_INCLUDED_1111,
    JdlEvidenceProfile.TAX_SALES_10_INCLUDED_1111,
    JdlEvidenceProfile.TAX_SALES_10_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_SALES_REDUCED_8_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_NON_TAXABLE_PURCHASE_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_NON_TAXABLE_SALES_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_OUT_OF_SCOPE_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_INCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111,
    JdlEvidenceProfile.TAX_INCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111,
})
# 税込・補助なしの 1対1 で、実機往復で一致した (税のある側, 課区, 税区)。None は両側とも税の空欄（対象外）。
# 0003（原則・税込・個別、TIM 28件）と 0008（簡易・税込・第一種、TIS 34件）。科目は 8661・1111・6121、補助なし。
# 0003 の 非売上 は 9111・9251（TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID）
TAX_INCLUDED_STANDARD_INDIVIDUAL_LITERALS = frozenset({
    (Side.DEBIT, "仕　入", "10%"),
    (Side.DEBIT, "仕　入", "軽減8%"),
    (Side.CREDIT, "売　上", "10%"),
    (Side.CREDIT, "売　上", "軽減8%"),
    (Side.DEBIT, "非仕入", ""),
    (Side.CREDIT, "非売上", ""),
    None,
})
TAX_INCLUDED_SIMPLIFIED_LITERALS = frozenset({
    (Side.DEBIT, "仕　入", "10%"),
    (Side.DEBIT, "仕　入", "軽減8%"),
    *((Side.CREDIT, f"売{kanji}種", rate) for kanji in "一二三四五六" for rate in ("10%", "軽減8%")),
    (Side.DEBIT, "非仕入", ""),
    (Side.CREDIT, "非売上", ""),
    None,
})
# 税抜・簡易（0004、第五種・切捨て）で、補助なしの 1対1 8仕訳が入り書き出しで一致（Reo の例外決定で1回だけ）。
# 税のある側, 課区, 税区, 税入力方法。売上は仕訳ごとの事業区分（売五種・売二種で一致。JDL は売一種〜売六種を受け付ける）
TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID = "EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001"
TAX_EXCLUDED_SIMPLIFIED_LITERALS = {
    (Side.DEBIT, "仕　入", "10%"): "内税",
    (Side.DEBIT, "仕　入", "軽減8%"): "内税",
    **{(Side.CREDIT, f"売{kanji}種", rate): "外税" for kanji in "一二三四五六" for rate in ("10%", "軽減8%")},
    (Side.DEBIT, "非仕入", ""): "",
    (Side.CREDIT, "非売上", ""): "",
}


# 税抜・原則・個別対応（0007、切捨て）で、補助なしの 1対1 10仕訳が入り書き出しで一致（2026-12-13、Reo の
# 「足りないエビデンスは全部」の指示で1回だけ。tests/evidence/mf_jdl_individual_0007_t1）。
# 用途区分は課区そのもの（仕　入＝課税売上対応 / 仕共通＝共通対応 / 仕非売＝非課税売上対応）で、MF の税区分名から写す
TAX_EXCLUDED_INDIVIDUAL_EVIDENCE_ID = "EVID-MF-JDL-35-5-INDIVIDUAL-0007-ROUNDTRIP-001"
TAX_EXCLUDED_INDIVIDUAL_LITERALS = {
    **{(Side.DEBIT, scope, rate): "内税" for scope in ("仕　入", "仕共通", "仕非売") for rate in ("10%", "軽減8%")},
    (Side.CREDIT, "売　上", "10%"): "外税",
    (Side.DEBIT, "非仕入", ""): "",
    (Side.CREDIT, "非売上", ""): "",
}


def individual_excluded_context(context: JdlTargetContext) -> bool:
    """税抜・原則・個別対応の会社（0007 実機確認の範囲）.

    端数処理は会社では絞らない。消費税に端数が出る仕訳だけ、切捨ての会社に限る（0004 と同じく経路を選ぶときに見る）。"""
    return bool(
        context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
        and context.standard_taxation_confirmed
        and context.effective_taxation_method is JdlTaxationMethod.STANDARD
        and context.effective_input_tax_credit_method is JdlInputTaxCreditMethod.INDIVIDUAL
    )


def simplified_excluded_context(context: JdlTargetContext) -> bool:
    """簡易課税・税抜で、主たる事業区分まで確かめた会社（0004 実機確認の範囲）."""
    return bool(
        context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
        and context.effective_taxation_method is JdlTaxationMethod.SIMPLIFIED
        and context.simplified_business_category is not None
    )


def _scope_matches(actual: object, expected: str | frozenset[str]) -> bool:
    return actual in expected if isinstance(expected, frozenset) else actual == expected


def included_sales_scope(context: JdlTargetContext) -> str:
    """税込の売上の課区.

    原則課税の会社は「売　上」。0003（原則・税込）と 0002・会社A（原則・税抜）では「売一種」がファイルごと
    拒否された（黙って変わるのではなく、取込が止まる）。以前「売一種」が通った確認は、記録上は原則課税だが、
    JDL の新規作成の初期値（簡易・第一種・税込）のままだった可能性がある。
    簡易課税・税込の会社は主たる事業区分の「売N種」（0008 実機: 売一種〜売六種は仕訳ごとに通り、「売　上」は
    拒否）。どちらでもない（未確認）ときは従来の「売一種」。
    """
    if context.effective_taxation_method is JdlTaxationMethod.STANDARD:
        return TAX_SCOPE_SALES_STANDARD
    if simplified_included_context(context):
        return SIMPLIFIED_SALES_SCOPES[context.simplified_business_category]
    return TAX_SCOPE_SALES


SIMPLIFIED_SALES_SCOPES = {
    category: f"売{kanji}種"
    for category, kanji in zip(JdlSimplifiedBusinessCategory, "一二三四五六")
}


def simplified_included_context(context: JdlTargetContext) -> bool:
    """簡易課税・税込で、主たる事業区分まで確かめた会社（0008 実機確認の範囲）."""
    return bool(
        context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED
        and context.effective_taxation_method is JdlTaxationMethod.SIMPLIFIED
        and context.simplified_business_category is not None
    )


def accepted_included_sales_scopes(context: JdlTargetContext) -> frozenset[str]:
    """書き出し前のチェックで受け付ける税込の売上の課区。簡易課税は仕訳ごとの事業区分（売一種〜売六種）を受け付ける."""
    if simplified_included_context(context):
        return frozenset(SIMPLIFIED_SALES_SCOPES.values())
    return frozenset({included_sales_scope(context)})


SIX_TAX_BATCH_PROFILE_SEQUENCE = (
    JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_SALES_10_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_PURCHASE_REDUCED_8_INCLUDED_1111,
    JdlEvidenceProfile.TAX_SALES_REDUCED_8_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_NON_TAXABLE_PURCHASE_SUBACCOUNT_INCLUDED_1111,
    JdlEvidenceProfile.TAX_OUT_OF_SCOPE_SUBACCOUNT_INCLUDED_1111,
)


class JdlOutputBlockedError(ValueError):
    def __init__(self, results: Sequence[ValidationResult]) -> None:
        self.validation_results = tuple(results)
        super().__init__("JDL output was blocked by evidence preflight")


@dataclass(frozen=True)
class JdlPreflightResult:
    plan: JdlOutputPlan | None
    validation_results: tuple[ValidationResult, ...]

    @property
    def supported(self) -> bool:
        return self.plan is not None and not self.validation_results


class JdlOutputPreflight:
    def __init__(
        self,
        context: JdlTargetContext,
        *,
        probe_pending_shapes: frozenset[tuple[int, int, int]] = frozenset(),
    ) -> None:
        self.context = context
        # NOT_FOR_PRODUCTION probe generation only: extra physical-row shapes.
        self.probe_pending_shapes = probe_pending_shapes

    def evaluate(
        self,
        entries: Sequence[JournalEntry],
        profile: FormatProfile,
    ) -> JdlPreflightResult:
        errors: list[ValidationResult] = []
        self._validate_profile(profile, errors)
        self._validate_context(errors)
        if not entries:
            errors.append(self._error("JDL-OUT-EMPTY", "仕訳がありません。", "entries"))

        rows: list[JdlOutputRow] = []
        profiles: list[JdlEvidenceProfile] = []
        self._closing_dates: set[str] = set()
        for entry in entries:
            if not self._closing_date_valid(entry, errors):
                continue
            evidence = self._profile_for_entry(entry, errors)
            if evidence is None:
                continue
            profiles.append(evidence)
            rows.extend(self._rows_for_entry(entry, evidence, errors))

        if profiles:
            self._validate_file_combination(entries, tuple(profiles), errors)
        if not errors:
            self._validate_serializable_rows(rows, errors)
        if errors:
            return JdlPreflightResult(None, tuple(errors))
        return JdlPreflightResult(
            JdlOutputPlan(tuple(rows), tuple(profiles), len(entries)),
            (),
        )

    def _closing_date_valid(self, entry: JournalEntry, errors: list[ValidationResult]) -> bool:
        """A closing-period date (JDL month 13) only with a valid closing mark in the Evidence scope."""
        from accounting_converter.application import closing_entries

        try:
            text = closing_entries.output_date(entry, self.context)
        except ValueError:
            errors.append(self._error("JDL-OUT-CLOSING-DATE", "決算整理仕訳の日付は実機Evidenceの範囲でだけ出力できます。",
                                      "journal_date", entry))
            return False
        if text is not None:
            self._closing_dates.add(text)
        return True

    def _journal_date(self, entry: JournalEntry) -> str:
        from accounting_converter.application import closing_entries

        return closing_entries.output_date(entry, self.context) or entry.date.strftime("%Y%m%d")

    def _validate_profile(
        self,
        profile: FormatProfile,
        errors: list[ValidationResult],
    ) -> None:
        expected = ("JDL", "JDL IBEX 出納帳", "35.5", JDL_OUTPUT_FORMAT_ID, "cp932")
        actual = (
            profile.software,
            profile.product,
            profile.version,
            profile.format_id,
            profile.encoding.lower(),
        )
        if actual != expected:
            errors.append(
                self._error(
                    "JDL-OUT-FORMAT-IDENTITY",
                    "JDL出力profileが検証済みidentityと一致しません。",
                    "output_profile",
                )
            )

    def _validate_context(self, errors: list[ValidationResult]) -> None:
        if self.context.product != "JDL IBEX 出納帳" or self.context.version != "35.5":
            errors.append(
                self._error(
                    "JDL-OUT-TARGET-IDENTITY",
                    "取込先JDL製品またはversionが検証済み対象と一致しません。",
                    "target_identity",
                )
            )
        if not self.context.no_fuzzy_matching or not self.context.no_automatic_replacement:
            errors.append(
                self._error(
                    "JDL-OUT-EXACT-MAPPING-REQUIRED",
                    "fuzzy mappingまたは自動置換は使用できません。",
                    "mapping_policy",
                )
            )
        for item in self.context.subaccounts:
            if (
                not item.target_master_code
                or not item.output_code
                or not item.output_name
                or not item.output_representation_confirmed
            ):
                errors.append(
                    self._error(
                        "JDL-OUT-SUBACCOUNT-IDENTITY",
                        "補助科目のtarget masterと出力表現を明示してください。",
                        "sub_account",
                    )
                )
        for item in self.context.departments:
            if (
                item.target_master_code != item.output_code
                or not item.output_name
            ):
                errors.append(
                    self._error(
                        "JDL-OUT-DEPARTMENT-IDENTITY",
                        "部門codeは確認済みtarget masterと完全一致する必要があります。",
                        "department",
                    )
                )

    def _profile_for_entry(
        self,
        entry: JournalEntry,
        errors: list[ValidationResult],
    ) -> JdlEvidenceProfile | None:
        raw = entry.metadata.get(JDL_OUTPUT_METADATA_KEY)
        try:
            return JdlEvidenceProfile(raw)
        except (TypeError, ValueError):
            errors.append(
                self._error(
                    "JDL-OUT-EVIDENCE-PROFILE",
                    "検証済みJDL Evidence profileが明示されていません。",
                    "evidence_profile",
                    entry,
                )
            )
            return None

    def _rows_for_entry(
        self,
        entry: JournalEntry,
        evidence: JdlEvidenceProfile,
        errors: list[ValidationResult],
    ) -> list[JdlOutputRow]:
        if not self._within_voucher_row_limit(entry, errors):
            return []
        if evidence is JdlEvidenceProfile.SCOPED_COMPOSED_TAX_EXCLUDED_PROPORTIONAL:
            return self._scoped_rows(entry, errors)
        if evidence in {
            JdlEvidenceProfile.COMPOUND_1D3C,
            JdlEvidenceProfile.COMPOUND_1D3C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_2D2C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE,
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT,
            JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL,
            JdlEvidenceProfile.MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL,
            JdlEvidenceProfile.MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL,
            *MF_OUTPUR_COMPOUND_PROFILES,
            JdlEvidenceProfile.MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE,
            JdlEvidenceProfile.COMPOUND_2D1C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_2D3C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_4D6C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_5D7C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_5D8C_LINE_DESCRIPTIONS,
        }:
            return self._compound_rows(entry, evidence, errors)
        if not entry.is_balanced():
            errors.append(self._error("JDL-OUT-BALANCE", "仕訳が貸借一致しません。", "amount", entry))
            return []
        if entry.description is not None and not jdl_description_fits(entry.description):
            errors.append(self._error("JDL-OUT-DESCRIPTION-LENGTH", "摘要がJDLで保持できる長さ（32文字、または確認済みの文字でCP932 64バイト）を超えています。", "description", entry))
            return []
        if entry.description is not None and jdl_replaced_characters(entry.description):
            errors.append(self._replaced_character_error(entry, entry.description))
            return []
        return self._simple_rows(entry, evidence, errors)

    def _within_voucher_row_limit(self, entry: JournalEntry, errors: list[ValidationResult]) -> bool:
        """JDL rejects a voucher longer than the company's 振替伝票入力行数 (also at CSV Import).

        Checked only when the Human has confirmed the company setting; an
        unconfirmed limit leaves every existing profile exactly as before."""
        limit = self.context.voucher_row_limit
        if limit is None:
            return True
        if scoped_evidence.scope_state(self.context) is scoped_evidence.ScopeState.VOUCHER_ROW_LIMIT_SETTING_UNVERIFIED:
            # The company matches the verified JDL settings except this 振替伝票入力行数 (e.g. 64), which no real
            # JDL round has proven: nothing of this company is written, whatever profile the journal has.
            errors.append(self._error(
                "JDL-OUT-VOUCHER-ROW-LIMIT-SETTING",
                f"振替伝票入力行数（{limit}行以内）はJDL実機で未確認の設定です。",
                "journal_structure",
                entry,
            ))
            return False
        rows = journal_physical_rows(entry)
        count = scoped_evidence.counted_rows(rows, limit) if rows is not None else len(entry.lines)
        if count > limit:
            errors.append(self._error(
                "JDL-OUT-VOUCHER-ROW-LIMIT",
                "仕訳の行数が会社設定の振替伝票入力行数を超えています。",
                "journal_structure",
                entry,
            ))
            return False
        if (scoped_evidence.scope_state(self.context) is scoped_evidence.ScopeState.IN_SCOPE
                and not scoped_evidence.carries(limit, "SUBACCOUNT")
                and any(line.sub_account for line in entry.lines)):
            # Verified row setting other than 16 whose round did not re-observe a JDL subaccount.
            errors.append(self._error(
                "JDL-OUT-VOUCHER-ROW-LIMIT-SUBACCOUNT",
                f"振替伝票入力行数（{limit}行以内）の設定では、補助科目の出力をJDL実機で確認していません。",
                "sub_account",
                entry,
            ))
            return False
        return True

    def _scoped_rows(self, entry: JournalEntry, errors: list[ValidationResult]) -> list[JdlOutputRow]:
        """Rows of a journal composed from the campaign Evidence (exact company scope only)."""
        if scoped_evidence.scope_state(self.context) is not scoped_evidence.ScopeState.IN_SCOPE:
            errors.append(self._error(
                "JDL-OUT-SCOPED-CONTEXT",
                "実機確認済みの会社設定（端数処理・振替伝票入力行数・税処理）と一致しません。",
                "tax_processing", entry,
            ))
            return []
        rows = journal_physical_rows(entry)
        if rows is None:
            errors.append(self._error(
                "JDL-OUT-COMPOUND-DESCRIPTION", "検証済み物理行に対応する摘要を一意に保持できません。", "description", entry))
            return []
        if not entry.is_balanced():
            errors.append(self._error("JDL-OUT-BALANCE", "仕訳が貸借一致しません。", "amount", entry))
            return []
        if has_counterparty(entry):
            errors.append(self._error("JDL-OUT-SCOPED-FEATURE", "取引先情報は実機確認済みの範囲にありません。", "journal_structure", entry))
        for line in entry.lines:
            self._validate_account(line, entry, errors)
            self._validate_amount(line.amount, entry, errors)
            self._validate_optional_subaccount(line, entry, errors)
            if line.department:
                errors.append(self._error("JDL-OUT-TAX-COMBINATION", "検証済み税profileに部門を併用できません。", "evidence_profile", entry))
            if self.context.parent_has_subaccounts(name=line.account) and not line.sub_account:
                errors.append(self._error(
                    "JDL-OUT-TARGET-SUBACCOUNT-REQUIRED",
                    "取込先科目には補助科目が設定されているため、確認済み補助が必要です。", "sub_account", entry))
        row_cells = []
        for row in rows:
            pair = []
            for line in (row.debit, row.credit):
                pair.append(self._scoped_cell(line, entry, errors) if line is not None else "-")
            row_cells.append(tuple(pair))
        if errors:
            return []
        gaps = scoped_evidence.placement_gaps(scoped_evidence.layout_of(rows), row_cells, self.context.voucher_row_limit)
        if gaps:
            errors.append(self._error(
                "JDL-OUT-SCOPED-LAYOUT", "仕訳の構造・税の配置が実機で確認済みの範囲と一致しません。", "journal_structure", entry))
            return []
        for row in rows:
            description = row.description
            try:
                description.encode("cp932")
            except UnicodeEncodeError:
                errors.append(self._error("JDL-OUT-DESCRIPTION-ENCODING", "摘要をCP932で表現できません。", "description", entry))
                return []
            if not jdl_description_fits(description):
                errors.append(self._error("JDL-OUT-DESCRIPTION-LENGTH", "摘要がJDLで保持できる長さ（32文字、または確認済みの文字でCP932 64バイト）を超えています。", "description", entry))
                return []
            if jdl_replaced_characters(description):
                errors.append(self._replaced_character_error(entry, description))
                return []
        if len(rows) == 1:
            flags = ("1111",)
        else:
            flags = ("1110", *("1100",) * (len(rows) - 2), "1101")
        return [
            self._row(flag, entry, row.debit, row.credit, row.description)
            for flag, row in zip(flags, rows, strict=True)
        ]

    def _scoped_cell(self, line: JournalLine, entry: JournalEntry, errors: list[ValidationResult]) -> str:
        """The verified JDL tax cell of one line; an error for anything not exactly observed."""
        info = line.tax_info
        if not self._nonempty_tax(info):
            return "NO"
        assert info is not None
        semantic = semantic_for_target(info.category or "", info.metadata.get("jdl_tax_scope") or "")
        cell = scoped_evidence.SEMANTIC_CELL.get(semantic.value) if semantic is not None else None
        literal = JDL_TAX_LITERALS.get(semantic) if semantic is not None else None
        if (
            cell is None or cell == "NO" or literal is None
            or (info.metadata.get("jdl_tax_input_method") or "") != literal.input_method
            or info.metadata.get("jdl_transaction_account")
        ):
            errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            return "?"
        if cell in scoped_evidence.NO_AMOUNT_CELLS:
            valid = info.tax_amount is None
        else:
            if info.tax_amount is None or info.tax_amount < 0 or info.tax_amount != info.tax_amount.to_integral_value():
                valid = False
            else:
                relation = scoped_evidence.relation_of(cell, line.amount, info.tax_amount)
                valid = relation is not None
                if valid:
                    # The relation type alone is not enough: re-check it was round-tripped
                    # on THIS account (same gate composition used; never trust the caller).
                    account = self._account_identity(line.account)
                    code = account.target_master_code if account else ""
                    if not scoped_evidence.relation_covers_account(
                            line.side.value, cell, relation, code, self.context.voucher_row_limit):
                        valid = False
        if not valid:
            errors.append(self._error(
                "JDL-OUT-TAX-AMOUNT-PATTERN", "明示消費税額が実機で保持を確認した関係と一致しません。", "tax", entry))
        return cell

    def _simple_rows(
        self,
        entry: JournalEntry,
        evidence: JdlEvidenceProfile,
        errors: list[ValidationResult],
    ) -> list[JdlOutputRow]:
        debit = [line for line in entry.lines if line.side is Side.DEBIT]
        credit = [line for line in entry.lines if line.side is Side.CREDIT]
        if len(debit) != 1 or len(credit) != 1:
            errors.append(self._error("JDL-OUT-SIMPLE-SHAPE", "単一仕訳は借貸各1行だけ対応します。", "journal_structure", entry))
            return []

        flag = "1000" if evidence in {
            JdlEvidenceProfile.BASIC_1000,
            JdlEvidenceProfile.SUBACCOUNT_1000,
        } else "1111"
        self._validate_feature_combination(debit[0], credit[0], evidence, entry, errors)
        if errors:
            return []
        return [self._row(flag, entry, debit[0], credit[0], entry.description or "")]

    def _compound_rows(
        self,
        entry: JournalEntry,
        evidence: JdlEvidenceProfile,
        errors: list[ValidationResult],
    ) -> list[JdlOutputRow]:
        debit = [line for line in entry.lines if line.side is Side.DEBIT]
        credit = [line for line in entry.lines if line.side is Side.CREDIT]
        line_description_profiles = {
            JdlEvidenceProfile.COMPOUND_1D3C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_2D2C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE,
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT,
            JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL,
            JdlEvidenceProfile.MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL,
            JdlEvidenceProfile.MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL,
            *MF_OUTPUR_COMPOUND_PROFILES,
            JdlEvidenceProfile.MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE,
            JdlEvidenceProfile.COMPOUND_2D1C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_2D3C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_4D6C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_5D7C_LINE_DESCRIPTIONS,
            JdlEvidenceProfile.COMPOUND_5D8C_LINE_DESCRIPTIONS,
        }
        expected_shapes = {
            JdlEvidenceProfile.COMPOUND_1D3C_LINE_DESCRIPTIONS: (1, 3, 3),
            JdlEvidenceProfile.COMPOUND_2D2C_LINE_DESCRIPTIONS: (2, 2, 2),
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE: (2, 2, 2),
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT: (2, 2, 2),
            JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL: (2, 2, 2),
            JdlEvidenceProfile.MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL: (1, 2, 2),
            **{profile: (*shape, sum(shape)) for profile, shape in MF_OUTPUR_COMPOUND_PROFILES.items()},
            JdlEvidenceProfile.COMPOUND_2D1C_LINE_DESCRIPTIONS: (2, 1, 2),
            JdlEvidenceProfile.MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE: (2, 1, 2),
            JdlEvidenceProfile.COMPOUND_2D3C_LINE_DESCRIPTIONS: (2, 3, 3),
            JdlEvidenceProfile.COMPOUND_4D6C_LINE_DESCRIPTIONS: (4, 6, 6),
            JdlEvidenceProfile.COMPOUND_5D7C_LINE_DESCRIPTIONS: (5, 7, 7),
            JdlEvidenceProfile.COMPOUND_5D8C_LINE_DESCRIPTIONS: (5, 8, 8),
        }
        if evidence is JdlEvidenceProfile.COMPOUND_1D3C:
            if len(debit) != 1 or len(credit) != 3 or len(entry.lines) != 4:
                errors.append(self._error("JDL-OUT-COMPOUND-SHAPE", "v0は検証済みの複合仕訳形状だけ対応します。", "journal_structure", entry))
                return []
            physical_rows = None
        else:
            physical_rows = jdl_row_description_rows(
                entry, additional_shapes=self.probe_pending_shapes
            )
            shape = (
                len(debit),
                len(credit),
                len(physical_rows) if physical_rows is not None else 0,
            )
            if physical_rows is None or (
                evidence in expected_shapes and shape != expected_shapes[evidence]
            ):
                errors.append(self._error("JDL-OUT-COMPOUND-SHAPE", "Evidence profileと複合仕訳形状が一致しません。", "journal_structure", entry))
                return []
        if not entry.is_balanced():
            errors.append(self._error("JDL-OUT-BALANCE", "複合仕訳がgroup単位で貸借一致しません。", "amount", entry))
            return []
        for line in entry.lines:
            self._validate_account(line, entry, errors)
            self._validate_amount(line.amount, entry, errors)
        if evidence is JdlEvidenceProfile.MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL:
            assert physical_rows is not None
            first, second = physical_rows
            accounts = tuple(self._account_identity(line.account) if line is not None else None
                             for line in (first.debit, first.credit, second.credit))
            target_signature = tuple(account.target_master_code if account else "" for account in accounts)
            last_subaccount = self._subaccount_identity(second.credit)
            if (
                stable_journal_identity(entry) != MF_1D2C_JOURNAL_IDENTITY
                or target_signature != ("7121", "3141", "3271")
                or first.debit is None or first.debit.sub_account
                or first.credit is None or first.credit.sub_account
                or second.debit is not None
                or last_subaccount is None or last_subaccount.target_master_code != "0002"
                or any(line.department for line in entry.lines)
                or has_counterparty(entry)
                or any(self._nonempty_tax(line.tax_info) for line in (first.credit, second.credit))
            ):
                errors.append(self._error(
                    "JDL-OUT-1D2C-EXACT-SCOPE", "1D2C仕訳が実機確認済みのexact範囲と一致しません。",
                    "evidence_profile", entry,
                ))
            else:
                self._validate_tax(
                    first.debit, first.credit, entry, included=False, errors=errors,
                    expected_credit_method="PROPORTIONAL",
                )
                self._validate_optional_subaccount(second.credit, entry, errors)
        elif evidence in MF_OUTPUR_COMPOUND_PROFILES:
            assert physical_rows is not None
            expected_shape = MF_OUTPUR_COMPOUND_PROFILES[evidence]
            actual_signature = tuple(
                (
                    line.side.value,
                    identity.target_master_code if identity else "",
                    subaccount.output_code if subaccount else "",
                )
                for line in entry.lines
                for identity, subaccount in ((self._account_identity(line.account), self._subaccount_identity(line)),)
            )
            if (
                self.context.tax_processing_mode is not JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
                or self.context.effective_taxation_method is not JdlTaxationMethod.STANDARD
                or self.context.effective_input_tax_credit_method is not JdlInputTaxCreditMethod.PROPORTIONAL
                or self.context.confirmation_state is not JdlContextConfirmationState.CONFIRMED
                or self.context.provenance is not JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT
                or actual_signature != outpur_target_signature(expected_shape)
                or any(line.tax_info or line.department for line in entry.lines)
                or has_counterparty(entry)
            ):
                errors.append(self._error(
                    "JDL-OUT-OUTPUR-EXACT-SCOPE",
                    "対象外仕入compoundの実機確認済み条件と一致しません。",
                    "evidence_profile", entry,
                ))
            for row in physical_rows:
                self._validate_optional_subaccount(row.debit, entry, errors)
                self._validate_optional_subaccount(row.credit, entry, errors)
        elif evidence is JdlEvidenceProfile.MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL:
            assert physical_rows is not None
            self._validate_excluded_proportional_context(entry, errors)
            for row in physical_rows:
                for line in (row.debit, row.credit):
                    if line is None:
                        continue
                    self._validate_excluded_line_literal(line, entry, errors)
                    self._validate_optional_subaccount(line, entry, errors)
        elif evidence is JdlEvidenceProfile.MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE:
            self._validate_excluded_simplified_purchase_2d1c(entry, errors)
        elif evidence is JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL:
            assert physical_rows is not None
            taxed_rows = tuple(
                row for row in physical_rows
                if row.debit is not None and self._nonempty_tax(row.debit.tax_info)
            )
            if len(taxed_rows) != 1 or taxed_rows[0].credit is None:
                errors.append(self._error("JDL-OUT-COMPOUND-TAX-ROW", "課税対象行がEvidenceと一致しません。", "tax", entry))
            else:
                self._validate_tax(
                    taxed_rows[0].debit, taxed_rows[0].credit, entry,
                    included=False, errors=errors,
                    allow_opposite_subaccount=True,
                    expected_credit_method="PROPORTIONAL",
                )
            for row in physical_rows:
                self._validate_optional_subaccount(row.debit, entry, errors)
                self._validate_optional_subaccount(row.credit, entry, errors)
        elif evidence in {
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE,
            JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT,
        }:
            assert physical_rows is not None
            first = physical_rows[0]
            if first.debit is None or first.credit is None:
                errors.append(self._error("JDL-OUT-COMPOUND-TAX-ROW", "課税対象の先頭行がEvidenceと一致しません。", "tax", entry))
                return []
            self._validate_tax(
                first.debit, first.credit, entry,
                included=True,
                errors=errors,
                allow_tax_side_subaccount=(
                    evidence
                    is JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE
                ),
            )
            if any(self._has_optional_features(line) for row in physical_rows[1:] for line in (row.debit, row.credit) if line is not None):
                errors.append(self._error("JDL-OUT-COMPOUND-TAX-EXTRA-FEATURE", "2行目に未検証featureがあります。", "journal_structure", entry))
        else:
            if any(self._has_optional_features(line) for line in entry.lines):
                errors.append(self._error("JDL-OUT-COMPOUND-FEATURE", "複合仕訳内の補助・部門・税は未対応です。", "journal_structure", entry))
            if self.context.tax_processing_mode is not JdlTaxProcessingMode.EXEMPT:
                errors.append(self._error("JDL-OUT-COMPOUND-TAX-MODE", "複合仕訳は免税profileだけ対応します。", "tax_processing", entry))
        if errors:
            return []
        if evidence in line_description_profiles:
            if physical_rows is None:
                errors.append(self._error(
                    "JDL-OUT-COMPOUND-DESCRIPTION",
                    "検証済み物理行に対応する摘要を一意に保持できません。",
                    "description",
                    entry,
                ))
                return []
            descriptions = tuple(row.description for row in physical_rows)
            for description in descriptions:
                try:
                    description.encode("cp932")
                except UnicodeEncodeError:
                    errors.append(self._error(
                        "JDL-OUT-DESCRIPTION-ENCODING",
                        "摘要をCP932で表現できません。",
                        "description",
                        entry,
                    ))
                    return []
                if not jdl_description_fits(description):
                    errors.append(self._error(
                        "JDL-OUT-DESCRIPTION-LENGTH",
                        "摘要がJDLで保持できる長さ（32文字、または確認済みの文字でCP932 64バイト）を超えています。",
                        "description",
                        entry,
                    ))
                    return []
        else:
            descriptions = (entry.description or "", "", "")
        flags = (
            ("1110", "1101")
            if len(descriptions) == 2
            else ("1110", *("1100",) * (len(descriptions) - 2), "1101")
        )
        rows: list[JdlOutputRow] = []
        if physical_rows is None:
            paired_rows = tuple(
                (debit[0] if index == 0 else None, credit_line)
                for index, credit_line in enumerate(credit)
            )
        else:
            paired_rows = tuple((row.debit, row.credit) for row in physical_rows)
        for index, (debit_line, credit_line) in enumerate(paired_rows):
            output_row = self._row(
                flags[index], entry, debit_line, credit_line, descriptions[index],
            )
            if evidence in MF_OUTPUR_COMPOUND_PROFILES:
                output_row = replace(
                    output_row,
                    debit_tax_amount="0" if debit_line is not None else "",
                    credit_tax_amount="0" if credit_line is not None else "",
                )
            rows.append(output_row)
        return rows

    def _validate_feature_combination(
        self,
        debit: JournalLine,
        credit: JournalLine,
        evidence: JdlEvidenceProfile,
        entry: JournalEntry,
        errors: list[ValidationResult],
    ) -> None:
        for line in (debit, credit):
            self._validate_account(line, entry, errors)
            self._validate_amount(line.amount, entry, errors)

        if evidence in {JdlEvidenceProfile.BASIC_1111, JdlEvidenceProfile.BASIC_1000}:
            if any(self._has_optional_features(line) for line in (debit, credit)):
                errors.append(self._error("JDL-OUT-BASIC-FEATURE", "basic profileに補助・部門・税を追加できません。", "evidence_profile", entry))
            self._require_tax_mode(JdlTaxProcessingMode.EXEMPT, entry, errors)
        elif evidence is JdlEvidenceProfile.SUBACCOUNT_1000:
            self._validate_subaccount(debit, credit, entry, errors)
        elif evidence is JdlEvidenceProfile.DEPARTMENT_1111:
            self._validate_department(debit, credit, entry, errors)
        elif evidence is JdlEvidenceProfile.TAX_INCLUDED_1111:
            self._validate_tax(debit, credit, entry, included=True, errors=errors)
        elif evidence is JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111:
            # 税のある側（借方 仕　入/10%/内税）の補助: EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001。
            # 補助は確認済みの master にあるものだけ（_validate_tax が見る）
            self._validate_tax(
                debit, credit, entry, included=False, errors=errors,
                allow_tax_side_subaccount=True,
                allow_opposite_subaccount=True,
                expected_credit_method="PROPORTIONAL",
            )
            self._validate_optional_subaccount(debit, entry, errors)
            self._validate_optional_subaccount(credit, entry, errors)
        elif evidence is JdlEvidenceProfile.MF_SALES10_EXCLUDED_PROPORTIONAL_1111:
            # 税のある側（貸方 売　上/10%/外税）の補助: EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001
            self._validate_tax(
                debit, credit, entry, included=False, errors=errors,
                allow_tax_side_subaccount=True,
                tax_side=Side.CREDIT,
                expected_scope=TAX_SCOPE_SALES_EXCLUDED,
                allow_opposite_subaccount=True,
                expected_credit_method="PROPORTIONAL",
                expected_input_method=TAX_INPUT_METHOD_EXTERNAL,
            )
            self._validate_optional_subaccount(debit, entry, errors)
        elif evidence is JdlEvidenceProfile.MF_REDUCED8_PURCHASE_EXCLUDED_PROPORTIONAL_1111:
            # EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001: 借方 仕　入/軽減8%/内税。
            # 税のある側の補助は EVID-MF-JDL-35-5-REDUCED8-SUBACCOUNT-8621-0002-ROUNDTRIP-001（8621-0001）。
            # どの科目で補助を許すかは変換の流れの側で絞る（8621 だけ）。ここでは master との一致を確かめる。
            self._validate_tax(
                debit, credit, entry, included=False, errors=errors,
                allow_tax_side_subaccount=True,
                expected_category=TAX_CATEGORY_REDUCED_EIGHT_PERCENT,
                expected_reduced_rate=True,
                allow_opposite_subaccount=True,
                expected_credit_method="PROPORTIONAL",
            )
            self._validate_optional_subaccount(credit, entry, errors)
        elif evidence is JdlEvidenceProfile.MF_REDUCED8_SALES_EXCLUDED_PROPORTIONAL_1111:
            # 同じ往復: 貸方 売　上/軽減8%/外税（補助なしの 9251、補助つきの 6121-0001）
            self._validate_tax(
                debit, credit, entry, included=False, errors=errors,
                allow_tax_side_subaccount=True,
                tax_side=Side.CREDIT,
                expected_scope=TAX_SCOPE_SALES_EXCLUDED,
                expected_category=TAX_CATEGORY_REDUCED_EIGHT_PERCENT,
                expected_reduced_rate=True,
                allow_opposite_subaccount=True,
                expected_credit_method="PROPORTIONAL",
                expected_input_method=TAX_INPUT_METHOD_EXTERNAL,
            )
            self._validate_optional_subaccount(debit, entry, errors)
        elif evidence in {
            JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111,
            JdlEvidenceProfile.MF_NONSALE_PROPORTIONAL_1111,
        }:
            self._validate_non_taxable_proportional(
                debit, credit, entry, errors,
                tax_side=(
                    Side.DEBIT
                    if evidence is JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111
                    else Side.CREDIT
                ),
                expected_scope=(
                    TAX_SCOPE_NON_TAXABLE_PURCHASE
                    if evidence is JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111
                    else TAX_SCOPE_NON_TAXABLE_SALES
                ),
            )
        elif evidence is JdlEvidenceProfile.MF_EXPORT_SALES_PROPORTIONAL_1111:
            # 0009 #3: 貸方 課区「輸出売」・税区と税入力方法は空欄・消費税 0、借方は税なし
            # （科目 6121・補助なし・1対1・取引先なしは組み立ての検査 compose_capabilities が見る）
            self._require_tax_mode(JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED, entry, errors)
            if (
                not self.context.standard_taxation_confirmed
                or self.context.effective_input_tax_credit_method.value != "PROPORTIONAL"
            ):
                errors.append(self._error("JDL-OUT-TAX-COMPANY-PROFILE", "一括比例配分方式の確認が必要です。", "tax_processing", entry))
            info = credit.tax_info
            if (
                info is None
                or info.category
                or not _scope_matches(info.metadata.get("jdl_tax_scope"), TAX_SCOPE_EXPORT_SALES)
                or info.metadata.get("jdl_tax_input_method")
                or info.tax_amount != Decimal("0")
                or info.rate is not None
                or info.reduced_rate is True
                or info.metadata.get("jdl_transaction_account")
                or debit.department or credit.department
            ):
                errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            if self._nonempty_tax(debit.tax_info):
                errors.append(self._error("JDL-OUT-OPPOSITE-TAX", "Evidence対象外sideの課税値は使用できません。", "tax", entry))
            self._validate_optional_subaccount(debit, entry, errors)
            self._validate_optional_subaccount(credit, entry, errors)
        elif evidence is JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111:
            self._require_tax_mode(JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED, entry, errors)
            if self.context.effective_input_tax_credit_method.value != "PROPORTIONAL":
                errors.append(self._error("JDL-OUT-TAX-COMPANY-PROFILE", "一括比例配分方式の確認が必要です。", "tax_processing", entry))
            if self._nonempty_tax(debit.tax_info) or self._nonempty_tax(credit.tax_info):
                errors.append(self._error("JDL-OUT-OPPOSITE-TAX", "対象外mapping後の税fieldはblankである必要があります。", "tax", entry))
            self._validate_optional_subaccount(debit, entry, errors)
            self._validate_optional_subaccount(credit, entry, errors)
        elif evidence is JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                allow_tax_side_subaccount=True,
            )
        elif evidence is JdlEvidenceProfile.TAX_PURCHASE_REDUCED_8_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                expected_category=TAX_CATEGORY_REDUCED_EIGHT_PERCENT,
                expected_reduced_rate=True,
                allow_tax_side_subaccount=True,
            )
        elif evidence is JdlEvidenceProfile.TAX_SALES_10_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                tax_side=Side.CREDIT,
                expected_scope=self._included_sales_scope(),
            )
        elif evidence is JdlEvidenceProfile.TAX_SALES_10_SUBACCOUNT_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                tax_side=Side.CREDIT,
                expected_scope=self._included_sales_scope(),
                allow_tax_side_subaccount=True,
            )
        elif evidence is JdlEvidenceProfile.TAX_SALES_REDUCED_8_SUBACCOUNT_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                tax_side=Side.CREDIT,
                expected_scope=self._included_sales_scope(),
                expected_category=TAX_CATEGORY_REDUCED_EIGHT_PERCENT,
                expected_reduced_rate=True,
                allow_tax_side_subaccount=True,
            )
        elif evidence is JdlEvidenceProfile.TAX_NON_TAXABLE_PURCHASE_SUBACCOUNT_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                expected_scope=TAX_SCOPE_NON_TAXABLE_PURCHASE,
                expected_category="",
                allow_tax_side_subaccount=True,
            )
        elif evidence is JdlEvidenceProfile.TAX_NON_TAXABLE_SALES_SUBACCOUNT_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                tax_side=Side.CREDIT,
                expected_scope=TAX_SCOPE_NON_TAXABLE_SALES,
                expected_category="",
                allow_tax_side_subaccount=True,
                expected_mapping_evidence_id="EVID-JDL-MF-TAX-NONTAXABLE-SALES-SUBACCOUNT-ROUNDTRIP-001",
            )
        elif evidence is JdlEvidenceProfile.TAX_OUT_OF_SCOPE_SUBACCOUNT_INCLUDED_1111:
            self._validate_tax(
                debit,
                credit,
                entry,
                included=True,
                errors=errors,
                expected_scope="",
                expected_category="",
                allow_tax_side_subaccount=True,
                expected_mapping_evidence_id="EVID-JDL-MF-TAX-OUT-OF-SCOPE-SUBACCOUNT-ROUNDTRIP-001",
            )
        elif evidence in {
            JdlEvidenceProfile.TAX_INCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111,
            JdlEvidenceProfile.TAX_INCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111,
        }:
            self._validate_included_no_subaccount(
                debit, credit, entry, errors,
                simplified=evidence is JdlEvidenceProfile.TAX_INCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111,
            )
        elif evidence is JdlEvidenceProfile.TAX_EXCLUDED_1111:
            self._validate_tax(debit, credit, entry, included=False, errors=errors)
        elif evidence is JdlEvidenceProfile.TAX_EXCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111:
            self._validate_excluded_simplified_no_subaccount(debit, credit, entry, errors)
        elif evidence is JdlEvidenceProfile.TAX_EXCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111:
            self._validate_excluded_simplified_no_subaccount(debit, credit, entry, errors, individual=True)

    def _validate_excluded_simplified_no_subaccount(
        self,
        debit: JournalLine,
        credit: JournalLine,
        entry: JournalEntry,
        errors: list[ValidationResult],
        *,
        individual: bool = False,
    ) -> None:
        """税抜・簡易・補助なしの 1対1（EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001）.

        individual=True は税抜・原則・個別対応（EVID-MF-JDL-35-5-INDIVIDUAL-0007-ROUNDTRIP-001）。同じ形の検査で、
        会社の種類と課区の表だけが違う。
        会社の種類と (側, 課区, 税区, 税入力方法) が往復と同じで、消費税が 税率/(100+税率) の切捨てのときだけ通す。
        科目・端数の条件は、経路を選ぶとき（変換の流れの側）に見る。"""
        in_context = individual_excluded_context if individual else simplified_excluded_context
        if not in_context(self.context):
            errors.append(self._error(
                "JDL-OUT-TAX-COMPANY-PROFILE", "JDL の会社の税設定が、実機で確かめた会社と違います。", "tax_processing", entry,
            ))
            return
        for line in (debit, credit):
            if line.sub_account or line.department or self.context.parent_has_subaccounts(name=line.account):
                errors.append(self._error(
                    "JDL-OUT-TAX-COMBINATION", "検証済み税profileに補助・部門を併用できません。", "evidence_profile", entry,
                ))
                return
        taxed = [line for line in (debit, credit) if self._nonempty_tax(line.tax_info)]
        if not taxed:
            return
        if len(taxed) != 1:
            errors.append(self._error("JDL-OUT-OPPOSITE-TAX", "Evidence対象外sideの課税値は使用できません。", "tax", entry))
            return
        self._validate_excluded_simplified_literal(taxed[0], entry, errors, individual=individual)

    def _validate_excluded_simplified_literal(
        self, line: JournalLine, entry: JournalEntry, errors: list[ValidationResult], *, individual: bool = False,
    ) -> None:
        """税抜・簡易の税のある1行: (側, 課区, 税区, 税入力方法) が 0004 の往復と同じで、消費税が切捨てのときだけ通す."""
        info = line.tax_info
        assert info is not None
        key = (line.side, info.metadata.get("jdl_tax_scope") or "", info.category or "")
        literals = TAX_EXCLUDED_INDIVIDUAL_LITERALS if individual else TAX_EXCLUDED_SIMPLIFIED_LITERALS
        evidence_id = TAX_EXCLUDED_INDIVIDUAL_EVIDENCE_ID if individual else TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID
        method = literals.get(key)
        reduced = key[2] == TAX_CATEGORY_REDUCED_EIGHT_PERCENT
        if (
            method is None
            or (info.metadata.get("jdl_tax_input_method") or "") != method
            or info.metadata.get("jdl_transaction_account")
            or info.metadata.get("jdl_evidence_id") != evidence_id
            or (info.reduced_rate is True) != reduced
        ):
            errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            return
        if not key[2]:
            if info.tax_amount is not None or info.rate is not None:
                errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            return
        rate = Decimal("8") if reduced else Decimal("10")
        expected = (line.amount * rate / (Decimal("100") + rate)).quantize(Decimal("1"), rounding=ROUND_DOWN)
        if info.rate != rate or info.tax_amount != expected:
            errors.append(self._error(
                "JDL-OUT-TAX-AMOUNT-PATTERN", "明示消費税額が検証済みの税率・端数切捨てpatternと一致しません。", "tax", entry,
            ))

    def _validate_excluded_simplified_purchase_2d1c(
        self, entry: JournalEntry, errors: list[ValidationResult]
    ) -> None:
        """税抜・簡易の仕入だけの 2D1C（EVID-MF-JDL-35-5-SIMPLIFIED-2D1C-PURCHASE-0004-ROUNDTRIP-001）.

        借方2行は 仕　入 の 10%＋10% か 軽減8%＋10% の並びだけ、貸方は税のない1行だけ。どの行も補助・部門なし。
        科目・端数の条件は、経路を選ぶとき（変換の流れの側）に見る。"""
        if not simplified_excluded_context(self.context):
            errors.append(self._error(
                "JDL-OUT-TAX-COMPANY-PROFILE", "JDL の会社の税設定が、実機で確かめた会社と違います。", "tax_processing", entry,
            ))
            return
        for line in entry.lines:
            if line.sub_account or line.department or self.context.parent_has_subaccounts(name=line.account):
                errors.append(self._error(
                    "JDL-OUT-TAX-COMBINATION", "検証済み税profileに補助・部門を併用できません。", "evidence_profile", entry,
                ))
                return
        debit = [line for line in entry.lines if line.side is Side.DEBIT]
        credit = [line for line in entry.lines if line.side is Side.CREDIT]
        order = tuple(
            ((line.tax_info.metadata.get("jdl_tax_scope") or ""), (line.tax_info.category or ""))
            if line.tax_info is not None else ("", "")
            for line in debit
        )
        if (
            len(debit) != 2
            or len(credit) != 1
            or order not in {
                (("仕　入", "10%"), ("仕　入", "10%")),
                (("仕　入", TAX_CATEGORY_REDUCED_EIGHT_PERCENT), ("仕　入", "10%")),
            }
            or self._nonempty_tax(credit[0].tax_info)
        ):
            errors.append(self._error("JDL-OUT-COMPOUND-TAX-ROW", "課税対象行がEvidenceと一致しません。", "tax", entry))
            return
        for line in debit:
            self._validate_excluded_simplified_literal(line, entry, errors)

    def _validate_included_no_subaccount(
        self,
        debit: JournalLine,
        credit: JournalLine,
        entry: JournalEntry,
        errors: list[ValidationResult],
        *,
        simplified: bool,
    ) -> None:
        """税込・補助なしの 1対1。会社の種類と (側, 課区, 税区) が実機往復と同じときだけ通す."""
        if simplified:
            company_ok = simplified_included_context(self.context)
            literals = TAX_INCLUDED_SIMPLIFIED_LITERALS
        else:
            company_ok = (
                self.context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED
                and self.context.standard_taxation_confirmed
                and self.context.effective_taxation_method is JdlTaxationMethod.STANDARD
                and self.context.effective_input_tax_credit_method is JdlInputTaxCreditMethod.INDIVIDUAL
            )
            literals = TAX_INCLUDED_STANDARD_INDIVIDUAL_LITERALS
        if not company_ok:
            errors.append(self._error(
                "JDL-OUT-TAX-COMPANY-PROFILE", "JDL の会社の税設定が、実機で確かめた会社と違います。", "tax_processing", entry,
            ))
            return
        # 補助のある科目は、この形では一度も往復していない（補助つきは別の経路。税込の売上の補助は止める）
        for line in (debit, credit):
            if line.sub_account or line.department or self.context.parent_has_subaccounts(name=line.account):
                errors.append(self._error(
                    "JDL-OUT-TAX-COMBINATION", "検証済み税profileに補助・部門を併用できません。", "evidence_profile", entry,
                ))
                return
        taxed = [line for line in (debit, credit) if self._nonempty_tax(line.tax_info)]
        if not taxed:
            if None not in literals:  # pragma: no cover - both tables include 対象外
                errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            return
        if len(taxed) != 1:
            errors.append(self._error("JDL-OUT-OPPOSITE-TAX", "Evidence対象外sideの課税値は使用できません。", "tax", entry))
            return
        line = taxed[0]
        info = line.tax_info
        key = (line.side, info.metadata.get("jdl_tax_scope") or "", info.category or "")
        if key not in literals:
            errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            return
        self._validate_tax(
            debit, credit, entry, included=True, errors=errors,
            tax_side=line.side, expected_scope=key[1], expected_category=key[2],
            expected_reduced_rate=key[2] == TAX_CATEGORY_REDUCED_EIGHT_PERCENT,
        )

    def _validate_account(
        self,
        line: JournalLine,
        entry: JournalEntry,
        errors: list[ValidationResult],
    ) -> None:
        identity = self._account_identity(line.account)
        if not line.account or (
            self.context.account_master and identity is None
        ) or (
            not self.context.account_master and line.account not in self.context.accounts
        ):
            errors.append(self._error("JDL-OUT-ACCOUNT-MASTER", "確認済み取込先科目に一致しません。", "account", entry))
        elif identity is None and len(line.account) > 4:
            errors.append(self._error("JDL-OUT-ACCOUNT-LENGTH", "v0の科目名称identifierは4文字以内です。", "account", entry))

    def _validate_amount(
        self,
        amount: Decimal,
        entry: JournalEntry,
        errors: list[ValidationResult],
    ) -> None:
        if amount < 0 or amount != amount.to_integral_value():
            errors.append(self._error("JDL-OUT-AMOUNT", "金額は0以上の整数円で指定してください。", "amount", entry))

    def _validate_subaccount(
        self,
        debit: JournalLine,
        credit: JournalLine,
        entry: JournalEntry,
        errors: list[ValidationResult],
    ) -> None:
        self._require_tax_mode(JdlTaxProcessingMode.EXEMPT, entry, errors)
        if debit.sub_account or debit.department or credit.department or debit.tax_info or credit.tax_info:
            errors.append(self._error("JDL-OUT-SUBACCOUNT-COMBINATION", "検証済み貸方補助以外のfeatureを併用できません。", "evidence_profile", entry))
        identity = self._subaccount_identity(credit)
        if not credit.sub_account or identity is None:
            errors.append(self._error("JDL-OUT-SUBACCOUNT-MASTER", "貸方補助と親科目の完全一致確認が必要です。", "sub_account", entry))

    def _validate_department(
        self,
        debit: JournalLine,
        credit: JournalLine,
        entry: JournalEntry,
        errors: list[ValidationResult],
    ) -> None:
        self._require_tax_mode(JdlTaxProcessingMode.EXEMPT, entry, errors)
        if not self.context.department_processing_enabled:
            errors.append(self._error("JDL-OUT-DEPARTMENT-DISABLED", "取込先の部門処理確認が必要です。", "department", entry))
        if debit.sub_account or credit.sub_account or debit.tax_info or credit.tax_info:
            errors.append(self._error("JDL-OUT-DEPARTMENT-COMBINATION", "部門profileに補助・税を併用できません。", "evidence_profile", entry))
        if not debit.department or not credit.department:
            errors.append(self._error("JDL-OUT-DEPARTMENT-BOTH-SIDES", "検証済みscopeでは借貸両側の部門指定が必要です。", "department", entry))
        for line in (debit, credit):
            if line.department and self._department_identity(line.department) is None:
                errors.append(self._error("JDL-OUT-DEPARTMENT-MASTER", "確認済み取込先部門に一致しません。", "department", entry))

    def _validate_tax(
        self,
        debit: JournalLine,
        credit: JournalLine,
        entry: JournalEntry,
        *,
        included: bool,
        errors: list[ValidationResult],
        tax_side: Side = Side.DEBIT,
        expected_scope: str | frozenset[str] = TAX_SCOPE_PURCHASE,
        expected_category: str = TAX_CATEGORY_TEN_PERCENT,
        expected_reduced_rate: bool = False,
        allow_tax_side_subaccount: bool = False,
        allow_opposite_subaccount: bool = False,
        expected_credit_method: str = "INDIVIDUAL",
        expected_mapping_evidence_id: str | None = None,
        expected_input_method: str = TAX_INPUT_METHOD_INTERNAL,
    ) -> None:
        expected_mode = (
            JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED
            if included
            else JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
        )
        self._require_tax_mode(expected_mode, entry, errors)
        # 簡易課税・税込（主たる事業区分を確認済み）の会社は仕入税額控除方式がない（0008 実機確認）
        simplified_ok = included and expected_credit_method == "INDIVIDUAL" and simplified_included_context(self.context)
        if not simplified_ok and (
            not self.context.standard_taxation_confirmed
            or self.context.effective_input_tax_credit_method.value != expected_credit_method
        ):
            errors.append(self._error("JDL-OUT-TAX-COMPANY-PROFILE", "原則課税の仕入税額控除方式がEvidenceと一致しません。", "tax_processing", entry))
        tax_line = debit if tax_side is Side.DEBIT else credit
        opposite_line = credit if tax_side is Side.DEBIT else debit
        if (
            debit.department
            or credit.department
            or (opposite_line.sub_account and not allow_opposite_subaccount)
            or (tax_line.sub_account and not allow_tax_side_subaccount)
        ):
            errors.append(self._error("JDL-OUT-TAX-COMBINATION", "検証済み税profileに補助・部門を併用できません。", "evidence_profile", entry))
        if self.context.parent_has_subaccounts(name=tax_line.account) and not tax_line.sub_account:
            errors.append(
                self._error(
                    "JDL-OUT-TARGET-SUBACCOUNT-REQUIRED",
                    "取込先科目には補助科目が設定されているため、確認済み補助が必要です。",
                    "sub_account",
                    entry,
                )
            )
        if tax_line.sub_account and (
            not allow_tax_side_subaccount
            or self._subaccount_identity(tax_line) is None
        ):
            errors.append(
                self._error(
                    "JDL-OUT-TAX-SUBACCOUNT-MASTER",
                    "税対象sideの補助科目と親科目が確認済みmasterに一致しません。",
                    "sub_account",
                    entry,
                )
            )
        info = tax_line.tax_info
        if info is None or info.category != expected_category or not _scope_matches(info.metadata.get("jdl_tax_scope"), expected_scope):
            errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            return
        if (
            expected_mapping_evidence_id is not None
            and info.metadata.get("jdl_evidence_id") != expected_mapping_evidence_id
        ):
            errors.append(
                self._error(
                    "JDL-OUT-TAX-SEMANTIC-IDENTITY",
                    "対象外は専用Evidenceで明示確認されたmappingだけ使用できます。",
                    "tax",
                    entry,
                )
            )
        expected_rate = Decimal("8") if expected_reduced_rate else Decimal("10")
        reduced_rate_mismatch = (
            info.reduced_rate not in {None, True}
            if expected_reduced_rate
            else info.reduced_rate is True
        )
        if reduced_rate_mismatch or info.rate not in {None, expected_rate}:
            errors.append(self._error("JDL-OUT-TAX-RATE", "Evidence profileと一致する税率指定が必要です。", "tax", entry))
        if self._nonempty_tax(opposite_line.tax_info):
            errors.append(self._error("JDL-OUT-OPPOSITE-TAX", "Evidence対象外sideの課税値は使用できません。", "tax", entry))
        if info.metadata.get("jdl_transaction_account"):
            errors.append(self._error("JDL-OUT-TRANSACTION-ACCOUNT", "取引科目を必要とするcaseは未対応です。", "tax", entry))
        method = info.metadata.get("jdl_tax_input_method")
        if included:
            if method not in {None, ""} or info.tax_amount is not None:
                errors.append(self._error("JDL-OUT-TAX-INCLUDED-FIELDS", "税込profileでは税入力方法・消費税を出力しません。", "tax", entry))
        elif method != expected_input_method or info.tax_amount is None:
            errors.append(self._error("JDL-OUT-TAX-EXCLUDED-FIELDS", "税抜profileには検証済み税入力方法と明示消費税額が必要です。", "tax", entry))
        elif info.tax_amount < 0 or info.tax_amount != info.tax_amount.to_integral_value():
            errors.append(self._error("JDL-OUT-TAX-AMOUNT", "消費税額は0以上の整数円で指定してください。", "tax", entry))
        else:
            observed_tax_amount = self._verified_explicit_tax(
                tax_line.amount, expected_rate, purchase=tax_side is Side.DEBIT
            )
            if info.tax_amount != observed_tax_amount:
                errors.append(
                    self._error(
                        "JDL-OUT-TAX-AMOUNT-PATTERN",
                        "明示消費税額が検証済みの税率・端数切捨てpatternと一致しません。",
                        "tax",
                        entry,
                    )
                )

    def _verified_explicit_tax(self, amount: Decimal, rate: Decimal, purchase: bool) -> Decimal:
        """税抜の明示消費税額として通す値: 切捨て。ただし税抜・原則・一括比例で、仕入 四捨五入・売上 切上げの会社は
        会社の端数で計算した値（EVID-MF-JDL-35-5-MANUFACTURING-ROUNDING-0009-ROUNDTRIP-001。ほかの組は切捨てのまま）."""
        raw = amount * rate / (Decimal("100") + rate)
        rounding = ROUND_DOWN
        context = self.context
        if (
            context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
            and context.standard_taxation_confirmed
            and context.effective_input_tax_credit_method is JdlInputTaxCreditMethod.PROPORTIONAL
        ):
            if purchase and context.purchase_tax_rounding is JdlTaxRounding.HALF_UP:
                rounding = ROUND_HALF_UP
            elif not purchase and context.sales_tax_rounding is JdlTaxRounding.CEILING:
                rounding = ROUND_CEILING
        return raw.quantize(Decimal("1"), rounding=rounding)

    def _validate_excluded_proportional_context(
        self, entry: JournalEntry, errors: list[ValidationResult]
    ) -> None:
        if (
            self.context.tax_processing_mode is not JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
            or not self.context.standard_taxation_confirmed
            or self.context.effective_input_tax_credit_method is not JdlInputTaxCreditMethod.PROPORTIONAL
            or self.context.confirmation_state is not JdlContextConfirmationState.CONFIRMED
            or self.context.provenance is not JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT
        ):
            errors.append(self._error("JDL-OUT-TAX-COMPANY-PROFILE", "税抜・一括比例配分方式の確認が必要です。", "tax_processing", entry))

    def _validate_excluded_line_literal(
        self, line: JournalLine, entry: JournalEntry, errors: list[ValidationResult]
    ) -> None:
        """One line of a 税抜・一括比例配分 compound: blank, or one verified literal."""
        if line.department:
            errors.append(self._error("JDL-OUT-TAX-COMBINATION", "検証済み税profileに部門を併用できません。", "evidence_profile", entry))
        info = line.tax_info
        if not self._nonempty_tax(info):
            return
        assert info is not None
        # 軽減8%の仕入: EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001 の 2D1C（並びと形は組み立ての検査が見る）
        reduced = (info.category or "") == TAX_CATEGORY_REDUCED_EIGHT_PERCENT
        expected = {
            (Side.DEBIT, TAX_SCOPE_PURCHASE, TAX_CATEGORY_TEN_PERCENT): (TAX_INPUT_METHOD_INTERNAL, True),
            (Side.DEBIT, TAX_SCOPE_PURCHASE, TAX_CATEGORY_REDUCED_EIGHT_PERCENT): (TAX_INPUT_METHOD_INTERNAL, True),
            (Side.CREDIT, TAX_SCOPE_SALES_EXCLUDED, TAX_CATEGORY_TEN_PERCENT): (TAX_INPUT_METHOD_EXTERNAL, True),
            # 軽減8%の売上: 0009 の売上混在 1対2（EVID-MF-JDL-35-5-MIXED-SALES-EXPORT-0009-ROUNDTRIP-001。形は組み立ての検査が見る）
            (Side.CREDIT, TAX_SCOPE_SALES_EXCLUDED, TAX_CATEGORY_REDUCED_EIGHT_PERCENT): (TAX_INPUT_METHOD_EXTERNAL, True),
            (Side.DEBIT, TAX_SCOPE_NON_TAXABLE_PURCHASE, ""): ("", False),
            (Side.CREDIT, TAX_SCOPE_NON_TAXABLE_SALES, ""): ("", False),
        }.get((line.side, info.metadata.get("jdl_tax_scope"), info.category or ""))
        if (
            expected is None
            or (info.metadata.get("jdl_tax_input_method") or "") != expected[0]
            or info.metadata.get("jdl_transaction_account")
            or (info.reduced_rate is True and not reduced)
            or (reduced and info.reduced_rate is not True)
        ):
            errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
            return
        if expected[1]:
            rate = Decimal("8") if reduced else Decimal("10")
            observed = self._verified_explicit_tax(line.amount, rate, purchase=line.side is Side.DEBIT)
            if info.tax_amount != observed:
                errors.append(self._error("JDL-OUT-TAX-AMOUNT-PATTERN", "明示消費税額が検証済み10%・端数切捨てpatternと一致しません。", "tax", entry))
        elif info.tax_amount is not None or info.rate is not None:
            errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))

    def _validate_non_taxable_proportional(
        self,
        debit: JournalLine,
        credit: JournalLine,
        entry: JournalEntry,
        errors: list[ValidationResult],
        *,
        tax_side: Side,
        expected_scope: str,
    ) -> None:
        """0870/0876 literal: 課区 only, with 税区/税入力方法/消費税 all blank."""
        self._require_tax_mode(JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED, entry, errors)
        if (
            not self.context.standard_taxation_confirmed
            or self.context.effective_input_tax_credit_method.value != "PROPORTIONAL"
        ):
            errors.append(self._error("JDL-OUT-TAX-COMPANY-PROFILE", "一括比例配分方式の確認が必要です。", "tax_processing", entry))
        tax_line = debit if tax_side is Side.DEBIT else credit
        opposite_line = credit if tax_side is Side.DEBIT else debit
        if debit.department or credit.department:
            errors.append(self._error("JDL-OUT-TAX-COMBINATION", "検証済み税profileに部門を併用できません。", "evidence_profile", entry))
        info = tax_line.tax_info
        if (
            info is None
            or info.category
            or not _scope_matches(info.metadata.get("jdl_tax_scope"), expected_scope)
            or info.metadata.get("jdl_tax_input_method")
            or info.tax_amount is not None
            or info.rate is not None
            or info.reduced_rate is True
            or info.metadata.get("jdl_transaction_account")
        ):
            errors.append(self._error("JDL-OUT-TAX-LITERAL", "検証済み課区・税区のexact literalが必要です。", "tax", entry))
        if self._nonempty_tax(opposite_line.tax_info):
            errors.append(self._error("JDL-OUT-OPPOSITE-TAX", "Evidence対象外sideの課税値は使用できません。", "tax", entry))
        self._validate_optional_subaccount(debit, entry, errors)
        self._validate_optional_subaccount(credit, entry, errors)

    def _included_sales_scope(self) -> frozenset[str]:
        return accepted_included_sales_scopes(self.context)

    def _validate_file_combination(
        self,
        entries: Sequence[JournalEntry],
        profiles: tuple[JdlEvidenceProfile, ...],
        errors: list[ValidationResult],
    ) -> None:
        verified_mixed_batch = (
            profiles == MIXED_BATCH_PROFILE_SEQUENCE
            and len(entries) == len(MIXED_BATCH_PROFILE_SEQUENCE)
            and len({entry.date for entry in entries}) == 1
        )
        if verified_mixed_batch:
            return
        experimental_six_tax_batch = (
            profiles == SIX_TAX_BATCH_PROFILE_SEQUENCE
            and len(entries) == len(SIX_TAX_BATCH_PROFILE_SEQUENCE)
            and len({entry.date for entry in entries}) == len(entries)
        )
        if experimental_six_tax_batch:
            return
        if profiles == MF_TAX_EXCLUDED_PROPORTIONAL_13_SEQUENCE:
            return
        if profiles == MF_OUTPUR_COMPOUND_11_SEQUENCE:
            return
        if (
            set(profiles) <= MF_TAX_EXCLUDED_PROPORTIONAL_FAMILY
            and self.context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
            and self.context.effective_input_tax_credit_method is JdlInputTaxCreditMethod.PROPORTIONAL
        ):
            # Groups are independent in JDL Import: the mixed 13-group and
            # 11-group batches in this Context both passed strict re-export.
            return
        if (
            set(profiles) <= {
                JdlEvidenceProfile.TAX_EXCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111,
                JdlEvidenceProfile.MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE,
                JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111,
            }
            and simplified_excluded_context(self.context)
        ):
            # 0004 の往復は8仕訳を1ファイルで取り込んで一致した。1件ずつの検証は各 group で済んでいる
            return
        if (
            set(profiles) <= {JdlEvidenceProfile.TAX_EXCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111}
            and individual_excluded_context(self.context)
        ):
            # 0007 の往復は10仕訳を1ファイルで取り込んで一致した。1件ずつの検証は各 group で済んでいる
            return
        if (
            set(profiles) <= TAX_INCLUDED_FAMILY
            and self.context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED
        ):
            # 1件ずつの検証（税区分・科目・会社の税設定）は各 group で済んでいる。並べ方と日付は問わない
            return
        if len(profiles) == 1:
            return
        allowed = (JdlEvidenceProfile.BASIC_1111, JdlEvidenceProfile.COMPOUND_1D3C)
        verified_simple_pair = (
            profiles == (JdlEvidenceProfile.BASIC_1111,) * 2
            and len(entries) == 2
            and entries[0].date == entries[1].date
        )
        if not verified_simple_pair and (
            profiles != allowed
            or len(entries) != 2
            or entries[0].date != entries[1].date
        ):
            errors.append(
                self._error(
                    "JDL-OUT-MULTIGROUP-SCOPE",
                    "複数groupは検証済みの同日1111+1111または1111+compound構成だけ対応します。",
                    "journal_groups",
                )
            )

    def _validate_serializable_rows(
        self,
        rows: Sequence[JdlOutputRow],
        errors: list[ValidationResult],
    ) -> None:
        spec = jdl_ibex_cashbook_official_journal_import_spec()
        for row in rows:
            columns = row.columns()
            if len(columns) != spec.column_count:
                errors.append(self._error("JDL-OUT-COLUMN-COUNT", "JDL出力行は30列である必要があります。", "column_count"))
                continue
            for definition, value in zip(spec.columns, columns, strict=True):
                if not jdl_field_length_valid(definition, value):
                    errors.append(self._error("JDL-OUT-FIELD-LENGTH", "JDL項目の最大文字数を超えています。", definition.name))
                try:
                    encoded = value.encode("cp932", errors="strict")
                    if encoded.decode("cp932", errors="strict") != value:
                        raise UnicodeError("CP932 round-trip mismatch")
                except UnicodeError:
                    errors.append(self._error("JDL-OUT-CP932", "CP932へ損失なく変換できない文字を検出しました。", definition.name))
                if value and definition.data_type == "数値" and not value.isdecimal():
                    errors.append(self._error("JDL-OUT-NUMERIC-FIELD", "数値項目に数字以外が含まれています。", definition.name))
                if value and definition.data_type == "金額":
                    try:
                        amount = Decimal(value)
                    except InvalidOperation:
                        amount = Decimal("-1")
                    if amount < 0 or amount != amount.to_integral_value():
                        errors.append(self._error("JDL-OUT-AMOUNT-FIELD", "金額項目は0以上の整数円である必要があります。", definition.name))
                if value and definition.data_type == "日付" and value not in getattr(self, "_closing_dates", ()):
                    try:
                        datetime.strptime(value, "%Y%m%d")
                    except ValueError:
                        errors.append(self._error("JDL-OUT-DATE-FIELD", "日付は有効なYYYYMMDDである必要があります。", definition.name))

    def _row(
        self,
        flag: str,
        entry: JournalEntry,
        debit: JournalLine | None,
        credit: JournalLine | None,
        description: str,
    ) -> JdlOutputRow:
        debit_account = self._account_identity(debit.account) if debit else None
        credit_account = self._account_identity(credit.account) if credit else None
        debit_sub = self._subaccount_identity(debit) if debit else None
        credit_sub = self._subaccount_identity(credit)
        debit_department = self._department_identity(debit.department) if debit and debit.department else None
        credit_department = self._department_identity(credit.department) if credit and credit.department else None
        debit_tax = debit.tax_info if debit else None
        credit_tax = credit.tax_info if credit else None
        return JdlOutputRow(
            identifier_flag=flag,
            voucher_number="",
            journal_date=self._journal_date(entry),
            debit_account_code=(debit_account.target_master_code if debit_account else ""),
            debit_account_name=(
                debit_account.target_name
                if debit_account else debit.account if debit and debit.account else ""
            ),
            debit_account_formal_name=(
                debit_account.target_formal_name if debit_account else ""
            ),
            debit_subaccount_code=debit_sub.output_code if debit_sub else "",
            debit_subaccount_name=debit_sub.output_name if debit_sub else "",
            debit_tax_scope=self._tax_metadata(debit_tax, "jdl_tax_scope"),
            debit_tax_category=debit_tax.category if debit_tax and debit_tax.category else "",
            debit_tax_input_method=self._tax_metadata(debit_tax, "jdl_tax_input_method"),
            debit_amount=self._amount(debit.amount) if debit else "0",
            debit_tax_amount=self._optional_amount(debit_tax.tax_amount if debit_tax else None),
            credit_account_code=(credit_account.target_master_code if credit_account else ""),
            credit_account_name=(
                credit_account.target_name
                if credit_account else credit.account if credit and credit.account else ""
            ),
            credit_account_formal_name=(
                credit_account.target_formal_name if credit_account else ""
            ),
            credit_subaccount_code=credit_sub.output_code if credit_sub else "",
            credit_subaccount_name=credit_sub.output_name if credit_sub else "",
            credit_tax_scope=self._tax_metadata(credit_tax, "jdl_tax_scope"),
            credit_tax_category=credit_tax.category if credit_tax and credit_tax.category else "",
            credit_tax_input_method=self._tax_metadata(credit_tax, "jdl_tax_input_method"),
            credit_amount=self._amount(credit.amount) if credit else "0",
            credit_tax_amount=self._optional_amount(credit_tax.tax_amount if credit_tax else None),
            description=description,
            debit_transaction_account="",
            credit_transaction_account="",
            debit_department_code=debit_department.output_code if debit_department else "",
            debit_department_name=debit_department.output_name if debit_department else "",
            credit_department_code=credit_department.output_code if credit_department else "",
            credit_department_name=credit_department.output_name if credit_department else "",
        )

    def _account_identity(self, value: str | None):
        if not value:
            return None
        matches = tuple(
            item for item in self.context.account_master
            if item.mapping_value == value
        )
        return matches[0] if len(matches) == 1 else None

    def _subaccount_identity(self, line: JournalLine | None) -> JdlSubaccountIdentity | None:
        if line is None or not line.account or not line.sub_account:
            return None
        return next(
            (
                item
                for item in self.context.subaccounts
                if item.parent_account == line.account and item.mapping_value == line.sub_account
            ),
            None,
        )

    def _validate_optional_subaccount(
        self, line: JournalLine | None, entry: JournalEntry, errors: list[ValidationResult]
    ) -> None:
        if line is not None and line.sub_account and self._subaccount_identity(line) is None:
            errors.append(self._error("JDL-OUT-SUBACCOUNT-MASTER", "補助科目が確認済みmasterと一致しません。", "sub_account", entry))

    def _department_identity(self, value: str | None) -> JdlDepartmentIdentity | None:
        if not value:
            return None
        return next((item for item in self.context.departments if item.mapping_value == value), None)

    def _require_tax_mode(
        self,
        expected: JdlTaxProcessingMode,
        entry: JournalEntry,
        errors: list[ValidationResult],
    ) -> None:
        if self.context.tax_processing_mode is not expected:
            errors.append(self._error("JDL-OUT-TAX-MODE", "会社の消費税処理がEvidence profileと一致しません。", "tax_processing", entry))

    @staticmethod
    def _has_optional_features(line: JournalLine) -> bool:
        return bool(line.sub_account or line.department or JdlOutputPreflight._nonempty_tax(line.tax_info))

    @staticmethod
    def _nonempty_tax(info: TaxInfo | None) -> bool:
        return bool(
            info
            and (
                info.category
                or info.rate is not None
                or info.tax_inclusion
                or info.reduced_rate is True
                or info.invoice_classification
                or info.tax_amount is not None
                or info.metadata.get("jdl_tax_scope")
                or info.metadata.get("jdl_tax_input_method")
                or info.metadata.get("jdl_transaction_account")
            )
        )

    @staticmethod
    def _tax_metadata(info: TaxInfo | None, key: str) -> str:
        if info is None:
            return ""
        value = info.metadata.get(key, "")
        return value if isinstance(value, str) else ""

    @staticmethod
    def _amount(value: Decimal) -> str:
        return str(value.quantize(Decimal("1")))

    @staticmethod
    def _optional_amount(value: Decimal | None) -> str:
        return "" if value is None else str(value.quantize(Decimal("1")))

    @classmethod
    def _replaced_character_error(cls, entry: JournalEntry, description: str) -> ValidationResult:
        characters = "".join(jdl_replaced_characters(description))
        return replace(
            cls._error(
                "JDL-OUT-DESCRIPTION-CHARACTER",
                f"摘要に、JDLが「・」に置き換えてしまう文字（{characters}）があります。",
                "description",
                entry,
            ),
            suggested_action="摘要のその文字を別の字（例: 髙→高、﨑→崎）に書き換えてから変換してください。",
        )

    @staticmethod
    def _error(
        rule_id: str,
        message: str,
        field: str,
        entry: JournalEntry | None = None,
    ) -> ValidationResult:
        return ValidationResult(
            severity=Severity.ERROR,
            rule_id=rule_id,
            message=message,
            journal_id=entry.id if entry else None,
            source_reference=entry.source_reference if entry else None,
            field=field,
            suggested_action="検証済みEvidence scopeと取込先master設定を確認してください。",
        )


def jdl_ibex_35_5_output_profile() -> FormatProfile:
    return FormatProfile(
        software="JDL",
        product="JDL IBEX 出納帳",
        version="35.5",
        format_id=JDL_OUTPUT_FORMAT_ID,
        encoding="cp932",
        delimiter=",",
        date_format="%Y%m%d",
        journal_structure="evidence-limited-v0",
        columns=tuple(),
    )
