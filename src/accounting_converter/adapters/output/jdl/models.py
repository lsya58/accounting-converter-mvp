from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from accounting_converter.domain.format_metadata import FormatIdentity
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode


JDL_OUTPUT_METADATA_KEY = "jdl_output_evidence_profile"
JDL_OUTPUT_FORMAT_ID = "jdl-ibex-cashbook-journal-csv-30-v0"


class JdlEvidenceProfile(str, Enum):
    BASIC_1111 = "SUPPORTED_1111_BASIC"
    BASIC_1000 = "SUPPORTED_1000_BASIC"
    SUBACCOUNT_1000 = "SUPPORTED_1000_SUBACCOUNT"
    DEPARTMENT_1111 = "SUPPORTED_1111_DEPARTMENT"
    TAX_INCLUDED_1111 = "SUPPORTED_1111_TAX_INCLUDED"
    TAX_PURCHASE_10_SUBACCOUNT_INCLUDED_1111 = (
        "SUPPORTED_1111_TAX_PURCHASE_10_SUBACCOUNT_INCLUDED"
    )
    TAX_PURCHASE_REDUCED_8_INCLUDED_1111 = (
        "SUPPORTED_1111_TAX_PURCHASE_REDUCED_8_INCLUDED"
    )
    TAX_SALES_10_INCLUDED_1111 = "SUPPORTED_1111_TAX_SALES_10_INCLUDED"
    TAX_SALES_10_SUBACCOUNT_INCLUDED_1111 = (
        "SUPPORTED_1111_TAX_SALES_10_SUBACCOUNT_INCLUDED"
    )
    TAX_SALES_REDUCED_8_SUBACCOUNT_INCLUDED_1111 = (
        "SUPPORTED_1111_TAX_SALES_REDUCED_8_SUBACCOUNT_INCLUDED"
    )
    TAX_NON_TAXABLE_PURCHASE_SUBACCOUNT_INCLUDED_1111 = (
        "SUPPORTED_1111_TAX_NON_TAXABLE_PURCHASE_SUBACCOUNT_INCLUDED"
    )
    TAX_NON_TAXABLE_SALES_SUBACCOUNT_INCLUDED_1111 = (
        "SUPPORTED_1111_TAX_NON_TAXABLE_SALES_SUBACCOUNT_INCLUDED"
    )
    TAX_OUT_OF_SCOPE_SUBACCOUNT_INCLUDED_1111 = (
        "SUPPORTED_1111_TAX_OUT_OF_SCOPE_SUBACCOUNT_INCLUDED"
    )
    # 税込・補助なしの 1対1。会社の種類ごとの実機往復だけを根拠にする（課区×側は preflight の表）
    TAX_INCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111 = (
        "EVIDENCED_1111_TAX_INCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT"
    )
    # EVID-MF-JDL-35-5-SIMPLIFIED-0004-ROUNDTRIP-001（0004、税抜・簡易・第五種・切捨て、補助なしの 1対1）
    TAX_EXCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111 = "EVIDENCED_1111_TAX_EXCLUDED_SIMPLIFIED_NO_SUBACCOUNT"
    # EVID-MF-JDL-35-5-SIMPLIFIED-2D1C-PURCHASE-0004-ROUNDTRIP-001（0004、仕入だけの 2D1C、補助なし）
    MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE = "EVIDENCED_MF_COMPOUND_2D1C_TAX_EXCLUDED_SIMPLIFIED_PURCHASE"
    # EVID-MF-JDL-35-5-INDIVIDUAL-0007-ROUNDTRIP-001（0007、税抜・原則・個別対応・切捨て、補助なしの 1対1）
    TAX_EXCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT_1111 = (
        "EVIDENCED_1111_TAX_EXCLUDED_STANDARD_INDIVIDUAL_NO_SUBACCOUNT"
    )
    TAX_INCLUDED_SIMPLIFIED_NO_SUBACCOUNT_1111 = (
        "EVIDENCED_1111_TAX_INCLUDED_SIMPLIFIED_NO_SUBACCOUNT"
    )
    TAX_EXCLUDED_1111 = "SUPPORTED_1111_TAX_EXCLUDED"
    MF_TAX_EXCLUDED_PROPORTIONAL_1111 = (
        "SUPPORTED_MF_1111_TAX_EXCLUDED_PROPORTIONAL"
    )
    MF_NO_TAX_PROPORTIONAL_1111 = "SUPPORTED_MF_1111_NO_TAX_PROPORTIONAL"
    MF_SALES10_EXCLUDED_PROPORTIONAL_1111 = (
        "EVIDENCED_MF_1111_SALES10_EXCLUDED_PROPORTIONAL"
    )
    MF_NONPUR_PROPORTIONAL_1111 = "EVIDENCED_MF_1111_NONPUR_PROPORTIONAL"
    MF_NONSALE_PROPORTIONAL_1111 = "EVIDENCED_MF_1111_NONSALE_PROPORTIONAL"
    # EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001（0002、税抜・一括比例・切捨て）
    MF_REDUCED8_PURCHASE_EXCLUDED_PROPORTIONAL_1111 = (
        "EVIDENCED_MF_1111_REDUCED8_PURCHASE_EXCLUDED_PROPORTIONAL"
    )
    MF_REDUCED8_SALES_EXCLUDED_PROPORTIONAL_1111 = (
        "EVIDENCED_MF_1111_REDUCED8_SALES_EXCLUDED_PROPORTIONAL"
    )
    # EVID-MF-JDL-35-5-MIXED-SALES-EXPORT-0009-ROUNDTRIP-001（0009、税抜・一括比例）の #3 輸出売
    MF_EXPORT_SALES_PROPORTIONAL_1111 = "EVIDENCED_MF_1111_EXPORT_SALES_PROPORTIONAL"
    COMPOUND_1D3C = "SUPPORTED_COMPOUND_1D3C"
    COMPOUND_1D3C_LINE_DESCRIPTIONS = (
        "SUPPORTED_COMPOUND_1D3C_LINE_DESCRIPTIONS"
    )
    COMPOUND_2D2C_LINE_DESCRIPTIONS = "SUPPORTED_COMPOUND_2D2C_LINE_DESCRIPTIONS"
    COMPOUND_2D2C_PURCHASE_10_TAXABLE = (
        "SUPPORTED_COMPOUND_2D2C_PURCHASE_10_TAXABLE"
    )
    COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT = (
        "SUPPORTED_COMPOUND_2D2C_PURCHASE_10_TAXABLE_NO_SUBACCOUNT"
    )
    MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL = (
        "SUPPORTED_MF_COMPOUND_2D2C_TAX_EXCLUDED_PROPORTIONAL"
    )
    MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL = (
        "EVIDENCED_MF_COMPOUND_1D2C_TAX_EXCLUDED_PROPORTIONAL"
    )
    # Generic compound in the 税抜・一括比例配分 Context; each shape is gated by
    # its own Evidence in capability composition, never by this profile alone.
    MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL = (
        "EVIDENCED_MF_COMPOUND_TAX_EXCLUDED_PROPORTIONAL"
    )
    # Composed only from scoped_evidence (one exact company scope: rounding,
    # voucher row limit, tax context); checked again by preflight.
    SCOPED_COMPOSED_TAX_EXCLUDED_PROPORTIONAL = (
        "EVIDENCED_SCOPED_COMPOSED_TAX_EXCLUDED_PROPORTIONAL"
    )
    MF_OUTPUR_COMPOUND_4D6C = "EVIDENCED_MF_OUTPUR_COMPOUND_4D6C"
    MF_OUTPUR_COMPOUND_5D7C = "EVIDENCED_MF_OUTPUR_COMPOUND_5D7C"
    MF_OUTPUR_COMPOUND_5D8C = "EVIDENCED_MF_OUTPUR_COMPOUND_5D8C"
    COMPOUND_2D1C_LINE_DESCRIPTIONS = "SUPPORTED_COMPOUND_2D1C_LINE_DESCRIPTIONS"
    COMPOUND_2D3C_LINE_DESCRIPTIONS = "SUPPORTED_COMPOUND_2D3C_LINE_DESCRIPTIONS"
    COMPOUND_4D6C_LINE_DESCRIPTIONS = "SUPPORTED_COMPOUND_4D6C_LINE_DESCRIPTIONS"
    COMPOUND_5D7C_LINE_DESCRIPTIONS = "SUPPORTED_COMPOUND_5D7C_LINE_DESCRIPTIONS"
    COMPOUND_5D8C_LINE_DESCRIPTIONS = "SUPPORTED_COMPOUND_5D8C_LINE_DESCRIPTIONS"


class JdlContextConfirmationState(str, Enum):
    CONFIRMED = "CONFIRMED"
    UNCONFIRMED = "UNCONFIRMED"


class JdlContextProvenance(str, Enum):
    USER_CONFIRMED_RUNTIME_SNAPSHOT = "USER_CONFIRMED_RUNTIME_SNAPSHOT"
    LOCAL_VERIFIED_SNAPSHOT = "LOCAL_VERIFIED_SNAPSHOT"
    UNCONFIRMED = "UNCONFIRMED"


class JdlTaxationMethod(str, Enum):
    UNCONFIRMED = "UNCONFIRMED"
    STANDARD = "STANDARD"
    SIMPLIFIED = "SIMPLIFIED"


class JdlInputTaxCreditMethod(str, Enum):
    UNCONFIRMED = "UNCONFIRMED"
    INDIVIDUAL = "INDIVIDUAL"
    PROPORTIONAL = "PROPORTIONAL"


class JdlTaxRounding(str, Enum):
    """JDL company setting 端数処理 for consumption tax (売上 / 仕入 separately)."""

    UNCONFIRMED = "UNCONFIRMED"
    FLOOR = "FLOOR"  # 切り捨て
    HALF_UP = "HALF_UP"  # 四捨五入
    CEILING = "CEILING"  # 切り上げ


@dataclass(frozen=True)
class JdlUnusableSubaccount:
    """A subaccount registered in the JDL master that this app cannot write.

    Kept so the master stays complete (fingerprint, "parent requires a
    subaccount"), but never offered or accepted as a mapping target.
    """

    parent_account: str
    parent_account_code: str
    code: str
    name: str
    reason: str


UNUSABLE_SUBACCOUNT_NAME_TOO_LONG = "NAME_EXCEEDS_JDL_IMPORT_FIELD"


class JdlSimplifiedBusinessCategory(str, Enum):
    FIRST = "FIRST"
    SECOND = "SECOND"
    THIRD = "THIRD"
    FOURTH = "FOURTH"
    FIFTH = "FIFTH"
    SIXTH = "SIXTH"


@dataclass(frozen=True)
class JdlAccountIdentity:
    mapping_value: str
    target_master_code: str
    target_name: str
    target_formal_name: str


@dataclass(frozen=True)
class JdlSubaccountIdentity:
    parent_account: str
    mapping_value: str
    target_master_code: str
    output_code: str
    output_name: str
    output_representation_confirmed: bool
    parent_account_code: str = ""
    target_name: str = ""


@dataclass(frozen=True)
class JdlDepartmentIdentity:
    mapping_value: str
    target_master_code: str
    output_code: str
    output_name: str
    target_formal_name: str = ""


@dataclass(frozen=True)
class JdlTargetContext:
    product: str
    version: str
    accounts: frozenset[str]
    tax_processing_mode: JdlTaxProcessingMode
    target_format_identity: FormatIdentity | None = None
    account_master: tuple[JdlAccountIdentity, ...] = ()
    subaccounts: tuple[JdlSubaccountIdentity, ...] = ()
    departments: tuple[JdlDepartmentIdentity, ...] = ()
    department_processing_enabled: bool = False
    standard_taxation_confirmed: bool = False
    individual_credit_method_confirmed: bool = False
    taxation_method: JdlTaxationMethod = JdlTaxationMethod.UNCONFIRMED
    input_tax_credit_method: JdlInputTaxCreditMethod = (
        JdlInputTaxCreditMethod.UNCONFIRMED
    )
    simplified_business_category: JdlSimplifiedBusinessCategory | None = None
    no_fuzzy_matching: bool = True
    no_automatic_replacement: bool = True
    confirmation_state: JdlContextConfirmationState = (
        JdlContextConfirmationState.UNCONFIRMED
    )
    provenance: JdlContextProvenance = JdlContextProvenance.UNCONFIRMED
    # Human-transcribed JDL 端数処理. Not part of the Tax Context identity: it
    # does not change which JDL tax literal a source tax maps to, only which
    # explicit tax amounts are safe to hand to JDL.
    sales_tax_rounding: JdlTaxRounding = JdlTaxRounding.UNCONFIRMED
    purchase_tax_rounding: JdlTaxRounding = JdlTaxRounding.UNCONFIRMED
    # In the JDL master but not selectable (see JdlUnusableSubaccount).
    unusable_subaccounts: tuple[JdlUnusableSubaccount, ...] = ()
    # Human-transcribed JDL 会社設定「振替伝票入力行数」(rows per voucher).
    # None = not confirmed; never inferred. Not part of the Tax Context identity.
    voucher_row_limit: int | None = None
    # The company setting this context was resolved for (CompanySettingStore.resolve sets it from the existing
    # company_setting_id). Never stored in jdl-context.json and not part of any identity hash: it only lets an
    # approval saved in a (possibly shared) profile be checked against the company that is converting. None = the
    # context did not come from a resolved company setting, so a company-bound approval cannot be verified.
    company_setting_id: str | None = None

    def parent_has_subaccounts(self, *, code: str | None = None, name: str | None = None) -> bool:
        """JDL requires a subaccount on a parent with any registered subaccount,
        including ones this app cannot write."""
        return any(
            (code is not None and item.parent_account_code == code)
            or (name is not None and item.parent_account == name)
            for item in (*self.subaccounts, *self.unusable_subaccounts)
        )

    def privacy_safe_summary(self) -> dict[str, str | int]:
        return {
            "target_product": self.product,
            "target_version": self.version,
            "context_confirmation": self.confirmation_state.value,
            "context_provenance": self.provenance.value,
            "account_master_count": len(self.account_master),
            "subaccount_master_count": len(self.subaccounts),
            "department_master_count": len(self.departments),
            "tax_company_context": self.tax_processing_mode.value,
            "taxation_method": self.effective_taxation_method.value,
        }

    @property
    def effective_taxation_method(self) -> JdlTaxationMethod:
        if self.taxation_method is not JdlTaxationMethod.UNCONFIRMED:
            return self.taxation_method
        if self.standard_taxation_confirmed:
            return JdlTaxationMethod.STANDARD
        return JdlTaxationMethod.UNCONFIRMED

    @property
    def effective_input_tax_credit_method(self) -> JdlInputTaxCreditMethod:
        if self.input_tax_credit_method is not JdlInputTaxCreditMethod.UNCONFIRMED:
            return self.input_tax_credit_method
        if self.individual_credit_method_confirmed:
            return JdlInputTaxCreditMethod.INDIVIDUAL
        return JdlInputTaxCreditMethod.UNCONFIRMED


@dataclass(frozen=True)
class JdlOutputRow:
    identifier_flag: str
    voucher_number: str
    journal_date: str
    debit_account_code: str
    debit_account_name: str
    debit_account_formal_name: str
    debit_subaccount_code: str
    debit_subaccount_name: str
    debit_tax_scope: str
    debit_tax_category: str
    debit_tax_input_method: str
    debit_amount: str
    debit_tax_amount: str
    credit_account_code: str
    credit_account_name: str
    credit_account_formal_name: str
    credit_subaccount_code: str
    credit_subaccount_name: str
    credit_tax_scope: str
    credit_tax_category: str
    credit_tax_input_method: str
    credit_amount: str
    credit_tax_amount: str
    description: str
    debit_transaction_account: str
    credit_transaction_account: str
    debit_department_code: str
    debit_department_name: str
    credit_department_code: str
    credit_department_name: str

    def columns(self) -> tuple[str, ...]:
        return (
            self.identifier_flag,
            self.voucher_number,
            self.journal_date,
            self.debit_account_code,
            self.debit_account_name,
            self.debit_account_formal_name,
            self.debit_subaccount_code,
            self.debit_subaccount_name,
            self.debit_tax_scope,
            self.debit_tax_category,
            self.debit_tax_input_method,
            self.debit_amount,
            self.debit_tax_amount,
            self.credit_account_code,
            self.credit_account_name,
            self.credit_account_formal_name,
            self.credit_subaccount_code,
            self.credit_subaccount_name,
            self.credit_tax_scope,
            self.credit_tax_category,
            self.credit_tax_input_method,
            self.credit_amount,
            self.credit_tax_amount,
            self.description,
            self.debit_transaction_account,
            self.credit_transaction_account,
            self.debit_department_code,
            self.debit_department_name,
            self.credit_department_code,
            self.credit_department_name,
        )


@dataclass(frozen=True)
class JdlOutputPlan:
    rows: tuple[JdlOutputRow, ...]
    evidence_profiles: tuple[JdlEvidenceProfile, ...]
    journal_count: int
