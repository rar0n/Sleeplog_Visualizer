"""
DataTab: the editable table of sleep/wake pairs (table_model.SleepTableModel)
with Add Row / Delete Selected Row. Edits go straight into the window's
SleepLog; the chart is refreshed through MainWindow.on_log_changed.

Selection: selecting table rows (one contiguous range) makes those pairs'
sleeps and the wakes between them the current selection (stats panel,
Analysis "Selection" range). The chart only marks it when asked, from the
right-click menu (MainWindow.show_selection_in); the chart's menu does the
same the other way, marking the rows of the pairs its selection touches.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QMenu, QMessageBox, QPushButton, QTableView, QVBoxLayout, QWidget,
)

from table_model import SleepTableModel, NotesDelegate, DateDelegate, NOTES_COL, DATE_COLS

if TYPE_CHECKING:
    from main_window import MainWindow


class DataTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("Add Row")
        del_btn = QPushButton("Delete Selected Row")
        clear_btn = QPushButton("Clear all")
        clear_btn.setToolTip("Delete every row of the sleep log (asks first). Nothing is written "
                             "to the log file until you save.")
        add_btn.clicked.connect(self.on_add_row)
        del_btn.clicked.connect(self.on_delete_row)
        clear_btn.clicked.connect(self.on_clear_all)
        for b in (add_btn, del_btn):
            btn_row.addWidget(b)
        btn_row.addSpacing(24)  # apart from the everyday buttons
        btn_row.addWidget(clear_btn)
        btn_row.addStretch()
        layout.addLayout(btn_row)

        self.table = QTableView()
        self.model = SleepTableModel(window.log, window.recording_tz)
        self.table.setModel(self.model)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setItemDelegateForColumn(NOTES_COL, NotesDelegate(self.table))
        for col in DATE_COLS:
            self.table.setItemDelegateForColumn(col, DateDelegate(self.table))
        self.table.setWordWrap(True)
        self.model.dataChanged.connect(self._on_data_changed)
        self.table.setSelectionMode(QAbstractItemView.ContiguousSelection)
        self._syncing_selection = False
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.table)

    # ---------- selection, shared with the chart ----------

    def _on_table_selection(self, *_):
        if self._syncing_selection:
            return
        self.window.set_selection(self._selected_blocks(), source=self)

    def _selected_blocks(self):
        pairs = self.model.row_count_pairs()
        rows = sorted({i.row() for i in self.table.selectionModel().selectedIndexes()
                       if i.row() < pairs})
        return (2 * rows[0], 2 * rows[-1]) if rows else None

    def _context_menu(self, pos):
        sel = self._selected_blocks()
        w = self.window
        menu = QMenu(self)
        for text, slot in (
                ("Show selection in chart", lambda: w.show_selection_in(sel, "chart")),
                ("Show selection in chart and go there",
                 lambda: w.show_selection_in(sel, "chart", go=True)),
                (None, None),
                ("Clear selection", lambda: w.set_selection(None))):
            if text is None:
                menu.addSeparator()
                continue
            act = QAction(text, menu)
            act.setEnabled(sel is not None)
            act.triggered.connect(slot)
            menu.addAction(act)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def show_selection(self, selection):
        """Select the rows of the pairs that `selection` (block indices) touches."""
        sm = self.table.selectionModel()
        self._syncing_selection = True
        try:
            if selection is None:
                sm.clearSelection()
                return
            r0, r1 = selection[0] // 2, selection[1] // 2
            last_col = self.model.columnCount() - 1
            sel = QItemSelection(self.model.index(r0, 0), self.model.index(r1, last_col))
            sm.select(sel, QItemSelectionModel.ClearAndSelect)
            self.table.scrollTo(self.model.index(r0, 0))
        finally:
            self._syncing_selection = False

    def top_row(self) -> int:
        return self.table.rowAt(0)

    def scroll_to_top_row(self, row: int):
        if 0 <= row < self.model.rowCount():
            self.table.scrollTo(self.model.index(row, 0), QAbstractItemView.PositionAtTop)

    def _on_data_changed(self, *_):
        self.table.resizeRowsToContents()
        self.window.on_log_changed()

    def reload(self):
        """Point the table at the window's current log (after load/import)."""
        self.model.set_log(self.window.log)
        self.table.resizeRowsToContents()
        self.table.scrollToBottom()

    def on_add_row(self):
        self.model.add_blank_row()
        self.window.on_log_changed()

    def on_clear_all(self):
        n = self.model.rowCount()
        if n == 0:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Clear all")
        box.setText(f"Delete all {n} row{'s' if n != 1 else ''} of the sleep log?")
        box.setInformativeText("Notes and cycle breaks go too. The log file itself is only "
                               "changed if you save afterwards.")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec() != QMessageBox.Yes:
            return
        self.model.clear_all()
        self.window.on_log_changed()

    def on_delete_row(self):
        idx = self.table.currentIndex()
        if not idx.isValid():
            return
        self.model.delete_row(idx.row())
        self.window.on_log_changed()
