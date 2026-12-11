from __future__ import annotations

from datetime import date

from accounting_converter.diagnostics.jdl_csv.observed_schemas import (
    jdl_ibex_cashbook_35_5_observed_schema,
)
from accounting_converter.domain.format_metadata import (
    BlankPolicy,
    Capability,
    CapabilityStatus,
    EvidenceLevel,
    FieldDataType,
    FieldDefinition,
    FormatCapabilities,
    FormatDirection,
    FormatIdentity,
    JournalGroupingStrategy,
    SchemaDefinition,
    SemanticField,
    SourceProvenance,
)

from .jdl_official import jdl_ibex_cashbook_official_journal_import_spec
from .yayoi_official import yayoi_accounting_05_official_import_spec


def freee_client_registration_source_identity() -> FormatIdentity:
    """顧問先の登録だけに使う入力元 freee（仕訳帳CSV）の名札（2026-12-11）.

    この名札の対応設定は科目・税区分の対応を持たない（JDL の科目一覧と税の設定だけ）。
    変換は client_conversion がファイルの形式を見分けて行い、この名札で読み方は決めない。
    adapter registry には入れない。
    """
    return FormatIdentity(
        vendor="freee",
        product="freee会計",
        format_name="Client registration source (JDL context only)",
        direction=FormatDirection.INPUT,
        evidence_level=EvidenceLevel.OBSERVED,
        notes="Registration-only identity; carries no account or tax mappings.",
    )


def yayoi_next_client_registration_source_identity() -> FormatIdentity:
    """顧問先の登録だけに使う入力元 弥生会計 Next（インポート形式の書き出し）の名札（2026-12-11）.

    弥生（デスクトップ）の名札とは別。科目・税区分の対応を持たない。adapter registry には入れない。
    """
    return FormatIdentity(
        vendor="弥生",
        product="弥生会計 Next",
        format_name="Client registration source (JDL context only)",
        direction=FormatDirection.INPUT,
        evidence_level=EvidenceLevel.OBSERVED,
        notes="Registration-only identity; carries no account or tax mappings.",
    )


YAYOI_DESKTOP_SOURCE = SourceProvenance(
    title="仕訳データの項目と記述形式（他製品から仕訳データをインポートする場合など）",
    url="https://support.yayoi-kk.co.jp/faq_Subcontents.html?page_id=18545",
    evidence_level=EvidenceLevel.OFFICIAL_DOCUMENTED,
    retrieved_at=date(2026, 9, 2),
    notes="弥生会計05以降のインポート形式。実利用製品/versionの検証は未完了。",
)

YAYOI_NEXT_SOURCE = SourceProvenance(
    title="インポートデータの記述形式",
    url="https://support.yayoi-kk.co.jp/subcontents.html?page_id=29611",
    evidence_level=EvidenceLevel.OFFICIAL_DOCUMENTED,
    retrieved_at=date(2026, 9, 2),
    notes="弥生会計 Next。25項目または27項目が公式に示されるため、Yayoi=25列とはしない。",
)

YAYOI_AE19_OBSERVED_SOURCE = SourceProvenance(
    title="弥生会計 AE19 direct export observed evidence",
    url=None,
    evidence_level=EvidenceLevel.OBSERVED,
    verified_at=date(2026, 9, 10),
    notes=(
        "Fully fictional raw exports from Yayoi AE19 direct export. "
        "Observed evidence only; not a universal Yayoi specification."
    ),
)

JDL_OBSERVED_SOURCE = SourceProvenance(
    title="JDL IBEX 出納帳 35.5 実データ観測",
    url=None,
    evidence_level=EvidenceLevel.OBSERVED,
    verified_at=date(2026, 8, 27),
    notes=(
        "Observed schema overall is not a verified formal specification. "
        "A JDL-origin round-trip and several explicitly scoped generator-authored "
        "single-record artifacts have real-import verification."
    ),
)

JDL_IBEX_CASHBOOK_MANUAL_SOURCE = SourceProvenance(
    title=(
        "JDL IBEX 出納帳 操作マニュアル CSV形式で出力するには / "
        "CSV形式のデータを取り込むには"
    ),
    url=None,
    evidence_level=EvidenceLevel.OFFICIAL_DOCUMENTED,
    retrieved_at=date(2026, 9, 14),
    notes=(
        "Manual pages P319-P322 and P326-P327; footer date 2024-02-14. "
        "A JDL-origin round-trip and two generator-authored single-record variants "
        "passed scoped real import; the full format remains unverified."
    ),
)

MONEYFORWARD_JOURNAL_EXPORT_OBSERVED_SOURCE = SourceProvenance(
    title="Money Forward クラウド会計 仕訳帳CSV Export observed evidence",
    url=None,
    evidence_level=EvidenceLevel.OBSERVED,
    verified_at=date(2026, 10, 6),
    notes=(
        "Human-created synthetic journals exported from Money Forward Cloud "
        "Accounting. Product version/build is unknown; this is not a universal schema."
    ),
)

MONEYFORWARD_JOURNAL_EXPORT_HEADER = (
    "取引No", "取引日", "借方勘定科目", "借方補助科目", "借方部門",
    "借方取引先", "借方税区分", "借方インボイス", "借方金額(円)",
    "貸方勘定科目", "貸方補助科目", "貸方部門", "貸方取引先",
    "貸方税区分", "貸方インボイス", "貸方金額(円)", "摘要", "タグ", "メモ",
)


_YAYOI_SEMANTIC_FIELDS: dict[str, SemanticField] = {
    "識別フラグ": SemanticField.IDENTIFIER_FLAG,
    "伝票No.": SemanticField.VOUCHER_NUMBER,
    "伝票No": SemanticField.VOUCHER_NUMBER,
    "取引日付": SemanticField.DATE,
    "借方勘定科目": SemanticField.DEBIT_ACCOUNT,
    "借方補助科目": SemanticField.DEBIT_SUBACCOUNT,
    "借方部門": SemanticField.DEBIT_DEPARTMENT,
    "借方税区分": SemanticField.DEBIT_TAX_CATEGORY,
    "借方金額": SemanticField.DEBIT_AMOUNT,
    "借方税金額": SemanticField.DEBIT_TAX_AMOUNT,
    "貸方勘定科目": SemanticField.CREDIT_ACCOUNT,
    "貸方補助科目": SemanticField.CREDIT_SUBACCOUNT,
    "貸方部門": SemanticField.CREDIT_DEPARTMENT,
    "貸方税区分": SemanticField.CREDIT_TAX_CATEGORY,
    "貸方金額": SemanticField.CREDIT_AMOUNT,
    "貸方税金額": SemanticField.CREDIT_TAX_AMOUNT,
    "摘要": SemanticField.DESCRIPTION,
    "仕訳メモ": SemanticField.JOURNAL_MEMO,
    "調整": SemanticField.ADJUSTMENT_FLAG,
}

_JDL_OBSERVED_FIELDS: dict[str, SemanticField] = {
    "//識別フラグ": SemanticField.IDENTIFIER_FLAG,
    "伝番": SemanticField.VOUCHER_NUMBER,
    "日付": SemanticField.DATE,
    "借方科目名称": SemanticField.DEBIT_ACCOUNT,
    "借方補助名称": SemanticField.DEBIT_SUBACCOUNT,
    "借方税区": SemanticField.DEBIT_TAX_CATEGORY,
    "借方金額": SemanticField.DEBIT_AMOUNT,
    "借方消費税": SemanticField.DEBIT_TAX_AMOUNT,
    "貸方科目名称": SemanticField.CREDIT_ACCOUNT,
    "貸方補助名称": SemanticField.CREDIT_SUBACCOUNT,
    "貸方税区": SemanticField.CREDIT_TAX_CATEGORY,
    "貸方金額": SemanticField.CREDIT_AMOUNT,
    "貸方消費税": SemanticField.CREDIT_TAX_AMOUNT,
    "摘要": SemanticField.DESCRIPTION,
    "借方部門名称": SemanticField.DEBIT_DEPARTMENT,
    "貸方部門名称": SemanticField.CREDIT_DEPARTMENT,
}

_JDL_OFFICIAL_FIELDS: dict[str, SemanticField] = {
    "//識別フラグ": SemanticField.IDENTIFIER_FLAG,
    "伝番": SemanticField.VOUCHER_NUMBER,
    "日付": SemanticField.DATE,
    "借方科目": SemanticField.DEBIT_ACCOUNT,
    "借方科目名称": SemanticField.DEBIT_ACCOUNT,
    "借方科目正式名称": SemanticField.DEBIT_ACCOUNT,
    "借方補助": SemanticField.DEBIT_SUBACCOUNT,
    "借方補助名称": SemanticField.DEBIT_SUBACCOUNT,
    "借方課区": SemanticField.DEBIT_TAX_CATEGORY,
    "借方税区": SemanticField.DEBIT_TAX_CATEGORY,
    "借方税入力方法": SemanticField.UNKNOWN,
    "借方金額": SemanticField.DEBIT_AMOUNT,
    "借方消費税": SemanticField.DEBIT_TAX_AMOUNT,
    "貸方科目": SemanticField.CREDIT_ACCOUNT,
    "貸方科目名称": SemanticField.CREDIT_ACCOUNT,
    "貸方科目正式名称": SemanticField.CREDIT_ACCOUNT,
    "貸方補助": SemanticField.CREDIT_SUBACCOUNT,
    "貸方補助名称": SemanticField.CREDIT_SUBACCOUNT,
    "貸方課区": SemanticField.CREDIT_TAX_CATEGORY,
    "貸方税区": SemanticField.CREDIT_TAX_CATEGORY,
    "貸方税入力方法": SemanticField.UNKNOWN,
    "貸方金額": SemanticField.CREDIT_AMOUNT,
    "貸方消費税": SemanticField.CREDIT_TAX_AMOUNT,
    "摘要": SemanticField.DESCRIPTION,
    "借方取引科目": SemanticField.UNKNOWN,
    "貸方取引科目": SemanticField.UNKNOWN,
    "借方部門コード": SemanticField.DEBIT_DEPARTMENT,
    "借方部門名称": SemanticField.DEBIT_DEPARTMENT,
    "貸方部門コード": SemanticField.CREDIT_DEPARTMENT,
    "貸方部門名称": SemanticField.CREDIT_DEPARTMENT,
}

_MONEYFORWARD_OBSERVED_FIELDS: dict[str, SemanticField] = {
    "取引No": SemanticField.VOUCHER_NUMBER,
    "取引日": SemanticField.DATE,
    "借方勘定科目": SemanticField.DEBIT_ACCOUNT,
    "借方補助科目": SemanticField.DEBIT_SUBACCOUNT,
    "借方部門": SemanticField.DEBIT_DEPARTMENT,
    "借方税区分": SemanticField.DEBIT_TAX_CATEGORY,
    "借方インボイス": SemanticField.INVOICE_CLASSIFICATION,
    "借方金額(円)": SemanticField.DEBIT_AMOUNT,
    "貸方勘定科目": SemanticField.CREDIT_ACCOUNT,
    "貸方補助科目": SemanticField.CREDIT_SUBACCOUNT,
    "貸方部門": SemanticField.CREDIT_DEPARTMENT,
    "貸方税区分": SemanticField.CREDIT_TAX_CATEGORY,
    "貸方インボイス": SemanticField.INVOICE_CLASSIFICATION,
    "貸方金額(円)": SemanticField.CREDIT_AMOUNT,
    "摘要": SemanticField.DESCRIPTION,
    "メモ": SemanticField.JOURNAL_MEMO,
}


def moneyforward_cloud_journal_export_observed_schema() -> SchemaDefinition:
    fields = tuple(
        FieldDefinition(
            field_id=f"moneyforward_journal_export_col_{position:02d}",
            display_name=name,
            semantic_field=_MONEYFORWARD_OBSERVED_FIELDS.get(name, SemanticField.UNKNOWN),
            column_position=position,
            required=name in {"取引No", "取引日"},
            data_type=(
                FieldDataType.DATE if name == "取引日" else
                FieldDataType.DECIMAL if name.endswith("金額(円)") else
                FieldDataType.TEXT
            ),
            blank_policy=(
                BlankPolicy.REQUIRED if name in {"取引No", "取引日"}
                else BlankPolicy.OPTIONAL
            ),
            evidence=EvidenceLevel.OBSERVED,
            source=MONEYFORWARD_JOURNAL_EXPORT_OBSERVED_SOURCE,
        )
        for position, name in enumerate(MONEYFORWARD_JOURNAL_EXPORT_HEADER, start=1)
    )
    return SchemaDefinition(
        identity=FormatIdentity(
            vendor="Money Forward",
            product="Money Forward クラウド会計",
            format_name="仕訳帳 CSV Export Observed 19-column",
            direction=FormatDirection.INPUT,
            evidence_level=EvidenceLevel.OBSERVED,
            source_reference=MONEYFORWARD_JOURNAL_EXPORT_OBSERVED_SOURCE,
            notes="Exact observed 19-column export identity; product version/build unknown.",
        ),
        fields=fields,
        capabilities=FormatCapabilities(
            supports_subaccount=Capability(CapabilityStatus.SUPPORTED),
            supports_department=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_category=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_amount=Capability(CapabilityStatus.UNSUPPORTED),
            supports_invoice_classification=Capability(CapabilityStatus.SUPPORTED),
            supports_description=Capability(CapabilityStatus.SUPPORTED),
            supports_voucher_number=Capability(CapabilityStatus.SUPPORTED),
            supports_compound_journal=Capability(CapabilityStatus.SUPPORTED),
            supports_multiple_debit_lines=Capability(CapabilityStatus.SUPPORTED),
            supports_multiple_credit_lines=Capability(CapabilityStatus.SUPPORTED),
            supports_header=Capability(CapabilityStatus.SUPPORTED),
            accepted_extensions=(".csv",),
            encoding_candidates=("cp932",),
            delimiter=",",
            column_count_rules=(19,),
            journal_grouping_strategy=JournalGroupingStrategy.TRANSACTION_NUMBER_CONTIGUOUS,
        ),
        delimiter=",",
        encoding="cp932",
        has_header=CapabilityStatus.SUPPORTED,
        column_count=19,
        date_formats=("%Y/%m/%d",),
        numeric_format="positive_integer_yen_observed",
        blank_representation="empty_quoted_field",
        notes=(
            "Observed input adapter scope only. Header match does not identify all "
            "Money Forward versions or enable an MF-to-JDL production route."
        ),
    )


def yayoi_journal_report_generic_identity() -> FormatIdentity:
    """Yayoi 「仕訳日記帳」 report exported in 汎用形式 (observed, 31 columns).

    A report export, distinct from the Yayoi import format and its 25-field
    identity. See docs/design/yayoi_journal_report_source.md.
    """
    return FormatIdentity(
        vendor="弥生",
        product="弥生会計",
        format_name="仕訳日記帳 汎用形式 Observed 31-column",
        direction=FormatDirection.INPUT,
        evidence_level=EvidenceLevel.OBSERVED,
        notes="Observed report export; product edition and version unknown.",
    )


def yayoi_desktop_import_25_documented_schema() -> SchemaDefinition:
    spec = yayoi_accounting_05_official_import_spec()
    fields = tuple(
        FieldDefinition(
            field_id=f"yayoi_desktop_25_col_{column.position:02d}",
            display_name=column.name,
            semantic_field=_YAYOI_SEMANTIC_FIELDS.get(
                column.name,
                SemanticField.UNKNOWN,
            ),
            column_position=column.position,
            required=column.required,
            data_type=_data_type(column.data_type),
            max_length=column.max_length,
            allowed_values=(
                spec.identifier_flags if column.position == 1 else ()
            ),
            blank_policy=(
                BlankPolicy.REQUIRED if column.required else BlankPolicy.OPTIONAL
            ),
            evidence=EvidenceLevel.OFFICIAL_DOCUMENTED,
            source=YAYOI_DESKTOP_SOURCE,
        )
        for column in spec.columns
    )
    return SchemaDefinition(
        identity=FormatIdentity(
            vendor="Yayoi",
            product="Yayoi Accounting Desktop",
            format_name="Yayoi Import Format",
            direction=FormatDirection.INPUT,
            evidence_level=EvidenceLevel.OFFICIAL_DOCUMENTED,
            version_range="05+",
            source_reference=YAYOI_DESKTOP_SOURCE,
            notes="Official documented import format; real export CSV verification pending.",
        ),
        fields=fields,
        capabilities=FormatCapabilities(
            supports_subaccount=Capability(CapabilityStatus.SUPPORTED),
            supports_department=Capability(
                CapabilityStatus.CONDITIONAL,
                "Depends on product grade.",
            ),
            supports_tax_category=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_amount=Capability(CapabilityStatus.SUPPORTED),
            supports_invoice_classification=Capability(CapabilityStatus.CONDITIONAL),
            supports_description=Capability(CapabilityStatus.SUPPORTED),
            supports_voucher_number=Capability(CapabilityStatus.SUPPORTED),
            supports_compound_journal=Capability(CapabilityStatus.SUPPORTED),
            supports_multiple_debit_lines=Capability(CapabilityStatus.CONDITIONAL),
            supports_multiple_credit_lines=Capability(CapabilityStatus.CONDITIONAL),
            supports_header=Capability(CapabilityStatus.UNKNOWN),
            accepted_extensions=(".txt", ".csv"),
            encoding_candidates=("cp932", "utf-8", "utf-8-sig"),
            delimiter=",",
            column_count_rules=(25,),
            maximum_field_lengths={
                field.semantic_field: field.max_length
                for field in fields
                if field.max_length is not None
                and field.semantic_field is not SemanticField.UNKNOWN
            },
            journal_grouping_strategy=JournalGroupingStrategy.IDENTIFIER_FLAG_SEQUENCE,
        ),
        delimiter=",",
        column_count=25,
        date_formats=("%Y%m%d", "%Y/%m/%d", "%Y/%-m/%-d", "wareki"),
        numeric_format="integer_yen",
        blank_representation="empty_field",
        notes="Not a verified input adapter profile.",
    )


def yayoi_ae19_direct_export_observed_schema() -> SchemaDefinition:
    spec = yayoi_accounting_05_official_import_spec()
    fields = tuple(
        FieldDefinition(
            field_id=f"yayoi_ae19_observed_col_{column.position:02d}",
            display_name=column.name,
            semantic_field=_YAYOI_SEMANTIC_FIELDS.get(
                column.name,
                SemanticField.UNKNOWN,
            ),
            column_position=column.position,
            required=column.required,
            data_type=_data_type(column.data_type),
            max_length=column.max_length,
            allowed_values=(
                spec.identifier_flags if column.position == 1 else ()
            ),
            blank_policy=(
                BlankPolicy.REQUIRED if column.required else BlankPolicy.OPTIONAL
            ),
            evidence=EvidenceLevel.OBSERVED,
            source=YAYOI_AE19_OBSERVED_SOURCE,
            notes=(
                "Column meaning is based on the official documented 25-field "
                "model and the observed AE19 direct export evidence."
            ),
        )
        for column in spec.columns
    )
    return SchemaDefinition(
        identity=FormatIdentity(
            vendor="Yayoi",
            product="Yayoi Accounting AE 19",
            format_name="Yayoi Import Format Direct Export Observed",
            direction=FormatDirection.INPUT,
            evidence_level=EvidenceLevel.OBSERVED,
            major_version="19",
            source_reference=YAYOI_AE19_OBSERVED_SOURCE,
            notes=(
                "Observed from fully fictional AE19 direct export files. "
                "Keep separate from the official documented desktop import schema."
            ),
        ),
        fields=fields,
        capabilities=FormatCapabilities(
            supports_subaccount=Capability(CapabilityStatus.SUPPORTED),
            supports_department=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_category=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_amount=Capability(CapabilityStatus.SUPPORTED),
            supports_invoice_classification=Capability(CapabilityStatus.UNKNOWN),
            supports_description=Capability(CapabilityStatus.SUPPORTED),
            supports_voucher_number=Capability(CapabilityStatus.SUPPORTED),
            supports_compound_journal=Capability(CapabilityStatus.SUPPORTED),
            supports_multiple_debit_lines=Capability(CapabilityStatus.SUPPORTED),
            supports_multiple_credit_lines=Capability(CapabilityStatus.UNKNOWN),
            supports_header=Capability(
                CapabilityStatus.UNSUPPORTED,
                "Observed AE19 direct export samples have no header row.",
            ),
            accepted_extensions=(".txt", ".csv"),
            encoding_candidates=("cp932",),
            delimiter=",",
            column_count_rules=(25,),
            maximum_field_lengths={
                field.semantic_field: field.max_length
                for field in fields
                if field.max_length is not None
                and field.semantic_field is not SemanticField.UNKNOWN
            },
            journal_grouping_strategy=JournalGroupingStrategy.IDENTIFIER_FLAG_SEQUENCE,
        ),
        delimiter=",",
        encoding="cp932",
        has_header=CapabilityStatus.UNSUPPORTED,
        column_count=25,
        date_formats=("JAPANESE_ERA_DOT_SLASH",),
        numeric_format="integer_yen_observed",
        blank_representation="empty_field",
        notes=(
            "Production input adapter scope is limited to observed AE19 direct "
            "exports with flags 2000, 2111, and 2110 -> 2100* -> 2101."
        ),
    )


def yayoi_next_documented_candidate_schema(
    column_count: int,
) -> SchemaDefinition:
    if column_count not in {25, 27}:
        raise ValueError("Yayoi Next documented candidates are 25 or 27 columns")
    return SchemaDefinition(
        identity=FormatIdentity(
            vendor="Yayoi",
            product="Yayoi Accounting Next",
            format_name=f"Yayoi Next Import Candidate {column_count}",
            direction=FormatDirection.INPUT,
            evidence_level=EvidenceLevel.OFFICIAL_DOCUMENTED,
            format_version=f"{column_count}-column",
            source_reference=YAYOI_NEXT_SOURCE,
            notes="Official documentation mentions 25 or 27 item structures; detailed field mapping is not finalized here.",
        ),
        fields=(),
        capabilities=FormatCapabilities(
            supports_subaccount=Capability(CapabilityStatus.SUPPORTED),
            supports_department=Capability(CapabilityStatus.UNKNOWN),
            supports_tax_category=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_amount=Capability(CapabilityStatus.UNKNOWN),
            supports_invoice_classification=Capability(CapabilityStatus.UNKNOWN),
            supports_description=Capability(CapabilityStatus.SUPPORTED),
            supports_voucher_number=Capability(CapabilityStatus.CONDITIONAL),
            supports_compound_journal=Capability(CapabilityStatus.SUPPORTED),
            supports_multiple_debit_lines=Capability(CapabilityStatus.CONDITIONAL),
            supports_multiple_credit_lines=Capability(CapabilityStatus.CONDITIONAL),
            supports_header=Capability(CapabilityStatus.UNKNOWN),
            accepted_extensions=(".csv", ".txt"),
            encoding_candidates=("cp932", "utf-8", "utf-8-sig"),
            delimiter=",",
            column_count_rules=(column_count,),
            journal_grouping_strategy=JournalGroupingStrategy.IDENTIFIER_FLAG_SEQUENCE,
        ),
        delimiter=",",
        column_count=column_count,
        notes="Candidate only. Do not auto-select as formal YayoiInputAdapter profile.",
    )


def jdl_ibex_cashbook_35_5_observed_schema_definition() -> SchemaDefinition:
    observed = jdl_ibex_cashbook_35_5_observed_schema()
    fields = tuple(
        FieldDefinition(
            field_id=f"jdl_cashbook_35_5_col_{index:02d}",
            display_name=name,
            semantic_field=_JDL_OBSERVED_FIELDS.get(name, SemanticField.UNKNOWN),
            column_position=index,
            required=False,
            data_type=_jdl_data_type(name),
            blank_policy=BlankPolicy.UNKNOWN,
            evidence=EvidenceLevel.OBSERVED,
            source=JDL_OBSERVED_SOURCE,
        )
        for index, name in enumerate(observed.observed_header, start=1)
    )
    return SchemaDefinition(
        identity=FormatIdentity(
            vendor="JDL",
            product="JDL IBEX 出納帳",
            format_name="observed_30_column_csv",
            direction=FormatDirection.OUTPUT,
            evidence_level=EvidenceLevel.OBSERVED,
            major_version="35",
            minor_version="5",
            source_reference=JDL_OBSERVED_SOURCE,
            notes=(
                "Observed from real CSV. Scoped 1111 paths succeeded, but the "
                "observed schema overall is not verified or production enabled."
            ),
        ),
        fields=fields,
        capabilities=FormatCapabilities(
            supports_subaccount=Capability(CapabilityStatus.SUPPORTED),
            supports_department=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_category=Capability(CapabilityStatus.SUPPORTED),
            supports_tax_amount=Capability(CapabilityStatus.SUPPORTED),
            supports_invoice_classification=Capability(CapabilityStatus.UNKNOWN),
            supports_description=Capability(CapabilityStatus.SUPPORTED),
            supports_voucher_number=Capability(CapabilityStatus.SUPPORTED),
            supports_compound_journal=Capability(CapabilityStatus.CONDITIONAL),
            supports_multiple_debit_lines=Capability(CapabilityStatus.CONDITIONAL),
            supports_multiple_credit_lines=Capability(CapabilityStatus.CONDITIONAL),
            supports_header=Capability(CapabilityStatus.SUPPORTED),
            accepted_extensions=(".csv",),
            encoding_candidates=("cp932",),
            delimiter=",",
            column_count_rules=(30,),
            journal_grouping_strategy=JournalGroupingStrategy.IDENTIFIER_FLAG_SEQUENCE,
        ),
        delimiter=",",
        encoding="cp932",
        has_header=CapabilityStatus.SUPPORTED,
        column_count=30,
        date_formats=("UNKNOWN_OBSERVED",),
        numeric_format="integer_yen_observed",
        blank_representation="UNKNOWN",
        notes="Observed schema remains separate from formal JDL FormatProfile.",
    )


def jdl_ibex_cashbook_migration_input_schema_definition() -> SchemaDefinition:
    """Strict, non-production input identity for JDL old-master migration."""
    observed = jdl_ibex_cashbook_35_5_observed_schema_definition()
    return SchemaDefinition(
        identity=FormatIdentity(
            vendor="JDL",
            product="JDL IBEX 出納帳",
            format_name="JDL 30-column old-master migration input",
            direction=FormatDirection.INPUT,
            evidence_level=EvidenceLevel.OBSERVED,
            major_version="35",
            minor_version="5",
            source_reference=JDL_OBSERVED_SOURCE,
            notes=(
                "Strict migration input identity. It is intentionally absent from "
                "the production adapter registry until Human mapping and tax "
                "Evidence gates are complete."
            ),
        ),
        fields=observed.fields,
        capabilities=observed.capabilities,
        delimiter=observed.delimiter,
        encoding="cp932",
        has_header=CapabilityStatus.SUPPORTED,
        column_count=30,
        date_formats=("%Y%m%d",),
        numeric_format="integer_yen_observed",
        blank_representation="empty_field",
        notes="NOT_FOR_PRODUCTION: JDL old-master migration foundation only.",
    )


def jdl_ibex_cashbook_official_journal_import_schema_definition() -> SchemaDefinition:
    spec = jdl_ibex_cashbook_official_journal_import_spec()
    fields = tuple(
        FieldDefinition(
            field_id=f"jdl_ibex_cashbook_official_import_col_{column.position:02d}",
            display_name=column.name,
            semantic_field=_JDL_OFFICIAL_FIELDS.get(column.name, SemanticField.UNKNOWN),
            column_position=column.position,
            required=column.required,
            data_type=_jdl_official_data_type(column.data_type),
            max_length=column.max_length,
            allowed_values=(
                spec.identifier_flag_values if column.position == 1 else ()
            ),
            blank_policy=(
                BlankPolicy.REQUIRED if column.required else BlankPolicy.OPTIONAL
            ),
            evidence=EvidenceLevel.OFFICIAL_DOCUMENTED,
            source=JDL_IBEX_CASHBOOK_MANUAL_SOURCE,
            notes=column.notes,
        )
        for column in spec.columns
    )
    return SchemaDefinition(
        identity=FormatIdentity(
            vendor="JDL",
            product="JDL IBEX 出納帳",
            format_name="CSV Journal Import 30-column Manual",
            direction=FormatDirection.OUTPUT,
            evidence_level=EvidenceLevel.OFFICIAL_DOCUMENTED,
            source_reference=JDL_IBEX_CASHBOOK_MANUAL_SOURCE,
            notes=(
                "Official documented CSV journal import schema from manual. "
                "Scoped JDL-origin and generator-authored single-record imports are "
                "verified, but the full schema is not verified or production enabled."
            ),
        ),
        fields=fields,
        capabilities=FormatCapabilities(
            supports_subaccount=Capability(
                CapabilityStatus.SUPPORTED,
                "Code or name can identify a subaccount; target master must contain it.",
            ),
            supports_department=Capability(
                CapabilityStatus.SUPPORTED,
                "Department columns are part of the documented 30 columns.",
            ),
            supports_tax_category=Capability(
                CapabilityStatus.CONDITIONAL,
                "Requiredness depends on company tax processing.",
            ),
            supports_tax_amount=Capability(
                CapabilityStatus.CONDITIONAL,
                "Required for tax-exclusive processing.",
            ),
            supports_invoice_classification=Capability(CapabilityStatus.UNKNOWN),
            supports_description=Capability(CapabilityStatus.SUPPORTED),
            supports_voucher_number=Capability(CapabilityStatus.SUPPORTED),
            supports_compound_journal=Capability(CapabilityStatus.SUPPORTED),
            supports_multiple_debit_lines=Capability(
                CapabilityStatus.CONDITIONAL,
                "Voucher line limit depends on company settings.",
            ),
            supports_multiple_credit_lines=Capability(
                CapabilityStatus.CONDITIONAL,
                "Voucher line limit depends on company settings.",
            ),
            supports_header=Capability(
                CapabilityStatus.SUPPORTED,
                "First physical row must be exact item-name header.",
            ),
            accepted_extensions=(".csv",),
            delimiter=",",
            column_count_rules=(30,),
            maximum_field_lengths={
                field.semantic_field: field.max_length
                for field in fields
                if field.max_length is not None
                and field.semantic_field is not SemanticField.UNKNOWN
            },
            journal_grouping_strategy=JournalGroupingStrategy.IDENTIFIER_FLAG_SEQUENCE,
        ),
        delimiter=",",
        has_header=CapabilityStatus.SUPPORTED,
        column_count=30,
        date_formats=("%Y%m%d",),
        numeric_format="integer_yen_tax_included",
        blank_representation="empty_field_for_unneeded_item",
        notes=(
            "Encoding/newline are not taken from the manual here; EXP-01 uses "
            "CP932/CRLF/BOM-less only as observed-compatible serialization."
        ),
    )
def default_format_schemas() -> tuple[SchemaDefinition, ...]:
    return (
        moneyforward_cloud_journal_export_observed_schema(),
        yayoi_desktop_import_25_documented_schema(),
        yayoi_ae19_direct_export_observed_schema(),
        yayoi_next_documented_candidate_schema(25),
        yayoi_next_documented_candidate_schema(27),
        jdl_ibex_cashbook_official_journal_import_schema_definition(),
        jdl_ibex_cashbook_35_5_observed_schema_definition(),
    )


def _data_type(value: str | None) -> FieldDataType:
    return {
        "文字": FieldDataType.TEXT,
        "数字": FieldDataType.NUMBER,
        "金額": FieldDataType.DECIMAL,
        "日付": FieldDataType.DATE,
    }.get(value or "", FieldDataType.UNKNOWN)


def _jdl_data_type(name: str) -> FieldDataType:
    if "日付" in name:
        return FieldDataType.DATE
    if "金額" in name or "消費税" in name:
        return FieldDataType.DECIMAL
    return FieldDataType.TEXT


def _jdl_official_data_type(value: str) -> FieldDataType:
    return {
        "文字": FieldDataType.TEXT,
        "数値": FieldDataType.NUMBER,
        "金額": FieldDataType.DECIMAL,
        "日付": FieldDataType.DATE,
    }.get(value, FieldDataType.UNKNOWN)
