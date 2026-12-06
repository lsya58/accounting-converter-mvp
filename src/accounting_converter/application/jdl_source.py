"""JDL IBEX 出納帳（30列）の仕訳を、変換先（freee・MF）向けの共通の形に整える.

- 科目・補助科目: 「コード 名称」（正式名称があれば正式名称）。確認シートで人が読める形にする
- 税区分: 「課区｜税区｜税入力方法」（domain.canonical_tax の JDL 表と同じ綴り）。3つとも空欄は「｜｜」
- 行の並び・行ごとの摘要: domain.journal_rows の共通キー
- 取引科目（消費税仕訳用の列）に値がある行は、意味を確認していないので読み込みを止める

個別対応方式の会社は、用途区分が課区そのもの（31 仕　入＝課税売上対応、32 仕非売、33 仕共通。
JDL 0007 の実機、tests/evidence/coverage_jdl_pc3_more §5）なので受け付ける。一括比例配分・全額控除と申告された
ファイルに 仕非売・仕共通 があれば、申告と矛盾するので全体を止める。
元ファイルは読むだけで変更しない。
"""
from __future__ import annotations

import re

from dataclasses import replace
from pathlib import Path

from accounting_converter.adapters.input.jdl.observed_parser import JdlMigrationParseError, JdlMigrationParser
from accounting_converter.domain.journal import JournalEntry, JournalLine, TaxInfo
from accounting_converter.domain.journal_rows import LINE_ROW_DESCRIPTION_KEY, LINE_ROW_KEY, ROW_ORDER_KEY

ACCEPTED_TAX_METHODS = ("一括比例配分", "全額控除", "個別対応方式")
INDIVIDUAL = "個別対応方式"
_INDIVIDUAL_ONLY_SCOPES = ("仕非売", "仕共通")

# 1-based positions in the 30-column row (profiles.jdl_official).
_TRANSACTION_ACCOUNT_POSITIONS = (25, 26)


class JdlSourceError(ValueError):
    pass


def jdl_tax_name(scope: str, category: str, input_method: str) -> str:
    return f"{scope}｜{category}｜{input_method}"


def _display(code: str, name: str) -> str:
    return f"{code} {name}".strip()


def _normalize_line(line: JournalLine, row_number: int, description: str) -> JournalLine:
    meta = line.metadata
    account = _display(meta.get("jdl_source_account_code", ""),
                       meta.get("jdl_source_account_formal_name") or meta.get("jdl_source_account_name", ""))
    sub_name = meta.get("jdl_source_subaccount_name", "")
    sub = _display(meta.get("jdl_source_subaccount_code", ""), sub_name) if sub_name else None
    tax = line.tax_info
    if tax is None:
        tax = TaxInfo(category=jdl_tax_name("", "", ""), tax_amount=None)
    else:
        tm = tax.metadata
        tax = replace(
            tax,
            category=jdl_tax_name(tm.get("jdl_tax_scope", ""), tm.get("jdl_tax_category", ""),
                                  tm.get("jdl_tax_input_method", "")),
        )
    return replace(
        line,
        account=account,
        sub_account=sub,
        tax_info=tax,
        metadata={**meta, LINE_ROW_KEY: row_number, LINE_ROW_DESCRIPTION_KEY: description},
    )


def normalize_entry(entry: JournalEntry) -> JournalEntry:
    rows = entry.metadata.get("physical_rows") or ()
    lines: list[JournalLine | None] = [None] * len(entry.lines)
    for physical in rows:
        columns = physical.get("source_columns") or ()
        for position in _TRANSACTION_ACCOUNT_POSITIONS:
            value = columns[position - 1] if len(columns) >= position else ""
            if value not in ("", "0"):
                raise JdlSourceError(
                    f"{physical.get('source_row_number')}行目: 取引科目の列に値があります（{value}）。"
                    "消費税仕訳の取引科目にはまだ対応していません。"
                )
        number = int(physical["physical_row_index"]) + 1
        description = physical.get("description") or ""
        for key in ("debit_line_index", "credit_line_index"):
            index = physical.get(key)
            if index is not None:
                lines[index] = _normalize_line(entry.lines[index], number, description)
    if any(line is None for line in lines):
        raise JdlSourceError(f"{entry.id}: 行の並びを読み取れませんでした")
    return replace(
        entry,
        lines=list(lines),
        metadata={**entry.metadata, ROW_ORDER_KEY: tuple(range(1, len(rows) + 1))},
    )


def load_jdl_entries(path: Path, *, tax_method: str) -> list[JournalEntry]:
    if tax_method not in ACCEPTED_TAX_METHODS:
        raise JdlSourceError(
            f"JDL の会社の仕入税額控除の方式「{tax_method}」には対応していません"
            f"（対応: {'、'.join(ACCEPTED_TAX_METHODS)}）。"
        )
    try:
        parsed = _parse(path)
    except JdlMigrationParseError as error:
        raise JdlSourceError(
            f"JDL ファイルを最後まで読めませんでした（{error}）。一部だけの変換はしません。"
            "JDL の仕訳データを30列のCSV（Shift_JIS）で出力し直してください。"
            "決算整理（13月）の仕訳を含むファイルにはまだ対応していません。"
        ) from error
    _refuse_company_settings(parsed.entries, tax_method)
    return [normalize_entry(entry) for entry in parsed.entries]


def _parse(path: Path):
    """JDL IBEX 出納帳 35.5 の実際の書き出しは、見出しの前に「// 会社コード 会社名…」「// 出力期間…」の
    1列のコメント行と空行が付く（tests/evidence/coverage_jdl_pc3*、2026-12-06）。見出しより前のそうした行だけを
    外してから、既存の読み取り（見出し・30列・フラグの検査はそのまま）に渡す."""
    parser = JdlMigrationParser()
    raw = path.read_bytes()
    try:
        text = raw.decode("cp932", errors="strict")
    except UnicodeDecodeError:
        return parser.parse_path(path)  # 既存の読み取りに理由を言わせる
    lines = text.split("\r\n")
    header = ",".join(parser.spec.column_names)
    if header not in lines:
        return parser.parse_path(path)
    head = lines[: lines.index(header)]
    if head and all(line == "" or (line.startswith("//") and "," not in line) for line in head):
        if b"\n" in raw.replace(b"\r\n", b""):
            return parser.parse_path(path)  # CRLF 以外の改行: 既存の読み取りで止める
        return parser.parse_text("\r\n".join(lines[len(head):]), file_name=path.name)
    return parser.parse_path(path)


_SIMPLIFIED_SALES = re.compile(r"売[一二三四五六]種")


def _refuse_company_settings(entries, tax_method: str) -> None:
    """ファイルから分かる会社設定が、この変換の前提（原則課税・税抜経理）と違えば全体を止める.

    JDL の実機（tests/evidence/coverage_jdl_pc3_settings、2026-12-06）: 簡易課税の会社は売上の課区が「売一種」〜「売六種」、
    税込経理の会社は課税の行の税入力方法が空欄・消費税 0 で書き出される。申告された控除方式と矛盾するため、
    仕入の行だけ通すこともしない。
    """
    for entry in entries:
        for line in entry.lines:
            meta = line.tax_info.metadata if line.tax_info is not None else {}
            scope = meta.get("jdl_tax_scope", "") or ""
            if scope in _INDIVIDUAL_ONLY_SCOPES and tax_method != INDIVIDUAL:
                raise JdlSourceError(
                    f"このファイルには個別対応方式の課区「{scope}」があります。選んだ控除方式「{tax_method}」と合いません。"
                    "JDL の会社の設定を確かめて、個別対応方式を選んでください。一部だけの変換はしません。"
                )
            if _SIMPLIFIED_SALES.fullmatch(scope):
                raise JdlSourceError(
                    f"このファイルは簡易課税の会社の書き出しです（売上の課区「{scope}」）。"
                    "簡易課税の会社からの変換にはまだ対応していません。一部だけの変換もしません。"
                )
            if scope in ("仕　入", "売　上") and not (meta.get("jdl_tax_input_method") or ""):
                raise JdlSourceError(
                    "このファイルは税込経理の会社の書き出しです（課税の行の税入力方法が空欄で、消費税額がありません）。"
                    "税込経理の会社からの変換にはまだ対応していません（税額を計算で作らないため）。一部だけの変換もしません。"
                )
