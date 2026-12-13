from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import (
    MoneyForwardInputAdapter,
    MoneyForwardStructuralValidator,
)
from accounting_converter.adapters.output.jdl import (
    individual_excluded_context,
    simplified_excluded_context,
    TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID,
    ExplicitJdlEvidenceRoutePolicy,
    JdlEvidenceProfile,
    JdlInputTaxCreditMethod,
    JdlTargetContext,
    JdlTaxationMethod,
    jdl_ibex_35_5_output_profile,
)
from accounting_converter.application.conversion import (
    ConversionRequest,
    ConversionResult,
    ConversionService,
)
from accounting_converter.application.first_release_workflow import (
    FirstReleasePreparedConversion,
    FirstReleaseReadiness,
    FirstReleaseSummary,
)
from accounting_converter.application.journal_route import JournalRouteResult
from accounting_converter.application.mapping_engine import MappingEngine
from accounting_converter.application.mapping_review import MappingRequirementExtractor
from accounting_converter.application.moneyforward_jdl_loss import (
    MoneyForwardToJdlLossRule,
    moneyforward_verified_description_rows,
)
from accounting_converter.application.moneyforward_description_replacement import (
    MoneyForwardDescriptionReplacementPolicy,
)
from accounting_converter.application.moneyforward_trade_partner import (
    MoneyForwardTradePartnerDescriptionPolicy,
    TRADE_PARTNER_2D2C_TAXABLE_EVIDENCE_ID,
    TRADE_PARTNER_2D2C_TAXABLE_NO_SUBACCOUNT_EVIDENCE_ID,
)
from accounting_converter.application.moneyforward_tax_excluded_evidence import (
    apply_verified_tax_semantics,
    confirmed_mapping_mismatch_fields as tax_excluded_mapping_mismatch_fields,
    context_is_verified as tax_excluded_proportional_context_verified,
    match_evidence_for_occurrence as match_tax_excluded_proportional_evidence,
)
from accounting_converter.application.opening_balance_check import (
    find_opening_balance_candidates,
    stop_reason as opening_stop_reason,
)
from accounting_converter.application.profile_preflight import mapping_rule_set_from_profile
from accounting_converter.application.validation_pipeline import ValidationPipeline
from accounting_converter.domain.conversion_profile import (
    ConversionProfile,
    LossPolicy,
    TRADE_PARTNER_TRANSFORMATION_KEY,
)
from accounting_converter.domain.journal import JournalEntry, JournalLine, Side
from accounting_converter.domain.mapping import MappingStatus
from accounting_converter.domain.profile import FormatProfile
from accounting_converter.domain.validation import BalanceRule
from accounting_converter.infrastructure.adapter_registry import (
    AdapterAvailabilityStatus,
    AdapterRegistry,
    production_adapter_registry,
)
from accounting_converter.infrastructure.jdl_target_context_loader import (
    JdlTargetContextLoader,
)
from accounting_converter.infrastructure.local_diagnostic_log import log_local_event
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
from accounting_converter.profiles.known_formats import (
    jdl_ibex_cashbook_official_journal_import_schema_definition,
    moneyforward_cloud_journal_export_observed_schema,
)


_COMPOUND_PROFILES = {
    (1, 3): JdlEvidenceProfile.COMPOUND_1D3C_LINE_DESCRIPTIONS,
    (2, 1): JdlEvidenceProfile.COMPOUND_2D1C_LINE_DESCRIPTIONS,
    (2, 2): JdlEvidenceProfile.COMPOUND_2D2C_LINE_DESCRIPTIONS,
    (2, 3): JdlEvidenceProfile.COMPOUND_2D3C_LINE_DESCRIPTIONS,
    (4, 6): JdlEvidenceProfile.COMPOUND_4D6C_LINE_DESCRIPTIONS,
    (5, 7): JdlEvidenceProfile.COMPOUND_5D7C_LINE_DESCRIPTIONS,
    (5, 8): JdlEvidenceProfile.COMPOUND_5D8C_LINE_DESCRIPTIONS,
}


_TAX_ROUTES = {
    (Side.DEBIT, "課税仕入 10%", True): (
        JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111,
        "EVID-JDL-MF-TAX-PURCHASE-10-SUBACCOUNT-ROUNDTRIP-001",
    ),
    (Side.DEBIT, "課税仕入 10%", False): (
        JdlEvidenceProfile.TAX_INCLUDED_1111,
        "EVID-JDL-MF-TAX-PURCHASE-10-ROUNDTRIP-001",
    ),
    (Side.CREDIT, "課税売上 10%", True): (
        JdlEvidenceProfile.TAX_SALES_10_SUBACCOUNT_INCLUDED_1111,
        "EVID-JDL-MF-TAX-SALES-10-SUBACCOUNT-ROUNDTRIP-001",
    ),
    (Side.DEBIT, "課税仕入 (軽)8%", True): (
        JdlEvidenceProfile.TAX_PURCHASE_REDUCED_8_INCLUDED_1111,
        "EVID-JDL-MF-TAX-PURCHASE-REDUCED-8-SUBACCOUNT-ROUNDTRIP-001",
    ),
    (Side.CREDIT, "課税売上 (軽)8%", True): (
        JdlEvidenceProfile.TAX_SALES_REDUCED_8_SUBACCOUNT_INCLUDED_1111,
        "EVID-JDL-MF-TAX-SALES-REDUCED-8-SUBACCOUNT-ROUNDTRIP-001",
    ),
    (Side.DEBIT, "非課税仕入", True): (
        JdlEvidenceProfile.TAX_NON_TAXABLE_PURCHASE_SUBACCOUNT_INCLUDED_1111,
        "EVID-JDL-MF-TAX-NONTAXABLE-PURCHASE-SUBACCOUNT-ROUNDTRIP-001",
    ),
    (Side.CREDIT, "非課税売上", True): (
        JdlEvidenceProfile.TAX_NON_TAXABLE_SALES_SUBACCOUNT_INCLUDED_1111,
        "EVID-JDL-MF-TAX-NONTAXABLE-SALES-SUBACCOUNT-ROUNDTRIP-001",
    ),
    (Side.DEBIT, "対象外", True): (
        JdlEvidenceProfile.TAX_OUT_OF_SCOPE_SUBACCOUNT_INCLUDED_1111,
        "EVID-JDL-MF-TAX-OUT-OF-SCOPE-SUBACCOUNT-ROUNDTRIP-001",
    ),
}


# 税込・補助なしの 1対1（全体レビュー 2026-12-08）。会社の種類ごとに、実機往復（0003 TIM 28件・0008 TIS 34件）で
# 一致した (側, MF の税区分) だけ。科目に補助があれば使わない（補助つきは _TAX_ROUTES の別の根拠）
_INCLUDED_STANDARD_INDIVIDUAL_ROUTES = frozenset({
    (Side.DEBIT, "課税仕入 10%"),
    (Side.DEBIT, "課税仕入 (軽)8%"),
    (Side.CREDIT, "課税売上 10%"),
    (Side.CREDIT, "課税売上 (軽)8%"),
    (Side.DEBIT, "非課税仕入"),
    (Side.DEBIT, "対象外"),
})
_INCLUDED_SIMPLIFIED_ROUTES = _INCLUDED_STANDARD_INDIVIDUAL_ROUTES | {(Side.CREDIT, "非課税売上")}
# 税抜・簡易（0004 の往復 EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001、Reo の例外決定で1回だけ）で一致した (側, MF の税区分)。
# 補助なしの 1対1 だけ。科目と端数は _excluded_simplified_reason が、税抜の経路の科目ごとの決まりのまま見る
_EXCLUDED_SIMPLIFIED_ROUTES = _INCLUDED_SIMPLIFIED_ROUTES
# (側, MF の税区分) → (JDL の税の意味, 税率)。科目ごとの決まりを引くため
_EXCLUDED_SIMPLIFIED_SEMANTICS = {
    (Side.DEBIT, "課税仕入 10%"): ("JDL_PURCHASE_10_INTERNAL", 10),
    (Side.DEBIT, "課税仕入 (軽)8%"): ("JDL_PURCHASE_REDUCED_8_INTERNAL", 8),
    (Side.CREDIT, "課税売上 10%"): ("JDL_SALES_10_EXTERNAL", 10),
    (Side.CREDIT, "課税売上 (軽)8%"): ("JDL_SALES_REDUCED_8_EXTERNAL", 8),
    (Side.DEBIT, "非課税仕入"): ("JDL_NON_TAXABLE_PURCHASE", None),
    (Side.CREDIT, "非課税売上"): ("JDL_NON_TAXABLE_SALES", None),
}
# 税抜・原則・個別対応（0007 の往復 EVID-MF-JDL-35-5-INDIVIDUAL-0007-ROUNDTRIP-001、1回だけ）で一致した (側, MF の税区分)。
# 補助なしの 1対1 だけ。売上は 10% だけ（軽減8%の売上は往復していない）。科目と端数は _excluded_simplified_reason が見る
_EXCLUDED_INDIVIDUAL_ROUTES = frozenset({
    *((Side.DEBIT, f"{prefix} {rate}") for prefix in ("課税仕入", "共通課税仕入", "非課税対応仕入")
      for rate in ("10%", "(軽)8%")),
    (Side.CREDIT, "課税売上 10%"),
    (Side.DEBIT, "非課税仕入"),
    (Side.CREDIT, "非課税売上"),
    (Side.DEBIT, "対象外"),
})
# 用途区分の違う仕入も、科目ごとの決まり（どの科目に仕入の税区分を入れてよいか）は課税仕入と同じ表で見る
_EXCLUDED_INDIVIDUAL_SEMANTICS = {
    **{(Side.DEBIT, f"{prefix} 10%"): ("JDL_PURCHASE_10_INTERNAL", 10)
       for prefix in ("課税仕入", "共通課税仕入", "非課税対応仕入")},
    **{(Side.DEBIT, f"{prefix} (軽)8%"): ("JDL_PURCHASE_REDUCED_8_INTERNAL", 8)
       for prefix in ("課税仕入", "共通課税仕入", "非課税対応仕入")},
    (Side.CREDIT, "課税売上 10%"): ("JDL_SALES_10_EXTERNAL", 10),
    (Side.DEBIT, "非課税仕入"): ("JDL_NON_TAXABLE_PURCHASE", None),
    (Side.CREDIT, "非課税売上"): ("JDL_NON_TAXABLE_SALES", None),
}
EXCLUDED_INDIVIDUAL_SUBACCOUNT_REASON = (
    "税抜経理・個別対応方式の JDL の会社では、補助科目のある科目を使う仕訳は、まだ確かめていないため止めています。"
    "補助科目のない科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)
EXCLUDED_INDIVIDUAL_ACCOUNT_REASON = (
    "税抜経理・個別対応方式の JDL の会社で、この科目にこの税区分を入れる形は、まだ確かめていないため止めています"
    "（売上は売上高など、実機で確かめた科目だけ）。近い科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)
EXCLUDED_INDIVIDUAL_COMPOUND_REASON = (
    "税抜経理・個別対応方式の JDL の会社では、1対1（借方1行・貸方1行）の仕訳だけ確かめています。"
    "複数行の仕訳は止めています。1行ずつの仕訳に分けるか、お問い合わせ窓口にご連絡ください。"
)
EXCLUDED_SIMPLIFIED_SUBACCOUNT_REASON = (
    "税抜経理・簡易課税の JDL の会社では、補助科目のある科目を使う仕訳は、まだ確かめていないため止めています。"
    "補助科目のない科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)
EXCLUDED_SIMPLIFIED_ACCOUNT_REASON = (
    "税抜経理・簡易課税の JDL の会社で、この科目にこの税区分を入れる形は、まだ確かめていないため止めています"
    "（売上は売上高・雑収入など、実機で確かめた科目だけ）。近い科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)
EXCLUDED_SIMPLIFIED_COMPOUND_REASON = (
    "税抜経理・簡易課税の JDL の会社で、複数行の仕訳は「借方に仕入2行（10%と10%、または軽減8%と10%の順）・"
    "貸方に支払1行」の形だけ確かめています。ほかの形は止めています。1行ずつの仕訳に分けるか、お問い合わせ窓口にご連絡ください。"
)
# 税抜・簡易の 2D1C（0004 の往復 EVID-MF-JDL-35-5-SIMPLIFIED-2D1C-PURCHASE-0004-ROUNDTRIP-001、Reo の例外決定で1回だけ）
# で一致した借方の並び。売上を含む複合やほかの形には広げない
_EXCLUDED_SIMPLIFIED_2D1C_ORDERS = frozenset({
    ("課税仕入 10%", "課税仕入 10%"),
    ("課税仕入 (軽)8%", "課税仕入 10%"),
})
EXCLUDED_SIMPLIFIED_ROUNDING_REASON = (
    "消費税に端数が出る仕訳は、JDL の会社の端数処理が「切捨て」のときだけ確かめています。"
    "「JDLの税設定」で端数処理を確かめてください。切捨て以外の会社では止めます。"
)


def _excluded_simplified_reason(source_line, mapped_line, side, route_name, context, profile) -> str | None:
    """税抜・簡易（と税抜・原則・個別対応）の 1対1 の税のある行が、税抜の経路の科目ごとの決まりと端数の決まりに入るか。
    入らなければ理由."""
    from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP

    from accounting_converter.adapters.output.jdl import JdlTaxRounding
    from accounting_converter.application import moneyforward_tax_excluded_evidence as ev

    individual = individual_excluded_context(context)
    account_reason = EXCLUDED_INDIVIDUAL_ACCOUNT_REASON if individual else EXCLUDED_SIMPLIFIED_ACCOUNT_REASON
    found = (_EXCLUDED_INDIVIDUAL_SEMANTICS if individual else _EXCLUDED_SIMPLIFIED_SEMANTICS).get((side, route_name))
    if found is None:
        return None
    semantic, rate = found
    identity = ev.canonical_target_identity(
        source_account=source_line.account, source_subaccount=source_line.sub_account, side=side.value,
        mapped_account=mapped_line.account, mapped_subaccount=mapped_line.sub_account,
        context=context, profile=profile,
    )
    capability = (ev.REDUCED8_CAPABILITIES if rate == 8 else ev.LINE_CAPABILITIES).get((side.value, semantic))
    if identity.mismatch_fields or capability is None or not capability.covers(identity.account_code):
        return account_reason
    if rate is None:
        return None
    raw = source_line.amount * Decimal(rate) / (Decimal(100) + Decimal(rate))
    floor, half_up = (raw.quantize(Decimal("1"), rounding=item) for item in (ROUND_DOWN, ROUND_HALF_UP))
    if len({floor, half_up, raw.quantize(Decimal("1"), rounding=ROUND_UP)}) > 1:
        rounding = context.purchase_tax_rounding if side is Side.DEBIT else context.sales_tax_rounding
        if rounding is not JdlTaxRounding.FLOOR:
            return EXCLUDED_SIMPLIFIED_ROUNDING_REASON
        verified = ev.REDUCED8_ROUNDING_VERIFIED_ACCOUNTS if rate == 8 else ev.SALES10_ROUNDING_VERIFIED_ACCOUNTS
        if side is Side.CREDIT and floor != half_up and identity.account_code not in verified:
            return account_reason
    return None

# 軽減8%（0002 の往復、EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001）で確かめていない形・端数処理の理由
REDUCED8_SHAPE_REASON = (
    "軽減8%を含む複合仕訳は、確かめた形（借方に軽減8%と10%の仕入の2行、貸方に1行、補助科目なし）だけ書けます。"
    "この仕訳はその形ではないため止めています。1対1の仕訳に分けるか、お問い合わせ窓口にご連絡ください。"
)
REDUCED8_ROUNDING_REASON = (
    "軽減8%の消費税に端数が出る仕訳は、JDL の会社の端数処理が「切捨て」「仕入の四捨五入」「売上の切上げ」のときだけ"
    "確かめています。「JDLの税設定」で端数処理を確かめてください。ほかの端数処理の会社では止めます。"
)

# MF の仕訳帳には税額がなく、10% の税額は切捨て（0009 で確かめた 仕入 四捨五入・売上 切上げ の会社はその端数）で書く
# 仕訳は、JDL に違う税額が黙って入るので止める（2026-12-10、パイロットの顧問先 B の設定で見つかった）
TAX10_ROUNDING_REASON = (
    "消費税に端数が出る仕訳です。この会社の端数処理（仕入の切上げ、売上の四捨五入）で計算した税額は、まだ確かめていないため"
    "止めています（確かめ済みは 切捨て、仕入の四捨五入、売上の切上げ）。端数が出ない仕訳は、そのまま取り込めます。お問い合わせ窓口にご連絡ください。"
)

# 画面の道では、端数処理を選んでいない会社に、端数の出る 10% の仕訳を書かない（全体レビュー 2026-12-10）。
# 端数処理を記録していない古い会社設定（482件の実データの会社など）もここで止まり、「JDLの税設定」で選べば進む
TAX_ROUNDING_UNCONFIRMED_REASON = (
    "消費税に端数が出る仕訳があります。「JDLの税設定」で、JDL の会社の端数処理（売上・仕入）を選んでください。"
)


# JDL の製造原価の区分（0009 の科目一覧 PDF: 7231 期首材料棚卸高〜7931 他勘定振替高）。0009 の往復
# （EVID-MF-JDL-35-5-MANUFACTURING-ROUNDING-0009-ROUNDTRIP-001）で 10% 仕入は区分全体、軽減8% 仕入は 7241 だけ開けた
MANUFACTURING_COST_PURCHASE_REASON = (
    "JDL の製造原価の科目（主要材料費・外注加工費など、7231〜7931）に軽減税率8%の仕入を入れる仕訳は、"
    "主要材料費（7241）のほかはまだ確かめていないため止めています。確かめが済むまでお待ちいただくか、お問い合わせ窓口にご連絡ください。"
)


def _manufacturing_cost_purchase(entry, mapped_entry, context, profile) -> bool:
    """軽減8%の課税仕入を、往復で確かめた 7241 以外の製造原価の科目に入れる行があるか（10% の仕入は 0009 で区分全体を開けた）."""
    from accounting_converter.application import moneyforward_tax_excluded_evidence as ev

    for source, mapped in zip(entry.lines, mapped_entry.lines, strict=True):
        name = _route_tax_name(source.tax_info.category or "") if source.tax_info is not None else ""
        if not name.startswith("課税仕入") or "8%" not in name:
            continue
        identity = ev.canonical_target_identity(
            source_account=source.account, source_subaccount=source.sub_account, side=mapped.side.value,
            mapped_account=mapped.account, mapped_subaccount=mapped.sub_account,
            context=context, profile=profile,
        )
        code = identity.account_code or ""
        if ev.is_manufacturing_cost_account(code) and code not in ev.MANUFACTURING_REDUCED8_PURCHASE_VERIFIED_ACCOUNTS:
            return True
    return False


def _ten_percent_rounding_unconfirmed(entry, context) -> bool:
    """MF の 10% の行（税額なし）で端数が出て、その側の会社の端数処理が未確認か."""
    from decimal import ROUND_DOWN, ROUND_HALF_UP, ROUND_UP

    from accounting_converter.adapters.output.jdl import JdlTaxRounding

    for line in entry.lines:
        info = line.tax_info
        if info is None or info.tax_amount is not None:
            continue
        name = _route_tax_name(info.category or "")
        if name not in {"課税仕入 10%", "課税売上 10%"}:
            continue
        raw = line.amount * Decimal(10) / Decimal(110)
        if len({raw.quantize(Decimal("1"), rounding=item) for item in (ROUND_DOWN, ROUND_HALF_UP, ROUND_UP)}) == 1:
            continue
        rounding = context.purchase_tax_rounding if line.side is Side.DEBIT else context.sales_tax_rounding
        if rounding is JdlTaxRounding.UNCONFIRMED:
            return True
    return False


# 税込の会社で、補助のある科目に売上を入れる形は確かめていない（0003・0008 の往復は補助なし。補助つきの売上の
# 往復は売上の課区が「売一種」だった元の会社だけ）。理由を示して止める
INCLUDED_SALES_SUBACCOUNT_REASON = (
    "税込経理の JDL の会社で、補助科目のある科目に売上の仕訳を入れる形は、まだ確かめていないため止めています。"
    "「① 要確認」で補助科目のない科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)


def _included_company_route(context, side, name: str, has_subaccount: bool):
    """税込・補助なしの 1対1 で、この会社の種類の実機往復が根拠になる形なら (profile, 根拠の ID)。そうでなければ None.

    税抜・簡易（0004）も同じ形（補助なしの 1対1、会社の種類の往復が根拠）なので、ここで選ぶ。"""
    from accounting_converter.adapters.output.jdl.preflight import (
        TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID,
        simplified_excluded_context,
    )

    if simplified_excluded_context(context):
        if not has_subaccount and (side, name) in _EXCLUDED_SIMPLIFIED_ROUTES:
            return (JdlEvidenceProfile.TAX_EXCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111, TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID)
        return None
    if individual_excluded_context(context):
        from accounting_converter.adapters.output.jdl.preflight import TAX_EXCLUDED_INDIVIDUAL_EVIDENCE_ID

        if not has_subaccount and (side, name) in _EXCLUDED_INDIVIDUAL_ROUTES:
            return (
                JdlEvidenceProfile.TAX_EXCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111,
                TAX_EXCLUDED_INDIVIDUAL_EVIDENCE_ID,
            )
        return None
    if has_subaccount or context.tax_processing_mode is not JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED:
        return None
    from accounting_converter.adapters.output.jdl.preflight import (
        TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID,
        TAX_INCLUDED_MULTIGROUP_EVIDENCE_ID,
        TAX_INCLUDED_SIMPLIFIED_EVIDENCE_ID,
        simplified_included_context,
    )

    if simplified_included_context(context):
        if (side, name) in _INCLUDED_SIMPLIFIED_ROUTES:
            return (JdlEvidenceProfile.TAX_INCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111, TAX_INCLUDED_SIMPLIFIED_EVIDENCE_ID)
        return None
    if (
        context.standard_taxation_confirmed
        and context.effective_taxation_method is JdlTaxationMethod.STANDARD
        and context.effective_input_tax_credit_method is JdlInputTaxCreditMethod.INDIVIDUAL
    ):
        if (side, name) in _INCLUDED_STANDARD_INDIVIDUAL_ROUTES:
            return (
                JdlEvidenceProfile.TAX_INCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111,
                TAX_INCLUDED_MULTIGROUP_EVIDENCE_ID,
            )
        if (side, name) == (Side.CREDIT, "非課税売上"):
            # 科目は _included_nonsale_account_reason が 9111・9251 に絞る
            return (
                JdlEvidenceProfile.TAX_INCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111,
                TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID,
            )
    return None


# 0003 の非課税売上の往復で一致した科目（補助なし）。ほかの科目には広げない
_INCLUDED_INDIVIDUAL_NONSALE_ACCOUNTS = frozenset({"9111", "9251"})
INCLUDED_NONSALE_ACCOUNT_REASON = (
    "税込経理・原則課税（個別対応）の JDL の会社で、非課税売上を入れられるのは、"
    "実機で確かめた受取利息（9111）・雑収入（9251）だけです。ほかの科目は止めています。"
    "近い科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)


def _included_nonsale_account_reason(source_line, mapped_line, context, profile) -> str | None:
    from accounting_converter.application import moneyforward_tax_excluded_evidence as ev

    identity = ev.canonical_target_identity(
        source_account=source_line.account, source_subaccount=source_line.sub_account, side=mapped_line.side.value,
        mapped_account=mapped_line.account, mapped_subaccount=mapped_line.sub_account,
        context=context, profile=profile,
    )
    if identity.mismatch_fields or identity.account_code not in _INCLUDED_INDIVIDUAL_NONSALE_ACCOUNTS:
        return INCLUDED_NONSALE_ACCOUNT_REASON
    return None


def _saved_evidence_id(name: str, context) -> str | None:
    """この会社の設定で、税区分の確認の画面が保存する根拠の ID（画面と同じ表から引く。二重に持たない）."""
    from accounting_converter.application.moneyforward_profile_setup import MoneyForwardProfileSetupService

    items = MoneyForwardProfileSetupService._tax_items((name,), context)
    return items[0].evidence_id if items and items[0].human_confirmable else None


_SIMPLIFIED_SALES_SUFFIXES = tuple(f" {kanji}種" for kanji in "一二三四五六")


def _route_tax_name(name: str) -> str:
    """簡易課税の MF の売上の税区分名（`課税売上 10% 五種`）を、出力の形を選ぶときだけ事業区分なしの名前に戻す.

    事業区分は税区分の対応（売N種）で運ぶ。出力の形（どの実機確認の形か）は事業区分で変わらない。
    税区分の対応の確認（USER_CONFIRMED・根拠のID）は元の名前のまま見る。
    """
    if name.startswith("課税売上 ") and name.endswith(_SIMPLIFIED_SALES_SUFFIXES):
        return name[: -len(" 一種")]
    return name



# 要確認0件なのに「確かめた範囲の外」で止まる仕訳の、言い換え（A・B の事務所向け、2026-12-10）。
# 判定は今までどおり（止める）で、理由の文だけを形から作る。どれにも当たらなければ一般の文。
UNVERIFIED_GENERIC_REASON = (
    "この仕訳の形（科目・税区分・行の組み合わせ）は、まだ JDL への取込を確かめていないため止めています。"
    "お問い合わせ窓口にご連絡ください。"
)
_PURCHASE_TAX_NAMES = ("課税仕入",)
# JDL への書き方を確かめた MF の税区分（側や科目の決まりは別）
_KNOWN_MF_TAX_PREFIXES = ("課税仕入 10%", "課税仕入 (軽)8%", "課税売上 10%", "課税売上 (軽)8%", "非課税仕入", "非課税売上", "対象外")
_SALES_TAX_NAMES = ("課税売上",)
_SEMANTIC_LABELS = {
    "JDL_PURCHASE_10_INTERNAL": "10%の課税仕入",
    "JDL_PURCHASE_REDUCED_8_INTERNAL": "軽減8%の課税仕入",
    "JDL_SALES_10_EXTERNAL": "10%の課税売上",
    "JDL_SALES_REDUCED_8_EXTERNAL": "軽減8%の課税売上",
    "JDL_EXPORT_SALES": "輸出売上（免税）",
    "JDL_NON_TAXABLE_PURCHASE": "非課税仕入",
    "JDL_NON_TAXABLE_SALES": "非課税売上",
    "JDL_NO_TAX": "対象外",
}


_NARROW_TAXED_TEXT = {
    (1, 3): "すべての行が対象外（給与など）",
    (1, 2): "借方1行だけが10%の課税仕入で貸方2行が対象外（源泉のある報酬など）か、"
    "借方が対象外で貸方が売上高の10%と軽減8%（この順）",
}


# 止まりの種類のコード（summary.stop_codes）。文言ではなくこのコードで「外して手入力できる止まりか」を分ける
STOP_MAPPING_UNCONFIRMED = "MAPPING_UNCONFIRMED"              # ② で答えられる（科目・補助・税区分の確認待ち）
STOP_TAX_ROUNDING_UNSET = "TAX_ROUNDING_UNSET"                # 「JDLの税設定」で端数処理を選べば答えられる
STOP_TAX_CATEGORY_UNVERIFIED = "TAX_CATEGORY_UNVERIFIED"      # JDL への書き方を確かめていない税区分（輸出売上など）
STOP_TAX_FOLLOWS_CATEGORY = "TAX_FOLLOWS_CATEGORY"            # 上の税区分の確認待ちに付いてくる止まり（単独では外さない）
STOP_RETURN_UNVERIFIED = "RETURN_UNVERIFIED"                  # 返品・値引き（貸方の課税仕入・借方の課税売上）
STOP_SHAPE_UNVERIFIED = "SHAPE_UNVERIFIED"                    # 確かめていない行の形
STOP_SHAPE_SUBACCOUNT_UNVERIFIED = "SHAPE_SUBACCOUNT_UNVERIFIED"
STOP_SHAPE_TAX_COMBINATION_UNVERIFIED = "SHAPE_TAX_COMBINATION_UNVERIFIED"
STOP_ACCOUNT_TAX_UNVERIFIED = "ACCOUNT_TAX_UNVERIFIED"        # 科目×税区分の組み合わせ
STOP_ROUNDING_UNVERIFIED = "ROUNDING_UNVERIFIED"              # この会社の端数処理での端数
STOP_TAX_SIDE_SUBACCOUNT_UNVERIFIED = "TAX_SIDE_SUBACCOUNT_UNVERIFIED"
STOP_REDUCED8_SHAPE_UNVERIFIED = "REDUCED8_SHAPE_UNVERIFIED"
STOP_OTHER = "OTHER"                                          # 上のどれでもない止まり（外さない）
UNMAPPED_TAX_SHAPE_REASON = "税区分を確かめるまで、この仕訳は止めています。"


def unverified_shape_reason(entry, mapped_entry, profile, context) -> str:
    """確かめた範囲の外で止まる仕訳の理由を、利用者が見て分かる言葉で返す（判定は変えない）."""
    return unverified_shape(entry, mapped_entry, profile, context)[1]


def unverified_shape(entry, mapped_entry, profile, context) -> tuple[str, str]:
    """(止まりの種類のコード, 理由の文)。理由を作る途中で例外が出ても画面を落とさず、一般の文に戻す
    （そのときのコードは STOP_OTHER。止まる判定はそのまま呼び出し側に残る）."""
    try:
        return _unverified_shape_reason(entry, mapped_entry, profile, context)
    except Exception:  # noqa: BLE001 - 理由の文を作れないだけで、止める判定は呼び出し側に残る
        return STOP_OTHER, UNVERIFIED_GENERIC_REASON


def _unverified_shape_reason(entry, mapped_entry, profile, context) -> tuple[str, str]:
    from accounting_converter.application import moneyforward_tax_excluded_evidence as ev

    names = [
        (source, mapped, _route_tax_name(source.tax_info.category or "") if source.tax_info else "")
        for source, mapped in zip(entry.lines, mapped_entry.lines, strict=True)
    ]
    # 1. 返品・値引き（貸方の課税仕入、借方の課税売上）
    for source, _mapped, name in names:
        if source.side is Side.CREDIT and name.startswith(_PURCHASE_TAX_NAMES):
            return STOP_RETURN_UNVERIFIED, (
                "貸方に課税仕入がある仕訳（仕入の返品・値引きなど）は、まだ JDL への取込を確かめていないため止めています。"
                "お問い合わせ窓口にご連絡ください。"
            )
        if source.side is Side.DEBIT and name.startswith(_SALES_TAX_NAMES):
            return STOP_RETURN_UNVERIFIED, (
                "借方に課税売上がある仕訳（売上の返品・値引きなど）は、まだ JDL への取込を確かめていないため止めています。"
                "お問い合わせ窓口にご連絡ください。"
            )
    # 2. 確かめていない行の形（給与の 1対3、源泉のある報酬の 1対2 など）
    debit = sum(line.side is Side.DEBIT for line in entry.lines)
    credit = len(entry.lines) - debit
    composable = {*ev.COMPOSABLE_SHAPES, *ev.VERIFIED_COMPOUND_SHAPES, *ev.NARROW_COMPOUND_SHAPES}
    if (debit, credit) not in composable:
        return STOP_SHAPE_UNVERIFIED, (
            f"借方{debit}行・貸方{credit}行の複合仕訳は、まだ JDL への取込を確かめていない形のため止めています"
            "（確かめた形: 1対1、借方1行・貸方2行（源泉のある報酬）、借方1行・貸方3行（給与）、"
            "借方2行・貸方1行、借方2行・貸方2行、借方2行・貸方3行など）。"
            "お問い合わせ窓口にご連絡ください。"
        )
    if (debit, credit) in ev.NARROW_COMPOUND_SHAPES and any(
        line.sub_account not in {None, "", ev.PARENT_ONLY_CANONICAL_SUBACCOUNT} for line in mapped_entry.lines
    ):
        return STOP_SHAPE_SUBACCOUNT_UNVERIFIED, (
            f"借方{debit}行・貸方{credit}行の仕訳に補助科目がある形は、まだ JDL への取込を確かめていないため止めています。"
            "お問い合わせ窓口にご連絡ください。"
        )
    narrow_taxed = _NARROW_TAXED_TEXT.get((debit, credit))
    # 3. 科目と税区分の組み合わせ・端数
    semantics = [ev.target_tax_semantic(source, profile, context) for source, _mapped, _name in names]
    if ev.UNMAPPED_TAX in semantics:
        # 税区分の確認の理由（どの税区分か）は別に出ている
        return STOP_TAX_FOLLOWS_CATEGORY, UNMAPPED_TAX_SHAPE_REASON
    if narrow_taxed is not None:
        taxed = tuple(
            (mapped.side.value, semantic)
            for (_source, mapped, _name), semantic in zip(names, semantics, strict=True)
            if semantic != "JDL_NO_TAX"
        )
        if taxed not in ev.NARROW_COMPOUND_SHAPES[(debit, credit)][1]:
            return STOP_SHAPE_TAX_COMBINATION_UNVERIFIED, (
                f"借方{debit}行・貸方{credit}行の仕訳は、{narrow_taxed}の形だけ JDL への取込を確かめています。"
                "この仕訳は税区分の組み合わせが違うため止めています。お問い合わせ窓口にご連絡ください。"
            )
    for (source, mapped, _name), semantic in zip(names, semantics, strict=True):
        if semantic == "JDL_NO_TAX":
            continue
        identity = ev.canonical_target_identity(
            source_account=source.account, source_subaccount=source.sub_account, side=mapped.side.value,
            mapped_account=mapped.account, mapped_subaccount=mapped.sub_account,
            context=context, profile=profile,
        )
        code = identity.account_code or ""
        label = _SEMANTIC_LABELS.get(semantic, "この税区分")
        capability = ev.LINE_CAPABILITIES.get((mapped.side.value, semantic)) or ev.REDUCED8_CAPABILITIES.get(
            (mapped.side.value, semantic)
        )
        if capability is not None and code and not capability.covers(code):
            return STOP_ACCOUNT_TAX_UNVERIFIED, (
                f"JDL の「{mapped.account}」（{code}）に{label}を入れる形は、まだ JDL への取込を確かめていないため止めています。"
                "お問い合わせ窓口にご連絡ください。"
            )
        if ev.implicit_ten_percent_rounding_gap(source.amount, mapped.side.value, semantic, context, code):
            return STOP_ROUNDING_UNVERIFIED, (
                f"消費税に端数が出る{label}を「{mapped.account}」（{code}）に入れる形は、この会社の端数処理では"
                "まだ確かめていないため止めています。お問い合わせ窓口にご連絡ください。"
            )
    return STOP_OTHER, UNVERIFIED_GENERIC_REASON


_NAME_LIMIT = 10
_TAX_CONFIRM_REASON = "税区分確認が必要です。「税区分を確認」から設定してください。"


def _stop_codes(reasons, coded) -> tuple[str, ...]:
    """止まりの種類のコード。コードのついていない理由が1つでもあれば STOP_OTHER も入れる（知らない止まりは外さない）."""
    known = {text for _code, text in coded}
    codes = [code for code, text in coded if text in reasons]
    if any(reason not in known for reason in reasons):
        codes.append(STOP_OTHER)
    return tuple(dict.fromkeys(codes))

# 要確認0件でも出力が止まる理由（画面にそのまま出す）
TAX_SIDE_SUBACCOUNT_REASON = (
    "補助科目のあるJDL科目に、消費税のある仕訳（課税仕入など）を入れる形は、"
    "まだ確かめていないため止めています。"
    "「② 科目を合わせる」で補助科目のない科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)
_ROW_LIMIT_ASSUMED_WHEN_UNSET = 16
ROW_LIMIT_UNSET_REASON = (
    "16行を超える仕訳があります。JDLの会社設定の「振替伝票入力行数」（16行／64行）を確かめて、"
    "「設定」の「振替伝票入力行数」に入力してください。"
)


def _physical_row_count(entry) -> int:
    """JDL に出したときの1伝票の行数（出力前の検査と同じ数え方）."""
    from accounting_converter.adapters.output.jdl import scoped_evidence
    from accounting_converter.domain.journal_rows import journal_physical_rows

    rows = journal_physical_rows(entry)
    return (
        scoped_evidence.counted_rows(rows, _ROW_LIMIT_ASSUMED_WHEN_UNSET)
        if rows is not None else len(entry.lines)
    )


_TAX_SIDE_SUBACCOUNT_NEXT = (
    "「② 科目を合わせる」で補助科目のない科目に合わせるか、お問い合わせ窓口にご連絡ください。"
)
SUBACCOUNT_REQUIRED_REASON = (
    "JDLのこの科目には補助科目があるため、補助科目を選ぶ必要があります。"
    "「② 科目を合わせる」で補助科目を選ぶか、補助科目のない科目に合わせてください。"
)


def _names(values: list[str]) -> str:
    shown = "、".join(values[:_NAME_LIMIT])
    return shown + (f" ほか {len(values) - _NAME_LIMIT} 件" if len(values) > _NAME_LIMIT else "")


def _account_reasons(accounts, saved: frozenset[str]) -> list[str]:
    """科目の未確認を、名前つきで言う。会社設定にまだない科目は「今月新しく出た科目」として言う."""
    pending = [
        item.source_value for item in accounts
        if item.requires_confirmation or item.current_mapping_status is not MappingStatus.USER_CONFIRMED
    ]
    new = [value for value in pending if value not in saved]
    other = [value for value in pending if value in saved]
    carried = len(accounts) - len(pending)
    reasons: list[str] = []
    if new and carried:
        reasons.append(
            f"前回の科目対応を {carried} 科目引き継ぎました。"
            f"今月新しく出た科目 {len(new)} 件: {_names(new)}（この科目の対応を確認してください）"
        )
    elif new:
        other = new + other
    if other:
        reasons.append(f"科目の確認が必要です（{len(other)} 件: {_names(other)}）。")
    return reasons


class MoneyForwardConversionWorkflow:
    """Exact CompanySetting-gated MF observed CSV to JDL workflow."""

    def __init__(self, registry: AdapterRegistry | None = None) -> None:
        self.registry = registry or production_adapter_registry()

    def prepare(
        self,
        *,
        input_path: Path | None,
        output_path: Path | None,
        profile: ConversionProfile | None,
        context: JdlTargetContext | None,
        company_setting_validated: bool = False,
        company_setting_error: str | None = None,
        opening_balance_acknowledged: bool = False,
    ) -> FirstReleasePreparedConversion:
        reasons = self._basic_reasons(
            input_path,
            output_path,
            profile,
            context,
            company_setting_validated,
            company_setting_error,
        )
        if reasons:
            return self._blocked(input_path, output_path, profile, context, reasons)
        assert input_path is not None and output_path is not None
        assert profile is not None and context is not None

        source_schema = moneyforward_cloud_journal_export_observed_schema()
        target_schema = jdl_ibex_cashbook_official_journal_import_schema_definition()
        if profile.verify_format_identity(source_schema.identity, target_schema.identity).value != "MATCH":
            return self._blocked(
                input_path, output_path, profile, context,
                ("会社設定と入力ファイルの種類が一致しません。",),
            )

        output_lookup = self.registry.get_exact_output(target_schema.identity)
        if (
            output_lookup.status is not AdapterAvailabilityStatus.EXACT
            or output_lookup.registration is None
            or output_lookup.registration.runtime_factory is None
        ):
            return self._blocked(
                input_path, output_path, profile, context,
                ("JDL出力処理を利用できません。",),
            )

        input_profile = FormatProfile(
            software="Money Forward",
            product="Money Forward クラウド会計",
            version="UNKNOWN",
            format_id=source_schema.identity.stable_key,
            encoding="cp932",
        )
        input_adapter = MoneyForwardInputAdapter()
        structural = MoneyForwardStructuralValidator(input_adapter)
        if structural.validate(input_path, input_profile):
            return self._blocked(
                input_path, output_path, profile, context,
                ("Money Forwardの仕訳帳CSVを安全に解析できませんでした。",),
            )
        try:
            entries = tuple(input_adapter.read(input_path, input_profile))
        except Exception:
            return self._blocked(
                input_path, output_path, profile, context,
                ("Money Forwardの仕訳帳CSVを安全に解析できませんでした。",),
            )

        # 開始残高の仕訳かもしれない仕訳は止める（勝手に除かない）。事務所がその回だけ「そのまま取り込む」と選べば進む
        opening_candidates = find_opening_balance_candidates(entries)
        opening_reasons = (
            [opening_stop_reason(opening_candidates)]
            if opening_candidates and not opening_balance_acknowledged else []
        )

        trade_partner_policy = MoneyForwardTradePartnerDescriptionPolicy(
            profile, context
        )
        trade_partner_result = trade_partner_policy.apply(entries)
        entries = trade_partner_result.entries
        description_policy = MoneyForwardDescriptionReplacementPolicy(profile)
        description_result = description_policy.apply(entries)
        entries = description_result.entries
        requirements = MappingRequirementExtractor().extract(entries, profile)
        unconfirmed_count = sum(
            1
            for item in requirements.all_requirements()
            if item.requires_confirmation
            or item.current_mapping_status is not MappingStatus.USER_CONFIRMED
        )
        coded: list[tuple[str, str]] = []      # (止まりの種類のコード, その理由の文)
        # 輸出売上は 税抜・一括比例 の会社でだけ確かめた（0009 往復）。ほかの会社では今まで通り「確かめていない税区分」
        known_extra = ("輸出売上",) if tax_excluded_proportional_context_verified(context) else ()
        if individual_excluded_context(context):
            # 税抜・原則・個別対応（0007 の往復）で、用途区分の違う仕入の税区分も確かめた
            known_extra = ("共通課税仕入 10%", "共通課税仕入 (軽)8%", "非課税対応仕入 10%", "非課税対応仕入 (軽)8%")
        reasons = list(self._mapping_reasons(
            requirements, frozenset(profile.account_mappings), coded, known_extra=known_extra))
        reasons.extend(
            self._trade_partner_reason(item.rule_id)
            for item in trade_partner_result.validation_results
        )
        reasons.extend(
            "摘要にJDLで保持できない文字・改行、または32文字を超える摘要があります。会社設定で置換内容を確認してください。"
            for _item in description_result.validation_results
        )
        mapping_engine = MappingEngine(mapping_rule_set_from_profile(profile))
        mapping_result = mapping_engine.apply(entries)
        tax_semantics_transform = _VerifiedTaxSemanticsTransform(profile, context)
        mapped_entries = tax_semantics_transform.apply(
            entries, mapping_result.entries
        ).entries
        (
            assignments,
            route_reasons,
            unsupported_journals,
            tax_evidence_journals,
            tax_evidence_diagnostics,
        ) = self._route_assignments(
            entries,
            mapped_entries,
            profile,
            context,
            company_setting_validated=company_setting_validated,
            codes=coded,
        )
        reasons.extend(route_reasons)
        reasons.extend(opening_reasons)
        if context.voucher_row_limit is None and any(
            _physical_row_count(entry) > _ROW_LIMIT_ASSUMED_WHEN_UNSET for entry in mapped_entries
        ):
            # 行数が未入力でも、16行以下の仕訳だけなら確かめずに変換できる。16行を超える仕訳があるときだけ、
            # JDL の会社設定の行数を確かめるまで止める（全体レビュー 2026-12-07: 16行の会社にそのまま出さない）
            reasons.append(ROW_LIMIT_UNSET_REASON)
        loss_results = ValidationPipeline((MoneyForwardToJdlLossRule(),)).validate(entries)
        reasons.extend(self._loss_reason(item.field) for item in loss_results)
        reasons = list(dict.fromkeys(reasons))

        route = _TradePartnerAndEvidenceRoutePolicy(
            trade_partner_policy,
            description_policy,
            ExplicitJdlEvidenceRoutePolicy(
                assignments,
                route_id="GUI-MF-EXACT-COMPANY-SETTING-V0",
            ),
        )
        formal_output_results = ()
        if not reasons:
            if mapping_result.unresolved_count or mapping_result.validation_results:
                reasons.append("会社設定に未確認の対応があります。")
                coded.append((STOP_MAPPING_UNCONFIRMED, "会社設定に未確認の対応があります。"))
            else:
                route_result = route.apply(mapped_entries)
                if route_result.validation_results:
                    reasons.append("未検証の仕訳構成が含まれています。")
                else:
                    runtime = output_lookup.registration.runtime_factory.resolve(
                        jdl_ibex_35_5_output_profile(), profile, context
                    )
                    if not runtime.resolved or runtime.output_adapter is None:
                        reasons.append("JDL科目一覧が更新されています。会社設定を確認してください。")
                    else:
                        formal_output_results = tuple(runtime.output_adapter.preflight(
                            route_result.entries, jdl_ibex_35_5_output_profile()
                        ))
                        if formal_output_results:
                            rule_counts = Counter(
                                item.rule_id for item in formal_output_results
                            )
                            log_local_event(
                                "MF-JDL-FORMAL-OUTPUT-PREFLIGHT-BLOCKED",
                                {
                                    "blocker_count": len(formal_output_results),
                                    "rule_counts": dict(sorted(rule_counts.items())),
                                },
                            )
                        reasons.extend(
                            self._preflight_reason(item.rule_id)
                            for item in formal_output_results
                        )

        summary = self._summary(
            input_path, output_path, profile, context, tuple(dict.fromkeys(reasons)),
            len(requirements.all_requirements()), unconfirmed_count, entries,
            unsupported_shape_count=len(unsupported_journals),
            tax_evidence_blocker_count=len(tax_evidence_journals),
            optional_field_blocker_count=len(
                {item.journal_id for item in loss_results if item.journal_id}
            ),
            tax_evidence_mismatch_details=tax_evidence_diagnostics,
            formal_output_blocker_count=len(formal_output_results),
            formal_output_blocker_details=tuple(
                dict.fromkeys(item.rule_id for item in formal_output_results)
            ),
            opening_balance_candidates=opening_candidates,
            opening_balance_acknowledged=bool(opening_candidates) and opening_balance_acknowledged,
            stop_codes=_stop_codes(reasons, coded),
        )
        if reasons:
            return FirstReleasePreparedConversion(summary)

        service = ConversionService(
            input_adapter=input_adapter,
            structural_validator=structural,
            mapping_engine=mapping_engine,
            business_validator=ValidationPipeline((BalanceRule(), MoneyForwardToJdlLossRule())),
            output_adapter=None,
            output_validator=None,
            journal_route_policy=route,
            post_mapping_transform=tax_semantics_transform,
            runtime_output_factory=output_lookup.registration.runtime_factory,
        )
        request = ConversionRequest(
            input_path=input_path,
            output_path=output_path,
            input_profile=input_profile,
            output_profile=jdl_ibex_35_5_output_profile(),
            overwrite=False,
            conversion_profile=profile,
            target_runtime_context=context,
        )
        return FirstReleasePreparedConversion(summary, request, service)

    @staticmethod
    def execute(prepared: FirstReleasePreparedConversion) -> ConversionResult | None:
        if (
            prepared.summary.readiness is not FirstReleaseReadiness.READY
            or prepared.request is None
            or prepared.conversion_service is None
        ):
            return None
        return prepared.conversion_service.convert(prepared.request)

    @staticmethod
    def _mapping_reasons(
        requirements, saved_accounts: frozenset[str] = frozenset(), codes: list | None = None,
        known_extra: tuple[str, ...] = (),
    ) -> tuple[str, ...]:
        codes = [] if codes is None else codes
        reasons: list[str] = []
        for reason in _account_reasons(requirements.accounts, saved_accounts):
            reasons.append(reason)
            codes.append((STOP_MAPPING_UNCONFIRMED, reason))
        groups = (
            (requirements.subaccounts, "補助科目の確認が必要です。"),
            (requirements.departments, "部門を含む仕訳は現在の正式変換範囲外です。"),
            (requirements.tax_categories, "税区分の確認が必要です。"),
        )
        for items, message in groups:
            code = None if items is requirements.departments else STOP_MAPPING_UNCONFIRMED
            open_items = [
                item for item in items
                if item.requires_confirmation
                or item.current_mapping_status is not MappingStatus.USER_CONFIRMED
            ]
            if not open_items:
                continue
            if items is requirements.tax_categories:
                # どの税区分か名前を出す。JDL への書き方を確かめていない税区分（輸出売上・返還等など）は、
                # 「税区分を確認」でも確かめられないので、そう書く（2026-12-10）
                names = sorted({item.source_value for item in open_items})
                known = _KNOWN_MF_TAX_PREFIXES + tuple(known_extra)
                unknown = [name for name in names if not _route_tax_name(name).startswith(known)]
                message = f"税区分の確認が必要です（{'、'.join(names)}）。"
                if unknown and len(unknown) == len(names):
                    code = STOP_TAX_CATEGORY_UNVERIFIED     # 確かめられる税区分が残っていないときだけ
                if unknown:
                    message += (
                        f"このうち「{'」「'.join(unknown)}」は、まだ JDL への書き方を確かめていない税区分のため、"
                        "この税区分の仕訳は変換できません。お問い合わせ窓口にご連絡ください。"
                    )
            reasons.append(message)
            if code is not None:
                codes.append((code, message))
        return tuple(reasons)

    def _route_assignments(
        self,
        entries,
        mapped_entries,
        profile,
        context,
        *,
        company_setting_validated: bool = False,
        codes: list | None = None,
    ):
        codes = [] if codes is None else codes
        assignments: dict[str, JdlEvidenceProfile] = {}
        reasons: list[str] = []
        unsupported: set[str] = set()
        tax_evidence_blocked: set[str] = set()
        tax_evidence_diagnostics: list[tuple[str, str]] = []
        context_sha256 = hashlib.sha256(
            JdlTargetContextLoader().to_json_text(context).encode("utf-8")
        ).hexdigest()
        for entry, mapped_entry in zip(entries, mapped_entries, strict=True):
            if _manufacturing_cost_purchase(entry, mapped_entry, context, profile):
                reasons.append(MANUFACTURING_COST_PURCHASE_REASON)
                unsupported.add(entry.id)
                continue
            if tax_excluded_proportional_context_verified(context) and _ten_percent_rounding_unconfirmed(entry, context):
                reasons.append(TAX_ROUNDING_UNCONFIRMED_REASON)
                codes.append((STOP_TAX_ROUNDING_UNSET, TAX_ROUNDING_UNCONFIRMED_REASON))
                unsupported.add(entry.id)
                continue
            proportional_match = match_tax_excluded_proportional_evidence(
                entry, mapped_entry, context, profile
            )
            proportional_evidence = proportional_match.evidence
            if tax_excluded_proportional_context_verified(context):
                mappings = tuple(
                    (
                        line.tax_info.category,
                        profile.tax_mappings.get(line.tax_info.category),
                    )
                    for line in entry.lines
                    if line.tax_info and line.tax_info.category
                )
                stale_mapping = bool(mappings) and any(
                    tax_excluded_mapping_mismatch_fields(category, item, context)
                    for category, item in mappings
                )
                if proportional_evidence is None or not mappings or stale_mapping:
                    if proportional_evidence is None:
                        pattern_id = (
                            proportional_match.expected_pattern_id or "UNKNOWN"
                        )
                        mismatch_fields = proportional_match.mismatch_fields or (
                            "TAX_EVIDENCE_CONDITION_MISMATCH",
                        )
                        tax_evidence_diagnostics.extend(
                            (pattern_id, field) for field in mismatch_fields
                        )
                        event_code = (
                            "MF-JDL-EVIDENCE-SCOPE-CHANGED-BY-MASTER"
                            if "EVIDENCE_SCOPE_CHANGED_BY_MASTER" in mismatch_fields
                            else "MF-JDL-TAX-EVIDENCE-CONDITION-MISMATCH"
                        )
                        log_local_event(
                            event_code,
                            {
                                "journal_sha256": hashlib.sha256(
                                    entry.id.encode("utf-8")
                                ).hexdigest(),
                                "pattern_id": pattern_id,
                                "expected_evidence_id": (
                                    proportional_match.expected_evidence_id
                                ),
                                "expected_signature": (
                                    proportional_match.expected_signature
                                ),
                                "actual_signature": (
                                    proportional_match.actual_signature
                                ),
                                "mismatch_fields": mismatch_fields,
                            },
                        )
                    specific = (
                        self._tax_excluded_gap_reason(
                            proportional_match.mismatch_fields, mapped_entry
                        )
                        if proportional_evidence is None
                        else None
                    )
                    if specific is not None:
                        reasons.append(specific)
                        codes.append((self._tax_excluded_gap_code(proportional_match.mismatch_fields), specific))
                    elif (
                        proportional_evidence is None
                        and "EVIDENCE_SCOPE_CHANGED_BY_MASTER"
                        in proportional_match.mismatch_fields
                    ):
                        reasons.append(
                            "JDLの科目一覧が変わったため、いまの補助科目の設定では、まだ確かめていない形になっています。補助科目のない科目に合わせるか、お問い合わせ窓口にご連絡ください。"
                        )
                    elif proportional_evidence is not None and stale_mapping:
                        stale = "税区分の確認内容が更新されています。再確認してください。"
                        reasons.append(stale)
                        codes.append((STOP_MAPPING_UNCONFIRMED, stale))
                    else:
                        shape_code, shape_text = unverified_shape(entry, mapped_entry, profile, context)
                        reasons.append(shape_text)
                        codes.append((shape_code, shape_text))
                    tax_evidence_blocked.add(entry.id)
                else:
                    assignments[entry.id] = proportional_evidence.profile
                continue
            debit_count = sum(line.side is Side.DEBIT for line in entry.lines)
            credit_count = sum(line.side is Side.CREDIT for line in entry.lines)
            shape = (debit_count, credit_count)
            if shape in _COMPOUND_PROFILES:
                if moneyforward_verified_description_rows(entry) is None:
                    reasons.append("行単位の摘要を保持できない複合仕訳があります。")
                    unsupported.add(entry.id)
                elif shape == (2, 2) and context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED:
                    effective = [
                        (source, mapped)
                        for source, mapped in zip(entry.lines, mapped_entry.lines, strict=True)
                        if self._has_target_tax_semantics(mapped)
                    ]
                    route = None
                    if len(effective) == 1:
                        source, mapped = effective[0]
                        route = _TAX_ROUTES.get((mapped.side, _route_tax_name(source.tax_info.category), bool(mapped.sub_account)))
                    verified_combination = False
                    selected_profile = None
                    if route is not None:
                        if route[0] is JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111:
                            expected_combination_evidence = (
                                TRADE_PARTNER_2D2C_TAXABLE_EVIDENCE_ID
                            )
                        elif route[0] is JdlEvidenceProfile.TAX_INCLUDED_1111:
                            expected_combination_evidence = (
                                TRADE_PARTNER_2D2C_TAXABLE_NO_SUBACCOUNT_EVIDENCE_ID
                            )
                        else:
                            expected_combination_evidence = None
                        marker = entry.metadata.get(TRADE_PARTNER_TRANSFORMATION_KEY)
                        verified_combination = (
                            marker is None
                            and route[0]
                            in {
                                JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111,
                                JdlEvidenceProfile.TAX_INCLUDED_1111,
                            }
                        ) or (
                            isinstance(marker, dict)
                            and marker.get("policy")
                            == LossPolicy.APPEND_TRADE_PARTNER_TO_DESCRIPTION_CONFIRMED.value
                            and marker.get("jdl_combination_evidence_id")
                            == expected_combination_evidence
                        )
                        if verified_combination:
                            selected_profile = (
                                JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE
                                if route[0]
                                is JdlEvidenceProfile.TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111
                                else JdlEvidenceProfile.COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT
                            )
                    if (
                        route is None
                        or not verified_combination
                        or profile.tax_mappings[source.tax_info.category].metadata.get("jdl_evidence_id") != route[1]
                    ):
                        reasons.append("この2D2C課税仕訳は実機確認済み範囲外です。")
                        unsupported.add(entry.id)
                    else:
                        assert selected_profile is not None
                        assignments[entry.id] = selected_profile
                elif shape == (2, 1) and simplified_excluded_context(context):
                    reason = self._excluded_simplified_2d1c_reason(
                        entry, mapped_entry, profile, context, context_sha256, company_setting_validated,
                    )
                    if reason is not None:
                        reasons.append(reason)
                        unsupported.add(entry.id)
                    else:
                        assignments[entry.id] = JdlEvidenceProfile.MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE
                elif individual_excluded_context(context):
                    reasons.append(EXCLUDED_INDIVIDUAL_COMPOUND_REASON)
                    unsupported.add(entry.id)
                elif context.tax_processing_mode is not JdlTaxProcessingMode.EXEMPT:
                    reasons.append("このJDL税設定では複合仕訳の実機確認が完了していません。")
                    unsupported.add(entry.id)
                else:
                    assignments[entry.id] = _COMPOUND_PROFILES[shape]
                continue
            if shape != (1, 1):
                reasons.append("未検証の仕訳構成が含まれています。")
                unsupported.add(entry.id)
                continue
            source_tax_lines = [
                (source_line, mapped_line)
                for source_line, mapped_line in zip(
                    entry.lines, mapped_entry.lines, strict=True
                )
                if source_line.tax_info is not None
                and source_line.tax_info.category
            ]
            if not source_tax_lines:
                if context.tax_processing_mode is JdlTaxProcessingMode.EXEMPT and not any(
                    line.sub_account or line.department for line in entry.lines
                ):
                    assignments[entry.id] = JdlEvidenceProfile.BASIC_1111
                else:
                    reasons.append("この仕訳のJDL出力条件は実機確認済み範囲外です。")
                    unsupported.add(entry.id)
                continue
            mappings = {
                source_line.tax_info.category: profile.tax_mappings.get(
                    source_line.tax_info.category
                )
                for source_line, _mapped_line in source_tax_lines
            }
            if any(
                mapping is None
                or mapping.status is not MappingStatus.USER_CONFIRMED
                or (
                    mapping.metadata.get("jdl_context_sha256") is not None
                    and mapping.metadata.get("jdl_context_sha256") != context_sha256
                )
                or (
                    mapping.metadata.get("jdl_context_sha256") is None
                    and not company_setting_validated
                )
                or mapping.metadata.get("jdl_tax_processing_mode")
                != context.tax_processing_mode.value
                or not mapping.metadata.get("jdl_evidence_id")
                for mapping in mappings.values()
            ):
                reasons.append(_TAX_CONFIRM_REASON)
                codes.append((STOP_MAPPING_UNCONFIRMED, _TAX_CONFIRM_REASON))
                unsupported.add(entry.id)
                continue

            effective_tax_lines = [
                (source_line, mapped_line)
                for source_line, mapped_line in source_tax_lines
                if self._has_target_tax_semantics(mapped_line)
            ]
            if len(effective_tax_lines) > 1:
                reasons.append("貸借両側の税区分を持つ仕訳は現在の正式変換範囲外です。")
                unsupported.add(entry.id)
                continue

            route_candidates = (
                effective_tax_lines
                if effective_tax_lines
                else [
                    (source_line, mapped_line)
                    for source_line, mapped_line in source_tax_lines
                    if (
                        mapped_line.side,
                        _route_tax_name(source_line.tax_info.category),
                        bool(mapped_line.sub_account),
                    )
                    in _TAX_ROUTES
                    or _included_company_route(
                        context, mapped_line.side, _route_tax_name(source_line.tax_info.category),
                        bool(mapped_line.sub_account),
                    ) is not None
                ]
            )
            if len(route_candidates) != 1:
                reasons.append("この仕訳のJDL出力条件は実機確認済み範囲外です。")
                unsupported.add(entry.id)
                continue

            source_line, mapped_line = route_candidates[0]
            source_tax = source_line.tax_info.category
            mapping = profile.tax_mappings.get(source_tax)
            route_name = _route_tax_name(source_tax)
            has_subaccount = bool(mapped_line.sub_account)
            if (
                context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED
                and mapped_line.side is Side.CREDIT
                and route_name.startswith("課税売上")
                and has_subaccount
            ):
                reasons.append(INCLUDED_SALES_SUBACCOUNT_REASON)
                unsupported.add(entry.id)
                continue
            if simplified_excluded_context(context) and any(line.sub_account for line in mapped_entry.lines):
                reasons.append(EXCLUDED_SIMPLIFIED_SUBACCOUNT_REASON)
                unsupported.add(entry.id)
                continue
            if individual_excluded_context(context) and any(line.sub_account for line in mapped_entry.lines):
                reasons.append(EXCLUDED_INDIVIDUAL_SUBACCOUNT_REASON)
                unsupported.add(entry.id)
                continue
            company_route = _included_company_route(context, mapped_line.side, route_name, has_subaccount)
            if company_route is not None and company_route[1] == TAX_INCLUDED_INDIVIDUAL_NONSALE_EVIDENCE_ID:
                gap = _included_nonsale_account_reason(source_line, mapped_line, context, profile)
                if gap is not None:
                    reasons.append(gap)
                    unsupported.add(entry.id)
                    continue
            if company_route is not None and (
                simplified_excluded_context(context) or individual_excluded_context(context)
            ):
                gap = _excluded_simplified_reason(
                    source_line, mapped_line, mapped_line.side, route_name, context, profile,
                )
                if gap is not None:
                    reasons.append(gap)
                    unsupported.add(entry.id)
                    continue
            if company_route is not None:
                # 根拠は会社の種類の往復。保存された確認は、この会社の設定で画面が保存する ID か、その往復の ID だけ
                route = company_route
                accepted = {company_route[1], _saved_evidence_id(source_tax, context)}
            else:
                route = _TAX_ROUTES.get((mapped_line.side, route_name, has_subaccount))
                accepted = {route[1]} if route is not None else set()
            if (
                route is None
                or mapping is None
                or mapping.status is not MappingStatus.USER_CONFIRMED
                or mapping.metadata.get("jdl_evidence_id") not in accepted - {None}
            ):
                reasons.append(_TAX_CONFIRM_REASON)
                codes.append((STOP_MAPPING_UNCONFIRMED, _TAX_CONFIRM_REASON))
                continue
            assignments[entry.id] = route[0]
        diagnostic_counts = Counter(tax_evidence_diagnostics)
        diagnostic_summary = tuple(
            f"Pattern {pattern}: {field} x{count}"
            for (pattern, field), count in sorted(diagnostic_counts.items())
        )
        return (
            assignments,
            reasons,
            unsupported,
            tax_evidence_blocked,
            diagnostic_summary,
        )

    @classmethod
    def _excluded_simplified_2d1c_reason(
        cls, entry, mapped_entry, profile, context, context_sha256, company_setting_validated,
    ) -> str | None:
        """税抜・簡易の 2D1C が、0004 の往復で一致した形（仕入だけ、補助なし）に入るか。入らなければ理由."""
        from accounting_converter.adapters.output.jdl.preflight import TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID

        if any(line.sub_account for line in mapped_entry.lines):
            return EXCLUDED_SIMPLIFIED_SUBACCOUNT_REASON
        pairs = tuple(zip(entry.lines, mapped_entry.lines, strict=True))
        debit = [(s, m) for s, m in pairs if m.side is Side.DEBIT]
        credit = [(s, m) for s, m in pairs if m.side is Side.CREDIT]
        names = tuple(
            _route_tax_name(s.tax_info.category) if s.tax_info is not None and s.tax_info.category else ""
            for s, _m in debit
        )
        if (
            len(debit) != 2
            or len(credit) != 1
            or names not in _EXCLUDED_SIMPLIFIED_2D1C_ORDERS
            or cls._has_target_tax_semantics(credit[0][1])
        ):
            return EXCLUDED_SIMPLIFIED_COMPOUND_REASON
        for source, _mapped in pairs:
            category = source.tax_info.category if source.tax_info is not None else None
            if not category:
                continue
            mapping = profile.tax_mappings.get(category)
            if (
                mapping is None
                or mapping.status is not MappingStatus.USER_CONFIRMED
                or (
                    mapping.metadata.get("jdl_context_sha256") is not None
                    and mapping.metadata.get("jdl_context_sha256") != context_sha256
                )
                or (mapping.metadata.get("jdl_context_sha256") is None and not company_setting_validated)
                or mapping.metadata.get("jdl_tax_processing_mode") != context.tax_processing_mode.value
                or not mapping.metadata.get("jdl_evidence_id")
            ):
                return "税区分確認が必要です。「税区分を確認」から設定してください。"
        for (source, mapped), name in zip(debit, names, strict=True):
            mapping = profile.tax_mappings[source.tax_info.category]
            if mapping.metadata.get("jdl_evidence_id") not in {
                TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID, _saved_evidence_id(source.tax_info.category, context),
            } - {None}:
                return "税区分確認が必要です。「税区分を確認」から設定してください。"
            gap = _excluded_simplified_reason(source, mapped, Side.DEBIT, name, context, profile)
            if gap is not None:
                return gap
        return None

    @staticmethod
    def _has_target_tax_semantics(line: JournalLine) -> bool:
        info = line.tax_info
        return bool(
            info
            and (
                info.category
                or info.metadata.get("jdl_tax_scope")
                or info.rate is not None
                or info.tax_inclusion
                or info.reduced_rate is True
                or info.tax_amount is not None
                or info.metadata.get("jdl_tax_input_method")
                or info.metadata.get("jdl_transaction_account")
            )
        )

    @staticmethod
    def _loss_reason(field: str | None) -> str:
        if field == "trade_partner":
            return "このデータは現在変換できません。取引先情報の扱いを確認してください。"
        if field == "description":
            return "未検証の複数摘要を含む仕訳があります。"
        if field == "description_character":
            return "摘要にJDLで保持できない文字・改行、または32文字を超える摘要があります。会社設定で置換内容を確認してください。"
        return "JDLへ安全に保持できない項目が含まれています。"

    @staticmethod
    def _tax_excluded_gap_code(fields) -> str:
        """_tax_excluded_gap_reason と同じ順で、止まりの種類のコードを返す."""
        if "SUBACCOUNT_REQUIRED_BY_MASTER" in fields:
            return STOP_MAPPING_UNCONFIRMED          # ② で補助科目を選べば答えられる
        if "JDL_TAX_ROUNDING_UNCONFIRMED" in fields:
            return STOP_TAX_ROUNDING_UNSET           # 端数処理を選べば答えられる（外さない）
        if "TAX_SIDE_SUBACCOUNT_UNVERIFIED" in fields:
            return STOP_TAX_SIDE_SUBACCOUNT_UNVERIFIED
        if "REDUCED8_SHAPE_UNVERIFIED" in fields:
            return STOP_REDUCED8_SHAPE_UNVERIFIED
        if {"EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED", "TAX10_COMPANY_ROUNDING_UNVERIFIED"} & set(fields):
            return STOP_ROUNDING_UNVERIFIED
        return STOP_OTHER

    @staticmethod
    def _tax_excluded_gap_reason(fields, mapped_entry=None) -> str | None:
        """要確認0件なのに止まる理由を、画面で直せる言葉で返す（直せないものは正直に）."""
        if "SUBACCOUNT_REQUIRED_BY_MASTER" in fields:
            return SUBACCOUNT_REQUIRED_REASON
        if "TAX_SIDE_SUBACCOUNT_UNVERIFIED" in fields:
            names = tuple(dict.fromkeys(
                line.account
                for line in (mapped_entry.lines if mapped_entry is not None else ())
                if line.sub_account and line.account
                and line.tax_info is not None and line.tax_info.category
            ))
            if names:
                return (
                    f"JDLの{'・'.join(names)}には補助科目があります。"
                    "補助科目つきで消費税のある仕訳は、まだ確かめていないため止めています。"
                    + _TAX_SIDE_SUBACCOUNT_NEXT
                )
            return TAX_SIDE_SUBACCOUNT_REASON
        if "REDUCED8_SHAPE_UNVERIFIED" in fields:
            return REDUCED8_SHAPE_REASON
        reduced8 = any(
            line.tax_info is not None and line.tax_info.category == "軽減8%"
            for line in (mapped_entry.lines if mapped_entry is not None else ())
        )
        if reduced8 and {"JDL_TAX_ROUNDING_UNCONFIRMED", "EXPLICIT_TAX_COMPANY_ROUNDING_UNVERIFIED"} & set(fields):
            return REDUCED8_ROUNDING_REASON
        if "TAX10_COMPANY_ROUNDING_UNVERIFIED" in fields:
            return TAX10_ROUNDING_REASON
        return None

    @staticmethod
    def _preflight_reason(rule_id: str) -> str:
        if rule_id in {"JDL-OUT-TAX-COMBINATION", "JDL-OUT-TAX-SUBACCOUNT-MASTER"}:
            return TAX_SIDE_SUBACCOUNT_REASON
        if rule_id == "JDL-OUT-TARGET-SUBACCOUNT-REQUIRED":
            return SUBACCOUNT_REQUIRED_REASON
        if "ACCOUNT" in rule_id or "SUBACCOUNT" in rule_id:
            return "JDL科目一覧と科目対応を確認してください。"
        if "DESCRIPTION" in rule_id or "CP932" in rule_id:
            return "JDLへ保存できない摘要が含まれています。"
        if "TAX" in rule_id:
            return "税区分確認が必要です。「税区分を確認」から設定してください。"
        return "未検証のJDL出力条件が含まれています。"

    @staticmethod
    def _trade_partner_reason(rule_id: str) -> str:
        if rule_id == "MF-JDL-PARTNER-POLICY":
            return (
                "会社設定の「取引先情報の扱い」で「取引先名を摘要に引き継ぐ」"
                "を確認してください。"
            )
        if rule_id == "MF-JDL-PARTNER-DESCRIPTION-LENGTH":
            return "取引先を含む摘要がJDLの32文字制限を超えています。"
        if rule_id == "MF-JDL-PARTNER-DESCRIPTION-CP932":
            return "取引先を含む摘要にJDLで使用できない文字があります。"
        return "この取引先付き仕訳は現在の正式変換範囲外です。"

    @staticmethod
    def _basic_reasons(
        input_path,
        output_path,
        profile,
        context,
        company_validated,
        company_error,
    ):
        reasons: list[str] = []
        if not company_validated:
            reasons.append(company_error or "会社設定を選択してください。")
        if input_path is None or not input_path.is_file():
            reasons.append("入力ファイルを選択してください。")
        if profile is None:
            reasons.append("会社設定の対応設定を確認してください。")
        if context is None:
            reasons.append("JDL科目一覧を設定してください。")
        if output_path is None:
            reasons.append("出力先を選択してください。")
        elif output_path.exists():
            reasons.append("出力先は既に存在するため生成できません。")
        if input_path is not None and output_path is not None:
            if input_path.resolve(strict=False) == output_path.resolve(strict=False):
                reasons.append("入力ファイルと出力先に同じパスは指定できません。")
        return tuple(reasons)

    def _blocked(self, input_path, output_path, profile, context, reasons):
        return FirstReleasePreparedConversion(
            self._summary(input_path, output_path, profile, context, reasons, 0, 0, ())
        )

    @staticmethod
    def _summary(
        input_path,
        output_path,
        profile,
        context,
        reasons,
        required,
        unresolved,
        entries,
        *,
        unsupported_shape_count=0,
        tax_evidence_blocker_count=0,
        optional_field_blocker_count=0,
        tax_evidence_mismatch_details=(),
        formal_output_blocker_count=0,
        formal_output_blocker_details=(),
        opening_balance_candidates=(),
        opening_balance_acknowledged=False,
        stop_codes=(),
    ):
        return FirstReleaseSummary(
            readiness=FirstReleaseReadiness.BLOCKED if reasons else FirstReleaseReadiness.READY,
            blocking_reasons=tuple(reasons),
            source_name=input_path.name if input_path else None,
            source_format="Money Forward クラウド会計 仕訳帳CSV（確認済み19項目）",
            profile_name=profile.profile_name if profile else None,
            required_mapping_count=required,
            confirmed_mapping_count=required - unresolved,
            unresolved_mapping_count=unresolved,
            account_master_count=len(context.account_master) if context else 0,
            subaccount_master_count=len(context.subaccounts) if context else 0,
            department_master_count=len(context.departments) if context else 0,
            tax_setting=(context.tax_processing_mode.value if context else "未確認"),
            context_validated=context is not None,
            simple_journal_count=sum(not entry.is_compound() for entry in entries),
            compound_journal_count=sum(entry.is_compound() for entry in entries),
            output_path=output_path,
            unsupported_shape_count=unsupported_shape_count,
            tax_evidence_blocker_count=tax_evidence_blocker_count,
            optional_field_blocker_count=optional_field_blocker_count,
            tax_evidence_mismatch_details=tax_evidence_mismatch_details,
            formal_output_blocker_count=formal_output_blocker_count,
            formal_output_blocker_details=formal_output_blocker_details,
            opening_balance_candidates=tuple(opening_balance_candidates),
            opening_balance_acknowledged=opening_balance_acknowledged,
            stop_codes=tuple(stop_codes),
        )


class _TradePartnerAndEvidenceRoutePolicy:
    def __init__(self, trade_partner_policy, description_policy, evidence_policy) -> None:
        self._trade_partner_policy = trade_partner_policy
        self._description_policy = description_policy
        self._evidence_policy = evidence_policy

    def apply(self, entries):
        transformed = self._trade_partner_policy.apply(entries)
        if transformed.validation_results:
            return transformed
        described = self._description_policy.apply(transformed.entries)
        if described.validation_results:
            return described
        return self._evidence_policy.apply(described.entries)


def _excluded_simplified_literals(entry):
    """税抜・簡易（0004 の往復）の税入力方法・税率・消費税を付ける。根拠 ID つきで人が確かめた対応の行だけ.

    仕入は内税、売上（売N種）は外税。消費税は 税率/(100+税率) の切捨て（MF の CSV に税額はない）。
    書けるかどうか（科目・端数・形）は経路を選ぶときと出力前の検査が見る。"""
    from decimal import ROUND_DOWN

    from accounting_converter.adapters.output.jdl.preflight import (
        TAX_EXCLUDED_INDIVIDUAL_EVIDENCE_ID,
        TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID,
    )

    lines = []
    for line in entry.lines:
        info = line.tax_info
        if (
            info is None
            or info.metadata.get("jdl_evidence_id") not in {
                TAX_EXCLUDED_SIMPLIFIED_EVIDENCE_ID, TAX_EXCLUDED_INDIVIDUAL_EVIDENCE_ID,
            }
            or info.category not in {"10%", "軽減8%"}
        ):
            lines.append(line)
            continue
        rate = Decimal("8") if info.category == "軽減8%" else Decimal("10")
        # 個別対応（0007）の仕入は用途区分の課区（仕　入・仕共通・仕非売）。どれも内税
        purchase = info.metadata.get("jdl_tax_scope") in {"仕　入", "仕共通", "仕非売"}
        lines.append(replace(line, tax_info=replace(
            info,
            rate=rate,
            reduced_rate=True if rate == 8 else None,
            tax_inclusion="INCLUDED" if purchase else "EXCLUDED",
            tax_amount=(line.amount * rate / (Decimal("100") + rate)).quantize(Decimal("1"), rounding=ROUND_DOWN),
            metadata={**info.metadata, "jdl_tax_input_method": "内税" if purchase else "外税"},
        )))
    return replace(entry, lines=tuple(lines))


class _VerifiedTaxSemanticsTransform:
    def __init__(self, profile, context) -> None:
        self._profile = profile
        self._context = context

    def apply(self, source_entries, mapped_entries) -> JournalRouteResult:
        if simplified_excluded_context(self._context) or individual_excluded_context(self._context):
            return JournalRouteResult(tuple(_excluded_simplified_literals(entry) for entry in mapped_entries))
        transformed = tuple(
            apply_verified_tax_semantics(
                source,
                mapped,
                self._context,
                self._profile,
            )
            for source, mapped in zip(
                source_entries,
                mapped_entries,
                strict=True,
            )
        )
        return JournalRouteResult(transformed)
