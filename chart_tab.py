"""
ChartTab: the actogram chart page. Left: Days per line, the chart canvas
(chart_widget.ActogramCanvas) with its own scrollbar, wheel scrolling and
Ctrl+wheel zoom, range selection and the click-info line. Right: a side
panel (in a splitter, so it can be narrowed or collapsed) with the
Statistics block (stats_panel.StatsPanel) for all data and the selection.
Reads the log, time zones, analysis and chart settings from the MainWindow
it is given.
"""
from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QScrollBar, QSpinBox, QSplitter, QVBoxLayout,
    QWidget,
)

import analysis as A
from chart_widget import (
    ActogramCanvas, ChartConfig, build_rows, to_display_log,
    effective_row_height_px, compute_visible_rows,
)
from settings_page import group_block
from stats_panel import StatsPanel

if TYPE_CHECKING:
    from main_window import MainWindow

SIDE_PANEL_WIDTH = 300
SIDE_PANEL_MIN_WIDTH = 220


class ChartTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.splitter = QSplitter(Qt.Horizontal)
        self.splitter.setChildrenCollapsible(True)
        outer.addWidget(self.splitter)

        chart_side = QWidget()
        layout = QVBoxLayout(chart_side)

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
        self.splitter.addWidget(chart_side)

        # ---- side panel ----
        panel_page = QWidget()
        panel_layout = QVBoxLayout(panel_page)
        panel_layout.setContentsMargins(6, 0, 6, 6)
        self.stats_panel = StatsPanel()
        panel_layout.addWidget(group_block("Statistics", self.stats_panel, space_above=False))
        panel_layout.addStretch(1)
        self.side_panel = QScrollArea()
        self.side_panel.setWidgetResizable(True)
        self.side_panel.setFrameShape(QFrame.NoFrame)
        self.side_panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.side_panel.setWidget(panel_page)
        self.side_panel.setMinimumWidth(SIDE_PANEL_MIN_WIDTH)
        self.splitter.addWidget(self.side_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setCollapsible(0, False)
        self._panel_sized = False

    def showEvent(self, event):
        super().showEvent(event)
        if not self._panel_sized and self.width() > 0:
            # First show: give the panel its width (less in a narrow window);
            # after that the splitter keeps what the user drags it to.
            self._panel_sized = True
            panel = max(SIDE_PANEL_MIN_WIDTH, min(SIDE_PANEL_WIDTH, int(self.width() * 0.28)))
            self.splitter.setSizes([max(self.width() - panel, 1), panel])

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
        self.refresh_stats()

    def refresh_stats(self):
        """Statistics for all data and the selection (MainWindow.analysis())."""
        w = self.window
        if not w.log.timestamps:
            self.stats_panel.show_summaries(None, None, w.settings.ignore_naps)
            return
        result = w.analysis()
        selection = A.summarize(result, *w.selected_range) if w.selected_range else None
        self.stats_panel.show_summaries(A.summarize(result), selection, w.settings.ignore_naps)

    def _config(self) -> ChartConfig:
        return ChartConfig(days_per_line=self.window.settings.days_per_line)

    def _cached_display_log(self):
        log = self.window.log
        key = (id(log), self.window.log_revision, self.window.recording_tz, self.window.display_tz)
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
