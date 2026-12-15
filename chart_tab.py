"""
ChartTab: the actogram chart page. Left: Days per line, the chart canvas
(chart_widget.ActogramCanvas) with its own scrollbar, wheel scrolling and
Ctrl+wheel zoom, block selection (see chart_widget) with its label and
Clear button, and the click-info line. Right: a side
panel (in a splitter, so it can be narrowed or collapsed) with the
Statistics block (stats_panel.StatsPanel) for all data and the selection.
Reads the log, time zones, analysis and chart settings from the MainWindow
it is given.
"""
from __future__ import annotations

from dateformat import D, DT

from datetime import date, datetime, time, timedelta
import queue
import threading
from concurrent.futures import Future
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGroupBox, QHBoxLayout, QSizePolicy, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QSpinBox, QSplitter, QVBoxLayout,
    QApplication, QStyle, QWidget,
)

import analysis as A
import awake as W
from themes import color_button, color_combo  # Settings -> GUI -> Button / Drop-down list colors


class _Worker:
    """One daemon thread running jobs in order (a daemon, so closing the app
    never waits for a back-test). submit() returns a concurrent Future."""

    def __init__(self):
        self._jobs: queue.Queue = queue.Queue()
        threading.Thread(target=self._run, name="backtest", daemon=True).start()

    def submit(self, fn, *args, **kwargs) -> Future:
        future: Future = Future()
        self._jobs.put((future, fn, args, kwargs))
        return future

    def _run(self):
        while True:
            future, fn, args, kwargs = self._jobs.get()
            if not future.set_running_or_notify_cancel():
                continue
            try:
                future.set_result(fn(*args, **kwargs))
            except BaseException as e:  # noqa: BLE001 - handed to the GUI side
                future.set_exception(e)


class _ProcessWorker:
    """Back-tests in a separate process (one, jobs in order). A thread
    shared Python's lock (GIL) with the window: for the 4-5 s the back-tests
    took after start on a long log, scrolling the chart was about 50%
    slower. A process runs beside it on another core. Started on first use
    ("spawn": a fresh interpreter, no copy of the Qt state); if that fails,
    falls back to the thread (_Worker). shutdown() at close stops it
    without waiting for a running back-test."""

    def __init__(self):
        self._pool = None
        self._thread = None

    def submit(self, fn, *args, **kwargs) -> Future:
        if self._thread is None and self._pool is None:
            try:
                import multiprocessing
                from concurrent.futures import ProcessPoolExecutor
                self._pool = ProcessPoolExecutor(
                    max_workers=1, mp_context=multiprocessing.get_context("spawn"))
            except (OSError, ValueError, ImportError):
                self._thread = _Worker()
        if self._pool is not None:
            try:
                return self._pool.submit(fn, *args, **kwargs)
            except Exception:  # noqa: BLE001 - a broken pool: go on in a thread
                self._pool = None
                self._thread = _Worker()
        return self._thread.submit(fn, *args, **kwargs)

    def shutdown(self):
        pool, self._pool = self._pool, None
        if pool is None:
            return
        for proc in list(getattr(pool, "_processes", {}).values()):
            try:
                proc.terminate()  # don't wait for a running back-test
            except Exception:  # noqa: BLE001
                pass
        pool.shutdown(wait=False, cancel_futures=True)


# Back-tests run here, one at a time, so a long log (whole-log fits, the
# Fourier and periodogram methods: seconds) never holds up the window.
_BT_POOL = _ProcessWorker()


def shutdown_backtests():
    """At close (MainWindow.closeEvent)."""
    _BT_POOL.shutdown()
from chart_widget import (
    ActogramCanvas, ChartConfig, ChartOverlay, build_rows, tau_first_row_start, to_display_log,
    effective_row_height_px, compute_visible_rows, MAX_DAYS_PER_LINE,
)
from marker_scrollbar import MarkerScrollBar
from settings_page import group_block
from stats_panel import StatsPanel

if TYPE_CHECKING:
    from main_window import MainWindow

SIDE_PANEL_WIDTH = 320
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
        self.days_spin.setRange(1, MAX_DAYS_PER_LINE)
        self.days_spin.setValue(window.settings.days_per_line)
        self.days_spin.valueChanged.connect(self.on_days_changed)
        controls.addWidget(self.days_spin)
        self.planet_combo = QComboBox()
        self.planet_combo.addItems(list(A.PLANET_DAYS))
        self.planet_combo.setToolTip(
            "Day length of the chart rows when it isn't normalized: a planet's mean solar day "
            "(noon to noon), shown in the day length field. Earth = 24 h; Mars 24:39:35.244 (the "
            "sol). Off while Normalize to Non-24 day length is on.")
        self.planet_combo.setCurrentText(
            window.settings.chart_planet if window.settings.chart_planet in A.PLANET_DAYS
            else "Earth")
        self.planet_combo.currentTextChanged.connect(self._on_planet)
        controls.addWidget(self.planet_combo)
        controls.addSpacing(16)
        s = window.settings
        self.tau_check = QCheckBox("Normalize to Non-24 day length:")
        self.tau_check.setToolTip(
            "Normalized (Non-24) chart: each row starts one day length after the row above "
            "instead of 24 hours, so sleep that follows this period lines up vertically. "
            "The hour ticks then mark quarters of that day; the crosshair still shows real time.")
        self.tau_check.setChecked(bool(s.tau_mode))
        self.tau_check.toggled.connect(self._on_tau_mode)
        controls.addWidget(self.tau_check)
        self.tau_edit = QLineEdit()
        self.tau_edit.setPlaceholderText("H:MM:SS.fff")
        self.tau_edit.setFixedWidth(self.tau_edit.fontMetrics().horizontalAdvance("00:00:00.0000") + 16)
        self.tau_edit.setToolTip(
            "Day length of the normalized chart, as H:MM:SS.fff (e.g. 24:39:35.244), H:MM or "
            f"decimal hours; {A.DAY_LENGTH_RANGE[0]:g} to {A.DAY_LENGTH_RANGE[1]:g} hours. "
            "Press Enter to apply.")
        if s.tau_hours:
            self.tau_edit.setText(A.fmt_hms(float(s.tau_hours), 3))
        self.tau_edit.editingFinished.connect(self._on_tau_text)
        controls.addWidget(self.tau_edit)
        self.tau_measured_button = QPushButton("Use measured")
        self.tau_measured_button.setToolTip(
            "Fill in the day length measured from the main sleeps' onsets: of the selection (from its first to its last day) "
            "if there is one, else of all data (the Statistics panel's \"Day length (τ)\").")
        self.tau_measured_button.clicked.connect(self._on_tau_measured)
        controls.addWidget(self.tau_measured_button)
        self.tau_pg_button = QPushButton("Use periodogram peak")
        self.tau_pg_button.setToolTip(
            "Fill in the strongest period of the main sleeps' periodogram (Settings → Graphs → "
            "Periodogram: method Lomb-Scargle or chi-square, and its period range): of the "
            "selection (from its first to its last day) if there is one, else of all data. "
            "The same peak as a Periodogram plot of Sleep over that range.")
        self.tau_pg_button.clicked.connect(self._on_tau_periodogram)
        controls.addWidget(self.tau_pg_button)
        self._sync_day_controls()
        controls.addStretch()
        self.selection_label = QLabel("")
        controls.addWidget(self.selection_label)
        self.clear_button = QPushButton("Clear selection")
        self.clear_button.setToolTip("Clear the selection (or press Esc in the chart).")
        self.clear_button.clicked.connect(lambda: self.window.set_selection(None))
        controls.addWidget(self.clear_button)
        layout.addLayout(controls)
        color_combo(self.planet_combo, "planet")
        for b, name in ((self.tau_measured_button, "tau_measured"),
                        (self.tau_pg_button, "tau_periodogram"),
                        (self.clear_button, "clear_selection")):
            color_button(b, name)

        chart_row = QHBoxLayout()
        self.canvas = ActogramCanvas()
        self.canvas.set_selection_callback(self._on_canvas_selection)
        self.canvas.units_provider = self._block_units
        self._units_cache: tuple = (None, None)
        self.canvas.setContextMenuPolicy(Qt.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._context_menu)
        self.canvas.set_wheel_callback(self.on_wheel)
        self.canvas.set_resize_callback(self.refresh)
        self.canvas.set_click_callback(self.on_chart_click)
        chart_row.addWidget(self.canvas, stretch=1)

        self._display_log_cache = None
        self._display_log_cache_key = None

        # Ported from DirComp: a tick per row that holds part of the selection.
        self.vscroll = MarkerScrollBar(orientation=Qt.Vertical)
        self._marker_key = None
        self.vscroll.valueChanged.connect(self.refresh)
        chart_row.addWidget(self.vscroll)

        layout.addLayout(chart_row, stretch=1)

        self.click_info_label = QLabel("Click a segment for details.")
        layout.addWidget(self.click_info_label)
        self.splitter.addWidget(chart_side)

        # ---- side panel ----
        panel_page = QWidget()
        panel_layout = QVBoxLayout(panel_page)
        panel_layout.setContentsMargins(12, 0, 12, 6)  # same room left and right of the groups
        self.stats_panel = StatsPanel()
        panel_layout.addWidget(group_block("Statistics", self.stats_panel, space_above=False))
        # Quick options: copies of Settings -> Sleep / wake handling -> Ignore naps / short wakes.
        quick = QGroupBox("")
        quick_layout = QVBoxLayout(quick)
        self.naps_copy = QCheckBox()
        self.merge_copy = QCheckBox()
        for check in (self.naps_copy, self.merge_copy):
            check.toggled.connect(self._on_analysis_copy)
            quick_layout.addWidget(check)
        panel_layout.addWidget(group_block("Quick options", quick))
        self.sync_analysis_options()
        panel_layout.addWidget(group_block("Overlays", self._build_trend_group()))
        panel_layout.addStretch(1)
        self.side_panel = QScrollArea()
        self.side_panel.setWidgetResizable(True)
        self.side_panel.setFrameShape(QFrame.NoFrame)
        self.side_panel.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.side_panel.setWidget(panel_page)
        self.side_panel.setMinimumWidth(SIDE_PANEL_MIN_WIDTH)
        # Below the scrolling panel, always visible: Export to PDF at the
        # bottom right, a progress bar left of it while a PDF is written.
        from status_row import StatusRow
        pdf_btn = QPushButton("Export to PDF...")
        pdf_btn.setToolTip("The sleep chart as a PDF, drawn for the paper: whole log, chart "
                           "selection, the rows on screen or a date range (also on Import / "
                           "Export).")
        pdf_btn.clicked.connect(lambda: window.save_load_tab.on_export_pdf("chart"))
        color_button(pdf_btn, "chart_pdf")  # Settings -> GUI -> Button colors
        self.status_row = StatusRow(pdf_btn, text_stretch=0)
        self.status_row.label.hide()  # no text here: it would widen the panel
        self.status_row.layout().setContentsMargins(12, 2, 12, 6)
        side_host = QWidget()
        side_layout = QVBoxLayout(side_host)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(0)
        side_layout.addWidget(self.side_panel, 1)
        side_layout.addWidget(self.status_row)
        self.splitter.addWidget(side_host)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setCollapsible(0, False)
        self.splitter.splitterMoved.connect(lambda *_: (self._fit_trend_label(), self._fit_window_label()))
        self._panel_sized = False

    def sync_analysis_options(self):
        """Show the settings' Ignore naps / Ignore short wakes on the copies."""
        s = self.window.settings
        for check, on, text, tip in (
                (self.naps_copy, s.ignore_naps, f"Ignore naps (under {s.nap_max_minutes} min)",
                 "Copy of Settings → Sleep / wake handling → Ignore naps: sleeps shorter than the limit are "
                 "naps, left out of the main-sleep stats; their time counts as awake."),
                (self.merge_copy, s.merge_wakes,
                 f"Ignore short wakes (under {s.merge_max_minutes} min)",
                 "Copy of Settings → Sleep / wake handling → Ignore short wakes: sleeps with only a short wake "
                 "between them count as one sleep, the short wakes as sleep.")):
            check.blockSignals(True)
            check.setChecked(bool(on))
            check.blockSignals(False)
            check.setText(text)
            check.setToolTip(tip + " The limit is set in Settings → Graphs. Shared by all themes.")

    def _on_analysis_copy(self, *_):
        """Drives the Settings tab's checkboxes, whose handlers apply the
        change everywhere and sync back here."""
        st = self.window.settings_tab
        st.ignore_naps_check.setChecked(self.naps_copy.isChecked())
        st.merge_check.setChecked(self.merge_copy.isChecked())

    def _build_trend_group(self) -> QGroupBox:
        s = self.window.settings
        group = QGroupBox("")
        box = QVBoxLayout(group)
        self.trend_check = QCheckBox("Trend line")
        self.trend_check.setToolTip(
            "A straight line through the main sleeps' onsets (naps left out as set in "
            "Settings → Sleep / wake handling → Naps), fitted to the selection or the last days "
            "(Settings → Chart → Trend line and prediction). It is drawn over the fitted "
            "sleeps and on through the prediction.")
        self.trend_check.setChecked(bool(s.chart_trend_line))
        self.trend_check.toggled.connect(self._on_trend_toggles)
        self.predict_check = QCheckBox("Prediction")
        self.predict_check.setToolTip(
            "Faint sleep blocks past the log's end, where the trend line puts the next "
            "onsets, each as long as the fitted sleeps on average. How many days: Settings "
            "→ Chart → Trend line and prediction.")
        self.predict_check.setChecked(bool(s.chart_prediction))
        self.predict_check.toggled.connect(self._on_trend_toggles)
        self.backtest_check = QCheckBox("Back-test line")
        self.backtest_check.setToolTip(
            "The projection as it stood before the back-tested onsets (the last Back-test "
            "onsets, Settings \u2192 Chart \u2192 Trend line and prediction): fitted to the "
            "sleeps before them with the current method, drawn on through them and to the "
            "end of the prediction, so you can see how far the real onsets strayed from it. "
            "Color: Back-test line.")
        self.backtest_check.setChecked(bool(s.chart_backtest_line))
        self.backtest_check.toggled.connect(self._on_trend_toggles)
        self.moon_check = QCheckBox("Moon phases")
        self.moon_check.setToolTip(
            "Moon markers at their times on the chart: new moon (\u25cb), full moon (\u25cf), "
            "and the quarters or all eight phases as set in Settings \u2192 Chart \u2192 Moon "
            "phases, seen from the hemisphere set there. The same setting as Settings \u2192 "
            "Chart \u2192 Moon phases \u2192 Show. Computed, accurate to about an hour. Color: "
            "Moon phases in the chart's color table.")
        self.moon_check.setChecked(bool(s.chart_moon))
        self.moon_check.toggled.connect(self._on_trend_toggles)
        row = QHBoxLayout()
        row.addWidget(self.trend_check)
        row.addWidget(self.predict_check)
        row.addStretch(1)
        box.addLayout(row)
        box.addWidget(self.backtest_check)
        box.addWidget(self.moon_check)
        self.window_check = QCheckBox("Awake window")
        self.window_check.setToolTip(
            "Tints a time of day on the chosen weekdays (Settings \u2192 Chart \u2192 Awake "
            "window, e.g. 09:00-17:00 Mon-Fri): green where you were fully awake, yellow partly, "
            "red not awake (by Count as full there). Past the log's end, with the prediction "
            "on, by the predicted sleeps, and each day's chance of being fully awake is written "
            "in its window. The counts are in the Statistics panel.")
        self.window_check.setChecked(bool(s.chart_awake_window))
        self.window_check.toggled.connect(self._on_trend_toggles)
        box.addWidget(self.window_check)
        self.proj_combo = QComboBox()
        color_combo(self.proj_combo, "chart_projection")  # GUI -> Drop-down list colors
        for value, label in A.PROJECTION_METHODS.items():
            self.proj_combo.addItem(label, value)
        self.proj_combo.setCurrentIndex(max(self.proj_combo.findData(s.projection_method), 0))
        self.proj_combo.setToolTip(
            "How the trend line and prediction are worked out (more in Settings \u2192 Chart "
            "\u2192 Trend line and prediction). Hover the text below for how far off each "
            "method would have been on your last onsets.")
        self.proj_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.proj_combo.setMinimumContentsLength(12)
        self.proj_combo.currentIndexChanged.connect(
            lambda *_: self.window.set_projection_method(self.proj_combo.currentData()))
        box.addWidget(self.proj_combo)
        box.addLayout(self._build_prediction_copies())
        self.trend_label = QLabel("")
        self.trend_label.setWordWrap(True)
        self.trend_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.MinimumExpanding)
        box.addWidget(self.trend_label)
        self.window_label = QLabel("")
        self.window_label.setWordWrap(True)
        self.window_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.MinimumExpanding)
        self.window_label.hide()
        box.addWidget(self.window_label)
        self._trend_cache_key = None
        self._trend_cache = (None, "")
        return group

    def _build_prediction_copies(self):
        """Copies of Settings -> Chart -> Trend line and prediction -> Prediction
        look, Uncertainty from, Hide below and Contrast (Ragnar's ask). They
        drive the Settings tab's controls (whose handlers apply and save the
        change); sync_prediction_copies() keeps them in step."""
        from custom_widgets import SliderDoubleSpinBox, SliderSpinBox, SpinSlider
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout()
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(3)
        self.look_copy = QComboBox()
        for value, label in W.PREDICTION_STYLES.items():
            self.look_copy.addItem(label, value)
        self.unc_copy = QComboBox()
        for value, label in W.UNCERTAINTY_METHODS.items():
            self.unc_copy.addItem(label, value)
        for combo, name in ((self.look_copy, "Look"), (self.unc_copy, "Uncertainty")):
            color_combo(combo, "chart_projection")  # GUI -> Drop-down list colors
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)
        self.hide_copy = SliderSpinBox()
        self.hide_copy.setRange(0, 50)
        self.hide_copy.setSuffix("%")
        self.contrast_copy = SliderDoubleSpinBox()
        self.contrast_copy.setRange(0.5, 5.0)
        self.contrast_copy.setSingleStep(0.1)
        self.contrast_copy.setDecimals(1)
        tips = ("Copy of Settings \u2192 Chart \u2192 Trend line and prediction \u2192 ")
        rows = (("Look", self.look_copy, None, "Prediction look"),
                ("Uncertainty", self.unc_copy, None, "Uncertainty from"),
                ("Hide below", self.hide_copy, SpinSlider(self.hide_copy, width=90, min_width=40,
                                                          live=False), "Hide below"),
                ("Contrast", self.contrast_copy, SpinSlider(self.contrast_copy, width=90,
                                                            min_width=40, live=False),
                 "Contrast"))
        for r, (title, widget, slider, name) in enumerate(rows):
            label = QLabel(title)
            widget.setToolTip(tips + name + " (the same setting).")
            label.setToolTip(widget.toolTip())
            grid.addWidget(label, r, 0)
            if slider is None:
                grid.addWidget(widget, r, 1, 1, 2)
            else:
                grid.addWidget(widget, r, 1)
                grid.addWidget(slider, r, 2)
        grid.setColumnStretch(2, 1)
        self.sync_prediction_copies()
        self.look_copy.currentIndexChanged.connect(self._on_prediction_copy)
        self.unc_copy.currentIndexChanged.connect(self._on_prediction_copy)
        self.hide_copy.valueChanged.connect(self._on_prediction_copy)
        self.contrast_copy.valueChanged.connect(self._on_prediction_copy)
        return grid

    def sync_prediction_copies(self):
        """Show the settings on the Overlays copies (no signals)."""
        s = self.window.settings
        for widget, setter, value in (
                (self.look_copy, "setCurrentIndex", max(self.look_copy.findData(s.prediction_style), 0)),
                (self.unc_copy, "setCurrentIndex", max(self.unc_copy.findData(s.prediction_uncertainty), 0)),
                (self.hide_copy, "setValue", int(s.prediction_hide_pct)),
                (self.contrast_copy, "setValue", float(s.prediction_contrast))):
            widget.blockSignals(True)
            getattr(widget, setter)(value)
            widget.blockSignals(False)
        fuzzy = s.prediction_style != "sharp"
        self.hide_copy.setEnabled(fuzzy)  # the sliders follow
        self.contrast_copy.setEnabled(fuzzy)

    def _on_prediction_copy(self, *_):
        st = getattr(self.window, "settings_tab", None)
        if st is None:
            return
        st.pred_style_combo.setCurrentIndex(
            max(st.pred_style_combo.findData(self.look_copy.currentData()), 0))
        st.unc_combo.setCurrentIndex(max(st.unc_combo.findData(self.unc_copy.currentData()), 0))
        st.trend_spins["prediction_hide_pct"].setValue(int(self.hide_copy.value()))
        st.contrast_spin.setValue(float(self.contrast_copy.value()))

    def _on_trend_toggles(self, *_):
        s = self.window.settings
        s.chart_trend_line = self.trend_check.isChecked()
        s.chart_prediction = self.predict_check.isChecked()
        s.chart_moon = self.moon_check.isChecked()
        s.chart_backtest_line = self.backtest_check.isChecked()
        s.chart_awake_window = self.window_check.isChecked()
        st = getattr(self.window, "settings_tab", None)
        if st is not None:
            st.sync_moon_show()
            st.sync_window_show()
        s.save_quiet(("chart_trend_line", "chart_prediction", "chart_moon",
                      "chart_backtest_line", "chart_awake_window"))
        top = self.top_row_start()
        self.refresh()
        self.scroll_to_row_start(top)

    def trend(self) -> tuple[A.OnsetTrend | None, str]:
        """The onset trend line (None if off or not enough sleeps) and a
        line saying what it was fitted to."""
        w, s = self.window, self.window.settings
        if (not (s.chart_trend_line or s.chart_prediction or s.chart_backtest_line)
                or not w.log.timestamps):
            return None, ""
        chart_sel = self.canvas.selection
        use_sel = bool(s.trend_fit_selection) and chart_sel is not None
        key = (w.log_revision, id(w.log), w.recording_tz, w.display_tz, bool(s.ignore_naps),
               int(s.nap_max_minutes), bool(s.merge_wakes), int(s.merge_max_minutes),
               int(s.trend_fit_days),
               s.n24_limits(),
               str(s.projection_method), int(s.projection_half_life_days), int(s.fourier_terms),
               bool(s.fourier_keep_day),
               bool(s.projection_use_naps), bool(s.projection_use_brief),
               int(s.backtest_onsets), bool(s.chart_backtest_line), int(s.periodogram_min_hours),
               int(s.periodogram_max_hours), bool(s.fit_skip_marked),
               chart_sel if use_sel else None)
        if key == self._trend_cache_key:
            return self._trend_cache
        a = w.analysis()
        mains = a.main_sleeps
        if use_sel:
            times = A.selection_times(a, chart_sel)
            mains = [p for p in mains if times is not None and A.in_range(p.start, times, None)]
            source = "the selection"
        elif int(s.trend_fit_days) > 0 and mains:
            since = mains[-1].start - timedelta(days=int(s.trend_fit_days))
            mains = [p for p in mains if p.start >= since]
            source = f"the last {int(s.trend_fit_days)} days"
        else:
            source = "the whole log"
        limits = s.n24_limits()
        opts = dict(half_life_days=float(s.projection_half_life_days),
                    naps=a.naps if a.ignore_naps else None,
                    brief=a.brief if a.merge_wakes else None,
                    use_naps=bool(s.projection_use_naps) and a.ignore_naps,
                    use_brief=bool(s.projection_use_brief) and a.merge_wakes,
                    pg_range=(float(s.periodogram_min_hours), float(s.periodogram_max_hours)),
                    fourier_terms=int(s.fourier_terms),
                    fourier_keep_day=bool(s.fourier_keep_day))
        method = str(s.projection_method)
        self._fit_mains, self._fit_opts = mains, opts
        trend = A.project(mains, method, limits, **opts)
        if trend is None:
            text = f"Not enough main sleeps in {source} for a trend line (at least 4)."
        else:
            text = (f"Day length {A.fmt_hms(trend.tau_hours)} from {trend.points} sleeps in "
                    f"{source}; mean sleep {A.fmt_hm(trend.sleep_hours)}.")
            if trend.model is not None:
                m = trend.model
                text += (f" Model: body clock amplitude {m.amp:.2f}, thresholds "
                         f"{m.upper:.2f} / {m.lower:.2f}, fitted onsets and wake-ups about "
                         f"{A.fmt_hm(m.rms)} off.")
            if trend.terms:
                text += (f" {len(trend.terms)} epicycles: "
                         + ", ".join(A.fmt_hm(p) for p in trend.terms[:4])
                         + (", ..." if len(trend.terms) > 4 else "") + " h.")
            if trend.naps is not None and trend.naps[0] >= 0.5:
                text += (f" Naps predicted ({trend.naps[0]:.0%} of days, "
                         f"{A.fmt_hm(trend.naps[2])} long).")
            last = a.times[-1] if a.times else None
            if last is not None:
                nxt = next((t for t in (trend.onset(k) for k in range(0, 400)) if t > last), None)
                if nxt is not None:
                    text += f" Next onset ≈ {nxt:{DT()}}."
        self._bt_trend = None
        tests = int(s.backtest_onsets)
        if s.chart_backtest_line and tests > 0 and len(a.main_sleeps) > tests:
            # The projection before the back-tested onsets, with the fit window
            # ending at the last sleep before them.
            j0 = len(a.main_sleeps) - tests
            history = a.main_sleeps[:j0]
            if int(s.trend_fit_days) > 0:
                since = history[-1].start - timedelta(days=int(s.trend_fit_days))
                history = [p for p in history if p.start >= since]
            self._bt_trend = A.project(history, method, limits, **opts)
        self._start_backtests(a, method, limits, opts)
        self._trend_cache_key, self._trend_cache = key, (trend, text)
        return trend, text

    def _start_backtests(self, a, method, limits, opts):
        """Starts the back-test of every method (current one first) in the
        background, unless already done or running for these inputs.
        Always over the log's last onsets with the Fit to the last days
        window (not the selection), so selecting doesn't redo it. Results
        come in through _collect_backtests."""
        s = self.window.settings
        tests = int(s.backtest_onsets)
        fit_days = int(s.trend_fit_days)
        key = (self.window.log_revision, id(self.window.log), tests, fit_days, limits,
               bool(s.fit_skip_marked),
               tuple(sorted((k, v if not isinstance(v, list) else len(v))
                            for k, v in opts.items())))
        if key == getattr(self, "_bt_key", None):
            return
        for future in getattr(self, "_bt_futures", {}).values():
            future.cancel()  # not started yet: dropped; running: its result is ignored
        self._bt_key, self._bt_results, self._bt_futures = key, {}, {}
        if tests > 0 and len(a.main_sleeps) > 5:
            mains = list(a.main_sleeps)
            jobs = dict(opts)
            for k in ("naps", "brief"):
                if jobs.get(k) is not None:
                    jobs[k] = list(jobs[k])
            order = [method] + [m for m in A.PROJECTION_METHODS if m != method]
            self._bt_futures = {m: _BT_POOL.submit(A.backtest, mains, m, fit_days, limits,
                                                   tests, **jobs) for m in order}
            self._bt_total = len(self._bt_futures)
            self._show_busy()
            if not hasattr(self, "_bt_timer"):
                self._bt_timer = QTimer(self)
                self._bt_timer.setInterval(100)
                self._bt_timer.timeout.connect(self._collect_backtests)
            self._bt_timer.start()

    def _collect_backtests(self):
        """Takes in finished back-tests and updates the side panel text."""
        futures = self._bt_futures
        for m, future in list(futures.items()):
            if future.done():
                del futures[m]
                if not future.cancelled():
                    try:
                        self._bt_results[m] = future.result()
                    except Exception:  # noqa: BLE001 - a failed back-test just shows nothing
                        self._bt_results[m] = None
        if not futures:
            self._bt_timer.stop()
        self._show_busy()
        self._show_trend_text(*getattr(self, "_shown_trend", (None, "")))

    def _show_trend_text(self, trend, text: str):
        """The side panel's trend line text: the fit (trend()) plus the
        current method's back-test, and the tooltip comparing all methods."""
        self._shown_trend = (trend, text)
        bt_text, tip = self._backtest_text(str(self.window.settings.projection_method))
        if trend is not None:
            text += bt_text
        if text != self.trend_label.text():
            self.trend_label.setText(text)
            self._fit_trend_label()
        self.trend_label.setToolTip(tip)

    def _backtest_text(self, method: str) -> tuple[str, str]:
        """The back-test sentence for `method` and the tooltip comparing every
        method (those still being worked out say so)."""
        s = self.window.settings
        tests = int(s.backtest_onsets)
        fit_days = int(s.trend_fit_days)
        results = getattr(self, "_bt_results", {})
        pending = getattr(self, "_bt_futures", {})
        rows, text = [], ""
        for m, name in A.PROJECTION_METHODS.items():
            if m in pending:
                rows.append(f"{name}: working it out...")
                if m == method:
                    text = " Back-test: working it out..."
                continue
            bt = results.get(m)
            if bt is None:
                continue
            mae, bias, n = bt
            rows.append(f"{name}: off by {A.fmt_hm(mae)} on average, "
                        f"{'late' if bias < 0 else 'early'} by {A.fmt_hm(abs(bias))} "
                        f"overall ({n} onsets)")
            if m == method:
                text = (f" Back-test: the next onset was off by {A.fmt_hm(mae)} on "
                        f"average over the last {n} onsets.")
        tip = ""
        if rows:
            window = f"the last {fit_days} days" if fit_days > 0 else "the whole log"
            tip = (f"Back-test: each of the log's last {tests} onsets predicted from the "
                   f"sleeps before it ({window} of them, as Fit to the last). Early = the "
                   "prediction came before the real onset.\n" + "\n".join(rows))
        return text, tip

    def _overlay(self) -> tuple[ChartOverlay | None, datetime | None]:
        """What to draw over the chart, and how far the rows must go on."""
        s = self.window.settings
        trend, text = self.trend()
        self._show_trend_text(trend, text)
        bt_trend = getattr(self, "_bt_trend", None) if s.chart_backtest_line else None
        if trend is None and bt_trend is None and not s.chart_moon and not s.chart_awake_window:
            self.window_label.hide()
            self.stats_panel.set_window_values(None, None)
            return None, None
        last = self._cached_display_log().timestamps[-1]
        end = last
        predictions = []
        center: list[W.CenterBlock] = []  # the predicted blocks, for the fuzzy prediction
        onsets = []
        if trend is not None and s.chart_prediction:
            end = last + timedelta(days=int(s.predict_days))
            dur = timedelta(hours=trend.sleep_hours)
            k = 0
            if trend.blocks is not None:  # Fourier: the curve's own sleep blocks
                predictions = [(max(a, last), b) for a, b in trend.blocks if b > last and a <= end]
                # (only sleeps that start past the log: the curve's copy of
                # the last logged sleep is not a possible sleep after it)
                center = [W.CenterBlock(a, b) for a, b in trend.blocks
                          if a > last and a <= end + timedelta(days=1)]
            while trend.blocks is None:
                t = trend.onset(k)
                if t > end + timedelta(days=1):
                    break
                if t > last:  # not the trend's copy of the last logged sleep
                    center.append(W.CenterBlock(t, t + dur))
                if last < t <= end:
                    predictions.append((t, t + dur))
                nap = trend.nap_after(k)
                if nap is not None and nap[0] > last:
                    center.append(W.CenterBlock(nap[0], nap[1], True))
                if nap is not None and nap[0] > last and nap[0] <= end:
                    predictions.append(nap)
                k += 1
        fc = self._forecast(trend, center, last, end) if center else None
        if trend is not None and s.chart_trend_line:
            onsets = self._onsets(trend, end)
        bt_onsets = self._onsets(bt_trend, end) if bt_trend is not None else []
        moons = self._moon_markers(end) if s.chart_moon else []
        if not s.chart_awake_window:
            self.window_label.hide()
        windows = self._awake_windows(fc, predictions, last, end) if s.chart_awake_window else []
        if not s.chart_awake_window:
            self.stats_panel.set_window_values(None, None)
        overlay = ChartOverlay(
            onsets, predictions, float(s.look_value("trend_line_width_px")),
            str(s.look_value("trend_line_style")),
            int(s.look_value("prediction_opacity_pct")) / 100.0, moons, bt_onsets,
            forecast=fc, prediction_style=str(s.prediction_style),
            prediction_contrast=float(s.prediction_contrast),
            prediction_hide=int(s.prediction_hide_pct) / 100.0, windows=windows,
            window_opacity=int(s.look_value("awake_window_opacity_pct")) / 100.0)
        return overlay, (end if predictions else None)

    # ---------- awake probability and awake window ----------

    def _forecast(self, trend, center, last: datetime, end: datetime):
        """The probability of sleep past the log's end (awake.forecast),
        cached; with Uncertainty from Back-test, the rolling back-tests run
        in the background first (Monte Carlo until they are in)."""
        s = self.window.settings
        method = str(s.prediction_uncertainty)
        runs = self._uncertainty_runs(end - last) if method == "backtest" else None
        key = (self._trend_cache_key, last, end, method, int(s.uncertainty_samples), id(runs))
        if getattr(self, "_fc_key", None) == key:
            return self._fc
        a = self.window.analysis()
        limits = s.n24_limits()
        use_brief = bool(s.projection_use_brief) and a.merge_wakes
        # Recent days weigh more only with the Weighted trend (its Half-life),
        # like the fit the centre comes from.
        half = float(s.projection_half_life_days) if s.projection_method == "weighted" else 1e9
        pool = W.spread_pool(getattr(self, "_fit_mains", a.main_sleeps), trend, limits,
                             use_brief, half)
        last_sleep_end = a.main_sleeps[-1].end if a.main_sleeps else last
        errors = W.error_spread(runs, (end - last_sleep_end).total_seconds() / 3600.0) \
            if runs else None
        fc = W.forecast(center, last, end, pool, samples=int(s.uncertainty_samples),
                        method=method, errors=errors, origin=last_sleep_end)
        self._fc_key, self._fc = key, fc
        return fc

    RUN_CHUNK = 8  # back-test starts per job (the progress bar moves per job)

    def _uncertainty_runs(self, horizon: timedelta):
        """awake.horizon_errors for the current method from the
        Back-test starts (Fit to the last window), worked out in the
        back-test process in chunks; None until all are in."""
        s = self.window.settings
        opts = dict(getattr(self, "_fit_opts", {}) or {})
        for k in ("naps", "brief"):
            if opts.get(k) is not None:
                opts[k] = list(opts[k])
        key = (self.window.log_revision, id(self.window.log), str(s.projection_method),
               int(s.trend_fit_days), s.n24_limits(), int(s.uncertainty_origins),
               int(s.uncertainty_span_days),
               round(horizon.total_seconds() / 86400.0, 3), bool(s.fit_skip_marked),
               tuple(sorted((k, v if not isinstance(v, list) else len(v))
                            for k, v in opts.items())))
        if getattr(self, "_runs_key", None) == key:
            return self._runs
        for old in getattr(self, "_runs_futures", []):
            old.cancel()
        self._runs_key, self._runs, self._runs_futures, self._runs_parts = key, None, [], []
        mains = list(self.window.analysis().main_sleeps)
        idx = W.origin_indices(mains, int(s.uncertainty_origins), int(s.uncertainty_span_days))
        if not idx:
            self._runs = []
            return self._runs
        days = horizon.total_seconds() / 86400.0
        for i in range(0, len(idx), self.RUN_CHUNK):
            self._runs_futures.append(_BT_POOL.submit(
                W.horizon_errors, mains, str(s.projection_method), int(s.trend_fit_days),
                s.n24_limits(), idx[i:i + self.RUN_CHUNK], days, **opts))
        self._runs_total = len(self._runs_futures)
        if not hasattr(self, "_runs_timer"):
            self._runs_timer = QTimer(self)
            self._runs_timer.setInterval(150)
            self._runs_timer.timeout.connect(self._collect_runs)
        self._runs_timer.start()
        self._show_busy()
        return None

    def _collect_runs(self):
        futures = getattr(self, "_runs_futures", [])
        for future in [f for f in futures if f.done()]:
            futures.remove(future)
            if future.cancelled():
                continue
            try:
                self._runs_parts += future.result() or []
            except Exception:  # noqa: BLE001 - a failed chunk just adds nothing
                pass
        self._show_busy()
        if futures:
            return
        self._runs_timer.stop()
        self._runs = list(self._runs_parts)  # [] = tried: Monte Carlo, not started again
        self.refresh()

    def _show_busy(self):
        """The progress bar left of Export to PDF while back-tests run: the
        methods' back-tests and the uncertainty's back-test starts."""
        bt_left = len(getattr(self, "_bt_futures", {}) or {})
        bt_total = max(getattr(self, "_bt_total", 0), bt_left)
        runs_left = len(getattr(self, "_runs_futures", []) or [])
        runs_total = getattr(self, "_runs_total", 0) if runs_left else 0
        total = (bt_total if bt_left else 0) + runs_total
        left = bt_left + runs_left
        row = self.status_row
        if left <= 0 or total <= 0:
            if getattr(self, "_busy_shown", False):
                row.hide_progress()
                self._busy_shown = False
            return
        what = "Uncertainty" if runs_left and not bt_left else "Back-tests"
        row.show_progress("", total - left, total, f"{what} %p%")
        self._busy_shown = True

    def _awake_windows(self, fc, predictions, last: datetime, end: datetime) -> list:
        """The awake window days to tint (logged and, with a forecast,
        future ones), and the side panel's counts."""
        w, s = self.window, self.window.settings
        a = w.analysis()
        disp = self._cached_display_log().timestamps
        from_h, to_h = W.parse_hm(s.awake_window_from, 9.0), W.parse_hm(s.awake_window_to, 17.0)
        weekdays = [bool(x) for x in (list(s.awake_window_days) + [False] * 7)[:7]]
        share = int(s.awake_window_share_pct) / 100.0
        sel = w.selection
        key = (w.log_revision, id(w.log), w.recording_tz, w.display_tz, id(a), from_h, to_h,
               tuple(weekdays), share, bool(s.awake_window_selection), sel,
               getattr(self, "_fc_key", None) if fc is not None else None,
               tuple(predictions), end)
        if getattr(self, "_win_key", None) == key:
            return self._win_days
        sleeps = sorted((p.start, p.end) for p in a.main_sleeps)
        days = W.window_days(sleeps, disp[0], disp[-1], from_h, to_h, weekdays, share)
        times = A.selection_times(a, sel) if sel else None

        def inside(d) -> bool:
            return times is not None and any(lo <= d.start and d.end <= hi
                                             for lo, hi in times.spans)

        sel_days = [d for d in days if inside(d)]
        future = (W.future_window_days(fc, predictions, last, end, from_h, to_h, weekdays, share)
                  if predictions else [])
        shown = (sel_days if (s.awake_window_selection and times is not None) else days) + future
        to = f"{s.awake_window_to}" if to_h > from_h else f"{s.awake_window_to} (next day)"
        head = (f"Awake window {s.awake_window_from}\u2013{to}, {W.days_text(weekdays)}"
                + (f", full = {int(s.awake_window_share_pct)}%+" if share < 1.0 else "") + ":")
        lines = [head + " counts in Statistics."]
        chances = [d for d in future if d.p_awake is not None]
        if chances:
            lines.append("Predicted: " + ", ".join(
                f"{d.day:%a} {d.day:%d}.: {d.p_awake:.0%}" for d in chances[:7])
                + (", ..." if len(chances) > 7 else "") + " (chance of being fully awake).")
        self.stats_panel.set_window_values(W.summarize_window(days),
                                           W.summarize_window(sel_days) if times is not None
                                           else None)
        self.window_label.setText("\n".join(lines))
        self.window_label.setToolTip(
            "The window's counts (fully / partly / not awake) are in the Statistics panel. "
            "Predicted days are tinted by the predicted sleeps; their chance of being fully "
            "awake is the share of the predicted futures (Settings \u2192 Chart \u2192 Trend "
            "line and prediction \u2192 Uncertainty from) awake for at least Count as full "
            "of the window.")
        self.window_label.show()
        self._fit_window_label()
        self._win_key, self._win_days = key, shown
        return shown

    def _fit_window_label(self):
        label = self.window_label
        width = max(label.width(), 150)
        label.setMinimumHeight(label.heightForWidth(width) if label.text() else 0)
        group = label.parentWidget()
        group.setMinimumHeight(0)
        group.setMinimumHeight(group.minimumSizeHint().height())

    def _onsets(self, trend: A.OnsetTrend, end: datetime) -> list[datetime]:
        """A trend's onsets up to a day past `end`, kept for the next redraw
        (scrolling redraws often; the trend rarely changes)."""
        cache = self.__dict__.setdefault("_onsets_cache", {})
        key = (trend, end)
        if key not in cache:
            if len(cache) > 8:
                cache.clear()
            cache[key] = trend.onsets_until(end + timedelta(hours=trend.tau_hours))
        return cache[key]

    def _fit_trend_label(self):
        """A word-wrapped label in the scrolling side panel doesn't get the
        height its lines need on its own: give it that as a minimum."""
        label = self.trend_label
        width = max(label.width(), 150)
        label.setMinimumHeight(label.heightForWidth(width) if label.text() else 0)
        group = label.parentWidget()
        group.setMinimumHeight(0)
        group.setMinimumHeight(group.minimumSizeHint().height())

    def _moon_markers(self, end: datetime) -> list[tuple[datetime, str]]:
        """New and full moons from the log's first day to `end` (display
        time), cached."""
        w = self.window
        phases = A.MOON_MARKER_SETS.get(w.settings.moon_markers, A.MOON_MARKER_SETS["quarters"])
        key = (w.log_revision, id(w.log), w.recording_tz, w.display_tz, end, phases)
        if getattr(self, "_moon_key", None) != key:
            ts = w.log.timestamps
            first_utc = w.recording_tz.to_utc(ts[0]) - timedelta(days=2)
            last_utc = w.recording_tz.to_utc(ts[-1])
            end_utc = last_utc + (end - self._cached_display_log().timestamps[-1]) + timedelta(days=2)
            self._moon_cache = [(w.display_tz.from_utc(u), kind)
                                for u, kind in A.moon_events(first_utc, end_utc, phases)]
            self._moon_key = key
        return self._moon_cache

    def _panel_need(self) -> int:
        """The side panel's least width: its contents' (it has no
        horizontal scrollbar, so anything narrower cuts the groups' right
        edges off) plus room for the vertical scrollbar."""
        page = self.side_panel.widget()
        bar = self.side_panel.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        return max(SIDE_PANEL_MIN_WIDTH, page.minimumSizeHint().width() + bar + 2)

    def showEvent(self, event):
        super().showEvent(event)
        need = self._panel_need()
        self.side_panel.setMinimumWidth(need)
        if not self._panel_sized and self.width() > 0:
            # First show: give the panel its width (less in a narrow window,
            # never less than its contents); after that the splitter keeps
            # what the user drags it to.
            self._panel_sized = True
            panel = max(need, min(SIDE_PANEL_WIDTH, int(self.width() * 0.28)))
            self.splitter.setSizes([max(self.width() - panel, 1), panel])
        self._fit_trend_label()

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
            new_value = max(1, min(MAX_DAYS_PER_LINE, self.window.settings.days_per_line + delta))
            if new_value != self.window.settings.days_per_line:
                self.days_spin.setValue(new_value)  # triggers on_days_changed -> refresh
        else:
            rows_per_notch = 3
            self.vscroll.setValue(self.vscroll.value() - int(steps * rows_per_notch))

    def _block_units(self):
        """(unit starts, units) of analysis.block_units for the chart's
        selection, or None; cached per analysis."""
        w = self.window
        if len(w.log.timestamps) < 2:
            return None
        a = w.analysis()
        if self._units_cache[0] is not a:
            units = A.block_units(a)
            self._units_cache = (a, ([u[0] for u in units], units) if units else None)
        return self._units_cache[1]

    def _on_canvas_selection(self, selection):
        self.show_selection(selection)  # label and Clear button
        if selection is None:
            self.window.set_selection(None)  # Esc / click outside: clear everywhere
        else:
            self.window.set_selection(selection, source=self)

    def _context_menu(self, pos):
        sel = self.canvas.selection
        w = self.window
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        items = [
            ("Show selection in Sleep log",
             lambda: w.show_selection_in(sel, "table", go=True)),
            ("Show selection in Graphs", self._to_analysis),
        ]
        for item in items:
            if item is None:
                menu.addSeparator()
                continue
            act = QAction(item[0], menu)
            act.setEnabled(sel is not None)
            act.triggered.connect(item[1])
            menu.addAction(act)
        menu.addSeparator()
        export = QAction("Export chart as PDF..." if sel is None
                         else "Export chart as PDF (selection)...", menu)
        export.setToolTip("The Chart as PDF dialog (also on Import / Export), set to the selection "
                          "when there is one.")
        export.setEnabled(bool(w.log.timestamps))
        export.triggered.connect(lambda: w.save_load_tab.on_export_pdf(
            "chart", "selection" if sel is not None else None))
        menu.addAction(export)
        menu.addSeparator()
        hover = self.canvas.hover_time
        anchor_menu = menu.addMenu("Set Non-24 anchor")
        anchor_menu.setToolTipsVisible(True)
        for text, with_time, tip in (
                ("Set anchor day at 00:00", False,
                 "Non-24 days are counted from 00:00 on the hovered day."),
                ("Set anchor time", True,
                 "Non-24 00:00 falls at the hovered time: sets the anchor day and time.")):
            act = QAction(text, anchor_menu)
            act.setToolTip(tip)
            act.setEnabled(hover is not None and bool(w.log.timestamps))
            act.triggered.connect(lambda _=False, t=hover, wt=with_time: self.set_anchor(t, wt))
            anchor_menu.addAction(act)
        menu.addSeparator()
        clear = QAction("Clear selection", menu)
        clear.setEnabled(sel is not None)
        clear.triggered.connect(lambda: w.set_selection(None))
        menu.addAction(clear)
        menu.exec(self.canvas.mapToGlobal(pos))

    def set_anchor(self, when: datetime, with_time: bool):
        """Anchor the Non-24 days to `when`'s day, at 00:00 or with
        `with_time` at its time (to the minute). Also shown in Settings; Save Settings keeps it."""
        s = self.window.settings
        s.tau_anchor = "date"
        s.tau_anchor_date = when.date().isoformat()
        s.tau_anchor_time = f"{when:%H:%M}" if with_time else "00:00"
        self.window.settings_tab.on_tau_anchor_set()
        self.refresh()

    def _to_analysis(self):
        """Make the chart's selection current, set the Analysis tab's Data
        range to Selection and go there."""
        w = self.window
        w.set_selection(self.canvas.selection, source=self)
        w.analysis_tab.range_combo.setCurrentText("Selection")
        w.tabs.setCurrentWidget(w.analysis_tab)

    def update_markers(self, rows=None, force: bool = True):
        """Scrollbar ticks at the chart rows that show part of the selection
        (rows: build_rows() output, built here if not given)."""
        w = self.window
        sel = self.canvas.selection
        if not w.log.timestamps or not sel:
            self.vscroll.set_markers([], 0)
            self._marker_key = None
            return
        config = self._config()
        key = (sel, w.log_revision, config, id(w.log), w.theme["ui"]["scrollbar_marker"])
        if not force and key == self._marker_key:
            return
        self._marker_key = key
        if rows is None:
            rows = build_rows(self._cached_display_log(), config)
        ts = self._cached_display_log().timestamps
        spans = sorted((ts[a], ts[b + 1]) for a, b in sel if 0 <= a <= b < len(ts) - 1)
        row_len = timedelta(hours=config.day_length_hours * config.days_per_line)
        color = QColor(w.theme["ui"]["scrollbar_marker"])
        n = len(rows)
        markers = []
        j = 0
        for i, (row_start, _segs) in enumerate(rows):
            row_end = row_start + row_len
            while j < len(spans) and spans[j][1] <= row_start:
                j += 1
            # A row is marked if any span starting before its end reaches into it.
            k = j
            while k < len(spans) and spans[k][0] < row_end:
                if spans[k][1] > row_start:
                    markers.append((i / max(n - 1, 1), color))
                    break
                k += 1
        self.vscroll.set_markers(markers, n)

    def show_selection(self, selection, scroll: bool = False):
        """Show the window's selection (block ranges) on the chart and in
        the label; `scroll` brings its first row into view."""
        self.canvas.set_selection(selection)
        selection = self.canvas.selection
        s = self.window.settings
        if ((s.chart_trend_line or s.chart_prediction) and s.trend_fit_selection) \
                or s.chart_awake_window:
            # The trend line is fitted to the selection: redraw once the
            # selection itself (blitted) and the stats are on screen.
            self._schedule_refresh()
        self.update_markers()
        self.clear_button.setEnabled(selection is not None)
        times = A.selection_times(self.window.analysis(), selection) if selection else None
        if selection is None or times is None:
            self.selection_label.setText("Drag over the chart to select (Ctrl+drag adds).")
            return
        blocks = A.selection_blocks(selection)
        sleeps = sum(1 for a, b in selection for k in range(a, b + 1) if k % 2 == 0)
        ranges = len(selection)
        where = (f"{times.first:{DT()}} \u2192 {times.last:{DT()}}" if ranges == 1
                 else f"{ranges} ranges, {times.first:{D()}} \u2192 {times.last:{D()}}")
        self.selection_label.setText(
            f"Selected: {where}  "
            f"({blocks} block{'s' if blocks != 1 else ''}, {sleeps} sleep{'s' if sleeps != 1 else ''})")
        rng = (times.first, times.last)
        if scroll:
            rows = build_rows(self._cached_display_log(), self._config())
            start = rng[0]
            for i, (row_start, _segs) in enumerate(rows):
                if row_start + timedelta(hours=self.day_length()) > start:
                    top = self.vscroll.value()
                    if not (top <= i < top + self.vscroll.pageStep()):
                        self.vscroll.setValue(max(i - 2, 0))
                    break

    def top_row_start(self) -> str:
        """ISO start time of the chart's top visible row ("" without a log)."""
        if not self.window.log.timestamps:
            return ""
        rows = build_rows(self._cached_display_log(), self._config())
        if not rows:
            return ""
        return rows[min(self.vscroll.value(), len(rows) - 1)][0].isoformat()

    def scroll_to_row_start(self, iso: str):
        """Scroll so the row starting at `iso` (or the first after it) is on top."""
        if not iso or not self.window.log.timestamps:
            return
        try:
            when = datetime.fromisoformat(iso)
        except ValueError:
            return
        self.refresh()  # the scroll range must match the current size first
        rows = build_rows(self._cached_display_log(), self._config())
        for i, (row_start, _segs) in enumerate(rows):
            if row_start.replace(tzinfo=None) >= when.replace(tzinfo=None):
                self.vscroll.setValue(i)
                return
        self.vscroll.setValue(self.vscroll.maximum())

    def refresh_stats(self):
        """Statistics for all data and the selection (MainWindow.analysis())."""
        w = self.window
        if not w.log.timestamps:
            self.stats_panel.show_summaries(None, None, w.settings.ignore_naps,
                                            w.settings.merge_wakes)
            return
        result = w.analysis()
        pg = self.pg_args()
        limits = w.settings.n24_limits()
        selection = A.summarize_blocks(result, w.selection, pg, limits) if w.selection else None
        self.stats_panel.show_summaries(A.summarize(result, pg=pg, limits=limits), selection, w.settings.ignore_naps,
                                        w.settings.merge_wakes, bool(w.settings.naps_to_sleep),
                                        bool(w.settings.brief_to_wake))

    def pg_args(self) -> tuple[str, float, float, float]:
        """The periodogram settings as analysis.summarize's pg argument."""
        s = self.window.settings
        return (s.periodogram_method, float(s.periodogram_min_hours),
                float(s.periodogram_max_hours), s.n24_limits()[1])

    def planet(self) -> str:
        name = self.window.settings.chart_planet
        return name if name in A.PLANET_DAYS else "Earth"

    def day_length(self) -> float:
        """Hours per chart row step: the normalized day length, else the
        chosen planet's solar day (Earth: 24)."""
        s = self.window.settings
        if s.tau_mode and s.tau_hours:
            return float(s.tau_hours)
        return A.PLANET_DAYS[self.planet()] / 3600.0

    def _sync_day_controls(self):
        """Normalized: day length field and its buttons on, planets off.
        Not normalized: the reverse, the field showing the planet's day."""
        s = self.window.settings
        on = bool(s.tau_mode)
        self.planet_combo.setEnabled(not on)
        self.tau_edit.setEnabled(on)
        self.tau_measured_button.setEnabled(on)
        self.tau_pg_button.setEnabled(on)
        hours = float(s.tau_hours) if on and s.tau_hours else (
            None if on else A.PLANET_DAYS[self.planet()] / 3600.0)
        self.tau_edit.setText(A.fmt_hms(hours, 3) if hours else "")

    def _on_planet(self, name: str):
        s = self.window.settings
        if name not in A.PLANET_DAYS or name == s.chart_planet:
            return
        top = self.top_row_start()
        s.chart_planet = name
        s.save_quiet(("chart_planet",))
        self._sync_day_controls()
        self.scroll_to_row_start(top)
        self.refresh()

    def _config(self) -> ChartConfig:
        s = self.window.settings
        day_len = self.day_length()
        first = None
        if abs(day_len - 24.0) > 1e-9 and s.tau_anchor == "date" and self.window.log.timestamps:
            ts0 = self._cached_display_log().timestamps[0]
            try:
                d = date.fromisoformat(s.tau_anchor_date)
            except ValueError:
                d = None
            try:
                t = time.fromisoformat(s.tau_anchor_time or "00:00")
            except ValueError:
                t = time(0)
            if d is not None:
                anchor = datetime.combine(d, t, tzinfo=ts0.tzinfo)
                first = tau_first_row_start(ts0, day_len, anchor)
        overlay, extend = self._overlay()
        self.canvas.overlay = overlay
        planet = "" if s.tau_mode or self.planet() == "Earth" else self.planet()
        return ChartConfig(days_per_line=s.days_per_line, day_length_hours=day_len,
                           day_name=planet,
                           first_row_start=first, tick_style=s.tau_tick_style,
                           extend_until=extend)

    # ---------- normalized (Non-24) chart ----------

    def _measured_day_length(self) -> float | None:
        w = self.window
        if not w.log.timestamps:
            return None
        a = w.analysis()
        rng = w.selected_range  # several ranges: from the first to the last
        mains = [p for p in a.main_sleeps if rng is None or A.in_range(p.start, *rng)]
        limits = w.settings.n24_limits()
        tau = A.estimate_day_length(mains, limits=limits)
        if tau is None and rng is not None:
            tau = A.estimate_day_length(a.main_sleeps, limits=limits)
        lo, hi = A.DAY_LENGTH_RANGE
        return tau if tau is not None and lo <= tau <= hi else None

    def _periodogram_day_length(self) -> tuple[float | None, str]:
        """(peak hours or None, method name) of the main sleeps in the
        selection's range, else of all data."""
        w = self.window
        s = w.settings
        method = s.periodogram_method
        name = A.PERIODOGRAM_METHODS.get(method, method)
        if not w.log.timestamps:
            return None, name
        a = w.analysis()
        rng = w.selected_range
        mains = [p for p in a.main_sleeps if rng is None or A.in_range(p.start, *rng)]
        if len(mains) < 3:
            return None, name
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pg = A.periodogram(mains, [], None, method, float(s.periodogram_min_hours),
                               float(s.periodogram_max_hours), s.n24_limits()[1])
        finally:
            QApplication.restoreOverrideCursor()
        lo, hi = A.DAY_LENGTH_RANGE
        tau = pg.peak_hours
        return (tau if tau is not None and lo <= tau <= hi else None), name

    def _on_tau_periodogram(self):
        tau, name = self._periodogram_day_length()
        if tau is None:
            self.click_info_label.setText("No periodogram peak: too few main sleeps, or the "
                                          "peak is outside the day length range.")
            return
        self.click_info_label.setText(f"Day length set to the {name} periodogram peak, "
                                      f"{A.fmt_hms(tau, 3)}.")
        self._set_day_length(tau)

    def _set_day_length(self, hours: float | None):
        """Apply a day length (None: keep the old one), keeping the top row's
        time in view."""
        s = self.window.settings
        top = self.top_row_start()
        if hours is not None:
            s.tau_hours = float(hours)
        self._sync_day_controls()
        self.tau_edit.setStyleSheet("")
        s.save_quiet(("tau_mode", "tau_hours"))
        self.scroll_to_row_start(top)
        self.refresh()

    def _on_tau_mode(self, on: bool):
        s = self.window.settings
        s.tau_mode = bool(on)
        if on and not s.tau_hours:
            measured = self._measured_day_length()
            s.tau_hours = measured if measured is not None else 24.0
        self._set_day_length(None)

    def _on_tau_text(self):
        hours = A.parse_day_length(self.tau_edit.text())
        if hours is None:
            # Unreadable: mark it, keep the day length in use.
            self.tau_edit.setStyleSheet("color: #e04040;")
            self.tau_edit.setToolTip(self.tau_edit.toolTip().split("\n\n")[0]
                                     + "\n\nNot a day length; the chart keeps the last one.")
            return
        self.tau_edit.setToolTip(self.tau_edit.toolTip().split("\n\n")[0])
        if self.window.settings.tau_hours and abs(hours - self.window.settings.tau_hours) < 1e-9:
            self.tau_edit.setStyleSheet("")
            return
        self._set_day_length(hours)

    def _on_tau_measured(self):
        measured = self._measured_day_length()
        if measured is None:
            self.click_info_label.setText("Not enough main sleeps to measure a day length.")
            return
        self._set_day_length(measured)

    def _cached_display_log(self):
        log = self.window.log
        key = (id(log), self.window.log_revision, self.window.recording_tz, self.window.display_tz)
        if self._display_log_cache_key != key:
            self._display_log_cache = to_display_log(log, self.window.recording_tz, self.window.display_tz)
            self._display_log_cache_key = key
        return self._display_log_cache

    def _schedule_refresh(self):
        """refresh() on the next event loop pass; several requests before it
        runs make one redraw."""
        if not getattr(self, "_refresh_pending", False):
            self._refresh_pending = True
            QTimer.singleShot(0, self._run_scheduled_refresh)

    def _run_scheduled_refresh(self):
        self._refresh_pending = False
        self.refresh()

    def refresh(self):
        log = self.window.log
        if not log.timestamps:
            self.vscroll.setRange(0, 0)
            self.canvas.show_empty()
            return
        config = self._config()
        display_log = self._cached_display_log()
        rows = build_rows(display_log, config)
        self.update_markers(rows, force=False)

        row_px = effective_row_height_px(self.window.settings.row_height_px, config.days_per_line)
        visible = compute_visible_rows(self.canvas.height(), row_px, self.canvas.font_pt)
        mode = str(self.window.settings.chart_row_stats)
        self.canvas.row_stats_mode = mode
        self.canvas.marks = getattr(self.window.log, "marks", None) or {}
        self.canvas.moon_view = str(self.window.settings.moon_view)
        if mode != "off":
            a = self.window.analysis()
            if getattr(self, "_onsets_of", None) is not a:
                self._onsets_of = a
                self.canvas.main_onsets = sorted(p.start for p in a.main_sleeps)

        max_offset = max(len(rows) - visible, 0)
        self.vscroll.setRange(0, max_offset)
        self.vscroll.setPageStep(visible)
        offset = min(self.vscroll.value(), max_offset)
        self.canvas.render(display_log, self.window.display_tz, config, local_tz=self.window.recording_tz,
                            row_offset=offset, row_count=visible, row_height_px=row_px)
