"""会計ソフト間の仕訳変換（freee・MF 向け）を、コマンドと画面の両方から使うための入口.

- 元ファイルは読むだけ。変換は「全件 READY のときだけ」取込用CSVの文字列を返す（一部だけの取込を防ぐ）
- 科目対応は人が確定したシートだけを使う（候補は提案）
- MF の端数処理・JDL の控除方式は、利用者が確かめた値を受け取る（推測しない）
"""
from __future__ import annotations

from collections import Counter

import csv
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Sequence

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.adapters.output.moneyforward import journal_import as mfi
from accounting_converter.adapters.output.yayoi import import_format as yif
from accounting_converter.application import format_fixes as ff
from accounting_converter.application import jdl_company_messages
from accounting_converter.application import freee_target as ft
from accounting_converter.application.freee_source import load_freee_entries
from accounting_converter.application.source_account_note import with_source_account_notes
from accounting_converter.application.jdl_source import ACCEPTED_TAX_METHODS, load_jdl_entries
from accounting_converter.application.yayoi_next_source import YayoiNextSourceError, load_yayoi_next_entries
from accounting_converter.application.yayoi_sources import REPORT, detect_format
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry

SOURCES: dict[str, tuple[str, str]] = {
    # key: (canonical vendor, 画面に出す名前)
    "yayoi": (ct.YAYOI, "弥生（仕訳日記帳 汎用形式）"),
    "jdl": (ct.JDL, "JDL（IBEX 出納帳 30列CSV）"),
    "freee": (ct.FREEE, "freee（仕訳帳 新しいCSV形式）"),
    "yayoi_next": (ct.YAYOI_NEXT, "弥生会計 Next（エクスポート 25/27列・税抜（内税）の事業所）"),
}
# 画面の入力元の一覧に出すもの。弥生会計 Next は、まずコマンドだけ（画面に出すときは UX と相談する）。
SCREEN_SOURCES: tuple[str, ...] = ("yayoi", "jdl", "freee")
TARGETS: dict[str, str] = {"freee": "freee", "mf": "MF", "yayoi": "弥生", "jdl": "JDL"}
# 実機の取込で確かめた変換先。それ以外は検証用（probe）でしか出力しない。
VERIFIED_TARGETS = ("freee", "mf", "jdl")
OUTPUT_ENCODING = {"freee": "utf-8", "mf": "utf-8", "yayoi": "cp932", "jdl": "cp932"}
YAYOI_ACCOUNTINGS = yif.ACCEPTED_ACCOUNTING
YAYOI_TAX_SYSTEMS = yif.ACCEPTED_TAX_SYSTEMS
YAYOI_SIMPLIFIED_CATEGORIES = yif.SIMPLIFIED_CATEGORIES
JDL_TAX_METHODS = ACCEPTED_TAX_METHODS
MF_ROUNDINGS = mfi.OBSERVED_ROUNDINGS
JDL_ROUNDINGS = jdi.OBSERVED_ROUNDINGS
JDL_COMPANIES = jdi.JDL_COMPANIES
JDL_SIMPLIFIED_CATEGORIES = jdi.SIMPLIFIED_CATEGORIES
JDL_SIMPLIFIED_COMPANIES = jdi.SIMPLIFIED_COMPANIES
IMPORT_SETTINGS = {
    "freee": "freee での取込: 振替伝票 → インポート → 他社会計ソフト仕訳のインポート。"
             "税額の扱いは「全ての金額が内税(税込) ※税額自動計算なし」を選びます。"
             "普通預金など口座で管理する科目は、マッピング画面の「補助科目」タブで口座を選びます。",
    "mf": "MF での取込: 仕訳帳 → インポート → 仕訳帳（CSV）。取込後、消費税の集計で税額を確かめてください。",
    "yayoi": "【検証用】弥生への取込は実機で未確認です。検証用の弥生データにだけ取り込んでください。"
             "弥生での取込: 仕訳日記帳 → ファイル → インポート（弥生インポート形式）。",
    "jdl": "JDL での取込: データ管理・選択 の CSV 入力（仕訳データ）。取込前に出納帳ファイルの退避をおすすめします"
           "（JDL は1件でもエラーがあるとファイル全体を取り込みません）。補助科目を設定している科目は、補助コードまで指定してください（科目一覧に「8621-0001 名称」の形で書くか、確認シートの「確定する補助科目」に 0001 のように書きます）（JDL は補助のある科目の補助なしを受け付けません）。"
           "取込後は、JDL の仕訳日記帳で件数と金額が合っているかを確かめてください。",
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
    yayoi_tax_system: str | None = None  # 弥生の事業所の課税方式（yif.ACCEPTED_TAX_SYSTEMS。利用者が確かめた値）
    yayoi_simplified_category: str | None = None  # 簡易課税の弥生の事業所の主たる事業区分（利用者が選んだ値）
    jdl_rounding: str | None = None
    jdl_company: str | None = None  # 書き出し先の JDL の会社の経理方式・課税方式（jdi.JDL_COMPANIES。利用者が確かめた値）
    jdl_individual_confirmed: bool = False  # 個別対応方式の JDL の会社へ: 元の会社も個別対応方式で、用途区分を元の税区分のまま使うことを利用者が確かめた
    jdl_simplified_category: str | None = None  # 簡易課税の会社の主たる事業区分（第一種〜第六種。利用者が確かめた値）
    probe: bool = False  # 実機未確認の変換先を、検証用として出力することを利用者が承知した
    format_fixes: frozenset[str] = frozenset()  # 利用者が選んだ摘要の直し方（format_fixes.FIX_*）。既定は直さない
    # freee の管理番号を外して変換する（変換先に列がない。利用者が選んだときだけ。Reo の判断 2026-12-06）
    drop_freee_reference: bool = False
    # freee の取引先名・明細の文言（取引内容）を摘要に入れて変換する（MF→JDL と同じ形。Reo の判断 2026-12-08）
    carry_freee_description: bool = False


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
    # 変換できる仕訳だけの出力（止まった仕訳が1件以上・変換できる仕訳が1件以上のとき）。止まった仕訳は含まない
    partial_text: str | None = None
    stopped_csv: str = ""                   # 止まった仕訳の一覧（仕訳・理由・担当・次にやること）
    output_ids: tuple[str, ...] = ()        # 出力に入る仕訳の ID（次回の重複取込を防ぐ記録に使う）
    excluded_already_output: int = 0       # 前回出力済みのため、今回の対象から外した仕訳
    format_changes: tuple = ()             # 利用者の選択で直した摘要（format_fixes.FormatChange）
    dropped_references: tuple = ()         # 利用者の選択で外した freee の管理番号（(仕訳, 管理番号)）
    carried_descriptions: int = 0          # 利用者の選択で取引先名・明細の文言を摘要に入れた freee の仕訳の数
    # 止まった仕訳と、その止まりのコード（(仕訳ID, (コード, …))）。外して作るかの確認に使う（判定は変えない・読むだけ）
    blocked: tuple[tuple[str, tuple[str, ...]], ...] = ()
    business_category_note: str = ""       # JDL の会社で、簡易課税の事業区分（売N種）・個別対応方式の用途区分の書き方のお知らせ（税務の判断に関わる）

    @property
    def complete(self) -> bool:
        return self.output_text is not None

    @property
    def stopped(self) -> int:
        return self.total - self.ready

    def summary(self) -> str:
        """画面の最初に出す一文（例: 98件変換できます・2件は確認が必要です）."""
        parts = [f"{self.ready:,}件変換できます"]
        if self.stopped:
            parts.append(f"{self.stopped:,}件は確認が必要です")
        if self.excluded_already_output:
            parts.append(f"前回出力済みの{self.excluded_already_output:,}件は除きました")
        return "・".join(parts)


OUTPUT_IDS_SUFFIX = ".出力済み仕訳.txt"
STOPPED_LIST_SUFFIX = "_止まった仕訳.csv"
STOPPED_LIST_HEADER = ("仕訳", "止まった理由", "担当", "次にやること")


def output_ids_path(output: Path) -> Path:
    """出力ファイルと対になる「出力済み仕訳」の記録（次回、同じ仕訳を二重に取り込まないため）."""
    return output.with_name(output.name + OUTPUT_IDS_SUFFIX)


def stopped_list_path(output: Path) -> Path:
    return output.with_name(output.stem + STOPPED_LIST_SUFFIX)


CHANGES_SUFFIX = "_摘要を直した行.csv"


def changes_path(output: Path) -> Path:
    """利用者の選択で直した摘要の記録（元の摘要 → 直した摘要）."""
    return output.with_name(output.stem + CHANGES_SUFFIX)


REFERENCES_SUFFIX = "_管理番号を外した仕訳.csv"
REFERENCES_HEADER = ("仕訳", "外した管理番号")


def references_path(output: Path) -> Path:
    return output.with_name(output.stem + REFERENCES_SUFFIX)


def _record_paths(path: Path, result: "ConversionResult") -> tuple[Path, ...]:
    return (*((changes_path(path),) if result.format_changes else ()),
            *((references_path(path),) if result.dropped_references else ()))


def _write_changes(path: Path, result: "ConversionResult") -> None:
    if result.format_changes:
        changes_path(path).write_text("\ufeff" + ff.changes_csv(result.format_changes), encoding="utf-8", newline="")
    if result.dropped_references:
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        writer.writerow(REFERENCES_HEADER)
        writer.writerows(result.dropped_references)
        references_path(path).write_text("\ufeff" + buffer.getvalue(), encoding="utf-8", newline="")


def read_output_ids(path: Path) -> frozenset[str]:
    """前回の「出力済み仕訳」の記録を読む（1行に1つの仕訳 ID。# で始まる行は説明）."""
    lines = [line.strip() for line in read_text(path).splitlines()]
    return frozenset(line for line in lines if line and not line.startswith("#"))


def _output_ids_text(result: "ConversionResult", output_name: str) -> str:
    header = (
        f"# {output_name} に出力した仕訳の ID です（{len(result.output_ids)} 件）。\n"
        "# 止まった仕訳を直して変換し直すときは、この記録を「前回の出力」として選ぶと、ここにある仕訳は除かれます。\n"
    )
    return header + "".join(f"{entry_id}\n" for entry_id in result.output_ids)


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
    if request.source == request.target or (request.source, request.target) == ("yayoi_next", "yayoi"):
        raise JournalConversionError("入力元と変換先が同じです")
    if jdl_tax_method_needed(request) and request.jdl_tax_method not in JDL_TAX_METHODS:
        raise JournalConversionError(
            "入力元か変換先が JDL のときは、JDL の会社の仕入税額控除の方式を選んでください"
            f"（対応: {'、'.join(JDL_TAX_METHODS)}）"
        )
    if jdl_tax_method_needed(request) and request.target == "jdl" and request.jdl_tax_method not in jdi.ACCEPTED_TAX_METHODS:
        raise JournalConversionError(
            f"変換先が JDL のときは、控除方式「{request.jdl_tax_method}」の会社にはまだ書き出せません"
            f"（対応: {'、'.join(jdi.ACCEPTED_TAX_METHODS)}）"
        )


def _check_yayoi_tax_system(request: ConversionRequest) -> None:
    if request.yayoi_tax_system not in YAYOI_TAX_SYSTEMS:
        raise JournalConversionError(
            "変換先が弥生のときは、弥生の事業所の課税方式を確かめて選んでください"
            f"（対応: {'、'.join(YAYOI_TAX_SYSTEMS)}）"
        )
    if request.yayoi_tax_system == yif.SIMPLIFIED and request.yayoi_simplified_category not in YAYOI_SIMPLIFIED_CATEGORIES:
        raise JournalConversionError(
            "簡易課税の弥生の事業所に書くときは、主たる事業区分（第一種〜第六種）を選んでください。"
            "課税売上はすべてその区分で書きます（選ばないと、弥生が事業所の既定の区分を黙って付けます）"
        )


def jdl_tax_method_needed(request: ConversionRequest) -> bool:
    """JDL の会社の仕入税額控除の方式を聞くか。入力元が JDL なら読むために要る。変換先が簡易課税の会社なら控除方式はない."""
    if request.source == "jdl":
        return True
    return request.target == "jdl" and request.jdl_company not in jdi.SIMPLIFIED_COMPANIES


def check_jdl_company(request: ConversionRequest) -> None:
    """変換先が JDL のとき、会社の経理方式・課税方式が書き出せるものか（違えば最初から止める）."""
    if request.target != "jdl":
        return
    if request.jdl_company not in JDL_COMPANIES:
        raise JournalConversionError(
            "変換先が JDL のときは、JDL の会社の経理方式・課税方式を確かめて選んでください"
            f"（{'、'.join(JDL_COMPANIES)}）"
        )
    if request.jdl_company not in jdi.WRITABLE_COMPANIES:
        raise JournalConversionError(
            jdl_company_messages.unverified_company(request.jdl_company, "、".join(jdi.WRITABLE_COMPANIES))
        )
    if (request.jdl_company not in jdi.SIMPLIFIED_COMPANIES and request.jdl_tax_method == jdi.INDIVIDUAL
            and not request.jdl_individual_confirmed):
        raise JournalConversionError(
            "個別対応方式の JDL の会社に書くときは、元の会社も個別対応方式であることを確かめてください。用途区分は元の税区分の"
            "まま使います（課税売上対応は「仕　入」、共通対応は「仕共通」、非課税売上対応は「仕非売」。自動では振り分けません）"
        )
    if request.jdl_company in jdi.SIMPLIFIED_COMPANIES and request.jdl_simplified_category not in JDL_SIMPLIFIED_CATEGORIES:
        raise JournalConversionError(
            jdl_company_messages.SIMPLIFIED_CATEGORY_NEEDED + "。課税売上はすべてその事業区分（売N種）で書きます"
        )


def load_entries(request: ConversionRequest, dropped: list | None = None,
                 carried: list | None = None) -> list[JournalEntry]:
    _check(request)
    if request.source == "freee":
        return load_freee_entries(
            request.source_path, drop_reference_numbers=request.drop_freee_reference, dropped=dropped,
            carry_to_description=request.carry_freee_description, carried=carried)
    if request.source == "jdl":
        return load_jdl_entries(request.source_path, tax_method=request.jdl_tax_method or "")
    if request.source == "yayoi_next":
        try:
            return load_yayoi_next_entries(request.source_path)
        except YayoiNextSourceError as error:
            raise JournalConversionError(str(error)) from error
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


def _refuse_existing(*paths: Path) -> None:
    existing = [path.name for path in paths if path.exists()]
    if existing:
        raise FileExistsError(
            "同じ名前のファイルがあるため上書きしません。別の名前を指定してください: " + "、".join(existing))


def write_output(path: Path, result: ConversionResult) -> None:
    """取込用ファイルを、変換先が読む文字コードで書く（既存のファイルは上書きしない）.

    出力した仕訳の ID の記録（<出力ファイル名>.出力済み仕訳.txt）も一緒に書く。
    """
    if result.output_text is None:
        raise JournalConversionError("止まった仕訳があるため、取込用ファイルは作りません")
    ids = output_ids_path(path)
    _refuse_existing(path, ids, *_record_paths(path, result))
    path.write_bytes(result.output_text.encode(result.encoding))
    ids.write_text(_output_ids_text(result, path.name), encoding="utf-8", newline="")
    _write_changes(path, result)


def write_partial(path: Path, result: ConversionResult) -> tuple[Path, Path]:
    """変換できる仕訳だけを書き、止まった仕訳の一覧と、出力した仕訳の記録を横に置く.

    止まった仕訳は1件も出力に入らない（仕訳の途中で切ることはない）。3つのうち1つでも同じ名前があれば、何も書かない。
    戻り値: (止まった仕訳の一覧, 出力済み仕訳の記録)
    """
    if result.partial_text is None:
        raise JournalConversionError(
            "変換できる仕訳だけの出力はありません（すべて変換できるか、変換できる仕訳が0件です）")
    stopped, ids = stopped_list_path(path), output_ids_path(path)
    _refuse_existing(path, stopped, ids, *_record_paths(path, result))
    path.write_bytes(result.partial_text.encode(result.encoding))
    stopped.write_text("\ufeff" + result.stopped_csv, encoding="utf-8", newline="")
    ids.write_text(_output_ids_text(result, path.name), encoding="utf-8", newline="")
    _write_changes(path, result)
    return stopped, ids


def _allow_new(target: str) -> bool:
    # freee は取込時に知らない科目を作れる（人が「はい」と書いた行だけ）。MF は未確認なので一覧にある科目だけ。
    return target == "freee"


def confirmed_accounts(request: ConversionRequest, sheet_text: str) -> dict:
    """確認シート（画面の表で決めたものも同じ形）から、人が確定した科目だけを読む（変換と同じ読み方）."""
    return ft.load_account_sheet(
        sheet_text, request.target_accounts, target=TARGETS[request.target],
        allow_new_accounts=_allow_new(request.target)
    )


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


def _short(text: str, width: int = 24) -> str:
    flat = text.replace("\r", " ").replace("\n", "⏎")
    return flat if len(flat) <= width else flat[:width] + "…"


def new_account_lines(new_accounts: Sequence[str], target: str) -> str:
    if not new_accounts:
        return ""
    label = TARGETS[target]
    return (
        f"■ {label} の科目一覧にない科目（{len(new_accounts)}）: {'、'.join(new_accounts)}\n"
        f"  {label} は取込のときにこの科目を新しく作ります（確認シートで「はい」とした科目だけ）。"
        "既存の科目に寄せられる場合は、シートの「確定する科目」を書き換えてください。\n"
    )


def convert(
    request: ConversionRequest, sheet_text: str, *, already_output: Collection[str] = ()
) -> ConversionResult:
    """already_output: 前回までに出力した仕訳の ID（read_output_ids）。その仕訳は今回の対象から外す.

    伝票番号は元のファイルの順で決まるので、外しても残りの仕訳の番号は変わらない（同じ最初の番号を使うこと）。
    """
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
    if request.target == "yayoi":
        _check_yayoi_tax_system(request)
    if request.target == "jdl" and request.jdl_rounding not in JDL_ROUNDINGS:
        raise JournalConversionError(
            "変換先が JDL のときは、JDL の会社の消費税の端数処理を確かめて選んでください"
            f"（確認済み: {'、'.join(JDL_ROUNDINGS)}）"
        )
    check_jdl_company(request)
    dropped: list[tuple[str, str]] = []
    carried: list[str] = []
    entries = load_entries(request, dropped, carried)
    label = TARGETS[request.target]
    mapping = ft.load_account_sheet(
        sheet_text, request.target_accounts, target=label, allow_new_accounts=_allow_new(request.target)
    )
    # 独自科目を既存の科目にまとめた行は、元の科目名を摘要の先頭に残す（シートで「はい」とした科目だけ）
    entries = with_source_account_notes(entries, ft.load_keep_names(sheet_text, target=label))
    # 形式だけの理由（摘要の改行・長さ）は、利用者が選んだときだけ直す。金額・税・科目には触れない
    entries, format_changes = ff.apply_format_fixes(entries, request.target, request.format_fixes)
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
            probe=request.probe, company=request.jdl_company or jdi.TAX_EXCLUSIVE,
            simplified_category=request.jdl_simplified_category,
            individual_confirmed=request.jdl_individual_confirmed,
        )
        render = jdi.render
    elif request.target == "yayoi":
        plans = yif.plan_entries(
            entries, vendor, mapping, accounting=request.yayoi_accounting or "",
            tax_system=request.yayoi_tax_system or "", simplified_category=request.yayoi_simplified_category,
            probe=request.probe,
            first_voucher_number=request.first_number,
        )
        render = yif.render
    else:
        plans = mfi.plan_entries(
            entries, vendor, mapping, rounding=request.mf_rounding or "", first_transaction_number=request.first_number
        )
        render = mfi.render
    done = set(already_output)
    excluded = sum(plan.entry_id in done for plan in plans)
    if done:
        if not excluded:
            raise JournalConversionError(
                "選んだ「前回の出力」の記録に、このファイルの仕訳が1件もありません。別の顧問先・別の期間の記録ではないか確かめてください")
        plans = [plan for plan in plans if plan.entry_id not in done]
    ready_plans = [plan for plan in plans if plan.ready]
    ready = len(ready_plans)
    output = render(plans) if plans and ready == len(plans) else None
    partial = render(ready_plans) if 0 < ready < len(plans) else None
    known = set(request.target_accounts)
    new_accounts = tuple(sorted({choice.account for choice in mapping.values() if choice.account not in known}))
    report = ft.render_report(plans, label)
    extra = new_account_lines(new_accounts, request.target)
    if extra:
        report = report.rstrip("\n") + "\n\n" + extra
    if format_changes:
        kinds = "、".join(sorted({change.kind for change in format_changes}))
        journals = len({change.entry_id for change in format_changes})
        listed = [
            f"  ・仕訳 {change.entry_id}: {_short(change.before)} → {_short(change.after)}"
            for change in format_changes[:20]
        ]
        more = [f"  ほか {len(format_changes) - 20} 行"] if len(format_changes) > 20 else []
        report = (report.rstrip("\n") + f"\n\n選んだ直し方で、摘要を直した仕訳 {journals} 件（{len(format_changes)} 行・{kinds}）。"
                  "元の摘要と直した摘要は、出力と一緒に「_摘要を直した行.csv」に残します。\n"
                  + "\n".join(listed + more) + "\n")
    category_note = ""
    if request.target == "jdl" and request.jdl_company in jdi.SIMPLIFIED_COMPANIES:
        scope = jdi.SIMPLIFIED_SALES_SCOPES.get(request.jdl_simplified_category or "", "")
        main_rows = sum(row[8] == scope or row[18] == scope for plan in ready_plans for row in plan.rows)
        # 元のファイルが行ごとに事業区分を持っていた売上（freee の 課売上N）は、その区分のまま書いている
        sources = Counter(
            value for plan in ready_plans for row in plan.rows for value in (row[8], row[18])
            if value in jdi.SIMPLIFIED_SALES_SCOPES.values()
        )
        notes = []
        if main_rows:
            notes.append(f"事業区分のない課税売上の行は、選んだ主たる事業区分（{request.jdl_simplified_category}）"
                         f"の課区「{scope}」で書きました。ほかの事業区分の売上があれば、取込のあと JDL で課区を直してください"
                         "（どの事業区分かは自動では決めません）。")
        if main_rows and sum(sources.values()) > main_rows or not main_rows and sources:
            listed = "、".join(f"{name} {count} 行" for name, count in sorted(sources.items()))
            notes.append(f"元のファイルで行ごとに事業区分が付いていた売上は、その事業区分のまま書きました（課区ごと: {listed}）。")
        if notes:
            category_note = "\n".join(notes)
            report = report.rstrip("\n") + "\n\n" + category_note + "\n"
    if (request.target == "jdl" and request.jdl_company not in jdi.SIMPLIFIED_COMPANIES
            and request.jdl_tax_method == jdi.INDIVIDUAL):
        category_note = individual_usage_note(ready_plans)
        if category_note:
            report = report.rstrip("\n") + "\n\n" + category_note + "\n"
    output_ids = {plan.entry_id for plan in ready_plans}
    dropped_references = tuple(item for item in dropped if item[0] in output_ids)
    if dropped_references:
        report = (report.rstrip("\n") + f"\n\n選んだとおり、freee の管理番号を外した仕訳 {len(dropped_references)} 件"
                  "（変換先に列がないため）。外した番号は、出力と一緒に「_管理番号を外した仕訳.csv」に残します。\n")
    carried_count = len(set(carried) & output_ids)
    if carried_count:
        report = (report.rstrip("\n") + f"\n\n選んだとおり、freee の取引先名・明細の文言を摘要に入れた仕訳 {carried_count} 件"
                  "（取引先は「取引先:名前」、明細の文言は備考が空の行だけ）。\n")
    return ConversionResult(
        len(plans), ready, report, output, new_accounts, OUTPUT_ENCODING[request.target],
        partial_text=partial,
        stopped_csv=stopped_list_csv(plans, label),
        output_ids=tuple(plan.entry_id for plan in ready_plans),
        excluded_already_output=excluded,
        format_changes=format_changes,
        dropped_references=dropped_references,
        carried_descriptions=carried_count,
        business_category_note=category_note,
        blocked=tuple((plan.entry_id, tuple(plan.blockers)) for plan in plans if not plan.ready),
    )


INDIVIDUAL_USAGE_SCOPES = (("仕　入", "課税売上対応"), ("仕共通", "共通対応"), ("仕非売", "非課税売上対応"))


def individual_usage_note(plans: Sequence) -> str:
    """個別対応方式の JDL の会社へ書いたとき、用途区分（課区）ごとの行数を知らせる。共通対応・非課税売上対応が
    どちらも 0 行なら、元の会社が一括比例配分などで用途区分を持っていない取り違えかもしれないので、確かめてもらう."""
    counts = {scope: 0 for scope, _ in INDIVIDUAL_USAGE_SCOPES}
    for plan in plans:
        for row in plan.rows:
            for value in (row[8], row[18]):
                if value in counts:
                    counts[value] += 1
    if not any(counts.values()):
        return ""
    listed = "・".join(f"{scope}（{label}） {counts[scope]} 行" for scope, label in INDIVIDUAL_USAGE_SCOPES)
    note = f"用途区分は元の税区分のまま書きました: {listed}。"
    if not counts["仕共通"] and not counts["仕非売"]:
        note += ("共通対応・非課税売上対応が 0 行です。元の会社が個別対応方式か、もう一度確かめてください"
                 "（一括比例配分などの会社のデータなら、課税仕入がすべて課税売上対応になっています）。")
    return note


def stopped_list_csv(plans: Sequence, target: str) -> str:
    """止まった仕訳を1行に1つの理由で並べる（仕訳・止まった理由・担当・次にやること）."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(STOPPED_LIST_HEADER)
    for plan in plans:
        for blocker in plan.blockers:
            text = ft.describe_blocker(blocker, target)
            detail = ft.blocker_detail(blocker)
            reason = f"{text.reason}（{detail}）" if detail else text.reason
            writer.writerow((plan.entry_id, reason, text.owner, text.next_action))
    return buffer.getvalue()


def write_new_file(path: Path, text: str, *, bom: bool = False) -> None:
    """既存のファイルは上書きしない."""
    if path.exists():
        raise FileExistsError(f"同じ名前のファイルがあるため上書きしません。別の名前を指定してください: {path}")
    path.write_text(("﻿" if bom else "") + text, encoding="utf-8", newline="")
