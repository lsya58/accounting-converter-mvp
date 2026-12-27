"""ホーム画面の表示内容 (Phase 3A). Pure data: no Qt, no I/O, no decision of its own.

Everything shown comes from AppState (the existing pre-run check) and, for Yayoi, from the read-only
controller.home_yayoi_overview (the production diagnosis, the approval ledger, the READY-only run and its tracker).
Rules:
- the migration is "完了" only when an existing tracker's final reconciliation says MIGRATION_COMPLETE; anything
  else (no output, no tracker, a rejected output, an unreadable tracker) is "未完了" with the reason;
- Yayoi-only functions (税理士の判断・未移行の管理・READY-only) are shown as 対象外 for other formats;
- a count that is not known is "—" with the reason, never a guess; numbers keep every digit (桁区切りのみ).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from accounting_converter.ui.view_models import AppState, RecognizedFormat

# Navigation keys (also the page order and the Ctrl+1..6 shortcuts).
NAV_HOME, NAV_IMPORT, NAV_DIAGNOSIS, NAV_REVIEW, NAV_OUTPUT, NAV_SETTINGS = (
    "home", "import", "diagnosis", "review", "output", "settings")
# 2026-12-08 (UI/UX renewal plan B, docs/development/ui_ux_plan_b_20261208.md): the menu follows the order of the
# work and uses the words of the LP's 「利用の流れ」 (① ファイルを入れる → ② 科目を合わせる → ③ 取込ファイルを作る).
NAV_ITEMS = (     # 2026-12-11 R1: ふだん使うのは上の2つ。①②③と点検は「詳しい画面」（質問カードで済まないとき）
    (NAV_HOME, "今月の取込"), (NAV_SETTINGS, "顧問先"), (NAV_IMPORT, "① ファイルを入れる"),
    (NAV_REVIEW, "② 科目を合わせる"), (NAV_OUTPUT, "③ 取込ファイルを作る"), (NAV_DIAGNOSIS, "詳しい点検"),
)
# The compact navigation (narrow windows): a symbol and a short name per page. The full name is always the
# accessible name and the tooltip; the symbol alone never carries the meaning.
NAV_COMPACT = {
    NAV_HOME: ("⌂", "今月"), NAV_IMPORT: ("①", "入れる"), NAV_DIAGNOSIS: ("✓", "点検"),
    NAV_REVIEW: ("②", "合わせる"), NAV_OUTPUT: ("③", "作る"), NAV_SETTINGS: ("≡", "顧問先"),
}
NAV_SECTIONS = {NAV_IMPORT: "詳しい画面"}   # この項目の上に出す見出し（押せない）
NAV_PENDING_MARK = "●要対応"   # compact: something on the page waits (the counts are in the tooltip / reader)

FORMAT_LABELS = {
    RecognizedFormat.MONEYFORWARD: "Money Forward",
    RecognizedFormat.YAYOI: "弥生会計",
    RecognizedFormat.JDL: "JDL（JDL→JDL移行）",
    RecognizedFormat.UNKNOWN: "認識できない形式",
}


@dataclass(frozen=True)
class Metric:
    label: str
    value: str
    hint: str = ""
    tone: str = "neutral"       # ready / block / pending / neutral (components.MetricCard)


@dataclass(frozen=True)
class WorkStep:
    """One of the three steps at the top of 今月の取込. status: done / now / todo. Display only."""
    number: int
    label: str
    hint: str
    status: str


STEP_LABELS = ("ファイルを入れる", "科目を合わせる", "JDLに取り込むファイルを作る")


CLIENT_MONTH = "client_month"      # 顧問先が1件だけで、まだ選んでいない: その顧問先の「今月分を取り込む」と同じ
CLIENT_LIST = "client_list"        # 顧問先が2件以上で、まだ選んでいない: 一覧の最初の「今月分を取り込む」へ


@dataclass(frozen=True)
class NextAction:
    text: str
    target: str | None = None   # a NAV_* key, or None when there is nothing to open
    button: str = ""            # the button text: says where it goes and why (unique on the page)
    priority: int = 9           # 1 = do first (see PRIORITY_LABELS)


# Why one thing comes before another: nothing can be judged before the input exists; saved settings change the
# diagnosis; the BLOCK reasons decide who acts; the accountant's decisions change READY; output comes last.
PRIORITY_LABELS = {
    1: "準備", 2: "設定の確認（変換前に必須）", 3: "変換できない仕訳の理由", 4: "税理士の判断",
    5: "出力", 6: "未移行の管理", 9: "",
}


@dataclass(frozen=True)
class HomePresentation:
    company_lines: tuple[str, ...]
    metrics: tuple[Metric, ...]
    migration: Metric
    next_actions: tuple[NextAction, ...]
    message: tuple[str, str] | None = None   # (level, text) for components.MessageBar
    yayoi: bool = False
    format_key: str = "NONE"
    # 要確認: two different things with different units. They may overlap (a journal can wait for both), so they are
    # never added together.
    review_settings: int = 0                 # settings waiting for a confirmation (件: 科目・補助・税区分の設定の数)
    review_journals: int | None = None       # journals needing the tax accountant's decision (仕訳); None = unknown
    review_breakdown: tuple[tuple[str, int], ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)
    steps: tuple[WorkStep, ...] = ()
    headline: str = ""


def _n(value: int) -> str:
    return f"{value:,}"


def selected_company(state: AppState):
    return next((c for c in state.companies if c.company_setting_id == state.selected_company_setting_id), None)


def source_format(state: AppState) -> RecognizedFormat:
    recognition = state.file_recognition
    return recognition.format if recognition is not None else RecognizedFormat.NONE


def is_yayoi(state: AppState) -> bool:
    return (source_format(state) is RecognizedFormat.YAYOI and state.selected_file is not None
            and state.selected_company_setting_id is not None)


def is_moneyforward(state: AppState) -> bool:
    return (source_format(state) is RecognizedFormat.MONEYFORWARD and state.selected_file is not None
            and state.selected_company_setting_id is not None)


def company_lines(state: AppState, tax_context_text: str) -> tuple[str, ...]:
    company = selected_company(state)
    recognition = state.file_recognition
    period = ("—（仕訳データ未選択）" if recognition is None else
              f"{recognition.period_start} 〜 {recognition.period_end}"
              if recognition.period_start and recognition.period_end else "—（読み取れませんでした）")
    return (
        f"会社: {company.display_name if company else '未選択'}",
        f"会社設定の入力元: {company.source_label if company else '—'}"
        + (f"（{company.status_label}）" if company and company.status_label else ""),
        f"仕訳データ: {state.selected_file.name if state.selected_file else '未選択'}",
        f"入力形式: {FORMAT_LABELS.get(source_format(state), '—')}",
        f"会計期間（仕訳データの日付範囲）: {period}",
        f"JDL環境: {state.jdl_environment_label}",
        f"JDLの設定: {state.jdl_master_state}（科目一覧の最終更新日: {state.jdl_master_updated_at or '未確認'}）",
        tax_context_text,
    )


def pending_breakdown(state: AppState) -> tuple[tuple[str, int], ...]:
    """Settings waiting for a confirmation, by kind (unit: 件 = settings, not journals). Zero kinds are left out."""
    queue = state.review_work_queue
    return tuple((label, count) for label, count in (
        ("科目", state.pending_account_confirmations),
        ("補助科目", state.pending_subaccount_confirmations),
        ("税区分", state.pending_tax_confirmations),
    ) if count)


def partial_output(state: AppState):
    """いまの元ファイルで「外して残りだけで作る」を済ませていれば、その結果（表示だけ）."""
    partial = state.partial_output
    if partial is None or partial[0] != state.selected_file:
        return None
    return partial[1]


def blocked_journals(state: AppState) -> tuple[int, str]:
    """このアプリでは作れないもの（だれにも答えられない止まり）の (数, 単位).

    「あと N 件決めてください」には入れない（疑似体験 2026-12-10: 入れると ② で決められず、ぐるぐる回る）。
    一覧があれば仕訳の数。一覧がまだなく、確かめていない税区分だけ分かっているときは、その種類の数."""
    stops = state.month_stops
    if stops is not None and getattr(stops, "source", None) != state.selected_file:
        stops = None                 # 別のファイルの一覧は使わない
    if stops is not None and getattr(stops, "rows", ()):
        return stops.journal_count, "仕訳"
    queue = state.review_work_queue
    if queue is not None and queue.tax_evidence_settings and stops is None:
        return queue.tax_evidence_settings, "種類（税区分）"
    return 0, ""


def pending_text(breakdown) -> str:
    return "・".join(f"{label} {_n(count)}件" for label, count in breakdown)


def review_nav_text(settings: int, journals: int | None) -> tuple[str, str]:
    """(navigation label, accessible / tooltip description). The two counts are shown with their units, never summed."""
    parts = []
    if settings:
        parts.append(f"設定{_n(settings)}件")
    if journals:
        parts.append(f"判断{_n(journals)}仕訳")
    label = "② 科目を合わせる" + ("\n" + "・".join(parts) if parts else "")
    description = ("対応の確認: " + (f"{_n(settings)}件（科目・補助・税区分の設定の数）" if settings else "なし")
                   + "。税理士の判断: " + (f"{_n(journals)}仕訳（仕訳の数）" if journals else
                                          "なし" if journals == 0 else "未診断")
                   + "。単位が違い、同じ仕訳が両方に関わることがあるため合計していません。")
    return label, description


def _migration(yayoi: dict | None) -> Metric:
    if yayoi is None:
        return Metric("移行全体", "未完了", "診断が終わるまで判定しません", "block")
    if yayoi.get("verdict") == "MIGRATION_COMPLETE":
        return Metric("移行全体", "完了", "管理表の最終判定が「移行完了」です", "ready")
    state = yayoi.get("run_state")
    reason = {
        None: ("変換できる仕訳だけの出力が見つかっていません" if not yayoi.get("runs_found")
               else "変換できる仕訳だけの出力が複数あります（未移行の管理で1つ選んでください）"),
        "NO_TRACKER": "変換できる仕訳だけの出力はあります（管理表は未作成）",
        "TRACKED": "管理表で管理中（最終判定は未完了）",
        "REJECTED": "変換できる仕訳だけの出力が検証に失敗しました",
        "TRACKER_MISMATCH": "管理表が出力と対応しません（使っていません）",
        "TRACKER_INVALID": "管理表を読めません",
    }.get(state, "状態を確認できません")
    if yayoi.get("blocked"):
        reason = f"未移行 {_n(yayoi['blocked'])}仕訳。" + reason
    unused = [run for run in yayoi.get("runs") or () if not run.get("usable")]
    if unused:
        reason += f"（旧い・使えない出力 {len(unused)}件は使いません）"
    return Metric("移行全体", "未完了", reason, "block")


RUN_COLUMNS = ("出力ファイル", "仕訳", "行", "作成日時", "出力のSHA-256", "現在の正式診断との照合", "実機での確認", "管理表")
RUN_STATE_TEXT = {
    "NO_TRACKER": "✓ 一致（検証PASS）", "TRACKED": "✓ 一致（検証PASS）",
    "TRACKER_MISMATCH": "✓ 一致（検証PASS）", "TRACKER_INVALID": "✓ 一致（検証PASS）",
    "OUTDATED": "‖ 旧い出力（現在の診断と不一致）・使いません", "REJECTED": "✕ 検証失敗・使いません",
    "NOT_THIS_SOURCE": "✕ この元データ・会社の出力ではありません",
}
TRACKER_TEXT = {"NO_TRACKER": "未作成", "TRACKED": "管理中", "TRACKER_MISMATCH": "対応しない管理表（使いません）",
                "TRACKER_INVALID": "読めません"}


def run_rows(yayoi: dict | None) -> tuple[tuple[str, ...], ...]:
    """One row per READY-only output found next to the source: identity (counts, time, SHA-256), the live check against
    the current diagnosis, and the recorded real-JDL result for exactly these bytes (run_history)."""
    from accounting_converter.ui.run_history import e2e_text

    rows = []
    for run in (yayoi or {}).get("runs") or ():
        counts = run.get("counts") or {}
        sha = run.get("output_sha256") or ""
        rows.append((
            run["file"],
            f"{counts['output_journals']:,}" if isinstance(counts.get("output_journals"), int) else "—",
            f"{counts['output_rows']:,}" if isinstance(counts.get("output_rows"), int) else "—",
            (run.get("created_at") or "—")[:19].replace("T", " "),
            sha[:12] + "…" if sha else "—",
            RUN_STATE_TEXT.get(run.get("state"), run.get("state") or "—"),
            ("" if run.get("usable") else "【参考・現在は使わない出力】") + e2e_text(tuple(run.get("history") or ())),
            TRACKER_TEXT.get(run.get("state"), "—"),
        ))
    return tuple(rows)


def run_cards(yayoi: dict | None) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """The same facts as run_rows, one card per output, in full (nothing elided): (title, lines)."""
    from accounting_converter.ui.run_history import kind_label

    cards = []
    for run, row in zip((yayoi or {}).get("runs") or (), run_rows(yayoi)):
        lines = [
            f"内容: {row[1]}仕訳・{row[2]}行　作成: {row[3]}",
            f"出力のSHA-256: {run.get('output_sha256') or '—'}",
            f"現在の正式診断との照合: {row[5]}",
            f"実機での確認: {row[6]}",
            f"管理表: {row[7]}",
        ]
        lines += [f"理由: {problem}" for problem in run.get("problems") or ()]
        lines += [f"記録（{r.recorded_on}・{kind_label(r.kind)} {r.verdict}）: {r.summary} 出典: {r.reference}"
                  f"　対象: 会社設定 {r.company_setting_id}・{r.source_period[0]}〜{r.source_period[1]}・"
                  f"行数 {dict(r.jdl_conditions).get('voucher_row_limit')}。docsの記録の転記であり、新しいEvidenceではありません。"
                  for r in run.get("history") or ()]
        cards.append((run["file"], tuple(lines)))
    return tuple(cards)


def build_home(state: AppState, *, tax_context_text: str | None = None,
               yayoi: dict | None = None, yayoi_busy: bool = False, yayoi_error: str | None = None) -> HomePresentation:
    """build_home_details plus the three work steps and the one-line headline of 今月の取込."""
    presentation = build_home_details(state, tax_context_text=tax_context_text, yayoi=yayoi, yayoi_busy=yayoi_busy,
                                      yayoi_error=yayoi_error)
    steps = work_steps(state, tax_context_text=tax_context_text, review_journals=presentation.review_journals)
    return replace(presentation, steps=steps, headline=headline(steps, presentation))


def work_steps(state: AppState, *, tax_context_text: str | None = None,
               review_journals: int | None = 0) -> tuple[WorkStep, ...]:
    """Where the work is, from the existing state only (no judgment of its own: the counts are the pre-run check's).

    ① done = a company and a recognised file; ② done = no setting waits for a confirmation, the JDL tax setting is
    not asked for and no journal waits for the tax accountant (review_journals == 0; None = not diagnosed yet, so
    never ✓: the tool does not move on silently); ③ done = the conversion result is successful. The first step that is not done is "now"."""
    company = selected_company(state)
    recognition = state.file_recognition
    fmt = source_format(state)
    pending = sum(count for _, count in pending_breakdown(state))
    tax_open = bool(company is not None and tax_context_text and "確認が必要" in tax_context_text)
    loaded = company is not None and state.selected_file is not None and fmt is not RecognizedFormat.UNKNOWN
    if loaded:
        count = recognition.journal_count if recognition and recognition.journal_count is not None else None
        hint1 = f"{_n(count)}仕訳を読み込みました" if count is not None else "読み込みました"
    elif company is None:
        hint1 = "顧問先を選ぶ（まだ保存しません）"
    else:
        hint1 = "仕訳のファイルを選ぶ（まだ保存しません）"
    matched = loaded and not pending and not tax_open and review_journals == 0
    if not loaded:
        hint2 = "ファイルを入れたあとに数えます"
    elif pending:
        hint2 = f"あと{_n(pending)}件"
    elif blocked_journals(state)[0] and not tax_open and review_journals == 0:
        hint2 = "決めることは終わりました"
    elif tax_open:
        hint2 = "JDLの税の設定を確かめてください"
    elif review_journals is None:
        hint2 = "点検の前です（件数はまだ分かりません）"
    elif review_journals:
        hint2 = f"税理士の判断があと{_n(review_journals)}仕訳"
    else:
        hint2 = "確認することはありません"
    result = state.result_presentation
    made = bool(matched and result is not None and result.successful)
    blocked, unit = blocked_journals(state)
    partial = partial_output(state)
    hint3 = ("作りました" if made else
             f"一部を作りました（手で入力 {_n(partial.excluded_journals)}仕訳）" if partial is not None else
             f"作れないもの {_n(blocked)}{unit}（一覧を見てください）" if blocked and matched else "保存先を選んで作ります")
    done = (loaded, matched, made)
    now = next((i for i, d in enumerate(done) if not d), None)
    return tuple(
        WorkStep(i + 1, STEP_LABELS[i], hint, "done" if done[i] else ("now" if i == now else "todo"))
        for i, hint in enumerate((hint1, hint2, hint3)))


def headline(steps: tuple[WorkStep, ...], presentation: HomePresentation) -> str:
    """One sentence: which step the work is at. It never says that a file can be made (the pre-run check says that)."""
    now = next((step for step in steps if step.status == "now"), None)
    if now is None:
        return "取込ファイルができました。取込前チェック表で件数を確かめてから、JDLで読み込んでください"
    if now.number == 1:
        return "顧問先と、今月の仕訳のファイルを選んでください"
    if now.number == 2:
        pending = presentation.review_settings
        if not pending and presentation.review_journals:
            return f"税理士の判断があと{_n(presentation.review_journals)}仕訳あります"
        if not pending and presentation.review_journals is None and "税設定" not in "".join(
                a.button for a in presentation.next_actions[:1]):
            return "点検の結果を待っています（まだ先へは進みません）"
        tax_first = bool(presentation.next_actions) and "税設定" in presentation.next_actions[0].button
        if pending and tax_first:
            return f"JDLの税の設定を確かめてから、科目などをあと{_n(pending)}件決めてください"
        return (f"顧問先の科目などを、あと{_n(pending)}件決めてください" if pending
                else "JDLの税の設定を確かめてください")
    # Whether the file can be made is said by the next action (the existing pre-run check), not here.
    if any(action.target == "manual_list" for action in presentation.next_actions):
        return "取込ファイルを作りました。外した仕訳は、一覧を見てJDLに手で入力してください"
    if any(action.target == "ready_only" for action in presentation.next_actions):
        return "作れない仕訳を外せば、残りでファイルを作れます"
    if any(action.target == "stops" for action in presentation.next_actions):
        return "このアプリでは作れない仕訳があります。一覧を見て、JDLに手で入力してください"
    return "取込ファイルを作る段階です"


def build_home_details(state: AppState, *, tax_context_text: str | None = None,
                       yayoi: dict | None = None, yayoi_busy: bool = False,
                       yayoi_error: str | None = None) -> HomePresentation:
    """What the home page shows for the current company / source. `yayoi` is controller.home_yayoi_overview().

    `tax_context_text`: the screen's JDL税設定 line. Only when it is given and says 確認が必要 does
    「次に必要な作業」 ask for it (None = not known here, shown as 確認が必要 but not asked)."""
    lines = company_lines(state, tax_context_text or "JDL税設定: 確認が必要です")
    company = selected_company(state)
    fmt = source_format(state)
    recognition = state.file_recognition
    total_text = _n(recognition.journal_count) if recognition and recognition.journal_count is not None else "—"
    breakdown = pending_breakdown(state)
    pending = sum(count for _, count in breakdown)
    actions: list[NextAction] = []
    message = None
    notes: list[str] = []
    review_journals: int | None = None

    if company is None and not state.companies:
        actions.append(NextAction("最初に、顧問先を登録します（名前・入力元・JDLの科目一覧PDF・JDLの税の設定を続けて選びます）。",
                                  "new_client", "新しい顧問先を登録する", 1))
    elif company is None and len(state.companies) == 1:
        # 下見（12/18）: 登録したあとも、いちばん大きいボタンが「新しい顧問先を登録する」のままだった
        only = state.companies[0]
        actions.append(NextAction(f"「{only.display_name}」の今月分のファイルを選んで取り込みます。",
                                  CLIENT_MONTH, f"{only.display_name} の今月分を取り込む", 1))
    elif company is None:
        actions.append(NextAction("下の顧問先の一覧で、取り込む顧問先の「今月分を取り込む」を押してください。"
                                  "初めての顧問先は「＋ 新しい顧問先を登録する」から。",
                                  CLIENT_LIST, "顧問先の一覧へ", 1))
    if state.selected_file is None:
        actions.append(NextAction("変換する仕訳データ（CSV / TXT）を選んでください。", "import", "① ファイルを入れる", 1))
        metrics = (
            Metric("元仕訳", "—", "仕訳データ未選択"),
            Metric("変換可能", "—", "仕訳データ未選択"),
            Metric("止まっている", "—", "仕訳データ未選択"),
            Metric("税理士の判断", "—", "仕訳データ未選択"),
            Metric("承認済み", "—", "仕訳データ未選択"),
        )
        return HomePresentation(lines, metrics, Metric("移行全体", "—", "仕訳データ未選択"), _ordered(actions),
                                None, False, fmt.value, pending, None, breakdown)
    if fmt is RecognizedFormat.UNKNOWN:
        message = ("error", "選んだファイルを対応している仕訳形式として認識できませんでした。元のファイルは変更していません。")
        actions.append(NextAction("Money Forward・弥生・JDLから出力した仕訳データを選び直してください。", "import",
                                  "① ファイルを入れる", 1))
    if company is not None and tax_context_text and "確認が必要" in tax_context_text:
        actions.append(NextAction("JDL税設定を確認してください（JDLの会社設定を見ながら、項目を1つずつ選びます）。",
                                  "settings", "顧問先の設定へ（JDL税設定）", 2))
    if pending and is_moneyforward(state):
        # MF→JDL: ② の表ではなく、1問ずつの質問カードへ（2026-12-10 流れの見直し）
        actions.append(NextAction(f"今月のファイルについて、お聞きしたいことがあります（{pending_text(breakdown)}）。"
                                  "1問ずつ答えると、取込ファイルを作れます。",
                                  "questions", "質問に答える（1問ずつ）", 2))
    elif pending:
        actions.append(NextAction(f"変換前に確認が必要な設定があります: {pending_text(breakdown)}（設定の数）。",
                                  "review", "② 科目を合わせる", 2))
    blocked, unit = blocked_journals(state)
    partial = partial_output(state)
    stops = state.month_stops
    if partial is not None:
        actions.append(NextAction(
            f"JDLに入れるファイル（{_n(partial.output_journals)}仕訳）を作りました。全件ではありません。"
            f"外した {_n(partial.excluded_journals)}仕訳は、一覧を見てJDLに手で入力してください。",
            "manual_list", "手で入力する仕訳の一覧を開く", 3))
    elif blocked and stops is not None and getattr(stops, "can_exclude", False):
        actions.append(NextAction(
            f"このアプリでは作れない仕訳が {_n(blocked)}{unit} あります。この{_n(blocked)}件を外して、"
            f"残り{_n(stops.ready)}仕訳でファイルを作れます（外した分はJDLに手で入力します）。",
            "ready_only", f"{_n(blocked)}件を外して、残りで作る", 3))
    answerable = int(getattr(stops, "answerable", 0) or 0) if getattr(stops, "source", None) == state.selected_file else 0
    if answerable and not pending:
        # 一覧の判定では人が答えれば消える止まりがあるのに、設定の数には出ていないもの（JDLの端数処理など）
        actions.append(NextAction(
            f"人が答えれば消える止まりが {_n(answerable)}仕訳 あります（科目・税区分の確認、JDLの税設定の端数処理など）。",
            "settings", "顧問先の設定へ（JDL税設定）", 2))
    if blocked and state.selected_file is not None and partial is None:
        actions.append(NextAction(
            f"このアプリでは作れないものが {_n(blocked)}{unit} あります（JDLへの書き方をまだ確かめていない税区分・形）。"
            "人が答えても消えません。一覧を見て、JDLに手で入力してください。",
            "stops", "作れない仕訳の一覧を見る", 3))

    if fmt is RecognizedFormat.YAYOI and company is not None:
        accountant = approvals = "—"
        ready = blocked = "—"
        # Before the diagnosis has a result the counts are unknown: say so, never show them as 0.
        not_yet = "診断中" if yayoi_busy else ("診断できません" if yayoi_error else "未診断")
        ready_hint = blocked_hint = accountant_hint = approvals_hint = not_yet
        if yayoi is not None:
            ready, blocked = _n(yayoi["ready"]), _n(yayoi["blocked"])
            total_text = _n(yayoi["total"])
            ready_hint = "正式な診断で変換できる"
            blocked_hint = "未移行（変換できる仕訳だけの出力に入らない）"
            review_journals = yayoi["accountant_journals"]
            accountant = _n(review_journals)
            accountant_hint = f"仕訳（判断待ちの項目 {_n(yayoi['pending_items'])}件）"
            approvals = _n(yayoi["approvals_in_force"])
            approvals_hint = "記録済みの承認（記録は画面ではできません。開発側で記録します）"
            if yayoi.get("ledger_error"):
                approvals, approvals_hint = "—", "承認台帳を読めません: " + yayoi["ledger_error"]
            if yayoi["ready"] + yayoi["blocked"] != yayoi["total"]:
                notes.append("元仕訳と「変換可能」「止まっている」の合計が一致しません。診断情報をコピーして担当者へ確認してください。")
            if yayoi["blocked"]:
                actions.append(NextAction(
                    f"変換できない {_n(yayoi['blocked'])}仕訳の理由と担当を確認してください。",
                    "diagnosis", "詳しい点検で理由を見る", 3))
            if review_journals:
                actions.append(NextAction(
                    f"税理士の判断が必要な仕訳が {_n(review_journals)}仕訳あります（試算はこの画面。承認の記録は画面ではできず、開発側で記録します）。",
                    "review", "② の画面で税理士の判断を見る", 4))
            runs = tuple(yayoi.get("runs") or ())
            usable = [r for r in runs if r.get("usable")]
            unused = [r for r in runs if not r.get("usable")]
            if unused:
                notes.append(
                    f"この元データの旧い・使えない変換できる仕訳だけの出力が {len(unused)}件あります（"
                    + "、".join(f"{r['file']}: {RUN_STATE_TEXT.get(r.get('state'), r.get('state'))}" for r in unused)
                    + "）。削除はしません。「③ 取込ファイルを作る」で内容を確認できます。")
            if len(usable) > 1:
                actions.append(NextAction(
                    f"現在の診断と一致する変換できる仕訳だけの出力が {len(usable)}件あります。未移行の管理で使う出力を1つ選んでください。",
                    "review", "② の画面で未移行の管理へ", 6))
            elif not usable and yayoi["ready"]:
                actions.append(NextAction(
                    "現在の診断と一致する変換できる仕訳だけの出力はまだありません。変換できる仕訳だけを出力できます（未移行分は手入力・後日対応）。",
                    "output", "③ 取込ファイルを作る", 5))
            elif usable and usable[0].get("state") == "NO_TRACKER":
                actions.append(NextAction(
                    f"変換できる仕訳だけの出力（{usable[0]['file']}）の未移行の管理を始められます（管理表は明示操作で作成）。",
                    "review", "② の画面で未移行の管理へ", 6))
        elif yayoi_busy:
            message = ("info", "診断しています…（全仕訳を正式診断します。保存はしません）")
        elif yayoi_error:
            message = ("error", "診断できませんでした。" + yayoi_error + "\n何も保存していません。会社設定と仕訳データを確認してください。")
        metrics = (
            Metric("元仕訳", total_text, "仕訳"),
            Metric("変換可能", ready, ready_hint, "ready"),
            Metric("止まっている", blocked, blocked_hint, "block"),
            Metric("税理士の判断", accountant, accountant_hint, "pending"),
            Metric("承認済み", approvals, approvals_hint, "pending"),
        )
        migration = _migration(yayoi) if (yayoi is not None or not yayoi_error) else Metric(
            "移行全体", "未完了", "診断できないため判定しません", "block")
    else:
        summary = state.formal_ready_summary
        ready = _n(summary[0]) if summary else "—"
        blocked = _n(summary[1] - summary[0]) if summary else "—"
        hint = "" if summary else "③の保存先を選ぶと数えます（選んでもまだファイルは作りません）"
        excluded = "弥生のデータのみ"
        metrics = (
            Metric("元仕訳", total_text, "仕訳"),
            Metric("変換可能", ready, hint, "ready"),
            Metric("止まっている", blocked, hint, "block"),
            Metric("税理士の判断", "対象外", excluded),
            Metric("承認済み", "対象外", excluded),
        )
        migration = Metric("移行全体", "対象外", "未移行の管理は弥生の変換できる仕訳だけの出力のみ")
        review_journals = 0 if fmt is not RecognizedFormat.YAYOI else None
        if fmt is RecognizedFormat.YAYOI and company is None:
            notes.append("会社を選ぶと弥生データの正式診断を行います。")
    if state.selected_file is not None and company is not None and state.selected_output_file is None:
        actions.append(NextAction("③ JDLに取り込むファイルの保存先を選んでください。", "output", "③ 取込ファイルを作る", 5))
    if (state.conversion_available and state.selected_output_file is not None
            and not (state.result_presentation and state.result_presentation.successful)):
        actions.append(NextAction("全件を変換できます。内容を確認して変換してください。", "output", "③ 取込ファイルを作る", 5))
    if state.result_presentation is not None and state.result_presentation.successful:
        actions.append(NextAction("変換が完了しました。保存したCSVをJDLで読み込んでください。", "output", "③ 取込ファイルを作る", 5))
    if not actions:
        actions.append(NextAction("いま必要な作業はありません。", None, "", 9))
    return HomePresentation(lines, metrics, migration, _ordered(actions), message,
                            fmt is RecognizedFormat.YAYOI, fmt.value, pending, review_journals, breakdown,
                            tuple(notes))


def _ordered(actions: list[NextAction]) -> tuple[NextAction, ...]:
    """By priority (stable); actions with the same button are merged into one row, so no button text repeats."""
    merged: dict[str, NextAction] = {}
    for action in sorted(actions, key=lambda a: a.priority):
        key = action.button or action.text
        if key in merged:
            first = merged[key]
            if action.text not in first.text:
                merged[key] = NextAction(first.text + " " + action.text, first.target, first.button, first.priority)
        else:
            merged[key] = action
    return tuple(merged.values())


def convert_button_reason(state: AppState, conversion_enabled: bool) -> str:
    """③ のボタンの横に出す1行: 押せないときの理由と、次にどこへ行くか.

    表示だけ。押せるかどうかは今まで通り conversion_enabled が決める（ここでは判定しない）."""
    if conversion_enabled:
        return "押すと確認画面が出ます（まだ保存はしません）。"
    if state.result_presentation is not None and state.result_presentation.successful:
        return "作成しました。下の「変換結果」をご覧ください。"
    if state.selected_file is None:
        return "先に「① ファイルを入れる」で仕訳のファイルを選んでください。"
    if state.selected_output_file is None:
        return "先に上の「保存先を選ぶ…」で保存先を決めてください。"
    pending = (state.pending_account_confirmations + state.pending_subaccount_confirmations
               + state.pending_tax_confirmations)
    if pending:
        return f"「② 科目を合わせる」でまだ決めていないものが {pending:,}件あります。"
    queue = state.review_work_queue
    if queue is not None and queue.awaiting_tax_context and queue.source_path == state.selected_file:
        return "「顧問先の設定」で JDL の税の設定を選んでください。"
    blocked, unit = blocked_journals(state)
    stops = state.month_stops
    if blocked and getattr(stops, "can_exclude", False):
        return (f"このアプリでは作れない仕訳が {blocked:,}{unit} あるため、全件は作れません。"
                f"この{blocked:,}件を外せば、残り{stops.ready:,}仕訳で作れます（「止まった仕訳を外して、残りだけで作る…」）。")
    if blocked:
        return f"このアプリでは作れないものが {blocked:,}{unit} あるため、全件は作れません（「作れない仕訳の一覧を見る」）。"
    return "まだ作れません。理由は「詳しい点検」で見られます。"


def month_status_text(status) -> tuple[str, str]:
    """顧問先の一覧の「前回の作業」（今月の記録をそのまま言うだけ。ファイルを読み直した結果ではない）.

    返すのは（文、状態）。状態は components.STATUSES のキー（READY / BLOCK / PENDING / NOT_STARTED）."""
    state = getattr(status, "state", "NOT_STARTED") or "NOT_STARTED"
    when = ""
    recorded = getattr(status, "recorded_at", "") or ""
    if recorded:
        from datetime import datetime

        try:
            local = datetime.fromisoformat(recorded.replace("Z", "+00:00")).astimezone()
            when = f"{local.month}/{local.day} "
        except ValueError:
            when = ""
    if state == "DONE":
        return f"{when}作りました（{status.made:,}仕訳）", "READY"
    if state == "DONE_WITH_EXCLUDED":
        return f"{when}作りました（{status.made:,}仕訳・手入力 {status.excluded:,}）", "BLOCK"
    if state == "QUESTIONS_LEFT":
        return f"{when}途中です（聞きたいことが あと{status.questions_left:,}問）", "PENDING"
    return "今月はまだです", "NOT_STARTED"
