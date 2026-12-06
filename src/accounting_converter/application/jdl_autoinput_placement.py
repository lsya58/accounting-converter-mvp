"""自動入力の確認の窓を、JDL の入力画面に重ならない場所へ置く（計算だけ。Windows の呼び出しはしない）。

座標はすべて画面の実際の点（物理ピクセル）。長方形は (左, 上, 右, 下)、右と下は含まない。
入らなければ None を返し、呼び出し側は確認を出さずに止める（fail-closed）。
"""

from __future__ import annotations

Rect = tuple[int, int, int, int]

MARGIN = 8


def overlaps(a: Rect, b: Rect) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def inside(inner: Rect, outer: Rect) -> bool:
    return outer[0] <= inner[0] and outer[1] <= inner[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def monitor_of(target: Rect, work_areas: list[Rect]) -> Rect | None:
    """target がまるごと入る作業領域（1つだけ）。複数のモニターにまたがっていれば None（止める側）。"""
    found = [area for area in work_areas if inside(target, area)]
    return found[0] if len(found) == 1 else None


def place(size: tuple[int, int], avoid: Rect | None, work_areas: list[Rect], fallback_area: Rect | None = None) -> Rect | None:
    """size の窓を置く長方形。avoid（JDL の入力画面）と重ならず、同じモニターの作業領域に入る場所。

    avoid が None（入力画面が開いていない）なら、fallback_area（なければ最初の作業領域）の右下に置く。
    右・左・下・上の順に探す。どこにも入らなければ None。"""
    width, height = size
    if width <= 0 or height <= 0 or not work_areas:
        return None
    if avoid is None:
        area = fallback_area if fallback_area in work_areas else work_areas[0]
        rect = (area[2] - MARGIN - width, area[3] - MARGIN - height, area[2] - MARGIN, area[3] - MARGIN)
        return rect if inside(rect, area) else None
    area = monitor_of(avoid, work_areas)
    if area is None:
        return None

    def clamp(value: int, low: int, high: int) -> int:
        return max(low, min(value, high))

    top = clamp(avoid[1], area[1] + MARGIN, area[3] - MARGIN - height)
    left = clamp(avoid[0], area[0] + MARGIN, area[2] - MARGIN - width)
    candidates = [
        (avoid[2] + MARGIN, top),  # 右
        (avoid[0] - MARGIN - width, top),  # 左
        (left, avoid[3] + MARGIN),  # 下
        (left, avoid[1] - MARGIN - height),  # 上
    ]
    for x, y in candidates:
        rect = (x, y, x + width, y + height)
        if inside(rect, area) and not overlaps(rect, avoid):
            return rect
    return None


def placement_problem(actual: Rect, avoid: Rect | None, work_areas: list[Rect]) -> str | None:
    """置いたあとに読み直した外枠で確かめる（拡大率の違うモニターへ移ると大きさが変わるため）。"""
    if avoid is not None and overlaps(actual, avoid):
        return "確認の窓が JDL の画面に重なっています"
    if monitor_of(actual, work_areas) is None:
        return "確認の窓が画面の中に収まっていません"
    if avoid is not None and monitor_of(avoid, work_areas) != monitor_of(actual, work_areas):
        return "確認の窓が JDL の画面と別のモニターにあります"
    return None
