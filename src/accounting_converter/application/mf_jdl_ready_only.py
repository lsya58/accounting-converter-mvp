"""MF → JDL: 止まった仕訳を外して、残りだけを JDL の取込用CSVにする（全件移行ではない）.

判定は変えない。どの仕訳が書けるかは、ふだんの変換（MoneyForwardConversionWorkflow.prepare）を
仕訳1件ずつに当てて決める。外してよいのは、確かめていない形・税区分で止まった仕訳だけで、本人が1件ずつ
確認したときだけ外す。次の仕訳は外せないので、そのときは今までどおり月全体を止める:
- 期首の残高かもしれない仕訳（application.opening_balance_check）。その回の「そのまま取り込む」がなければ止める
- 科目の未決定・税区分の未確認など、人が答えれば消える止まり（答えてから全件で作る）
- 会社設定・行数など、仕訳ではなく設定の止まり
外せる件数には上限がある（全体の1割、最大10件。1割が1件未満なら1件）。超えたら月全体を止めて相談に回す。

書くもの（どれも既にあるファイルは上書きしない。途中で失敗したら、この回に書いたものを全部消す）:
1. JDL の取込用CSV（名前に「_一部_外したN件」）
2. 手入力の一覧（CSV と印刷用 HTML）。MF の元の行番号・取引No・日付・科目・税区分・金額・摘要・止まった理由
3. 変換の控え（件数と「手入力が終わるまで、この月の JDL の残高は N 件分足りません」）
4. それらを SHA-256 で結ぶ控えの JSON（.ready_only.json）
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import MoneyForwardInputAdapter
from accounting_converter.application.first_release_workflow import FirstReleaseReadiness
from accounting_converter.application.moneyforward_conversion_workflow import MoneyForwardConversionWorkflow
from accounting_converter.application import moneyforward_conversion_workflow as wf
from accounting_converter.application.opening_balance_check import find_opening_balance_candidates
from accounting_converter.domain.journal import Side
from accounting_converter.domain.profile import FormatProfile
from accounting_converter.profiles.known_formats import moneyforward_cloud_journal_export_observed_schema

LIMIT_RATIO = Decimal("0.1")
LIMIT_MAX = 10

UNVERIFIED_TAX = "UNVERIFIED_TAX"
UNVERIFIED_SHAPE = "UNVERIFIED_SHAPE"
ANSWERABLE = "ANSWERABLE"
OTHER = "OTHER"
EXCLUDABLE_KINDS = frozenset({UNVERIFIED_TAX, UNVERIFIED_SHAPE})


SHORTAGE_TEXT = "手入力が終わるまで、この月の JDL の残高は {n} 件分足りません。"


def exclusion_limit(total_journals: int) -> int:
    """外せる件数の上限: 全体の1割（切り上げ）、最大10件、最低1件."""
    return max(1, min(LIMIT_MAX, math.ceil(Decimal(total_journals) * LIMIT_RATIO)))


@dataclass(frozen=True)
class StoppedJournal:
    journal_id: str
    transaction_number: str
    date: str
    source_rows: tuple[int, ...]
    debit_accounts: str
    credit_accounts: str
    amount: Decimal
    tax_categories: str
    description: str
    reasons: tuple[str, ...]
    kind: str
    opening_balance: bool = False
    stop_codes: tuple[str, ...] = ()       # workflow の STOP_*（件数の記録用。中身は持ち出さない）

    @property
    def stop_code(self) -> str:
        """この仕訳を数えるときの止まりの種類（付いてくるだけのコードは除いた最初のもの）."""
        if self.opening_balance:
            return OPENING_BALANCE_CODE
        main = [code for code in self.stop_codes if code not in FOLLOWING_CODES]
        return main[0] if main else wf.STOP_OTHER

    @property
    def excludable(self) -> bool:
        return self.kind in EXCLUDABLE_KINDS and not self.opening_balance

    @property
    def reason(self) -> str:
        # 所長が読む一文（理由の先頭。「税区分を確かめるまで…」のような後追いの文は除く）
        for item in self.reasons:
            if not item.startswith("税区分を確かめるまで"):
                return item
        return self.reasons[0] if self.reasons else ""


@dataclass(frozen=True)
class MfReadyOnlyPlan:
    source_sha256: str
    total_journals: int
    ready_ids: tuple[str, ...]
    stopped: tuple[StoppedJournal, ...]
    refusals: tuple[str, ...]
    limit: int
    file_reasons: tuple[str, ...] = ()

    @property
    def excluded(self) -> tuple[StoppedJournal, ...]:
        return tuple(item for item in self.stopped if item.excludable)

    @property
    def answerable_count(self) -> int:
        return sum(1 for item in self.stopped if item.kind == ANSWERABLE)

    @property
    def allowed(self) -> bool:
        return not self.refusals and bool(self.excluded) and bool(self.ready_ids)

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(
            {
                "source": self.source_sha256,
                "ready": list(self.ready_ids),
                "excluded": [item.journal_id for item in self.excluded],
            },
            ensure_ascii=False, sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class MfReadyOnlyConfirmation:
    """本人が外す仕訳を1件ずつ確かめたこと。plan の外す仕訳と同じ集合で、同じ plan のときだけ有効."""

    fingerprint: str
    checked_ids: frozenset[str]

    def problems(self, plan: MfReadyOnlyPlan) -> tuple[str, ...]:
        problems = []
        if self.fingerprint != plan.fingerprint:
            problems.append("確認のあとで仕訳データか設定が変わりました。もう一度確かめてください。")
        expected = frozenset(item.journal_id for item in plan.excluded)
        if self.checked_ids != expected:
            problems.append("外す仕訳を、すべて1件ずつ確かめてください。")
        return tuple(problems)


@dataclass(frozen=True)
class MfReadyOnlyResult:
    output_path: Path
    manual_csv_path: Path
    manual_html_path: Path
    note_path: Path
    manifest_path: Path
    output_journals: int
    excluded_journals: int
    total_journals: int
    files: dict[str, str] = field(default_factory=dict)

    @property
    def shortage_text(self) -> str:
        return SHORTAGE_TEXT.format(n=self.excluded_journals)


def _input_profile() -> FormatProfile:
    schema = moneyforward_cloud_journal_export_observed_schema()
    return FormatProfile("Money Forward", "Money Forward クラウド会計", "UNKNOWN", schema.identity.stable_key, "cp932")


def _records(source: Path) -> list[str]:
    """CSV の論理行（摘要の改行を含む行も1つ）。0 番目はヘッダ."""
    text = source.read_bytes().decode("cp932")
    records, buffer = [], ""
    for line in text.splitlines(keepends=True):
        buffer += line
        if buffer.count('"') % 2 == 0:
            records.append(buffer)
            buffer = ""
    return records


def _subset(records: list[str], rows: set[int]) -> bytes:
    kept = [records[0]] + [record for number, record in enumerate(records[1:], start=2) if number in rows]
    return "".join(kept).encode("cp932")


# 外して手入力できる止まり（確かめていない税区分・形・組み合わせ）。コードで分ける（理由の文は見ない）
EXCLUDABLE_TAX_CODES = frozenset({wf.STOP_TAX_CATEGORY_UNVERIFIED})
EXCLUDABLE_SHAPE_CODES = frozenset({
    wf.STOP_RETURN_UNVERIFIED, wf.STOP_SHAPE_UNVERIFIED, wf.STOP_SHAPE_SUBACCOUNT_UNVERIFIED,
    wf.STOP_SHAPE_TAX_COMBINATION_UNVERIFIED, wf.STOP_ACCOUNT_TAX_UNVERIFIED, wf.STOP_ROUNDING_UNVERIFIED,
    wf.STOP_TAX_SIDE_SUBACCOUNT_UNVERIFIED, wf.STOP_REDUCED8_SHAPE_UNVERIFIED,
})
# ② や「JDLの税設定」で答えられる止まり（1つでもあれば外さない）
ANSWERABLE_CODES = frozenset({wf.STOP_MAPPING_UNCONFIRMED, wf.STOP_TAX_ROUNDING_UNSET})
# 単独では外さないが、上の止まりに付いてくるときは邪魔しないもの
FOLLOWING_CODES = frozenset({wf.STOP_TAX_FOLLOWS_CATEGORY})


def _kind(summary) -> str:
    """止まりの種類。② で答えられる止まりが1つでもあれば先に ANSWERABLE、知らないコードがあれば OTHER."""
    codes = frozenset(summary.stop_codes)
    if codes & ANSWERABLE_CODES:
        return ANSWERABLE
    main = codes - FOLLOWING_CODES
    if not main or not main <= (EXCLUDABLE_TAX_CODES | EXCLUDABLE_SHAPE_CODES):
        return OTHER
    if wf.STOP_TAX_FOLLOWS_CATEGORY in codes and not main & EXCLUDABLE_TAX_CODES:
        return OTHER
    return UNVERIFIED_TAX if main & EXCLUDABLE_TAX_CODES else UNVERIFIED_SHAPE


def _rows_of(entry) -> tuple[int, ...]:
    return tuple(sorted(entry.metadata.get("physical_row_numbers", ())))


def _transaction_number(records: list[str], rows: tuple[int, ...]) -> str:
    if not rows:
        return ""
    record = next(csv.reader(io.StringIO(records[rows[0] - 1], newline="")), [])
    return record[0] if record else ""


def _accounts(entry, side: Side) -> str:
    names = []
    for line in entry.lines:
        if line.side is side:
            name = line.account + (f"（{line.sub_account}）" if line.sub_account else "")
            if name not in names:
                names.append(name)
    return "・".join(names)


def _taxes(entry) -> str:
    names = []
    for line in entry.lines:
        category = line.tax_info.category if line.tax_info else ""
        if category and category != "対象外" and category not in names:
            names.append(category)
    return "・".join(names)


def plan_ready_only(
    source: Path,
    profile,
    context,
    *,
    company_setting_validated: bool = True,
    opening_balance_acknowledged: bool = False,
    workflow: MoneyForwardConversionWorkflow | None = None,
) -> MfReadyOnlyPlan:
    """仕訳1件ずつを、ふだんの変換と同じ判定に当てて、書けるもの・止まるものに分ける（何も書かない）."""
    workflow = workflow or MoneyForwardConversionWorkflow()
    source = Path(source)
    raw = source.read_bytes()
    entries = tuple(MoneyForwardInputAdapter().read(source, _input_profile()))
    records = _records(source)
    opening = {item.transaction_number for item in find_opening_balance_candidates(entries)}
    ready, stopped, refusals = [], [], []
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        whole = workflow.prepare(
            input_path=source, output_path=folder / "whole.csv", profile=profile, context=context,
            company_setting_validated=company_setting_validated,
            opening_balance_acknowledged=opening_balance_acknowledged,
        )
        for index, entry in enumerate(entries):
            rows = _rows_of(entry)
            subset = folder / f"journal_{index}.csv"
            subset.write_bytes(_subset(records, set(rows)))
            # 期首の残高の判定は月全体で見る（1件だけだと、その日が「最初の日」になってしまう）
            prepared = workflow.prepare(
                input_path=subset, output_path=folder / f"journal_{index}_out.csv", profile=profile,
                context=context, company_setting_validated=company_setting_validated,
                opening_balance_acknowledged=True,
            )
            summary = prepared.summary
            number = _transaction_number(records, rows)
            if summary.readiness is FirstReleaseReadiness.READY and not (number in opening and not opening_balance_acknowledged):
                ready.append(entry.id)
                continue
            reasons = tuple(summary.blocking_reasons)
            is_opening = number in opening and not opening_balance_acknowledged
            if is_opening:
                reasons = ("期首の残高かもしれない仕訳です。外さずに、取り込むかどうかを先に決めてください。", *reasons)
            stopped.append(StoppedJournal(
                journal_id=entry.id,
                transaction_number=number,
                date=entry.date.strftime("%Y/%m/%d"),   # MF の表記のまま（紙と見比べやすく）
                source_rows=rows,
                debit_accounts=_accounts(entry, Side.DEBIT),
                credit_accounts=_accounts(entry, Side.CREDIT),
                amount=sum((line.amount for line in entry.lines if line.side is Side.DEBIT), Decimal(0)),
                tax_categories=_taxes(entry),
                description=entry.description or "",
                reasons=reasons,
                kind=_kind(summary) if summary.blocking_reasons else OTHER,
                opening_balance=is_opening,
                stop_codes=tuple(summary.stop_codes),
            ))
    limit = exclusion_limit(len(entries))
    not_excludable = [item for item in stopped if not item.excludable]
    if not_excludable:
        refusals.append(
            f"外せない止まりが {len(not_excludable)} 件あります（科目や税区分の未決定、期首の残高など）。"
            "先にそれを片づけてください。"
        )
    excludable = [item for item in stopped if item.excludable]
    if len(excludable) > limit:
        refusals.append(
            f"止まった仕訳が {len(excludable)} 件あり、外せる上限（{limit} 件）を超えています。"
            "この月は全体を止めます。お問い合わせ窓口にご相談ください。"
        )
    if not ready:
        refusals.append("書ける仕訳がありません。")
    file_reasons = tuple(
        item for item in whole.summary.blocking_reasons
        if not any(item in journal.reasons for journal in stopped)
    )
    if file_reasons and whole.summary.readiness is not FirstReleaseReadiness.READY:
        refusals.append("仕訳ではなく、会社設定などの止まりがあります。先にそれを片づけてください。")
    return MfReadyOnlyPlan(
        source_sha256=hashlib.sha256(raw).hexdigest(),
        total_journals=len(entries),
        ready_ids=tuple(ready),
        stopped=tuple(stopped),
        refusals=tuple(dict.fromkeys(refusals)),
        limit=limit,
        file_reasons=file_reasons,
    )


def output_paths(chosen: Path, excluded: int) -> dict[str, Path]:
    chosen = Path(chosen)
    stem = chosen.stem
    marker = f"_一部_外した{excluded}件"
    if marker not in stem:
        stem += marker
    folder = chosen.parent
    return {
        "output": folder / f"{stem}{chosen.suffix or '.csv'}",
        "manual_csv": folder / f"{stem}_手入力の一覧.csv",
        "manual_html": folder / f"{stem}_手入力の一覧.html",
        "note": folder / f"{stem}_変換の控え.txt",
        "manifest": folder / f"{stem}.ready_only.json",
    }


_MANUAL_HEADER = ("MFの元の行", "取引No", "日付", "借方科目", "貸方科目", "金額（借方合計）", "税区分", "摘要", "止まった理由")


def _manual_rows(plan: MfReadyOnlyPlan):
    for item in plan.excluded:
        yield (
            "・".join(str(n) for n in item.source_rows), item.transaction_number, item.date,
            item.debit_accounts, item.credit_accounts, f"{item.amount:,.0f}", item.tax_categories,
            item.description, item.reason,
        )


def manual_csv_bytes(plan: MfReadyOnlyPlan) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(_MANUAL_HEADER)
    writer.writerows(_manual_rows(plan))
    return ("﻿" + buffer.getvalue()).encode("utf-8")


OPENING_BALANCE_CODE = "OPENING_BALANCE"
# 止まりの種類の呼び名（記録シートに件数だけを書き写すための1行）
STOP_LABELS = {
    wf.STOP_MAPPING_UNCONFIRMED: "科目・税区分の確認待ち",
    wf.STOP_TAX_ROUNDING_UNSET: "端数処理の未選択",
    wf.STOP_TAX_CATEGORY_UNVERIFIED: "確かめていない税区分",
    wf.STOP_TAX_FOLLOWS_CATEGORY: "税区分の確認待ち",
    wf.STOP_RETURN_UNVERIFIED: "返品・値引き",
    wf.STOP_SHAPE_UNVERIFIED: "確かめていない行の形",
    wf.STOP_SHAPE_SUBACCOUNT_UNVERIFIED: "形と補助科目",
    wf.STOP_SHAPE_TAX_COMBINATION_UNVERIFIED: "形と税区分の組み合わせ",
    wf.STOP_ACCOUNT_TAX_UNVERIFIED: "科目と税区分の組み合わせ",
    wf.STOP_ROUNDING_UNVERIFIED: "この会社の端数処理",
    wf.STOP_TAX_SIDE_SUBACCOUNT_UNVERIFIED: "補助科目つきの消費税",
    wf.STOP_REDUCED8_SHAPE_UNVERIFIED: "軽減8%の形",
    wf.STOP_OTHER: "そのほか（先に直すもの）",
    OPENING_BALANCE_CODE: "期首の残高かもしれない仕訳",
}


def stop_counts(items) -> tuple[tuple[str, int], ...]:
    """(止まりの種類のコード, 仕訳の数)。多い順、同じ数ならコード順."""
    counts: dict[str, int] = {}
    for item in items:
        counts[item.stop_code] = counts.get(item.stop_code, 0) + 1
    return tuple(sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])))


def stop_counts_line(items, *, with_codes: bool = False) -> str:
    """記録シートに書き写す1行: 「止まりの種類ごとの件数: 確かめていない税区分 1件／…」.

    画面と印刷物は日本語だけ。控え（記録用）だけ with_codes=True でコードを括弧に残す."""
    counts = stop_counts(items)
    if not counts:
        return "止まりの種類ごとの件数: なし"
    return "止まりの種類ごとの件数: " + "／".join(
        f"{STOP_LABELS.get(code, code)} {count}件" + (f"（{code}）" if with_codes else "") for code, count in counts
    )


def manual_html(plan: MfReadyOnlyPlan, company_name: str, source_name: str) -> str:
    rows = "".join(
        "<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "<td class='check'>□</td></tr>"
        for row in _manual_rows(plan)
    )
    head = "".join(f"<th>{escape(name)}</th>" for name in _MANUAL_HEADER) + "<th>JDLに入力</th>"
    shortage = escape(SHORTAGE_TEXT.format(n=len(plan.excluded)))
    return (
        "<!DOCTYPE html><html lang='ja'><head><meta charset='utf-8'><title>JDL に手で入力する仕訳</title>"
        "<style>body{font-family:sans-serif;font-size:13px}table{border-collapse:collapse;width:100%}"
        "th,td{border:1px solid #888;padding:4px;vertical-align:top}.warn{font-weight:700;font-size:15px}"
        ".check{text-align:center;font-size:16px}</style></head><body>"
        f"<h1>JDL に手で入力する仕訳（{len(plan.excluded)} 件）</h1>"
        f"<p>顧問先: {escape(company_name)}　／　元のファイル: {escape(source_name)}</p>"
        f"<p class='warn'>{shortage}</p>"
        f"<p>{escape(stop_counts_line(plan.excluded))}</p>"
        "<p>このアプリでは作れなかった仕訳です。JDL に入力したら、右の □ に印をつけてください。"
        "入力が終わったら、JDL の仕訳の件数が「取り込んだ件数＋この一覧の件数」になっていることを確かめてください。</p>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table></body></html>"
    )


def note_text(plan: MfReadyOnlyPlan, written: int, company_name: str, source_name: str) -> str:
    excluded = len(plan.excluded)
    return "\r\n".join((
        "変換の控え（全件移行ではありません）",
        f"顧問先: {company_name}",
        f"元のファイル: {source_name}（SHA-256 {plan.source_sha256}）",
        f"元の仕訳 {plan.total_journals} 件 ＝ JDL の取込用CSV {written} 件 ＋ 外した {excluded} 件",
        SHORTAGE_TEXT.format(n=excluded),
        stop_counts_line(plan.excluded, with_codes=True),
        "外した仕訳は「手入力の一覧」にあります。JDL に手で入力してください。",
        f"作成: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        "",
    ))


def execute_ready_only(
    source: Path,
    profile,
    context,
    plan: MfReadyOnlyPlan,
    confirmation: MfReadyOnlyConfirmation,
    chosen_output: Path,
    *,
    company_name: str = "",
    company_setting_validated: bool = True,
    opening_balance_acknowledged: bool = False,
    workflow: MoneyForwardConversionWorkflow | None = None,
) -> MfReadyOnlyResult:
    """確かめた plan のとおりに書く。書く前に判定し直し、変わっていれば何も書かない."""
    workflow = workflow or MoneyForwardConversionWorkflow()
    source = Path(source)
    if not plan.allowed:
        raise ValueError("この月は外して出すことができません: " + " ".join(plan.refusals))
    problems = confirmation.problems(plan)
    if problems:
        raise ValueError(" ".join(problems))
    again = plan_ready_only(
        source, profile, context, company_setting_validated=company_setting_validated,
        opening_balance_acknowledged=opening_balance_acknowledged, workflow=workflow,
    )
    if again.fingerprint != plan.fingerprint or not again.allowed:
        raise ValueError("確認のあとで仕訳データか設定が変わりました。もう一度確かめてください。")
    excluded = len(plan.excluded)
    paths = output_paths(chosen_output, excluded)
    existing = [path for path in paths.values() if path.exists()]
    if existing:
        raise FileExistsError("同じ名前のファイルがあります: " + "、".join(path.name for path in existing))
    entries = tuple(MoneyForwardInputAdapter().read(source, _input_profile()))
    ready = set(plan.ready_ids)
    rows = {n for entry in entries if entry.id in ready for n in _rows_of(entry)}
    records = _records(source)
    written: list[Path] = []
    try:
        with tempfile.TemporaryDirectory() as directory:
            subset = Path(directory) / source.name
            subset.write_bytes(_subset(records, rows))
            prepared = workflow.prepare(
                input_path=subset, output_path=paths["output"], profile=profile, context=context,
                company_setting_validated=company_setting_validated,
                opening_balance_acknowledged=opening_balance_acknowledged,
            )
            if prepared.summary.readiness is not FirstReleaseReadiness.READY:
                raise ValueError("書ける仕訳だけでも変換できませんでした: " + " ".join(prepared.summary.blocking_reasons))
            result = workflow.execute(prepared)
            if paths["output"].exists():
                written.append(paths["output"])
            if result is None or not paths["output"].exists():
                raise ValueError("JDL の取込用CSV を保存できませんでした。")
        output_journals = len(plan.ready_ids)
        contents = {
            "manual_csv": manual_csv_bytes(plan),
            "manual_html": manual_html(plan, company_name, source.name).encode("utf-8"),
            "note": note_text(plan, output_journals, company_name, source.name).encode("utf-8-sig"),
        }
        for key, data in contents.items():
            with open(paths[key], "xb") as handle:
                written.append(paths[key])
                handle.write(data)
        files = {
            key: hashlib.sha256(paths[key].read_bytes()).hexdigest()
            for key in ("output", "manual_csv", "manual_html", "note")
        }
        manifest = {
            "kind": "MF_JDL_READY_ONLY",
            "not_full_migration": True,
            "source_name": source.name,
            "source_sha256": plan.source_sha256,
            "plan_fingerprint": plan.fingerprint,
            "total_journals": plan.total_journals,
            "output_journals": output_journals,
            "excluded_journals": excluded,
            "excluded": [
                {"transaction_number": item.transaction_number, "source_rows": list(item.source_rows),
                 "date": item.date, "kind": item.kind, "reason": item.reason}
                for item in plan.excluded
            ],
            "files": {key: {"name": paths[key].name, "sha256": digest} for key, digest in files.items()},
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        with open(paths["manifest"], "xb") as handle:
            written.append(paths["manifest"])
            handle.write(json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))
    except BaseException:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return MfReadyOnlyResult(
        output_path=paths["output"], manual_csv_path=paths["manual_csv"], manual_html_path=paths["manual_html"],
        note_path=paths["note"], manifest_path=paths["manifest"], output_journals=output_journals,
        excluded_journals=excluded, total_journals=plan.total_journals, files=files,
    )


def verify_ready_only(manifest_path: Path) -> tuple[str, ...]:
    """あとで、控えの JSON が結ぶファイルが変わっていないかを確かめる。問題がなければ空."""
    manifest_path = Path(manifest_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    problems = []
    for key, item in data.get("files", {}).items():
        path = manifest_path.parent / item["name"]
        if not path.exists():
            problems.append(f"{item['name']} がありません。")
        elif hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
            problems.append(f"{item['name']} が作ったときと変わっています。")
    return tuple(problems)


# デザイナーの P1（この月の止まり一覧）向けの口。判定は plan_ready_only と同じ（表示に使うだけ）
@dataclass(frozen=True)
class StopRow:
    number: str
    date: str
    debit_accounts: str
    credit_accounts: str
    amount: Decimal
    tax: str
    description: str
    reason: str
    kind: str
    source_rows: tuple[int, ...] = ()   # MF の元の行（手入力の一覧に出す）
    stop_code: str = ""                 # 止まりの種類（STOP_*、件数の記録用）


@dataclass(frozen=True)
class MonthStops:
    rows: tuple[StopRow, ...]
    answerable: int
    total_journals: int
    ready: int
    limit: int
    refusals: tuple[str, ...]
    counts: tuple[tuple[str, int], ...] = ()   # 止まりの種類ごとの件数（この月の止まり全部）
    counts_line: str = ""                       # 記録シートに書き写す1行

    @property
    def unmakeable(self) -> tuple[StopRow, ...]:
        """このアプリでは作れない仕訳（JDL に手で入力するもの）."""
        return tuple(row for row in self.rows if row.kind in EXCLUDABLE_KINDS)


def month_stops(plan: MfReadyOnlyPlan) -> MonthStops:
    return MonthStops(
        rows=tuple(
            StopRow(item.transaction_number, item.date, item.debit_accounts, item.credit_accounts, item.amount,
                    item.tax_categories, item.description, item.reason, item.kind, item.source_rows,
                    item.stop_code)
            for item in plan.stopped
        ),
        answerable=plan.answerable_count,
        total_journals=plan.total_journals,
        ready=len(plan.ready_ids),
        limit=plan.limit,
        refusals=plan.refusals,
        counts=stop_counts(plan.stopped),
        counts_line=stop_counts_line(plan.stopped),
    )
