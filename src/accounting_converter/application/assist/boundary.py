"""Data-minimization boundary: the ONLY shape of data that may leave the machine for a suggestion.

A suggestion request carries names, never journals. What may cross the boundary:
  - the kind of mapping (勘定科目 / 補助科目 / 部門 / 税区分)
  - the source name (and the parent account name for a 補助科目)
  - the names (and codes) of the target software's master entries to choose from
  - coarse usage hints: which side the source account is used on (売上側 / 仕入・費用側)

What never crosses it: amounts, dates, 摘要, 取引先, company name, file names, journal counts, tax amounts,
or anything else from a journal line. ``outbound_payload`` builds the payload from an allow-list (it cannot copy
an unknown field by accident) and ``check_outbound`` rejects values that look like amounts, dates, phone numbers,
e-mail addresses, URLs or long free text. Both are pure functions with no I/O.

This boundary is enforced for every provider that declares ``sends_data_off_device``. Every provider, the local
one included, receives a ``SuggestionRequest`` (names only, no journals), so no provider can be written to depend
on data that a cloud provider would never get.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class SuggestionKind(str, Enum):
    ACCOUNT = "ACCOUNT"
    SUBACCOUNT = "SUBACCOUNT"
    DEPARTMENT = "DEPARTMENT"
    TAX_CATEGORY = "TAX_CATEGORY"


KIND_LABEL = {
    SuggestionKind.ACCOUNT: "勘定科目",
    SuggestionKind.SUBACCOUNT: "補助科目",
    SuggestionKind.DEPARTMENT: "部門",
    SuggestionKind.TAX_CATEGORY: "税区分",
}

# Usage hints are reduced to one of these words; JDL semantic codes etc. are mapped before they leave.
USAGE_SALES, USAGE_PURCHASE = "SALES_SIDE", "PURCHASE_OR_EXPENSE_SIDE"
ALLOWED_USAGE_HINTS = frozenset({USAGE_SALES, USAGE_PURCHASE})

MAX_NAME_LENGTH = 60
MAX_TARGETS = 2000

ALLOWED_PAYLOAD_KEYS = frozenset({"schema", "kind", "source_name", "parent_name", "usage_hints", "targets"})
ALLOWED_TARGET_KEYS = frozenset({"code", "name", "abbreviation"})
PAYLOAD_SCHEMA = "assist-suggestion-request-v1"


class BoundaryViolation(ValueError):
    """Raised when a request would carry data that must stay on the machine."""


@dataclass(frozen=True)
class TargetOption:
    code: str
    name: str
    abbreviation: str = ""
    normal_balance: str = ""  # used locally only; never sent


@dataclass(frozen=True)
class SuggestionRequest:
    kind: SuggestionKind
    source_name: str
    targets: tuple[TargetOption, ...]
    parent_name: str = ""
    usage_hints: frozenset[str] = field(default_factory=frozenset)


# A value that is mostly digits / money / date punctuation is not a name.
_AMOUNT = re.compile(r"^[\s¥￥$\\,，.．\-−+0-9０-９円]+$")
_DATE = re.compile(r"\d{2,4}\s*[/／.\-年]\s*\d{1,2}\s*[/／.\-月]\s*\d{1,2}")
_PHONE = re.compile(r"\d{2,4}[-－‐]\d{2,4}[-－‐]\d{3,4}")
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_URL = re.compile(r"https?://|www\.", re.IGNORECASE)
_LONG_DIGITS = re.compile(r"[0-9０-９]{5,}")


def name_problem(value: str) -> str | None:
    """Why ``value`` cannot be sent as a master name, or None when it is acceptable."""
    if not isinstance(value, str):
        return "文字列ではありません"
    if len(value) > MAX_NAME_LENGTH:
        return f"{MAX_NAME_LENGTH}文字を超えています（名前ではなく文章の可能性）"
    if value.strip() and _AMOUNT.match(value):
        return "金額または番号のように見えます"
    for pattern, reason in (
        (_DATE, "日付が含まれています"),
        (_PHONE, "電話番号のような値が含まれています"),
        (_EMAIL, "メールアドレスが含まれています"),
        (_URL, "URLが含まれています"),
        (_LONG_DIGITS, "5桁以上の数字が含まれています"),
    ):
        if pattern.search(value):
            return reason
    if any(ch in value for ch in "\r\n\t"):
        return "改行やタブが含まれています"
    return None


def _check_name(label: str, value: str) -> None:
    problem = name_problem(value)
    if problem:
        raise BoundaryViolation(f"{label}は送信できません: {problem}")


def outbound_payload(request: SuggestionRequest) -> dict:
    """The exact payload an off-device provider receives. Built from an allow-list only."""
    if not isinstance(request.kind, SuggestionKind):
        raise BoundaryViolation("提案の種類が不明です")
    if len(request.targets) > MAX_TARGETS:
        raise BoundaryViolation(f"候補先が{MAX_TARGETS}件を超えています")
    unknown = set(request.usage_hints) - ALLOWED_USAGE_HINTS
    if unknown:
        raise BoundaryViolation("使われ方のヒントに許可されていない値があります")
    payload = {
        "schema": PAYLOAD_SCHEMA,
        "kind": request.kind.value,
        "source_name": request.source_name,
        "parent_name": request.parent_name,
        "usage_hints": sorted(request.usage_hints),
        "targets": [
            {"code": t.code, "name": t.name, "abbreviation": t.abbreviation} for t in request.targets
        ],
    }
    check_outbound(payload)
    return payload


def check_outbound(payload: dict) -> None:
    """Reject any payload that is not exactly the minimized shape. Raises BoundaryViolation."""
    if not isinstance(payload, dict) or set(payload) != ALLOWED_PAYLOAD_KEYS:
        raise BoundaryViolation("送信データの項目が許可リストと一致しません")
    if payload["schema"] != PAYLOAD_SCHEMA:
        raise BoundaryViolation("送信データの形式が不明です")
    _check_name("元の名前", payload["source_name"])
    if not payload["source_name"].strip():
        raise BoundaryViolation("元の名前が空です")
    _check_name("親科目名", payload["parent_name"])
    if set(payload["usage_hints"]) - ALLOWED_USAGE_HINTS:
        raise BoundaryViolation("使われ方のヒントに許可されていない値があります")
    for target in payload["targets"]:
        if not isinstance(target, dict) or set(target) != ALLOWED_TARGET_KEYS:
            raise BoundaryViolation("候補先の項目が許可リストと一致しません")
        _check_name("候補先の名前", target["name"])
        _check_name("候補先の略称", target["abbreviation"])
        code = target["code"]
        if not isinstance(code, str) or len(code) > 20 or any(ch in code for ch in "\r\n\t"):
            raise BoundaryViolation("候補先のコードの形が不正です")


def usage_hints_from_jdl_tax_usage(tax_usage) -> frozenset[str]:
    """Reduce JDL tax semantic codes to the two coarse side words (the codes themselves stay local)."""
    from accounting_converter.application.mapping_candidates import expected_balance

    balance = expected_balance(tax_usage)
    if balance == "CREDIT":
        return frozenset({USAGE_SALES})
    if balance == "DEBIT":
        return frozenset({USAGE_PURCHASE})
    return frozenset()
