"""MF の CSV出力に混ざる「開始残高の仕訳」かもしれない仕訳を見つける（止めるだけ。勝手に除かない）.

MF の仕訳帳「CSV出力」では、開始残高の仕訳（開始仕訳）が普通の仕訳と同じ形で出て、種類の印がない
（tests/evidence/mf_simplified_source_t1、PR 124 §8）。そのまま JDL に取り込むと、JDL に入っている期首残高と
二重になるおそれがある。今の会社設定には期首日がなく、CSV には科目の貸借対照表／損益の区分もないため、
次の4つをすべて満たす仕訳を「かもしれない」とする（全体レビューと合意した案 A、2026-12-08）:

1. 日付が月の1日
2. その日付がファイルの中でいちばん早い日付
3. 全行の税区分が、借方・貸方とも「対象外」か空欄
4. 全行の摘要が空欄

見つかったら止め、事務所が「この仕訳をそのまま取り込む（期首残高と二重にならないことを確かめた）」と
その回だけ選んだときに限り先へ進む。どの仕訳を除くかは事務所が決める。

見つけられない場合（制限事項に書く）: 期首が月の1日でない会社、開始仕訳に摘要や税区分が入っている場合。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Sequence

from accounting_converter.domain.journal import JournalEntry

NO_TAX = frozenset({"", "対象外"})

ACKNOWLEDGE_TEXT = "この仕訳をそのまま取り込みます（JDL の期首残高と二重にならないことを確かめました）"


@dataclass(frozen=True)
class OpeningBalanceCandidate:
    date: str  # ISO
    transaction_number: str
    row_count: int
    debit_total: Decimal

    def label(self) -> str:
        return (f"{self.date} 取引No {self.transaction_number}（{self.row_count}行・"
                f"借方合計 {self.debit_total:,.0f}円）")


def _row_count(entry: JournalEntry) -> int:
    rows = entry.metadata.get("physical_row_numbers")
    return len(rows) if rows else len(entry.lines)


def _looks_like_opening(entry: JournalEntry) -> bool:
    if entry.metadata.get("moneyforward_descriptions"):
        return False
    for line in entry.lines:
        if str(line.metadata.get("journal_row_description") or "").strip():
            return False
        category = (line.tax_info.category if line.tax_info else None) or ""
        if category.strip() not in NO_TAX:
            return False
    return True


def find_opening_balance_candidates(entries: Sequence[JournalEntry] | Iterable[JournalEntry]) -> tuple[OpeningBalanceCandidate, ...]:
    entries = tuple(entries)
    if not entries:
        return ()
    first = min(entry.date for entry in entries)
    if first.day != 1:
        return ()
    return tuple(
        OpeningBalanceCandidate(
            date=entry.date.isoformat(),
            transaction_number=str(entry.source_reference.source_journal_id or ""),
            row_count=_row_count(entry),
            debit_total=entry.debit_total(),
        )
        for entry in entries
        if entry.date == first and _looks_like_opening(entry)
    )


def stop_reason(candidates: Sequence[OpeningBalanceCandidate]) -> str:
    listed = "、".join(candidate.label() for candidate in candidates[:5])
    more = f" ほか{len(candidates) - 5}件" if len(candidates) > 5 else ""
    return (
        f"開始残高の仕訳かもしれない仕訳があります（{listed}{more}）。"
        "期首の日付で、摘要も税区分もありません。JDL に期首残高を入れているなら、この仕訳を除いた CSV で"
        "取り込んでください。そのまま取り込むときは、「③ 取込ファイルを作る」の画面で「この仕訳をそのまま取り込みます」に"
        "チェックしてください（その回だけ有効です）。"
    )
