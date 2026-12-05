"""会計ソフト間の仕訳変換（freee・MF 向け）を、コマンドと画面の両方から使うための入口.

- 元ファイルは読むだけ。変換は「全件 READY のときだけ」取込用CSVの文字列を返す（一部だけの取込を防ぐ）
- 科目対応は人が確定したシートだけを使う（候補は提案）
- MF の端数処理・JDL の控除方式は、利用者が確かめた値を受け取る（推測しない）
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.adapters.output.moneyforward import journal_import as mfi
from accounting_converter.adapters.output.yayoi import import_format as yif
from accounting_converter.application import freee_target as ft
from accounting_converter.application.freee_source import load_freee_entries
from accounting_converter.application.source_account_note import with_source_account_notes
from accounting_converter.application.jdl_source import ACCEPTED_TAX_METHODS, load_jdl_entries
from accounting_converter.application.yayoi_sources import REPORT, detect_format
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry

SOURCES: dict[str, tuple[str, str]] = {
    # key: (canonical vendor, 画面に出す名前)
    "yayoi": (ct.YAYOI, "弥生（仕訳日記帳 汎用形式）"),
    "jdl": (ct.JDL, "JDL（IBEX 出納帳 30列CSV）"),
    "freee": (ct.FREEE, "freee（仕訳帳 新しいCSV形式・税抜経理）"),
}
TARGETS: dict[str, str] = {"freee": "freee", "mf": "MF", "yayoi": "弥生", "jdl": "JDL"}
# 実機の取込で確かめた変換先。それ以外は検証用（probe）でしか出力しない。
VERIFIED_TARGETS = ("freee", "mf")
OUTPUT_ENCODING = {"freee": "utf-8", "mf": "utf-8", "yayoi": "cp932", "jdl": "cp932"}
YAYOI_ACCOUNTINGS = yif.ACCEPTED_ACCOUNTING
JDL_TAX_METHODS = ACCEPTED_TAX_METHODS
MF_ROUNDINGS = mfi.OBSERVED_ROUNDINGS
JDL_ROUNDINGS = jdi.OBSERVED_ROUNDINGS
IMPORT_SETTINGS = {
    "freee": "freee での取込: 振替伝票 → インポート → 他社会計ソフト仕訳のインポート。"
             "税額の扱いは「全ての金額が内税(税込) ※税額自動計算なし」を選びます。"
             "普通預金など口座で管理する科目は、マッピング画面の「補助科目」タブで口座を選びます。",
    "mf": "MF での取込: 仕訳帳 → インポート → 仕訳帳（CSV）。取込後、消費税の集計で税額を確かめてください。",
    "yayoi": "【検証用】弥生への取込は実機で未確認です。検証用の弥生データにだけ取り込んでください。"
             "弥生での取込: 仕訳日記帳 → ファイル → インポート（弥生インポート形式）。",
    "jdl": "【検証用】この書き出しの JDL への取込は実機で未確認です。検証用の JDL 会社にだけ取り込んでください。"
           "JDL での取込: データ管理・選択 → 仕訳データ CSV 受入。",
}


class JournalConversionError(ValueError):
    """利用者に見せてよい日本語の理由を持つ."""


@dataclass(frozen=True)
class ConversionRequest:
    source: str
    target: str
    source_path: Path
    target_accounts: tuple[str, ...]
    jdl_tax_method: str | None = None
    mf_rounding: str | None = None
    first_number: int = 1
    yayoi_accounting: str | None = None
    jdl_rounding: str | None = None
    probe: bool = False  # 実機未確認の変換先を、検証用として出力することを利用者が承知した


@dataclass(frozen=True)
class SheetSummary:
    accounts: int        # 元の科目（補助）の数
    carried_over: int    # 前回のシートから引き継いで確定済み
    to_confirm: int      # 今回確認が要る（新しく出てきた科目など）


@dataclass(frozen=True)
class ConversionResult:
    total: int
    ready: int
    report: str
    output_text: str | None  # None when any journal stopped
    new_accounts: tuple[str, ...] = ()  # 変換先の科目一覧にない科目（freee が取込時に作る）
    encoding: str = "utf-8"

    @property
    def complete(self) -> bool:
        return self.output_text is not None


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise JournalConversionError(f"文字コードを読めません（UTF-8 か Shift_JIS で保存してください）: {path.name}")


def read_account_list(path: Path) -> tuple[str, ...]:
    names = [line.strip() for line in read_text(path).splitlines()]
    names = [name for name in names if name and not name.startswith("#")]
    if not names:
        raise JournalConversionError(f"変換先の科目一覧が空です: {path.name}")
    return tuple(dict.fromkeys(names))


def _check(request: ConversionRequest) -> None:
    if request.source not in SOURCES:
        raise JournalConversionError(f"入力元「{request.source}」には対応していません")
    if request.target not in TARGETS:
        raise JournalConversionError(f"変換先「{request.target}」には対応していません")
    if request.source == request.target:
        raise JournalConversionError("入力元と変換先が同じです")
    if "jdl" in (request.source, request.target) and request.jdl_tax_method not in JDL_TAX_METHODS:
        raise JournalConversionError(
            "入力元か変換先が JDL のときは、JDL の会社の仕入税額控除の方式を選んでください"
            f"（対応: {'、'.join(JDL_TAX_METHODS)}。個別対応方式は未対応）"
        )


def load_entries(request: ConversionRequest) -> list[JournalEntry]:
    _check(request)
    if request.source == "freee":
        return load_freee_entries(request.source_path)
    if request.source == "jdl":
        return load_jdl_entries(request.source_path, tax_method=request.jdl_tax_method or "")
    source_format = detect_format(request.source_path)
    if source_format is not REPORT:
        raise JournalConversionError(
            f"{source_format.label} にはまだ対応していません。弥生の「仕訳日記帳」を汎用形式で出力したファイルを使ってください。"
        )
    parsed = source_format.diagnose(request.source_path)
    if not parsed.ok:
        codes = "、".join(dict.fromkeys(parsed.issue_codes))
        raise JournalConversionError(
            f"弥生ファイルを最後まで読めませんでした（{codes}）。一部だけの変換はしません。"
            "仕訳日記帳を汎用形式で、期間・決算仕訳を含めて出力し直してください。"
        )
    return list(parsed.entries)


def write_output(path: Path, result: ConversionResult) -> None:
    """取込用ファイルを、変換先が読む文字コードで書く（既存のファイルは上書きしない）."""
    if result.output_text is None:
        raise JournalConversionError("止まった仕訳があるため、取込用ファイルは作りません")
    if path.exists():
        raise FileExistsError(f"同じ名前のファイルがあるため上書きしません。別の名前を指定してください: {path}")
    path.write_bytes(result.output_text.encode(result.encoding))


def _allow_new(target: str) -> bool:
    # freee は取込時に知らない科目を作れる（人が「はい」と書いた行だけ）。MF は未確認なので一覧にある科目だけ。
    return target == "freee"


def build_sheet(request: ConversionRequest, previous_sheet: str | None = None) -> str:
    entries = load_entries(request)
    label = TARGETS[request.target]
    confirmed, keep = None, set()
    if previous_sheet is not None:
        confirmed = ft.load_account_sheet(
            previous_sheet, request.target_accounts, target=label, allow_new_accounts=_allow_new(request.target)
        )
        keep = ft.load_keep_names(previous_sheet, target=label)
    return ft.build_account_sheet(
        entries, request.target_accounts, confirmed=confirmed, target=label, keep_names=keep
    )


def summarize_sheet(sheet_text: str) -> SheetSummary:
    """確認シート（このモジュールで作ったもの）の、確定済み・未確定の数."""
    import csv
    import io

    rows = [row for row in csv.reader(io.StringIO(sheet_text.lstrip("\ufeff")))][1:]
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    done = sum(1 for row in rows if len(row) > 9 and row[9].strip())
    return SheetSummary(len(rows), done, len(rows) - done)


def new_account_lines(new_accounts: Sequence[str], target: str) -> str:
    if not new_accounts:
        return ""
    label = TARGETS[target]
    return (
        f"■ {label} の科目一覧にない科目（{len(new_accounts)}）: {'、'.join(new_accounts)}\n"
        f"  {label} は取込のときにこの科目を新しく作ります（確認シートで「はい」とした科目だけ）。"
        "既存の科目に寄せられる場合は、シートの「確定する科目」を書き換えてください。\n"
    )


def convert(request: ConversionRequest, sheet_text: str) -> ConversionResult:
    if request.target == "mf" and request.mf_rounding not in MF_ROUNDINGS:
        raise JournalConversionError(
            "変換先が MF のときは、MF の事業者設定の端数処理を確かめて選んでください"
            f"（確認済み: {'、'.join(MF_ROUNDINGS)}）"
        )
    if request.target == "yayoi" and request.yayoi_accounting not in YAYOI_ACCOUNTINGS:
        raise JournalConversionError(
            "変換先が弥生のときは、弥生の事業所設定の経理方式を確かめて選んでください"
            f"（対応: {'、'.join(YAYOI_ACCOUNTINGS)}）"
        )
    if request.target == "jdl" and request.jdl_rounding not in JDL_ROUNDINGS:
        raise JournalConversionError(
            "変換先が JDL のときは、JDL の会社の消費税の端数処理を確かめて選んでください"
            f"（確認済み: {'、'.join(JDL_ROUNDINGS)}）"
        )
    entries = load_entries(request)
    label = TARGETS[request.target]
    mapping = ft.load_account_sheet(
        sheet_text, request.target_accounts, target=label, allow_new_accounts=_allow_new(request.target)
    )
    # 独自科目を既存の科目にまとめた行は、元の科目名を摘要の先頭に残す（シートで「はい」とした科目だけ）
    entries = with_source_account_notes(entries, ft.load_keep_names(sheet_text, target=label))
    vendor = SOURCES[request.source][0]
    plans: Sequence
    if request.target == "freee":
        plans = fg.plan_entries(
            entries, vendor, mapping, amounts_include_tax=True, first_voucher_number=request.first_number
        )
        render = fg.render
    elif request.target == "jdl":
        plans = jdi.plan_entries(
            entries, vendor, mapping, tax_method=request.jdl_tax_method or "", rounding=request.jdl_rounding or "",
            probe=request.probe,
        )
        render = jdi.render
    elif request.target == "yayoi":
        plans = yif.plan_entries(
            entries, vendor, mapping, accounting=request.yayoi_accounting or "", probe=request.probe,
            first_voucher_number=request.first_number,
        )
        render = yif.render
    else:
        plans = mfi.plan_entries(
            entries, vendor, mapping, rounding=request.mf_rounding or "", first_transaction_number=request.first_number
        )
        render = mfi.render
    ready = sum(plan.ready for plan in plans)
    output = render(plans) if ready == len(plans) else None
    known = set(request.target_accounts)
    new_accounts = tuple(sorted({choice.account for choice in mapping.values() if choice.account not in known}))
    report = ft.render_report(plans, label)
    extra = new_account_lines(new_accounts, request.target)
    if extra:
        report = report.rstrip("\n") + "\n\n" + extra
    return ConversionResult(len(plans), ready, report, output, new_accounts, OUTPUT_ENCODING[request.target])


def write_new_file(path: Path, text: str, *, bom: bool = False) -> None:
    """既存のファイルは上書きしない."""
    if path.exists():
        raise FileExistsError(f"同じ名前のファイルがあるため上書きしません。別の名前を指定してください: {path}")
    path.write_text(("﻿" if bom else "") + text, encoding="utf-8", newline="")
