"""弥生会計 Next の「エクスポート」（弥生インポート形式 25/27列）を変換元として読む.

読めるのは、一般課税・税抜（内税）の事業所の書き出しだけ（canonical_tax.YAYOI_NEXT）。
次のときはファイル全体を止める（一部だけの変換はしない）。実機の記録: tests/evidence/yayoi_next_target_t4。

- 税区分名に「込」がある: 税込の事業所の書き出しは税額がすべて 0 で、税額を運べない。
- 課税の行で税額が 0: 税込のときに税額を空欄で入れた行は、税抜に戻しても 0 のまま残る（黙って税額 0 を写さない）。

簡易課税の「…内一～六…」、返還の「…売返…」などはこの表にないので、変換先の書き出しで仕訳ごとに止まる。
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from accounting_converter.adapters.input.yayoi.import_format_parser import YayoiImportFormatParser
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry

TAX_INCLUDED_REASON = (
    "弥生会計 Next の税込の事業所の書き出しです（税区分名に「込」があります）。税込の書き出しは税額がすべて 0 なので、"
    "税額を運べません。Next の消費税設定が税抜（内税）の事業所から書き出したファイルを使ってください"
)
ZERO_TAX_REASON = (
    "課税の行なのに税額が 0 の仕訳があります（伝票No. {numbers}）。Next で消費税設定を税込から税抜に変えると、"
    "税額を空欄で入れた行が 0 のまま残ることがあります。Next でその仕訳の税額を確かめてから、書き出し直してください"
)


class YayoiNextSourceError(ValueError):
    """利用者に見せてよい日本語の理由を持つ."""


def _taxable(line) -> bool:
    entry = ct.lookup(ct.YAYOI_NEXT, line.tax_info.category if line.tax_info else None)
    return entry is not None and entry.tax.taxability is ct.Taxability.TAXABLE


def load_yayoi_next_entries(path: Path) -> list[JournalEntry]:
    parsed = YayoiImportFormatParser().diagnose(path)
    if not parsed.ok:
        raise YayoiNextSourceError(
            "弥生会計 Next の書き出しを最後まで読めませんでした（" + "、".join(parsed.issues[:5]) + "）。一部だけの変換はしません"
        )
    entries = list(parsed.entries)
    if any("込" in (line.tax_info.category or "") for entry in entries for line in entry.lines if line.tax_info):
        raise YayoiNextSourceError(TAX_INCLUDED_REASON)
    zero = [
        str(entry.metadata.get("yayoi_voucher_number") or entry.source_reference.row_number)
        for entry in entries
        if any(
            _taxable(line) and line.amount != 0 and (line.tax_info.tax_amount or Decimal(0)) == 0
            for line in entry.lines
        )
    ]
    if zero:
        shown = "、".join(dict.fromkeys(zero[:10])) + (" ほか" if len(zero) > 10 else "")
        raise YayoiNextSourceError(ZERO_TAX_REASON.format(numbers=shown))
    return entries
