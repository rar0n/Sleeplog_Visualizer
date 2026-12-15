"""
MainWindow: holds the app state (settings, time zones, the SleepLog) and the
tabs: Chart | Graphs | Sleep log | Import / Export | Settings. The apply_* methods
are what a settings change calls to take effect at once (see
settings_tab.py). analysis() gives the cached analysis.LogAnalysis of the
log; on_log_changed() (every edit, load or import) invalidates it.
"""
from __future__ import annotations

from dateformat import qt_date, set_date_format

from datetime import datetime

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget

import analysis as A
from analysis_tab import AnalysisTab
from chart_tab import ChartTab
from constants import WINDOW_TITLE
from data_model import SleepLog, SleepLogError
from data_tab import DataTab
from save_load_tab import SaveLoadTab
from custom_widgets import FlowLayout, busy_tick
from settings_manager import LAYOUT_CACHE_PATH, AppSettings
from settings_tab import SettingsTab
from marker_scrollbar import apply_scrollbar_theme
from themes import apply_ui_theme, resolve_theme


# Steps the startup splash's bar is sized for (_startup_step calls, plus
# main.py's "Opening window").
STARTUP_STEPS = 10


class MainWindow(QMainWindow):
    def __init__(self, settings: AppSettings | None = None, splash=None):
        super().__init__()
        # Reports each startup stage to the splash (main.py), if any. While
        # starting, theme changes don't redraw (on_log_changed draws once).
        self._splash = splash
        self._starting = True
        self.setWindowTitle(WINDOW_TITLE)
        self.setMinimumWidth(800)

        self.settings = settings or AppSettings.load()
        FlowLayout.load_order_cache(LAYOUT_CACHE_PATH)
        self.apply_window_size()
        # The active theme, resolved (built-in colors + overrides); see apply_theme().
        self.theme = resolve_theme(self.settings.theme, self.settings.color_overrides())
        self.recording_tz = self.settings.recording_tz()
        self.display_tz = self.settings.display_tz()
        set_date_format(self.settings.date_format)
        # The selection: one or more (first, last) block index ranges (block
        # k = log entry k to k+1; analysis.Selection), shared by the chart,
        # the table, the stats and the Graphs tab. See set_selection().
        self.selection: A.Selection | None = None
        self._selection_entry_count = 0
        self._selection_log_id = 0
        # Bumped on every log change; keys the chart's and analysis caches.
        self.log_revision = 0
        self._positions_restored = False
        self._analysis: A.LogAnalysis | None = None
        self._analysis_key = None

        if self.settings.last_log_path:
            self._startup_step("Reading the sleep log")
            try:
                self.log, _ = SleepLog.load(self.settings.last_log_path,
                                           self.settings.records_date_format)
            except (SleepLogError, ValueError, OSError):
                self.log = SleepLog()
        else:
            self.log = SleepLog()

        tabs = QTabWidget()
        self._startup_step("Building the chart")
        self.chart_tab = ChartTab(self)
        self._startup_step("Building the plots")
        self.analysis_tab = AnalysisTab(self)
        self._startup_step("Building the sleep table")
        self.data_tab = DataTab(self)
        self.save_load_tab = SaveLoadTab(self)
        self._startup_step("Building the settings")
        self.settings_tab = SettingsTab(self)
        tabs.addTab(self.chart_tab, "Chart")
        tabs.addTab(self.analysis_tab, "Graphs")
        tabs.addTab(self.data_tab, "Sleep log")
        tabs.addTab(self.save_load_tab, "Import / Export")
        tabs.addTab(self.settings_tab, "Settings")
        self.apply_button_colors()  # the buttons made above (themes.color_button)
        self.tabs = tabs
        self.setCentralWidget(tabs)

        self._startup_step("Applying the theme")
        self.apply_theme()
        self._startup_step("Analyzing the sleep log")
        self.analysis()
        self._startup_step("Drawing the chart (trend line, prediction, overlays)")
        self.on_log_changed()
        if splash is None:
            self.end_startup()

    def _startup_step(self, text: str):
        if self._splash is not None:
            self._splash.step(text)

    def end_startup(self):
        """Startup is over: the splash is gone, redraws go on as usual."""
        self._splash = None
        self._starting = False
        FlowLayout.save_order_cache(LAYOUT_CACHE_PATH)  # what startup searched

    # ---------- applying settings ----------

    def apply_theme(self):
        """Apply the active theme's colors and look everywhere. Anything
        drawn with theme colors (MainWindow.theme) repaints from here."""
        s = self.settings
        self.theme = resolve_theme(s.theme, s.color_overrides())
        apply_ui_theme(QApplication.instance(), self.theme, int(s.look_value("disabled_fade_pct")))
        self.apply_chart_colors()
        self.apply_plot_colors()
        self.apply_button_colors()

    def apply_button_colors(self):
        """Every button tagged by themes.color_button in its own colors
        (Settings -> GUI -> Button colors; unset ones follow Buttons
        (general))."""
        from PySide6.QtWidgets import QComboBox, QPushButton
        from themes import button_palette, combo_palette
        ui = self.theme["ui"]
        for button in self.findChildren(QPushButton):
            name = button.property("sl_button_colors")
            if name:
                button.setPalette(button_palette(ui, f"{name}_button_text", f"{name}_button"))
        for combo in self.findChildren(QComboBox):  # Drop-down list colors
            name = combo.property("sl_combo_colors")
            if name:
                combo.setPalette(combo_palette(combo, ui, name))

    def apply_scrollbars(self):
        """The chart's and Sleep log's marker scrollbars: theme colors,
        look (handle style, opacities, luminance threshold) and markers."""
        s = self.settings
        apply_scrollbar_theme(
            self.theme["ui"], int(s.look_value("scrollbar_handle_opacity_pct")),
            int(s.look_value("scrollbar_track_opacity_pct")),
            int(s.look_value("scrollbar_marker_luma")), str(s.look_value("scrollbar_handle_style")))
        self.chart_tab.update_markers()
        self.data_tab.update_markers()

    def apply_plot_colors(self):
        """Only the analysis plots' colors."""
        s = self.settings
        self.theme = resolve_theme(s.theme, s.color_overrides())
        self.analysis_tab.refresh()

    def apply_chart_colors(self):
        """Only the chart's colors and selection opacity (no GUI restyle)."""
        s = self.settings
        self.theme = resolve_theme(s.theme, s.color_overrides())
        self.chart_tab.canvas.show_local_time = bool(s.crosshair_local_time)
        self.chart_tab.canvas.font_pt = float(s.look_value("chart_font_pt"))
        # Settings -> GUI -> Colors: Sundays' and today's row dates.
        self.chart_tab.canvas.sunday_color = self.theme["ui"]["sunday_text"]
        self.chart_tab.canvas.today_color = self.theme["ui"]["today_text"]
        self.chart_tab.canvas.set_colors(
            self.theme["chart"], s.look_value("selection_opacity_pct") / 100.0,
            s.look_value("crosshair_label_opacity_pct") / 100.0,
            s.look_value("dst_tint_opacity_pct") / 100.0)
        self.chart_tab.stats_panel.set_colors(self.theme["chart"],
                                              self.theme["ui"]["tooltip_text"],
                                              self.theme["ui"]["tooltip_base"])
        if not self._starting:  # while starting, on_log_changed draws it once
            self.chart_tab.refresh()
        self.apply_scrollbars()  # theme colors and markers

    def settings_color(self, dotted: str) -> str:
        """The active theme's color "group.key" (for the Settings swatches)."""
        return self.settings.color(dotted)

    def apply_window_size(self):
        """Size the window as saved (clamped to the screen); maximized is
        applied by show_as_saved()."""
        s = self.settings
        width, height = int(s.window_width), int(s.window_height)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            width, height = min(width, avail.width()), min(height, avail.height())
        self.resize(max(width, self.minimumWidth()), max(height, 400))

    def show_as_saved(self):
        if self.settings.window_maximized:
            self.showMaximized()
        else:
            self.showNormal()

    def prepare_settings_page(self):
        """Under the splash, once the window has its size: lay out the
        (hidden) Settings page at the width it will get, so its block
        arrangements are searched now (or found in the layout cache)
        rather than on the first visit to the tab."""
        from PySide6.QtWidgets import QStyle
        scroll = self.settings_tab.scroll
        page = scroll.widget()
        size = self.tabs.currentWidget().size()
        bar = scroll.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        width = max(size.width() - bar, 100)
        page.resize(width, max(page.heightForWidth(width), 1))
        if page.layout() is not None:
            page.layout().activate()

    def capture_window_size(self):
        """Store the window's size in the settings (Save Settings). When
        maximized, the normal size is kept for un-maximizing next time."""
        s = self.settings
        s.window_maximized = self.isMaximized()
        size = self.normalGeometry().size() if s.window_maximized else self.size()
        if size.isValid() and size.width() > 0:
            s.window_width, s.window_height = size.width(), size.height()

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

    def apply_date_format(self):
        """Settings -> Time Zones -> Date format: every date shown (dateformat)."""
        set_date_format(self.settings.date_format)
        self.settings_tab.tau_anchor_date_edit.setDisplayFormat(qt_date())
        self.apply_time_zones()  # repaints the table, redraws the chart and the plots

    def apply_all(self):
        """After Load Settings / Reload Defaults: apply every setting."""
        self.apply_theme()
        set_date_format(self.settings.date_format)
        self.settings_tab.tau_anchor_date_edit.setDisplayFormat(qt_date())
        self.apply_time_zones()
        self.on_log_changed()

    @property
    def selected_times(self) -> A.TimeRanges | None:
        """The selection's display-time spans, or None."""
        return A.selection_times(self.analysis(), self.selection) if self.selection else None

    @property
    def selected_range(self) -> tuple[datetime, datetime] | None:
        """From the selection's first start to its last end, or None."""
        times = self.selected_times
        return (times.first, times.last) if times else None

    def _valid_selection(self, selection) -> A.Selection | None:
        """Normalized (analysis.normalize_selection), ranges outside the log dropped."""
        sel = A.normalize_selection(selection)
        if sel is None:
            return None
        n = len(self.log.timestamps)
        return tuple(r for r in sel if 0 <= r[0] <= r[1] < n - 1) or None

    def set_selection(self, selection, source=None):
        """Make `selection` (a (first, last) block range or several) the current selection (what the stats
        panel and the Analysis tab's Selection range use). `source` is the
        view it was made in (chart_tab or data_tab), which already shows it;
        the other view is left alone (show_selection_in() crosses over, from
        the right-click menus). None with no source (Clear selection, Esc,
        log changes) clears it in both views."""
        selection = self._valid_selection(selection)
        self.selection = selection
        self._selection_entry_count = len(self.log.timestamps)
        self._selection_log_id = id(self.log)
        if selection is None and source is None:
            self.chart_tab.show_selection(None)
            self.data_tab.show_selection(None)
        self.chart_tab.refresh_stats()
        self.analysis_tab.on_selection_changed()

    def set_link_x_axes(self, on: bool):
        """Linked x axes in the Analysis plots: the Settings checkbox and its
        copy on the Analysis tab both land here and are kept in step."""
        on = bool(on)
        self.settings.link_x_axes = on
        for box in (self.settings_tab.link_x_check, self.analysis_tab.link_x_check):
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)
        self.settings_tab._changed()

    def set_projection_method(self, method: str):
        """The projection method: the Settings combo and its copy in the
        Chart tab's side panel both land here and are kept in step."""
        self.settings.projection_method = str(method)
        for combo in (self.settings_tab.proj_combo, self.chart_tab.proj_combo):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(combo.findData(method), 0))
            combo.blockSignals(False)
        self.settings_tab._sync_projection_enabled()
        self.chart_tab.refresh()
        self.settings_tab._changed()

    def set_plot_lines(self, moving_average: bool | None = None, trend: bool | None = None):
        """Moving average lines / trend lines in the Graphs tab: the Settings
        checkboxes and their copies on the Graphs tab all land here and are
        kept in step."""
        s = self.settings
        if moving_average is not None:
            s.moving_average_enabled = bool(moving_average)
        if trend is not None:
            s.plot_trend_lines = bool(trend)
        st, at = self.settings_tab, self.analysis_tab
        for box, on in ((st.ma_check, s.moving_average_enabled),
                        (at.ma_check, s.moving_average_enabled),
                        (st.plot_trend_check, s.plot_trend_lines),
                        (at.trend_check, s.plot_trend_lines)):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        st._sync_ma_enabled()
        at.refresh()
        st._changed()

    def show_selection_in(self, selection, where: str, go: bool = False):
        """Right-click menus: mark `selection` in the chart or the Sleep log
        ("chart" / "table") and scroll it into view; it becomes the current
        selection. `go` also switches to that tab."""
        selection = self._valid_selection(selection)
        if selection is None:
            return
        view = self.chart_tab if where == "chart" else self.data_tab
        if where == "chart":
            self.chart_tab.show_selection(selection, scroll=True)
        else:
            self.data_tab.show_selection(selection)
        self.set_selection(selection, source=view)
        if go:
            self.tabs.setCurrentWidget(view)

    def analysis(self) -> A.LogAnalysis:
        """The log's analysis (periods, naps, cycles), cached until the log,
        a time zone or the nap options change."""
        s = self.settings
        key = (id(self.log), self.log_revision, self.recording_tz, self.display_tz,
               bool(s.ignore_naps), int(s.nap_max_minutes),
               bool(s.merge_wakes), int(s.merge_max_minutes), bool(s.fit_skip_marked),
               bool(s.naps_to_sleep), bool(s.brief_to_wake))
        if self._analysis is None or self._analysis_key != key:
            self._analysis = A.analyze(self.log, self.recording_tz, self.display_tz,
                                       bool(s.ignore_naps), int(s.nap_max_minutes),
                                       bool(s.merge_wakes), int(s.merge_max_minutes),
                                       skip_marked=bool(s.fit_skip_marked),
                                       naps_to_sleep=bool(s.naps_to_sleep),
                                       brief_to_wake=bool(s.brief_to_wake))
            self._analysis_key = key
            self._plot_analysis = None
        return self._analysis

    def plot_analysis(self) -> A.LogAnalysis:
        """analysis() for the Graphs tab: without marked sleeps (and the
        wakes next to them) when Settings leave them out of the plots."""
        a = self.analysis()
        if not self.settings.plot_skip_marked:
            return a
        if getattr(self, "_plot_analysis", None) is None or self._plot_analysis[0] is not a:
            self._plot_analysis = (a, A.without_marked(a))
        return self._plot_analysis[1]

    def apply_analysis_options(self):
        """After Ignore naps / nap limit / short wake merging changed."""
        self.chart_tab.refresh_stats()
        self.chart_tab.refresh()  # the trend line
        self.analysis_tab.refresh()

    def on_log_changed(self):
        self.log_revision += 1
        self.chart_tab.refresh()
        busy_tick()  # startup splash: bar, Cancel
        if self.selection is not None and (len(self.log.timestamps) != self._selection_entry_count
                                           or id(self.log) != self._selection_log_id):
            # Another log, or entries added or removed: the indices no
            # longer mean the same blocks.
            self.set_selection(None)
        else:
            self.chart_tab.show_selection(self.chart_tab.canvas.selection)
        busy_tick()
        self.chart_tab.refresh_stats()
        busy_tick()
        self.analysis_tab.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if not self._positions_restored:
            self._positions_restored = True
            # After the first layout pass, so the chart and table know their size.
            QTimer.singleShot(0, self._restore_view_positions)

    def _record_view_positions(self):
        s = self.settings
        if s.save_view_positions and self.log.timestamps:
            s.chart_top_row_start = self.chart_tab.top_row_start()
            s.table_top_row = self.data_tab.top_row()
        else:
            s.chart_top_row_start, s.table_top_row = "", -1

    def _restore_view_positions(self):
        s = self.settings
        if not s.save_view_positions or not self.log.timestamps:
            return
        self.chart_tab.scroll_to_row_start(s.chart_top_row_start)
        self.data_tab.scroll_to_top_row(int(s.table_top_row))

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
            if answer == QMessageBox.Cancel:
                event.ignore()  # stay on the current tab (Ragnar)
                return
            if answer == QMessageBox.Save and not self.settings_tab.save_settings():
                # The save failed: its status line on the Settings tab says why.
                self.tabs.setCurrentWidget(self.settings_tab)
                event.ignore()
                return
        # Working state (days per line, current file, import options, view
        # positions) is always kept; unsaved settings only if saved above.
        self._record_view_positions()
        self.settings.save_quiet()
        FlowLayout.save_order_cache(LAYOUT_CACHE_PATH)
        from chart_tab import shutdown_backtests
        shutdown_backtests()
        super().closeEvent(event)
