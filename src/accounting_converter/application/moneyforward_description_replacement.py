from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

from accounting_converter.application.description_replacement import (
    JDL_DESCRIPTION_LIMIT,
    description_sha256,
    has_control_character,
    replacement_is_valid,
)
from accounting_converter.application.journal_route import JournalRouteResult
from accounting_converter.domain.journal import JournalEntry
from accounting_converter.domain.journal_rows import LINE_ROW_DESCRIPTION_KEY
from accounting_converter.domain.mapping import MappingStatus
from accounting_converter.domain.validation import Severity, ValidationResult
from accounting_converter.profiles.jdl_official import jdl_description_fits, jdl_replaced_characters


MF_DESCRIPTION_REPLACEMENT_POLICY = "HUMAN_CONFIRMED_DESCRIPTION_REPLACEMENT"
MF_DESCRIPTION_REPLACEMENT_PREFIX = "mf_description_replacement|"

# JDL 35.5 accepted the CP932 vendor-extension byte sequence for this character,
# but changed it on re-export. It is therefore encodable but not round-trip safe.
JDL_OBSERVED_NON_ROUNDTRIP_CHARACTERS = frozenset({"髙"})
JDL_OBSERVED_DESCRIPTION_REPLACEMENTS = {"髙": "高"}
# 2026-12-06 (PC-3, company 0002): 﨑 and ⅲ also came back as "・". Every CP932 IBM
# extension character is treated as non-round-trip (profiles.jdl_official).
JDL_OBSERVED_DESCRIPTION_ROUNDTRIP_OUTPUT = {"髙": "・", "﨑": "・", "ⅲ": "・"}


@dataclass(frozen=True)
class MoneyForwardDescriptionReviewItem:
    key: str
    original_description_sha256: str
    current_description: str
    current_length: int
    unsafe_positions: tuple[int, ...]
    affected_journal_count: int


def moneyforward_description_replacement_key(description: str) -> str:
    return f"{MF_DESCRIPTION_REPLACEMENT_PREFIX}{description_sha256(description)}"


def unsafe_description_positions(description: str) -> tuple[int, ...]:
    return tuple(
        index
        for index, character in enumerate(description)
        if character in JDL_OBSERVED_NON_ROUNDTRIP_CHARACTERS or jdl_replaced_characters(character)
    )


def journal_descriptions(entry: JournalEntry) -> tuple[str, ...]:
    """Every description the target will write: journal and per-row (any source)."""
    values = [entry.description or ""]
    values.extend(
        str(item.get("value", ""))
        for item in entry.metadata.get("moneyforward_descriptions", ())
    )
    values.extend(
        str(line.metadata.get(LINE_ROW_DESCRIPTION_KEY, "")) for line in entry.lines
    )
    return tuple(dict.fromkeys(value for value in values if value))


def _cp932_bytes(value: str) -> int:
    try:
        return len(value.encode("cp932", errors="strict"))
    except UnicodeEncodeError:
        return -1


def description_requires_replacement(description: str) -> bool:
    """JDL cannot keep this text as-is: a non-round-trip character, a line
    break/control character, or longer than JDL keeps (`jdl_description_fits`:
    32 characters, or up to 64 CP932 bytes of verified characters).

    No automatic truncation: the Human confirms a replacement per description.
    """
    return (
        bool(unsafe_description_positions(description))
        or has_control_character(description)
        or not jdl_description_fits(description)
    )


def description_issues(description: str) -> tuple[str, ...]:
    """Human-readable reasons why JDL cannot keep this description as-is."""
    issues = []
    if not jdl_description_fits(description):
        issues.append(f"JDLで保持できる長さを超えています（{len(description)}文字・{_cp932_bytes(description)}バイト）")
    if has_control_character(description):
        issues.append("改行などの制御文字を含みます")
    if unsafe_description_positions(description):
        issues.append("JDLでは正しく保存できない文字があります")
    return tuple(issues)


@dataclass(frozen=True)
class DescriptionReplacementCandidate:
    value: str
    kind: str
    label: str
    # True only when the candidate cannot drop meaning: exact Evidence-backed
    # character replacement and/or line breaks turned into spaces.
    bulk_confirmable: bool


def description_replacement_candidate(
    description: str,
) -> DescriptionReplacementCandidate | None:
    """Suggest a replacement for Human review. Never saved without confirmation."""
    text = "".join(
        JDL_OBSERVED_DESCRIPTION_REPLACEMENTS.get(character, character)
        for character in description
    )
    text = " ".join(
        "".join(" " if ord(c) < 0x20 or ord(c) == 0x7F else c for c in text).split()
    )
    if not text or unsafe_description_positions(text):
        return None
    if len(text) <= JDL_DESCRIPTION_LIMIT:
        if not replacement_is_valid(text):
            return None
        kind = "EXACT" if not has_control_character(description) else "WHITESPACE"
        label = (
            "実機確認済みの文字置換"
            if kind == "EXACT"
            else "改行を空白に置き換えた候補"
        )
        return DescriptionReplacementCandidate(text, kind, label, True)
    truncated = text[:JDL_DESCRIPTION_LIMIT].rstrip()
    if not replacement_is_valid(truncated):
        return None
    return DescriptionReplacementCandidate(
        truncated,
        "TRUNCATED",
        "先頭32文字の候補です。省略された部分を確認し、必要なら書き換えてください",
        False,
    )


def recommended_description_replacement(description: str) -> str | None:
    """Return only a Human-review candidate proven by scoped JDL Evidence."""
    replacement = "".join(
        JDL_OBSERVED_DESCRIPTION_REPLACEMENTS.get(character, character)
        for character in description
    )
    if replacement == description or not replacement_is_valid(replacement):
        return None
    if unsafe_description_positions(replacement):
        return None
    return replacement


def observed_jdl_description(description: str) -> str:
    """Preview the exact non-round-trip substitutions observed on JDL 35.5."""
    return "".join(
        JDL_OBSERVED_DESCRIPTION_ROUNDTRIP_OUTPUT.get(character, character)
        for character in description
    )


class MoneyForwardDescriptionReplacementPolicy:
    def __init__(self, profile) -> None:
        self._profile = profile

    def apply(self, entries: Sequence[JournalEntry]) -> JournalRouteResult:
        transformed: list[JournalEntry] = []
        errors: list[ValidationResult] = []
        for entry in entries:
            result, entry_errors = self._transform(entry)
            transformed.append(result)
            errors.extend(entry_errors)
        return JournalRouteResult(tuple(transformed), tuple(errors))

    def _transform(
        self, entry: JournalEntry
    ) -> tuple[JournalEntry, tuple[ValidationResult, ...]]:
        descriptions = self._descriptions(entry)
        replacements: dict[str, str] = {}
        errors: list[ValidationResult] = []
        for description in descriptions:
            key = moneyforward_description_replacement_key(description)
            mapping = self._profile.loss_policy_mappings.get(key)
            if not description_requires_replacement(description):
                # A replacement the Human already confirmed stays in force even when the
                # original is now known to fit JDL: the confirmed output never changes silently.
                if self._mapping_is_valid(mapping, description):
                    replacements[description] = str(mapping.target_value)
                continue
            if not self._mapping_is_valid(mapping, description):
                errors.append(self._error(entry))
                continue
            replacements[description] = str(mapping.target_value)
        if errors:
            return entry, tuple(errors)
        if not replacements:
            return entry, ()

        description = replacements.get(entry.description or "", entry.description)
        observed = tuple(
            {
                **item,
                "value": replacements.get(str(item.get("value", "")), item.get("value", "")),
            }
            for item in entry.metadata.get("moneyforward_descriptions", ())
        )
        lines = [
            replace(
                line,
                metadata={
                    **line.metadata,
                    "journal_row_description": replacements.get(
                        str(line.metadata.get("journal_row_description", "")),
                        line.metadata.get("journal_row_description", ""),
                    ),
                },
            )
            if "journal_row_description" in line.metadata
            else line
            for line in entry.lines
        ]
        return replace(
            entry,
            description=description,
            lines=lines,
            metadata={**entry.metadata, "moneyforward_descriptions": observed},
        ), ()

    @staticmethod
    def _descriptions(entry: JournalEntry) -> tuple[str, ...]:
        return journal_descriptions(entry)

    @staticmethod
    def _mapping_is_valid(mapping, description: str) -> bool:
        return bool(
            mapping is not None
            and mapping.status is MappingStatus.USER_CONFIRMED
            and mapping.metadata.get("policy") == MF_DESCRIPTION_REPLACEMENT_POLICY
            and mapping.metadata.get("original_description_sha256")
            == description_sha256(description)
            and isinstance(mapping.target_value, str)
            and replacement_is_valid(mapping.target_value)
            and not unsafe_description_positions(mapping.target_value)
        )

    @staticmethod
    def _error(entry: JournalEntry) -> ValidationResult:
        return ValidationResult(
            severity=Severity.ERROR,
            rule_id="MF-JDL-DESCRIPTION-NONROUNDTRIP-CHARACTER",
            journal_id=entry.id,
            source_reference=entry.source_reference,
            field="description",
            message="摘要にJDLで保持できない文字があります。",
            suggested_action="会社設定で摘要の置換内容を確認してください。",
        )
