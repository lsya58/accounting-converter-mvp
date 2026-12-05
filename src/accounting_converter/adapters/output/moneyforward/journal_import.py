"""MF クラウド会計「仕訳帳インポート」用 CSV の書き出し（PROBE_ONLY）.

What the real MF target did (tests/evidence/mf_target_import_t1, 2026-12-05,
company: 税抜（内税）・端数 売上/仕入とも切り捨て・割戻し):
- the import mapping has NO tax-amount field: MF computes the tax itself from
  the tax-inclusive amount with the company's rounding (1,099 -> 99,
  1,079 at 8% -> 79). A source tax amount can therefore not be carried; this
  writer passes a taxed line only when MF's own result equals the source tax
  amount (otherwise the books would change silently) -> `MF_TAX_WOULD_CHANGE`;
- the rounding was observed only for 切り捨て. Any other declared rounding stops;
- 摘要 over 200 characters was cut to 200 without a warning -> stop;
- 決算整理仕訳 was moved to the fiscal year end -> stop;
- 取引No: rows with the same number form one journal (T05), kept as given;
- a blank インボイス on a purchase became 適格 (O3); names come only from
  `domain.canonical_tax` entries imported into the real MF.

Not observed yet and therefore stopped: 補助科目, 部門, 取引先, amounts that are
not positive integers. A run writes nothing unless every journal is READY.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Mapping, Sequence

from accounting_converter.adapters.output.freee.generic_import import (
    SOURCE_TAX_CALCULATION_KEY,
    AccountKey,
    FreeeAccount as TargetAccountChoice,
)
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry, JournalLine
from accounting_converter.domain.journal_rows import LINE_COUNTERPARTY_KEY, journal_physical_rows
from accounting_converter.domain.source_information import ENTRY_CLOSING_ADJUSTMENT_KEY

_SIDE = ("勘定科目", "補助科目", "部門", "取引先", "税区分", "インボイス", "金額(円)", "税額")
HEADER: tuple[str, ...] = (
    ("取引No", "取引日")
    + tuple("借方" + name for name in _SIDE)
    + tuple("貸方" + name for name in _SIDE)
    + ("摘要", "仕訳メモ", "タグ", "MF仕訳タイプ", "決算整理仕訳", "作成日時", "作成者", "最終更新日時", "最終更新者")
)
DESCRIPTION_LIMIT = 200
OBSERVED_ROUNDINGS = ("切り捨て",)


@dataclass
class MfEntryPlan:
    entry_id: str
    rows: list[list[str]] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.blockers


class MfJournalImportError(RuntimeError):
    pass


def mf_computed_tax(amount: int, rate: str, rounding: str) -> int:
    """Tax MF derives from a tax-inclusive amount (per line, observed for 切り捨て)."""
    if rounding not in OBSERVED_ROUNDINGS:
        raise MfJournalImportError(f"MF rounding {rounding!r} is not observed")
    r = Decimal(rate)
    return int((Decimal(amount) * r / (Decimal(100) + r)).to_integral_value(rounding=ROUND_FLOOR))


def _integer(value: Decimal | None) -> int | None:
    if value is None or value != value.to_integral_value():
        return None
    return int(value)


def _side(
    line: JournalLine | None,
    source_vendor: str,
    accounts: Mapping[AccountKey, TargetAccountChoice],
    rounding: str,
    blockers: list[str],
) -> list[str]:
    empty = [""] * len(_SIDE)
    if line is None:
        return empty
    target = accounts.get((line.account or "", line.sub_account or None))
    if target is None:
        blockers.append(f"HUMAN:ACCOUNT_MAPPING:{line.account}/{line.sub_account or ''}")
        return empty
    if target.sub_account:
        blockers.append("SYSTEM_EVIDENCE:MF_SUBACCOUNT_UNVERIFIED")
    if line.department:
        blockers.append("SYSTEM_EVIDENCE:MF_DEPARTMENT_UNVERIFIED")
    if line.metadata.get(LINE_COUNTERPARTY_KEY):
        blockers.append("SYSTEM_EVIDENCE:MF_COUNTERPARTY_UNVERIFIED")
    amount = _integer(line.amount)
    if amount is None or amount <= 0:
        blockers.append("SYSTEM_EVIDENCE:MF_AMOUNT_NOT_POSITIVE_INTEGER")
        return empty
    tax = line.tax_info
    if tax is None or not tax.category:
        blockers.append("SYSTEM_EVIDENCE:SOURCE_TAX_BLANK")
        return empty
    calculation = (tax.metadata or {}).get(SOURCE_TAX_CALCULATION_KEY)
    if calculation not in (None, "", "内税"):
        blockers.append(f"SYSTEM_IMPLEMENTATION:SOURCE_NOT_TAX_INCLUSIVE:{calculation}")
        return empty
    entry = ct.translate(source_vendor, tax.category, ct.MF, tax.invoice_classification)
    if entry is None:
        blockers.append(f"SYSTEM_EVIDENCE:MF_TAX_NAME_UNVERIFIED:{tax.category}")
        return empty
    if not entry.tax.taxed:
        if tax.tax_amount not in (None, Decimal("0")):
            blockers.append("SYSTEM_EVIDENCE:TAX_AMOUNT_ON_UNTAXED_LINE")
            return empty
    else:
        source_tax = _integer(tax.tax_amount)
        if source_tax is None:
            blockers.append("SYSTEM_EVIDENCE:MF_TAX_AMOUNT_MISSING")
            return empty
        computed = mf_computed_tax(amount, entry.tax.rate or "0", rounding)
        if computed != source_tax:
            blockers.append(f"HUMAN:MF_TAX_WOULD_CHANGE:元{source_tax}円→MF{computed}円")
            return empty
    values = empty[:]
    values[0] = target.account
    values[4] = entry.name
    values[5] = entry.output_invoice
    values[6] = str(amount)
    return values


def plan_entries(
    entries: Sequence[JournalEntry],
    source_vendor: str,
    accounts: Mapping[AccountKey, TargetAccountChoice],
    *,
    rounding: str,
    first_transaction_number: int = 1,
) -> list[MfEntryPlan]:
    """`rounding` is the MF company's 端数処理 (売上・仕入とも) as the user read it on
    MF's 事業者 settings; only an observed value is accepted."""
    if rounding not in OBSERVED_ROUNDINGS:
        raise MfJournalImportError(
            f"MF の端数処理「{rounding}」はまだ実機で確認していません（確認済み: {'、'.join(OBSERVED_ROUNDINGS)}）"
        )
    plans: list[MfEntryPlan] = []
    for offset, entry in enumerate(entries):
        plan = MfEntryPlan(entry.id)
        plans.append(plan)
        if entry.metadata.get(ENTRY_CLOSING_ADJUSTMENT_KEY):
            plan.blockers.append("SYSTEM_EVIDENCE:MF_CLOSING_DATE_MOVES")
        if not entry.is_balanced():
            plan.blockers.append("SYSTEM_EVIDENCE:UNBALANCED")
        rows = journal_physical_rows(entry)
        if rows is None:
            plan.blockers.append("SYSTEM_IMPLEMENTATION:PHYSICAL_ROWS_MISSING")
            continue
        number = str(first_transaction_number + offset)
        for row in rows:
            if len(row.description) > DESCRIPTION_LIMIT:
                plan.blockers.append("HUMAN:MF_DESCRIPTION_TOO_LONG")
            if "\n" in row.description or "\r" in row.description:
                # MF rejects the WHOLE file when a quoted 摘要 holds a line break
                # (「【n行目前後】にて、データファイルの読み込みに失敗しました」, 2026-12-05).
                plan.blockers.append("HUMAN:MF_DESCRIPTION_NEWLINE")
            debit = _side(row.debit, source_vendor, accounts, rounding, plan.blockers)
            credit = _side(row.credit, source_vendor, accounts, rounding, plan.blockers)
            plan.rows.append(
                [number, entry.date.strftime("%Y/%m/%d")] + debit + credit + [row.description] + [""] * 8
            )
        plan.blockers = list(dict.fromkeys(plan.blockers))
        if plan.blockers:
            plan.rows = []
    return plans


def render(plans: Sequence[MfEntryPlan]) -> str:
    blocked = [plan.entry_id for plan in plans if not plan.ready]
    if blocked:
        raise MfJournalImportError(f"{len(blocked)} journal(s) are not READY; nothing is written")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(HEADER)
    for plan in plans:
        writer.writerows(plan.rows)
    return buffer.getvalue()


def write(plans: Sequence[MfEntryPlan], destination: Path) -> None:
    if destination.exists():
        raise MfJournalImportError(f"refusing to overwrite {destination}")
    destination.write_text(render(plans), encoding="utf-8", newline="")
