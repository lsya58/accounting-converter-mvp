"""顧問先ごとの「今月の記録」（このPCの中だけ・2026-12-11）.

ホームの顧問先一覧に「前回の作業: …」を出すための、小さな記録。保存の瞬間（取込ファイルを作った・
外して作った・質問を残して閉じた）にだけ書き、読むときは記録をそのまま返す。ファイルを読み直して
判定し直すことはしない（だから画面では「前回の作業」と言う）。

- 持つのは company_id・年月・状態・件数（作った／外した／残りの質問）と記録した日時だけ。
  金額・科目・摘要・顧問先名は持たない。
- 置き場所は会社設定の隣の「今月の記録」フォルダ（顧問先ごとに1ファイル）。どこにも送らない。
- 書けなくても変換には影響しない（呼び出し側は例外を握りつぶしてよい）。壊れた記録は「記録なし」として読む。
- 表示にだけ使う。作れるかどうか・保存してよいか・何を外すかの判断には使わない（全体レビュー 2026-12-11）。
  判定・保存・出力のコード（application / adapters / domain）からは読まない。tests/test_month_status.py で固定。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

FOLDER_NAME = "今月の記録"

NOT_STARTED = "NOT_STARTED"
QUESTIONS_LEFT = "QUESTIONS_LEFT"
DONE = "DONE"
DONE_WITH_EXCLUDED = "DONE_WITH_EXCLUDED"
STATES = (NOT_STARTED, QUESTIONS_LEFT, DONE, DONE_WITH_EXCLUDED)

_YEAR_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


@dataclass(frozen=True)
class MonthStatus:
    company_id: str
    year_month: str
    state: str = NOT_STARTED
    made: int = 0
    excluded: int = 0
    questions_left: int = 0
    recorded_at: str = ""          # ISO 8601（UTC）。NOT_STARTED（記録なし）は空


def default_root() -> Path:
    for key in ("LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(key)
        if value:
            return Path(value) / "AccountingConverter" / FOLDER_NAME
    return Path.home() / ".local" / "share" / "accounting-converter" / FOLDER_NAME


def _path(root: Path, company_id: str) -> Path:
    if not _SAFE_ID.match(company_id or ""):
        raise ValueError("company_id に使えない文字があります。")
    return root / f"{company_id}.json"


def _check(year_month: str) -> None:
    if not _YEAR_MONTH.match(year_month or ""):
        raise ValueError("年月は YYYY-MM で渡してください。")


def _count(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} は0以上の整数です。")
    return value


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record_month_status(
    company_id: str,
    year_month: str,
    state: str,
    made: int = 0,
    excluded: int = 0,
    questions_left: int = 0,
    *,
    root: Path | None = None,
    now: datetime | None = None,
) -> MonthStatus:
    """その月の記録を上書きする（前回の作業の状態。同じ月に何度書いても最後のものが残る）."""
    if state not in STATES or state == NOT_STARTED:
        raise ValueError("状態は QUESTIONS_LEFT / DONE / DONE_WITH_EXCLUDED のどれかです。")
    _check(year_month)
    made, excluded, questions_left = (
        _count(made, "made"), _count(excluded, "excluded"), _count(questions_left, "questions_left"))
    if state == DONE and (excluded or questions_left):
        raise ValueError("DONE は外した仕訳・残りの質問が0のときだけです。")
    if state == DONE_WITH_EXCLUDED and not excluded:
        raise ValueError("DONE_WITH_EXCLUDED は外した仕訳があるときだけです。")
    if state == QUESTIONS_LEFT and not questions_left:
        raise ValueError("QUESTIONS_LEFT は残りの質問があるときだけです。")
    root = root if root is not None else default_root()
    path = _path(root, company_id)
    status = MonthStatus(
        company_id, year_month, state, made, excluded, questions_left,
        (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"))
    data = _load(path)
    data[year_month] = {
        "state": state, "made": made, "excluded": excluded,
        "questions_left": questions_left, "recorded_at": status.recorded_at,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8")
    os.replace(temporary, path)
    return status


def read_month_status(company_id: str, year_month: str, *, root: Path | None = None) -> MonthStatus:
    """記録をそのまま返す。記録が無い・読めないときは NOT_STARTED."""
    _check(year_month)
    root = root if root is not None else default_root()
    try:
        path = _path(root, company_id)
    except ValueError:
        return MonthStatus(company_id, year_month)
    item = _load(path).get(year_month)
    if not isinstance(item, dict) or item.get("state") not in STATES:
        return MonthStatus(company_id, year_month)
    try:
        return MonthStatus(
            company_id, year_month, item["state"],
            _count(item.get("made", 0), "made"), _count(item.get("excluded", 0), "excluded"),
            _count(item.get("questions_left", 0), "questions_left"), str(item.get("recorded_at", "")))
    except ValueError:
        return MonthStatus(company_id, year_month)
