"""手作業が減った件数の記録（このPCの中だけ）.

取込用ファイルを保存できたときに「手で入力せずに済んだ仕訳の数」を1行ずつ記録し、累計を出す。
時間は目安で、計算のもと（1仕訳あたりの秒数）を必ず一緒に表示する。

- 記録するのは日付・変換の種類・仕訳数・行数だけ。顧問先名・金額・科目は記録しない。
- 置き場所は %LOCALAPPDATA%\\AccountingConverter\\作業の記録.csv。どこにも送らない。
- 記録に失敗しても変換結果には影響しない（呼び出し側は例外を握りつぶしてよい）。
"""
from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FILE_NAME = "作業の記録.csv"
HEADER = ("日付", "変換", "仕訳数", "行数")
SECONDS_PER_JOURNAL = 30  # 目安: 1仕訳を手で入力するのにかかる時間（表示のときに必ず添える）


def default_log_path() -> Path:
    for key in ("LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(key)
        if value:
            return Path(value) / "AccountingConverter" / FILE_NAME
    return Path.home() / ".local" / "share" / "accounting-converter" / FILE_NAME


def _minutes(journals: int) -> int:
    return round(journals * SECONDS_PER_JOURNAL / 60)


def _duration(journals: int) -> str:
    minutes = _minutes(journals)
    if minutes >= 120:
        return f"約{minutes / 60:.1f}時間"
    return f"約{max(minutes, 1) if journals else 0}分"


@dataclass(frozen=True)
class Totals:
    journals: int
    this_month: int
    runs: int


class WorkLog:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path if path is not None else default_log_path()

    def record(self, route: str, journals: int, lines: int = 0, *, today: date | None = None) -> None:
        if journals <= 0:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists()
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")
        if new:
            writer.writerow(HEADER)
        writer.writerow(((today or date.today()).isoformat(), route, journals, lines))
        with self.path.open("a", encoding="utf-8", newline="") as handle:
            handle.write(("﻿" if new else "") + buffer.getvalue())

    def totals(self, *, today: date | None = None) -> Totals:
        if not self.path.is_file():
            return Totals(0, 0, 0)
        month = (today or date.today()).isoformat()[:7]
        total = this_month = runs = 0
        rows = csv.reader(io.StringIO(self.path.read_text(encoding="utf-8-sig")))
        next(rows, None)
        for row in rows:
            try:
                count = int(row[2])
            except (IndexError, ValueError):
                continue  # 壊れた行は数えない
            total += count
            runs += 1
            if row[0].startswith(month):
                this_month += count
        return Totals(total, this_month, runs)


def saved_message(journals: int, totals: Totals) -> str:
    """変換が終わったときの1〜2行（会計の言葉だけ）."""
    if journals <= 0:
        return ""
    lines = [f"手で入力せずに済んだ仕訳: {journals:,}件（{_duration(journals)}の目安）"]
    if totals.runs > 1:
        lines.append(
            f"今月の合計 {totals.this_month:,}件（{_duration(totals.this_month)}）・"
            f"これまでの合計 {totals.journals:,}件（{_duration(totals.journals)}）"
        )
    lines.append(f"※ 時間は1仕訳{SECONDS_PER_JOURNAL}秒で計算した目安です。")
    return "\n".join(lines)


def record_and_message(route: str, journals: int, lines: int = 0, log: WorkLog | None = None) -> str:
    """記録して、表示する文を返す。記録できなくても今回の件数だけは返す（変換結果には影響しない）."""
    log = log or WorkLog()
    try:
        log.record(route, journals, lines)
        totals = log.totals()
    except OSError:
        totals = Totals(journals, journals, 1)
    return saved_message(journals, totals)
