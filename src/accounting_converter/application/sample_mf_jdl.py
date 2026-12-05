"""はじめての人向けサンプル: 顧問先の MF の仕訳を、事務所の JDL に取り込む（すべて架空）.

いちばん多い使い方（自社で MF を使う顧問先の仕訳を、事務所の JDL に入れる）を、本物の変換処理で
最後まで試せるようにする。顧問先が独自に作った科目（社長車両費）が1つあり、事務所の JDL にはない。

流れ（画面の3ステップに合わせる）
  1. 読む:     架空の MF 仕訳 と 架空の JDL 科目一覧 を作る
  2. チェック:  本番と同じ会社設定の解析で「JDL にない科目」を出す（ここでは 社長車両費 1件）
  3. 決める:   既存の科目にまとめる（車両費）→ JDL 取込用CSV を作る。
              JDL に追加したい場合の手順書も作る

本物との違いは1つだけ: 科目・税区分の「確定」を、サンプルに限りこのモジュールが行う
（実データでは必ず人が確定する）。変換本体（MoneyForwardConversionWorkflow）はそのまま使う。
ファイルは呼び出し側が渡す空のフォルダ（一時フォルダ）にだけ作る。どこにも送らない。
"""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import MONEYFORWARD_OBSERVED_HEADER
from accounting_converter.adapters.output.jdl import (
    JdlAccountIdentity,
    JdlContextConfirmationState,
    JdlContextProvenance,
    JdlInputTaxCreditMethod,
    JdlTargetContext,
    JdlTargetContextBuilder,
    JdlTaxationMethod,
)
from accounting_converter.application.jdl_account_registration import AccountRequest, render_entry_guide
from accounting_converter.application.moneyforward_conversion_workflow import MoneyForwardConversionWorkflow
from accounting_converter.application.moneyforward_profile_setup import (
    MoneyForwardProfileSetupAnalysis,
    MoneyForwardProfileSetupService,
)
from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
from accounting_converter.infrastructure.jdl_target_context_loader import JdlTargetContextLoader
from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
from accounting_converter.profiles.known_formats import jdl_ibex_cashbook_official_journal_import_schema_definition

SAMPLE_CLIENT = "架空商事（サンプル）"
# 架空の事務所の JDL 科目一覧（コード → 名前。略名称は4文字まで）
SAMPLE_JDL_ACCOUNTS = {
    "1111": "現金",
    "1311": "普通預金",
    "6121": "売上高",
    "8411": "会議費",
    "8441": "車両費",
    "8491": "消耗品費",
}
CUSTOM_ACCOUNT = "社長車両費"   # 顧問先が独自に作った科目（JDL にはない）
MERGE_INTO = "車両費"           # サンプルの「まとめ先」（実データでは人が決める）


def _row(number: str, day: str, debit: str, debit_tax: str, credit: str, credit_tax: str, amount: int, memo: str):
    return (number, day, debit, "", "", "", debit_tax, "", str(amount),
            credit, "", "", "", credit_tax, "", str(amount), memo, "", "")


SAMPLE_ROWS = (
    _row("1", "2026/11/02", "普通預金", "対象外", "売上高", "課税売上 10%", 110000, "架空 顧問先売上"),
    _row("2", "2026/11/05", "消耗品費", "課税仕入 10%", "現金", "対象外", 3300, "架空 事務用品"),
    _row("3", "2026/11/12", "会議費", "課税仕入 10%", "普通預金", "対象外", 2200, "架空 打合せ"),
    _row("4", "2026/11/15", CUSTOM_ACCOUNT, "課税仕入 10%", "現金", "対象外", 8800, "架空 ガソリン"),
    _row("5", "2026/11/20", CUSTOM_ACCOUNT, "課税仕入 10%", "現金", "対象外", 1100, "架空 駐車場"),
)


def sample_source_bytes() -> bytes:
    """MF の仕訳帳CSV（エクスポートと同じ19列・Shift_JIS）。5仕訳、すべて架空."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL)
    writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
    writer.writerows(SAMPLE_ROWS)
    return buffer.getvalue().encode("cp932")


def sample_context() -> JdlTargetContext:
    """架空の事務所の JDL 設定（税抜経理・一括比例配分・原則課税。実機で往復確認済みの設定）."""
    built = JdlTargetContextBuilder().build(
        target_format_identity=jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
        product="JDL IBEX 出納帳",
        version="35.5",
        account_master=tuple(JdlAccountIdentity(name, code, name, name) for code, name in SAMPLE_JDL_ACCOUNTS.items()),
        subaccounts=(),
        departments=(),
        tax_processing_mode=JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED,
        department_processing_enabled=False,
        standard_taxation_confirmed=True,
        individual_credit_method_confirmed=False,
        confirmation_state=JdlContextConfirmationState.CONFIRMED,
        provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT,
        no_fuzzy_matching=True,
        no_automatic_replacement=True,
        taxation_method=JdlTaxationMethod.STANDARD,
        input_tax_credit_method=JdlInputTaxCreditMethod.PROPORTIONAL,
    )
    if not built.success or built.context is None:  # pragma: no cover - fixed data
        raise RuntimeError("サンプルの JDL 設定を作れませんでした。")
    return built.context


@dataclass(frozen=True)
class SampleCheck:
    """ステップ2の結果: JDL にそのまま入る科目と、JDL にない科目."""
    journals: int
    same_name: tuple[str, ...]
    missing: tuple[str, ...]           # JDL にない科目（まとめ先を決めるか、JDL に追加する）
    missing_journals: int              # JDL にない科目を使っている仕訳の数

    def render(self) -> str:
        lines = [
            f"仕訳 {self.journals} 件を読みました（架空データ）。",
            f"JDL に同じ名前の科目があるもの: {len(self.same_name)} 科目（{'、'.join(self.same_name)}）",
            f"JDL にない科目: {len(self.missing)} 件（{'、'.join(self.missing)}）… {self.missing_journals} 件の仕訳で使われています",
            "",
            "JDL にない科目は、次のどちらかを選びます。",
            f"  A. JDL の既存の科目にまとめる（例: {CUSTOM_ACCOUNT} → {MERGE_INTO}）… 準備なしで、すぐ変換できます",
            "  B. JDL に科目を追加する … 追加の手順書を作ります。追加したあとで変換します",
        ]
        return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class SampleResult:
    folder: Path
    source: Path
    check: SampleCheck
    output: Path | None                # A（まとめる）で作った JDL 取込用CSV
    output_journals: int
    guide: Path                        # B（JDL に追加）の手順書
    blocking_reasons: tuple[str, ...]
    tax_lines: tuple[str, ...] = ()     # 「MF の税区分 → JDL の課区・税区」（変えていないことを見せる）

    @property
    def ok(self) -> bool:
        return self.output is not None and not self.blocking_reasons

    def render(self) -> str:
        if not self.ok:
            return "サンプルを最後まで変換できませんでした: " + " / ".join(self.blocking_reasons) + "\n"
        return (
            f"A. まとめた場合: {CUSTOM_ACCOUNT} を {MERGE_INTO} にまとめて、{self.output_journals} 件すべてを"
            f" JDL 取込用CSV にしました（{self.output.name}）。\n"
            "   税区分は元のまま、JDL の同じ区分にしました（科目をまとめても税区分は変わりません）: "
            + "、".join(self.tax_lines) + "\n"
            f"B. 追加する場合: JDL での追加手順を {self.guide.name} に書きました。\n"
            "\n"
            "実際の顧問先では: MF の仕訳帳CSV と、事務所の JDL の科目一覧（PDF）を読み込むと、同じチェックが出ます。\n"
            "まとめ先や税区分は、表示される候補から担当者が決めます（このサンプルでは決めた状態にしてあります）。\n"
            "決めた内容は会社設定として保存され、翌月も同じ顧問先にそのまま使えます。\n"
            "このサンプルのファイルは架空データです。実際の JDL には取り込まないでください。\n"
        )


def write_source(folder: Path) -> Path:
    if any(folder.iterdir()):
        raise FileExistsError(f"サンプルは空のフォルダにだけ作ります: {folder}")
    source = folder / "サンプル_架空商事_MF仕訳帳.csv"
    source.write_bytes(sample_source_bytes())
    return source


@dataclass
class SampleSession:
    """ステップ1・2を終えた状態（ステップ3で使う）."""
    folder: Path
    source: Path
    context: JdlTargetContext
    service: MoneyForwardProfileSetupService
    analysis: MoneyForwardProfileSetupAnalysis
    check: SampleCheck
    guide: Path


def start_sample(folder: Path) -> SampleSession:
    """1. 読む・2. チェック。空のフォルダに架空の MF 仕訳と JDL 設定を作り、本番と同じ解析で JDL にない科目を出す."""
    source = write_source(folder)
    work = folder / "_サンプルの設定（架空）"
    work.mkdir()
    context = sample_context()
    context_path = work / "JDL設定.json"
    context_path.write_text(JdlTargetContextLoader().to_json_text(context), encoding="utf-8")
    service = MoneyForwardProfileSetupService(ConversionProfileStore(work / "会社設定"))
    analysis = service.analyze(source, context_path)
    same = tuple(item.source_value for item in analysis.account_items if item.exact_candidate)
    missing = tuple(item.source_value for item in analysis.account_items if not item.exact_candidate)
    missing_journals = sum(1 for row in SAMPLE_ROWS if row[2] in missing or row[9] in missing)
    check = SampleCheck(len(SAMPLE_ROWS), same, missing, missing_journals)

    # B. JDL に追加する場合の手順書（親科目 = まとめ先と同じ科目の下）
    parent_code = next(code for code, name in SAMPLE_JDL_ACCOUNTS.items() if name == MERGE_INTO)
    guide = folder / "サンプル_JDLに科目を追加する手順.txt"
    guide.write_text(
        render_entry_guide([AccountRequest(parent_code, MERGE_INTO, name) for name in missing], []),
        encoding="utf-8",
    )
    return SampleSession(folder, source, context, service, analysis, check, guide)


def finish_sample(session: SampleSession) -> SampleResult:
    """3. 決める: A（既存の科目にまとめる）で、本番と同じ変換処理を通して JDL 取込用CSV を作る.

    サンプルに限り、科目・税区分の確定をここで行う（実データでは担当者が画面で確定する）。
    """
    analysis = session.analysis
    selections = {item.source_value: item.exact_candidate or MERGE_INTO for item in analysis.account_items}
    profile = session.service.save_confirmed_profile(
        company_display_name=SAMPLE_CLIENT,
        analysis=analysis,
        selections=selections,
        explicitly_confirmed=set(selections),
        explicitly_confirmed_tax={item.source_value for item in analysis.tax_items if item.human_confirmable},
    )
    output = session.folder / "サンプル_JDL取込用.csv"
    workflow = MoneyForwardConversionWorkflow()
    prepared = workflow.prepare(
        input_path=session.source, output_path=output, profile=profile, context=session.context,
        company_setting_validated=True,
    )
    reasons = tuple(prepared.summary.blocking_reasons)
    journals = 0
    if not reasons:
        workflow.execute(prepared)
        if output.exists():
            journals = prepared.summary.simple_journal_count + prepared.summary.compound_journal_count
        else:
            reasons = ("JDL 取込用CSV を保存できませんでした。",)
    tax_lines = tuple(
        f"{item.source_value} → {item.target_display}"
        for item in analysis.tax_items if item.human_confirmable and item.source_value != "対象外"
    )
    return SampleResult(
        session.folder, session.source, session.check, output if output.exists() else None, journals,
        session.guide, reasons, tax_lines,
    )


def run_sample(folder: Path) -> SampleResult:
    """1〜3 を続けて行う（CLI・テスト用）."""
    return finish_sample(start_sample(folder))
