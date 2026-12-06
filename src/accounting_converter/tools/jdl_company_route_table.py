"""「JDL の会社設定 × 経路」表を、今のコードの判定から作る（読むだけ。設定もファイルも変えない）。

JDL へ書き出す経路は2つあり、書ける会社の判定もコードが別です。

- MF→JDL（移行の画面）: `MoneyForwardProfileSetupService._tax_context_compatible` と `unverified_company_reason`
- freee・JDL・弥生→JDL（変換画面）: `adapters/output/jdl/journal_import.plan_entries` の入口の検査

どちらかのコードが変わると、docs/development/current_evidence_status.md の表と食い違うことがありました
（2026-12-06 の全体レビュー）。この道具は各行の会社設定でコードを実際に呼んで「書ける／書けない」を出し、
テスト（tests/test_jdl_company_route_table.py）が docs の表の各セルの先頭と同じかを確かめます。
表の括弧書き（実機で確かめた範囲など）は人が書く説明なので、この道具は見ません。

  PYTHONPATH=src python3 -m accounting_converter.tools.jdl_company_route_table          # 表を表示
  PYTHONPATH=src python3 -m accounting_converter.tools.jdl_company_route_table --check  # docs と比べる（違えば終了コード 1）
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

WRITABLE = "書ける"
NOT_WRITABLE = "書けない"
STATUS_DOC = Path(__file__).resolve().parents[3] / "docs" / "development" / "current_evidence_status.md"
TABLE_HEADING = "### JDL の会社設定 × 経路"


@dataclass(frozen=True)
class CompanySetting:
    """表の1行: JDL の会社の経理方式・課税方式・控除方式（簡易課税には控除方式がない）."""

    label: str  # docs の表の1列目と同じ文字
    inclusive: bool
    simplified: bool
    credit_method: str | None  # 一括比例配分／全額控除／個別対応方式。簡易課税は None


SETTINGS = (
    CompanySetting("税抜・原則・一括比例配分", False, False, "一括比例配分"),
    CompanySetting("税抜・原則・全額控除", False, False, "全額控除"),
    CompanySetting("税抜・原則・個別対応", False, False, "個別対応方式"),
    CompanySetting("税込・原則・個別対応", True, False, "個別対応方式"),
    # docs では一括比例配分と全額控除を1行にまとめている。両方が同じ結果のときだけ1つの答えにする
    CompanySetting("税込・原則・一括比例配分", True, False, "一括比例配分"),
    CompanySetting("税込・原則・全額控除", True, False, "全額控除"),
    CompanySetting("税抜・簡易", False, True, None),
    CompanySetting("税込・簡易", True, True, None),
)
DOC_ROWS = {
    "税抜・原則・一括比例配分": ("税抜・原則・一括比例配分",),
    "税抜・原則・全額控除": ("税抜・原則・全額控除",),
    "税抜・原則・個別対応": ("税抜・原則・個別対応",),
    "税込・原則・個別対応": ("税込・原則・個別対応",),
    "税込・原則・一括比例配分／全額控除": ("税込・原則・一括比例配分", "税込・原則・全額控除"),
    "税抜・簡易": ("税抜・簡易",),
    "税込・簡易": ("税込・簡易",),
}


def mf_route(setting: CompanySetting) -> tuple[str, str]:
    """MF→JDL（移行の画面）。会社設定を人が確かめた状態の文脈を作り、書き出し前の判定を呼ぶ."""
    from accounting_converter.adapters.output.jdl.models import (
        JdlContextConfirmationState, JdlContextProvenance, JdlInputTaxCreditMethod,
        JdlSimplifiedBusinessCategory, JdlTargetContext, JdlTaxationMethod,
    )
    from accounting_converter.application.moneyforward_profile_setup import (
        MoneyForwardProfileSetupService, unverified_company_reason,
    )
    from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode

    # MF→JDL の会社設定には「全額控除」の選択肢がない（一括比例配分・個別対応方式・未確認だけ）。未確認として評価する
    credit = {
        "一括比例配分": JdlInputTaxCreditMethod.PROPORTIONAL,
        "個別対応方式": JdlInputTaxCreditMethod.INDIVIDUAL,
    }.get(setting.credit_method or "", JdlInputTaxCreditMethod.UNCONFIRMED)
    context = JdlTargetContext(
        product="JDL IBEX 出納帳",
        version="35.5",
        accounts=frozenset(),
        tax_processing_mode=(
            JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED if setting.inclusive
            else JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
        ),
        standard_taxation_confirmed=not setting.simplified,
        taxation_method=JdlTaxationMethod.SIMPLIFIED if setting.simplified else JdlTaxationMethod.STANDARD,
        input_tax_credit_method=JdlInputTaxCreditMethod.UNCONFIRMED if setting.simplified else credit,
        simplified_business_category=JdlSimplifiedBusinessCategory.FIRST if setting.simplified else None,
        confirmation_state=JdlContextConfirmationState.CONFIRMED,
        provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
    )
    if MoneyForwardProfileSetupService._tax_context_compatible(context):
        return WRITABLE, ""
    reason = unverified_company_reason(context)
    if not reason and setting.credit_method == "全額控除":
        reason = "会社の設定に全額控除の選択肢がありません"
    return NOT_WRITABLE, reason


def conversion_route(setting: CompanySetting) -> tuple[str, str]:
    """freee・JDL・弥生→JDL（変換画面）。人が確かめる項目（個別対応の確認・主たる事業区分）は確かめた状態で呼ぶ."""
    from accounting_converter.adapters.output.jdl import journal_import as jdi

    company = {
        (False, False): jdi.TAX_EXCLUSIVE,
        (True, False): jdi.TAX_INCLUSIVE,
        (False, True): jdi.SIMPLIFIED_EXCLUSIVE,
        (True, True): jdi.SIMPLIFIED_INCLUSIVE,
    }[(setting.inclusive, setting.simplified)]
    try:
        jdi.plan_entries(
            (), "freee", {},
            tax_method=setting.credit_method or "",
            rounding=jdi.OBSERVED_ROUNDINGS[0],
            company=company,
            simplified_category=jdi.SIMPLIFIED_CATEGORIES[0],
            individual_confirmed=True,
        )
    except jdi.JdlJournalImportError as error:
        return NOT_WRITABLE, str(error)
    return WRITABLE, ""


def code_table() -> dict[str, tuple[str, str]]:
    """docs の行ラベル → (MF→JDL, 変換画面) の「書ける／書けない」。まとめた行で答えが割れたら「行を分ける」."""
    by_setting = {setting.label: (mf_route(setting)[0], conversion_route(setting)[0]) for setting in SETTINGS}
    table: dict[str, tuple[str, str]] = {}
    for doc_label, labels in DOC_ROWS.items():
        answers = {by_setting[label] for label in labels}
        table[doc_label] = answers.pop() if len(answers) == 1 else ("行を分ける", "行を分ける")
    return table


def doc_table(text: str) -> dict[str, tuple[str, str]]:
    """docs の表から、行ラベル → (MF→JDL のセル, 変換画面のセル)."""
    start = text.index(TABLE_HEADING)
    rows: dict[str, tuple[str, str]] = {}
    for line in text[start:].splitlines()[1:]:
        if line.startswith("#"):
            break
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 4 or cells[0] in ("JDL の会社の設定", "") or set(cells[0]) <= set("-"):
            continue
        rows[cells[0]] = (cells[2], cells[3])
    return rows


def cell_verdict(cell: str) -> str:
    """セルの先頭の「書ける／書けない」（太字の ** は外す）。どちらでもなければ空文字."""
    match = re.match(r"(書けない|書ける)", cell.replace("**", ""))
    return match.group(1) if match else ""


def compare(text: str) -> list[str]:
    """コードと docs の違いを、人が読める文で返す。空ならそろっている."""
    problems: list[str] = []
    code = code_table()
    docs = doc_table(text)
    for label, (mf, conversion) in code.items():
        if label not in docs:
            problems.append(f"docs の表に「{label}」の行がありません")
            continue
        for route, expected, cell in (
            ("MF→JDL", mf, docs[label][0]), ("freee・JDL・弥生→JDL", conversion, docs[label][1]),
        ):
            if cell_verdict(cell) != expected:
                problems.append(f"「{label}」の {route}: コードは「{expected}」、docs は「{cell}」")
    for label in docs:
        if label not in code:
            problems.append(f"docs の表の「{label}」の行は、この道具が知らない会社設定です（DOC_ROWS に足してください）")
    return problems


def render() -> str:
    lines = ["| JDL の会社の設定 | MF→JDL（移行の画面） | freee・JDL・弥生→JDL（変換画面） | 書けない理由（コードの文） |",
             "|---|---|---|---|"]
    for setting in SETTINGS:
        mf, mf_reason = mf_route(setting)
        conversion, conversion_reason = conversion_route(setting)
        reasons = "／".join(reason for reason in (mf_reason, conversion_reason) if reason)
        lines.append(f"| {setting.label} | {mf} | {conversion} | {reasons} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="docs の表とコードの判定を比べる")
    parser.add_argument("--doc", type=Path, default=STATUS_DOC)
    args = parser.parse_args(argv)
    if not args.check:
        print(render())
        return 0
    problems = compare(args.doc.read_text(encoding="utf-8"))
    for problem in problems:
        print(problem)
    print("そろっています" if not problems else f"{len(problems)} か所が食い違っています")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
