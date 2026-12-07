"""JDL IBEX 出納帳への科目・補助の自動入力: 予定表から「画面で行う操作の列」を作る（試作）.

JDL には科目のファイル取込がない（docs/research/jdl_ibex_csv_manual_evidence.md）。
そこで、人が OK した予定表（jdl_account_registration）を、決まった手順のキー操作に直して打つ。
AI は使わない。操作の列は予定表だけから決まり、同じ予定表からは毎回同じ列になる。

安全のための約束（ここで作る列と、それを実行する側の両方で守る）:
- 予定表は check_requests（追加前の科目一覧つき）を通ったものだけ。問題が1つでもあれば列を作らない。
- 実行の前に、JDL のウィンドウの見出しの会社コード（例: [0002]）が、人が指定したコードと一致すること。
  一致しなければ何もしないで止める（JDL は最後に開いた会社で起動し、顧問先の会社が開いていることがある）。
- 入力欄の値は外から読めないので、実行のあとは必ず科目一覧 PDF の前後比較（verify）で確かめる。
- Enter はその場で確定・保存になる。Enter を押すのは「確定」の操作だけで、名前の入力には使わない。

この列は画面の作りの観察（2026-12-05、エビデンス用の会社 0002）にもとづく。
「未確認」と書いた手順は初回の実機テストで確かめるまで、実行側は1手ずつ人の確認を待つ。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from accounting_converter.application.jdl_account_registration import (
    FULL_RANGE_MESSAGE,
    INHERITED_ADVICE,
    parent_room_notes,
    first_subaccount_parents,
    inherited_line,
    inherited_settings,
    AccountRequest,
    SubaccountRequest,
    check_requests,
)
from accounting_converter.application.jdl_master_observation import JdlMasterObservation

# 「科目設定・残高入力」画面のボタン（uia の automation_id、2026-12-05 に実機で確認）
BUTTON_SUBACCOUNT_ADD = "10003"
BUTTON_SEARCH = "10007"
BUTTON_ACCOUNT_ADD = "10006"
BUTTON_NAMES = {BUTTON_SUBACCOUNT_ADD: "補助追加", BUTTON_SEARCH: "検索", BUTTON_ACCOUNT_ADD: "科目追加"}

# 開発中に自動入力してよいのは、エビデンス用の会社だけ（テスト事務所 0001 は設定を変えない約束）
EVIDENCE_COMPANY_CODES = frozenset(f"{number:04d}" for number in range(2, 9))

MAX_ITEMS_PER_RUN = 30  # 1回で打つ件数の上限。多いときは分けて、間に照合を挟む

# 見出しの例（2026-12-06 実機）: 「JDL IBEX出納帳 ［0002］エビデンス用テスト01 （令和 9年 3月31日決算）」。かっこは全角
_TITLE_CODE = re.compile(r"[\[［]([0-9０-９]{4})[\]］]")
_FULL_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")


@dataclass(frozen=True)
class UiAction:
    """画面で行う1つの操作。kind ごとに使う欄が決まる。

    kind:
      press_button  value = automation_id（「科目設定・残高入力」の画面のボタン）
      press_dialog_button value = "画面の名前|ボタンの名前の先頭"（例: "科目追加|確定"。1つに決まらなければ止める）
      type_text     value = 入れる文字（Enter は含めない）
      key           value = "TAB" / "ENTER" / "CLEAR"（CLEAR は欄の中身を全部選ぶ。次の入力で置き換わる）
      expect_dialog value = 出てくるはずの画面の名前（出なければ止める）
    """

    kind: str
    value: str
    note: str
    confirmed_on_device: bool = True  # False の操作は、実機で確かめるまで1手ずつ人の確認を待つ

    def describe(self) -> str:
        if self.kind == "press_button":
            body = f"ボタン「{BUTTON_NAMES.get(self.value, self.value)}」を押す"
        elif self.kind == "press_dialog_button":
            dialog, button = self.value.split("|", 1)
            body = f"画面「{dialog}」のボタン「{button}」を押す"
        elif self.kind == "type_text":
            body = f"「{self.value}」と入力"
        elif self.kind == "key":
            body = f"{self.value} キー"
        else:
            body = f"画面「{self.value}」が出ることを確かめる"
        mark = "" if self.confirmed_on_device else "（未確認）"
        return f"{body}{mark} … {self.note}"


@dataclass(frozen=True)
class AutoInputPlan:
    company_code: str
    actions: tuple[UiAction, ...]
    accounts: int
    subaccounts: int
    notes: tuple[str, ...] = ()  # 止めはしない注意（親科目の空きが少なそう、など）
    company_name: str = ""  # 見出しと照合する会社名（G5）。記録には残さない

    def render(self) -> str:
        lines = [
            f"JDL 自動入力の内容（会社コード {self.company_code}、科目 {self.accounts} 件・補助 {self.subaccounts} 件）",
            "動かす前に: その会社を退避し、「科目印刷」で追加前の科目一覧 PDF を保存してください。",
            "（科目印刷は前に保存したフォルダを覚えています。保存先のフォルダを確かめてください。）",
            *self.notes,
            "",
        ]
        lines += [f"{number:3d}. {action.describe()}" for number, action in enumerate(self.actions, start=1)]
        lines += ["", "動かしたあと: もう一度「科目印刷」で PDF を保存し、verify で照合してください（PASS するまで変換に使わない）。"]
        return "\n".join(lines) + "\n"


RECOVERY_STEPS = (
    "途中で止まったときの戻し方:\n"
    "  注意: 止まる前に、人の操作で保存されたかもしれません（プログラムが押していなくても）。必ず科目一覧の PDF で照合してください。\n"
    "  1. JDL に入力の途中の画面が残っていれば、その画面の「キャンセル」ボタンで閉じる"
    "（Enter は押さない。ESC は1つ前の欄に戻るだけで、補助追加では候補一覧が開くので使わない）\n"
    "  2. 「科目印刷」で今の科目一覧を PDF に保存する\n"
    "  3. verify で、追加前の PDF と今の PDF を照合する（まだ入れていない行は「追加されていません」と出るのが正常。"
    "予定にない変化が出たら、退避から復元する）\n"
    "  4. 続きを入れるときは、今の PDF から予定表を作り直す（同じ予定表と古い追加前 PDF ではもう動きません）"
)


def company_code_from_title(title: str) -> str | None:
    """ウィンドウの見出しから会社コード（[0002] の形）を取り出す。1つに決まらなければ None。"""
    codes = {code.translate(_FULL_DIGITS) for code in _TITLE_CODE.findall(title)}
    return codes.pop() if len(codes) == 1 else None


def check_company(title: str, expected_code: str, *, evidence_only: bool, expected_name: str = "") -> str | None:
    """打ち始めてよいか。だめなら理由（日本語）を返す。会社名が指定されていれば、見出しの会社名とも照合する（G5）。"""
    actual = company_code_from_title(title)
    if actual is None:
        return "JDL のウィンドウの見出しから会社コードが読めません。何もしないで止めます。"
    if actual != expected_code:
        return f"開いている会社のコード（{actual}）が指定（{expected_code}）と違います。何もしないで止めます。"
    if evidence_only and actual not in EVIDENCE_COMPANY_CODES:
        return f"会社コード {actual} はエビデンス用の会社ではありません（試作中は 0002〜0008 だけ）。何もしないで止めます。"
    if expected_name or actual not in EVIDENCE_COMPANY_CODES:
        from accounting_converter.application.jdl_autoinput_guard import company_name_problem

        return company_name_problem(title, expected_name)
    return None


def _select_parent(code: str, name: str) -> list[UiAction]:
    # 2026-12-06 実機: 1回目の Enter で一覧が親科目だけに絞られ、2回目の Enter（確定）で閉じてカーソルが移る
    return [
        UiAction("press_button", BUTTON_SEARCH, f"親科目 {code} {name} を探す"),
        UiAction("expect_dialog", "勘定科目選択", "検索の画面（JDL のウィンドウが持つ独立した窓）"),
        UiAction("type_text", code, "コード欄（Edit id 101、最初の入力位置）に親科目のコード"),
        UiAction("key", "ENTER", "一覧を親科目だけに絞る（この画面の Enter は選択だけ）"),
        UiAction("key", "ENTER", "確定して閉じ、一覧のカーソルを親科目へ移す"),
    ]


def build_actions(
    accounts: Sequence[AccountRequest],
    subaccounts: Sequence[SubaccountRequest],
    before: JdlMasterObservation,
    company_code: str,
    company_name: str = "",
) -> AutoInputPlan:
    """予定表から操作の列を作る。予定表に問題があれば ValueError（列は作らない）。"""
    if not re.fullmatch(r"\d{4}", company_code):
        raise ValueError("会社コードは4桁の数字で指定してください（例: 0002）")
    problems = check_requests(accounts, subaccounts, before)
    if problems:
        raise ValueError("予定表に直すところがあります: " + "／".join(problems))
    if not accounts and not subaccounts:
        raise ValueError("予定表に追加するものがありません")
    # 補助がまだない科目に初めて補助を足すと、JDL が過去の仕訳を全部その補助に移す（2026-12-07 実機）。
    # 税理士の判断が要る変更なので、自動入力では行わない（手順書で、確認してから手で入れる）
    first_parents = sorted(first_subaccount_parents(subaccounts, before))
    if first_parents:
        raise ValueError(
            f"科目 {'・'.join(first_parents)} には、まだ補助がありません。初めて補助を足すと、その科目の今までの仕訳がすべて"
            "新しい補助に移ります。自動入力では行いません。手順書（guide）で、税理士に確認してから手で入れてください"
        )
    if len(accounts) + len(subaccounts) > MAX_ITEMS_PER_RUN:
        raise ValueError(f"1回で入力できるのは {MAX_ITEMS_PER_RUN} 件までです。予定表を分けてください")
    actions: list[UiAction] = []
    inherited = inherited_settings(before)
    for request in accounts:
        actions += _select_parent(request.parent_code, request.parent_name)
        # G4: 親科目から引き継ぐ課区・入力方法などを、1件の確認の一覧に出す（税の判断はしない。見せるだけ）
        inherit = f"{inherited_line(request.parent_code, inherited)}。{INHERITED_ADVICE}"
        actions += [
            UiAction("press_button", BUTTON_ACCOUNT_ADD, f"科目「{request.saved_name}」を追加（{inherit}）"),
            UiAction("expect_dialog", "科目追加", "親科目の値が入った追加の画面"),
            UiAction("key", "TAB", "最初の入力位置は科目コード（自動で振られる）。正式名称へ移る"),
            UiAction("key", "CLEAR", "正式名称に入っている親科目の名前を全部選ぶ"),
            UiAction("type_text", request.saved_name, "正式名称（選んだ文字と置き換わる）"),
            UiAction("key", "TAB", "略名称へ"),
            UiAction("key", "CLEAR", "略名称に入っている親科目の略名称を全部選ぶ"),
            UiAction("type_text", request.saved_short_name, "略名称（全角4文字まで）"),
            # 2026-12-06 実機（8624・8625）: 略名称の欄にいるまま確定を押すと、画面に見えている略名称ではなく
            # 親の略名称で保存された。欄を出たときに値が決まると見て、TAB で次の欄（説明）へ移ってから確定する。
            # TAB は欄を移るだけで保存しない（Enter と同じく次の欄へ移るだけ、を実機で確認済み）
            UiAction("key", "TAB", "略名称の欄を出て値を決める（説明の欄へ移るだけで保存しない）"),
            # Enter は次の欄（説明）へ移るだけだった（2026-12-06 実機）。保存は「確定(改行)」ボタンで行う
            UiAction("press_dialog_button", "科目追加|確定", "確定・保存（取り消せない）"),
        ]
    for request in subaccounts:
        actions += _select_parent(request.parent_code, request.parent_name)
        actions += [
            UiAction("press_button", BUTTON_SUBACCOUNT_ADD, f"補助「{request.saved_name}」を追加"),
            UiAction("expect_dialog", "補助追加", "補助の表の画面（最初の入力位置は新しい行のコード欄）"),
            UiAction("type_text", str(int(request.code)), f"コード（{request.saved_code} になる）"),
            UiAction("key", "TAB", "補助名称へ"),
            UiAction("type_text", request.saved_name, "補助名称"),
            UiAction("press_dialog_button", "補助追加|実行", "実行・登録（確認なしで登録される。取り消せない）"),
        ]
    notes = tuple(parent_room_notes(accounts, before))
    return AutoInputPlan(company_code, tuple(actions), len(accounts), len(subaccounts), notes, company_name)


# JDL が出す、名前で見分けられる知らせ（2026-12-07 実機）。出たら、その理由で止める案内を出す
KNOWN_JDL_MESSAGES = {
    FULL_RANGE_MESSAGE: (
        "JDL が「同一性質の科目はこれ以上追加できません」と出しました。親科目の下に空きがありません。"
        "別の親科目を選ぶか、JDL で使っていない科目を整理してから入れてください。"
        "JDL の知らせは「確認」ボタンをマウスで押して閉じてください"
    ),
}


def first_account_parent(plan: AutoInputPlan) -> str | None:
    """予定の最初の「科目追加」の親科目コード（自己点検で、この行を選んでから科目追加を試す）。科目がなければ None。"""
    code = None
    for action in plan.actions:
        if action.kind == "type_text" and code is None and action.note.startswith("コード欄"):
            code = action.value
        if action.kind == "press_button" and action.value == BUTTON_ACCOUNT_ADD:
            return code
        if action.kind == "press_button" and action.value == BUTTON_SEARCH:
            code = None
    return None


def known_jdl_message(texts: Sequence[str]) -> str | None:
    """画面に出ている文字から、知っている JDL の知らせを見分ける。なければ None。"""
    for text in texts:
        for marker, guide in KNOWN_JDL_MESSAGES.items():
            if marker in (text or ""):
                return guide
    return None
