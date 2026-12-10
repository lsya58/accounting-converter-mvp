"""弥生会計「仕訳日記帳 → インポート」（弥生インポート形式・25列）の書き出し（PROBE_ONLY）.

根拠は今のところ弥生の公式サポートページだけ（実機の取込はまだ）:
- page_id=18545: 25列、識別フラグ 2000（伝票以外）/ 2110・2100・2101（複数行の伝票）、
  金額は税込、**税抜処理では税金額が必須で自動計算されない**、摘要は半角64桁を超えると切り捨て、
  部門はスタンダード・青色申告では取り込めない、タイプ 0=仕訳 3=振替伝票、調整 no
  （伝票No.は付番方法が手入力のときだけ反映。弥生自身の書き出しに合わせて全行に書く）
- page_id=18111: 税抜経理の税区分は「課税売上内10%」「課対仕入内10%適格」「…内軽減8%…」

そのため、この書き出しは `probe=True` のときだけ READY を出す（検証用の弥生データへの取込確認用）。
実機で取込・読み戻しが一致したら、canonical_tax の YAYOI_IMPORT を OBSERVED_IMPORT に上げ、probe を外す。

止めるもの（fail-closed）: 未確定の科目、部門、取引先、決算整理、摘要64桁超、課税行の税額なし・範囲外、
対象外の行の税額、税抜経理（内税）以外の会社、金額が正の整数でない行、貸借不一致。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import Decimal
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

COLUMN_COUNT = 25
DESCRIPTION_LIMIT_BYTES = 64  # 半角64桁（CP932 のバイト数）
ACCEPTED_ACCOUNTING = ("税抜経理",)
# 弥生の事業所の課税方式（利用者が確かめた値）。簡易課税では、事業区分のない「課税売上内10%」を送ると
# 弥生が事業所の既定の区分を黙って付ける（tests/evidence/yayoi_next_target_t4）。そのため簡易課税では、
# 利用者が選んだ主たる事業区分を税区分名に書く（課税売上内一10% など。T4 で取込・書き出しを確かめた形）。
GENERAL = "一般課税"
SIMPLIFIED = "簡易課税"
ACCEPTED_TAX_SYSTEMS = (GENERAL, SIMPLIFIED)
SIMPLIFIED_CATEGORIES = ("第一種", "第二種", "第三種", "第四種", "第五種", "第六種")
_CATEGORY_KANJI = {category: category[1] for category in SIMPLIFIED_CATEGORIES}


@dataclass
class YayoiEntryPlan:
    entry_id: str
    rows: list[list[str]] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.blockers


class YayoiImportFormatError(RuntimeError):
    pass


def _integer(value: Decimal | None) -> int | None:
    if value is None or value != value.to_integral_value():
        return None
    return int(value)


def _simplified_name(entry: ct.TaxNameEntry, category: str, blockers: list[str]) -> str | None:
    """簡易課税の事業所に書く税区分名。T4 で確かめた形（対象外・課税売上に区分・課対仕入内10%適格）だけ."""
    tax = entry.tax
    if tax == ct.OUT_OF_SCOPE or tax == ct.purchase("10"):
        return entry.name
    if tax.direction is ct.Direction.SALES and tax.taxability is ct.Taxability.TAXABLE:
        return entry.name.replace("課税売上内", "課税売上内" + _CATEGORY_KANJI[category], 1)
    blockers.append(f"SYSTEM_EVIDENCE:YAYOI_SIMPLIFIED_TAX_UNVERIFIED:{entry.name}")
    return None


def _side(
    line: JournalLine | None,
    source_vendor: str,
    accounts: Mapping[AccountKey, TargetAccountChoice],
    blockers: list[str],
    simplified_category: str | None = None,
) -> list[str]:
    """[勘定科目, 補助科目, 部門, 税区分, 金額, 税金額]"""
    empty = ["", "", "", "対象外", "0", "0"]
    if line is None:
        return empty
    target = accounts.get((line.account or "", line.sub_account or None))
    if target is None:
        blockers.append(f"HUMAN:ACCOUNT_MAPPING:{line.account}/{line.sub_account or ''}")
        return empty
    if line.department:
        blockers.append("SYSTEM_EVIDENCE:YAYOI_DEPARTMENT_UNVERIFIED")
    if line.metadata.get(LINE_COUNTERPARTY_KEY):
        blockers.append("SYSTEM_EVIDENCE:YAYOI_COUNTERPARTY_NO_COLUMN")
    amount = _integer(line.amount)
    if amount is None or amount <= 0:
        blockers.append("SYSTEM_EVIDENCE:YAYOI_AMOUNT_NOT_POSITIVE_INTEGER")
        return empty
    tax = line.tax_info
    if tax is None or not tax.category:
        blockers.append("SYSTEM_EVIDENCE:SOURCE_TAX_BLANK")
        return empty
    calculation = (tax.metadata or {}).get(SOURCE_TAX_CALCULATION_KEY)
    if calculation not in (None, "", "内税"):
        blockers.append(f"SYSTEM_IMPLEMENTATION:SOURCE_NOT_TAX_INCLUSIVE:{calculation}")
        return empty
    source = ct.lookup(source_vendor, tax.category, tax.invoice_classification)
    entry = ct.target_entry(ct.YAYOI_IMPORT, source.tax, ct.EvidenceLevel.PUBLIC_DOC) if source else None
    if entry is None:
        blockers.append(f"SYSTEM_EVIDENCE:YAYOI_TAX_NAME_UNVERIFIED:{tax.category}")
        return empty
    name: str | None = entry.name
    if simplified_category:
        name = _simplified_name(entry, simplified_category, blockers)
        if name is None:
            return empty
    tax_text = "0"
    if entry.tax.taxed:
        tax_amount = _integer(tax.tax_amount)
        if tax_amount is None:
            blockers.append("SYSTEM_EVIDENCE:YAYOI_TAX_AMOUNT_MISSING")
            return empty
        if tax_amount < 0 or tax_amount >= amount:
            blockers.append("SYSTEM_EVIDENCE:YAYOI_TAX_AMOUNT_OUT_OF_RANGE")
            return empty
        tax_text = str(tax_amount)
    elif tax.tax_amount not in (None, Decimal("0")):
        blockers.append("SYSTEM_EVIDENCE:TAX_AMOUNT_ON_UNTAXED_LINE")
        return empty
    return [target.account, target.sub_account or "", "", name, str(amount), tax_text]


def plan_entries(
    entries: Sequence[JournalEntry],
    source_vendor: str,
    accounts: Mapping[AccountKey, TargetAccountChoice],
    *,
    accounting: str,
    tax_system: str,
    simplified_category: str | None = None,
    probe: bool = False,
    first_voucher_number: int = 1,
) -> list[YayoiEntryPlan]:
    """`accounting`・`tax_system`: 弥生の事業所設定の経理方式・課税方式（利用者が確かめた値）。
    `simplified_category`: 簡易課税のときの主たる事業区分（利用者が選んだ値）。`probe`: 実機未確認を承知のうえの検証用出力."""
    if accounting not in ACCEPTED_ACCOUNTING:
        raise YayoiImportFormatError(
            f"弥生の経理方式「{accounting}」にはまだ対応していません（対応: {'、'.join(ACCEPTED_ACCOUNTING)}）"
        )
    if tax_system not in ACCEPTED_TAX_SYSTEMS:
        raise YayoiImportFormatError(
            f"弥生の事業所の課税方式を選んでください（対応: {'、'.join(ACCEPTED_TAX_SYSTEMS)}）"
        )
    if tax_system == SIMPLIFIED and simplified_category not in SIMPLIFIED_CATEGORIES:
        raise YayoiImportFormatError(
            "簡易課税の弥生の事業所に書くときは、主たる事業区分（第一種〜第六種）を選んでください。"
            "選ばないと、弥生が事業所の既定の区分を黙って付けます"
        )
    category = simplified_category if tax_system == SIMPLIFIED else None
    plans: list[YayoiEntryPlan] = []
    for offset, entry in enumerate(entries):
        plan = YayoiEntryPlan(entry.id)
        plans.append(plan)
        if not probe:
            plan.blockers.append("SYSTEM_EVIDENCE:YAYOI_TARGET_UNVERIFIED")
        if entry.metadata.get(ENTRY_CLOSING_ADJUSTMENT_KEY):
            plan.blockers.append("SYSTEM_EVIDENCE:YAYOI_CLOSING_UNVERIFIED")
        if not entry.is_balanced():
            plan.blockers.append("SYSTEM_EVIDENCE:UNBALANCED")
        rows = journal_physical_rows(entry)
        if rows is None:
            plan.blockers.append("SYSTEM_IMPLEMENTATION:PHYSICAL_ROWS_MISSING")
            continue
        date_text = entry.date.strftime("%Y/%m/%d")
        # 弥生自身の書き出し（実データで観測）と同じく、伝票No.と日付を全行に書く
        voucher = str(first_voucher_number + offset)
        multi = len(rows) > 1
        for index, row in enumerate(rows):
            try:
                width = len(row.description.encode("cp932"))
            except UnicodeEncodeError:
                plan.blockers.append("HUMAN:YAYOI_DESCRIPTION_NOT_SHIFT_JIS")
                width = 0
            if width > DESCRIPTION_LIMIT_BYTES:
                plan.blockers.append("HUMAN:YAYOI_DESCRIPTION_TOO_LONG")
            debit = _side(row.debit, source_vendor, accounts, plan.blockers, category)
            credit = _side(row.credit, source_vendor, accounts, plan.blockers, category)
            if not multi:
                flag, kind = "2000", "0"
            else:
                flag = "2110" if index == 0 else ("2101" if index == len(rows) - 1 else "2100")
                kind = "3"
            plan.rows.append(
                [flag, voucher, "", date_text] + debit[:5] + [debit[5]] + credit[:5] + [credit[5]]
                + [row.description, "", "", kind, "", "", "0", "0", "no"]
            )
        plan.blockers = list(dict.fromkeys(plan.blockers))
        if plan.blockers:
            plan.rows = []
    return plans


def render(plans: Sequence[YayoiEntryPlan]) -> str:
    blocked = [plan.entry_id for plan in plans if not plan.ready]
    if blocked:
        raise YayoiImportFormatError(f"{len(blocked)} journal(s) are not READY; nothing is written")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    for plan in plans:
        for row in plan.rows:
            assert len(row) == COLUMN_COUNT
        writer.writerows(plan.rows)
    return buffer.getvalue()


def write(plans: Sequence[YayoiEntryPlan], destination: Path) -> None:
    if destination.exists():
        raise YayoiImportFormatError(f"refusing to overwrite {destination}")
    destination.write_bytes(render(plans).encode("cp932"))
