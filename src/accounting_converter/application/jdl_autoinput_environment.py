"""JDL 自動入力: 環境の指紋と「確かめた環境の一覧」（docs/development/jdl_account_autoinput_environment_guard.md）.

Reo の決定（2026-12-06）: 自動入力は、確かめた環境だけで使える追加機能。合わない環境では手順書にする。
ここは読み取った値の比べ方だけ（Windows に依存しない）。読み取りは infrastructure/jdl_ui_driver.py。

比べる細かさ（毎月の Windows 更新で使えなくならないように）:
- JDL: 製品名と suito.exe のファイルバージョンの先頭2つ（例 39.0。2026-12-06 の PC は 39.0.0.3。画面に出る版の表記 35.5 とは別の番号）
- Windows: 「メジャーなビルド」（例 10.0.22631。月例更新で変わる4つ目の番号は比べない）
- 拡大率（DPI）・日本語入力の名前・キーボード配列・JDL が 32bit か: そのまま
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass

from accounting_converter.application.jdl_account_autoinput import EVIDENCE_COMPANY_CODES

_SHA256 = re.compile(r"[0-9a-f]{64}")


def _head(version: str, parts: int) -> str:
    return ".".join(version.strip().split(".")[:parts])


@dataclass(frozen=True)
class EnvironmentFingerprint:
    jdl_product: str
    jdl_file_version: str  # suito.exe のファイルバージョン（例 39.0.0.3）
    jdl_is_32bit: bool
    jdl_runs_with_higher_privilege: bool  # 自分より高い権限（管理者）で動いていると、キー入力が届かない
    windows_version: str  # 例 10.0.22631.4460
    dpi: int
    ime_name: str
    keyboard_layout: str  # 例 00000411

    def key(self) -> dict:
        return {
            "jdl_product": self.jdl_product,
            "jdl_version": _head(self.jdl_file_version, 2),
            "jdl_is_32bit": self.jdl_is_32bit,
            "windows_build": _head(self.windows_version, 3),
            "dpi": self.dpi,
            "ime_name": self.ime_name,
            "keyboard_layout": self.keyboard_layout.lower(),
        }

    def blocking_problems(self) -> list[str]:
        """一覧に関係なく、自動入力を出せない理由。"""
        problems = []
        if self.jdl_runs_with_higher_privilege:
            problems.append("JDL が管理者の権限で動いているため、キー入力が届きません（JDL を普通に起動し直すか、手順書で登録してください）")
        if not self.jdl_product or not self.jdl_file_version:
            problems.append("JDL の製品名・版を読み取れません")
        return problems


@dataclass(frozen=True)
class VerifiedEnvironment:
    key: dict
    verified_on: str
    company_code: str
    before_pdf_sha256: str
    after_pdf_sha256: str
    verify_result: str


def load_verified(text: str) -> tuple[list[VerifiedEnvironment], list[str]]:
    """一覧（JSON）を読む。照合 PASS の記録（PDF のハッシュ）への参照がない項目は読み込まない。"""
    data = json.loads(text)
    loaded: list[VerifiedEnvironment] = []
    skipped: list[str] = []
    for number, item in enumerate(data.get("environments", []), start=1):
        try:
            entry = VerifiedEnvironment(
                key=dict(item["key"]),
                verified_on=str(item["verified_on"]),
                company_code=str(item["company_code"]),
                before_pdf_sha256=str(item["before_pdf_sha256"]),
                after_pdf_sha256=str(item["after_pdf_sha256"]),
                verify_result=str(item["verify_result"]),
            )
        except (KeyError, TypeError, ValueError):
            skipped.append(f"{number} 件目: 項目が足りません")
            continue
        if entry.verify_result != "PASS" or not _SHA256.fullmatch(entry.before_pdf_sha256) or not _SHA256.fullmatch(entry.after_pdf_sha256):
            skipped.append(f"{number} 件目: 照合 PASS の記録（PDF のハッシュ）がありません")
            continue
        if entry.company_code not in EVIDENCE_COMPANY_CODES:
            skipped.append(f"{number} 件目: エビデンス用の会社で確かめた記録ではありません")
            continue
        if set(entry.key) != set(EnvironmentFingerprint("", "", True, False, "", 0, "", "").key()):
            skipped.append(f"{number} 件目: 環境の項目の形が違います")
            continue
        loaded.append(entry)
    return loaded, skipped


def match_environment(fingerprint: EnvironmentFingerprint, verified: list[VerifiedEnvironment]) -> tuple[VerifiedEnvironment | None, list[str]]:
    """確かめた環境の一覧に合うか。合わなければ、いちばん近い項目との違い（日本語）を返す。"""
    key = fingerprint.key()
    best: tuple[int, VerifiedEnvironment | None, list[str]] = (10**6, None, ["確かめた環境がまだ1つも登録されていません"])
    for entry in verified:
        differences = [f"{name}: この PC は {key[name]!r}、確かめた環境は {entry.key.get(name)!r}" for name in key if entry.key.get(name) != key[name]]
        if not differences:
            return entry, []
        if len(differences) < best[0]:
            best = (len(differences), entry, differences)
    return None, best[2]


def render_registration_candidate(fingerprint: EnvironmentFingerprint, company_code: str, before_sha: str, after_sha: str, verified_on: str) -> str:
    """照合 PASS のあとに一覧へ足す候補（人が全体レビューを通してから足す）。"""
    return json.dumps(
        {
            "key": fingerprint.key(),
            "verified_on": verified_on,
            "company_code": company_code,
            "before_pdf_sha256": before_sha,
            "after_pdf_sha256": after_sha,
            "verify_result": "PASS",
        },
        ensure_ascii=False,
        indent=1,
    )


def fingerprint_record(fingerprint: EnvironmentFingerprint) -> dict:
    return asdict(fingerprint)
