"""MF→JDL の架空サンプルが、本番と同じ解析・変換処理で最後まで進むこと（初めての人の入口）."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from accounting_converter.application import sample_mf_jdl as sm
from accounting_converter.domain.mapping import MappingStatus


class SampleMfJdlTest(unittest.TestCase):
    def test_check_finds_only_the_custom_account(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            session = sm.start_sample(Path(directory))
            self.assertEqual(("社長車両費",), session.check.missing)
            self.assertEqual(2, session.check.missing_journals)
            self.assertEqual(5, session.check.journals)
            self.assertNotIn("車両費", session.check.same_name)
            text = session.check.render()
            self.assertIn("JDL にない科目: 1 件（社長車両費）", text)
            self.assertIn("A. JDL の既存の科目にまとめる", text)
            guide = session.guide.read_text(encoding="utf-8")
            self.assertIn("「8441 車両費」の行を選び", guide)
            self.assertIn("正式名称: 社長車両費", guide)
            self.assertIn("略名称:   社長車両", guide)  # JDL の略名称は4文字まで

    def test_sample_runs_to_the_end_through_the_real_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            result = sm.run_sample(folder)
            self.assertTrue(result.ok, result.blocking_reasons)
            self.assertEqual(5, result.output_journals)
            rows = result.output.read_text(encoding="cp932").splitlines()
            self.assertEqual(6, len(rows))
            self.assertNotIn("社長車両費", "\n".join(rows))
            self.assertEqual(2, sum(",8441,車両費,車両費," in row for row in rows))
            self.assertIn("1111,,20261102,1311,普通預金", rows[1])
            self.assertIn("売　上,10%,外税,110000,10000", rows[1])
            self.assertIn("A. まとめた場合", result.render())
            self.assertIn("課税仕入 10% → 仕入 / 10%（税抜）", result.render())
            self.assertIn("税区分は元のまま", result.render())
            self.assertIn("実際の JDL には取り込まないでください", result.render())
            # すべてサンプルのフォルダの中だけ
            self.assertTrue(all(folder in p.parents for p in folder.rglob("*")))

    def test_sample_confirms_out_of_scope_tax_as_blank_with_evidence(self) -> None:
        # 対象外（JDL では課区・税区が空欄）も、会社設定の保存で確定できる
        with tempfile.TemporaryDirectory() as directory:
            session = sm.start_sample(Path(directory))
            sm.finish_sample(session)
            profiles = list((Path(directory) / "_サンプルの設定（架空）" / "会社設定").rglob("*.json"))
            self.assertEqual(1, len(profiles))
            from accounting_converter.infrastructure.conversion_profile_store import ConversionProfileStore
            store = ConversionProfileStore(profiles[0].parent)
            profile = store.get(profiles[0].stem)
            mapping = profile.tax_mappings["対象外"]
            self.assertIs(MappingStatus.USER_CONFIRMED, mapping.status)
            self.assertEqual("", mapping.target_value)
            self.assertTrue(mapping.metadata["jdl_evidence_id"])

    def test_sample_refuses_a_folder_that_is_not_empty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "mine.csv").write_text("x", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                sm.start_sample(folder)
            self.assertEqual(["mine.csv"], [p.name for p in folder.iterdir()])

    def test_sample_is_fictitious_and_shift_jis(self) -> None:
        text = sm.sample_source_bytes().decode("cp932")
        self.assertTrue(all("架空" in line for line in text.splitlines()[1:]))


if __name__ == "__main__":
    unittest.main()
