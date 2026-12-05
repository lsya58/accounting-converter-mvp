"""変換できる仕訳だけの出力と、止まった仕訳を直した後の「残りだけ」の変換。架空データのみ."""
from __future__ import annotations

import csv
import io

from accounting_converter.application import journal_conversion as jc
from tests.test_convert_journals import JDL_MAP, ToolCase, jdl_rows, jdl_text

PARTIAL_MAP = {key: value for key, value in JDL_MAP.items() if key != "7312 会議費"}  # 仕訳3 だけが止まる


class PartialConversionTest(ToolCase):
    def setUp(self) -> None:
        super().setUp()
        self.source = self.dir / "jdl.csv"
        self.source.write_bytes(jdl_text(jdl_rows()))
        accounts = self.accounts("現金", "消耗品費", "会議費", "売上高")
        self.common = ("--from", "jdl", "--to", "freee", str(self.source), "--target-accounts", str(accounts),
                       "--jdl-tax-method", "一括比例配分")
        sheet = self.dir / "sheet.csv"
        code, _, err = self.run_tool("sheet", *self.common, "--out", str(sheet))
        self.assertEqual(0, code, err)
        self.sheet = sheet

    def rows(self, path):
        return list(csv.reader(io.StringIO(path.read_text(encoding="utf-8-sig"))))

    def test_without_ready_only_nothing_is_written(self) -> None:
        out = self.dir / "freee.csv"
        code, report, _ = self.run_tool("convert", *self.common, "--sheet", str(self.fill(self.sheet, PARTIAL_MAP)),
                                        "--out", str(out))
        self.assertEqual(1, code)
        self.assertFalse(out.exists())
        self.assertIn("2件変換できます・1件は確認が必要です", report)

    def test_ready_only_then_the_rest_after_the_fix(self) -> None:
        out = self.dir / "freee.csv"
        code, report, err = self.run_tool(
            "convert", *self.common, "--sheet", str(self.fill(self.sheet, PARTIAL_MAP)), "--out", str(out), "--ready-only")
        self.assertEqual(1, code, err)  # 止まった仕訳が残っていることは終了コードで伝える
        written = self.rows(out)
        self.assertEqual({"1", "2"}, {row[2] for row in written[1:]})  # 伝票番号: 仕訳3 は入らない
        self.assertEqual(3, len(written))  # header + 仕訳1・2 の 2 行（仕訳3 の行は1行も入らない）
        stopped = self.rows(jc.stopped_list_path(out))
        self.assertEqual(list(jc.STOPPED_LIST_HEADER), stopped[0])
        self.assertEqual(1, len({row[0] for row in stopped[1:]}))
        self.assertIn("7312 会議費", stopped[1][1])
        self.assertEqual("利用者", stopped[1][2])
        ids = jc.read_output_ids(jc.output_ids_path(out))
        self.assertEqual(2, len(ids))

        # 会議費を確定して、前回の出力を除いて変換し直す → 仕訳3 だけ。伝票番号は元の順のまま 3
        rest = self.dir / "freee_rest.csv"
        code, report, err = self.run_tool(
            "convert", *self.common, "--sheet", str(self.fill(self.sheet, JDL_MAP)), "--out", str(rest),
            "--previous-output", str(jc.output_ids_path(out)))
        self.assertEqual(0, code, report + err)
        self.assertIn("前回出力済みの2件は除きました", report)
        rest_rows = self.rows(rest)
        self.assertEqual({"3"}, {row[2] for row in rest_rows[1:]})
        self.assertEqual(2, len(rest_rows) - 1)

    def test_a_record_from_another_file_is_refused(self) -> None:
        record = self.dir / "other.txt"
        record.write_text("# 別の顧問先\nOTHER-1\n", encoding="utf-8")
        out = self.dir / "freee.csv"
        code, _, err = self.run_tool("convert", *self.common, "--sheet", str(self.fill(self.sheet, JDL_MAP)),
                                     "--out", str(out), "--previous-output", str(record))
        self.assertEqual(2, code)
        self.assertIn("1件もありません", err)
        self.assertFalse(out.exists())

    def test_partial_write_never_overwrites_any_of_its_files(self) -> None:
        out = self.dir / "freee.csv"
        jc.stopped_list_path(out).write_text("前からある", encoding="utf-8")
        filled = self.fill(self.sheet, PARTIAL_MAP)
        before = sorted(p.name for p in self.dir.iterdir())
        code, _, err = self.run_tool(
            "convert", *self.common, "--sheet", str(filled), "--out", str(out), "--ready-only")
        self.assertEqual(2, code)
        self.assertIn("上書きしません", err)
        self.assertFalse(out.exists())
        self.assertEqual(before, sorted(p.name for p in self.dir.iterdir()))
        self.assertFalse(jc.output_ids_path(out).exists())

    def test_all_stopped_gives_no_partial(self) -> None:
        out = self.dir / "freee.csv"
        code, _, _ = self.run_tool("convert", *self.common, "--sheet", str(self.fill(self.sheet, {})),
                                   "--out", str(out), "--ready-only")
        self.assertEqual(1, code)
        self.assertFalse(out.exists())


class FormatFixTest(ToolCase):
    """摘要の長さ・改行は、利用者が選んだときだけ直す。金額・税には触れない。"""

    def setUp(self) -> None:
        super().setUp()
        rows = jdl_rows()
        rows[1][23] = "長" * 250               # 仕訳2: MF の上限 200 文字を超える
        self.source = self.dir / "jdl.csv"
        self.source.write_bytes(jdl_text(rows))
        accounts = self.accounts("現金", "消耗品費", "会議費", "売上高")
        self.common = ("--from", "jdl", "--to", "mf", str(self.source), "--target-accounts", str(accounts),
                       "--jdl-tax-method", "一括比例配分", "--mf-rounding", "切り捨て")
        sheet = self.dir / "sheet.csv"
        code, _, err = self.run_tool("sheet", *self.common, "--out", str(sheet))
        self.assertEqual(0, code, err)
        self.filled = self.fill(sheet, JDL_MAP)

    def test_default_still_stops(self) -> None:
        out = self.dir / "mf.csv"
        code, report, _ = self.run_tool("convert", *self.common, "--sheet", str(self.filled), "--out", str(out))
        self.assertEqual(1, code)
        self.assertIn("200 文字", report)
        self.assertFalse(out.exists())

    def test_chosen_fix_converts_and_is_recorded_without_touching_amounts(self) -> None:
        out = self.dir / "mf.csv"
        code, report, err = self.run_tool(
            "convert", *self.common, "--sheet", str(self.filled), "--out", str(out), "--truncate-long-descriptions")
        self.assertEqual(0, code, report + err)
        text = out.read_text(encoding="utf-8")
        self.assertNotIn("長" * 201, text)
        changes = list(csv.reader(io.StringIO(jc.changes_path(out).read_text(encoding="utf-8-sig"))))
        self.assertEqual(2, len(changes))
        self.assertEqual("長" * 250, changes[1][3])
        self.assertEqual(200, len(changes[1][4]))
        # 摘要がはじめから 200 文字だった場合の出力と、1文字も違わない（金額・税は同じ）
        rows = jdl_rows()
        rows[1][23] = "長" * 200
        self.source.write_bytes(jdl_text(rows))
        plain = self.dir / "plain.csv"
        code, _, err = self.run_tool("convert", *self.common, "--sheet", str(self.filled), "--out", str(plain))
        self.assertEqual(0, code, err)
        self.assertEqual(plain.read_text(encoding="utf-8"), text)

    def test_suggest_fixes_finds_only_the_helpful_fix_and_changes_nothing(self) -> None:
        from accounting_converter.application import format_fixes as ff

        request = jc.ConversionRequest(
            source="jdl", target="mf", source_path=self.source, target_accounts=("現金", "消耗品費", "会議費", "売上高"),
            jdl_tax_method="一括比例配分", mf_rounding="切り捨て")
        sheet_text = jc.read_text(self.filled)
        before = sorted(p.name for p in self.dir.iterdir())
        self.assertEqual((("truncate",), 1), ff.suggest_fixes(request, sheet_text))
        self.assertEqual(before, sorted(p.name for p in self.dir.iterdir()))
        from dataclasses import replace
        self.assertEqual(((), 0), ff.suggest_fixes(replace(request, format_fixes=frozenset({"truncate"})), sheet_text))

    def test_newlines_become_one_space_only_when_chosen(self) -> None:
        from dataclasses import replace

        from accounting_converter.application import format_fixes as ff
        from accounting_converter.application.jdl_source import load_jdl_entries
        from accounting_converter.domain.journal_rows import LINE_ROW_DESCRIPTION_KEY

        entry = load_jdl_entries(self.source, tax_method="一括比例配分")[0]
        lines = [replace(line, metadata={**line.metadata, LINE_ROW_DESCRIPTION_KEY: "架空\r\n文具"})
                 for line in entry.lines]
        entry = replace(entry, lines=lines)
        same, none = ff.apply_format_fixes([entry], "freee", ())
        self.assertIs(entry, same[0])
        self.assertEqual((), none)
        fixed, changes = ff.apply_format_fixes([entry], "freee", {ff.FIX_NEWLINES})
        self.assertEqual({"架空 文具"}, {line.metadata[LINE_ROW_DESCRIPTION_KEY] for line in fixed[0].lines})
        self.assertEqual([(line.amount, line.tax_info) for line in entry.lines],
                         [(line.amount, line.tax_info) for line in fixed[0].lines])
        self.assertEqual(1, len(changes))
        with self.assertRaises(ValueError):
            ff.apply_format_fixes([entry], "freee", {"amounts"})

    def test_yayoi_truncation_counts_bytes(self) -> None:
        from accounting_converter.application.format_fixes import _truncate
        self.assertEqual("あ" * 32, _truncate("あ" * 40, 64, True))
        self.assertEqual("a" + "あ" * 31, _truncate("a" + "あ" * 40, 64, True))
