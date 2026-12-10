"""「JDL の会社設定 × 経路」表を、今のコードの判定から作る（読むだけ。設定もファイルも変えない）。

JDL へ書き出す経路は2つあり、書ける会社の判定もコードが別です。

- MF→JDL（移行の画面）: `MoneyForwardProfileSetupService._tax_context_compatible` と `unverified_company_reason`
- freee・JDL・弥生→JDL（変換画面）: `adapters/output/jdl/journal_import.plan_entries` の入口の検査

どちらかのコードが変わると、docs/development/current_evidence_status.md の表と食い違うことがありました
（2026-12-06 の全体レビュー）。この道具は各行の会社設定でコードを実際に呼んで「書ける／書けない」を出し、
テスト（tests/test_jdl_company_route_table.py）が docs の表の各セルの先頭と同じかを確かめます。

MF→JDL は、会社の設定が通っても、税区分ごとに止まることがあります（2026-12-08: 税込の会社で、売上などが
「税区分確認が必要です」で止まっていた）。そこで、会社の設定が通る行では、よく使う税区分の 1対1 の仕訳
（PROBE_JOURNALS、補助なし）を1件ずつ、画面と同じ道すじ（科目一覧の読込 → 設定の保存 → prepare → execute）で
通し、全部出力できたら「書ける」、一部だけなら「一部の税区分だけ」、1件も出なければ「書けない」とします。
表の括弧書き（実機で確かめた範囲など）は人が書く説明なので、この道具は見ません。

  PYTHONPATH=src python3 -m accounting_converter.tools.jdl_company_route_table          # 表を表示
  PYTHONPATH=src python3 -m accounting_converter.tools.jdl_company_route_table --check  # docs と比べる（違えば終了コード 1）
"""
from __future__ import annotations

import argparse
import functools
import re
import sys
from dataclasses import dataclass
from pathlib import Path

WRITABLE = "書ける"
PARTIAL = "一部の税区分だけ"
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


# MF→JDL の試し仕訳に使う架空の JDL 科目（コード → 名前。略名称は4文字まで）
PROBE_ACCOUNTS = {
    "1111": "現金", "1311": "普通預金", "6121": "売上高", "8491": "消耗品費", "8571": "保険料", "9111": "受取利息",
}
# (表に出す名前, 借方科目, 借方税区分, 貸方科目, 貸方税区分)。MF の書き出しと同じく、税のない側は「対象外」
PROBE_JOURNALS = (
    ("課税仕入10%", "消耗品費", "課税仕入 10%", "現金", "対象外"),
    ("課税仕入 軽減8%", "消耗品費", "課税仕入 (軽)8%", "現金", "対象外"),
    ("課税売上10%", "普通預金", "対象外", "売上高", "課税売上 10%"),
    ("課税売上 軽減8%", "普通預金", "対象外", "売上高", "課税売上 (軽)8%"),
    ("非課税仕入", "保険料", "非課税仕入", "現金", "対象外"),
    ("非課税売上", "普通預金", "対象外", "受取利息", "非課税売上"),
    ("対象外どうし", "普通預金", "対象外", "現金", "対象外"),
)


def _mf_context(setting: CompanySetting, accounts=()):
    from accounting_converter.adapters.output.jdl.models import (
        JdlContextConfirmationState, JdlContextProvenance, JdlInputTaxCreditMethod,
        JdlSimplifiedBusinessCategory, JdlTargetContext, JdlTaxationMethod,
    )
    from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode

    # MF→JDL の会社設定には「全額控除」の選択肢がない（一括比例配分・個別対応方式・未確認だけ）。未確認として評価する
    credit = {
        "一括比例配分": JdlInputTaxCreditMethod.PROPORTIONAL,
        "個別対応方式": JdlInputTaxCreditMethod.INDIVIDUAL,
    }.get(setting.credit_method or "", JdlInputTaxCreditMethod.UNCONFIRMED)
    return JdlTargetContext(
        product="JDL IBEX 出納帳",
        version="35.5",
        accounts=frozenset(accounts),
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


def _probe_context(setting: CompanySetting, subaccounts: tuple = (), accounts: dict | None = None, rounding=None):
    """試し仕訳用の、人が確かめた状態の JDL 設定（科目一覧つき）."""
    from accounting_converter.adapters.output.jdl import (
        JdlAccountIdentity, JdlContextConfirmationState, JdlContextProvenance, JdlTargetContextBuilder,
    )
    from accounting_converter.adapters.output.jdl.models import (
        JdlInputTaxCreditMethod, JdlSimplifiedBusinessCategory, JdlSubaccountIdentity, JdlTaxationMethod,
        JdlTaxRounding,
    )
    from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
    from accounting_converter.profiles.known_formats import (
        jdl_ibex_cashbook_official_journal_import_schema_definition,
    )

    individual = setting.credit_method == "個別対応方式"
    # accounts: コード → (MF の科目名, JDL の略名称, JDL の正式名称)。省略すると PROBE_ACCOUNTS
    master = accounts or {code: (name, name, name) for code, name in PROBE_ACCOUNTS.items()}
    codes = {mf_name: code for code, (mf_name, _short, _formal) in master.items()}
    built = JdlTargetContextBuilder().build(
        target_format_identity=jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
        product="JDL IBEX 出納帳",
        version="35.5",
        account_master=tuple(
            JdlAccountIdentity(mf_name, code, short, formal) for code, (mf_name, short, formal) in master.items()
        ),
        subaccounts=tuple(
            JdlSubaccountIdentity(parent, name, sub_code, sub_code, name, True, codes[parent], name)
            for parent, name, sub_code in (_sub(item) for item in subaccounts)
        ),
        departments=(),
        tax_processing_mode=(
            JdlTaxProcessingMode.TAXABLE_TAX_INCLUDED if setting.inclusive
            else JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED
        ),
        department_processing_enabled=False,
        standard_taxation_confirmed=not setting.simplified,
        individual_credit_method_confirmed=individual,
        confirmation_state=JdlContextConfirmationState.CONFIRMED,
        provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
        no_fuzzy_matching=True,
        no_automatic_replacement=True,
        taxation_method=JdlTaxationMethod.SIMPLIFIED if setting.simplified else JdlTaxationMethod.STANDARD,
        input_tax_credit_method=(
            JdlInputTaxCreditMethod.UNCONFIRMED if setting.simplified
            else JdlInputTaxCreditMethod.INDIVIDUAL if individual
            else JdlInputTaxCreditMethod.PROPORTIONAL
        ),
        simplified_business_category=JdlSimplifiedBusinessCategory.FIRST if setting.simplified else None,
        # 端数処理は、実機で確かめたエビデンス用の会社（0002〜0008）と同じ切捨て。軽減8%の税額は、
        # 切捨ての会社でだけ書ける（EVID-MF-JDL-35-5-REDUCED8-0002-ROUNDTRIP-001）ので、表もその前提で判定する
        # rounding: テストで、ほかの端数処理の会社を試すときだけ渡す
        # (売上, 仕入) の組でも渡せる
        sales_tax_rounding=(rounding[0] if isinstance(rounding, tuple) else rounding) or JdlTaxRounding.FLOOR,
        purchase_tax_rounding=(rounding[1] if isinstance(rounding, tuple) else rounding) or JdlTaxRounding.FLOOR,
    )
    if not built.success or built.context is None:  # pragma: no cover - fixed data
        raise RuntimeError(f"試し仕訳の JDL 設定を作れませんでした: {setting.label}")
    return built.context


def _sub(item: tuple) -> tuple[str, str, str]:
    """(親科目, 補助) または (親科目, 補助, 補助コード)."""
    return (item[0], item[1], item[2] if len(item) > 2 else "0001")


@dataclass(frozen=True)
class ProbeRun:
    blocking_reasons: tuple[str, ...]
    output: bytes | None  # 出力できたときの JDL 取込用CSV（cp932）


def run_mf_journals(
    setting: CompanySetting,
    journals: tuple[tuple[str, str, str, str, str], ...],
    *,
    subaccounts: tuple[tuple[str, ...], ...] = (),
    amount: int = 1100,
    accounts: dict | None = None,
    mf_rows: tuple[tuple[str, ...], ...] | None = None,
    rounding=None,
    selections: dict[str, str] | None = None,
) -> ProbeRun:
    """架空の MF 仕訳（1ファイル）を、画面と同じ道すじで通す.

    科目一覧の読込（analyze）→ 人が確かめた形で会社設定を保存（save_confirmed_profile。保存できない税区分は
    確かめられない）→ prepare → execute。subaccounts は (親科目, 補助[, 補助コード]) で、その親科目の行には補助を付ける。
    mf_rows を渡すと journals の代わりに、その MF の仕訳帳の行（19列）をそのまま使う（複合仕訳など）。
    """
    import csv
    import io
    import tempfile

    from accounting_converter.adapters.input.moneyforward import MONEYFORWARD_OBSERVED_HEADER
    from accounting_converter.application.moneyforward_conversion_workflow import MoneyForwardConversionWorkflow
    from accounting_converter.application.moneyforward_profile_setup import MoneyForwardProfileSetupService
    from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
    from accounting_converter.infrastructure.jdl_target_context_loader import JdlTargetContextLoader

    context = _probe_context(setting, subaccounts, accounts, rounding)
    sub_of = {parent: name for parent, name, _code in (_sub(item) for item in subaccounts)}
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        context_path = folder / "JDL設定.json"
        context_path.write_text(JdlTargetContextLoader().to_json_text(context), encoding="utf-8")
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL)
        writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
        if mf_rows is not None:
            writer.writerows(mf_rows)
        for number, (_label, debit, debit_tax, credit, credit_tax) in enumerate(() if mf_rows is not None else journals, 1):
            writer.writerow((str(number), f"2026/11/{number:02d}", debit, sub_of.get(debit, ""), "", "", debit_tax, "",
                             str(amount), credit, sub_of.get(credit, ""), "", "", credit_tax, "", str(amount),
                             f"試し仕訳{number}（架空）", "", ""))
        source = folder / "mf.csv"
        source.write_bytes(buffer.getvalue().encode("cp932"))
        service = MoneyForwardProfileSetupService(ConversionProfileStore(folder / "会社設定"))
        analysis = service.analyze(source, context_path)
        # selections: 人が画面で選んだ対応先（元の科目 → JDL の対応のキー）。渡さないと名前の一致だけ
        selections = {item.source_value: item.exact_candidate for item in analysis.account_items} | dict(selections or {})
        profile = service.save_confirmed_profile(
            company_display_name="試し仕訳",
            analysis=analysis,
            selections=selections,
            explicitly_confirmed=set(selections),
            explicitly_confirmed_tax={item.source_value for item in analysis.tax_items if item.human_confirmable},
        )
        if subaccounts:
            profile = _confirm_subaccounts(profile, subaccounts)
        workflow = MoneyForwardConversionWorkflow()
        output = folder / "jdl.csv"
        prepared = workflow.prepare(
            input_path=source, output_path=output, profile=profile, context=context,
            company_setting_validated=True,
        )
        if prepared.summary.blocking_reasons:
            return ProbeRun(tuple(prepared.summary.blocking_reasons), None)
        workflow.execute(prepared)
        if not output.exists():
            return ProbeRun(("JDL 取込用CSV を保存できませんでした。",), None)
        return ProbeRun((), output.read_bytes())


def _confirm_subaccounts(profile, subaccounts):
    """画面の「補助科目」で、元の補助を JDL の同じ名前の補助に合わせたのと同じ確認を足す."""
    from dataclasses import replace

    from accounting_converter.domain.mapping import MappingKey, MappingStatus, MappingType, MappingValue

    mappings = dict(profile.subaccount_context_mappings)
    for parent, name, code in (_sub(item) for item in subaccounts):
        mappings[MappingKey(MappingType.SUBACCOUNT, name, parent)] = MappingValue(
            name, name, MappingStatus.USER_CONFIRMED, parent,
            {"target_code": code, "output_code": code, "output_name": name},
        )
    return replace(profile, subaccount_context_mappings=mappings)


def mf_probe_journal(setting: CompanySetting, journal: tuple[str, str, str, str, str]) -> str:
    """試し仕訳1件を、画面と同じ道すじで通す。出力できたら空文字、止まったら画面に出る理由."""
    run = run_mf_journals(setting, (journal,))
    return run.blocking_reasons[0] if run.blocking_reasons else ""


def mf_probe(setting: CompanySetting) -> dict[str, str]:
    """試し仕訳の名前 → 止まった理由（出力できたら空文字）."""
    return {journal[0]: mf_probe_journal(setting, journal) for journal in PROBE_JOURNALS}


def mf_route(setting: CompanySetting) -> tuple[str, str]:
    """MF→JDL（移行の画面）。会社の設定が通る行は、試し仕訳を税区分ごとに通して確かめる."""
    verdict, reason = mf_company_route(setting)
    if verdict != WRITABLE:
        return verdict, reason
    results = mf_probe(setting)
    stopped = [label for label, why in results.items() if why]
    if not stopped:
        return WRITABLE, ""
    if len(stopped) == len(results):
        return NOT_WRITABLE, (
            "この JDL の会社の設定では、MF の仕訳はどの税区分でも止まります（税区分ごとの書き出しをまだ確かめていません）"
        )
    return PARTIAL, "次の税区分の仕訳は止まります: " + "、".join(stopped)


def mf_company_route(setting: CompanySetting) -> tuple[str, str]:
    """MF→JDL（移行の画面）。会社設定を人が確かめた状態の文脈を作り、書き出し前の判定を呼ぶ."""
    from accounting_converter.application.moneyforward_profile_setup import (
        MoneyForwardProfileSetupService, unverified_company_reason,
    )

    context = _mf_context(setting)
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


@functools.lru_cache(maxsize=1)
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
    """セルの先頭の「書ける／一部の税区分だけ／書けない」（太字の ** は外す）。どれでもなければ空文字."""
    match = re.match(r"(書けない|書ける|一部の税区分だけ)", cell.replace("**", ""))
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
