"""今月の取込の「質問カード」: 止まりを1問ずつの問いにする（表示だけ。判定・保存・出力は今の口をそのまま使う）.

疑似体験（2026-12-10）とReoの指摘: 答える場所が①②③・タブ・別の窓に散り、「何を選べば通るか」が書いていない。
ここでは今の review（科目）と tax_review（税区分）から、所長が答える問いを順に並べる。

全体レビューの条件（2026-12-10）:
- 名前が同じ科目を1枚にまとめるのは、名前が1つの JDL 科目に完全に一致する行だけ（前回の対応先・JDLに同名が
  複数ある科目・補助は入れない）。各行にコードと名前、ボタンには件数。
- 税区分: JDL で往復して確かめた対応（evidence あり）だけは1枚にまとめてよい（各行に MF → JDL と件数、
  ボタンに件数。全体レビュー 2026-12-10 夜）。確かめていないもの・判断が要るものは1種類ずつ。
- 補助科目・摘要もカードで1つずつ聞く（12/19 パイロット: 古い確認画面に送られて行き止まりになった）。
  補助は「JDL の補助に合わせる／補助なしで入れる（JDL の親科目に補助がないときだけ）／JDL に補助を足す（手順書）」。
  親科目を答える前の補助は聞かない（親科目のカードが先に出る）。
- それでもカードにできない確認だけ、今の確認画面を開く1問にする（黙って飛ばさない。開発用の言葉は出さない）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

NEW_ACCOUNT = "NEW_ACCOUNT"
SAME_NAME = "SAME_NAME"
TAX = "TAX"
TAX_VERIFIED = "TAX_VERIFIED"
TAX_CONTEXT = "TAX_CONTEXT"
OTHER_SCREEN = "OTHER_SCREEN"
SUBACCOUNT = "SUBACCOUNT"
DESCRIPTION = "DESCRIPTION"
PARENT_ONLY = "__PARENT_ONLY_CONFIRMED__"     # application.company_mapping_update.PARENT_ONLY_SELECTION と同じ値

NAME_MATCH_KINDS = frozenset({"NAME", "FORMAL_NAME"})


@dataclass(frozen=True)
class Choice:
    target: str            # 保存にそのまま渡す値（JDL 科目のキー）
    label: str             # 画面の文字
    note: str = ""         # 「名前が近い候補」など


@dataclass(frozen=True)
class Question:
    kind: str
    title: str
    detail: str = ""
    keys: tuple[str, ...] = ()            # apply にそのまま渡す key（SAME_NAME は複数）
    choices: tuple[Choice, ...] = ()      # NEW_ACCOUNT: 先頭が推奨（ないこともある）
    all_targets: tuple[Choice, ...] = ()  # 「ほかの科目から探す」
    rows: tuple[tuple[str, str, str, int], ...] = ()   # SAME_NAME: (key, MF の科目, JDL の科目, 仕訳数)
    source_value: str = ""                # TAX: MF の税区分名
    verified: bool = False                # TAX: JDL で往復して確かめた対応か
    journals: int = 0
    initial_tab: str | None = None        # OTHER_SCREEN: 今の確認画面のどのタブを開くか
    parent_account: str = ""              # SUBACCOUNT: MF の親科目
    parent_target: str = ""               # SUBACCOUNT: 確認済みの JDL の親科目
    parent_has_subs: bool = True          # SUBACCOUNT: JDL の親科目にもう補助があるか（ないと、足すと今までの仕訳が補助へ移る）
    default_sub: bool = False             # SUBACCOUNT: MF で補助なしの仕訳（JDL の親科目に補助があるので、どれかを選ぶ）
    suggestion: str = ""                  # DESCRIPTION: 直した摘要の案（人が確かめて直す。自動では保存しない）


@dataclass(frozen=True)
class QuestionPlan:
    questions: tuple[Question, ...]
    blocked_tax: tuple[str, ...] = field(default_factory=tuple)   # このアプリでまだ書けない税区分


def _label(target: str, labeler) -> str:
    return labeler(target) if labeler else target


def build_questions(review, tax_review=None, *, tax_context_pending: bool = False, labeler=None,
                    declined: frozenset[str] = frozenset()) -> QuestionPlan:
    """今の review / tax_review から、答える順に問いを並べる（読むだけ）.

    並び: JDLの税の設定（初回）→ 新しい科目（1つずつ）→ 名前が同じ科目（まとめて1問）→ 補助・摘要（今の画面）
    → 税区分（確かめたものは一覧1枚、ほかは1種類ずつ）。
    declined: 一覧でチェックを外した key（科目）や税区分名。一覧には戻さず、1つずつの問いにする。"""
    questions: list[Question] = []
    if tax_context_pending:
        questions.append(Question(
            TAX_CONTEXT, "この顧問先の JDL の税の設定を選んでください",
            "JDL の「会社情報」の画面を見ながら、課税方式・税込/税抜・端数処理を1つずつ選びます（初回だけ）。"))
    same_rows: list[tuple[str, str, str, int]] = []
    others = 0
    subs: list[Question] = []
    for item in getattr(review, "items", ()):
        if item.already_confirmed:
            continue
        if item.mapping_type in ("SUBACCOUNT", "DEFAULT_SUBACCOUNT"):
            question = _subaccount_question(item)
            if question is not None:
                subs.append(question)
            continue
        if item.mapping_type != "ACCOUNT":
            others += 1
            continue
        exact = item.exact_candidate
        if (exact and exact in item.available_targets
                and getattr(item, "recommendation_kind", "") in NAME_MATCH_KINDS
                and not getattr(item, "duplicate_name_in_jdl", False)
                and item.key not in declined):
            same_rows.append((item.key, item.source_value, _label(exact, labeler), item.affected_journal_count))
            continue
        choices: list[Choice] = []
        if exact and exact in item.available_targets:
            note = ("前回の対応先（確かめてください）" if getattr(item, "recommendation_kind", "") not in NAME_MATCH_KINDS
                    else item.recommended_reason or "名前が同じ（JDL に同じ名前が複数あるため、コードを見てください）")
            choices.append(Choice(exact, _label(exact, labeler), note))
        for candidate in getattr(item, "candidates", ()):
            if candidate.name in item.available_targets and all(c.target != candidate.name for c in choices):
                note = candidate.label + (f"・注意: {candidate.warning}" if candidate.warning else "")
                choices.append(Choice(candidate.name, _label(candidate.name, labeler), note))
            if len(choices) >= 3:
                break
        questions.append(Question(
            NEW_ACCOUNT, f"MF の「{item.source_value}」は、JDL のどの科目で入れますか？",
            item.blocker_reason or "",
            keys=(item.key,), choices=tuple(choices),
            all_targets=tuple(Choice(t, _label(t, labeler)) for t in item.available_targets),
            journals=item.affected_journal_count))
    if same_rows:
        questions.append(Question(
            SAME_NAME, f"この {len(same_rows)}科目は、JDL の同じ名前の科目で入れてよいですか？",
            "コードを見て、違うものだけチェックを外してください。外した科目は、あとで1つずつお聞きします。",
            keys=tuple(row[0] for row in same_rows), rows=tuple(same_rows),
            journals=sum(row[3] for row in same_rows)))
    questions.extend(subs)
    for item in getattr(review, "descriptions", ()):
        questions.append(_description_question(item))
    if others:
        questions.append(Question(
            OTHER_SCREEN, f"この画面では答えられない確認が {others}件あります",
            "確認の画面を開きます。そこで選んで「保存」を押してください。閉じるときに保存していないと、"
            "保存するかをお聞きします。",
            initial_tab=None))
    blocked: list[str] = []
    verified_rows: list[tuple[str, str, str, int]] = []
    single: list[Question] = []
    for item in getattr(tax_review, "items", ()) if tax_review is not None else ():
        if not item.human_confirmable:
            blocked.append(item.source_value)
            continue
        if item.evidence_id and item.source_value not in declined:
            verified_rows.append((item.source_value, item.source_value, item.target_display, item.affected_row_count))
            continue
        single.append(Question(
            TAX, f"MF の「{item.source_value}」は、JDL では「{item.target_display}」として入れます。よいですか？",
            ("一覧でチェックを外した税区分です。この入れ方でよいか、税理士が決めてください。" if item.evidence_id else
             "この入れ方は、まだ JDL で取り込んで確かめていません。税理士が決めてください。"),
            source_value=item.source_value, verified=bool(item.evidence_id), journals=item.affected_row_count))
    if verified_rows:
        questions.append(Question(
            TAX_VERIFIED, f"この {len(verified_rows)}種類の税区分は、JDL で確かめた入れ方で入れてよいですか？",
            "どれも、JDL で取り込んで確かめた入れ方です。違うと思うものだけチェックを外してください"
            "（外したものは、あとで1つずつお聞きします）。決めるのは税理士です。",
            keys=tuple(row[0] for row in verified_rows), rows=tuple(verified_rows), verified=True,
            journals=sum(row[3] for row in verified_rows)))
    questions.extend(single)
    return QuestionPlan(tuple(questions), tuple(blocked))


def _subaccount_question(item) -> Question | None:
    """補助科目の1問. 親科目をまだ答えていないときは聞かない（親科目のカードが先）."""
    parent_target = getattr(item, "confirmed_parent_target", None)
    if not parent_target:
        return None
    default = item.mapping_type == "DEFAULT_SUBACCOUNT"
    targets = tuple(item.subaccount_targets_for(parent_target))
    choices: list[Choice] = []
    if not default and item.exact_candidate and item.exact_candidate in targets:
        choices.append(Choice(item.exact_candidate, item.exact_candidate, "名前が同じ（確かめてください）"))
    for candidate in item.ranked_subaccount_targets_for(parent_target):
        if all(c.target != candidate.target_name for c in choices):
            note = candidate.reason if candidate.priority < 4 else ""
            choices.append(Choice(candidate.target_name, candidate.target_name, note))
    if not default and item.allows_parent_only_for(parent_target):
        choices.append(Choice(PARENT_ONLY, "補助なしで、親科目だけで入れる",
                              "JDL の「" + parent_target + "」には補助がありません。補助ごとの区別は JDL に残りません"))
    parent = item.parent_account or ""
    if default:
        title = (f"MF で補助のない「{parent}」の仕訳は、JDL の「{parent_target}」のどの補助で入れますか？")
        detail = ("JDL の「" + parent_target + "」には補助があるため、補助なしでは入れられません。"
                  "どれか1つを選ぶと、この顧問先に覚えます。")
    else:
        title = f"MF の「{parent}」の補助「{item.source_value}」は、JDL のどの補助で入れますか？"
        detail = (f"JDL の親科目は「{parent_target}」です。"
                  + ("JDL に同じ補助がないときは、下の「JDL に補助を足す」で手順書を作れます。" if targets else
                     "JDL のこの科目には、まだ補助がありません。"))
    return Question(
        SUBACCOUNT, title, detail, keys=(item.key,), choices=tuple(choices),
        source_value=item.source_value, journals=item.affected_journal_count,
        parent_account=parent, parent_target=parent_target, parent_has_subs=bool(targets), default_sub=default)


def _description_question(item) -> Question:
    """摘要の1問: JDL でそのまま残せない摘要（長い・改行・JDL で化ける文字）を、人が直す."""
    from accounting_converter.application.moneyforward_description_replacement import (
        description_issues, description_replacement_candidate,
    )

    issues = "・".join(description_issues(item.current_description)) or "JDL でそのまま残せません"
    candidate = description_replacement_candidate(item.current_description)
    return Question(
        DESCRIPTION, "この摘要は JDL にそのまま入りません。JDL に入れる摘要を確かめてください",
        f"理由: {issues}。直した摘要は、この顧問先に覚えます（同じ摘要は来月から聞きません）。",
        keys=(item.key,), source_value=item.current_description, journals=item.affected_journal_count,
        suggestion=candidate.value if candidate is not None else "")


def plain_stop_reason(reason: str) -> str:
    """止まりの理由を画面に出すときの言葉: 「お問い合わせ窓口に…」は外す（先生がやることは別に書く）."""
    text = (reason or "").strip()
    for tail in ("お問い合わせ窓口にご連絡ください。", "お問い合わせ窓口にご連絡ください"):
        if text.endswith(tail):
            text = text[: -len(tail)].rstrip()
    return text or "理由を読み取れませんでした"


def progress_text(index: int, total: int, journals: int | None) -> str:
    """見出し: いま何問目か・あと何問か。作れる仕訳の数は、答えている途中では約束しない
    （科目や税区分を答えると、まだ作れない形の仕訳が見えてくることがあるため。数は点検の結果と「作る」で出す）."""
    head = f"質問 {index + 1} / {total}（あと {total - index}問）"
    if journals:
        return f"{head}　・　このファイル: {journals:,}仕訳"
    return head


def make_title(client: str, first: str | None, last: str | None, journals: int) -> str:
    """「作る」カードの見出し: 顧問先・対象の期間・件数を大きく（全体レビューの条件1）."""
    period = f"{first}〜{last}" if first and last and first != last else (first or "")
    parts = [part for part in (client, period, f"{journals:,}仕訳") if part]
    return " ・ ".join(parts) + " の JDL 取込ファイルを作ります"


# ---------------------------------------------------------------------------------------------- freee・弥生 Next → JDL
# 同じ質問カードの窓（QuestionFlowDialog）で、問いの作り元だけを変える（デザイナー・製品化 2026-12-11）。
# 判定と書き出しは application.journal_conversion のまま。税区分のカードはない（JDL で往復して確かめた対応しか書かず、
# 確かめていないものは「このアプリではまだ作れない仕訳」に入るため）。
SOURCE_SOFTWARE = "SOURCE_SOFTWARE"          # 弥生: このファイルは弥生会計 Next の書き出しか（事実の確認）
DESCRIPTION_OPTION = "DESCRIPTION_OPTION"    # freee: 取引先名・取引内容を摘要に入れるか
DROP_MANAGEMENT_NO = "DROP_MANAGEMENT_NO"    # freee: 管理番号を外して作るか
INDIVIDUAL_METHOD = "INDIVIDUAL_METHOD"      # 個別対応方式: 元の会社も個別対応方式か（税の判断。推奨なし）

KIND_TEXT = {
    NEW_ACCOUNT: "新しい科目（JDL にまだ対応がありません）",
    SAME_NAME: "名前が同じ科目",
    TAX: "税理士の判断（1種類ずつお聞きします）",
    TAX_VERIFIED: "税区分（JDL で確かめた入れ方）",
    TAX_CONTEXT: "JDL の税の設定（初回だけ）",
    OTHER_SCREEN: "そのほかの確認",
    SUBACCOUNT: "補助科目",
    DESCRIPTION: "摘要",
    SOURCE_SOFTWARE: "元のファイル（初回だけ）",
    DESCRIPTION_OPTION: "摘要（初回だけ）",
    DROP_MANAGEMENT_NO: "管理番号（初回だけ）",
    INDIVIDUAL_METHOD: "税理士の判断（初回だけ）",
}


def build_conversion_questions(rows, setup, *, source: str, answers, facts, labeler=None,
                               declined: frozenset[str] = frozenset()) -> QuestionPlan:
    """freee・弥生 Next → JDL の問い（読むだけ）.

    rows: client_conversion.sheet_rows（前回の対応を引き継いだシートの行）。setup: ClientJdlSetup。
    answers: ClientAnswers（顧問先に覚えた答え。覚えたものは聞かない）。facts: FileFacts（このファイルに要るときだけ聞く）。
    並び: 元のファイル（弥生）→ 摘要・管理番号（freee）→ 個別対応方式 → 新しい科目（1つずつ）→ 名前が同じ科目（1枚）."""
    name = {"freee": "freee", "yayoi_next": "弥生"}.get(source, source)
    questions: list[Question] = []
    if source == "yayoi_next" and answers.from_yayoi_next is None:
        questions.append(Question(
            SOURCE_SOFTWARE, "このファイルは、弥生会計 Next の「エクスポート」で書き出したものですか？",
            "弥生会計 Next（クラウド）で確かめた形だけを読みます。デスクトップ版の弥生会計から書き出したファイルは、"
            "まだ確かめていないため作れません。この顧問先に覚えます。"))
    if source == "freee" and facts.has_descriptions and answers.carry_description is None:
        questions.append(Question(
            DESCRIPTION_OPTION, "freee の「取引先」と「取引内容」を、JDL の摘要に入れますか？",
            "JDL には取引先の欄がないので、摘要の後ろにつなぎます。\n"
            "例: 入れると「事務用品 / 取引先:架空文具」。この顧問先に覚えます。"))
    if source == "freee" and facts.has_reference_numbers and answers.drop_reference is None:
        questions.append(Question(
            DROP_MANAGEMENT_NO, "freee の「管理番号」を外して作りますか？",
            "JDL には管理番号の欄がありません。外した番号は、取込ファイルの横に一覧で残します。\n"
            "この顧問先に覚えます。"))
    if setup.individual and not answers.individual_confirmed:
        questions.append(Question(
            INDIVIDUAL_METHOD, f"{name} の会社も、個別対応方式で用途区分を付けていますか？",
            f"JDL のこの顧問先は個別対応方式です。{name} の税区分の用途（課税売上対応・共通対応・非課税売上対応）を、"
            "そのまま JDL の「仕　入」「仕共通」「仕非売」で書きます。自動では振り分けません。決めるのは税理士です。"))
    same_rows: list[tuple[str, str, str, int]] = []
    choosable = set(setup.choosable)
    for row in rows:
        if row.target:
            continue
        key = str(row.index)
        exact = setup.same_name_target(row.source) if not row.source_sub and not row.display_name else None
        if exact and key not in declined:
            same_rows.append((key, row.label, _label(exact, labeler), row.journals))
            continue
        choices: list[Choice] = []
        if exact:
            choices.append(Choice(exact, _label(exact, labeler), "名前が同じ"))
        for target, basis in row.candidates:
            if target in choosable and all(c.target != target for c in choices):
                choices.append(Choice(target, _label(target, labeler), basis))
            if len(choices) >= 3:
                break
        detail = (f"{name} の決算書表示名は「{row.display_name}」です（参考）。" if row.display_name else "")
        questions.append(Question(
            NEW_ACCOUNT, f"{name} の「{row.label}」は、JDL のどの科目で入れますか？", detail,
            keys=(key,), choices=tuple(choices),
            all_targets=tuple(Choice(t, _label(t, labeler)) for t in setup.choosable),
            journals=row.journals))
    if same_rows:
        questions.append(Question(
            SAME_NAME, f"この {len(same_rows)}科目は、JDL の同じ名前の科目で入れてよいですか？",
            "コードを見て、違うものだけチェックを外してください。外した科目は、あとで1つずつお聞きします。",
            keys=tuple(row[0] for row in same_rows), rows=tuple(same_rows),
            journals=sum(row[3] for row in same_rows)))
    return QuestionPlan(tuple(questions))


def option_lines(source: str, answers, facts) -> tuple[tuple[str, str], ...]:
    """作るカードに出す、覚えた答え（2か月目からは聞かずに、ここから変えられるようにする）. (文, 答えの名前)."""
    lines = []
    if source == "yayoi_next" and answers.from_yayoi_next:
        lines.append(("元のファイル: 弥生会計 Next から書き出したファイル（前回の答え）", "from_yayoi_next"))
    if source == "freee" and facts.has_descriptions and answers.carry_description is not None:
        lines.append(("摘要: " + ("取引先・取引内容を入れる" if answers.carry_description else "取引先・取引内容は入れない")
                      + "（前回どおり）", "carry_description"))
    if source == "freee" and facts.has_reference_numbers and answers.drop_reference is not None:
        lines.append(("管理番号: " + ("外す（外した番号は一覧に残す）" if answers.drop_reference else "外さない") + "（前回どおり）",
                      "drop_reference"))
    return tuple(lines)
