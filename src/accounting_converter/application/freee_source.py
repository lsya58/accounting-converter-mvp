"""freee の仕訳CSV（新CSV・税抜経理／税込経理）を、ほかの会計ソフト向けの変換に使う入力元として読む.

税込経理（E4・E5B第1回の実出力、2026-12-05 の税込簡易の事業所の再出力）では、消費税の行はなく、
課税の行が「税込金額＋税金額＋内税」を1行で持つ。これは下の「本体に戻した」形と同じなので、そのまま使う。
税金額が空欄の課税の行・外税の行は止める。1つのファイルに税込経理と税抜経理が混ざっていたら全体を止める。

方針（Reo の判断 2026-12-05）: 税抜経理で freee が各仕訳に付ける「仮払・仮受消費税の行」は、
その税の本体の行に戻す（金額 = 本体＋消費税の行、税額 = 消費税の行の金額、内税）。
JDL・弥生などの「税込金額＋消費税額」の形と同じになり、取込先が自分で税抜に分ける。

読むのは、診断（application.freee_diagnosis）が次の理由「だけ」で止めている仕訳に限る:
- 科目・税区分の対応（変換の確認シートと canonical_tax の表で扱う）
- 形式の実機往復が未確認・変換方向が未公開（この経路は検証用）
- 経理方式の対応（利用者が変換先の会社の設定を確かめて選ぶ）
- 消費税の行の表し方（上の判断）、本体の税額が空欄・内税外税の対応（本体に戻すことで決まる。内税だけ）
それ以外（合算された消費税の行、本体と1対1にならない消費税の行、未観測の値・形、取引先・品目など
変換先に列のない情報、マイナス・0円、決算整理…）が1件でもあれば、何も変換しない。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path

from accounting_converter.adapters.input.freee.journal_csv import (
    OBSERVED_ROW_LAYOUTS,
    OBSERVED_TAX_LINE_LAYOUTS,
    TAX_ACCOUNTING_METHOD_KEY,
    FreeeJournalCsvParser,
    FreeeJournalVariant,
)
from accounting_converter.application import freee_diagnosis as fd
from accounting_converter.application.freee_tax_lines import (
    BLOCKER_JDL_UNVERIFIED,
    TAX_EXCLUSIVE,
    TAX_INCLUSIVE,
    BLOCKER_UNIDENTIFIED,
    TaxLineStatus,
    classify_tax_lines,
    pair_tax_rows_per_category,
)
from accounting_converter.application.freee_diagnosis import NEEDS_HUMAN_TRANSFORMATION, NO_JDL_COLUMN, information_class
from accounting_converter.domain.journal import JournalEntry
from accounting_converter.domain.source_information import source_fields
from accounting_converter.domain.journal_rows import (
    LINE_COUNTERPARTY_KEY,
    LINE_ROW_DESCRIPTION_KEY,
    LINE_ROW_KEY,
    ROW_ORDER_KEY,
    journal_physical_rows,
)

# 変換の確認シート・変換先の書き出し・この読み込みで扱うので、ここでは止めない理由
HANDLED_HERE = frozenset({
    "HUMAN:ACCOUNT_MAPPING",
    "HUMAN:TAX_MAPPING",
    "SYSTEM_EVIDENCE:FREEE_SOURCE_FORMAT_UNVERIFIED",
    "SYSTEM_IMPLEMENTATION:DIRECTION_NOT_PRODUCTION",
    "SYSTEM_EVIDENCE:FREEE_TAX_ACCOUNTING_METHOD_UNMAPPED",
    # 決算書表示名が科目名と違う（現金 → 現金及び預金 など）: 確認シートに表示名を並べ、人が科目を確定する
    # （Reo の判断 2026-12-06。変換は科目名で行い、表示名は参考）
    "HUMAN:ACCOUNT_DISPLAY_NAME_DIFFERS",
})
REFERENCE_COLUMN = "管理番号"
# 摘要に入れる情報（Reo の判断 2026-12-08、MF→JDL の取引先の引き継ぎと同じ形）:
# 自動で経理の明細の文言（取引内容）は備考が空の行だけ摘要にし、取引先名は「取引先:名前」を「 / 」でつなぐ。
STATEMENT_COLUMN = "取引内容"
COUNTERPARTY_COLUMNS = frozenset({"借方取引先名", "貸方取引先名"})
CARRY_COLUMNS = frozenset({STATEMENT_COLUMN, *COUNTERPARTY_COLUMNS})
CARRY_PREFIX = "取引先:"  # moneyforward_trade_partner.TRADE_PARTNER_DESCRIPTION_PREFIX と同じ
CARRY_SEPARATOR = " / "  # 同 TRADE_PARTNER_DESCRIPTION_SEPARATOR
CARRY_BLOCKER = "FREEE_SOURCE:DESCRIPTION_CARRY"
CARRY_UNSUPPORTED = "FREEE_SOURCE:DESCRIPTION_CARRY_UNSUPPORTED"
REFERENCE_BLOCKER = "FREEE_SOURCE:REFERENCE_NUMBER"
# 消費税の行を本体に戻せた仕訳だけ、ここでは止めない理由
HANDLED_BY_MERGE = frozenset({
    BLOCKER_JDL_UNVERIFIED,
    "SYSTEM_EVIDENCE:FREEE_TAX_AMOUNT_ABSENT",
    "SYSTEM_EVIDENCE:FREEE_TAX_INCLUSION_MAPPING_UNVERIFIED",
})

# 本体の 内税・外税 のうち、消費税の行を戻せるもの。外税は E5C-06（取引・外税）と E6 R（請求書）で、本体 外税・
# 消費税の行 内税 の組だけを観測（組の確認は freee_tax_lines が OBSERVED_TAX_LINE_INCLUSION_PAIRS で行う）。
MERGEABLE_BASE_INCLUSIONS = frozenset({"内税", "外税"})

REASON_TEXTS = {
    "SYSTEM_EVIDENCE:FREEE_TAX_LINE_AGGREGATED": "複数の行の消費税が1行にまとめられている（按分しないため止めます）",
    "SYSTEM_EVIDENCE:FREEE_TAX_LINE_UNIDENTIFIED": "消費税の行を特定できない（控除行がある、同じ税区分の本体が2行以上ある など）",
    "SYSTEM_EVIDENCE:FREEE_TAX_LINE_UNDETERMINABLE": "税込経理か税抜経理か分からない（旧CSV）",
    "SYSTEM_EVIDENCE:FREEE_TAX_AMOUNT_ABSENT": "課税の行に税額がない（税額を自動で計算し直すことはしません）",
    "SYSTEM_EVIDENCE:FREEE_TAX_INCLUSION_MAPPING_UNVERIFIED": "外税の行（まだ確認していない形）",
    "SYSTEM_EVIDENCE:FREEE_VALUE_UNOBSERVED": "まだ確認していない値がある",
    "SYSTEM_EVIDENCE:FREEE_JOURNAL_SHAPE_UNOBSERVED": "まだ確認していない行の並び",
    "SYSTEM_EVIDENCE:FREEE_HEADER_NOT_OBSERVED": "見たことのない列の並び（freee の出力形式が変わった可能性）",
    "SYSTEM_EVIDENCE:FREEE_REGISTRATION_SOURCE_UNOBSERVED": "まだ確認していない登録方法の仕訳",
    "SYSTEM_EVIDENCE:FREEE_TAX_CATEGORY_UNRECOGNISED": "知らない税区分",
    "SYSTEM_EVIDENCE:FREEE_TAX_RATE_INCONSISTENT": "税区分と税率が合わない",
    "SYSTEM_EVIDENCE:FREEE_TAX_AMOUNT_ON_UNTAXED_CATEGORY": "課税でない行に税額がある",
    "SYSTEM_EVIDENCE:FREEE_ZERO_AMOUNT_LINE_UNOBSERVED": "0円の行",
    "SYSTEM_EVIDENCE:FREEE_ROW_DESCRIPTION_INCONSISTENT": "同じ行の借方・貸方の備考が違う",
    "SYSTEM_EVIDENCE:FREEE_CLOSING_MARKER_UNVERIFIED": "決算整理の仕訳",
    "SYSTEM_EVIDENCE:UNKNOWN_SOURCE_COLUMN": "知らない列に値がある",
    "SYSTEM_EVIDENCE:FREEE_DESCRIPTION_SOURCE_UNKNOWN": "備考の列が分からない",
    "SYSTEM_EVIDENCE:FREEE_VARIANT_UNKNOWN": "freee のどの出力形式か分からない",
    "HUMAN:FREEE_TAX_ACCOUNTING_METHOD_UNKNOWN": "経理方式の列がない（新CSVで出力してください）",
    "HUMAN:NEGATIVE_AMOUNT": "マイナスの金額",
    "HUMAN:DEPARTMENT_MAPPING": "部門がある（まだ対応していません）",
    "HUMAN:ACCOUNT_DISPLAY_NAME_DIFFERS": "勘定科目の表示名と科目名が違う",
    "HUMAN:COUNTERPARTY_POLICY": "取引先がある（変換先に移す方法が未決定）",
    "HUMAN:NON_RETAINED_INFORMATION": "変換先に列のない情報（品目・メモタグ など）がある",
    "HUMAN:TRANSITIONAL_CREDIT_PERIOD": "経過措置の割合が日付に合わない",
    CARRY_BLOCKER: "取引先名・明細の文言（取引内容）がある（変換先に列がありません。「freee の取引先名・明細の文言を摘要に入れる」を"
                   "選ぶと、摘要に入れて変換します）",
    CARRY_UNSUPPORTED: "取引先名・明細の文言を摘要に入れられない形（備考と明細の文言が両方ある、1行に取引先が2つ以上 など）",
    REFERENCE_BLOCKER: "管理番号がある（変換先に列がありません。「freee の管理番号を外して変換する」を選ぶと、"
                       "外して変換し、外した番号を記録に残します）",
}


class FreeeSourceError(ValueError):
    """利用者に見せてよい日本語の理由を持つ."""


def merge_tax_line(entry: JournalEntry) -> JournalEntry | None:
    """税抜経理の消費税の行を本体の行に戻す。1つの本体に1つの消費税の行（観測どおり）のときだけ."""
    classification = classify_tax_lines(entry)
    if classification.status is not TaxLineStatus.IDENTIFIED or len(classification.base_lines) != 1:
        return None
    base_index, tax_index = classification.base_lines[0], classification.tax_line
    base, tax_line = entry.lines[base_index], entry.lines[tax_index]
    inclusion = base.tax_info.metadata.get("freee_tax_inclusion_raw") if base.tax_info is not None else None
    if inclusion not in MERGEABLE_BASE_INCLUSIONS:
        return None
    # 外税の本体（請求書・外税で入力した取引）も、税抜経理の出力では本体＝税抜・消費税の行＝税額で内税の本体と同じ形。
    # 戻した行は税込金額なので 内税 として持つ（freee 自身の JDL・弥生形式も E5C-06 を 11,000＋税額 1,000 で出した）。
    merged = replace(
        base,
        amount=base.amount + tax_line.amount,
        tax_info=replace(
            base.tax_info, tax_amount=tax_line.amount,
            metadata={**base.tax_info.metadata, "freee_tax_inclusion_raw": "内税",
                      "freee_tax_inclusion_before_merge": inclusion},
        ),
        metadata={**base.metadata, "freee_tax_line_merged": True},
    )
    lines = [merged if i == base_index else line for i, line in enumerate(entry.lines) if i != tax_index]
    tax_row = tax_line.metadata.get(LINE_ROW_KEY)
    rows = tuple(row for row in entry.metadata.get(ROW_ORDER_KEY, ()) if row != tax_row)
    return replace(entry, lines=lines, metadata={**entry.metadata, ROW_ORDER_KEY: rows})


# 税区分ごとに戻した仕訳の印。JDL への書き出しは、税率の混ざった複合仕訳を実機で確かめるまで止める（journal_import）
PER_CATEGORY_MERGED_KEY = "freee_tax_rows_merged_per_category"


def merge_tax_rows_per_category(entry: JournalEntry) -> JournalEntry | None:
    """税区分ごとに消費税の行がある仕訳（8% と 10% が混ざった仕訳など）を、組ごとに本体に戻す。
    組の決め方は freee_tax_lines.pair_tax_rows_per_category（本体1行＋消費税の行1行の組だけ。按分はしない）."""
    pairs = pair_tax_rows_per_category(entry)
    if pairs is None:
        return None
    lines = list(entry.lines)
    for base_index, tax_index in pairs:
        base, tax_line = entry.lines[base_index], entry.lines[tax_index]
        inclusion = base.tax_info.metadata.get("freee_tax_inclusion_raw")
        if inclusion not in MERGEABLE_BASE_INCLUSIONS:
            return None
        lines[base_index] = replace(
            base,
            amount=base.amount + tax_line.amount,
            tax_info=replace(
                base.tax_info, tax_amount=tax_line.amount,
                metadata={**base.tax_info.metadata, "freee_tax_inclusion_raw": "内税",
                          "freee_tax_inclusion_before_merge": inclusion},
            ),
            metadata={**base.metadata, "freee_tax_line_merged": True},
        )
    removed = {tax_index for _, tax_index in pairs}
    tax_rows = {entry.lines[i].metadata.get(LINE_ROW_KEY) for i in removed}
    rows = tuple(row for row in entry.metadata.get(ROW_ORDER_KEY, ()) if row not in tax_rows)
    kept = [line for i, line in enumerate(lines) if i not in removed]
    return replace(entry, lines=kept, metadata={**entry.metadata, ROW_ORDER_KEY: rows, PER_CATEGORY_MERGED_KEY: True})


# 税区分ごとに消費税の行を本体に戻せた仕訳だけ、ここでは止めない理由（形・消費税の行の特定は上の組の条件で確かめた）
HANDLED_BY_PER_CATEGORY_MERGE = HANDLED_BY_MERGE | {
    BLOCKER_UNIDENTIFIED,
    "SYSTEM_EVIDENCE:FREEE_JOURNAL_SHAPE_UNOBSERVED",
}


def _base_layout_observed(entry: JournalEntry) -> bool:
    """消費税の行を戻したあとの行の並びが、観測した並び（ふつうの仕訳、または消費税の行を除いた並び）."""
    rows = journal_physical_rows(entry)
    if rows is None:
        return False
    layout = tuple((row.debit is not None, row.credit is not None) for row in rows)
    without_tax_rows = {tuple(layout_[:-1]) for layout_ in OBSERVED_TAX_LINE_LAYOUTS}
    return layout in OBSERVED_ROW_LAYOUTS or layout in without_tax_rows


def inclusive_lines_ready(entry: JournalEntry) -> bool:
    """税込経理の仕訳: 消費税の行がなく、課税の行（税金額あり）がすべて内税なら、そのまま使える形."""
    if entry.metadata.get(TAX_ACCOUNTING_METHOD_KEY) != TAX_INCLUSIVE:
        return False
    if classify_tax_lines(entry).status is not TaxLineStatus.NOT_APPLICABLE:
        return False
    taxed = [line for line in entry.lines if line.tax_info is not None and line.tax_info.tax_amount not in (None, 0)]
    return all(line.tax_info.metadata.get("freee_tax_inclusion_raw") == "内税" for line in taxed)


def _reference_value(entry: JournalEntry) -> str | None:
    """「変換先に列のない情報」が管理番号だけなら、その値。ほかの列（品目・メモ など）もあれば None."""
    # 摘要に入れられる取引内容は別に扱う（carry_descriptions）。入れないときはそちらの理由で止まる
    values = [v for v in source_fields(entry) if information_class(v.field) == NO_JDL_COLUMN and v.field not in CARRY_COLUMNS]
    if not values or any(v.field != REFERENCE_COLUMN for v in values):
        return None
    return values[0].value


def _carry_values(entry: JournalEntry) -> list:
    return [v for v in source_fields(entry) if v.field in CARRY_COLUMNS]


def _only_carry_and_reference(entry: JournalEntry) -> bool:
    """変換先に列のない情報が、摘要に入れられるもの（と管理番号）だけ."""
    others = [v for v in source_fields(entry)
              if information_class(v.field) in (NO_JDL_COLUMN, NEEDS_HUMAN_TRANSFORMATION)
              and v.field not in CARRY_COLUMNS and v.field != REFERENCE_COLUMN]
    return not others


def carry_descriptions(entry: JournalEntry) -> JournalEntry | None:
    """取引内容・取引先名を行ごとの摘要に入れた仕訳。入れられない形なら None（止める）.

    - 取引内容: その行の備考が空のときだけ摘要にする。備考もあれば None（どちらかを捨てることはしない）
    - 取引先名: その行の取引先が1つなら「取引先:名前」を摘要の後ろに「 / 」でつなぐ。2つ以上なら None
    摘要の長さ・文字は書き出し側（JDL の 64 バイト・置き換わる文字）で確かめ、超えれば止まる。
    """
    rows = tuple(entry.metadata.get(ROW_ORDER_KEY, ()) or ())
    statements: dict[int, set[str]] = {}
    for value in _carry_values(entry):
        if value.field == STATEMENT_COLUMN and value.row_number in rows:
            statements.setdefault(value.row_number, set()).add(value.value)
    descriptions: dict[int, str] = {}
    for row in rows:
        row_lines = [line for line in entry.lines if line.metadata.get(LINE_ROW_KEY) == row]
        current = {line.metadata.get(LINE_ROW_DESCRIPTION_KEY) for line in row_lines}
        if len(current) != 1 or not isinstance(next(iter(current)), str):
            return None
        text = next(iter(current))
        statement = statements.get(row, set())
        if len(statement) > 1 or (statement and text):
            return None
        if statement:
            text = next(iter(statement))
        partners = {line.metadata.get(LINE_COUNTERPARTY_KEY) for line in row_lines} - {None, ""}
        if len(partners) > 1:
            return None
        if partners:
            suffix = CARRY_PREFIX + next(iter(partners))
            text = f"{text}{CARRY_SEPARATOR}{suffix}" if text else suffix
        descriptions[row] = text
    def carried_line(line):
        # 取引先は摘要に入れたので、取引先の欄としては渡さない（元の値は freee_counterparty_carried に残す）
        metadata = {key: value for key, value in line.metadata.items() if key != LINE_COUNTERPARTY_KEY}
        if line.metadata.get(LINE_COUNTERPARTY_KEY):
            metadata["freee_counterparty_carried"] = line.metadata[LINE_COUNTERPARTY_KEY]
        metadata[LINE_ROW_DESCRIPTION_KEY] = descriptions[line.metadata[LINE_ROW_KEY]]
        metadata["freee_description_carried"] = True
        return replace(line, metadata=metadata)

    lines = [carried_line(line) if line.metadata.get(LINE_ROW_KEY) in descriptions else line for line in entry.lines]
    unique = set(descriptions.values())
    return replace(entry, lines=lines, description=next(iter(unique)) if len(unique) == 1 else entry.description)


def _unobserved_only_reference(entry: JournalEntry) -> bool:
    return set(entry.metadata.get("freee_unobserved_values") or ()) == {REFERENCE_COLUMN}


def _reason(code: str) -> str:
    return REASON_TEXTS.get(code, code)


def load_freee_entries(
    path: Path, *, drop_reference_numbers: bool = False, dropped: list[tuple[str, str]] | None = None,
    carry_to_description: bool = False, carried: list[str] | None = None,
) -> list[JournalEntry]:
    """drop_reference_numbers: 利用者が「管理番号を外して変換する」を選んだ（Reo の判断 2026-12-06）。
    外した仕訳は dropped に (仕訳ID, 管理番号) で足す。管理番号のほかに止まる理由があれば外さない.
    carry_to_description: 利用者が「取引先名・明細の文言を摘要に入れる」を選んだ（Reo の判断 2026-12-08）。
    入れた仕訳の ID は carried に足す."""
    parsed = FreeeJournalCsvParser().parse_path(path)
    header = parsed.header
    if header is None or not parsed.file_readable or parsed.rejected_journals:
        raise FreeeSourceError(
            "freee のファイルを最後まで読めませんでした。一部だけの変換はしません。"
            "freee の「仕訳帳」から「新しいCSV形式」で、期間を指定して出力し直してください。"
        )
    if header.variant is not FreeeJournalVariant.NEW_CSV:
        raise FreeeSourceError(
            "freee の旧CSV形式には対応していません（税込経理か税抜経理かが分からないため）。"
            "「新しいCSV形式」で出力し直してください。"
        )
    methods = {e.metadata.get(TAX_ACCOUNTING_METHOD_KEY) for e in parsed.entries}
    if len(methods) > 1:
        raise FreeeSourceError(
            "freee のファイルに税込経理と税抜経理の仕訳が混ざっています。一部だけの変換はしません。"
            "freee の経理方式を確かめて、出力し直してください。"
        )
    diagnosis = fd.diagnose_parse_result(parsed)
    entries: list[JournalEntry] = []
    stopped: Counter[str] = Counter()
    stopped_journals = 0
    for entry in parsed.entries:
        blockers = set(diagnosis.journal_blockers.get(entry.id, ())) - HANDLED_HERE
        method = entry.metadata.get(TAX_ACCOUNTING_METHOD_KEY)
        if method not in (TAX_EXCLUSIVE, TAX_INCLUSIVE):
            blockers.add("FREEE_SOURCE:METHOD_UNKNOWN")
        elif method == TAX_EXCLUSIVE:
            merged = merge_tax_line(entry)
            if merged is not None:
                blockers -= HANDLED_BY_MERGE
                entry = merged
            else:
                merged = merge_tax_rows_per_category(entry)
                if merged is not None and _base_layout_observed(merged):
                    blockers -= HANDLED_BY_PER_CATEGORY_MERGE
                    entry = merged
        elif inclusive_lines_ready(entry):
            # 税金額の空欄（TAX_AMOUNT_ABSENT）は止めたまま。内税だけなので 内税/外税 の対応は決まる
            blockers.discard("SYSTEM_EVIDENCE:FREEE_TAX_INCLUSION_MAPPING_UNVERIFIED")
        if _carry_values(entry) and _only_carry_and_reference(entry):
            blockers.discard("HUMAN:COUNTERPARTY_POLICY")
            if not ({v.field for v in source_fields(entry)
                     if information_class(v.field) == NO_JDL_COLUMN} - CARRY_COLUMNS):
                blockers.discard("HUMAN:NON_RETAINED_INFORMATION")  # 管理番号もあれば下の管理番号の扱いが外す
            if not carry_to_description:
                blockers.add(CARRY_BLOCKER)
            else:
                carried_entry = carry_descriptions(entry)
                if carried_entry is None:
                    blockers.add(CARRY_UNSUPPORTED)
                else:
                    entry = carried_entry
                    if carried is not None:
                        carried.append(entry.id)
        reference = _reference_value(entry)
        if reference is not None and "HUMAN:NON_RETAINED_INFORMATION" in blockers:
            # 管理番号だけが変換先に列のない情報（値は今回の実出力で観測。tests/evidence/freee_taxincl_source_t1）
            blockers.discard("HUMAN:NON_RETAINED_INFORMATION")
            if _unobserved_only_reference(entry):
                blockers.discard("SYSTEM_EVIDENCE:FREEE_VALUE_UNOBSERVED")
            if not drop_reference_numbers:
                blockers.add(REFERENCE_BLOCKER)
            elif not blockers and dropped is not None:
                dropped.append((entry.id, reference))
        if blockers:
            stopped_journals += 1
            stopped.update(blockers)
            continue
        entries.append(entry)
    if stopped_journals:
        stopped.pop("FREEE_SOURCE:METHOD_UNKNOWN", None)
        lines = [f"freee の仕訳 {stopped_journals} 件を変換できません（全 {len(parsed.entries)} 件。一部だけの変換はしません）:"]
        if any(e.metadata.get(TAX_ACCOUNTING_METHOD_KEY) not in (TAX_EXCLUSIVE, TAX_INCLUSIVE) for e in parsed.entries):
            lines.append("  - 経理方式（税込経理・税抜経理）が分からない仕訳がある")
        for code, count in sorted(stopped.items()):
            lines.append(f"  - {_reason(code)}（{count} 件）")
        raise FreeeSourceError("\n".join(lines))
    return entries
