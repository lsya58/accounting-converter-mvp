"""freee の仕訳CSV（新CSV・税抜経理）を、ほかの会計ソフト向けの変換に使う入力元として読む.

方針（Reo の判断 2026-12-05）: 税抜経理で freee が各仕訳に付ける「仮払・仮受消費税の行」は、
その税の本体の行に戻す（金額 = 本体＋消費税の行、税額 = 消費税の行の金額、内税）。
JDL・弥生などの「税込金額＋消費税額」の形と同じになり、取込先が自分で税抜に分ける。

読むのは、診断（application.freee_diagnosis）が次の理由「だけ」で止めている仕訳に限る:
- 科目・税区分の対応（変換の確認シートと canonical_tax の表で扱う）
- 形式の実機往復が未確認・変換方向が未公開（この経路は検証用）
- 経理方式の対応（利用者が変換先の会社の設定を確かめて選ぶ）
- 消費税の行の表し方（上の判断）、本体の税額が空欄・内税外税の対応（本体に戻すことで決まる。内税だけ）
それ以外（合算された消費税の行、税区分ごとの消費税の行、外税、未観測の値・形、取引先・品目など
変換先に列のない情報、マイナス・0円、決算整理…）が1件でもあれば、何も変換しない。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import Path

from accounting_converter.adapters.input.freee.journal_csv import (
    TAX_ACCOUNTING_METHOD_KEY,
    FreeeJournalCsvParser,
    FreeeJournalVariant,
)
from accounting_converter.application import freee_diagnosis as fd
from accounting_converter.application.freee_tax_lines import (
    BLOCKER_JDL_UNVERIFIED,
    TAX_EXCLUSIVE,
    TaxLineStatus,
    classify_tax_lines,
)
from accounting_converter.domain.journal import JournalEntry
from accounting_converter.domain.journal_rows import LINE_ROW_KEY, ROW_ORDER_KEY

# 変換の確認シート・変換先の書き出し・この読み込みで扱うので、ここでは止めない理由
HANDLED_HERE = frozenset({
    "HUMAN:ACCOUNT_MAPPING",
    "HUMAN:TAX_MAPPING",
    "SYSTEM_EVIDENCE:FREEE_SOURCE_FORMAT_UNVERIFIED",
    "SYSTEM_IMPLEMENTATION:DIRECTION_NOT_PRODUCTION",
    "SYSTEM_EVIDENCE:FREEE_TAX_ACCOUNTING_METHOD_UNMAPPED",
})
# 消費税の行を本体に戻せた仕訳だけ、ここでは止めない理由
HANDLED_BY_MERGE = frozenset({
    BLOCKER_JDL_UNVERIFIED,
    "SYSTEM_EVIDENCE:FREEE_TAX_AMOUNT_ABSENT",
    "SYSTEM_EVIDENCE:FREEE_TAX_INCLUSION_MAPPING_UNVERIFIED",
})

REASON_TEXTS = {
    "SYSTEM_EVIDENCE:FREEE_TAX_LINE_AGGREGATED": "複数の行の消費税が1行にまとめられている（按分しないため止めます）",
    "SYSTEM_EVIDENCE:FREEE_TAX_LINE_UNIDENTIFIED": "消費税の行を特定できない（税区分ごとに複数ある、控除行がある など）",
    "SYSTEM_EVIDENCE:FREEE_TAX_LINE_UNDETERMINABLE": "税込経理か税抜経理か分からない（旧CSV）",
    "SYSTEM_EVIDENCE:FREEE_TAX_AMOUNT_ABSENT": "課税の行に税額がない（税込経理の freee は税額を出さないため、税抜経理で出力してください）",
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
    if base.tax_info is None or base.tax_info.metadata.get("freee_tax_inclusion_raw") != "内税":
        return None
    merged = replace(
        base,
        amount=base.amount + tax_line.amount,
        tax_info=replace(base.tax_info, tax_amount=tax_line.amount),
        metadata={**base.metadata, "freee_tax_line_merged": True},
    )
    lines = [merged if i == base_index else line for i, line in enumerate(entry.lines) if i != tax_index]
    tax_row = tax_line.metadata.get(LINE_ROW_KEY)
    rows = tuple(row for row in entry.metadata.get(ROW_ORDER_KEY, ()) if row != tax_row)
    return replace(entry, lines=lines, metadata={**entry.metadata, ROW_ORDER_KEY: rows})


def _reason(code: str) -> str:
    return REASON_TEXTS.get(code, code)


def load_freee_entries(path: Path) -> list[JournalEntry]:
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
    diagnosis = fd.diagnose_parse_result(parsed)
    entries: list[JournalEntry] = []
    stopped: Counter[str] = Counter()
    stopped_journals = 0
    for entry in parsed.entries:
        blockers = set(diagnosis.journal_blockers.get(entry.id, ())) - HANDLED_HERE
        method = entry.metadata.get(TAX_ACCOUNTING_METHOD_KEY)
        if method != TAX_EXCLUSIVE:
            blockers.add("FREEE_SOURCE:NOT_TAX_EXCLUSIVE")
        merged = merge_tax_line(entry)
        if merged is not None:
            blockers -= HANDLED_BY_MERGE
            entry = merged
        if blockers:
            stopped_journals += 1
            stopped.update(blockers)
            continue
        entries.append(entry)
    if stopped_journals:
        stopped.pop("FREEE_SOURCE:NOT_TAX_EXCLUSIVE", None)
        lines = [f"freee の仕訳 {stopped_journals} 件を変換できません（全 {len(parsed.entries)} 件。一部だけの変換はしません）:"]
        if any(e.metadata.get(TAX_ACCOUNTING_METHOD_KEY) != TAX_EXCLUSIVE for e in parsed.entries):
            lines.append("  - 税抜経理で出力されていない仕訳がある（freee の経理方式を税抜経理にして出力してください）")
        for code, count in sorted(stopped.items()):
            lines.append(f"  - {_reason(code)}（{count} 件）")
        raise FreeeSourceError("\n".join(lines))
    return entries
