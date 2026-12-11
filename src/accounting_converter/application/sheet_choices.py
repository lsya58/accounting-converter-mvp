"""科目対応シートを画面で決めるための、読み取りと書き戻し（Excel を使わない流れ）.

確認シート（journal_conversion.build_sheet が作る CSV）をそのまま中身として使う。画面は行を表示し、
担当者が選んだ「確定する科目」「元の科目名を摘要に残す」だけをシートに書き戻す。

- 何も選ばれていない行は空欄のまま（変換では今までどおり止まる）。候補を自動で入れることはしない。
- 書き戻したシートは Excel で記入したものと同じ形なので、変換・顧問先ごとの記憶はそのまま使える。
- 「新しく作る」（freee だけ。取込のときに freee が科目を作る）を選んだ行は、元の科目名（コードを除く）で
  作成許可「はい」にする。MF は一覧にない科目を作れないため選べない。
- 候補はシートの候補1〜3（名前の近さ・以前の確定など、決まった規則で出したもの。AI は使わない）。
"""
from __future__ import annotations

import csv
import io
import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

TARGET, TARGET_SUB, ALLOW_NEW, KEEP, DISPLAY = 9, 10, 11, 12, 13
YES = "はい"


@dataclass(frozen=True)
class SheetRow:
    index: int                      # シートの行番号（見出しを除いて 0 から）
    source: str
    source_sub: str
    count: str
    candidates: tuple[str, ...]     # 候補1〜3（提案。確定ではない）
    target: str                     # 確定済みの科目（空欄なら未確定）
    keep_name: bool
    create_new: bool = False        # 新しく作る（作成許可「はい」）
    display_name: str = ""          # freee の決算書表示名（科目名と違うときだけ。参考）

    @property
    def decided(self) -> bool:
        return bool(self.target)

    @property
    def label(self) -> str:
        base = f"{self.source}／{self.source_sub}" if self.source_sub else self.source
        return f"{base}（決算書表示名: {self.display_name}）" if self.display_name else base


def _rows(sheet_text: str) -> list[list[str]]:
    return list(csv.reader(io.StringIO(sheet_text.lstrip("﻿"))))


def read_rows(sheet_text: str) -> list[SheetRow]:
    rows = _rows(sheet_text)
    result = []
    for index, row in enumerate(rows[1:]):
        if not any(cell.strip() for cell in row):
            continue
        row = row + [""] * (DISPLAY + 1 - len(row))
        candidates = tuple(value.strip() for value in (row[3], row[5], row[7]) if value.strip())
        result.append(SheetRow(
            index, row[0], row[1], row[2], candidates, row[TARGET].strip(), row[KEEP].strip() == YES,
            row[ALLOW_NEW].strip() == YES, row[DISPLAY].strip(),
        ))
    return result


@dataclass(frozen=True)
class Choice:
    target: str = ""         # 変換先の科目一覧にある科目（空欄 = 未確定）
    keep_name: bool = False  # 元の科目名を摘要に残す
    create_new: bool = False  # 変換先で新しく作る（freee だけ）


def new_account_name(source: str) -> str:
    """「7399 社長車両費」→「社長車両費」（新しく作るときの名前）."""
    return re.sub(r"^\d+\s+", "", source).strip()


def apply_choices(
    sheet_text: str, choices: Mapping[int, Choice], target_accounts: Sequence[str], *, allow_new: bool = False,
) -> str:
    """画面で選んだ内容をシートに書き戻す（行番号 → Choice）。空の選択はその行を未確定（空欄）に戻す."""
    known = set(target_accounts)
    rows = _rows(sheet_text)
    header, body = rows[0], rows[1:]
    for index, choice in choices.items():
        if not 0 <= index < len(body):
            raise ValueError(f"シートに {index + 1} 行目がありません。")
        row = body[index] + [""] * (KEEP + 1 - len(body[index]))
        if choice.create_new:
            if not allow_new:
                raise ValueError("この変換先では、一覧にない科目を新しく作れません。")
            target, new = new_account_name(row[0]), YES
        else:
            target, new = choice.target.strip(), ""
            if target and target not in known:
                raise ValueError(f"「{target}」は変換先の科目一覧にありません。")
        row[TARGET] = target
        row[TARGET_SUB] = row[TARGET_SUB] if target and not choice.create_new else ""
        row[ALLOW_NEW] = new
        # 元の名前を残すのは、別の名前の科目にまとめたときだけ（同じ名前なら摘要に何も足さない）
        # JDL の科目は「9251 雑収入」のようにコードつきなので、コード（と補助の「-0001」）を外した名前で比べる
        merged = (bool(target) and not choice.create_new
                  and new_account_name(target.split(" ", 1)[-1] if re.match(r"^\d+(-\d+)? ", target) else target)
                  != new_account_name(row[0]))
        row[KEEP] = YES if (merged and choice.keep_name) else ""
        body[index] = row
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\r\n").writerows([header, *body])
    return "\ufeff" + buffer.getvalue()


def tax_usage(entries: Iterable) -> dict[tuple[str, str], str]:
    """元の科目（補助）ごとに使われている税区分（「課税仕入 10%×3、対象外×1」）。科目を選んでも税区分は変わらない."""
    usage: dict[tuple[str, str], Counter] = {}
    for entry in entries:
        for line in entry.lines:
            key = (line.account or "", line.sub_account or "")
            raw = line.tax_info.category if line.tax_info and line.tax_info.category else ""
            parts = [part.replace("\u3000", "").strip() for part in raw.split("｜")]
            category = " ".join(part for part in parts if part) or "なし"
            usage.setdefault(key, Counter())[category] += 1
    return {key: "、".join(f"{name}×{n}" for name, n in counter.most_common()) for key, counter in usage.items()}
