"""質問カードに「その科目（税区分）を使う仕訳」を出すための読み取り（MF の仕訳帳 CSV・2026-12-11）.

読むだけ。判定・保存・出力はしない。最初の数件と総件数だけを返し、摘要は画面に出すためだけに渡す
（どこにも書かない）。並びはファイルの順のまま。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import MoneyForwardInputAdapter
from accounting_converter.domain.journal import Side

from .mf_jdl_ready_only import _accounts, _input_profile, _records, _rows_of, _transaction_number

DEBIT, CREDIT, BOTH = "借方", "貸方", "借方・貸方"
DEFAULT_LIMIT = 3


@dataclass(frozen=True)
class JournalRow:
    number: str            # MF の取引No
    date: str              # YYYY/MM/DD（MF の表記のまま）
    side: str              # その科目（税区分）が出てくる側: 借方 / 貸方 / 借方・貸方
    debit_accounts: str
    credit_accounts: str
    amount: Decimal        # その科目（税区分）の行の金額の合計
    description: str       # 表示だけ（保存しない）


@dataclass(frozen=True)
class JournalsFor:
    total: int                     # 当てはまる仕訳の数（行ではなく仕訳）
    rows: tuple[JournalRow, ...]   # 最初の limit 件

    @property
    def more(self) -> int:
        return max(0, self.total - len(self.rows))


def _lookup(source: Path, matches, limit: int) -> JournalsFor:
    if limit < 0:
        raise ValueError("limit は0以上です。")
    source = Path(source)
    entries = tuple(MoneyForwardInputAdapter().read(source, _input_profile()))
    records = _records(source)
    total, rows = 0, []
    for entry in entries:
        hits = [line for line in entry.lines if matches(line)]
        if not hits:
            continue
        total += 1
        if len(rows) >= limit:
            continue
        sides = {line.side for line in hits}
        side = BOTH if len(sides) == 2 else DEBIT if Side.DEBIT in sides else CREDIT
        rows.append(JournalRow(
            number=_transaction_number(records, _rows_of(entry)),
            date=entry.date.strftime("%Y/%m/%d"),
            side=side,
            debit_accounts=_accounts(entry, Side.DEBIT),
            credit_accounts=_accounts(entry, Side.CREDIT),
            amount=sum((line.amount for line in hits), Decimal(0)),
            description=entry.description or "",
        ))
    return JournalsFor(total, tuple(rows))


def journals_for_account(source: Path, account: str, *, limit: int = DEFAULT_LIMIT) -> JournalsFor:
    """MF の科目名（補助は問わない）を使う仕訳. 名前は完全一致だけ（似た名前は拾わない）."""
    return _lookup(source, lambda line: line.account == account, limit)


def journals_for_tax_category(source: Path, category: str, *, limit: int = DEFAULT_LIMIT) -> JournalsFor:
    """MF の税区分名を使う仕訳. 名前は完全一致だけ."""
    return _lookup(
        source, lambda line: bool(line.tax_info) and line.tax_info.category == category, limit)
