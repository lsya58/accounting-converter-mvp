"""JDL に登録が要る補助科目を、CSV で入れられるもの（売掛先・買掛先）と手入力の一覧に分けて書き出す。

  python -m accounting_converter.tools.jdl_partner_master 補助一覧.csv \
      --company-code 0002 --company-name "エビデンス用テスト01" --fiscal-year-end 2027-03-31 \
      --first-receivable-code 3 --first-payable-code 2 --out-dir 出力先

補助一覧.csv: 1行目が見出し「科目,補助科目」、2行目から JDL にまだ無い補助（UTF-8 か Shift_JIS）。
--departments 部門一覧.txt（1行に1つ）を渡すと、部門も手入力の一覧に載せる。
開始コードは、JDL の売掛先・買掛先の一覧で空いている番号を確認して指定する
（JDL の取込は追加のみで、同じコードがあると取り込まれずに既存のまま残るため）。
指定しない種類は手入力の一覧に回す。

出力: JDL取込用-<会社>-売掛先登録.csv / 買掛先登録.csv（JDL の CSV入力で取り込む。取込後は元に戻せない）と、
手入力が要る補助・部門の一覧.csv。既存のファイルは上書きしない。
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
from datetime import date
from pathlib import Path

from accounting_converter.adapters.output.jdl import partner_master as pm


def _text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"文字コードを読めません: {path}")


def read_sub_accounts(path: Path) -> list[tuple[str, str]]:
    rows = list(csv.reader(io.StringIO(_text(path))))
    if not rows or [cell.strip() for cell in rows[0][:2]] != ["科目", "補助科目"]:
        raise ValueError("補助一覧の1行目は「科目,補助科目」にしてください")
    result = []
    for number, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) < 2 or not row[0].strip() or not row[1].strip():
            raise ValueError(f"補助一覧の{number}行目: 科目と補助科目の両方を書いてください")
        result.append((row[0].strip(), row[1].strip()))
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JDL の売掛先・買掛先CSVと、手入力の登録一覧を作る")
    parser.add_argument("sub_accounts", type=Path)
    parser.add_argument("--company-code", required=True)
    parser.add_argument("--company-name", required=True)
    parser.add_argument("--fiscal-year-end", required=True, type=date.fromisoformat)
    parser.add_argument("--first-receivable-code", type=int)
    parser.add_argument("--first-payable-code", type=int)
    parser.add_argument("--departments", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        company = pm.JdlCompany(args.company_code, args.company_name, args.fiscal_year_end)
        departments = []
        if args.departments:
            departments = [line.strip() for line in _text(args.departments).splitlines() if line.strip()]
        plan = pm.plan_registration(
            read_sub_accounts(args.sub_accounts),
            first_receivable_code=args.first_receivable_code,
            first_payable_code=args.first_payable_code,
            departments=departments,
        )
        outputs: list[tuple[Path, bytes]] = []
        for kind, partners in ((pm.PartnerKind.RECEIVABLE, plan.receivables), (pm.PartnerKind.PAYABLE, plan.payables)):
            if partners:
                outputs.append((args.out_dir / pm.default_file_name(kind, company), pm.render(kind, company, partners)))
        if plan.manual:
            outputs.append((args.out_dir / "手入力が要る補助・部門の一覧.csv",
                            ("﻿" + pm.render_manual_list(plan)).encode("utf-8")))
        existing = [str(path) for path, _ in outputs if path.exists()]
        if existing:
            raise ValueError("同じ名前のファイルがあるため上書きしません: " + "、".join(existing))
        args.out_dir.mkdir(parents=True, exist_ok=True)
        for path, data in outputs:
            path.write_bytes(data)
    except (ValueError, pm.PartnerMasterError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 2
    print(f"売掛先 {len(plan.receivables)} 件・買掛先 {len(plan.payables)} 件を CSV にしました。手入力が要るもの {len(plan.manual)} 件。")
    for path, _ in outputs:
        print(f"  {path}")
    if plan.receivables or plan.payables:
        print("JDL の「CSV入力」で取り込んでください。取込は追加のみで、取込後は元に戻せません。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
