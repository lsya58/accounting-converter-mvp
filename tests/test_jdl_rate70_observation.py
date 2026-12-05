"""70% transitional credit: observation of JDL's own export only (synthetic rows)."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from accounting_converter.tools import jdl_rate70_observation as obs


def _row(day: str, zeiku: str, description: str) -> list[str]:
    row = [""] * 30
    row[0], row[1], row[2] = "1111", "0", day
    row[3], row[8], row[9], row[10], row[11], row[12] = "8471", "仕　入", zeiku, "内税", "11000", "700"
    row[13], row[21], row[22] = "1111", "11000", "0"
    row[23] = description
    return row


def _write(directory: Path, rows: list[list[str]]) -> Path:
    import csv
    import io
    buffer = io.StringIO(newline="")
    csv.writer(buffer, lineterminator="\r\n").writerows([["//識別フラグ"] + [""] * 29, *rows])
    path = directory / "export.csv"
    path.write_bytes(buffer.getvalue().encode("cp932"))
    return path


class Rate70ObservationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)

    def test_verdicts(self):
        control = _row("20260930", "10%免80", "T80-CTL")
        seen = obs.judge(_write(self.dir, [control, _row("20261001", "10%免70", "T70-OBS")]))
        self.assertEqual(seen["verdict"], "RATE70_LITERAL_OBSERVED")
        self.assertEqual([(r["side"], r["税区"]) for r in seen["t70"]], [("DEBIT", "10%免70")])
        same = obs.judge(_write(self.dir, [control, _row("20261001", "10%免80", "T70-OBS")]))
        self.assertEqual(same["verdict"], "SAME_AS_80")
        missing = obs.judge(_write(self.dir, [control]))
        self.assertEqual(missing["verdict"], "MARKED_ROWS_MISSING")


if __name__ == "__main__":
    unittest.main()
