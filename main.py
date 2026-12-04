"""
Sleeplog Visualizer (Python/PySide6 port)

Tabs: Chart | Data | Save / Load | Settings
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSpinBox, QFileDialog, QMessageBox, QTableView,
    QComboBox, QRadioButton, QButtonGroup, QGroupBox, QFormLayout, QScrollBar,
    QHeaderView, QCheckBox, QPlainTextEdit, QScrollArea, QFrame,
    QAbstractSpinBox, QAbstractSlider,
)
from PySide6.QtCore import Qt, QObject, QEvent

from data_model import SleepLog, SleepLogError, MERGE_OVERWRITE, MERGE_SKIP
from sleepmeter_import import import_sleepmeter, SleepmeterImportError
from themes import theme_names, resolve_theme, apply_ui_theme
from timezone_settings import TimezoneSettings, TZMode, DSTRule
from chart_widget import (
    ActogramCanvas, ChartConfig, build_rows, to_display_log,
    effective_row_height_px, compute_visible_rows, MIN_ROW_HEIGHT_PX,
)
from table_model import SleepTableModel, NotesDelegate, DateDelegate, NOTES_COL, DATE_COLS
from settings_manager import AppSettings


class ChartTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Days per line:"))
        self.days_spin = QSpinBox()
        self.days_spin.setRange(1, 12)
        self.days_spin.setValue(window.settings.days_per_line)
        self.days_spin.valueChanged.connect(self.on_days_changed)
        controls.addWidget(self.days_spin)
        controls.addStretch()
        self.selection_label = QLabel("")
        controls.addWidget(self.selection_label)
        layout.addLayout(controls)

        chart_row = QHBoxLayout()
        self.canvas = ActogramCanvas()
        self.canvas.enable_range_selection(self.on_range_selected)
        self.canvas.set_wheel_callback(self.on_wheel)
        self.canvas.set_resize_callback(self.refresh)
        self.canvas.set_click_callback(self.on_chart_click)
        chart_row.addWidget(self.canvas, stretch=1)

        self._display_log_cache = None
        self._display_log_cache_key = None

        self.vscroll = QScrollBar(Qt.Vertical)
        self.vscroll.valueChanged.connect(self.refresh)
        chart_row.addWidget(self.vscroll)

        layout.addLayout(chart_row, stretch=1)

        self.click_info_label = QLabel("Click a segment for details.")
        layout.addWidget(self.click_info_label)

    def on_chart_click(self, text: str):
        self.click_info_label.setText(text)

    def on_days_changed(self, value):
        self.window.settings.days_per_line = value
        self.refresh()

    def on_wheel(self, steps: float, ctrl_held: bool):
        if ctrl_held:
            # Zoom: scroll "up" (away from you) = zoom in (fewer days/line),
            # scroll "down" (toward you) = zoom out (more days/line).
            # Flip the sign below if this feels backwards on your mouse/trackpad.
            delta = -1 if steps > 0 else 1
            new_value = max(1, min(12, self.window.settings.days_per_line + delta))
            if new_value != self.window.settings.days_per_line:
                self.days_spin.setValue(new_value)  # triggers on_days_changed -> refresh
        else:
            rows_per_notch = 3
            self.vscroll.setValue(self.vscroll.value() - int(steps * rows_per_notch))

    def on_range_selected(self, y_min, y_max):
        row_start = int(round(min(y_min, y_max)))
        row_end = int(round(max(y_min, y_max)))
        display_log = self._cached_display_log()
        rows = build_rows(display_log, self._config())
        offset = self.vscroll.value()
        r0 = min(max(row_start + offset, 0), len(rows) - 1)
        r1 = min(max(row_end + offset, 0), len(rows) - 1)
        d0 = rows[r0][0]
        d1 = rows[r1][0] + timedelta(days=self.window.settings.days_per_line)
        self.window.selected_range = (d0, d1)
        self.selection_label.setText(f"Selected: {d0.strftime('%Y.%m.%d')} \u2192 {d1.strftime('%Y.%m.%d')}")

    def _config(self) -> ChartConfig:
        return ChartConfig(days_per_line=self.window.settings.days_per_line)

    def _cached_display_log(self):
        log = self.window.log
        key = (id(log), log.entry_count, self.window.recording_tz, self.window.display_tz)
        if self._display_log_cache_key != key:
            self._display_log_cache = to_display_log(log, self.window.recording_tz, self.window.display_tz)
            self._display_log_cache_key = key
        return self._display_log_cache

    def refresh(self):
        log = self.window.log
        if not log.timestamps:
            return
        config = self._config()
        display_log = self._cached_display_log()
        rows = build_rows(display_log, config)

        row_px = effective_row_height_px(self.window.settings.row_height_px, config.days_per_line)
        visible = compute_visible_rows(self.canvas.height(), row_px)

        max_offset = max(len(rows) - visible, 0)
        self.vscroll.setRange(0, max_offset)
        self.vscroll.setPageStep(visible)
        offset = min(self.vscroll.value(), max_offset)
        self.canvas.render(display_log, self.window.display_tz, config,
                            row_offset=offset, row_count=visible, row_height_px=row_px)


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


LOG_FILE_FILTER = "Sleep log files (*.txt *.json);;Text files (*.txt);;JSON files (*.json);;All files (*)"


class SaveLoadTab(QWidget):
    """Load / Save / Import & Append for Sleeplog files, plus Sleepmeter FE import.

    Whenever incoming data is merged into a non-empty log and some of it
    overlaps existing entries in time, the user chooses per import whether
    to overwrite the existing entries or skip the overlapping incoming ones.
    """

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        # --- Sleeplog files ---
        file_group = QGroupBox("Sleeplog file (.txt / .json)")
        fg = QVBoxLayout(file_group)
        btn_row = QHBoxLayout()
        load_btn = QPushButton("Load...")
        save_btn = QPushButton("Save...")
        import_btn = QPushButton("Import && Append...")
        load_btn.setToolTip("Open a log. If data is already loaded, you can replace it or merge into it.")
        save_btn.setToolTip("Save the current log. Use .json to keep notes.")
        import_btn.setToolTip("Merge another Sleeplog file into the current log.")
        load_btn.clicked.connect(self.on_load)
        save_btn.clicked.connect(self.on_save)
        import_btn.clicked.connect(self.on_import)
        for b in (load_btn, save_btn, import_btn):
            btn_row.addWidget(b)
        btn_row.addStretch()
        fg.addLayout(btn_row)
        self.current_file_label = QLabel()
        self.current_file_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fg.addWidget(self.current_file_label)
        layout.addWidget(file_group)

        # --- Sleepmeter FE ---
        sm_group = QGroupBox("Sleepmeter FE (Android) export (.csv)")
        sg = QVBoxLayout(sm_group)
        start_row = QHBoxLayout()
        start_row.addWidget(QLabel("Sleep starts at:"))
        self.sm_sleeptime_radio = QRadioButton("Sleep time")
        self.sm_bedtime_radio = QRadioButton("Bedtime")
        self.sm_bedtime_radio.setToolTip("Holes (night wakings) are still measured from sleep time.")
        sm_start_group = QButtonGroup(self)
        sm_start_group.addButton(self.sm_sleeptime_radio)
        sm_start_group.addButton(self.sm_bedtime_radio)
        (self.sm_bedtime_radio if window.settings.sm_use_bedtime else self.sm_sleeptime_radio).setChecked(True)
        start_row.addWidget(self.sm_sleeptime_radio)
        start_row.addWidget(self.sm_bedtime_radio)
        start_row.addStretch()
        sg.addLayout(start_row)
        self.sm_notes_check = QCheckBox("Import notes into the Notes column")
        self.sm_notes_check.setChecked(window.settings.sm_include_notes)
        sg.addWidget(self.sm_notes_check)
        sm_btn_row = QHBoxLayout()
        sm_btn = QPushButton("Import Sleepmeter FE...")
        sm_btn.clicked.connect(self.on_import_sleepmeter)
        sm_btn_row.addWidget(sm_btn)
        sm_btn_row.addStretch()
        sg.addLayout(sm_btn_row)
        layout.addWidget(sm_group)

        # --- Messages ---
        msg_group = QGroupBox("Messages")
        mg = QVBoxLayout(msg_group)
        self.messages = QPlainTextEdit()
        self.messages.setReadOnly(True)
        mg.addWidget(self.messages)
        layout.addWidget(msg_group, stretch=1)

        self.update_current_file()

    # ---------- helpers ----------

    def log_message(self, text: str):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.messages.appendPlainText(f"[{stamp}] {text}")

    def update_current_file(self):
        log = self.window.log
        src = str(log.source_path) if log.source_path else "(none)"
        self.current_file_label.setText(f"Current file: {src}  \u2014  {log.entry_count} entries")

    def _start_dir(self) -> str:
        p = self.window.log.source_path or self.window.settings.last_log_path
        return str(Path(p).parent) if p else ""

    def _ask_overlap_mode(self, incoming: SleepLog, what: str) -> str | None:
        """Ask overwrite/skip if `incoming` overlaps the current log.
        Returns MERGE_OVERWRITE, MERGE_SKIP, or None for cancel."""
        n_in, n_mine, span = self.window.log.find_overlaps(incoming)
        if not n_in:
            return MERGE_SKIP  # nothing overlaps; mode doesn't matter
        lo, hi = span
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Overlapping data")
        box.setText(
            f"{n_in} sleep period(s) in {what} overlap {n_mine} existing period(s) "
            f"between {lo.strftime('%Y.%m.%d')} and {hi.strftime('%Y.%m.%d')}.")
        box.setInformativeText(
            "Overwrite: remove the overlapping existing entries and use the imported ones.\n"
            "Skip: keep the existing entries and leave out the overlapping imported ones.\n"
            "Non-overlapping data is added either way.")
        overwrite = box.addButton("Overwrite existing", QMessageBox.AcceptRole)
        skip = box.addButton("Skip overlapping", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(skip)
        box.exec()
        clicked = box.clickedButton()
        if clicked is overwrite:
            return MERGE_OVERWRITE
        if clicked is skip:
            return MERGE_SKIP
        return None

    def _merge_into_current(self, incoming: SleepLog, what: str) -> bool:
        mode = self._ask_overlap_mode(incoming, what)
        if mode is None:
            self.log_message(f"Cancelled merging {what}.")
            return False
        res = self.window.log.merge(incoming, mode)
        parts = [f"added {res.added_pairs} sleep period(s)"]
        if res.replaced_pairs:
            parts.append(f"overwrote {res.replaced_pairs} existing")
        if res.skipped_pairs:
            parts.append(f"skipped {res.skipped_pairs} overlapping")
        if res.dropped_dangling:
            parts.append(f"dropped {res.dropped_dangling} unpaired entr(y/ies) that no longer were last")
        self.log_message(f"Merged {what}: " + ", ".join(parts) + ".")
        return True

    def _set_new_log(self, log: SleepLog):
        self.window.log = log
        self._after_change()

    def _after_change(self):
        self.window.data_tab.reload()
        self.window.on_log_changed()
        self.update_current_file()

    def _report_parse_warnings(self, result, path):
        if result.non_ascending_lines:
            msg = f"Non-ascending timestamps in {Path(path).name} at source line(s): {result.non_ascending_lines}"
            self.log_message(msg)
            QMessageBox.warning(self, "Date order warning", msg)

    def _read_sleeplog(self, path: str):
        try:
            return SleepLog.load(path)
        except (SleepLogError, ValueError, OSError) as e:
            QMessageBox.critical(self, "Read error", f"{Path(path).name}: {e}")
            self.log_message(f"Could not read {path}: {e}")
            return None, None

    # ---------- actions ----------

    def on_load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load sleep log", self._start_dir(), LOG_FILE_FILTER)
        if not path:
            return
        log, result = self._read_sleeplog(path)
        if log is None:
            return

        if self.window.log.entry_count:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle("Load sleep log")
            box.setText("The table already has data. Replace it with the loaded file, "
                        "or merge the file into it?")
            replace = box.addButton("Replace", QMessageBox.AcceptRole)
            merge = box.addButton("Merge", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(replace)
            box.exec()
            if box.clickedButton() is merge:
                self._report_parse_warnings(result, path)
                if self._merge_into_current(log, Path(path).name):
                    self._after_change()
                return
            if box.clickedButton() is not replace:
                return

        self._report_parse_warnings(result, path)
        self.window.settings.last_log_path = path
        self.window.settings.save()
        self._set_new_log(log)
        self.log_message(f"Loaded {log.entry_count} entries from {path}")

    def on_save(self):
        default = self.window.log.source_path or ""
        has_notes = bool(self.window.log.notes)
        path, _ = QFileDialog.getSaveFileName(
            self, "Save sleep log", str(default),
            "JSON (with notes) (*.json);;Text files (*.txt);;All files (*)")
        if not path:
            return
        if path.lower().endswith(".txt") and has_notes:
            resp = QMessageBox.question(
                self, "Notes will be lost",
                "The plaintext format can't store notes. Save as .json instead to keep them, "
                "or continue and lose the notes?",
                QMessageBox.Save | QMessageBox.Cancel)
            if resp != QMessageBox.Save:
                return
        if not self.window.log.is_ascending():
            resp = QMessageBox.question(self, "Non-ascending data",
                                         "Some entries are not in ascending order. Save anyway?")
            if resp != QMessageBox.Yes:
                return
        try:
            self.window.log.save(path)
        except OSError as e:
            QMessageBox.critical(self, "Save error", str(e))
            return
        self.window.settings.last_log_path = path
        self.window.settings.save()
        self.update_current_file()
        self.log_message(f"Saved {self.window.log.entry_count} entries to {path}")

    def on_import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import & append sleep log", self._start_dir(), LOG_FILE_FILTER)
        if not path:
            return
        log, result = self._read_sleeplog(path)
        if log is None:
            return
        self._report_parse_warnings(result, path)
        log.source_path = None
        if not self.window.log.entry_count:
            src = self.window.log.source_path
            log.source_path = src
            self._set_new_log(log)
            self.log_message(f"Imported {log.entry_count} entries from {path}")
            return
        if self._merge_into_current(log, Path(path).name):
            self._after_change()

    def on_import_sleepmeter(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Sleepmeter FE export", self._start_dir(),
            "Sleepmeter FE export (*.csv);;All files (*)")
        if not path:
            return
        s = self.window.settings
        s.sm_use_bedtime = self.sm_bedtime_radio.isChecked()
        s.sm_include_notes = self.sm_notes_check.isChecked()
        s.save()
        try:
            res = import_sleepmeter(path, use_bedtime=s.sm_use_bedtime, include_notes=s.sm_include_notes)
        except (SleepmeterImportError, OSError) as e:
            QMessageBox.critical(self, "Sleepmeter FE import", str(e))
            self.log_message(f"Sleepmeter FE import failed: {e}")
            return

        name = Path(path).name
        self.log_message(f"Read {res.cycle_count} of {res.record_count} sleep record(s) from {name}"
                         f" (start = {'bedtime' if s.sm_use_bedtime else 'sleep time'}).")
        for w in res.warnings:
            self.log_message(f"  Warning: {w}")

        if not res.cycle_count:
            return
        if not self.window.log.entry_count:
            res.log.source_path = self.window.log.source_path
            self._set_new_log(res.log)
            self.log_message(f"Imported {res.log.entry_count} entries into the empty log. "
                             f"Use Save to write them to a file.")
        elif self._merge_into_current(res.log, name):
            self._after_change()
        if res.warnings:
            QMessageBox.warning(self, "Sleepmeter FE import",
                                f"Imported with {len(res.warnings)} warning(s). See Messages for details.")


class TimezoneSettingsWidget(QGroupBox):
    """One of these for 'Recording timezone' and one for 'Display timezone'."""

    def __init__(self, title: str, tz: TimezoneSettings):
        super().__init__(title)
        layout = QVBoxLayout(self)

        mode_row = QHBoxLayout()
        self.iana_radio = QRadioButton("IANA timezone (automatic DST)")
        self.manual_radio = QRadioButton("Manual UTC offset")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.iana_radio)
        self.mode_group.addButton(self.manual_radio)
        mode_row.addWidget(self.iana_radio)
        mode_row.addWidget(self.manual_radio)
        layout.addLayout(mode_row)

        form = QFormLayout()
        self.iana_combo = QComboBox()
        self.iana_combo.addItems(TimezoneSettings.common_zone_names())
        form.addRow("Zone:", self.iana_combo)

        self.offset_spin = QSpinBox()
        self.offset_spin.setRange(-12, 14)
        form.addRow("Manual UTC offset (hours):", self.offset_spin)

        self.dst_combo = QComboBox()
        self.dst_combo.addItem("None (fixed, no DST)", DSTRule.NONE.value)
        self.dst_combo.addItem("EU rule (last Sun Mar \u2192 last Sun Oct)", DSTRule.EU.value)
        form.addRow("DST rule:", self.dst_combo)
        layout.addLayout(form)

        self.set_settings(tz)
        self.iana_radio.toggled.connect(self._sync_enabled)
        self._sync_enabled()

    def set_settings(self, tz: TimezoneSettings):
        if tz.mode == TZMode.IANA:
            self.iana_radio.setChecked(True)
        else:
            self.manual_radio.setChecked(True)
        idx = self.iana_combo.findText(tz.iana_name)
        if idx >= 0:
            self.iana_combo.setCurrentIndex(idx)
        self.offset_spin.setValue(tz.manual_utc_offset_hours)
        dst_idx = self.dst_combo.findData(tz.manual_dst_rule.value)
        if dst_idx >= 0:
            self.dst_combo.setCurrentIndex(dst_idx)

    def _sync_enabled(self):
        iana_mode = self.iana_radio.isChecked()
        self.iana_combo.setEnabled(iana_mode)
        self.offset_spin.setEnabled(not iana_mode)
        self.dst_combo.setEnabled(not iana_mode)

    def get_settings(self) -> TimezoneSettings:
        return TimezoneSettings(
            mode=TZMode.IANA if self.iana_radio.isChecked() else TZMode.MANUAL,
            iana_name=self.iana_combo.currentText(),
            manual_utc_offset_hours=self.offset_spin.value(),
            manual_dst_rule=DSTRule(self.dst_combo.currentData()),
        )


class WheelGuard(QObject):
    """Event filter: input widgets only react to the scroll wheel once they
    have keyboard focus (clicked or tabbed into). While merely hovered, the
    wheel event is handed to the page's scroll area instead, so scrolling the
    Settings page never changes a value by accident."""

    WATCHED = (QAbstractSpinBox, QComboBox, QAbstractSlider)

    def __init__(self, scroll_area: QScrollArea):
        super().__init__(scroll_area)
        self.scroll_area = scroll_area

    def install(self, root: QWidget):
        for w in root.findChildren(QWidget):
            if isinstance(w, self.WATCHED):
                w.setFocusPolicy(Qt.StrongFocus)  # wheel no longer grabs focus
                w.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and not obj.hasFocus():
            QApplication.sendEvent(self.scroll_area.verticalScrollBar(), event)
            return True
        return False


class SettingsSection(QWidget):
    """A titled section on the Settings page holding one or more titled groups."""

    def __init__(self, title: str):
        super().__init__()
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 8, 0, 8)
        header = QLabel(title)
        font = header.font()
        font.setPointSizeF(font.pointSizeF() * 1.35)
        font.setBold(True)
        header.setFont(font)
        self._layout.addWidget(header)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setFrameShadow(QFrame.Sunken)
        self._layout.addWidget(line)

    def add_group(self, group: QGroupBox) -> QGroupBox:
        self._layout.addWidget(group)
        return group


class SettingsTab(QWidget):
    """Scrollable settings page made of sections (Global Settings first),
    each containing titled groups. Apply saves to sleeplog_settings.json.

    To add a section later: build a SettingsSection, add QGroupBoxes to it,
    and add it in __init__ below; read/write its values in apply_settings().
    """

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 4, 12, 12)

        # --- Global Settings ---
        global_section = SettingsSection("Global Settings")
        appearance = QGroupBox("Appearance")
        app_form = QFormLayout(appearance)
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(theme_names())
        idx = self.theme_combo.findText(window.settings.theme)
        self.theme_combo.setCurrentIndex(max(idx, 0))
        app_form.addRow("Theme:", self.theme_combo)
        global_section.add_group(appearance)
        layout.addWidget(global_section)

        # --- Time Zones ---
        tz_section = SettingsSection("Time Zones")
        self.recording_widget = tz_section.add_group(TimezoneSettingsWidget(
            "Recording timezone \u2014 what zone were the log entries actually written in?",
            window.recording_tz))
        self.display_widget = tz_section.add_group(TimezoneSettingsWidget(
            "Display timezone \u2014 what should the chart/table show?",
            window.display_tz))
        layout.addWidget(tz_section)

        # --- Chart ---
        chart_section = SettingsSection("Chart")
        chart_group = QGroupBox("Layout")
        chart_form = QFormLayout(chart_group)
        self.row_height_spin = QSpinBox()
        self.row_height_spin.setRange(MIN_ROW_HEIGHT_PX, 100)
        self.row_height_spin.setValue(window.settings.row_height_px)
        self.row_height_spin.setSuffix(" px")
        chart_form.addRow("Default row height:", self.row_height_spin)
        chart_section.add_group(chart_group)
        layout.addWidget(chart_section)

        layout.addStretch()
        self.scroll.setWidget(page)
        outer.addWidget(self.scroll, stretch=1)

        WheelGuard(self.scroll).install(page)

        # Apply button stays visible below the scrolling page.
        btn_bar = QHBoxLayout()
        btn_bar.setContentsMargins(12, 6, 12, 10)
        btn_bar.addStretch()
        apply_btn = QPushButton("Apply Settings")
        apply_btn.clicked.connect(self.apply_settings)
        btn_bar.addWidget(apply_btn)
        outer.addLayout(btn_bar)

    def apply_settings(self):
        s = self.window.settings
        s.theme = self.theme_combo.currentText()
        rec = self.recording_widget.get_settings()
        disp = self.display_widget.get_settings()
        s.set_recording_tz(rec)
        s.set_display_tz(disp)
        s.row_height_px = self.row_height_spin.value()
        s.save()
        self.window.recording_tz = rec
        self.window.display_tz = disp
        self.window.data_tab.model.recording_tz = rec
        self.window.data_tab.table.resizeRowsToContents()
        self.window.apply_theme()
        self.window.on_log_changed()
        QMessageBox.information(self, "Settings", "Settings applied and saved.")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Sleeplog Visualizer (Python)")
        self.resize(1000, 800)

        self.settings = AppSettings.load()
        self.recording_tz = self.settings.recording_tz()
        self.display_tz = self.settings.display_tz()
        self.selected_range: tuple[datetime, datetime] | None = None

        if self.settings.last_log_path:
            try:
                self.log, _ = SleepLog.load(self.settings.last_log_path)
            except (SleepLogError, ValueError, OSError):
                self.log = SleepLog()
        else:
            self.log = SleepLog()

        tabs = QTabWidget()
        self.chart_tab = ChartTab(self)
        self.data_tab = DataTab(self)
        self.save_load_tab = SaveLoadTab(self)
        self.settings_tab = SettingsTab(self)
        tabs.addTab(self.chart_tab, "Chart")
        tabs.addTab(self.data_tab, "Data")
        tabs.addTab(self.save_load_tab, "Save / Load")
        tabs.addTab(self.settings_tab, "Settings")
        self.tabs = tabs
        self.setCentralWidget(tabs)

        self.apply_theme()
        self.on_log_changed()

    def apply_theme(self):
        theme = resolve_theme(self.settings.theme, self.settings.theme_color_overrides)
        apply_ui_theme(QApplication.instance(), theme)
        self.chart_tab.canvas.set_colors(theme["chart"])

    def on_log_changed(self):
        self.chart_tab.refresh()

    def closeEvent(self, event):
        # Persist chart zoom etc. that change outside the Settings tab.
        try:
            self.settings.save()
        except OSError:
            pass
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
