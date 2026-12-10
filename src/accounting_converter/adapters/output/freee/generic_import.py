"""freee 会計「他社会計ソフト仕訳のインポート」用 CSV の試作（PROBE_ONLY）.

What the real freee target did (tests/evidence/freee_target_import_t1, 2026-12-05):
- with 税額の扱い「内税・税額自動計算なし」or「…あり」, a written tax amount is
  kept as is (本体 = 金額 - 税額), a blank tax amount on a taxable line becomes 0
  -> this writer ALWAYS writes the tax amount of a taxed line and stops when the
  source has none;
- 税区分 names must match exactly (full-width （軽）) -> names come only from
  `domain.canonical_tax` entries observed on the real import;
- 伝票番号 goes to 管理番号; lines with the same 伝票番号 form one journal.

Everything not observed yet stops the journal (fail-closed): departments,
取引先, 決算整理, negative amounts, descriptions over 1,024 chars, unmapped
accounts. A run writes nothing unless every journal is READY.

This is not a production direction (`ConversionDirectionStage`): it is for
probes on the freee test 事業所 until a real round trip passes.
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Mapping, Sequence

from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry, JournalLine
from accounting_converter.domain.journal_rows import LINE_COUNTERPARTY_KEY, journal_physical_rows
from accounting_converter.domain.source_information import ENTRY_CLOSING_ADJUSTMENT_KEY

_SIDE = (
    "勘定科目", "科目コード", "補助科目", "取引先", "取引先コード", "部門", "品目", "メモタグ",
    "セグメント1", "セグメント2", "セグメント3", "金額", "税区分", "税額",
)
HEADER: tuple[str, ...] = (
    ("[表題行]", "日付", "伝票番号", "決算整理仕訳")
    + tuple("借方" + name for name in _SIDE)
    + tuple("貸方" + name for name in _SIDE)
    + ("摘要",)
)
DESCRIPTION_LIMIT = 1024

AccountKey = tuple[str, str | None]  # (source account, source sub-account)


@dataclass(frozen=True)
class FreeeAccount:
    account: str
    sub_account: str | None = None


@dataclass
class FreeeEntryPlan:
    entry_id: str
    rows: list[list[str]] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.blockers


class FreeeGenericImportError(RuntimeError):
    pass


# Source 税計算区分 (Yayoi 仕訳日記帳 writes it per line). Same string as
# adapters.input.yayoi.journal_report_parser.YAYOI_TAX_CALCULATION_KEY.
SOURCE_TAX_CALCULATION_KEY = "yayoi_tax_calculation"


def _integer(value: Decimal | None) -> int | None:
    if value is None or value != value.to_integral_value():
        return None
    return int(value)


def _side(
    line: JournalLine | None,
    source_vendor: str,
    accounts: Mapping[AccountKey, FreeeAccount],
    blockers: list[str],
) -> list[str]:
    empty = [""] * len(_SIDE)
    if line is None:
        return empty
    target = accounts.get((line.account or "", line.sub_account or None))
    if target is None:
        blockers.append(f"HUMAN:ACCOUNT_MAPPING:{line.account}/{line.sub_account or ''}")
        return empty
    if line.department:
        blockers.append("SYSTEM_EVIDENCE:FREEE_DEPARTMENT_UNVERIFIED")
    if line.metadata.get(LINE_COUNTERPARTY_KEY):
        blockers.append("SYSTEM_EVIDENCE:FREEE_COUNTERPARTY_UNVERIFIED")
    amount = _integer(line.amount)
    if amount is None or amount <= 0:
        blockers.append("SYSTEM_EVIDENCE:FREEE_AMOUNT_NOT_POSITIVE_INTEGER")
        return empty
    tax = line.tax_info
    if tax is None or not tax.category:
        # A blank source 税区分 is not read as 対象外 (fail-closed).
        blockers.append("SYSTEM_EVIDENCE:FREEE_SOURCE_TAX_BLANK")
        return empty
    calculation = (tax.metadata or {}).get(SOURCE_TAX_CALCULATION_KEY)
    if calculation not in (None, "", "内税"):
        # The writer states 内税 amounts; a source line marked 外税/別記 has a
        # tax-exclusive amount and would be imported with the wrong total.
        blockers.append(f"SYSTEM_IMPLEMENTATION:FREEE_SOURCE_NOT_TAX_INCLUSIVE:{calculation}")
        return empty
    entry = ct.translate(source_vendor, tax.category, ct.FREEE, tax.invoice_classification)
    if entry is None:
        blockers.append(f"SYSTEM_EVIDENCE:FREEE_TAX_NAME_UNVERIFIED:{tax.category}")
        return empty
    if not entry.tax.taxed and tax.tax_amount not in (None, Decimal("0")):
        # A tax amount on a line whose 税区分 carries no tax would be dropped silently.
        blockers.append("SYSTEM_EVIDENCE:TAX_AMOUNT_ON_UNTAXED_LINE")
        return empty
    tax_text = ""
    if entry.tax.taxed:
        tax_amount = _integer(tax.tax_amount)
        if tax_amount is None:
            blockers.append("SYSTEM_EVIDENCE:FREEE_TAX_AMOUNT_MISSING")
            return empty
        if tax_amount < 0 or tax_amount >= amount:
            blockers.append("SYSTEM_EVIDENCE:FREEE_TAX_AMOUNT_OUT_OF_RANGE")
            return empty
        if ct.transitional_full_tax(source_vendor, entry.tax):
            # 元は 10% の全額、freee の（控80）（控70）は控除できる額。そのまま写すと税額の意味が変わる
            blockers.append(f"SYSTEM_EVIDENCE:TRANSITIONAL_TAX_MEANING_DIFFERS:{tax.category}")
            return empty
        tax_text = str(tax_amount)
    values = empty[:]
    values[0] = target.account
    values[2] = target.sub_account or ""
    values[11] = str(amount)
    values[12] = entry.name
    values[13] = tax_text
    return values


def plan_entries(
    entries: Sequence[JournalEntry],
    source_vendor: str,
    accounts: Mapping[AccountKey, FreeeAccount],
    *,
    amounts_include_tax: bool,
    first_voucher_number: int = 1,
) -> list[FreeeEntryPlan]:
    """`amounts_include_tax` is the caller's statement, per source format, that
    line amounts are tax-inclusive (freee 内税). False stops every journal."""
    plans: list[FreeeEntryPlan] = []
    for offset, entry in enumerate(entries):
        plan = FreeeEntryPlan(entry.id)
        plans.append(plan)
        if not amounts_include_tax:
            plan.blockers.append("SYSTEM_IMPLEMENTATION:FREEE_TAX_EXCLUSIVE_AMOUNTS")
        if entry.metadata.get(ENTRY_CLOSING_ADJUSTMENT_KEY):
            plan.blockers.append("SYSTEM_EVIDENCE:FREEE_CLOSING_UNVERIFIED")
        if not entry.is_balanced():
            plan.blockers.append("SYSTEM_EVIDENCE:UNBALANCED")
        rows = journal_physical_rows(entry)
        if rows is None:
            plan.blockers.append("SYSTEM_IMPLEMENTATION:PHYSICAL_ROWS_MISSING")
            continue
        voucher = str(first_voucher_number + offset)
        for row in rows:
            if len(row.description) > DESCRIPTION_LIMIT:
                plan.blockers.append("HUMAN:DESCRIPTION_TOO_LONG")
            if "\n" in row.description or "\r" in row.description:
                # freee drops a line break inside the text silently (2026-12-05 probe U-C04).
                plan.blockers.append("HUMAN:FREEE_DESCRIPTION_NEWLINE")
            debit = _side(row.debit, source_vendor, accounts, plan.blockers)
            credit = _side(row.credit, source_vendor, accounts, plan.blockers)
            plan.rows.append(
                ["[明細行]", entry.date.strftime("%Y/%m/%d"), voucher, ""] + debit + credit + [row.description]
            )
        plan.blockers = list(dict.fromkeys(plan.blockers))
        if plan.blockers:
            plan.rows = []
    return plans


def render(plans: Sequence[FreeeEntryPlan]) -> str:
    blocked = [plan.entry_id for plan in plans if not plan.ready]
    if blocked:
        raise FreeeGenericImportError(f"{len(blocked)} journal(s) are not READY; nothing is written")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(HEADER)
    for plan in plans:
        writer.writerows(plan.rows)
    return buffer.getvalue()


def write(plans: Sequence[FreeeEntryPlan], destination: Path) -> None:
    if destination.exists():
        raise FreeeGenericImportError(f"refusing to overwrite {destination}")
    text = render(plans)
    destination.write_text(text, encoding="utf-8", newline="")
