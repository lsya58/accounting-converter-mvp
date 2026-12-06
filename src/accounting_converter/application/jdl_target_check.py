"""JDL への取込の確認: 送った取込用CSV（30列）と、取込後に JDL から書き出した仕訳データ（30列）を突き合わせる.

比べるもの（仕訳ごと、行の順に）: 日付、各行の 借方・貸方の 科目コード・補助コード・課区・税区・税入力方法・金額・消費税、摘要。
科目の名称・伝番は比べない（送るときはコードだけ書き、JDL が付番する）。順序は問わず、同じ内容の仕訳の数で比べる。
一致しなければ何も書き換えず、違いを日本語で返す。
"""
from __future__ import annotations

import csv
import io
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

_SIDE = (3, 6, 8, 9, 10, 11, 12)  # 科目, 補助, 課区, 税区, 税入力方法, 金額, 消費税（0始まり）
_STARTS = {"1111", "1110"}


@dataclass(frozen=True)
class JdlTargetCheck:
    sent: int
    found: int
    missing: tuple[str, ...]
    extra: tuple[str, ...]
    problems: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not (self.missing or self.extra or self.problems) and self.sent == self.found

    def text(self) -> str:
        lines = [f"JDL への取込の確認: 送った仕訳 {self.sent} 件、JDL の書き出しで見つかった仕訳 {self.found} 件"]
        lines.append("  結果: 一致" if self.passed else "  結果: 不一致（何も書き換えていません）")
        for title, items in (("JDL に見つからない仕訳", self.missing), ("送っていないのに JDL にある仕訳", self.extra),
                             ("読み取りの問題", self.problems)):
            for item in items[:20]:
                lines.append(f"  {title}: {item}")
        return "\n".join(lines) + "\n"


def _normalize(value: str) -> str:
    value = value.strip()
    if value.isdigit():
        # 空欄の補助・消費税は JDL が 0 で書き出す。補助コードの先頭の0は省いて書き出す（0169→169、
        # jdl_real_evidence_log.md 2026-11-07）。数字だけの欄は数として比べる
        return str(int(value)) if int(value) else ""
    return value


def _row_key(row: list[str]) -> tuple:
    debit = tuple(_normalize(row[i]) for i in _SIDE)
    credit = tuple(_normalize(row[i + 10]) for i in _SIDE)
    return (debit, credit, row[23].rstrip())


def journals(path: Path) -> tuple[list[tuple], list[str]]:
    problems: list[str] = []
    try:
        text = path.read_bytes().decode("cp932")
    except UnicodeDecodeError:
        return [], [f"{path.name}: Shift_JIS で読めません"]
    rows = [row for row in csv.reader(io.StringIO(text)) if any(cell.strip() for cell in row)]
    # JDL の書き出しは先頭に「// 会社コード 会社名…」「// 出力期間…」のコメント行と見出し（//識別フラグ…）が付く
    rows = [row for row in rows if not row[0].lstrip().startswith("//")]
    result: list[tuple] = []
    current: list[tuple] | None = None
    day = ""
    for number, row in enumerate(rows, 2):
        if len(row) != 30:
            problems.append(f"{path.name} {number}行目: 列が30ではありません（{len(row)}）")
            continue
        if row[0] in _STARTS:
            if current is not None:
                problems.append(f"{path.name} {number}行目: 前の伝票が閉じていません")
            current, day = [], row[2]
        if current is None:
            problems.append(f"{path.name} {number}行目: 伝票の始まりがありません")
            continue
        current.append(_row_key(row))
        if row[0] in ("1111", "1101"):
            result.append((day, tuple(current)))
            current = None
    if current is not None:
        problems.append(f"{path.name}: 最後の伝票が閉じていません")
    return result, problems


def _label(key: tuple) -> str:
    day, rows = key
    debit, credit, description = rows[0]
    return f"{day} 借方{debit[0] or '-'} {debit[5] or credit[5]}円 摘要「{description}」"


def check(sent_path: Path, reexport_path: Path) -> JdlTargetCheck:
    sent, sent_problems = journals(sent_path)
    back, back_problems = journals(reexport_path)
    sent_keys, back_keys = Counter(sent), Counter(back)
    missing = tuple(_label(key) for key in (sent_keys - back_keys).elements())
    extra = tuple(_label(key) for key in (back_keys - sent_keys).elements())
    return JdlTargetCheck(len(sent), len(back), missing, extra, tuple(sent_problems + back_problems))
