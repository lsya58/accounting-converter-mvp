"""弥生への取込の確認: 送った取込ファイル（弥生インポート形式）と、取込後に弥生から書き出した
仕訳日記帳（汎用形式）、または弥生会計 Next の「エクスポート → 弥生製品（デスクトップソフト）」の
仕訳データ（弥生インポート形式・25列、クラウド向けは27列。2026-12-10 実機で観測）を突き合わせる.
取引先名（27列の後ろ2列）は比べない（Next は補助科目から取引先を自動で付けるため）。

比べるもの（仕訳ごと）: 日付、各行の 貸借・勘定科目・補助科目・金額・税額・税の意味（canonical_tax）、摘要。
伝票番号は比べない（弥生は付番方法によって振り直す）。順序は問わず、同じ内容の仕訳の数で比べる。
一致しなければ何も書き換えず、違いを日本語で返す。
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from accounting_converter.adapters.input.yayoi.import_format_parser import YayoiImportFormatParser
from accounting_converter.application.yayoi_sources import REPORT, detect_format
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry
from accounting_converter.domain.journal_rows import journal_physical_rows


@dataclass(frozen=True)
class YayoiTargetCheck:
    sent: int
    found: int
    missing: tuple[str, ...]
    extra: tuple[str, ...]
    problems: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not (self.missing or self.extra or self.problems) and self.sent == self.found

    def text(self) -> str:
        lines = [f"弥生への取込の確認: 送った仕訳 {self.sent} 件、弥生の書き出しで見つかった仕訳 {self.found} 件"]
        lines.append("  結果: 一致" if self.passed else "  結果: 不一致（何も書き換えていません）")
        for title, items in (("弥生に見つからない仕訳", self.missing), ("送っていないのに弥生にある仕訳", self.extra),
                             ("読み取りの問題", self.problems)):
            for item in items[:20]:
                lines.append(f"  {title}: {item}")
        return "\n".join(lines) + "\n"


def _tax_code(vendor: str, line) -> str:
    tax = line.tax_info
    if tax is None or not tax.category:
        return "（税区分なし）"
    entry = ct.lookup(vendor, tax.category, tax.invoice_classification)
    return entry.tax.code if entry else f"（未知の税区分 {tax.category}）"


def _key(entry: JournalEntry, vendor: str) -> tuple:
    rows = journal_physical_rows(entry)
    lines = []
    for line in entry.lines:
        tax_amount = line.tax_info.tax_amount if line.tax_info and line.tax_info.tax_amount is not None else 0
        lines.append((line.side.value, line.account or "", line.sub_account or "", str(line.amount),
                      str(tax_amount), _tax_code(vendor, line)))
    descriptions = tuple(row.description for row in rows) if rows is not None else (entry.description or "",)
    return (entry.date.isoformat(), tuple(sorted(lines)), descriptions)


def _label(key: tuple) -> str:
    day, lines, descriptions = key
    first = lines[0] if lines else ("", "", "", "", "", "")
    return f"{day} {first[1]} {first[3]}円 摘要「{descriptions[0] if descriptions else ''}」"


def check(sent_path: Path, reexport_path: Path) -> YayoiTargetCheck:
    problems: list[str] = []
    sent = YayoiImportFormatParser().diagnose(sent_path)
    if not sent.ok:
        problems.append("送った取込ファイルを読めません: " + "、".join(sent.issues))
    sent_keys = Counter(_key(entry, ct.YAYOI_IMPORT) for entry in sent.entries)
    source_format = detect_format(reexport_path)
    if source_format is REPORT:
        back = source_format.diagnose(reexport_path)
        if not back.ok:
            problems.append("弥生の書き出しを読めません: " + "、".join(dict.fromkeys(back.issue_codes)))
        back_keys = Counter(_key(entry, ct.YAYOI) for entry in back.entries)
    else:
        # 弥生会計 Next の書き出し（弥生インポート形式）。送ったファイルと同じ読み方・同じ税区分名で比べる
        back = YayoiImportFormatParser().diagnose(reexport_path)
        if not back.ok:
            problems.append(
                "弥生の書き出しを読めません: "
                + "、".join(back.issues)
            )
        back_keys = Counter(_key(entry, ct.YAYOI_IMPORT) for entry in back.entries)
    missing = tuple(_label(key) for key in (sent_keys - back_keys).elements())
    extra = tuple(_label(key) for key in (back_keys - sent_keys).elements())
    return YayoiTargetCheck(len(sent.entries), len(back.entries), missing, extra, tuple(problems))
