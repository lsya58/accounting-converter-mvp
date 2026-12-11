"""MF→JDL: 止まった仕訳を外して、残りだけで作る（全件の取込ではありません）.

The plan is the normal MF→JDL judgment run per journal (controller.plan_mf_ready_only); nothing here judges.
Only journals the person ticks one by one are excluded; the write button stays off until every excluded journal is
ticked. A month with a stop that cannot be excluded (科目の対応待ち, 開始残高, too many stops ...) is refused as a
whole, with the reason. The result always says how many journals are missing from JDL until they are typed by hand.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QDialog, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from accounting_converter.application import mf_jdl_ready_only as mro
from accounting_converter.infrastructure.local_diagnostic_log import log_local_exception
from accounting_converter.ui.output_conflicts import refusal_message

from . import components as ui
from .file_dialogs import choose_new_file

TITLE = "止まった仕訳を外して、残りだけで作る（全件の取込ではありません）"
COLUMNS = ("確かめた", "MFの元の行", "日付", "借方", "貸方", "金額", "税区分", "摘要", "止まった理由")


def counts_text(plan) -> str:
    return (f"この月 {plan.total_journals:,}件 ＝ JDLに入れる {len(plan.ready_ids):,}件 ＋ "
            f"外して手で入力する {len(plan.excluded):,}件（外せるのは最大 {plan.limit:,}件）\n"
            + mro.stop_counts_line(plan.stopped))


def refusal_text(plan) -> str:
    return ("この月は、外して作ることができません（全体を止めたままにします）。\n"
            + "\n".join(f"・{item}" for item in plan.refusals))


def result_text(result) -> str:
    return (f"作りました（全件の取込ではありません）。JDLに入れる {result.output_journals:,}件 ／ "
            f"手で入力する {result.excluded_journals:,}件。\n{result.shortage_text}")


class MfReadyOnlyDialog(QDialog):
    def __init__(self, controller, company_id: str, source_path, parent=None) -> None:
        super().__init__(parent)
        self.controller, self.company_id, self.source_path = controller, company_id, source_path
        self.plan = None
        self.result = None
        self.setWindowTitle(TITLE)
        ui.fit_to_screen(self, 980, 640)
        layout = QVBoxLayout(self)
        from .resolution_center import report_company_name

        self.company_name = report_company_name(controller, company_id)
        name = Path(source_path).name if source_path else "（未選択）"
        self.target = QLabel(f"顧問先: {self.company_name}　｜　仕訳データ: {name}")
        self.target.setObjectName("sectionTitle")
        self.target.setWordWrap(True)
        self.target.setAccessibleName("作る対象")
        layout.addWidget(self.target)
        self.banner = QLabel("<b>全件の取込ではありません。</b>下の仕訳はJDLに入りません。"
                             "作ったあとで、一覧を見てJDLに手で入力してください。判定はふだんの変換と同じです。")
        self.banner.setObjectName("warningCard")
        self.banner.setWordWrap(True)
        self.banner.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.banner)
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        self.counts.setObjectName("sectionTitle")
        layout.addWidget(self.counts)
        self.refusal = QLabel()
        self.refusal.setWordWrap(True)
        self.refusal.setObjectName("warningCard")
        self.refusal.setVisible(False)
        layout.addWidget(self.refusal)
        self.instruction = QLabel("外す仕訳を1件ずつ見て、「確かめた」に印をつけてください（はじめは全部空です）。")
        self.instruction.setWordWrap(True)
        layout.addWidget(self.instruction)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        for column in range(len(COLUMNS) - 1):      # 理由以外は中身に合わせ、理由の列だけを伸ばす
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setAccessibleName("外して手で入力する仕訳")
        self.table.itemChanged.connect(lambda _item: self._update())
        layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setAccessibleName("作れるかどうか")
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.write_button = QPushButton("保存先を選んで、残りだけで作る…")
        self.write_button.setObjectName("primaryButton")
        self.write_button.setAutoDefault(False)     # Enter never starts the output
        self.write_button.clicked.connect(self._write)
        footer.addWidget(self.write_button)
        self.sheet_button = QPushButton("JDLと見比べる確認表を作る（印刷用）")
        self.sheet_button.setAutoDefault(False)
        self.sheet_button.setVisible(False)          # 作ったあとだけ
        self.sheet_button.clicked.connect(self.make_check_sheet)
        footer.addWidget(self.sheet_button)
        footer.addStretch(1)
        close = QPushButton("閉じる")
        close.setAutoDefault(False)
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        layout.addLayout(footer)
        self.refresh()

    # ------------------------------------------------------------------ plan
    def refresh(self) -> None:
        try:
            self.plan = self.controller.plan_mf_ready_only(self.company_id, self.source_path)
        except Exception as exc:  # never invent a plan that could not be computed
            log_local_exception("plan_mf_ready_only", exc)
            self.plan = None
            self.counts.setText("確かめられませんでした。仕訳データと顧問先の設定を見直してください。")
            self._update()
            return
        plan = self.plan
        self.counts.setText(counts_text(plan))
        self.refusal.setVisible(bool(plan.refusals))
        self.refusal.setText(refusal_text(plan) if plan.refusals else "")
        rows = plan.excluded if plan.allowed else plan.stopped
        self.instruction.setVisible(plan.allowed)
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        for row, item in enumerate(rows):
            check = QTableWidgetItem("")
            if plan.allowed:
                check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                check.setCheckState(Qt.CheckState.Unchecked)
            else:
                check.setFlags(Qt.ItemFlag.ItemIsEnabled)
                check.setText("外せません" if not item.excludable else "")
            check.setData(Qt.ItemDataRole.UserRole, item.journal_id)
            self.table.setItem(row, 0, check)
            values = (", ".join(str(n) for n in item.source_rows), item.date, item.debit_accounts,
                      item.credit_accounts, f"{item.amount:,}", item.tax_categories, item.description, item.reason)
            for column, value in enumerate(values, start=1):
                cell = QTableWidgetItem(value)
                cell.setToolTip(" ".join(item.reasons))
                self.table.setItem(row, column, cell)
        self.table.blockSignals(False)
        self._update()

    def checked_ids(self) -> frozenset[str]:
        ids = set()
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is not None and cell.checkState() == Qt.CheckState.Checked:
                ids.add(cell.data(Qt.ItemDataRole.UserRole))
        return frozenset(ids)

    def confirmation(self) -> mro.MfReadyOnlyConfirmation | None:
        if self.plan is None:
            return None
        return mro.MfReadyOnlyConfirmation(fingerprint=self.plan.fingerprint, checked_ids=self.checked_ids())

    def ready_to_write(self) -> bool:
        confirmation = self.confirmation()
        return (self.result is None and self.plan is not None and self.plan.allowed and confirmation is not None
                and not confirmation.problems(self.plan))

    def _update(self) -> None:
        self.write_button.setEnabled(self.ready_to_write())
        if self.result is not None:
            return                                   # the result (and its files) stays on screen
        if self.plan is None:
            self.status.setText("作れません: 確かめられませんでした。")
        elif not self.plan.allowed:
            self.status.setText("作れません。上の理由を片づけると、ふだんどおり全件で作れます。")
        else:
            left = len(self.plan.excluded) - len(self.checked_ids())
            self.status.setText(
                "作れます。保存先を選ぶと、件数をもう一度たずねてから作ります。" if left == 0
                else f"あと {left:,}件、「確かめた」に印をつけてください。")

    # ------------------------------------------------------------------ write
    def _write(self) -> None:
        if not self.ready_to_write():
            return
        plan = self.plan
        excluded = len(plan.excluded)
        from datetime import date

        from accounting_converter.application import monthly_import as mi

        def related(p):
            return tuple(mro.output_paths(p, excluded).values())

        # 最初から空いている名前を出す（同じ日に2回作っても行き止まりにしない・2026-12-11）
        try:
            start = str(mi.new_output_path(
                Path(self.source_path).parent, self.company_name, date.today(), related))
        except (OSError, TypeError, ValueError):
            start = ""
        path, existing = choose_new_file(
            self, "残りだけのJDL取込CSVを保存", "CSV (*.csv)", related_paths=related, start=start)
        if path is None:
            self.status.setText("保存先を選ばなかったため、作りませんでした。")
            return
        renamed = ""
        if existing:      # 上書きはしない。名前の後ろに _2, _3 … を付けて、前のファイルはそのまま残す
            try:
                shifted = mi.next_free_path(Path(path), related)
            except FileExistsError:
                self.status.setText("作っていません: " + refusal_message(existing))
                return
            renamed = (f"同じ名前のファイルがあったので、名前を「{mro.output_paths(shifted, excluded)['output'].name}」にします"
                       "（前のファイルはそのまま残します）。\n\n")
            path = shifted
        answer = QMessageBox.question(
            self, TITLE,
            f"{renamed}全件の取込ではありません。\n\nJDLに入れる仕訳: {len(plan.ready_ids):,}件\n"
            f"外して手で入力する仕訳: {excluded:,}件\n\n"
            f"{mro.SHORTAGE_TEXT.format(n=excluded)}\n\nこの内容で作りますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            self.status.setText("作りませんでした。")
            return
        self.write(Path(path))

    def write(self, output: Path) -> None:
        """The write step itself (after the file and the final question); separated for tests."""
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = self.controller.execute_mf_ready_only(
                self.company_id, self.source_path, self.plan, self.confirmation(), output,
                company_name=self.company_name)
            error = None
        except Exception as exc:
            log_local_exception("execute_mf_ready_only", exc)
            result, error = None, str(exc) or type(exc).__name__
        finally:
            QApplication.restoreOverrideCursor()
        if result is None:
            self.status.setText(f"作っていません（ファイルは残していません）: {error}")
            return
        self.result = result
        files = [p.name for p in (result.output_path, result.manual_html_path, result.manual_csv_path,
                                  result.note_path)]
        self.status.setText(result_text(result) + "\n作ったファイル: " + "、".join(files))
        self.status.setObjectName("warningCard")
        self.sheet_button.setVisible(True)
        self._update()

    def check_sheet_input(self):
        """外して作ったファイルの確認表: 外した件数と「全件の取込ではない」ことを表の上と 4. に出す."""
        from accounting_converter.application import import_check_sheet as ics

        counts: dict[str, int] = {}
        for item in self.plan.excluded:
            counts[item.reason] = counts.get(item.reason, 0) + 1
        stopped = tuple(sorted(((f"外して手で入力する仕訳: {reason}", count) for reason, count in counts.items()),
                               key=lambda pair: -pair[1]))
        partial = (f"全件の取込ではありません。この月 {self.result.total_journals:,}件のうち "
                   f"{self.result.excluded_journals:,}件を外しています（「{self.result.manual_html_path.name}」の一覧で"
                   f"JDLに手で入力）。{self.result.shortage_text}")
        return ics.CheckSheetInput(Path(self.result.output_path), "Money Forward → JDL（一部を外して作成）",
                                   client=self.company_name, stopped=stopped, partial=partial)

    def make_check_sheet(self) -> Path | None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from accounting_converter.application import import_check_sheet as ics

        if self.result is None:
            return None
        try:
            path = ics.write_sheet(self.check_sheet_input())
        except (OSError, ValueError, UnicodeDecodeError) as error:
            QMessageBox.warning(self, "確認表を作れませんでした", str(error))
            return None
        self.sheet_button.setToolTip(f"JDLと見比べる確認表: {path}")
        if not getattr(self, "open_files", True):
            return path
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        return path
