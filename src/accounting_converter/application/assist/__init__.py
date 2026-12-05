"""AI assist framework (OFF by default). See docs/design/ai_assist_boundary.md.

Rule: "設定はAIが手伝う、変換はAIに任せない". This package only proposes mapping candidates. The conversion
(mapping engine, tax handling, output adapters, validation) never imports it, and nothing here confirms a mapping.
"""
from accounting_converter.application.assist.boundary import (
    BoundaryViolation,
    SuggestionKind,
    SuggestionRequest,
    TargetOption,
    check_outbound,
    outbound_payload,
)
from accounting_converter.application.assist.providers import (
    LOCAL_PROVIDER_ID,
    LocalSimilarityProvider,
    ProviderCandidate,
    ProviderRegistry,
    SuggestionProvider,
)
from accounting_converter.application.assist.service import (
    SuggestionAssistant,
    SuggestionOutcome,
    account_candidates,
)
from accounting_converter.application.assist.settings import AssistSettings, AssistSettingsStore

__all__ = [
    "AssistSettings",
    "AssistSettingsStore",
    "BoundaryViolation",
    "LOCAL_PROVIDER_ID",
    "LocalSimilarityProvider",
    "ProviderCandidate",
    "ProviderRegistry",
    "SuggestionAssistant",
    "SuggestionKind",
    "SuggestionOutcome",
    "SuggestionProvider",
    "SuggestionRequest",
    "TargetOption",
    "account_candidates",
    "check_outbound",
    "outbound_payload",
]
