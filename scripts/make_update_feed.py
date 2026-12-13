"""アプリ内の更新用の案内（latest.json）を作る. GitHub Actions の release.yml が呼ぶ（手で呼んでもよい）.

  python scripts/make_update_feed.py --installer dist/ShiwakeConverter-Setup-0.2.0.exe --version 0.2.0 \
      --notes docs/release_notes/0.2.0.md --output dist/latest.json

案内の形は src/accounting_converter/infrastructure/app_update.py の parse_feed が読む形（作ったあと、その関数で確かめる）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from accounting_converter.infrastructure import app_update as au  # noqa: E402


def read_notes(path: Path) -> list[str]:
    """「- 」で始まる行だけを、事務所の人に見せる「この版で変わること」にする（最大10行）."""
    notes = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith(("- ", "・")):
            notes.append(stripped[2:].strip() if stripped.startswith("- ") else stripped[1:].strip())
    if not notes:
        raise SystemExit(f"{path} に「- 」で始まる変更点の行がありません。")
    return notes[:10]


def build_feed(installer: Path, version: str, notes: list[str], published: str | None = None) -> dict:
    data = installer.read_bytes()
    expected_name = f"ShiwakeConverter-Setup-{version}.exe"
    if installer.name != expected_name:
        raise SystemExit(f"インストーラーの名前が {expected_name} ではありません: {installer.name}")
    feed = {
        "schema_version": au.FEED_SCHEMA,
        "product": au.FEED_PRODUCT,
        "version": version,
        "installer_url": f"https://github.com/{au.REPOSITORY}/releases/download/v{version}/{expected_name}",
        "sha256": hashlib.sha256(data).hexdigest(),
        "size_bytes": len(data),
        "notes": notes,
        "published": published or datetime.now(timezone.utc).date().isoformat(),
    }
    au.parse_feed(json.dumps(feed).encode("utf-8"))      # アプリが読めない案内は作らない
    return feed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--installer", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--notes", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    feed = build_feed(args.installer, args.version, read_notes(args.notes))
    args.output.write_text(json.dumps(feed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{args.output}: {feed['version']} sha256={feed['sha256']} size={feed['size_bytes']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
