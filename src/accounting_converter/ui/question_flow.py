"""今月の取込の「質問カード」: 止まりを1問ずつの問いにする（表示だけ。判定・保存・出力は今の口をそのまま使う）.

疑似体験（2026-12-10）とReoの指摘: 答える場所が①②③・タブ・別の窓に散り、「何を選べば通るか」が書いていない。
ここでは今の review（科目）と tax_review（税区分）から、所長が答える問いを順に並べる。

全体レビューの条件（2026-12-10）:
- 名前が同じ科目を1枚にまとめるのは、名前が1つの JDL 科目に完全に一致する行だけ（前回の対応先・JDLに同名が
  複数ある科目・補助は入れない）。各行にコードと名前、ボタンには件数。
- 税区分: JDL で往復して確かめた対応（evidence あり）だけは1枚にまとめてよい（各行に MF → JDL と件数、
  ボタンに件数。全体レビュー 2026-12-10 夜）。確かめていないもの・判断が要るものは1種類ずつ。
- 補助科目・摘要など、カードにまだしていない確認は、今の確認画面を開く1問にする（黙って飛ばさない）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

NEW_ACCOUNT = "NEW_ACCOUNT"
SAME_NAME = "SAME_NAME"
TAX = "TAX"
TAX_VERIFIED = "TAX_VERIFIED"
TAX_CONTEXT = "TAX_CONTEXT"
OTHER_SCREEN = "OTHER_SCREEN"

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
    for item in getattr(review, "items", ()):
        if item.already_confirmed:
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
    if others or getattr(review, "descriptions", ()):
        questions.append(Question(
            OTHER_SCREEN, "補助科目・摘要の確認があります",
            "この確認はまだカードにしていません。今の確認画面を開くので、そこで選んで保存してください。",
            initial_tab="subaccounts" if others else "descriptions"))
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
