"""
DataTab: the editable table of sleep/wake pairs (table_model.SleepTableModel)
with Add Row / Delete Selected Row. Edits go straight into the window's
SleepLog; the chart is refreshed through MainWindow.on_log_changed.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QPushButton, QTableView, QVBoxLayout, QWidget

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
        add_btn.clicked.connect(self.on_add_row)
        del_btn.clicked.connect(self.on_delete_row)
        for b in (add_btn, del_btn):
            btn_row.addWidget(b)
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
        layout.addWidget(self.table)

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

    def on_delete_row(self):
        idx = self.table.currentIndex()
        if not idx.isValid():
            return
        self.model.delete_row(idx.row())
        self.window.on_log_changed()
