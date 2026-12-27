from __future__ import annotations
from accounting_converter.application.jdl_master_observation import with_selectable_duplicates

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from accounting_converter.adapters.input.moneyforward import MoneyForwardInputAdapter
from accounting_converter.application.account_mapping_review import AccountMappingReviewService
from accounting_converter.application.jdl_master_observation import (
    JdlMasterCompleteness,
    JdlMasterObservation,
    JdlObservedSubaccount,
    JdlPrintedAccount,
)
from accounting_converter.application.mapping_review import MappingRequirementExtractor
from accounting_converter.application.subaccount_candidate_discovery import (
    SubaccountCandidate,
    rank_subaccount_candidates,
)
from accounting_converter.application.description_replacement import (
    description_sha256,
    replacement_is_valid,
)
from accounting_converter.application.moneyforward_description_replacement import (
    MF_DESCRIPTION_REPLACEMENT_POLICY,
    MoneyForwardDescriptionReviewItem,
    moneyforward_description_replacement_key,
    description_requires_replacement,
    journal_descriptions,
    unsafe_description_positions,
)
from accounting_converter.application.moneyforward_jdl_loss import MoneyForwardToJdlLossRule
from accounting_converter.application.moneyforward_trade_partner import (
    MoneyForwardTradePartnerDescriptionPolicy,
)
from accounting_converter.application.moneyforward_tax_excluded_evidence import (
    confirmed_mapping_is_in_scope as tax_excluded_mapping_is_in_scope,
    context_is_verified as tax_excluded_proportional_context_verified,
)
from accounting_converter.application.profile_revision import revised_profile_id
from accounting_converter.profiles.jdl_official import jdl_subaccount_name_fits
from accounting_converter.application.validation_pipeline import ValidationPipeline
from accounting_converter.domain.journal import Side
from accounting_converter.domain.mapping import (
    DEFAULT_SUBACCOUNT_SOURCE_VALUE,
    MappingKey,
    MappingStatus,
    MappingType,
    MappingValue,
    SubaccountPolicy,
    is_confirmed_parent_only,
)
from accounting_converter.domain.profile import FormatProfile
from accounting_converter.application.assist import account_candidates
from accounting_converter.application.mapping_candidates import TargetAccount
from accounting_converter.infrastructure.jdl_account_pdf_draft import JdlAccountPdfDraftStore
from accounting_converter.infrastructure.jdl_target_context_loader import JdlTargetContextLoader
from accounting_converter.profiles.known_formats import moneyforward_cloud_journal_export_observed_schema
from accounting_converter.application.moneyforward_tax_excluded_evidence import verified_mf_shapes
from accounting_converter.application.moneyforward_description_replacement import MoneyForwardDescriptionReplacementPolicy


@dataclass(frozen=True)
class CompanyMappingUpdateItem:
    key: str
    mapping_type: str
    source_value: str
    parent_account: str | None
    available_targets: tuple[str, ...]
    exact_candidate: str | None = None
    parent_only_available: bool = False
    subaccount_targets_by_parent: tuple[tuple[str, tuple[str, ...]], ...] = ()
    confirmed_parent_target: str | None = None
    recommended_reason: str | None = None
    blocker_reason: str | None = None
    blocker_code: str | None = None
    parent_only_targets: tuple[str, ...] = ()
    already_confirmed: bool = False
    affected_journal_count: int = 0
    recommendation_category: str = "HUMAN_DECISION_REQUIRED"
    recommendation_code: str = "C"
    recommendation_label: str = "Human判断が必要"
    recommendation_detail: str = "会社の管理方針に合わせて選択してください。"
    parent_only_loss: str = "補助科目別の情報はJDLへ引き継がれません。"
    source_peer_names: tuple[str, ...] = ()
    blank_rejection_evidence_id: str | None = None
    # Ranked suggestions with kind and basis (application.assist -> application.mapping_candidates).
    # Display only: selecting one is still an explicit Human confirmation.
    candidates: tuple = ()
    # Where exact_candidate came from (ACCOUNT): NAME / FORMAL_NAME (the name matched one JDL
    # account), SAVED (the saved target, to be confirmed again) or CONFIRMED (already confirmed).
    # Only NAME / FORMAL_NAME may be pre-ticked in the bulk preview (review_bulk).
    recommendation_kind: str = ""
    # The JDL account list has two or more accounts with this name; they are not selectable by name.
    duplicate_name_in_jdl: bool = False

    def subaccount_targets_for(self, parent_target: str) -> tuple[str, ...]:
        return next(
            (
                targets
                for target, targets in self.subaccount_targets_by_parent
                if target == parent_target
            ),
            (),
        )

    def ranked_subaccount_targets_for(
        self, parent_target: str
    ) -> tuple[SubaccountCandidate, ...]:
        return rank_subaccount_candidates(
            self.source_value,
            self.subaccount_targets_for(parent_target),
            source_peer_names=self.source_peer_names,
        )

    def has_parent_target(self, parent_target: str) -> bool:
        return any(
            target == parent_target
            for target, _targets in self.subaccount_targets_by_parent
        )

    def allows_parent_only_for(self, parent_target: str) -> bool:
        return parent_target in self.parent_only_targets


PARENT_ONLY_SELECTION = "__PARENT_ONLY_CONFIRMED__"

_BLANK_SUBACCOUNT_REJECTION_EVIDENCE = {
    "1551": "EVID-JDL-35-5-BLANK-SUB-REJECT-1551-001",
    "1311": "EVID-JDL-35-5-BLANK-SUB-REJECT-1311-001",
}


def blank_subaccount_rejection_evidence_id(
    parent_code: str, observed_subaccount_count: int
) -> str | None:
    if observed_subaccount_count == 0:
        return None
    return _BLANK_SUBACCOUNT_REJECTION_EVIDENCE.get(parent_code)


@dataclass(frozen=True)
class CompanyMappingUpdateReview:
    company_setting_id: str
    source_path: Path | None
    context_path: Path
    items: tuple[CompanyMappingUpdateItem, ...]
    logical_journal_count: int
    tax_categories: tuple[str, ...] = ()
    unsupported_shape_count: int = 0
    optional_field_blocker_count: int = 0
    source_sha256: str | None = None
    descriptions: tuple[MoneyForwardDescriptionReviewItem, ...] = ()
    tax_category_counts: tuple[tuple[str, int], ...] = ()
    observed_tax_categories: tuple[str, ...] = ()
    optional_field_counts: tuple[tuple[str, int], ...] = ()
    optional_field_row_counts: tuple[tuple[str, int], ...] = ()
    other_optional_journal_count: int = 0
    other_optional_row_count: int = 0
    # Journals with any optional field before Human-confirmed replacements.
    optional_field_detected_count: int = 0
    # Yayoi only: fields JDL cannot hold (kept in the audit file once the
    # Human confirms what they mean). Includes already-confirmed fields.
    source_is_yayoi: bool = False
    information_fields: tuple = ()
    # Yayoi: the company's 振替伝票入力行数 (None = not confirmed), how many journals have
    # each physical-row count, and whether the registered JDL Evidence applies
    # to this company's settings (scoped_evidence.ScopeState value).
    voucher_row_limit: int | None = None
    voucher_row_counts: tuple[tuple[int, int], ...] = ()
    scoped_evidence_state: str = ""


def _loss_rule_for(profile):
    """The loss rule of the company's own source format.

    MF: information JDL cannot hold includes MF's invoice classification.
    Yayoi: the invoice class is part of the tax identity (税区分｜請求書区分｜
    仕入税額控除) and goes through the tax mapping, so it is not lost; only
    付箋・生成元・部門 etc. (unless confirmed audit-only) and descriptions count.
    """
    from accounting_converter.application.yayoi_jdl_workflow import YayoiToJdlLossRule
    from accounting_converter.application.yayoi_review import confirmed_optional_fields
    from accounting_converter.application.yayoi_sources import format_for_identity_key

    if format_for_identity_key(profile.source_format_identity.stable_key) is not None:
        return YayoiToJdlLossRule(frozenset(confirmed_optional_fields(profile)))
    return MoneyForwardToJdlLossRule()


# Structure gaps only. Row-limit codes are a company setting / the 16-row stop, shown elsewhere.
_YAYOI_SHAPE_GAPS = frozenset({
    "SHAPE_UNVERIFIED_IN_TAX_CONTEXT", "MULTIPLE_TAXED_LINES_UNVERIFIED",
    "VOUCHER_LAYOUT_UNVERIFIED", "VOUCHER_TAX_PLACEMENT_UNVERIFIED",
})


def _yayoi_unsupported_shape_count(entries, profile, runtime_context) -> int | None:
    """Yayoi: journals whose structure has no Evidence, judged by the same rules as the formal
    assessment (the existing shapes first, then the company-scoped Evidence). None = not a Yayoi
    company with a confirmed JDL context; the caller keeps the original shape-list count."""
    from accounting_converter.application.yayoi_information_policy import is_yayoi_profile
    from accounting_converter.application.yayoi_jdl_workflow import structural_evidence_gaps

    if not is_yayoi_profile(profile):
        return None
    if runtime_context is None:
        # JDL tax setting not confirmed yet: the company-scoped Evidence cannot be applied, so the
        # structure is NOT judged. Never fall back to the Money Forward shape list (it would count
        # every journal as unsupported). The work queue reports this as "awaiting tax context".
        return 0
    count = 0
    for entry in entries:
        current, likely = structural_evidence_gaps(entry, profile, runtime_context)
        count += bool(_YAYOI_SHAPE_GAPS & {*current, *likely})
    return count


def _yayoi_information(entries, profile, context=None) -> dict:
    from accounting_converter.adapters.output.jdl import scoped_evidence
    from accounting_converter.application.yayoi_information_policy import (
        information_fields,
        is_yayoi_profile,
    )
    from accounting_converter.domain.journal_rows import journal_physical_rows

    if not is_yayoi_profile(profile):
        return {}
    counts = Counter(len(rows) for entry in entries if (rows := journal_physical_rows(entry)) is not None)
    return {
        "source_is_yayoi": True,
        "information_fields": information_fields(entries, profile),
        "voucher_row_counts": tuple(sorted(counts.items())),
        "voucher_row_limit": context.voucher_row_limit if context is not None else None,
        "scoped_evidence_state": scoped_evidence.scope_state(context).value if context is not None else "",
    }


def _information_results(results):
    # A closing entry is a JDL representation question (SYSTEM_EVIDENCE),
    # not information that JDL cannot hold.
    return [result for result in results if result.field != "closing_entry"]


def _tax_usage_by_account(entries, profile, context) -> dict[str, tuple[str, ...]]:
    """JDL tax semantics each source account is used with (confirmed, else the
    natural Yayoi candidate); only feeds the category warning of candidates."""
    from accounting_converter.application import moneyforward_tax_excluded_evidence as ev
    from accounting_converter.application.yayoi_review import candidate_semantic

    usage: dict[str, set[str]] = defaultdict(set)
    for entry in entries:
        for line in entry.lines:
            if not line.tax_info or not line.tax_info.category:
                continue
            value = ev.target_tax_semantic(line, profile, context) if context is not None else ev.UNMAPPED_TAX
            if value == ev.UNMAPPED_TAX:
                semantic = candidate_semantic(line.tax_info.category)
                value = semantic.value if semantic is not None else ""
            if value:
                usage[line.account].add(value)
    return {key: tuple(sorted(values)) for key, values in usage.items()}


class CompanyMappingUpdateService:
    def __init__(self, company_store, profile_store) -> None:
        self.company_store = company_store
        self.profile_store = profile_store
        self.drafts = JdlAccountPdfDraftStore()
        self.contexts = JdlTargetContextLoader()

    def review(
        self,
        company_setting_id: str,
        source_path: Path,
        *,
        include_confirmed: bool = False,
    ) -> CompanyMappingUpdateReview:
        setting = self.company_store.get(company_setting_id)
        profile = self.profile_store.get(setting.conversion_profile_id)
        context_path = self.company_store.context_path(setting)
        master = self._master_observation(context_path)
        entries = self._entries(source_path, profile.source_format_identity.stable_key)
        subaccount_journals: dict[MappingKey, set[str]] = defaultdict(set)
        blank_subaccount_journals: dict[str, set[str]] = defaultdict(set)
        account_journals: dict[str, set[str]] = defaultdict(set)
        for entry in entries:
            for line in entry.lines:
                if not line.account:
                    continue
                account_journals[line.account].add(entry.id)
                if line.sub_account:
                    subaccount_journals[
                        MappingKey(
                            MappingType.SUBACCOUNT,
                            line.sub_account,
                            line.account,
                        )
                    ].add(entry.id)
                else:
                    blank_subaccount_journals[line.account].add(entry.id)
        runtime_context = (
            None
            if self.drafts.is_draft(context_path)
            else self.contexts.load(context_path)
        )
        if runtime_context is not None:
            entries = tuple(
                MoneyForwardTradePartnerDescriptionPolicy(
                    profile, runtime_context
                ).apply(entries).entries
            )
        accounts = AccountMappingReviewService().build(entries, master, profile)
        duplicate_names = {item.name for item in master.name_duplicate_printed_accounts}
        tax_usage = _tax_usage_by_account(entries, profile, runtime_context)
        items: list[CompanyMappingUpdateItem] = []
        for item in accounts.items:
            if item.usable and not include_confirmed:
                continue
            current = profile.account_mappings.get(item.requirement.source_value)
            recommendation, reason, kind = self._account_recommendation(
                item.requirement.source_value,
                item.selectable_targets,
                runtime_context,
            )
            if (
                recommendation is None
                and current is not None
                and any(
                    target.name == current.target_value
                    for target in item.selectable_targets
                )
            ):
                recommendation = current.target_value
                reason = "保存済みの候補です。再確認してください"
                kind = "SAVED"
            if item.usable and current is not None:
                kind = "CONFIRMED"
            items.append(
                CompanyMappingUpdateItem(
                    key=f"ACCOUNT|{item.requirement.source_value}",
                    mapping_type="ACCOUNT",
                    source_value=item.requirement.source_value,
                    parent_account=None,
                    available_targets=tuple(target.name for target in item.selectable_targets),
                    exact_candidate=(
                        current.target_value
                        if item.usable and current is not None
                        else recommendation
                    ),
                    recommended_reason=reason,
                    recommendation_kind=kind or "",
                    duplicate_name_in_jdl=item.requirement.source_value in duplicate_names,
                    already_confirmed=bool(
                        item.usable
                        and current is not None
                        and current.status is MappingStatus.USER_CONFIRMED
                    ),
                    affected_journal_count=len(account_journals.get(item.requirement.source_value, ())),
                    candidates=account_candidates(
                        item.requirement.source_value,
                        tuple(
                            TargetAccount(t.code, t.name, t.abbreviation, t.normal_balance)
                            for t in item.selectable_targets
                        ),
                        approved_code=(
                            current.metadata.get("target_code")
                            if current is not None and current.status is MappingStatus.USER_CONFIRMED
                            else None
                        ),
                        tax_usage=tax_usage.get(item.requirement.source_value, ()),
                    ),
                )
            )

        requirements = MappingRequirementExtractor().extract(entries, profile)
        source_subaccounts_by_parent: dict[str, set[str]] = defaultdict(set)
        for requirement in requirements.subaccounts:
            parent = requirement.parent_account or ""
            source_subaccounts_by_parent[parent].add(requirement.source_value)
        targets, ambiguous = self._subaccount_targets(master.subaccounts)
        account_review_by_source = {
            item.requirement.source_value: item for item in accounts.items
        }
        account_codes = {
            source: mapping.metadata.get("target_code", "")
            for source, mapping in profile.account_mappings.items()
            if mapping.status is MappingStatus.USER_CONFIRMED
        }
        for requirement in requirements.subaccounts:
            confirmed_parent_mapping = profile.account_mappings.get(
                requirement.parent_account or ""
            )
            parent_code = account_codes.get(requirement.parent_account or "", "")
            parent_subaccounts = tuple(targets.get(parent_code, ()))
            candidates = tuple(
                item for item in parent_subaccounts
                if (item.parent_account_code, item.code, item.name) not in ambiguous
            )
            mapping = profile.subaccount_context_mappings.get(requirement.key)
            parent_only = bool(
                mapping
                and is_confirmed_parent_only(mapping)
                and not parent_subaccounts
            )
            preserve = bool(
                mapping
                and mapping.status is MappingStatus.USER_CONFIRMED
                and mapping.metadata.get(
                    "subaccount_policy",
                    SubaccountPolicy.PRESERVE_SUBACCOUNT.value,
                ) == SubaccountPolicy.PRESERVE_SUBACCOUNT.value
                and len(tuple(
                    item for item in candidates
                    if item.code == mapping.metadata.get("target_code")
                    and item.name == (mapping.metadata.get("output_name") or mapping.target_value)
                )) == 1
            )
            usable = parent_only or preserve
            if usable and not include_confirmed:
                continue
            exact = tuple(item for item in candidates if item.name == requirement.source_value)
            parent_review = account_review_by_source.get(
                requirement.parent_account or ""
            )
            recommendation = self._subaccount_recommendation(
                requirement.parent_account or "", requirement.source_value
            )
            parent_targets = (
                parent_review.selectable_targets
                if parent_review is not None
                else ()
            )
            items.append(
                CompanyMappingUpdateItem(
                    key=requirement.key.stable_key,
                    mapping_type="SUBACCOUNT",
                    source_value=requirement.source_value,
                    parent_account=requirement.parent_account,
                    available_targets=tuple(item.name for item in candidates),
                    exact_candidate=(
                        PARENT_ONLY_SELECTION
                        if parent_only
                        else mapping.target_value
                        if preserve and mapping is not None
                        else exact[0].name if len(exact) == 1 else None
                    ),
                    parent_only_available=(
                        bool(parent_code) and not parent_subaccounts
                    ),
                    subaccount_targets_by_parent=self._subaccount_options_by_parent(
                        parent_targets, targets, ambiguous
                    ),
                    parent_only_targets=self._parent_only_targets(
                        parent_targets, targets
                    ),
                    confirmed_parent_target=(
                        confirmed_parent_mapping.target_value
                        if confirmed_parent_mapping is not None
                        and confirmed_parent_mapping.status
                        is MappingStatus.USER_CONFIRMED
                        else None
                    ),
                    blocker_reason=(
                        "JDL側の補助科目を一意に確認できません。科目一覧を再確認してください。"
                        if parent_subaccounts and not candidates
                        else "先に親科目を確認してください。"
                        if not parent_code
                        else None
                    ),
                    blocker_code=(
                        "MF-SUBACCOUNT-TARGET-IDENTITY-CONFLICT"
                        if parent_subaccounts and not candidates
                        else "MF-SUBACCOUNT-PARENT-UNRESOLVED"
                        if not parent_code
                        else "MF-SUBACCOUNT-USER-CONFIRMATION-REQUIRED"
                    ),
                    already_confirmed=usable,
                    affected_journal_count=len(
                        subaccount_journals.get(requirement.key, ())
                    ),
                    recommendation_category=recommendation[0],
                    recommendation_code=recommendation[1],
                    recommendation_label=recommendation[2],
                    recommendation_detail=recommendation[3],
                    parent_only_loss=recommendation[4],
                    source_peer_names=tuple(sorted(
                        source_subaccounts_by_parent.get(
                            requirement.parent_account or "", set()
                        )
                    )),
                    # Only subaccounts of the confirmed parent: no invalid pairs.
                    candidates=account_candidates(
                        requirement.source_value,
                        tuple(TargetAccount(t.code, t.name) for t in candidates),
                        approved_code=(
                            mapping.metadata.get("target_code")
                            if preserve and mapping is not None else None
                        ),
                    ),
                )
            )
        self._append_default_subaccount_items(
            items,
            entries,
            profile,
            account_review_by_source,
            account_codes,
            targets,
            ambiguous,
            include_confirmed=include_confirmed,
            blank_subaccount_journals=blank_subaccount_journals,
        )
        # Exempt-context compound shapes plus every shape with MF tax-excluded
        # Evidence (exact, composed, generic compound). Single source of truth.
        verified_shapes = {(1, 1), (1, 3), (2, 1), (2, 2), (2, 3), (4, 6), (5, 7), (5, 8)} | set(
            verified_mf_shapes()
        )
        unsupported_shape_count = _yayoi_unsupported_shape_count(entries, profile, runtime_context)
        if unsupported_shape_count is None:
            unsupported_shape_count = sum(
                (
                    sum(line.side is Side.DEBIT for line in entry.lines),
                    sum(line.side is Side.CREDIT for line in entry.lines),
                )
                not in verified_shapes
                for entry in entries
            )
        loss_rule = _loss_rule_for(profile)
        from accounting_converter.application.yayoi_information_policy import is_yayoi_profile

        if is_yayoi_profile(profile) and runtime_context is not None:
            from accounting_converter.application.closing_entries import mark_closing

            entries = mark_closing(entries, profile, runtime_context)  # same as the formal assessment
        detected_results = _information_results(ValidationPipeline((loss_rule,)).validate(entries))
        # Blockers are what remains after Human-confirmed description
        # replacements, exactly as the formal workflow applies them.
        loss_results = _information_results(ValidationPipeline((loss_rule,)).validate(
            MoneyForwardDescriptionReplacementPolicy(profile).apply(entries).entries
        ))
        optional_rows: dict[str, set[tuple[str, int]]] = defaultdict(set)
        by_id = {entry.id: entry for entry in entries}
        for result in loss_results:
            if result.journal_id and result.field:
                entry = by_id[result.journal_id]
                optional_rows[result.field].update(
                    (entry.id, row) for row in self._optional_field_rows(entry, result.field)
                )
        other_journals = {
            result.journal_id for result in loss_results
            if result.field != "trade_partner" and result.journal_id
        }
        other_rows = set().union(
            *(rows for field, rows in optional_rows.items() if field != "trade_partner")
        )
        descriptions = self._description_review_items(entries, profile)
        return CompanyMappingUpdateReview(
            company_setting_id,
            source_path,
            context_path,
            tuple(items),
            len(entries),
            tuple(
                item.source_value
                for item in requirements.tax_categories
                if item.requires_confirmation
                or (
                    runtime_context is not None
                    and tax_excluded_proportional_context_verified(runtime_context)
                    and not tax_excluded_mapping_is_in_scope(
                        item.source_value,
                        profile.tax_mappings.get(item.source_value),
                        runtime_context,
                    )
                )
            ),
            unsupported_shape_count,
            len({item.journal_id for item in loss_results if item.journal_id}),
            hashlib.sha256(source_path.read_bytes()).hexdigest(),
            descriptions,
            tuple(
                (item.source_value, item.occurrence_count)
                for item in requirements.tax_categories
            ),
            tuple(item.source_value for item in requirements.tax_categories),
            tuple(sorted(Counter(item.field for item in loss_results).items())),
            tuple(sorted((field, len(rows)) for field, rows in optional_rows.items())),
            len(other_journals),
            len(other_rows),
            len({item.journal_id for item in detected_results if item.journal_id}),
            **_yayoi_information(entries, profile, runtime_context),
        )

    @staticmethod
    def _optional_field_rows(entry, field: str) -> set[int]:
        if field in {"description", "description_character"}:
            descriptions = entry.metadata.get("moneyforward_descriptions", ())
            return {
                item["row_number"] for item in descriptions
                if field == "description"
                or description_requires_replacement(item["value"])
            }
        if field in {"tag", "memo"}:
            key = "moneyforward_tags" if field == "tag" else "moneyforward_memos"
            return {item["row_number"] for item in entry.metadata.get(key, ())}
        return {
            row for line in entry.lines
            if (
                line.metadata.get("moneyforward_trade_partner")
                if field == "trade_partner"
                else line.tax_info is not None
                and bool(line.tax_info.invoice_classification)
            )
            if isinstance(row := line.metadata.get("journal_row_number"), int)
        }

    def review_saved(self, company_setting_id: str) -> CompanyMappingUpdateReview:
        setting = self.company_store.get(company_setting_id)
        profile = self.profile_store.get(setting.conversion_profile_id)
        context_path = self.company_store.context_path(setting)
        master = self._master_observation(context_path)
        account_targets = tuple(
            item.name for item in master.printed_accounts if item.enabled
        )
        printed_account_targets = tuple(
            item for item in master.printed_accounts if item.enabled
        )
        sub_targets, ambiguous = self._subaccount_targets(
            master.subaccounts
        )
        items: list[CompanyMappingUpdateItem] = []
        for source_value, mapping in sorted(profile.account_mappings.items()):
            items.append(
                CompanyMappingUpdateItem(
                    key=f"ACCOUNT|{source_value}",
                    mapping_type="ACCOUNT",
                    source_value=source_value,
                    parent_account=None,
                    available_targets=account_targets,
                    exact_candidate=(
                        mapping.target_value
                        if mapping.target_value in account_targets
                        else None
                    ),
                    already_confirmed=(
                        mapping.status is MappingStatus.USER_CONFIRMED
                        and mapping.target_value in account_targets
                    ),
                )
            )
        account_codes = {
            source: mapping.metadata.get("target_code", "")
            for source, mapping in profile.account_mappings.items()
            if mapping.status is MappingStatus.USER_CONFIRMED
        }
        for key, mapping in sorted(
            profile.subaccount_context_mappings.items(),
            key=lambda item: item[0].stable_key,
        ):
            parent_code = account_codes.get(key.parent_account or "", "")
            confirmed_parent_mapping = profile.account_mappings.get(
                key.parent_account or ""
            )
            parent_subaccounts = tuple(sub_targets.get(parent_code, ()))
            candidates = tuple(
                item
                for item in parent_subaccounts
                if (item.parent_account_code, item.code, item.name) not in ambiguous
            )
            names = tuple(item.name for item in candidates)
            is_default = (
                key.source_value == DEFAULT_SUBACCOUNT_SOURCE_VALUE
                and mapping.metadata.get("subaccount_policy")
                == SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value
            )
            parent_only = bool(
                is_confirmed_parent_only(mapping)
                and not parent_subaccounts
            )
            items.append(
                CompanyMappingUpdateItem(
                    key=key.stable_key,
                    mapping_type=("DEFAULT_SUBACCOUNT" if is_default else "SUBACCOUNT"),
                    source_value=("（補助科目なし）" if is_default else key.source_value),
                    parent_account=key.parent_account,
                    available_targets=names,
                    exact_candidate=(
                        PARENT_ONLY_SELECTION
                        if parent_only
                        else mapping.target_value
                        if mapping.target_value in names
                        else None
                    ),
                    parent_only_available=(
                        bool(parent_code) and not parent_subaccounts
                    ),
                    subaccount_targets_by_parent=self._subaccount_options_by_parent(
                        printed_account_targets, sub_targets, ambiguous
                    ),
                    parent_only_targets=self._parent_only_targets(
                        printed_account_targets, sub_targets
                    ),
                    confirmed_parent_target=(
                        confirmed_parent_mapping.target_value
                        if confirmed_parent_mapping is not None
                        and confirmed_parent_mapping.status
                        is MappingStatus.USER_CONFIRMED
                        else None
                    ),
                    blocker_reason=(
                        "JDL側の補助科目を一意に確認できません。科目一覧を再確認してください。"
                        if parent_subaccounts and not candidates
                        else "先に親科目を確認してください。"
                        if not parent_code
                        else None
                    ),
                    blocker_code=(
                        "MF-SUBACCOUNT-TARGET-IDENTITY-CONFLICT"
                        if parent_subaccounts and not candidates
                        else "MF-SUBACCOUNT-PARENT-UNRESOLVED"
                        if not parent_code
                        else "MF-SUBACCOUNT-USER-CONFIRMATION-REQUIRED"
                    ),
                    already_confirmed=True,
                )
            )
        return CompanyMappingUpdateReview(
            company_setting_id, context_path=context_path, source_path=None,
            items=tuple(items), logical_journal_count=0,
        )

    def apply(
        self,
        review: CompanyMappingUpdateReview,
        selections: Mapping[str, str],
        confirmed: set[str],
        description_replacements: Mapping[str, str] | None = None,
        description_confirmed: set[str] | None = None,
    ) -> int:
        required = {item.key for item in review.items}
        description_replacements = description_replacements or {}
        description_confirmed = description_confirmed or set()
        description_required = {item.key for item in review.descriptions}
        if not confirmed and not description_confirmed:
            raise ValueError("保存する確認済み項目がありません。")
        if not confirmed <= required or set(selections) != confirmed:
            raise ValueError("確認済み項目だけを選択して保存してください。")
        if (
            not description_confirmed <= description_required
            or set(description_replacements) != description_confirmed
        ):
            raise ValueError("確認済みの摘要置換だけを選択して保存してください。")
        if review.source_path is not None and review.source_sha256 is not None:
            current_source_sha256 = hashlib.sha256(
                review.source_path.read_bytes()
            ).hexdigest()
            if current_source_sha256 != review.source_sha256:
                raise ValueError("入力ファイルが変更されています。確認画面を開き直してください。")
        setting = self.company_store.get(review.company_setting_id)
        old = self.profile_store.get(setting.conversion_profile_id)
        master = self._master_observation(review.context_path)
        requirements = (
            MappingRequirementExtractor().extract(
                self._entries(review.source_path, old.source_format_identity.stable_key), old
            )
            if review.source_path is not None
            else None
        )
        context_hash = hashlib.sha256(review.context_path.read_bytes()).hexdigest()
        runtime_context = (
            None
            if self.drafts.is_draft(review.context_path)
            else self.contexts.load(review.context_path)
        )
        account_targets = defaultdict(list)
        for item in master.printed_accounts:
            if item.enabled:
                account_targets[item.name].append(item)
        sub_targets, ambiguous = self._subaccount_targets(master.subaccounts)
        accounts = dict(old.account_mappings)
        subs = dict(old.subaccount_context_mappings)
        tax_mappings = dict(old.tax_mappings)
        loss_policies = dict(old.loss_policy_mappings)
        # 確認済みの科目の行き先を変えたら、前の行き先の補助の対応は使えない（新しい親科目には無い）。
        # 残すと保存時に JDL 設定と合わず保存できなかった（パイロット下見 2026-12-07）。
        # 前の補助の対応は外し、新しい親科目で補助をあらためて確認してもらう。
        changed_parents = {
            item.source_value
            for item in review.items
            if item.mapping_type == "ACCOUNT"
            and item.key in confirmed
            and accounts.get(item.source_value) is not None
            and accounts[item.source_value].target_value != selections[item.key]
        }
        if changed_parents:
            subs = {
                key: value
                for key, value in subs.items()
                if (value.parent_account or key.parent_account) not in changed_parents
            }
        for item in review.items:
            if item.key not in confirmed:
                continue
            selected = selections[item.key]
            if item.mapping_type == "ACCOUNT":
                matches = account_targets.get(selected, ())
                if len(matches) != 1:
                    raise ValueError("JDL科目を一意に確認できません。")
                target = matches[0]
                identity = next(
                    (
                        candidate
                        for candidate in runtime_context.account_master
                        if candidate.mapping_value == target.name
                    ),
                    None,
                ) if runtime_context is not None else None
                accounts[item.source_value] = MappingValue(
                    item.source_value, target.name, MappingStatus.USER_CONFIRMED,
                    metadata={
                        "target_code": (
                            identity.target_master_code if identity else target.code
                        ),
                        "target_printed_name": target.name,
                        "target_abbreviation": target.abbreviation,
                        "target_formal_name": (
                            identity.target_formal_name if identity else target.name
                        ),
                        "setup_context_sha256": context_hash,
                    },
                )
            else:
                parent = accounts.get(item.parent_account or "")
                parent_code = parent.metadata.get("target_code", "") if parent else ""
                if selected == PARENT_ONLY_SELECTION:
                    if item.mapping_type == "DEFAULT_SUBACCOUNT":
                        raise ValueError(
                            "補助なし仕訳の既定補助にはJDL補助科目を選択してください。"
                        )
                    if parent is None or not parent.is_resolved or not parent_code:
                        raise ValueError("親科目の対応を先に確認してください。")
                    if tuple(sub_targets.get(parent_code, ())):
                        raise ValueError(
                            "JDL側で補助科目が設定されているため、親科目のみにはできません。"
                        )
                    key = MappingKey(
                        MappingType.SUBACCOUNT,
                        item.source_value,
                        item.parent_account,
                    )
                    subs[key] = MappingValue(
                        item.source_value,
                        "",
                        MappingStatus.USER_CONFIRMED,
                        parent_account=item.parent_account,
                        metadata={
                            "subaccount_policy": SubaccountPolicy.PARENT_ONLY_CONFIRMED.value,
                            "setup_context_sha256": context_hash,
                        },
                    )
                    continue
                matches = tuple(
                    target for target in sub_targets.get(parent_code, ())
                    if target.name == selected
                    and (target.parent_account_code, target.code, target.name) not in ambiguous
                )
                if len(matches) != 1:
                    raise ValueError("親科目に対応するJDL補助科目を確認できません。")
                target = matches[0]
                identity = next(
                    (
                        candidate
                        for candidate in runtime_context.subaccounts
                        if candidate.parent_account_code == parent_code
                        and (candidate.output_name or candidate.mapping_value)
                        == target.name
                    ),
                    None,
                ) if runtime_context is not None else None
                source_value = (
                    DEFAULT_SUBACCOUNT_SOURCE_VALUE
                    if item.mapping_type == "DEFAULT_SUBACCOUNT"
                    else item.source_value
                )
                key = MappingKey(MappingType.SUBACCOUNT, source_value, item.parent_account)
                subs[key] = MappingValue(
                    source_value, target.name, MappingStatus.USER_CONFIRMED,
                    parent_account=item.parent_account,
                    metadata={
                        "target_code": (
                            identity.target_master_code if identity else target.code
                        ),
                        "output_code": identity.output_code if identity else target.code,
                        "output_name": target.name,
                        "subaccount_policy": (
                            SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value
                            if item.mapping_type == "DEFAULT_SUBACCOUNT"
                            else SubaccountPolicy.PRESERVE_SUBACCOUNT.value
                        ),
                        "setup_context_sha256": context_hash,
                    },
                )
        if requirements is not None:
            for requirement in requirements.tax_categories:
                tax_mappings.setdefault(
                    requirement.source_value,
                    MappingValue(
                        requirement.source_value,
                        None,
                        MappingStatus.UNRESOLVED,
                    ),
                )
        accounts = {
            key: replace(
                value,
                metadata={
                    **value.metadata,
                    "setup_context_sha256": context_hash,
                },
            )
            for key, value in accounts.items()
        }
        description_items = {item.key: item for item in review.descriptions}
        for key in description_confirmed:
            item = description_items[key]
            replacement = description_replacements[key]
            if (
                not replacement_is_valid(replacement)
                or unsafe_description_positions(replacement)
            ):
                raise ValueError(
                    "置換後の摘要はJDLで保持可能な1文字以上・全角32文字・半角64文字（CP932で64バイト）以内にしてください。"
                )
            loss_policies[key] = MappingValue(
                key,
                replacement,
                MappingStatus.USER_CONFIRMED,
                metadata={
                    "policy": MF_DESCRIPTION_REPLACEMENT_POLICY,
                    "original_description_sha256": item.original_description_sha256,
                    "setup_context_sha256": context_hash,
                },
            )
        updated = replace(
            old,
            account_mappings=accounts,
            subaccount_context_mappings=subs,
            tax_mappings=tax_mappings,
            loss_policy_mappings=loss_policies,
            updated_at=datetime.now(timezone.utc),
        )
        self._persist_profile(review, old, updated)
        return len(confirmed) + len(description_confirmed)

    @staticmethod
    def _description_review_items(entries, profile):
        affected: dict[str, set[str]] = defaultdict(set)
        values: dict[str, str] = {}
        positions: dict[str, tuple[int, ...]] = {}
        for entry in entries:
            for description in journal_descriptions(entry):
                unsafe = unsafe_description_positions(description)
                if not description_requires_replacement(description):
                    continue
                key = moneyforward_description_replacement_key(description)
                mapping = profile.loss_policy_mappings.get(key)
                if (
                    mapping is not None
                    and mapping.status is MappingStatus.USER_CONFIRMED
                    and mapping.metadata.get("policy")
                    == MF_DESCRIPTION_REPLACEMENT_POLICY
                    and mapping.metadata.get("original_description_sha256")
                    == description_sha256(description)
                    and isinstance(mapping.target_value, str)
                    and replacement_is_valid(mapping.target_value)
                    and not unsafe_description_positions(mapping.target_value)
                ):
                    continue
                affected[key].add(entry.id)
                values[key] = description
                positions[key] = unsafe
        return tuple(
            MoneyForwardDescriptionReviewItem(
                key=key,
                original_description_sha256=description_sha256(values[key]),
                current_description=values[key],
                current_length=len(values[key]),
                unsafe_positions=positions[key],
                affected_journal_count=len(journal_ids),
            )
            for key, journal_ids in sorted(affected.items())
        )

    @staticmethod
    def _account_recommendation(source_value, targets, runtime_context):
        if runtime_context is not None:
            formal_matches = tuple(
                identity.mapping_value
                for identity in runtime_context.account_master
                if identity.target_formal_name == source_value
                and any(
                    target.name == identity.mapping_value for target in targets
                )
            )
            if len(formal_matches) == 1:
                return formal_matches[0], "正式名称が一致しています", "FORMAL_NAME"
        display_matches = tuple(
            target.name
            for target in targets
            if source_value in {target.name, target.abbreviation}
        )
        if len(display_matches) == 1:
            return display_matches[0], "表示名が一致しています", "NAME"
        return None, None, None

    @staticmethod
    def _subaccount_recommendation(parent_account: str, source_value: str):
        if parent_account == "売掛金":
            return (
                "TRADE_PARTNER_BALANCE",
                "A",
                "JDL側に補助科目を作ることを推奨",
                "取引先別の売掛金残高を確認できる状態を保つためです。",
                "取引先別の売掛金残高をJDLで確認できなくなります。",
            )
        if parent_account == "預り金" and any(
            keyword in source_value
            for keyword in ("住民税", "所得税", "社会保険")
        ):
            return (
                "TAX_SOCIAL_INSURANCE_BALANCE",
                "A",
                "JDL側に補助科目を作ることを推奨",
                "税・社会保険料ごとの預り残高を分けて確認できる状態を保つためです。",
                "税・社会保険料ごとの預り残高をJDLで区別できなくなります。",
            )
        if any(keyword in parent_account for keyword in ("預金", "未払金")):
            return (
                "BANK_OR_CARD_ACCOUNT",
                "C",
                "Human判断が必要",
                "銀行・カード別の残高管理をJDLでも続けるか確認してください。",
                "銀行・カード別の残高をJDLで区別できなくなります。",
            )
        return (
            "MF_INTERNAL_MANAGEMENT",
            "C",
            "Human判断が必要",
            "入力元固有の管理区分をJDLでも保持する必要があるか確認してください。",
            "入力元で使用していた補助科目別の情報はJDLへ引き継がれません。",
        )

    @staticmethod
    def _append_default_subaccount_items(
        items,
        entries,
        profile,
        account_review_by_source,
        account_codes,
        targets,
        ambiguous,
        *,
        include_confirmed,
        blank_subaccount_journals,
    ) -> None:
        source_accounts = sorted({
            line.account
            for entry in entries
            for line in entry.lines
            if line.account and not line.sub_account
        })
        for source_account in source_accounts:
            key = MappingKey(
                MappingType.SUBACCOUNT,
                DEFAULT_SUBACCOUNT_SOURCE_VALUE,
                source_account,
            )
            mapping = profile.subaccount_context_mappings.get(key)
            parent_code = account_codes.get(source_account, "")
            candidates = tuple(
                item for item in targets.get(parent_code, ())
                if (item.parent_account_code, item.code, item.name) not in ambiguous
            )
            usable = bool(
                mapping
                and mapping.status is MappingStatus.USER_CONFIRMED
                and mapping.metadata.get("subaccount_policy")
                == SubaccountPolicy.DEFAULT_TARGET_SUBACCOUNT.value
                and len(tuple(
                    item for item in candidates
                    if item.code == mapping.metadata.get("target_code")
                    and item.name == (mapping.metadata.get("output_name") or mapping.target_value)
                )) == 1
            )
            parent_review = account_review_by_source.get(source_account)
            parent_targets = parent_review.selectable_targets if parent_review else ()
            parent_is_confirmed = bool(parent_code)
            parent_has_subaccounts = bool(targets.get(parent_code, ()))
            has_possible_target = (
                parent_has_subaccounts
                if parent_is_confirmed
                else any(targets.get(item.code) for item in parent_targets)
            )
            if not has_possible_target and mapping is None:
                continue
            if usable and not include_confirmed:
                continue
            parent_mapping = profile.account_mappings.get(source_account)
            items.append(CompanyMappingUpdateItem(
                key=key.stable_key,
                mapping_type="DEFAULT_SUBACCOUNT",
                source_value="（補助科目なし）",
                parent_account=source_account,
                available_targets=tuple(item.name for item in candidates),
                exact_candidate=(mapping.target_value if usable and mapping else None),
                parent_only_available=False,
                subaccount_targets_by_parent=CompanyMappingUpdateService._subaccount_options_by_parent(
                    parent_targets, targets, ambiguous
                ),
                parent_only_targets=CompanyMappingUpdateService._parent_only_targets(
                    parent_targets, targets
                ),
                confirmed_parent_target=(
                    parent_mapping.target_value
                    if parent_mapping is not None
                    and parent_mapping.status is MappingStatus.USER_CONFIRMED
                    else None
                ),
                blocker_reason=(
                    "JDL側の補助科目を一意に確認できません。科目一覧を再確認してください。"
                    if parent_has_subaccounts and not candidates
                    else "先に親科目を確認してください。"
                    if not parent_is_confirmed
                    else None
                ),
                blocker_code=(
                    "MF-DEFAULT-SUBACCOUNT-TARGET-IDENTITY-CONFLICT"
                    if parent_has_subaccounts and not candidates
                    else "MF-DEFAULT-SUBACCOUNT-PARENT-UNRESOLVED"
                    if not parent_is_confirmed
                    else "MF-DEFAULT-SUBACCOUNT-USER-CONFIRMATION-REQUIRED"
                ),
                already_confirmed=usable,
                affected_journal_count=len(
                    blank_subaccount_journals.get(source_account, ())
                ),
                recommendation_category="DEFAULT_TARGET_SUBACCOUNT",
                recommendation_code="C",
                recommendation_label="Human判断が必要",
                recommendation_detail=(
                    "MFで補助科目が空欄の仕訳を、JDLではどの補助科目へ"
                    "入れるか確認してください。"
                ),
                parent_only_loss=(
                    "これは情報を削除する選択ではなく、JDL側で必須の既定補助を"
                    "指定する設定です。"
                ),
                blank_rejection_evidence_id=(
                    blank_subaccount_rejection_evidence_id(
                        parent_code, len(targets.get(parent_code, ()))
                    )
                ),
            ))

    def ensure_tax_requirements(self, review: CompanyMappingUpdateReview) -> None:
        """Persist observed tax requirements without confirming or mapping them."""
        if not review.tax_categories:
            return
        setting = self.company_store.get(review.company_setting_id)
        old = self.profile_store.get(setting.conversion_profile_id)
        tax_mappings = dict(old.tax_mappings)
        changed = False
        for source_value in review.tax_categories:
            if source_value not in tax_mappings:
                tax_mappings[source_value] = MappingValue(
                    source_value, None, MappingStatus.UNRESOLVED
                )
                changed = True
        if not changed:
            return
        updated = replace(
            old,
            tax_mappings=tax_mappings,
            updated_at=datetime.now(timezone.utc),
        )
        self._persist_profile(review, old, updated)

    def _persist_profile(
        self,
        review: CompanyMappingUpdateReview,
        old,
        updated,
    ) -> None:
        updated = replace(
            updated,
            profile_id=revised_profile_id(old.profile_id, "update"),
        )
        self.profile_store.create(updated)
        try:
            self.company_store.replace_profile(
                review.company_setting_id, updated.profile_id
            )
        except Exception:
            self.profile_store.delete(updated.profile_id)
            raise

    def master_observation(self, context_path: Path) -> JdlMasterObservation:
        """読むだけ: 対応先の候補に使っている JDL の科目一覧（手順書の親科目コード・補助コードの案に使う）."""
        return self._master_observation(context_path)

    def _master_observation(self, context_path: Path) -> JdlMasterObservation:
        if self.drafts.is_draft(context_path):
            # 名前が重なる JDL 科目は「コード 名前」のキーで選べる（with_selectable_duplicates）
            observation = with_selectable_duplicates(self.drafts.load(context_path).observation)
            # Same set the tax-setting confirmation will promote to usable subaccounts: a subaccount whose
            # JDL name does not fit the import field becomes "unusable" there and cannot be a target.
            # Offering it here lets a Human approve a mapping that the confirmation then cannot honor.
            usable = tuple(
                item for item in observation.subaccounts
                if item.evidence_scope == "PRINTED_EXPLICIT_PARENT" and jdl_subaccount_name_fits(item.name)
            )
            return replace(observation, subaccounts=usable)
        context = self.contexts.load(context_path)
        return JdlMasterObservation(
            accounts=context.account_master,
            subaccounts=tuple(
                JdlObservedSubaccount(
                    parent_account_code=item.parent_account_code,
                    parent_account_name=item.parent_account,
                    code=item.output_code or item.target_master_code,
                    name=item.output_name or item.mapping_value,
                    evidence_scope="TARGET_CONTEXT_CONFIRMED",
                )
                for item in context.subaccounts
            ),
            departments=(),
            sources=(),
            completeness=JdlMasterCompleteness.OBSERVED_USED_MASTER,
            printed_accounts=tuple(
                JdlPrintedAccount(
                    code=item.target_master_code,
                    name=item.mapping_value,
                    abbreviation=item.target_name,
                    normal_balance="",
                    enabled=True,
                    has_observed_setting_values=True,
                )
                for item in context.account_master
            ),
        )

    @staticmethod
    def _subaccount_targets(subaccounts):
        by_parent = defaultdict(list)
        code_names = defaultdict(set)
        name_codes = defaultdict(set)
        identities = Counter()
        for item in subaccounts:
            by_parent[item.parent_account_code].append(item)
            code_names[(item.parent_account_code, item.code)].add(item.name)
            name_codes[(item.parent_account_code, item.name)].add(item.code)
            identities[(item.parent_account_code, item.code, item.name)] += 1
        ambiguous = {
            (item.parent_account_code, item.code, item.name)
            for item in subaccounts
            if len(code_names[(item.parent_account_code, item.code)]) > 1
            or len(name_codes[(item.parent_account_code, item.name)]) > 1
            or identities[(item.parent_account_code, item.code, item.name)] > 1
        }
        return by_parent, ambiguous

    @staticmethod
    def _subaccount_options_by_parent(account_targets, sub_targets, ambiguous):
        options: list[tuple[str, tuple[str, ...]]] = []
        seen_names: set[str] = set()
        for account in account_targets:
            if account.name in seen_names:
                continue
            seen_names.add(account.name)
            names = tuple(
                item.name
                for item in sub_targets.get(account.code, ())
                if (item.parent_account_code, item.code, item.name) not in ambiguous
            )
            options.append((account.name, names))
        return tuple(options)

    @staticmethod
    def _parent_only_targets(account_targets, sub_targets):
        """補助なしで入れてよい JDL の親科目（補助が1つもない科目）. 名前で引くので、同じ名前の科目が2つ以上
        あるときは外す（片方にだけ補助があると、補助のない方の答えが混ざる。全体レビュー 2026-12-27）."""
        accounts = tuple(account_targets)
        names = Counter(account.name for account in accounts)
        return tuple(
            account.name
            for account in accounts
            if names[account.name] == 1 and not sub_targets.get(account.code)
        )

    @staticmethod
    def _entries(path: Path, source_identity_key: str | None = None):
        """Read the source CSV with the adapter of the CompanySetting's source format."""
        from accounting_converter.application.yayoi_sources import format_for_identity_key

        yayoi_format = format_for_identity_key(source_identity_key)
        if yayoi_format is not None:
            return yayoi_format.read(path)
        schema = moneyforward_cloud_journal_export_observed_schema()
        profile = FormatProfile("Money Forward", "Money Forward クラウド会計", "UNKNOWN", schema.identity.stable_key, "cp932")
        return tuple(MoneyForwardInputAdapter().read(path, profile))
