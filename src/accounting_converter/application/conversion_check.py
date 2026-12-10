"""変換チェック: ファイルを読むだけで「何件変換できそうか」と「止まる理由」を出す（何も保存しない・送らない）.

初めての人が、科目対応シートを作る前に結果の見通しを持てるようにする入口（無料版の土台）。
- 元のファイルを読むだけ。ファイルを作らない。ネットワークを使わない。
- 科目は「名前が同じ科目」だけを仮に対応させる（前の 4 桁コードなどは除いて比べる）。それ以外は
  「まとめ先を決めるか、新しく登録が必要な科目」として数える。仮の対応は確定ではなく、どこにも保存しない。
- 科目以外の理由（税区分・税額・摘要など）は、変換本体と同じ判定で数える。
- 変換本体（journal_conversion・各書き出し器）には手を入れない。ここから呼ぶだけ。
"""
from __future__ import annotations

import re
from collections import Counter, OrderedDict
from dataclasses import dataclass
from typing import Mapping, Sequence

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.adapters.output.jdl import journal_import as jdi
from accounting_converter.adapters.output.moneyforward import journal_import as mfi
from accounting_converter.adapters.output.yayoi import import_format as yif
from accounting_converter.application import freee_target as ft
from accounting_converter.application import journal_conversion as jc
from accounting_converter.application.mapping_candidates import normalize

_LEADING_CODE = re.compile(r"^\d+\s+")


def account_name(source_account: str) -> str:
    """「7311 消耗品費」→「消耗品費」（JDL などのコード付きの名前からコードを外す）."""
    return _LEADING_CODE.sub("", source_account or "").strip()


@dataclass(frozen=True)
class ReasonCount:
    reason: str
    owner: str
    next_action: str
    journals: int


@dataclass(frozen=True)
class CheckResult:
    target: str
    total: int                      # 仕訳の数
    ready_if_accounts_decided: int  # 科目を決めれば変換できる見込みの仕訳
    ready_now: int                  # 名前が同じ科目だけで、今すぐ変換できる仕訳
    source_accounts: int            # 元データの科目（補助を含む組み合わせ）の数
    same_name_accounts: int         # 変換先に同じ名前がある科目
    to_decide: tuple[str, ...]      # まとめ先を決めるか、新しく登録が必要な科目
    other_reasons: tuple[ReasonCount, ...]
    decided_on_screen: int = 0      # 画面の表で人が選んだ科目（同じ名前の科目は数えない）

    @property
    def stopped_by_other_reasons(self) -> int:
        return self.total - self.ready_if_accounts_decided

    def render(self) -> str:
        lines = [
            f"変換チェックの結果（{self.target} 向け。何も保存していません）",
            "",
            f"・仕訳 {self.total:,} 件のうち、科目の対応を決めれば変換できる見込み: {self.ready_if_accounts_decided:,} 件",
            f"・今の時点で、そのまま変換できる仕訳: {self.ready_now:,} 件"
            + ("（同じ名前の科目と、画面の表で選んだ科目で数えています）" if self.decided_on_screen
               else "（変換先に同じ名前の科目があるものだけ）"),
            f"・元データの科目 {self.source_accounts:,} 件のうち、変換先に同じ名前がある科目: {self.same_name_accounts:,} 件",
        ]
        if self.decided_on_screen:
            lines.append(f"・画面の表で変換先を選んだ科目: {self.decided_on_screen:,} 件")
        lines += [
            f"・まとめ先を決めるか、新しく登録が必要な科目: {len(self.to_decide):,} 件",
        ]
        if self.to_decide:
            shown = "、".join(self.to_decide[:15])
            lines.append(f"    {shown}{' ほか' if len(self.to_decide) > 15 else ''}")
            lines.append("    既存の科目にまとめれば、変換先に科目を増やさずに済みます（元の科目名は摘要に残せます）。")
        if self.other_reasons:
            lines += ["", f"科目のほかに確認が必要な仕訳: {self.stopped_by_other_reasons:,} 件"]
            for item in self.other_reasons:
                lines.append(f"■ {item.reason}（{item.journals:,} 仕訳）")
                lines.append(f"  担当: {item.owner}　次にやること: {item.next_action}")
        else:
            lines += ["", "科目のほかに止まる理由はありません。"]
        lines += ["", "この結果は見通しです。実際の変換では、変換先の科目を人が決めてから（画面の表か確認シートで）変換します。"]
        return "\n".join(lines) + "\n"


def _plans(request: jc.ConversionRequest, entries, mapping) -> Sequence:
    vendor = jc.SOURCES[request.source][0]
    if request.target == "freee":
        return fg.plan_entries(entries, vendor, mapping, amounts_include_tax=True)
    if request.target == "jdl":
        return jdi.plan_entries(entries, vendor, mapping, tax_method=request.jdl_tax_method or "",  # 簡易は使わない
                                rounding=request.jdl_rounding or "",
                                company=request.jdl_company or jdi.TAX_EXCLUSIVE,
                                simplified_category=request.jdl_simplified_category,
                                individual_confirmed=request.jdl_individual_confirmed)
    if request.target == "yayoi":
        return yif.plan_entries(entries, vendor, mapping, accounting=request.yayoi_accounting or "",
                                tax_system=request.yayoi_tax_system or "",
                                simplified_category=request.yayoi_simplified_category, probe=True)
    return mfi.plan_entries(entries, vendor, mapping, rounding=request.mf_rounding or "")


def check(request: jc.ConversionRequest, decided: "Mapping[ft.AccountKey, ft.FreeeAccount] | None" = None) -> CheckResult:
    """request.target_accounts は空でもよい（そのときは、すべての科目を「決める必要がある」と数える）.

    decided は画面の表で人が選んだ科目（確認シートと同じ読み方をしたもの）。選んだ科目は「決まった」と数える."""
    decided = decided or {}
    if request.target == "mf" and request.mf_rounding not in jc.MF_ROUNDINGS:
        raise jc.JournalConversionError(
            f"変換先が MF のときは、MF の事業者設定の端数処理を選んでください（確認済み: {'、'.join(jc.MF_ROUNDINGS)}）")
    if request.target == "yayoi" and request.yayoi_accounting not in jc.YAYOI_ACCOUNTINGS:
        raise jc.JournalConversionError(
            f"変換先が弥生のときは、経理方式を選んでください（対応: {'、'.join(jc.YAYOI_ACCOUNTINGS)}）")
    if request.target == "yayoi":
        jc._check_yayoi_tax_system(request)
    if request.target == "jdl" and request.jdl_rounding not in jc.JDL_ROUNDINGS:
        raise jc.JournalConversionError(
            f"変換先が JDL のときは、JDL の会社の消費税の端数処理を選んでください（確認済み: {'、'.join(jc.JDL_ROUNDINGS)}）")
    jc.check_jdl_company(request)
    entries = jc.load_entries(request)
    label = jc.TARGETS[request.target]
    # JDL の科目一覧は「1111 現金」の形なので、コードを外した名前で比べる
    by_name = {normalize(account_name(name)): name for name in request.target_accounts}
    jdl = request.target == "jdl"
    counts: Counter = Counter()
    for entry in entries:
        for line in entry.lines:
            counts[(line.account or "", line.sub_account or None)] += 1
    same: dict = {}
    chosen: dict = {}
    to_decide: list[str] = []
    for (account, sub), _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1] or "")):
        found = by_name.get(normalize(account_name(account)))
        if (account, sub) in decided:
            chosen[(account, sub)] = decided[(account, sub)]
        elif found is not None and not (jdl and sub):  # JDL の補助は人がコードで選ぶ
            same[(account, sub)] = ft.FreeeAccount(found, sub)
        else:
            to_decide.append(account_name(account) + (f"／{sub}" if sub else ""))
    to_decide = list(dict.fromkeys(to_decide))
    # 「決めたとしたら」の見通し: 決まっていない科目は、元の名前のまま対応したものとして他の理由だけを数える（保存しない）
    now = {**same, **chosen}
    # JDL はコードのない科目を止めるので、見通しでは仮のコードを付けて「科目のほかの理由」だけを数える
    def placeholder(key):
        if jdl:
            return ft.FreeeAccount(f"0000 {account_name(key[0])}", None)
        return ft.FreeeAccount(account_name(key[0]), key[1])

    assumed = {key: now.get(key, placeholder(key)) for key in counts}
    plans_now = _plans(request, entries, now)
    plans_assumed = _plans(request, entries, assumed)
    grouped: "OrderedDict[str, tuple[str, set[str]]]" = OrderedDict()
    for plan in plans_assumed:
        for blocker in plan.blockers:
            code = ":".join(blocker.split(":", 2)[:2])  # 「担当:理由」まで（対象の名前は除く）
            grouped.setdefault(code, (blocker, set()))[1].add(plan.entry_id)
    reasons = []
    for _, (blocker, journals) in sorted(grouped.items(), key=lambda kv: -len(kv[1][1])):
        text = ft.describe_blocker(blocker, label)
        reasons.append(ReasonCount(text.reason, text.owner, text.next_action, len(journals)))
    return CheckResult(
        target=label,
        total=len(plans_assumed),
        ready_if_accounts_decided=sum(plan.ready for plan in plans_assumed),
        ready_now=sum(plan.ready for plan in plans_now),
        source_accounts=len(counts),
        same_name_accounts=len(same),
        to_decide=tuple(to_decide),
        other_reasons=tuple(reasons),
        decided_on_screen=len(chosen),
    )
