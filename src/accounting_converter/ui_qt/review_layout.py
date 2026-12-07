"""Small layout helpers for the table-centred review screens."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSettings, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# Logical pixels; Qt scales them for 125% / 150% displays.
ROW_HEIGHT = 34


def dense_table(table: QTableWidget) -> QTableWidget:
    """A compact, scrollable review table (style: QTableWidget#denseTable)."""
    table.setObjectName("denseTable")
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
    table.verticalHeader().setMinimumSectionSize(ROW_HEIGHT - 6)
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setWordWrap(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    table.setMinimumHeight(ROW_HEIGHT * 4)
    return table


def checkbox_cell(checkbox: QCheckBox) -> QWidget:
    """Centre a checkbox inside a table cell."""
    holder = QWidget()
    # On white rows the native box border nearly vanished (Windows, 150%); on the tinted rows it showed. So the
    # confirmation cell always gets the tinted background (theme: QWidget#checkboxCell).
    holder.setObjectName("checkboxCell")
    holder.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(6, 0, 6, 0)
    layout.addWidget(checkbox, 0, Qt.AlignmentFlag.AlignCenter)
    return holder


def count_item(value: int, suffix: str = "件") -> QTableWidgetItem:
    """Right-aligned number that sorts numerically."""
    cell = QTableWidgetItem()
    cell.setData(Qt.ItemDataRole.DisplayRole, f"{value:,}{suffix}")
    cell.setData(Qt.ItemDataRole.UserRole + 1, value)
    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return cell


# Room for the cell padding and sort indicator around the measured text (logical pixels).
_CELL_PADDING = 28


def _text_width(table: QTableWidget, text: str) -> int:
    lines = (text or "").splitlines() or [""]
    return max(table.fontMetrics().horizontalAdvance(line) for line in lines) + _CELL_PADDING


def column_content_width(table: QTableWidget, column: int) -> int:
    """Widest cell in the column, hidden rows included (ResizeToContents ignores them and never catches up)."""
    widest = table.horizontalHeader().sectionSizeHint(column)
    for row in range(table.rowCount()):
        widget = table.cellWidget(row, column)
        if widget is not None:
            widest = max(widest, widget.sizeHint().width() + 8)
        cell = table.item(row, column)
        if cell is not None:
            widest = max(widest, _text_width(table, cell.text()))
    return widest


def fit_columns(table: QTableWidget, *, stretch: int | None = None, max_width: int = 360) -> None:
    """Size every column to its header and contents so nothing is cut to 「…」 or loses its header ends.

    Long free text is capped at max_width (the full text stays in the tooltip) and the stretch column takes the rest,
    never narrower than its own header.
    """
    header = table.horizontalHeader()
    for column in range(table.columnCount()):
        if column == stretch:
            continue
        header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
        floor = header.sectionSizeHint(column)
        table.setColumnWidth(column, max(floor, min(column_content_width(table, column), max_width)))
    if stretch is not None:
        header.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(max(header.minimumSectionSize(), header.sectionSizeHint(stretch)))


class _StretchFloor(QObject):
    """Keeps a Stretch column at least `floor` wide: below that the table scrolls sideways instead of squeezing it."""

    def __init__(self, table: QTableWidget, column: int, floor: int) -> None:
        super().__init__(table)
        self.table, self.column, self.floor, self._busy = table, column, floor, False
        table.installEventFilter(self)
        table.horizontalHeader().sectionResized.connect(self._other_resized)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt API name)
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.apply()
        return False

    def _other_resized(self, index: int, _old: int, _new: int) -> None:
        if index != self.column:
            self.apply()

    def apply(self) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            header = self.table.horizontalHeader()
            others = sum(
                self.table.columnWidth(column) for column in range(self.table.columnCount())
                if column != self.column and not self.table.isColumnHidden(column)
            )
            if self.table.viewport().width() - others >= self.floor:
                header.setSectionResizeMode(self.column, QHeaderView.ResizeMode.Stretch)
            else:
                header.setSectionResizeMode(self.column, QHeaderView.ResizeMode.Interactive)
                self.table.setColumnWidth(self.column, self.floor)
        finally:
            self._busy = False


def stretch_with_floor(table: QTableWidget, column: int, floor: int) -> None:
    """Let `column` take the spare width, but never narrower than `floor` (then the table scrolls sideways)."""
    table._stretch_floor = _StretchFloor(table, column, floor)  # keep a reference with the table
    table._stretch_floor.apply()


def grow_column_to_fit(cell: QTableWidgetItem) -> None:
    """Widen the cell's column when its (changed) text no longer fits. Never narrows a column the user widened."""
    table = cell.tableWidget()
    if table is None:
        return
    column = cell.column()
    wanted = max(_text_width(table, cell.text()), table.horizontalHeader().sectionSizeHint(column))
    if table.columnWidth(column) < wanted:
        table.setColumnWidth(column, wanted)


def text_item(text: str, *, editable: bool = False) -> QTableWidgetItem:
    cell = QTableWidgetItem(text)
    cell.setToolTip(text)
    flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
    if editable:
        flags |= Qt.ItemFlag.ItemIsEditable
    cell.setFlags(flags)
    return cell


class CollapsibleSection(QWidget):
    """A one-line toggle that shows or hides longer notes and warnings."""

    def __init__(self, title: str, body: QWidget, *, expanded: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.body = body
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.toggle = QToolButton()
        self.toggle.setObjectName("disclosure")
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setText(title)
        self.toggle.toggled.connect(self.set_expanded)
        layout.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(body)
        self.set_expanded(expanded)

    def set_expanded(self, expanded: bool) -> None:
        if self.toggle.isChecked() != expanded:
            self.toggle.setChecked(expanded)
            return
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.body.setVisible(expanded)

    def is_expanded(self) -> bool:
        return self.toggle.isChecked()


SETTINGS_FILE_ENV = "ACCOUNTING_CONVERTER_SETTINGS_FILE"


def app_settings() -> QSettings:
    """The app's UI preferences (pane visibility, remembered toggles).

    Normally the Windows registry (QSettings native format). When ACCOUNTING_CONVERTER_SETTINGS_FILE names a file,
    an INI file there is used instead; the test suite sets it so that GUI tests never write the real user settings.
    """
    import os

    path = os.environ.get(SETTINGS_FILE_ENV)
    if path:
        return QSettings(path, QSettings.Format.IniFormat)
    return QSettings("AccountingConverter", "AccountingConverter")


def remembered_toggle(text: str, key: str, default: bool) -> QToolButton:
    """A checkable button whose state is remembered between sessions."""
    button = QToolButton()
    button.setObjectName("paneToggle")
    button.setCheckable(True)
    button.setText(text)
    value = app_settings().value(key, default)
    button.setChecked(value in (True, "true", "1", 1))
    # A fresh QSettings per change: keeping one alive in the closure can
    # outlive the application and crash on exit.
    button.toggled.connect(
        lambda checked: app_settings().setValue(key, bool(checked))
    )
    return button
