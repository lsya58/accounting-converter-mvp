"""今月の取込: 質問カードの窓（1問1枚。答えると次へ。最後に「作る」）.

判定・保存・出力は今の口をそのまま呼ぶだけ:
- 科目: controller.apply_company_mapping_updates（答えた1行だけ。残りは未確認のまま）
- 税区分: controller.confirm_company_tax_mapping（1種類ずつ）
- 作る: controller.execute_conversion（今の「③ 取込ファイルを作る」と同じ）
- 補助科目・摘要: controller.apply_company_mapping_updates（答えた1行だけ。12/19 パイロットのあと、カードにした）
- JDL にない科目・補助: 手順書（application.jdl_account_registration.render_entry_guide）を作って保存する。
  JDL で足したら、科目一覧PDFを読み直す（今の「科目一覧PDFを読み直す」の口）。
答えは押したときにその場で保存する（窓を×で閉じても、答えた分は残る）。
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QLineEdit,
    QMessageBox,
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
from accounting_converter.ui import month_stops_view as msv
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
        self.guides: list = []            # このあいだに作った手順書（JDL に足す科目・補助）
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
    def next_step(self, keep_notice: bool = False) -> None:
        if not keep_notice:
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
        register = QPushButton("JDL にない科目なので、JDL に足す（手順書を作る）")
        register.setObjectName("subtleButton")
        register.clicked.connect(lambda: self._register_guide(question))
        buttons.addWidget(register)

    # ------------------------------------------------------------------ JDL に足す（手順書）
    def _register_requests(self, question: qf.Question):
        """手順書に書く1件（科目なら親科目の候補つき、補助なら親科目と空いている補助コード）."""
        from accounting_converter.application.jdl_account_registration import AccountRequest, SubaccountRequest

        item = next((i for i in self.review.items if i.key == question.keys[0]), None)
        if question.kind == qf.SUBACCOUNT:
            code, name = self._parent_code_name(question.parent_target)
            return [], [SubaccountRequest(code, name, self._free_sub_code(item, question.parent_target),
                                          question.source_value)]
        candidates = tuple(getattr(item, "candidates", ())) if item is not None else ()
        parent = candidates[0] if candidates else None
        source = item.source_value if item is not None else question.title
        return [AccountRequest(getattr(parent, "code", "") or "", getattr(parent, "name", "") or "", source)], []

    def _master(self):
        try:
            return self.controller.company_mapping_update_service.master_observation(self.review.context_path)
        except Exception as exc:                       # 読めない: コードは空欄にして、手順書で選んでもらう
            log_local_exception("question_flow_master", exc)
            return None

    def _parent_code_name(self, target: str) -> tuple[str, str]:
        """JDL の科目のキー（「名前」または「コード 名前」）→ (コード, 名前). 決まらなければコードは空欄."""
        head, _sep, rest = target.partition(" ")
        if head.isdigit() and rest:
            return head, rest
        master = self._master()
        codes = [item.code for item in getattr(master, "printed_accounts", ()) if item.name == target]
        return (codes[0] if len(codes) == 1 else ""), target

    def _free_sub_code(self, item, parent_target: str) -> str:
        """手順書に書く補助コードの案（その科目の補助の一番大きいコード + 1。JDL で空いているかは手順書で確かめる）."""
        code, _name = self._parent_code_name(parent_target)
        master = self._master()
        used = [int(sub.code) for sub in getattr(master, "subaccounts", ())
                if sub.parent_account_code == code and str(sub.code).isdigit()]
        return str(max(used, default=0) + 1)

    def _register_guide(self, question: qf.Question) -> None:
        from accounting_converter.application.jdl_account_registration import render_entry_guide

        accounts, subs = self._register_requests(question)
        if subs and not question.parent_has_subs:
            answer = QMessageBox.question(
                self, "JDL の今までの仕訳が補助へ移ります",
                f"JDL の「{question.parent_target}」には、まだ補助がありません。\n"
                "JDL では、補助のない科目に最初の補助を足すと、その科目の今までの仕訳がすべてその補助へ移ります。\n"
                "補助ごとに分けなくてよいなら、「補助なしで、親科目だけで入れる」を選んでください。\n\n"
                "それでも手順書を作りますか？（足すかどうかは税理士が決めてください）",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                return
        path = self.ask_guide_path()
        if path is None:
            return
        try:
            with path.open("x", encoding="utf-8-sig", newline="") as handle:   # 既存のファイルは上書きしない
                handle.write(render_entry_guide(accounts, subs, parent_is_suggestion=bool(accounts)))
        except OSError as error:
            self._error("手順書を保存できませんでした", str(error), "別の場所か、別の名前を選んでください。")
            return
        self.guides.append(path)
        show_notice(self.notice, "info", f"手順書を保存しました: {path.name}",
                    "このとおりに JDL で足してから、「科目一覧PDFを読み直す」で、足したあとの科目一覧を読み込んでください。",
                    "読み直すまで、この質問は「あとで」にしておきます（ほかの質問は続けられます）。")
        self.skipped.add(self._id(question))
        self.next_step(keep_notice=True)

    def ask_guide_path(self):
        """手順書の保存先（テストは置き換える）."""
        from .file_dialogs import choose_new_file

        path, existing = choose_new_file(self, "JDL に足す科目・補助の手順書を保存", "テキスト (*.txt)", suffix=".txt")
        if path is not None and existing:
            self._error("保存できません", "同じ名前のファイルがあります。", "別の名前を選んでください。")
            return None
        return path

    def _reread_pdf(self) -> None:
        """JDL で足したあと: 科目一覧PDFを読み直す（今の口: 顧問先の設定の「科目一覧PDFを読み直す」と同じ）."""
        self.window_._refresh_master_from_page(self.company_id)
        self.skipped.clear()
        self.next_step()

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

    def _card_subaccount(self, layout: QVBoxLayout, question: qf.Question) -> None:
        """補助科目: JDL の補助に合わせる／補助なしで入れる／JDL に補助を足す（手順書）."""
        self.choice_buttons = []
        for choice in question.choices:
            text = f"{choice.label}　（{choice.note}）" if choice.note else choice.label
            radio = QRadioButton(text)
            radio.setMinimumHeight(36)
            layout.addWidget(radio)
            self.choice_buttons.append((radio, choice.target))
        if not question.choices:
            layout.addWidget(_label("JDL のこの科目に、選べる補助がありません。JDL に補助を足すか、"
                                    "「あとで答える」にしてください。"))
        self.other_radio = QRadioButton()          # 補助は「ほかから探す」を出さない（親科目の補助だけが候補）
        self.other_radio.setVisible(False)
        self.other_combo = QComboBox()
        self.footer.set_primary("次へ →", lambda: self._answer_subaccount(question), enabled=False)
        self.answer_button = self.footer.primary_button
        for radio, _target in self.choice_buttons:
            radio.toggled.connect(self._update_sub_button)
        buttons = QHBoxLayout()
        if not question.default_sub:
            register = QPushButton("JDL にない補助なので、JDL に補助を足す（手順書を作る）")
            register.setObjectName("subtleButton")
            register.clicked.connect(lambda: self._register_guide(question))
            buttons.addWidget(register)
        if self.guides:
            again = QPushButton("JDL で足したので、科目一覧PDFを読み直す")
            again.setObjectName("subtleButton")
            again.clicked.connect(self._reread_pdf)
            buttons.addWidget(again)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self._select_previous(self.previous_answer)
        layout.addWidget(_label("選んだ対応は、この顧問先に覚えます。来月からは聞きません。", "detailText"))

    def _update_sub_button(self, *_args) -> None:
        target = self._chosen_target()
        self.answer_button.setEnabled(target is not None)
        if target == qf.PARENT_ONLY:
            self.answer_button.setText("補助なしで入れて次へ →")
        elif target is not None:
            self.answer_button.setText(f"「{target}」にして次へ →")
        else:
            self.answer_button.setText("次へ →")

    def _answer_subaccount(self, question: qf.Question) -> None:
        target = self._chosen_target()
        if target is None:
            return
        self.current_answer = target
        self._apply({question.keys[0]: target})

    def _card_description(self, layout: QVBoxLayout, question: qf.Question) -> None:
        """摘要: 元の摘要と、JDL に入れる摘要（案を入れてある。人が確かめて直す）."""
        layout.addWidget(_label("MF の摘要:", "detailText"))
        original = QLineEdit(question.source_value)
        original.setReadOnly(True)
        layout.addWidget(original)
        layout.addWidget(_label("JDL に入れる摘要（全角32文字・半角64文字まで）:", "detailText"))
        self.description_edit = QLineEdit(self.previous_answer or question.suggestion)
        layout.addWidget(self.description_edit)
        self.description_state = _label("", "detailText")
        layout.addWidget(self.description_state)
        self.footer.set_primary("この摘要で次へ →", lambda: self._answer_description(question), enabled=False)
        self.answer_button = self.footer.primary_button
        self.description_edit.textChanged.connect(self._update_description_button)
        self._update_description_button()

    def _update_description_button(self, *_args) -> None:
        from accounting_converter.application.description_replacement import replacement_is_valid
        from accounting_converter.application.moneyforward_description_replacement import unsafe_description_positions

        text = self.description_edit.text()
        ok = replacement_is_valid(text) and not unsafe_description_positions(text)
        self.answer_button.setEnabled(ok)
        self.description_state.setText(
            f"{len(text)}文字。JDL にこのまま入ります。" if ok else
            f"{len(text)}文字。このままでは JDL に入りません（長すぎる・JDL で化ける文字・空欄のどれか）。")

    def _answer_description(self, question: qf.Question) -> None:
        text = self.description_edit.text()
        self.current_answer = text
        key = question.keys[0]
        try:
            self.controller.apply_company_mapping_updates(self.review, {}, set(), {key: text}, {key})
        except Exception as exc:
            log_local_exception("question_flow_description", exc)
            self._error("答えを覚えられませんでした", "摘要の長さか文字を確かめてください。",
                        "直してから、もう一度「次へ」を押してください。")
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
        layout.addWidget(_label("何が起きたか", "sectionTitle"))
        for reason, journals in msv.reason_groups(stops)[:5]:
            layout.addWidget(_label(f"・{qf.plain_stop_reason(reason)}（{journals:,}仕訳）", "detailText"))
        layout.addWidget(_label(
            "JDL で正しく入ることを、まだ確かめていない取引の形です。あなたの操作が足りないわけではありません。",
            "detailText"))
        if getattr(stops, "notes", ()):
            for note in stops.notes:
                layout.addWidget(_label(note, "detailText"))
        layout.addWidget(_label("先生がやること", "sectionTitle"))
        tax_rows = any(getattr(row, "kind", "") == msv.KIND_TAX for row in stops.rows)
        layout.addWidget(_label(
            "この仕訳だけ JDL に手で入力してください（下のボタンで一覧を印刷できます）。ほかの仕訳は、質問に答えると作れます。"))
        if tax_rows:
            # 12/19 パイロット: アプリの JDL税設定が JDL の会社設定と違うと、確かめた税区分もこの止まり方になる
            layout.addWidget(_label(
                "税区分で止まっているときは、先にこの顧問先の「JDL税設定」が JDL の会社設定と同じか確かめてください。"
                "違っていると、本当は作れる仕訳も止まります。", "detailText"))
        buttons = QHBoxLayout()
        self.footer.set_primary("わかりました。質問へ進む →", self._stops_ok)
        show = QPushButton("作れない仕訳の一覧を見る・印刷する")
        show.clicked.connect(self.window_.open_month_stops)
        buttons.addWidget(show)
        if tax_rows:
            check = QPushButton("JDL税設定を確かめる")
            check.setObjectName("subtleButton")
            check.clicked.connect(self._recheck_tax_context)
            buttons.addWidget(check)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _show_blocked_tax(self, layout: QVBoxLayout, blocked: tuple[str, ...]) -> None:
        """この顧問先の JDL税設定では、まだ書けない税区分がある（12/19 パイロット: ここで「まだ作れません」だけが出た）."""
        layout.addWidget(_label("まだ作れません。", "pageTitle"))
        layout.addWidget(_label("何が起きたか", "sectionTitle"))
        layout.addWidget(_label(
            "次の税区分は、この顧問先の JDL税設定では、JDL に正しく入るかをまだ確かめていません: "
            + "、".join(f"「{name}」" for name in blocked) + "。"))
        layout.addWidget(_label("先生がやること", "sectionTitle"))
        layout.addWidget(_label(
            "1. まず、この顧問先の「JDL税設定」が、JDL の会社設定（消費税の設定）と同じか確かめてください。"
            "違っていると、本当は作れる税区分もここで止まります。"))
        layout.addWidget(_label(
            "2. 同じなのに止まるときは、この税区分を使う仕訳を元のソフトで確かめ、JDL に手で入力してください。"
            "対応を広げられるか、こちらで確かめます。", "detailText"))
        buttons = QHBoxLayout()
        check = QPushButton("JDL税設定を確かめる")
        check.setObjectName("primaryButton")
        check.setMinimumHeight(44)
        check.clicked.connect(self._recheck_tax_context)
        buttons.addWidget(check)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _recheck_tax_context(self) -> None:
        """止まりの画面から: JDL税設定の窓を開く（変えたら、止まりを作り直す）."""
        from .main_window import JdlTaxContextConfirmationDialog

        if JdlTaxContextConfirmationDialog(self.controller, self.company_id, self).exec() == QDialog.DialogCode.Accepted:
            self.window_._refresh_current_csv_readiness()
            self.next_step()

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
        if not partial and getattr(self.plan, "blocked_tax", ()):
            self._show_blocked_tax(layout, self.plan.blocked_tax)
            return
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
