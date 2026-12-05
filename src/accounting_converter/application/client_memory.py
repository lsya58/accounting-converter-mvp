"""顧問先ごとの科目対応の記憶（このPCの中だけ）.

担当者が確定した科目対応シートを、顧問先・入力元・変換先ごとに1つ覚えておく。翌月は自動で引き継ぎ、
「今月新しく出た科目」だけを確認すればよいようにする。

- 覚えるのは、人が確定して変換に使ったシートだけ（このモジュールは何も確定しない）。
- 引き継いだ内容は確認シートにそのまま出るので、担当者はいつでも見直して書き換えられる。
- 置き場所は %LOCALAPPDATA%\\AccountingConverter\\顧問先の科目対応（会社設定のプロファイルと同じ場所の隣）。
  どこにも送らない。1つ前の内容を「.前回.csv」として1世代だけ残す。
"""
from __future__ import annotations

import csv
import io
import os
import re
from dataclasses import dataclass
from pathlib import Path

FOLDER_NAME = "顧問先の科目対応"
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_SEPARATOR = "__"


def default_memory_dir() -> Path:
    for key in ("LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(key)
        if value:
            return Path(value) / "AccountingConverter" / FOLDER_NAME
    return Path.home() / ".local" / "share" / "accounting-converter" / FOLDER_NAME


def safe_client_name(name: str) -> str:
    """ファイル名に使えない文字を「_」にする。空なら ValueError."""
    cleaned = _UNSAFE.sub("_", name.strip()).strip(" .")
    if not cleaned:
        raise ValueError("顧問先名を入力してください。")
    if _SEPARATOR in cleaned:
        cleaned = cleaned.replace(_SEPARATOR, "_")
    return cleaned[:80]


@dataclass(frozen=True)
class NewAccounts:
    """前回の記憶と比べて、今回まだ決まっていない科目（＝今月新しく出た科目など）."""
    carried_over: int
    names: tuple[str, ...]

    def render(self) -> str:
        if not self.names:
            return f"前回の科目対応を {self.carried_over} 科目引き継ぎました。今月新しく出た科目はありません。"
        return (
            f"前回の科目対応を {self.carried_over} 科目引き継ぎました。"
            f"今月新しく出た科目 {len(self.names)} 件: {'、'.join(self.names)}"
        )


def undecided_accounts(sheet_text: str) -> NewAccounts:
    """確認シートのうち、確定済み（引き継ぎ）の数と、まだ決まっていない科目の名前."""
    rows = [row for row in csv.reader(io.StringIO(sheet_text.lstrip("﻿")))][1:]
    rows = [row for row in rows if any(cell.strip() for cell in row)]
    done = [row for row in rows if len(row) > 9 and row[9].strip()]
    names = tuple(
        f"{row[0]}／{row[1]}" if len(row) > 1 and row[1].strip() else row[0]
        for row in rows if not (len(row) > 9 and row[9].strip())
    )
    return NewAccounts(len(done), names)


class ClientMemory:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root if root is not None else default_memory_dir()

    def path(self, client: str, source: str, target: str) -> Path:
        return self.root / f"{safe_client_name(client)}{_SEPARATOR}{source}_to_{target}.csv"

    def load(self, client: str, source: str, target: str) -> str | None:
        path = self.path(client, source, target)
        if not path.is_file():
            return None
        return path.read_bytes().decode("utf-8-sig")  # 改行はそのまま

    def save(self, client: str, source: str, target: str, sheet_text: str) -> Path:
        """確定シートを覚える（前の内容は .前回.csv に1世代だけ残す）."""
        path = self.path(client, source, target)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        # バイトで書く（Windows のテキストモードは \r\n を \r\r\n にしてしまう）
        temporary.write_bytes(("\ufeff" + sheet_text.lstrip("\ufeff")).encode("utf-8"))
        if path.exists():
            os.replace(path, path.with_name(path.stem + ".前回.csv"))
        os.replace(temporary, path)
        return path

    def clients(self) -> tuple[str, ...]:
        """覚えている顧問先名（並び順は名前順）."""
        if not self.root.is_dir():
            return ()
        names = {
            item.name.split(_SEPARATOR, 1)[0]
            for item in self.root.iterdir()
            if item.is_file() and _SEPARATOR in item.name and item.name.endswith(".csv")
            and not item.name.endswith(".前回.csv")
        }
        return tuple(sorted(names))
