"""架空のサンプルで最後まで変換できること（初めての人の入口）."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from accounting_converter.application import journal_conversion as jc
from accounting_converter.application import sample_data as sd


class SampleDataTest(unittest.TestCase):
    def test_sample_runs_to_the_end_in_its_own_folder(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            paths, result, output = sd.run_sample(folder)
            self.assertTrue(result.complete, result.report)
            self.assertEqual(5, result.total)
            text = output.read_text(encoding="utf-8")
            self.assertIn("【7399 社長車両費】架空 ガソリン", text)  # 独自科目を車両費にまとめ、元の名前を残す
            self.assertIn(",車両費,", text)
            self.assertNotIn("社長車両費,", text)  # 科目としては出さない
            self.assertTrue(jc.output_ids_path(output).exists())
            self.assertEqual({folder}, {p.parent for p in folder.iterdir()})

    def test_sample_refuses_a_folder_that_is_not_empty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "mine.csv").write_text("x", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                sd.write_sample(folder)
            self.assertEqual(["mine.csv"], [p.name for p in folder.iterdir()])

    def test_sample_is_fictitious_and_shift_jis(self) -> None:
        text = sd.sample_source_bytes().decode("cp932")
        self.assertTrue(all("架空" in line for line in text.splitlines()[1:]))


if __name__ == "__main__":
    unittest.main()
