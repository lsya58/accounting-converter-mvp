"""今月の取込: 質問カードの窓（1問1枚。答えると次へ。最後に「作る」）.

判定・保存・出力は今の口をそのまま呼ぶだけ:
- 科目: controller.apply_company_mapping_updates（答えた1行だけ。残りは未確認のまま）
- 税区分: controller.confirm_company_tax_mapping（1種類ずつ）
- 作る: controller.execute_conversion（今の「③ 取込ファイルを作る」と同じ）
カードにまだしていない確認（補助・摘要・JDLの税の設定）は、今の確認画面をその場で開く。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from accounting_converter.ui import home_view as hv
from accounting_converter.ui import question_flow as qf

from accounting_converter.infrastructure.local_diagnostic_log import log_local_exception

from .components import MessageBar
from .flow_parts import FlowFooter, help_button, show_notice
from .resolution_center import report_company_name


def _label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


class QuestionFlowDialog(QDialog):
    """window = AccountingConverterMainWindow（今の確認画面・作る処理を借りる）."""

    SOURCE_NAME = "MF"

    def __init__(self, window, labeler=None) -> None:
        super().__init__(window)
        self.window_ = window
        self.controller = window.controller
        self.labeler = labeler
        self._init_source()
        self.answered = 0
        self.skipped: set[tuple[str, tuple[str, ...], str]] = set()
        self.stops_seen = False
        self.declined: set[str] = set()     # 一覧でチェックを外したもの: 1つずつの問いにする
        self.made = False
        self.history: list[tuple[qf.Question, object]] = []   # 答えた順（「← 戻る」で前の問いを出し直す）
        self.current: qf.Question | None = None
        self.current_answer: object = None
        self.previous_answer: object = None   # 戻ったとき: 前に答えた内容（選んだ状態で出す）
        self.revisiting = False
        self.setWindowTitle(f"{self.client} ・ 今月の取込" if self.client else "今月の取込")
        self.resize(980, 680)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(10)
        self.progress = _label("", "sectionTitle")
        layout.addWidget(self.progress)
        self.notice = MessageBar()          # 何が起きたか・なぜ・どうすれば（別窓にしない）
        layout.addWidget(self.notice)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(12)
        scroll.setWidget(self.body)
        layout.addWidget(scroll, 1)
        self.footer = FlowFooter()          # 下の帯: ← 戻る ／ あとで答える ・ ここでやめる ・ 主ボタン
        self.stop_button = self.footer.stop_button
        self.stop_button.setToolTip("答えた分は覚えています。次に開いたときは続きからです。")
        self.footer.set_stop("ここでやめる", self.reject)
        layout.addWidget(self.footer)
        self.plan = qf.QuestionPlan(())
        self.next_step()

    def _init_source(self) -> None:
        """どの顧問先・どのファイルの問いか（MF→JDL: 今選んでいる顧問先とファイル）."""
        state = self.controller.state
        self.company_id = state.selected_company_setting_id
        self.path = state.selected_file
        self.client = report_company_name(self.controller, self.company_id) if self.company_id else ""

    def _file_journals(self) -> int | None:
        recognition = self.controller.state.file_recognition
        return recognition.journal_count if recognition is not None else None

    # ------------------------------------------------------------------ data
    def _reload(self) -> None:
        """今の review / tax_review から問いを作り直す（読むだけ）."""
        controller = self.controller
        review = controller.review_company_mapping_updates(self.company_id, self.path)
        tax_review = None
        if review.observed_tax_categories or review.tax_categories:
            saved = controller.ensure_selected_tax_requirements(review)
            if saved.developer_error is None:
                tax_review = controller.company_tax_mapping_review(
                    self.company_id, affected_counts=dict(review.tax_category_counts),
                    observed_source_values=review.observed_tax_categories or review.tax_categories)
        self.review = review
        self.plan = qf.build_questions(
            review, tax_review, tax_context_pending=controller.company_tax_context_pending(self.company_id),
            labeler=self.labeler, declined=frozenset(self.declined))

    def _remaining(self) -> list[qf.Question]:
        return [q for q in self.plan.questions if self._id(q) not in self.skipped]

    @staticmethod
    def _id(question: qf.Question) -> tuple[str, tuple[str, ...], str]:
        return (question.kind, question.keys, question.source_value)

    def _stops(self):
        stops = self.controller.state.month_stops
        if stops is None or getattr(stops, "source", None) != self.path:
            return None
        return stops

    def _makeable(self) -> int | None:
        """答えれば作れる仕訳の数（このアプリでまだ作れない仕訳を除く）. 分からなければ None."""
        recognition = self.controller.state.file_recognition
        total = recognition.journal_count if recognition is not None else None
        stops = self._stops()
        if stops is None:
            return None        # まだ止まりの一覧がない（科目を答えると分かることがある）: 数を約束しない
        if getattr(stops, "rows", ()):
            return max(total - stops.journal_count, 0) if total is not None else getattr(stops, "ready", None)
        return total

    # ------------------------------------------------------------------ flow
    def next_step(self) -> None:
        self.notice.clear_message()
        try:
            self._reload()
        except Exception as exc:                       # 読めない: 今の画面の理由のまま
            log_local_exception("question_flow_reload", exc)
            self._show_message("確かめられませんでした", "顧問先の設定とファイルを確かめてください。")
            return
        self.window_._refresh_current_csv_readiness()
        stops = self._stops()
        if not self.stops_seen and stops is not None and getattr(stops, "rows", ()):
            self._show_stops(stops)
            return
        remaining = self._remaining()
        if remaining:
            self._show_question(remaining[0], len(remaining))
            return
        self._show_make()

    def _skip(self, question: qf.Question) -> None:
        """「あとで答える」: 何も保存しない。この問いは未回答のまま、最後にもう一度聞く."""
        self.skipped.add(self._id(question))
        self.next_step()

    def _answered(self) -> None:
        if self.current is not None:
            self.history.append((self.current, self.current_answer))
        self.current, self.current_answer = None, None
        self.answered += 1
        self.next_step()

    def _back(self) -> None:
        """「← 戻る」: 前の問いを、前の答えを選んだ状態で出す。保存は「次へ」を押したときだけ（上書き）.

        作るカードの前には、いつも next_step で判定をやり直す（前の判定を使い回さない）."""
        if self.made:
            return
        self.notice.clear_message()
        if not self.history:
            if self.stops_seen:                 # 最初の質問から戻る: 点検の結果へ
                self.stops_seen = False
                self.next_step()
            return
        question, answer = self.history.pop()
        self.answered = max(self.answered - 1, 0)
        try:
            self._reload()
        except Exception as exc:
            log_local_exception("question_flow_back", exc)
            self._show_message("確かめられませんでした", "顧問先の設定とファイルを確かめてください。")
            return
        self.previous_answer, self.revisiting = answer, True
        try:
            self._show_question(question, len(self._remaining()) + 1)
        finally:
            self.previous_answer, self.revisiting = None, False

    def _error(self, what: str, why: str = "", how: str = "") -> None:
        show_notice(self.notice, "error", what, why, how)

    # ------------------------------------------------------------------ cards
    def _clear(self) -> QVBoxLayout:
        footer = self.footer
        footer.set_primary(None)
        footer.set_later(None)
        footer.set_back(self._back if not self.made and (self.history or self.stops_seen) else None)
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)      # すぐ外す（古いカードが重なって見えないように）
                widget.deleteLater()
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        self.body_layout.addWidget(card)
        self.body_layout.addStretch(1)
        return layout

    def _primary(self, text: str, slot) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("primaryButton")
        button.setMinimumHeight(44)
        button.clicked.connect(slot)
        return button

    def _show_message(self, title: str, text: str) -> None:
        layout = self._clear()
        self.progress.setText(title)
        layout.addWidget(_label(text))

    def _show_question(self, question: qf.Question, remaining: int) -> None:
        total = self.answered + remaining
        self.progress.setText(qf.progress_text(self.answered, total, self._file_journals()))
        layout = self._clear()
        kind_text = qf.KIND_TEXT[question.kind]
        layout.addWidget(_label(kind_text, "detailText"))
        title = _label(question.title, "pageTitle")
        title.setAccessibleName(question.title)
        layout.addWidget(title)
        if question.journals and question.kind not in (qf.SAME_NAME, qf.TAX_VERIFIED):
            layout.addWidget(_label(f"今月この{'税区分' if question.kind == qf.TAX else '科目'}を使う仕訳: {question.journals:,}件",
                                    "detailText"))
        if question.detail:
            layout.addWidget(_label(question.detail, "detailText"))
        self.current, self.current_answer = question, None
        if self.revisiting:
            layout.addWidget(_label("前に答えた内容を選んであります。変えるときは選び直して「次へ」を押してください"
                                    "（押すまでは何も変わりません）。", "detailText"))
        else:
            self.footer.set_later(lambda q=question: self._skip(q))
        if self.revisiting and question.kind in (qf.SAME_NAME, qf.TAX_VERIFIED):
            self._card_revisit_list(layout, question)
            return
        getattr(self, f"_card_{question.kind.lower()}")(layout, question)

    def _card_new_account(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self.choice_buttons: list[tuple[QRadioButton, str]] = []
        for choice in question.choices:
            radio = QRadioButton(f"{choice.label}　（{choice.note}）" if choice.note else choice.label)
            radio.setMinimumHeight(36)
            layout.addWidget(radio)
            self.choice_buttons.append((radio, choice.target))
        other_row = QHBoxLayout()
        self.other_radio = QRadioButton("ほかの科目から探す:")
        self.other_combo = QComboBox()
        self.other_combo.setEditable(True)                 # 名前を打つと絞り込める
        self.other_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.other_combo.addItem("（選んでください）", None)
        for choice in question.all_targets:
            self.other_combo.addItem(choice.label, choice.target)
        self.other_combo.currentIndexChanged.connect(lambda _i: self.other_radio.setChecked(True))
        other_row.addWidget(self.other_radio)
        other_row.addWidget(self.other_combo, 1)
        layout.addLayout(other_row)
        # 推奨（先頭）は選んだ状態で見せない: 選ぶのは人（初期は空）。戻ったときだけ前の答えを選んでおく
        buttons = QHBoxLayout()
        self.footer.set_primary("次へ →", lambda: self._answer_account(question), enabled=False)
        self.answer_button = self.footer.primary_button
        for radio, _target in self.choice_buttons:
            radio.toggled.connect(self._update_answer_button)
        self.other_radio.toggled.connect(self._update_answer_button)
        self.other_combo.currentIndexChanged.connect(self._update_answer_button)
        self._add_register_button(buttons, question)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self._select_previous(self.previous_answer)
        layout.addWidget(_label("選んだ対応は、この顧問先に覚えます。来月からは聞きません。", "detailText"))

    def _select_previous(self, target) -> None:
        if not target:
            return
        for radio, choice in self.choice_buttons:
            if choice == target:
                radio.setChecked(True)
                return
        index = self.other_combo.findData(target)
        if index >= 0:
            self.other_combo.setCurrentIndex(index)
            self.other_radio.setChecked(True)

    def _add_register_button(self, buttons: QHBoxLayout, question: qf.Question) -> None:
        register = QPushButton("JDL にない科目なので、JDL に作る（手順書の画面へ）")
        register.setObjectName("subtleButton")
        register.clicked.connect(lambda: self._open_existing(question, "accounts"))
        buttons.addWidget(register)

    def _chosen_target(self) -> str | None:
        for radio, target in self.choice_buttons:
            if radio.isChecked():
                return target
        if self.other_radio.isChecked():
            return self.other_combo.currentData()
        return None

    def _update_answer_button(self, *_args) -> None:
        target = self._chosen_target()
        self.answer_button.setEnabled(target is not None)
        if target is not None:
            label = self.labeler(target) if self.labeler else target
            self.answer_button.setText(f"「{label}」にして次へ →")
        else:
            self.answer_button.setText("次へ →")

    def _answer_account(self, question: qf.Question) -> None:
        target = self._chosen_target()
        if target is None:
            return
        self.current_answer = target
        self._apply({question.keys[0]: target})

    def _checklist(self, layout: QVBoxLayout, question: qf.Question, headers: list[str], unit: str, save) -> None:
        """名前が同じ科目・確かめた税区分: 1枚の一覧。各行にチェック（違うものだけ外す）。ボタンに件数."""
        table = QTableWidget(len(question.rows), 4)
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.list_checks: list[tuple[QTableWidgetItem, str]] = []
        for row, (key, source, target, journals) in enumerate(question.rows):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            tick.setCheckState(Qt.CheckState.Checked)
            table.setItem(row, 0, tick)
            table.setItem(row, 1, QTableWidgetItem(source))
            table.setItem(row, 2, QTableWidgetItem(target))
            table.setItem(row, 3, QTableWidgetItem(f"{journals:,}件"))
            self.list_checks.append((tick, key))
        table.resizeColumnsToContents()
        table.setMinimumHeight(min(72 + 32 * len(question.rows), 400))
        layout.addWidget(table)
        def chosen() -> None:
            keys = [k for t, k in self.list_checks if t.checkState() == Qt.CheckState.Checked]
            self.declined.update(k for t, k in self.list_checks if t.checkState() != Qt.CheckState.Checked)
            self.current_answer = tuple(keys)
            save(keys)

        self.footer.set_primary(" ", chosen)
        self.list_button = self.footer.primary_button

        def update(*_args) -> None:
            count = sum(t.checkState() == Qt.CheckState.Checked for t, _k in self.list_checks)
            self.list_button.setText(f"{count}{unit}をこの対応で覚えて次へ →")
            self.list_button.setEnabled(count > 0)

        table.itemChanged.connect(update)
        update()

    def _card_revisit_list(self, layout: QVBoxLayout, question: qf.Question) -> None:
        """戻ったときの一覧: 覚えた行を見せるだけ（一覧で外しても、覚えた対応は消えないため）.
        1つだけ変えるときは今の確認画面で直す."""
        saved = set(self.previous_answer or ())
        rows = [row for row in question.rows if row[0] in saved]
        layout.addWidget(_label(f"この一覧で {len(rows)}{'種類' if question.kind == qf.TAX_VERIFIED else '件'}を覚えました。"))
        for _key, source, target, _journals in rows:
            layout.addWidget(_label(f"・{source} → {target}", "detailText"))
        fix = QPushButton("1つだけ変える（確認画面を開く）")
        fix.setObjectName("subtleButton")
        fix.clicked.connect(lambda: self.window_._confirm_current_csv(
            only="tax" if question.kind == qf.TAX_VERIFIED else "mapping"))
        layout.addWidget(fix, 0, Qt.AlignmentFlag.AlignLeft)
        self.current_answer = self.previous_answer
        self.footer.set_primary("このまま次へ →", self._answered)

    def _card_same_name(self, layout: QVBoxLayout, question: qf.Question) -> None:
        targets = self._same_name_targets()
        self._checklist(layout, question, ["使う", f"{self.SOURCE_NAME} の科目", "JDL の科目", "今月の仕訳"], "件",
                        lambda keys: keys and self._apply({key: targets[key] for key in keys}))
        layout.addWidget(_label("入れているのは、名前が JDL の1つの科目と完全に同じものだけです"
                                "（前回の対応先・JDL に同じ名前が2つある科目は、1つずつお聞きします）。", "detailText"))

    def _same_name_targets(self) -> dict[str, str]:
        return {item.key: item.exact_candidate for item in self.review.items}

    def _card_tax_verified(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self._checklist(layout, question, ["使う", "MF の税区分", "JDL での入れ方", "今月の行"], "種類",
                        lambda keys: keys and self._answer_taxes(tuple(keys)))

    def _answer_taxes(self, sources: tuple[str, ...]) -> None:
        state = self.controller.confirm_company_tax_mappings(self.company_id, sources)
        if state.developer_error is not None:
            self._error("答えを覚えられませんでした", state.user_message, "もう一度押すか、いったん閉じて開き直してください。")
            return
        self._answered()

    def _apply(self, selections: dict[str, str]) -> None:
        try:
            self.controller.apply_company_mapping_updates(self.review, selections, set(selections))
        except Exception as exc:
            log_local_exception("question_flow_apply", exc)
            self._error("答えを覚えられませんでした", "選んだあとで、ファイルか顧問先の設定が変わった可能性があります。",
                        "ファイルが変わっていないか確かめて、もう一度開いてください。")
            return
        self._answered()

    def _card_tax(self, layout: QVBoxLayout, question: qf.Question) -> None:
        buttons = QHBoxLayout()            # 2つとも答え: 帯の主ボタンは出さない（推奨を置かない）
        yes_text = "はい、この入れ方で次へ →"
        yes = QPushButton(yes_text)    # 確かめていない入れ方: 推奨として大きく出さない（全体レビューの条件4）
        yes.setMinimumHeight(40)
        yes.clicked.connect(lambda: self._answer_tax(question))
        buttons.addWidget(yes)
        again = QPushButton("違う（今の確認画面で選び直す）")
        again.setMinimumHeight(40)
        again.clicked.connect(lambda: self._open_existing(question, "tax"))
        buttons.addWidget(again)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _answer_tax(self, question: qf.Question) -> None:
        self.current_answer = "yes"
        state = self.controller.confirm_company_tax_mapping(self.company_id, question.source_value)
        if state.developer_error is not None:
            self._error("答えを覚えられませんでした", state.user_message, "もう一度押すか、いったん閉じて開き直してください。")
            return
        self._answered()

    def _card_tax_context(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self.footer.set_primary("JDL の税の設定を選ぶ →", lambda: self._open_tax_context(question))

    def _open_tax_context(self, question: qf.Question) -> None:
        from .main_window import JdlTaxContextConfirmationDialog

        if JdlTaxContextConfirmationDialog(self.controller, self.company_id, self).exec() == QDialog.DialogCode.Accepted:
            self._answered()
        else:
            self._skip(question)

    def _card_other_screen(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self.footer.set_primary("確認画面を開く →", lambda: self._open_existing(question, question.initial_tab))

    def _open_existing(self, question: qf.Question, tab: str | None) -> None:
        """今の確認画面（科目・補助・摘要・税区分）をそのまま開く。閉じたら問いを作り直す."""
        only = "tax" if tab == "tax" else "mapping"
        self.window_._confirm_current_csv(only=only, initial_tab=None if tab == "tax" else tab)
        before = self._id(question)
        self._reload()
        if any(self._id(q) == before for q in self.plan.questions):
            self.skipped.add(before)          # 答えなかった: 同じ問いをくり返さない
        else:
            self.answered += 1
        self.next_step()

    # ------------------------------------------------------------------ stops / make / done
    def _show_stops(self, stops) -> None:
        self.progress.setText("点検の結果")
        layout = self._clear()
        count = stops.journal_count
        makeable = self._makeable()
        head = (f"{makeable:,}仕訳は作れます。{count:,}仕訳は、このアプリではまだ作れません。"
                if makeable is not None else f"{count:,}仕訳は、このアプリではまだ作れません。")
        layout.addWidget(_label(head, "pageTitle"))
        layout.addWidget(_label(
            "JDL で正しく入ることを、まだ確かめていない取引の形です。あなたの操作が足りないわけではありません。"
            "この仕訳だけ JDL に手で入力してください（一覧を印刷できます）。"))
        if getattr(stops, "notes", ()):
            for note in stops.notes:
                layout.addWidget(_label(note, "detailText"))
        buttons = QHBoxLayout()
        self.footer.set_primary("わかりました。質問へ進む →", self._stops_ok)
        show = QPushButton("作れない仕訳の一覧を見る・印刷する")
        show.clicked.connect(self.window_.open_month_stops)
        buttons.addWidget(show)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _stops_ok(self) -> None:
        self.stops_seen = True
        self.next_step()

    def _show_make(self) -> None:
        state = self.controller.state
        self.progress.setText("質問は終わりました" if not self.skipped else "残りは「あとで」にした質問です")
        layout = self._clear()
        if self.skipped:
            layout.addWidget(_label(f"「あとで」にした質問が {len(self.skipped)}つあります。答えないと作れません。"))
            self.footer.set_primary("「あとで」にした質問に戻る →", self._retry_skipped)
            return
        summary = state.conversion_summary
        recognition = state.file_recognition
        stops = self._stops()
        partial = bool(stops is not None and getattr(stops, "can_exclude", False))
        if not partial and (summary is None or not state.conversion_available):
            layout.addWidget(_label("まだ作れません。", "pageTitle"))
            reason = hv.convert_button_reason(state, False)
            layout.addWidget(_label(reason or state.user_message))
            return
        if partial:
            journals = self._makeable() or 0
        else:
            journals = summary.simple_journal_count + summary.compound_journal_count
        first = getattr(recognition, "period_start", None)
        last = getattr(recognition, "period_end", None)
        layout.addWidget(_label(qf.make_title(self.client, first, last, journals), "pageTitle"))
        output = state.selected_output_file
        if output is not None:
            layout.addWidget(_label(f"作る場所: {output.parent}\nファイル名: {output.name}（同じ名前のファイルは上書きしません）",
                                    "detailText"))
        candidates = getattr(summary, "opening_balance_candidates", ()) if summary is not None else ()
        self.opening_check = None
        if candidates and not partial:
            from accounting_converter.application.opening_balance_check import ACKNOWLEDGE_TEXT

            layout.addWidget(_label(
                f"期首の残高かもしれない仕訳が {len(candidates)}件あります。JDL に期首残高をすでに入れているなら、"
                "二重になります。確かめてからチェックしてください。"))
            self.opening_check = QCheckBox(ACKNOWLEDGE_TEXT)
            self.opening_check.setChecked(state.opening_balance_acknowledged)
            layout.addWidget(self.opening_check)
        make_text = f"{journals:,}仕訳の取込ファイルを作る"
        if partial:
            make_text = f"作れない仕訳を外して、{journals:,}仕訳で作る（確認の画面へ）"
        self.footer.set_primary(make_text, lambda: self._make(partial))
        self.make_button = self.footer.primary_button
        if self.opening_check is not None:
            self.opening_check.toggled.connect(self._opening_toggled)
            self._opening_toggled(self.opening_check.isChecked())

    def _opening_toggled(self, checked: bool) -> None:
        self.window_._opening_balance_toggled(checked)
        self.make_button.setEnabled(bool(checked) and self.controller.state.conversion_available)

    def _retry_skipped(self) -> None:
        self.skipped.clear()
        self.next_step()

    def _make(self, partial: bool) -> None:
        if partial:
            self.window_._open_mf_ready_only()
            done = hv.partial_output(self.controller.state) is not None
        else:
            self.window_._prepare_if_complete()
            state = self.controller.execute_conversion(True)
            self.window_._render(state)
            presentation = state.result_presentation
            done = bool(presentation is not None and presentation.successful)
            if not done:
                self._error("取込ファイルを作れませんでした", state.user_message,
                            "何も上書きしていません。理由を直してから、もう一度「作る」を押してください。")
        if done:
            self.made = True
            self._show_done(partial)

    def _show_done(self, partial: bool) -> None:
        state = self.controller.state
        self.progress.setText("できました")
        layout = self._clear()
        if partial:
            result = hv.partial_output(state)
            path = getattr(result, "output_path", None)
        else:
            path = state.result_presentation.output_path if state.result_presentation else None
        layout.addWidget(_label(f"JDL 取込ファイルを作りました: {path.name if path else ''}", "pageTitle"))
        layout.addWidget(_label(
            "1. JDL でこの顧問先を開き、「CSV入力」からこのファイルを選ぶ\n"
            "2. 取り込んだ件数が合っているか確かめる\n"
            "3. 下の「JDLと見比べる確認表を作る（印刷用）」で、JDL の仕訳と見比べる"
            + ("\n4. 外した仕訳は、手入力の一覧を見て JDL に手で入れる" if partial else "")))
        sheet = QPushButton("JDLと見比べる確認表を作る（印刷用）")
        sheet.setMinimumHeight(40)
        sheet.clicked.connect(lambda: self._make_check_sheet(partial))
        row = QHBoxLayout()
        row.addWidget(sheet)
        row.addWidget(help_button(self))        # JDL での取込の手順（CSV入力・退避）
        row.addStretch(1)
        layout.addLayout(row)
        self.sheet_button = sheet
        self.footer.set_back(None)
        self.stop_button.setVisible(False)
        # 外して作ったときはホームへ戻る（③ には確認表のボタンが出ないため、ここで作れるようにした）
        self.footer.set_primary("閉じる（今月の取込へ）" if partial else "閉じる（結果の画面へ）", self.accept)

    def _make_check_sheet(self, partial: bool) -> None:
        """確認表は今の口のまま: 全件 = 結果の画面と同じ、外して作った = 外して作る窓と同じ（外した件数つき）."""
        if partial:
            dialog = getattr(self.window_, "last_mf_ready_only", None)
            if dialog is not None and getattr(dialog, "result", None) is not None:
                dialog.make_check_sheet()
            return
        self.window_._make_check_sheet()
