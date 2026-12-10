"""取込前チェック表（A4 1枚・印刷用）: JDL に取り込むファイルを、税理士が JDL の集計と見比べられる形にまとめる.

作ったファイル（JDL 30列 CSV）そのものを読み直して数えるので、どちらの JDL の書き出し（MF→JDL の移行画面・
freee などの変換画面）でも同じ表になる。数えるだけで、変換・税の結果は何も変えない。

並べるもの: 仕訳・行の数、借方・貸方の合計、課区・税区・税入力方法ごとの行数・金額・消費税、今月新しく出た科目、
止めた仕訳と理由。それぞれに「JDLの集計（記入）」と「一致」の欄を空けておき、取り込んだあとに手で書き込む。

保存は取込ファイルと同じフォルダ（このPCの中）だけ。外へは送らない。既存のファイルは上書きしない。
"""
from __future__ import annotations

import csv
import html
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Sequence

# 列（JDL IBEX 出納帳「仕訳データ CSV 入力」30列、profiles.jdl_official。0 から数える）
_FLAG, _DATE = 0, 2
_SIDES = (("借方", 3, 8, 9, 10, 11, 12), ("貸方", 13, 18, 19, 20, 21, 22))   # 科目, 課区, 税区, 方法, 金額, 消費税
_JOURNAL_ENDS = {"1111", "1101", "1000"}    # 1行の仕訳／複数行の仕訳の最後の行


@dataclass(frozen=True)
class TaxRow:
    tax_class: str
    tax_rate: str
    method: str
    lines: int
    amount: Decimal
    tax: Decimal


@dataclass(frozen=True)
class JdlFileSummary:
    journals: int
    rows: int
    debit_total: Decimal
    credit_total: Decimal
    first_date: date | None
    last_date: date | None
    tax_rows: tuple[TaxRow, ...]

    @property
    def balanced(self) -> bool:
        return self.debit_total == self.credit_total


@dataclass(frozen=True)
class CheckSheetInput:
    output_path: Path
    route: str                                  # 例: 「Money Forward → JDL」
    client: str = ""                            # 顧問先名（このPCの中の表にだけ書く）
    new_accounts: Sequence[str] | None = None   # None: この画面では数えていない
    stopped: Sequence[tuple[str, int]] = ()     # (止めた理由, 仕訳の数)
    notes: Sequence[str] = field(default_factory=tuple)
    partial: str = ""                           # 全件ではないファイル（外して作った分）のときの、表の上の一文


def _amount(text: str) -> Decimal:
    try:
        return Decimal((text or "0").replace(",", "").strip() or "0")
    except InvalidOperation as error:
        raise ValueError(f"金額を読めません: {text}") from error


def _date(text: str) -> date | None:
    try:
        return datetime.strptime(text.strip(), "%Y%m%d").date()
    except ValueError:
        return None


def summarize_jdl_file(path: Path) -> JdlFileSummary:
    """JDL 30列 CSV（CP932）を数える。見出しやコメントの行（先頭が数字でない行）は数えない."""
    text = path.read_bytes().decode("cp932", errors="strict")
    rows = [row for row in csv.reader(io.StringIO(text, newline="")) if len(row) == 30 and row[_FLAG][:1].isdigit()]
    journals = sum(1 for row in rows if row[_FLAG] in _JOURNAL_ENDS)
    if rows and rows[-1][_FLAG] not in _JOURNAL_ENDS:
        journals += 1                            # 終わりの印がない最後の仕訳も1つと数える（数え漏れを出さない）
    totals = {"借方": Decimal(0), "貸方": Decimal(0)}
    tax: dict[tuple[str, str, str], list] = {}
    for row in rows:
        for side, account, tax_class, rate, method, amount_col, tax_col in _SIDES:
            if not row[account].strip():
                continue
            amount = _amount(row[amount_col])
            totals[side] += amount
            key = (row[tax_class].strip(), row[rate].strip(), row[method].strip())
            entry = tax.setdefault(key, [0, Decimal(0), Decimal(0)])
            entry[0] += 1
            entry[1] += amount
            entry[2] += _amount(row[tax_col])
    dates = [d for d in (_date(row[_DATE]) for row in rows) if d is not None]
    tax_rows = tuple(TaxRow(k[0], k[1], k[2], v[0], v[1], v[2])
                     for k, v in sorted(tax.items(), key=lambda item: (not item[0][0], item[0])))  # 税区分なしは最後
    return JdlFileSummary(journals, len(rows), totals["借方"], totals["貸方"],
                          min(dates) if dates else None, max(dates) if dates else None, tax_rows)


def stopped_reasons(stopped_csv: str) -> tuple[tuple[str, int], ...]:
    """止まった仕訳の一覧（仕訳・止まった理由・担当・次にやること）を、理由ごとの仕訳の数にする."""
    rows = list(csv.reader(io.StringIO(stopped_csv)))[1:]
    seen: dict[str, set[str]] = {}
    for row in rows:
        if len(row) < 2:
            continue
        reason = row[1].split("（", 1)[0].strip() or row[1].strip()
        seen.setdefault(reason, set()).add(row[0])
    return tuple(sorted(((reason, len(ids)) for reason, ids in seen.items()), key=lambda item: -item[1]))


def _yen(value: Decimal) -> str:
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value:,}"


def _e(text: object) -> str:
    return html.escape(str(text), quote=True)


_CSS = """
@page { size: A4; margin: 12mm; }
body { font-family: "Yu Gothic", "Meiryo", "Noto Sans CJK JP", sans-serif; font-size: 10.5pt; color: #111; }
h1 { font-size: 15pt; margin: 0 0 4px; }
h2 { font-size: 11.5pt; margin: 12px 0 4px; border-bottom: 1px solid #555; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 1px solid #777; padding: 3px 6px; }
th { background: #eee; font-weight: normal; }
td.n { text-align: right; white-space: nowrap; }
td.blank { width: 22%; }
td.ok { width: 7%; text-align: center; }
.meta { margin: 2px 0 6px; }
.muted { color: #444; font-size: 9.5pt; }
.warn { color: #a00; font-weight: bold; }
"""


def render_html(summary: JdlFileSummary, data: CheckSheetInput, *, created: datetime | None = None) -> str:
    created = created or datetime.now()
    period = (f"{summary.first_date:%Y/%m/%d} 〜 {summary.last_date:%Y/%m/%d}"
              if summary.first_date and summary.last_date else "—")
    out: list[str] = [
        "<!DOCTYPE html>", '<html lang="ja"><head><meta charset="utf-8">',
        f"<title>JDLと見比べる確認表 {_e(data.output_path.name)}</title><style>{_CSS}</style></head><body>",
        "<h1>JDLと見比べる確認表（取り込む前に印刷）</h1>",
        '<div class="meta">',
        f"顧問先: {_e(data.client or '（未記入）')}　／　変換: {_e(data.route)}<br>",
        f"取込ファイル: {_e(data.output_path.name)}　／　仕訳の日付: {_e(period)}<br>",
        f'<span class="muted">作成: {created:%Y/%m/%d %H:%M}　確認者: ＿＿＿＿＿＿＿＿　確認日: ＿＿＿＿＿＿</span>',
        "</div>",
        *([f'<p class="warn">{_e(data.partial)}</p>'] if data.partial else []),
        "<h2>1. 数の確認（JDL に取り込んだあと、JDL の集計と見比べてください）</h2>",
        "<table><tr><th>項目</th><th>このファイル</th><th>JDLの集計（記入）</th><th>一致</th></tr>",
    ]
    balance = "一致" if summary.balanced else '<span class="warn">不一致</span>'
    for label, value in (("仕訳の数", f"{summary.journals:,}"), ("行の数", f"{summary.rows:,}"),
                         ("借方の合計（円）", _yen(summary.debit_total)), ("貸方の合計（円）", _yen(summary.credit_total))):
        out.append(f'<tr><td>{_e(label)}</td><td class="n">{_e(value)}</td><td class="blank"></td><td class="ok">□</td></tr>')
    out.append(f'<tr><td>貸借</td><td class="n">{balance}</td><td class="blank"></td><td class="ok">□</td></tr></table>')
    out.append("<h2>2. 税区分ごと（借方・貸方の行を合わせて数えています）</h2>")
    if summary.tax_rows:
        out.append("<table><tr><th>課区</th><th>税区</th><th>税入力方法</th><th>行数</th><th>金額（円・税込）</th>"
                   "<th>消費税（円）</th><th>JDLの集計（記入）</th><th>一致</th></tr>")
        for row in summary.tax_rows:
            out.append(
                f"<tr><td>{_e(row.tax_class or '（税区分なし）')}</td><td>{_e(row.tax_rate or '—')}</td>"
                f"<td>{_e(row.method or '—')}</td><td class=\"n\">{row.lines:,}</td>"
                f'<td class="n">{_e(_yen(row.amount))}</td><td class="n">{_e(_yen(row.tax))}</td>'
                '<td class="blank"></td><td class="ok">□</td></tr>')
        out.append("</table>")
        out.append('<p class="muted">金額は、税入力方法が外税の行も含めて税込です（JDL の取込の仕様どおり。'
                   "例: 売上 1,100円・外税・消費税 100円）。税込経理の会社では、JDL が消費税を計算し直すため、"
                   "このファイルの消費税は0円と出ます。JDL の消費税集計表の値を記入して見比べてください。</p>")
    else:
        out.append("<p>税区分のある行はありません。</p>")
    out.append("<h2>3. 今月新しく出た科目</h2>")
    if data.new_accounts is None:
        out.append('<p class="muted">この画面では数えていません（科目の対応は変換の前に確認済みです）。</p>')
    elif not data.new_accounts:
        out.append("<p>ありません（前回までに決めた科目だけです）。</p>")
    else:
        out.append(f"<p>{len(data.new_accounts)}件: " + "、".join(_e(name) for name in data.new_accounts)
                   + "　<span class=\"muted\">（対応先を決めた科目です。JDL の元帳で確かめてください）</span></p>")
    out.append("<h2>4. 止めた仕訳と理由（このファイルには入っていません）</h2>")
    if data.stopped:
        out.append("<table><tr><th>止めた理由</th><th>仕訳の数</th></tr>")
        for reason, count in data.stopped:
            out.append(f'<tr><td>{_e(reason)}</td><td class="n">{count:,}</td></tr>')
        out.append("</table>")
    else:
        out.append("<p>ありません（すべての仕訳がこのファイルに入っています）。</p>")
    for note in data.notes:
        if note and note.strip():
            out.append(f'<p class="muted">{_e(note.strip())}</p>')
    out.append('<p class="muted">この表はこのパソコンの中だけに保存しました（外へは送っていません）。'
               "表は数を数えただけで、税の判断はしていません。</p>")
    out.append("</body></html>")
    return "\n".join(out) + "\n"


def sheet_path(output_path: Path) -> Path:
    """取込ファイルと同じフォルダの、まだない名前（既存のファイルは上書きしない）."""
    base = output_path.with_name(f"JDLと見比べる確認表_{output_path.stem}")
    candidate = base.with_suffix(".html")
    number = 2
    while candidate.exists():
        candidate = base.with_name(f"{base.name}_{number}").with_suffix(".html")
        number += 1
    return candidate


def write_sheet(data: CheckSheetInput, *, created: datetime | None = None) -> Path:
    summary = summarize_jdl_file(data.output_path)
    path = sheet_path(data.output_path)
    with path.open("x", encoding="utf-8", newline="") as handle:     # "x": あれば失敗（上書きしない）
        handle.write(render_html(summary, data, created=created))
    return path


def stopped_from_counts(input_journals: int, output_journals: int, reason: str) -> tuple[tuple[str, int], ...]:
    """理由の一覧がない画面用: 入力より出力が少ないときだけ1行にする."""
    missing = input_journals - output_journals
    return ((reason, missing),) if missing > 0 else ()


__all__: Iterable[str] = (
    "CheckSheetInput", "JdlFileSummary", "TaxRow", "render_html", "sheet_path", "stopped_from_counts",
    "stopped_reasons", "summarize_jdl_file", "write_sheet",
)
