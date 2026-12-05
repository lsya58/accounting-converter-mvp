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
        "この科目（補助）を freee のどの科目にするか、まだ決まっていません。",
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


def describe_blocker(blocker: str) -> BlockerText:
    code, _ = _code_of(blocker)
    text = BLOCKER_TEXTS.get(code)
    if text is not None:
        return text
    owner = _OWNER.get(blocker.split(":", 1)[0], "開発（実装）")
    return BlockerText(f"想定していない理由で止まりました（{blocker}）。", "開発側にご連絡ください。", owner)


def render_report(plans: Sequence[FreeeEntryPlan]) -> str:
    """変換の結果を、件数・理由別・次にやることの順で日本語にする."""
    ready = sum(plan.ready for plan in plans)
    blocked = [plan for plan in plans if not plan.ready]
    lines = [
        "freee 取込用CSVの変換結果",
        f"  仕訳 {len(plans)} 件のうち、変換できる仕訳 {ready} 件・止まった仕訳 {len(blocked)} 件",
    ]
    if not blocked:
        lines.append("  すべての仕訳を変換できます。")
        return "\n".join(lines) + "\n"
    lines.append("  1件でも止まっている間は、ファイルを作りません（一部だけの取込を防ぐため）。")
    lines.append("")
    grouped: "OrderedDict[str, list[tuple[str, str]]]" = OrderedDict()
    for plan in blocked:
        for blocker in plan.blockers:
            code, detail = _code_of(blocker)
            grouped.setdefault(code, []).append((plan.entry_id, detail))
    for code, items in grouped.items():
        text = BLOCKER_TEXTS.get(code) or describe_blocker(code)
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

SHEET_HEADER = (
    "元の科目", "元の補助科目", "使われている行数",
    "候補1", "候補1の根拠", "候補2", "候補2の根拠", "候補3", "候補3の根拠",
    "確定する科目", "確定する補助科目", "freeeにない科目の新規作成を許可（はい/空欄）",
)


def _source_accounts(entries: Iterable[JournalEntry]) -> Counter:
    counts: Counter = Counter()
    for entry in entries:
        for line in entry.lines:
            counts[(line.account or "", line.sub_account or None)] += 1
    return counts


def build_account_sheet(
    entries: Sequence[JournalEntry],
    freee_accounts: Sequence[str],
    *,
    confirmed: Mapping[AccountKey, FreeeAccount] | None = None,
    candidates: CandidateFunc = rank_candidates,
) -> str:
    """未確定の科目を一覧にし、候補を添える（CSV、Excel で開けるよう BOM 付き UTF-8 で保存する想定）。
    既に確定済みの行は、確定欄を埋めた状態で出す。"""
    targets = [TargetAccount(code=name, name=name) for name in freee_accounts]
    confirmed = confirmed or {}
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(SHEET_HEADER)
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
            + [done.account if done else "", (done.sub_account or "") if done else "", ""]
        )
    return buffer.getvalue()


class AccountSheetError(ValueError):
    pass


def load_account_sheet(text: str, freee_accounts: Sequence[str] | None = None) -> dict[AccountKey, FreeeAccount]:
    """人が確定した行だけを読み込む。空欄の行は未確定のまま（変換は止まる）。

    freee の科目一覧を渡した場合、一覧にない科目は「新規作成を許可」が「はい」の行だけ受け付ける
    （freee は取込時に知らない科目を新規作成するため、うっかり作らないように）。"""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    header = next(reader, None)
    if tuple(header or ()) != SHEET_HEADER:
        raise AccountSheetError("科目対応の確認シートの見出しが違います。このツールで作ったシートを使ってください。")
    known = set(freee_accounts) if freee_accounts is not None else None
    result: dict[AccountKey, FreeeAccount] = {}
    problems: list[str] = []
    for number, row in enumerate(reader, start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(SHEET_HEADER):
            problems.append(f"{number}行目: 列の数が違います")
            continue
        account, sub = row[0], row[1] or None
        target, target_sub, allow_new = row[9].strip(), row[10].strip() or None, row[11].strip()
        if not target:
            continue
        if known is not None and target not in known and allow_new != "はい":
            problems.append(
                f"{number}行目: 「{target}」は freee の科目一覧にありません。"
                "新規作成してよい場合は最後の列に「はい」と書いてください"
            )
            continue
        key = (account, sub)
        if key in result:
            problems.append(f"{number}行目: 「{account}」が2回出てきます")
            continue
        result[key] = FreeeAccount(target, target_sub)
    if problems:
        raise AccountSheetError("\n".join(problems))
    return result


def write_text_file(path: Path, text: str, *, bom: bool = False) -> None:
    if path.exists():
        raise FileExistsError(f"上書きしません: {path}")
    path.write_text(("﻿" if bom else "") + text, encoding="utf-8", newline="")
