"""JDL の会社の設定のせいで書き出しを止めるときの言葉（MF→JDL の移行の画面と、freee・JDL・弥生→JDL の変換画面で共通）.

同じ状況なら、どちらの画面でも同じ言葉・同じ「次にやること」になるように、ここにまとめる（全体レビュー 2026-12-06）。
読む人は事務所の所長・職員なので、開発用語（Evidence・fail-closed など）は使わない。
"""
from __future__ import annotations

NEXT_STEP = (
    "JDL の会社の設定（経理方式・課税方式・控除方式）が合っているか、JDL で確かめてください。"
    "設定が合っているのに止まる場合は、開発側にご連絡ください。確かめが済むまで、この会社への書き出しは止まります。"
)
SIMPLIFIED_CATEGORY_NEEDED = (
    "簡易課税の JDL の会社では、会社の設定で主たる事業区分（第一種〜第六種）を確かめて選んでください"
    "（どの区分かは事務所でご判断ください。自動では決めません）"
)


def unverified_company(setting: str, verified: str) -> str:
    """この経路でまだ実機で確かめていない JDL の会社の設定。`verified` はこの経路で確かめた会社の設定の並び."""
    return (
        f"JDL の会社が「{setting}」のときの書き出しは、まだ実機で確かめていません（確かめた会社: {verified}）。"
        + NEXT_STEP
    )
