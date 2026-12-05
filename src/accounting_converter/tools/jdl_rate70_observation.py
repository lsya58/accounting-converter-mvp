"""How does JDL IBEX 出納帳 35.5 write the 70% transitional purchase credit (2026-10-01〜)? Observation only.

Known: the 80% measure is written 課区「仕　入」/ 税区「10%免80」 (company A campaign, session 2). Nothing is known
about 70%: Yayoi's CSV text is unconfirmed and the JDL 税区 has never been seen. It is NOT assumed to be 「10%免70」.

The Human hand-enters, in a verification copy, two purchases that differ only in the measure (摘要 T70-OBS: the
70% one dated on/after 2026-10-01; T80-CTL: the 80% control dated before it), self-exports that range and runs:

  judge --export <JDL self-export>

The result lists, per marked row and side with tax, the 課区 / 税区 / 税入力方法 / 金額 / 消費税 exactly as JDL wrote
them, and a verdict:
  RATE70_LITERAL_OBSERVED    the T70 row has a 税区 that differs from the T80 control (a candidate literal; an
                             Import round trip is still needed before anything is implemented)
  SAME_AS_80                 JDL wrote the same 税区 as the 80% control (70% not distinguishable in CSV)
  MARKED_ROWS_MISSING        a marked row is absent from the export
Nothing here changes the converter; 70% rows stay HUMAN:TRANSITIONAL_CREDIT_PERIOD.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from accounting_converter.tools import mf_full_e2e_compare as e2e

T70, T80 = "T70-OBS", "T80-CTL"
SIDES = {"DEBIT": (3, 8, 9, 10, 11, 12), "CREDIT": (13, 18, 19, 20, 21, 22)}
DESCRIPTION, DATE = 23, 2


def observed(rows: list[list[str]], marker: str) -> list[dict]:
    out = []
    for row in rows:
        if marker not in row[DESCRIPTION]:
            continue
        for side, (account, kubun, zeiku, method, amount, tax) in SIDES.items():
            if row[kubun] or row[zeiku]:
                out.append({"date": row[DATE], "side": side, "account": row[account], "課区": row[kubun],
                            "税区": row[zeiku], "税入力方法": row[method], "金額": row[amount], "消費税": row[tax]})
    return out


def judge(export: Path) -> dict:
    rows = e2e._rows(export)
    t70, t80 = observed(rows, T70), observed(rows, T80)
    if not t70 or not t80:
        verdict = "MARKED_ROWS_MISSING"
    elif {r["税区"] for r in t70} == {r["税区"] for r in t80}:
        verdict = "SAME_AS_80"
    else:
        verdict = "RATE70_LITERAL_OBSERVED"
    return {"verdict": verdict, "t70": t70, "t80_control": t80,
            "note": "観測のみ。Evidenceではない。取込往復の確認と税理士の確認が別に必要"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    j = sub.add_parser("judge")
    j.add_argument("--export", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(judge(args.export), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
