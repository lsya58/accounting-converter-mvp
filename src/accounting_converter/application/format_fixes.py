"""形式だけの理由で止まる摘要を、利用者が選んだときだけ直す（金額・税・科目には触れない）.

止まる理由のうち、会計の判断が要らず「書き方」だけが問題のもの:
  - 摘要の改行（freee は黙って消す、MF はファイル全体を読み込めない）→ 改行を空白1つにする
  - 長すぎる摘要（freee 1,024 文字、MF 200 文字、弥生 半角64桁）→ 上限で切る

どちらも既定では行わない（今までどおり止まる）。利用者が画面のチェック（コマンドは --fix-...）で選んだときだけ行い、
直した行は1行ずつ「元の摘要 → 直した摘要」を記録に残す。直しても上限を超える・書けない文字があるなどの理由は、
今までどおり書き出し器が止める。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, replace
from typing import Collection, Sequence

from accounting_converter.adapters.output.freee import generic_import as fg
from accounting_converter.adapters.output.moneyforward import journal_import as mfi
from accounting_converter.adapters.output.yayoi import import_format as yif
from accounting_converter.domain.journal import JournalEntry
from accounting_converter.domain.journal_rows import LINE_ROW_DESCRIPTION_KEY, LINE_ROW_KEY

FIX_NEWLINES = "newlines"
FIX_TRUNCATE = "truncate"
FIX_LABELS = {
    FIX_NEWLINES: "摘要の改行を空白にする",
    FIX_TRUNCATE: "長すぎる摘要を、変換先の上限で切る",
}
CHANGES_HEADER = ("仕訳", "行", "直したこと", "元の摘要", "直した摘要")


@dataclass(frozen=True)
class FormatChange:
    entry_id: str
    row: object
    kind: str
    before: str
    after: str


def _limit(target: str) -> tuple[int, bool]:
    """(上限, バイトで数えるか)."""
    if target == "freee":
        return fg.DESCRIPTION_LIMIT, False
    if target == "mf":
        return mfi.DESCRIPTION_LIMIT, False
    if target == "yayoi":
        return yif.DESCRIPTION_LIMIT_BYTES, True
    raise ValueError(f"変換先「{target}」の摘要の上限が分かりません")


def _truncate(text: str, limit: int, in_bytes: bool) -> str:
    if not in_bytes:
        return text[:limit]
    try:
        if len(text.encode("cp932")) <= limit:
            return text
    except UnicodeEncodeError:
        return text  # 書けない文字は直さない（書き出し器が止める）
    result, width = "", 0
    for character in text:
        size = len(character.encode("cp932"))
        if width + size > limit:
            break
        result, width = result + character, width + size
    return result


def _fix(text: str, fixes: Collection[str], target: str) -> list[tuple[str, str]]:
    """[(直したこと, 直した後)] を順に。直す必要がなければ空."""
    steps: list[tuple[str, str]] = []
    current = text
    if FIX_NEWLINES in fixes and ("\n" in current or "\r" in current):
        current = " ".join(part for part in current.replace("\r\n", "\n").replace("\r", "\n").split("\n"))
        steps.append((FIX_LABELS[FIX_NEWLINES], current))
    if FIX_TRUNCATE in fixes:
        limit, in_bytes = _limit(target)
        cut = _truncate(current, limit, in_bytes)
        if cut != current:
            current = cut
            steps.append((FIX_LABELS[FIX_TRUNCATE] + f"（上限 {limit}{'バイト' if in_bytes else '文字'}）", current))
    return steps


def apply_format_fixes(
    entries: Sequence[JournalEntry], target: str, fixes: Collection[str]
) -> tuple[list[JournalEntry], tuple[FormatChange, ...]]:
    """選ばれた直し方だけを摘要に行った複製と、直した行の記録を返す（元の entries は変えない）."""
    unknown = set(fixes) - set(FIX_LABELS)
    if unknown:
        raise ValueError(f"知らない直し方です: {sorted(unknown)}")
    if not fixes:
        return list(entries), ()
    result: list[JournalEntry] = []
    changes: list[FormatChange] = []
    for entry in entries:
        fixed_rows: dict[object, str] = {}
        lines = []
        for line in entry.lines:
            description = line.metadata.get(LINE_ROW_DESCRIPTION_KEY)
            row = line.metadata.get(LINE_ROW_KEY)
            if isinstance(description, str):
                if row not in fixed_rows:
                    steps = _fix(description, fixes, target)
                    fixed_rows[row] = steps[-1][1] if steps else description
                    if steps:
                        changes.append(FormatChange(
                            entry.id, row, "・".join(kind for kind, _ in steps), description, fixed_rows[row]))
                if fixed_rows[row] != description:
                    line = replace(line, metadata={**line.metadata, LINE_ROW_DESCRIPTION_KEY: fixed_rows[row]})
            lines.append(line)
        result.append(replace(entry, lines=lines) if any(a is not b for a, b in zip(lines, entry.lines)) else entry)
    return result, tuple(changes)


def changes_csv(changes: Sequence[FormatChange]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(CHANGES_HEADER)
    for change in changes:
        writer.writerow((change.entry_id, "" if change.row is None else change.row, change.kind, change.before, change.after))
    return buffer.getvalue()


def suggest_fixes(request, sheet_text: str, *, already_output: frozenset = frozenset(), convert=None) -> tuple[tuple[str, ...], int]:
    """止まった仕訳のうち、摘要の形式を直せば変換できるようになるものがあるか（読むだけ・何も保存しない）.

    まだ選ばれていない直し方を1つずつ試し、変換できる仕訳が増えるものだけを返す:
    (増える直し方, 合わせて選んだときに増える仕訳数)。金額・税・科目は変えない（摘要だけ）。
    """
    from dataclasses import replace

    if convert is None:
        from accounting_converter.application.journal_conversion import convert
    current = frozenset(getattr(request, "format_fixes", frozenset()) or frozenset())
    base = convert(request, sheet_text, already_output=already_output).ready
    helpful = []
    for fix in FIX_LABELS:
        if fix in current:
            continue
        trial = convert(replace(request, format_fixes=current | {fix}), sheet_text, already_output=already_output)
        if trial.ready > base:
            helpful.append(fix)
    if not helpful:
        return (), 0
    both = convert(replace(request, format_fixes=current | set(helpful)), sheet_text, already_output=already_output)
    return tuple(helpful), both.ready - base
