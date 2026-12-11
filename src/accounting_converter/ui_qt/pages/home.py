"""ホーム: the selected company / source, the counts, the migration state and the next work (view only).

The page shows a ui.home_view.HomePresentation; it computes nothing itself and writes nothing. The buttons in
「次に必要な作業」 only switch to another page (navigate signal)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from accounting_converter.ui.home_view import PRIORITY_LABELS, HomePresentation, month_status_text

from .. import components as ui
from ..flow_parts import help_button
from . import scroll_page
from ..review_layout import CollapsibleSection

YAYOI_ONLY_METRICS = ("税理士の判断", "承認済み", "移行全体")


class HomePage(QWidget):
    navigate = Signal(str)
    refresh_requested = Signal()
    sample_requested = Signal()
    sample_mf_jdl_requested = Signal()
    readiness_requested = Signal()
    monthly_requested = Signal()
    client_month_requested = Signal(str)      # 顧問先の一覧の「今月分を取り込む」（company_setting_id）

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll, layout = scroll_page(
            "今月の取込", "顧問先を選んで、今月のファイルを入れてください。聞きたいことがあれば、1問ずつお聞きします。",
            name="homeContent")
        outer.addWidget(scroll)
        self.scroll = scroll
        # 「閲覧のみ」の帯はホームでは出さない（アプリ全体で保存できないように読めるため）
        self.mode_banner = ui.ModeBanner("view", "この画面では何も変わりません。")
        self.mode_banner.hide()
        layout.addWidget(self.mode_banner)
        self.message = ui.MessageBar()
        layout.addWidget(self.message)
        self.notice = ui.MessageBar()       # 取込の知らせ（何が・なぜ・どうすれば）。ホームの再描画では消さない
        self.notice.setObjectName("messageBar")
        layout.addWidget(self.notice)

        # 顧問先の一覧（R1 2026-12-11）: 行ごとに「今月分を取り込む」。押すとその顧問先を選んで、今月のファイルを選ぶ
        # （選んだあとは今までと同じ毎月の取込の口。ここでは何も読まず、何も保存しない）
        self.clients_card = QFrame()
        self.clients_card.setObjectName("card")
        clients = QVBoxLayout(self.clients_card)
        clients.setContentsMargins(20, 16, 20, 16)
        clients.setSpacing(10)
        clients_head = QHBoxLayout()
        clients_title = QLabel("顧問先")
        clients_title.setObjectName("sectionTitle")
        clients_head.addWidget(clients_title)
        self.clients_count = QLabel("")
        self.clients_count.setObjectName("muted")
        clients_head.addWidget(self.clients_count)
        clients_head.addStretch(1)
        self.new_client_button = ui.make_button(
            "＋ 新しい顧問先を登録する", "secondary",
            description="顧問先の名前・入力元・JDL の科目一覧PDF → JDL の税の設定 → 今月のファイル、の順に進みます")
        self.new_client_button.clicked.connect(lambda _checked=False: self.navigate.emit("new_client"))
        self.jdl_help_button = help_button(self)    # 科目一覧PDF・CSV入力・売掛先の取込（docs/product/JDLの操作手順.md）
        clients_head.addWidget(self.jdl_help_button)
        clients_head.addWidget(self.new_client_button)
        clients.addLayout(clients_head)
        # 表ではなく行の並び（表のセルにボタンを入れると、行の高さで切れることがあった）
        self.clients_table = QFrame()
        self.clients_table.setObjectName("clientsList")
        self.clients_table.setAccessibleName("顧問先の一覧")
        self.clients_grid = QGridLayout(self.clients_table)
        self.clients_grid.setContentsMargins(0, 0, 0, 0)
        self.clients_grid.setHorizontalSpacing(16)
        self.clients_grid.setVerticalSpacing(6)
        self.clients_grid.setColumnStretch(0, 1)
        clients.addWidget(self.clients_table)
        self.clients_empty = QLabel("まだ顧問先がありません。「＋ 新しい顧問先を登録する」から始めてください。")
        self.clients_empty.setObjectName("muted")
        self.clients_empty.setWordWrap(True)
        clients.addWidget(self.clients_empty)
        self.client_buttons: dict[str, QPushButton] = {}
        layout.addWidget(self.clients_card)

        # 3つのステップ（いまどこか）と、次にやること（大きいボタンは1つだけ）。表示だけで、判定は今の仕組みのまま
        self.steps_bar = QFrame()
        self.steps_bar.setObjectName("workSteps")
        self.steps_bar.setAccessibleName("作業の段階")
        steps_row = QHBoxLayout(self.steps_bar)
        steps_row.setContentsMargins(0, 0, 0, 0)
        steps_row.setSpacing(8)
        self.step_widgets: list[tuple[QFrame, QLabel, QLabel, QLabel]] = []
        for _ in range(3):
            box = QFrame()
            box.setObjectName("workStep")
            row = QHBoxLayout(box)
            row.setContentsMargins(14, 10, 14, 10)
            row.setSpacing(10)
            badge = QLabel()
            badge.setObjectName("workStepBadge")
            texts = QVBoxLayout()
            texts.setSpacing(0)
            title = QLabel()
            title.setObjectName("workStepTitle")
            title.setWordWrap(True)
            hint = QLabel()
            hint.setObjectName("workStepHint")
            hint.setWordWrap(True)
            texts.addWidget(title)
            texts.addWidget(hint)
            row.addWidget(badge)
            row.addLayout(texts, 1)
            steps_row.addWidget(box, 1)
            self.step_widgets.append((box, badge, title, hint))
        layout.addWidget(self.steps_bar)

        self.hero = QFrame()
        self.hero.setObjectName("heroCard")
        hero_row = QHBoxLayout(self.hero)
        hero_row.setContentsMargins(24, 20, 24, 20)
        hero_row.setSpacing(20)
        hero_texts = QVBoxLayout()
        hero_texts.setSpacing(6)
        self.headline = QLabel()
        self.headline.setObjectName("heroTitle")
        self.headline.setWordWrap(True)
        self.hero_text = ui.WrappingLabel("")
        self.hero_text.setObjectName("muted")
        hero_texts.addWidget(self.headline)
        hero_texts.addWidget(self.hero_text)
        hero_row.addLayout(hero_texts, 1)
        self.hero_button_box = QHBoxLayout()
        hero_row.addLayout(self.hero_button_box)
        layout.addWidget(self.hero)

        # 毎月の取込: いつもの顧問先で今月のファイルを選ぶだけ。先月までの対応をそのまま使い、② の手前まで進める
        monthly_row = QHBoxLayout()
        self.monthly_button = ui.make_button(
            "今月分のファイルを選ぶ…", "secondary",
            description="上で選んでいる顧問先の、今月の仕訳ファイル（MF・freee・弥生会計 Next）を選びます。先月までに決めた科目の対応をそのまま使い、"
                        "保存先も自動で決めて「③ JDLに取り込むファイルを作る」の手前まで進めます。"
                        "新しく出た科目があれば「② 科目を合わせる」に出します（自動では決めません）")
        self.monthly_button.clicked.connect(lambda _checked=False: self.monthly_requested.emit())
        monthly_row.addWidget(self.monthly_button)
        monthly_row.addStretch(1)
        layout.addLayout(monthly_row)

        # はじめての方へ: 架空のサンプルで「読み込み → 科目の対応 → 変換」を最後まで試せる（自分のデータは使わない）
        self.first_run_card = ui.DetailCard("はじめての方へ")
        self.first_run_card.set_lines([
            "使い方は、上の3つのステップのとおりです。",
            "① 顧問先の会計ソフトから出した仕訳のファイルを入れる（まだ何も保存しません）",
            "② 顧問先の科目を、事務所の科目に合わせる（決めたことは顧問先ごとに次回も使えます）",
            "③ JDLに取り込むファイルを作る（事務所のソフトが freee・MF なら、そのソフトに）",
            "まずは架空のサンプルで、最後まで試せます（お手元のデータは使いません）。",
        ], bullet=False)
        layout.addWidget(self.first_run_card)
        sample_row = QHBoxLayout()
        # 1つ目: いちばん多い使い方（顧問先の MF → 事務所の JDL）。2つ目: JDL → freee
        self.sample_mf_jdl_button = ui.make_button(
            "サンプルで最後まで試す（架空データ・MF→JDL）", "secondary",
            description="架空の顧問先の MF の仕訳を、事務所の JDL の取込用ファイルにするまでを試します。"
                        "JDL にない科目の扱い（まとめる／追加する）も見られます。ファイルは一時フォルダにだけ作ります")
        self.sample_mf_jdl_button.clicked.connect(lambda _checked=False: self.sample_mf_jdl_requested.emit())
        sample_row.addWidget(self.sample_mf_jdl_button)
        self.sample_button = ui.make_button(
            "サンプルで最後まで試す（架空データ・JDL→freee）", "secondary",
            description="架空の顧問先の仕訳を、事務所の freee の取込用ファイルにするまでを一度に行います。"
                        "ファイルは一時フォルダにだけ作ります")
        self.sample_button.clicked.connect(lambda _checked=False: self.sample_requested.emit())
        sample_row.addWidget(self.sample_button)
        sample_row.addStretch(1)
        layout.addLayout(sample_row)
        readiness_row = monthly_row      # 今月分・使えるかの確認は、同じ行に並べる
        self.readiness_button = ui.make_button(
            "この顧問先で使えるか確かめる（保存しません）", "secondary",
            description="顧問先の会計ソフトと、JDL のその会社の設定を選ぶと、いま取込用ファイルを作れるかを答えます（何も保存しません）")
        self.readiness_button.clicked.connect(lambda _checked=False: self.readiness_requested.emit())
        readiness_row.insertWidget(1, self.readiness_button)

        self.company_card = ui.DetailCard("会社・入力データ・JDL設定")

        # D6: いつも見る数字は3枚だけ。弥生の詳しい数字（税理士の判断・承認済み・移行全体・式）は折りたたむ
        self.metric_grid = QGridLayout()
        self.metric_grid.setHorizontalSpacing(12)
        self.metric_grid.setVerticalSpacing(12)
        self.metric_cards: dict[str, ui.MetricCard] = {}
        for index, label in enumerate(("元仕訳", "変換可能", "止まっている")):
            card = ui.MetricCard(label)
            self.metric_cards[label] = card
            self.metric_grid.addWidget(card, 0, index)
        layout.addLayout(self.metric_grid)
        yayoi_body = QWidget()
        yayoi_layout = QVBoxLayout(yayoi_body)
        yayoi_layout.setContentsMargins(0, 0, 0, 0)
        yayoi_layout.setSpacing(8)
        yayoi_grid = QGridLayout()
        yayoi_grid.setHorizontalSpacing(12)
        for index, label in enumerate(YAYOI_ONLY_METRICS):
            card = ui.MetricCard(label)
            self.metric_cards[label] = card
            yayoi_grid.addWidget(card, 0, index)
        yayoi_layout.addLayout(yayoi_grid)
        self.counts_label = QLabel()
        self.counts_label.setObjectName("muted")
        self.counts_label.setWordWrap(True)
        yayoi_layout.addWidget(self.counts_label)
        self.yayoi_details = CollapsibleSection("弥生の詳しい数字（税理士の判断・承認済み・移行全体）", yayoi_body)
        layout.addWidget(self.yayoi_details)
        self.notes = QLabel()
        self.notes.setObjectName("muted")
        self.notes.setWordWrap(True)
        layout.addWidget(self.notes)

        self.actions_title = ui.SectionHeader("そのほかの作業")
        layout.addWidget(self.actions_title)
        self.actions_box = QVBoxLayout()
        self.actions_box.setSpacing(8)
        layout.addLayout(self.actions_box)
        # 詳しい状態（会社・JDL環境・会計期間など）は折りたたむ。開けばいつでも見られる
        self.details_toggle = QToolButton()
        self.details_toggle.setObjectName("detailsToggle")
        self.details_toggle.setCheckable(True)
        self.details_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.details_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.details_toggle.setText("詳しい状態を見る（会社・JDL環境・会計期間・JDL税設定）")
        self.details_toggle.toggled.connect(self._toggle_details)
        layout.addWidget(self.details_toggle)
        self.company_card.hide()
        layout.addWidget(self.company_card)
        refresh_row = QHBoxLayout()
        refresh_row.addStretch(1)
        self.refresh_button = ui.make_button(
            "ホームの診断をやり直す", description="弥生の仕訳データを正式診断し直します（保存しません）", shortcut="F5")
        self.refresh_button.clicked.connect(lambda _checked=False: self.refresh_requested.emit())
        refresh_row.addWidget(self.refresh_button)
        layout.addLayout(refresh_row)
        layout.addStretch(1)
        self.action_buttons: list = []
        self.actions_widget: QWidget | None = None
        self.presentation: HomePresentation | None = None

    def render_clients(self, companies, selected_id: str | None = None, statuses: dict | None = None,
                       manual_list_for: str | None = None) -> None:
        """顧問先の一覧（CompanyOption の並びをそのまま出すだけ）. 選んでいる顧問先の行のボタンを主ボタンにする."""
        grid = self.clients_grid
        while grid.count():
            item = grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.client_buttons = {}
        self.client_rows: list[tuple[str, str, str, str]] = []
        statuses = statuses or {}
        for column, text in enumerate(("顧問先", "入力元", "前回の作業（今月）", "設定")):
            head = QLabel(text)
            head.setObjectName("muted")
            grid.addWidget(head, 0, column)
        self.manual_notes: dict[str, QLabel] = {}
        self.manual_buttons: dict[str, QPushButton] = {}
        row = 0
        for company in companies:
            row += 1
            name = QLabel(company.display_name)
            name.setObjectName("clientName")
            name.setWordWrap(True)
            source = QLabel(f"{company.source_label} → JDL" if company.source_label else "")
            work_text, work_key = month_status_text(statuses.get(company.company_setting_id))
            work = ui.StatusBadge(work_key, work_text)
            work.setToolTip("この PC で前回この顧問先の作業をしたときの記録です（ファイルを読み直した結果ではありません）")
            status = QLabel(company.status_label)
            status.setObjectName("muted")
            button = QPushButton("今月分を取り込む")
            button.setObjectName("primaryButton" if company.company_setting_id == selected_id else "")
            button.setMinimumHeight(36)
            button.setAccessibleName(f"{company.display_name} の今月分を取り込む")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, cid=company.company_setting_id: self.client_month_requested.emit(cid))
            for column, widget in enumerate((name, source, work, status, button)):
                grid.addWidget(widget, row, column, alignment=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.client_buttons[company.company_setting_id] = button
            excluded = getattr(statuses.get(company.company_setting_id), "excluded", 0) or 0
            if getattr(statuses.get(company.company_setting_id), "state", "") == "DONE_WITH_EXCLUDED" and excluded:
                # 外して作った月: 手入力を忘れないように、行のすぐ下に残高の不足と一覧のボタンを出す（全体レビュー）
                row += 1
                note_row = QHBoxLayout()
                note = QLabel(f"手入力が終わるまで、JDL の残高は {excluded:,} 件分足りません。")
                note.setObjectName("manualNote")
                note.setWordWrap(True)
                note_row.addWidget(note, 1)
                self.manual_notes[company.company_setting_id] = note
                if company.company_setting_id == manual_list_for:
                    manual = QPushButton("手で入力する仕訳の一覧を開く")
                    manual.setCursor(Qt.CursorShape.PointingHandCursor)
                    manual.clicked.connect(lambda _checked=False: self.navigate.emit("manual_list"))
                    note_row.addWidget(manual)
                    self.manual_buttons[company.company_setting_id] = manual
                holder = QWidget()
                holder.setLayout(note_row)
                note_row.setContentsMargins(0, 0, 0, 6)
                grid.addWidget(holder, row, 0, 1, 5)
            self.client_rows.append((company.display_name, source.text(), company.status_label, work_text))
        self.clients_table.setVisible(bool(companies))
        self.clients_empty.setVisible(not companies)
        self.clients_count.setText(f"{len(companies)}件" if companies else "")

    def render(self, presentation: HomePresentation, *, busy: bool = False) -> None:
        """Re-rendering (e.g. when the background diagnosis arrives) keeps the reader's scroll position."""
        bar = self.scroll.verticalScrollBar()
        position = bar.value()
        self._render(presentation, busy)
        self.scroll.widget().layout().activate()
        bar.setValue(min(position, bar.maximum()))

    def _render(self, presentation: HomePresentation, busy: bool) -> None:
        self.presentation = presentation
        self.company_card.set_lines(presentation.company_lines)
        self.company_card.setVisible(self.details_toggle.isChecked())     # set_lines shows the card; keep it folded
        self._render_steps(presentation)
        # はじめての方へ・サンプルは、まだファイルを入れていないときだけ（毎月の作業の邪魔をしない）
        first_run = not presentation.steps or presentation.steps[0].status != "done"
        for widget in (self.first_run_card, self.sample_mf_jdl_button, self.sample_button):
            widget.setVisible(first_run)
        for metric in (*presentation.metrics, presentation.migration):
            self.metric_cards[metric.label].set_value(metric.value, metric.hint, metric.tone)
            # 弥生専用の数字（税理士の判断・承認済み・移行全体）は、弥生のデータのときだけ。
            # ファイルを入れる前は「—」だけのカードを並べない
            yayoi_only = metric.label in YAYOI_ONLY_METRICS
            self.metric_cards[metric.label].setVisible(
                not first_run and metric.value != "対象外" and not (yayoi_only and not presentation.yayoi))
        self.yayoi_details.setVisible(presentation.yayoi and not first_run)
        by_label = {m.label: m.value for m in presentation.metrics}
        if all(by_label.get(k, "—") not in ("—", "対象外") for k in ("元仕訳", "変換可能", "止まっている")):
            self.counts_label.setText(
                f"元仕訳 {by_label['元仕訳']} ＝ 変換可能 {by_label['変換可能']} ＋ 止まっている {by_label['止まっている']}"
                f"　移行全体: {presentation.migration.value}")
        else:
            self.counts_label.setText("")
        self.counts_label.setVisible(bool(self.counts_label.text()))
        self.notes.setText("\n".join(presentation.notes))
        self.notes.setVisible(bool(presentation.notes))
        if presentation.message:
            self.message.show_message(*presentation.message)
        else:
            self.message.clear_message()
        self.refresh_button.setVisible(presentation.yayoi)
        self.refresh_button.setEnabled(not busy)
        self._render_actions(presentation)

    def _render_actions(self, presentation: HomePresentation) -> None:
        """One row per action, the first one primary (one primary per screen). Rebuilt only when they change."""
        if self.actions_widget is not None and getattr(self, "_shown_actions", None) == presentation.next_actions:
            return
        self._shown_actions = presentation.next_actions
        previous = self.actions_widget          # removed only after the new rows are in place (no height dip)
        self.actions_widget = QWidget()
        self.actions_widget.setAccessibleName("次に必要な作業")
        rows = QVBoxLayout(self.actions_widget)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(8)
        self.action_buttons = []
        # 1つ目の作業は上の大きいカード（ボタンは画面に1つだけ主ボタン）。ここには2つ目から並べる
        while self.hero_button_box.count():
            old = self.hero_button_box.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        first, rest = (presentation.next_actions[0], presentation.next_actions[1:]) if presentation.next_actions else (None, ())
        priority = PRIORITY_LABELS.get(first.priority, "") if first else ""
        self.hero_text.setText(((f"【{priority}】" if priority else "") + first.text) if first else "")
        if first is not None and first.target:
            button = ui.make_button(first.button + "  →", "primary", description=first.text)
            button.setMinimumHeight(44)
            button.clicked.connect(lambda _checked=False, t=first.target: self.navigate.emit(t))
            self.hero_button_box.addWidget(button)
            self.action_buttons.append(button)
        self.actions_title.setVisible(bool(rest))
        for number, action in enumerate(rest, start=2):
            row = QHBoxLayout()
            priority = PRIORITY_LABELS.get(action.priority, "")
            text = QLabel(f"{number}. " + (f"【{priority}】" if priority else "") + action.text)
            text.setAccessibleName(f"優先{number}" + (f" {priority}" if priority else ""))
            text.setWordWrap(True)
            row.addWidget(text, 1)
            if action.target:
                button = ui.make_button(action.button, "primary" if not self.action_buttons else "secondary",
                                        description=action.text)
                button.clicked.connect(lambda _checked=False, t=action.target: self.navigate.emit(t))
                row.addWidget(button)
                self.action_buttons.append(button)
            rows.addLayout(row)
        self.actions_box.addWidget(self.actions_widget)
        if previous is not None:
            self.actions_box.removeWidget(previous)
            previous.hide()
            previous.deleteLater()

    def _render_steps(self, presentation: HomePresentation) -> None:
        self.steps_bar.setVisible(bool(presentation.steps))
        self.headline.setText(presentation.headline)
        for (box, badge, title, hint), step in zip(self.step_widgets, presentation.steps):
            badge.setText("✓" if step.status == "done" else str(step.number))
            title.setText(step.label)
            hint.setText(step.hint)
            for widget in (box, badge):
                widget.setProperty("status", step.status)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
            state = {"done": "済み", "now": "いまここ", "todo": "まだ"}[step.status]
            box.setAccessibleName(f"{step.number}. {step.label}（{state}） {step.hint}")

    def _toggle_details(self, shown: bool) -> None:
        self.company_card.setVisible(shown)
        self.details_toggle.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)
        self.details_toggle.setText(("詳しい状態を閉じる" if shown else "詳しい状態を見る")
                                    + "（会社・JDL環境・会計期間・JDL税設定）")
