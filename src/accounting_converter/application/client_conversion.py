"""登録した顧問先で、freee・弥生 Next の仕訳を JDL 取込ファイルにする（質問カードの流れの裏側）.

MF→JDL と同じ入口（今日の作業 → 今月のファイルを選ぶ）から使えるようにするための読み替えだけをする。
判定と書き出しは今の journal_conversion（軽い JDL writer）をそのまま呼ぶ。ここでは何も推測しない。

- 変換先の科目一覧と JDL の会社の設定は、顧問先の登録（JDL の科目一覧PDF と JDL の税の設定。人が確かめたもの）
  から作る。毎回の「科目一覧の txt」「控除方式・端数・経理/課税方式・事業区分」を聞かない。
- 使えない登録（下書き・未確認の項目・部門を使う会社・切捨て以外の端数）は、理由を返して止める（製品化 2026-12-11）。
- 1つの仕訳が JDL の振替伝票の行数を超えるものは、作れない仕訳として外す（MF→JDL と同じ考え。軽い writer には
  行数の確認がないため、ここで先に外す）。
- 顧問先ごとの答え（科目の対応・freee の摘要/管理番号の選択・個別対応方式の確認）は、このPCの中だけに覚える
  （ClientMemory と同じ場所。MF の会社設定には書かない）。
"""
from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Sequence

from accounting_converter.adapters.output.jdl import (
    JdlContextConfirmationState,
    JdlContextProvenance,
    JdlInputTaxCreditMethod,
    JdlSimplifiedBusinessCategory,
    JdlTargetContext,
    JdlTaxationMethod,
    JdlTaxRounding,
)
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.application import client_memory as cm
from accounting_converter.application import conversion_check as cc
from accounting_converter.application import journal_conversion as jc
from accounting_converter.application.mapping_candidates import normalize
from accounting_converter.domain.journal_rows import journal_physical_rows
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode

FREEE = "freee"
YAYOI_NEXT = "yayoi_next"
SOURCE_NAMES = {FREEE: "freee", YAYOI_NEXT: "弥生会計 Next"}
DEFAULT_ROW_LIMIT = 16   # JDL の振替伝票入力行数（16 / 64）。確かめていないときは小さいほうで止める（MF→JDL と同じ）

_CATEGORY_NAMES = {
    JdlSimplifiedBusinessCategory.FIRST: "第一種", JdlSimplifiedBusinessCategory.SECOND: "第二種",
    JdlSimplifiedBusinessCategory.THIRD: "第三種", JdlSimplifiedBusinessCategory.FOURTH: "第四種",
    JdlSimplifiedBusinessCategory.FIFTH: "第五種", JdlSimplifiedBusinessCategory.SIXTH: "第六種",
}
_CREDIT_METHODS = {
    JdlInputTaxCreditMethod.PROPORTIONAL: "一括比例配分",
    JdlInputTaxCreditMethod.INDIVIDUAL: jdi.INDIVIDUAL,
}
_CONFIRMED_PROVENANCE = frozenset({
    JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT, JdlContextProvenance.LOCAL_VERIFIED_SNAPSHOT,
})


# ---------------------------------------------------------------------------------------------- 入力元の見分け
def detect_source(path: Path) -> str | None:
    """freee の仕訳帳CSV か、弥生のインポート形式（弥生会計 Next の書き出し）なら、その入力元。ほかは None（読むだけ）."""
    from accounting_converter.adapters.input.yayoi.import_format_parser import looks_like_yayoi_import_format
    from accounting_converter.ui.freee_trial_view import detect_freee_variant

    try:
        if detect_freee_variant(path) is not None:
            return FREEE
        if looks_like_yayoi_import_format(path):
            return YAYOI_NEXT
    except OSError:
        return None
    return None


# ---------------------------------------------------------------------------------------------- 顧問先の登録から
@dataclass(frozen=True)
class ClientJdlSetup:
    """顧問先の登録（人が確かめた JDL の科目一覧と税の設定）から読み替えた、変換の入力."""
    accounts: tuple[str, ...] = ()          # 科目一覧（「7311 消耗品費」「8621-0001 名称」）。変換先の一覧そのもの
    choosable: tuple[str, ...] = ()         # 選べるもの（補助のある科目は補助つきでだけ選べる）
    unique_names: tuple[tuple[str, str], ...] = ()   # 名前 → 科目（JDL に1つだけで、補助のない科目）
    jdl_company: str | None = None
    jdl_tax_method: str | None = None
    jdl_rounding: str | None = None
    simplified_category: str | None = None
    row_limit: int = DEFAULT_ROW_LIMIT
    problems: tuple[str, ...] = ()          # これがあると作れない（理由は画面にそのまま出す）

    @property
    def individual(self) -> bool:
        return self.jdl_company in (jdi.TAX_EXCLUSIVE, jdi.TAX_INCLUSIVE) and self.jdl_tax_method == jdi.INDIVIDUAL

    def same_name_target(self, source_account: str) -> str | None:
        """元の科目名（コードは除く）が、JDL の1つの科目（補助なし）の名前と完全に同じなら、その科目."""
        key = normalize(cc.account_name(source_account))
        return dict(self.unique_names).get(key)


def setup_from_context(context: JdlTargetContext | None) -> ClientJdlSetup:
    """読み替え（製品化と合わせた条件 2026-12-11）. 足りないものは problems に入れ、推測で埋めない."""
    if context is None:
        return ClientJdlSetup(problems=("この顧問先の JDL の税の設定がまだ確かめられていません。",))
    problems: list[str] = []
    if (context.confirmation_state is not JdlContextConfirmationState.CONFIRMED
            or context.provenance not in _CONFIRMED_PROVENANCE):
        problems.append("この顧問先の JDL の設定が、まだ確かめ終わっていません。")
    if context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED:
        accounting = "税抜経理"
    elif context.tax_processing_mode is JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED:
        accounting = "税込経理"
    else:
        accounting = None
        problems.append("JDL の会社が課税事業者の税込経理・税抜経理でないため、まだ作れません。")
    method = None
    category = None
    if context.taxation_method is JdlTaxationMethod.SIMPLIFIED:
        taxation = "簡易課税"
        category = _CATEGORY_NAMES.get(context.simplified_business_category) if context.simplified_business_category else None
        if category is None:
            problems.append("簡易課税の会社の主たる事業区分が、まだ選ばれていません。")
    elif context.taxation_method is JdlTaxationMethod.STANDARD and context.standard_taxation_confirmed:
        taxation = "原則課税"
        method = _CREDIT_METHODS.get(context.effective_input_tax_credit_method)
        if method is None:
            problems.append("JDL の仕入税額控除の方式（一括比例配分・個別対応方式）が、まだ確かめられていません。")
    else:
        taxation = None
        problems.append("JDL の課税方式（原則・簡易）が、まだ確かめられていません。")
    company = f"{accounting}・{taxation}" if accounting and taxation else None
    if company is not None and company not in jdi.JDL_COMPANIES:
        problems.append(f"JDL の会社「{company}」には、まだ書き出せません。")
        company = None
    roundings = {context.sales_tax_rounding, context.purchase_tax_rounding}
    rounding = "切捨て" if roundings == {JdlTaxRounding.FLOOR} else None
    if rounding is None:
        if JdlTaxRounding.UNCONFIRMED in roundings:
            problems.append("JDL の消費税の端数処理（売上・仕入）が、まだ確かめられていません。")
        else:
            problems.append(
                "この顧問先の JDL の端数処理は、売上か仕入が切捨て以外です。freee・弥生 Next から JDL へは、"
                "まだ売上・仕入とも切捨ての会社でしか確かめていないため作れません（MF からの変換は使えます）。")
    if context.department_processing_enabled:
        problems.append("この顧問先の JDL は部門を使う設定です。freee・弥生 Next からの部門は、まだ JDL で確かめていないため作れません。")
    unusable = {(item.parent_account_code, item.code) for item in context.unusable_subaccounts}
    subs = [
        item for item in context.subaccounts
        if item.output_representation_confirmed and item.parent_account_code and item.output_code
        and (item.parent_account_code, item.output_code) not in unusable
        and (item.parent_account_code, item.target_master_code) not in unusable
    ]
    parents_with_subs = {item.parent_account_code for item in context.subaccounts if item.parent_account_code}
    accounts: list[str] = []
    choosable: list[str] = []
    names: Counter = Counter()
    by_name: dict[str, str] = {}
    for item in context.account_master:
        if not item.target_master_code:
            continue
        # target_name は JDL の略名称（「事務用品」）。名前は正式名（「事務用品費」）で出し、名前でも正式名で比べる
        name = item.target_formal_name or item.target_name
        line = f"{item.target_master_code} {name}"
        accounts.append(line)
        key = normalize(name)
        names[key] += 1
        if item.target_master_code not in parents_with_subs:
            choosable.append(line)
            by_name[key] = line
    for item in subs:
        line = f"{item.parent_account_code}-{item.output_code} {item.output_name}"
        accounts.append(line)
        choosable.append(line)
    unique = tuple((name, target) for name, target in by_name.items() if names[name] == 1)
    if not accounts:
        problems.append("この顧問先の JDL の科目一覧がまだ読み込まれていません。")
    return ClientJdlSetup(
        accounts=tuple(dict.fromkeys(accounts)), choosable=tuple(dict.fromkeys(choosable)), unique_names=unique,
        jdl_company=company, jdl_tax_method=method, jdl_rounding=rounding, simplified_category=category,
        row_limit=context.voucher_row_limit or DEFAULT_ROW_LIMIT, problems=tuple(problems),
    )


# ---------------------------------------------------------------------------------------------- 顧問先ごとの答え
@dataclass(frozen=True)
class ClientAnswers:
    """科目のほかに顧問先ごとに覚える答え（None = まだ聞いていない）."""
    carry_description: bool | None = None    # freee: 取引先名・取引内容を摘要に入れる
    drop_reference: bool | None = None       # freee: 管理番号を外す
    individual_confirmed: bool | None = None  # 個別対応方式: 元の会社も個別対応方式で、用途区分をそのまま使う
    from_yayoi_next: bool | None = None      # 弥生: このファイルは弥生会計 Next から書き出したもの


class ClientStore:
    """ClientMemory（科目対応シート）と、同じ場所に置く答えの JSON（このPCの中だけ）."""

    def __init__(self, root: Path | None = None) -> None:
        self.memory = cm.ClientMemory(root)

    def _answers_path(self, client: str, source: str) -> Path:
        return self.memory.root / f"{cm.safe_client_name(client)}__{source}_to_jdl.answers.json"

    def load_sheet(self, client: str, source: str) -> str | None:
        return self.memory.load(client, source, "jdl")

    def save_sheet(self, client: str, source: str, sheet_text: str) -> None:
        self.memory.save(client, source, "jdl", sheet_text)

    def load_answers(self, client: str, source: str) -> ClientAnswers:
        path = self._answers_path(client, source)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ClientAnswers()
        values = {key: data.get(key) for key in ClientAnswers.__dataclass_fields__}
        return ClientAnswers(**{key: value if isinstance(value, bool) else None for key, value in values.items()})

    def save_answers(self, client: str, source: str, answers: ClientAnswers) -> None:
        path = self._answers_path(client, source)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(answers.__dict__, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(temporary, path)


# ---------------------------------------------------------------------------------------------- 変換の入力
def request_for(setup: ClientJdlSetup, source: str, path: Path, answers: ClientAnswers) -> jc.ConversionRequest:
    return jc.ConversionRequest(
        source=source, target="jdl", source_path=path, target_accounts=setup.accounts,
        jdl_tax_method=setup.jdl_tax_method, jdl_rounding=setup.jdl_rounding, jdl_company=setup.jdl_company,
        jdl_simplified_category=setup.simplified_category,
        jdl_individual_confirmed=bool(setup.individual and answers.individual_confirmed),
        drop_freee_reference=source == FREEE and bool(answers.drop_reference),
        carry_freee_description=source == FREEE and bool(answers.carry_description),
    )


@dataclass(frozen=True)
class FileFacts:
    """このファイルで聞く必要があるか（読むだけ）."""
    journals: int
    has_reference_numbers: bool = False    # freee: 管理番号のある仕訳がある（外さないと止まる）
    has_descriptions: bool = False         # freee: 摘要に入れられる取引先名・取引内容がある
    first_date: str | None = None
    last_date: str | None = None


def file_facts(source: str, path: Path) -> FileFacts:
    from accounting_converter.application.freee_source import load_freee_entries

    if source == FREEE:
        dropped: list = []
        carried: list = []
        entries = load_freee_entries(path, drop_reference_numbers=True, dropped=dropped,
                                     carry_to_description=True, carried=carried)
        return FileFacts(len(entries), bool(dropped), bool(carried), *_period(entries))
    entries = jc.load_entries(jc.ConversionRequest(source=source, target="freee", source_path=path, target_accounts=()))
    return FileFacts(len(entries), first_date=_period(entries)[0], last_date=_period(entries)[1])


def _period(entries) -> tuple[str | None, str | None]:
    dates = sorted(entry.date.isoformat() for entry in entries if getattr(entry, "date", None))
    return (dates[0], dates[-1]) if dates else (None, None)


def over_row_limit(request: jc.ConversionRequest, limit: int) -> tuple[str, ...]:
    """JDL の振替伝票の行数を超える仕訳（行の並びが分からない仕訳は、行の数で多めに数える）."""
    found = []
    for entry in jc.load_entries(request):
        rows = journal_physical_rows(entry)
        count = len(rows) if rows is not None else len(entry.lines)
        if count > limit:
            found.append(entry.id)
    return tuple(found)


# ---------------------------------------------------------------------------------------------- 点検・シート
@dataclass(frozen=True)
class StopReason:
    reason: str
    next_action: str
    journals: int


@dataclass(frozen=True)
class Inspection:
    total: int
    makeable: int                     # 科目を答えれば作れる見込み
    stops: tuple[StopReason, ...]     # 科目のほかの理由（このアプリではまだ作れない）
    over_limit: tuple[str, ...] = ()

    @property
    def stopped(self) -> int:
        return self.total - self.makeable


def inspect(setup: ClientJdlSetup, request: jc.ConversionRequest) -> Inspection:
    """科目以外の理由で作れない仕訳を、先に数える（何も保存しない）."""
    result = cc.check(request)
    over = over_row_limit(request, setup.row_limit)
    stops = [StopReason(item.reason, item.next_action, item.journals) for item in result.other_reasons]
    if over:
        stops.append(StopReason(
            f"1つの仕訳の行数が、JDL の振替伝票の {setup.row_limit}行を超えています",
            "JDL で伝票を分けて手で入力してください", len(over)))
    return Inspection(result.total, max(result.ready_if_accounts_decided - len(over), 0), tuple(stops), over)


@dataclass(frozen=True)
class AccountRow:
    index: int
    source: str
    source_sub: str
    journals: int
    target: str                               # 確定済み（空欄なら未確定）
    candidates: tuple[tuple[str, str], ...]   # (科目, 理由)
    display_name: str = ""

    @property
    def label(self) -> str:
        return f"{self.source}／{self.source_sub}" if self.source_sub else self.source


def sheet_rows(sheet_text: str) -> list[AccountRow]:
    """確認シート（journal_conversion.build_sheet）から、科目の行と候補（理由つき）を読む."""
    rows = list(csv.reader(io.StringIO(sheet_text.lstrip("﻿"))))
    result = []
    for index, row in enumerate(rows[1:]):
        if not any(cell.strip() for cell in row):
            continue
        row = row + [""] * (14 - len(row))
        candidates = tuple((row[i].strip(), row[i + 1].strip()) for i in (3, 5, 7) if row[i].strip())
        try:
            count = int(row[2])
        except ValueError:
            count = 0
        result.append(AccountRow(index, row[0], row[1], count, row[9].strip(), candidates, row[13].strip()))
    return result


def build_sheet(request: jc.ConversionRequest, previous: str | None) -> tuple[str, bool]:
    """前回の対応を引き継いだシート。前回のシートが今の科目一覧と合わなければ、引き継がずに作る（(シート, 引き継いだか)）."""
    if previous is not None:
        try:
            return jc.build_sheet(request, previous), True
        except (ValueError, OSError):
            pass
    return jc.build_sheet(request, None), False


def related_paths(output: Path) -> tuple[Path, ...]:
    return (output, jc.output_ids_path(output), jc.stopped_list_path(output), jc.changes_path(output),
            jc.references_path(output))


def convert(setup: ClientJdlSetup, request: jc.ConversionRequest, sheet_text: str,
            over_limit: Sequence[str] = ()) -> jc.ConversionResult:
    """今の journal_conversion.convert をそのまま呼ぶ。行数を超える仕訳は外し、止まった仕訳の一覧に足す."""
    if not over_limit:
        return jc.convert(request, sheet_text)
    result = jc.convert(request, sheet_text, already_output=over_limit)
    reason = f"1つの仕訳の行数が、JDL の振替伝票の {setup.row_limit}行を超えています"
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    for entry_id in over_limit:
        writer.writerow([entry_id, reason, "事務所", "JDL で伝票を分けて手で入力してください"])
    stopped_csv = result.stopped_csv or ",".join(jc.STOPPED_LIST_HEADER) + "\r\n"
    total = result.total + len(over_limit)
    partial = result.partial_text if result.partial_text is not None else result.output_text
    return replace(
        result, total=total, output_text=None, partial_text=partial if result.ready else None,
        stopped_csv=stopped_csv.rstrip("\r\n") + "\r\n" + buffer.getvalue(),
        excluded_already_output=0,
    )
