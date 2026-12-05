"""初めての人が「1社目を変換し終える」まで試せる、架空のサンプルデータ.

すべて架空（実在の会社・取引ではない）。自社で記帳している顧問先の JDL の仕訳を、事務所の freee に
取り込む想定で、顧問先が独自に作った科目（社長車両費）を1つ含む。

サンプルに限り、科目対応シートの「確定する科目」をこのモジュールが記入する（実データでは必ず人が記入する）。
ファイルは呼び出し側が渡す空のフォルダ（一時フォルダ）にだけ作る。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path

from accounting_converter.application import journal_conversion as jc
from accounting_converter.profiles.jdl_official import jdl_ibex_cashbook_official_journal_import_spec

SAMPLE_CLIENT = "架空商事（サンプル）"
TARGET_ACCOUNTS = ("現金", "普通預金", "消耗品費", "会議費", "車両費", "売上高")
# サンプルの「確定する科目」（実データでは人が記入する）。社長車両費は車両費にまとめ、元の名前を摘要に残す
SAMPLE_DECISIONS = {
    "1111 現金": ("現金", ""),
    "7311 消耗品費": ("消耗品費", ""),
    "7312 会議費": ("会議費", ""),
    "6111 売上高": ("売上高", ""),
    "7399 社長車両費": ("車両費", "はい"),
}
CASH = ("1111", "現金", "", "", "")


def _row(flag, voucher, day, debit, credit, description):
    row = [""] * 30
    row[0], row[1], row[2] = flag, voucher, day
    for base, side in ((3, debit), (13, credit)):
        if side is None:
            continue
        code, name, scope, cat, method, amount, tax = side
        row[base:base + 10] = [code, name, name, "", "", scope, cat, method, str(amount), str(tax)]
    row[23] = description
    return row


def _purchase(code, name, amount, tax, rate="10%"):
    return (code, name, "仕　入", rate, "内税", amount, tax)


def _cash(amount):
    return (*CASH, amount, 0)


def sample_source_bytes() -> bytes:
    """JDL IBEX 出納帳の仕訳CSV（30列、Shift_JIS、CRLF）。5仕訳、すべて架空."""
    rows = [
        _row("1111", "1", "20261102", _cash(55000), ("6111", "売上高", "売　上", "10%", "外税", 55000, 5000), "架空 店頭売上"),
        _row("1111", "2", "20261105", _purchase("7311", "消耗品費", 3300, 300), _cash(3300), "架空 事務用品"),
        _row("1111", "3", "20261110", _purchase("7312", "会議費", 2160, 160, "軽減8%"), _cash(2160), "架空 打合せ 飲み物"),
        _row("1111", "4", "20261115", _purchase("7399", "社長車両費", 8800, 800), _cash(8800), "架空 ガソリン"),
        _row("1111", "5", "20261120", _purchase("7399", "社長車両費", 1100, 100), _cash(1100), "架空 駐車場"),
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(jdl_ibex_cashbook_official_journal_import_spec().column_names)
    writer.writerows(rows)
    return buffer.getvalue().encode("cp932")


@dataclass(frozen=True)
class SamplePaths:
    folder: Path
    source: Path
    accounts: Path
    sheet: Path      # 記入済み（サンプルだけ）
    request: jc.ConversionRequest


def write_sample(folder: Path) -> SamplePaths:
    """空のフォルダにサンプル一式を作る（既にファイルがあるフォルダには作らない）."""
    if any(folder.iterdir()):
        raise FileExistsError(f"サンプルは空のフォルダにだけ作ります: {folder}")
    source = folder / "サンプル_架空商事_JDL仕訳.csv"
    accounts = folder / "サンプル_事務所のfreee科目一覧.txt"
    sheet = folder / "サンプル_科目対応シート（記入済み）.csv"
    source.write_bytes(sample_source_bytes())
    accounts.write_text("\n".join(TARGET_ACCOUNTS) + "\n", encoding="utf-8")
    request = jc.ConversionRequest(
        source="jdl", target="freee", source_path=source, target_accounts=TARGET_ACCOUNTS, jdl_tax_method="一括比例配分")
    rows = list(csv.reader(io.StringIO(jc.build_sheet(request).lstrip("﻿"))))
    for row in rows[1:]:
        target, keep = SAMPLE_DECISIONS[row[0]]
        row[9] = target
        row[12] = keep
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\r\n").writerows(rows)
    sheet.write_text("﻿" + buffer.getvalue(), encoding="utf-8")
    return SamplePaths(folder, source, accounts, sheet, request)


def run_sample(folder: Path) -> tuple[SamplePaths, jc.ConversionResult, Path]:
    """サンプルを作り、記入済みのシートで最後まで変換して、freee 取込用CSVをフォルダに保存する."""
    paths = write_sample(folder)
    result = jc.convert(paths.request, jc.read_text(paths.sheet))
    output = folder / "サンプル_freee取込用.csv"
    jc.write_output(output, result)
    return paths, result, output



