"""共通Probeセット（MF・freee・JDL）: 同じ架空の仕訳を3つのソフトの取込形式で書き出す。

NOT_FOR_PRODUCTION. Design and the gap matrix:
docs/development/evidence_coverage_matrix_20261205.md.

Why one catalog for three softwares: one PC session imports the SAME fictitious
journals into each test company and exports them again. That yields, per case,
(a) the target-import observation (accepted / rejected / changed) and (b) the
software's own export of that journal (source-side evidence), so any-to-any
pairs can be compared case by case through the CC-ID in the description.

Rules kept here:
- fictitious data only, every description starts with its CC-ID;
- every literal (account name, tax name) carries a status: OBSERVED (seen on
  the real software, with a reference) or CANDIDATE (a guess the probe is meant
  to test). A rejected CANDIDATE is an observation, not a failure;
- nothing here is read by the conversion engine. Results go to
  `domain/canonical_tax.py` and the Evidence docs only after a human-checked
  real session.
- JDL account codes depend on the target company: the JDL writer refuses to
  write unless every role used has a code in the given map (fail-closed).

Usage:
    python -m accounting_converter.tools.evidence_coverage_probes manifest --out DIR
    python -m accounting_converter.tools.evidence_coverage_probes write --vendor freee --out DIR
    python -m accounting_converter.tools.evidence_coverage_probes write --vendor mf --out DIR
    python -m accounting_converter.tools.evidence_coverage_probes write --vendor jdl --jdl-accounts map.json --out DIR
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable, Mapping, Sequence

OBSERVED = "OBSERVED"
CANDIDATE = "CANDIDATE"
VENDORS = ("freee", "mf", "jdl")


@dataclass(frozen=True)
class Side:
    account: str  # role key, see ACCOUNT_NAMES
    amount: int  # tax-inclusive amount as written in the import file
    tax: str = "OUT"  # tax key, see TAX_LITERALS
    tax_amount: int | None = None  # explicit tax; None = leave the cell blank
    subaccount: str = ""
    department: str = ""
    partner: str = ""
    item: str = ""  # freee 品目
    tag: str = ""  # freee メモタグ / MF タグ
    memo: str = ""  # MF 仕訳メモ (journal level, first row only)


@dataclass(frozen=True)
class Row:
    debit: Side | None
    credit: Side | None
    description: str = ""


@dataclass(frozen=True)
class Case:
    case_id: str
    group: str
    purpose: str
    expect: str  # what we want to learn (an open question, not an assumed answer)
    rows: tuple[Row, ...]
    day: str = "+0"  # "+n" days from --base-date, or FY_START / FY_END / BEFORE_FY / ISO date
    closing: bool = False
    vendors: tuple[str, ...] = VENDORS
    utf8_only: bool = False  # contains characters outside CP932


def _s(account, amount, tax="OUT", tax_amount=None, **kw) -> Side:
    return Side(account, amount, tax, tax_amount, **kw)


def _r(debit, credit, description="") -> Row:
    return Row(debit, credit, description)


# ---------------------------------------------------------------------------
# Literals per vendor: (literal, status, reference)
# ---------------------------------------------------------------------------
_FT1 = "tests/evidence/freee_target_import_t1"
_FE = "docs/research/freee_journal_csv_public_spec.md (E4-E5C export)"
_MT1 = "tests/evidence/mf_target_import_t1"
_MFX = "docs/research/moneyforward_observed_evidence.md"
_JDL = "adapters/output/jdl/tax_semantics.py"
_JDLY = "yayoi_buddies_evidence_campaign.md"
_FP = "docs/development/evidence_collection_20261205_freee_mf.md"
_JP3 = "tests/evidence/coverage_jdl_pc3/README.md"

TAX_LITERALS: dict[str, dict[str, tuple[str, str, str]]] = {
    "freee": {
        "OUT": ("対象外", OBSERVED, _FT1),
        "SALES10": ("課税売上10%", OBSERVED, _FT1),
        "SALES8R": ("課税売上8%（軽）", OBSERVED, _FE),
        "PUR10": ("課対仕入10%", OBSERVED, _FT1),
        "PUR8R": ("課対仕入8%（軽）", OBSERVED, _FT1),
        # 非課税売上 did not match on import; the mapping screen offers 非課売上 (not imported by that literal yet).
        "NONTAX_SALES": ("非課売上", CANDIDATE, _FP),
        "NONTAX_PUR": ("非課仕入", OBSERVED, _FP),
        "EXPORT": ("輸出売上", OBSERVED, _FE),
        "PUR10_80": ("課対仕入（控80）10%", OBSERVED, _FE),
        "PUR10_70": ("課対仕入（控70）10%", OBSERVED, _FE),
        "PUR10_COMMON": ("共対仕入10%", OBSERVED, _FE),
        "PUR10_NONTAXSALES": ("非対仕入10%", OBSERVED, _FE),
        "SALES_RETURN10": ("課税売返10%", OBSERVED, _FP),
        "PUR_RETURN10": ("課対仕返10%", OBSERVED, _FP),
        "BAD_DEBT10": ("課税売倒10%", OBSERVED, _FP),
        # freee offered no 輸入消費税 name among its 69 options on the mapping screen.
        "IMPORT_NATIONAL": ("課対輸入仕入（国税）7.8%", CANDIDATE, ""),
    },
    "mf": {
        "OUT": ("対象外", OBSERVED, _MT1),
        "SALES10": ("課売 10%", OBSERVED, _MT1),
        "SALES8R": ("課売 (軽)8%", CANDIDATE, ""),
        "PUR10": ("課仕 10%", OBSERVED, _MT1),
        "PUR8R": ("課仕 (軽)8%", OBSERVED, _MT1),
        "NONTAX_SALES": ("非売", CANDIDATE, ""),
        "NONTAX_PUR": ("非仕", CANDIDATE, ""),
        "EXPORT": ("輸売", CANDIDATE, ""),
        # MF carries the 経過措置 in the インボイス column, not in the 税区分 name.
        "PUR10_80": ("課仕 10%", OBSERVED, _MT1),
        "PUR10_70": ("課仕 10%", OBSERVED, _MT1),
        "PUR10_COMMON": ("共-課仕 10%", OBSERVED, _MT1),
        "PUR10_NONTAXSALES": ("非-課仕 10%", CANDIDATE, ""),
        "SALES_RETURN10": ("課売-返還 10%", CANDIDATE, ""),
        "PUR_RETURN10": ("課仕-返還 10%", CANDIDATE, ""),
        "BAD_DEBT10": ("課売-貸倒 10%", CANDIDATE, ""),
        # 輸仕-国税 7.8% did not match on import; MF lists 輸入仕入-消費税額 7.8%.
        "IMPORT_NATIONAL": ("輸入仕入-消費税額 7.8%", CANDIDATE, _FP),
    },
    # JDL: (課区, 税区, 税入力方法) joined by "｜".
    "jdl": {
        "OUT": ("｜｜", OBSERVED, _JDL),
        "SALES10": ("売　上｜10%｜内税", OBSERVED, _JDL),
        "SALES8R": ("売　上｜軽減8%｜内税", OBSERVED, _JDL),
        "PUR10": ("仕　入｜10%｜内税", OBSERVED, _JDL),
        "PUR8R": ("仕　入｜軽減8%｜内税", OBSERVED, _JDL),
        "NONTAX_SALES": ("非売上｜｜", OBSERVED, _JDL),
        "NONTAX_PUR": ("非仕入｜｜", OBSERVED, _JDL),
        "EXPORT": ("輸出売｜｜", OBSERVED, _JDLY),
        "PUR10_80": ("仕　入｜10%免80｜内税", OBSERVED, _JDLY),
        "PUR10_70": ("仕　入｜10%免70｜内税", OBSERVED, _JP3),  # 0002, 1,100/70 kept (2026-12-06)
    },
}

# 80%控除 was imported into MF (no. 9609) and summed as 消費税 80 on 1,100 (2026-12-05).
_MF_INVOICE = {"PUR10_80": ("80%控除", OBSERVED), "PUR10_70": ("70%控除", CANDIDATE)}

ACCOUNT_NAMES: dict[str, dict[str, tuple[str, str]]] = {
    "freee": {
        "CASH": ("現金", OBSERVED), "BANK": ("普通預金", CANDIDATE), "SALES": ("売上高", OBSERVED),
        "SUPPLIES": ("消耗品費", OBSERVED), "MEETING": ("会議費", OBSERVED),
        "AR": ("売掛金", CANDIDATE), "AP": ("買掛金", CANDIDATE), "PURCHASE": ("仕入高", CANDIDATE),
        "FEES": ("支払手数料", CANDIDATE), "INTEREST_INCOME": ("受取利息", OBSERVED),
        "INTEREST_EXPENSE": ("支払利息", CANDIDATE), "TAXES": ("租税公課", CANDIDATE),
        "SALES_RETURN": ("売上値引・返品", CANDIDATE), "PUR_RETURN": ("仕入値引・返品", CANDIDATE),
        "BAD_DEBT": ("貸倒損失", CANDIDATE), "MISC_INCOME": ("雑収入", CANDIDATE),
        "TEMP_PAID_TAX": ("仮払消費税", OBSERVED), "COMMUNICATION": ("通信費", CANDIDATE),
    },
    "mf": {
        "CASH": ("現金", OBSERVED), "BANK": ("普通預金", OBSERVED), "SALES": ("売上高", OBSERVED),
        "SUPPLIES": ("備品・消耗品費", OBSERVED), "MEETING": ("会議費", OBSERVED),
        "AR": ("売掛金", CANDIDATE), "AP": ("買掛金", CANDIDATE), "PURCHASE": ("仕入高", CANDIDATE),
        "FEES": ("支払手数料", CANDIDATE), "INTEREST_INCOME": ("受取利息", CANDIDATE),
        "INTEREST_EXPENSE": ("支払利息", CANDIDATE), "TAXES": ("租税公課", CANDIDATE),
        "SALES_RETURN": ("売上値引高", CANDIDATE), "PUR_RETURN": ("仕入値引高", CANDIDATE),
        "BAD_DEBT": ("貸倒損失", CANDIDATE), "MISC_INCOME": ("雑収入", CANDIDATE),
        "TEMP_PAID_TAX": ("仮払消費税", CANDIDATE), "COMMUNICATION": ("通信費", CANDIDATE),
    },
}

# ---------------------------------------------------------------------------
# The catalog. Amounts are chosen so that floor / round / ceil differ where the
# group is about 端数 (e.g. 3,334 x 10/110 = 303.09.., 1,234 x 8/108 = 91.40..).
# ---------------------------------------------------------------------------
_NG = ("①㈱髙﨑№Ⅱⅲ～－∥")
CATALOG: tuple[Case, ...] = (
    # --- T: tax categories (1D1C) ---
    Case("U-T01", "tax", "課税売上10%・端数", "明示税額 1,010 の保持/再計算",
         (_r(_s("BANK", 11111), _s("SALES", 11111, "SALES10", 1010)),)),
    Case("U-T02", "tax", "課税売上8%（軽）", "軽減売上の名前と税額",
         (_r(_s("BANK", 10800), _s("SALES", 10800, "SALES8R", 800)),)),
    Case("U-T03", "tax", "課税仕入10%・端数（切捨303/切上304）", "端数設定と明示税額",
         (_r(_s("SUPPLIES", 3334, "PUR10", 303), _s("CASH", 3334)),)),
    Case("U-T04", "tax", "課税仕入8%（軽）・端数（切捨91/切上92）", "端数設定と明示税額",
         (_r(_s("MEETING", 1234, "PUR8R", 91), _s("CASH", 1234)),)),
    Case("U-T05", "tax", "非課税売上（受取利息）", "非課税売上の名前",
         (_r(_s("BANK", 500), _s("INTEREST_INCOME", 500, "NONTAX_SALES", 0)),)),
    Case("U-T06", "tax", "非課税仕入（支払利息）", "非課税仕入の名前",
         (_r(_s("INTEREST_EXPENSE", 1000, "NONTAX_PUR", 0), _s("BANK", 1000)),)),
    Case("U-T07", "tax", "対象外どうし（租税公課）", "両側対象外",
         (_r(_s("TAXES", 2000), _s("CASH", 2000)),)),
    Case("U-T08", "tax", "輸出売上", "輸出免税の名前",
         (_r(_s("AR", 50000), _s("SALES", 50000, "EXPORT", 0)),)),
    Case("U-T09", "tax", "経過措置80%（2026-09-30以前）", "控80の表し方と税額",
         (_r(_s("SUPPLIES", 1100, "PUR10_80", 80), _s("CASH", 1100)),), day="2026-09-30"),
    Case("U-T10", "tax", "経過措置70%（2026-10-01以降）", "控70の表し方と税額",
         (_r(_s("SUPPLIES", 1100, "PUR10_70", 70), _s("CASH", 1100)),), day="2026-10-01"),
    Case("U-T11", "tax", "個別対応 共通対応", "共対の名前",
         (_r(_s("COMMUNICATION", 2200, "PUR10_COMMON", 200), _s("CASH", 2200)),)),
    Case("U-T12", "tax", "個別対応 非課税売上対応", "非対の名前",
         (_r(_s("FEES", 3300, "PUR10_NONTAXSALES", 300), _s("CASH", 3300)),)),
    Case("U-T13", "tax", "売上返還10%", "返還の税区分があるか",
         (_r(_s("SALES_RETURN", 1100, "SALES_RETURN10", 100), _s("AR", 1100)),),
         vendors=("freee", "mf")),
    Case("U-T14", "tax", "仕入返還10%", "返還の税区分があるか",
         (_r(_s("AP", 1100), _s("PUR_RETURN", 1100, "PUR_RETURN10", 100)),),
         vendors=("freee", "mf")),
    Case("U-T15", "tax", "貸倒れ10%", "貸倒の税区分があるか",
         (_r(_s("BAD_DEBT", 11000, "BAD_DEBT10", 1000), _s("AR", 11000)),),
         vendors=("freee", "mf")),
    Case("U-T16", "tax", "輸入消費税（国税分）", "輸入の税区分と税額の書き方",
         (_r(_s("TEMP_PAID_TAX", 7800, "IMPORT_NATIONAL", 7800), _s("CASH", 7800)),),
         vendors=("freee", "mf")),
    # --- M: amounts ---
    Case("U-M01", "amount", "0円の行", "0円を受け付けるか",
         (_r(_s("SUPPLIES", 0, "PUR10", 0), _s("CASH", 0)),)),
    Case("U-M02", "amount", "マイナス金額", "負の金額を受け付けるか・どう登録されるか",
         (_r(_s("SUPPLIES", -1100, "PUR10", -100), _s("CASH", -1100)),)),
    Case("U-M03", "amount", "大きな金額（10桁）", "桁あふれ・表示",
         (_r(_s("BANK", 1234567890), _s("SALES", 1234567890, "SALES10", 112233444)),)),
    Case("U-M04", "amount", "税率と合わない税額（1,100に500）", "取込時に検査するか",
         (_r(_s("SUPPLIES", 1100, "PUR10", 500), _s("CASH", 1100)),)),
    Case("U-M05", "amount", "課税で税額空欄", "自動計算か0か",
         (_r(_s("SUPPLIES", 1100, "PUR10", None), _s("CASH", 1100)),)),
    # --- S: shapes ---
    Case("U-S01", "shape", "1D3C", "複合の保持と行順",
         (_r(_s("BANK", 3300), _s("SALES", 1100, "SALES10", 100), "1行目"),
          _r(None, _s("SALES", 1080, "SALES8R", 80), "2行目"),
          _r(None, _s("MISC_INCOME", 1120), "3行目"))),
    Case("U-S02", "shape", "3D1C（税率混在）", "複合の保持と行順",
         (_r(_s("SUPPLIES", 1100, "PUR10", 100), _s("CASH", 3280), "1行目"),
          _r(_s("MEETING", 1080, "PUR8R", 80), None, "2行目"),
          _r(_s("TAXES", 1100), None, "3行目"))),
    Case("U-S03", "shape", "2D3C（片側空欄が交互）", "空欄の側の扱い",
         (_r(_s("SUPPLIES", 2200, "PUR10", 200), _s("CASH", 1000), "1行目"),
          _r(None, _s("BANK", 1000), "2行目"),
          _r(_s("FEES", 330, "PUR10", 30), _s("AP", 530), "3行目"))),
    Case("U-S04", "shape", "17行の複合（JDL 16行制限の境界）", "行数上限",
         (_r(_s("SUPPLIES", 110, "PUR10", 10), _s("CASH", 1870), "1行目"),)
         + tuple(_r(_s("SUPPLIES", 110, "PUR10", 10), None, f"{i + 1}行目") for i in range(1, 17)),
         ),
    # --- D: dates ---
    Case("U-D01", "date", "期首日", "期首日を受け付けるか", (_r(_s("SUPPLIES", 1100, "PUR10", 100), _s("CASH", 1100)),),
         day="FY_START"),
    Case("U-D02", "date", "期末日", "期末日を受け付けるか", (_r(_s("SUPPLIES", 1100, "PUR10", 100), _s("CASH", 1100)),),
         day="FY_END"),
    Case("U-D03", "date", "決算整理仕訳", "決算整理の印と日付", (_r(_s("TAXES", 5000), _s("CASH", 5000)),),
         day="FY_END", closing=True),
    Case("U-D04", "date", "期外の日付（期首の前日）", "拒否のされ方", (_r(_s("TAXES", 1000), _s("CASH", 1000)),),
         day="BEFORE_FY"),
    # --- C: characters / descriptions ---
    Case("U-C01", "text", "機種依存文字（CP932内）", "文字の保持", (_r(_s("TAXES", 100), _s("CASH", 100), _NG),)),
    Case("U-C02", "text", "CP932にない文字（𠮷・絵文字）", "UTF-8取込での扱い",
         (_r(_s("TAXES", 100), _s("CASH", 100), "𠮷野家😀"),), vendors=("freee", "mf"), utf8_only=True),
    Case("U-C03", "text", "半角カナ・全角英数・記号", "変換されるか", (_r(_s("TAXES", 100), _s("CASH", 100), "ｶﾌﾞｼｷｶﾞｲｼｬ ＡＢＣ１２３ ｰ"),)),
    Case("U-C04", "text", "カンマ・ダブルクォート・改行", "CSVの引用と改行", (_r(_s("TAXES", 100), _s("CASH", 100), 'a,b "q"\nline2'),)),
    Case("U-C05", "text", "長い摘要（300字）", "上限と切り詰め", (_r(_s("TAXES", 100), _s("CASH", 100), "長" * 293),)),
    Case("U-C06", "text", "前後の空白", "空白の保持", (_r(_s("TAXES", 100), _s("CASH", 100), "  前後空白  "),)),
    # --- X: dimensions ---
    Case("U-X01", "dims", "まだ無い補助科目", "新しい補助の扱い（登録・拒否・割当）",
         (_r(_s("SUPPLIES", 1100, "PUR10", 100, subaccount="ＣＣ補助新規"), _s("CASH", 1100)),)),
    Case("U-X02", "dims", "まだ無い部門（両側）", "新しい部門の扱い",
         (_r(_s("SUPPLIES", 1100, "PUR10", 100, department="ＣＣ部門新規"), _s("CASH", 1100, department="ＣＣ部門新規")),)),
    Case("U-X03", "dims", "まだ無い取引先", "新しい取引先の扱い",
         (_r(_s("AR", 1100, partner="ＣＣ取引先新規"), _s("SALES", 1100, "SALES10", 100, partner="ＣＣ取引先新規")),),
         vendors=("freee", "mf")),
    Case("U-X04", "dims", "品目・メモタグ（freee）／タグ・メモ（MF）", "付帯情報の保持",
         (_r(_s("SUPPLIES", 1100, "PUR10", 100, item="ＣＣ品目", tag="ＣＣタグ1", memo="ＣＣメモ"), _s("CASH", 1100)),),
         vendors=("freee", "mf")),
)


def _validate_catalog() -> None:
    seen: set[str] = set()
    for case in CATALOG:
        assert case.case_id not in seen, case.case_id
        seen.add(case.case_id)
        debit = sum(r.debit.amount for r in case.rows if r.debit)
        credit = sum(r.credit.amount for r in case.rows if r.credit)
        assert debit == credit, (case.case_id, debit, credit)


_validate_catalog()


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------
@dataclass
class Settings:
    base_date: date
    fy_start: date
    fy_end: date
    first_voucher: int = 9501
    jdl_accounts: Mapping[str, Mapping[str, str]] = field(default_factory=dict)


def resolve_day(case: Case, settings: Settings) -> date:
    d = case.day
    if d == "FY_START":
        return settings.fy_start
    if d == "FY_END":
        return settings.fy_end
    if d == "BEFORE_FY":
        return settings.fy_start - timedelta(days=1)
    if d.startswith("+"):
        return settings.base_date + timedelta(days=int(d[1:]))
    return date.fromisoformat(d)


def cases_for(vendor: str) -> list[Case]:
    return [c for c in CATALOG if vendor in c.vendors]


def description(case: Case, row_index: int, row: Row) -> str:
    suffix = f"-L{row_index + 1}" if len(case.rows) > 1 else ""
    text = row.description or case.purpose
    return f"{case.case_id}{suffix} {text}"


def _tax(vendor: str, key: str) -> str:
    try:
        return TAX_LITERALS[vendor][key][0]
    except KeyError as exc:
        raise ProbeError(f"{vendor}: 税の書き方が未定義 {key}") from exc


class ProbeError(Exception):
    pass


def _freee_side(side: Side | None) -> list[str]:
    if side is None:
        return [""] * 14
    name = ACCOUNT_NAMES["freee"][side.account][0]
    tax = _tax("freee", side.tax)
    tax_amount = "" if side.tax_amount is None or side.tax == "OUT" else str(side.tax_amount)
    return [name, "", side.subaccount, side.partner, "", side.department, side.item, side.tag,
            "", "", "", str(side.amount), tax, tax_amount]


FREEE_HEADER = ["[表題行]", "日付", "伝票番号", "決算整理仕訳"] + [
    p + n for p in ("借方", "貸方") for n in (
        "勘定科目", "科目コード", "補助科目", "取引先", "取引先コード", "部門", "品目", "メモタグ",
        "セグメント1", "セグメント2", "セグメント3", "金額", "税区分", "税額")
] + ["摘要"]


def write_freee(cases: Sequence[Case], settings: Settings) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(FREEE_HEADER)
    for n, case in enumerate(cases):
        voucher = str(settings.first_voucher + n)
        day = resolve_day(case, settings).strftime("%Y/%m/%d")
        for i, row in enumerate(case.rows):
            w.writerow(["[明細行]", day, voucher, "1" if case.closing else ""]
                       + _freee_side(row.debit) + _freee_side(row.credit) + [description(case, i, row)])
    return out.getvalue()


MF_HEADER = [
    "取引No", "取引日", "借方勘定科目", "借方補助科目", "借方部門", "借方取引先", "借方税区分", "借方インボイス",
    "借方金額(円)", "借方税額", "貸方勘定科目", "貸方補助科目", "貸方部門", "貸方取引先", "貸方税区分",
    "貸方インボイス", "貸方金額(円)", "貸方税額", "摘要", "仕訳メモ", "タグ", "MF仕訳タイプ", "決算整理仕訳",
    "作成日時", "作成者", "最終更新日時", "最終更新者",
]


def _mf_side(side: Side | None) -> list[str]:
    if side is None:
        return [""] * 8
    name = ACCOUNT_NAMES["mf"][side.account][0]
    invoice = _MF_INVOICE.get(side.tax, ("", ""))[0]
    # MF ignores a written tax amount on import (mf_target_import_t1 O2); keep it
    # blank so the file matches what the writer would produce.
    return [name, side.subaccount, side.department, side.partner, _tax("mf", side.tax), invoice,
            str(side.amount), ""]


def write_mf(cases: Sequence[Case], settings: Settings) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(MF_HEADER)
    for n, case in enumerate(cases):
        voucher = str(settings.first_voucher + n)
        day = resolve_day(case, settings).strftime("%Y/%m/%d")
        for i, row in enumerate(case.rows):
            first = i == 0
            memo = next((s.memo for s in (row.debit, row.credit) if s and s.memo), "") if first else ""
            tag = next((s.tag for s in (row.debit, row.credit) if s and s.tag), "")
            w.writerow([voucher, day] + _mf_side(row.debit)[:8] + _mf_side(row.credit)[:8]
                       + [description(case, i, row), memo, tag, "", "1" if case.closing else "", "", "", "", ""])
    return out.getvalue()


JDL_HEADER = [
    "//識別フラグ", "伝番", "日付", "借方科目", "借方科目名称", "借方科目正式名称", "借方補助", "借方補助名称",
    "借方課区", "借方税区", "借方税入力方法", "借方金額", "借方消費税", "貸方科目", "貸方科目名称",
    "貸方科目正式名称", "貸方補助", "貸方補助名称", "貸方課区", "貸方税区", "貸方税入力方法", "貸方金額",
    "貸方消費税", "摘要", "借方取引科目", "貸方取引科目", "借方部門コード", "借方部門名称", "貸方部門コード",
    "貸方部門名称",
]


def _jdl_side(side: Side | None, accounts: Mapping[str, Mapping[str, str]]) -> list[str]:
    if side is None:
        return [""] * 10
    acc = accounts.get(side.account)
    if not acc or not acc.get("code"):
        raise ProbeError(f"JDL: 科目コードが未設定 {side.account}")
    kubun, zeiku, method = _tax("jdl", side.tax).split("｜")
    tax_amount = "0" if side.tax_amount is None or not kubun or not zeiku else str(side.tax_amount)
    if side.subaccount or side.department or side.partner:
        raise ProbeError("JDL: 補助・部門は登録済みのコードが要るため、この共通セットでは書かない")
    return [acc["code"], acc.get("name", ""), acc.get("name", ""), "", "", kubun, zeiku, method,
            str(side.amount), tax_amount]


def _jdl_flag(index: int, count: int) -> str:
    if count == 1:
        return "1111"
    if index == 0:
        return "1110"
    return "1101" if index == count - 1 else "1100"


def jdl_writable(case: Case) -> bool:
    if "jdl" not in case.vendors:
        return False
    for row in case.rows:
        for side in (row.debit, row.credit):
            if side and side.tax not in TAX_LITERALS["jdl"]:
                return False  # e.g. 個別対応: depends on the JDL company's 課税方式
            if side and (side.subaccount or side.department or side.partner or side.item or side.tag):
                return False
    return True


def write_jdl(cases: Sequence[Case], settings: Settings) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow(JDL_HEADER)
    for case in cases:
        day = resolve_day(case, settings).strftime("%Y%m%d")
        for i, row in enumerate(case.rows):
            d = _jdl_side(row.debit, settings.jdl_accounts)
            c = _jdl_side(row.credit, settings.jdl_accounts)
            w.writerow([_jdl_flag(i, len(case.rows)), "", day] + d[:3] + d[3:5] + d[5:10]
                       + c[:3] + c[3:5] + c[5:10] + [description(case, i, row), "", "", "", "", "", ""])
    return out.getvalue()


def manifest_rows(vendor: str | None = None) -> list[dict[str, str]]:
    rows = []
    for case in CATALOG:
        lits = []
        for v in VENDORS:
            if v not in case.vendors:
                continue
            statuses = set()
            for row in case.rows:
                for side in (row.debit, row.credit):
                    if side is None:
                        continue
                    entry = TAX_LITERALS.get(v, {}).get(side.tax)
                    statuses.add(entry[1] if entry else "UNDEFINED")
                    if v in ACCOUNT_NAMES:
                        statuses.add(ACCOUNT_NAMES[v][side.account][1])
            lits.append(f"{v}:{'CANDIDATE' if 'CANDIDATE' in statuses or 'UNDEFINED' in statuses else 'OBSERVED'}")
        if vendor and vendor not in case.vendors:
            continue
        rows.append({
            "case_id": case.case_id, "group": case.group, "purpose": case.purpose, "expect": case.expect,
            "rows": str(len(case.rows)), "day": case.day, "vendors": " ".join(case.vendors),
            "literal_status": " ".join(lits), "jdl_common_set": "yes" if jdl_writable(case) else "no",
        })
    return rows


def _encode(text: str, encoding: str) -> bytes:
    return text.encode(encoding)


def write_vendor(vendor: str, out_dir: Path, settings: Settings) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    cases = cases_for(vendor)
    if vendor == "freee":
        path = out_dir / "freee_generic_import_utf8.csv"
        path.write_bytes(_encode(write_freee(cases, settings), "utf-8"))
        written.append(path)
    elif vendor == "mf":
        path = out_dir / "mf_journal_import_utf8.csv"
        path.write_bytes(_encode(write_mf(cases, settings), "utf-8"))
        written.append(path)
        cp932_cases = [c for c in cases if not c.utf8_only]
        path2 = out_dir / "mf_journal_import_cp932.csv"
        path2.write_bytes(_encode(write_mf(cp932_cases, settings), "cp932"))
        written.append(path2)
    elif vendor == "jdl":
        jcases = [c for c in cases if jdl_writable(c) and not c.utf8_only]
        path = out_dir / "jdl_import_cp932.csv"
        path.write_bytes(_encode(write_jdl(jcases, settings), "cp932"))
        written.append(path)
    else:
        raise ProbeError(f"unknown vendor {vendor}")
    return written


def write_manifest(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "manifest.csv"
    rows = manifest_rows()
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")
    return path


def main(argv: Iterable[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("manifest")
    m.add_argument("--out", required=True, type=Path)
    wp = sub.add_parser("write")
    wp.add_argument("--vendor", required=True, choices=VENDORS)
    wp.add_argument("--out", required=True, type=Path)
    wp.add_argument("--base-date", default="2026-12-11")
    wp.add_argument("--fy-start", required=True, help="取込先の会計期間の開始日 (YYYY-MM-DD)")
    wp.add_argument("--fy-end", required=True)
    wp.add_argument("--first-voucher", type=int, default=9501)
    wp.add_argument("--jdl-accounts", type=Path, help='JSON: {"CASH": {"code": "1111", "name": "現金"}, ...}')
    args = p.parse_args(list(argv) if argv is not None else None)
    try:
        if args.cmd == "manifest":
            print(write_manifest(args.out))
            return 0
        accounts = json.loads(args.jdl_accounts.read_text(encoding="utf-8")) if args.jdl_accounts else {}
        settings = Settings(date.fromisoformat(args.base_date), date.fromisoformat(args.fy_start),
                            date.fromisoformat(args.fy_end), args.first_voucher, accounts)
        for path in write_vendor(args.vendor, args.out, settings):
            print(path)
        return 0
    except ProbeError as exc:
        print(f"STOP: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
