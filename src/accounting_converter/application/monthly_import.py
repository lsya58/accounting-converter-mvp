"""毎月の取込: いつもの顧問先で、今月の仕訳ファイルを選ぶだけで ② の手前まで進める.

決めることは増やさない。先月までに確定した科目・税区分の対応（会社設定）をそのまま使い、新しく出た科目が
あれば「② 科目を合わせる」に出す（自動では決めない）。ここで決めるのは、ファイルを開く場所と、JDL に取り込む
ファイルの名前と保存先だけ。既にあるファイルは上書きしない（名前に _2, _3 … を付ける）。
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

_UNSAFE = re.compile(r'[\\/:*?"<>|\s]+')


def output_name(client: str, today: date) -> str:
    """例: 架空商事_JDL取込用_20261207.csv（顧問先名のファイル名に使えない文字は _ に）."""
    safe = _UNSAFE.sub("_", client.strip()).strip("_") or "顧問先"
    return f"{safe}_JDL取込用_{today:%Y%m%d}.csv"


def new_output_path(
    folder: Path,
    client: str,
    today: date,
    related_paths: Callable[[Path], Iterable[Path]] = lambda path: (path,),
) -> Path:
    """保存先の候補。同じ名前（と一緒に作られる記録ファイル）が既にあれば _2, _3 … を付ける."""
    base = Path(output_name(client, today))
    for index in range(1, 1000):
        name = base.name if index == 1 else f"{base.stem}_{index}{base.suffix}"
        candidate = folder / name
        if not any(path.exists() for path in related_paths(candidate)):
            return candidate
    raise FileExistsError("保存先の名前を決められませんでした。保存先を選んでください。")


def settings_key(company_id: str, kind: str) -> str:
    """顧問先ごとに覚える場所（kind = input / output）."""
    return f"monthly/{company_id}/{kind}_folder"
