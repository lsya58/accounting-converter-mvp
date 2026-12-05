"""JDL drops the trailing spaces of a 摘要 on CSV Import (real Evidence, Yayoi company A Pilot-1).

Two separate things, never merged:

1. Technical Evidence (``EVIDENCE``): what JDL did. In the Pilot-1 round (2026-11-10, 207 journals /
   465 rows) the re-export differed from the imported CSV only in 45 摘要 (44 journals): exactly the
   trailing run of spaces was gone (U+0020 x1 / x2, or U+3000 x1). Leading and inner spaces stayed;
   every other field matched. The comparator recognises this only when the re-export 摘要 is the
   candidate 摘要 with exactly one of the observed trailing runs removed (no general strip()).
2. The user's acceptance of that information loss: recorded only by a Human, in an acceptance file
   bound to the exact rows (``check_acceptance``). Without it a round trip is never a formal PASS.

Evidence history: each real round that shows a new trailing run is its own Evidence entry; earlier
entries are never edited. ``EVIDENCE`` (Pilot-1) keeps its three runs; ``EVIDENCE_PILOT2`` adds
exactly three half-width spaces. ``EVIDENCES`` lists them; a run counts as observed only through the
entry that recorded it. 4+ half-width spaces, 2+ ideographic spaces, tabs and mixed runs are in no entry.

Scope: the company setting and the JDL target scope the round ran in (JDL IBEX 出納帳 35.5 official
journal CSV import, 税抜・原則・一括比例・売上切上げ/仕入四捨五入・振替伝票入力行数16). Not widened by
similarity; other characters, other trailing runs or other scopes stay UNEXPECTED_CHANGE.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

HALF_WIDTH_SPACE = " "
IDEOGRAPHIC_SPACE = "　"


@dataclass(frozen=True)
class DescriptionTrailingSpaceEvidence:
    evidence_id: str
    jdl_product: str
    jdl_version: str
    import_format: str
    company_setting_ids: frozenset[str]
    scope_id: str
    candidate_file: str
    candidate_sha256: str
    reexport_file: str
    reexport_sha256: str
    observed_suffixes: frozenset[str]   # the exact trailing runs JDL was seen to remove
    observed_rows: int
    observed_journals: int
    technical_state: str
    condition: str


EVIDENCE = DescriptionTrailingSpaceEvidence(
    evidence_id="EVID-YAYOI-JDL-35-5-BUDDIES-PILOT1-DESCRIPTION-TRAILING-SPACE-REMOVED-001",
    jdl_product="JDL IBEX 出納帳",
    jdl_version="35.5",
    import_format="JDL IBEX 出納帳 公式仕訳CSV（30列）",
    company_setting_ids=frozenset({"company-f92affc1f3ed43c8aee36380ab612f9d"}),
    scope_id="JDL-35-5-TAX-EXCL-PROP-SALES-CEIL-PURCH-HALFUP-VOUCHER-ROWS-16",
    candidate_file="BUDDIES_PILOT1_20251201-1230_JDL_IMPORT.csv",
    candidate_sha256="6b88c0a9e7a38ff9cbf041060553a357b119016e86f7156921130d2b3cec268e",
    reexport_file="BUDDIES_PILOT1_20251201-1230_JDL_REEXPORT.csv",
    reexport_sha256="cc61d8a8430098fe9fb17ac66cc10e0ddadb069ef3e5819ddfe80d27143a801b",
    observed_suffixes=frozenset({HALF_WIDTH_SPACE, HALF_WIDTH_SPACE * 2, IDEOGRAPHIC_SPACE}),
    observed_rows=45,
    observed_journals=44,
    technical_state="TECHNICAL_VERIFIED_INFORMATION_LOSS_PENDING_USER_ACCEPTANCE",
    condition=("再Exportの摘要 = 取込CSVの摘要から末尾の空白の並び（半角1・半角2・全角1のいずれか）を"
               "ちょうど取り除いたもの。残った摘要は空でなく、末尾が空白でない。他の列は既存の判定のまま。"),
)


EVIDENCE_PILOT2 = DescriptionTrailingSpaceEvidence(
    # Additional Evidence (2026-11-10, Pilot-2 real round: 174 journals / 434 rows). In that round 48 rows
    # (44 journals) lost their trailing run: 33 x one and 14 x two half-width spaces (already in EVIDENCE) and
    # ONE row with three half-width spaces (journal 67695, voucher 1939, 2026-05-12), which no entry covered.
    # Only the new run is registered here; leading / inner spaces and every other column were unchanged.
    evidence_id="EVID-YAYOI-JDL-35-5-BUDDIES-PILOT2-DESCRIPTION-TRAILING-SPACE-REMOVED-001",
    jdl_product=EVIDENCE.jdl_product,
    jdl_version=EVIDENCE.jdl_version,
    import_format=EVIDENCE.import_format,
    company_setting_ids=EVIDENCE.company_setting_ids,
    scope_id=EVIDENCE.scope_id,
    candidate_file="BUDDIES_PILOT2_20260501-0529_JDL_IMPORT.csv",
    candidate_sha256="3170b96da93279cfcb52b5ee1ce37618ac7e152998143cec78096710fb4a89ec",
    reexport_file="BUDDIES_PILOT2_20260501-0529_JDL_REEXPORT.csv",
    reexport_sha256="68b6d272b7d454c1f674815fedcda3918221ded43453dd882574a881402b44a2",
    observed_suffixes=frozenset({HALF_WIDTH_SPACE * 3}),
    observed_rows=1,
    observed_journals=1,
    technical_state="TECHNICAL_VERIFIED_INFORMATION_LOSS_PENDING_USER_ACCEPTANCE",
    condition=EVIDENCE.condition.replace("半角1・半角2・全角1", "半角3"),
)

EVIDENCES = (EVIDENCE, EVIDENCE_PILOT2)


def evidence_for_suffix(suffix: str, evidences=EVIDENCES) -> DescriptionTrailingSpaceEvidence | None:
    """The entry that recorded this exact trailing run (the earliest one), else None."""
    return next((item for item in evidences if suffix in item.observed_suffixes), None)


def removed_trailing_suffix(before: str, after: str, suffixes: frozenset[str]) -> str | None:
    """The trailing run JDL removed, when that is the ONLY difference and the run was observed."""
    if not suffixes or before == after or not after or not before.startswith(after):
        return None
    if after[-1] in (HALF_WIDTH_SPACE, IDEOGRAPHIC_SPACE):
        return None  # JDL removed the whole trailing run, never part of it
    suffix = before[len(after):]
    return suffix if suffix in suffixes else None


def suffix_counts(suffix: str) -> dict[str, int]:
    return {"half_width_space": suffix.count(HALF_WIDTH_SPACE), "ideographic_space": suffix.count(IDEOGRAPHIC_SPACE)}


def scope_problems(company_setting_id: str | None, context,
                   evidence: DescriptionTrailingSpaceEvidence = EVIDENCE) -> tuple[str, ...]:
    """Empty when this Evidence entry applies to this company setting and JDL target."""
    from accounting_converter.adapters.output.jdl import scoped_evidence
    from accounting_converter.application import moneyforward_tax_excluded_evidence as ev

    problems = []
    if company_setting_id not in evidence.company_setting_ids:
        problems.append("COMPANY_OUT_OF_SCOPE")
    if not (
        context is not None
        and context.product == evidence.jdl_product
        and context.version == evidence.jdl_version
        and ev.context_is_verified(context)
        and scoped_evidence.scope_state(context) is scoped_evidence.ScopeState.IN_SCOPE
        and scoped_evidence.scope_id_for(context.voucher_row_limit) == evidence.scope_id
    ):
        problems.append("CONTEXT_OUT_OF_SCOPE")
    return tuple(problems)


def applicable_suffixes(company_setting_id: str | None, context, evidences=EVIDENCES) -> frozenset[str]:
    """The trailing runs usable here: the union over the entries whose own scope applies."""
    return frozenset().union(*(item.observed_suffixes for item in evidences
                               if not scope_problems(company_setting_id, context, item)))


def rows_sha256(rows: list[dict]) -> str:
    """Binds an acceptance to these exact rows (descriptions included)."""
    canonical = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


ACCEPTANCE_SCHEMA = "jdl-description-trailing-space-acceptance-v1"
ACCEPTED = "ACCEPTED"
NOT_RECORDED = "NOT_RECORDED"
INVALID = "INVALID"
_ACCEPTANCE_TEXT_FIELDS = ("accepted_by", "reference")


def evidence_ids_of(rows: list[dict]) -> list[str]:
    """The Evidence entries the rows rest on (each row names its own)."""
    return sorted({row.get("evidence_id") for row in rows})


def acceptance_payload(*, candidate_sha256: str, reexport_sha256: str, rows: list[dict], accepted_by: str,
                       reference: str, accepted_on: date) -> dict:
    """What a Human's acceptance says. Written only by the acceptance tool on explicit Human input."""
    return {
        "schema": ACCEPTANCE_SCHEMA, "evidence_ids": evidence_ids_of(rows), "decision": ACCEPTED,
        "accepted_by": accepted_by.strip(), "reference": reference.strip(), "accepted_on": accepted_on.isoformat(),
        "candidate_sha256": candidate_sha256, "reexport_sha256": reexport_sha256,
        "rows": len(rows), "rows_sha256": rows_sha256(rows),
    }


def check_acceptance(path: Path | None, *, candidate_sha256: str, reexport_sha256: str, rows: list[dict]) -> dict:
    """NOT_RECORDED without a file; ACCEPTED only for an acceptance of exactly these files and rows."""
    if path is None:
        return {"state": NOT_RECORDED}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": INVALID, "problems": ["UNREADABLE"]}
    checks = {
        "schema": payload.get("schema") == ACCEPTANCE_SCHEMA,
        "evidence_ids": payload.get("evidence_ids") == evidence_ids_of(rows)
        and all(evidence_id in {item.evidence_id for item in EVIDENCES} for evidence_id in evidence_ids_of(rows)),
        "decision": payload.get("decision") == ACCEPTED,
        "who_and_reference": all(isinstance(payload.get(k), str) and payload[k].strip()
                                 for k in _ACCEPTANCE_TEXT_FIELDS),
        "date": _is_iso_date(payload.get("accepted_on")),
        "candidate_sha256": payload.get("candidate_sha256") == candidate_sha256,
        "reexport_sha256": payload.get("reexport_sha256") == reexport_sha256,
        "rows": payload.get("rows") == len(rows) and payload.get("rows_sha256") == rows_sha256(rows),
    }
    problems = sorted(name for name, ok in checks.items() if not ok)
    return {"state": INVALID, "problems": problems} if problems else {
        "state": ACCEPTED, "accepted_by": payload["accepted_by"], "accepted_on": payload["accepted_on"],
        "reference": payload["reference"]}


def _is_iso_date(value) -> bool:
    try:
        date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


# ---------------------------------------------------------------- company-level acceptance (once per company)
# The per-round acceptance above is bound to one candidate / re-export pair, so every new round trip (Pilot-1,
# Pilot-2, the full READY-only run with ~600 rows) waits for a new record. A Human (the tax accountant) may instead
# decide ONCE for a company: "in this company, losing the trailing spaces that these Evidence entries describe is
# acceptable". That decision is written only by the company-policy tool on explicit input; nothing here creates it.
#
# What the company policy is bound to (any change makes it INVALID, never wider):
#   - the company setting id and the Evidence scope id (JDL product / version / tax context / row limit),
#   - the exact Evidence entries the Human named, and the exact trailing runs each entry recorded at decision time
#     (a later Evidence entry is NOT covered: it needs a new decision),
#   - the decision, the Human's name, the tax accountant's name, a reference and a date.
# At check time every row must rest on a named entry whose own scope still applies to the company and context.
# Rows themselves are still listed one by one in the round trip's record (`--record-out`); the policy only replaces
# the per-round acceptance file, not the row-level audit.

COMPANY_POLICY_SCHEMA = "jdl-description-trailing-space-company-policy-v1"
COMPANY_POLICY_BASIS = "COMPANY_POLICY"
ROUND_ACCEPTANCE_BASIS = "ROUND_ACCEPTANCE"
COMPANY_POLICY_STATEMENT = (
    "この会社では、JDLが取込時に摘要末尾の空白（下記Evidenceで観測した並びだけ）を削除することを許容する。"
    "削除された空白は往復照合の記録（行単位）にのみ残る。")
_COMPANY_POLICY_TEXT_FIELDS = ("accepted_by", "tax_accountant", "reference")


def _suffix_key(suffix: str) -> str:
    """A readable, exact name of a trailing run: e.g. 'H2' (two half-width), 'I1' (one ideographic)."""
    counts = suffix_counts(suffix)
    if counts["half_width_space"] and counts["ideographic_space"] or len(suffix) != sum(counts.values()):
        raise ValueError("not a pure run of one space kind")
    return f"H{counts['half_width_space']}" if counts["half_width_space"] else f"I{counts['ideographic_space']}"


def evidence_runs(evidence: DescriptionTrailingSpaceEvidence) -> list[str]:
    return sorted(_suffix_key(suffix) for suffix in evidence.observed_suffixes)


def _evidence_by_id(evidence_id: str, evidences=EVIDENCES) -> DescriptionTrailingSpaceEvidence | None:
    return next((item for item in evidences if item.evidence_id == evidence_id), None)


def company_policy_payload(*, company_setting_id: str, context, evidence_ids, accepted_by: str, tax_accountant: str,
                           reference: str, accepted_on: date, evidences=EVIDENCES) -> dict:
    """The Human's once-per-company acceptance. Raises unless every named entry applies to this company and context.

    Written only by `tools/jdl_description_trailing_space_company_policy` on explicit Human input."""
    ids = sorted(set(evidence_ids))
    if not ids:
        raise ValueError("name at least one Evidence entry (--evidence-id)")
    named = [_evidence_by_id(evidence_id, evidences) for evidence_id in ids]
    unknown = [evidence_id for evidence_id, item in zip(ids, named) if item is None]
    if unknown:
        raise ValueError(f"unknown Evidence: {', '.join(unknown)}")
    out_of_scope = {item.evidence_id: list(problems) for item in named
                    if (problems := scope_problems(company_setting_id, context, item))}
    if out_of_scope:
        raise ValueError(f"Evidence does not apply to this company / JDL setting: {out_of_scope}")
    if not all(isinstance(value, str) and value.strip() for value in (accepted_by, tax_accountant, reference)):
        raise ValueError("accepted_by, tax_accountant and reference are required")
    return {
        "schema": COMPANY_POLICY_SCHEMA, "decision": ACCEPTED, "statement": COMPANY_POLICY_STATEMENT,
        "company_setting_id": company_setting_id, "scope_id": named[0].scope_id,
        "evidence_ids": ids, "evidence_runs": {item.evidence_id: evidence_runs(item) for item in named},
        "accepted_by": accepted_by.strip(), "tax_accountant": tax_accountant.strip(), "reference": reference.strip(),
        "accepted_on": accepted_on.isoformat(),
    }


def check_company_policy(path: Path | None, *, company_setting_id: str | None, context, rows: list[dict],
                         evidences=EVIDENCES) -> dict:
    """NOT_RECORDED without a file; ACCEPTED only when the policy is this company's, names the Evidence every row rests
    on (with the same trailing runs as now) and each of those entries still applies to the company and context."""
    if path is None:
        return {"state": NOT_RECORDED}
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": INVALID, "problems": ["UNREADABLE"], "basis": COMPANY_POLICY_BASIS}
    if not isinstance(payload, dict):
        return {"state": INVALID, "problems": ["UNREADABLE"], "basis": COMPANY_POLICY_BASIS}
    named_ids = payload.get("evidence_ids")
    named_ids = named_ids if isinstance(named_ids, list) else []
    named = {evidence_id: _evidence_by_id(evidence_id, evidences) for evidence_id in named_ids
             if isinstance(evidence_id, str)}
    runs = payload.get("evidence_runs") if isinstance(payload.get("evidence_runs"), dict) else {}
    checks = {
        "schema": payload.get("schema") == COMPANY_POLICY_SCHEMA,
        "decision": payload.get("decision") == ACCEPTED and payload.get("statement") == COMPANY_POLICY_STATEMENT,
        "company": bool(company_setting_id) and payload.get("company_setting_id") == company_setting_id,
        "evidence_known": bool(named) and len(named) == len(named_ids) == len(set(named_ids))
        and named_ids == sorted(named_ids) and all(item is not None for item in named.values()),
        "evidence_runs_unchanged": set(runs) == set(named)
        and all(item is not None and runs.get(evidence_id) == evidence_runs(item)
                for evidence_id, item in named.items()),
        "scope": all(item is not None and item.scope_id == payload.get("scope_id")
                     and not scope_problems(company_setting_id, context, item) for item in named.values())
        and bool(named),
        "rows_covered": bool(rows) and set(evidence_ids_of(rows)) <= set(named),
        "who_and_reference": all(isinstance(payload.get(k), str) and payload[k].strip()
                                 for k in _COMPANY_POLICY_TEXT_FIELDS),
        "date": _is_iso_date(payload.get("accepted_on")),
    }
    problems = sorted(name for name, ok in checks.items() if not ok)
    if problems:
        return {"state": INVALID, "problems": problems, "basis": COMPANY_POLICY_BASIS}
    return {"state": ACCEPTED, "basis": COMPANY_POLICY_BASIS, "accepted_by": payload["accepted_by"],
            "tax_accountant": payload["tax_accountant"], "accepted_on": payload["accepted_on"],
            "reference": payload["reference"], "evidence_ids": named_ids}


def effective_acceptance(round_result: dict, company_result: dict) -> dict:
    """Fail-closed merge: a given-but-INVALID record never lets the other one pass the round."""
    given = [item for item in (round_result, company_result) if item.get("state") != NOT_RECORDED]
    invalid = [item for item in given if item.get("state") != ACCEPTED]
    if invalid:
        return {"state": INVALID, "problems": sorted(
            f"{item.get('basis', ROUND_ACCEPTANCE_BASIS)}:{problem}"
            for item in invalid for problem in item.get("problems") or ("NOT_ACCEPTED",))}
    if given:
        return {**given[0], "basis": given[0].get("basis", ROUND_ACCEPTANCE_BASIS)}
    return {"state": NOT_RECORDED}
