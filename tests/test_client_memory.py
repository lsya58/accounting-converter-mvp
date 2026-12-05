"""顧問先ごとの科目対応の記憶（このPCの中だけ）."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from accounting_converter.application import client_memory as cm

SHEET = (
    "﻿元の科目,元の補助,a,b,c,d,e,f,g,確定する科目,確定する補助科目,新規,残す\r\n"
    "1111 現金,,,,,,,,,現金,,,\r\n"
    "7399 社長車両費,,,,,,,,,車両費,,,はい\r\n"
    "7312 会議費,,,,,,,,,,,,\r\n"
    "1131 普通預金,A銀行,,,,,,,,,,,\r\n"
)


class ClientMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "mem"
        self.memory = cm.ClientMemory(self.root)

    def test_save_load_and_keep_one_previous(self) -> None:
        self.assertIsNone(self.memory.load("架空商事", "jdl", "freee"))
        self.memory.save("架空商事", "jdl", "freee", "first")
        self.memory.save("架空商事", "jdl", "freee", SHEET)
        self.assertEqual(SHEET.lstrip("﻿"), self.memory.load("架空商事", "jdl", "freee"))
        previous = self.memory.path("架空商事", "jdl", "freee").with_name("架空商事__jdl_to_freee.前回.csv")
        self.assertEqual("first", previous.read_text(encoding="utf-8-sig"))
        self.assertIsNone(self.memory.load("架空商事", "jdl", "mf"))  # 変換先ごとに別
        self.assertEqual(("架空商事",), self.memory.clients())
        self.assertFalse(list(self.root.glob("*.tmp")))

    def test_unsafe_names_stay_inside_the_folder(self) -> None:
        path = self.memory.save("../株式会社:A/B", "yayoi", "mf", SHEET)
        self.assertEqual(self.root, path.parent)
        self.assertEqual(("株式会社_A_B",), tuple(n.lstrip("._") for n in self.memory.clients()))
        with self.assertRaises(ValueError):
            self.memory.path("  ", "jdl", "freee")

    def test_undecided_accounts_are_the_new_ones(self) -> None:
        result = cm.undecided_accounts(SHEET)
        self.assertEqual(2, result.carried_over)
        self.assertEqual(("7312 会議費", "1131 普通預金／A銀行"), result.names)
        self.assertIn("今月新しく出た科目 2 件: 7312 会議費、1131 普通預金／A銀行", result.render())
        none_new = cm.undecided_accounts(SHEET.replace("7312 会議費,,,,,,,,,,", "7312 会議費,,,,,,,,,会議費").replace(
            "1131 普通預金,A銀行,,,,,,,,,", "1131 普通預金,A銀行,,,,,,,,普通預金"))
        self.assertIn("今月新しく出た科目はありません", none_new.render())


if __name__ == "__main__":
    unittest.main()
