"""補助科目つきの課税仕訳の往復パック（0002、2027-02、架空3仕訳）が、今の MF→JDL の経路の出力と同じ形かを確かめる.

Reo さんの判断（2026-12-07「例外として1回だけやる」）で作るパック。AGENTS.md の「MF→JDL の新しい probe は作らない」の
例外で、往復は1回だけ。パックの JDL 取込ファイルは、補助のない形で今の MF の経路（MoneyForwardConversionWorkflow）が
出す本物の行に、補助の列（コード・名称）だけを足したもの。税のある側の補助は今の経路では止める（許すのは往復が
一致したあと、製品化の PR で、一致した課区×側だけ）。詳細は tests/evidence/mf_jdl_tax_side_subaccount_t1/README.md。

パックを作り直すとき（中身を変えたときだけ）:
  REGENERATE_TAX_SIDE_SUBACCOUNT_PACK=1 PYTHONPATH=src python3 -m unittest tests.test_mf_jdl_tax_side_subaccount_pack
"""
from __future__ import annotations

import csv
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import accounting_converter.application.sample_mf_jdl as sample

PACK = Path(__file__).resolve().parent / "evidence" / "mf_jdl_tax_side_subaccount_t1"
SOURCE = PACK / "mf_source_synthetic.csv"
IMPORT = PACK / "jdl_import_pack_cp932.csv"

# 0002 エビデンス用テスト01 の科目（税抜・原則・一括比例配分・切捨て）。補助は下の SUBACCOUNTS
ACCOUNTS = {"1111": "現金", "1551": "売掛金", "3141": "買掛金", "6121": "売上高", "8621": "消耗品費"}
ROWS = (
    sample._row("1", "2027/02/01", "消耗品費", "課税仕入 10%", "現金", "対象外", 3300, "架空 補助つき仕入"),
    sample._row("2", "2027/02/02", "売掛金", "対象外", "売上高", "課税売上 10%", 11000, "架空 補助つき売上"),
    sample._row("3", "2027/02/03", "消耗品費", "課税仕入 10%", "買掛金", "対象外", 5500, "架空 両側補助"),
)
# 行ごとの (借方補助, 借方補助名称, 貸方補助, 貸方補助名称)。新規の3つは PC で手で足す（README の手順）
SUBACCOUNTS = (
    ("0001", "テスト補助01", "", ""),                       # 8621-0001 は登録済み
    ("0004", "テスト売掛補助04", "0001", "テスト売上補助01"),  # 1551-0004・6121-0001 は新規
    ("0001", "テスト補助01", "0003", "テスト買掛補助03"),      # 3141-0003 は新規
)
DEBIT_SUB, DEBIT_SUB_NAME, CREDIT_SUB, CREDIT_SUB_NAME = 6, 7, 16, 17


def route_output() -> tuple[bytes, bytes]:
    """(MF の仕訳帳 CSV, 補助のない形で今の MF→JDL の経路が出した JDL 取込ファイル)."""
    folder = Path(tempfile.mkdtemp())
    with mock.patch.object(sample, "SAMPLE_JDL_ACCOUNTS", ACCOUNTS), mock.patch.object(sample, "SAMPLE_ROWS", ROWS), \
            mock.patch.object(sample, "MERGE_INTO", "消耗品費"):
        result = sample.run_sample(folder)
    if not result.ok:
        raise AssertionError(f"今の経路で変換できません: {result.blocking_reasons}")
    return result.source.read_bytes(), result.output.read_bytes()


def _context_with_subaccounts():
    from accounting_converter.adapters.output.jdl import (
        JdlAccountIdentity, JdlContextConfirmationState, JdlContextProvenance, JdlInputTaxCreditMethod,
        JdlTargetContextBuilder, JdlTaxationMethod,
    )
    from accounting_converter.adapters.output.jdl.models import JdlSubaccountIdentity
    from accounting_converter.profiles.jdl_official import JdlTaxProcessingMode
    from accounting_converter.profiles.known_formats import jdl_ibex_cashbook_official_journal_import_schema_definition

    subs = tuple(
        JdlSubaccountIdentity(ACCOUNTS[parent], name, code, code, name, True, parent, name)
        for parent, code, name in TARGET_SUBACCOUNTS.values()
    )
    built = JdlTargetContextBuilder().build(
        target_format_identity=jdl_ibex_cashbook_official_journal_import_schema_definition().identity,
        product="JDL IBEX 出納帳", version="35.5",
        account_master=tuple(JdlAccountIdentity(n, c, n, n) for c, n in ACCOUNTS.items()),
        subaccounts=subs, departments=(), tax_processing_mode=JdlTaxProcessingMode.TAXABLE_TAX_EXCLUDED,
        department_processing_enabled=False, standard_taxation_confirmed=True,
        individual_credit_method_confirmed=False, confirmation_state=JdlContextConfirmationState.CONFIRMED,
        provenance=JdlContextProvenance.USER_CONFIRMED_RUNTIME_SNAPSHOT, no_fuzzy_matching=True,
        no_automatic_replacement=True, taxation_method=JdlTaxationMethod.STANDARD,
        input_tax_credit_method=JdlInputTaxCreditMethod.PROPORTIONAL,
    )
    assert built.context is not None
    return built.context


# 元の科目 → (JDL の親科目コード, 補助コード, 補助名)。補助のない仕訳に、人が確認した既定の補助を付ける
TARGET_SUBACCOUNTS = {
    "消耗品費": ("8621", "0001", "テスト補助01"),
    "売掛金": ("1551", "0004", "テスト売掛補助04"),
    "売上高": ("6121", "0001", "テスト売上補助01"),
    "買掛金": ("3141", "0003", "テスト買掛補助03"),
}


def route_output_with_subaccounts(rows=ROWS) -> tuple[tuple[str, ...], bytes | None]:
    """補助を人が確認した状態で、MF→JDL の経路そのものに出させる（止まった理由, 出力）."""
    import dataclasses

    from accounting_converter.application.moneyforward_conversion_workflow import MoneyForwardConversionWorkflow
    from accounting_converter.domain.mapping import (
        DEFAULT_SUBACCOUNT_SOURCE_VALUE, MappingKey, MappingStatus, MappingType, MappingValue, SubaccountPolicy,
    )

    folder = Path(tempfile.mkdtemp())
    with mock.patch.object(sample, "SAMPLE_JDL_ACCOUNTS", ACCOUNTS), mock.patch.object(sample, "SAMPLE_ROWS", rows), \
            mock.patch.object(sample, "MERGE_INTO", "消耗品費"), \
            mock.patch.object(sample, "sample_context", _context_with_subaccounts):
        session = sample.start_sample(folder)
    analysis = session.analysis
    selections = {i.source_value: i.exact_candidate or "消耗品費" for i in analysis.account_items}
    profile = session.service.save_confirmed_profile(
        company_display_name="架空", analysis=analysis, selections=selections,
        explicitly_confirmed=set(selections),
        explicitly_confirmed_tax={i.source_value for i in analysis.tax_items if i.human_confirmable},
    )
    subs = dict(profile.subaccount_context_mappings)
    used = {row[2] for row in rows} | {row[9] for row in rows}
    for source, (_parent, code, name) in TARGET_SUBACCOUNTS.items():
        if source in used:
            subs[MappingKey(MappingType.SUBACCOUNT, DEFAULT_SUBACCOUNT_SOURCE_VALUE, source)] = MappingValue(
                DEFAULT_SUBACCOUNT_SOURCE_VALUE, name, MappingStatus.USER_CONFIRMED, parent_account=source,
                metadata={"target_code": code, "output_code": code, "output_name": name,
                          "subaccount_policy": SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value})
    profile = dataclasses.replace(profile, subaccount_context_mappings=subs)
    output = folder / "o.csv"
    workflow = MoneyForwardConversionWorkflow()
    prepared = workflow.prepare(input_path=session.source, output_path=output, profile=profile,
                                context=session.context, company_setting_validated=True)
    reasons = tuple(prepared.summary.blocking_reasons)
    if reasons:
        return reasons, None
    workflow.execute(prepared)
    return (), output.read_bytes()


def with_subaccounts(output: bytes) -> bytes:
    text = output.decode("cp932")
    newline = "\r\n" if "\r\n" in text else "\n"
    rows = list(csv.reader(io.StringIO(text, newline="")))
    data = [row for row in rows if row and not row[0].startswith("//")]
    if len(data) != len(SUBACCOUNTS):
        raise AssertionError("仕訳の数が想定と違います")
    for row, (debit, debit_name, credit, credit_name) in zip(data, SUBACCOUNTS):
        row[DEBIT_SUB], row[DEBIT_SUB_NAME], row[CREDIT_SUB], row[CREDIT_SUB_NAME] = debit, debit_name, credit, credit_name
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator=newline).writerows(rows)
    return buffer.getvalue().encode("cp932")


class TaxSideSubaccountPackTest(unittest.TestCase):
    def test_real_reexport_from_0002_matches_the_pack(self) -> None:
        import contextlib
        from accounting_converter.tools import convert_journals

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = convert_journals.main([
                "check-jdl",
                "--sent", str(PACK / "jdl_import_pack_cp932.csv"),
                "--reexport", str(PACK / "reexport_202702.csv"),
            ])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("結果: 一致", out.getvalue())

    def test_pack_is_the_route_output_plus_subaccount_columns(self) -> None:
        source, output = route_output()
        pack = with_subaccounts(output)
        if os.environ.get("REGENERATE_TAX_SIDE_SUBACCOUNT_PACK"):
            SOURCE.write_bytes(source)
            IMPORT.write_bytes(pack)
        self.assertEqual(SOURCE.read_bytes(), source)
        self.assertEqual(IMPORT.read_bytes(), pack)

    def test_pack_rows_have_the_shape_the_route_will_write(self) -> None:
        rows = [row for row in csv.reader(io.StringIO(IMPORT.read_bytes().decode("cp932"), newline=""))
                if row and not row[0].startswith("//")]
        self.assertEqual(3, len(rows))
        for row in rows:
            self.assertEqual(30, len(row))
            self.assertEqual("1111", row[0])
            self.assertTrue(row[2].startswith("202702"))
        purchase, sales, both = rows
        # 税のある側に補助（科目名・補助名つき、税額あり、相手側の税欄は空）
        self.assertEqual(["8621", "消耗品費", "消耗品費", "0001", "テスト補助01", "仕　入", "10%", "内税", "3300", "300"],
                         purchase[3:13])
        self.assertEqual(["", "", "", "", ""], purchase[16:21])
        self.assertEqual(["6121", "売上高", "売上高", "0001", "テスト売上補助01", "売　上", "10%", "外税", "11000", "1000"],
                         sales[13:23])
        self.assertEqual(["1551", "売掛金", "売掛金", "0004", "テスト売掛補助04", "", "", ""], sales[3:11])
        self.assertEqual(["0001", "テスト補助01", "仕　入", "10%", "内税"], both[6:11])
        self.assertEqual(["3141", "買掛金", "買掛金", "0003", "テスト買掛補助03", "", "", ""], both[13:21])

    def test_route_now_writes_the_pack_exactly(self) -> None:
        # 往復が一致したので（EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001）、補助を確認済みにすれば
        # 経路そのものがパックと同じバイト列を書く（補助の列を足しただけの形が本物の出力になる）
        reasons, output = route_output_with_subaccounts()
        self.assertEqual((), reasons)
        self.assertEqual(IMPORT.read_bytes(), output)

    def test_allowed_scope_is_only_the_matched_tax_and_side(self) -> None:
        from accounting_converter.adapters.output.jdl.tax_semantics import JdlTaxSemantic
        from accounting_converter.application import moneyforward_tax_excluded_evidence as evidence

        self.assertEqual(evidence.TAX_SIDE_SUBACCOUNT_VERIFIED, frozenset({
            ("DEBIT", JdlTaxSemantic.PURCHASE_10_INTERNAL.value),
            ("CREDIT", JdlTaxSemantic.SALES_10_EXTERNAL.value),
        }))
        self.assertEqual(evidence.TAX_SIDE_SUBACCOUNT_EVIDENCE_ID,
                         "EVID-MF-JDL-35-5-TAX-SIDE-SUBACCOUNT-0002-ROUNDTRIP-001")

    def test_out_of_scope_tax_side_subaccounts_still_stop(self) -> None:
        # 非課税仕入に補助（往復していない課区）は今までどおり止まる
        rows = (sample._row("1", "2027/02/01", "消耗品費", "非課税仕入", "現金", "対象外", 3300, "架空 非課税"),)
        reasons, output = route_output_with_subaccounts(rows)
        self.assertIsNone(output)
        self.assertTrue(any("補助科目" in reason for reason in reasons), reasons)
        for reason in reasons:
            for word in ("税区分確認が必要", "実機", "Evidence"):
                self.assertNotIn(word, reason)

if __name__ == "__main__":
    unittest.main()
