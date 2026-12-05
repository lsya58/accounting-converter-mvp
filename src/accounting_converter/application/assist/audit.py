"""Who confirmed which suggestion: an append-only, hash-chained JSONL log.

One line per Human confirmation of a mapping target that was shown with suggestions. It records which provider
proposed what, whether any data left the device, what the person chose, and whether the choice came from the
deterministic candidates, from the AI candidates, or was typed/selected by hand. It never changes a mapping:
saving the mapping stays the job of the existing confirmation path.

Like ``approval_ledger``, each line carries the SHA-256 of the previous line, so an edited or reordered line is
detected by ``verify``. It is a tamper-evident work log, not an electronic signature (deleting the last lines
cannot be detected from the file alone).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

AUDIT_SCHEMA = "assist-confirmation-log-v1"
GENESIS = "0" * 64
CHOSEN_FROM = ("LOCAL", "AI", "MANUAL")
CHOSEN_FROM_LABEL = {"LOCAL": "AIなしの候補から選択", "AI": "AIの候補から選択", "MANUAL": "候補以外を人が指定"}


class AuditError(ValueError):
    pass


@dataclass(frozen=True)
class ConfirmationRecord:
    company_id: str
    kind: str
    source_name: str
    parent_name: str
    shown: tuple[tuple[str, str], ...]  # (target code, candidate kind) in the order shown
    provider_id: str
    data_left_device: bool
    chosen_code: str
    confirmed_by: str

    @property
    def chosen_from(self) -> str:
        kind = next((k for code, k in self.shown if code == self.chosen_code), None)
        if kind is None:
            return "MANUAL"
        return "AI" if kind == "AI" else "LOCAL"


def _sha(payload: dict) -> str:
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class SuggestionAuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def entries(self) -> list[dict]:
        if not self.path.exists():
            return []
        return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def verify(self) -> list[str]:
        """Problems found in the chain (empty list = consistent)."""
        problems: list[str] = []
        previous = GENESIS
        for index, entry in enumerate(self.entries(), start=1):
            body = {k: v for k, v in entry.items() if k != "entry_sha256"}
            if entry.get("schema") != AUDIT_SCHEMA:
                problems.append(f"{index}行目: 形式が不明です")
            if entry.get("sequence") != index:
                problems.append(f"{index}行目: 通し番号が合いません")
            if entry.get("previous_sha256") != previous:
                problems.append(f"{index}行目: 前の行とのつながりが切れています（並べ替え・削除・挿入の可能性）")
            if _sha(body) != entry.get("entry_sha256"):
                problems.append(f"{index}行目: 内容が書き換えられています")
            previous = entry.get("entry_sha256", "")
        return problems

    def record(self, record: ConfirmationRecord, *, now: datetime | None = None) -> dict:
        if not record.confirmed_by.strip():
            raise AuditError("確定した人の名前が必要です")
        if not record.company_id or not record.chosen_code:
            raise AuditError("会社と、確定した対応先が必要です")
        problems = self.verify()
        if problems:
            raise AuditError("確認記録が壊れているため追記しません: " + " / ".join(problems))
        existing = self.entries()
        body = {
            "schema": AUDIT_SCHEMA,
            "sequence": len(existing) + 1,
            "previous_sha256": existing[-1]["entry_sha256"] if existing else GENESIS,
            "recorded_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
            "company_id": record.company_id,
            "kind": record.kind,
            "source_name": record.source_name,
            "parent_name": record.parent_name,
            "shown": [list(item) for item in record.shown],
            "provider_id": record.provider_id,
            "data_left_device": record.data_left_device,
            "chosen_code": record.chosen_code,
            "chosen_from": record.chosen_from,
            "confirmed_by": record.confirmed_by.strip(),
        }
        entry = dict(body, entry_sha256=_sha(body))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")
        return entry


def default_audit_log_path() -> Path:
    from accounting_converter.infrastructure.conversion_profile_store import default_profile_store_dir

    return default_profile_store_dir().parent / "assist_confirmations.jsonl"
