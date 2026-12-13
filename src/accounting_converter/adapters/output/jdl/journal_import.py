"""JDL IBEX 出納帳 35.5「仕訳データ CSV 入力」（30列）の、変換ツール向けの軽い書き出し（試行版）.

MF→JDL の本番経路（adapters.output.jdl.preflight / JDLOutputAdapter）は会社ごとのマスタ・承認・
Evidence に縛られた重い経路。こちらは「科目一覧（コード 名称）＋確認シート」だけで動く、
freee など新しい入力元のための書き出し。2026-12-06 に JDL エビデンス用会社 0002（税抜・一括比例・切捨て）へ
freee→JDL の3仕訳を取り込み、再Exportと check-jdl で一致（tests/evidence/freee_to_jdl_t2）。

書くもの（根拠）:
- 列・識別フラグ（1111 / 1110・1100・1101）・日付 YYYYMMDD・金額は税込: profiles.jdl_official（公式仕様）
- 科目はコードだけを書く（取扱説明書: コード・名称・正式名称のいずれか1つで取り込める）
- 税: canonical_tax の JDL 表（「課区｜税区｜税入力方法」。MF→JDL の実機往復と 0002 の共通Probe で取り込んだ組み合わせ:
  仕入 10%・軽減8%、売上 10%（外税）・軽減8%、非売上、非仕入、経過措置 10%免80・10%免70、対象外）
- 消費税は明示する。JDL の端数（切捨て）で計算し直した値と同じときだけ通す（違う値を JDL が保つかは未確認）
- 摘要: 長さは確認済みの規則（profiles.jdl_official.jdl_description_fits: 全角32文字・CP932 64バイトまで）。
  0002 の実機（tests/evidence/coverage_jdl_pc3 README §5）で髙・﨑・ⅲ が「・」に、末尾の空白が削除されたため、
  profiles.jdl_official.jdl_replaced_characters（CP932 の IBM 拡張）に当たる文字と末尾の空白も止める。

補助: コードだけを書く（「確定する補助科目」か科目一覧の「8621-0001 名称」の形で指定）。2026-12-06 に 0002 の
8621-0001 へ取り込み、再Exportと check-jdl で一致（tests/evidence/jdl_subaccount_freee_t1）。

止めるもの: 未確定の科目、補助コードが数字でない・2か所で指定、部門・取引先・決算整理、知らない税区分、税額なし・端数が違う税額、
課税でない行の税額、0以下や小数の金額、摘要の長さ・文字、Shift_JIS で表せない文字、貸借不一致。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Mapping, Sequence

from accounting_converter.adapters.output.freee.generic_import import AccountKey, FreeeAccount as TargetAccountChoice
from accounting_converter.application import jdl_company_messages as messages
from accounting_converter.domain import canonical_tax as ct
from accounting_converter.domain.journal import JournalEntry, JournalLine, Side
from accounting_converter.domain.journal_rows import LINE_COUNTERPARTY_KEY, journal_physical_rows
from accounting_converter.domain.source_information import ENTRY_CLOSING_ADJUSTMENT_KEY
from accounting_converter.profiles.jdl_official import (
    jdl_description_fits,
    jdl_replaced_characters,
    jdl_ibex_cashbook_official_journal_import_spec,
)

COLUMN_COUNT = 30
ACCEPTED_TAX_METHODS = ("一括比例配分", "全額控除", "個別対応方式")
INDIVIDUAL = "個別対応方式"
# 個別対応方式の会社: 用途区分は課区そのもの（仕　入＝課税売上対応、仕非売、仕共通）。元の税区分の用途区分をそのまま使う
# （利用者が「元の会社も個別対応方式」と確かめたときだけ。振り分けは自動ではしない）。
# 0007（税抜・個別）: 仕　入／仕非売／仕共通 × 10%・軽減8%・内税・明示税額が取込・再Exportで一致。
# 0003（税込・個別）: 仕　入／仕非売／仕共通 × 10%（方法空欄・消費税0）と、売　上 10%・軽減8%・非仕入・対象外が一致。
_INDIVIDUAL_SPLIT = (ct.Allocation.COMMON, ct.Allocation.NON_TAXABLE)
_INDIVIDUAL_INCLUSIVE_SPLIT_OBSERVED = (
    ct.purchase("10", allocation=ct.Allocation.COMMON), ct.purchase("10", allocation=ct.Allocation.NON_TAXABLE),
)
FLOOR_ROUNDING = "切捨て"
HALF_UP_ROUNDING = "四捨五入"
CEILING_SALES_HALF_UP_PURCHASE_ROUNDING = "売上切上げ・仕入四捨五入"
OBSERVED_ROUNDINGS = (FLOOR_ROUNDING, HALF_UP_ROUNDING, CEILING_SALES_HALF_UP_PURCHASE_ROUNDING)
# JDL の会社の端数処理（売上, 仕入）。JDL は送った消費税をどの端数設定でもそのまま保持する
# （0005 四捨五入／四捨五入: tests/evidence/coverage_jdl_pc3_settings §4、0009 売上切上げ／仕入四捨五入:
# tests/evidence/mf_jdl_0009_manufacturing_rounding）。なので書き出しでは、元の税額が会社の端数処理で計算した額と
# 一致するときだけ書き、違えば止める（黙って JDL と違う税額にしない）。切捨て以外は、実機で確かめた
# 税抜経理・原則課税・一括比例配分の会社だけ（0005・0009）。JDL の仕入には切上げの選択肢がない。
_ROUNDING_MODES = {
    FLOOR_ROUNDING: (ROUND_FLOOR, ROUND_FLOOR),
    HALF_UP_ROUNDING: (ROUND_HALF_UP, ROUND_HALF_UP),
    CEILING_SALES_HALF_UP_PURCHASE_ROUNDING: (ROUND_CEILING, ROUND_HALF_UP),
}
# 書き出し先の JDL の会社の経理方式・課税方式。この書き出しが実機で確かめたのは 0002（税抜経理・原則課税）だけ。
# 税込経理の会社は税入力方法が空欄・消費税0、簡易課税の会社は売上の課区が売一種〜売六種でないとファイル全体を
# 拒否する（0003・0004・0008 の実機、tests/evidence/jdl_taxincl_multigroup・jdl_taxincl_simplified）。
JDL_COMPANIES = ("税抜経理・原則課税", "税込経理・原則課税", "税抜経理・簡易課税", "税込経理・簡易課税")
TAX_EXCLUSIVE = "税抜経理・原則課税"
TAX_INCLUSIVE = "税込経理・原則課税"
SIMPLIFIED_EXCLUSIVE = "税抜経理・簡易課税"
SIMPLIFIED_INCLUSIVE = "税込経理・簡易課税"
WRITABLE_COMPANIES = JDL_COMPANIES
SIMPLIFIED_COMPANIES = (SIMPLIFIED_EXCLUSIVE, SIMPLIFIED_INCLUSIVE)
INCLUSIVE_COMPANIES = (TAX_INCLUSIVE, SIMPLIFIED_INCLUSIVE)
# 簡易課税の会社: 売上の課区は「売　上」を拒否し、「売一種」〜「売六種」を仕訳ごとに受け付ける（0004 簡易・税抜:
# 内税・外税・明示税額は 0002 と同じに保持、coverage_jdl_pc3_settings。0008 簡易・税込: jdl_taxincl_simplified）。
# どの事業区分かは税務判断なので、利用者が確かめた主たる事業区分をすべての課税売上に使う（MF→JDL の PR 54 と同じ:
# 候補を出して人が確かめる。仕訳ごとの区分は自動では分けない）。
SIMPLIFIED_CATEGORIES = ("第一種", "第二種", "第三種", "第四種", "第五種", "第六種")
SIMPLIFIED_SALES_SCOPES = {category: f"売{category[1]}種" for category in SIMPLIFIED_CATEGORIES}
# freee の簡易課税の事業区分つきの売上（課売上一10% など）: 元の会社が仕訳ごとに付けた事業区分なので、その区分の売N種で
# 書く（主たる事業区分では書き換えない）。根拠: freee 自身の JDL 形式が 課区 61/65/64 で出した（freee E6 S）、JDL 簡易の
# 会社が 売N種 を仕訳ごとに受け付けた（0004・0008）。簡易課税でない JDL の会社へは書かない（止める）。
_FREEE_SIMPLIFIED_SALES = {
    f"課売上{category[1]}{rate}": (base, category)
    for category in SIMPLIFIED_CATEGORIES
    for rate, base in (("10%", "課税売上10%"), ("8%（軽）", "課税売上8%（軽）"))
}
# 税込経理・原則課税の会社: 課区・税区はそのまま、税入力方法は空欄、消費税は 0 で書く。JDL は会社の端数（切捨て）で
# 税額を計算し直す（tests/evidence/jdl_taxincl_recompute_t1: 0003 の消費税集計表で 4 行とも切捨て）。元の税額が
# その計算と同じ行だけ通すので、税額は変わらない。0003 で取込・再Exportを確かめた区分だけ（jdl_taxincl_multigroup）。
# 簡易課税の会社で取込・再Exportを確かめた区分（0004・0008 の両方にあるもの）
_SIMPLIFIED_OBSERVED = (
    ct.OUT_OF_SCOPE,
    ct.purchase("10"), ct.purchase("8", True), ct.sales("10"), ct.sales("8", True),
    ct.CanonicalTax(ct.Direction.PURCHASE, ct.Taxability.NON_TAXABLE),
    ct.CanonicalTax(ct.Direction.SALES, ct.Taxability.NON_TAXABLE),
)
_TAX_INCLUSIVE_OBSERVED = (
    ct.OUT_OF_SCOPE,
    ct.purchase("10"), ct.purchase("8", True), ct.sales("10"), ct.sales("8", True),
    ct.CanonicalTax(ct.Direction.PURCHASE, ct.Taxability.NON_TAXABLE),
)


# 返還・貸倒（EVID-JDL-RETURNS-BADDEBT-0002-ROUNDTRIP-001, tests/evidence/jdl_returns_baddebt_0002_t1）: 0002（税抜・
# 原則・一括比例・切捨て）で、1対1 の仕訳を CSV で取り込み、再Exportで課区・税区・税入力方法・税額が一致した形だけ。
# （向き, 種類） → （書いた側, 補助が要るか）。売上返は補助のある 6121-0001 でだけ確かめた（補助のない売上の科目は未確認）。
_ADJUSTMENT_SIDES = {
    (ct.Direction.SALES, ct.Adjustment.RETURN): (Side.DEBIT, True),
    (ct.Direction.PURCHASE, ct.Adjustment.RETURN): (Side.CREDIT, False),
    (ct.Direction.SALES, ct.Adjustment.BAD_DEBT): (Side.DEBIT, False),
}


def description_problem(text: str) -> str | None:
    """JDL が黙って変える摘要なら、その理由コード（文字の規則は profiles.jdl_official と共通）."""
    try:
        text.encode("cp932")
    except UnicodeEncodeError:
        return "HUMAN:JDL_DESCRIPTION_NOT_SHIFT_JIS"
    if jdl_replaced_characters(text):
        return "HUMAN:JDL_DESCRIPTION_CHARACTER_REPLACED"
    if not jdl_description_fits(text):
        return "HUMAN:JDL_DESCRIPTION_TOO_LONG"
    if text != text.rstrip():
        return "HUMAN:JDL_DESCRIPTION_TRAILING_SPACE"
    return None


@dataclass
class JdlEntryPlan:
    entry_id: str
    rows: list[list[str]] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return not self.blockers


class JdlJournalImportError(RuntimeError):
    pass


def split_account(value: str) -> tuple[str, str]:
    """科目一覧の1行「7311 消耗品費」→（コード, 名称）。"""
    code, _, name = value.strip().partition(" ")
    return code, name.strip()


def account_and_sub(target: TargetAccountChoice) -> tuple[str, str]:
    """確定した科目から（科目コード, 補助コード）。補助は「確定する補助科目」の欄（「0001 名称」か「0001」）か、
    科目一覧の「8621-0001 名称」の形（科目-補助）で指定する。補助なしは空."""
    code, _ = split_account(target.account)
    sub = ""
    if "-" in code:
        code, _, sub = code.partition("-")
    if target.sub_account:
        if sub:
            return code, "?"  # 2か所で指定: どちらか分からない
        sub, _ = split_account(target.sub_account)
    return code, sub


def _integer(value: Decimal | None) -> int | None:
    if value is None or value != value.to_integral_value():
        return None
    return int(value)


def floor_tax(amount: int, rate: str) -> int:
    return company_tax(amount, rate, ROUND_FLOOR)


def company_tax(amount: int, rate: str, mode: str) -> int:
    r = Decimal(rate)
    return int((Decimal(amount) * r / (Decimal(100) + r)).to_integral_value(rounding=mode))


def rounding_mode(rounding: str, tax: ct.CanonicalTax) -> str:
    sales, purchase = _ROUNDING_MODES[rounding]
    return sales if tax.direction is ct.Direction.SALES else purchase


# 経過措置（免80・免70）: JDL の消費税欄は控除できる額。0002 では 1,100／80・70 がそのまま戻った。
# 端数の出し方（10%税額を出してから掛けるか、まとめて掛けるか）は未確認なので、どちらでも同じ値になるときだけ通す。
_TRANSITIONAL_SHARE = {ct.Invoice.DEDUCT_80: Decimal("0.8"), ct.Invoice.DEDUCT_70: Decimal("0.7")}


def expected_tax(amount: int, tax: ct.CanonicalTax, rounding: str = FLOOR_ROUNDING) -> int | None:
    """JDL の会社の端数処理で計算した消費税。端数の出し方で値が割れるときは None."""
    share = _TRANSITIONAL_SHARE.get(tax.invoice)
    if share is None:
        return company_tax(amount, tax.rate, rounding_mode(rounding, tax))
    if rounding != FLOOR_ROUNDING:
        return None  # 経過措置は切捨ての会社でしか確かめていない
    full = floor_tax(amount, tax.rate)
    stepwise = int((Decimal(full) * share).to_integral_value(rounding=ROUND_FLOOR))
    r = Decimal(tax.rate)
    direct = int((Decimal(amount) * r / (Decimal(100) + r) * share).to_integral_value(rounding=ROUND_FLOOR))
    return stepwise if stepwise == direct else None


def _side(
    line: JournalLine | None,
    source_vendor: str,
    accounts: Mapping[AccountKey, TargetAccountChoice],
    blockers: list[str],
    probe: bool = False,
    company: str = TAX_EXCLUSIVE,
    simplified_category: str | None = None,
    individual: bool = False,
    rounding: str = FLOOR_ROUNDING,
    adjustment_allowed: bool = False,
) -> list[str]:
    """[科目, 科目名称, 正式名称, 補助, 補助名称, 課区, 税区, 税入力方法, 金額, 消費税]

    `adjustment_allowed`: 返還・貸倒を書いてよい会社・仕訳の形か（plan_entries が決める。_ADJUSTMENT_SIDES も参照）."""
    if line is None:
        return ["", "", "", "", "", "", "", "", "0", ""]
    empty = ["", "", "", "", "", "", "", "", "0", "0"]
    target = accounts.get((line.account or "", line.sub_account or None))
    if target is None:
        blockers.append(f"HUMAN:ACCOUNT_MAPPING:{line.account}/{line.sub_account or ''}")
        return empty
    code, sub = account_and_sub(target)
    if not code.isdigit() or len(code) > 4:
        blockers.append("HUMAN:JDL_ACCOUNT_CODE_MISSING")
        return empty
    if sub and (not sub.isdigit() or len(sub) > 4):
        blockers.append("HUMAN:JDL_SUBACCOUNT_CODE_MISSING")
        return empty
    if line.department:
        blockers.append("SYSTEM_EVIDENCE:JDL_TARGET_DEPARTMENT_UNVERIFIED")
    if line.metadata.get(LINE_COUNTERPARTY_KEY):
        blockers.append("SYSTEM_EVIDENCE:JDL_TARGET_COUNTERPARTY_NO_COLUMN")
    amount = _integer(line.amount)
    if amount is None or amount <= 0:
        blockers.append("SYSTEM_EVIDENCE:JDL_TARGET_AMOUNT_NOT_POSITIVE_INTEGER")
        return empty
    tax = line.tax_info
    if tax is None or not tax.category:
        blockers.append("SYSTEM_EVIDENCE:SOURCE_TAX_BLANK")
        return empty
    source_category, line_business_category = tax.category, None
    if source_vendor == ct.FREEE and tax.category in _FREEE_SIMPLIFIED_SALES:
        source_category, line_business_category = _FREEE_SIMPLIFIED_SALES[tax.category]
        if company not in SIMPLIFIED_COMPANIES:
            blockers.append(f"HUMAN:JDL_SIMPLIFIED_SALES_TO_GENERAL_COMPANY:{tax.category}")
            return empty
    source = ct.lookup(source_vendor, source_category, tax.invoice_classification)
    entry = ct.target_entry(ct.JDL, source.tax, ct.EvidenceLevel.OBSERVED_EXPORT) if source else None
    if entry is None:
        blockers.append(f"SYSTEM_EVIDENCE:JDL_TAX_NAME_UNVERIFIED:{tax.category}")
        return empty
    if entry.tax.adjustment is not ct.Adjustment.NONE:
        shape = _ADJUSTMENT_SIDES.get((entry.tax.direction, entry.tax.adjustment))
        if not adjustment_allowed:
            blockers.append(f"SYSTEM_EVIDENCE:JDL_ADJUSTMENT_COMPANY_UNVERIFIED:{tax.category}")
            return empty
        if shape is None or line.side is not shape[0] or (shape[1] and not sub):
            blockers.append(f"SYSTEM_EVIDENCE:JDL_ADJUSTMENT_SHAPE_UNVERIFIED:{tax.category}")
            return empty
    split = entry.tax.allocation in _INDIVIDUAL_SPLIT
    if split and not individual:
        # 仕共通・仕非売は個別対応方式の会社だけの課区
        blockers.append(f"SYSTEM_EVIDENCE:JDL_TAX_NAME_UNVERIFIED:{tax.category}")
        return empty
    if split and company in INCLUSIVE_COMPANIES and entry.tax not in _INDIVIDUAL_INCLUSIVE_SPLIT_OBSERVED:
        blockers.append(f"SYSTEM_EVIDENCE:JDL_TAX_INCLUSIVE_TAX_UNVERIFIED:{tax.category}")
        return empty
    scope, category, method = entry.name.split("｜")
    inclusive = company in INCLUSIVE_COMPANIES
    if company in SIMPLIFIED_COMPANIES:
        if entry.tax not in _SIMPLIFIED_OBSERVED:
            blockers.append(f"SYSTEM_EVIDENCE:JDL_SIMPLIFIED_TAX_UNVERIFIED:{tax.category}")
            return empty
        if entry.tax.direction is ct.Direction.SALES and entry.tax.taxed:
            scope = SIMPLIFIED_SALES_SCOPES[line_business_category or simplified_category or ""]
    if inclusive:
        if company == TAX_INCLUSIVE and not split and entry.tax not in _TAX_INCLUSIVE_OBSERVED:
            blockers.append(f"SYSTEM_EVIDENCE:JDL_TAX_INCLUSIVE_TAX_UNVERIFIED:{tax.category}")
            return empty
        method = ""  # 税込経理の会社は税入力方法 空欄・消費税 0 だけを受け付ける（0003）
    tax_text = "0"
    if entry.tax.taxed:
        tax_amount = _integer(tax.tax_amount)
        if tax_amount is None:
            blockers.append("SYSTEM_EVIDENCE:JDL_TARGET_TAX_AMOUNT_MISSING")
            return empty
        if ct.transitional_full_tax(source_vendor, entry.tax):
            # 元は 10% の全額、JDL の免80・免70 は控除できる額。そのまま写すと税額の意味が変わる
            blockers.append(f"SYSTEM_EVIDENCE:TRANSITIONAL_TAX_MEANING_DIFFERS:{tax.category}")
            return empty
        expected = expected_tax(amount, entry.tax, rounding)
        if expected is None:
            blockers.append("SYSTEM_EVIDENCE:JDL_TRANSITIONAL_TAX_ROUNDING_UNVERIFIED")
            return empty
        if tax_amount != expected:
            blockers.append(f"HUMAN:JDL_TAX_WOULD_CHANGE:{tax_amount}→{expected}")
            return empty
        tax_text = "0" if inclusive else str(tax_amount)
    elif tax.tax_amount not in (None, Decimal("0")):
        blockers.append("SYSTEM_EVIDENCE:TAX_AMOUNT_ON_UNTAXED_LINE")
        return empty
    return [code, "", "", sub, "", scope, category, method, str(amount), tax_text]


# 税率の混ざった課税の行がある複合仕訳で、実機で確かめた形（EVID-FREEE-JDL-35-5-MIXED-RATE-0002-ROUNDTRIP-001、
# tests/evidence/freee_jdl_mixed_rate_0002_t1）。行ごとに（借方, 貸方）の種類。並びも含めてこのとおりの仕訳だけを通す。
# 会社は 0002 と同じ 税抜・原則・一括比例配分・切捨て だけ（端数の出る金額は切捨てでしか確かめていない）。
_MIXED_COMPOUND_SHAPES = frozenset({
    (("OUT", "S10"), (None, "S8R")),   # M1 売上の税率混在 1D2C
    (("P10", "OUT"), ("P8R", None)),   # M2 仕入の税率混在 2D1C
    (("P8R", "OUT"), ("P10", None)),   # M3 同（並びが逆、端数）
    (("P10", "S10"), ("OUT", None)),   # M4 売上と仕入が同じ仕訳
})
_MIXED_KINDS = {
    ct.purchase("10"): "P10", ct.purchase("8", True): "P8R", ct.sales("10"): "S10", ct.sales("8", True): "S8R",
    ct.OUT_OF_SCOPE: "OUT",
}


def _mixed_compound_verified(entry: JournalEntry, source_vendor: str, accounts: Mapping[AccountKey, TargetAccountChoice],
                             *, company: str, tax_method: str, rounding: str) -> bool:
    if company != TAX_EXCLUSIVE or tax_method != "一括比例配分" or rounding != "切捨て":
        return False
    rows = journal_physical_rows(entry)
    if rows is None:
        return False
    # 往復した仕訳はどの行も補助なし。元の補助、または書き出し先の補助が1行でもあれば通さない
    for line in entry.lines:
        target = accounts.get((line.account or "", line.sub_account or None))
        if line.sub_account or target is None or account_and_sub(target)[1]:
            return False

    def kind(line):
        if line is None:
            return None
        if line.tax_info is None or not line.tax_info.category:
            return "?"
        source = ct.lookup(source_vendor, line.tax_info.category, line.tax_info.invoice_classification)
        return _MIXED_KINDS.get(source.tax, "?") if source else "?"

    return tuple((kind(row.debit), kind(row.credit)) for row in rows) in _MIXED_COMPOUND_SHAPES


def plan_entries(
    entries: Sequence[JournalEntry],
    source_vendor: str,
    accounts: Mapping[AccountKey, TargetAccountChoice],
    *,
    tax_method: str,
    rounding: str,
    probe: bool = False,
    company: str = TAX_EXCLUSIVE,
    simplified_category: str | None = None,
    individual_confirmed: bool = False,
) -> list[JdlEntryPlan]:
    """`tax_method` / `rounding`: JDL の会社の仕入税額控除の方式と端数処理（利用者が確かめた値）。
    `probe` は互換のために受け取るだけ（2026-12-06 の実機確認で、補助を含め検証用の制限は外した）."""
    if company not in SIMPLIFIED_COMPANIES and tax_method not in ACCEPTED_TAX_METHODS:  # 簡易課税には控除方式がない
        raise JdlJournalImportError(
            f"JDL の会社の仕入税額控除の方式「{tax_method}」にはまだ対応していません（対応: {'、'.join(ACCEPTED_TAX_METHODS)}）"
        )
    if company not in WRITABLE_COMPANIES:
        raise JdlJournalImportError(
            messages.unverified_company(company, '、'.join(WRITABLE_COMPANIES))
        )
    individual = company not in SIMPLIFIED_COMPANIES and tax_method == INDIVIDUAL
    if individual and not individual_confirmed:
        raise JdlJournalImportError(
            "個別対応方式の JDL の会社に書くときは、元の会社も個別対応方式であることを確かめてください"
            "（用途区分は元の税区分のまま使います。自動では振り分けません）"
        )
    if company in SIMPLIFIED_COMPANIES and simplified_category not in SIMPLIFIED_CATEGORIES:
        raise JdlJournalImportError(
            messages.SIMPLIFIED_CATEGORY_NEEDED
        )
    if rounding not in OBSERVED_ROUNDINGS:
        raise JdlJournalImportError(
            f"JDL の会社の端数処理「{rounding}」はまだ確認していません（確認済み: {'、'.join(OBSERVED_ROUNDINGS)}）"
        )
    if rounding != FLOOR_ROUNDING and (company != TAX_EXCLUSIVE or tax_method != "一括比例配分"):
        raise JdlJournalImportError(
            f"JDL の端数処理「{rounding}」は、税抜経理・原則課税・一括比例配分の会社でだけ確かめています"
            "（ほかの会社の設定では、端数処理が切捨てのときだけ書き出せます）"
        )
    plans: list[JdlEntryPlan] = []
    adjustment_allowed = company == TAX_EXCLUSIVE and tax_method == "一括比例配分" and rounding == FLOOR_ROUNDING
    for entry in entries:
        plan = JdlEntryPlan(entry.id)
        plans.append(plan)
        if entry.metadata.get(ENTRY_CLOSING_ADJUSTMENT_KEY):
            plan.blockers.append("SYSTEM_EVIDENCE:JDL_TARGET_CLOSING_UNVERIFIED")
        if not entry.is_balanced():
            plan.blockers.append("SYSTEM_EVIDENCE:UNBALANCED")
        # freee の 8%・10% が混ざった仕訳（税区分ごとの消費税の行を戻したもの）: 課税の行が複数ある複合仕訳を JDL に
        # 取り込めるかは、この書き出しではまだ実機で確かめていない（MF→JDL の 2D1C は移行の画面の別の書き出し）
        if entry.metadata.get("freee_tax_rows_merged_per_category") and not _mixed_compound_verified(
                entry, source_vendor, accounts, company=company, tax_method=tax_method, rounding=rounding):
            plan.blockers.append("SYSTEM_EVIDENCE:JDL_MIXED_TAX_COMPOUND_UNVERIFIED")
        rows = journal_physical_rows(entry)
        if rows is None:
            plan.blockers.append("SYSTEM_IMPLEMENTATION:PHYSICAL_ROWS_MISSING")
            continue
        day = entry.date.strftime("%Y%m%d")
        for index, row in enumerate(rows):
            problem = description_problem(row.description)
            if problem:
                plan.blockers.append(problem)
            debit = _side(row.debit, source_vendor, accounts, plan.blockers, probe, company, simplified_category,
                          individual, rounding, adjustment_allowed and len(rows) == 1)
            credit = _side(row.credit, source_vendor, accounts, plan.blockers, probe, company, simplified_category,
                           individual, rounding, adjustment_allowed and len(rows) == 1)
            if len(rows) == 1:
                flag = "1111"
            else:
                flag = "1110" if index == 0 else ("1101" if index == len(rows) - 1 else "1100")
            plan.rows.append([flag, "", day, *debit, *credit, row.description, "", "", "", "", "", ""])
        plan.blockers = list(dict.fromkeys(plan.blockers))
        if plan.blockers:
            plan.rows = []
    return plans


def render(plans: Sequence[JdlEntryPlan]) -> str:
    blocked = [plan.entry_id for plan in plans if not plan.ready]
    if blocked:
        raise JdlJournalImportError(f"{len(blocked)} journal(s) are not READY; nothing is written")
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(jdl_ibex_cashbook_official_journal_import_spec().column_names)
    for plan in plans:
        for row in plan.rows:
            assert len(row) == COLUMN_COUNT
        writer.writerows(plan.rows)
    return buffer.getvalue()
