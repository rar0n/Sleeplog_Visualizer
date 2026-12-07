"""
MainWindow: holds the app state (settings, time zones, the SleepLog) and the
four tabs: Chart | Sleep table | Save / Load | Settings. The apply_* methods are
what a settings change calls to take effect at once (see settings_tab.py).
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget

from chart_tab import ChartTab
from constants import WINDOW_TITLE
from data_model import SleepLog, SleepLogError
from data_tab import DataTab
from save_load_tab import SaveLoadTab
from settings_manager import AppSettings
from settings_tab import SettingsTab
from themes import apply_ui_theme, resolve_theme


class MainWindow(QMainWindow):
    def __init__(self, settings: AppSettings | None = None):
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.setMinimumWidth(800)
        self.resize(1100, 800)

        self.settings = settings or AppSettings.load()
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
        tabs.addTab(self.data_tab, "Sleep table")
        tabs.addTab(self.save_load_tab, "Save / Load")
        tabs.addTab(self.settings_tab, "Settings")
        self.tabs = tabs
        self.setCentralWidget(tabs)

        self.apply_theme()
        self.on_log_changed()

    # ---------- applying settings ----------

    def apply_theme(self):
        theme = resolve_theme(self.settings.theme, self.settings.color_overrides())
        apply_ui_theme(QApplication.instance(), theme)
        self.chart_tab.canvas.set_colors(theme["chart"])

    def apply_time_zones(self):
        self.recording_tz = self.settings.recording_tz()
        self.display_tz = self.settings.display_tz()
        model = self.data_tab.model
        model.recording_tz = self.recording_tz
        # Durations depend on the recording zone: repaint the table (its
        # dataChanged handler also refreshes the chart).
        if model.rowCount() and model.columnCount():
            model.dataChanged.emit(model.index(0, 0),
                                   model.index(model.rowCount() - 1, model.columnCount() - 1))
        else:
            self.on_log_changed()

    def apply_all(self):
        """After Load Settings / Reload Defaults: apply every setting."""
        self.apply_theme()
        self.apply_time_zones()
        self.on_log_changed()

    def on_log_changed(self):
        self.chart_tab.refresh()

    def closeEvent(self, event):
        if self.settings_tab.dirty:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle("Unsaved settings")
            box.setText("The settings have changes that are not saved.")
            box.setInformativeText("Save them before closing?")
            box.setStandardButtons(QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            box.setDefaultButton(QMessageBox.Save)
            answer = box.exec()
            if answer == QMessageBox.Cancel or (answer == QMessageBox.Save and not self.settings_tab.save_settings()):
                # Cancelled, or the save failed (its status line says why).
                self.tabs.setCurrentWidget(self.settings_tab)
                event.ignore()
                return
        # Working state (days per line, current file, import options) is
        # always kept; unsaved settings only if saved above.
        self.settings.save_quiet()
        super().closeEvent(event)
