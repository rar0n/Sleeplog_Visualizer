"""
SettingsTab: the Settings page. One scrolling page of sections (Level 1),
each a frame of titled blocks (Level 2) that sit side by side when there is
room and stack when there isn't (settings_page / custom_widgets.FlowLayout).
Level 2 blocks use the width grid (settings_page.L2Grid).

  Global Settings: Theme (first, always top-left), Positions, Moon (the chart's Moon phases and the plots' Moon wave).
  Time Zones:      Records (the sleep logs) | Display, with its Date format (fixed order).
  GUI:             Colors (GUI color table), Disabled controls.
  Chart:           Rows, Selection, Crosshair, Summer time (DST), Normalized
                   (Non-24) chart, Colors (chart color table).
  Sleep / wake handling: Naps, Short wakes (ignore, limit, add to the sleep
                   before / wake after), Marked sleeps (shared).
  Graphs:          Moving average, Plot grid, Mouse, Crosshair (shared); Moving
                   average lines, Histograms, Scatter points, Text, Plot legends and
                   hover info, Colors (per theme).
  (A section per further themes.COLOR_TABLES entry once it has rows in use.)

Everything but the Theme choice, the time zones and the nap options is per theme (the
theme's "look", settings_manager.BUILTIN_LOOK, colors included).

Every change applies at once (MainWindow.apply_* methods) and only lives in
memory until Save Settings. Load Settings re-reads the saved file, so it
also undoes unsaved changes; Reload Defaults resets the active theme's look
(see settings_manager) without saving. Closing the program with unsaved
changes asks Save / Discard / Cancel. The button row and its status line
sit below the scroll area, always visible.

To add a setting: a widget in a block here, a field in AppSettings (a
per-theme one in settings_manager.BUILTIN_LOOK), its handler (set the field,
apply, self._changed()), and a line in sync_from_settings(). A per-theme
spin box made with _look_spin() needs only its handler. A color is a key in
themes.py (see the checklist there); the color tables pick it up.
"""
from __future__ import annotations

from custom_widgets import busy_tick
from dateformat import DATE_FORMATS, RECORD_FORMATS, LOCALE, LOCALE_LABEL, locale_example, qt_date

from typing import TYPE_CHECKING

from PySide6.QtCore import QDate, QTime, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDateEdit, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QRadioButton, QScrollArea, QTimeEdit, QVBoxLayout, QWidget,
)

from analysis import PERIODOGRAM_METHODS, PROJECTION_METHODS
from awake import PREDICTION_STYLES, UNCERTAINTY_METHODS, WEEKDAY_NAMES
from analysis_tab import STAIR_MIDDLE_MODES, STAIR_TRACKS
from chart_widget import MIN_ROW_HEIGHT_PX
from color_settings import ColorSwatch, ColorTable
from marker_scrollbar import SCROLLBAR_HANDLE_STYLES
from custom_widgets import (
    SliderDoubleSpinBox, SliderSpinBox, SpinSlider, align_spin_sliders, spin_slider_inline,
    titled_row,
)
from settings_manager import QUIET_KEYS, SETTINGS_PATH, AppSettings
from settings_page import L2Grid, frame_with_flow, italic_note, section, subgroup_block
from themes import COLOR_TABLES, color_button, color_combo, theme_names
from timezone_settings import DSTRule, TimezoneSettings, TZMode

if TYPE_CHECKING:
    from main_window import MainWindow


LINE_STYLES = [("solid", "Solid"), ("dashed", "Dashed"), ("dotted", "Dotted"),
               ("dashdot", "Dash-dot")]
OVERLAP_STYLES = [("front", "Overlapped, shorter in front"), ("side", "Side by side")]
TAU_TICK_STYLES = [("mars", "Mars-style (24 stretched hours)"),
                   ("wrap", "Non-24 wrap-around (real hours)")]


def _short_slider(spin) -> SpinSlider:
    """A slider for a spin box that shares its line with other controls
    (style combo, swatch): it takes whatever is left of the line, so it
    ends where the full sliders do."""
    return SpinSlider(spin, width=80, min_width=40)


def _boxed_grid() -> tuple[QHBoxLayout, QGridLayout]:
    """A QGridLayout boxed in a QHBoxLayout with a trailing stretch, so the
    columns keep their natural width instead of spreading out."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    grid = QGridLayout()
    grid.setHorizontalSpacing(12)
    row.addLayout(grid)
    row.addStretch(1)
    return row, grid


class TimezoneBlock(QGroupBox):
    """The controls of one time zone (Records or Display). Emits
    `changed` on every user edit; get_settings()/set_settings() read and
    write a TimezoneSettings."""

    changed = Signal()

    def __init__(self, tz: TimezoneSettings, note: str, what: str):
        super().__init__("")
        layout = QVBoxLayout(self)
        boxed, grid = _boxed_grid()

        self.iana_radio = QRadioButton("Zone (automatic DST)")
        self.iana_radio.setToolTip(
            f"Use a named time zone for the {what}. Its daylight saving time changes "
            "are applied automatically.")
        self.manual_radio = QRadioButton("UTC offset (manual)")
        self.manual_radio.setToolTip(
            f"Use a fixed offset from UTC for the {what}, with an optional DST rule.")
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.iana_radio)
        self.mode_group.addButton(self.manual_radio)

        self.iana_combo = QComboBox()
        self.iana_combo.addItems(TimezoneSettings.common_zone_names())
        self.iana_combo.setToolTip("The named time zone (IANA name, e.g. Europe/Oslo).")

        self.offset_spin = SliderSpinBox()
        self.offset_spin.setRange(-12, 14)
        self.offset_spin.setSuffix(" h")
        self.offset_spin.setToolTip("Hours ahead of UTC (negative: behind), without DST.")
        self.offset_slider = SpinSlider(self.offset_spin)

        self.dst_label = QLabel("DST rule (manual)")
        self.dst_combo = QComboBox()
        self.dst_combo.addItem("None (fixed, no DST)", DSTRule.NONE.value)
        self.dst_combo.addItem("EU (last Sun Mar → last Sun Oct)", DSTRule.EU.value)
        self.dst_combo.setToolTip("Daylight saving time added on top of the manual UTC offset.")
        self.dst_label.setToolTip(self.dst_combo.toolTip())

        grid.addWidget(self.iana_radio, 0, 0)
        grid.addWidget(self.iana_combo, 0, 1, Qt.AlignLeft)
        grid.addWidget(self.manual_radio, 1, 0)
        grid.addWidget(spin_slider_inline(None, self.offset_spin, self.offset_slider), 1, 1, Qt.AlignLeft)
        # Indented under "UTC offset (manual)", which it depends on.
        dst_cell = QWidget()
        dst_row = QHBoxLayout(dst_cell)
        dst_row.setContentsMargins(20, 0, 0, 0)
        dst_row.addWidget(self.dst_label)
        grid.addWidget(dst_cell, 2, 0)
        grid.addWidget(self.dst_combo, 2, 1, Qt.AlignLeft)
        self._grid = grid
        layout.addLayout(boxed)
        layout.addWidget(italic_note(note))

        self.set_settings(tz)
        self.iana_radio.toggled.connect(self._on_edit)
        self.iana_combo.currentIndexChanged.connect(self._on_edit)
        self.offset_spin.valueChanged.connect(self._on_edit)
        self.dst_combo.currentIndexChanged.connect(self._on_edit)

    def add_row(self, title: str, widget: QWidget, tip: str = ""):
        """One more labelled row under the zone's (Display: Date format)."""
        label = QLabel(title)
        label.setToolTip(tip)
        row = self._grid.rowCount()
        self._grid.addWidget(label, row, 0)
        self._grid.addWidget(widget, row, 1, Qt.AlignLeft)

    def _on_edit(self, *_):
        self._sync_enabled()
        self.changed.emit()

    def set_settings(self, tz: TimezoneSettings):
        """Show `tz` without emitting `changed`."""
        widgets = (self.iana_radio, self.manual_radio, self.iana_combo, self.offset_spin, self.dst_combo)
        for w in widgets:
            w.blockSignals(True)
        try:
            (self.iana_radio if tz.mode == TZMode.IANA else self.manual_radio).setChecked(True)
            idx = self.iana_combo.findText(tz.iana_name)
            if idx >= 0:
                self.iana_combo.setCurrentIndex(idx)
            self.offset_spin.setValue(tz.manual_utc_offset_hours)
            dst_idx = self.dst_combo.findData(tz.manual_dst_rule.value)
            if dst_idx >= 0:
                self.dst_combo.setCurrentIndex(dst_idx)
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._sync_enabled()

    def _sync_enabled(self):
        iana_mode = self.iana_radio.isChecked()
        self.iana_combo.setEnabled(iana_mode)
        self.offset_spin.setEnabled(not iana_mode)
        self.dst_label.setEnabled(not iana_mode)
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
        s = window.settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 8, 12, 12)
        grid = L2Grid()

        # ---- Global Settings: Theme first ----
        theme_group = QGroupBox("")
        theme_layout = QVBoxLayout(theme_group)
        theme_row = QHBoxLayout()
        self.theme_radios: dict[str, QRadioButton] = {}
        self.theme_button_group = QButtonGroup(self)
        # One radio button per theme in themes.BUILTIN_THEMES.
        for name in theme_names():
            radio = QRadioButton(name)
            radio.setToolTip(f"Use the {name} theme for the whole program and the chart.")
            radio.setChecked(name == s.theme)
            radio.toggled.connect(lambda checked, n=name: checked and self._on_theme(n))
            self.theme_button_group.addButton(radio)
            theme_row.addWidget(radio)
            self.theme_radios[name] = radio
        theme_row.addStretch(1)
        theme_layout.addLayout(theme_row)
        theme_layout.addWidget(italic_note(
            "Each theme keeps its own look: colors, chart row height, selection opacity "
            "and disabled fade. Time zones are shared."))
        positions_group = QGroupBox("")
        positions_layout = QVBoxLayout(positions_group)
        self.positions_check = QCheckBox("Save chart and Sleep log position")
        self.positions_check.setChecked(bool(s.save_view_positions))
        self.positions_check.setToolTip(
            "On close, remember where the chart and the Sleep log are scrolled to, and "
            "go back there on the next start (same log file). Shared by all themes.")
        self.positions_check.toggled.connect(self._on_save_positions)
        positions_layout.addWidget(self.positions_check)
        global_frame, self._global_flow = frame_with_flow(grid.block("Theme", theme_group, "third"),
                                          grid.block("Positions", positions_group, "third"))
        layout.addWidget(section("Global Settings", global_frame, space_above=False))
        busy_tick()  # startup splash: bar, Cancel

        # ---- Time Zones ----
        self.recording_block = TimezoneBlock(
            window.recording_tz,
            "The zone you were in when the sleep was logged (the clock the log's times are "
            "in). Used to read the log and to get durations right across DST changes. "
            "A Sleepmeter FE import offers the zone found in its file.",
            "log entries")
        self.display_block = TimezoneBlock(
            window.display_tz,
            "The clock of the chart and table. A fixed offset (no DST) keeps the axis in "
            "true time: every block has its real length, and a schedule that follows the "
            "clock shifts an hour at DST changes. A zone with DST follows the local clock "
            "instead, but blocks across a change are drawn an hour too long or short.",
            "chart and table")
        # Date format: a row of the Display block (what the program shows).
        date_tip = ("How dates are shown: the Sleep log table (and how dates typed there are "
                    "read), the chart's row dates, hover and crosshair texts, info lines, "
                    "messages, PDF pages and the date pickers. System locale: the short date "
                    "format set in the operating system (with a 4-digit year). Files keep "
                    "their own formats. Shared by all themes.")
        self.date_format_combo = QComboBox()
        for key, (text, _fmt, _qt) in DATE_FORMATS.items():
            if key != LOCALE:
                self.date_format_combo.addItem(text, key)
        self.date_format_combo.addItem(f"{LOCALE_LABEL}: {locale_example()}", LOCALE)
        self.date_format_combo.setCurrentIndex(
            max(self.date_format_combo.findData(s.date_format), 0))
        self.date_format_combo.setToolTip(date_tip)
        self.date_format_combo.currentIndexChanged.connect(self._on_date_format)
        self.display_block.add_row("Date format", self.date_format_combo, date_tip)
        rec_tip = ("How the dates in Sleeplog text files (.txt) are read, on Open and Import: "
                   "the order of day, month and year (any of . - / between them). "
                   "Auto-detect: year first when it has 4 digits first; else a number over 12 "
                   "tells day from month; when every one is 12 or less, the Display format's "
                   "order (and a message says so). Saving always writes the standard Sleeplog "
                   "format (yyyy.MM.dd HH:mm). JSON and Sleepmeter FE files have their own "
                   "fixed formats. Takes effect on the next Open / Import. Shared by all themes.")
        self.records_date_combo = QComboBox()
        for key, text in RECORD_FORMATS.items():
            self.records_date_combo.addItem(text, key)
        self.records_date_combo.setCurrentIndex(
            max(self.records_date_combo.findData(s.records_date_format), 0))
        self.records_date_combo.setToolTip(rec_tip)
        self.records_date_combo.currentIndexChanged.connect(self._on_records_date_format)
        self.recording_block.add_row("Date format", self.records_date_combo, rec_tip)
        tz_frame, _ = frame_with_flow(
            grid.block("Records (the sleep logs)", self.recording_block, "half"),
            grid.block("Display", self.display_block, "half"),
            reorder=False)
        layout.addWidget(section("Time Zones", tz_frame))
        busy_tick()  # startup splash: bar, Cancel

        # ---- PDF export ----
        pdf_text_group = QGroupBox("")
        pdf_text_layout = QVBoxLayout(pdf_text_group)
        pdf_rows_group = QGroupBox("")
        pdf_rows_layout = QVBoxLayout(pdf_rows_group)
        self.pdf_spins: dict[str, QWidget] = {}
        for key, title, lo, hi, step, suffix, target, tip in (
                ("pdf_title_pt", "Page title", 4.0, 24.0, 0.5, " pt", pdf_text_layout,
                 "Font size of the chart PDF's title at the top of each page."),
                ("pdf_date_pt", "Dates", 2.0, 14.0, 0.5, " pt", pdf_text_layout,
                 "Font size of the dates left of the chart rows. On rows thinner than this "
                 "the dates shrink to fit the row, so every row keeps its date."),
                ("pdf_rows_2days", "Rows per page at 2 days per line", 10, 400, 1, "",
                 pdf_rows_layout,
                 "Chart rows on a page at 2 days per line. 92 is about 3 months on A4, as the "
                 "old Sleeplog program."),
                ("pdf_row_thin_pct", "Thinner rows with more days per line", 0, 100, 5, " %",
                 pdf_rows_layout,
                 "100%: a row's height goes down in step with the day width (7 days per line "
                 "= 3.5 times the rows of 2 days per line, as the old Sleeplog program). "
                 "0%: the same row height at any days per line. Fewer days than 2 per line "
                 "get taller rows the same way."),
                ("pdf_min_row_pt", "Thinnest row", 0.5, 20.0, 0.1, " pt", pdf_rows_layout,
                 "Rows never get thinner than this; then fewer go on a page."),
                ("pdf_trend_line_pt", "Trend lines", 0.1, 4.0, 0.1, " pt", pdf_text_layout,
                 "Thickness of the trend line and the back-test line (the prediction's onset "
                 "lines) in the chart PDF. Color and dash style as on the chart."),
                ("pdf_plot_info_pt", "Plot info text", 0.0, 14.0, 0.5, " pt", pdf_text_layout,
                 "Font size of the info text under each plot in the Graphs PDF (counts, "
                 "means, peaks...). Smaller text leaves more room for the plots; 0 leaves the "
                 "text out.")):
            if isinstance(step, float):
                spin = SliderDoubleSpinBox()
                spin.setDecimals(1)
                spin.setSingleStep(step)
            else:
                spin = SliderSpinBox()
                spin.setSingleStep(step)
            spin.setRange(lo, hi)
            spin.setSuffix(suffix)
            spin.setValue(getattr(s, key))
            spin.setToolTip(tip + " Shared by all themes.")
            label = QLabel(title)
            label.setToolTip(spin.toolTip())
            line = QHBoxLayout()
            line.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False)))
            line.addStretch(1)
            target.addLayout(line)
            spin.valueChanged.connect(self._on_pdf_settings)
            self.pdf_spins[key] = spin
        pdf_rows_layout.addWidget(italic_note(
            "Rows per page = rows at 2 days per line x (days per line / 2) ^ (Thinner rows / "
            "100). \"Fit all rows on one page\" in the export dialog "
            "ignores these."))
        pdf_frame, _ = frame_with_flow(grid.block("Text and lines", pdf_text_group, "half"),
                                       grid.block("Chart rows", pdf_rows_group, "half"))
        layout.addWidget(section("PDF export", pdf_frame))
        busy_tick()  # startup splash: bar, Cancel
        self.recording_block.changed.connect(self._on_time_zones)
        self.display_block.changed.connect(self._on_time_zones)

        # Per-theme widgets, filled by _look_spin() / _look_combo() / _color_block().
        self.look_spins: dict[str, SliderSpinBox] = {}
        self.look_combos: dict[str, QComboBox] = {}
        self.look_doubles: dict[str, SliderDoubleSpinBox] = {}
        self.color_tables: list[ColorTable] = []
        self.inline_swatches: list[ColorSwatch] = []  # colors set inside their blocks

        # ---- GUI ----
        disabled_group = QGroupBox("")
        disabled_layout = QVBoxLayout(disabled_group)
        self._look_spin(
            disabled_layout, "disabled_fade_pct", "Disabled fade", 0, 100, "%",
            "How far disabled buttons, fields, text and swatches fade toward the window "
            "background (0% = not at all, 100% = invisible). Per theme.",
            self._on_disabled_fade, live=False)
        disabled_layout.addWidget(italic_note(
            "Disabled controls use their normal colors, faded toward the window background."))
        # Scrollbars of the chart and the Sleep log (marker_scrollbar,
        # ported from DirComp, with its settings). Per theme.
        sb_group = QGroupBox("")
        sb_layout = QVBoxLayout(sb_group)
        style_row = QHBoxLayout()
        style_tip = ("How the scrollbar handle shows the selection markers under it, when the "
                     "handle is longer than the rows it stands for (long logs). Plain: markers "
                     "stay at their track position. Fisheye: the rows around the middle of the "
                     "view are spread out over the handle, tapering off toward its edges. "
                     "More fisheye: the same window with a quarter-circle curve. Per theme.")
        self.scrollbar_style_combo = self._look_combo(
            "scrollbar_handle_style", SCROLLBAR_HANDLE_STYLES, style_tip)
        self.scrollbar_style_combo.currentIndexChanged.disconnect()
        self.scrollbar_style_combo.currentIndexChanged.connect(self._on_scrollbar_look)
        sb_tip = "The chart's and the Sleep log's scrollbars."
        self._titled_line(
            sb_layout, "Handle style", style_tip, self.scrollbar_style_combo, 12,
            "Handle", self._swatch("ui.scrollbar_handle", "Scrollbar handle", sb_tip + " Handle."),
            8, "Track", self._swatch("ui.scrollbar_groove", "Scrollbar track", sb_tip + " Track."))
        self._look_spin(
            sb_layout, "scrollbar_handle_opacity_pct", "Handle opacity", 0, 100, "%",
            "How opaque the scrollbar handle is over the selection markers under it (100% "
            "hides them). Per theme.", self._on_scrollbar_look)
        self._look_spin(
            sb_layout, "scrollbar_track_opacity_pct", "Track opacity", 0, 90, "%",
            "How much the track fades the selection markers drawn in it (0% = solid). At "
            "most 90%, so markers never vanish. Per theme.", self._on_scrollbar_look)
        self._look_spin(
            sb_layout, "scrollbar_marker_luma", "Marker \u0394 luminance thr.", 0, 255, "",
            "Keeps markers visible: if a marker, as it is seen, differs in luminance from the "
            "track by less than this (0..255), its luminance is inverted (or black/white is "
            "used). 0 = off. Per theme.", self._on_scrollbar_look)
        self._color_row(sb_layout, "Marker color", [(None, "ui.scrollbar_marker")],
                        "The ticks in the scrollbars that mark the selected rows.")
        sb_layout.addWidget(italic_note("Chart and Sleep log: a tick per selected row."))

        gui_frame, _ = frame_with_flow(
            grid.block("Colors", self._color_block("GUI"), "half"),
            grid.block("Button colors", self._color_block("Buttons"), "half"),
            grid.block("Drop-down list colors", self._color_block("Drop-down lists"), "half"),
            grid.block("Disabled controls", disabled_group, "half"),
            grid.block("Scrollbars", sb_group, "half"))
        layout.addWidget(section("GUI", gui_frame))
        busy_tick()  # startup splash: bar, Cancel

        # ---- Chart ----
        rows_group = QGroupBox("")
        rows_layout = QVBoxLayout(rows_group)
        self.row_height_spin = self._look_spin(
            rows_layout, "row_height_px", "Row height (1 day/line)", MIN_ROW_HEIGHT_PX, 100, " px",
            "Height of one chart row at 1 day per line. Resizing the window changes how many "
            "rows fit, not how tall they are. Per theme.",
            self._on_row_height)
        rows_layout.addWidget(italic_note(
            f"Rows get 1 px thinner for each extra day per line, down to {MIN_ROW_HEIGHT_PX} px."))
        stats_tip = ("A column at the right of the chart, per row (its first day): hours "
                     "asleep (all sleeps and naps) and how many minutes later than one chart "
                     "day after the row above the main sleep began (+ = later). On the "
                     "normalized chart that is against the Non-24 day length, so near 0 = on "
                     "your usual rhythm. Last 7 rows: the mean of this row and the 6 above, "
                     "like SleepChart's \"6.8+65 min\". Shared by all themes.")
        self.row_stats_combo = QComboBox()
        for value, text in (("off", "Off"), ("day", "Each row"), ("average", "Last 7 rows")):
            self.row_stats_combo.addItem(text, value)
        self.row_stats_combo.setCurrentIndex(
            max(self.row_stats_combo.findData(s.chart_row_stats), 0))
        self.row_stats_combo.setToolTip(stats_tip)
        self.row_stats_combo.currentIndexChanged.connect(self._on_row_stats)
        self._titled_line(rows_layout, "Sleep and shift column", stats_tip, self.row_stats_combo)
        self._look_spin(
            rows_layout, "chart_font_pt", "Label font size", 5, 24, " pt",
            "Size of the chart's date labels. The title, hour labels, DST markers and "
            "crosshair label scale with it, and so do the margins around the chart. "
            "Per theme.", self._on_chart_font)

        selection_group = QGroupBox("")
        selection_layout = QVBoxLayout(selection_group)
        self._color_row(selection_layout, "Selection colors",
                        [("Edge", "chart.selection_edge"), ("Fill", "chart.selection")],
                        "The selection marker's edge and fill (its translucency is the "
                        "Selection opacity).")
        self._look_spin(
            selection_layout, "selection_opacity_pct", "Selection opacity", 0, 100, "%",
            "How opaque the selection marker's fill is over the chart (0% = only its edge). "
            "Per theme.",
            self._on_selection_opacity)

        crosshair_group = QGroupBox("")
        crosshair_layout = QVBoxLayout(crosshair_group)
        self.crosshair_local_check = QCheckBox("Crosshair label: local clock time")
        self.crosshair_local_check.setChecked(bool(s.crosshair_local_time))
        self.crosshair_local_check.setToolTip(
            "On: the label shows the hovered moment as the local clock read it (the Records "
            "time zone, summer time included), so in summer it is an hour off the chart's "
            "hour axis. Off: it shows the chart's own clock, matching the axis. Shared by "
            "all themes.")
        self.crosshair_local_check.toggled.connect(self._on_crosshair_local)
        crosshair_layout.addWidget(self.crosshair_local_check)
        self._color_row(crosshair_layout, "Crosshair line", [("!Text", "chart.crosshair")],
                        "The hover line.")
        self._color_row(crosshair_layout, "Crosshair label",
                        [("Text", "chart.crosshair_label_text"),
                         ("Background", "chart.crosshair_label_bg"),
                         ("Non-24", "chart.crosshair_label_n24")],
                        "The time label at the crosshair: text, background (translucency: "
                        "Crosshair label opacity) and the Non-24 time on the normalized chart.")
        self._look_spin(
            crosshair_layout, "crosshair_label_opacity_pct", "Crosshair label opacity", 0, 100, "%",
            "How opaque the background behind the crosshair's time label is (0% = no "
            "background). Per theme.",
            self._on_selection_opacity)

        dst_group = QGroupBox("")
        dst_layout = QVBoxLayout(dst_group)
        self._color_row(dst_layout, "DST colors",
                        [("Tint", "chart.dst_tint"), ("Change", "chart.dst_label")],
                        "The tint over summer time (its strength: DST tint opacity) and the "
                        "+1h / \u22121h markers where local time changes.")
        self._look_spin(
            dst_layout, "dst_tint_opacity_pct", "DST tint opacity", 0, 100, "%",
            "How strong the tint is over the parts of the chart where local time (the Records "
            "time zone) is summer time (0% = no tint). Per theme.",
            self._on_selection_opacity)
        dst_layout.addWidget(italic_note(
            "The chart's clock is the Display zone; the tint and the +1h / \u22121h markers "
            "show where local time is on summer time."))

        tau_group = QGroupBox("")
        tau_layout = QVBoxLayout(tau_group)
        tick_tip = ("Hour ticks of the normalized (Non-24) chart. Mars-style: each day is split "
                    "into 24 stretched or compressed hours, ticks at 00/06/12/18. Non-24 "
                    "wrap-around: the same quarter-day ticks, labelled with the real time since "
                    "the day's start (e.g. 06:09 12:19 18:29 for a 24:39 day); the right edge "
                    "shows the day length. Shared by all themes.")
        self.tau_tick_combo = QComboBox()
        for value, text in TAU_TICK_STYLES:
            self.tau_tick_combo.addItem(text, value)
        self.tau_tick_combo.setCurrentIndex(max(self.tau_tick_combo.findData(s.tau_tick_style), 0))
        self.tau_tick_combo.setToolTip(tick_tip)
        self.tau_tick_combo.currentIndexChanged.connect(self._on_tau_options)
        self._titled_line(tau_layout, "Hour ticks", tick_tip, self.tau_tick_combo)
        anchor_tip = ("Where the normalized chart's days are counted from. Start of log: "
                      "00:00 (Display zone) on the log's first day. Anchored: Non-24 00:00 is "
                      "the chosen day and time (Display zone); days run from there in steps of "
                      "the day length, also backwards. The chart's right-click menu (Set "
                      "Non-24 anchor) sets these too. Shared by all themes.")
        self.tau_anchor_log = QRadioButton("Days start at the start of the log")
        self.tau_anchor_date_radio = QRadioButton("Days anchored to:")
        self.tau_anchor_group = QButtonGroup(self)
        for radio in (self.tau_anchor_log, self.tau_anchor_date_radio):
            radio.setToolTip(anchor_tip)
            self.tau_anchor_group.addButton(radio)
        self.tau_anchor_date_edit = QDateEdit()
        self.tau_anchor_date_edit.setCalendarPopup(True)
        self.tau_anchor_date_edit.setDisplayFormat(qt_date())
        self.tau_anchor_date_edit.setToolTip(anchor_tip)
        self.tau_anchor_time_edit = QTimeEdit()
        self.tau_anchor_time_edit.setDisplayFormat("HH:mm")
        self.tau_anchor_time_edit.setToolTip(
            "The time (Display zone) at which a Non-24 day begins, i.e. Non-24 time 00:00, on "
            "the anchor day. The chart's right-click menu (Set Non-24 anchor) sets it from "
            "the hovered time. Shared by all themes.")
        tau_layout.addWidget(self.tau_anchor_log)
        anchor_row = QHBoxLayout()
        anchor_row.addWidget(self.tau_anchor_date_radio)
        anchor_row.addWidget(self.tau_anchor_date_edit)
        anchor_row.addWidget(self.tau_anchor_time_edit)
        anchor_row.addStretch(1)
        tau_layout.addLayout(anchor_row)
        self._sync_tau_widgets()
        self.tau_anchor_log.toggled.connect(self._on_tau_options)
        self.tau_anchor_date_edit.dateChanged.connect(self._on_tau_options)
        self.tau_anchor_time_edit.timeChanged.connect(self._on_tau_options)
        tau_layout.addWidget(italic_note(
            "Turn the normalized chart on and set its day length on the Chart tab."))

        # Trend line and prediction (phase 5): fit and prediction days are
        # shared; the line's look and the prediction's opacity are per theme.
        trend_group = QGroupBox("")
        trend_layout = QVBoxLayout(trend_group)
        proj_tip = (
            "How the trend line and the prediction are worked out from the fitted main "
            "sleeps. Linear trend: a least-squares line through the onsets. Weighted trend: "
            "the same with recent days counting more (Half-life). Periodogram peak: the day "
            "length from the periodogram of the fitted days, the line placed to fit them. "
            "Last onset + median day: steps of the typical day on from the last onset. "
            "Fourier epicycles: the asleep/awake pattern as a sum of sine waves (Epicycles), "
            "carried on into the future; predicted sleep is where it says asleep. The "
            "Chart tab's side panel shows how far off each would have been lately "
            "(back-test). Also in the side panel. Shared by all themes.")
        self.proj_combo = QComboBox()
        for value, label in PROJECTION_METHODS.items():
            self.proj_combo.addItem(label, value)
        self.proj_combo.setCurrentIndex(max(self.proj_combo.findData(s.projection_method), 0))
        self.proj_combo.setToolTip(proj_tip)
        self.proj_combo.currentIndexChanged.connect(
            lambda *_: self.window.set_projection_method(self.proj_combo.currentData()))
        self._titled_line(trend_layout, "Method", proj_tip, self.proj_combo)
        self.trend_spins: dict[str, SliderSpinBox] = {}
        for key, title, lo, hi, tip in (
                ("trend_fit_days", "Fit to the last", 0, 1105,
                 "The trend line is fitted to the main sleeps of this many days before the "
                 "log's last sleep. 0 = the whole log."),
                ("predict_days", "Predicted days", 1, 90,
                 "How many days past the log's end the prediction (and the trend line) "
                 "goes on."),
                ("projection_half_life_days", "Half-life", 1, 90,
                 "Weighted trend: a sleep this many days before the last one counts half, "
                 "twice that a quarter, and so on."),
                ("fourier_terms", "Epicycles", 1, 32,
                 "Fourier epicycles: how many sine waves the sleep pattern is built from, "
                 "biggest first (each the strongest period left over: the day, its halves "
                 "and thirds, weekly rhythms...). Few = smooth and steady, many = closer to "
                 "the fitted days but wilder further out."),
                ("backtest_onsets", "Back-test onsets", 0, 60,
                 "How many of the log's last onsets the back-test predicts, each from the "
                 "sleeps before it, to show how far off each method would have been "
                 "(Chart tab side panel). 0 = no back-test.")):
            spin = SliderSpinBox()
            spin.setRange(lo, hi)
            spin.setSuffix("" if key in ("backtest_onsets", "fourier_terms") else " d")
            if key == "backtest_onsets":
                spin.setSpecialValueText("off")
            if key == "trend_fit_days":
                spin.setSpecialValueText("whole log")
            spin.setValue(int(getattr(s, key)))
            spin.setToolTip(tip + " Shared by all themes.")
            label = QLabel(title)
            label.setToolTip(spin.toolTip())
            line = QHBoxLayout()
            line.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False)))
            line.addStretch(1)
            trend_layout.addLayout(line)
            spin.valueChanged.connect(self._on_trend_options)
            spin.spin_title_label = label
            self.trend_spins[key] = spin
            if key == "fourier_terms":
                self.fourier_day_check = QCheckBox(
                    "Keep the day length past the log (the day and its harmonics only)")
                self.fourier_day_check.setToolTip(
                    "Fourier epicycles: off = the prediction is the fitted curve carried on as "
                    "it is (its other waves can make the predicted days drift longer or "
                    "shorter). On = past the log's end only the day length's wave and its "
                    "harmonics (half, third... of the day) are carried on, fitted to the same "
                    "data: every predicted day is then one measured day long, with the "
                    "curve's daily shape. Shared by all themes.")
                self.fourier_day_check.setChecked(bool(s.fourier_keep_day))
                self.fourier_day_check.toggled.connect(self._on_trend_options)
                day_line = QHBoxLayout()
                day_line.addSpacing(20)  # belongs to Epicycles
                day_line.addWidget(self.fourier_day_check)
                day_line.addStretch(1)
                trend_layout.addLayout(day_line)
        self._sync_projection_enabled()
        self.trend_sel_check = QCheckBox("Fit to the chart selection when there is one")
        self.trend_sel_check.setToolTip(
            "On: with a chart selection, the trend line is fitted to the main sleeps in it "
            "instead of the last days. Shared by all themes.")
        self.trend_sel_check.setChecked(bool(s.trend_fit_selection))
        self.trend_sel_check.toggled.connect(self._on_trend_options)
        trend_layout.insertWidget(0, self.trend_sel_check)  # first in the block (Ragnar)
        self.proj_naps_check = QCheckBox("Use naps (predict them; periodogram, Fourier: count as sleep)")
        self.proj_naps_check.setToolTip(
            "On, with Ignore naps on: the prediction also draws a nap in each predicted day "
            "when at least half the fitted days had one (at their typical time after the "
            "main sleep and length), and the Periodogram peak and Fourier methods count naps as sleep. "
            "Shared by all themes.")
        self.proj_naps_check.setChecked(bool(s.projection_use_naps))
        self.proj_naps_check.toggled.connect(self._on_trend_options)
        trend_layout.insertWidget(1, self.proj_naps_check)
        self.proj_brief_check = QCheckBox(
            "Use short wakes (sleep = time asleep; periodogram, Fourier: cut out)")
        self.proj_brief_check.setToolTip(
            "On, with Ignore short wakes on: predicted sleeps are as long as the fitted "
            "sleeps' time asleep (short wakes taken off) instead of onset to final wake, and "
            "the Periodogram peak and Fourier methods cut the short wakes out as wake. Shared by all "
            "themes.")
        self.proj_brief_check.setChecked(bool(s.projection_use_brief))
        self.proj_brief_check.toggled.connect(self._on_trend_options)
        trend_layout.insertWidget(2, self.proj_brief_check)
        style_tip = "Line style, thickness and color of the chart's trend line. Per theme."
        trend_width = self._look_double("trend_line_width_px", 0.5, 6.0, 0.5, " pt",
                                        "Thickness of the chart's trend line. Per theme.",
                                        self._on_trend_look)
        self._titled_line(
            trend_layout, "Trend line", style_tip,
            self._swatch("chart.trend_line", "Trend line", "Color of the chart's trend line."),
            self._look_combo("trend_line_style", LINE_STYLES, style_tip, self._on_trend_look),
            trend_width, _short_slider(trend_width), fill=True)
        self._color_row(trend_layout, "Back-test line", [(None, "chart.backtest_line")],
                        "The back-test line (Chart tab side panel): the projection as it "
                        "stood before the back-tested onsets; same style and thickness as "
                        "the trend line.")
        self._color_row(trend_layout, "Prediction color", [(None, "chart.prediction")],
                        "Predicted sleep blocks past the log's end (translucency: Prediction "
                        "opacity).")
        self._look_spin(
            trend_layout, "prediction_opacity_pct", "Prediction opacity", 0, 100, "%",
            "How opaque the predicted sleep blocks are over the chart (0% = hidden). With a "
            "fuzzy prediction: the likeliest part's opacity, the rest relative to it. Per "
            "theme.", self._on_trend_look)
        style_tip = (
            "Sharp blocks: the predicted sleeps as solid blocks (as before). Fuzzy: each "
            "5-minute slot drawn by its probability of sleep, the likeliest slot at full "
            "Prediction opacity and the rest relative to it, so the prediction fades where it "
            "gets uncertain. Fuzzy + 50% outline: also an outline round the parts that are "
            "50% or more likely asleep. Hovering the prediction shows the chance of being "
            "awake in the crosshair label in every style. Shared by all themes.")
        self.pred_style_combo = QComboBox()
        for value, label in PREDICTION_STYLES.items():
            self.pred_style_combo.addItem(label, value)
        self.pred_style_combo.setCurrentIndex(
            max(self.pred_style_combo.findData(s.prediction_style), 0))
        self.pred_style_combo.setToolTip(style_tip)
        color_combo(self.pred_style_combo, "settings")  # GUI -> Drop-down list colors
        self.pred_style_combo.currentIndexChanged.connect(self._on_trend_options)
        self._titled_line(trend_layout, "Prediction look", style_tip, self.pred_style_combo)
        unc_tip = (
            "How uncertain the prediction is, for the fuzzy look, the crosshair's chance of "
            "being awake and the awake window's chances. Monte Carlo: many possible future "
            "timelines around the prediction; each gets its own day length error (from how "
            "uncertain the fit is), which moves its sleeps further the more days out, plus "
            "each sleep the fitted onsets' own scatter around the trend and a drawn sleep "
            "length (recent days count more with the Weighted trend, by its Half-life). "
            "Back-test: the method restarted at many points of the log (Back-test starts, "
            "over the Back-test span), each run on and compared with what really came; the "
            "errors are pooled by day since the start (never narrower further out) and each "
            "predicted sleep draws one from its day. Shared by all themes.")
        self.unc_combo = QComboBox()
        for value, label in UNCERTAINTY_METHODS.items():
            self.unc_combo.addItem(label, value)
        self.unc_combo.setCurrentIndex(max(self.unc_combo.findData(s.prediction_uncertainty), 0))
        self.unc_combo.setToolTip(unc_tip)
        color_combo(self.unc_combo, "settings")
        self.unc_combo.currentIndexChanged.connect(self._on_trend_options)
        self._titled_line(trend_layout, "Uncertainty from", unc_tip, self.unc_combo)
        for key, title, lo, hi, tip in (
                ("uncertainty_samples", "Possible future timelines", 50, 2000,
                 "How many possible future timelines the probability is worked out from. "
                 "More = smoother, slower."),
                ("uncertainty_origins", "Back-test starts", 5, 300,
                 "Uncertainty from Back-test: how many points of the log the method is "
                 "restarted from (each fitted to the sleeps before it, as Fit to the last, and "
                 "run on for Predicted days), spread evenly over the Back-test span. Worked out "
                 "in the background (progress bar by Export to PDF); Monte Carlo is shown until "
                 "it is done."),
                ("uncertainty_span_days", "Back-test span", 0, 1105,
                 "Uncertainty from Back-test: the back-test starts are spread over this many "
                 "last days of the log. 0 = the whole log."),
                ("prediction_hide_pct", "Hide below", 0, 50,
                 "Fuzzy looks: parts of the prediction with less than this chance of sleep are "
                 "not drawn (0 = draw everything).")):
            spin = SliderSpinBox()
            spin.setRange(lo, hi)
            if key == "uncertainty_span_days":
                spin.setSuffix(" d")
                spin.setSpecialValueText("whole log")
            if key == "prediction_hide_pct":
                spin.setSuffix("%")
            spin.setValue(int(getattr(s, key)))
            spin.setToolTip(tip + " Shared by all themes.")
            label = QLabel(title)
            label.setToolTip(spin.toolTip())
            line = QHBoxLayout()
            line.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False)))
            line.addStretch(1)
            trend_layout.addLayout(line)
            spin.valueChanged.connect(self._on_trend_options)
            spin.spin_title_label = label
            self.trend_spins[key] = spin
        contrast_tip = (
            "Fuzzy looks: opacity = (chance of sleep / the highest chance) to this power. 1 = "
            "in proportion; 2-3 = unlikely parts fade much faster while the likely ones stay "
            "solid (less haze). Shared by all themes.")
        self.contrast_spin = SliderDoubleSpinBox()
        self.contrast_spin.setRange(0.5, 5.0)
        self.contrast_spin.setSingleStep(0.1)
        self.contrast_spin.setDecimals(1)
        self.contrast_spin.setValue(float(s.prediction_contrast))
        self.contrast_spin.setToolTip(contrast_tip)
        self.contrast_spin.valueChanged.connect(self._on_trend_options)
        self._titled_line(trend_layout, "Contrast", contrast_tip, self.contrast_spin,
                          _short_slider(self.contrast_spin), fill=True)
        self._sync_uncertainty_enabled()
        trend_layout.addWidget(italic_note("Turn them on in the Chart tab's side panel."))

        # Awake window: shared settings, colors and opacity per theme.
        window_group = QGroupBox("")
        window_layout = QVBoxLayout(window_group)
        self.window_show_check = QCheckBox("Show the awake window on the chart")
        self.window_show_check.setToolTip(
            "The same setting as Awake window in the Chart tab's side panel (Overlays); saved "
            "at once, like it.")
        self.window_show_check.setChecked(bool(s.chart_awake_window))
        self.window_show_check.toggled.connect(self._on_window_show)
        window_layout.addWidget(self.window_show_check)
        self.window_sel_check = QCheckBox("Tint only inside the chart selection when there is one")
        self.window_sel_check.setToolTip(
            "On: with a chart selection, only the days inside it are tinted (the Statistics "
            "panel counts both the whole log and the selection either way). Shared by all "
            "themes.")
        self.window_sel_check.setChecked(bool(s.awake_window_selection))
        self.window_sel_check.toggled.connect(self._on_window_options)
        sel_line = QHBoxLayout()
        sel_line.addSpacing(20)  # belongs to Show
        sel_line.addWidget(self.window_sel_check)
        sel_line.addStretch(1)
        window_layout.addLayout(sel_line)
        time_tip = ("The window's time of day (Display zone, like the chart's hour axis). "
                    "To before From = it runs past midnight and counts for the weekday it "
                    "starts on. Shared by all themes.")
        self.window_from_edit = QTimeEdit()
        self.window_to_edit = QTimeEdit()
        for edit, value in ((self.window_from_edit, s.awake_window_from),
                            (self.window_to_edit, s.awake_window_to)):
            edit.setDisplayFormat("HH:mm")
            edit.setTime(QTime.fromString(str(value), "HH:mm"))
            edit.setToolTip(time_tip)
            edit.timeChanged.connect(self._on_window_options)
        self._titled_line(window_layout, "From", time_tip, self.window_from_edit, "to",
                          self.window_to_edit)
        days_tip = "The weekdays counted (e.g. leave out Sat and Sun). Shared by all themes."
        self.window_day_checks = []
        day_items = []
        for i, name in enumerate(WEEKDAY_NAMES):
            box = QCheckBox(name)
            box.setToolTip(days_tip)
            box.setChecked(bool((list(s.awake_window_days) + [False] * 7)[i]))
            box.toggled.connect(self._on_window_options)
            self.window_day_checks.append(box)
            day_items.append(box)
        self._titled_line(window_layout, "Days", days_tip, *day_items)
        self.window_share_spin = SliderSpinBox()
        self.window_share_spin.setRange(50, 100)
        self.window_share_spin.setSuffix("%")
        self.window_share_spin.setValue(int(s.awake_window_share_pct))
        self.window_share_spin.setToolTip(
            "A day's window counts as fully awake when at least this much of it was awake, "
            "and as not awake when at least this much of it was asleep; in between it is "
            "partly awake. 100% = all or nothing; 75% of 09-17 = at least 6 h. Shared by all "
            "themes.")
        share_label = QLabel("Count as full from")
        share_label.setToolTip(self.window_share_spin.toolTip())
        line = QHBoxLayout()
        line.addWidget(spin_slider_inline(share_label, self.window_share_spin,
                                          SpinSlider(self.window_share_spin, live=False)))
        line.addStretch(1)
        window_layout.addLayout(line)
        self.window_share_spin.valueChanged.connect(self._on_window_options)
        self._color_row(window_layout, "Window colors",
                        [("Awake", "chart.window_awake"), ("Partly", "chart.window_part"),
                         ("Asleep", "chart.window_asleep")],
                        "The awake window tint: days fully awake, partly awake and not awake "
                        "(by Count as full; strength: Awake window opacity). Predicted days are "
                        "tinted the same way by the predicted sleeps.")
        self._look_spin(
            window_layout, "awake_window_opacity_pct", "Awake window opacity", 0, 100, "%",
            "How strong the awake window tint is over the chart. Per theme.",
            self._on_trend_look)
        # Everything below Show follows it (like the Moon phases block).
        self._window_dependents = [w for w in window_group.findChildren(QWidget)
                                   if w is not self.window_show_check]
        self._sync_window_enabled()

        moon_group = QGroupBox("")
        moon_layout = QVBoxLayout(moon_group)
        moon_tip = ("Which moon phases the chart marks (Chart tab side panel \u2192 Overlays \u2192 "
                    "Moon phases) and the moon plots label: new and full moon; also the first "
                    "and last quarter; or all eight (with the crescents and gibbous moons in "
                    "between). Shared by all themes.")
        self.moon_combo = QComboBox()
        for value, text in (("new_full", "New and full moon"), ("quarters", "+ first and last quarter"),
                            ("eight", "All eight phases")):
            self.moon_combo.addItem(text, value)
        self.moon_combo.setCurrentIndex(max(self.moon_combo.findData(s.moon_markers), 0))
        self.moon_combo.setToolTip(moon_tip)
        self.moon_combo.currentIndexChanged.connect(self._on_moon_markers)
        self._titled_line(moon_layout, "Moon phases", moon_tip,
                          self._swatch("chart.moon", "Moon phases",
                                       "Outline and lit part of the moon markers."),
                          self.moon_combo)
        self.moon_show_check = QCheckBox("Show moon phases on the chart")
        self.moon_show_check.setToolTip(
            "Moon markers at their times on the chart. The same setting as the Moon phases "
            "box in the Chart tab's side panel (Overlays); saved at once, like it. The PDF "
            "export asks separately.")
        self.moon_show_check.setChecked(bool(s.chart_moon))
        self.moon_show_check.toggled.connect(self._on_moon_show)
        moon_layout.insertWidget(0, self.moon_show_check)
        self.moon_icons_check = QCheckBox("Show moon phases in plots")
        self.moon_icons_check.setToolTip(
            "Moon icons by the phase labels (New, First q., ...) of the Moon phase histogram, "
            "Moon phase rose / circle and Length vs. moon phase plots, for the phases chosen "
            "below, drawn as Seen from says. Shared by all themes.")
        self.moon_icons_check.setChecked(bool(s.plot_moon_icons))
        self.moon_icons_check.toggled.connect(self._on_moon_icons)
        moon_layout.insertWidget(1, self.moon_icons_check)
        view_tip = ("How the markers are drawn. Northern hemisphere: a waxing moon is lit on "
                    "the right. Southern: on the left. Near the equator: at the bottom (the "
                    "\"boat\" crescent; the real tilt there turns through the night, so this "
                    "is the evening view). Shared by all themes.")
        view_line = QHBoxLayout()
        view_title = QLabel("Seen from")
        view_title.setToolTip(view_tip)
        view_line.addWidget(view_title)
        self.moon_view_radios: dict[str, QRadioButton] = {}
        view_group = QButtonGroup(self)
        for key, text in (("north", "Northern"), ("equator", "Equator"),
                          ("south", "Southern")):
            radio = QRadioButton(text)
            radio.setToolTip(view_tip)
            radio.setChecked(s.moon_view == key)
            radio.toggled.connect(lambda on, k=key: on and self._on_moon_view(k))
            view_group.addButton(radio)
            view_line.addWidget(radio)
            self.moon_view_radios[key] = radio
        view_line.addStretch(1)
        moon_layout.addLayout(view_line)
        # Everything below the Show box follows it.
        self._moon_dependents = [w for w in moon_group.findChildren(QWidget)
                                 if w not in (self.moon_show_check, self.moon_icons_check)]
        self._sync_moon_enabled()

        # Statistics panel (Chart tab side panel): text colors, per theme.
        stats_group = QGroupBox("")
        stats_layout = QVBoxLayout(stats_group)
        for title, key, tip in (
                ("General / other", "stats_text",
                 "Days, Moon \u2194 sleep length, the headings and the divider."),
                ("Sleep related", "stats_sleep",
                 "Sleeps, Sleep: mean / median / per cycle / time asleep, Sleep per 24 h, "
                 "Total sleep."),
                ("Nap related", "stats_nap", "Naps, Nap: mean, Naps total time."),
                ("Wake related", "stats_wake", "Wake: mean, Wake: median, Total awake."),
                ("Short wake related", "stats_brief",
                 "Short wakes, Short wake: mean, Short wakes total time."),
                ("Cycle color", "stats_cycle",
                 "Cycle: mean, Day length (\u03c4), Periodogram peak."),
                ("Awake window", "stats_window",
                 "Window: fully awake / partly awake / not awake / mean awake (with the "
                 "chart's Awake window on)."),
                ("Totals", "stats_total", "Total sleep + awake (the last row).")):
            self._color_row(stats_layout, title, [(None, f"chart.{key}")],
                            "Chart tab Statistics panel text: " + tip)

        chart_frame, _ = frame_with_flow(
            grid.block("Rows", rows_group, "half"),
            grid.block("Selection", selection_group, "half"),
            grid.block("Crosshair", crosshair_group, "half"),
            grid.block("Summer time (DST)", dst_group, "half"),
            grid.block("Normalized (Non-24) chart", tau_group, "half"),
            grid.block("Trend line and prediction", trend_group, "half"),
            grid.block("Awake window", window_group, "half"),
            grid.block("Statistics panel", stats_group, "half"),
            grid.block("Colors", self._color_block("Chart"), "half"))
        chart_section = section("Chart", chart_frame)
        layout.addWidget(chart_section)

        # ---- Analysis: naps (shared) and the plot colors (per theme) ----
        naps_group = QGroupBox("")
        naps_layout = QVBoxLayout(naps_group)
        self.ignore_naps_check = QCheckBox("Ignore naps (merge them into the wake)")
        self.ignore_naps_check.setChecked(bool(s.ignore_naps))
        self.ignore_naps_check.setToolTip(
            "Leave short sleeps (naps) out of the main-sleep stats, the wake times and the "
            "day length estimate. Time spent napping then counts as awake. Shared by all themes.")
        self.ignore_naps_check.toggled.connect(self._on_naps)
        naps_layout.addWidget(self.ignore_naps_check)
        self.nap_spin = SliderSpinBox()
        self.nap_spin.setRange(5, 600)
        self.nap_spin.setSuffix(" min")
        self.nap_spin.setValue(int(s.nap_max_minutes))
        nap_tip = "Sleeps shorter than this count as naps. Shared by all themes."
        self.nap_spin.setToolTip(nap_tip)
        nap_slider = SpinSlider(self.nap_spin, live=False)
        self.nap_title = QLabel("Naps: shorter than")
        self.nap_title.setToolTip(nap_tip)
        nap_line = QHBoxLayout()
        nap_line.addSpacing(20)  # dependent option, indented under its checkbox
        nap_line.addWidget(spin_slider_inline(self.nap_title, self.nap_spin, nap_slider, indent=20))
        nap_line.addStretch(1)
        naps_layout.addLayout(nap_line)
        self.nap_spin.valueChanged.connect(self._on_naps)
        self.naps_to_sleep_check = QCheckBox("Add naps to the sleep before")
        self.naps_to_sleep_check.setChecked(bool(s.naps_to_sleep))
        self.naps_to_sleep_check.setToolTip(
            "With Ignore naps on: each main sleep's length gets the time asleep of the naps "
            "after it, up to the next main sleep (one cycle), and that time leaves the wake's "
            "length, so sleep + wake = the cycle. Falling asleep and waking up stay as "
            "logged. Changes Sleep and Wake mean / median, Cycle-based stats and the "
            "length plots; Total sleep / awake, the chart, the day length, Phase shift, "
            "the periodogram and the projections are not affected. Shared by all themes.")
        self.naps_to_sleep_check.toggled.connect(self._on_naps)
        naps_add_line = QHBoxLayout()
        naps_add_line.addSpacing(20)
        naps_add_line.addWidget(self.naps_to_sleep_check)
        naps_add_line.addStretch(1)
        naps_layout.addLayout(naps_add_line)
        naps_layout.addWidget(italic_note(
            "Stats per cycle (your blank-line groups) always include naps."))
        self._sync_nap_enabled()

        merge_group = QGroupBox("")
        merge_layout = QVBoxLayout(merge_group)
        self.merge_check = QCheckBox("Ignore short wakes (merge them into the sleep)")
        self.merge_check.setChecked(bool(s.merge_wakes))
        self.merge_check.setToolTip(
            "The mirror of Ignore naps. On: sleeps with only a short wake between them are one "
            "sleep, from the first onset to the final wake-up, and the short wakes count as "
            "sleep (as ignored naps count as awake). Statistics still counts them (Short "
            "wakes), Sleep: time asleep and Sleep per 24 h leave them out, and the Graphs' "
            "Short wakes checkbox shows them. Off: each one is an ordinary wake, with its own "
            "wake-up and sleep onset. Done before the nap check. The chart still shows the "
            "blocks as logged. Shared by all themes.")
        self.merge_check.toggled.connect(self._on_merge)
        merge_layout.addWidget(self.merge_check)
        self.merge_spin = SliderSpinBox()
        self.merge_spin.setRange(1, 120)
        self.merge_spin.setSuffix(" min")
        self.merge_spin.setValue(int(s.merge_max_minutes))
        merge_tip = "Wakes shorter than this are merged into the sleep. Shared by all themes."
        self.merge_spin.setToolTip(merge_tip)
        self.merge_title = QLabel("Short wake: shorter than")
        self.merge_title.setToolTip(merge_tip)
        merge_line = QHBoxLayout()
        merge_line.addSpacing(20)
        merge_line.addWidget(spin_slider_inline(self.merge_title, self.merge_spin,
                                                SpinSlider(self.merge_spin, live=False), indent=20))
        merge_line.addStretch(1)
        merge_layout.addLayout(merge_line)
        self.merge_spin.valueChanged.connect(self._on_merge)
        self.brief_to_wake_check = QCheckBox("Add short wakes to the wake after")
        self.brief_to_wake_check.setChecked(bool(s.brief_to_wake))
        self.brief_to_wake_check.setToolTip(
            "With Ignore short wakes on: a sleep's merged short wakes leave its length and "
            "are added to the wake right after it, so sleep + wake = the cycle. Falling "
            "asleep and waking up stay as logged (one sleep from the first onset to the "
            "final wake-up). Changes Sleep and Wake mean / median and the length plots; "
            "Total sleep / awake, the chart, the day length, Phase shift, the periodogram "
            "and the projections are not affected. Shared by all themes.")
        self.brief_to_wake_check.toggled.connect(self._on_merge)
        brief_add_line = QHBoxLayout()
        brief_add_line.addSpacing(20)
        brief_add_line.addWidget(self.brief_to_wake_check)
        brief_add_line.addStretch(1)
        merge_layout.addLayout(brief_add_line)
        merge_layout.addWidget(italic_note(
            "Used by the stats, plots, day length and trend line."))
        self._sync_merge_enabled()

        # Marked sleeps (Sleep log's Mark column): left out of fits/plots.
        marked_group = QGroupBox("")
        marked_layout = QVBoxLayout(marked_group)
        self.fit_marked_check = QCheckBox("Leave marked sleeps out of fits")
        self.fit_marked_check.setToolTip(
            "On: the day length, trend line, projections and back-tests leave out the onset "
            "of a sleep marked Delayed (stayed up or went to bed early on purpose) and the "
            "length and wake-up of a sleep marked Alarm (woken by an alarm or someone). They "
            "still count as sleep in the periodogram and Fourier series, and their days still "
            "count. Shared by all themes.")
        self.fit_marked_check.setChecked(bool(s.fit_skip_marked))
        self.fit_marked_check.toggled.connect(self._on_marked)
        marked_layout.addWidget(self.fit_marked_check)
        self.plot_marked_check = QCheckBox("Leave marked sleeps out of the plots")
        self.plot_marked_check.setToolTip(
            "On: the Graphs tab leaves every marked sleep out, with the wakes before and after "
            "it. The Chart tab's statistics keep them. Shared by all themes.")
        self.plot_marked_check.setChecked(bool(s.plot_skip_marked))
        self.plot_marked_check.toggled.connect(self._on_marked)
        marked_layout.addWidget(self.plot_marked_check)
        self._color_row(marked_layout, "Chart hatching", [(None, "chart.marked")],
                        "Color of the hatching over marked sleeps on the chart: / Alarm, "
                        "\\ Delayed, x both.")
        marked_layout.addWidget(italic_note(
            "Mark sleeps in the Sleep log (Mark column, or right-click rows). Marks are "
            "saved in .json logs only."))

        plot_grid_group = QGroupBox("")
        plot_grid_layout = QVBoxLayout(plot_grid_group)
        self._color_row(plot_grid_layout, "Plot area",
                        [("Grid lines", "plot.grid"), ("Background", "plot.background"),
                         ("Text", "plot.text")],
                        "Grid lines and frame, background, and labels of the plots.")
        self.grid_spins: dict[str, SliderSpinBox] = {}
        for key, label, tip in (
                ("analysis_grid_rows", "Plot grid: rows",
                 "How many rows of plots the Graphs tab shows. Shared by all themes."),
                ("analysis_grid_cols", "Plot grid: columns",
                 "How many plots side by side the Graphs tab shows. Shared by all themes.")):
            spin = SliderSpinBox()
            spin.setRange(1, 8)
            spin.setValue(int(getattr(s, key)))
            spin.setToolTip(tip)
            slider = SpinSlider(spin, live=False)
            title = QLabel(label)
            title.setToolTip(tip)
            line = QHBoxLayout()
            line.addWidget(spin_slider_inline(title, spin, slider))
            line.addStretch(1)
            plot_grid_layout.addLayout(line)
            spin.valueChanged.connect(self._on_plot_grid)
            self.grid_spins[key] = spin
        self.link_x_check = QCheckBox("Link x axes")
        self.link_x_check.setChecked(bool(s.link_x_axes))
        self.link_x_check.setToolTip(
            "Zooming or panning along x in one plot does the same in every other plot with "
            "the same kind of x axis (dates, time of day, or length). Also on the Graphs "
            "tab. Shared by all themes.")
        self.link_x_check.toggled.connect(self.window.set_link_x_axes)
        plot_grid_layout.addWidget(self.link_x_check)
        self._look_spin(
            plot_grid_layout, "plot_title_pt", "Title font size", 5, 30, " pt",
            "Size of the plot titles; the axis titles are 1 pt smaller. Crowded grids (more "
            "than 1 x 1) step it down a little. Per theme.", self._on_plot_look)
        self._look_spin(
            plot_grid_layout, "plot_tick_pt", "Axis label font size", 5, 30, " pt",
            "Size of the numbers and names along the axes, and of the legends and info "
            "boxes. Crowded grids step it down a little. Per theme.", self._on_plot_look)
        plot_grid_layout.addWidget(italic_note(
            "Each plot picks its own analysis in the Graphs tab; the Data range there "
            "is shared."))

        # Per-theme plot look: moving average lines, histograms, scatter points.
        lines_group = QGroupBox("")
        lines_layout = QVBoxLayout(lines_group)
        self.ma_check = QCheckBox("Moving average lines")
        self.ma_check.setChecked(bool(s.moving_average_enabled))
        self.ma_check.setToolTip(
            "Draw a moving average line through the points of the \"Length over dates\" "
            "plots. Shared by all themes.")
        self.ma_check.toggled.connect(lambda on: self.window.set_plot_lines(moving_average=on))
        lines_layout.addWidget(self.ma_check)
        self.ma_spin = SliderSpinBox()
        self.ma_spin.setRange(1, 180)
        self.ma_spin.setSuffix(" days")
        self.ma_spin.setValue(int(s.moving_average_days))
        ma_tip = ("How many days the moving average spans, centered on each point. "
                  "Shared by all themes.")
        self.ma_spin.setToolTip(ma_tip)
        ma_slider = SpinSlider(self.ma_spin, live=False)
        self.ma_title = QLabel("Moving average: days")
        self.ma_title.setToolTip(ma_tip)
        ma_line = QHBoxLayout()
        ma_line.addSpacing(20)  # dependent option, indented under its checkbox
        ma_line.addWidget(spin_slider_inline(self.ma_title, self.ma_spin, ma_slider, indent=20))
        ma_line.addStretch(1)
        lines_layout.addLayout(ma_line)
        self.ma_spin.valueChanged.connect(self._on_moving_average)
        self.plot_trend_check = QCheckBox("Trend lines (X-Y scatter plots)")
        self.plot_trend_check.setChecked(bool(s.plot_trend_lines))
        self.plot_trend_check.setToolTip(
            "Least-squares trend line per kind on Length vs. time falling asleep / waking "
            "up and Phase shift (there: the sleep or wake length against the clock time, "
            "drawn around the clock). Also on the Graphs tab. Shared by all themes.")
        self.plot_trend_check.toggled.connect(lambda on: self.window.set_plot_lines(trend=on))
        lines_layout.addWidget(self.plot_trend_check)
        self.ma_line_widgets: list[QWidget] = []
        for kind, name in (("sleep", "Sleep"), ("nap", "Naps"), ("wake", "Wake"),
                           ("brief", "Short wakes"), ("n24", "Non-24 day length")):
            row_label = QLabel(name)
            row_label.setToolTip(f"Color, line style and thickness of the {name.lower()} "
                                 "moving average line. Per theme.")
            swatch = self._swatch(f"plot.ma_{kind}", f"Moving average ({name.lower()})",
                                  f"Color of the {name.lower()} moving average line.")
            combo = self._look_combo(
                f"ma_{kind}_style", LINE_STYLES,
                f"Line style of the {name.lower()} moving average line. Per theme.")
            width = self._look_double(
                f"ma_{kind}_width", 0.5, 6.0, 0.5, " pt",
                f"Thickness of the {name.lower()} moving average line. Per theme.")
            line = QHBoxLayout()
            line.addSpacing(20)  # dependent on the checkbox: indented like the days
            line.addWidget(titled_row(row_label, swatch, combo, width, _short_slider(width),
                                      indent=20))
            lines_layout.addLayout(line)
            self.ma_line_widgets += [row_label, swatch, combo, width]
        lines_layout.addWidget(italic_note(
            "Style, thickness and color per kind: moving averages on Length over dates, "
            "trend lines on the X-Y scatters."))
        self._sync_ma_enabled()

        moon_plot_group = QGroupBox("")
        moon_plot_layout = QVBoxLayout(moon_plot_group)
        self._look_spin(
            moon_plot_layout, "moon_wave_pct", "Moon wave height", 0, 100, "%",
            "Height of the moon phase wave on Length over dates (Moon checkbox), from new "
            "moon at the bottom to full moon at the top, as a share of the y axis range; "
            "centered on the axis. Per theme.", self._on_plot_look)
        self._color_row(moon_plot_layout, "Wave color", [(None, "plot.moon")],
                        "The moon phase wave on Length over dates (Moon checkbox).")
        self.moon_wave_fixed_check = QCheckBox("Keep in view (top of the plot, fixed height)")
        self.moon_wave_fixed_check.setToolTip(
            "On: the wave always runs along the top of the plot's view with the height above, "
            "whatever the zoom. Off: it sits at the top of the full y range and zooms with the "
            "data. Shared by all themes.")
        self.moon_wave_fixed_check.setChecked(bool(s.moon_wave_fixed))
        self.moon_wave_fixed_check.toggled.connect(self._on_moon_wave_fixed)
        moon_plot_layout.addWidget(self.moon_wave_fixed_check)
        # Global Settings -> Moon: the chart's Moon phases and the plots'
        # Moon wave as Level 3 blocks (the global frame was built above).
        moon_outer = QGroupBox("")
        moon_outer_layout = QVBoxLayout(moon_outer)
        moon_outer_layout.addWidget(subgroup_block("Moon phases", moon_group, space_above=False))
        moon_outer_layout.addWidget(subgroup_block("Moon wave", moon_plot_group))
        self._global_flow.addWidget(grid.block("Moon", moon_outer, "half"))

        hist_group = QGroupBox("")
        hist_layout = QVBoxLayout(hist_group)
        self._look_spin(
            hist_layout, "hist_bin_minutes", "Bin width", 1, 120, " min",
            "Width of one histogram bar (bin). 1-5 min shows rounding in the logged times "
            "(see also Duration histogram (log scale)). Per theme.", self._on_plot_look,
            live=False)
        overlap_tip = ("How histograms with more than one kind (Sleep, Wake, Non-24 day length) "
                       "share a bin. Overlapped: shorter bars are drawn in front of taller ones, "
                       "so every height shows. Side by side: each bin is split into narrower "
                       "bars, one per kind. Per theme.")
        self._titled_line(hist_layout, "Several kinds", overlap_tip,
                          self._look_combo("hist_overlap", OVERLAP_STYLES, overlap_tip))
        self.front_opacity_spin = self._look_spin(
            hist_layout, "hist_front_opacity_pct", "Front bar opacity", 0, 100, "%",
            "How opaque the front (shorter) bar is where Sleep and Wake bars overlap. "
            "At 100% both heights still show, as the taller bar sticks out above. Per theme.",
            self._on_plot_look)
        self._color_row(hist_layout, "Hover color", [("!Text", "plot.hover")],
                        "Histogram bars under the pointer are tinted toward this color, by "
                        "Hover tint.")
        self._look_spin(
            hist_layout, "hover_tint_pct", "Hover tint", 0, 100, "%",
            "How far the bar under the pointer blends toward the Hover color. 0% turns "
            "the highlight off. Per theme.", self._on_plot_look)

        points_group = QGroupBox("")
        points_layout = QVBoxLayout(points_group)
        self._look_spin(points_layout, "scatter_size", "Point size", 1, 80, "",
                        "Size of the points in the scatter plots. Per theme.", self._on_plot_look)
        self._look_spin(points_layout, "scatter_opacity_pct", "Point opacity", 5, 100, "%",
                        "How opaque scatter points are; lower shows where they pile up. "
                        "Per theme.", self._on_plot_look)
        self.front_opacity_spin.setEnabled(s.look_value("hist_overlap") == "front")


        legend_group = QGroupBox("")
        legend_layout = QVBoxLayout(legend_group)
        self.legends_check = QCheckBox("Show plot legends")
        self.legends_check.setToolTip(
            "The legend on each plot: its kinds, and the lines (averages, trends, fits, "
            "levels) it draws. Same as the Graphs tab's Plot legends checkbox; also in PDF "
            "exports. Shared by all themes.")
        self.legends_check.setChecked(bool(s.plot_legends))
        self.legends_check.toggled.connect(self._on_legends)
        legend_layout.addWidget(self.legends_check)
        self._color_row(legend_layout, "Hover info",
                        [("Text", "plot.hover_info_text"), ("Background", "plot.hover_info_bg")],
                        "The histograms' bar info boxes (hovered bar, top center; selected "
                        "bars, top right): the heading's text color and the background. Each "
                        "kind's line is in its bar color.")
        self._look_spin(
            legend_layout, "legend_opacity_pct", "Background opacity", 0, 100, "%",
            "How opaque the background of the plots' legends, the histograms' bar info "
            "boxes and the crosshair values is (0% = see-through, 100% = hides what is "
            "behind it), on the Graphs tab and in PDF exports. Per theme.", self._on_plot_look)

        xh_group = QGroupBox("")
        xh_layout = QVBoxLayout(xh_group)
        self.plot_crosshair_check = QCheckBox("Show crosshair")
        self.plot_crosshair_check.setToolTip(
            "A thin vertical line at the pointer in the plots; where it crosses a trend or "
            "average line, a line to the y axis and that line's value at the top right, in "
            "the line's color. Same as the Graphs tab's Crosshair checkbox. Shared by all "
            "themes.")
        self.plot_crosshair_check.setChecked(bool(s.plot_crosshair))
        self.plot_crosshair_check.toggled.connect(self._on_plot_crosshair)
        xh_layout.addWidget(self.plot_crosshair_check)
        self._color_row(xh_layout, "Crosshair color", [("!Text", "plot.crosshair")],
                        "The crosshair's vertical line and its lines to the y axis (the values "
                        "take their trend or average line's color).")

        mouse_group = QGroupBox("")
        mouse_layout = QVBoxLayout(mouse_group)
        self.drag_tol_spin = SliderSpinBox()
        self.drag_tol_spin.setRange(0, 20)
        self.drag_tol_spin.setSuffix(" px")
        self.drag_tol_spin.setValue(int(s.right_drag_tolerance_px))
        tol_tip = ("In the plots a right-button drag pans the view; a right-click that "
                   "moves no more than this opens the menu instead. Shared by all themes.")
        self.drag_tol_spin.setToolTip(tol_tip)
        tol_title = QLabel("Right-drag tolerance")
        tol_title.setToolTip(tol_tip)
        tol_line = QHBoxLayout()
        tol_line.addWidget(spin_slider_inline(tol_title, self.drag_tol_spin,
                                              SpinSlider(self.drag_tol_spin)))
        tol_line.addStretch(1)
        mouse_layout.addLayout(tol_line)
        self.drag_tol_spin.valueChanged.connect(self._on_drag_tolerance)
        mouse_layout.addWidget(italic_note(
            "Wheel over a plot zooms x; left of the y axis, or with Ctrl, it zooms y. "
            "Right-drag pans."))
        n24_group = QGroupBox("")
        n24_layout = QVBoxLayout(n24_group)
        self.n24_enable_check = QCheckBox("Use day limits")
        self.n24_enable_check.setChecked(bool(s.n24_limits_enabled))
        self.n24_enable_check.setToolTip(
            "On: onset-to-onset spans outside the shortest and longest day below are not "
            "days (a shorter one is the second half of a split night, a longer one a gap in "
            "the log). Off: no limits at all, every span from one main sleep to the next is "
            "a day, however short or long. Shared by all themes.")
        self.n24_enable_check.toggled.connect(self._on_n24_limits)
        n24_layout.addWidget(self.n24_enable_check)
        self.n24_spins: dict[str, SliderSpinBox] = {}
        for key, title, lo, hi, tip in (
                ("n24_min_hours", "Shortest day", 1, 24,
                 "Spans from one main sleep's onset to the next that are shorter than this "
                 "are left out of the Non-24 day length (taken as a gap in the log)."),
                ("n24_max_hours", "Longest day", 24, 168,
                 "Spans from one main sleep's onset to the next that are longer than this are "
                 "left out of the Non-24 day length (taken as a gap in the log). A forgotten "
                 "sleep or a long time awake makes one long day, so keep this high enough "
                 "for yours.")):
            spin = SliderSpinBox()
            spin.setRange(lo, hi)
            spin.setSuffix(" h")
            spin.setValue(int(getattr(s, key)))
            spin.setToolTip(tip + " Shared by all themes.")
            label = QLabel(title)
            label.setToolTip(spin.toolTip())
            line = QHBoxLayout()
            line.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False)))
            line.addStretch(1)
            n24_layout.addLayout(line)
            spin.valueChanged.connect(self._on_n24_limits)
            self.n24_spins[key] = spin
        n24_layout.addWidget(italic_note(
            "Spans outside these count as gaps in the log, not days: in the Non-24 plots, "
            "Statistics' Cycle: mean and Day length, and the trend line."))
        self._sync_n24_enabled()

        phase_group = QGroupBox("")
        phase_layout = QVBoxLayout(phase_group)
        self.phase_swap_check = QCheckBox("Swap x and y for wake times")
        self.phase_swap_check.setChecked(bool(s.phase_swap_wake))
        self.phase_swap_check.setToolTip(
            "On: a wake (or short wake) is drawn like a sleep, its start against its end: x = "
            "waking up, y = falling asleep again; wakes and sleeps then lie as two separate "
            "bands. Off: flipped to x = falling asleep, y = waking up, the same axes as the "
            "sleeps, so both bands slope the same way. Shared by all themes.")
        self.phase_swap_check.toggled.connect(self._on_phase_swap)
        phase_layout.addWidget(self.phase_swap_check)
        line_tip = ("The lines through the Phase shift points (when Trend lines is on). "
                    "Straight trend: a least-squares line. Average per hour: the typical end "
                    "time for each hour of start time, joined up (as in SuperMemo's "
                    "SleepChart), so it can bend where your rhythm shifts more at some hours. "
                    "Shared by all themes.")
        self.phase_line_combo = QComboBox()
        self.phase_line_combo.addItem("Straight trend", "trend")
        self.phase_line_combo.addItem("Average per hour", "hourly")
        self.phase_line_combo.setCurrentIndex(
            max(self.phase_line_combo.findData(s.phase_line), 0))
        self.phase_line_combo.setToolTip(line_tip)
        self.phase_line_combo.currentIndexChanged.connect(self._on_phase_line)
        self._titled_line(phase_layout, "Lines", line_tip, self.phase_line_combo)
        guide_tip = ("Faint diagonal guide lines on the Phase shift plot where end minus "
                     "start (clock times) is the center length, and the center minus and "
                     "plus the spread. A point on a line lasted that long (or that plus "
                     "or minus whole days); 24 h falls on the line y = x. Shared by all "
                     "themes.")
        self.phase_guide_check = QCheckBox("Guide lines of equal length")
        self.phase_guide_check.setToolTip(guide_tip)
        self.phase_guide_check.setChecked(bool(s.phase_guides))
        self.phase_guide_check.toggled.connect(self._on_phase_guides)
        phase_layout.addWidget(self.phase_guide_check)
        self.phase_guide_spins: dict[str, SliderSpinBox] = {}
        for key, title, lo, hi in (("phase_guide_center_hours", "Center", 1, 48),
                                   ("phase_guide_spread_hours", "Spread ±", 0, 12)):
            spin = SliderSpinBox()
            spin.setRange(lo, hi)
            spin.setSuffix(" h")
            spin.setValue(int(getattr(s, key)))
            spin.setToolTip(guide_tip)
            label = QLabel(title)
            label.setToolTip(guide_tip)
            spin.spin_title_label = label
            line = QHBoxLayout()
            line.addSpacing(20)
            line.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False), indent=20))
            line.addStretch(1)
            phase_layout.addLayout(line)
            spin.valueChanged.connect(self._on_phase_guides)
            self.phase_guide_spins[key] = spin
        self._color_row(phase_layout, "Guide color", [(None, "plot.phase_guide")],
                        "The Phase shift guide lines.")
        self._sync_phase_guides_enabled()
        phase_layout.addWidget(italic_note(
            "Phase shift plot: clock time falling asleep against waking up. Non-24 day "
            "length: falling asleep against falling asleep the next time."))

        clockface_group = QGroupBox("")
        clockface_layout = QVBoxLayout(clockface_group)
        bin_tip = ("Width of one petal (rose) or step of the outline (circle) on the Time of "
                   "day rose and Time of day circle plots; 60 min = one per hour. Shared by all "
                   "themes.")
        self.circ_bin_spin = SliderSpinBox()
        self.circ_bin_spin.setRange(5, 180)
        self.circ_bin_spin.setSingleStep(5)
        self.circ_bin_spin.setSuffix(" min")
        self.circ_bin_spin.setValue(int(s.circ_bin_minutes))
        self.circ_bin_spin.setToolTip(bin_tip)
        bin_label = QLabel("Petal width")
        bin_label.setToolTip(bin_tip)
        line = QHBoxLayout()
        line.addWidget(spin_slider_inline(bin_label, self.circ_bin_spin,
                                          SpinSlider(self.circ_bin_spin, live=False)))
        line.addStretch(1)
        clockface_layout.addLayout(line)
        self.circ_bin_spin.valueChanged.connect(self._on_clockface_stair)
        moon_tip = ("Petals (rose) or outline steps (circle) per lunar month on the Moon phase "
                    "rose and Moon phase circle plots; 8 = one per named phase, 16 = about "
                    "1.8 days each. Shared by all themes.")
        self.moon_bins_spin = SliderSpinBox()
        self.moon_bins_spin.setRange(4, 60)
        self.moon_bins_spin.setValue(int(s.moon_rose_bins))
        self.moon_bins_spin.setToolTip(moon_tip)
        moon_label = QLabel("Moon phase petals")
        moon_label.setToolTip(moon_tip)
        line = QHBoxLayout()
        line.addWidget(spin_slider_inline(moon_label, self.moon_bins_spin,
                                          SpinSlider(self.moon_bins_spin, live=False)))
        line.addStretch(1)
        clockface_layout.addLayout(line)
        self.moon_bins_spin.valueChanged.connect(self._on_clockface_stair)
        self._color_row(clockface_layout, "Time asleep", [(None, "plot.asleep")],
                        "Time of day rose / circle: the Time asleep petals or outline.")
        clockface_layout.addWidget(italic_note(
            "Time of day: 00:00 at the top, clockwise. Moon phase: new moon at the top, "
            "clockwise, full moon at the bottom. In the plot the wheel raises the inner radius so "
            "small differences show (Ctrl + wheel: the outer edge); Reset view undoes it. "
            "Time asleep: on how many days you were asleep at that time of day (moon phase: "
            "hours asleep per day at that phase)."))

        stair_group = QGroupBox("")
        stair_layout = QVBoxLayout(stair_group)
        self.stair_top_check = QCheckBox("Oldest sleep on the top row")
        self.stair_top_check.setChecked(bool(s.stair_oldest_top))
        self.stair_top_check.setToolTip(
            "On: the first sleep is on the top row and the chart runs downward, like the "
            "Chart tab. Off: the first sleep is at the bottom. Shared by all themes.")
        self.stair_top_check.toggled.connect(self._on_clockface_stair)
        stair_layout.addWidget(self.stair_top_check)
        track_tip = ("Where each sleep goes. Each sleep's own day: its middle moves on from "
                     "the one before by its real day length - 24 h. Running mean / median: "
                     "the same, then each sleep is moved by whole days to lie nearest the "
                     "running mean / median of those positions over Days, so a stray sleep "
                     "wraps back next to the trend. Exponential average: the same with weights "
                     "falling off by e per Days (run both ways, so it doesn't lag). Periodogram peak: nearest a line drifting "
                     "by (peak - 24 h) per day (the peak of the sleeps shown, Settings -> "
                     "Periodogram). Shared by all themes.")
        self.stair_track_combo = QComboBox()
        for value, label in STAIR_TRACKS.items():
            self.stair_track_combo.addItem(label, value)
        self.stair_track_combo.setCurrentIndex(
            max(self.stair_track_combo.findData(s.stair_track), 0))
        self.stair_track_combo.setToolTip(track_tip)
        self.stair_track_combo.currentIndexChanged.connect(self._on_clockface_stair)
        self._titled_line(stair_layout, "Track", track_tip, self.stair_track_combo)
        self.stair_track_spin = SliderSpinBox()
        self.stair_track_spin.setRange(1, 180)
        self.stair_track_spin.setSuffix(" days")
        self.stair_track_spin.setValue(int(s.stair_track_days))
        self.stair_track_spin.setToolTip(track_tip)
        track_days_label = QLabel("Days")
        track_days_label.setToolTip(track_tip)
        self.stair_track_spin.spin_title_label = track_days_label
        track_line = QHBoxLayout()
        track_line.addSpacing(20)
        track_line.addWidget(spin_slider_inline(track_days_label, self.stair_track_spin,
                                                SpinSlider(self.stair_track_spin, live=False),
                                                indent=20))
        track_line.addStretch(1)
        stair_layout.addLayout(track_line)
        self.stair_track_spin.valueChanged.connect(self._on_clockface_stair)
        self.stair_length_check = QCheckBox("Color sleeps by length")
        self.stair_length_check.setChecked(bool(s.stair_color_by_length))
        self.stair_length_check.setToolTip(
            "On: sleeps shorter than Short, between, and longer than Long each get their "
            "own color. Off: all in the Sleep color. Shared by all themes.")
        self.stair_length_check.toggled.connect(self._on_clockface_stair)
        stair_layout.addWidget(self.stair_length_check)
        mode_tip = ("What the Middle color is centered on. Fixed limits: Short under / Long "
                    "over. Mean sleep length, Median sleep length, Mean time asleep (short "
                    "wakes left out): that statistic of the sleeps shown in the plot (as in the "
                    "Statistics panel, for the plot's data range), plus and minus the Margin; "
                    "shorter = Short, longer = Long. Shared by all themes.")
        self.stair_mode_combo = QComboBox()
        for value, label in STAIR_MIDDLE_MODES.items():
            self.stair_mode_combo.addItem(label, value)
        self.stair_mode_combo.setCurrentIndex(
            max(self.stair_mode_combo.findData(s.stair_middle_mode), 0))
        self.stair_mode_combo.setToolTip(mode_tip)
        self.stair_mode_combo.currentIndexChanged.connect(self._on_clockface_stair)
        mode_label = QLabel("Middle color")
        mode_label.setToolTip(mode_tip)
        self.stair_mode_label = mode_label
        line = QHBoxLayout()
        line.addSpacing(20)
        line.addWidget(titled_row(mode_label, self.stair_mode_combo, indent=20))
        line.addStretch(1)
        stair_layout.addLayout(line)
        self.stair_spins: dict[str, SliderDoubleSpinBox] = {}
        for key, title, tip in (
                ("stair_short_hours", "Short under",
                 "Fixed limits: sleeps shorter than this get the Short color."),
                ("stair_long_hours", "Long over",
                 "Fixed limits: sleeps longer than this get the Long color; in between: the "
                 "Middle color."),
                ("stair_middle_margin_hours", "Margin \u00b1",
                 "Middle color centered on a statistic: sleeps within this much of it get "
                 "the Middle color.")):
            spin = SliderDoubleSpinBox()
            spin.setRange(0.0 if key == "stair_middle_margin_hours" else 0.5, 24.0)
            spin.setSingleStep(0.25)
            spin.setDecimals(2)
            spin.setSuffix(" h")
            spin.setValue(float(getattr(s, key)))
            spin.setToolTip(tip + " Shared by all themes.")
            label = QLabel(title)
            label.setToolTip(spin.toolTip())
            spin.spin_title_label = label
            line = QHBoxLayout()
            line.addSpacing(40)
            line.addWidget(titled_row(label, spin, indent=40))
            line.addStretch(1)
            stair_layout.addLayout(line)
            spin.valueChanged.connect(self._on_clockface_stair)
            self.stair_spins[key] = spin
        lines_tip = ("The midnight lines are thinned (every 2nd, then every 4th, 8th...) "
                     "while they would stand closer together than this (zoomed far out, or a "
                     "long log in a PDF), so they don't cover the sleeps. 0 = every line. "
                     "Shared by all themes.")
        self.stair_line_spin = SliderSpinBox()
        self.stair_line_spin.setRange(0, 50)
        self.stair_line_spin.setSuffix(" px")
        self.stair_line_spin.setValue(int(s.stair_line_min_px))
        self.stair_line_spin.setToolTip(lines_tip)
        lines_label = QLabel("Lines at least")
        lines_label.setToolTip(lines_tip)
        line = QHBoxLayout()
        line.addWidget(spin_slider_inline(lines_label, self.stair_line_spin,
                                          SpinSlider(self.stair_line_spin, live=False)))
        line.addStretch(1)
        self.stair_line_spin.valueChanged.connect(self._on_clockface_stair)
        self._color_row(stair_layout, "Length colors",
                        [("Short", "plot.stair_short"), ("Middle", "plot.stair_mid"),
                         ("Long", "plot.stair_long")],
                        "Date-crossing chart: sleeps by length (Color sleeps by length).")
        self._color_row(stair_layout, "Midnight lines", [(None, "plot.stair_midnight")],
                        "Date-crossing chart: the vertical line at each column's midnight.")
        stair_layout.addLayout(line)
        self._sync_stair_enabled()
        stair_layout.addWidget(italic_note(
            "One row per main sleep, one column per 24 h day. Each sleep's middle moves "
            "on by the drift (day length - 24 h), the days counted as the Statistics' "
            "Cycle mean counts them (Non-24 days limits): over 24 h the rows step right past "
            "midnight, under 24 h left, 24 h stays in its column. Naps go on the first row whose "
            "dates include them. Wheel zooms both ways, drag selects a rectangle."))

        pg_group = QGroupBox("")
        pg_layout = QVBoxLayout(pg_group)
        pg_tip = ("How the Periodogram plot measures how strongly the log repeats with each "
                  "period. Lomb-Scargle: fits a sine wave per period; handles gaps, smooth "
                  "curve, dashed line = 5% false-alarm level. Chi-square (Sokolove-Bushell, "
                  "common in sleep and circadian research): folds the log at each period in "
                  "5-minute steps, dashed curve = 5% level. Shared by all themes.")
        self.pg_combo = QComboBox()
        for value, label in PERIODOGRAM_METHODS.items():
            self.pg_combo.addItem(label, value)
        self.pg_combo.setCurrentIndex(max(self.pg_combo.findData(s.periodogram_method), 0))
        self.pg_combo.setToolTip(pg_tip)
        self.pg_combo.currentIndexChanged.connect(self._on_periodogram)
        self._titled_line(pg_layout, "Method", pg_tip, self.pg_combo)
        self.pg_spins: dict[str, SliderSpinBox] = {}
        for key, title, tip in (
                ("periodogram_min_hours", "Shortest period",
                 "The shortest period the periodogram tries (left end of its x axis)."),
                ("periodogram_max_hours", "Longest period",
                 "The longest period the periodogram tries (right end of its x axis).")):
            spin = SliderSpinBox()
            spin.setRange(4, 96)
            spin.setSuffix(" h")
            spin.setValue(int(getattr(s, key)))
            spin.setToolTip(tip + " Shared by all themes.")
            label = QLabel(title)
            label.setToolTip(spin.toolTip())
            line = QHBoxLayout()
            line.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False)))
            line.addStretch(1)
            pg_layout.addLayout(line)
            spin.valueChanged.connect(self._on_periodogram)
            self.pg_spins[key] = spin
        self._color_row(pg_layout, "Curve color", [(None, "plot.periodogram")],
                        "The periodogram's power curve.")
        pg_layout.addWidget(italic_note(
            "The peak is the measured day length; gaps (see Non-24 days) are left out."))

        circ_group = QGroupBox("")
        circ_layout = QVBoxLayout(circ_group)
        self._color_row(circ_layout, "Breakeven line", [(None, "plot.breakeven")],
                        "Circadian plot: the line where hours awake + sleep length = the day "
                        "length (solid: 24 h; dashed: the measured day length of the data "
                        "shown). Where the mean sleep length line crosses it is the balanced "
                        "cycle.")
        model_group = QGroupBox("")
        model_layout = QVBoxLayout(model_group)
        self._color_row(model_layout, "Lines",
                        [("Sleep pressure", "plot.pressure"), ("Thresholds", "plot.threshold")],
                        "Two-process model plot: the sleep pressure curve and the two thresholds "
                        "the body clock moves (sleep starts at the upper, ends at the lower).")
        model_layout.addWidget(italic_note(
            "Two-process model (Borbely): sleep pressure rises while awake and falls while "
            "asleep; the body clock raises and lowers the thresholds. Fitted to the data shown; "
            "also a projection method (Chart → Trend line and prediction)."))
        circ_layout.addWidget(italic_note(
            "Circadian plot: each sleep's length against the hours awake before it, with the "
            "mean length and the share of sleeps started per hour awake (after SuperMemo's "
            "SleepChart). Line colors and styles: Average and trend lines."))


        handling_frame, _ = frame_with_flow(grid.block("Naps", naps_group, "half"),
                                            grid.block("Short wakes", merge_group, "half"),
                                            grid.block("Marked sleeps", marked_group, "half"),
                                            grid.block("Non-24 days", n24_group, "half"))
        # Above the Chart section (built after it, as it shares this code).
        layout.insertWidget(layout.indexOf(chart_section),
                            section("Sleep / wake handling", handling_frame))

        # General settings: the plot grid, legends / hover info and the
        # crosshair as Level 3 blocks of one Level 2 block.
        general_group = QGroupBox("")
        general_layout = QVBoxLayout(general_group)
        general_layout.addWidget(subgroup_block("Plots", plot_grid_group, space_above=False))
        general_layout.addWidget(subgroup_block("Plot legends and hover info", legend_group))
        general_layout.addWidget(subgroup_block("Crosshair", xh_group))
        analysis_blocks = [grid.block("General settings", general_group, "half"),
                           grid.block("Periodogram", pg_group, "half"),
                           grid.block("Phase shift", phase_group, "half"),
                           grid.block("Rose / circle plots", clockface_group, "half"),
                           grid.block("Date-crossing chart", stair_group, "half"),
                           grid.block("Circadian plot", circ_group, "half"),
                           grid.block("Two-process model", model_group, "half"),
                           grid.block("Average and trend lines", lines_group, "half"),
                           grid.block("Histograms", hist_group, "half"),
                           grid.block("Scatter points", points_group, "half"),
                           grid.block("Mouse", mouse_group, "half")]
        if any(r.in_use for r in COLOR_TABLES.get("Plots", ())):
            analysis_blocks.append(grid.block("Colors", self._color_block("Plots"), "half"))
        analysis_frame, _ = frame_with_flow(*analysis_blocks)
        layout.addWidget(section("Graphs", analysis_frame))
        busy_tick()  # startup splash: bar, Cancel


        # ---- further color tables, once in use ----
        for title, rows in COLOR_TABLES.items():
            if title in ("Chart", "GUI", "Buttons", "Drop-down lists", "Plots") or not any(r.in_use for r in rows):
                continue
            frame, _ = frame_with_flow(grid.block("Colors", self._color_block(title), "half"))
            layout.addWidget(section(title, frame))
            busy_tick()  # startup splash: bar, Cancel

        layout.addStretch(1)
        grid.apply(page)
        # Drop-down lists with colors of their own (GUI -> Drop-down list colors).
        for combo in (self.recording_block.iana_combo, self.recording_block.dst_combo,
                      self.display_block.iana_combo, self.display_block.dst_combo,
                      self.row_stats_combo, self.tau_tick_combo, self.proj_combo,
                      self.moon_combo, self.phase_line_combo, self.stair_track_combo,
                      self.stair_mode_combo, self.pg_combo, self.date_format_combo,
                      self.records_date_combo):
            color_combo(combo, "settings")  # one shared row for this tab
        align_spin_sliders(page)
        self.scroll.setWidget(page)
        outer.addWidget(self.scroll, stretch=1)

        # ---- Save / Load / Reload Defaults, always visible ----
        bar = QHBoxLayout()
        bar.setContentsMargins(12, 6, 12, 8)
        save_btn = QPushButton("Save Settings")
        save_btn.setToolTip(f"Save every setting to {SETTINGS_PATH.name} in the program folder.")
        save_btn.clicked.connect(self.save_settings)
        load_btn = QPushButton("Load Settings")
        load_btn.setToolTip(
            f"Read the settings back from {SETTINGS_PATH.name}. Undoes changes made since the last save.")
        load_btn.clicked.connect(self.load_settings)
        reset_btn = QPushButton("Reload Defaults")
        reset_btn.setToolTip(
            "Put the active theme's look (colors, row height, opacity, fade) back to the "
            "shipped defaults. "
            "Time zones and other themes are left alone. Not saved until Save Settings.")
        reset_btn.clicked.connect(self.reload_defaults)
        for b in (save_btn, load_btn, reset_btn):
            bar.addWidget(b)
        # Own colors (GUI -> Button colors), see MainWindow.apply_button_colors().
        for b, name in ((save_btn, "save"), (load_btn, "load"), (reset_btn, "defaults")):
            color_button(b, name, self.window.theme["ui"])
        # True while there are changes not written by Save Settings (asked
        # about on close, see MainWindow.closeEvent).
        self.dirty = False
        # The status line sits right of the buttons, not on a line of its own.
        self.status_label = QLabel("")
        self.status_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.status_label.setContentsMargins(10, 0, 0, 0)
        bar.addWidget(self.status_label, stretch=1)
        outer.addLayout(bar)

    def apply_button_colors(self):
        """(Kept for callers: every button with own colors is colored by
        MainWindow.apply_button_colors.)"""
        self.window.apply_button_colors()

    # ---------- building helpers ----------

    def _look_spin(self, layout, key: str, label: str, lo: int, hi: int, suffix: str,
                   tooltip: str, handler, live: bool = True) -> SliderSpinBox:
        """A per-theme look value (settings_manager.BUILTIN_LOOK `key`) as
        label + spin box + slider on one line of `layout`. `handler(value)`
        runs on every change; sync_from_settings() keeps it up to date."""
        spin = SliderSpinBox()
        spin.setRange(lo, hi)
        spin.setSuffix(suffix)
        spin.setValue(int(self.window.settings.look_value(key)))
        spin.setToolTip(tooltip)
        slider = SpinSlider(spin, live=live)
        title = QLabel(label)
        title.setToolTip(tooltip)
        line = QHBoxLayout()
        line.addWidget(spin_slider_inline(title, spin, slider))
        line.addStretch(1)
        layout.addLayout(line)
        spin.valueChanged.connect(handler)
        self.look_spins[key] = spin
        return spin

    def _look_double(self, key: str, lo: float, hi: float, step: float, suffix: str,
                     tooltip: str, handler=None) -> SliderDoubleSpinBox:
        """A per-theme decimal look value as a spin box (no slider: it shares
        its row with other controls)."""
        spin = SliderDoubleSpinBox()
        spin.setRange(lo, hi)
        spin.setSingleStep(step)
        spin.setDecimals(1)
        spin.setSuffix(suffix)
        spin.setValue(float(self.window.settings.look_value(key)))
        spin.setToolTip(tooltip)
        spin.valueChanged.connect(handler or self._on_plot_look)
        self.look_doubles[key] = spin
        return spin

    def _look_combo(self, key: str, options: list[tuple[str, str]], tooltip: str,
                    handler=None) -> QComboBox:
        """A per-theme look value as a combo box of (value, label) options."""
        combo = QComboBox()
        for value, label in options:
            combo.addItem(label, value)
        index = combo.findData(self.window.settings.look_value(key))
        combo.setCurrentIndex(max(index, 0))
        combo.setToolTip(tooltip)
        color_combo(combo, "settings")  # GUI -> Drop-down list colors, shared
        combo.currentIndexChanged.connect(handler or self._on_plot_look)
        self.look_combos[key] = combo
        return combo

    def _swatch(self, dotted: str, title: str, tooltip: str, height: int | None = None) -> ColorSwatch:
        """A color swatch for theme color `dotted`, set inside a block (see
        themes.INLINE_COLORS); per theme like the color tables."""
        swatch = ColorSwatch(lambda d=dotted: self.window.settings_color(d),
                             lambda value, d=dotted: self._on_color(d, value), title,
                             height=height)
        swatch.setToolTip(tooltip + " Per theme.")
        self.inline_swatches.append(swatch)
        return swatch

    def _color_row(self, layout, title: str, parts: list[tuple[str | None, str]], tooltip: str):
        """A line of `layout`: the title (in the spin box title column) and a
        swatch per (small label or None, "group.key") part."""
        label = QLabel(title)
        label.setToolTip(tooltip + " Per theme.")
        items: list = []
        for i, (sub, dotted) in enumerate(parts):
            if i:
                items.append(8)
            if sub:
                items.append(sub)
            items.append(self._swatch(dotted, f"{title}: {sub}" if sub and not sub.startswith("!") else title,
                                     tooltip))
        line = QHBoxLayout()
        line.addWidget(titled_row(label, *items))
        line.addStretch(1)
        layout.addLayout(line)

    def _titled_line(self, layout, title: str, tooltip: str, *items, fill: bool = False):
        """A line of `layout`: a title in the spin box title column, then
        `items` (combo boxes, swatches, small labels). fill: the last item
        (a _short_slider) stretches to the end of the line."""
        label = QLabel(title)
        label.setToolTip(tooltip)
        line = QHBoxLayout()
        line.addWidget(titled_row(label, *items))
        if not fill:
            line.addStretch(1)
        layout.addLayout(line)

    def _color_block(self, title: str) -> QGroupBox:
        """A block holding the color table COLOR_TABLES[title]."""
        group = QGroupBox("")
        group_layout = QVBoxLayout(group)
        table = ColorTable(COLOR_TABLES[title], self.window.settings_color, self._on_color)
        group_layout.addWidget(table)
        self.color_tables.append(table)
        return group

    # ---------- live changes ----------

    def _changed(self):
        self.dirty = True
        self.status_label.setText("Changed (not saved yet).")

    def _on_theme(self, name: str):
        self.window.settings.theme = name
        # The new theme's look: show its values, then apply.
        self._sync_look_widgets()
        self.window.apply_theme()
        self.window.chart_tab.refresh()
        self._changed()

    def _sync_tau_widgets(self):
        """Show the normalized chart options of window.settings (no handlers)."""
        s = self.window.settings
        widgets = (self.tau_tick_combo, self.tau_anchor_log, self.tau_anchor_date_radio,
                   self.tau_anchor_date_edit, self.tau_anchor_time_edit)
        for w in widgets:
            w.blockSignals(True)
        self.tau_tick_combo.setCurrentIndex(max(self.tau_tick_combo.findData(s.tau_tick_style), 0))
        by_date = s.tau_anchor == "date"
        (self.tau_anchor_date_radio if by_date else self.tau_anchor_log).setChecked(True)
        when = QDate.fromString(s.tau_anchor_date or "", "yyyy-MM-dd")
        if not when.isValid():
            log = self.window.log
            first = log.timestamps[0] if log.timestamps else None
            when = QDate(first.year, first.month, first.day) if first else QDate.currentDate()
        self.tau_anchor_date_edit.setDate(when)
        at = QTime.fromString(s.tau_anchor_time or "00:00", "HH:mm")
        self.tau_anchor_time_edit.setTime(at if at.isValid() else QTime(0, 0))
        self.tau_anchor_date_edit.setEnabled(by_date)
        self.tau_anchor_time_edit.setEnabled(by_date)
        for w in widgets:
            w.blockSignals(False)

    def _on_tau_options(self, *_):
        s = self.window.settings
        s.tau_tick_style = self.tau_tick_combo.currentData()
        s.tau_anchor = "date" if self.tau_anchor_date_radio.isChecked() else "log_start"
        s.tau_anchor_date = self.tau_anchor_date_edit.date().toString("yyyy-MM-dd")
        s.tau_anchor_time = self.tau_anchor_time_edit.time().toString("HH:mm")
        self.tau_anchor_date_edit.setEnabled(s.tau_anchor == "date")
        self.tau_anchor_time_edit.setEnabled(s.tau_anchor == "date")
        self.window.chart_tab.refresh()
        self._changed()

    def on_tau_anchor_set(self):
        """The chart's right-click menu set the anchor: show it, mark unsaved."""
        self._sync_tau_widgets()
        self._changed()

    def _on_scrollbar_look(self, *_):
        s = self.window.settings
        for key in ("scrollbar_handle_opacity_pct", "scrollbar_track_opacity_pct",
                    "scrollbar_marker_luma"):
            s.set_look_value(key, int(self.look_spins[key].value()))
        s.set_look_value("scrollbar_handle_style", self.scrollbar_style_combo.currentData())
        self.window.apply_scrollbars()
        self._changed()

    def _on_save_positions(self, checked: bool):
        self.window.settings.save_view_positions = bool(checked)
        self._changed()

    def _on_chart_font(self, value: int):
        self.window.settings.set_look_value("chart_font_pt", int(value))
        self.window.chart_tab.canvas.font_pt = float(value)
        self.window.chart_tab.refresh()
        self._changed()

    def _on_row_height(self, value: int):
        self.window.settings.row_height_px = value
        self.window.chart_tab.refresh()
        self._changed()

    def _on_selection_opacity(self, *_):
        """Selection, crosshair label or DST tint opacity (all chart-only)."""
        s = self.window.settings
        for key in ("selection_opacity_pct", "crosshair_label_opacity_pct", "dst_tint_opacity_pct"):
            s.set_look_value(key, int(self.look_spins[key].value()))
        self.window.apply_chart_colors()
        self._changed()

    def _on_disabled_fade(self, value: int):
        self.window.settings.set_look_value("disabled_fade_pct", int(value))
        self.window.apply_theme()
        self._refresh_color_tables()
        self._changed()

    def _on_color(self, dotted: str, value: str):
        self.window.settings.set_color(dotted, value)
        if dotted.startswith("chart."):
            self.window.apply_chart_colors()  # no need to restyle the GUI
        elif dotted.startswith("plot."):
            self.window.apply_plot_colors()
        else:
            self.window.apply_theme()
        self._refresh_color_tables()
        self._changed()

    def _on_crosshair_local(self, checked: bool):
        self.window.settings.crosshair_local_time = bool(checked)
        self.window.chart_tab.canvas.show_local_time = bool(checked)
        self._changed()

    def _on_plot_look(self, *_):
        """Any per-theme analysis plot look value (lines, bins, points)."""
        s = self.window.settings
        for key in ("hist_bin_minutes", "hist_front_opacity_pct", "legend_opacity_pct",
                    "hover_tint_pct", "plot_title_pt", "plot_tick_pt", "scatter_size",
                    "scatter_opacity_pct", "moon_wave_pct"):
            s.set_look_value(key, int(self.look_spins[key].value()))
        for key, spin in self.look_doubles.items():
            s.set_look_value(key, float(spin.value()))
        for key, combo in self.look_combos.items():
            s.set_look_value(key, combo.currentData())
        self.front_opacity_spin.setEnabled(s.look_value("hist_overlap") == "front")
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_drag_tolerance(self, value: int):
        self.window.settings.right_drag_tolerance_px = int(value)
        self._changed()

    def _sync_ma_enabled(self):
        on = self.ma_check.isChecked()
        self.ma_spin.setEnabled(on)
        self.ma_title.setEnabled(on)
        trend = getattr(self, "plot_trend_check", None)
        lines = on or (trend is not None and trend.isChecked())
        for widget in getattr(self, "ma_line_widgets", ()):
            widget.setEnabled(lines)

    def _on_moon_show(self, on: bool):
        """Drives the Chart tab's Moon phases box (it saves and redraws)."""
        check = self.window.chart_tab.moon_check
        if check.isChecked() != on:
            check.setChecked(on)

    def sync_moon_show(self):
        self.moon_show_check.blockSignals(True)
        self.moon_show_check.setChecked(bool(self.window.settings.chart_moon))
        self.moon_show_check.blockSignals(False)
        self._sync_moon_enabled()

    def _on_moon_icons(self, on: bool):
        self.window.settings.plot_moon_icons = bool(on)
        self._sync_moon_enabled()
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_moon_wave_fixed(self, on: bool):
        self.window.settings.moon_wave_fixed = bool(on)
        self.window.analysis_tab.refresh()
        self._changed()

    def _sync_moon_enabled(self):
        on = self.moon_show_check.isChecked() or self.moon_icons_check.isChecked()
        for widget in getattr(self, "_moon_dependents", ()):
            widget.setEnabled(on)

    def _on_moon_view(self, key: str):
        self.window.settings.moon_view = key
        self.window.chart_tab.refresh()
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_records_date_format(self, *_):
        self.window.settings.records_date_format = self.records_date_combo.currentData()
        self._changed()  # used on the next Open / Import

    def _on_date_format(self, *_):
        self.window.settings.date_format = self.date_format_combo.currentData()
        self.window.apply_date_format()
        self._changed()

    def _on_moon_markers(self, *_):
        self.window.settings.moon_markers = self.moon_combo.currentData()
        self.window.chart_tab.refresh()
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_trend_options(self, *_):
        s = self.window.settings
        s.trend_fit_days = int(self.trend_spins["trend_fit_days"].value())
        s.predict_days = int(self.trend_spins["predict_days"].value())
        s.trend_fit_selection = self.trend_sel_check.isChecked()
        s.projection_half_life_days = int(self.trend_spins["projection_half_life_days"].value())
        s.backtest_onsets = int(self.trend_spins["backtest_onsets"].value())
        s.fourier_terms = int(self.trend_spins["fourier_terms"].value())
        s.fourier_keep_day = self.fourier_day_check.isChecked()
        s.projection_use_naps = self.proj_naps_check.isChecked()
        s.projection_use_brief = self.proj_brief_check.isChecked()
        s.prediction_style = self.pred_style_combo.currentData()
        s.prediction_uncertainty = self.unc_combo.currentData()
        s.uncertainty_samples = int(self.trend_spins["uncertainty_samples"].value())
        s.uncertainty_origins = int(self.trend_spins["uncertainty_origins"].value())
        s.uncertainty_span_days = int(self.trend_spins["uncertainty_span_days"].value())
        s.prediction_hide_pct = int(self.trend_spins["prediction_hide_pct"].value())
        s.prediction_contrast = float(self.contrast_spin.value())
        if hasattr(self.window.chart_tab, "sync_prediction_copies"):
            self.window.chart_tab.sync_prediction_copies()
        self._sync_uncertainty_enabled()
        self.window.chart_tab.refresh()
        self._changed()

    def _sync_uncertainty_enabled(self):
        bt = self.unc_combo.currentData() == "backtest"
        for key in ("uncertainty_origins", "uncertainty_span_days"):
            spin = self.trend_spins.get(key)
            if spin is not None:
                spin.setEnabled(bt)
        fuzzy = self.pred_style_combo.currentData() != "sharp"
        for widget in (self.trend_spins.get("prediction_hide_pct"),
                       getattr(self, "contrast_spin", None)):
            if widget is not None:
                widget.setEnabled(fuzzy)

    def _on_window_show(self, on: bool):
        """Drives the Chart tab's Awake window box (it saves and redraws)."""
        self._sync_window_enabled()
        check = self.window.chart_tab.window_check
        if check.isChecked() != on:
            check.setChecked(on)

    def sync_window_show(self):
        self.window_show_check.blockSignals(True)
        self.window_show_check.setChecked(bool(self.window.settings.chart_awake_window))
        self.window_show_check.blockSignals(False)
        self._sync_window_enabled()

    def _sync_window_enabled(self):
        on = self.window_show_check.isChecked()
        for w in getattr(self, "_window_dependents", []):
            w.setEnabled(on)

    def _on_window_options(self, *_):
        s = self.window.settings
        s.awake_window_from = self.window_from_edit.time().toString("HH:mm")
        s.awake_window_to = self.window_to_edit.time().toString("HH:mm")
        s.awake_window_days = [b.isChecked() for b in self.window_day_checks]
        s.awake_window_share_pct = int(self.window_share_spin.value())
        s.awake_window_selection = self.window_sel_check.isChecked()
        self.window.chart_tab.refresh()
        self._changed()

    def _on_trend_look(self, *_):
        s = self.window.settings
        s.set_look_value("trend_line_style", self.look_combos["trend_line_style"].currentData())
        s.set_look_value("trend_line_width_px", float(self.look_doubles["trend_line_width_px"].value()))
        s.set_look_value("prediction_opacity_pct", int(self.look_spins["prediction_opacity_pct"].value()))
        s.set_look_value("awake_window_opacity_pct",
                         int(self.look_spins["awake_window_opacity_pct"].value()))
        self.window.chart_tab.refresh()
        self._changed()

    def _on_pdf_settings(self, *_):
        s = self.window.settings
        for key, spin in self.pdf_spins.items():
            value = spin.value()
            setattr(s, key, float(value) if isinstance(value, float) else int(value))
        self._changed()

    def _sync_n24_enabled(self):
        for spin in self.n24_spins.values():
            spin.setEnabled(self.n24_enable_check.isChecked())  # the slider follows

    def _on_n24_limits(self, *_):
        s = self.window.settings
        s.n24_limits_enabled = self.n24_enable_check.isChecked()
        self._sync_n24_enabled()
        s.n24_min_hours = int(self.n24_spins["n24_min_hours"].value())
        s.n24_max_hours = int(self.n24_spins["n24_max_hours"].value())
        self.window.analysis_tab.refresh()
        self.window.chart_tab.refresh()  # the trend line uses the same day limits
        self.window.chart_tab.refresh_stats()  # so do Cycle: mean and Day length
        self._changed()

    def _sync_projection_enabled(self):
        method = self.window.settings.projection_method
        for key, on in (("projection_half_life_days", method == "weighted"),
                        ("fourier_terms", method == "fourier")):
            self.trend_spins[key].setEnabled(on)
            self.trend_spins[key].spin_title_label.setEnabled(on)
        if hasattr(self, "fourier_day_check"):
            self.fourier_day_check.setEnabled(method == "fourier")

    def _on_phase_swap(self, on: bool):
        self.window.settings.phase_swap_wake = bool(on)
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_phase_guides(self, *_):
        s = self.window.settings
        s.phase_guides = bool(self.phase_guide_check.isChecked())
        for key, spin in self.phase_guide_spins.items():
            setattr(s, key, int(spin.value()))
        self._sync_phase_guides_enabled()
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_clockface_stair(self, *_):
        s = self.window.settings
        s.circ_bin_minutes = int(self.circ_bin_spin.value())
        s.moon_rose_bins = int(self.moon_bins_spin.value())
        s.stair_oldest_top = bool(self.stair_top_check.isChecked())
        s.stair_color_by_length = bool(self.stair_length_check.isChecked())
        s.stair_middle_mode = str(self.stair_mode_combo.currentData())
        s.stair_line_min_px = int(self.stair_line_spin.value())
        s.stair_track = str(self.stair_track_combo.currentData())
        s.stair_track_days = int(self.stair_track_spin.value())
        for key, spin in self.stair_spins.items():
            setattr(s, key, float(spin.value()))
        self._sync_stair_enabled()
        self.window.analysis_tab.refresh()
        self._changed()

    def _sync_stair_enabled(self):
        smooth = self.stair_track_combo.currentData() in ("mean", "median", "ema",
                                                          "periodogram")
        self.stair_track_spin.setEnabled(smooth)
        self.stair_track_spin.spin_title_label.setEnabled(smooth)
        on = self.stair_length_check.isChecked()
        fixed = self.stair_mode_combo.currentData() == "fixed"
        self.stair_mode_combo.setEnabled(on)
        self.stair_mode_label.setEnabled(on)
        for key, spin in self.stair_spins.items():
            use = on and (fixed != (key == "stair_middle_margin_hours"))
            spin.setEnabled(use)
            spin.spin_title_label.setEnabled(use)

    def _sync_phase_guides_enabled(self):
        on = self.phase_guide_check.isChecked()
        for spin in self.phase_guide_spins.values():
            spin.setEnabled(on)
            if hasattr(spin, "spin_title_label"):
                spin.spin_title_label.setEnabled(on)

    def _on_row_stats(self, *_):
        self.window.settings.chart_row_stats = str(self.row_stats_combo.currentData())
        self.window.chart_tab.refresh()
        self._changed()

    def _on_phase_line(self, *_):
        self.window.settings.phase_line = str(self.phase_line_combo.currentData())
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_periodogram(self, *_):
        s = self.window.settings
        s.periodogram_method = self.pg_combo.currentData()
        s.periodogram_min_hours = int(self.pg_spins["periodogram_min_hours"].value())
        s.periodogram_max_hours = int(self.pg_spins["periodogram_max_hours"].value())
        self.window.analysis_tab.refresh()
        self._changed()

    def _on_moving_average(self, *_):
        s = self.window.settings
        s.moving_average_days = int(self.ma_spin.value())
        self._sync_ma_enabled()
        self.window.analysis_tab.refresh()
        self._changed()

    def _sync_nap_enabled(self):
        # The limit stays usable with Ignore naps off: the nap rows of the
        # Statistics and the Graphs' nap kinds use it either way.
        self.naps_to_sleep_check.setEnabled(self.ignore_naps_check.isChecked())

    def _sync_merge_enabled(self):
        # The limit stays usable with Ignore short wakes off (Statistics'
        # short wake rows use it either way).
        self.brief_to_wake_check.setEnabled(self.merge_check.isChecked())

    def _on_merge(self, *_):
        s = self.window.settings
        s.merge_wakes = self.merge_check.isChecked()
        s.merge_max_minutes = int(self.merge_spin.value())
        s.brief_to_wake = self.brief_to_wake_check.isChecked()
        self._sync_merge_enabled()
        self.window.apply_analysis_options()
        self.window.save_load_tab.sync_export_options()
        self.window.chart_tab.sync_analysis_options()
        self._changed()

    def _on_legends(self, on: bool):
        """Same as the Graphs tab's Plot legends checkbox (kept in step)."""
        check = self.window.analysis_tab.legend_check
        if check.isChecked() != bool(on):
            check.setChecked(bool(on))  # its handler saves, refreshes and syncs back

    def _on_plot_crosshair(self, on: bool):
        """Same as the Graphs tab's Crosshair checkbox (kept in step)."""
        check = self.window.analysis_tab.crosshair_check
        if check.isChecked() != bool(on):
            check.setChecked(bool(on))  # its handler saves and syncs back

    def sync_plot_crosshair(self):
        self.plot_crosshair_check.blockSignals(True)
        self.plot_crosshair_check.setChecked(bool(self.window.settings.plot_crosshair))
        self.plot_crosshair_check.blockSignals(False)

    def sync_legends(self):
        self.legends_check.blockSignals(True)
        self.legends_check.setChecked(bool(self.window.settings.plot_legends))
        self.legends_check.blockSignals(False)

    def _on_marked(self, *_):
        s = self.window.settings
        s.fit_skip_marked = self.fit_marked_check.isChecked()
        s.plot_skip_marked = self.plot_marked_check.isChecked()
        self.window.apply_analysis_options()
        self._changed()

    def _on_naps(self, *_):
        s = self.window.settings
        s.ignore_naps = self.ignore_naps_check.isChecked()
        s.nap_max_minutes = int(self.nap_spin.value())
        s.naps_to_sleep = self.naps_to_sleep_check.isChecked()
        self._sync_nap_enabled()
        self.window.apply_analysis_options()
        self.window.save_load_tab.sync_export_options()
        self.window.chart_tab.sync_analysis_options()
        self._changed()

    def _on_plot_grid(self, *_):
        s = self.window.settings
        for key, spin in self.grid_spins.items():
            setattr(s, key, int(spin.value()))
        self.window.analysis_tab.rebuild_grid()
        self._changed()

    def _refresh_color_tables(self):
        for table in self.color_tables:
            table.refresh()
        for swatch in self.inline_swatches:
            swatch.update()

    def _on_time_zones(self):
        s = self.window.settings
        s.set_recording_tz(self.recording_block.get_settings())
        s.set_display_tz(self.display_block.get_settings())
        self.window.apply_time_zones()
        self._changed()

    # ---------- widgets <- settings ----------

    def _sync_look_widgets(self):
        """Show the active theme's look: its spin boxes and color tables."""
        s = self.window.settings
        for key, spin in self.look_spins.items():
            spin.blockSignals(True)
            spin.setValue(int(s.look_value(key)))  # the slider follows (SliderSpinBox)
            spin.blockSignals(False)
        for key, spin in self.look_doubles.items():
            spin.blockSignals(True)
            spin.setValue(float(s.look_value(key)))
            spin.blockSignals(False)
        for key, combo in self.look_combos.items():
            combo.blockSignals(True)
            combo.setCurrentIndex(max(combo.findData(s.look_value(key)), 0))
            combo.blockSignals(False)
        self.front_opacity_spin.setEnabled(s.look_value("hist_overlap") == "front")
        self._refresh_color_tables()

    def sync_from_settings(self):
        """Show every value of window.settings, without triggering handlers."""
        s = self.window.settings
        radio = self.theme_radios.get(s.theme)
        if radio is not None:
            radio.blockSignals(True)
            radio.setChecked(True)
            radio.blockSignals(False)
        self.recording_block.set_settings(s.recording_tz())
        self.display_block.set_settings(s.display_tz())
        for widget, value in ((self.link_x_check, bool(s.link_x_axes)),
                              (self.positions_check, bool(s.save_view_positions))):
            widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(False)
        self.drag_tol_spin.blockSignals(True)
        self.drag_tol_spin.setValue(int(s.right_drag_tolerance_px))
        self.drag_tol_spin.blockSignals(False)
        self.row_stats_combo.blockSignals(True)
        self.row_stats_combo.setCurrentIndex(max(self.row_stats_combo.findData(s.chart_row_stats), 0))
        self.row_stats_combo.blockSignals(False)
        self.phase_line_combo.blockSignals(True)
        self.phase_line_combo.setCurrentIndex(max(self.phase_line_combo.findData(s.phase_line), 0))
        self.phase_line_combo.blockSignals(False)
        for key, spin in self.phase_guide_spins.items():
            spin.blockSignals(True)
            spin.setValue(int(getattr(s, key)))
            spin.blockSignals(False)
        for widget, value in ((self.circ_bin_spin, int(s.circ_bin_minutes)),
                              (self.moon_bins_spin, int(s.moon_rose_bins)),
                              (self.stair_line_spin, int(s.stair_line_min_px)),
                              (self.stair_track_spin, int(s.stair_track_days))):
            widget.blockSignals(True)
            widget.setValue(value)
            widget.blockSignals(False)
        self.stair_track_combo.blockSignals(True)
        self.stair_track_combo.setCurrentIndex(
            max(self.stair_track_combo.findData(s.stair_track), 0))
        self.stair_track_combo.blockSignals(False)
        self.stair_mode_combo.blockSignals(True)
        self.stair_mode_combo.setCurrentIndex(
            max(self.stair_mode_combo.findData(s.stair_middle_mode), 0))
        self.stair_mode_combo.blockSignals(False)
        for key, spin in self.stair_spins.items():
            spin.blockSignals(True)
            spin.setValue(float(getattr(s, key)))
            spin.blockSignals(False)
        for box, on in ((self.stair_top_check, s.stair_oldest_top),
                        (self.stair_length_check, s.stair_color_by_length),
                        (self.phase_guide_check, s.phase_guides),
                        (self.phase_swap_check, s.phase_swap_wake),
                        (self.ma_check, s.moving_average_enabled),
                         (self.plot_trend_check, s.plot_trend_lines),
                         (self.window.analysis_tab.ma_check, s.moving_average_enabled),
                         (self.window.analysis_tab.trend_check, s.plot_trend_lines)):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        self.ma_spin.blockSignals(True)
        self.ma_spin.setValue(int(s.moving_average_days))
        self.ma_spin.blockSignals(False)
        self._sync_ma_enabled()
        self._sync_tau_widgets()
        self._sync_phase_guides_enabled()
        self._sync_stair_enabled()
        self.pg_combo.blockSignals(True)
        self.pg_combo.setCurrentIndex(max(self.pg_combo.findData(s.periodogram_method), 0))
        self.pg_combo.blockSignals(False)
        for key, spin in {**self.n24_spins, **self.trend_spins, **self.pg_spins}.items():
            spin.blockSignals(True)
            spin.setValue(int(getattr(s, key)))
            spin.blockSignals(False)
        self.n24_enable_check.blockSignals(True)
        self.n24_enable_check.setChecked(bool(s.n24_limits_enabled))
        self.n24_enable_check.blockSignals(False)
        self._sync_n24_enabled()
        for key, spin in self.pdf_spins.items():
            spin.blockSignals(True)
            spin.setValue(getattr(s, key))
            spin.blockSignals(False)
        for box, on in ((self.moon_icons_check, s.plot_moon_icons),
                        (self.moon_wave_fixed_check, s.moon_wave_fixed)):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        self.sync_moon_show()
        for key, radio in self.moon_view_radios.items():
            radio.blockSignals(True)
            radio.setChecked(s.moon_view == key)
            radio.blockSignals(False)
        self.moon_combo.blockSignals(True)
        self.moon_combo.setCurrentIndex(max(self.moon_combo.findData(s.moon_markers), 0))
        self.moon_combo.blockSignals(False)
        self.date_format_combo.blockSignals(True)
        self.date_format_combo.setCurrentIndex(
            max(self.date_format_combo.findData(s.date_format), 0))
        self.date_format_combo.blockSignals(False)
        self.records_date_combo.blockSignals(True)
        self.records_date_combo.setCurrentIndex(
            max(self.records_date_combo.findData(s.records_date_format), 0))
        self.records_date_combo.blockSignals(False)
        for box, on in ((self.trend_sel_check, s.trend_fit_selection),
                        (self.fourier_day_check, s.fourier_keep_day),
                        (self.proj_naps_check, s.projection_use_naps),
                        (self.proj_brief_check, s.projection_use_brief)):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        self.proj_combo.blockSignals(True)
        self.proj_combo.setCurrentIndex(max(self.proj_combo.findData(s.projection_method), 0))
        self.proj_combo.blockSignals(False)
        self._sync_projection_enabled()
        self.contrast_spin.blockSignals(True)
        self.contrast_spin.setValue(float(s.prediction_contrast))
        self.contrast_spin.blockSignals(False)
        self.window.chart_tab.sync_prediction_copies()
        for combo, value in ((self.pred_style_combo, s.prediction_style),
                             (self.unc_combo, s.prediction_uncertainty)):
            combo.blockSignals(True)
            combo.setCurrentIndex(max(combo.findData(value), 0))
            combo.blockSignals(False)
        self._sync_uncertainty_enabled()
        days = (list(s.awake_window_days) + [False] * 7)[:7]
        for widget, setter, value in (
                (self.window_from_edit, "setTime", QTime.fromString(str(s.awake_window_from), "HH:mm")),
                (self.window_to_edit, "setTime", QTime.fromString(str(s.awake_window_to), "HH:mm")),
                (self.window_share_spin, "setValue", int(s.awake_window_share_pct)),
                (self.window_sel_check, "setChecked", bool(s.awake_window_selection)),
                *((box, "setChecked", bool(on)) for box, on in zip(self.window_day_checks, days))):
            widget.blockSignals(True)
            getattr(widget, setter)(value)
            widget.blockSignals(False)
        self.sync_window_show()
        self.crosshair_local_check.blockSignals(True)
        self.crosshair_local_check.setChecked(bool(s.crosshair_local_time))
        self.crosshair_local_check.blockSignals(False)
        self.window.chart_tab.canvas.show_local_time = bool(s.crosshair_local_time)
        self.ignore_naps_check.blockSignals(True)
        self.ignore_naps_check.setChecked(bool(s.ignore_naps))
        self.ignore_naps_check.blockSignals(False)
        self.nap_spin.blockSignals(True)
        self.nap_spin.setValue(int(s.nap_max_minutes))  # the slider follows
        self.nap_spin.blockSignals(False)
        self._sync_nap_enabled()
        for widget, setter, value in ((self.naps_to_sleep_check, "setChecked", bool(s.naps_to_sleep)),
                                      (self.brief_to_wake_check, "setChecked", bool(s.brief_to_wake)),
                                      (self.merge_check, "setChecked", bool(s.merge_wakes)),
                                      (self.merge_spin, "setValue", int(s.merge_max_minutes))):
            widget.blockSignals(True)
            getattr(widget, setter)(value)
            widget.blockSignals(False)
        self._sync_merge_enabled()
        self.sync_legends()
        self.sync_plot_crosshair()
        if hasattr(self.window, "save_load_tab"):
            self.window.save_load_tab.sync_export_options()
            self.window.chart_tab.sync_analysis_options()
        for widget, value in ((self.fit_marked_check, bool(s.fit_skip_marked)),
                              (self.plot_marked_check, bool(s.plot_skip_marked))):
            widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(False)
        grid_changed = False
        for key, spin in self.grid_spins.items():
            grid_changed |= spin.value() != int(getattr(s, key))
            spin.blockSignals(True)
            spin.setValue(int(getattr(s, key)))
            spin.blockSignals(False)
        if grid_changed:
            self.window.analysis_tab.rebuild_grid()
        self._sync_look_widgets()

    # ---------- buttons ----------

    def save_settings(self):
        # The window size is saved along, without a control of its own.
        self.window.capture_window_size()
        try:
            self.window.settings.save()
        except OSError as e:
            self.status_label.setText(f"Could not save: {e}")
            return False
        self.dirty = False
        self.status_label.setText(f"Settings saved to {SETTINGS_PATH.name}.")
        return True

    def load_settings(self):
        current = self.window.settings
        loaded = AppSettings.load()
        # Working state (current file, days per line, import options) stays
        # as it is in the running program.
        for key in QUIET_KEYS:
            setattr(loaded, key, getattr(current, key))
        self.window.settings = loaded
        self.sync_from_settings()
        self.window.apply_all()
        self.window.apply_window_size()
        self.window.show_as_saved()
        self.dirty = False
        source = SETTINGS_PATH.name if SETTINGS_PATH.exists() else "the defaults (no saved file yet)"
        self.status_label.setText(f"Settings loaded from {source}.")

    def reload_defaults(self):
        s = self.window.settings
        s.themes[s.theme] = s.shipped_look()
        self.sync_from_settings()
        self.window.apply_all()
        self.dirty = True
        self.status_label.setText(f"{s.theme} theme defaults reloaded (not saved yet).")
