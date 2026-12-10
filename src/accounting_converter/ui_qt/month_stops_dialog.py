"""この月の止まり一覧（表示と印刷だけ）: このアプリでは作れない仕訳を、仕訳の単位で並べる.

上から「何件・なぜ・どうするか」の順。押せるのは「印刷用に保存する」と「閉じる」だけ。判定・保存・出力には触れない
（印刷用の HTML は、人が選んだ場所にだけ書く）。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from accounting_converter.ui import month_stops_view as msv

COLUMNS = ("取引No", "日付", "借方", "貸方", "金額", "税区分", "摘要", "作れない理由")


class MonthStopsDialog(QDialog):
    def __init__(self, stops: msv.MonthStops, *, company: str, source: Path | None, total_journals: int | None,
                 parent=None) -> None:
        super().__init__(parent)
        self.stops = stops
        self.company = company
        self.source = source
        self.saved_path: Path | None = None
        self.setWindowTitle("このアプリでは作れない仕訳（JDLに手で入力）")
        self.setMinimumSize(760, 480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        title = QLabel(msv.headline(stops, total_journals))
        title.setObjectName("heroTitle")
        title.setWordWrap(True)
        layout.addWidget(title)
        why = QLabel(
            "これらは、JDLへの書き方をまだ確かめていない税区分や仕訳の形です。間違ったまま取り込まないよう、"
            "このアプリは作りません。人が答えても消えないので、あなたの操作が足りないわけではありません。")
        why.setWordWrap(True)
        layout.addWidget(why)
        groups = msv.reason_groups(stops)
        if groups:
            summary = QLabel("\n".join(f"・{reason}: {count:,}仕訳" for reason, count in groups))
            summary.setObjectName("triageLine")
            summary.setWordWrap(True)
            layout.addWidget(summary)
        steps = QLabel(
            "すること: ① 下の一覧を印刷する（「印刷用に保存する」）　"
            "② この仕訳を JDL の仕訳入力で手で入れる　③ 入れたら、紙の□に印を付ける")
        steps.setWordWrap(True)
        layout.addWidget(steps)

        self.table = QTableWidget(len(stops.rows), len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        for row, item in enumerate(stops.rows):
            for column, value in enumerate((item.journal_no, item.date, item.debit, item.credit, item.amount,
                                            item.tax, item.description, item.reason)):
                cell = QTableWidgetItem(value)
                cell.setToolTip(value)
                self.table.setItem(row, column, cell)
        header = self.table.horizontalHeader()
        for column in range(len(COLUMNS) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        for note in stops.notes:
            label = QLabel(note)
            label.setObjectName("muted")
            label.setWordWrap(True)
            layout.addWidget(label)

        self.message = QLabel()
        self.message.setObjectName("muted")
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        self.print_button = QPushButton("印刷用に保存する…")
        self.print_button.setObjectName("primaryButton")
        self.print_button.setToolTip("この一覧を、印刷しやすい1枚のファイル（HTML）にして、選んだ場所に保存します。外へは送りません")
        self.print_button.clicked.connect(self._save_print)
        self.print_button.setEnabled(bool(stops.rows))
        close = QPushButton("閉じる")
        close.clicked.connect(self.accept)
        actions.addWidget(self.print_button)
        actions.addStretch(1)
        actions.addWidget(close)
        layout.addLayout(actions)

    def default_print_path(self) -> Path:
        folder = self.source.parent if self.source is not None else Path.home()
        stem = self.source.stem if self.source is not None else "仕訳"
        return folder / f"{stem}_JDLに手で入力する仕訳.html"

    def _save_print(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self, "印刷用に保存する", str(self.default_print_path()), "HTML files (*.html)")
        if not filename:
            return
        path = Path(filename)
        try:
            path.write_text(msv.render_print_html(
                self.stops, company=self.company, source_name=self.source.name if self.source else ""),
                encoding="utf-8")
        except OSError:
            self.message.setText("保存できませんでした。保存先を確かめてください（一覧は変わっていません）。")
            self.message.show()
            return
        self.saved_path = path
        self.message.setText(f"保存しました: {path}（ブラウザで開いて印刷してください）")
        self.message.show()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
