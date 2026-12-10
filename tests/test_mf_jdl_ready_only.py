"""MF→JDL: 止まった仕訳を外して残りだけ出す（2026-12-10）. 判定は変えない・本人の確認つき・外せない止まりは月全体を止める."""
from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from accounting_converter.adapters.input.moneyforward import MONEYFORWARD_OBSERVED_HEADER
from accounting_converter.application import mf_jdl_ready_only as ro
from accounting_converter.application.moneyforward_profile_setup import MoneyForwardProfileSetupService
from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
from accounting_converter.infrastructure.jdl_target_context_loader import JdlTargetContextLoader
from accounting_converter.tools import jdl_company_route_table as table
from tests.test_mf_jdl_0009_payroll_pack import B_ROUNDING
from tests.test_mf_jdl_reduced8_pack import P8, P10, S10, SETTING, _row

N = "対象外"
ACCOUNTS = {
    "1111": ("現金", "現金", "現金"), "1311": ("普通預金", "普通預金", "普通預金"), "6121": ("売上高", "売上高", "売上高"),
    "8661": ("事務用品費", "事務用品", "事務用品費"), "7241": ("主要材料費", "主要材料", "主要材料費"),
    "1551": ("売掛金", "売掛金", "売掛金"), "3141": ("買掛金", "買掛金", "買掛金"),
}


def _ok(no, day="2027/02/10"):
    return _row(no, day, "事務用品費", P10, 1100, "現金", N, 1100, f"架空 文具{no}")


# まだ JDL への書き方を確かめていない税区分の例（輸出売上は 0009 の往復で書けるようになった）
EXPORT = _row("13", "2027/02/24", "売上高", "課税売上-返還等 10%", 80000, "普通預金", N, 80000, "架空 返還")
RETURN = _row("14", "2027/02/26", "買掛金", N, 2200, "主要材料費", P10, 2200, "架空 返品")
BASE = tuple(_ok(str(n), f"2027/02/{n + 1:02d}") for n in range(1, 13)) + (EXPORT, RETURN)


class _Fixture:
    def __init__(self, rows, *, unconfirmed_tax=(), rounding=B_ROUNDING):
        self.directory = tempfile.TemporaryDirectory()
        self.folder = Path(self.directory.name)
        self.context = table._probe_context(SETTING, (), ACCOUNTS, rounding)
        context_path = self.folder / "JDL設定.json"
        context_path.write_text(JdlTargetContextLoader().to_json_text(self.context), encoding="utf-8")
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer, lineterminator="\n", quoting=csv.QUOTE_ALL)
        writer.writerow(MONEYFORWARD_OBSERVED_HEADER)
        writer.writerows(rows)
        self.source = self.folder / "mf_2027_02.csv"
        self.source.write_bytes(buffer.getvalue().encode("cp932"))
        service = MoneyForwardProfileSetupService(ConversionProfileStore(self.folder / "会社設定"))
        analysis = service.analyze(self.source, context_path)
        selections = {item.source_value: item.exact_candidate for item in analysis.account_items}
        self.profile = service.save_confirmed_profile(
            company_display_name="架空B社", analysis=analysis, selections=selections,
            explicitly_confirmed=set(selections),
            explicitly_confirmed_tax={
                item.source_value for item in analysis.tax_items
                if item.human_confirmable and item.source_value not in unconfirmed_tax
            },
        )
        self.out = self.folder / "out"
        self.out.mkdir()

    def plan(self, **kwargs):
        return ro.plan_ready_only(self.source, self.profile, self.context, **kwargs)

    def execute(self, plan, checked=None, **kwargs):
        checked = frozenset(item.journal_id for item in plan.excluded) if checked is None else checked
        return ro.execute_ready_only(
            self.source, self.profile, self.context, plan, ro.MfReadyOnlyConfirmation(plan.fingerprint, checked),
            self.out / "B社_JDL取込用.csv", company_name="架空B社", **kwargs,
        )

    def close(self):
        self.directory.cleanup()


class ReadyOnlyTest(unittest.TestCase):
    def setUp(self):
        self.fx = _Fixture(BASE)
        self.addCleanup(self.fx.close)

    def test_plan_splits_with_the_normal_judgment(self):
        plan = self.fx.plan()
        self.assertEqual((14, 12, 2), (plan.total_journals, len(plan.ready_ids), plan.limit))
        self.assertEqual([("13", ro.UNVERIFIED_TAX), ("14", ro.UNVERIFIED_SHAPE)],
                         [(item.transaction_number, item.kind) for item in plan.stopped])
        self.assertTrue(plan.allowed)
        self.assertIn("課税売上-返還等 10%", plan.stopped[0].reason)
        self.assertIn("返品", plan.stopped[1].reason)
        self.assertEqual((), plan.refusals)

    def test_writes_rest_list_note_and_manifest(self):
        result = self.fx.execute(self.fx.plan())
        self.assertEqual("B社_JDL取込用_一部_外した2件.csv", result.output_path.name)
        self.assertEqual((12, 2, 14), (result.output_journals, result.excluded_journals, result.total_journals))
        data = [r for r in csv.reader(io.StringIO(result.output_path.read_bytes().decode("cp932"), newline=""))
                if r and not r[0].startswith("//")]
        self.assertEqual(12, len(data))
        self.assertFalse(any("返還" in r[23] or "返品" in r[23] for r in data))
        manual = list(csv.reader(io.StringIO(result.manual_csv_path.read_text(encoding="utf-8-sig"), newline="")))
        self.assertEqual(["14", "13", "2027/02/24", "売上高", "普通預金", "80,000", "課税売上-返還等 10%", "架空 返還"], manual[1][:8])
        self.assertEqual("15", manual[2][0])
        note = result.note_path.read_text(encoding="utf-8-sig")
        self.assertIn("元の仕訳 14 件 ＝ JDL の取込用CSV 12 件 ＋ 外した 2 件", note)
        self.assertIn("手入力が終わるまで、この月の JDL の残高は 2 件分足りません。", note)
        self.assertIn("2 件分足りません", result.manual_html_path.read_text(encoding="utf-8"))
        manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
        self.assertTrue(manifest["not_full_migration"])
        self.assertEqual((), ro.verify_ready_only(result.manifest_path))
        result.manual_csv_path.write_bytes(b"changed")
        self.assertTrue(ro.verify_ready_only(result.manifest_path))

    def test_each_stop_must_be_checked(self):
        plan = self.fx.plan()
        with self.assertRaises(ValueError):
            self.fx.execute(plan, checked=frozenset({plan.excluded[0].journal_id}))
        self.assertEqual([], list(self.fx.out.iterdir()))

    def test_existing_file_writes_nothing(self):
        plan = self.fx.plan()
        (self.fx.out / "B社_JDL取込用_一部_外した2件_手入力の一覧.csv").write_text("x", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            self.fx.execute(plan)
        self.assertEqual(1, len(list(self.fx.out.iterdir())))

    def test_month_stops_for_the_screen(self):
        stops = ro.month_stops(self.fx.plan())
        self.assertEqual((0, 2, 12), (stops.answerable, len(stops.unmakeable), stops.ready))
        self.assertEqual("13", stops.rows[0].number)


class RefusalTest(unittest.TestCase):
    def _plan(self, rows, **kwargs):
        fx = _Fixture(rows, **{k: v for k, v in kwargs.items() if k in {"unconfirmed_tax", "rounding"}})
        self.addCleanup(fx.close)
        return fx, fx.plan(**{k: v for k, v in kwargs.items() if k not in {"unconfirmed_tax", "rounding"}})

    def test_over_the_limit_stops_the_whole_month(self):
        extra = _row("15", "2027/02/27", "買掛金", N, 3300, "主要材料費", P10, 3300, "架空 返品2")
        fx, plan = self._plan(BASE + (extra,))
        self.assertEqual(2, plan.limit)
        self.assertFalse(plan.allowed)
        self.assertTrue(any("上限" in item for item in plan.refusals))
        with self.assertRaises(ValueError):
            fx.execute(plan)

    def test_answerable_stop_is_not_excludable(self):
        rows = BASE[:12] + (_row("13", "2027/02/24", "事務用品費", P8, 1080, "現金", N, 1080, "架空 お茶"), RETURN)
        _fx, plan = self._plan(rows, unconfirmed_tax={P8})
        kinds = {item.transaction_number: item.kind for item in plan.stopped}
        self.assertEqual(ro.ANSWERABLE, kinds["13"])
        self.assertFalse(plan.allowed)
        self.assertEqual(1, ro.month_stops(plan).answerable)

    def test_opening_balance_is_not_excludable(self):
        opening = _row("0", "2027/02/01", "普通預金", N, 500000, "現金", N, 500000, "")
        _fx, plan = self._plan((opening,) + BASE[:12] + (RETURN,))
        self.assertFalse(plan.allowed)
        self.assertTrue(any(item.opening_balance for item in plan.stopped))
        _fx2, acknowledged = self._plan((opening,) + BASE[:12] + (RETURN,), opening_balance_acknowledged=True)
        self.assertTrue(acknowledged.allowed)

    def test_nothing_stopped_means_nothing_to_exclude(self):
        _fx, plan = self._plan(BASE[:12])
        self.assertFalse(plan.allowed)
        self.assertEqual((), plan.stopped)

    def test_limit(self):
        self.assertEqual([1, 1, 2, 10, 10], [ro.exclusion_limit(n) for n in (1, 10, 14, 100, 500)])

    def test_answerable_wins_over_unverified_tax_in_the_same_journal(self):
        # 科目・税区分の確認待ち（②で答えられる）と、確かめていない税区分が同じ仕訳にある → 外せない
        both = _row("15", "2027/02/27", "事務用品費", P10, 1100, "売上高", "課税売上-返還等 10%", 1100, "架空 両方")
        rows = tuple(_ok(str(n), f"2027/02/{n + 1:02d}") for n in range(1, 12)) + (both,)
        _fx, plan = self._plan(rows, unconfirmed_tax={P10})
        item = next(item for item in plan.stopped if item.transaction_number == "15")
        self.assertEqual(ro.ANSWERABLE, item.kind)
        self.assertFalse(item.excludable)
        self.assertFalse(plan.allowed)

    def test_data_problems_are_not_excludable(self):
        # 摘要が長すぎるなど、直せる問題・データの問題は外さない（月全体を止める）
        long_memo = _row("15", "2027/02/27", "事務用品費", P10, 1100, "現金", N, 1100, "架空" + "あ" * 40)
        rows = tuple(_ok(str(n), f"2027/02/{n + 1:02d}") for n in range(1, 12)) + (long_memo,)
        _fx, plan = self._plan(rows)
        item = next(item for item in plan.stopped if item.transaction_number == "15")
        self.assertEqual(ro.OTHER, item.kind)
        self.assertFalse(plan.allowed)

    def test_rounding_not_chosen_is_answerable(self):
        # 「JDLの税設定」で端数処理をまだ選んでいない → 選べば済むので外さない
        from accounting_converter.adapters.output.jdl.models import JdlTaxRounding

        fraction = _row("15", "2027/02/27", "事務用品費", P10, 1105, "現金", N, 1105, "架空 端数")
        rows = tuple(_ok(str(n), f"2027/02/{n + 1:02d}") for n in range(1, 12)) + (fraction,)
        unset = (JdlTaxRounding.UNCONFIRMED, JdlTaxRounding.UNCONFIRMED)
        _fx, plan = self._plan(rows, rounding=unset)
        item = next(item for item in plan.stopped if item.transaction_number == "15")
        self.assertEqual(ro.ANSWERABLE, item.kind)
        self.assertFalse(plan.allowed)


class StopCodeKindTest(unittest.TestCase):
    """止まりの種類はコードで決める。workflow の STOP_* を全部並べて種類を固定し、知らないコードは外さない."""

    FIXED = {
        "STOP_MAPPING_UNCONFIRMED": ro.ANSWERABLE,
        "STOP_TAX_ROUNDING_UNSET": ro.ANSWERABLE,       # 端数処理を選べば済む
        "STOP_TAX_CATEGORY_UNVERIFIED": ro.UNVERIFIED_TAX,
        "STOP_TAX_FOLLOWS_CATEGORY": ro.OTHER,          # 単独では外さない
        "STOP_RETURN_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_SHAPE_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_SHAPE_SUBACCOUNT_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_SHAPE_TAX_COMBINATION_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_ACCOUNT_TAX_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_ROUNDING_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_TAX_SIDE_SUBACCOUNT_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_REDUCED8_SHAPE_UNVERIFIED": ro.UNVERIFIED_SHAPE,
        "STOP_OTHER": ro.OTHER,
    }

    @staticmethod
    def _summary(*codes):
        from types import SimpleNamespace

        return SimpleNamespace(stop_codes=codes, unresolved_mapping_count=0)

    def test_every_stop_code_has_a_fixed_kind(self):
        from accounting_converter.application import moneyforward_conversion_workflow as wf

        names = {name for name in dir(wf) if name.startswith("STOP_")}
        self.assertEqual(set(self.FIXED), names)        # 新しいコードを足したら、ここで種類を決める
        for name, kind in self.FIXED.items():
            with self.subTest(name):
                self.assertEqual(kind, ro._kind(self._summary(getattr(wf, name))))

    def test_combinations_and_unknown_codes(self):
        from accounting_converter.application import moneyforward_conversion_workflow as wf

        self.assertEqual(ro.OTHER, ro._kind(self._summary("SOMETHING_NEW")))
        self.assertEqual(ro.OTHER, ro._kind(self._summary()))
        self.assertEqual(ro.OTHER, ro._kind(self._summary(wf.STOP_SHAPE_UNVERIFIED, wf.STOP_OTHER)))
        self.assertEqual(ro.OTHER, ro._kind(self._summary(wf.STOP_SHAPE_UNVERIFIED, "SOMETHING_NEW")))
        self.assertEqual(ro.ANSWERABLE,
                         ro._kind(self._summary(wf.STOP_TAX_CATEGORY_UNVERIFIED, wf.STOP_MAPPING_UNCONFIRMED)))
        self.assertEqual(ro.UNVERIFIED_TAX,
                         ro._kind(self._summary(wf.STOP_TAX_CATEGORY_UNVERIFIED, wf.STOP_TAX_FOLLOWS_CATEGORY)))
        self.assertEqual(ro.ANSWERABLE,
                         ro._kind(self._summary(wf.STOP_ROUNDING_UNVERIFIED, wf.STOP_TAX_ROUNDING_UNSET)))
        self.assertEqual(wf.STOP_TAX_ROUNDING_UNSET,
                         wf.MoneyForwardConversionWorkflow._tax_excluded_gap_code(("JDL_TAX_ROUNDING_UNCONFIRMED",)))
        self.assertEqual(wf.STOP_ROUNDING_UNVERIFIED,
                         wf.MoneyForwardConversionWorkflow._tax_excluded_gap_code(("TAX10_COMPANY_ROUNDING_UNVERIFIED",)))
        self.assertEqual(ro.OTHER,
                         ro._kind(self._summary(wf.STOP_SHAPE_UNVERIFIED, wf.STOP_TAX_FOLLOWS_CATEGORY)))


class StopCountsTest(unittest.TestCase):
    """記録シート用: 止まりの種類ごとの件数を1行で（仕訳の中身は出さない）."""

    def test_counts_line_in_month_stops_manual_list_and_note(self):
        fx = _Fixture(BASE)
        self.addCleanup(fx.close)
        plan = fx.plan()
        stops = ro.month_stops(plan)
        self.assertEqual((("RETURN_UNVERIFIED", 1), ("TAX_CATEGORY_UNVERIFIED", 1)), stops.counts)
        line = "止まりの種類ごとの件数: 返品・値引き 1件／確かめていない税区分 1件"     # 画面・印刷物は日本語だけ
        coded = "止まりの種類ごとの件数: 返品・値引き 1件（RETURN_UNVERIFIED）／確かめていない税区分 1件（TAX_CATEGORY_UNVERIFIED）"
        self.assertEqual(line, stops.counts_line)
        self.assertEqual({"RETURN_UNVERIFIED", "TAX_CATEGORY_UNVERIFIED"}, {row.stop_code for row in stops.rows})
        self.assertNotIn("架空", stops.counts_line)
        result = fx.execute(plan)
        html = result.manual_html_path.read_text(encoding="utf-8")
        self.assertIn(line, html)
        self.assertNotIn("UNVERIFIED", html)
        self.assertIn(coded, result.note_path.read_text(encoding="utf-8-sig"))     # 控え（記録用）にはコードを残す

    def test_every_code_has_a_label(self):
        from accounting_converter.application import moneyforward_conversion_workflow as wf

        codes = {getattr(wf, name) for name in dir(wf) if name.startswith("STOP_")}
        self.assertEqual(codes | {ro.OPENING_BALANCE_CODE}, set(ro.STOP_LABELS))

    def test_following_code_counts_under_the_main_code(self):
        from accounting_converter.application import moneyforward_conversion_workflow as wf

        item = ro.StoppedJournal("j", "1", "2027/02/01", (2,), "", "", 0, "", "", (), ro.UNVERIFIED_TAX,
                                 stop_codes=(wf.STOP_TAX_FOLLOWS_CATEGORY, wf.STOP_TAX_CATEGORY_UNVERIFIED))
        self.assertEqual(wf.STOP_TAX_CATEGORY_UNVERIFIED, item.stop_code)


if __name__ == "__main__":
    unittest.main()
