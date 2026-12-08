"""科目の自動入力: 製品版の止め方（G5、Reo 2026-12-07 決定「推奨の守り一式」）。

設計: docs/development/jdl_account_autoinput_g5_options.md

- 会社コード＋会社名を、JDL の見出し（と追加前 PDF の印字）と照合する。会社名は照合だけに使い、記録に残さない。
- 始める前に、人が会社コード4桁を打ち込む。毎回、その日に退避したことを申告してもらう。
- その会社で照合（verify）が PASS した記録がなければ、1回目は1件だけ。顧問先は1回10件まで（エビデンス用は30件）。
- 記録（会社ごとの PASS）には、会社コードと日時だけを残す。

いまは 0002〜0008 の制限（evidence_only）を外していない。顧問先の会社では check_company が止める。
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from accounting_converter.application.jdl_account_autoinput import EVIDENCE_COMPANY_CODES, MAX_ITEMS_PER_RUN

CLIENT_MAX_ITEMS_PER_RUN = 10
FIRST_RUN_MAX_ITEMS = 1
HISTORY_FILE_NAME = "jdl_autoinput_company_history.json"

# 見出しの例: 「JDL IBEX出納帳 ［0002］エビデンス用テスト01 （令和 9年 3月31日決算）」（2026-12-06 実機）
_TITLE_NAME = re.compile(r"[［\[]\s*[0-9０-９]{4}\s*[］\]](?P<name>.+?)(?:\s*[（(][^（()）]*決算[)）])?\s*$")


def normalize_company_name(name: str) -> str:
    """表記の揺れ（全角・半角、空白）だけをそろえる。株式会社の位置などは揃えない（違えば止める側）。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name or ""))


def company_name_from_title(title: str) -> str | None:
    """見出しから会社名を取り出す。形が違えば None（止める側）。"""
    match = _TITLE_NAME.search(title or "")
    if not match:
        return None
    name = match.group("name").strip()
    return name or None


def company_name_problem(title: str, expected_name: str) -> str | None:
    """見出しの会社名が、予定の会社名と一致するか。だめなら理由（会社名そのものは出さない）。"""
    if not expected_name.strip():
        return "会社名が指定されていません。予定の会社名を指定してください。何もしないで止めます。"
    actual = company_name_from_title(title)
    if actual is None:
        return "JDL のウィンドウの見出しから会社名が読めません。何もしないで止めます。"
    if normalize_company_name(actual) != normalize_company_name(expected_name):
        return "開いている会社の名前が、指定した会社名と違います。何もしないで止めます。"
    return None


def company_name_from_pdf_first_page(text: str) -> str | None:
    """科目一覧 PDF の1ページ目から会社名を取り出す。形が違えば None（止める側）。

    2026-12-08 実機（0002）: 1行目「科 目 一 覧」（右に頁）、2行目に会社名だけ、3行目に決算日。会社コードは印字されない。"""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for index, line in enumerate(lines[:-1]):
        if re.sub(r"\s+", "", line).startswith("科目一覧"):
            name = lines[index + 1]
            if "決算" in name:
                return None  # 会社名の行がない
            return name or None
    return None


def pdf_company_name_problem(pdf_company_name: str | None, expected_name: str) -> str | None:
    """追加前 PDF に印字された会社名が、予定の会社名と一致するか（別の会社の PDF の取り違えを止める）。"""
    if pdf_company_name is None:
        return "追加前の PDF から会社名が読めません（1ページ目の「科目一覧」の次の行）。何もしないで止めます。"
    if normalize_company_name(pdf_company_name) != normalize_company_name(expected_name):
        return "追加前の PDF の会社名が、指定した会社名と違います（別の会社の PDF ではありませんか）。何もしないで止めます。"
    return None


def default_history_path() -> Path:
    for key in ("LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(key)
        if value:
            return Path(value) / "AccountingConverter" / HISTORY_FILE_NAME
    return Path.home() / ".local" / "share" / "accounting-converter" / HISTORY_FILE_NAME


@dataclass
class CompanyHistory:
    """会社ごとに、照合が PASS した日時だけを残す（会社名・科目名は残さない）。"""

    path: Path

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def has_passed(self, company_code: str) -> bool:
        return bool(self._load().get(company_code, {}).get("passed"))

    def record_pass(self, company_code: str, when: datetime | None = None) -> None:
        if not re.fullmatch(r"\d{4}", company_code):
            raise ValueError("会社コードは4桁の数字です")
        data = self._load()
        entry = data.setdefault(company_code, {})
        entry["passed"] = (when or datetime.now()).isoformat(timespec="seconds")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def max_items_for(company_code: str, history: CompanyHistory) -> int:
    """1回で入れてよい件数。その会社で照合の PASS がまだなければ1件だけ。"""
    if not history.has_passed(company_code):
        return FIRST_RUN_MAX_ITEMS
    if company_code in EVIDENCE_COMPANY_CODES:
        return MAX_ITEMS_PER_RUN
    return CLIENT_MAX_ITEMS_PER_RUN


def item_limit_problem(company_code: str, items: int, history: CompanyHistory) -> str | None:
    limit = max_items_for(company_code, history)
    if items <= limit:
        return None
    if limit == FIRST_RUN_MAX_ITEMS:
        return (
            f"会社コード {company_code} では、まだ照合（verify）が PASS した記録がありません。1回目は1件だけにしてください"
            f"（予定表は {items} 件）。1件入れて照合が PASS したら、次からまとめて入れられます。"
        )
    return f"会社コード {company_code} では、1回で入れられるのは {limit} 件までです（予定表は {items} 件）。予定表を分けてください。"


def typed_code_problem(typed: str, company_code: str) -> str | None:
    """人が打ち込んだ会社コードが、指定と一致するか（全角の数字も受け付ける）。"""
    if unicodedata.normalize("NFKC", typed or "").strip() != company_code:
        return "打ち込んだ会社コードが、指定と違います。何もしないで止めます。"
    return None
