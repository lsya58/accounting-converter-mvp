"""会計ソフトの仕訳を、別の会計ソフトの取込用CSVにする（変換の矢印をまとめた入口）。

対応している矢印（入力元 → 変換先）:
  弥生（仕訳日記帳 汎用形式） → freee / MF
  JDL（IBEX 出納帳 30列CSV）  → freee / MF
  freee（新CSV・税抜経理） → JDL（試行版。JDL の照合は check-jdl）
  検証用（実機未確認。--probe-unverified-target のときだけ出力）: 弥生・JDL → 弥生

使い方は2段階です（元ファイルは読むだけで、変更しません）。

0. （任意）変換チェック: 何も保存せずに、何件変換できそうか・決める必要がある科目・止まる理由を見る
     python -m accounting_converter.tools.convert_journals check --from jdl --to freee 元.csv \
         [--target-accounts 変換先の科目一覧.txt] --jdl-tax-method 一括比例配分

1. 科目対応の確認シートを作る
     python -m accounting_converter.tools.convert_journals sheet --from jdl --to freee 元.csv \
         --target-accounts 変換先の科目一覧.txt --out 科目対応シート.csv --jdl-tax-method 一括比例配分
   シートを Excel で開き、「確定する科目」を記入して保存します。候補は提案です。確定は必ず人が書きます。

2. 変換する
     python -m accounting_converter.tools.convert_journals convert --from jdl --to freee 元.csv \
         --target-accounts 変換先の科目一覧.txt --sheet 科目対応シート.csv --out 取込用.csv --jdl-tax-method 一括比例配分
   1件でも止まった仕訳があれば、理由と次にやることを表示し、ファイルは作りません。
   --ready-only を付けると、止まった仕訳を除いて変換できる仕訳だけを出力し、横に
   「<名前>_止まった仕訳.csv」（理由と次にやること）と「<名前>.csv.出力済み仕訳.txt」を作ります。

3. 止まった仕訳を直したら、残りだけを変換する
     ... convert ... --previous-output 取込用.csv.出力済み仕訳.txt --out 取込用_残り.csv
   前回出力した仕訳は除かれます（二重に取り込まないため）。--first-number は前回と同じにしてください。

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

from accounting_converter.application import conversion_check as cc
from accounting_converter.application import format_fixes as ff
from accounting_converter.application import journal_conversion as jc
from accounting_converter.application.freee_target import AccountSheetError

TARGET_LABELS = jc.TARGETS


def _request(args: argparse.Namespace) -> jc.ConversionRequest:
    return jc.ConversionRequest(
        source=args.source_vendor,
        target=args.target,
        source_path=args.source,
        target_accounts=jc.read_account_list(args.target_accounts),
        jdl_tax_method=args.jdl_tax_method,
        mf_rounding=getattr(args, "mf_rounding", None),
        first_number=getattr(args, "first_number", 1),
        yayoi_accounting=args.yayoi_accounting,
        yayoi_tax_system=getattr(args, "yayoi_tax_system", None),
        yayoi_simplified_category=getattr(args, "yayoi_simplified_category", None),
        jdl_rounding=args.jdl_rounding,
        jdl_company=getattr(args, "jdl_company", None),
        jdl_simplified_category=getattr(args, "jdl_simplified_category", None),
        jdl_individual_confirmed=getattr(args, "jdl_individual_confirmed", False),
        probe=getattr(args, "probe_unverified_target", False),
        format_fixes=frozenset(
            fix for fix, flag in ((ff.FIX_NEWLINES, "fix_description_newlines"),
                                  (ff.FIX_TRUNCATE, "truncate_long_descriptions"))
            if getattr(args, flag, False)
        ),
        drop_freee_reference=getattr(args, "drop_freee_reference_number", False),
        carry_freee_description=getattr(args, "carry_freee_description", False),
    )


def _refuse_existing(*paths: Path | None) -> None:
    for path in paths:
        if path is not None and path.exists():
            raise FileExistsError(f"同じ名前のファイルがあるため上書きしません。別の名前を指定してください: {path}")


def _sheet(args: argparse.Namespace) -> int:
    _refuse_existing(args.out)
    previous = jc.read_text(args.previous) if args.previous else None
    text = jc.build_sheet(_request(args), previous)
    jc.write_new_file(args.out, text, bom=True)
    print(f"科目対応の確認シートを作りました: {args.out}（{text.count(chr(13) + chr(10)) - 1} 科目）")
    print("「確定する科目」を記入して保存してから、convert を実行してください。候補は提案で、確定ではありません。")
    return 0


def _convert(args: argparse.Namespace) -> int:
    _refuse_existing(args.out, args.report)
    if args.target == "mf" and not args.mf_rounding:
        raise ValueError("変換先が MF のときは --mf-rounding を指定してください（MF の事業者設定の端数処理）")
    already = frozenset()
    for record in args.previous_output or ():
        already |= jc.read_output_ids(record)
    result = jc.convert(_request(args), jc.read_text(args.sheet), already_output=already)
    print(result.summary())
    print(result.report, end="")
    if args.report:
        jc.write_new_file(args.report, result.report, bom=True)
    label = TARGET_LABELS[args.target]
    if not result.complete:
        if args.ready_only and result.partial_text is not None:
            stopped, _ = jc.write_partial(args.out, result)
            print(f"{label} 取込用CSVを、変換できる {result.ready} 仕訳だけで作りました: {args.out}")
            print(f"止まった {result.stopped} 仕訳の一覧: {stopped}")
            print(jc.IMPORT_SETTINGS[args.target])
        return 1
    jc.write_output(args.out, result)
    print(f"{label} 取込用CSVを作りました: {args.out}")
    print(jc.IMPORT_SETTINGS[args.target])
    return 0


def _check_jdl(args: argparse.Namespace) -> int:
    from accounting_converter.application.jdl_target_check import check

    result = check(args.sent, args.reexport)
    print(result.text(), end="")
    return 0 if result.passed else 1


def _quick_check(args: argparse.Namespace) -> int:
    request = jc.ConversionRequest(
        source=args.source_vendor, target=args.target, source_path=args.source,
        target_accounts=jc.read_account_list(args.target_accounts) if args.target_accounts else (),
        jdl_tax_method=args.jdl_tax_method, mf_rounding=args.mf_rounding, yayoi_accounting=args.yayoi_accounting,
        yayoi_tax_system=args.yayoi_tax_system, yayoi_simplified_category=args.yayoi_simplified_category,
        jdl_rounding=args.jdl_rounding, jdl_company=args.jdl_company,
        jdl_simplified_category=args.jdl_simplified_category,
        jdl_individual_confirmed=args.jdl_individual_confirmed,
        drop_freee_reference=args.drop_freee_reference_number,
        carry_freee_description=args.carry_freee_description,
    )
    print(cc.check(request).render(), end="")
    return 0


def _check_yayoi(args: argparse.Namespace) -> int:
    from accounting_converter.application.yayoi_target_check import check

    result = check(args.sent, args.reexport)
    print(result.text(), end="")
    return 0 if result.passed else 1


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--from", dest="source_vendor", choices=sorted(jc.SOURCES), required=True, help="入力元")
    parser.add_argument("--to", dest="target", choices=sorted(TARGET_LABELS), required=True, help="変換先")
    parser.add_argument("source", type=Path)
    parser.add_argument("--target-accounts", type=Path, required=True, help="変換先の勘定科目名（1行に1つ）")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--jdl-tax-method", choices=jc.JDL_TAX_METHODS, help="JDL の会社の仕入税額控除の方式")
    parser.add_argument("--mf-rounding", choices=jc.MF_ROUNDINGS, help="MF の事業者設定の端数処理")
    parser.add_argument("--jdl-rounding", choices=jc.JDL_ROUNDINGS, help="JDL の会社の消費税の端数処理（変換先が JDL のとき）")
    parser.add_argument("--jdl-company", choices=jc.JDL_COMPANIES,
                        help="JDL の会社の経理方式・課税方式（変換先が JDL のとき）")
    parser.add_argument("--jdl-individual-confirmed", action="store_true",
                        help="個別対応方式の JDL の会社へ: 元の会社も個別対応方式であることを確かめた（用途区分は元の税区分のまま使う）")
    parser.add_argument("--jdl-simplified-category", choices=jc.JDL_SIMPLIFIED_CATEGORIES,
                        help="簡易課税の JDL の会社の主たる事業区分（課税売上はすべてこの売N種で書く）")
    parser.add_argument("--yayoi-accounting", choices=jc.YAYOI_ACCOUNTINGS, help="弥生の事業所設定の経理方式")
    parser.add_argument("--yayoi-tax-system", choices=jc.YAYOI_TAX_SYSTEMS, help="弥生の事業所設定の課税方式")
    parser.add_argument("--yayoi-simplified-category", choices=jc.YAYOI_SIMPLIFIED_CATEGORIES,
                        help="簡易課税の弥生の事業所の主たる事業区分（課税売上はすべてこの区分で書く）")
    parser.add_argument("--drop-freee-reference-number", action="store_true",
                        help="freee の管理番号を外して変換する（変換先に列がない。外した番号は「_管理番号を外した仕訳.csv」に残す）")
    parser.add_argument("--carry-freee-description", action="store_true",
                        help="freee の取引先名・明細の文言（取引内容）を摘要に入れて変換する（取引先は「取引先:名前」）")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="会計ソフトの仕訳を別の会計ソフトの取込用CSVにする")
    sub = parser.add_subparsers(dest="command", required=True)
    sheet = sub.add_parser("sheet", help="科目対応の確認シートを作る")
    _common(sheet)
    sheet.add_argument("--previous", type=Path, help="以前に確定したシート（確定済みの行を引き継ぐ）")
    sheet.set_defaults(func=_sheet)
    quick = sub.add_parser("check", help="何も保存せずに、変換の見通し（件数・決める科目・止まる理由）を出す")
    quick.add_argument("--from", dest="source_vendor", choices=sorted(jc.SOURCES), required=True, help="入力元")
    quick.add_argument("--to", dest="target", choices=sorted(TARGET_LABELS), required=True, help="変換先")
    quick.add_argument("source", type=Path)
    quick.add_argument("--target-accounts", type=Path, help="変換先の勘定科目名（1行に1つ。任意）")
    quick.add_argument("--jdl-tax-method", choices=jc.JDL_TAX_METHODS)
    quick.add_argument("--mf-rounding", choices=jc.MF_ROUNDINGS)
    quick.add_argument("--jdl-rounding", choices=jc.JDL_ROUNDINGS)
    quick.add_argument("--jdl-company", choices=jc.JDL_COMPANIES)
    quick.add_argument("--jdl-simplified-category", choices=jc.JDL_SIMPLIFIED_CATEGORIES)
    quick.add_argument("--jdl-individual-confirmed", action="store_true")
    quick.add_argument("--yayoi-accounting", choices=jc.YAYOI_ACCOUNTINGS)
    quick.add_argument("--yayoi-tax-system", choices=jc.YAYOI_TAX_SYSTEMS)
    quick.add_argument("--yayoi-simplified-category", choices=jc.YAYOI_SIMPLIFIED_CATEGORIES)
    quick.add_argument("--drop-freee-reference-number", action="store_true")
    quick.add_argument("--carry-freee-description", action="store_true")
    quick.set_defaults(func=_quick_check)
    convert = sub.add_parser("convert", help="確定済みのシートで変換する")
    _common(convert)
    convert.add_argument("--sheet", type=Path, required=True)
    convert.add_argument("--first-number", type=int, default=1, help="取込用CSVの伝票番号（取引No）の始まり")
    convert.add_argument(
        "--probe-unverified-target", action="store_true",
        help="実機で未確認の変換先（弥生・JDL）を、検証用データへの取込確認のために出力する",
    )
    convert.add_argument("--report", type=Path, help="変換結果の説明をテキストでも保存する")
    convert.add_argument(
        "--fix-description-newlines", action="store_true",
        help="摘要の改行を空白1つにする（元の摘要は「_摘要を直した行.csv」に残す）")
    convert.add_argument(
        "--truncate-long-descriptions", action="store_true",
        help="変換先の上限を超える摘要を上限で切る（元の摘要は「_摘要を直した行.csv」に残す）")
    convert.add_argument(
        "--ready-only", action="store_true",
        help="止まった仕訳があっても、変換できる仕訳だけを出力する（止まった仕訳の一覧を横に作る）")
    convert.add_argument(
        "--previous-output", type=Path, action="append",
        help="前回の「出力済み仕訳」の記録。そこにある仕訳を除いて変換する（複数指定可）")
    convert.set_defaults(func=_convert)
    verify = sub.add_parser("check-yayoi", help="弥生へ送った取込ファイルと、取込後の仕訳日記帳（汎用形式）を突き合わせる")
    verify.add_argument("--sent", type=Path, required=True, help="弥生に取り込んだファイル")
    verify.add_argument("--reexport", type=Path, required=True, help="取込後に弥生から書き出した仕訳日記帳（汎用形式）")
    verify.set_defaults(func=_check_yayoi)
    verify_jdl = sub.add_parser("check-jdl", help="JDL へ送った取込用CSVと、取込後に JDL から書き出した仕訳データを突き合わせる")
    verify_jdl.add_argument("--sent", type=Path, required=True, help="JDL に取り込んだファイル")
    verify_jdl.add_argument("--reexport", type=Path, required=True, help="取込後に JDL から書き出した仕訳データ（30列CSV）")
    verify_jdl.set_defaults(func=_check_jdl)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileExistsError, AccountSheetError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
