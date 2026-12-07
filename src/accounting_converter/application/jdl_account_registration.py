"""JDL に科目・補助科目を追加する「事前準備」と、追加後の照合.

JDL IBEX 出納帳には、科目を別の会社からコピーする機能も、ファイルで登録する機能もない
（docs/research/jdl_ibex_csv_manual_evidence.md）。追加は画面の「科目追加」「補助追加」だけ。
ここでは変換エンジンに手を入れずに、次の3つを用意する:

1. 追加の予定表（人が OK するもの）: JDL が保存する形に合わせた名前で作る
   - 半角数字は全角になる（実機で確認）。略名称は全角4文字まで（実機で確認）
2. 入力の手順書（担当者が JDL で入力する、または将来の自動入力が使う）
3. 照合: 追加の前と後の科目一覧PDF（「科目印刷」で出す）を比べ、予定どおりのものだけが増えたことを確かめる。
   予定にない変化（削除・名前の変更・予定外の追加）が1つでもあれば FAIL。

変換は今までどおり、変換先の科目・補助が完全に一致して見つかったときだけ行う。
この照合が PASS しなくても変換の結果は変わらない（科目がなければ変換は止まる）。
"""
from __future__ import annotations

import re

from dataclasses import dataclass
from typing import Sequence

from accounting_converter.application.jdl_master_diff import JdlMasterChangeKind, compare_jdl_masters
from accounting_converter.application.jdl_master_observation import JdlMasterObservation

SHORT_NAME_LIMIT = 4  # 略名称は全角4文字まで（実機: 「テスト追加01」→「テスト追」）
_HALF_DIGITS = str.maketrans("0123456789", "０１２３４５６７８９")


def jdl_saved_name(name: str) -> str:
    """JDL が保存する形。半角数字は全角になる（実機で確認）。"""
    return name.strip().translate(_HALF_DIGITS)


@dataclass(frozen=True)
class AccountRequest:
    """親科目のすぐ下に、新しい科目を追加する（JDL がコードを自動で振る）。"""
    parent_code: str
    parent_name: str
    name: str
    short_name: str = ""

    @property
    def saved_name(self) -> str:
        return jdl_saved_name(self.name)

    @property
    def saved_short_name(self) -> str:
        return jdl_saved_name(self.short_name) if self.short_name else self.saved_name[:SHORT_NAME_LIMIT]


@dataclass(frozen=True)
class SubaccountRequest:
    """既存の科目の下に補助を追加する（コードは4桁。1 と入れると 0001）。"""
    parent_code: str
    parent_name: str
    code: str
    name: str

    @property
    def saved_name(self) -> str:
        # 補助の名称は半角数字のまま保存される（科目の正式名称とは違う。実機で確認）
        return self.name.strip()

    @property
    def saved_code(self) -> str:
        return self.code.zfill(4)


def check_requests(
    accounts: Sequence[AccountRequest],
    subaccounts: Sequence[SubaccountRequest],
    before: JdlMasterObservation | None = None,
) -> list[str]:
    """予定表の問題（人が直すもの）。空なら予定表として出せる。"""
    problems: list[str] = []
    existing_names = {item.name for item in before.printed_accounts} if before else set()
    existing_codes = {item.code for item in before.printed_accounts} if before else set()
    existing_subs = {(item.parent_account_code, item.code) for item in before.subaccounts} if before else set()
    seen: set[str] = set()
    for request in accounts:
        label = f"科目「{request.name}」"
        if not request.saved_name:
            problems.append(f"{label}: 名前が空です")
        if len(request.saved_short_name) > SHORT_NAME_LIMIT:
            problems.append(f"{label}: 略名称は{SHORT_NAME_LIMIT}文字までです（JDL が切り詰めます）")
        if request.saved_name in existing_names:
            problems.append(f"{label}: 同じ名前の科目が JDL にもうあります（追加しないで、その科目を対応先にしてください）")
        if request.saved_name in seen:
            problems.append(f"{label}: 予定表に2回出てきます")
        seen.add(request.saved_name)
        if before and request.parent_code not in existing_codes:
            problems.append(f"{label}: 親科目 {request.parent_code} が JDL の科目一覧にありません")
        try:
            request.saved_name.encode("cp932")
        except UnicodeEncodeError:
            problems.append(f"{label}: Shift_JIS にない文字が含まれています")
    seen_subs: set[tuple[str, str]] = set()
    for request in subaccounts:
        label = f"補助「{request.parent_name}／{request.name}」"
        if not request.code.isdigit() or len(request.code) > 4 or int(request.code) == 0:
            problems.append(f"{label}: 補助コードは 1〜9999 にしてください")
            continue
        key = (request.parent_code, request.saved_code)
        if key in existing_subs:
            problems.append(f"{label}: 補助コード {request.saved_code} はもう使われています")
        if key in seen_subs:
            problems.append(f"{label}: 補助コード {request.saved_code} が予定表に2回出てきます")
        seen_subs.add(key)
        if not request.saved_name:
            problems.append(f"{label}: 名前が空です")
    return problems


# 2026-12-07 実機（0002）: 消耗品費 8621 の下が 8622〜8629 で埋まったあと、「科目追加」で JDL が
# 「同一性質の科目はこれ以上追加できません」と断った。親と上3桁が同じ 10 個の枠に子が入る、と見ている。
# 根拠はこの1例だけなので、ここでは止めずに注意を出すだけにする（実際に断られたときは自動入力が止まる）。
FULL_RANGE_MESSAGE = "同一性質の科目はこれ以上追加できません"
ROOM_ADVICE = (
    "JDL が「同一性質の科目はこれ以上追加できません」と断ることがあります。そのときは別の親科目を選ぶか、"
    "JDL で使っていない科目を整理してから入れてください"
)


def parent_room(parent_code: str, before) -> int | None:
    """親科目の下に残っていそうなコードの数（推測。親と上3桁が同じで、親より後ろの空き）。読めなければ None。"""
    if before is None or not re.fullmatch(r"\d{4}", parent_code or ""):
        return None
    used = {item.code for item in getattr(before, "printed_accounts", ())}
    if parent_code not in used:
        return None
    block = parent_code[:3]
    return sum(f"{block}{digit}" not in used for digit in range(int(parent_code[3]) + 1, 10))


def parent_room_notes(accounts: Sequence[AccountRequest], before) -> list[str]:
    """空きが足りなさそうな親科目への注意（止めない。仮説にもとづく）。"""
    wanted: dict[str, list[AccountRequest]] = {}
    for request in accounts:
        wanted.setdefault(request.parent_code, []).append(request)
    notes = []
    for parent_code, requests in wanted.items():
        room = parent_room(parent_code, before)
        if room is not None and room < len(requests):
            notes.append(
                f"注意: 親科目 {parent_code} {requests[0].parent_name} の下は空きが少ないかもしれません"
                f"（追加前の一覧で見た空きのコードは {room} 個、この予定では {len(requests)} 件）。{ROOM_ADVICE}"
            )
    return notes


INHERITED_ADVICE = "親科目と同じ設定のまま登録されます。この科目で違う扱いにするかは、税理士に確認してから JDL で変更してください"


def inherited_settings(before) -> dict[str, str]:
    """科目一覧 PDF に印字された、科目ごとの課区・入力方法・固変・説明など（親から引き継がれる値）。読めなければ空。"""
    if before is None:
        return {}
    return {item.code: item.setting_text for item in getattr(before, "printed_accounts", ()) if item.setting_text}


def inherited_line(parent_code: str, inherited: dict[str, str]) -> str:
    """親科目から引き継ぐ設定を、人が確かめられる1行にする（税の判断はしない。見せるだけ）。"""
    setting = inherited.get(parent_code)
    if not setting:
        return "親科目から引き継ぐ設定（課区・入力方法など）は、追加前の PDF から読めませんでした。JDL の画面で確かめてください"
    return f"親科目から引き継ぐ設定（追加前の PDF の印字）: {setting}"


# 2026-12-07 実機（0002、全体レビュー）: 補助のなかった 6121 売上高に補助 0001 を足すと、JDL が既存の 6121 の仕訳
# 9件を自動で 6121-0001 に移した。仕訳がある科目に初めて補助を足すと、過去の仕訳まで補助つきに変わる
FIRST_SUBACCOUNT_WARNING = (
    "この科目には、まだ補助がありません。初めて補助を足すと、この科目の今までの仕訳はすべて、新しい補助に移ります"
    "（JDL が自動で移します）。顧問先の会社では、税理士に確認してから行ってください"
)


def first_subaccount_parents(subaccounts: Sequence[SubaccountRequest], before) -> set[str]:
    """追加前の一覧で補助が1つもない親科目（ここに補助を足すと、過去の仕訳が補助に移る）。一覧がなければ全部とみなす。"""
    parents = {request.parent_code for request in subaccounts}
    if before is None:
        return parents
    with_subs = {item.parent_account_code for item in getattr(before, "subaccounts", ())}
    return parents - with_subs


def render_entry_guide(
    accounts: Sequence[AccountRequest],
    subaccounts: Sequence[SubaccountRequest],
    *,
    parent_is_suggestion: bool = False,
    before=None,
) -> str:
    """JDL で入力する手順（担当者向け）。

    parent_is_suggestion: 親科目が人の決めたものではなく候補（名前の近さ）のとき。確定に見えないように書く。
    before: 追加前の科目一覧（あれば、親科目から引き継ぐ課区・入力方法などを手順書に出す。G4）。"""
    inherited = inherited_settings(before)
    lines = [
        "JDL への科目・補助の追加手順（変換の前に行う準備）",
        "",
        "はじめに: 「科目印刷」で科目一覧を PDF に保存してください（追加前の一覧）。",
        "注意: 項目の移動は Tab キーです。Enter を押すとその場で確定・保存されます。",
        "注意: JDL の科目印刷は、前に保存したフォルダを覚えています。保存先のフォルダを毎回確かめてください。",
        *parent_room_notes(accounts, before),
        "",
    ]
    for number, request in enumerate(accounts, start=1):
        place = (
            f"「{request.parent_code} {request.parent_name}」（親科目の候補。違う場合は変更してください）の行"
            if request.parent_code and parent_is_suggestion
            else f"「{request.parent_code} {request.parent_name}」の行"
            if request.parent_code
            else "追加したい場所（近い科目）の行（候補がないため、科目一覧を見て選んでください）"
        )
        lines += [
            f"科目 {number}. 基礎情報 → 科目設定・残高入力 で{place}を選び、「科目追加」",
            f"    正式名称: {request.saved_name}",
            f"    略名称:   {request.saved_short_name}",
            *(
                [f"    {inherited_line(request.parent_code, inherited)}", f"    {INHERITED_ADVICE}"]
                if before is not None and request.parent_code
                else ["    そのほか（課区・税入力方法など）は親科目と同じ初期値のまま。違う場合は税理士に確認してから変更"]
            ),
            "",
        ]
    first_parents = first_subaccount_parents(subaccounts, before)
    for number, request in enumerate(subaccounts, start=1):
        lines += [
            f"補助 {number}. 「{request.parent_code} {request.parent_name}」の行を選び、「補助追加」",
            f"    コード: {int(request.code)}（{request.saved_code} になります）  補助名称: {request.saved_name}",
            *(
                [f"    注意: {FIRST_SUBACCOUNT_WARNING}" if before is not None else f"    注意: 補助がまだない科目なら、{FIRST_SUBACCOUNT_WARNING[len('この科目には、まだ補助がありません。'):]}"]
                if request.parent_code in first_parents
                else []
            ),
            "",
        ]
    lines.append("おわりに: もう一度「科目印刷」で PDF を保存し、照合にかけてください（追加後の一覧）。")
    return "\n".join(lines) + "\n"


@dataclass(frozen=True)
class RegistrationCheck:
    passed: bool
    problems: tuple[str, ...]
    added_accounts: tuple[tuple[str, str], ...]  # (コード, 名前)
    added_subaccounts: int = 0
    notes: tuple[str, ...] = ()  # PASS でも利用者に伝えること（照合できなかった項目など）

    def summary(self) -> str:
        if self.passed:
            text = f"照合 PASS: 予定どおり追加されました（科目 {len(self.added_accounts)} 件・補助 {self.added_subaccounts} 件）。ほかの変化はありません。"
            return "\n".join((text, *self.notes))
        return "照合 FAIL: " + "／".join(self.problems)


def _duplicates(master: JdlMasterObservation) -> tuple:
    """同じ名前で別コードの科目（JDL の初期の科目一覧にもある。例: 貸倒引当金）と、コードの重複。"""
    names: dict[str, set[str]] = {}
    codes: dict[str, int] = {}
    for item in master.printed_accounts:
        names.setdefault(item.name, set()).add(item.code)
        codes[item.code] = codes.get(item.code, 0) + 1
    subs: dict[tuple[str, str], int] = {}
    sub_names: dict[tuple[str, str], set[str]] = {}
    for item in master.subaccounts:
        subs[(item.parent_account_code, item.code)] = subs.get((item.parent_account_code, item.code), 0) + 1
        sub_names.setdefault((item.parent_account_code, item.name), set()).add(item.code)
    return (
        {name: frozenset(values) for name, values in names.items() if len(values) > 1},
        {code for code, count in codes.items() if count > 1},
        {key for key, count in subs.items() if count > 1},
        {key: frozenset(values) for key, values in sub_names.items() if len(values) > 1},
    )


def _same_duplicates(before: JdlMasterObservation, after: JdlMasterObservation) -> bool:
    """重なりが追加の前後で全く同じで、コードの重複がないなら、照合の妨げにしない。
    （重なっている名前は照合に使わない。新しく追加した名前が重なっていれば、照合で見つからず FAIL になる）"""
    old, new = _duplicates(before), _duplicates(after)
    return old == new and not new[1] and not new[2]


def _hidden_changes(before: JdlMasterObservation, after: JdlMasterObservation) -> tuple[list[str], list[str]]:
    """選択肢から外している行（名前が重なる科目とその補助、コードの印字がない科目）の、追加の前後の変化.

    これらは名前で選べないので変換の対応には使わないが、照合では見ないと「同じ名前の科目に誤って入った」
    「名前が重なる科目の使用・略名称が変わった」を見逃す（G6 の必須確認②、2026-12-07）。違いはすべて FAIL にする。
    戻り値: (問題, 注意)。"""
    problems: list[str] = []
    notes: list[str] = []

    def unreadable(observation) -> bool:  # 名前の重なりがあるのに、外した科目を持っていない（PDF から読み直していない）
        names = any(item.category == "PRINTED_ACCOUNT_NAME_CONFLICT" for item in observation.conflicts)
        return names and not observation.name_duplicate_printed_accounts

    if unreadable(before) or unreadable(after):
        problems.append("名前が重なる科目を照合できません。追加の前と後の両方を、科目一覧の PDF から読み直して照合してください")

    def accounts(observation):
        return {item.code: item for item in observation.name_duplicate_printed_accounts}

    old_accounts, new_accounts = accounts(before), accounts(after)
    for code in sorted(old_accounts.keys() | new_accounts.keys()):
        old, new = old_accounts.get(code), new_accounts.get(code)
        if old is None:
            problems.append(f"予定にない変化があります（名前が重なる科目 {code}「{new.name}」が増えました）")
        elif new is None:
            problems.append(f"予定にない変化があります（名前が重なる科目 {code}「{old.name}」が一覧から消えたか、名前が変わりました）")
        elif old != new:
            problems.append(f"予定にない変化があります（名前が重なる科目 {code}「{new.name}」の使用・略名称か設定の印字が変わりました）")

    def subs(observation):
        return sorted((item.parent_account_code, item.code, item.name) for item in observation.name_duplicate_subaccounts)

    if subs(before) != subs(after):
        problems.append("予定にない変化があります（名前が重なる科目の補助、または名前が重なる補助が変わりました）")
    if before.excluded_uncoded_printed_row_count != after.excluded_uncoded_printed_row_count:
        problems.append(
            "予定にない変化があります（コードの印字がない科目の行の数が "
            f"{before.excluded_uncoded_printed_row_count} → {after.excluded_uncoded_printed_row_count} に変わりました）"
        )
    elif before.uncoded_printed_rows and after.uncoded_printed_rows:
        if before.uncoded_printed_rows != after.uncoded_printed_rows:
            changed = [row.split(" ")[0] for old, row in zip(before.uncoded_printed_rows, after.uncoded_printed_rows)
                       if old != row]
            problems.append(f"予定にない変化があります（コードの印字がない科目「{'」「'.join(changed[:3])}」の行が変わりました）")
    elif before.excluded_uncoded_printed_row_count:
        notes.append("注意: コードの印字がない科目は、行の数だけ照合しました（中身は、両方とも PDF から読み直すと照合できます）。")
    return problems, notes


def verify_registration(
    before: JdlMasterObservation,
    after: JdlMasterObservation,
    accounts: Sequence[AccountRequest],
    subaccounts: Sequence[SubaccountRequest],
) -> RegistrationCheck:
    diff = compare_jdl_masters(before, after)
    after_accounts = {item.code: item for item in after.printed_accounts}
    after_subs = {(item.parent_account_code, item.code): item for item in after.subaccounts}
    problems: list[str] = []
    added: dict[str, str] = {}
    added_subs: set[tuple[str, str]] = set()
    for change in diff.changes:
        if change.kind is JdlMasterChangeKind.ACCOUNT_ADDED:
            added[change.account_code] = after_accounts[change.account_code].name
        elif change.kind is JdlMasterChangeKind.SUBACCOUNT_ADDED:
            added_subs.add((change.account_code, change.subaccount_code))
        elif change.kind is JdlMasterChangeKind.AMBIGUOUS_IDENTITY:
            continue  # 下で、重なりが前後で同じかを確かめる
        else:
            label = change.account_code + (f"-{change.subaccount_code}" if change.subaccount_code else "")
            problems.append(f"予定にない変化があります（{change.kind.value} {label}）")
    if not _same_duplicates(before, after):
        problems.append("追加の前後で、同じ名前・同じコードの重なりが変わりました。照合できません")
    hidden_problems, hidden_notes = _hidden_changes(before, after)
    problems.extend(hidden_problems)
    # 古い形式の下書き（設定の印字を持たない）と新しく読んだ PDF を比べると、全科目が「変わった」と出てしまう
    printed_before = any(item.setting_text for item in before.printed_accounts)
    printed_after = any(item.setting_text for item in after.printed_accounts)
    if printed_before != printed_after:
        return RegistrationCheck(
            False,
            ("追加の前か後の一覧が古い形式の下書きで、課区などの印字を持っていません。両方とも科目一覧の PDF から読み直して照合してください",),
            (),
            0,
        )
    # 名前・使用のほかに、略名称と設定の印字（課区・入力方法・固変・説明など）も、もとからある科目では変わっていないこと
    before_accounts = {item.code: item for item in before.printed_accounts}
    for code, old in before_accounts.items():
        new = after_accounts.get(code)
        if new is not None and (old.abbreviation, old.setting_text) != (new.abbreviation, new.setting_text):
            problems.append(f"予定にない変化があります（科目 {code} の略名称か設定の印字が変わりました）")
    names_added = {name: code for code, name in added.items()}
    matched: list[tuple[str, str]] = []
    for request in accounts:
        code = names_added.pop(request.saved_name, None)
        if code is None:
            problems.append(f"科目「{request.saved_name}」が追加されていません（または名前が違います）")
            continue
        if not after_accounts[code].enabled:
            problems.append(f"科目「{request.saved_name}」（{code}）が「使用しない」になっています")
        # 略名称も照合する（2026-12-06 G2 の5回目: 略名称が親科目のまま保存されたのに、正式名称だけ見て PASS になった）
        saved_abbreviation = after_accounts[code].abbreviation.replace(" ", "").replace("\u3000", "")
        if saved_abbreviation != request.saved_short_name:
            problems.append(
                f"科目「{request.saved_name}」（{code}）の略名称が「{saved_abbreviation}」です（予定は「{request.saved_short_name}」）"
            )
        # 親科目から引き継ぐ値（課区・税区・入力方法・固変・比率・説明など、PDF に印字されるもの）が親と同じこと
        parent = after_accounts.get(request.parent_code)
        if parent is None:
            problems.append(f"科目「{request.saved_name}」の親科目 {request.parent_code} が、追加後の一覧にありません")
        elif after_accounts[code].setting_text != parent.setting_text:
            problems.append(
                f"科目「{request.saved_name}」（{code}）の課区・入力方法などの印字が、親科目 {request.parent_code} と違います"
                f"（追加: 「{after_accounts[code].setting_text}」／親: 「{parent.setting_text}」）"
            )
        matched.append((code, request.saved_name))
    for name, code in names_added.items():
        problems.append(f"予定にない科目「{name}」（{code}）が追加されています")
    for request in subaccounts:
        key = (request.parent_code, request.saved_code)
        if key not in added_subs:
            problems.append(f"補助「{request.parent_name}／{request.saved_name}」（{request.saved_code}）が追加されていません")
            continue
        added_subs.discard(key)
        if after_subs[key].name != request.saved_name:
            problems.append(
                f"補助 {request.parent_code}-{request.saved_code} の名前が「{after_subs[key].name}」です（予定は「{request.saved_name}」）"
            )
    for parent, code in sorted(added_subs):
        problems.append(f"予定にない補助 {parent}-{code} が追加されています")
    notes = (*(() if printed_after else ("注意: 課区・入力方法などの印字が読めなかったので、親科目から引き継いだ値は照合していません。",)),
             *hidden_notes)
    return RegistrationCheck(not problems, tuple(problems), tuple(matched), len(subaccounts) if not problems else 0, notes)


# ---------------------------------------------------------------- 科目対応シートから予定表を作る

PLAN_HEADER = ("種類", "親科目コード", "親科目名", "名前", "略名称", "補助コード")


@dataclass(frozen=True)
class DraftPlan:
    accounts: tuple[AccountRequest, ...]
    subaccounts: tuple[SubaccountRequest, ...]
    problems: tuple[str, ...]  # 人が予定表を直す必要があるもの（親科目が決まらない など）

    def render(self) -> str:
        import csv
        import io

        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\r\n")  # 名前に「,」や「"」があっても列がずれない
        writer.writerow(PLAN_HEADER)
        for item in self.accounts:
            writer.writerow(("科目", item.parent_code, item.parent_name, item.name, item.short_name, ""))
        for item in self.subaccounts:
            writer.writerow(("補助", item.parent_code, item.parent_name, item.name, "", str(int(item.code))))
        return buffer.getvalue()


def parse_plan(text: str) -> tuple[list[AccountRequest], list[SubaccountRequest]]:
    """予定表（CSV の文字列）を読む。形が違えば ValueError（何も推測しない）。"""
    import csv
    import io

    rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
    if not rows or tuple(cell.strip() for cell in rows[0]) != PLAN_HEADER:
        raise ValueError("予定表の1行目は「" + ",".join(PLAN_HEADER) + "」にしてください")
    accounts: list[AccountRequest] = []
    subs: list[SubaccountRequest] = []
    for number, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        if len(row) != len(PLAN_HEADER):
            raise ValueError(f"予定表の{number}行目: 列の数が違います")
        kind, parent_code, parent_name, name, short, sub_code = (cell.strip() for cell in row)
        if kind == "科目":
            accounts.append(AccountRequest(parent_code, parent_name, name, short))
        elif kind == "補助":
            subs.append(SubaccountRequest(parent_code, parent_name, sub_code, name))
        else:
            raise ValueError(f"予定表の{number}行目: 種類は「科目」か「補助」にしてください")
    return accounts, subs


def draft_plan_from_sheet(sheet_text: str, before: JdlMasterObservation, *, target: str = "JDL") -> DraftPlan:
    """科目対応シートで確定した対応先のうち、JDL にまだ無いものを予定表の下書きにする。

    - 科目: 「新規作成を許可」が「はい」の行だけ。親科目は候補1（JDL に同じ名前の科目が1つだけあるとき）。
      決まらないときは親科目を空にして、problems に載せる（推測で決めない）。
    - 補助: 確定する科目が JDL にあり、確定する補助科目がその科目の下に無いとき。コードは空いている番号の続き。
    """
    import csv
    import io

    from accounting_converter.application.freee_target import _check_header, fit_row

    reader = csv.reader(io.StringIO(sheet_text.lstrip("﻿")))
    header = _check_header(next(reader, None), target)
    by_name: dict[str, list[str]] = {}
    for item in before.printed_accounts:
        by_name.setdefault(item.name, []).append(item.code)
    sub_codes: dict[str, set[int]] = {}
    sub_names: set[tuple[str, str]] = set()
    for item in before.subaccounts:
        sub_codes.setdefault(item.parent_account_code, set()).add(int(item.code))
        sub_names.add((item.parent_account_code, item.name))
    accounts: list[AccountRequest] = []
    subs: list[SubaccountRequest] = []
    problems: list[str] = []
    planned_accounts: set[str] = set()
    for number, row in enumerate(reader, start=2):
        row = fit_row(row, header)
        if len(row) != len(header) or not row[9].strip():
            continue
        target_name, target_sub, allow_new = row[9].strip(), row[10].strip(), row[11].strip()
        codes = by_name.get(jdl_saved_name(target_name)) or by_name.get(target_name)
        if not codes:
            if allow_new != "はい" or target_name in planned_accounts:
                continue
            planned_accounts.add(target_name)
            parent_codes = by_name.get(row[3].strip(), [])
            if len(parent_codes) == 1:
                accounts.append(AccountRequest(parent_codes[0], row[3].strip(), target_name))
            else:
                accounts.append(AccountRequest("", "", target_name))
                problems.append(
                    f"{number}行目「{target_name}」: 親にする科目が決まりません。予定表の親科目コード・親科目名を記入してください"
                )
            continue
        if not target_sub:
            continue
        if len(codes) != 1:
            problems.append(f"{number}行目「{target_name}」: JDL に同じ名前の科目が複数あります。予定表で親科目コードを確認してください")
            continue
        parent = codes[0]
        if (parent, target_sub) in sub_names:
            continue
        used = sub_codes.setdefault(parent, set())
        code = max(used, default=0) + 1
        used.add(code)
        sub_names.add((parent, target_sub))
        subs.append(SubaccountRequest(parent, target_name, str(code), target_sub))
    return DraftPlan(tuple(accounts), tuple(subs), tuple(problems))
