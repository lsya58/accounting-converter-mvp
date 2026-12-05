"""FY2027-05 real JDL round-trip pack (MF 482 dataset, the remaining critical path).

The Human's part is reduced to: take a backup, open the next-period JDL environment, Import one file, re-export the
fiscal year, and fill a few yes/no checkpoints. Everything else is a command (runnable by the Human or by an agent
on the same machine):

  prepare       check the formal FY2027-05 CSV (SHA-256, 104 journals / 160 rows, dates, debit = credit) and create
                the private work folder: the file to Import (byte copy), record.json (checkpoints) and a checklist.
  master-check  optional: compare the FY2026 and next-period JDL 科目一覧 PDFs with tools/jdl_master_pdf_diff and
                write the summary into the work folder (difference 0 lets the master checkpoint be filled).
  verify        the single acceptance command: strict comparison of the candidate with the JDL re-export
                (tools/mf_full_e2e_compare.compare), the PASS conditions of current_evidence_status.md, the
                checkpoints of record.json, and the Evidence text. With --apply-docs and a PASS it writes the
                Evidence into the three tracked documents (README, real Evidence log, current status).

Nothing here changes the converter, the company setting, the registry or any accounting judgement. A FAIL is
reported as it is; nothing is accepted, rewritten or retried. Customer values stay under data/private.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import shutil
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime
from pathlib import Path

from accounting_converter.tools import mf_full_e2e_compare as e2e

EVIDENCE_ID = "EVID-MF-JDL-35-5-REAL-482-FY2027-05-FULL-ROUNDTRIP-001"
FY2026_EVIDENCE_ID = "EVID-MF-JDL-35-5-REAL-482-FY2026-05-FULL-ROUNDTRIP-001"
SOURCE_SHA256 = "f056c8d7781ab6743ac8a82fd3785a5c603a4a9d8d40984c618deef3241687ea"
IMPORT_NAME = "01_JDL取込用_mf_formal_jdl_FY2027-05.csv"
RECORD_NAME = "record.json"
CHECKLIST_NAME = "チェックリスト.md"
MASTER_NAME = "master_check.json"
RESULT_NAME = "verify_result.json"
UPDATE_NAME = "evidence_update.md"
PROCEDURE_DOC = "docs/development/fy2027_jdl_roundtrip_pack.md"

DEBIT_AMOUNT, CREDIT_AMOUNT = 11, 21
DATE = 2


@dataclass(frozen=True)
class Expected:
    candidate_sha256: str = "090f3633f5fa153f1ef2daf6f0fc9890588285ca0ec7543d8789b0187ec794fb"
    journals: int = 104
    physical_rows: int = 160
    first_date: str = "20260601"
    last_date: str = "20261030"
    total: int = 4_053_397
    fiscal_year: tuple[str, str] = ("2026-06-01", "2027-05-31")


FY2027 = Expected()

# Checkpoints the Human answers (true / false) in record.json. All must be true before Evidence is written.
CHECKPOINTS = {
    "backup_taken": "作業前にJDLのバックアップを取った",
    "next_period_open": "JDLで翌期（令和9年5月期: 2026-06-01〜2027-05-31）の仕訳を入力できる状態になった",
    "no_journals_before_import": "取込前、翌期（2026-06-01〜2027-05-31）に仕訳が1件もなかった",
    "master_same_as_fy2026": "翌期の科目・補助がFY2026と同じ（master-check の差分0、または画面でHumanが確認）",
    "import_success": "取込が成功した（エラーなし）",
    "reexport_whole_fiscal_year": "再Exportの期間を 2026-06-01〜2027-05-31 にした",
}
RECORD_TEMPLATE = {
    "schema": "mf-fy2027-roundtrip-record-1",
    "jdl_company_code": "",         # 例: 0514（画面の表記のまま）
    "jdl_period_label": "",         # 例: 令和9年5月期（画面の表記のまま）
    "how_next_period_was_opened": "",  # 画面の操作名をそのまま（例: 翌期更新 など。推測で書かない）
    "operation_date": "",           # 実機で取込・再Exportした日 YYYY-MM-DD
    "import_screen_message": "",    # 取込完了画面の表示をそのまま（件数など）
    "reexport_file_name": "",       # JDLが付けたファイル名のまま
    "checkpoints": {key: None for key in CHECKPOINTS},
    "notes": "",
}


class PackError(Exception):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _require_private(path: Path) -> None:
    if "data/private" not in Path(path).resolve().as_posix():
        raise PackError("the work folder holds customer data; it must be under data/private")


def _amount(cell: str) -> int:
    cell = cell.strip()
    if not cell:
        return 0
    if not cell.lstrip("-").isdigit():
        raise PackError("non-integer amount")
    return int(cell)


def inspect(path: Path) -> dict:
    """Counts and totals of a JDL 30-column CSV (no customer values in the result)."""
    rows = e2e._rows(Path(path))
    groups = e2e._groups(rows)
    dates = sorted(row[DATE] for row in rows)
    return {
        "sha256": sha256(path),
        "journals": len(groups),
        "physical_rows": len(rows),
        "first_date": dates[0] if dates else "",
        "last_date": dates[-1] if dates else "",
        "debit_total": sum(_amount(row[DEBIT_AMOUNT]) for row in rows),
        "credit_total": sum(_amount(row[CREDIT_AMOUNT]) for row in rows),
    }


def static_problems(facts: dict, expected: Expected) -> list[str]:
    problems = []
    if facts["sha256"] != expected.candidate_sha256:
        problems.append("SHA-256 が生成・静的検証済みのFY2027-05 CSVと一致しない（別のファイルか、作り直されたファイル）")
    for key in ("journals", "physical_rows", "first_date", "last_date"):
        if facts[key] != getattr(expected, key):
            problems.append(f"{key}: {facts[key]}（期待 {getattr(expected, key)}）")
    if not facts["debit_total"] == facts["credit_total"] == expected.total:
        problems.append(f"借方 {facts['debit_total']} / 貸方 {facts['credit_total']}（期待 どちらも {expected.total}）")
    return problems


def checklist_text(work: Path, candidate: Path, expected: Expected) -> str:
    first, last = expected.fiscal_year
    lines = [
        "# FY2027-05 JDL翌期 往復チェックリスト（MF 104仕訳）", "",
        f"手順の詳細: リポジトリの `{PROCEDURE_DOC}`", "",
        f"- 取込ファイル: `{IMPORT_NAME}`（このフォルダ。SHA-256 `{expected.candidate_sha256[:8]}…`、"
        f"{expected.journals}仕訳・{expected.physical_rows}行）",
        f"- 元のファイル: `{candidate.name}`（同じバイト）", "",
        "## JDLでの作業（Humanだけができること）", "",
        "- [ ] 1. JDLのバックアップを取る",
        f"- [ ] 2. 翌期（{first}〜{last}）の仕訳を入力できる状態にする。操作名を record.json に画面の表記のまま書く",
        f"- [ ] 3. 翌期に仕訳が1件もないことを確認する（あれば止めてAIに相談。削除しない）",
        "- [ ] 4. 科目一覧を確認する（PDFを出せる場合は master-check、出せない場合は画面で科目・補助が前期と同じか確認）",
        f"- [ ] 5. `{IMPORT_NAME}` を取り込む。完了画面の表示を record.json に書く。エラーが出たら止めて画面の写真を残す",
        f"- [ ] 6. {first}〜{last} を再Exportし、このフォルダに保存する（JDLが付けたファイル名のまま）",
        "- [ ] 7. record.json の checkpoints を true / false で埋める", "",
        "## コマンド（Human・AIどちらでも）", "",
        "```",
        f"python -m accounting_converter.tools.mf_fy2027_roundtrip_pack verify --work {work.as_posix()} "
        "--reexport <再Exportしたファイル>",
        "```", "",
        "PASSなら `--apply-docs` を付けて同じコマンドをもう一度実行すると、Evidenceの3文書が更新される。",
        "FAILなら何も書き換えず、verify_result.json をAIに渡す。",
    ]
    return "\n".join(lines) + "\n"


def prepare(candidate: Path, work: Path, expected: Expected = FY2027) -> dict:
    _require_private(work)
    if not Path(candidate).is_file():
        raise PackError(
            f"取込用の正式CSVが見つかりません: {candidate}。既にあるファイルを --candidate で指定するか、"
            "tools/mf_formal_output_by_period で作り直してください（手順書の「1. 準備コマンド」）")
    facts = inspect(candidate)
    problems = static_problems(facts, expected)
    if problems:
        raise PackError("; ".join(problems))
    if work.exists() and any(work.iterdir()):
        raise PackError("the work folder already has files; nothing is overwritten")
    work.mkdir(parents=True, exist_ok=True)
    target = work / IMPORT_NAME
    shutil.copyfile(candidate, target)
    if sha256(target) != expected.candidate_sha256:
        raise PackError("copy differs from the candidate")
    (work / RECORD_NAME).write_text(json.dumps(RECORD_TEMPLATE, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (work / CHECKLIST_NAME).write_text(checklist_text(work, candidate, expected), encoding="utf-8")
    return {"work": str(work), "import_file": str(target), "candidate": facts}


def master_check(old_pdf: Path, new_pdf: Path, work: Path) -> dict:
    """Summary of the 科目一覧 diff. Differences are listed for the Human; nothing is decided here."""
    from accounting_converter.tools import jdl_master_pdf_diff as master

    _require_private(work)
    old, new = master.records(master.extract(old_pdf)), master.records(master.extract(new_pdf))
    return master_summary(master.diff(old, new), sha256(old_pdf), sha256(new_pdf), work)


def master_summary(result: dict, old_sha: str, new_sha: str, work: Path) -> dict:
    subs, uncoded = result["subaccounts"], result["uncoded"]
    counts = {
        "accounts_added": len(result["added"]), "accounts_removed": len(result["removed"]),
        "accounts_changed": len(result["changed"]),
        "subaccounts_added": len(subs["added"]), "subaccounts_removed": len(subs["removed"]),
        "subaccounts_renamed": len(subs["renamed"]),
        "uncoded_appeared": len(uncoded["appeared"]), "uncoded_disappeared": len(uncoded["disappeared"]),
    }
    summary = {"old_pdf_sha256": old_sha, "new_pdf_sha256": new_sha,
               "coded_accounts": result["coded_accounts"], "differences": counts,
               "difference_total": sum(counts.values())}
    (work / MASTER_NAME).write_text(json.dumps({"summary": summary, "diff": result}, ensure_ascii=False, indent=1)
                                    + "\n", encoding="utf-8")
    return summary


def _record_problems(record: dict, work: Path) -> list[str]:
    problems = []
    for key in ("jdl_company_code", "operation_date", "reexport_file_name"):
        if not str(record.get(key, "")).strip():
            problems.append(f"record.json の {key} が空")
    try:
        date.fromisoformat(str(record.get("operation_date", "")))
    except ValueError:
        problems.append("record.json の operation_date は YYYY-MM-DD")
    checkpoints = record.get("checkpoints", {})
    for key, label in CHECKPOINTS.items():
        if checkpoints.get(key) is not True:
            problems.append(f"チェック未完了: {label}")
    master_file = work / MASTER_NAME
    if master_file.is_file():
        total = json.loads(master_file.read_text(encoding="utf-8"))["summary"]["difference_total"]
        if total and not str(record.get("notes", "")).strip():
            problems.append(f"master-check の差分が {total} 件。影響をHumanが確認した内容を notes に書く")
    return problems


def acceptance_problems(comparison: dict, reexport: dict, expected: Expected) -> list[str]:
    """The PASS conditions written in current_evidence_status.md (Remaining critical path)."""
    counts = comparison["classification_counts"]
    problems = []
    if not comparison["strict_passed"]:
        problems.append("strict比較がPASSしない")
    if comparison["journals"] != [expected.journals] * 2:
        problems.append(f"仕訳数 {comparison['journals']}（期待 {expected.journals}/{expected.journals}）")
    if comparison["physical_rows"] != [expected.physical_rows] * 2:
        problems.append(f"行数 {comparison['physical_rows']}（期待 {expected.physical_rows}/{expected.physical_rows}）")
    for key in ("MISSING_ROW", "EXTRA_ROW", "UNEXPECTED_CHANGE"):
        if counts.get(key, 0):
            problems.append(f"{key} {counts[key]}")
    if comparison["unexplained_differences"]:
        problems.append(f"説明できない差分 {comparison['unexplained_differences']}")
    if comparison["evidenced_information_loss_rows"]:
        problems.append(f"情報の欠落 {len(comparison['evidenced_information_loss_rows'])}行")
    if not reexport["debit_total"] == reexport["credit_total"] == expected.total:
        problems.append(f"再Exportの借方 {reexport['debit_total']} / 貸方 {reexport['credit_total']}")
    return problems


def verify(work: Path, reexport: Path, expected: Expected = FY2027, *, now: datetime | None = None) -> dict:
    _require_private(work)
    candidate = work / IMPORT_NAME
    if not candidate.is_file():
        raise PackError("作業フォルダに取込用ファイルがありません。先に prepare を実行してください")
    if not Path(reexport).is_file():
        raise PackError(f"再Exportしたファイルが見つかりません: {reexport}")
    candidate_facts = inspect(candidate)
    problems = static_problems(candidate_facts, expected)
    reexport_facts = inspect(reexport)
    comparison = e2e.compare(candidate, reexport)
    problems += acceptance_problems(comparison, reexport_facts, expected)
    record = json.loads((work / RECORD_NAME).read_text(encoding="utf-8-sig"))
    record_problems = _record_problems(record, work)
    normalizations = comparison["classification_counts"].get("EXPECTED_JDL_CANONICAL_NORMALIZATION", 0)
    verdict = "FAIL" if problems else ("PASS_RECORD_INCOMPLETE" if record_problems else "PASS")
    result = {
        "verdict": verdict,
        "evidence_id": EVIDENCE_ID if verdict == "PASS" else None,
        "checked_at": (now or datetime.now()).isoformat(timespec="seconds"),
        "candidate": candidate_facts,
        "reexport": {**reexport_facts, "file_name": Path(reexport).name},
        "comparison": comparison,
        "canonical_normalizations": normalizations,
        "acceptance_problems": problems,
        "record_problems": record_problems,
    }
    (work / RESULT_NAME).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if verdict == "PASS":
        (work / UPDATE_NAME).write_text(evidence_text(result, record, expected)["summary"], encoding="utf-8")
    return result


def evidence_text(result: dict, record: dict, expected: Expected) -> dict[str, str]:
    """The text written into the tracked documents. Counts and hashes only: no customer values."""
    c, r = result["candidate"], result["reexport"]
    day, company = record["operation_date"], record["jdl_company_code"]
    first, last = expected.fiscal_year
    norm = result["canonical_normalizations"]
    readme = "\n".join([
        f"## FY2027-05 ({expected.journals} journals): `{EVIDENCE_ID}`", "",
        "Status: `VERIFIED_BY_REAL_IMPORT_AND_REEXPORT`.", "",
        f"- Target: JDL IBEX 出納帳 35.5, company {company}, next fiscal year {first}〜{last} "
        f"({record.get('jdl_period_label') or '期の表記は record.json に未記入'}), same tax context and master as "
        "FY2026-05 (Human checkpoint), clean target (no journal in the fiscal year before the import).",
        f"- Candidate: `mf_formal_jdl_FY2027-05.csv`, SHA-256 `{c['sha256']}`. {c['journals']} journals / "
        f"{c['physical_rows']} physical rows, {c['first_date']}〜{c['last_date']}.",
        f"- Human ({day}): real JDL Import PASS; re-export of the whole fiscal year `{r['file_name']}`, "
        f"SHA-256 `{r['sha256']}`.",
        f"- `tools/mf_fy2027_roundtrip_pack.py verify` (`tools/mf_full_e2e_compare.py`): strict positional PASS. "
        f"Journals {c['journals']}/{r['journals']}, rows {c['physical_rows']}/{r['physical_rows']}, missing 0, "
        f"extra 0, unexpected 0, silent loss 0. Debit = credit = {r['debit_total']:,} on both sides.",
        f"- {norm:,} cells differ only by existing canonical normalizations.",
        "- Raw files under `data/private/`, not tracked.", "",
        "## Full 482: `FULL 482 REAL E2E COMPLETE`", "",
        f"FY2026-05 (`{FY2026_EVIDENCE_ID}`, 378 journals / 479 rows) + FY2027-05 (`{EVIDENCE_ID}`, "
        f"{c['journals']} journals / {c['physical_rows']} rows) = 482 journals / 639 rows.",
    ]) + "\n"
    log_row = (
        f"| {day} | [482 full round-trip FY2027-05](../../tests/evidence/e2e/mf_482_full_roundtrip/README.md), "
        f"`{EVIDENCE_ID}` | source: 実MF `仕訳帳_20261009_1130.csv`（482件）のFY2027-05分 / formal: private "
        f"`mf_formal_jdl_FY2027-05.csv`（{c['journals']} journals・{c['physical_rows']} rows・借方=貸方="
        f"{c['debit_total']:,}、`{c['sha256'][:8]}…`） / target: JDL IBEX 出納帳35.5 会社{company} 翌期"
        f"（{first}〜{last}）、clean target / re-export: private `{r['file_name']}`（`{r['sha256'][:8]}…`） | "
        f"Human Import 成功・期全体再Export。strict PASS: {c['journals']}/{r['journals']}、"
        f"{c['physical_rows']}/{r['physical_rows']}、missing 0、extra 0、unexpected 0、silent loss 0、順序不一致 0。"
        f"既知正規化{norm:,}件のみ | 翌期104件のfull round-trip完了。FY2026-05と合わせ **FULL 482 REAL E2E "
        f"COMPLETE**（482 journals / 639 rows） | NO |"
    )
    status_rows = {
        "fy2027": (f"| FY2027-05 real JDL round-trip | **VERIFIED**（`{EVIDENCE_ID}`、{day}） | "
                   f"{c['journals']}/{r['journals']}、{c['physical_rows']}/{r['physical_rows']}、missing 0、extra 0、"
                   f"unexpected 0、silent loss 0、順序不一致 0、借方=貸方={r['debit_total']:,} |"),
        "full": ("| Full 482 real E2E | **FULL 482 REAL E2E COMPLETE**（FY2026-05 + FY2027-05） | "
                 "482 journals / 639 rows |"),
    }
    summary = "\n".join([
        f"# Evidence更新案（{EVIDENCE_ID}）", "",
        "verify が PASS。`--apply-docs` で下の3か所を書き換える。", "",
        "## tests/evidence/e2e/mf_482_full_roundtrip/README.md（FY2027-05 節を置き換え）", "", readme,
        "## docs/development/jdl_real_evidence_log.md（0878の行の直後に追加）", "", log_row, "",
        "## docs/development/current_evidence_status.md（Canonical current state の2行）", "",
        status_rows["fy2027"], status_rows["full"], "",
        "## 手で続けること", "",
        "- `application/mf_roundtrip_review.py` の `RECORDED_ROUNDTRIPS` に表示用の記録を足す（画面の参考表示）。",
        "- AGENTS.md・workflow の「唯一のcritical path」の文言を、完了後の次の目標に合わせて見直す。",
    ]) + "\n"
    return {"readme": readme, "log_row": log_row, "summary": summary, **status_rows}


FY2026_LOG_ANCHOR = "| 2026-10-31 | [482 full round-trip FY2026-05]"
STATUS_FY2027_PENDING = "| FY2027-05 real JDL round-trip | **PENDING**（JDL翌期環境で未実施） | 104 journals / 160 rows |"
STATUS_FULL_PENDING = ("| Full 482 real E2E | **未完了**。FY2027-05 が PASS した時点で `FULL 482 REAL E2E COMPLETE` | "
                       "482 journals / 639 rows |")
README_FY2027_HEADING = "## FY2027-05 (104 journals)"


def _bump_last_updated(text: str, entry: str) -> str:
    """最終更新: <entry> / 前回: <old 最終更新>、その前: <old 前回> (history kept, nothing deleted)."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("最終更新: "):
            old = line[len("最終更新: "):]
            if i + 1 < len(lines) and lines[i + 1].startswith("前回: "):
                lines[i + 1] = f"前回: {old}、その前: {lines[i + 1][len('前回: '):]}"
            else:
                lines.insert(i + 1, f"前回: {old}")
            lines[i] = f"最終更新: {entry}"
            return "\n".join(lines)
    return text


def apply_docs(repo: Path, result: dict, record: dict, expected: Expected = FY2027) -> list[str]:
    """Write the Evidence into the three tracked documents. Only after a PASS with a complete record."""
    if result["verdict"] != "PASS":
        raise PackError("Evidence is written only after a PASS with every checkpoint answered")
    text = evidence_text(result, record, expected)
    readme = repo / "tests/evidence/e2e/mf_482_full_roundtrip/README.md"
    log = repo / "docs/development/jdl_real_evidence_log.md"
    status = repo / "docs/development/current_evidence_status.md"
    contents = {path: path.read_text(encoding="utf-8") for path in (readme, log, status)}
    if EVIDENCE_ID in contents[log] or EVIDENCE_ID in contents[status]:
        raise PackError("the Evidence is already recorded; nothing is written twice")
    head, sep, _ = contents[readme].partition(README_FY2027_HEADING)
    if not sep:
        raise PackError("README has no FY2027-05 pending section")
    new_readme = head + text["readme"]
    lines = contents[log].split("\n")
    anchor = [i for i, line in enumerate(lines) if line.startswith(FY2026_LOG_ANCHOR)]
    if len(anchor) != 1:
        raise PackError("the FY2026-05 row of the Evidence log is not found exactly once")
    lines.insert(anchor[0] + 1, text["log_row"])
    new_log = "\n".join(lines)
    new_status = contents[status]
    for old, new in ((STATUS_FY2027_PENDING, text["fy2027"]), (STATUS_FULL_PENDING, text["full"])):
        if new_status.count(old) != 1:
            raise PackError("current_evidence_status.md: the pending row is not found exactly once")
        new_status = new_status.replace(old, new)
    new_status = _bump_last_updated(new_status, f"{record['operation_date']}（MF FY2027-05 実機往復 PASS、"
                                    f"`{EVIDENCE_ID}`。FULL 482 REAL E2E COMPLETE）")
    readme.write_text(new_readme, encoding="utf-8")
    log.write_text(new_log, encoding="utf-8")
    status.write_text(new_status, encoding="utf-8")
    return [path.relative_to(repo).as_posix() for path in (readme, log, status)]


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--candidate", type=Path,
                   default=Path("data/private/mf_482_formal_output/mf_formal_jdl_FY2027-05.csv"))
    p.add_argument("--work", type=Path, required=True)
    m = sub.add_parser("master-check")
    m.add_argument("--old-pdf", type=Path, required=True, help="FY2026（今期）の科目一覧PDF")
    m.add_argument("--new-pdf", type=Path, required=True, help="翌期の科目一覧PDF")
    m.add_argument("--work", type=Path, required=True)
    v = sub.add_parser("verify")
    v.add_argument("--work", type=Path, required=True)
    v.add_argument("--reexport", type=Path, required=True)
    v.add_argument("--apply-docs", action="store_true", help="PASSのときだけ、Evidenceを3文書に書き込む")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            out = prepare(args.candidate, args.work)
        elif args.command == "master-check":
            out = master_check(args.old_pdf, args.new_pdf, args.work)
        else:
            result = verify(args.work, args.reexport)
            out = {k: result[k] for k in ("verdict", "evidence_id", "acceptance_problems", "record_problems")}
            out["counts"] = {"journals": result["comparison"]["journals"],
                             "physical_rows": result["comparison"]["physical_rows"],
                             "unexplained_differences": result["comparison"]["unexplained_differences"],
                             "canonical_normalizations": result["canonical_normalizations"]}
            if args.apply_docs and result["verdict"] == "PASS":
                record = json.loads((args.work / RECORD_NAME).read_text(encoding="utf-8-sig"))
                out["updated"] = apply_docs(_repo_root(), result, record)
            elif args.apply_docs:
                out["updated"] = []
                out["apply_docs"] = "PASSではないため書き込みなし"
    except PackError as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False, indent=1))
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if args.command == "verify":
        return {"PASS": 0, "PASS_RECORD_INCOMPLETE": 3}.get(result["verdict"], 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
