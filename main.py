"""
Sleeplog Visualizer (Python/PySide6 port)

Tabs: Chart | Data | Settings
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QTabWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QSpinBox, QFileDialog, QMessageBox, QTableView,
    QComboBox, QRadioButton, QButtonGroup, QGroupBox, QFormLayout, QScrollBar,
    QHeaderView,
)
from PySide6.QtCore import Qt

from data_model import SleepLog, SleepLogError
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
        load_btn = QPushButton("Load...")
        save_btn = QPushButton("Save...")
        import_btn = QPushButton("Import && Append...")
        add_btn = QPushButton("Add Row")
        del_btn = QPushButton("Delete Selected Row")
        load_btn.clicked.connect(self.on_load)
        save_btn.clicked.connect(self.on_save)
        import_btn.clicked.connect(self.on_import)
        add_btn.clicked.connect(self.on_add_row)
        del_btn.clicked.connect(self.on_delete_row)
        for b in (load_btn, save_btn, import_btn, add_btn, del_btn):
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

        self.status_label = QLabel("")
        layout.addWidget(self.status_label)

    def _on_data_changed(self, *_):
        self.table.resizeRowsToContents()
        self.window.on_log_changed()

    def on_load(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load sleep log", "", "Sleep log files (*.txt *.json);;Text files (*.txt);;JSON files (*.json);;All files (*)")
        if not path:
            return
        try:
            log, result = SleepLog.load(path)
        except SleepLogError as e:
            QMessageBox.critical(self, "Load error", str(e))
            return
        self.window.log = log
        self.window.settings.last_log_path = path
        self.model.set_log(log)
        self.table.resizeRowsToContents()
        self.window.on_log_changed()
        if result.non_ascending_lines:
            QMessageBox.warning(self, "Date order warning",
                                 f"Non-ascending timestamps at source line(s): {result.non_ascending_lines}")
        self.status_label.setText(f"Loaded {log.entry_count} entries from {path}")

    def on_save(self):
        default = self.window.log.source_path or ""
        has_notes = bool(self.window.log.notes)
        path, chosen_filter = QFileDialog.getSaveFileName(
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
        self.window.log.save(path)
        self.window.settings.last_log_path = path
        self.status_label.setText(f"Saved to {path}")

    def on_import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import & append sleep log", "", "Sleep log files (*.txt *.json);;Text files (*.txt);;JSON files (*.json);;All files (*)")
        if not path:
            return
        try:
            result = self.window.log.import_and_append(path)
        except SleepLogError as e:
            QMessageBox.critical(self, "Import error", str(e))
            return
        self.model.set_log(self.window.log)
        self.window.on_log_changed()
        warn_lines = [ln for ln in result.non_ascending_lines if ln != 0]
        msgs = []
        if 0 in result.non_ascending_lines:
            msgs.append("First imported entry is not after the existing log's last entry.")
        if warn_lines:
            msgs.append(f"Non-ascending timestamps within the imported file at line(s): {warn_lines}")
        if msgs:
            QMessageBox.warning(self, "Import warning", "\n".join(msgs))
        self.status_label.setText(f"Appended {len(result.timestamps)} entries from {path}")

    def on_add_row(self):
        self.model.add_blank_row()
        self.window.on_log_changed()

    def on_delete_row(self):
        idx = self.table.currentIndex()
        if not idx.isValid():
            return
        self.model.delete_row(idx.row())
        self.window.on_log_changed()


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


class SettingsTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        self.recording_widget = TimezoneSettingsWidget(
            "Recording timezone \u2014 what zone were the log entries actually written in?",
            window.recording_tz)
        self.display_widget = TimezoneSettingsWidget(
            "Display timezone \u2014 what should the chart/table show?",
            window.display_tz)

        layout.addWidget(self.recording_widget)
        layout.addWidget(self.display_widget)

        chart_group = QGroupBox("Chart")
        chart_form = QFormLayout(chart_group)
        self.row_height_spin = QSpinBox()
        self.row_height_spin.setRange(MIN_ROW_HEIGHT_PX, 100)
        self.row_height_spin.setValue(window.settings.row_height_px)
        self.row_height_spin.setSuffix(" px")
        chart_form.addRow("Default row height:", self.row_height_spin)
        layout.addWidget(chart_group)

        apply_btn = QPushButton("Apply Settings")
        apply_btn.clicked.connect(self.apply_settings)
        layout.addWidget(apply_btn)
        layout.addStretch()

    def apply_settings(self):
        s = self.window.settings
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
            except (SleepLogError, FileNotFoundError, OSError):
                self.log = SleepLog()
        else:
            self.log = SleepLog()

        tabs = QTabWidget()
        self.chart_tab = ChartTab(self)
        self.data_tab = DataTab(self)
        self.settings_tab = SettingsTab(self)
        tabs.addTab(self.chart_tab, "Chart")
        tabs.addTab(self.data_tab, "Data")
        tabs.addTab(self.settings_tab, "Settings")
        self.setCentralWidget(tabs)

        self.on_log_changed()

    def on_log_changed(self):
        self.chart_tab.refresh()


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
