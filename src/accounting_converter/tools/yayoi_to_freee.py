"""弥生（仕訳日記帳 汎用形式）から freee の取込用CSV（汎用インポート）を作る。

使い方は2段階です（どちらも元ファイルは読むだけで、変更しません）。

1. 科目対応の確認シートを作る
     python -m accounting_converter.tools.yayoi_to_freee sheet 弥生.txt \
         --freee-accounts freee科目一覧.txt --out 科目対応シート.csv
   シートを Excel で開き、「確定する科目」を記入して保存します。
   候補は提案です。確定は必ず人が書きます。

2. 変換する
     python -m accounting_converter.tools.yayoi_to_freee convert 弥生.txt \
         --freee-accounts freee科目一覧.txt --sheet 科目対応シート.csv --out freee取込.csv
   1件でも止まった仕訳があれば、理由と次にやることを表示し、ファイルは作りません。
   作ったファイルは freee の「仕訳の一括インポート（汎用）」で
   「税額自動計算なし」「税込（内税）」を選んで取り込みます。

freee科目一覧.txt は、freee の勘定科目名を1行に1つ書いたテキストです。
終了コード: 0 = 完了、1 = 止まった仕訳がある、2 = 入力の問題。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.application import freee_target as ft
from accounting_converter.application.source_account_note import with_source_account_notes
from accounting_converter.application.yayoi_sources import REPORT, detect_format
from accounting_converter.domain import canonical_tax as ct

FREEE_IMPORT_SETTINGS = "freee での取込設定: 税額自動計算なし／税込（内税）"


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"文字コードを読めません（UTF-8 か Shift_JIS で保存してください）: {path}")


def read_freee_accounts(path: Path) -> list[str]:
    names = [line.strip() for line in _read_text(path).splitlines()]
    names = [name for name in names if name and not name.startswith("#")]
    if not names:
        raise ValueError(f"freee の科目一覧が空です: {path}")
    return list(dict.fromkeys(names))


def _load_source(path: Path):
    source_format = detect_format(path)
    if source_format is not REPORT:
        raise ValueError(
            f"{source_format.label} にはまだ対応していません。弥生の「仕訳日記帳」を汎用形式で出力したファイルを使ってください。"
        )
    parsed = source_format.diagnose(path)
    if not parsed.ok:
        codes = "、".join(dict.fromkeys(parsed.issue_codes))
        raise ValueError(
            f"弥生ファイルを最後まで読めませんでした（{codes}）。一部だけの変換はしません。"
            "仕訳日記帳を汎用形式で、期間・決算仕訳を含めて出力し直してください。"
        )
    return parsed.entries


def _refuse_existing(*paths: Path | None) -> None:
    for path in paths:
        if path is not None and path.exists():
            raise FileExistsError(f"同じ名前のファイルがあるため上書きしません。別の名前を指定してください: {path}")


def _sheet(args: argparse.Namespace) -> int:
    _refuse_existing(args.out)
    entries = _load_source(args.source)
    accounts = read_freee_accounts(args.freee_accounts)
    confirmed, keep = None, set()
    if args.previous:
        previous = _read_text(args.previous)
        confirmed, keep = ft.load_account_sheet(previous, accounts), ft.load_keep_names(previous)
    text = ft.build_account_sheet(entries, accounts, confirmed=confirmed, keep_names=keep)
    ft.write_text_file(args.out, text, bom=True)
    rows = text.count("\r\n") - 1
    print(f"科目対応の確認シートを作りました: {args.out}（{rows} 科目）")
    print("「確定する科目」を記入して保存してから、convert を実行してください。候補は提案で、確定ではありません。")
    return 0


def _convert(args: argparse.Namespace) -> int:
    _refuse_existing(args.out, args.report)
    entries = _load_source(args.source)
    accounts = read_freee_accounts(args.freee_accounts)
    sheet_text = _read_text(args.sheet)
    mapping = ft.load_account_sheet(sheet_text, accounts)
    entries = with_source_account_notes(entries, ft.load_keep_names(sheet_text))
    plans = fg.plan_entries(entries, ct.YAYOI, mapping, amounts_include_tax=True)
    report = ft.render_report(plans)
    print(report, end="")
    if args.report:
        ft.write_text_file(args.report, report, bom=True)
    if not all(plan.ready for plan in plans):
        return 1
    fg.write(plans, args.out)
    print(f"freee 取込用CSVを作りました: {args.out}")
    print(FREEE_IMPORT_SETTINGS)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="弥生（仕訳日記帳 汎用形式）から freee 取込用CSVを作る")
    sub = parser.add_subparsers(dest="command", required=True)
    sheet = sub.add_parser("sheet", help="科目対応の確認シートを作る")
    sheet.add_argument("source", type=Path)
    sheet.add_argument("--freee-accounts", type=Path, required=True)
    sheet.add_argument("--out", type=Path, required=True)
    sheet.add_argument("--previous", type=Path, help="以前に確定したシート（確定済みの行を引き継ぐ）")
    sheet.set_defaults(func=_sheet)
    convert = sub.add_parser("convert", help="確定済みのシートで変換する")
    convert.add_argument("source", type=Path)
    convert.add_argument("--freee-accounts", type=Path, required=True)
    convert.add_argument("--sheet", type=Path, required=True)
    convert.add_argument("--out", type=Path, required=True)
    convert.add_argument("--report", type=Path, help="変換結果の説明をテキストでも保存する")
    convert.set_defaults(func=_convert)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileExistsError, fg.FreeeGenericImportError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
