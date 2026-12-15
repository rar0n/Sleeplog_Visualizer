"""
Persisted app settings (AppSettings), kept as plain Python state that the
GUI reads and writes; the Settings tab applies every change immediately.

Files, both next to main.py (portable, no OS config folder):
  - sleeplog_settings.json: the user's file (gitignored). Written by
    Save Settings, plus small "quiet" saves of working state (see below).
    An older settings.json in the same folder is read once if the new file
    doesn't exist yet.
  - default_settings.json: the shipped defaults (tracked in git). Same
    format as the user's file. Read on every start (the user's file is
    overlaid on it, so an older user file still gets every newer key), on
    first run (no user file yet), and by Reload Defaults.

What is shared and what is per theme:
  - Shared by all themes: the theme choice, both time zones and the
    analysis options (Ignore naps, nap limit, plot grid size, moving
    average, linked x axes, right-drag tolerance), the crosshair
    label's local-time option (functional settings), the
    window size, and the working state below.
  - Per theme (`themes[<name>]`): the "look" -- chart row height, disabled
    fade, selection opacity, trend line width, and the color overrides
    ("chart.asleep": "#rrggbb", ...; see themes.py). Reload Defaults resets
    only the active theme's look. Every new per-theme key goes into
    BUILTIN_LOOK.

Window size (window_width/height/maximized) has no Settings control: Save
Settings stores the size the window has at that moment, and it is applied
at start and by Load Settings. Reload Defaults leaves it alone (global).

Working state, saved quietly (no Save Settings needed) and never together
with unsaved Settings-tab edits (save_quiet only rewrites these keys in the
file): last_log_path, days_per_line (Chart tab / Ctrl+wheel), the
Sleepmeter FE import options (Import / Export tab), and each Analysis plot's
Plot / Sleep-Wake choice (analysis_cells).

Not saved at all: the chart's scroll position, the selection, and the
Analysis tab's data range.

Making default_settings.json from a user file: set things up in the app,
Save Settings, then copy sleeplog_settings.json to default_settings.json
with last_log_path set to null.

Two separate timezone concepts, because they answer different questions:
  - recording_tz: "what timezone were you actually in when you wrote each
    line?" Needed to correctly interpret the raw log and compute real
    elapsed time (duration) across a DST transition.
  - display_tz:   "what should the chart heading and clock times show?"
    Defaults to a fixed UTC+1 (no DST) so the chart heading never jumps,
    but can be set to track a real zone's DST too.
"""

from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from timezone_settings import TimezoneSettings, TZMode, DSTRule

APP_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = APP_DIR / "sleeplog_settings.json"
# Settings page block arrangements found in earlier runs (custom_widgets.
# FlowLayout order cache), so the slow search runs once per size, not per start.
LAYOUT_CACHE_PATH = APP_DIR / "sleeplog_layout_cache.json"
DEFAULTS_PATH = APP_DIR / "default_settings.json"
LEGACY_SETTINGS_PATH = APP_DIR / "settings.json"

# Per-theme "look" settings and their built-in values. Every per-theme key
# lives here, so a theme missing from a file still gets a full set.
#   row_height_px:        chart row height at 1 day per line
#   disabled_fade_pct:    how far disabled controls fade toward the window
#                         background (themes.apply_ui_theme)
#   selection_opacity_pct: opacity of the chart's selection fill
#   chart_font_pt:        chart label font size (date labels; title, hours and
#                         crosshair label scale with it, and so do the margins)
#   plot_font_pt:         (old, unused since 2026.12.13.20) one font size for
#                         the plots
#   plot_title_pt, plot_tick_pt: Graphs tab font sizes at a 1x1 grid: title
#                         (axis titles 1 pt smaller), axis labels (ticks, info
#                         boxes, legends); crowded grids step them down
#   crosshair_label_opacity_pct: opacity of the crosshair time label's background
#   dst_tint_opacity_pct: opacity of the chart's summer-time (DST) tint
#   ma_sleep/wake/n24_style, _width: the Analysis moving average lines ("solid",
#                         "dashed", "dotted", "dashdot"; width in points)
#   hist_bin_minutes:     histogram bin width
#   hist_overlap:         histograms with several kinds: "front" (overlapped, the
#                         shorter bar of each bin in front) or "side" (side by side)
#   hist_front_opacity_pct: opacity of the front bar when overlapped
#   legend_opacity_pct:   opacity of the plot legends', bar info boxes' and crosshair
#                         values' background (tab and PDF)
#   hover_tint_pct:       how far hovered histogram bars blend toward plot.hover
#   scatter_size, scatter_opacity_pct: scatter plot points (size in points^2)
#   trend_line_width_px, trend_line_style: the chart's trend line (own
#                         settings, apart from the plots' moving average lines)
#   prediction_opacity_pct: the chart's predicted sleep blocks
#   awake_window_opacity_pct: the chart's awake window tint
#   scrollbar_*:          the chart's and Sleep log's scrollbars (marker_scrollbar,
#                         ported from DirComp): handle style plain/fisheye/circle,
#                         handle opacity, track opacity (dims the markers, max
#                         90), marker luminance difference threshold (0 = off)
#   colors:               color overrides {"group.key": "#rrggbb"} on top of
#                         themes.BUILTIN_THEMES (see themes.py's checklist)
BUILTIN_LOOK = {
    "row_height_px": 24,
    "disabled_fade_pct": 50,
    "selection_opacity_pct": 30,
    "chart_font_pt": 8,
    "plot_font_pt": 9,
    "plot_title_pt": 10,
    "plot_tick_pt": 9,
    "crosshair_label_opacity_pct": 80,
    "dst_tint_opacity_pct": 12,
    "ma_sleep_style": "solid",
    "ma_wake_style": "dashed",
    "ma_n24_style": "dashdot",
    "ma_nap_style": "dotted",
    "ma_brief_style": "dotted",
    "ma_sleep_width": 1.5,
    "ma_wake_width": 1.5,
    "ma_n24_width": 1.5,
    "ma_nap_width": 1.5,
    "ma_brief_width": 1.5,
    "hist_bin_minutes": 30,
    "hist_overlap": "front",
    "hist_front_opacity_pct": 100,
    "legend_opacity_pct": 85,
    "hover_tint_pct": 40,
    "scatter_size": 12,
    "scatter_opacity_pct": 70,
    "moon_wave_pct": 25,
    "trend_line_width_px": 1.5,
    "trend_line_style": "dashed",
    "prediction_opacity_pct": 70,
    "awake_window_opacity_pct": 30,
    "scrollbar_handle_style": "fisheye",
    "scrollbar_handle_opacity_pct": 78,
    "scrollbar_track_opacity_pct": 0,
    "scrollbar_marker_luma": 0,
    "colors": {},
}

QUIET_KEYS = ("last_log_path", "days_per_line", "chart_planet", "sm_use_bedtime", "sm_include_notes",
              "sm_include_ratings", "sm_skip_default_quality",
              "analysis_cells", "chart_top_row_start", "table_top_row",
              "tau_mode", "tau_hours", "chart_trend_line", "chart_prediction", "chart_backtest_line",
              "chart_moon", "chart_awake_window", "plot_legends", "plot_crosshair", "verify_long_sleep_hours", "verify_long_wake_hours",
              "verify_short_sleep_minutes", "pdf_paper", "pdf_print_colors", "pdf_chart_landscape",
              "pdf_chart_range", "pdf_chart_one_page", "pdf_chart_prediction", "pdf_chart_stats", "pdf_chart_mark_selection", "pdf_plots_landscape",
              "pdf_plots_rows", "pdf_plots_cols")


def _general_button(dotted: str) -> str | None:
    """The color an unset following color follows (themes.FOLLOWS: own
    button colors, drop-down lists), as "ui.key"; else None."""
    from themes import FOLLOWS
    group, _, key = dotted.partition(".")
    return f"ui.{FOLLOWS[key]}" if group == "ui" and key in FOLLOWS else None


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


@dataclass
class AppSettings:
    # Global
    theme: str = "Dark"
    # Per-theme look: {theme_name: {"row_height_px": 24, "colors": {...}, ...}}
    themes: dict = field(default_factory=dict)

    # Window size: global, no Settings control. Written by Save Settings
    # (the size at that moment), applied at start and by Load Settings.
    window_width: int = 1100
    window_height: int = 800
    window_maximized: bool = False

    # Sleepmeter FE import (working state)
    sm_use_bedtime: bool = False   # cycle start = bedtime instead of sleep time
    sm_include_notes: bool = True  # copy Sleepmeter notes into the Notes column
    sm_include_ratings: bool = True  # sleep quality and dreams into their columns
    sm_skip_default_quality: bool = True  # quality 5 (Sleepmeter's default) = not rated

    # Analysis (global): sleeps shorter than nap_max_minutes count as naps
    # and are left out of the main-sleep stats when ignore_naps is on.
    ignore_naps: bool = True
    nap_max_minutes: int = 120
    # Analysis (global): sleeps split by a wake shorter than
    # merge_max_minutes are one sleep (the short wakes are left out of its
    # wake periods; their time counts as sleep, the mirror of ignored naps
    # counting as awake). Applied before the nap check.
    merge_wakes: bool = True
    merge_max_minutes: int = 30
    # Sleep / wake handling (global): with naps ignored, add their time
    # asleep to the main sleep before them (and take it out of that wake);
    # with short wakes ignored, move them from the sleep's length to the
    # wake after it. Lengths only; start and end times stay.
    naps_to_sleep: bool = False
    brief_to_wake: bool = False
    # Crosshair label (global): show the local (Records zone) clock
    # time, DST included, instead of the chart axis time.
    crosshair_local_time: bool = False
    # Plots: onset-to-onset spans outside this range (hours) are gaps in the
    # log, not Non-24 days (global). A forgotten sleep makes one long "day".
    n24_min_hours: int = 12
    n24_max_hours: int = 72
    # False: the Non-24 day limits are not used at all (no shortest, no
    # longest day): every onset-to-onset span is a day.
    n24_limits_enabled: bool = True
    # Plots -> Periodogram (global): method ("lomb_scargle" or "chi_square",
    # analysis.PERIODOGRAM_METHODS) and its range of trial periods, hours.
    # Chart rows' day length when not normalized: a planet (analysis.PLANET_DAYS).
    chart_planet: str = "Earth"
    periodogram_method: str = "lomb_scargle"
    periodogram_min_hours: int = 16
    periodogram_max_hours: int = 36
    # Analysis plots' moving average line (Length over dates), global.
    moving_average_enabled: bool = True
    moving_average_days: int = 7
    # Analysis plots' trend lines (least squares) on the X-Y scatter plots
    # (Length vs. time falling asleep / waking up, Phase shift), global.
    plot_trend_lines: bool = True
    # Phase shift plot: wakes drawn as (waking up, falling asleep) like a
    # sleep's (start, end); False flips them to (falling asleep, waking up).
    phase_swap_wake: bool = True
    # Phase shift lines: "trend" (straight least-squares) or "hourly" (the
    # average per hour of x, as in SuperMemo's SleepChart).
    phase_line: str = "trend"
    # Phase shift guide lines: faint diagonals where end - start (clock time)
    # = center and center +/- spread hours (24 h lands on y = x).
    phase_guides: bool = True
    phase_guide_center_hours: int = 24
    phase_guide_spread_hours: int = 4
    # Chart: a column at the right of each row with its sleep total and the
    # shift of its main-sleep onset from the row above (beyond one chart
    # day): "off", "day" or "average" (mean of the last 7 rows).
    chart_row_stats: str = "off"
    # Sleeps marked in the Sleep log (Mark column): fits (day length,
    # trend line, projections, back-tests) leave a delayed sleep's onset and
    # an alarm sleep's length and wake-up out; the plots can leave marked
    # sleeps (and the wakes next to them) out altogether.
    fit_skip_marked: bool = True
    # How dates are shown everywhere (dateformat.DATE_FORMATS key; files keep
    # their own formats). Settings -> Time Zones -> Date format, global.
    date_format: str = "yyyy.mm.dd"
    # How dates in Sleeplog text files are read (dateformat.RECORD_FORMATS:
    # "auto", "ymd", "dmy", "mdy"). Settings -> Time Zones -> Records, global.
    records_date_format: str = "auto"
    # Verify log (Sleep log): list sleeps over / wakes over / sleeps under
    # these limits (0 = that check off). Remembered by the dialog.
    verify_long_sleep_hours: int = 22
    verify_long_wake_hours: int = 48
    verify_short_sleep_minutes: int = 0
    # PDF export (Import / Export -> Export), remembered by its dialog: paper
    # "A4" | "Letter", printer-friendly colors (the Light theme's) or the
    # current theme's; chart: orientation, range "all" | "selection" |
    # "visible" | "dates", or all on one page; plots:
    # orientation, plots per page as rows x columns (1-3 each).
    pdf_paper: str = "A4"
    pdf_print_colors: bool = True
    pdf_chart_landscape: bool = False
    pdf_chart_range: str = "all"
    pdf_chart_one_page: bool = False
    pdf_chart_stats: bool = True  # a statistics page at the end
    pdf_chart_mark_selection: bool = True  # the chart selection drawn on the pages
    pdf_chart_prediction: bool = True  # rows past the log (prediction) when the range reaches its end
    pdf_plots_landscape: bool = True
    pdf_plots_rows: int = 2
    pdf_plots_cols: int = 2
    # Settings -> PDF export (saved by Save Settings): the chart PDF's page
    # title and date label sizes (pt; a date label shrinks to fit a thinner
    # row), chart rows per page at 2 days per line, how much thinner rows get
    # with more days per line (100% = in step with the day width, as the old
    # Processing Sleeplog: 7 days per line = 3.5x the rows), and the thinnest
    # row allowed (pt).
    pdf_title_pt: float = 10.0
    pdf_date_pt: float = 8.0
    pdf_rows_2days: int = 92
    pdf_row_thin_pct: int = 100
    pdf_min_row_pt: float = 2.0
    pdf_trend_line_pt: float = 0.6  # trend and back-test lines in the chart PDF
    pdf_plot_info_pt: float = 7.0   # Graphs PDF: the info text under each plot (0 = left out)
    plot_skip_marked: bool = False
    # Time of day rose / circle plots: bin (petal) width in minutes.
    circ_bin_minutes: int = 60
    # Moon phase rose / circle plots: bins (petals) per lunar month.
    moon_rose_bins: int = 16
    # Date-crossing chart: oldest sleep on the top row (False: at the bottom);
    # bars colored by length (short under / long over these hours) or in the
    # Sleep color.
    stair_oldest_top: bool = True
    stair_color_by_length: bool = True
    stair_short_hours: float = 7.0
    stair_long_hours: float = 9.0
    # The middle length color centered on a statistic of the sleeps shown
    # ("mean", "median", "asleep" = mean time asleep) +/- the margin, or
    # "fixed" (the two limits above). Midnight lines are left out while
    # closer together than stair_line_min_px.
    stair_middle_mode: str = "fixed"
    stair_middle_margin_hours: float = 1.0
    stair_line_min_px: int = 6
    # Date-crossing chart: each sleep's own day ("actual"), or placed near a
    # smoothed track: "mean" / "median" over stair_track_days days, or
    # "periodogram" (analysis_tab.STAIR_TRACKS).
    stair_track: str = "actual"
    stair_track_days: int = 7
    # Analysis plots: a right-button drag pans; a right-click that moves no
    # more than this many pixels opens the menu instead.
    right_drag_tolerance_px: int = 2
    # Analysis plots: zooming/panning x in one plot does the same in the
    # others that share its kind of x axis. Copy of the checkbox on the tab.
    link_x_axes: bool = False
    # Analysis tab plot grid (global): rows x columns, 1..8 each.
    analysis_grid_rows: int = 1
    analysis_grid_cols: int = 1
    # Working state: each Analysis plot cell's [plot, "Sleep"/"Wake"].
    analysis_cells: list = field(default_factory=list)

    days_per_line: int = 2
    last_log_path: str | None = None

    # Global: keep where the chart and the Sleep log were scrolled to on
    # close, and go back there on start. The positions are working state.
    save_view_positions: bool = True
    # Working state: the chart's normalized (Non-24) mode and its day length
    # in hours (0 = not set yet: "Use measured" fills it in on first use).
    tau_mode: bool = False
    tau_hours: float = 0.0
    # Working state: the Chart tab's Trend line / Prediction checkboxes.
    chart_trend_line: bool = False
    chart_backtest_line: bool = False
    chart_prediction: bool = False
    chart_moon: bool = False
    # Working state: the Graphs tab's "Plot legends" checkbox.
    plot_legends: bool = True
    # Working state: the Graphs tab's "Crosshair" checkbox.
    plot_crosshair: bool = False
    # Chart moon markers (global): "new_full", "quarters" or "eight" phases
    # (analysis.MOON_MARKER_SETS).
    moon_markers: str = "quarters"
    moon_view: str = "north"  # chart moon markers seen from: "north" | "south" | "equator"
    # Moon icons (the moon_markers phases) by the phase labels of the moon
    # plots (Moon phase histogram / rose / circle, Length vs. moon phase).
    plot_moon_icons: bool = True
    # Moon wave on Length over dates: at the top of the view with a fixed
    # height, whatever the zoom (off: in data units, zooms with the plot).
    moon_wave_fixed: bool = True
    # Chart trend line (global): fitted to the main sleeps of the last
    # trend_fit_days days (0 = the whole log), or to the chart selection
    # when there is one and trend_fit_selection is on; predicted sleep
    # blocks for predict_days days past the log's end.
    trend_fit_days: int = 14
    trend_fit_selection: bool = True
    predict_days: int = 7
    # Projection (trend line + prediction) method, analysis.PROJECTION_METHODS
    # (global): linear / weighted (half-life in days) / periodogram / median /
    # fourier (fourier_terms sine waves, "epicycles");
    # use naps (predict them; periodogram: as sleep) and short wakes
    # (predicted sleep = time asleep; periodogram: cut out); back-test this
    # many of the last onsets (0 = off).
    projection_method: str = "linear"
    projection_half_life_days: int = 7
    fourier_terms: int = 6
    # Fourier: past the log, carry on only the day's wave and its harmonics
    # (every predicted day one measured day long); off = the whole curve.
    fourier_keep_day: bool = False
    projection_use_naps: bool = False
    projection_use_brief: bool = False
    backtest_onsets: int = 14
    # Prediction drawing (global): "sharp" blocks, "fuzzy" (each 5-min slot's
    # opacity = its probability of sleep, the likeliest slot fully opaque
    # before Prediction opacity) or "fuzzy_outline" (+ an outline where the
    # probability is 50% or more); the probability's spread from
    # "montecarlo" (the fitted days' own day / sleep lengths) or "backtest"
    # (rolling back-tests from uncertainty_origins past points, by distance
    # from their start); uncertainty_samples futures.
    prediction_style: str = "sharp"
    prediction_uncertainty: str = "montecarlo"
    uncertainty_samples: int = 300
    uncertainty_origins: int = 60
    uncertainty_span_days: int = 180   # back-test starts spread over these last days (0 = all)
    # Fuzzy look: opacity = (P / highest P) ** prediction_contrast, slots
    # under prediction_hide_pct % asleep not drawn.
    prediction_contrast: float = 2.0
    prediction_hide_pct: int = 5
    # Awake window (global): a time of day From..To (display time, may cross
    # midnight) on the chosen weekdays (Mon..Sun); a day counts as awake
    # when at least awake_window_share_pct of its window was awake. Shown
    # on the whole log, or only inside the chart selection when there is
    # one (awake_window_selection). The chart checkbox is working state.
    chart_awake_window: bool = False
    awake_window_from: str = "09:00"
    awake_window_to: str = "17:00"
    awake_window_days: list = field(default_factory=lambda: [True] * 5 + [False] * 2)
    awake_window_share_pct: int = 100
    awake_window_selection: bool = False
    # Normalized chart (global settings): hour ticks "mars" (each day split
    # into 24 stretched/compressed hours: 00/06/12/18) or "wrap" (the same
    # quarter-day ticks labelled in real hours since the day's start); and
    # where the days are counted from: "log_start" (00:00 on the log's first
    # day) or "date" (tau_anchor_date "YYYY-MM-DD" at tau_anchor_time "HH:MM").
    tau_tick_style: str = "mars"
    tau_anchor: str = "log_start"
    tau_anchor_date: str = ""
    tau_anchor_time: str = "00:00"  # with tau_anchor_date: Non-24 00:00, Display zone
    chart_top_row_start: str = ""   # ISO time of the chart's top row's start
    table_top_row: int = -1         # Sleep log's top visible row

    # Recording timezone (interprets the raw log; default: real Oslo w/ auto DST)
    rec_tz_mode: str = TZMode.IANA.value
    rec_iana_name: str = "Europe/Oslo"
    rec_manual_utc_offset_hours: int = 1
    rec_manual_dst_rule: str = DSTRule.EU.value

    # Display timezone (what the chart/table show; default: fixed UTC+1, no jumps)
    disp_tz_mode: str = TZMode.MANUAL.value
    disp_iana_name: str = "Europe/Oslo"
    disp_manual_utc_offset_hours: int = 1
    disp_manual_dst_rule: str = DSTRule.NONE.value

    # ---------- per-theme look ----------

    def look(self, theme: str | None = None) -> dict:
        """The (mutable) look of `theme` (default: the active one), filled in
        from BUILTIN_LOOK for any missing key."""
        name = theme or self.theme
        look = self.themes.setdefault(name, {})
        for key, value in BUILTIN_LOOK.items():
            look.setdefault(key, copy.deepcopy(value))
        return look

    @property
    def row_height_px(self) -> int:
        return int(self.look()["row_height_px"])

    @row_height_px.setter
    def row_height_px(self, value: int):
        self.look()["row_height_px"] = int(value)

    def look_value(self, key: str):
        """A per-theme look value (BUILTIN_LOOK key) of the active theme."""
        return self.look()[key]

    def set_look_value(self, key: str, value):
        self.look()[key] = value

    def color_overrides(self) -> dict:
        """{theme_name: {"chart.asleep": "#rrggbb", ...}} for themes.resolve_theme."""
        return {name: look.get("colors") or {} for name, look in self.themes.items()}

    def color(self, dotted: str) -> str:
        """The active theme's color "group.key" (override, else built-in)."""
        from themes import builtin_color
        mine = self.look()["colors"].get(dotted)
        general = _general_button(dotted)
        if not mine and general:  # an own button color not set: as Buttons (general)
            return self.color(general)
        return mine or builtin_color(self.theme, dotted) or "#000000"

    def set_color(self, dotted: str, value: str):
        """Set the active theme's color "group.key". A value equal to the
        built-in one drops the override, so the file only holds changes."""
        from themes import builtin_color
        colors = self.look()["colors"]
        general = _general_button(dotted)
        default = self.color(general) if general else builtin_color(self.theme, dotted)
        if value.lower() == (default or "").lower():
            colors.pop(dotted, None)
        else:
            colors[dotted] = value.lower()

    # ---------- time zones ----------

    def n24_limits(self) -> tuple[float, float]:
        """The Non-24 day limits (shortest, longest day, hours) for
        analysis; (0, inf) = none when they are switched off."""
        if not self.n24_limits_enabled:
            return 0.0, float("inf")
        return float(self.n24_min_hours), float(self.n24_max_hours)

    def recording_tz(self) -> TimezoneSettings:
        return TimezoneSettings(
            mode=TZMode(self.rec_tz_mode),
            iana_name=self.rec_iana_name,
            manual_utc_offset_hours=self.rec_manual_utc_offset_hours,
            manual_dst_rule=DSTRule(self.rec_manual_dst_rule),
        )

    def display_tz(self) -> TimezoneSettings:
        return TimezoneSettings(
            mode=TZMode(self.disp_tz_mode),
            iana_name=self.disp_iana_name,
            manual_utc_offset_hours=self.disp_manual_utc_offset_hours,
            manual_dst_rule=DSTRule(self.disp_manual_dst_rule),
        )

    def set_recording_tz(self, tz: TimezoneSettings):
        self.rec_tz_mode = tz.mode.value
        self.rec_iana_name = tz.iana_name
        self.rec_manual_utc_offset_hours = tz.manual_utc_offset_hours
        self.rec_manual_dst_rule = tz.manual_dst_rule.value

    def set_display_tz(self, tz: TimezoneSettings):
        self.disp_tz_mode = tz.mode.value
        self.disp_iana_name = tz.iana_name
        self.disp_manual_utc_offset_hours = tz.manual_utc_offset_hours
        self.disp_manual_dst_rule = tz.manual_dst_rule.value

    # ---------- reading ----------

    def _overlay(self, data: dict):
        """Apply a settings dict (user or defaults file, any age) on top of
        the current values."""
        data = dict(data)
        # Older files: one global row height and a separate color-override
        # dict, before looks were per theme.
        old_row_height = data.pop("row_height_px", None)
        old_colors = data.pop("theme_color_overrides", None) or {}
        names = {f.name for f in fields(self)}
        for key, value in data.items():
            if key == "themes" and isinstance(value, dict):
                for theme, look in value.items():
                    if isinstance(look, dict):
                        self.look(theme).update(copy.deepcopy(look))
            elif key in names:
                setattr(self, key, value)
        if "themes" not in data:
            from themes import theme_names
            for theme in theme_names():
                if old_row_height is not None:
                    self.look(theme)["row_height_px"] = int(old_row_height)
                if old_colors.get(theme):
                    self.look(theme)["colors"] = dict(old_colors[theme])

    @classmethod
    def defaults(cls) -> "AppSettings":
        """Built-in values with default_settings.json on top."""
        settings = cls()
        shipped = _read_json(DEFAULTS_PATH)
        if shipped:
            settings._overlay(shipped)
        return settings

    @classmethod
    def load(cls, path: Path | None = None) -> "AppSettings":
        """Startup: defaults, with the user's file (if any) on top."""
        path = path or SETTINGS_PATH
        settings = cls.defaults()
        if not path.exists() and path == SETTINGS_PATH and LEGACY_SETTINGS_PATH.exists():
            path = LEGACY_SETTINGS_PATH
        data = _read_json(path) if path.exists() else None
        if data:
            try:
                settings._overlay(data)
            except (TypeError, ValueError):
                return cls.defaults()
        return settings

    def shipped_look(self, theme: str | None = None) -> dict:
        """The look of `theme` as default_settings.json (or the built-in
        values) has it -- what Reload Defaults puts back."""
        return copy.deepcopy(AppSettings.defaults().look(theme or self.theme))

    # ---------- writing ----------

    def to_dict(self) -> dict:
        for theme in list(self.themes):
            self.look(theme)  # fill in missing keys
        return asdict(self)

    def save(self, path: Path | None = None):
        """Save Settings: write everything."""
        path = path or SETTINGS_PATH
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")

    def save_quiet(self, keys: tuple[str, ...] = QUIET_KEYS, path: Path | None = None):
        """Write only `keys` (working state) into the user's file, leaving
        every other value in it as it is -- so unsaved Settings-tab edits are
        never committed by an automatic save. Errors are ignored."""
        path = path or SETTINGS_PATH
        data = _read_json(path) or {}
        for key in keys:
            data[key] = getattr(self, key)
        try:
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass
