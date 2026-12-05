"""顧問先が独自に作った科目を、事務所の既存科目にまとめるときに「元の科目名」を摘要に残す.

自社で記帳している顧問先は、標準にない科目（例: 「社長車両費」）を作ることがある。
事務所の会計ソフトに科目を1つずつ増やさずに済むよう、科目対応シートで既存の科目（例: 「車両費」）
にまとめ、必要なら元の科目名を摘要の先頭に【社長車両費】の形で残す。どの科目をまとめるかは人が決め、
シートは顧問先ごとに保存して翌月も使う（--previous）。ここは摘要に印を付けるだけで、科目の判断はしない。

変換先によらず使える（入力の JournalEntry を書き換えた複製を返す。元の entries は変えない）。
摘要の文字数の上限は各書き出し器が確かめる（超えたら止まる。切り詰めない）。
"""
from __future__ import annotations

from dataclasses import replace
from typing import Collection, Sequence

from accounting_converter.domain.journal import JournalEntry
from accounting_converter.domain.journal_rows import LINE_ROW_DESCRIPTION_KEY, LINE_ROW_KEY

AccountKey = tuple[str, "str | None"]


def note_text(account: str, sub_account: str | None) -> str:
    return f"【{account}{'／' + sub_account if sub_account else ''}】"


def with_source_account_notes(
    entries: Sequence[JournalEntry], keep: Collection[AccountKey]
) -> list[JournalEntry]:
    """keep に含まれる（科目, 補助）の行の摘要の先頭に、元の科目名を付けた複製を返す。

    1つの行（借方と貸方）の両方が対象なら、借方・貸方の順で両方の名前を付ける。"""
    keep = set(keep)
    if not keep:
        return list(entries)
    result: list[JournalEntry] = []
    for entry in entries:
        notes: dict[object, list[str]] = {}
        for line in sorted(entry.lines, key=lambda item: item.side.value):
            key = (line.account or "", line.sub_account or None)
            if key in keep:
                row = line.metadata.get(LINE_ROW_KEY)
                text = note_text(*key)
                if text not in notes.setdefault(row, []):
                    notes[row].append(text)
        if not notes:
            result.append(entry)
            continue
        lines = []
        for line in entry.lines:
            prefix = "".join(notes.get(line.metadata.get(LINE_ROW_KEY), []))
            description = line.metadata.get(LINE_ROW_DESCRIPTION_KEY)
            if prefix and isinstance(description, str):
                line = replace(line, metadata={**line.metadata, LINE_ROW_DESCRIPTION_KEY: prefix + description})
            lines.append(line)
        result.append(replace(entry, lines=lines))
    return result
