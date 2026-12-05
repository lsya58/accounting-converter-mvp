"""SuggestionAssistant: the one place the app asks for mapping candidates.

With the default settings (AI off) it returns exactly ``mapping_candidates.rank_candidates`` — nothing is sent,
nothing changes. When a person has switched a provider on for a company, it also asks that provider, but:

  - the provider receives only ``boundary.outbound_payload`` (names; no amounts, dates, 摘要, 取引先),
  - a proposal is kept only if its code is one of the target master entries offered (no invented accounts),
  - AI proposals are listed AFTER the deterministic ones, with kind ``AI`` (「AIの提案（参考）」),
  - any error, timeout or boundary violation falls back to the deterministic candidates and says why,
  - nothing is confirmed here; confirming stays a Human action (see ``audit.SuggestionAuditLog``).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Sequence

from accounting_converter.application import mapping_candidates as mc
from accounting_converter.application.assist.boundary import (
    BoundaryViolation,
    SuggestionKind,
    SuggestionRequest,
    TargetOption,
    outbound_payload,
    usage_hints_from_jdl_tax_usage,
)
from accounting_converter.application.assist.providers import LOCAL_PROVIDER_ID, ProviderRegistry
from accounting_converter.application.assist.settings import OFF, AssistSettings

MAX_REASON_LENGTH = 120
MAX_AI_CANDIDATES = 3


@dataclass(frozen=True)
class SuggestionOutcome:
    candidates: tuple[mc.MappingCandidate, ...]
    provider_ids: tuple[str, ...]  # who contributed, local first
    data_left_device: bool
    notice: str = ""  # shown to the person when the AI was skipped or failed

    @property
    def summary(self) -> str:
        where = "一部の名前をAIに送信しました" if self.data_left_device else "この端末の中だけで作成しました（送信なし）"
        return f"候補: {len(self.candidates)}件。{where}。" + (f" {self.notice}" if self.notice else "")


def _request_from_payload(payload: dict) -> SuggestionRequest:
    """What the external provider sees: rebuilt from the payload, so it cannot reach anything else."""
    return SuggestionRequest(
        kind=SuggestionKind(payload["kind"]),
        source_name=payload["source_name"],
        parent_name=payload["parent_name"],
        usage_hints=frozenset(payload["usage_hints"]),
        targets=tuple(TargetOption(t["code"], t["name"], t["abbreviation"]) for t in payload["targets"]),
    )


class SuggestionAssistant:
    def __init__(self, settings: AssistSettings = OFF, registry: ProviderRegistry | None = None) -> None:
        self.settings = settings
        self.registry = registry or ProviderRegistry()

    def suggest(
        self,
        request: SuggestionRequest,
        *,
        company_id: str | None = None,
        approved_code: str | None = None,
        tax_usage=(),
        limit: int = 5,
    ) -> SuggestionOutcome:
        targets = tuple(mc.TargetAccount(t.code, t.name, t.abbreviation, t.normal_balance) for t in request.targets)
        local = self.registry.local.rank(
            request.source_name, targets, approved_code=approved_code, tax_usage=tax_usage, limit=limit
        )
        if not self.settings.external_allowed_for(company_id):
            return SuggestionOutcome(local, (LOCAL_PROVIDER_ID,), False)
        provider = self.registry.get(self.settings.provider_id or "")
        if provider is None or provider.provider_id == LOCAL_PROVIDER_ID:
            return SuggestionOutcome(local, (LOCAL_PROVIDER_ID,), False,
                                     "設定された提案元が見つからないため、AIなしの候補だけを表示しています。")
        try:
            payload = outbound_payload(request)
        except BoundaryViolation as error:
            return SuggestionOutcome(local, (LOCAL_PROVIDER_ID,), False,
                                     f"送信してよい形でないためAIには送りませんでした（{error}）。")
        try:
            proposals = tuple(provider.suggest(_request_from_payload(payload)))
        except Exception as error:  # noqa: BLE001 - any provider failure must fall back, never stop the work
            return SuggestionOutcome(local, (LOCAL_PROVIDER_ID,), bool(provider.sends_data_off_device),
                                     f"AIの提案を取得できませんでした（{type(error).__name__}）。AIなしの候補だけを表示しています。")
        return self._merge(local, proposals, request, provider)

    def _merge(self, local, proposals, request, provider) -> SuggestionOutcome:
        by_code = {t.code: t for t in request.targets}
        local_codes = {c.code for c in local}
        merged = list(local)
        added: list[mc.MappingCandidate] = []
        dropped = 0
        for proposal in proposals:
            target = by_code.get(getattr(proposal, "code", None))
            if target is None:
                dropped += 1  # not in the target master: never shown
                continue
            reason = " ".join(str(getattr(proposal, "reason", "")).split())[:MAX_REASON_LENGTH]
            if target.code in local_codes:
                merged = [
                    replace(c, basis=c.basis + "（AIも同じ候補）") if c.code == target.code and "（AIも同じ候補）" not in c.basis else c
                    for c in merged
                ]
                continue
            if any(c.code == target.code for c in added) or len(added) >= MAX_AI_CANDIDATES:
                continue
            try:
                confidence = max(0.0, min(1.0, float(getattr(proposal, "confidence", 0.0))))
            except (TypeError, ValueError):
                confidence = 0.0
            added.append(mc.MappingCandidate(target.code, target.name, "AI",
                                             f"{provider.display_name}: {reason or '理由の説明なし'}",
                                             round(confidence, 2)))
        notice = f"変換先の一覧に無い提案{dropped}件は表示していません。" if dropped else ""
        return SuggestionOutcome(tuple(merged + added), (LOCAL_PROVIDER_ID, provider.provider_id),
                                 bool(provider.sends_data_off_device), notice)

    def account_candidates(
        self,
        source_name: str,
        targets: Sequence[mc.TargetAccount],
        *,
        approved_code: str | None = None,
        tax_usage=(),
        limit: int = 5,
        company_id: str | None = None,
        kind: SuggestionKind = SuggestionKind.ACCOUNT,
    ) -> tuple[mc.MappingCandidate, ...]:
        """Drop-in for ``rank_candidates`` (same arguments, same result while AI is off)."""
        request = SuggestionRequest(
            kind=kind,
            source_name=source_name,
            targets=tuple(TargetOption(t.code, t.name, t.abbreviation, t.normal_balance) for t in targets),
            usage_hints=usage_hints_from_jdl_tax_usage(tax_usage),
        )
        return self.suggest(
            request, company_id=company_id, approved_code=approved_code, tax_usage=tax_usage, limit=limit
        ).candidates


_DEFAULT = SuggestionAssistant()


def account_candidates(
    source_name: str,
    targets: Sequence[mc.TargetAccount],
    *,
    approved_code: str | None = None,
    tax_usage=(),
    limit: int = 5,
) -> tuple[mc.MappingCandidate, ...]:
    """The plug-in point used by the screens. AI off (default): identical to ``rank_candidates``."""
    return _DEFAULT.account_candidates(
        source_name, targets, approved_code=approved_code, tax_usage=tax_usage, limit=limit
    )
