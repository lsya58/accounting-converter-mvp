"""AI assist settings: OFF unless a person turns it on, and then only for the companies they name.

Three things must ALL be true before any data is sent off the device:
  1. ``external_provider_enabled`` is true in the settings file (default: false; no file = false),
  2. ``provider_id`` names a provider registered in this running app (none is shipped),
  3. the company is in ``consents`` (who allowed it and when; one company at a time).

The environment variable ``ACCOUNTING_CONVERTER_ASSIST_OFF=1`` forces everything off (for an office-wide policy).
A file that cannot be read, has an unknown schema or a wrong type is treated as OFF, never as ON.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path

SETTINGS_SCHEMA = "assist-settings-v1"
KILL_SWITCH_ENV = "ACCOUNTING_CONVERTER_ASSIST_OFF"


@dataclass(frozen=True)
class CompanyConsent:
    company_id: str
    consented_by: str
    consented_at: str


@dataclass(frozen=True)
class AssistSettings:
    external_provider_enabled: bool = False
    provider_id: str | None = None
    consents: tuple[CompanyConsent, ...] = field(default_factory=tuple)

    def consent_for(self, company_id: str | None) -> CompanyConsent | None:
        return next((c for c in self.consents if c.company_id == company_id), None)

    def external_allowed_for(self, company_id: str | None) -> bool:
        if os.environ.get(KILL_SWITCH_ENV, "").strip() not in ("", "0"):
            return False
        return bool(self.external_provider_enabled and self.provider_id and self.consent_for(company_id))

    def with_consent(self, company_id: str, consented_by: str, now: datetime | None = None) -> "AssistSettings":
        if not company_id or not consented_by.strip():
            raise ValueError("会社と、許可した人の名前が必要です")
        stamp = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
        kept = tuple(c for c in self.consents if c.company_id != company_id)
        return replace(self, consents=kept + (CompanyConsent(company_id, consented_by.strip(), stamp),))

    def without_consent(self, company_id: str) -> "AssistSettings":
        return replace(self, consents=tuple(c for c in self.consents if c.company_id != company_id))


OFF = AssistSettings()


class AssistSettingsStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> AssistSettings:
        if not self.path.exists():
            return OFF
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or payload.get("schema") != SETTINGS_SCHEMA:
                return OFF
            enabled = payload.get("external_provider_enabled", False)
            provider_id = payload.get("provider_id")
            consents = payload.get("consents", [])
            if enabled is not True and enabled is not False:
                return OFF
            if provider_id is not None and not isinstance(provider_id, str):
                return OFF
            if not isinstance(consents, list):
                return OFF
            parsed = []
            for item in consents:
                if not isinstance(item, dict) or not all(
                    isinstance(item.get(k), str) and item.get(k) for k in ("company_id", "consented_by", "consented_at")
                ):
                    return OFF
                parsed.append(CompanyConsent(item["company_id"], item["consented_by"], item["consented_at"]))
            return AssistSettings(enabled, provider_id, tuple(parsed))
        except (OSError, ValueError, TypeError):
            return OFF

    def save(self, settings: AssistSettings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(f".{self.path.name}.tmp")
        payload = {
            "schema": SETTINGS_SCHEMA,
            "external_provider_enabled": settings.external_provider_enabled,
            "provider_id": settings.provider_id,
            "consents": [
                {"company_id": c.company_id, "consented_by": c.consented_by, "consented_at": c.consented_at}
                for c in settings.consents
            ],
        }
        try:
            temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(temp, self.path)
        finally:
            if temp.exists():
                temp.unlink()


def default_assist_settings_path() -> Path:
    from accounting_converter.infrastructure.conversion_profile_store import default_profile_store_dir

    return default_profile_store_dir().parent / "assist_settings.json"
