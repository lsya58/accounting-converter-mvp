from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP, ROUND_UP
import hashlib
import json

from accounting_converter.adapters.output.jdl import (
    JdlContextConfirmationState,
    JdlContextProvenance,
    JdlEvidenceProfile,
    JdlInputTaxCreditMethod,
    JdlTargetContext,
    JdlTaxationMethod,
    JdlTaxRounding,
)
from accounting_converter.domain.journal import JournalEntry, JournalLine, Side, TaxInfo
from accounting_converter.domain.journal_rows import has_counterparty, journal_physical_rows
from accounting_converter.adapters.output.jdl.tax_semantics import (
    JDL_TAX_LITERALS,
    JdlTaxSemantic,
    semantic_for_target,
)
from accounting_converter.domain.mf_outpur_scope import (
    OUTPUR_SHAPE_EVIDENCE_IDS,
    OUTPUR_TAX_MAPPING_EVIDENCE_ID,
    outpur_signature,
)
from accounting_converter.domain.conversion_profile import ConversionProfile
from accounting_converter.domain.mapping import (
    PARENT_ONLY_CANONICAL_SUBACCOUNT,
    canonical_subaccount_target,
    is_confirmed_parent_only,
    MappingKey,
    MappingStatus,
    MappingType,
    MappingValue,
    SubaccountPolicy,
)
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode


BATCH_EVIDENCE_ID = "EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-BATCH-001"
NONPUR_3181_EVIDENCE_ID = "EVID-MF-JDL-35-5-NONPUR-8571-3181-SUB0001-001"
NONPUR_1311_EVIDENCE_ID = "EVID-MF-JDL-35-5-NONPUR-8571-1311-SUB0002-001"
NONSALE_EVIDENCE_ID = "EVID-MF-JDL-35-5-NONSALE-1311-SUB0002-9111-001"
SALES10_EVIDENCE_ID = "EVID-MF-JDL-35-5-SALES10-1111-6121-ROUNDTRIP-001"
SALES10_9251_EVIDENCE_ID = "EVID-MF-JDL-35-5-SALES10-9251-ROUNDTRIP-001"
# 0009 往復（2026-12-10、Reo の例外決定で1回だけ。tests/evidence/mf_jdl_0009_payroll_withholding）:
# 給与 1対3（すべて対象外）・源泉 1対2（借方だけ 課税仕入10%）・9261 支払利息の非課税仕入 1対1
PAYROLL_WITHHOLDING_EVIDENCE_ID = "EVID-MF-JDL-35-5-PAYROLL-WITHHOLDING-0009-ROUNDTRIP-001"
# 0009 往復（2026-12-10、Reo の例外決定で1回だけ。tests/evidence/mf_jdl_0009_mixed_sales_export）:
# 借方 対象外1行 / 貸方 6121 売上10%外税 → 6121 売上軽減8%外税（この順）の 1対2
MIXED_SALES_EVIDENCE_ID = "EVID-MF-JDL-35-5-MIXED-SALES-EXPORT-0009-ROUNDTRIP-001"
# 税のある側に補助がある 1対1 の仕訳（0002 往復 2026-12-07、Reo の例外決定で1回だけ）。一致した課区×側だけを許す。
# どの科目に書けるかは LINE_CAPABILITIES のまま（補助コードは問わない）。軽減8%・非課税・ほかの側は広げない。
TAX_SIDE_SUBACCOUNT_EVIDENCE_ID = "EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001"
# 軽減8%の往復で、税のある側に補助があって一致したのは 貸方 売　上/軽減8%/外税（6121-0001）だけ
REDUCED8_TAX_SIDE_SUBACCOUNT_VERIFIED = frozenset({
    ("CREDIT", JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value),
})
# 借方 仕　入/軽減8%/内税 の税のある側の補助（0002 往復 2026-12-09、Reo の例外決定で1回だけ。
# tests/evidence/mf_jdl_batch_20261209/a_0002_reduced8_subaccount、8621-0001 で2件一致）。
# 往復した科目は 8621 だけなので、科目は広げない（補助コードは問わない）。
REDUCED8_SUBACCOUNT_EVIDENCE_ID = "EVID-MF-JDL-35-5-REDUCED8-SUBACCOUNT-8621-0002-ROUNDTRIP-001"
REDUCED8_PURCHASE_SUBACCOUNT_VERIFIED_ACCOUNTS = frozenset({"8621"})
TAX_SIDE_SUBACCOUNT_VERIFIED = frozenset({
    ("DEBIT", JdlTaxSemantic.PURCHASE_10_INTERNAL.value),   # 仕　入 / 10% / 内税
    ("CREDIT", JdlTaxSemantic.SALES_10_EXTERNAL.value),     # 売　上 / 10% / 外税
})
# 軽減8%（0002 往復 2026-12-08、Reo の例外決定で1回だけ。tests/evidence/mf_jdl_reduced8_0002_t1）。一致した分だけ開ける:
# 借方 仕　入/軽減8%/内税 は3科目（8661・8521・8681）で一致したので科目を問わない（補助なし）。
# 貸方 売　上/軽減8%/外税 は一致した 9251（補助なし）と 6121（補助つき 6121-0001）だけ。
# 複合は 2D1C の「借方 軽減8%仕入＋借方 10%仕入／貸方 対象外」の並びだけ（どの行も補助なし）。
# 消費税は 金額×8/108 の切捨てだけ。会社の端数処理が切捨てでないときは、端数が出ない金額だけ。
# 売上で切捨てと四捨五入が分かれる金額は 6121 だけ（9251 は分かれない金額 11,880 でしか確かめていない）。
# MF の移行の画面でこの根拠つきで確認した対応（jdl_evidence_id）のときだけ使う（弥生などには広げない）。
REDUCED8_EVIDENCE_ID = "EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001"
SALES10_ROUNDING_EVIDENCE_ID = "EVID-MF-JDL-35-5-SALES10-ROUNDING-6121-ROUNDTRIP-001"
# 0877: JDL kept an explicit floor tax (364458 -> 33132, half-up would be 33133)
# on 6121. Only this account is verified for floor/half-up-divergent amounts.
SALES10_ROUNDING_VERIFIED_ACCOUNTS = frozenset({"6121"})
# 0009（売上 切上げ・仕入 四捨五入、製造原価 使用）: 会社の端数で計算した税額を送ると JDL はそのまま保つ。
# 製造原価 7241・7481・7651 の 10% 仕入、7241 の軽減8% 仕入も一致（2026-12-10、Reo の例外決定で1回だけ）
MANUFACTURING_ROUNDING_EVIDENCE_ID = "EVID-MF-JDL-35-5-MANUFACTURING-ROUNDING-0009-ROUNDTRIP-001"
# JDL の製造原価の区分の科目コード（0009 の科目一覧）。軽減8% 仕入で往復したのは 7241 だけ
MANUFACTURING_COST_CODES = range(7231, 7932)
MANUFACTURING_REDUCED8_PURCHASE_VERIFIED_ACCOUNTS = frozenset({"7241"})


def is_manufacturing_cost_account(code: str) -> bool:
    return code.isdigit() and int(code) in MANUFACTURING_COST_CODES
# Yayoi → JDL real round trip 2026-11-03 (ACT test company, one probe file):
# A: 1D1C 1111/no-sub -> 6122/no-sub, 売　上/10%/外税, amount without fraction.
# B: 2D2C, every line untaxed, two physical rows of one debit + one credit.
SALES10_6122_EVIDENCE_ID = "EVID-YAYOI-JDL-35-5-SALES10-1111-6122-ROUNDTRIP-001"
UNTAXED_2D2C_EVIDENCE_ID = "EVID-YAYOI-JDL-35-5-2D2C-NO-TAX-ROUNDTRIP-001"
COMPOSITION_ROUTE_ID = "MF-JDL-35-5-TAX-EXCLUDED-PROPORTIONAL-CAPABILITY-COMPOSITION-V1"

MF_SALES_10 = "課税売上 10%"
MF_PURCHASE_10 = "課税仕入 10%"
MF_NON_TAXABLE_PURCHASE = "非課税仕入"
MF_NON_TAXABLE_SALES = "非課税売上"
MF_OUT_OF_SCOPE = "対象外"
MF_OUT_OF_SCOPE_PURCHASE = "対象外仕入"
MF_PURCHASE_REDUCED_8 = "課税仕入 (軽)8%"
MF_SALES_REDUCED_8 = "課税売上 (軽)8%"
MF_EXPORT_SALES = "輸出売上"

# Human tax mapping in this Context: MF identity -> (JDL 税区, JDL 課区, Evidence
# that verified this exact JDL literal by real Import and re-export).
TAX_MAPPING_SPECS: dict[str, tuple[str, str, str]] = {
    MF_PURCHASE_10: ("10%", "仕　入", BATCH_EVIDENCE_ID),
    MF_OUT_OF_SCOPE: ("", "", BATCH_EVIDENCE_ID),
    MF_OUT_OF_SCOPE_PURCHASE: ("", "", OUTPUR_TAX_MAPPING_EVIDENCE_ID),
    MF_NON_TAXABLE_PURCHASE: ("", "非仕入", NONPUR_3181_EVIDENCE_ID),
    MF_NON_TAXABLE_SALES: ("", "非売上", NONSALE_EVIDENCE_ID),
    MF_SALES_10: ("10%", "売　上", SALES10_EVIDENCE_ID),
    MF_PURCHASE_REDUCED_8: ("軽減8%", "仕　入", REDUCED8_EVIDENCE_ID),
    MF_SALES_REDUCED_8: ("軽減8%", "売　上", REDUCED8_EVIDENCE_ID),
    # 輸出売上（0009 往復、EXPORT_EVIDENCE_ID）: 課区「輸出売」だけ（税区・税入力方法・消費税は空欄）
    MF_EXPORT_SALES: ("", "輸出売", MIXED_SALES_EVIDENCE_ID),
}


def tax_context_identity_sha256(context: JdlTargetContext) -> str:
    payload = {
        "product": context.product,
        "version": context.version,
        "tax_processing_mode": context.tax_processing_mode.value,
        "taxation_method": context.effective_taxation_method.value,
        "input_tax_credit_method": context.effective_input_tax_credit_method.value,
    }
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True)
class MfTaxExcludedPatternEvidence:
    evidence_id: str
    account_signature: tuple[tuple[str, str, str, str], ...]
    profile: JdlEvidenceProfile
    trade_partner: bool = False
    # Set only for a composed route: the real Evidence behind each capability.
    supporting_evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class MfTaxEvidenceMatchResult:
    evidence: MfTaxExcludedPatternEvidence | None
    actual_signature: tuple[tuple[str, str, str, str], ...]
    expected_signature: tuple[tuple[str, str, str, str], ...] | None
    mismatch_fields: tuple[str, ...]
    expected_evidence_id: str | None = None
    expected_pattern_id: str | None = None


@dataclass(frozen=True)
class CanonicalTargetIdentity:
    account_code: str
    subaccount_code: str
    mismatch_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class MfTaxEvidenceRegistry:
    """Select only a verified variant with an exact canonical dependency signature."""

    evidence: tuple[MfTaxExcludedPatternEvidence, ...]

    def exact(
        self,
        signature: tuple[tuple[str, str, str, str], ...],
        *,
        trade_partner: bool,
    ) -> MfTaxExcludedPatternEvidence | None:
        matches = tuple(
            item
            for item in self.evidence
            if item.account_signature == signature
            and item.trade_partner == trade_partner
        )
        return matches[0] if len(matches) == 1 else None


# Evidence as recorded: the 4th field is the MF tax identity whose confirmed
# Human mapping produced the JDL literal that JDL received.
_RECORDED_EVIDENCE = (
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P01-2D2C-PURCHASE-10-001", (("DEBIT","3231","","対象外"),("CREDIT","1311","0002","対象外"),("DEBIT","8681","","課税仕入 10%"),("CREDIT","1311","0002","対象外")), JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P02-OUT-3231-1311-SUB-001", (("DEBIT","3231","","対象外"),("CREDIT","1311","0002","対象外")), JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P03-OUT-3241-1311-SUB-001", (("DEBIT","3241","","対象外"),("CREDIT","1311","0002","対象外")), JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P04-PARTNER-001", (("DEBIT","8691","","課税仕入 10%"),("CREDIT","1311","0002","対象外")), JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111, True),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P05-8471-3181-001", (("DEBIT","8471","","課税仕入 10%"),("CREDIT","3181",PARENT_ONLY_CANONICAL_SUBACCOUNT,"対象外")), JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P05-8471-3181-SUB0001-001", (("DEBIT","8471","","課税仕入 10%"),("CREDIT","3181","0001","対象外")), JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P06-OUT-1311-SUB-3161-001", (("DEBIT","1311","0002","対象外"),("CREDIT","3161","","対象外")), JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P07-8481-3181-001", (("DEBIT","8481","","課税仕入 10%"),("CREDIT","3181",PARENT_ONLY_CANONICAL_SUBACCOUNT,"対象外")), JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111),
    MfTaxExcludedPatternEvidence("EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P07-8481-3181-SUB0001-001", (("DEBIT","8481","","課税仕入 10%"),("CREDIT","3181","0001","対象外")), JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111),
    MfTaxExcludedPatternEvidence(
        "EVID-MF-JDL-35-5-1D2C-REAL-ROUNDTRIP-001",
        (("DEBIT", "7121", "", "課税仕入 10%"),
         ("CREDIT", "3141", "", "対象外"),
         ("CREDIT", "3271", "0002", "対象外")),
        JdlEvidenceProfile.MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL,
    ),
    MfTaxExcludedPatternEvidence(
        OUTPUR_SHAPE_EVIDENCE_IDS[(4, 6)], outpur_signature((4, 6)),
        JdlEvidenceProfile.MF_OUTPUR_COMPOUND_4D6C,
    ),
    MfTaxExcludedPatternEvidence(
        OUTPUR_SHAPE_EVIDENCE_IDS[(5, 7)], outpur_signature((5, 7)),
        JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D7C,
    ),
    MfTaxExcludedPatternEvidence(
        OUTPUR_SHAPE_EVIDENCE_IDS[(5, 8)], outpur_signature((5, 8)),
        JdlEvidenceProfile.MF_OUTPUR_COMPOUND_5D8C,
    ),
    MfTaxExcludedPatternEvidence(
        NONPUR_3181_EVIDENCE_ID,
        (("DEBIT", "8571", "", MF_NON_TAXABLE_PURCHASE),
         ("CREDIT", "3181", "0001", MF_OUT_OF_SCOPE)),
        JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111,
    ),
    MfTaxExcludedPatternEvidence(
        NONPUR_1311_EVIDENCE_ID,
        (("DEBIT", "8571", "", MF_NON_TAXABLE_PURCHASE),
         ("CREDIT", "1311", "0002", MF_OUT_OF_SCOPE)),
        JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111,
    ),
    MfTaxExcludedPatternEvidence(
        PAYROLL_WITHHOLDING_EVIDENCE_ID,
        (("DEBIT", "9261", "", MF_NON_TAXABLE_PURCHASE),
         ("CREDIT", "1311", "", MF_OUT_OF_SCOPE)),
        JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111,
    ),
    MfTaxExcludedPatternEvidence(
        NONSALE_EVIDENCE_ID,
        (("DEBIT", "1311", "0002", MF_OUT_OF_SCOPE),
         ("CREDIT", "9111", "", MF_NON_TAXABLE_SALES)),
        JdlEvidenceProfile.MF_NONSALE_PROPORTIONAL_1111,
    ),
    MfTaxExcludedPatternEvidence(
        SALES10_EVIDENCE_ID,
        (("DEBIT", "1111", "", MF_OUT_OF_SCOPE),
         ("CREDIT", "6121", "", MF_SALES_10)),
        JdlEvidenceProfile.MF_SALES10_EXCLUDED_PROPORTIONAL_1111,
    ),
    MfTaxExcludedPatternEvidence(
        SALES10_9251_EVIDENCE_ID,
        (("DEBIT", "3181", "0001", MF_OUT_OF_SCOPE),
         ("CREDIT", "9251", "", MF_SALES_10)),
        JdlEvidenceProfile.MF_SALES10_EXCLUDED_PROPORTIONAL_1111,
    ),
)
# Mapping that was confirmed when each record was taken. Evidence is about the
# JDL literal, so it is keyed by the target semantic, not by the source name.
_RECORDED_TARGET_SEMANTIC = {
    MF_PURCHASE_10: JdlTaxSemantic.PURCHASE_10_INTERNAL.value,
    MF_OUT_OF_SCOPE: JdlTaxSemantic.NO_TAX.value,
    MF_OUT_OF_SCOPE_PURCHASE: JdlTaxSemantic.NO_TAX.value,
    MF_NON_TAXABLE_PURCHASE: JdlTaxSemantic.NON_TAXABLE_PURCHASE.value,
    MF_NON_TAXABLE_SALES: JdlTaxSemantic.NON_TAXABLE_SALES.value,
    MF_SALES_10: JdlTaxSemantic.SALES_10_EXTERNAL.value,
}
# Exact-only Evidence recorded directly in JDL target semantics (not from MF).
# Exact-only: it releases this signature and does NOT add its accounts to the
# per-line capabilities used by composition.
_EXACT_ONLY_EVIDENCE = (
    MfTaxExcludedPatternEvidence(
        SALES10_6122_EVIDENCE_ID,
        (("DEBIT", "1111", "", JdlTaxSemantic.NO_TAX.value),
         ("CREDIT", "6122", "", JdlTaxSemantic.SALES_10_EXTERNAL.value)),
        JdlEvidenceProfile.MF_SALES10_EXCLUDED_PROPORTIONAL_1111,
    ),
)
EXACT_ONLY_EVIDENCE_IDS = frozenset(item.evidence_id for item in _EXACT_ONLY_EVIDENCE)
EVIDENCE = tuple(
    replace(
        item,
        account_signature=tuple(
            (side, account, subaccount, _RECORDED_TARGET_SEMANTIC[tax])
            for side, account, subaccount, tax in item.account_signature
        ),
    )
    for item in _RECORDED_EVIDENCE
) + _EXACT_ONLY_EVIDENCE
EVIDENCE_REGISTRY = MfTaxEvidenceRegistry(EVIDENCE)
# As recorded (MF tax identities), for audit and tests that rebuild MF sources.
RECORDED_MF_EVIDENCE = _RECORDED_EVIDENCE
UNMAPPED_TAX = "UNMAPPED"


def target_tax_semantic(line: JournalLine, profile, context: JdlTargetContext) -> str:
    """Source tax name -> confirmed Human mapping -> JDL target semantic.

    Unconfirmed, stale (other Tax Context) or unknown mappings resolve to
    UNMAPPED, which never matches Evidence.
    """
    category = line.tax_info.category if line.tax_info else ""
    mapping = profile.tax_mappings.get(category) if profile is not None and category else None
    if category and category.rsplit("｜", 1)[-1] == "控除不可":
        # Yayoi 控除不可: never through an ordinary mapping. Only the exact identities with a valid,
        # tax-accountant-signed company approval and the verified line shape (noncredit_approval).
        from accounting_converter.application import noncredit_approval

        if noncredit_approval.is_approved_line(line, profile, context):
            return JdlTaxSemantic.NON_TAXABLE_PURCHASE.value
        return UNMAPPED_TAX
    if (
        mapping is None
        or mapping.status is not MappingStatus.USER_CONFIRMED
        or mapping.metadata.get("jdl_tax_context_identity_sha256")
        != tax_context_identity_sha256(context)
    ):
        return UNMAPPED_TAX
    semantic = semantic_for_target(mapping.target_value, mapping.metadata.get("jdl_tax_scope"))
    return semantic.value if semantic is not None else UNMAPPED_TAX

# Composition is only allowed for these source tax identities. 対象外仕入 stays
# exact-only because its Evidence is a single 1D1C pair plus three fixed shapes.
# The five semantics of the original MF / ACT Evidence. Semantics added later
# (輸出売上・軽減8%・80%経過措置) are composed only by scoped_evidence.
COMPOSABLE_TAX_IDENTITIES = frozenset(
    semantic.value
    for semantic in (
        JdlTaxSemantic.NO_TAX,
        JdlTaxSemantic.PURCHASE_10_INTERNAL,
        JdlTaxSemantic.SALES_10_EXTERNAL,
        JdlTaxSemantic.NON_TAXABLE_PURCHASE,
        JdlTaxSemantic.NON_TAXABLE_SALES,
    )
)
# A tax line capability is treated as account-independent only when real
# Evidence shows the same JDL representation surviving Import/re-export on at
# least this many distinct target accounts on the same side. Otherwise it is
# limited to the exact accounts that were verified.
ACCOUNT_INDEPENDENCE_MIN_ACCOUNTS = 3
# Never generalized by the account count: 課税売上10% is valid only on the exact
# JDL accounts with their own real Evidence (6121, 9251; 6122 is PENDING).
ACCOUNT_SPECIFIC_ONLY = frozenset({
    ("CREDIT", "JDL_SALES_10_EXTERNAL"),
    ("CREDIT", "JDL_SALES_REDUCED_8_EXTERNAL"),
})
TAXED_IDENTITY_PROFILES_1D1C = {
    JdlTaxSemantic.PURCHASE_10_INTERNAL.value: JdlEvidenceProfile.MF_TAX_EXCLUDED_PROPORTIONAL_1111,
    JdlTaxSemantic.SALES_10_EXTERNAL.value: JdlEvidenceProfile.MF_SALES10_EXCLUDED_PROPORTIONAL_1111,
    JdlTaxSemantic.NON_TAXABLE_PURCHASE.value: JdlEvidenceProfile.MF_NONPUR_PROPORTIONAL_1111,
    JdlTaxSemantic.NON_TAXABLE_SALES.value: JdlEvidenceProfile.MF_NONSALE_PROPORTIONAL_1111,
    JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value: JdlEvidenceProfile.MF_REDUCED8_PURCHASE_EXCLUDED_PROPORTIONAL_1111,
    JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value: JdlEvidenceProfile.MF_REDUCED8_SALES_EXCLUDED_PROPORTIONAL_1111,
    JdlTaxSemantic.EXPORT_SALES.value: JdlEvidenceProfile.MF_EXPORT_SALES_PROPORTIONAL_1111,
}
# Shapes whose grouping/row order is verified in this Tax Context, with the
# Evidence for that shape. 2D2C is P01 (one 課税仕入 10% debit row).
COMPOSABLE_SHAPES = {
    (1, 1): BATCH_EVIDENCE_ID,
    (2, 2): "EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P01-2D2C-PURCHASE-10-001",
}
# Other compound shapes in this Context use one generic serializer. A shape is
# released only after its own real round trip; until then it stays PENDING.
# Verified by the 0877 final batch (2026-05-29, strict PASS per case).
VERIFIED_COMPOUND_SHAPES: dict[tuple[int, int], str] = {
    (2, 1): "EVID-MF-JDL-35-5-2D1C-PURCHASE10-ROUNDTRIP-001",
    (2, 3): "EVID-MF-JDL-35-5-2D3C-PURCHASE10-ROUNDTRIP-001",
    (10, 9): "EVID-MF-JDL-35-5-10D9C-ROUNDTRIP-001",
}
MIXED_SALES_TAXED = (
    ("CREDIT", JdlTaxSemantic.SALES_10_EXTERNAL.value),
    ("CREDIT", JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value),
)
# 形と課税行の組み合わせを絞って開けた複合仕訳（どの行も補助なし・取引先なし）。
# 1対3 はすべて対象外、1対2 は借方1行だけが課税仕入10%（貸方2行は対象外）。ほかの組み合わせは止める。
NARROW_COMPOUND_SHAPES: dict[tuple[int, int], tuple[str, frozenset]] = {
    (1, 3): (PAYROLL_WITHHOLDING_EVIDENCE_ID, frozenset({()})),
    (1, 2): (
        PAYROLL_WITHHOLDING_EVIDENCE_ID,
        frozenset({
            (("DEBIT", JdlTaxSemantic.PURCHASE_10_INTERNAL.value),),
            MIXED_SALES_TAXED,
        }),
    ),
}
# 売上の混在は貸方の科目も 6121 だけ（往復した科目）
NARROW_TAXED_ACCOUNTS: dict[tuple[tuple[str, str], ...], frozenset[str]] = {
    MIXED_SALES_TAXED: frozenset({"6121"}),
}
PENDING_COMPOUND_SHAPE_EVIDENCE: dict[tuple[int, int], str] = {}
TRADE_PARTNER_DESCRIPTION_EVIDENCE = {
    (1, 1): "EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P04-PARTNER-001",
    (2, 2): "EVID-MF-JDL-TRADE-PARTNER-2D2C-TAXABLE-NO-SUBACCOUNT-DESCRIPTION-ROUNDTRIP-001",
}


def tax_side_subaccount_evidence_id(side: str, tax: str, account_code: str) -> str | None:
    """税のある側に補助がある 1対1 の行を書ける根拠。往復で一致していなければ None."""
    if (side, tax) in TAX_SIDE_SUBACCOUNT_VERIFIED:
        return TAX_SIDE_SUBACCOUNT_EVIDENCE_ID
    if (side, tax) in REDUCED8_TAX_SIDE_SUBACCOUNT_VERIFIED:
        return REDUCED8_EVIDENCE_ID
    if (
        side == "DEBIT"
        and tax == JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value
        and account_code in REDUCED8_PURCHASE_SUBACCOUNT_VERIFIED_ACCOUNTS
    ):
        return REDUCED8_SUBACCOUNT_EVIDENCE_ID
    return None


@dataclass(frozen=True)
class TaxLineCapability:
    side: str
    source_tax: str
    verified_accounts: frozenset[str]
    evidence_ids: tuple[str, ...]

    @property
    def account_independent(self) -> bool:
        if (self.side, self.source_tax) in ACCOUNT_SPECIFIC_ONLY:
            return False
        return len(self.verified_accounts) >= ACCOUNT_INDEPENDENCE_MIN_ACCOUNTS

    def covers(self, account_code: str) -> bool:
        return self.account_independent or account_code in self.verified_accounts


def verified_mf_shapes() -> frozenset[tuple[int, int]]:
    """(debit, credit) shapes with real JDL Evidence in this Tax Context."""
    exact = {
        (
            sum(row[0] == "DEBIT" for row in item.account_signature),
            sum(row[0] == "CREDIT" for row in item.account_signature),
        )
        for item in EVIDENCE
    }
    return frozenset(exact | set(COMPOSABLE_SHAPES) | set(VERIFIED_COMPOUND_SHAPES))


def _line_capabilities() -> dict[tuple[str, str], TaxLineCapability]:
    accounts: dict[tuple[str, str], set[str]] = {}
    evidence_ids: dict[tuple[str, str], list[str]] = {}
    for item in EVIDENCE:
        if item.evidence_id in EXACT_ONLY_EVIDENCE_IDS:
            continue
        for side, account, _subaccount, tax in item.account_signature:
            if tax not in COMPOSABLE_TAX_IDENTITIES or not account:
                continue
            accounts.setdefault((side, tax), set()).add(account)
            ids = evidence_ids.setdefault((side, tax), [])
            if item.evidence_id not in ids:
                ids.append(item.evidence_id)
    return {
        key: TaxLineCapability(
            key[0], key[1], frozenset(accounts[key]), tuple(evidence_ids[key])
        )
        for key in accounts
    }


LINE_CAPABILITIES = _line_capabilities()

REDUCED8_SEMANTICS = frozenset({
    JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value,
    JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value,
})
# 軽減8%の往復で一致した科目（REDUCED8_EVIDENCE_ID）。LINE_CAPABILITIES とは分ける（弥生などの経路を変えない）
REDUCED8_CAPABILITIES = {
    ("DEBIT", JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value): TaxLineCapability(
        "DEBIT", JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value,
        frozenset({"8661", "8521", "8681"}), (REDUCED8_EVIDENCE_ID,),
    ),
    ("CREDIT", JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value): TaxLineCapability(
        "CREDIT", JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value,
        frozenset({"9251", "6121"}), (REDUCED8_EVIDENCE_ID,),
    ),
}
REDUCED8_ROUNDING_VERIFIED_ACCOUNTS = frozenset({"6121"})
# 複合で軽減8%が入ってよいのは、往復した #6 の形と並びだけ
REDUCED8_VERIFIED_COMPOUND = {
    (2, 1): (
        ("DEBIT", JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value),
        ("DEBIT", JdlTaxSemantic.PURCHASE_10_INTERNAL.value),
    ),
}


# 輸出売上（0009 往復 2026-12-10、Reo の例外決定で1回だけ。tests/evidence/mf_jdl_0009_mixed_sales_export #3）。
# 一致したのは 借方 対象外（1311）／貸方 6121 輸出売（税区・方法 空欄、消費税 0）の 1対1、補助・取引先なしだけ。
# 複合・補助・取引先・ほかの科目は確かめていないので止める。MF の移行の画面でこの根拠つきで確認した対応のときだけ。
EXPORT_EVIDENCE_ID = MIXED_SALES_EVIDENCE_ID
EXPORT_CAPABILITIES = {
    ("CREDIT", JdlTaxSemantic.EXPORT_SALES.value): TaxLineCapability(
        "CREDIT", JdlTaxSemantic.EXPORT_SALES.value, frozenset({"6121"}), (EXPORT_EVIDENCE_ID,),
    ),
}


def is_mf_export_line(line: JournalLine, profile) -> bool:
    """MF の移行の画面で、輸出売上の往復の根拠つきで人が確認した対応の行か."""
    category = line.tax_info.category if line.tax_info else ""
    mapping = profile.tax_mappings.get(category) if profile is not None and category else None
    return bool(
        category == MF_EXPORT_SALES
        and mapping is not None
        and mapping.status is MappingStatus.USER_CONFIRMED
        and mapping.metadata.get("jdl_evidence_id") == EXPORT_EVIDENCE_ID
    )


def is_mf_reduced8_line(line: JournalLine, profile) -> bool:
    """MF の移行の画面で、軽減8%の往復の根拠つきで人が確認した対応の行か."""
    category = line.tax_info.category if line.tax_info else ""
    mapping = profile.tax_mappings.get(category) if profile is not None and category else None
    return bool(
        mapping is not None
        and mapping.status is MappingStatus.USER_CONFIRMED
        and mapping.metadata.get("jdl_evidence_id") == REDUCED8_EVIDENCE_ID
    )


def reduced8_tax_amount(amount: Decimal, rounding: JdlTaxRounding = JdlTaxRounding.FLOOR) -> Decimal:
    return (amount * Decimal("8") / Decimal("108")).quantize(Decimal("1"), rounding=_ROUNDING[rounding])


def reduced8_tax_gaps(line: JournalLine, side: str, tax: str, account: str, context: JdlTargetContext) -> tuple[str, ...]:
    """軽減8%の行の消費税: 往復で確かめた 8/108（切捨て、0009 の仕入 四捨五入・売上 切上げ）が会社の端数処理と同じになるときだけ."""
    gaps: list[str] = []
    explicit = line.tax_info.tax_amount if line.tax_info else None
    floor = reduced8_tax_amount(line.amount)
    if explicit is not None and explicit != floor:
        gaps.append("EXPLICIT_TAX_AMOUNT_UNVERIFIED")
    raw = line.amount * Decimal("8") / Decimal("108")
    every_rounding = {raw.quantize(Decimal("1"), rounding=item) for item in _ROUNDING.values()}
    if len(every_rounding) > 1:
        rounding = (
            context.purchase_tax_rounding if side == "DEBIT" else context.sales_tax_rounding
        )
        write = verified_write_rounding(tax, context)
        if rounding is JdlTaxRounding.UNCONFIRMED:
            gaps.append("JDL_TAX_ROUNDING_UNCONFIRMED")
        elif rounding is not write:
            gaps.append("EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED")
        written = reduced8_tax_amount(line.amount, write)
        if (
            tax == JdlTaxSemantic.SALES_REDUCED_8_EXTERNAL.value
            and account not in REDUCED8_ROUNDING_VERIFIED_ACCOUNTS
            and (
                raw.quantize(Decimal("1"), rounding=ROUND_DOWN) != raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
                or written != floor
            )
        ):
            gaps.append("TAX_AMOUNT_ROUNDING_UNVERIFIED")
    return tuple(gaps)


def verified_write_rounding(tax: str, context: JdlTargetContext) -> JdlTaxRounding:
    """元の CSV に税額がない行に書く税額の端数処理.

    切捨て（0002 ほか）に加えて、0009 で往復した「仕入 四捨五入」「売上 切上げ」だけ会社の端数で書く。
    それ以外（仕入 切上げ、売上 四捨五入、未確認）は切捨てで計算し、違いが出る仕訳は組み立ての検査が止める。"""
    purchase = tax in _PURCHASE_TAX_SEMANTICS
    rounding = context.purchase_tax_rounding if purchase else context.sales_tax_rounding
    if (purchase and rounding is JdlTaxRounding.HALF_UP) or (not purchase and rounding is JdlTaxRounding.CEILING):
        if context_is_verified(context):
            return rounding
    return JdlTaxRounding.FLOOR


def _uses_0009_evidence(line: JournalLine, tax: str, account: str, context: JdlTargetContext) -> bool:
    """製造原価の科目への課税仕入か、会社の端数で書く税額が切捨てと違う行（根拠は 0009 の往復）."""
    if tax in _PURCHASE_TAX_SEMANTICS and is_manufacturing_cost_account(account):
        return True
    if line.tax_info is not None and line.tax_info.tax_amount is not None:
        return False
    write = verified_write_rounding(tax, context)
    if write is JdlTaxRounding.FLOOR:
        return False
    if tax in _TEN_PERCENT_SEMANTICS:
        return company_rounded_tax(line.amount, write) != ten_percent_tax_amount(line.amount)
    if tax in REDUCED8_SEMANTICS:
        return reduced8_tax_amount(line.amount, write) != reduced8_tax_amount(line.amount)
    return False


def implicit_ten_percent_rounding_gap(
    amount: Decimal, side: str, tax: str, context: JdlTargetContext, account: str | None = None,
) -> str | None:
    """元の CSV に税額がない 10% の行（MF の仕訳帳）の税額.

    JDL は送った税額をそのまま保つ（0877、0009）。書く税額（verified_write_rounding）が会社の端数処理と違うと、
    黙って違う税額が入るので止める（端数が出ない金額と、切捨ての会社はそのまま）。
    会社の端数で書く売上は、0009 で往復した 6121 だけ。"""
    if tax not in _TEN_PERCENT_SEMANTICS:
        return None
    floor = ten_percent_tax_amount(amount)
    if {company_rounded_tax(amount, item) for item in _ROUNDING} == {floor}:
        return None
    rounding = context.purchase_tax_rounding if tax in _PURCHASE_TAX_SEMANTICS else context.sales_tax_rounding
    if rounding is JdlTaxRounding.UNCONFIRMED:
        # 端数処理を記録していない会社（482件の実データの会社など）は今までどおり。画面の税設定では必ず選ぶ
        return None
    written = company_rounded_tax(amount, verified_write_rounding(tax, context))
    if company_rounded_tax(amount, rounding) != written:
        return "TAX10_COMPANY_ROUNDING_UNVERIFIED"
    if (
        written != floor
        and tax == JdlTaxSemantic.SALES_10_EXTERNAL.value
        and account not in SALES10_ROUNDING_VERIFIED_ACCOUNTS
    ):
        return "TAX_AMOUNT_ROUNDING_UNVERIFIED"
    return None


def context_is_verified(context: JdlTargetContext) -> bool:
    return bool(
        context.product == "JDL IBEX 出納帳"
        and context.version == "35.5"
        and context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
        and context.effective_taxation_method is JdlTaxationMethod.STANDARD
        and context.effective_input_tax_credit_method is JdlInputTaxCreditMethod.PROPORTIONAL
        and context.confirmation_state is JdlContextConfirmationState.CONFIRMED
        and context.provenance is JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT
    )


def confirmed_mapping_is_in_scope(
    source_tax_category: str,
    mapping: MappingValue | None,
    context: JdlTargetContext,
) -> bool:
    """Check the Human tax choice against this narrow Evidence family."""
    spec = TAX_MAPPING_SPECS.get(source_tax_category)
    return bool(
        spec is not None
        and mapping is not None
        and mapping.status is MappingStatus.USER_CONFIRMED
        and (mapping.target_value, mapping.metadata.get("jdl_tax_scope", ""))
        == spec[:2]
        and mapping.metadata.get("jdl_evidence_id") == spec[2]
        and mapping.metadata.get("jdl_tax_processing_mode")
        == context.tax_processing_mode.value
        and context_is_verified(context)
        and mapping.metadata.get("jdl_tax_context_identity_sha256")
        == tax_context_identity_sha256(context)
    )


def confirmed_mapping_mismatch_fields(
    source_tax_category: str,
    mapping: MappingValue | None,
    context: JdlTargetContext,
) -> tuple[str, ...]:
    spec = TAX_MAPPING_SPECS.get(source_tax_category)
    expected = spec[:2] if spec is not None else None
    evidence_id = spec[2] if spec is not None else None
    mismatches: list[str] = []
    if not context_is_verified(context):
        mismatches.append("TAX_CONTEXT")
    if mapping is None or mapping.status is not MappingStatus.USER_CONFIRMED:
        return (*mismatches, "HUMAN_CONFIRMATION")
    if expected is None:
        mismatches.append("SOURCE_TAX_IDENTITY")
    else:
        if mapping.target_value != expected[0]:
            mismatches.append("TARGET_TAX_IDENTITY")
        if mapping.metadata.get("jdl_tax_scope", "") != expected[1]:
            mismatches.append("TARGET_TAX_SCOPE")
    if mapping.metadata.get("jdl_evidence_id") != evidence_id:
        mismatches.append("EVIDENCE_ID")
    if (
        mapping.metadata.get("jdl_tax_processing_mode")
        != context.tax_processing_mode.value
    ):
        mismatches.append("TAX_PROCESSING_MODE")
    saved_identity = mapping.metadata.get("jdl_tax_context_identity_sha256")
    if saved_identity != tax_context_identity_sha256(context):
        mismatches.append("TAX_CONTEXT_IDENTITY")
    return tuple(dict.fromkeys(mismatches))


def evidence_for_occurrence(
    source: JournalEntry,
    mapped: JournalEntry,
    context: JdlTargetContext,
    profile: ConversionProfile | None = None,
) -> MfTaxExcludedPatternEvidence | None:
    return match_evidence_for_occurrence(
        source, mapped, context, profile
    ).evidence


def match_evidence_for_occurrence(
    source: JournalEntry,
    mapped: JournalEntry,
    context: JdlTargetContext,
    profile: ConversionProfile | None = None,
) -> MfTaxEvidenceMatchResult:
    if not context_is_verified(context):
        return MfTaxEvidenceMatchResult(None, (), None, ("TAX_CONTEXT_MISMATCH",))
    identities = tuple(
        canonical_target_identity(
            source_account=source_line.account,
            source_subaccount=source_line.sub_account,
            side=source_line.side.value,
            mapped_account=mapped_line.account,
            mapped_subaccount=mapped_line.sub_account,
            context=context,
            profile=profile,
        )
        for source_line, mapped_line in zip(source.lines, mapped.lines, strict=True)
    )
    signature = tuple(
        (
            source_line.side.value,
            identity.account_code,
            identity.subaccount_code,
            target_tax_semantic(source_line, profile, context),
        )
        for source_line, identity in zip(source.lines, identities, strict=True)
    )
    has_partner = has_counterparty(source)
    exact = EVIDENCE_REGISTRY.exact(
        signature,
        trade_partner=has_partner,
    )
    identity_mismatches = tuple(
        dict.fromkeys(
            field
            for identity in identities
            for field in identity.mismatch_fields
        )
    )
    if exact is not None and not identity_mismatches and not tax_amount_gaps(source, signature, context):
        return MfTaxEvidenceMatchResult(
            exact,
            signature,
            exact.account_signature,
            (),
            exact.evidence_id,
            _pattern_id(exact),
        )
    composition_gaps: tuple[str, ...] = ()
    if not identity_mismatches:
        composed, composition_gaps = compose_capabilities(
            source, signature, has_partner=has_partner, context=context, profile=profile
        )
        if composed is not None:
            return MfTaxEvidenceMatchResult(
                composed,
                signature,
                composed.account_signature,
                (),
                composed.evidence_id,
                "COMPOSED",
            )
        # Only after the existing composition failed, and only inside the exact
        # company scope of the campaign Evidence: journals the existing Evidence
        # covers keep their evidence, profile and output rows.
        from accounting_converter.application import scoped_evidence_composition

        scoped, scoped_gaps = scoped_evidence_composition.compose_scoped(
            source, signature, has_partner=has_partner, context=context
        )
        if scoped is not None:
            return MfTaxEvidenceMatchResult(
                scoped, signature, scoped.account_signature, (), scoped.evidence_id, "SCOPED"
            )
        if scoped_gaps is not None:
            composition_gaps = scoped_gaps

    candidates = tuple(
        item for item in EVIDENCE
        if len(item.account_signature) == len(signature)
        and item.trade_partner == has_partner
        and tuple(row[0] for row in item.account_signature)
        == tuple(row[0] for row in signature)
    )
    expected = min(
        candidates,
        key=lambda item: sum(
            expected_field != actual_field
            for expected_row, actual_row in zip(
                item.account_signature, signature, strict=True
            )
            for expected_field, actual_field in zip(
                expected_row, actual_row, strict=True
            )
        ),
        default=None,
    )
    mismatches = [*identity_mismatches, *composition_gaps]
    if expected is None:
        mismatches.append("SHAPE_MISMATCH")
    else:
        for expected_row, actual_row in zip(
            expected.account_signature, signature, strict=True
        ):
            if expected_row[1] != actual_row[1]:
                mismatches.append("ACCOUNT_CODE_MISMATCH")
            if expected_row[2] != actual_row[2]:
                if (
                    not expected_row[2]
                    and actual_row[2]
                    and _target_subaccount_exists(
                        context, actual_row[1], actual_row[2]
                    )
                ):
                    mismatches.append("EVIDENCE_SCOPE_CHANGED_BY_MASTER")
                else:
                    mismatches.append("SUBACCOUNT_CODE_MISMATCH")
            if expected_row[3] != actual_row[3]:
                mismatches.append("TAX_CATEGORY_MISMATCH")
    return MfTaxEvidenceMatchResult(
        None,
        signature,
        expected.account_signature if expected is not None else None,
        tuple(dict.fromkeys(mismatches)),
        expected.evidence_id if expected is not None else None,
        _pattern_id(expected) if expected is not None else None,
    )


def compose_capabilities(
    source: JournalEntry,
    signature: tuple[tuple[str, str, str, str], ...],
    *,
    has_partner: bool,
    context: JdlTargetContext,
    profile=None,
) -> tuple[MfTaxExcludedPatternEvidence | None, tuple[str, ...]]:
    """Release a journal only when every independent capability has Evidence.

    Formal READY = shape AND every tax line AND account/subaccount AND
    description (trade partner). Each part cites the real JDL Evidence behind
    it; anything without Evidence returns a gap code instead.
    """
    gaps: list[str] = []
    support: list[str] = []
    debit_count = sum(row[0] == "DEBIT" for row in signature)
    shape = (debit_count, len(signature) - debit_count)
    shape_evidence = (
        COMPOSABLE_SHAPES.get(shape)
        or VERIFIED_COMPOUND_SHAPES.get(shape)
        or (NARROW_COMPOUND_SHAPES[shape][0] if shape in NARROW_COMPOUND_SHAPES else None)
    )
    if shape_evidence is None:
        gaps.append("SHAPE_UNVERIFIED_IN_TAX_CONTEXT")
    else:
        support.append(shape_evidence)
    taxed: list[tuple[JournalLine, str, str]] = []
    taxed_accounts: list[tuple[str, str, str, str]] = []
    for line, (side, account, subaccount, tax) in zip(
        source.lines, signature, strict=True
    ):
        if not account:
            gaps.append("ACCOUNT_CODE_MISMATCH")
            continue
        if subaccount in {"", PARENT_ONLY_CANONICAL_SUBACCOUNT} and context.parent_has_subaccounts(code=account):
            # JDL rejected blank subaccounts on 1311/1551 when the master has
            # subaccounts. Only an explicit Human target subaccount can fix it.
            gaps.append("SUBACCOUNT_REQUIRED_BY_MASTER")
        if tax == UNMAPPED_TAX:
            gaps.append("TAX_MAPPING_UNCONFIRMED")
            continue
        reduced8 = tax in REDUCED8_SEMANTICS and is_mf_reduced8_line(line, profile)
        export = tax == JdlTaxSemantic.EXPORT_SALES.value and is_mf_export_line(line, profile)
        if tax not in COMPOSABLE_TAX_IDENTITIES and not reduced8 and not export:
            gaps.append("TAX_IDENTITY_NOT_COMPOSABLE")
            continue
        capabilities = REDUCED8_CAPABILITIES if reduced8 else EXPORT_CAPABILITIES if export else LINE_CAPABILITIES
        capability = capabilities.get((side, tax))
        if capability is None:
            gaps.append("TAX_SIDE_UNVERIFIED")
            continue
        if not capability.covers(account):
            gaps.append("TAX_ACCOUNT_UNVERIFIED")
            continue
        support.extend(capability.evidence_ids)
        if tax != JdlTaxSemantic.NO_TAX.value:
            taxed.append((line, tax, subaccount))
            taxed_accounts.append((side, account, subaccount, tax))
        if _uses_0009_evidence(line, tax, account, context):
            support.append(MANUFACTURING_ROUNDING_EVIDENCE_ID)
        if reduced8:
            gaps.extend(reduced8_tax_gaps(line, side, tax, account, context))
            continue
        if export:
            # 往復したのは 1対1・補助なし・取引先なし・消費税 0（または空欄）だけ
            if shape != (1, 1):
                gaps.append("EXPORT_SHAPE_UNVERIFIED")
            if subaccount not in {"", PARENT_ONLY_CANONICAL_SUBACCOUNT}:
                gaps.append("TAX_SIDE_SUBACCOUNT_UNVERIFIED")
            if has_partner:
                gaps.append("EXPORT_PARTNER_UNVERIFIED")
            explicit = line.tax_info.tax_amount if line.tax_info else None
            if explicit not in {None, Decimal("0")}:
                gaps.append("EXPLICIT_TAX_AMOUNT_UNVERIFIED")
            continue
        explicit = line.tax_info.tax_amount if line.tax_info else None
        if explicit is not None:
            gap = explicit_tax_gap(explicit, line.amount, tax, context)
            if gap is not None:
                gaps.append(gap)
        else:
            gap = implicit_ten_percent_rounding_gap(line.amount, side, tax, context, account)
            if gap is not None:
                gaps.append(gap)
        if (
            tax == JdlTaxSemantic.SALES_10_EXTERNAL.value
            and not _tax_rounding_is_unambiguous(line.amount)
            and account not in SALES10_ROUNDING_VERIFIED_ACCOUNTS
        ):
            gaps.append("TAX_AMOUNT_ROUNDING_UNVERIFIED")
        elif tax == JdlTaxSemantic.SALES_10_EXTERNAL.value and not _tax_rounding_is_unambiguous(line.amount):
            support.append(SALES10_ROUNDING_EVIDENCE_ID)
    tax_side_subaccount_evidence = [
        tax_side_subaccount_evidence_id(side, tax, account)
        for side, account, subaccount, tax in taxed_accounts
        if subaccount not in {"", PARENT_ONLY_CANONICAL_SUBACCOUNT}
    ] if shape == (1, 1) else []
    if any(item is None for item in tax_side_subaccount_evidence):
        # 税のある側の補助は、往復が一致した課区×側（科目を絞ったものは科目も）だけ。
        # ほかは出力前の検査でも止まるので、ここで同じ理由を返す。
        gaps.append("TAX_SIDE_SUBACCOUNT_UNVERIFIED")
    else:
        support.extend(dict.fromkeys(tax_side_subaccount_evidence))
    reduced8_taxed = tuple((line.side.value, tax) for line, tax, _ in taxed)
    narrow_ok = shape in NARROW_COMPOUND_SHAPES and narrow_compound_allowed(shape, signature)
    if any(tax in REDUCED8_SEMANTICS for _side, tax in reduced8_taxed) and shape != (1, 1) and not narrow_ok:
        # 複合は往復した #6 の形・並びだけ（どの行も補助なし）
        if REDUCED8_VERIFIED_COMPOUND.get(shape) != reduced8_taxed or any(
            subaccount not in {"", PARENT_ONLY_CANONICAL_SUBACCOUNT}
            for _side, _account, subaccount, _tax in signature
        ):
            gaps.append("REDUCED8_SHAPE_UNVERIFIED")
    if shape in NARROW_COMPOUND_SHAPES and not narrow_ok:
        gaps.append("SHAPE_TAX_COMBINATION_UNVERIFIED")
    generic_compound = shape in VERIFIED_COMPOUND_SHAPES or shape in NARROW_COMPOUND_SHAPES
    gaps.extend(
        gap for gap in shape_tax_combination_gaps(
            shape, tuple((line.side.value, tax) for line, tax, _ in taxed)
        )
        if gap != "SHAPE_UNVERIFIED_IN_TAX_CONTEXT"  # already checked above
        and not (narrow_ok and gap == "MULTIPLE_TAXED_LINES_UNVERIFIED")  # 往復した組み合わせ
    )
    if narrow_ok and len(taxed) > 1:
        support.append(MIXED_SALES_EVIDENCE_ID)
    profile: JdlEvidenceProfile | None = None
    if shape == (1, 1) and len(taxed) <= 1:
        profile = (
            TAXED_IDENTITY_PROFILES_1D1C[taxed[0][1]]
            if taxed else JdlEvidenceProfile.MF_NO_TAX_PROPORTIONAL_1111
        )
    elif shape == (2, 2):
        if not taxed and len(signature) == 4 and not _two_paired_rows(source):
            # The untaxed 2D2C Evidence is two rows of one debit + one credit.
            gaps.append("SHAPE_TAX_COMBINATION_UNVERIFIED")
        if "SHAPE_TAX_COMBINATION_UNVERIFIED" not in gaps:
            if taxed:
                profile = JdlEvidenceProfile.MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL
            else:
                profile = JdlEvidenceProfile.MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL
                # Cite the untaxed 2D2C round trip, not P01 (a taxed 2D2C).
                support = [item for item in support if item != COMPOSABLE_SHAPES[(2, 2)]]
                support.append(UNTAXED_2D2C_EVIDENCE_ID)
    elif generic_compound:
        profile = JdlEvidenceProfile.MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL
    if has_partner:
        partner_evidence = TRADE_PARTNER_DESCRIPTION_EVIDENCE.get(shape)
        if partner_evidence is None:
            gaps.append("TRADE_PARTNER_SHAPE_UNVERIFIED")
        elif shape == (2, 2) and taxed and taxed[0][2]:
            support.append(
                "EVID-MF-JDL-TRADE-PARTNER-2D2C-TAXABLE-DESCRIPTION-ROUNDTRIP-001"
            )
        else:
            support.append(partner_evidence)
    if gaps or profile is None:
        return None, tuple(dict.fromkeys(gaps or ["SHAPE_TAX_COMBINATION_UNVERIFIED"]))
    return (
        MfTaxExcludedPatternEvidence(
            COMPOSITION_ROUTE_ID,
            signature,
            profile,
            has_partner,
            tuple(dict.fromkeys(support)),
        ),
        (),
    )


def tax_amount_gaps(source: JournalEntry, signature, context: JdlTargetContext) -> tuple[str, ...]:
    """Amount conditions that hold for exact Evidence too (same rules as composition).

    Explicit source tax must survive JDL unchanged under either reading (kept or
    recomputed with the company's rounding), and 課税売上10% amounts where floor
    and half-up differ are verified only on SALES10_ROUNDING_VERIFIED_ACCOUNTS.
    """
    gaps = []
    for line, (side, account, _, tax) in zip(source.lines, signature, strict=True):
        explicit = line.tax_info.tax_amount if line.tax_info else None
        if explicit is not None:
            gap = explicit_tax_gap(explicit, line.amount, tax, context)
            if gap is not None:
                gaps.append(gap)
        else:
            gap = implicit_ten_percent_rounding_gap(line.amount, side, tax, context, account)
            if gap is not None:
                gaps.append(gap)
        if (
            tax == JdlTaxSemantic.SALES_10_EXTERNAL.value
            and not _tax_rounding_is_unambiguous(line.amount)
            and account not in SALES10_ROUNDING_VERIFIED_ACCOUNTS
        ):
            gaps.append("TAX_AMOUNT_ROUNDING_UNVERIFIED")
    return tuple(gaps)


def narrow_compound_allowed(shape: tuple[int, int], signature) -> bool:
    """NARROW_COMPOUND_SHAPES の形で、往復した課税行の組み合わせと同じで、どの行も補助なしか."""
    allowed = NARROW_COMPOUND_SHAPES.get(shape)
    if allowed is None:
        return False
    taxed = tuple(
        (side, tax) for side, _account, _subaccount, tax in signature
        if tax != JdlTaxSemantic.NO_TAX.value
    )
    accounts = NARROW_TAXED_ACCOUNTS.get(taxed)
    if accounts is not None and any(
        account not in accounts
        for _side, account, _subaccount, tax in signature
        if tax != JdlTaxSemantic.NO_TAX.value
    ):
        return False
    return taxed in allowed[1] and all(
        subaccount in {"", PARENT_ONLY_CANONICAL_SUBACCOUNT}
        for _side, _account, subaccount, _tax in signature
    )


def shape_tax_combination_gaps(
    shape: tuple[int, int], taxed: tuple[tuple[str, str], ...]
) -> tuple[str, ...]:
    """Which shape x taxed-line combinations have real JDL Evidence.

    taxed: (side, JDL tax semantic) of every line that is not NO_TAX. Depends
    only on the journal's structure and tax semantics, not on account mapping,
    so it can be checked before the Human has mapped the accounts.
    """
    gaps = []
    if shape not in COMPOSABLE_SHAPES and shape not in VERIFIED_COMPOUND_SHAPES:
        gaps.append("SHAPE_UNVERIFIED_IN_TAX_CONTEXT")
    if len(taxed) > 1 and shape not in VERIFIED_COMPOUND_SHAPES:
        gaps.append("MULTIPLE_TAXED_LINES_UNVERIFIED")
    # 2D2C Evidence: P01 (exactly one debit 課税仕入 10% line) and the Yayoi
    # untaxed 2D2C (no taxed line; its two-row structure is checked by the caller).
    if shape == (2, 2) and taxed not in VERIFIED_2D2C_TAXED:
        gaps.append("SHAPE_TAX_COMBINATION_UNVERIFIED")
    return tuple(gaps)


VERIFIED_2D2C_TAXED = {
    (("DEBIT", JdlTaxSemantic.PURCHASE_10_INTERNAL.value),): "EVID-MF-JDL-TAX-EXCLUDED-PROPORTIONAL-P01-2D2C-PURCHASE-10-001",
    (): UNTAXED_2D2C_EVIDENCE_ID,
}


_ROUNDING = {
    JdlTaxRounding.FLOOR: ROUND_DOWN,
    JdlTaxRounding.HALF_UP: ROUND_HALF_UP,
    JdlTaxRounding.CEILING: ROUND_UP,
}


def company_rounded_tax(amount: Decimal, rounding: JdlTaxRounding) -> Decimal:
    """10% tax included in a gross amount, rounded by a JDL company 端数処理 setting."""
    return (amount * Decimal("10") / Decimal("110")).quantize(Decimal("1"), rounding=_ROUNDING[rounding])


def explicit_tax_gap(explicit: Decimal, amount: Decimal, tax: str, context: JdlTargetContext) -> str | None:
    """Whether an explicit source tax amount can be handed to JDL unchanged.

    Evidence: JDL accepted and re-exported explicit amounts equal to the floor
    value (0872, 0877), on a company whose 端数処理 setting was not recorded.
    So it is unknown whether JDL keeps an explicit amount or recomputes it with
    the target company's setting. A value is safe only when both readings give
    the same result: explicit == floor == the target company's rounding.
    """
    if tax == JdlTaxSemantic.PURCHASE_10_INTERNAL.value:
        rounding = context.purchase_tax_rounding
    elif tax == JdlTaxSemantic.SALES_10_EXTERNAL.value:
        rounding = context.sales_tax_rounding
    else:
        return None if explicit == 0 else "EXPLICIT_TAX_AMOUNT_UNVERIFIED"
    floor = ten_percent_tax_amount(amount)
    every_rounding = {company_rounded_tax(amount, item) for item in _ROUNDING}
    if every_rounding == {explicit}:
        return None  # no fraction: every setting gives this value
    if rounding is JdlTaxRounding.UNCONFIRMED:
        return "JDL_TAX_ROUNDING_UNCONFIRMED"
    company = company_rounded_tax(amount, rounding)
    if explicit == floor == company:
        return None
    if explicit == company:
        # Matches the target setting but not the verified floor values: safe
        # if JDL keeps or recomputes with the setting; unproven otherwise.
        return "EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED"
    if explicit == floor:
        # JDL may recompute with the company setting and change the amount.
        return "EXPLICIT_TAX_KEEP_UNVERIFIED"
    # Neither rule (e.g. purchase-credit ratio applied, or a source-side rule).
    return "EXPLICIT_TAX_AMOUNT_UNVERIFIED"


def _two_paired_rows(entry: JournalEntry) -> bool:
    rows = journal_physical_rows(entry)
    return rows is not None and len(rows) == 2 and all(
        row.debit is not None and row.credit is not None for row in rows
    )


def _tax_rounding_is_unambiguous(amount: Decimal) -> bool:
    """Only amounts where floor and half-up agree match the verified 1100->100."""
    raw = amount * Decimal("10") / Decimal("110")
    return raw.quantize(Decimal("1"), rounding=ROUND_DOWN) == raw.quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )


_EXPLICIT_SOURCE_TAX_SEMANTICS = frozenset({
    JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value,
    JdlTaxSemantic.PURCHASE_10_TRANSITIONAL_80_INTERNAL.value,
})
_TEN_PERCENT_SEMANTICS = frozenset({
    JdlTaxSemantic.PURCHASE_10_INTERNAL.value,
    JdlTaxSemantic.SALES_10_EXTERNAL.value,
})
_PURCHASE_TAX_SEMANTICS = frozenset({
    JdlTaxSemantic.PURCHASE_10_INTERNAL.value,
    JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value,
})


def target_tax_amount(
    semantic: str, source_line: JournalLine, amount: Decimal, context: JdlTargetContext | None = None,
) -> Decimal | None:
    """The 消費税 apply_tax_literals writes for this JDL semantic (None = left blank).

    10% purchase / sales: the explicit source tax, else the verified floor rule (composition blocks
    explicit amounts that differ from the verified rule, so in formal output both agree).
    軽減8% / 10%免80: the source's own explicit tax as given (scoped Evidence accepts only the exact
    relations JDL kept). Every other semantic carries no tax amount.
    """
    explicit = source_line.tax_info.tax_amount if source_line.tax_info else None
    if semantic in _TEN_PERCENT_SEMANTICS:
        if explicit is not None:
            return explicit
        rounding = verified_write_rounding(semantic, context) if context is not None else JdlTaxRounding.FLOOR
        return company_rounded_tax(amount, rounding)
    if semantic in _EXPLICIT_SOURCE_TAX_SEMANTICS:
        return explicit
    return None


def ten_percent_tax_amount(amount: Decimal) -> Decimal:
    return (amount * Decimal("10") / Decimal("110")).quantize(
        Decimal("1"), rounding=ROUND_DOWN
    )


def _pattern_id(evidence: MfTaxExcludedPatternEvidence) -> str:
    for part in evidence.evidence_id.split("-"):
        if len(part) == 3 and part.startswith("P") and part[1:].isdigit():
            return part
    return "UNKNOWN"


def _target_subaccount_exists(
    context: JdlTargetContext,
    parent_code: str,
    subaccount_code: str,
) -> bool:
    return any(
        item.parent_account_code == parent_code
        and item.output_code.zfill(4) == subaccount_code.zfill(4)
        for item in context.subaccounts
    )


def canonical_target_identity(
    *,
    source_account: str | None,
    source_subaccount: str | None,
    side: str,
    mapped_account: str | None,
    mapped_subaccount: str | None,
    context: JdlTargetContext,
    profile: ConversionProfile | None,
) -> CanonicalTargetIdentity:
    account_code, account_mismatches = _account_code(
        source_account, mapped_account, context, profile
    )
    subaccount_code, subaccount_mismatches = _subaccount_code(
        source_account,
        source_subaccount,
        side,
        mapped_account,
        mapped_subaccount,
        account_code,
        context,
        profile,
    )
    return CanonicalTargetIdentity(
        account_code,
        subaccount_code,
        tuple(dict.fromkeys((*account_mismatches, *subaccount_mismatches))),
    )


def apply_verified_tax_semantics(
    source: JournalEntry,
    mapped: JournalEntry,
    context: JdlTargetContext,
    profile: ConversionProfile | None = None,
) -> JournalEntry:
    evidence = evidence_for_occurrence(source, mapped, context, profile)
    if evidence is None:
        return mapped
    return apply_tax_literals(
        source, mapped, evidence.evidence_id, profile=profile, context=context
    )


def apply_tax_literals(
    source: JournalEntry,
    mapped: JournalEntry,
    evidence_id: str,
    *,
    profile,
    context: JdlTargetContext,
) -> JournalEntry:
    """Write the verified JDL tax literal for each MF tax identity.

    Callers decide whether the journal may use these literals; probe generation
    calls this directly with a PENDING Evidence ID, production only through
    apply_verified_tax_semantics.
    """
    lines = []
    for source_line, mapped_line in zip(source.lines, mapped.lines, strict=True):
        semantic = target_tax_semantic(source_line, profile, context)
        if semantic == JdlTaxSemantic.PURCHASE_10_INTERNAL.value:
            base = mapped_line.tax_info or TaxInfo()
            info = replace(
                base,
                category="10%",
                rate=Decimal("10"),
                tax_inclusion="INCLUDED",
                tax_amount=target_tax_amount(semantic, source_line, mapped_line.amount, context),
                metadata={
                    **base.metadata,
                    "jdl_tax_scope": "仕　入",
                    "jdl_tax_input_method": "内税",
                    "jdl_evidence_id": evidence_id,
                },
            )
            lines.append(replace(mapped_line, tax_info=info))
        elif semantic == JdlTaxSemantic.SALES_10_EXTERNAL.value:
            # 0872 literal: 売　上 / 10% / 外税 / explicit tax amount.
            info = TaxInfo(
                category="10%",
                rate=Decimal("10"),
                tax_inclusion="EXCLUDED",
                tax_amount=target_tax_amount(semantic, source_line, mapped_line.amount, context),
                metadata={
                    "jdl_tax_scope": "売　上",
                    "jdl_tax_input_method": "外税",
                    "jdl_evidence_id": evidence_id,
                },
            )
            lines.append(replace(mapped_line, tax_info=info))
        elif semantic in REDUCED8_SEMANTICS and is_mf_reduced8_line(source_line, profile):
            # EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001: 仕　入/軽減8%/内税・売　上/軽減8%/外税、消費税は 8/108 の切捨て
            # （MF の CSV に税額はない。組み立ての検査が、切捨てと会社の端数処理が同じになるときだけ通す）
            literal = JDL_TAX_LITERALS[JdlTaxSemantic(semantic)]
            explicit = source_line.tax_info.tax_amount if source_line.tax_info else None
            info = TaxInfo(
                category=literal.category,
                rate=Decimal("8"),
                tax_inclusion="EXCLUDED" if literal.input_method == "外税" else "INCLUDED",
                reduced_rate=True,
                tax_amount=(
                    explicit if explicit is not None
                    else reduced8_tax_amount(mapped_line.amount, verified_write_rounding(semantic, context))
                    if context is not None else reduced8_tax_amount(mapped_line.amount)
                ),
                metadata={
                    "jdl_tax_scope": literal.scope,
                    "jdl_tax_input_method": literal.input_method,
                    "jdl_evidence_id": evidence_id,
                },
            )
            lines.append(replace(mapped_line, tax_info=info))
        elif semantic in {
            JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value,
            JdlTaxSemantic.PURCHASE_10_TRANSITIONAL_80_INTERNAL.value,
        }:
            # 2026-11-05 literals (仕　入 / 軽減8% or 10%免80 / 内税). The explicit tax is
            # the source's own amount; scoped_evidence accepts only the exact
            # relations JDL kept, so nothing is computed here.
            literal = JDL_TAX_LITERALS[JdlTaxSemantic(semantic)]
            reduced = semantic == JdlTaxSemantic.PURCHASE_REDUCED_8_INTERNAL.value
            info = TaxInfo(
                category=literal.category,
                rate=Decimal("8") if reduced else Decimal("10"),
                tax_inclusion="INCLUDED",
                reduced_rate=True if reduced else None,
                tax_amount=target_tax_amount(semantic, source_line, mapped_line.amount, context),
                metadata={
                    "jdl_tax_scope": literal.scope,
                    "jdl_tax_input_method": literal.input_method,
                    "jdl_evidence_id": evidence_id,
                },
            )
            lines.append(replace(mapped_line, tax_info=info))
        elif semantic in {
            JdlTaxSemantic.NON_TAXABLE_PURCHASE.value,
            JdlTaxSemantic.NON_TAXABLE_SALES.value,
            JdlTaxSemantic.EXPORT_SALES.value,
        }:
            # 0870/0876 literal: 課区 only; 税区, 税入力方法 and tax amount blank.
            # MF の輸出売上は、0009 で往復したとおり消費税 0 を書く（空欄では確かめていない）
            mf_export = semantic == JdlTaxSemantic.EXPORT_SALES.value and is_mf_export_line(source_line, profile)
            info = TaxInfo(
                category="",
                tax_amount=Decimal("0") if mf_export else None,
                metadata={
                    "jdl_tax_scope": JDL_TAX_LITERALS[JdlTaxSemantic(semantic)].scope,
                    "jdl_evidence_id": evidence_id,
                },
            )
            lines.append(replace(mapped_line, tax_info=info))
        else:
            lines.append(replace(mapped_line, tax_info=None))
    return replace(mapped, lines=lines)


def _account_code(
    source_value: str | None,
    mapped_value: str | None,
    context: JdlTargetContext,
    profile: ConversionProfile | None,
) -> tuple[str, tuple[str, ...]]:
    mapping = (
        profile.account_mappings.get(source_value or "")
        if profile is not None else None
    )
    if mapping is not None and mapping.status is MappingStatus.USER_CONFIRMED:
        code = mapping.metadata.get("target_code", "")
        matches = tuple(
            item for item in context.account_master
            if item.target_master_code == code
        )
        if len(matches) == 1:
            identity = matches[0]
            saved_names = {
                value for value in (
                    mapping.metadata.get("target_printed_name"),
                    mapping.metadata.get("target_formal_name"),
                ) if value
            }
            if not saved_names and mapping.target_value:
                saved_names.add(mapping.target_value)
            current_names = {
                identity.mapping_value,
                identity.target_name,
                identity.target_formal_name,
            }
            if saved_names & current_names:
                return code, ()
            return "", ("ACCOUNT_IDENTITY_MISMATCH",)
        return "", ("ACCOUNT_CODE_MISMATCH",)
    matches = tuple(
        item
        for item in context.account_master
        if mapped_value in {
            item.mapping_value,
            item.target_name,
            item.target_formal_name,
        }
    )
    if len(matches) == 1:
        return matches[0].target_master_code, ()
    return "", ("ACCOUNT_CODE_MISMATCH",)


def _subaccount_code(
    source_account: str | None,
    source_value: str | None,
    side: str,
    mapped_account: str | None,
    mapped_value: str | None,
    parent_code: str,
    context: JdlTargetContext,
    profile: ConversionProfile | None,
) -> tuple[str, tuple[str, ...]]:
    mapping = None
    if profile is not None and source_value:
        mapping = profile.subaccount_context_mappings.get(
            MappingKey(
                MappingType.SUBACCOUNT, source_value, source_account, side
            )
        )
    if is_confirmed_parent_only(mapping):
        if (
            canonical_subaccount_target(mapping)
            != PARENT_ONLY_CANONICAL_SUBACCOUNT
            or mapped_value not in {None, PARENT_ONLY_CANONICAL_SUBACCOUNT}
        ):
            return "", ("PARENT_ONLY_REPRESENTATION_MISMATCH",)
        return PARENT_ONLY_CANONICAL_SUBACCOUNT, ()
    if not mapped_value:
        return "", ()
    if mapping is not None and mapping.status is MappingStatus.USER_CONFIRMED:
        code = mapping.metadata.get("output_code") or mapping.metadata.get(
            "target_code", ""
        )
        matches = tuple(
            item for item in context.subaccounts
            if item.parent_account_code == parent_code
            and item.output_code.zfill(4) == code.zfill(4)
            and mapping.target_value in {
                item.mapping_value, item.target_name, item.output_name,
            }
            and mapped_value in {
                item.mapping_value, item.target_name, item.output_name,
            }
        )
        if len(matches) == 1:
            return code.zfill(4), ()
        return "", ("SUBACCOUNT_CODE_MISMATCH",)
    matches = tuple(
        item for item in context.subaccounts
        if (
            item.parent_account_code == parent_code
            or item.parent_account == mapped_account
        )
        and mapped_value in {
            item.mapping_value,
            item.target_name,
            item.output_name,
        }
    )
    if len(matches) == 1:
        return matches[0].output_code.zfill(4), ()
    return "", ("SUBACCOUNT_CODE_MISMATCH",)
