"""freee・弥生 Next の今月のファイルを、MF→JDL と同じ質問カードの窓で JDL 取込ファイルにする.

窓・カードの並べ方・見出し・「あとで」「ここでやめる」・作るカードは QuestionFlowDialog のまま。
違うのは問いの作り元（application.client_conversion と question_flow.build_conversion_questions）と保存先
（顧問先ごとの記憶。このPCの中だけ）だけ。判定と書き出しは journal_conversion をそのまま呼ぶ。
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from accounting_converter.application import client_conversion as ccv
from accounting_converter.application import import_check_sheet as ics
from accounting_converter.application import journal_conversion as jc
from accounting_converter.application import monthly_import as mi
from accounting_converter.application import sheet_choices as sc
from accounting_converter.infrastructure.local_diagnostic_log import log_local_exception
from accounting_converter.ui import question_flow as qf

from .question_dialog import QuestionFlowDialog, _label

OPTION_KINDS = frozenset({qf.SOURCE_SOFTWARE, qf.DESCRIPTION_OPTION, qf.DROP_MANAGEMENT_NO, qf.INDIVIDUAL_METHOD})
PRELIMINARY_TITLE = "はじめに：このファイルの読み方を1つ決めます（この顧問先で1回だけ）"
KEEP_DEFAULT_KEY = "journal_conversion/keep_name_default"   # 今の変換の窓と同じ「元の科目名を摘要に残す」の既定


def _keep_name_default() -> bool:
    from .review_layout import app_settings

    return str(app_settings().value(KEEP_DEFAULT_KEY, "true")).lower() == "true"


class ConversionQuestionFlowDialog(QuestionFlowDialog):
    """window = AccountingConverterMainWindow. output = 作る場所の候補（同じ名前があれば作る時に _2 … を付ける）."""

    def __init__(self, window, *, company_id: str, client: str, path: Path, source: str, output_folder: Path,
                 labeler=None, store: ccv.ClientStore | None = None, today: date | None = None) -> None:
        self._given = (company_id, client, path, source, output_folder, store, today)
        super().__init__(window, labeler)

    # ------------------------------------------------------------------ data
    def _init_source(self) -> None:
        company_id, client, path, source, folder, store, today = self._given
        self.company_id, self.client, self.path, self.source = company_id, client, path, source
        self.output_folder = folder
        self.today = today or date.today()
        self.store = store or ccv.ClientStore()
        self.SOURCE_NAME = {"freee": "freee", "yayoi_next": "弥生"}.get(source, source)
        self.sheet: str | None = None
        self.carried_over = False
        self.inspection: ccv.Inspection | None = None
        self.inspection_key = None
        self.result: jc.ConversionResult | None = None
        self.saved_path: Path | None = None
        self.blocked = ""
        try:
            self.facts = ccv.file_facts(source, path)
        except (ValueError, OSError) as error:
            self.facts = ccv.FileFacts(0)
            self.blocked = f"このファイルを読めませんでした。何も作っていません。\n{error}"
        self.setup = ccv.setup_from_context(self.controller.company_tax_context(company_id)) if company_id else \
            ccv.setup_from_context(None)

    def _file_journals(self) -> int | None:
        return self.facts.journals or None

    def next_step_title(self) -> str:
        return f"{self.client} ・ 今月の取込（{self.SOURCE_NAME}）" if self.client else f"今月の取込（{self.SOURCE_NAME}）"

    def _request(self) -> jc.ConversionRequest:
        return ccv.request_for(self.setup, self.source, self.path, self.answers)

    def _reload(self) -> None:
        self.answers = self.store.load_answers(self.client, self.source)
        # 摘要・管理番号などの答えで、ファイルの読み方が変わる（freee は答える前に読むとファイル全体が止まる）。先に聞く
        options = qf.build_conversion_questions(
            (), self.setup, source=self.source, answers=self.answers, facts=self.facts, labeler=self.labeler)
        if any(self._id(q) not in self.skipped for q in options.questions):
            self.rows = {}
            self.plan = options
            return
        request = self._request()
        if self.sheet is None:
            self.sheet, self.carried_over = ccv.build_sheet(request, self.store.load_sheet(self.client, self.source))
        rows = ccv.sheet_rows(self.sheet)
        self.rows = {str(row.index): row for row in rows}
        self.plan = qf.build_conversion_questions(
            rows, self.setup, source=self.source, answers=self.answers, facts=self.facts,
            labeler=self.labeler, declined=frozenset(self.declined))

    def _inspect(self) -> ccv.Inspection | None:
        """科目のほかの理由で作れない仕訳（摘要・管理番号の答えで変わるので、答えが変わったら数え直す）."""
        key = (self.answers.carry_description, self.answers.drop_reference, self.answers.individual_confirmed)
        if self.inspection is None or self.inspection_key != key:
            self.inspection = ccv.inspect(self.setup, self._request())
            self.inspection_key = key
        return self.inspection

    # ------------------------------------------------------------------ flow
    def next_step(self) -> None:
        self.setWindowTitle(self.next_step_title())
        if self.blocked or self.setup.problems:
            self._show_blocked()
            return
        try:
            self._reload()
            remaining = self._remaining()
            if remaining and remaining[0].kind in OPTION_KINDS:
                self._show_question(remaining[0], len(remaining))
                return
            if self.answers.individual_confirmed is False or self.answers.from_yayoi_next is False:
                self._show_blocked()
                return
            inspection = self._inspect()
        except (ValueError, OSError) as error:
            log_local_exception("conversion_question_reload", error)
            self.blocked = f"このファイルを読めませんでした。何も作っていません。\n{error}"
            self._show_blocked()
            return
        if not self.stops_seen and inspection.stops:
            self._show_stops(inspection)
            return
        if remaining:
            self._show_question(remaining[0], len(remaining))
            return
        self._show_make()

    def _show_blocked(self) -> None:
        self.progress.setText("まだ作れません")
        layout = self._clear()
        reasons = [self.blocked] if self.blocked else list(self.setup.problems)
        if getattr(self, "answers", None) is not None and self.answers.from_yayoi_next is False:
            reasons = ["デスクトップ版の弥生会計から書き出したファイルは、まだ確かめていないため作れません。"]
        if getattr(self, "answers", None) is not None and self.answers.individual_confirmed is False:
            reasons = ["元の会社が個別対応方式でないときは、JDL の個別対応方式の会社へは、まだ作れません"
                       "（用途区分を自動では振り分けないため）。"]
        answers = getattr(self, "answers", None)
        layout.addWidget(_label("\n".join(reasons), "pageTitle"))
        layout.addWidget(_label("あなたの操作が足りないわけではありません。何も作っていません。", "detailText"))
        if self.blocked and answers is not None and False in (answers.carry_description, answers.drop_reference):
            fix = QPushButton("摘要・管理番号の答えを直す")
            fix.clicked.connect(self._reset_freee_options)
            layout.addWidget(fix, 0, Qt.AlignmentFlag.AlignLeft)
        if answers is not None and False in (answers.from_yayoi_next, answers.individual_confirmed) and not self.blocked:
            field = "from_yayoi_next" if answers.from_yayoi_next is False else "individual_confirmed"
            fix = QPushButton("答えを直す")
            fix.clicked.connect(lambda: self._change_option(field))
            layout.addWidget(fix, 0, Qt.AlignmentFlag.AlignLeft)
        if self.setup.problems and self.company_id and self.controller.company_tax_context_pending(self.company_id):
            layout.addWidget(self._primary("JDL の税の設定を選ぶ →", self._open_tax_context_then_retry), 0,
                             Qt.AlignmentFlag.AlignLeft)

    def _reset_freee_options(self) -> None:
        from dataclasses import replace

        self.store.save_answers(self.client, self.source, replace(self.answers, carry_description=None, drop_reference=None))
        self.blocked = ""
        self.next_step()

    def _open_tax_context_then_retry(self) -> None:
        from .main_window import JdlTaxContextConfirmationDialog

        if JdlTaxContextConfirmationDialog(self.controller, self.company_id, self).exec() == QDialog.DialogCode.Accepted:
            self.setup = ccv.setup_from_context(self.controller.company_tax_context(self.company_id))
            self.next_step()

    # ------------------------------------------------------------------ option cards（初回だけ・顧問先に覚える）
    def _save_answers(self, **changes) -> None:
        from dataclasses import replace

        self.store.save_answers(self.client, self.source, replace(self.answers, **changes))
        self.next_step()        # 「はじめに」の答えは質問の数に入れない（デザイナー 2026-12-11）

    def _show_question(self, question: qf.Question, remaining: int) -> None:
        super()._show_question(question, remaining)
        if question.kind in OPTION_KINDS:
            self.progress.setText(PRELIMINARY_TITLE)

    def _two_buttons(self, layout: QVBoxLayout, question: qf.Question, first: tuple[str, dict], second: tuple[str, dict]) -> None:
        """どちらも同じ大きさで出す（推奨を付けない）."""
        buttons = QHBoxLayout()
        for text, change in (first, second):
            button = QPushButton(text)
            button.setMinimumHeight(44)
            button.clicked.connect(lambda _checked=False, change=change: self._save_answers(**change))
            buttons.addWidget(button)
        later = QPushButton("あとで")
        later.clicked.connect(lambda: self._skip(question))
        buttons.addWidget(later)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def _card_source_software(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self._two_buttons(layout, question, ("はい、弥生会計 Next から書き出しました", {"from_yayoi_next": True}),
                          ("いいえ・分からない", {"from_yayoi_next": False}))

    def _card_description_option(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self._two_buttons(layout, question, ("摘要に入れる", {"carry_description": True}),
                          ("入れない（取引先のある仕訳は作れません）", {"carry_description": False}))

    def _card_drop_management_no(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self._two_buttons(layout, question, ("管理番号を外して作る", {"drop_reference": True}),
                          ("外さない（管理番号のある仕訳は作れません）", {"drop_reference": False}))

    def _card_individual_method(self, layout: QVBoxLayout, question: qf.Question) -> None:
        self._two_buttons(layout, question, ("はい、個別対応方式です", {"individual_confirmed": True}),
                          ("いいえ", {"individual_confirmed": False}))

    # ------------------------------------------------------------------ 科目（答えた1行だけを覚える）
    def _add_register_button(self, buttons: QHBoxLayout, question: qf.Question) -> None:
        later = _label("JDL に新しく作るときは、JDL で科目を登録し、「顧問先の設定」で JDL の科目一覧PDFを読み直してから、"
                       "もう一度ファイルを選んでください。", "detailText")
        self._register_note = later

    def _card_new_account(self, layout: QVBoxLayout, question: qf.Question) -> None:
        super()._card_new_account(layout, question)
        note = getattr(self, "_register_note", None)
        if note is not None:
            layout.addWidget(note)

    def _same_name_targets(self) -> dict[str, str]:
        found = {}
        for key, row in self.rows.items():
            target = self.setup.same_name_target(row.source)
            if target:
                found[key] = target
        return found

    def _apply(self, selections: dict[str, str]) -> None:
        keep = _keep_name_default()
        try:
            choices = {int(key): sc.Choice(target=target, keep_name=keep) for key, target in selections.items()}
            self.sheet = sc.apply_choices(self.sheet, choices, self.setup.accounts)
            self.store.save_sheet(self.client, self.source, self.sheet)
        except (ValueError, OSError) as exc:
            log_local_exception("conversion_question_apply", exc)
            QMessageBox.warning(self, "覚えられませんでした", f"答えを保存できませんでした。\n{exc}")
            return
        self._answered()

    # ------------------------------------------------------------------ stops / make / done
    def _show_stops(self, inspection: ccv.Inspection) -> None:
        self.progress.setText("点検の結果")
        layout = self._clear()
        layout.addWidget(_label(
            f"{inspection.makeable:,}仕訳は作れます。{inspection.stopped:,}仕訳は、このアプリではまだ作れません。", "pageTitle"))
        layout.addWidget(_label(
            "JDL で正しく入ることを、まだ確かめていない取引の形です。あなたの操作が足りないわけではありません。"
            "この仕訳だけ JDL に手で入力してください（作るときに一覧を横に保存します）。"))
        buttons = QHBoxLayout()
        buttons.addWidget(self._primary("わかりました。質問へ進む →", self._stops_ok))
        show = QPushButton("作れない仕訳の理由を見る")
        buttons.addWidget(show)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        table = QTableWidget(len(inspection.stops), 3)
        table.setHorizontalHeaderLabels(["理由", "次にやること", "仕訳"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for row, item in enumerate(inspection.stops):
            table.setItem(row, 0, QTableWidgetItem(item.reason))
            table.setItem(row, 1, QTableWidgetItem(item.next_action))
            table.setItem(row, 2, QTableWidgetItem(f"{item.journals:,}件"))
        table.resizeColumnsToContents()
        table.setMinimumHeight(min(72 + 32 * len(inspection.stops), 320))
        table.setVisible(False)
        show.clicked.connect(lambda: table.setVisible(not table.isVisible()))
        layout.addWidget(table)
        self.stops_table = table

    def _show_make(self) -> None:
        self.progress.setText("質問は終わりました" if not self.skipped else "残りは「あとで」にした質問です")
        layout = self._clear()
        if self.skipped:
            layout.addWidget(_label(f"「あとで」にした質問が {len(self.skipped)}つあります。答えないと作れません。"))
            layout.addWidget(self._primary("「あとで」にした質問に戻る →", self._retry_skipped), 0, Qt.AlignmentFlag.AlignLeft)
            return
        try:
            inspection = self._inspect()
            self.result = ccv.convert(self.setup, self._request(), self.sheet, inspection.over_limit)
        except (ValueError, OSError) as error:
            layout.addWidget(_label("まだ作れません。", "pageTitle"))
            layout.addWidget(_label(str(error)))
            return
        result = self.result
        partial = not result.complete
        self.exclusion = ccv.exclusion_plan(self._request(), result) if partial else None
        if result.ready == 0 or (self.exclusion is not None and not self.exclusion.allowed):
            layout.addWidget(_label("まだ作れません。", "pageTitle"))
            layout.addWidget(_label(self.exclusion.refusal() if self.exclusion is not None else result.summary()))
            self._option_rows(layout)
            return
        layout.addWidget(_label(qf.make_title(self.client, self.facts.first_date, self.facts.last_date, result.ready),
                                "pageTitle"))
        if partial:
            self.output = ccv.excluded_output_path(self.output_folder, self.client, self.today, result.stopped)
            layout.addWidget(_label(
                f"作れない {result.stopped:,}仕訳は、1件ずつ確かめてから外します（あとで JDL に手で入力します）。"
                + ccv.shortage_text(result.stopped)))
        else:
            self.output = mi.new_output_path(self.output_folder, self.client, self.today, ccv.related_paths)
        place_row = QHBoxLayout()
        place_row.addWidget(_label(f"作る場所: {self.output.parent}\nファイル名: {self.output.name}（同じ名前のファイルは上書きしません）",
                                   "detailText"), 1)
        move = QPushButton("場所を変える…")
        move.clicked.connect(self._choose_folder)
        place_row.addWidget(move)
        layout.addLayout(place_row)
        self._option_rows(layout)
        if not self.setup.row_limit_known:
            layout.addWidget(_label(
                f"JDL の振替伝票の行数が分からないので、{self.setup.row_limit}行として扱っています"
                "（顧問先の設定で JDL の伝票の行数を入れると、外す仕訳が減ることがあります）。", "detailText"))
        if result.business_category_note:       # 事業区分・用途区分は税務の判断に関わるので、作る前に見せる
            layout.addWidget(_label(result.business_category_note, "detailText"))
        make_text = (f"外す {result.stopped:,}仕訳を1件ずつ確かめる（{result.ready:,}仕訳で作る）" if partial
                     else f"{result.ready:,}仕訳の取込ファイルを作る")
        self.make_button = self._primary(make_text, lambda: self._make(partial))
        layout.addWidget(self.make_button, 0, Qt.AlignmentFlag.AlignLeft)

    def _option_rows(self, layout: QVBoxLayout) -> None:
        """覚えた答え（2か月目からは聞かない）を1行ずつ出し、そこから変えられるようにする."""
        for line, field in qf.option_lines(self.source, self.answers, self.facts):
            row = QHBoxLayout()
            row.addWidget(_label(line, "detailText"), 1)
            change = QPushButton("変える")
            change.clicked.connect(lambda _checked=False, field=field: self._change_option(field))
            row.addWidget(change)
            layout.addLayout(row)

    def _change_option(self, field: str) -> None:
        from dataclasses import replace

        self.store.save_answers(self.client, self.source, replace(self.answers, **{field: None}))
        self.next_step()

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "取込ファイルを作る場所", str(self.output_folder))
        if folder:
            self.output_folder = Path(folder)
            self._show_make()

    def _make(self, partial: bool) -> None:
        result = self.result
        if result is None:
            return
        try:
            if partial:
                plan = self.exclusion
                confirm = ExcludeConfirmDialog(plan, self)
                if confirm.exec() != QDialog.DialogCode.Accepted:
                    return
                path = ccv.excluded_output_path(self.output_folder, self.client, self.today, len(plan.items))
                self.manual_path = ccv.write_excluded(path, result, plan, confirm.confirmed(), client=self.client,
                                                      source_name=ccv.SOURCE_NAMES[self.source])
            else:
                path = mi.new_output_path(self.output_folder, self.client, self.today, ccv.related_paths)
                jc.write_output(path, result)
            self.store.save_sheet(self.client, self.source, self.sheet)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "作れませんでした", f"何も上書きしていません。\n{error}")
            return
        self.saved_path = path
        self.made = True
        self._show_done(partial)

    def _show_done(self, partial: bool) -> None:
        self.progress.setText("できました")
        layout = self._clear()
        path = self.saved_path
        layout.addWidget(_label(f"JDL 取込ファイルを作りました: {path.name if path else ''}", "pageTitle"))
        steps = ["1. JDL でこの顧問先を開き、「CSV入力」からこのファイルを選ぶ",
                 "2. 取り込んだ件数が合っているか確かめる",
                 "3. 下の「JDLと見比べる確認表を作る（印刷用）」で、JDL の仕訳と見比べる"]
        if partial:
            steps.append(f"4. 外した仕訳は「{ccv.manual_html_path(path).name}」（印刷用）を見て、JDL に手で入れる")
        layout.addWidget(_label("\n".join(steps)))
        if partial and self.result is not None:
            layout.addWidget(_label(ccv.shortage_text(self.result.stopped), "sectionTitle"))
        if self.result is not None and self.result.business_category_note:
            layout.addWidget(_label(self.result.business_category_note, "detailText"))
        buttons = QHBoxLayout()
        sheet = QPushButton("JDLと見比べる確認表を作る（印刷用）")
        sheet.clicked.connect(lambda: self._make_check_sheet(partial))
        buttons.addWidget(sheet)
        folder = QPushButton("作った場所を開く")
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent))))
        buttons.addWidget(folder)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.stop_button.setText("閉じる")
        self.stop_button.clicked.disconnect()
        self.stop_button.clicked.connect(self.accept)

    def _make_check_sheet(self, partial: bool) -> None:
        if self.saved_path is None:
            return
        result = self.result
        data = ics.CheckSheetInput(
            self.saved_path, f"{ccv.SOURCE_NAMES[self.source]} → JDL", client=self.client,
            notes=(result.business_category_note,) if result is not None and result.business_category_note else (),
            partial=(f"作れない {result.stopped:,}仕訳を外して作ったファイルです（数は出した仕訳で数えています）。"
                     + ccv.shortage_text(result.stopped)) if partial and result is not None else "")
        try:
            path = ics.write_sheet(data)
        except (OSError, ValueError, UnicodeDecodeError) as error:
            QMessageBox.warning(self, "確認表を作れませんでした", str(error))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class ExcludeConfirmDialog(QDialog):
    """外す仕訳を1件ずつ確かめる（MF の「外して残りで作る」と同じ決まり。全部にチェックしたときだけ作れる）."""

    def __init__(self, plan: ccv.ExclusionPlan, parent=None) -> None:
        super().__init__(parent)
        self.plan = plan
        self.setWindowTitle("外す仕訳を1件ずつ確かめる")
        self.resize(980, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(_label(
            f"次の {len(plan.items)}仕訳は、このアプリではまだ作れません。1件ずつ見て、JDL に手で入力するものにチェックしてください。"
            "すべてにチェックすると、残りの仕訳で取込ファイルを作ります。", "sectionTitle"))
        layout.addWidget(_label(ccv.shortage_text(len(plan.items))))
        headers = ["確かめた", *ccv.MANUAL_HEADER]
        self.table = QTableWidget(len(plan.items), len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for row, item in enumerate(plan.items):
            tick = QTableWidgetItem()
            tick.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            tick.setCheckState(Qt.CheckState.Unchecked)       # 最初は空（確かめるのは人）
            self.table.setItem(row, 0, tick)
            for column, value in enumerate((item.source_row, item.date, item.debit, item.credit, item.amount, item.taxes,
                                            item.description, "・".join(item.reasons)), start=1):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        layout.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        self.ok_button = QPushButton()
        self.ok_button.setObjectName("primaryButton")
        self.ok_button.setMinimumHeight(40)
        self.ok_button.clicked.connect(self.accept)
        buttons.addWidget(self.ok_button)
        cancel = QPushButton("やめる")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.table.itemChanged.connect(lambda _item: self._update())
        self._update()

    def confirmed(self) -> list[str]:
        return [item.entry_id for row, item in enumerate(self.plan.items)
                if self.table.item(row, 0).checkState() == Qt.CheckState.Checked]

    def _update(self) -> None:
        done = len(self.confirmed())
        total = len(self.plan.items)
        self.ok_button.setEnabled(done == total)
        self.ok_button.setText(f"この {total}仕訳を外して、残り {self.plan.ready:,}仕訳で作る（確かめた {done} / {total}）")
