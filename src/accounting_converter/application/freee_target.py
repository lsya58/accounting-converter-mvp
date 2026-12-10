"""freee を変換先にするときの「わかりやすい・安心・使いやすい」部分.

- 止まった理由を、税理士事務所の担当者が読める日本語の「理由」と「次にやること」で出す
- 科目対応の確認シート（CSV）を作り、未対応の科目ごとに候補を添える。確定は人が書く
- 人が確定したシートを読み込み、書き出し器（adapters/output/freee/generic_import）に渡す

候補は提案であって確定ではない。シートの「確定する科目」が空の行は、変換を止めたまま。
候補の出し方は引数で差し替えられる（既定はAIなしの mapping_candidates.rank_candidates。
AI 候補は application.assist.account_candidates を渡す。既定はOFF）。
"""
from __future__ import annotations

import csv
import io
from collections import Counter, OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

from accounting_converter.adapters.output.freee.generic_import import (
    AccountKey,
    FreeeAccount,
    FreeeEntryPlan,
)
from accounting_converter.application.mapping_candidates import (
    MappingCandidate,
    TargetAccount,
    rank_candidates,
)
from accounting_converter.domain.journal import JournalEntry

CandidateFunc = Callable[..., Sequence[MappingCandidate]]


@dataclass(frozen=True)
class BlockerText:
    reason: str
    next_action: str
    owner: str  # 担当: 利用者 / 開発（実機確認） / 開発（実装）


_OWNER = {"HUMAN": "利用者", "SYSTEM_EVIDENCE": "開発（実機確認）", "SYSTEM_IMPLEMENTATION": "開発（実装）"}

BLOCKER_TEXTS: dict[str, BlockerText] = {
    "ACCOUNT_MAPPING": BlockerText(
        "この科目（補助）を {target} のどの科目にするか、まだ決まっていません。",
        "科目対応の確認シートで「確定する科目」を記入して、もう一度変換してください。",
        "利用者",
    ),
    "DESCRIPTION_TOO_LONG": BlockerText(
        "摘要が 1,024 文字を超えています。freee に入りきりません。",
        "元のソフトで摘要を短くしてから、出力し直してください（自動では切り詰めません）。",
        "利用者",
    ),
    "FREEE_TAX_AMOUNT_MISSING": BlockerText(
        "課税の行に消費税額がありません。freee は税額が空欄だと 0 円で登録してしまいます。",
        "税額を含む形式で元データを出力し直してください（例: 弥生の税額列、JDL の消費税欄）。",
        "利用者",
    ),
    "FREEE_TAX_AMOUNT_OUT_OF_RANGE": BlockerText(
        "消費税額が負、または金額以上になっています。",
        "元のソフトで、その仕訳の金額と税額を確認してください。",
        "利用者",
    ),
    "FREEE_SOURCE_NOT_TAX_INCLUSIVE": BlockerText(
        "元データの税計算区分が「内税」ではありません（外税・別記など）。金額が税抜のため、そのまま freee に入れると合計が変わります。",
        "元のソフトで税込（内税）の仕訳として出力できるか確認してください。外税の変換は未対応です。",
        "開発（実装）",
    ),
    "FREEE_TAX_NAME_UNVERIFIED": BlockerText(
        "この税区分を freee のどの税区分にするか、実機でまだ確認していません。",
        "開発側で freee テスト事業所に取り込んで確認するまで、この仕訳は変換しません。",
        "開発（実機確認）",
    ),
    "FREEE_SOURCE_TAX_BLANK": BlockerText(
        "元データの税区分が空欄です。「対象外」と決めつけずに止めています。",
        "元のソフトで税区分を入れてから出力し直すか、開発側にご相談ください。",
        "開発（実機確認）",
    ),
    "FREEE_DEPARTMENT_UNVERIFIED": BlockerText(
        "部門の付いた仕訳は、freee への取込をまだ実機で確認していません。",
        "確認が済むまで変換しません。部門を外してよいかは事務所でご判断ください。",
        "開発（実機確認）",
    ),
    "FREEE_COUNTERPARTY_UNVERIFIED": BlockerText(
        "取引先の付いた仕訳は、freee への取込をまだ実機で確認していません。",
        "確認が済むまで変換しません。",
        "開発（実機確認）",
    ),
    "FREEE_CLOSING_UNVERIFIED": BlockerText(
        "決算整理仕訳は、freee への取込をまだ実機で確認していません。",
        "確認が済むまで変換しません。",
        "開発（実機確認）",
    ),
    "FREEE_AMOUNT_NOT_POSITIVE_INTEGER": BlockerText(
        "金額が 0 以下、または円未満の端数があります。",
        "元のソフトで、その仕訳の金額を確認してください（自動で貸借を入れ替えません）。",
        "開発（実機確認）",
    ),
    "UNBALANCED": BlockerText(
        "借方と貸方の合計が一致していません。",
        "元のソフトでその仕訳を確認してください。",
        "利用者",
    ),
    "TAX_AMOUNT_ON_UNTAXED_LINE": BlockerText(
        "税区分が「対象外」なのに消費税額が入っています。そのまま変換すると税額が消えます。",
        "元のソフトで、その行の税区分と税額を確認してください。",
        "利用者",
    ),
    "SOURCE_TAX_BLANK": BlockerText(
        "元データの税区分が空欄です。「対象外」と決めつけずに止めています。",
        "元のソフトで税区分を入れてから出力し直すか、開発側にご相談ください。",
        "開発（実機確認）",
    ),
    "SOURCE_NOT_TAX_INCLUSIVE": BlockerText(
        "元データの税計算区分が「内税」ではありません（外税・別記など）。金額が税抜のため、そのまま入れると合計が変わります。",
        "元のソフトで税込（内税）の仕訳として出力できるか確認してください。外税の変換は未対応です。",
        "開発（実装）",
    ),
    "MF_TAX_WOULD_CHANGE": BlockerText(
        "MF は取込時に消費税額を自分で計算し直します。この行は MF の計算結果が元の税額と違うため、そのまま入れると税額が変わります。",
        "元のソフトで税額を確認してください。違いを受け入れるか（MF で手修正するか）は事務所でご判断ください。自動では変えません。",
        "利用者",
    ),
    "MF_TAX_AMOUNT_MISSING": BlockerText(
        "課税の行に消費税額がありません。MF の計算と照合できないため止めています。",
        "税額を含む形式で元データを出力し直してください。",
        "利用者",
    ),
    "MF_TAX_NAME_UNVERIFIED": BlockerText(
        "この税区分を MF のどの税区分にするか、実機でまだ確認していません。",
        "開発側で MF のテスト事業所に取り込んで確認するまで、この仕訳は変換しません。",
        "開発（実機確認）",
    ),
    "MF_DESCRIPTION_TOO_LONG": BlockerText(
        "摘要が 200 文字を超えています。MF は黙って 200 文字に切り詰めます。",
        "元のソフトで摘要を短くしてから、出力し直してください（自動では切り詰めません）。",
        "利用者",
    ),
    "MF_DESCRIPTION_NEWLINE": BlockerText(
        "摘要に改行が入っています。MF は改行を含む行が 1 つでもあるとファイル全体を読み込めません。",
        "元のソフトで摘要の改行を消してから、出力し直してください（自動では書き換えません）。",
        "利用者",
    ),
    "FREEE_DESCRIPTION_NEWLINE": BlockerText(
        "摘要に改行が入っています。freee は取込時に改行を黙って消します。",
        "元のソフトで摘要の改行を消してから、出力し直してください（自動では書き換えません）。",
        "利用者",
    ),
    "MF_CLOSING_DATE_MOVES": BlockerText(
        "決算整理仕訳です。MF は取込時に日付を期末日に変えてしまいます。",
        "MF で手入力するか、扱いを事務所でご判断ください。",
        "利用者",
    ),
    "MF_SUBACCOUNT_UNVERIFIED": BlockerText(
        "補助科目の付いた仕訳は、MF への取込をまだ実機で確認していません。",
        "確認が済むまで変換しません。補助科目を空欄にしてよいかは事務所でご判断ください。",
        "開発（実機確認）",
    ),
    "MF_DEPARTMENT_UNVERIFIED": BlockerText(
        "部門の付いた仕訳は、MF への取込をまだ実機で確認していません。",
        "確認が済むまで変換しません。",
        "開発（実機確認）",
    ),
    "MF_COUNTERPARTY_UNVERIFIED": BlockerText(
        "取引先の付いた仕訳は、MF への取込をまだ実機で確認していません。",
        "確認が済むまで変換しません。",
        "開発（実機確認）",
    ),
    "MF_AMOUNT_NOT_POSITIVE_INTEGER": BlockerText(
        "金額が 0 以下、または円未満の端数があります。",
        "元のソフトで、その仕訳の金額を確認してください（自動で貸借を入れ替えません）。",
        "開発（実機確認）",
    ),
    "YAYOI_TARGET_UNVERIFIED": BlockerText(
        "弥生への取込は、まだ実機で確認していません（弥生の公式の記述形式だけで作っています）。",
        "検証用の弥生データに取り込んで確かめるときだけ、検証用として出力してください。",
        "開発（実機確認）",
    ),
    "JDL_ACCOUNT_CODE_MISSING": BlockerText(
        "変換先の JDL 科目に科目コードがありません。",
        "JDL の科目一覧は「7311 消耗品費」のように、コードと名称を空白で区切って1行に1つ書いてください。",
        "利用者",
    ),
    "JDL_SUBACCOUNT_CODE_MISSING": BlockerText(
        "変換先の JDL 補助科目のコードが分かりません。",
        "確認シートの「確定する補助科目」に「0001 補助名」のようにコードを書くか、科目一覧に「8621-0001 消耗品費／補助名」の形で書いてください。",
        "利用者",
    ),
    "JDL_TARGET_SUBACCOUNT_UNVERIFIED": BlockerText(
        "JDL の補助科目への書き出しは、この経路ではまだ確認していません。",
        "補助のない科目に寄せるか、確認が済むまでお待ちください。",
        "開発（実機確認）",
    ),
    "JDL_TARGET_DEPARTMENT_UNVERIFIED": BlockerText(
        "部門のある仕訳は、この経路ではまだ JDL に書き出せません。",
        "部門なしで取り込むかを事務所でご判断ください。自動では外しません。",
        "開発（実機確認）",
    ),
    "JDL_TARGET_COUNTERPARTY_NO_COLUMN": BlockerText(
        "JDL の仕訳データには取引先の列がありません。",
        "取引先を摘要に残すかなど、扱いを事務所でご判断ください。自動では消しません。",
        "利用者",
    ),
    "JDL_TARGET_AMOUNT_NOT_POSITIVE_INTEGER": BlockerText(
        "金額が 0 以下、または円未満の端数があります。",
        "元のソフトで、その仕訳の金額を確認してください（自動で貸借を入れ替えません）。",
        "利用者",
    ),
    "JDL_TAX_NAME_UNVERIFIED": BlockerText(
        "この税区分を JDL のどの課区・税区にするか、まだ確認していません。",
        "開発側で確認するまで、この仕訳は変換しません。",
        "開発（実機確認）",
    ),
    "JDL_TARGET_TAX_AMOUNT_MISSING": BlockerText(
        "課税の行に消費税額がありません。",
        "元のソフトで税額が出る形式（freee なら税抜経理の新CSV）で出力し直してください。税額は計算で作りません。",
        "利用者",
    ),
    "JDL_TAX_WOULD_CHANGE": BlockerText(
        "元の消費税額が、JDL の端数処理（切捨て）で計算した額と違います。税込経理の会社では JDL がその額に計算し直し、税抜経理の会社で JDL が元の額をそのまま保つかは未確認です。",
        "元のソフトで税額を確認してください。違いを受け入れるかは事務所でご判断ください。自動では変えません。",
        "利用者",
    ),
    "JDL_TAX_INCLUSIVE_TAX_UNVERIFIED": BlockerText(
        "この税区分を、税込経理の JDL の会社に取り込めるかはまだ確認していません（確認済み: 課税売上・仕入の10%と軽減8%、非課税仕入、対象外）。",
        "開発側で確認するまで、この仕訳は変換しません。JDL で手入力してください。",
        "開発（実機確認）",
    ),
    "JDL_SIMPLIFIED_TAX_UNVERIFIED": BlockerText(
        "この税区分を、簡易課税の JDL の会社に取り込めるかはまだ確認していません（確認済み: 課税売上・仕入の10%と軽減8%、非課税売上・仕入、対象外）。",
        "開発側で確認するまで、この仕訳は変換しません。JDL で手入力してください。",
        "開発（実機確認）",
    ),
    "JDL_MIXED_TAX_COMPOUND_UNVERIFIED": BlockerText(
        "税率の違う課税の行（8% と 10% など）が1つの仕訳に入った複合仕訳を、JDL に取り込めるかはまだ確認していません。",
        "開発側で確認するまで、この仕訳は変換しません。JDL で手入力してください。",
        "開発（実機確認）",
    ),
    "JDL_SIMPLIFIED_SALES_TO_GENERAL_COMPANY": BlockerText(
        "元の会社は簡易課税で、売上に事業区分（第一種〜第六種）が付いていますが、書き出し先の JDL の会社は簡易課税ではありません。",
        "元の会社と JDL の会社の課税方式（原則・簡易）を確かめてください。合っていれば JDL の会社の設定を選び直します。自動では変えません。",
        "利用者",
    ),
    "TRANSITIONAL_TAX_MEANING_DIFFERS": BlockerText(
        "経過措置（80%・70%控除）の行です。元のソフト（弥生会計 Next）は税額に10%の全額を持ち、変換先（freee・JDL）は控除できる額（80%・70%）を持つので、税額の意味が違います。",
        "税額を計算し直して変えることはしません。この仕訳は変換先で手入力してください。",
        "利用者",
    ),
    "JDL_TRANSITIONAL_TAX_ROUNDING_UNVERIFIED": BlockerText(
        "経過措置（80%・70%控除）の消費税に端数が出る金額です。JDL での端数の出し方はまだ確認していません。",
        "開発側で確認するまで、この仕訳は変換しません。JDL で手入力してください。",
        "開発（実機確認）",
    ),
    "JDL_TARGET_CLOSING_UNVERIFIED": BlockerText(
        "決算整理の仕訳は、この経路ではまだ JDL に書き出せません。",
        "決算整理は JDL で直接入力してください。",
        "開発（実機確認）",
    ),
    "JDL_DESCRIPTION_TOO_LONG": BlockerText(
        "摘要が JDL の長さ（全角32文字・半角64文字）を超えています。JDL は黙って切り詰めます。",
        "元のソフトで摘要を短くしてから出力し直してください。",
        "利用者",
    ),
    "JDL_DESCRIPTION_CHARACTER_REPLACED": BlockerText(
        "摘要に、JDL が「・」に置き換える文字（髙・﨑・ⅲ などの機種依存文字）があります。",
        "元のソフトで、その文字を通常の文字に置き換えてから出力し直してください。",
        "利用者",
    ),
    "JDL_DESCRIPTION_TRAILING_SPACE": BlockerText(
        "摘要の末尾に空白があります。JDL は取込時に末尾の空白を削除します。",
        "元のソフトで末尾の空白を消してから出力し直してください。",
        "利用者",
    ),
    "JDL_DESCRIPTION_NOT_SHIFT_JIS": BlockerText(
        "摘要に JDL（Shift_JIS）で表せない文字があります。",
        "元のソフトでその文字を置き換えてから出力し直してください。",
        "利用者",
    ),
    "YAYOI_TAX_NAME_UNVERIFIED": BlockerText(
        "この税区分を弥生のどの税区分にするか、まだ決めていません。",
        "開発側で確認するまで、この仕訳は変換しません。",
        "開発（実機確認）",
    ),
    "YAYOI_SIMPLIFIED_TAX_UNVERIFIED": BlockerText(
        "簡易課税の弥生の事業所に、この税区分を書いて取り込めるか、まだ確かめていません"
        "（確かめたのは 対象外・課税売上・課対仕入内10%適格 だけです）。",
        "開発側で弥生の簡易課税の事業所に取り込んで確かめるまで、この仕訳は変換しません。",
        "開発（実機確認）",
    ),
    "YAYOI_TAX_AMOUNT_MISSING": BlockerText(
        "課税の行に消費税額がありません。弥生（税抜経理）は取込時に税額を自動計算しません。",
        "税額を含む形式で元データを出力し直してください。",
        "利用者",
    ),
    "YAYOI_TAX_AMOUNT_OUT_OF_RANGE": BlockerText(
        "消費税額が負、または金額以上になっています。",
        "元のソフトで、その仕訳の金額と税額を確認してください。",
        "利用者",
    ),
    "YAYOI_DESCRIPTION_TOO_LONG": BlockerText(
        "摘要が半角64文字（全角32文字）を超えています。弥生は超えた分を切り捨てて取り込みます。",
        "元のソフトで摘要を短くしてから、出力し直してください（自動では切り詰めません）。",
        "利用者",
    ),
    "YAYOI_DESCRIPTION_NOT_SHIFT_JIS": BlockerText(
        "摘要に、弥生の取込ファイル（Shift_JIS）で書けない文字があります。",
        "元のソフトでその文字を置き換えてから、出力し直してください。",
        "利用者",
    ),
    "YAYOI_DEPARTMENT_UNVERIFIED": BlockerText(
        "部門の付いた仕訳は、弥生への取込をまだ確認していません（スタンダードでは部門を取り込めません）。",
        "確認が済むまで変換しません。",
        "開発（実機確認）",
    ),
    "YAYOI_COUNTERPARTY_NO_COLUMN": BlockerText(
        "取引先の付いた仕訳です。弥生の取込形式には取引先の列がなく、取引先が消えてしまいます。",
        "取引先を補助科目や摘要で表すかは、事務所でご判断ください。自動では変えません。",
        "利用者",
    ),
    "YAYOI_CLOSING_UNVERIFIED": BlockerText(
        "決算整理仕訳は、弥生への取込をまだ確認していません。",
        "確認が済むまで変換しません。",
        "開発（実機確認）",
    ),
    "YAYOI_AMOUNT_NOT_POSITIVE_INTEGER": BlockerText(
        "金額が 0 以下、または円未満の端数があります。",
        "元のソフトで、その仕訳の金額を確認してください（自動で貸借を入れ替えません）。",
        "開発（実機確認）",
    ),
    "PHYSICAL_ROWS_MISSING": BlockerText(
        "この入力形式は、仕訳の行の並び（行ごとの摘要）をまだ読み取れません。",
        "開発側の対応待ちです。",
        "開発（実装）",
    ),
    "FREEE_TAX_EXCLUSIVE_AMOUNTS": BlockerText(
        "この入力形式の金額が税込みかどうか確定していません。",
        "開発側の対応待ちです。",
        "開発（実装）",
    ),
}


def _code_of(blocker: str) -> tuple[str, str]:
    """'HUMAN:ACCOUNT_MAPPING:現金/' -> ('ACCOUNT_MAPPING', '現金/')."""
    parts = blocker.split(":", 2)
    if len(parts) >= 2 and parts[0] in _OWNER:
        return parts[1], parts[2] if len(parts) == 3 else ""
    return blocker, ""


def blocker_detail(blocker: str) -> str:
    """理由に付いた対象（科目名など）。無ければ空."""
    return _code_of(blocker)[1]


def describe_blocker(blocker: str, target: str = "freee") -> BlockerText:
    code, _ = _code_of(blocker)
    text = BLOCKER_TEXTS.get(code)
    if text is not None:
        return BlockerText(text.reason.format(target=target), text.next_action.format(target=target), text.owner)
    owner = _OWNER.get(blocker.split(":", 1)[0], "開発（実装）")
    return BlockerText(f"想定していない理由で止まりました（{blocker}）。", "開発側にご連絡ください。", owner)


def render_report(plans: Sequence[FreeeEntryPlan], target: str = "freee") -> str:
    """変換の結果を、件数・理由別・次にやることの順で日本語にする（plans は freee・MF どちらの計画でもよい）."""
    ready = sum(plan.ready for plan in plans)
    blocked = [plan for plan in plans if not plan.ready]
    lines = [
        f"{target} 取込用CSVの変換結果",
        f"  仕訳 {len(plans)} 件のうち、変換できる仕訳 {ready} 件・止まった仕訳 {len(blocked)} 件",
    ]
    if not blocked:
        lines.append("  すべての仕訳を変換できます。")
        return "\n".join(lines) + "\n"
    lines.append("  すべてを1つのファイルにはしません。止まった仕訳を除いた「変換できる仕訳だけ」のファイルは作れます"
                 "（止まった仕訳は一覧に出し、直してから残りだけを変換できます）。")
    lines.append("")
    grouped: "OrderedDict[str, list[tuple[str, str]]]" = OrderedDict()
    for plan in blocked:
        for blocker in plan.blockers:
            code, detail = _code_of(blocker)
            grouped.setdefault(code, []).append((plan.entry_id, detail))
    for code, items in grouped.items():
        text = describe_blocker(code, target)
        journals = list(dict.fromkeys(entry_id for entry_id, _ in items))
        details = [detail for _, detail in items if detail]
        lines.append(f"■ {text.reason}（{len(journals)} 仕訳）")
        lines.append(f"  担当: {text.owner}")
        lines.append(f"  次にやること: {text.next_action}")
        if details:
            counts = Counter(details)
            shown = "、".join(f"{d}（{n}）" for d, n in counts.most_common(10))
            lines.append(f"  対象: {shown}")
        lines.append(f"  仕訳: {'、'.join(journals[:10])}{' ほか' if len(journals) > 10 else ''}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- account sheet

def sheet_header(target: str = "freee") -> tuple[str, ...]:
    return (
        "元の科目", "元の補助科目", "使われている行数",
        "候補1", "候補1の根拠", "候補2", "候補2の根拠", "候補3", "候補3の根拠",
        "確定する科目", "確定する補助科目", f"{target}にない科目の新規作成を許可（はい/空欄）",
        KEEP_NAME_COLUMN, DISPLAY_NAME_COLUMN,
    )


# 顧問先が独自に作った科目を既存の科目にまとめるとき、元の科目名を摘要の先頭に【】で残す
KEEP_NAME_COLUMN = "元の科目名を摘要に残す（はい/空欄）"
# freee の決算書表示名が科目名と違うとき（現金 → 現金及び預金 など）、科目を決める参考に見せる（Reo の判断 2026-12-06）
DISPLAY_NAME_COLUMN = "元の科目の決算書表示名（参考）"
DISPLAY_NAME_KEY = "freee_account_display_name"


SHEET_HEADER = sheet_header("freee")


def _source_accounts(entries: Iterable[JournalEntry]) -> Counter:
    counts: Counter = Counter()
    for entry in entries:
        for line in entry.lines:
            counts[(line.account or "", line.sub_account or None)] += 1
    return counts


def _display_names(entries: Iterable[JournalEntry]) -> dict[AccountKey, str]:
    """元の科目ごとの、科目名と違う決算書表示名（freee）。複数あれば「／」でつなぐ."""
    found: dict[AccountKey, list[str]] = {}
    for entry in entries:
        for line in entry.lines:
            display = line.metadata.get(DISPLAY_NAME_KEY)
            if display and display != line.account:
                names = found.setdefault((line.account or "", line.sub_account or None), [])
                if display not in names:
                    names.append(display)
    return {key: "／".join(names) for key, names in found.items()}


def build_account_sheet(
    entries: Sequence[JournalEntry],
    freee_accounts: Sequence[str],
    *,
    confirmed: Mapping[AccountKey, FreeeAccount] | None = None,
    candidates: CandidateFunc = rank_candidates,
    target: str = "freee",
    keep_names: "Iterable[AccountKey]" = (),
) -> str:
    """未確定の科目を一覧にし、候補を添える（CSV、Excel で開けるよう BOM 付き UTF-8 で保存する想定）。
    既に確定済みの行は、確定欄を埋めた状態で出す。"""
    targets = [TargetAccount(code=name, name=name) for name in freee_accounts]
    confirmed = confirmed or {}
    keep_names = set(keep_names)
    displays = _display_names(entries)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(sheet_header(target))
    for (account, sub), count in sorted(_source_accounts(entries).items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1] or "")):
        found = list(candidates(account, targets, limit=3)) if targets else []
        cells: list[str] = []
        for index in range(3):
            if index < len(found):
                candidate = found[index]
                basis = candidate.label + (f"／注意: {candidate.warning}" if candidate.warning else "")
                cells += [candidate.name, basis]
            else:
                cells += ["", ""]
        done = confirmed.get((account, sub))
        writer.writerow(
            [account, sub or "", str(count)] + cells
            + [done.account if done else "", (done.sub_account or "") if done else "", "",
               "はい" if (account, sub) in keep_names else "", displays.get((account, sub), "")]
        )
    return buffer.getvalue()


class AccountSheetError(ValueError):
    pass


def fit_row(row: list[str], header: Sequence[str]) -> list[str]:
    """最後の「決算書表示名（参考）」の列だけが欠けた行は、空欄を足して読む（参考の列なので変換には使わない）."""
    if header and header[-1] == DISPLAY_NAME_COLUMN and len(row) == len(header) - 1:
        return row + [""]
    return row


def _check_header(header: Sequence[str] | None, target: str) -> tuple[str, ...]:
    """今の見出しか、以前の見出し（決算書表示名の列がない 2026-12-05 版、さらに「元の科目名を摘要に残す」列もない版）を受け付ける。"""
    current = sheet_header(target)
    if tuple(header or ()) in (current, current[:-1], current[:-2]):
        return tuple(header or ())
    raise AccountSheetError("科目対応の確認シートの見出しが違います。このツールで作ったシートを使ってください。")


def load_account_sheet(
    text: str,
    freee_accounts: Sequence[str] | None = None,
    *,
    target: str = "freee",
    allow_new_accounts: bool = True,
) -> dict[AccountKey, FreeeAccount]:
    """人が確定した行だけを読み込む。空欄の行は未確定のまま（変換は止まる）。

    freee の科目一覧を渡した場合、一覧にない科目は「新規作成を許可」が「はい」の行だけ受け付ける
    （freee は取込時に知らない科目を新規作成するため、うっかり作らないように）。"""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, None)
    expected = _check_header(header, target)
    known = set(freee_accounts) if freee_accounts is not None else None
    result: dict[AccountKey, FreeeAccount] = {}
    problems: list[str] = []
    for number, row in enumerate(reader, start=2):
        if not any(cell.strip() for cell in row):
            continue
        row = fit_row(row, expected)
        if len(row) != len(expected):
            problems.append(f"{number}行目: 列の数が違います")
            continue
        account, sub = row[0], row[1] or None
        target_name, target_sub, allow_new = row[9].strip(), row[10].strip() or None, row[11].strip()
        if not target_name:
            continue
        if known is not None and target_name not in known:
            if not allow_new_accounts:
                problems.append(
                    f"{number}行目: 「{target_name}」は {target} の科目一覧にありません。"
                    f"{target} では、一覧にない科目の取込をまだ確認していません。先に {target} で科目を作ってください"
                )
                continue
            if allow_new != "はい":
                problems.append(
                    f"{number}行目: 「{target_name}」は {target} の科目一覧にありません。"
                    "新規作成してよい場合は最後の列に「はい」と書いてください"
                )
                continue
        key = (account, sub)
        if key in result:
            problems.append(f"{number}行目: 「{account}」が2回出てきます")
            continue
        result[key] = FreeeAccount(target_name, target_sub)
    if problems:
        raise AccountSheetError("\n".join(problems))
    return result


def load_keep_names(text: str, *, target: str = "freee") -> set[AccountKey]:
    """シートで「元の科目名を摘要に残す」が「はい」で、確定する科目が書かれた行の（元の科目, 補助）。"""
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")))
    header = _check_header(next(reader, None), target)
    keep: set[AccountKey] = set()
    if len(header) < 13:
        return keep
    for row in reader:
        row = fit_row(row, header)
        if len(row) == len(header) and row[9].strip() and row[12].strip() == "はい":
            keep.add((row[0], row[1] or None))
    return keep


def write_text_file(path: Path, text: str, *, bom: bool = False) -> None:
    if path.exists():
        raise FileExistsError(f"上書きしません: {path}")
    path.write_text(("﻿" if bom else "") + text, encoding="utf-8", newline="")
