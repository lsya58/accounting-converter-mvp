"""Source- and target-neutral tax codes (the conversion hub for 税区分).

Design: docs/design/canonical_tax_hub.md.

Each accounting software keeps a table "its own 税区分 name (+ invoice column)
<-> CanonicalTax". A conversion goes source name -> CanonicalTax -> target
name. A name missing from either table, or a target entry not observed on the
real target, is a stop (fail-closed): nothing is guessed from similar names.

The tables hold only names observed on real screens / files. Every entry says
where it was observed. This module is not used by the JDL output path; the JDL
target keeps its own Evidence (`adapters/output/jdl/tax_semantics.py`).
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Direction(str, Enum):
    SALES = "SALES"
    PURCHASE = "PURCHASE"
    NONE = "NONE"


class Taxability(str, Enum):
    TAXABLE = "TAXABLE"
    NON_TAXABLE = "NON_TAXABLE"
    EXPORT_EXEMPT = "EXPORT_EXEMPT"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


class Allocation(str, Enum):
    """仕入の用途（個別対応方式）. TAXABLE is also what a company that does
    not use 個別対応方式 records for an ordinary taxable purchase."""
    TAXABLE = "TAXABLE"
    COMMON = "COMMON"
    NON_TAXABLE = "NON_TAXABLE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Invoice(str, Enum):
    QUALIFIED = "QUALIFIED"
    DEDUCT_80 = "DEDUCT_80"
    DEDUCT_70 = "DEDUCT_70"
    DEDUCT_50 = "DEDUCT_50"
    DEDUCT_30 = "DEDUCT_30"
    NONE = "NONE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Adjustment(str, Enum):
    """返還（返品・値引き）と貸倒. NONE はふだんの売上・仕入。返還・貸倒は、同じ税率の売上・仕入とは別の税区分
    （どのソフトにも別の名前がある）なので、ふだんの売上・仕入の名前には決して当たらない（target_entry は完全一致）。"""
    NONE = "NONE"
    RETURN = "RETURN"
    BAD_DEBT = "BAD_DEBT"


class EvidenceLevel(int, Enum):
    """How the name <-> code pair was confirmed. Higher is stronger."""
    PUBLIC_DOC = 1
    OBSERVED_EXPORT = 2  # seen in the software's own export
    OBSERVED_IMPORT = 3  # imported into the real software and read back


@dataclass(frozen=True)
class CanonicalTax:
    direction: Direction
    taxability: Taxability
    rate: str | None = None  # "10" / "8" ; None when not taxable
    reduced: bool = False
    allocation: Allocation = Allocation.NOT_APPLICABLE
    invoice: Invoice = Invoice.NOT_APPLICABLE
    adjustment: Adjustment = Adjustment.NONE

    @property
    def code(self) -> str:
        rate = (self.rate or "-") + ("R" if self.reduced else "")
        parts = (self.direction.value, self.taxability.value, rate, self.allocation.value, self.invoice.value)
        if self.adjustment is not Adjustment.NONE:
            parts = (*parts, self.adjustment.value)
        return "/".join(parts)

    @property
    def taxed(self) -> bool:
        return self.taxability is Taxability.TAXABLE


OUT_OF_SCOPE = CanonicalTax(Direction.NONE, Taxability.OUT_OF_SCOPE)


def sales(rate: str, reduced: bool = False) -> CanonicalTax:
    return CanonicalTax(Direction.SALES, Taxability.TAXABLE, rate, reduced)


def purchase(
    rate: str,
    reduced: bool = False,
    allocation: Allocation = Allocation.TAXABLE,
    invoice: Invoice = Invoice.QUALIFIED,
) -> CanonicalTax:
    return CanonicalTax(Direction.PURCHASE, Taxability.TAXABLE, rate, reduced, allocation, invoice)


def sales_return(rate: str, reduced: bool = False) -> CanonicalTax:
    """売上の返還（返品・値引き）. 売上と同じ向き・税率で、adjustment だけが違う."""
    return CanonicalTax(Direction.SALES, Taxability.TAXABLE, rate, reduced, adjustment=Adjustment.RETURN)


def purchase_return(rate: str, reduced: bool = False) -> CanonicalTax:
    """仕入の返還. 課税売上対応・適格の仕入と同じ形（一括比例配分の会社で確かめた分だけ）で、adjustment だけが違う."""
    return CanonicalTax(Direction.PURCHASE, Taxability.TAXABLE, rate, reduced, Allocation.TAXABLE, Invoice.QUALIFIED,
                        Adjustment.RETURN)


def bad_debt(rate: str, reduced: bool = False) -> CanonicalTax:
    """課税売上の貸倒."""
    return CanonicalTax(Direction.SALES, Taxability.TAXABLE, rate, reduced, adjustment=Adjustment.BAD_DEBT)


@dataclass(frozen=True)
class TaxNameEntry:
    vendor: str
    name: str
    tax: CanonicalTax
    evidence: EvidenceLevel
    evidence_ref: str
    # MF carries インボイス in its own column; freee and JDL do not.
    # `invoice_column` is the literal a SOURCE row must carry to match (a blank
    # MF invoice cell is ambiguous in an export and never matches a purchase);
    # `output_invoice` is what a writer puts in that column (MF imported a
    # blank as 適格, mf_target_import_t1 O3).
    invoice_column: str | None = None
    output_invoice: str = ""


MF = "moneyforward"
FREEE = "freee"
YAYOI = "yayoi"
JDL = "jdl"
# 弥生インポート形式（25列）as a TARGET, for a company set to 税抜経理 (内税 names).
YAYOI_IMPORT = "yayoi_import_zeinuki"
# 弥生会計 Next の「エクスポート」（弥生インポート形式 25/27列）を変換元にするとき。税抜（内税）の事業所だけ
# （税込の事業所は税区分名が「…込…」・税額がすべて 0 になり、この表に当たらない。T4）。
YAYOI_NEXT = "yayoi_next_export_zeinuki"

_MF_IMPORT_T1 = "tests/evidence/mf_target_import_t1 (2026-12-05)"
_FREEE_IMPORT_T1 = "tests/evidence/freee_target_import_t1 (2026-12-05)"
# Common probe set (tools/evidence_coverage_probes.py) imported into the freee test
# 事業所 (税抜・個別対応) with 税額自動計算なし and read back from 仕訳帳（新）CSV:
# the names matched on the mapping screen without a manual pick and the explicit
# tax amount came back unchanged.
_FREEE_PROBE_20261205 = "docs/development/evidence_collection_20261205_freee_mf.md (freee probe 9501-9539)"
# 共対・非対の軽減8% imported into the freee test 事業所 (税抜・個別対応) with 税額自動計算なし:
# both names matched without a manual pick and the explicit tax came back unchanged.
_FREEE_INDIVIDUAL_REDUCED = "tests/evidence/freee_individual_reduced8_t1 (2026-12-06)"
# 弥生 仕訳日記帳 汎用形式 (source only). The parser composes 税区分｜請求書区分｜仕入税額控除
# into one identity (yayoi_source_tax_identity); a purchase without 適格｜100% is a
# different treatment (経過措置・控除不可) and is not in this table.
_YAYOI_REPORT = "docs/design/yayoi_journal_report_source.md (real 仕訳日記帳 汎用形式, 2026-11)"

# JDL IBEX 出納帳 30列 (source only). The name is 課区｜税区｜税入力方法 as JDL
# writes them (application.jdl_source.jdl_tax_name); "｜｜" is a line with all
# three blank. Each literal was imported into and re-exported from the real JDL
# (adapters/output/jdl/tax_semantics.py, jdl_real_evidence_log.md) in companies
# set to 税抜・原則課税・一括比例配分. The amount column is tax-inclusive for both
# 内税 and 外税 (e.g. 売　上/10%/外税: 3,300 with 消費税 300). Valid only for a
# company that does not use 個別対応方式 (the caller must state it).
_JDL_EXPORT = "adapters/output/jdl/tax_semantics.py (real JDL import + re-export, 税抜・一括比例)"
# JDL 0007（原則・個別対応・税抜・切捨て）: 課区 31 仕　入 / 32 仕非売 / 33 仕共通 × 10%・軽減8% 内税を取込・再Export
# (tests/evidence/coverage_jdl_pc3_more §5, 2026-12-06)。用途区分は課区そのもの。
_JDL_INDIVIDUAL = "tests/evidence/coverage_jdl_pc3_more/0007 (real JDL import + re-export, 税抜・個別対応)"
# JDL 0002（原則・一括比例・税抜・切捨て）: 共通Probe U-T02 売上軽減8%（10,800／800）、U-T05 非売上、U-T06 非仕入、
# U-T09 10%免80（1,100／80）、U-T10 10%免70（1,100／70）を取込・再Export して、どれも送った値のまま戻った
# (tests/evidence/coverage_jdl_pc3 README, 2026-12-06)。免80・免70 の消費税は控除できる額（10%税額の80%・70%）。
_JDL_0002 = "tests/evidence/coverage_jdl_pc3 (real JDL import + re-export in 0002, 税抜・一括比例, 2026-12-06)"
# 0002 に 課区「輸出売」（税区・税入力方法 空欄、消費税 0）の架空1仕訳を取り込み、再Exportで同じ値が戻った。
# 返還・貸倒: freee G13 で取込（マッピング画面で手で選ばずに一致）し、新CSV で同じ名前が戻った。
_FREEE_RETURNS_G13 = "tests/evidence/returns_individual_sources_20261213 (freee G13 import + 新CSV, 2026-12-13)"
# 返還・貸倒: JDL 0002（税抜・一括比例・切捨て）に CSV で取り込み、再Exportで課区・税区・税入力方法・税額が一致。
# 売上返は補助のある 6121-0001 の借方、仕入返は 8661 の貸方、貸倒は 8681 の借方で確かめた（形は journal_import が絞る）。
_JDL_RETURNS_0002 = "tests/evidence/jdl_returns_baddebt_0002_t1 (real JDL import + re-export in 0002, 2026-12-13)"
_JDL_0002_EXPORT = "tests/evidence/jdl_export_sales_t1 (real JDL import + re-export in 0002, 2026-12-06)"

# 弥生 support page_id=18111 / 18545 (retrieved 2026-12-05): 税抜経理 writes 内税 as
# 課税売上内10% / 課対仕入内10%, 軽減 as 課…内軽減8%, the invoice as a suffix (適格).
# Only the public page so far (PUBLIC_DOC): a writer using these is a probe until a
# real import into 弥生 is read back.
_YAYOI_IMPORT_DOC = "support.yayoi-kk.co.jp page_id=18111, 18545 (2026-12-05, not imported yet)"
# 弥生会計 Next（一般課税・税抜（内税））に取り込み、Next の書き出しに同じ名前・税額で戻った名前（source only）。
# 金額は税込（内税）、税額は書き出しの税額列。簡易の「…内一～六…」・返還「…売返…」・税込「…込…」は入れていない（止まる）。
_YAYOI_NEXT_T1 = "tests/evidence/yayoi_next_target_t1 (弥生会計 Next import + export, 2026-12-10)"
_YAYOI_NEXT_T2 = "tests/evidence/yayoi_next_target_t2 (弥生会計 Next import + export, 2026-12-10)"
_YAYOI_NEXT_T4 = "tests/evidence/yayoi_next_target_t4 next_online27_restored.csv (2026-12-10)"

TAX_NAME_TABLES: dict[str, tuple[TaxNameEntry, ...]] = {
    MF: (
        TaxNameEntry(MF, "対象外", OUT_OF_SCOPE, EvidenceLevel.OBSERVED_IMPORT, _MF_IMPORT_T1),
        TaxNameEntry(MF, "課仕 10%", purchase("10"), EvidenceLevel.OBSERVED_IMPORT, _MF_IMPORT_T1, "適格"),
        TaxNameEntry(MF, "課仕 (軽)8%", purchase("8", True), EvidenceLevel.OBSERVED_IMPORT, _MF_IMPORT_T1, "適格"),
        TaxNameEntry(
            MF, "共-課仕 10%", purchase("10", allocation=Allocation.COMMON),
            EvidenceLevel.OBSERVED_IMPORT, _MF_IMPORT_T1, "適格",
        ),
        TaxNameEntry(MF, "課売 10%", sales("10"), EvidenceLevel.OBSERVED_IMPORT, _MF_IMPORT_T1),
    ),
    FREEE: (
        TaxNameEntry(FREEE, "対象外", OUT_OF_SCOPE, EvidenceLevel.OBSERVED_IMPORT, _FREEE_IMPORT_T1),
        TaxNameEntry(FREEE, "課対仕入10%", purchase("10"), EvidenceLevel.OBSERVED_IMPORT, _FREEE_IMPORT_T1),
        # Full-width parentheses: the half-width spelling did not match on import.
        TaxNameEntry(FREEE, "課対仕入8%（軽）", purchase("8", True), EvidenceLevel.OBSERVED_IMPORT, _FREEE_IMPORT_T1),
        TaxNameEntry(FREEE, "課税売上10%", sales("10"), EvidenceLevel.OBSERVED_IMPORT, _FREEE_IMPORT_T1),
        # Probe U-T08: matched without a pick (no tax amount).
        TaxNameEntry(FREEE, "輸出売上", CanonicalTax(Direction.SALES, Taxability.EXPORT_EXEMPT), EvidenceLevel.OBSERVED_IMPORT, _FREEE_PROBE_20261205),
        # Probe U-T02: matched without a pick, 10,800 with explicit 800 came back unchanged.
        TaxNameEntry(FREEE, "課税売上8%（軽）", sales("8", True), EvidenceLevel.OBSERVED_IMPORT, _FREEE_PROBE_20261205),
        TaxNameEntry(
            FREEE, "共対仕入10%", purchase("10", allocation=Allocation.COMMON),
            EvidenceLevel.OBSERVED_IMPORT, _FREEE_PROBE_20261205,
        ),
        TaxNameEntry(
            FREEE, "非対仕入10%", purchase("10", allocation=Allocation.NON_TAXABLE),
            EvidenceLevel.OBSERVED_IMPORT, _FREEE_PROBE_20261205,
        ),
        TaxNameEntry(
            FREEE, "共対仕入8%（軽）", purchase("8", True, allocation=Allocation.COMMON),
            EvidenceLevel.OBSERVED_IMPORT, _FREEE_INDIVIDUAL_REDUCED,
        ),
        TaxNameEntry(
            FREEE, "非対仕入8%（軽）", purchase("8", True, allocation=Allocation.NON_TAXABLE),
            EvidenceLevel.OBSERVED_IMPORT, _FREEE_INDIVIDUAL_REDUCED,
        ),
        TaxNameEntry(
            FREEE, "課対仕入（控80）10%", purchase("10", invoice=Invoice.DEDUCT_80),
            EvidenceLevel.OBSERVED_IMPORT, _FREEE_PROBE_20261205,
        ),
        TaxNameEntry(
            FREEE, "課対仕入（控70）10%", purchase("10", invoice=Invoice.DEDUCT_70),
            EvidenceLevel.OBSERVED_IMPORT, _FREEE_PROBE_20261205,
        ),
        TaxNameEntry(
            FREEE, "非課仕入", CanonicalTax(Direction.PURCHASE, Taxability.NON_TAXABLE),
            EvidenceLevel.OBSERVED_IMPORT, _FREEE_PROBE_20261205,
        ),
        TaxNameEntry(FREEE, "課税売返10%", sales_return("10"), EvidenceLevel.OBSERVED_IMPORT, _FREEE_RETURNS_G13),
        TaxNameEntry(FREEE, "課税売返8%（軽）", sales_return("8", True), EvidenceLevel.OBSERVED_IMPORT, _FREEE_RETURNS_G13),
        TaxNameEntry(FREEE, "課対仕返10%", purchase_return("10"), EvidenceLevel.OBSERVED_IMPORT, _FREEE_RETURNS_G13),
        TaxNameEntry(FREEE, "課対仕返8%（軽）", purchase_return("8", True), EvidenceLevel.OBSERVED_IMPORT, _FREEE_RETURNS_G13),
        TaxNameEntry(FREEE, "課税売倒10%", bad_debt("10"), EvidenceLevel.OBSERVED_IMPORT, _FREEE_RETURNS_G13),
        # Not here on purpose: 非課税売上 did not match (freee offers 非課売上); freee offered no
        # 輸入消費税 name at all; 共対・非対 の返還 and 8% の貸倒 were not imported.
    ),
    YAYOI: (
        TaxNameEntry(YAYOI, "対象外", OUT_OF_SCOPE, EvidenceLevel.OBSERVED_EXPORT, _YAYOI_REPORT),
        TaxNameEntry(YAYOI, "課税売上10%", sales("10"), EvidenceLevel.OBSERVED_EXPORT, _YAYOI_REPORT),
        TaxNameEntry(YAYOI, "課対仕入10%｜適格｜100%", purchase("10"), EvidenceLevel.OBSERVED_EXPORT, _YAYOI_REPORT),
        TaxNameEntry(
            YAYOI, "課対仕入8%（軽）｜適格｜100%", purchase("8", True), EvidenceLevel.OBSERVED_EXPORT, _YAYOI_REPORT,
        ),
    ),
    YAYOI_IMPORT: (
        TaxNameEntry(YAYOI_IMPORT, "対象外", OUT_OF_SCOPE, EvidenceLevel.PUBLIC_DOC, _YAYOI_IMPORT_DOC),
        TaxNameEntry(YAYOI_IMPORT, "課税売上内10%", sales("10"), EvidenceLevel.PUBLIC_DOC, _YAYOI_IMPORT_DOC),
        TaxNameEntry(YAYOI_IMPORT, "課税売上内軽減8%", sales("8", True), EvidenceLevel.PUBLIC_DOC, _YAYOI_IMPORT_DOC),
        TaxNameEntry(YAYOI_IMPORT, "課対仕入内10%適格", purchase("10"), EvidenceLevel.PUBLIC_DOC, _YAYOI_IMPORT_DOC),
        TaxNameEntry(
            YAYOI_IMPORT, "課対仕入内軽減8%適格", purchase("8", True), EvidenceLevel.PUBLIC_DOC, _YAYOI_IMPORT_DOC,
        ),
        # 弥生会計 Next（一般課税・税抜（内税））に税額 0 で取り込み、書き出しで同じ名前・税額 0 が戻った（T2）。
        # 課対仕入内10%区分80% も通ったが、弥生は税額に 10% 全額を書く形（T2 B6: 1,100 / 100）で、JDL の免80 は
        # 控除できる額（80）を持つ。税額の意味が違うので、ここには入れていない（止まる）。
        TaxNameEntry(
            YAYOI_IMPORT, "非課売上", CanonicalTax(Direction.SALES, Taxability.NON_TAXABLE),
            EvidenceLevel.OBSERVED_IMPORT, _YAYOI_NEXT_T2,
        ),
        TaxNameEntry(
            YAYOI_IMPORT, "非課仕入", CanonicalTax(Direction.PURCHASE, Taxability.NON_TAXABLE),
            EvidenceLevel.OBSERVED_IMPORT, _YAYOI_NEXT_T2,
        ),
        TaxNameEntry(
            YAYOI_IMPORT, "輸出売上", CanonicalTax(Direction.SALES, Taxability.EXPORT_EXEMPT),
            EvidenceLevel.OBSERVED_IMPORT, _YAYOI_NEXT_T2,
        ),
    ),
    YAYOI_NEXT: (
        TaxNameEntry(YAYOI_NEXT, "対象外", OUT_OF_SCOPE, EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T1),
        TaxNameEntry(YAYOI_NEXT, "課税売上内10%", sales("10"), EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T1),
        TaxNameEntry(YAYOI_NEXT, "課税売上内軽減8%", sales("8", True), EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T4),
        TaxNameEntry(YAYOI_NEXT, "課対仕入内10%適格", purchase("10"), EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T1),
        TaxNameEntry(
            YAYOI_NEXT, "課対仕入内軽減8%適格", purchase("8", True), EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T1,
        ),
        TaxNameEntry(
            YAYOI_NEXT, "課対仕入内10%区分80%", purchase("10", invoice=Invoice.DEDUCT_80),
            EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T2,
        ),
        TaxNameEntry(
            YAYOI_NEXT, "共対仕入内10%適格", purchase("10", allocation=Allocation.COMMON),
            EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T4,
        ),
        TaxNameEntry(
            YAYOI_NEXT, "共対仕入内軽減8%適格", purchase("8", True, allocation=Allocation.COMMON),
            EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T4,
        ),
        TaxNameEntry(
            YAYOI_NEXT, "非対仕入内10%適格", purchase("10", allocation=Allocation.NON_TAXABLE),
            EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T4,
        ),
        TaxNameEntry(
            YAYOI_NEXT, "非課売上", CanonicalTax(Direction.SALES, Taxability.NON_TAXABLE),
            EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T2,
        ),
        TaxNameEntry(
            YAYOI_NEXT, "非課仕入", CanonicalTax(Direction.PURCHASE, Taxability.NON_TAXABLE),
            EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T2,
        ),
        TaxNameEntry(
            YAYOI_NEXT, "輸出売上", CanonicalTax(Direction.SALES, Taxability.EXPORT_EXEMPT),
            EvidenceLevel.OBSERVED_EXPORT, _YAYOI_NEXT_T2,
        ),
    ),
    JDL: (
        TaxNameEntry(JDL, "｜｜", OUT_OF_SCOPE, EvidenceLevel.OBSERVED_EXPORT, _JDL_EXPORT),
        TaxNameEntry(JDL, "仕　入｜10%｜内税", purchase("10"), EvidenceLevel.OBSERVED_EXPORT, _JDL_EXPORT),
        TaxNameEntry(JDL, "仕　入｜軽減8%｜内税", purchase("8", True), EvidenceLevel.OBSERVED_EXPORT, _JDL_EXPORT),
        TaxNameEntry(JDL, "売　上｜10%｜外税", sales("10"), EvidenceLevel.OBSERVED_EXPORT, _JDL_EXPORT),
        # Not here: 売　上｜10%｜内税 (also imported in 0002) would give sales 10% two JDL names, and
        # target_entry needs exactly one.
        TaxNameEntry(JDL, "輸出売｜｜", CanonicalTax(Direction.SALES, Taxability.EXPORT_EXEMPT), EvidenceLevel.OBSERVED_EXPORT, _JDL_0002_EXPORT),
        TaxNameEntry(JDL, "売　上｜軽減8%｜内税", sales("8", True), EvidenceLevel.OBSERVED_EXPORT, _JDL_0002),
        TaxNameEntry(
            JDL, "非売上｜｜", CanonicalTax(Direction.SALES, Taxability.NON_TAXABLE),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_0002,
        ),
        TaxNameEntry(
            JDL, "非仕入｜｜", CanonicalTax(Direction.PURCHASE, Taxability.NON_TAXABLE),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_0002,
        ),
        TaxNameEntry(
            JDL, "仕　入｜10%免80｜内税", purchase("10", invoice=Invoice.DEDUCT_80),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_0002,
        ),
        TaxNameEntry(
            JDL, "仕　入｜10%免70｜内税", purchase("10", invoice=Invoice.DEDUCT_70),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_0002,
        ),
        TaxNameEntry(
            JDL, "仕非売｜10%｜内税", purchase("10", allocation=Allocation.NON_TAXABLE),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_INDIVIDUAL,
        ),
        TaxNameEntry(
            JDL, "仕非売｜軽減8%｜内税", purchase("8", True, allocation=Allocation.NON_TAXABLE),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_INDIVIDUAL,
        ),
        TaxNameEntry(
            JDL, "仕共通｜10%｜内税", purchase("10", allocation=Allocation.COMMON),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_INDIVIDUAL,
        ),
        TaxNameEntry(
            JDL, "仕共通｜軽減8%｜内税", purchase("8", True, allocation=Allocation.COMMON),
            EvidenceLevel.OBSERVED_EXPORT, _JDL_INDIVIDUAL,
        ),
        TaxNameEntry(JDL, "売上返｜10%｜外税", sales_return("10"), EvidenceLevel.OBSERVED_IMPORT, _JDL_RETURNS_0002),
        TaxNameEntry(JDL, "売上返｜軽減8%｜外税", sales_return("8", True), EvidenceLevel.OBSERVED_IMPORT, _JDL_RETURNS_0002),
        TaxNameEntry(JDL, "仕入返｜10%｜内税", purchase_return("10"), EvidenceLevel.OBSERVED_IMPORT, _JDL_RETURNS_0002),
        TaxNameEntry(JDL, "仕入返｜軽減8%｜内税", purchase_return("8", True), EvidenceLevel.OBSERVED_IMPORT, _JDL_RETURNS_0002),
        # 全角空白つき（「貸倒」は送っていない）
        TaxNameEntry(JDL, "貸　倒｜10%｜内税", bad_debt("10"), EvidenceLevel.OBSERVED_IMPORT, _JDL_RETURNS_0002),
    ),
}


# 経過措置（80%・70%控除）の行の消費税額が何を表すかは、ソフトで違う。
# - freee（課対仕入（控80）10%）・JDL（10%免80）: 控除できる額（1,100 → 80。freee 共通Probe U-T09、JDL coverage_jdl_pc3）。
# - 弥生会計 Next（課対仕入内10%区分80%）: 10% の税額の全額（1,100 → 100。yayoi_next_target_t2 の B6）。
# 全額を持つソフトから読んだ経過措置の行は、控除できる額のソフトへそのまま写すと税額の意味が変わるので、書き出し側で止める。
TRANSITIONAL_FULL_TAX_VENDORS = frozenset({YAYOI_NEXT})


def transitional_full_tax(source_vendor: str, tax: CanonicalTax) -> bool:
    """元のソフトの経過措置の行が、税額に 10% の全額を持っている（控除できる額ではない）."""
    return source_vendor in TRANSITIONAL_FULL_TAX_VENDORS and tax.invoice in (Invoice.DEDUCT_80, Invoice.DEDUCT_70)


def lookup(vendor: str, name: str | None, invoice_column: str | None = None) -> TaxNameEntry | None:
    """Exact match only (no width / spacing normalization)."""
    if name is None:
        return None
    invoice = invoice_column or None
    for entry in TAX_NAME_TABLES.get(vendor, ()):
        if entry.name != name:
            continue
        if entry.invoice_column is not None and entry.invoice_column != invoice:
            continue
        return entry
    return None


def target_entry(
    vendor: str,
    tax: CanonicalTax,
    minimum: EvidenceLevel = EvidenceLevel.OBSERVED_IMPORT,
) -> TaxNameEntry | None:
    """The target's name for `tax`, only when observed at least at `minimum`."""
    matches = [
        entry for entry in TAX_NAME_TABLES.get(vendor, ())
        if entry.tax == tax and entry.evidence >= minimum
    ]
    return matches[0] if len(matches) == 1 else None


def translate(
    source_vendor: str,
    source_name: str | None,
    target_vendor: str,
    source_invoice_column: str | None = None,
) -> TaxNameEntry | None:
    source = lookup(source_vendor, source_name, source_invoice_column)
    if source is None:
        return None
    if source.tax.adjustment is not Adjustment.NONE:
        # 返還・貸倒は、向き・側・補助の形を書き出し先の実機で確かめた書き出し（いまは JDL の journal_import だけ）
        # でしか書かない。translate を使う freee・MF への書き出しは止める
        return None
    return target_entry(target_vendor, source.tax)
