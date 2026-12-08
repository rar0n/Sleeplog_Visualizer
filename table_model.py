"""
QAbstractTableModel exposing the sleep log as editable rows, one row per
sleep/wake pair, with separate date and time columns:

    Date asleep | Time asleep | Date awake | Time awake | Duration | Mark | Notes

Clicking a date cell opens a calendar date-picker (DateDelegate). Duration
is read-only and computed DST-aware (via recording_tz). Notes is a
multi-line free-text field (NotesDelegate). Mark (MarkDelegate, a combo:
none / Alarm / Delayed / Alarm + delayed) is SleepLog.marks; marked sleeps
can be left out of fits and plots (Settings -> Plots -> Marked sleeps).

"Add Row" appends a blank pending row -- nothing is auto-filled. A pending
row lives outside the underlying SleepLog until all four of its date/time
fields are valid, at which point it's committed (inserted into the log in
sorted order) and disappears from the pending list.
"""

from __future__ import annotations

from datetime import datetime, date, time

from PySide6.QtCore import QAbstractTableModel, Qt, QModelIndex, QDate
from PySide6.QtWidgets import QComboBox, QStyledItemDelegate, QPlainTextEdit, QDateEdit

from data_model import SleepLog, DATE_FMT, MARKS
from timezone_settings import TimezoneSettings

DATE_ONLY_FMT = "%Y.%m.%d"
TIME_ONLY_FMT = "%H:%M"

COLUMNS = ["Date asleep", "Time asleep", "Date awake", "Time awake", "Duration", "Mark", "Notes"]
(COL_SLEEP_DATE, COL_SLEEP_TIME, COL_WAKE_DATE, COL_WAKE_TIME, COL_DURATION, COL_MARK,
 COL_NOTES) = range(7)
DATE_COLS = (COL_SLEEP_DATE, COL_WAKE_DATE)
TIME_COLS = (COL_SLEEP_TIME, COL_WAKE_TIME)
EDITABLE_COLS = (COL_SLEEP_DATE, COL_SLEEP_TIME, COL_WAKE_DATE, COL_WAKE_TIME, COL_MARK, COL_NOTES)
MARK_LABELS = {"": "", **MARKS}  # mark -> table text
MARK_TIPS = {
    "alarm": "Woken by an alarm (or someone): the wake-up and length aren't natural.",
    "delayed": "Went to sleep at another time on purpose (stayed up, or early): the onset "
               "isn't natural.",
    "both": "Delayed onset and woken by an alarm.",
}
NOTES_COL = COL_NOTES  # kept for backward-compat import elsewhere


class NotesDelegate(QStyledItemDelegate):
    """Multi-line editor for the Notes column (plain QLineEdit can't hold newlines)."""

    def createEditor(self, parent, option, index):
        editor = QPlainTextEdit(parent)
        editor.setTabChangesFocus(True)
        return editor

    def setEditorData(self, editor, index):
        editor.setPlainText(index.data(Qt.EditRole) or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.toPlainText(), Qt.EditRole)

    def updateEditorGeometry(self, editor, option, index):
        rect = option.rect
        rect.setHeight(max(rect.height(), 80))
        editor.setGeometry(rect)


class MarkDelegate(QStyledItemDelegate):
    """Combo editor for the Mark column."""

    def createEditor(self, parent, option, index):
        editor = QComboBox(parent)
        for value, label in MARK_LABELS.items():
            editor.addItem(label or "(none)", value)
        editor.activated.connect(lambda *_: self.commitData.emit(editor))
        return editor

    def setEditorData(self, editor, index):
        mark = index.data(Qt.UserRole) or ""
        editor.setCurrentIndex(max(editor.findData(mark), 0))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentData() or "", Qt.EditRole)


class DateDelegate(QStyledItemDelegate):
    """Calendar date-picker editor for Date asleep / Date awake columns."""

    def createEditor(self, parent, option, index):
        editor = QDateEdit(parent)
        editor.setCalendarPopup(True)
        editor.setDisplayFormat("yyyy.MM.dd")
        return editor

    def setEditorData(self, editor, index):
        text = index.data(Qt.EditRole) or ""
        try:
            d = datetime.strptime(text, DATE_ONLY_FMT).date()
            editor.setDate(QDate(d.year, d.month, d.day))
        except ValueError:
            editor.setDate(QDate.currentDate())

    def setModelData(self, editor, model, index):
        qd = editor.date()
        text = date(qd.year(), qd.month(), qd.day()).strftime(DATE_ONLY_FMT)
        model.setData(index, text, Qt.EditRole)


class SleepTableModel(QAbstractTableModel):
    def __init__(self, log: SleepLog, recording_tz: TimezoneSettings, parent=None):
        super().__init__(parent)
        self.log = log
        self.recording_tz = recording_tz
        # Blank rows added via "Add Row" but not yet fully specified; each is
        # {'sleep_date':str,'sleep_time':str,'wake_date':str,'wake_time':str,'notes':str}
        self.pending_rows: list[dict] = []

    def set_log(self, log: SleepLog):
        self.beginResetModel()
        self.log = log
        self.pending_rows = []
        self.endResetModel()

    def row_count_pairs(self) -> int:
        n = self.log.entry_count
        return (n + 1) // 2  # include dangling odd entry as a partial row

    # ---- Qt model interface ----

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else self.row_count_pairs() + len(self.pending_rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal:
            return COLUMNS[section]
        return str(section + 1)

    def flags(self, index):
        base = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if index.column() in EDITABLE_COLS:
            return base | Qt.ItemIsEditable
        return base

    def _is_pending(self, row: int) -> bool:
        return row >= self.row_count_pairs()

    def data(self, index, role=Qt.DisplayRole):
        row, col = index.row(), index.column()
        if col == COL_MARK and not self._is_pending(row):
            mark = self.log.marks.get(row, "")
            if role == Qt.UserRole:
                return mark
            if role == Qt.ToolTipRole:
                return MARK_TIPS.get(mark) or "Double-click to mark this sleep (Alarm / Delayed)."
            if role in (Qt.DisplayRole, Qt.EditRole):
                return MARK_LABELS.get(mark, "")
            return None
        if role not in (Qt.DisplayRole, Qt.EditRole):
            return None

        if self._is_pending(row):
            p = self.pending_rows[row - self.row_count_pairs()]
            return {
                COL_SLEEP_DATE: p["sleep_date"], COL_SLEEP_TIME: p["sleep_time"],
                COL_WAKE_DATE: p["wake_date"], COL_WAKE_TIME: p["wake_time"],
                COL_DURATION: "", COL_NOTES: p["notes"],
            }.get(col, "")

        sleep_idx = row * 2
        wake_idx = row * 2 + 1
        ts = self.log.timestamps

        if col == COL_SLEEP_DATE:
            return ts[sleep_idx].strftime(DATE_ONLY_FMT) if sleep_idx < len(ts) else ""
        if col == COL_SLEEP_TIME:
            return ts[sleep_idx].strftime(TIME_ONLY_FMT) if sleep_idx < len(ts) else ""
        if col == COL_WAKE_DATE:
            return ts[wake_idx].strftime(DATE_ONLY_FMT) if wake_idx < len(ts) else ""
        if col == COL_WAKE_TIME:
            return ts[wake_idx].strftime(TIME_ONLY_FMT) if wake_idx < len(ts) else ""
        if col == COL_DURATION:
            if sleep_idx < len(ts) and wake_idx < len(ts):
                # DST-aware duration: convert both ends through the recording
                # timezone to absolute UTC instants before subtracting, so a
                # spring-forward/fall-back transition inside the interval is
                # accounted for correctly instead of just doing naive subtraction.
                start_utc = self.recording_tz.to_utc(ts[sleep_idx])
                end_utc = self.recording_tz.to_utc(ts[wake_idx])
                dur = end_utc - start_utc
                total_min = int(dur.total_seconds() // 60)
                h, m = divmod(total_min, 60)
                return f"{h}:{m:02d}"
            return ""
        if col == COL_NOTES:
            return self.log.notes.get(row, "")
        return None

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole:
            return False
        row, col = index.row(), index.column()
        value = (value or "").strip()

        if self._is_pending(row):
            return self._set_pending(row, col, value)

        if col == COL_MARK:
            self.set_marks([row], value)
            return True

        if col == COL_NOTES:
            if value:
                self.log.notes[row] = value
            else:
                self.log.notes.pop(row, None)
            self.dataChanged.emit(index, index)
            return True

        sleep_idx, wake_idx = row * 2, row * 2 + 1
        ts = self.log.timestamps
        if col in DATE_COLS:
            try:
                datetime.strptime(value, DATE_ONLY_FMT)
            except ValueError:
                return False
        elif col in TIME_COLS:
            try:
                datetime.strptime(value, TIME_ONLY_FMT)
            except ValueError:
                return False

        entry_idx = sleep_idx if col in (COL_SLEEP_DATE, COL_SLEEP_TIME) else wake_idx
        if entry_idx >= len(ts):
            return False  # existing rows only; use Add Row to create new ones
        existing = ts[entry_idx]
        if col in (COL_SLEEP_DATE, COL_WAKE_DATE):
            d = datetime.strptime(value, DATE_ONLY_FMT).date()
            ts[entry_idx] = datetime.combine(d, existing.time())
        else:
            t = datetime.strptime(value, TIME_ONLY_FMT).time()
            ts[entry_idx] = datetime.combine(existing.date(), t)

        self.dataChanged.emit(self.index(row, 0), self.index(row, COL_DURATION))
        return True

    def set_marks(self, rows, mark: str):
        """Mark the (committed) rows' sleeps: a MARKS key, or "" to clear."""
        rows = [r for r in rows if 0 <= r < self.row_count_pairs()]
        if mark and mark not in MARKS:
            return
        for r in rows:
            if mark:
                self.log.marks[r] = mark
            else:
                self.log.marks.pop(r, None)
        if rows:
            self.dataChanged.emit(self.index(min(rows), COL_MARK), self.index(max(rows), COL_MARK))

    def _set_pending(self, row: int, col: int, value: str) -> bool:
        p = self.pending_rows[row - self.row_count_pairs()]
        key = {
            COL_SLEEP_DATE: "sleep_date", COL_SLEEP_TIME: "sleep_time",
            COL_WAKE_DATE: "wake_date", COL_WAKE_TIME: "wake_time",
            COL_NOTES: "notes",
        }.get(col)
        if key is None:
            return False
        if key in ("sleep_date", "wake_date"):
            try:
                datetime.strptime(value, DATE_ONLY_FMT)
            except ValueError:
                return False
        elif key in ("sleep_time", "wake_time"):
            try:
                datetime.strptime(value, TIME_ONLY_FMT)
            except ValueError:
                return False
        p[key] = value
        idx = self.index(row, col)
        self.dataChanged.emit(idx, idx)
        self._try_commit_pending(row - self.row_count_pairs())
        return True

    def _try_commit_pending(self, pending_idx: int):
        p = self.pending_rows[pending_idx]
        if not (p["sleep_date"] and p["sleep_time"] and p["wake_date"] and p["wake_time"]):
            return
        try:
            sleep_dt = datetime.strptime(f"{p['sleep_date']} {p['sleep_time']}", DATE_FMT)
            wake_dt = datetime.strptime(f"{p['wake_date']} {p['wake_time']}", DATE_FMT)
        except ValueError:
            return
        self.beginResetModel()
        self.log.add_entry(sleep_dt)
        wake_entry_idx = self.log.add_entry(wake_dt)
        if p["notes"]:
            self.log.notes[wake_entry_idx // 2] = p["notes"]
        del self.pending_rows[pending_idx]
        self.endResetModel()

    # ---- row add/delete ----

    def add_blank_row(self):
        """Add Row: append a fully blank pending row -- nothing auto-filled."""
        row = self.rowCount()
        self.beginInsertRows(QModelIndex(), row, row)
        self.pending_rows.append(
            {"sleep_date": "", "sleep_time": "", "wake_date": "", "wake_time": "", "notes": ""}
        )
        self.endInsertRows()

    def clear_all(self):
        """Clear all: every pair, note, cycle break and pending row."""
        self.beginResetModel()
        self.log.timestamps.clear()
        self.log.group_breaks.clear()
        self.log.notes.clear()
        self.log.marks.clear()
        self.pending_rows = []
        self.endResetModel()

    def delete_row(self, row: int):
        if self._is_pending(row):
            pending_idx = row - self.row_count_pairs()
            self.beginRemoveRows(QModelIndex(), row, row)
            del self.pending_rows[pending_idx]
            self.endRemoveRows()
            return

        sleep_idx = row * 2
        wake_idx = row * 2 + 1
        self.beginRemoveRows(QModelIndex(), row, row)
        # delete higher index first to keep lower index valid
        if wake_idx < len(self.log.timestamps):
            self.log.delete_entry(wake_idx)
        if sleep_idx < len(self.log.timestamps):
            self.log.delete_entry(sleep_idx)
        self.endRemoveRows()
