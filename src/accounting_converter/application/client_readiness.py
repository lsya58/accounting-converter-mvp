"""「この顧問先は今すぐ使えるか」30秒チェック（JDL の事務所向け。読むだけ・何も保存しない）.

顧問先の会計ソフトと、事務所の JDL のその会社の設定（経理方式・課税方式・控除方式）を選ぶと、
いまのアプリで JDL に取り込むファイルを作れるかを答える。

判定は「JDL の会社設定 × 経路」表と同じコード（tools.jdl_company_route_table の mf_route / conversion_route）を
呼ぶだけで、ここでは書ける・書けないを二重に持たない（全体レビュー 2026-12-07）。変換・税の結果は何も変えない。
"""
from __future__ import annotations

from dataclasses import dataclass

from accounting_converter.tools import jdl_company_route_table as table

SOURCES = {
    "mf": "Money Forward",
    "freee": "freee",
    "yayoi": "弥生会計",
    "jdl": "JDL（別の JDL の会社から）",
}
# 元のソフトごとに、どの画面から始めるか（MF→JDL だけが移行の画面。ほかは変換画面）
START_SCREEN = {
    "mf": "「① ファイルを入れる」の「仕訳データを選ぶ（CSV / TXT）」で MF の仕訳帳 CSV を選ぶ",
    "freee": "「① ファイルを入れる」の「freee・MF・JDL 向けに変換する…」",
    "yayoi": "「① ファイルを入れる」の「freee・MF・JDL 向けに変換する…」（弥生は「仕訳日記帳」を汎用形式で出したもの）",
    "jdl": "「① ファイルを入れる」の「freee・MF・JDL 向けに変換する…」",
}
UNKNOWN = "分からない"
CREDIT_METHODS = ("一括比例配分", "個別対応")  # 「JDL税設定」の画面と同じ


@dataclass(frozen=True)
class Readiness:
    usable: bool | None        # None: 選んでいない項目がある
    headline: str
    details: tuple[str, ...] = ()


def setting_label(inclusive: bool, simplified: bool, credit: str | None) -> str:
    """表の行ラベル（例: 税抜・原則・一括比例配分、税込・簡易）."""
    base = f"{'税込' if inclusive else '税抜'}・{'簡易' if simplified else '原則'}"
    return base if simplified else f"{base}・{credit}"


def _setting(label: str) -> table.CompanySetting:
    for setting in table.SETTINGS:
        if setting.label == label:
            return setting
    raise ValueError(f"表にない会社の設定です: {label}")


def check(source: str | None, inclusive: bool | None, simplified: bool | None, credit: str | None) -> Readiness:
    """選んだ内容で、いまのアプリで JDL に取り込むファイルを作れるか."""
    missing = [name for name, value in (("顧問先の会計ソフト", source), ("経理方式", inclusive), ("課税方式", simplified))
               if value is None]
    if simplified is not True and credit is None:
        missing.append("控除方式" if simplified is False else "控除方式（原則課税のとき）")
    if missing:
        return Readiness(None, "まだ選んでいない項目があります: " + "、".join(missing))
    if simplified is False and credit == UNKNOWN:
        return Readiness(None, "控除方式が分かるまで答えられません",
                         ("JDL のその会社の「会社設定」で、仕入税額控除の方式（一括比例配分方式か個別対応方式か）を確かめてください。",))
    label = setting_label(bool(inclusive), bool(simplified), credit)
    route = table.mf_route if source == "mf" else table.conversion_route
    verdict, reason = route(_setting(label))
    name = SOURCES[source]
    if verdict in (table.WRITABLE, table.PARTIAL):
        details = [f"始める場所: {START_SCREEN[source]}"]
        if verdict == table.PARTIAL:
            details.append(reason + "。止まった仕訳は理由を示して残り、ほかの仕訳は先に取り込めます。")
        if simplified:
            details.append("簡易課税の会社では、売上を主たる事業区分（第一種〜第六種）で書きます。区分は事務所でご判断ください。")
        if credit == "個別対応" and source != "mf":
            details.append("個別対応方式の会社では、元の会社も個別対応方式であることを確かめてから変換します（用途区分は自動では決めません）。")
        details.append("ここで見るのは会社の設定だけです。仕訳ごとに止まるものがあるかは、ファイルを選ぶと出る"
                       "「まず中身を見る」で分かります（止まった仕訳だけ後回しにして、残りを先に取り込めます）。")
        details.append("初めての顧問先では、取り込んだあと「JDLと見比べる確認表」で件数・貸借の合計を JDL の集計と見比べてください。")
        headline = f"使えます（{name} → JDL、JDL の会社は {label}）"
        if verdict == table.PARTIAL:
            headline = f"使えます。ただし一部の税区分は止まります（{name} → JDL、JDL の会社は {label}）"
        return Readiness(True, headline, tuple(details))
    return Readiness(False, f"いまはまだ使えません（{name} → JDL、JDL の会社は {label}）",
                     (reason or "この組み合わせは、まだ書き出しを確かめていません。",
                      "どうすれば使えるか: この組み合わせの顧問先があれば、お問い合わせ窓口にご相談ください。"
                      "テスト用の会社で確かめてから使えるようにします。"))
