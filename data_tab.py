"""
DataTab: the editable table of sleep/wake pairs (table_model.SleepTableModel)
with Add Row / Delete Selected Rows. Edits go straight into the window's
SleepLog; the chart is refreshed through MainWindow.on_log_changed.

Selection: selecting table rows (Ctrl/Shift+click for several runs of
rows) makes those pairs' sleeps and the wakes between them the current
selection (one block range per run of rows) (stats panel,
Analysis "Selection" range). The chart only marks it when asked, from the
right-click menu (MainWindow.show_selection_in); the chart's menu does the
same the other way, marking the rows of the pairs its selection touches.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QMenu, QMessageBox, QProgressBar,
    QPushButton, QTableView,
    QVBoxLayout, QWidget,
)

from analysis import normalize_selection
from themes import color_button
from marker_scrollbar import MarkerScrollBar
from data_model import MARKS
from table_model import (SleepTableModel, NotesDelegate, DateDelegate, MarkDelegate,
                         RatingDelegate, NOTES_COL, DATE_COLS, TIME_COLS, RATING_COLS, COL_MARK,
                         COL_DURATION)

# Narrow columns, fitted to their widest possible content (fit_columns):
# column -> a sample of it, digits as "0".
FIT_SAMPLES = {**{c: "0000.00.00" for c in DATE_COLS}, **{c: "00:00" for c in TIME_COLS},
               COL_DURATION: "00:00", **{c: "-0.0" for c in RATING_COLS}}

if TYPE_CHECKING:
    from main_window import MainWindow


class DataTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        btn_row = QHBoxLayout()
        add_btn = QPushButton("Add Row")
        del_btn = QPushButton("Delete Selected Rows")
        del_btn.setToolTip("Delete every selected row (asks first when there are several). Also "
                           "in the right-click menu. Nothing is written to the log file until "
                           "you save.")
        verify_btn = QPushButton("Verify log...")
        verify_btn.setToolTip("Check the log for probable mistakes: entries out of order "
                              "(overlapping sleeps), very long sleeps or wakes (gaps), very short "
                              "sleeps, a missing wake-up, times a DST change skips.")
        verify_btn.clicked.connect(self.on_verify)
        clear_btn = QPushButton("Clear all")
        clear_btn.setToolTip("Delete every row of the sleep log (asks first). Nothing is written "
                             "to the log file until you save.")
        add_btn.clicked.connect(self.on_add_row)
        del_btn.clicked.connect(self.on_delete_row)
        clear_btn.clicked.connect(self.on_clear_all)
        for b in (add_btn, del_btn, verify_btn):
            btn_row.addWidget(b)
        btn_row.addSpacing(24)  # apart from the everyday buttons
        btn_row.addWidget(clear_btn)
        btn_row.addStretch()
        # The log file, at the bottom left: Open / Save / Save as, then its
        # name (and entry count) (save_load_tab.SaveLoadTab does the work).
        self.file_label = QLabel()
        self.file_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.file_label.setToolTip("The open sleep log file and its number of entries.")
        open_btn = QPushButton("Open...")
        save_btn = QPushButton("Save")
        save_as_btn = QPushButton("Save as...")
        open_btn.setToolTip("Open a log (.json, .txt or Sleepmeter FE .csv). If data is already "
                            "loaded, you can replace it or merge into it.")
        save_btn.setToolTip("Save the log to its current file (asks for a name when it has none). "
                            "Sleeplog Visualizer .json keeps notes, marks and ratings.")
        save_as_btn.setToolTip("Save the log to a new file. JSON keeps notes, marks and ratings; "
                               ".txt is the plain Sleeplog format, without them; .csv is Sleepmeter "
                               "FE. The extension is added if you leave it out.")
        open_btn.clicked.connect(lambda: self.window.save_load_tab.on_load())
        save_btn.clicked.connect(lambda: self.window.save_load_tab.on_save_current())
        save_as_btn.clicked.connect(lambda: self.window.save_load_tab.on_save())
        for b, name in ((add_btn, "add_row"), (del_btn, "delete_rows"), (verify_btn, "verify_log"),
                        (clear_btn, "clear_all"), (open_btn, "open_log"), (save_btn, "save_log"),
                        (save_as_btn, "save_log_as")):
            color_button(b, name)  # Settings -> GUI -> Button colors
        layout.addLayout(btn_row)

        self.table = QTableView()
        self.model = SleepTableModel(window.log, window.recording_tz)
        self.table.setModel(self.model)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setItemDelegateForColumn(NOTES_COL, NotesDelegate(self.table))
        self.table.setItemDelegateForColumn(COL_MARK, MarkDelegate(self.table))
        # Mark: fixed, fitted in fit_columns. (ResizeToContents read every
        # row's Mark on each column resize: about 1 s at start with a long log.)
        for col in DATE_COLS:
            self.table.setItemDelegateForColumn(col, DateDelegate(self.table))
        for col in RATING_COLS:
            self.table.setItemDelegateForColumn(col, RatingDelegate(self.table))
        self.fit_columns()
        self.table.installEventFilter(self)
        self.table.setWordWrap(True)
        self.model.dataChanged.connect(self._on_data_changed)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        # Ported from DirComp: a tick per selected row in the scrollbar.
        self.table.setVerticalScrollBar(MarkerScrollBar(orientation=Qt.Vertical))
        self._syncing_selection = False
        self.table.selectionModel().selectionChanged.connect(self._on_table_selection)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.table)

        # Bottom line: Open / Save / Save as, the file name, then the status
        # line: the last message (open, save, import...) and, while working,
        # a progress bar (SaveLoadTab.show_progress puts
        # it here when this tab is the one showing).
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 2, 0, 0)
        for b in (open_btn, save_btn, save_as_btn):
            status_row.addWidget(b)
        status_row.addSpacing(8)
        status_row.addWidget(self.file_label)
        status_row.addSpacing(16)
        self.status_label = QLabel("")
        self.status_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status_label.setToolTip("The last thing done to the log file (all of them: "
                                     "Import / Export \u2192 Messages).")
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(True)
        policy = self.progress_bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # the line doesn't jump when it shows
        self.progress_bar.setSizePolicy(policy)
        self.progress_bar.hide()
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.progress_bar, 1)
        layout.addLayout(status_row)

    def fit_columns(self):
        """Dates, times, Duration and the ratings: as wide as their widest
        possible content in the table's font plus two spaces (or the
        header's longest line, if wider), fixed; Notes takes the rest.
        Measured from a sample with the font's widest digit, not the rows,
        so it costs nothing on a long log and doesn't jump while editing."""
        fm = self.table.fontMetrics()
        hfm = self.table.horizontalHeader().fontMetrics()
        digit = max(fm.horizontalAdvance(str(d)) for d in range(10))
        pad = 2 * fm.horizontalAdvance(" ") + 8  # two spaces + the cell's own margins
        header = self.table.horizontalHeader()
        samples = dict(FIT_SAMPLES)
        samples[COL_MARK] = max(MARKS.values(), key=fm.horizontalAdvance)
        for col, sample in samples.items():
            text = sum(digit if ch == "0" else fm.horizontalAdvance(ch) for ch in sample)
            title = str(self.model.headerData(col, Qt.Horizontal) or "")
            head = max(hfm.horizontalAdvance(line) for line in title.split("\n")) + 16
            header.setSectionResizeMode(col, QHeaderView.Fixed)
            header.resizeSection(col, max(text + pad, head))

    def eventFilter(self, obj, event):
        if obj is self.table and event.type() == QEvent.FontChange:
            self.fit_columns()
        return super().eventFilter(obj, event)

    # ---------- selection, shared with the chart ----------

    def update_markers(self):
        """Scrollbar ticks at the selected rows."""
        bar = self.table.verticalScrollBar()
        if not isinstance(bar, MarkerScrollBar):
            return
        n = self.model.rowCount()
        rows = sorted({i.row() for i in self.table.selectionModel().selectedIndexes()})
        color = QColor(self.window.theme["ui"]["scrollbar_marker"])
        bar.set_markers([(r / max(n - 1, 1), color) for r in rows], n)

    def _on_table_selection(self, *_):
        self.update_markers()
        if self._syncing_selection:
            return
        self.window.set_selection(self._selected_blocks(), source=self)

    def selected_rows(self) -> list[int]:
        """Selected rows of logged pairs (not pending rows), in order."""
        pairs = self.model.row_count_pairs()
        return sorted({i.row() for i in self.table.selectionModel().selectedIndexes()
                       if i.row() < pairs})

    def _selected_blocks(self):
        rows = self.selected_rows()
        runs: list[list[int]] = []
        for r in rows:  # runs of consecutive rows -> one block range each
            if runs and r == runs[-1][1] + 1:
                runs[-1][1] = r
            else:
                runs.append([r, r])
        return tuple((2 * a, 2 * b) for a, b in runs) or None

    def _context_menu(self, pos):
        sel = self._selected_blocks()
        w = self.window
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        rows = self.selected_rows()
        for mark, label in (*MARKS.items(), ("", "No mark")):
            text = f"Mark as {label}" if mark else "Clear mark"
            act = QAction(text, menu)
            act.setEnabled(bool(rows))
            act.setToolTip("Marked sleeps can be left out of fits and plots (Settings → Sleep / wake handling → "
                           "Marked sleeps).")
            act.triggered.connect(lambda _=False, m=mark: self.model.set_marks(rows, m))
            menu.addAction(act)
        menu.addSeparator()
        n_sel = len({i.row() for i in self.table.selectionModel().selectedIndexes()})
        delete = QAction(f"Delete selected row{'s' if n_sel != 1 else ''}", menu)
        delete.setToolTip("Delete the selected rows (asks first when there are several).")
        delete.setEnabled(n_sel > 0)
        delete.triggered.connect(self.on_delete_row)
        menu.addAction(delete)
        menu.addSeparator()
        export = QAction("Export selected rows as...", menu)
        export.setToolTip("Save the selected rows (all ranges) as a new .json or .txt file. "
                          "The open log and its file stay as they are.")
        export.setEnabled(bool(rows))
        export.triggered.connect(lambda: w.save_load_tab.export_rows(rows))
        menu.addAction(export)
        menu.addSeparator()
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
            selection = normalize_selection(selection)
            last_col = self.model.columnCount() - 1
            sel = QItemSelection()
            for first, last in selection:
                sel.select(self.model.index(first // 2, 0), self.model.index(last // 2, last_col))
            sm.select(sel, QItemSelectionModel.ClearAndSelect)
            # Shift+click goes on from the start of the last range.
            sm.setCurrentIndex(self.model.index(selection[-1][0] // 2, 0),
                               QItemSelectionModel.NoUpdate)
            self.table.scrollTo(self.model.index(selection[0][0] // 2, 0))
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
        dlg = getattr(self, "_verify_dialog", None)
        if dlg is not None and dlg.isVisible():
            dlg.refresh()

    def reload(self):
        """Point the table at the window's current log (after load/import)."""
        self.model.set_log(self.window.log)
        self.table.resizeRowsToContents()
        self.update_markers()
        self.table.scrollToBottom()

    def on_add_row(self):
        self.model.add_blank_row()
        self.window.on_log_changed()

    def on_verify(self):
        from verify import VerifyDialog
        dlg = getattr(self, "_verify_dialog", None)
        if dlg is None:
            dlg = self._verify_dialog = VerifyDialog(self.window, self.go_to_row)
        else:
            dlg.refresh()
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def go_to_row(self, row: int):
        """Select `row` (a pair) in the table, on its tab."""
        if not 0 <= row < self.model.rowCount():
            return
        self.window.tabs.setCurrentWidget(self)
        self.table.selectRow(row)
        self.table.scrollTo(self.model.index(row, 0), QAbstractItemView.PositionAtCenter)

    def on_clear_all(self):
        n = self.model.rowCount()
        if n == 0:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Clear all")
        box.setText(f"Delete all {n} row{'s' if n != 1 else ''} of the sleep log?")
        box.setInformativeText("Notes, marks, ratings and cycle breaks go too. The log file itself is only "
                               "changed if you save afterwards.")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec() != QMessageBox.Yes:
            return
        self.model.clear_all()
        self.update_markers()
        self.window.on_log_changed()

    def on_delete_row(self):
        """Delete the selected rows (logged and pending); several ask first.
        No selection: the current row, as before."""
        rows = sorted({i.row() for i in self.table.selectionModel().selectedIndexes()})
        if not rows:
            idx = self.table.currentIndex()
            if not idx.isValid():
                return
            rows = [idx.row()]
        if len(rows) > 1:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning)
            box.setWindowTitle("Delete rows")
            box.setText(f"Delete the {len(rows)} selected rows?")
            box.setInformativeText("Their notes, marks and ratings go too. The log file itself "
                                   "is only changed if you save afterwards.")
            box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
            box.setDefaultButton(QMessageBox.Cancel)
            if box.exec() != QMessageBox.Yes:
                return
        self.table.selectionModel().clearSelection()
        for row in reversed(rows):  # from the bottom: the rows above keep their numbers
            self.model.delete_row(row)
        self.update_markers()
        self.window.set_selection(None)
        self.window.on_log_changed()
