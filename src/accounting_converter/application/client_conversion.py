"""登録した顧問先で、freee・弥生 Next の仕訳を JDL 取込ファイルにする（質問カードの流れの裏側）.

MF→JDL と同じ入口（今日の作業 → 今月のファイルを選ぶ）から使えるようにするための読み替えだけをする。
判定と書き出しは今の journal_conversion（軽い JDL writer）をそのまま呼ぶ。ここでは何も推測しない。

- 変換先の科目一覧と JDL の会社の設定は、顧問先の登録（JDL の科目一覧PDF と JDL の税の設定。人が確かめたもの）
  から作る。毎回の「科目一覧の txt」「控除方式・端数・経理/課税方式・事業区分」を聞かない。
- 使えない登録（下書き・未確認の項目・部門を使う会社・確かめていない端数の組み合わせ）は、理由を返して止める（製品化 2026-12-11）。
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
# JDL の会社の端数処理（売上, 仕入）→ 書き出しの名前。実機で確かめた組み合わせだけ（journal_import の説明）
_ROUNDING_NAMES = {
    (JdlTaxRounding.FLOOR, JdlTaxRounding.FLOOR): jdi.FLOOR_ROUNDING,
    (JdlTaxRounding.HALF_UP, JdlTaxRounding.HALF_UP): jdi.HALF_UP_ROUNDING,
    (JdlTaxRounding.CEILING, JdlTaxRounding.HALF_UP): jdi.CEILING_SALES_HALF_UP_PURCHASE_ROUNDING,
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


REGISTERED_SOURCE = {"freee": FREEE, "弥生会計 Next": YAYOI_NEXT}
FILE_NAMES = {FREEE: "freee", YAYOI_NEXT: "弥生会計 Next"}


def route(registered_label: str | None, detected: str | None) -> tuple[str | None, str]:
    """登録した入力元と、選んだファイルの種類から、どの流れに進むか（流れ, 止めるときの文）.

    - freee・弥生会計 Next で登録した顧問先: 同じ種類のファイルだけ、この質問カードへ。違えば止める。
    - ほか（MF・弥生デスクトップ・JDL）: 今までの流れ。ただし freee のファイルは止める（弥生のインポート形式は、
      弥生デスクトップの顧問先が使う形でもあるので、今までの流れに渡す）。
    戻り値の流れ: FREEE / YAYOI_NEXT / None（今までの流れ）。止めるときは文が空でない."""
    own = REGISTERED_SOURCE.get(registered_label or "")
    if own is not None:
        if detected == own:
            return own, ""
        found = FILE_NAMES.get(detected or "", "")
        return None, mismatch_text(registered_label or "", found)
    if detected == FREEE:
        return None, mismatch_text(registered_label or "", "freee")
    return None, ""


def mismatch_text(registered_label: str, found: str) -> str:
    """デザイナーの文の型（2026-12-11）."""
    label = "MF" if registered_label == "Money Forward" else registered_label
    seems = f"選んだファイルは {found} のようです。" if found else f"選んだファイルは {label} のファイルではないようです。"
    return f"この顧問先は {label} で登録しています。{seems}ファイルを選び直してください。"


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
    row_limit_known: bool = False           # JDL の振替伝票入力行数を人が入れたか（入れていなければ 16 として扱う）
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
    roundings = (context.sales_tax_rounding, context.purchase_tax_rounding)
    rounding = _ROUNDING_NAMES.get(roundings)
    if rounding is not None and rounding != jdi.FLOOR_ROUNDING and not (
            company == jdi.TAX_EXCLUSIVE and method == "一括比例配分"):
        rounding = None
        problems.append(
            "この顧問先の JDL の端数処理は切捨て以外です。freee・弥生 Next から JDL へ、切捨て以外の端数処理で書けるのは、"
            "まだ税抜経理・原則課税・一括比例配分の会社だけです（MF からの変換は使えます）。")
    elif rounding is None:
        if JdlTaxRounding.UNCONFIRMED in roundings:
            problems.append("JDL の消費税の端数処理（売上・仕入）が、まだ確かめられていません。")
        else:
            problems.append(
                "この顧問先の JDL の端数処理の組み合わせは、freee・弥生 Next から JDL へはまだ確かめていないため作れません"
                f"（確かめた組み合わせ: {'、'.join(jdi.OBSERVED_ROUNDINGS)}。MF からの変換は使えます）。")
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
        row_limit=context.voucher_row_limit or DEFAULT_ROW_LIMIT, row_limit_known=context.voucher_row_limit is not None,
        problems=tuple(problems),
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
    """今の journal_conversion.convert をそのまま呼ぶ。行数を超える仕訳は、作れない仕訳として扱う
    （出力には入れない。外して作るかは、本人が1件ずつ確かめる。exclusion_plan を見ること）."""
    if not over_limit:
        return jc.convert(request, sheet_text)
    result = jc.convert(request, sheet_text, already_output=over_limit)
    total = result.total + len(over_limit)
    partial = result.partial_text if result.partial_text is not None else result.output_text
    return replace(
        result, total=total, output_text=None, partial_text=partial if result.ready else None,
        excluded_already_output=0,
        blocked=result.blocked + tuple((entry_id, (ROW_LIMIT_CODE,)) for entry_id in over_limit),
    )


# ---------------------------------------------------------------------------------------------- 外して作る（MF と同じ決まり）
# PR 164（MF→JDL）と同じ: 外せるのは、まだ JDL で確かめていない形・税区分で止まった仕訳だけ。本人が1件ずつ確かめたときだけ。
# 上限は全体の1割（切り上げ）、最大10件、最低1件。人が答えれば消える止まりが1件でもあれば、月全体を止める。
ROW_LIMIT_CODE = "SYSTEM_EVIDENCE:JDL_VOUCHER_ROW_LIMIT"
EXCLUDABLE_PREFIX = "SYSTEM_EVIDENCE:"
MANUAL_HEADER = ("元の行", "日付", "借方科目", "貸方科目", "金額（借方合計）", "税区分", "摘要", "止まった理由")


def exclusion_limit(total: int) -> int:
    from accounting_converter.application.mf_jdl_ready_only import exclusion_limit as mf_limit

    return mf_limit(total)


def shortage_text(count: int) -> str:
    from accounting_converter.application.mf_jdl_ready_only import SHORTAGE_TEXT

    return SHORTAGE_TEXT.format(n=count)


@dataclass(frozen=True)
class StoppedItem:
    entry_id: str
    source_row: str
    date: str
    debit: str
    credit: str
    amount: str
    taxes: str
    description: str
    reasons: tuple[str, ...]
    excludable: bool


@dataclass(frozen=True)
class ExclusionPlan:
    total: int
    ready: int
    items: tuple[StoppedItem, ...]
    limit: int

    @property
    def answerable(self) -> tuple[StoppedItem, ...]:
        return tuple(item for item in self.items if not item.excludable)

    @property
    def allowed(self) -> bool:
        return bool(self.items) and self.ready > 0 and not self.answerable and len(self.items) <= self.limit

    def refusal(self) -> str:
        if self.answerable:
            reasons = "、".join(dict.fromkeys(reason for item in self.answerable for reason in item.reasons))
            return (f"{len(self.answerable)}仕訳は、元のファイルを直せば作れる理由で止まっています（{reasons}）。"
                    "元のソフトで直して書き出し直すと、全件で作れます。")
        if len(self.items) > self.limit:
            return (f"作れない仕訳が {len(self.items)}件あり、外して作れる上限（{self.limit}件。全体の1割・最大10件）を超えています。"
                    "この月は、このアプリでは作れません（JDL で手入力するか、ご相談ください）。")
        return "作れる仕訳がありません。"


def _side(entry, side: str) -> str:
    return "／".join(dict.fromkeys(
        (line.account or "") + (f"（{line.sub_account}）" if line.sub_account else "")
        for line in entry.lines if getattr(line.side, "value", str(line.side)).lower().startswith(side)))


def _description(entry) -> str:
    """書き出しと同じ読み方の摘要（行ごとの摘要があればそれを並べる）."""
    rows = journal_physical_rows(entry)
    texts = [row.description for row in rows if row.description] if rows is not None else []
    return "／".join(dict.fromkeys(texts)) or (entry.description or "")


def exclusion_plan(request: jc.ConversionRequest, result: jc.ConversionResult) -> ExclusionPlan:
    from accounting_converter.application import freee_target as ft

    entries = {entry.id: entry for entry in jc.load_entries(request)}
    items = []
    for entry_id, codes in result.blocked:
        entry = entries.get(entry_id)
        reasons = tuple(dict.fromkeys(
            "1つの仕訳の行数が、JDL の振替伝票の行数を超えています" if code == ROW_LIMIT_CODE
            else ft.describe_blocker(code, "JDL").reason for code in codes))
        excludable = bool(codes) and all(code.startswith(EXCLUDABLE_PREFIX) for code in codes)
        if entry is None:
            items.append(StoppedItem(entry_id, "", "", "", "", "", "", "", reasons, excludable))
            continue
        debit_total = sum((line.amount for line in entry.lines
                           if getattr(line.side, "value", str(line.side)).lower().startswith("d")), start=0)
        taxes = "／".join(dict.fromkeys(line.tax_info.category for line in entry.lines
                                         if line.tax_info and line.tax_info.category))
        items.append(StoppedItem(
            entry_id, str(entry.source_reference.row_number or ""), entry.date.isoformat() if entry.date else "",
            _side(entry, "d"), _side(entry, "c"), f"{debit_total:,}", taxes, _description(entry), reasons, excludable))
    return ExclusionPlan(result.total, result.ready, tuple(items), exclusion_limit(result.total))


def manual_csv(plan: ExclusionPlan) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(MANUAL_HEADER)
    for item in plan.items:
        writer.writerow((item.source_row, item.date, item.debit, item.credit, item.amount, item.taxes, item.description,
                         "・".join(item.reasons)))
    return buffer.getvalue()


def manual_html(plan: ExclusionPlan, client: str, source_name: str, output_name: str) -> str:
    from html import escape

    rows = "".join(
        "<tr>" + "".join(f"<td>{escape(value)}</td>" for value in (
            item.source_row, item.date, item.debit, item.credit, item.amount, item.taxes, item.description,
            "・".join(item.reasons))) + "</tr>"
        for item in plan.items)
    head = "".join(f"<th>{escape(name)}</th>" for name in MANUAL_HEADER)
    return (
        "<!DOCTYPE html><html lang='ja'><head><meta charset='utf-8'><title>手入力の一覧</title>"
        "<style>body{font-family:sans-serif;margin:24px}table{border-collapse:collapse;font-size:12px}"
        "td,th{border:1px solid #999;padding:4px 6px;text-align:left}</style></head><body>"
        f"<h1>JDL に手で入力する仕訳（{escape(client)}）</h1>"
        f"<p>{escape(source_name)} のファイルから作った「{escape(output_name)}」に入れなかった仕訳です。"
        f"<strong>{escape(shortage_text(len(plan.items)))}</strong></p>"
        f"<table><tr>{head}</tr>{rows}</table></body></html>")


def excluded_output_path(folder: Path, client: str, today, count: int) -> Path:
    """MF と同じく、名前に「_一部_外したN件」を付ける（全件ではないことが名前で分かる）."""
    from accounting_converter.application import monthly_import as mi

    base = Path(mi.output_name(client, today))
    for index in range(1, 1000):
        suffix = "" if index == 1 else f"_{index}"
        candidate = folder / f"{base.stem}_一部_外した{count}件{suffix}{base.suffix}"
        if not any(path.exists() for path in related_paths(candidate) + (manual_html_path(candidate),)):
            return candidate
    raise FileExistsError("保存先の名前を決められませんでした。")


def manual_html_path(output: Path) -> Path:
    return output.with_name(output.stem + "_手入力の一覧.html")


def write_excluded(path: Path, result: jc.ConversionResult, plan: ExclusionPlan, confirmed: Sequence[str],
                   *, client: str, source_name: str) -> Path:
    """本人が1件ずつ確かめた仕訳だけを外して書く。確かめていない仕訳が残っていれば何も書かない."""
    if not plan.allowed:
        raise jc.JournalConversionError(plan.refusal())
    if set(confirmed) != {item.entry_id for item in plan.items}:
        raise jc.JournalConversionError("外す仕訳を、1件ずつすべて確かめてください。")
    html_path = manual_html_path(path)
    if html_path.exists():
        raise FileExistsError(f"同じ名前のファイルがあるため上書きしません: {html_path.name}")
    jc.write_partial(path, replace(result, stopped_csv=manual_csv(plan)))
    html_path.write_text(manual_html(plan, client, source_name, path.name), encoding="utf-8")
    return html_path
