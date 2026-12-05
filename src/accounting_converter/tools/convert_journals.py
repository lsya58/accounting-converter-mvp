"""会計ソフトの仕訳を、別の会計ソフトの取込用CSVにする（変換の矢印をまとめた入口）。

対応している矢印（入力元 → 変換先）:
  弥生（仕訳日記帳 汎用形式） → freee / MF
  JDL（IBEX 出納帳 30列CSV）  → freee / MF

使い方は2段階です（元ファイルは読むだけで、変更しません）。

1. 科目対応の確認シートを作る
     python -m accounting_converter.tools.convert_journals sheet --from jdl --to freee 元.csv \
         --target-accounts 変換先の科目一覧.txt --out 科目対応シート.csv --jdl-tax-method 一括比例配分
   シートを Excel で開き、「確定する科目」を記入して保存します。候補は提案です。確定は必ず人が書きます。

2. 変換する
     python -m accounting_converter.tools.convert_journals convert --from jdl --to freee 元.csv \
         --target-accounts 変換先の科目一覧.txt --sheet 科目対応シート.csv --out 取込用.csv --jdl-tax-method 一括比例配分
   1件でも止まった仕訳があれば、理由と次にやることを表示し、ファイルは作りません。

変換先が MF のときは --mf-rounding（MF の事業者設定の端数処理。今は「切り捨て」だけ確認済み）が必要です。
MF は取込時に税額を自分で計算し直すため、元の税額と MF の計算が一致する仕訳だけを通します。
入力元が JDL のときは --jdl-tax-method（JDL の会社の仕入税額控除の方式）が必要です。

科目一覧.txt は、変換先の勘定科目名を1行に1つ書いたテキストです。
終了コード: 0 = 完了、1 = 止まった仕訳がある、2 = 入力の問題。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.adapters.output.moneyforward import journal_import as mfi
from accounting_converter.application import freee_target as ft
from accounting_converter.application.jdl_source import ACCEPTED_TAX_METHODS, JdlSourceError, load_jdl_entries
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.tools.yayoi_to_freee import _load_source as load_yayoi_entries
from accounting_converter.tools.yayoi_to_freee import _read_text, _refuse_existing, read_freee_accounts

SOURCES = {"yayoi": ct.YAYOI, "jdl": ct.JDL}
TARGET_LABELS = {"freee": "freee", "mf": "MF"}
IMPORT_SETTINGS = {
    "freee": "freee での取込: 振替伝票 → インポート → 他社会計ソフト仕訳のインポート。税額の扱いは「全ての金額が内税(税込) ※税額自動計算なし」を選びます。",
    "mf": "MF での取込: 仕訳帳 → インポート → 仕訳帳（CSV、UTF-8）。取込後、消費税の集計で税額を確かめてください。",
}


def _load(args: argparse.Namespace):
    if args.source_vendor == "yayoi":
        return load_yayoi_entries(args.source)
    if not args.jdl_tax_method:
        raise ValueError(
            "入力元が JDL のときは --jdl-tax-method を指定してください"
            f"（JDL の会社の仕入税額控除の方式: {'、'.join(ACCEPTED_TAX_METHODS)}）"
        )
    return load_jdl_entries(args.source, tax_method=args.jdl_tax_method)


def _label(args: argparse.Namespace) -> str:
    return TARGET_LABELS[args.target]


def _sheet(args: argparse.Namespace) -> int:
    _refuse_existing(args.out)
    entries = _load(args)
    accounts = read_freee_accounts(args.target_accounts)
    confirmed = None
    if args.previous:
        confirmed = ft.load_account_sheet(
            _read_text(args.previous), accounts, target=_label(args), allow_new_accounts=args.target == "freee"
        )
    text = ft.build_account_sheet(entries, accounts, confirmed=confirmed, target=_label(args))
    ft.write_text_file(args.out, text, bom=True)
    print(f"科目対応の確認シートを作りました: {args.out}（{text.count(chr(13) + chr(10)) - 1} 科目）")
    print("「確定する科目」を記入して保存してから、convert を実行してください。候補は提案で、確定ではありません。")
    return 0


def _convert(args: argparse.Namespace) -> int:
    _refuse_existing(args.out, args.report)
    if args.target == "mf" and not args.mf_rounding:
        raise ValueError("変換先が MF のときは --mf-rounding を指定してください（MF の事業者設定の端数処理）")
    entries = _load(args)
    accounts = read_freee_accounts(args.target_accounts)
    label = _label(args)
    mapping = ft.load_account_sheet(
        _read_text(args.sheet), accounts, target=label, allow_new_accounts=args.target == "freee"
    )
    vendor = SOURCES[args.source_vendor]
    if args.target == "freee":
        plans = fg.plan_entries(
            entries, vendor, mapping, amounts_include_tax=True, first_voucher_number=args.first_number
        )
    else:
        plans = mfi.plan_entries(
            entries, vendor, mapping, rounding=args.mf_rounding, first_transaction_number=args.first_number
        )
    report = ft.render_report(plans, label)
    print(report, end="")
    if args.report:
        ft.write_text_file(args.report, report, bom=True)
    if not all(plan.ready for plan in plans):
        return 1
    (fg.write if args.target == "freee" else mfi.write)(plans, args.out)
    print(f"{label} 取込用CSVを作りました: {args.out}")
    print(IMPORT_SETTINGS[args.target])
    return 0


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--from", dest="source_vendor", choices=sorted(SOURCES), required=True, help="入力元")
    parser.add_argument("--to", dest="target", choices=sorted(TARGET_LABELS), required=True, help="変換先")
    parser.add_argument("source", type=Path)
    parser.add_argument("--target-accounts", type=Path, required=True, help="変換先の勘定科目名（1行に1つ）")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jdl-tax-method", choices=ACCEPTED_TAX_METHODS, help="JDL の会社の仕入税額控除の方式")
    parser.add_argument("--mf-rounding", choices=mfi.OBSERVED_ROUNDINGS, help="MF の事業者設定の端数処理")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="会計ソフトの仕訳を別の会計ソフトの取込用CSVにする")
    sub = parser.add_subparsers(dest="command", required=True)
    sheet = sub.add_parser("sheet", help="科目対応の確認シートを作る")
    _common(sheet)
    sheet.add_argument("--previous", type=Path, help="以前に確定したシート（確定済みの行を引き継ぐ）")
    sheet.set_defaults(func=_sheet)
    convert = sub.add_parser("convert", help="確定済みのシートで変換する")
    _common(convert)
    convert.add_argument("--sheet", type=Path, required=True)
    convert.add_argument("--first-number", type=int, default=1, help="取込用CSVの伝票番号（取引No）の始まり")
    convert.add_argument("--report", type=Path, help="変換結果の説明をテキストでも保存する")
    convert.set_defaults(func=_convert)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileExistsError, fg.FreeeGenericImportError, mfi.MfJournalImportError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
