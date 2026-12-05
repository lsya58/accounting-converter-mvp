"""Suggestion providers: who proposes mapping candidates.

A provider only PROPOSES. It never writes a mapping, never confirms anything and is never called by the
conversion itself (``ConversionService`` / mapping engine / output adapters do not import this package).

  ``LocalSimilarityProvider``  the default, always available. No AI, no network: the existing ranked candidates of
                               ``application.mapping_candidates`` (same name / 表記ゆれ / 一般的な言い換え / 文字の重なり).
  external providers           (none shipped) anything that ``sends_data_off_device``, e.g. a cloud AI. Registered at
                               runtime with ``ProviderRegistry.register``; used only when ``AssistSettings`` allows it
                               for that company, and only through ``SuggestionAssistant`` which applies the
                               data-minimization boundary and validates every answer.

Writing an AI provider later = one class with ``provider_id``, ``display_name``, ``sends_data_off_device = True``
and ``suggest(request) -> tuple[ProviderCandidate, ...]`` that reads ONLY ``boundary.outbound_payload(request)``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from accounting_converter.application import mapping_candidates as mc
from accounting_converter.application.assist.boundary import SuggestionRequest

LOCAL_PROVIDER_ID = "local-similarity"


@dataclass(frozen=True)
class ProviderCandidate:
    """One proposal as a provider returns it. ``code`` must be one of the request's targets."""
    code: str
    reason: str
    confidence: float = 0.0  # 0..1, display only; never a reason to auto-confirm


@runtime_checkable
class SuggestionProvider(Protocol):
    provider_id: str
    display_name: str
    sends_data_off_device: bool

    def suggest(self, request: SuggestionRequest) -> tuple[ProviderCandidate, ...]: ...


class LocalSimilarityProvider:
    """Deterministic, offline candidates (the behaviour the product already had)."""

    provider_id = LOCAL_PROVIDER_ID
    display_name = "名前の一致・表記ゆれ・一般的な言い換え（AIなし・この端末内）"
    sends_data_off_device = False

    def rank(
        self,
        source_name: str,
        targets,
        *,
        approved_code: str | None = None,
        tax_usage=(),
        limit: int = 5,
    ) -> tuple[mc.MappingCandidate, ...]:
        return mc.rank_candidates(
            source_name, targets, approved_code=approved_code, tax_usage=tax_usage, limit=limit
        )

    def suggest(self, request: SuggestionRequest) -> tuple[ProviderCandidate, ...]:
        targets = tuple(
            mc.TargetAccount(t.code, t.name, t.abbreviation, t.normal_balance) for t in request.targets
        )
        return tuple(
            ProviderCandidate(c.code, f"{c.label}: {c.basis}", c.similarity)
            for c in mc.rank_candidates(request.source_name, targets)
        )


class ProviderRegistry:
    """Known providers by id. The local provider is always present and cannot be replaced."""

    def __init__(self) -> None:
        self._providers: dict[str, SuggestionProvider] = {LOCAL_PROVIDER_ID: LocalSimilarityProvider()}

    def register(self, provider: SuggestionProvider) -> None:
        if not isinstance(provider, SuggestionProvider):
            raise TypeError("提案プロバイダの形（provider_id / display_name / sends_data_off_device / suggest）を満たしていません")
        if provider.provider_id == LOCAL_PROVIDER_ID:
            raise ValueError("既定のAIなし提案は置き換えられません")
        self._providers[provider.provider_id] = provider

    def get(self, provider_id: str) -> SuggestionProvider | None:
        return self._providers.get(provider_id)

    @property
    def local(self) -> LocalSimilarityProvider:
        return self._providers[LOCAL_PROVIDER_ID]  # type: ignore[return-value]

    def ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers))
