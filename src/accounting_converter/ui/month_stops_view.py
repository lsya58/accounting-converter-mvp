"""この月の止まり一覧（表示だけ）: このアプリでは作れない仕訳を、仕訳の単位で一度に見せる.

疑似体験（2026-12-10、docs: /mnt/project-files/ux_renewal/sim_20261210/report.md）で分かったこと:
「だれにも答えられない止まり」（JDLへの書き方をまだ確かめていない税区分・形）が「あと N 件決めてください」に
混ざっていたため、所長は ② で決められず、行き止まりをぐるぐる回った。ここでは、その止まりを
「人が答えれば消えるもの」と分け、仕訳（日付・科目・金額・摘要）と、所長が読める理由で並べる。

判定はしない。止まりかどうか・理由は、製品化の判定（税区分の確認・preflight）が決めたものをそのまま使う。
ここは並べ方と言葉だけ。何も保存しない（印刷用の HTML は、人が選んだ場所にだけ書く）。
"""
from __future__ import annotations

import html
from dataclasses import dataclass, field

KIND_TAX = "UNVERIFIED_TAX"        # JDLへの書き方をまだ確かめていない税区分
KIND_SHAPE = "UNVERIFIED_SHAPE"    # まだ確かめていない仕訳の形（返品など）
KIND_OTHER = "OTHER"

MANUAL_ACTION = "JDLに手で入力してください"


@dataclass(frozen=True)
class StopRow:
    journal_no: str
    date: str
    debit: str
    credit: str
    amount: str
    tax: str
    description: str
    reason: str
    kind: str = KIND_OTHER


@dataclass(frozen=True)
class MonthStops:
    """rows = このアプリでは作れない仕訳。answerable = 人が答えれば消える件数（科目の未決定・税区分の未確認）."""
    rows: tuple[StopRow, ...] = ()
    answerable: int = 0
    notes: tuple[str, ...] = field(default=())
    source: object = None            # どの元ファイルの一覧か（ファイルを替えたら使わない）

    @property
    def journal_count(self) -> int:
        return len({row.journal_no for row in self.rows})


def headline(stops: MonthStops, total_journals: int | None) -> str:
    """1文: 何件が作れないか、残りはどうか。ファイルを作れるとは言わない."""
    n = stops.journal_count
    if not n:
        return "このアプリで作れない仕訳はありません。"
    rest = f"（全{total_journals:,}仕訳のうち）" if total_journals else ""
    return f"このアプリでは作れない仕訳が {n:,}件 あります{rest}。{MANUAL_ACTION}。"


def reason_groups(stops: MonthStops) -> tuple[tuple[str, int], ...]:
    """理由ごとの仕訳数（多い順）。画面の上の要約に使う."""
    counts: dict[str, set[str]] = {}
    for row in stops.rows:
        counts.setdefault(row.reason, set()).add(row.journal_no)
    return tuple(sorted(((reason, len(nos)) for reason, nos in counts.items()), key=lambda x: (-x[1], x[0])))


def render_print_html(stops: MonthStops, *, company: str, source_name: str) -> str:
    """印刷用の1枚。顧問先の仕訳の内容が入るので、人が選んだ場所にだけ保存する（外へは送らない）."""
    esc = html.escape
    body = "".join(
        "<tr>" + "".join(f"<td>{esc(value)}</td>" for value in (
            row.journal_no, row.date, row.debit, row.credit, row.amount, row.tax, row.description, row.reason)) +
        "<td class='check'>□</td></tr>"
        for row in stops.rows)
    groups = "".join(f"<li>{esc(reason)}: {count:,}仕訳</li>" for reason, count in reason_groups(stops))
    return (
        "<!DOCTYPE html><html lang='ja'><head><meta charset='utf-8'><title>JDLに手で入力する仕訳</title>"
        "<style>body{font-family:'Yu Gothic UI','Meiryo',sans-serif;margin:24px;color:#111827}"
        "h1{font-size:20px}table{border-collapse:collapse;width:100%;font-size:13px}"
        "th,td{border:1px solid #9CA3AF;padding:6px;text-align:left;vertical-align:top}"
        "th{background:#EFF4FF}td.check{text-align:center;font-size:16px}.muted{color:#4B5563}</style></head><body>"
        f"<h1>JDLに手で入力する仕訳（{esc(company)}）</h1>"
        f"<p>{esc(headline(stops, None))}</p>"
        f"<p class='muted'>元のファイル: {esc(source_name)}。この表の仕訳は、このアプリでは作れません。"
        "JDLに入力したら、右の□に印を付けてください。</p>"
        f"<ul>{groups}</ul>"
        "<table><thead><tr><th>取引No</th><th>日付</th><th>借方</th><th>貸方</th><th>金額</th><th>税区分</th>"
        "<th>摘要</th><th>作れない理由</th><th>入力済み</th></tr></thead>"
        f"<tbody>{body}</tbody></table></body></html>"
    )


def tax_reason(tax: str) -> str:
    return f"{tax}は、JDLへの書き方をまだ確かめていません"


def moneyforward_tax_stops(path, tax_values, *, answerable: int = 0) -> MonthStops:
    """仮の取り出し口（製品化の month_stops ができるまで）: MF の仕訳帳CSVから、確かめていない税区分を使う仕訳を並べる.

    どの税区分が止まりかは、税区分の確認（tax_review の SYSTEM_EVIDENCE）が決めたものだけを使う。ここでは判定しない.
    同じ取引Noの行は1つの仕訳としてまとめ、金額は止まりの税区分がある行の金額を出す."""
    import csv
    from pathlib import Path

    wanted = set(tax_values)
    if not wanted:
        return MonthStops((), answerable, source=path)
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return MonthStops((), answerable, ("元のファイルを読めなかったため、仕訳の一覧は出せません。",), source=path)
    rows: list[StopRow] = []
    for record in csv.DictReader(text.splitlines()):
        for side, other in (("借方", "貸方"), ("貸方", "借方")):
            tax = (record.get(f"{side}税区分") or "").strip()
            if tax in wanted:
                rows.append(StopRow(
                    journal_no=(record.get("取引No") or "").strip(),
                    date=(record.get("取引日") or "").strip(),
                    debit=(record.get("借方勘定科目") or "").strip(),
                    credit=(record.get("貸方勘定科目") or "").strip(),
                    amount=f"{int(record.get(f'{side}金額(円)') or 0):,}" if (record.get(f"{side}金額(円)") or "").strip().lstrip("-").isdigit()
                    else (record.get(f"{side}金額(円)") or "").strip(),
                    tax=tax,
                    description=(record.get("摘要") or "").strip(),
                    reason=tax_reason(tax),
                    kind=KIND_TAX,
                ))
    return MonthStops(tuple(rows), answerable, source=path)


def _date_text(value) -> str:
    text = str(value or "")
    return text.replace("-", "/") if len(text) == 10 else text


def _amount_text(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value or "")
    return f"{int(number):,}" if number == int(number) else f"{number:,}"


def from_product(stops, *, source=None) -> MonthStops:
    """製品化の controller.month_stops() の結果を、画面の一覧の形に直す（言葉と並べ方だけ。判定はしない）.

    一覧に出すのは unmakeable（このアプリでは作れない仕訳）だけ。answerable は「あと N 件」に使う."""
    rows = tuple(
        StopRow(
            journal_no=str(getattr(row, "number", "")),
            date=_date_text(getattr(row, "date", "")),
            debit="・".join(getattr(row, "debit_accounts", ()) or ()),
            credit="・".join(getattr(row, "credit_accounts", ()) or ()),
            amount=_amount_text(getattr(row, "amount", "")),
            tax=str(getattr(row, "tax", "") or ""),
            description=str(getattr(row, "description", "") or ""),
            reason=str(getattr(row, "reason", "") or ""),
            kind=str(getattr(row, "kind", KIND_OTHER)),
        )
        for row in (getattr(stops, "unmakeable", ()) or ())
    )
    notes = tuple(str(reason) for reason in (getattr(stops, "refusals", ()) or ()))
    return MonthStops(rows, int(getattr(stops, "answerable", 0) or 0), notes, source=source)
