"""
The actogram chart itself.

Layout, matching the original Processing app:
  - `days_per_line` days are drawn side-by-side on one row (double/triple/...
    charting). Row N+1 starts one calendar day after row N started.
  - X axis: hours 0..24*days_per_line, top axis labelled every 6h with day
    boundary ticks drawn heavier.
  - Normalized (Non-24) chart: ChartConfig.day_length_hours other than 24
    makes each row start that many hours after the one above, so sleep that
    follows that period lines up vertically. Ticks then mark quarters of
    that day; the crosshair label still shows the real time.
  - Each row: black/dark bars = asleep, grey/light bars = awake, red-ish =
    unlogged gap at the very start/end of the whole log.
  - DST cues, in the *local* zone (the Records zone; the axis itself is
    the Display zone, by default a fixed UTC+1 with no DST, so blocks keep
    their true length): a faint tint over the parts of rows where local
    time is summer time, and at each change a dashed marker with "+1h" /
    "-1h". The crosshair label shows the axis time, or with the "Crosshair
    label: local clock time" option the local time (DST included).

Row sizing:
  - Row height is a fixed PIXEL amount (from Settings), not a fraction of
    the canvas -- so resizing the window changes how many rows are visible,
    not how tall each row looks.
  - Zooming out (more days/line) shrinks the row height by a small pixel
    amount per extra day, down to a floor, so more rows fit as the chart
    gets wider per-row.
  - Row-to-row spacing is always ~1px regardless of zoom (computed as a
    fraction of the current row height, not a fixed data-unit gap).

Interaction:
  - Click: reports the sleep/wake segment under the cursor via a callback.
  - Selection: press inside a sleep or wake block and drag; the selection
    runs from the start of the block pressed in to the end of the block the
    cursor is in (or the other way round when dragging backwards), whole
    blocks only. It is kept as log entry indices (first, last): block k is
    timestamps[k] -> timestamps[k+1]. Every row that shows part of it gets
    the marker, so double-plotted copies light up too. A click without
    dragging selects that one block; a click outside the logged data, or
    Esc, clears it. Ctrl+drag (or Ctrl+click) adds a range to the selection;
    Ctrl+click on a selected block takes that block out. With Ignore short
    wakes or Ignore naps on, every range grows to whole units
    (analysis.block_units, from units_provider): a sleep with the short
    wakes merged into it, or a time awake with the naps in it. The selection is a
    tuple of (first, last) ranges (analysis.Selection). Drawn as a blitted
    overlay, like the crosshair.
  - Hover: a full-height crosshair + date/time readout (above the plot
    area, so the whole figure is blitted), using matplotlib's
    blitting so it's cheap on every mouse-move even with a large log (we
    only redraw two small overlay artists, not the whole chart).

Built on matplotlib's `broken_barh`, which takes exactly this kind of
(start, width) segment data per row -- no manual pixel math needed.
"""

from __future__ import annotations

from dateformat import D, DT

import math
from bisect import bisect_left, bisect_right
from dataclasses import astuple, dataclass, field
from datetime import datetime, timedelta, timezone

import numpy as np

from matplotlib.colors import to_rgba
from matplotlib.path import Path as MplPath
from matplotlib.figure import Figure
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.offsetbox import AnnotationBbox, HPacker, TextArea
from PySide6.QtCore import Qt as _Qt

from analysis import MOON_PHASE_DEG, fmt_hm, fmt_hms, normalize_selection
from data_model import SleepLog
from themes import BUILTIN_THEMES, DEFAULT_THEME
from timezone_settings import TimezoneSettings


class _DisplayLog:
    """Lightweight stand-in for SleepLog: same .timestamps list, already
    converted to the display timezone's civil-time convention. build_rows()
    and segment_state() only touch .timestamps, so this drops in unchanged."""

    __slots__ = ("timestamps",)

    def __init__(self, timestamps: list[datetime]):
        self.timestamps = timestamps


def to_display_log(log: SleepLog, recording_tz: TimezoneSettings, display_tz: TimezoneSettings) -> "_DisplayLog":
    """
    Convert every timestamp: naive recorded local time -> absolute UTC
    instant (via recording_tz) -> naive display civil time (via display_tz).

    This is the fix for the DST bug: rather than treating the raw log
    timestamps as if they were already in the target display convention,
    we route them through an actual absolute-time conversion, so a DST
    transition inside the data doesn't silently distort positions/durations.
    """
    converted = [display_tz.from_utc(recording_tz.to_utc(ts)) for ts in log.timestamps]
    return _DisplayLog(converted)


# Default chart colors (the default theme's). The active theme's chart
# colors are pushed in via ActogramCanvas.set_colors(); see themes.py.
DEFAULT_CHART_COLORS = dict(BUILTIN_THEMES[DEFAULT_THEME]["chart"])
MARK_HATCH = {"alarm": "///", "delayed": "\\\\\\", "both": "xxx"}  # marked sleeps

# Fixed pixel margins around the plot area, so the plotted area (and thus
# row-height-in-pixels) is predictable regardless of canvas size.
LEFT_MARGIN_PX = 90
RIGHT_MARGIN_PX = 16
TOP_MARGIN_PX = 30
BOTTOM_MARGIN_PX = 36

MIN_ROW_HEIGHT_PX = 6
MAX_DAYS_PER_LINE = 14  # Chart tab Days per line
SHRINK_PX_PER_DAY = 1  # per additional day-per-line above 1, per your request


def effective_row_height_px(base_row_height_px: int, days_per_line: int) -> int:
    return max(MIN_ROW_HEIGHT_PX, base_row_height_px - (days_per_line - 1) * SHRINK_PX_PER_DAY)


# The chart's label font size at which the margins above fit (Settings ->
# Chart -> Label font size); other sizes scale the fonts and margins.
BASE_FONT_PT = 8


# Extra right margin for the per-row stats column (Settings -> Chart -> Rows).
ROW_STATS_MARGIN_PX = 80


def chart_margins_px(font_pt: float = BASE_FONT_PT,
                     row_stats: bool = False) -> tuple[float, float, float, float]:
    """(left, right, top, bottom) margins in pixels for a label font size."""
    f = font_pt / BASE_FONT_PT
    right = RIGHT_MARGIN_PX + (ROW_STATS_MARGIN_PX * f if row_stats else 0)
    return LEFT_MARGIN_PX * f, right, TOP_MARGIN_PX * f, BOTTOM_MARGIN_PX * f


def row_stats(timestamps: list[datetime], onsets: list[datetime], row_starts: list[datetime],
              day: timedelta, average_rows: int = 1) -> list[tuple[float | None, float | None]]:
    """Per row, over its first day (row start + one chart day): (hours
    asleep, all sleeps, and minutes the first main-sleep onset in it came
    later than a whole number of chart days after the one before, or None). With
    average_rows > 1 each is the mean over that many rows up to this one
    (those that have a value)."""
    starts, ends = timestamps[0::2], timestamps[1::2]
    n = min(len(starts), len(ends))
    starts, ends = starts[:n], ends[:n]
    cum = [0.0]
    for a, b in zip(starts, ends):
        cum.append(cum[-1] + (b - a).total_seconds())

    def asleep(a: datetime, b: datetime) -> float:
        i = bisect_right(ends, a)          # first sleep ending after a
        j = bisect_left(starts, b)         # sleeps starting before b
        if j <= i:
            return 0.0
        total = cum[j] - cum[i]
        total -= max(0.0, (a - starts[i]).total_seconds())          # clip the first
        total -= max(0.0, (ends[j - 1] - b).total_seconds())        # and the last
        return max(total, 0.0) / 3600.0

    raw = []
    prev = None
    for rs in row_starts:
        re_ = rs + day
        logged = bool(timestamps) and rs < timestamps[-1] and re_ > timestamps[0]
        hours = asleep(rs, re_) if logged else None
        k = bisect_left(onsets, rs)
        onset = onsets[k] if k < len(onsets) and onsets[k] < re_ else None
        shift = None
        if onset is not None and prev is not None:
            # Against the nearest whole number of chart days (at least one):
            # a day with no onset (a Non-24 day longer than the row) is
            # skipped, not counted as a day's shift.
            gap = (onset - prev).total_seconds() / 3600.0
            days = max(1, round(gap / (day.total_seconds() / 3600.0)))
            shift = (gap - days * day.total_seconds() / 3600.0) * 60.0
        if onset is not None:
            prev = onset
        raw.append((hours, shift))
    if average_rows <= 1:
        return raw
    out = []
    for i in range(len(raw)):
        win = raw[max(0, i - average_rows + 1): i + 1]
        hs = [h for h, _ in win if h is not None]
        ss = [s for _, s in win if s is not None]
        out.append((sum(hs) / len(hs) if hs and raw[i][0] is not None else None,
                    sum(ss) / len(ss) if ss and raw[i][1] is not None else None))
    return out


def compute_visible_rows(canvas_height_px: int, row_height_px: int,
                         font_pt: float = BASE_FONT_PT) -> int:
    _, _, top, bottom = chart_margins_px(font_pt)
    avail = max(canvas_height_px - top - bottom, row_height_px)
    return max(1, int(avail // row_height_px))


@dataclass
class ChartConfig:
    days_per_line: int = 2
    max_days_per_line: int = MAX_DAYS_PER_LINE
    first_row_start: datetime | None = None  # if None, uses log start (beginning of that day)
    # Hours per chart "day". 24 = the normal clock chart; another value is the
    # normalized (Non-24) chart: each row starts this much after the one above,
    # so a schedule with this period stands straight.
    day_length_hours: float = 24.0
    day_name: str = ""  # a planet's name when the day is its solar day (title)
    # Normalized chart ticks: "mars" (quarters labelled 00/06/12/18) or "wrap"
    # (the same quarters, labelled in real hours since the day's start).
    tick_style: str = "mars"
    # Rows go on past the log's end up to this time (the prediction), else
    # they stop at the row holding the last entry.
    extend_until: datetime | None = None


def hour_ticks(day_len: float, days: int, style: str = "mars") -> tuple[list[float], list[str]]:
    """x positions and labels of the hour ticks for `days` days of `day_len`
    hours: one at every quarter day. "mars" (and any 24 h day): labelled
    00/06/12/18. "wrap": labelled with the real hours since the day's start
    (e.g. 06:09 12:19 18:29 for a 24:39:36 day); day boundaries are 00, and the
    right edge shows the day length (e.g. 24:39)."""
    n = days * 4
    ticks = [q * day_len / 4.0 for q in range(n + 1)]
    if style != "wrap" or abs(day_len - 24.0) < 1e-9:
        return ticks, [f"{(q * 6) % 24:02d}" for q in range(n + 1)]
    labels = []
    for q in range(n + 1):
        if q == n:
            labels.append(_hh_mm(day_len))
        elif q % 4 == 0:
            labels.append("00")
        else:
            labels.append(_hh_mm((q % 4) * day_len / 4.0))
    return ticks, labels


def _hh_mm(hours: float) -> str:
    """Clock-style (seconds dropped, as a clock would show it): 6.165 -> "06:09"."""
    minutes = int(math.floor(hours * 60 + 1e-6))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def tau_first_row_start(first_ts: datetime, day_len: float, anchor: datetime | None) -> datetime:
    """Start of the normalized chart's first row: 00:00 on the log's first
    day, or with an anchor the last anchor + k * day_len at or before it."""
    day0 = _beginning_of_day(first_ts)
    if anchor is None:
        return day0
    step = timedelta(hours=day_len)
    k = math.floor((day0 - anchor) / step)
    return anchor + k * step


def _beginning_of_day(dt: datetime) -> datetime:
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


_ROWS_CACHE: list = []  # [(key, rows)]: the last few build_rows results


def build_rows(log, config: ChartConfig) -> list[tuple[datetime, list[tuple[datetime, datetime]]]]:
    """Rows of `log` (see _build_rows), cached: a scroll or a redraw with
    the same log object and config reuses them (the Chart tab keeps one
    display log per log revision, so an edited log is a new object). The
    returned list is shared: don't change it."""
    ts = log.timestamps
    key = (id(log), id(ts), len(ts), ts[0] if ts else None, ts[-1] if ts else None,
           astuple(config))
    for k, rows in _ROWS_CACHE:
        if k == key:
            return rows
    rows = _build_rows(log, config)
    _ROWS_CACHE.insert(0, (key, rows))
    del _ROWS_CACHE[4:]
    return rows


def _build_rows(log, config: ChartConfig) -> list[tuple[datetime, list[tuple[datetime, datetime]]]]:
    """
    Split the log's sleep/wake pairs into chart rows.

    Returns a list of (row_start_datetime, segments) where segments is a
    list of (seg_start, seg_end) datetimes clipped to within
    [row_start, row_start + days_per_line days), alternating asleep/awake
    starting with whichever state is in effect at row_start.
    """
    if not log.timestamps:
        return []

    dpl = config.days_per_line
    day = timedelta(hours=config.day_length_hours)
    row_span = day * dpl

    first_start = config.first_row_start or _beginning_of_day(log.timestamps[0])
    last_time = log.timestamps[-1]
    if config.extend_until is not None and config.extend_until > last_time:
        last_time = config.extend_until

    rows: list[tuple[datetime, list[tuple[datetime, datetime]]]] = []
    row_start = first_start

    def state_at(t: datetime) -> int:
        """Return index i such that ts[i] <= t < ts[i+1], or -1/len if outside range."""
        ts = log.timestamps
        if t < ts[0]:
            return -1
        lo, hi = 0, len(ts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if ts[mid] <= t:
                lo = mid
            else:
                hi = mid - 1
        if ts[lo] <= t:
            return lo
        return -1

    while row_start <= last_time:
        row_end = row_start + row_span
        segments: list[tuple[datetime, datetime]] = []

        i = state_at(row_start)
        cursor = row_start
        while cursor < row_end:
            if i < 0:
                nxt = min(log.timestamps[0], row_end)
                segments.append((cursor, nxt))
                cursor = nxt
                i = 0 if nxt == log.timestamps[0] else -1
                if cursor >= row_end:
                    break
                continue
            if i >= len(log.timestamps) - 1:
                segments.append((cursor, row_end))
                cursor = row_end
                break
            seg_end = min(log.timestamps[i + 1], row_end)
            segments.append((cursor, seg_end))
            cursor = seg_end
            if cursor >= row_end:
                break
            i += 1

        rows.append((row_start, segments))
        row_start = row_start + day

    return rows


def _rect(x: float, w: float, y0: float, y1: float) -> list[tuple[float, float]]:
    """A bar's corners for a PolyCollection."""
    return [(x, y0), (x + w, y0), (x + w, y1), (x, y1)]


def segment_state(log, seg_start: datetime) -> str:
    """'asleep' / 'awake' / 'unlogged' for a segment, by locating seg_start in the log."""
    ts = log.timestamps
    if not ts or seg_start < ts[0] or seg_start >= ts[-1]:
        return "unlogged"
    lo, hi = 0, len(ts) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if ts[mid] <= seg_start:
            lo = mid
        else:
            hi = mid - 1
    return "asleep" if lo % 2 == 0 else "awake"


@dataclass
class ChartOverlay:
    """Drawn over the chart's bars: a trend line through `onsets` (each
    joined to the next, one row down) and faint predicted sleep blocks."""
    onsets: list[datetime] = field(default_factory=list)
    predictions: list[tuple[datetime, datetime]] = field(default_factory=list)
    line_width: float = 1.5
    line_style: str = "dashed"
    prediction_opacity: float = 0.5
    moons: list[tuple[datetime, str]] = field(default_factory=list)  # (display time, phase name)
    backtest_onsets: list[datetime] = field(default_factory=list)  # the back-test line
    # Fuzzy prediction (awake.Forecast, Settings -> Chart -> Trend line and
    # prediction -> Prediction look): "sharp" draws `predictions` as blocks;
    # "fuzzy" each slot at prediction_opacity * P(asleep) / the highest
    # P(asleep); "fuzzy_outline" adds an outline round the 50%+ parts.
    forecast: object = None
    prediction_style: str = "sharp"
    prediction_contrast: float = 1.0   # opacity = (P / highest P) ** this
    prediction_hide: float = 0.0       # slots under this P(asleep) are not drawn
    # Awake window (awake.WindowDay list): tinted over the bars by kind,
    # future days by their chance (written in the band).
    windows: list = field(default_factory=list)
    window_opacity: float = 0.3


# How the Moon is drawn (Settings -> Chart -> Moon phases -> Seen from).
MOON_VIEWS = {"north": "Northern hemisphere", "south": "Southern hemisphere",
              "equator": "Near the equator"}


def moon_marker_path(elongation_deg: float, view: str = "north") -> MplPath:
    """The lit part of the Moon at this elongation as a marker path in a unit
    circle. "north": as seen from the northern hemisphere (waxing: lit on
    the right); "south": mirrored (waxing: lit on the left); "equator":
    turned a quarter (waxing: lit at the bottom, the "boat" crescent of the
    tropics; the real tilt there changes through the night). Its outline
    always reaches +-1, so markers of every phase get the same scale."""
    e = math.radians(elongation_deg % 360.0)
    k = math.cos(e)  # terminator: x = k * sqrt(1 - y^2) (1 = new, 0 = quarter, -1 = full)
    side = 1.0 if elongation_deg % 360.0 <= 180.0 else -1.0
    n = 24
    pts = [(side * math.cos(a), math.sin(a))
           for a in (math.pi / 2 - math.pi * i / n for i in range(n + 1))]  # limb, top to bottom
    for i in range(n + 1):  # terminator, bottom to top
        y = -1.0 + 2.0 * i / n
        pts.append((side * k * math.sqrt(max(0.0, 1.0 - y * y)), y))
    if view == "south":
        pts = [(-x, y) for x, y in pts]
    elif view == "equator":
        pts = [(y, -x) for x, y in pts]  # right -> bottom, left -> top
    codes = [MplPath.MOVETO] + [MplPath.LINETO] * (len(pts) - 1)
    return MplPath(pts + [pts[0]], codes + [MplPath.CLOSEPOLY])


def trend_segments(onsets: list[datetime], row_starts: list[datetime], day: timedelta,
                   total_hours: float) -> list[list[tuple[float, float]]]:
    """Line segments (x hours, y row) of the trend line for the rows
    starting at `row_starts` (y = 0, 1, ...). Each onset is joined to the
    next one in the row below, so the line keeps its slope across the
    chart (one parallel copy per day shown on a row)."""
    if len(onsets) < 2 or not row_starts:
        return []
    starts = [row_starts[0] - day] + list(row_starts)
    # Only onsets near the shown rows can reach them (sorted onsets).
    span = timedelta(hours=total_hours)
    i0 = max(bisect_left(onsets, starts[0] - span - day) - 1, 0)
    i1 = min(bisect_right(onsets, starts[-1] + span + 2 * day) + 1, len(onsets))
    near = onsets[i0:i1]
    segs = []
    for y, rs in enumerate(starts, start=-1):
        below = rs + day
        for a, b in zip(near, near[1:]):
            xa = (a - rs).total_seconds() / 3600.0
            xb = (b - below).total_seconds() / 3600.0
            if (0.0 <= xa <= total_hours) or (0.0 <= xb <= total_hours):
                segs.append([(xa, y), (xb, y + 1)])
    return segs


class ActogramCanvas(FigureCanvasQTAgg):
    """Qt widget wrapping the matplotlib figure. Embed this directly in a layout."""

    def __init__(self, parent=None):
        self.colors = dict(DEFAULT_CHART_COLORS)
        self.selection_opacity = 0.3
        self.fig = Figure(figsize=(8, 10), facecolor=self.colors["background"])
        super().__init__(self.fig)
        self.setParent(parent)
        self.ax = self.fig.add_subplot(111)
        self._selection_callback = None
        # Selected blocks as (first, last) entry indices, or None.
        # (first, last) block ranges, sorted and merged (analysis.Selection).
        self.selection: tuple[tuple[int, int], ...] | None = None
        self._drag_anchor: int | None = None
        self._drag_base = None  # Ctrl+drag: the ranges kept besides the dragged one
        # Shift+click: the block the last selection started from, and the
        # ranges kept besides the one it started (from a Ctrl+click).
        self._shift_anchor: int | None = None
        self._shift_base = None
        self._selection_artist = None
        # () -> (unit starts, units) from analysis.block_units, or None:
        # selections grow to whole units (Ignore short wakes / Ignore naps).
        self.units_provider = None
        self._ts: list[datetime] = []  # display-time timestamps of the last render
        self._display_tz: TimezoneSettings | None = None
        self._local_tz: TimezoneSettings | None = None
        self.label_opacity = 0.8
        self.font_pt = BASE_FONT_PT  # label font size (Settings -> Chart)
        self.dst_tint_opacity = 0.12
        # Crosshair label: local clock time instead of the axis time.
        self.show_local_time = False
        self.overlay: ChartOverlay | None = None  # trend line / prediction
        # Per-row stats column at the right (Settings -> Chart -> Rows):
        # "off", "day" (each row's own) or "average" (mean of the last 7
        # rows); main-sleep onsets (display time, sorted) for the shift.
        self.row_stats_mode = "off"
        self.main_onsets: list[datetime] = []
        self.marks: dict[int, str] = {}  # pair index -> mark (Sleep log Mark column)
        # Paper (pdf_export) sets these: the gap between rows, a color for
        # Sunday row labels, row labels shrunk to fit the rows instead of
        # thinned, and a left margin (None = chart_margins_px's).
        self.row_gap_px = 1.5
        self.sunday_color: str | None = None  # Sundays' row dates (None: text color)
        self.today_color: str | None = None  # today's row date, always shown (None: as others)
        self.window_pct_color: str | None = None  # awake window chances (None: text color)
        self.label_fit_rows = False
        self.moon_view = "north"  # MOON_VIEWS key
        self.label_max_pt: float | None = None  # paper: date label size (pt), at most
        self.title_pt: float | None = None      # paper: title size (pt)
        self.tick_pt: float | None = None       # paper: hour labels (pt)
        self.day_line_width: float | None = None  # paper: only day lines, this thin
        self.left_margin_px: float | None = None
        self._row_stats_cache = (None, None)
        self._wheel_callback = None
        self._resize_callback = None
        self._click_callback = None
        self.setFocusPolicy(_Qt.StrongFocus)
        self.setMouseTracking(True)

        # Rows currently on screen, as (row_start, [(seg_start, seg_end, state), ...]).
        self._last_rows: list[tuple[datetime, list[tuple[datetime, datetime, str]]]] = []
        self._last_total_hours = 24

        # Blitted crosshair artists (created fresh after each full render).
        self._crosshair_line = None
        self._crosshair_text = None  # TextArea: the time (and UTC offset)
        self._crosshair_n24 = None   # TextArea: the Non-24 time (normalized chart)
        self._crosshair_box = None   # AnnotationBbox holding both, on one background
        self.hover_time: datetime | None = None  # display time under the pointer (last hover)
        self._day_len = 24.0
        self._tick_style = "mars"
        self._bg = None

        self.mpl_connect("motion_notify_event", self._on_motion)
        self.mpl_connect("figure_leave_event", lambda _e: self._hide_crosshair())
        self.mpl_connect("button_press_event", self._on_click)
        self.mpl_connect("button_release_event", self._on_release)

    def set_colors(self, colors: dict[str, str], selection_opacity: float = 0.3,
                   label_opacity: float = 0.8, dst_tint_opacity: float = 0.12):
        """Set chart colors (keys as in DEFAULT_CHART_COLORS), the selection
        fill's opacity and the crosshair label background's opacity (0..1).
        Takes effect on the next render()."""
        self.colors = {**DEFAULT_CHART_COLORS, **colors}
        self.selection_opacity = min(max(selection_opacity, 0.0), 1.0)
        self.label_opacity = min(max(label_opacity, 0.0), 1.0)
        self.dst_tint_opacity = min(max(dst_tint_opacity, 0.0), 1.0)
        self.fig.set_facecolor(self.colors["background"])

    def _selection_props(self) -> dict:
        """The selection marker: translucent fill, opaque edge."""
        return dict(
            facecolors=[to_rgba(self.colors["selection"], self.selection_opacity)],
            edgecolors=[self.colors["selection_edge"]],
            linewidths=1.0,
        )

    # ---------- callbacks ----------

    def set_wheel_callback(self, callback):
        """callback(steps: float, ctrl_held: bool) -- steps > 0 means wheel scrolled
        'up' (away from the user), steps < 0 means scrolled 'down'."""
        self._wheel_callback = callback

    def set_resize_callback(self, callback):
        """callback() called after the widget is resized -- typically re-renders
        with a recalculated number of visible rows so row height stays constant."""
        self._resize_callback = callback

    def set_click_callback(self, callback):
        """callback(info_text: str) called when the user clicks inside the chart."""
        self._click_callback = callback

    def set_selection_callback(self, callback):
        """callback(selection) after the user changed the selection with the
        mouse or Esc: (first, last) block ranges, or None when cleared."""
        self._selection_callback = callback

    def set_selection(self, selection):
        """Show `selection` (block ranges) without calling the callback."""
        self.selection = normalize_selection(selection)
        # Shift+click goes on from the start of its last range.
        if self.selection:
            last = self.selection[-1]
            self._shift_anchor = last[0]
            self._shift_base = tuple(r for r in self.selection if r != last) or None
        else:
            self._shift_anchor = self._shift_base = None
        self._blit_overlays()

    def _expand(self, first: int, last: int) -> tuple[int, int]:
        """Blocks first..last grown to whole units (a sleep with its merged
        short wakes, a time awake with its ignored naps), when the ignore
        settings group blocks; else unchanged."""
        found = self.units_provider() if self.units_provider is not None else None
        if not found:
            return first, last
        starts, units = found
        i = max(bisect_right(starts, first) - 1, 0)
        j = max(bisect_right(starts, last) - 1, 0)
        return min(first, units[i][0]), max(last, units[j][1])

    def _emit_selection(self):
        if self._selection_callback is not None:
            self._selection_callback(self.selection)

    def _block_at(self, target: datetime) -> int | None:
        """Index k of the block ts[k] <= target < ts[k+1], or None outside the log."""
        ts = self._ts
        if len(ts) < 2 or target < ts[0] or target >= ts[-1]:
            return None
        lo, hi = 0, len(ts) - 2
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if ts[mid] <= target:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def _target_at(self, event) -> datetime | None:
        if event.inaxes != self.ax or event.xdata is None:
            return None
        found = self._find_row_and_segment(event.xdata, event.ydata)
        return None if found is None else found[1]

    # ---------- Qt events ----------

    def wheelEvent(self, event):
        if self._wheel_callback is not None:
            steps = event.angleDelta().y() / 120.0
            ctrl_held = bool(event.modifiers() & _Qt.ControlModifier)
            self._wheel_callback(steps, ctrl_held)
            event.accept()
        else:
            super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._resize_callback is not None:
            self._resize_callback()

    def keyPressEvent(self, event):
        if event.key() == _Qt.Key_Escape and self.selection is not None:
            self._drag_anchor = None
            self.selection = None
            self._blit_overlays()
            self._emit_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event):
        self._hide_crosshair()
        super().leaveEvent(event)

    # ---------- hover crosshair (blitted -- cheap even with a big log) ----------

    def _find_row_and_segment(self, xdata: float, ydata: float):
        row_i = int(round(ydata))
        if not (0 <= row_i < len(self._last_rows)):
            return None
        row_start, segments = self._last_rows[row_i]
        x = min(max(xdata, 0.0), self._last_total_hours)
        target = row_start + timedelta(hours=x)
        for seg_start, seg_end, state in segments:
            if seg_start <= target <= seg_end:
                return row_start, target, seg_start, seg_end, state
        return row_start, target, None, None, None

    def _on_motion(self, event):
        if self._drag_anchor is not None:
            target = self._target_at(event)
            k = self._block_at(target) if target is not None else None
            if k is None and target is not None and self._ts:
                # Past either end of the log: stop at its first/last block.
                k = 0 if target < self._ts[0] else len(self._ts) - 2
            if k is not None:
                dragged = self._expand(min(self._drag_anchor, k), max(self._drag_anchor, k))
                sel = normalize_selection(list(self._drag_base or ()) + [dragged])
                if sel != self.selection:
                    self.selection = sel
        if event.inaxes != self.ax or self._bg is None or self._crosshair_line is None:
            self._hide_crosshair()
            return
        found = self._find_row_and_segment(event.xdata, event.ydata)
        if found is None:
            self._hide_crosshair()
            return
        row_start, target, *_ = found
        self.hover_time = target
        self._crosshair_line.set_xdata([event.xdata, event.xdata])
        self._crosshair_line.set_visible(True)
        # Keep the label inside the chart near its left/right ends.
        box = self._crosshair_box
        self._crosshair_text.set_text(self._crosshair_label(target) + self.forecast_text(target))
        if self._crosshair_n24 is not None:
            self._crosshair_n24.set_text(self._n24_label(event.xdata))
        # Centered on the line, but slid along so the whole label stays
        # within the chart's left and right edges.
        box.box_alignment = (0.5, 0.0)
        box.xy = box.xybox = (event.xdata, -0.8)
        half = box.get_window_extent(self.get_renderer()).width / 2.0
        px = self.ax.transData.transform((event.xdata, -0.8))[0]
        lo, hi = self.ax.bbox.x0 + half, self.ax.bbox.x1 - half
        px = (lo + hi) / 2.0 if lo > hi else min(max(px, lo), hi)
        box.xybox = (float(self.ax.transData.inverted().transform((px, 0))[0]), -0.8)
        box.set_visible(True)
        self._blit_overlays()

    def _n24_label(self, x: float) -> str:
        """Non-24 time at chart x: hours since that day's start, as real
        hours ("wrap" ticks; can pass 24) or stretched to 24 ("mars")."""
        day_len = self._day_len
        h = (min(max(x, 0.0), self._last_total_hours) % day_len) if day_len > 0 else 0.0
        if self._tick_style != "wrap":
            h = h * 24.0 / day_len
        minutes = int(math.floor(h * 60 + 1e-6))
        return f"Non-24 {minutes // 60:02d}:{minutes % 60:02d}"

    @staticmethod
    def _offset_text(tz: TimezoneSettings, t: datetime) -> str:
        """`tz`'s UTC offset at its local time `t`, e.g. "UTC+1" or "UTC+2 DST"."""
        minutes = int(tz.utc_offset(t).total_seconds() // 60)
        sign = "+" if minutes >= 0 else "-"
        h, m = divmod(abs(minutes), 60)
        return f"UTC{sign}{h}" + (f":{m:02d}" if m else "") + (" DST" if tz.is_dst(t) else "")

    def _crosshair_label(self, t: datetime) -> str:
        """The hovered time with its UTC offset: the chart axis time, or with
        show_local_time the local (Records zone) clock time, DST
        included."""
        disp, local = self._display_tz, self._local_tz
        if disp is None:
            return f"{t:{DT()}}"
        try:
            if self.show_local_time and local is not None:
                lt = local.from_utc(disp.to_utc(t))
                return f"{lt:{DT()}} {self._offset_text(local, lt)}"
            return f"{t:{DT()}} {self._offset_text(disp, t)}"
        except Exception:  # an odd zone setting must not break hovering
            return f"{t:{DT()}}"

    def _local_dst(self, start: datetime, end: datetime):
        """For the display-time span start..end: the sub-spans where the
        local zone is on summer time, and its changes [(when, to_dst)]."""
        disp, local = self._display_tz, self._local_tz
        try:
            u0, u1 = disp.to_utc(start), disp.to_utc(end)

            def dst_at(u):
                return local.is_dst(local.from_utc(u))

            d0, d1 = dst_at(u0), dst_at(u1)
            changes = []
            if d0 != d1:
                lo, hi = u0, u1
                while hi - lo > timedelta(minutes=1):
                    mid = lo + (hi - lo) / 2
                    if dst_at(mid) == d0:
                        lo = mid
                    else:
                        hi = mid
                # Transitions are on the hour: round to the nearest minute.
                when = disp.from_utc(hi.replace(second=0, microsecond=0))
                changes.append((when, d1))
                spans = [(start, when)] if d0 else [(when, end)]
            else:
                spans = [(start, end)] if d0 else []
        except Exception:
            return [], []
        return spans, changes

    def _hide_crosshair(self):
        if self._bg is None or self._crosshair_line is None:
            return
        if not self._crosshair_line.get_visible():
            return
        self._crosshair_line.set_visible(False)
        self._crosshair_box.set_visible(False)
        self._blit_overlays()

    def _selection_rects(self) -> list[list[tuple[float, float]]]:
        """One rectangle per visible row that shows part of the selection."""
        if self.selection is None or len(self._ts) < 2:
            return []
        total = self._last_total_hours
        half = getattr(self, "_bar_half_height", 0.45)
        rects = []
        for first, last in self.selection:
            if not (0 <= first <= last < len(self._ts) - 1):
                continue
            sel_start, sel_end = self._ts[first], self._ts[last + 1]
            for y, (row_start, _segs) in enumerate(self._last_rows):
                row_end = row_start + timedelta(hours=total)
                a, b = max(sel_start, row_start), min(sel_end, row_end)
                if a >= b:
                    continue
                x0 = (a - row_start).total_seconds() / 3600.0
                x1 = (b - row_start).total_seconds() / 3600.0
                rects.append([(x0, y - half), (x1, y - half), (x1, y + half), (x0, y + half)])
        return rects

    def _margins(self) -> tuple[float, float, float, float]:
        left, right, top, bottom = chart_margins_px(self.font_pt, self.row_stats_mode != "off")
        return (left if self.left_margin_px is None else self.left_margin_px), right, top, bottom

    def _font(self, size_pt: float):
        """A FontProperties of this size, made once (each new Text otherwise
        builds its own from rcParams: a good part of a scroll step)."""
        from matplotlib.font_manager import FontProperties
        cache = self.__dict__.setdefault("_font_cache", {})
        fp = cache.get(size_pt)
        if fp is None:
            fp = cache[size_pt] = FontProperties(size=size_pt)
        return fp

    def _pt_px(self) -> float:
        """Logical pixels (width(), height(), row heights) per point of font."""
        dpr = float(getattr(self, "device_pixel_ratio", 1.0) or 1.0)
        return self.fig.dpi / dpr / 72.0

    @staticmethod
    def _row_label_shown(row_start, step: int, at=None) -> bool:
        """Row labels every `step` days: days 1, 1 + step, ..., but not in
        the last step - 1 days of the month (too close to the next 1st).
        With `at` (the chart's first row, which always gets its date unless
        the next 1st is that close): only the distance from `at` counts."""
        if step <= 1:
            return True
        at = at or row_start
        days_left = (at.replace(day=28) + timedelta(days=4)).replace(day=1) - at
        if days_left.days < step:
            return False
        return at is not row_start or (row_start.day - 1) % step == 0

    def _blit_overlays(self):
        """Redraw the blitted overlays (selection, crosshair) on the saved
        chart picture -- cheap, no full redraw."""
        if self._bg is None:
            return
        self.restore_region(self._bg)
        if self._selection_artist is not None:
            self._selection_artist.set_verts(self._selection_rects())
            self.ax.draw_artist(self._selection_artist)
        if self._crosshair_line is not None and self._crosshair_line.get_visible():
            self.ax.draw_artist(self._crosshair_line)
            self.ax.draw_artist(self._crosshair_box)
        self.blit(self.fig.bbox)

    def _on_click(self, event):
        if event.inaxes != self.ax:
            return
        if event.button == 1:
            target = self._target_at(event)
            k = self._block_at(target) if target is not None else None
            mods = event.guiEvent.modifiers() if event.guiEvent is not None else None
            ctrl = bool(mods is not None and mods & _Qt.ControlModifier)
            shift = bool(mods is not None and mods & _Qt.ShiftModifier)
            if shift and k is not None and self.selection and self._shift_anchor is not None:
                # Shift: the range from where the last selection started to
                # here (dragging on adjusts it); the other ranges stay.
                self._drag_base = self._shift_base
                self._drag_anchor = self._shift_anchor
                dragged = self._expand(min(self._shift_anchor, k), max(self._shift_anchor, k))
                self.selection = normalize_selection(list(self._shift_base or ()) + [dragged])
                self._blit_overlays()
            elif ctrl and k is not None and self.selection:
                # Ctrl: add a range. Ctrl+click on a selected block takes it
                # out (with its whole unit, see _expand).
                inside = next((r for r in self.selection if r[0] <= k <= r[1]), None)
                if inside is not None and self._drag_anchor is None:
                    u0, u1 = self._expand(k, k)
                    rest = []
                    for r in self.selection:
                        if r[0] < u0:
                            rest.append((r[0], min(r[1], u0 - 1)))
                        if r[1] > u1:
                            rest.append((max(r[0], u1 + 1), r[1]))
                    self.selection = normalize_selection(rest)
                    self._shift_anchor = self._shift_base = None
                    self._blit_overlays()
                    self._emit_selection()
                    return
                self._drag_base = self.selection
            else:
                self._drag_base = None
            if not shift or k is None or not self.selection or self._shift_anchor is None:
                self._drag_anchor = k
                self._shift_anchor, self._shift_base = k, self._drag_base
                if k is None:
                    self.selection = None
                else:
                    self.selection = normalize_selection(list(self._drag_base or ())
                                                         + [self._expand(k, k)])
                self._blit_overlays()
            if k is None:
                self._emit_selection()  # cleared
        if self._click_callback is None:
            return
        found = self._find_row_and_segment(event.xdata, event.ydata)
        if found is None:
            return
        row_start, target, seg_start, seg_end, state = found
        if seg_start is None:
            self._click_callback("No data at this point.")
            return
        dur = seg_end - seg_start
        total_min = int(dur.total_seconds() // 60)
        h, m = divmod(total_min, 60)
        label = {"asleep": "Asleep", "awake": "Awake", "unlogged": "Unlogged",
                 "unpredicted": "Unlogged and unpredicted"}.get(state, state)
        self._click_callback(
            f"{label}: {seg_start.strftime(DT())} \u2192 "
            f"{seg_end.strftime(DT())}  (duration {h}:{m:02d})"
        )

    def _on_release(self, event):
        if event.button == 1 and self._drag_anchor is not None:
            self._drag_anchor = None
            self._drag_base = None
            self._emit_selection()

    # ---------- rendering ----------

    def show_empty(self):
        """No log (e.g. after Clear all): an empty chart with a hint."""
        ax = self.ax
        ax.clear()
        self._frame_key = None  # render() rebuilds the frame next time
        ax.set_facecolor(self.colors["background"])
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color(self.colors["grid_major"])
        ax.text(0.5, 0.5, "No sleep log: load, import or add rows.", ha="center", va="center",
                color=self.colors["text"], transform=ax.transAxes)
        self._last_rows, self._ts = [], []
        self._crosshair_line = self._crosshair_box = self._selection_artist = None
        self.hover_time = None
        self._bg = None
        self.draw_idle()

    def _draw_overlay(self, rows, day: timedelta, total_hours: float, bar_half_height: float,
                      row_height_px: int = 20):
        """Predicted sleep blocks, the trend line and moon markers (self.overlay)."""
        ov, c = self.overlay, self.colors
        if ov is None or not rows:
            return
        if ov.moons:
            span = timedelta(hours=total_hours)
            if self.label_fit_rows:  # paper: inside the row, however thin
                size = row_height_px * 0.85 / self._pt_px()
            else:
                size = max(5.0, row_height_px * 0.8 * 72.0 / self.fig.dpi)  # points across
            edge = min(0.8, size * 0.1)
            by_kind: dict[str, tuple[list[float], list[float]]] = {}
            import bisect
            whens = [when for when, _kind in ov.moons]  # in time order
            for y, (rs, _segs) in enumerate(rows):
                # only the moons in this row (was: every moon of the log, per row)
                for when, kind in ov.moons[bisect.bisect_left(whens, rs):
                                           bisect.bisect_left(whens, rs + span)]:
                    if rs <= when < rs + span:
                        xs, ys = by_kind.setdefault(kind, ([], []))
                        xs.append((when - rs).total_seconds() / 3600.0)
                        ys.append(y)
            for kind, (xs, ys) in by_kind.items():
                deg = MOON_PHASE_DEG.get(kind, 0.0)
                # the dark disc (chart background) with an outline, then the lit part
                # (plot() with markers: much cheaper than scatter() per redraw)
                self.ax.plot(xs, ys, linestyle="none", marker="o", markersize=size,
                             markerfacecolor=c["background"], markeredgecolor=c["moon"],
                             markeredgewidth=edge, zorder=6)
                if deg % 360.0 != 0.0:
                    self.ax.plot(xs, ys, linestyle="none", marker=moon_marker_path(deg, self.moon_view),
                                 markersize=size, markerfacecolor=c["moon"],
                                 markeredgecolor="none", markeredgewidth=0, zorder=6)
        if ov.windows and ov.window_opacity > 0:
            self._draw_windows(rows, total_hours, bar_half_height, row_height_px)
        fc = ov.forecast if ov.prediction_style != "sharp" else None
        if fc is not None and ov.prediction_opacity > 0:
            self._draw_fuzzy(rows, total_hours, bar_half_height, fc, ov)
        elif ov.predictions and ov.prediction_opacity > 0:
            color = to_rgba(c["prediction"], ov.prediction_opacity)
            span = timedelta(hours=total_hours)
            rects = []
            for y, (rs, _segs) in enumerate(rows):
                re = rs + span
                rects += [_rect((max(a, rs) - rs).total_seconds() / 3600.0,
                                (min(b, re) - max(a, rs)).total_seconds() / 3600.0,
                                y - bar_half_height, y + bar_half_height)
                          for a, b in ov.predictions if a < re and b > rs]
            if rects:
                self.ax.add_collection(PolyCollection(rects, facecolors=color, edgecolors="none",
                                                      linewidths=0, zorder=2), autolim=False)
        for onsets, key in ((ov.backtest_onsets, "backtest_line"), (ov.onsets, "trend_line")):
            segs = trend_segments(onsets, [rs for rs, _ in rows], day, total_hours)
            if segs:
                self.ax.add_collection(LineCollection(
                    segs, colors=c[key], linewidths=ov.line_width,
                    linestyles=ov.line_style, zorder=5), autolim=False)

    @staticmethod
    def _row_spans(rows, total_hours: float, a: datetime, b: datetime):
        """(row index, x0, x1) for each shown row that holds part of a..b."""
        span = timedelta(hours=total_hours)
        for y, (rs, _segs) in enumerate(rows):
            lo, hi = max(a, rs), min(b, rs + span)
            if hi > lo:
                yield y, (lo - rs).total_seconds() / 3600.0, (hi - rs).total_seconds() / 3600.0

    def _draw_windows(self, rows, total_hours: float, bar_half_height: float,
                      row_height_px: int):
        """The awake window tint (self.overlay.windows), over the bars, by
        kind (predicted days by the predicted sleeps); a predicted day's
        chance of being fully awake is written in it when the row is tall
        enough."""
        ov, c = self.overlay, self.colors
        if not rows:
            return
        span_lo, span_hi = rows[0][0], rows[-1][0] + timedelta(hours=total_hours)
        rects, colors = [], []
        texts = []
        key = {"awake": "window_awake", "part": "window_part", "asleep": "window_asleep"}
        for wd in ov.windows:
            if wd.end <= span_lo or wd.start >= span_hi:
                continue
            color = to_rgba(c[key.get(wd.kind, "window_part")], ov.window_opacity)
            for y, x0, x1 in self._row_spans(rows, total_hours, wd.start, wd.end):
                rects.append(_rect(x0, x1 - x0, y - bar_half_height, y + bar_half_height))
                colors.append(color)
                if wd.p_awake is not None:
                    texts.append((y, (x0 + x1) / 2.0, f"{wd.p_awake:.0%}"))
        if rects:
            self.ax.add_collection(PolyCollection(rects, facecolors=colors, edgecolors="none",
                                                  linewidths=0, zorder=2.6), autolim=False)
        size = row_height_px * 0.7 / self._pt_px()
        if texts and size >= 5:
            fp = self._font(min(size, 9.0))
            for y, x, text in texts:
                self.ax.text(x, y, text, ha="center", va="center",
                             color=self.window_pct_color or c["text"],
                             fontproperties=fp, zorder=6, clip_on=True)

    def _draw_fuzzy(self, rows, total_hours: float, bar_half_height: float, fc, ov):
        """The prediction as P(asleep) per slot: opacity relative to the
        likeliest slot (fully opaque before Prediction opacity), raised to
        the Contrast power, nothing under Hide below; in steps of 1/32 so
        neighbouring slots merge into one rectangle."""
        p = fc.p_asleep
        top = float(p.max()) if len(p) else 0.0
        if top <= 0:
            return
        rgb = to_rgba(self.colors["prediction"])[:3]
        rel = (p / top) ** max(ov.prediction_contrast, 0.1)
        rel[p < ov.prediction_hide] = 0.0
        levels = np.round(rel * 32.0).astype(int)
        step = fc.step_hours
        rects, colors, outline = [], [], []
        for y, x0, x1 in self._row_spans(rows, total_hours, fc.start, fc.end):
            rs = rows[y][0]
            off = (rs - fc.start).total_seconds() / 3600.0  # row start in forecast hours
            i0 = max(int(math.floor((off + x0) / step)), 0)
            i1 = min(int(math.ceil((off + x1) / step)), len(p))
            i = i0
            while i < i1:
                j = i + 1
                while j < i1 and levels[j] == levels[i]:
                    j += 1
                if levels[i] > 0:
                    a = max(i * step - off, x0)
                    b = min(j * step - off, x1)
                    rects.append(_rect(a, b - a, y - bar_half_height, y + bar_half_height))
                    colors.append((*rgb, ov.prediction_opacity * levels[i] / 32.0))
                i = j
            if ov.prediction_style == "fuzzy_outline":
                i = i0
                while i < i1:
                    if p[i] >= 0.5:
                        j = i + 1
                        while j < i1 and p[j] >= 0.5:
                            j += 1
                        a = max(i * step - off, x0)
                        b = min(j * step - off, x1)
                        outline.append(_rect(a, b - a, y - bar_half_height, y + bar_half_height))
                        i = j
                    else:
                        i += 1
        if rects:
            self.ax.add_collection(PolyCollection(rects, facecolors=colors, edgecolors="none",
                                                  linewidths=0, zorder=2), autolim=False)
        if outline:
            self.ax.add_collection(PolyCollection(
                outline, facecolors="none", edgecolors=to_rgba(self.colors["prediction"], 1.0),
                linewidths=0.9, zorder=2.05), autolim=False)

    def forecast_text(self, t: datetime) -> str:
        """", awake 73%" past the log's end with a forecast, else ""."""
        ov = self.overlay
        fc = getattr(ov, "forecast", None) if ov is not None else None
        if fc is None:
            return ""
        p = fc.p_awake_at(t)
        return "" if p is None else f"  awake {p:.0%}"

    def _draw_marks(self, rows, bar_half_height: float):
        """Hatching over the asleep bars of marked pairs (self.marks: pair
        index -> mark): / alarm, \\ delayed, x both."""
        import bisect
        ts = self._ts
        by_mark: dict[str, list] = {}
        for row_i, (row_start, segs) in enumerate(self._last_rows):
            for seg_start, seg_end, state in segs:
                if state != "asleep":
                    continue
                i = bisect.bisect_right(ts, seg_start) - 1
                mark = self.marks.get(i // 2) if i >= 0 else None
                if mark:
                    x = (seg_start - row_start).total_seconds() / 3600.0
                    w = (seg_end - seg_start).total_seconds() / 3600.0
                    by_mark.setdefault(mark, []).append(
                        _rect(x, w, row_i - bar_half_height, row_i + bar_half_height))
        color = self.colors.get("marked", "#e05050")
        for mark, rects in by_mark.items():
            self.ax.add_collection(PolyCollection(
                rects, facecolors="none", edgecolors=color, linewidths=0,
                hatch=MARK_HATCH.get(mark, "xx"), zorder=2), autolim=False)

    def _row_stats(self, display_log, all_rows, day: timedelta):
        """row_stats for every row of the chart, kept for scrolling."""
        ts = display_log.timestamps
        key = (id(all_rows), len(all_rows), id(self.main_onsets), len(self.main_onsets), day,
               self.row_stats_mode, id(ts), len(ts))
        if self._row_stats_cache[0] != key:
            stats = row_stats(ts, self.main_onsets, [rs for rs, _ in all_rows], day,
                              7 if self.row_stats_mode == "average" else 1)
            self._row_stats_cache = (key, stats)
        return self._row_stats_cache[1]

    def render(self, display_log, display_tz: TimezoneSettings,
               config: ChartConfig, row_offset: int, row_count: int, row_height_px: int,
               local_tz: TimezoneSettings | None = None):
        """`display_log` is anything with a `.timestamps` list already
        converted to display civil time (see to_display_log())."""
        ax = self.ax
        c = self.colors
        self._bg = None  # invalidate crosshair background until we redraw it below
        # The frame (hour axis, its ticks and grid lines, title, spines,
        # margins, the crosshair and selection artists) only changes with
        # these; a scroll keeps them and replaces just the rows' artists
        # (ax.clear() and new ticks were most of a scroll step's time).
        frame_key = (config.days_per_line, float(config.day_length_hours), config.tick_style,
                     config.day_name, display_tz.label(), tuple(sorted(c.items())),
                     self.font_pt, self.tick_pt, self.title_pt, self.day_line_width,
                     self.label_opacity, self.row_stats_mode != "off", self.left_margin_px,
                     self.width(), self.height(), self.fig.dpi)
        keep_frame = frame_key == getattr(self, "_frame_key", None)
        if keep_frame:
            for artist in self._row_artists:
                try:
                    artist.remove()
                except (ValueError, NotImplementedError):
                    pass
        else:
            ax.clear()
            ax.set_facecolor(c["background"])
        self._row_artists = []
        before = set(ax.get_children())

        all_rows = build_rows(display_log, config)
        rows = all_rows[row_offset: row_offset + row_count]

        dpl = config.days_per_line
        scale = self.font_pt / BASE_FONT_PT

        def fs(base_pt: float) -> float:
            return base_pt * scale

        day_len = float(config.day_length_hours)
        normalized = abs(day_len - 24.0) > 1e-9
        total_hours = dpl * day_len
        self._last_total_hours = total_hours

        # ~1px gap between rows, expressed as a fraction of the data-unit
        # row height (1.0), so the gap stays visually ~1px at any zoom level
        # instead of scaling proportionally with the row.
        gap_frac = min(0.4, self.row_gap_px / max(row_height_px, 1))
        bar_half_height = (1.0 - gap_frac) / 2.0
        self._bar_half_height = bar_half_height
        self._display_tz = display_tz
        self._local_tz = local_tz
        self._ts = list(display_log.timestamps)

        color_map = {"asleep": c["asleep"], "awake": c["awake"], "unlogged": c["unlogged"],
                     "unpredicted": c["unpredicted"]}
        # Past the log's end, the rows run on to the prediction's end
        # (config.extend_until); anything after that is "unlogged and
        # unpredicted" (its own color, Ragnar's ask).
        log_end = display_log.timestamps[-1] if display_log.timestamps else None
        pred_end = config.extend_until if (log_end is not None and config.extend_until
                                           and config.extend_until > log_end) else log_end
        self._last_rows = []
        # Rows thinner than the label font: label only every label_step-th
        # day (and always the 1st of the month), so the labels don't overlap.
        label_pt = fs(8)
        label_step = max(1, math.ceil(label_pt * 1.2 * self._pt_px() / max(row_height_px, 1)))
        if self.label_fit_rows:  # paper: every row's date, at a size that fits the row
            label_pt = min(self.label_max_pt or label_pt, row_height_px * 0.92 / self._pt_px())
            label_step = 1
        # DST labels: inside the row, like the dates (paper: a bit smaller than them).
        dst_pt = min(fs(7), label_pt * 0.9) if self.label_fit_rows else fs(7)
        label_kw = {}
        if self.left_margin_px is not None:  # paper: 3 pt left of the chart at any scale
            from matplotlib.transforms import offset_copy
            label_kw["transform"] = offset_copy(ax.transData, fig=self.fig, x=-3, y=0,
                                                units="points")

        # Every bar of one color, over all shown rows, goes into one
        # collection (far cheaper to build and draw than one per row).
        bars_by_color: dict[str, list] = {}
        dst_tints: list = []
        today_date = display_tz.from_utc(datetime.now(timezone.utc)).date()
        # Rows overlap (double plot: each row starts a day after the one
        # above): today's row is the one up to the next row's start.
        row_step = rows[1][0] - rows[0][0] if len(rows) > 1 else timedelta(hours=total_hours)
        for row_i, (row_start, segments) in enumerate(rows):
            y = row_i
            y0, y1 = y - bar_half_height, y + bar_half_height
            segs_with_state = []
            for seg_start0, seg_end0 in segments:
                state0 = segment_state(display_log, seg_start0)
                parts = [(seg_start0, seg_end0, state0)]
                if state0 == "unlogged" and pred_end is not None and seg_end0 > pred_end \
                        and seg_start0 >= log_end:
                    parts = [(seg_start0, pred_end, "unlogged"), (pred_end, seg_end0, "unpredicted")] \
                        if seg_start0 < pred_end else [(seg_start0, seg_end0, "unpredicted")]
                for seg_start, seg_end, state in parts:
                    hours_start = (seg_start - row_start).total_seconds() / 3600.0
                    hours_width = (seg_end - seg_start).total_seconds() / 3600.0
                    bars_by_color.setdefault(color_map[state], []).append(
                        _rect(hours_start, hours_width, y0, y1))
                    segs_with_state.append((seg_start, seg_end, state))
            self._last_rows.append((row_start, segs_with_state))

            # Today's row: the row (up to the next row's start) that holds today.
            today = bool(self.today_color) and \
                row_start.date() <= today_date < (row_start + row_step).date()
            if row_start.day == 1 or (row_i == 0 and self._row_label_shown(
                    row_start.replace(day=1), label_step, row_start)):
                label = row_start.strftime(D())
            elif self._row_label_shown(row_start, label_step) or today:
                label = row_start.strftime("%d")
            else:
                label = ""
            if label:
                color = c["text"]
                if self.sunday_color and row_start.weekday() == 6:
                    color = self.sunday_color
                if today:
                    color = self.today_color
                ax.text(0 if label_kw else -1, y, label, ha="right", va="center",
                        color=color, fontproperties=self._font(label_pt), **label_kw)

            if local_tz is not None:
                spans, changes = self._local_dst(row_start, row_start + timedelta(hours=total_hours))
                if spans and self.dst_tint_opacity > 0:
                    dst_tints += [_rect((a - row_start).total_seconds() / 3600.0,
                                        (b - a).total_seconds() / 3600.0, y0, y1)
                                  for a, b in spans]
                for when, to_dst in changes:
                    hx = (when - row_start).total_seconds() / 3600.0
                    ax.plot([hx, hx], [y - 0.5, y + 0.5], color=c["dst_label"], linewidth=1.2,
                            linestyle=(0, (2, 1)), zorder=4)
                    ax.text(hx + 0.15, y, "+1h" if to_dst else "\u22121h", ha="left", va="center",
                            color=c["dst_label"], fontproperties=self._font(dst_pt), zorder=4)

        for color, rects in bars_by_color.items():
            ax.add_collection(PolyCollection(rects, facecolors=color, edgecolors="none",
                                             linewidths=0), autolim=False)
        if self.marks:
            self._draw_marks(rows, bar_half_height)
        if dst_tints:
            ax.add_collection(PolyCollection(
                dst_tints, facecolors=to_rgba(c["dst_tint"], self.dst_tint_opacity),
                edgecolors="none", linewidths=0, zorder=3), autolim=False)

        self._draw_overlay(rows, timedelta(hours=day_len), total_hours, bar_half_height,
                           row_height_px)
        if self.row_stats_mode != "off" and rows:
            stats = self._row_stats(display_log, all_rows, timedelta(hours=day_len))
            for row_i in range(len(rows)):
                hours, shift = stats[row_offset + row_i]
                text = (fmt_hm(hours) if hours is not None else "") + (
                    f" {shift:+.0f}" if shift is not None else "")
                if text.strip():
                    ax.text(total_hours * 1.006, row_i, text.strip(), ha="left", va="center",
                            color=c["text"], fontproperties=self._font(fs(7)), clip_on=False)

        self._row_artists = [a for a in ax.get_children() if a not in before]
        ax.set_ylim(len(rows) - 0.5, -0.5)  # invert so row 0 is at top
        if keep_frame:
            self.draw()
            self._bg = self.copy_from_bbox(self.fig.bbox)
            self._blit_overlays()
            return
        self._frame_key = frame_key

        ax.set_xlim(0, total_hours)
        ticks, labels = hour_ticks(day_len, dpl, config.tick_style)
        ax.set_xticks(ticks)
        # Many days per line on a narrow chart (or paper): label every 2nd or
        # 4th tick (12 h / day starts) when the labels wouldn't fit; the
        # ticks and grid lines all stay.
        w_px0 = max(self.width(), 1)
        left0, right0, _t, _b = self._margins()
        tick_gap = (w_px0 - left0 - right0) / max(len(ticks) - 1, 1)
        tick_pt = self.tick_pt or fs(10)
        widest = max(len(t) for t in labels) * tick_pt * 0.62 * self._pt_px() + 4.0
        every = next((k for k in (1, 2, 4) if tick_gap * k >= widest), 4)
        labels = [t if q % every == 0 else "" for q, t in enumerate(labels)]
        ax.set_xticklabels(labels, color=c["text"], fontsize=tick_pt)
        for d in range(dpl + 1):
            # zorder just over the rows' zorder-2 artists (prediction, marks,
            # DST lines): they are added after these lines when a scroll
            # keeps the frame, and equal zorders draw in the order added.
            ax.axvline(d * day_len, color=c["grid_major"], linewidth=self.day_line_width or 1.0,
                       zorder=2.01)
        if self.day_line_width is None:  # paper: only the day lines (the old Sleeplog look)
            for minor in ticks:
                ax.axvline(minor, color=c["grid_minor"], linewidth=0.5, zorder=0)

        ax.set_ylim(len(rows) - 0.5, -0.5)  # invert so row 0 is at top
        ax.set_yticks([])
        title = f"Sleep chart (Display: {display_tz.label()})"
        if normalized and config.day_name:
            title = (f"Sleep chart in {config.day_name} days of {fmt_hms(day_len, 3)} "
                     f"(Display: {display_tz.label()})")
        elif normalized:
            title = f"Sleep chart, normalized to a {fmt_hms(day_len, 3)} day (Display: {display_tz.label()})"
        ax.set_title(title, color=c["text"], fontsize=self.title_pt or fs(10))

        for spine in ax.spines.values():
            spine.set_color(c["grid_major"])

        # Fixed pixel margins (not tight_layout -- that's an expensive full
        # layout solve we don't want running on every scroll/resize tick).
        w_px, h_px = max(self.width(), 1), max(self.height(), 1)
        left, right, top, bottom = self._margins()
        self.fig.subplots_adjust(
            left=min(left / w_px, 0.5),
            right=1 - right / w_px,
            top=1 - min(top / h_px, 0.4),
            bottom=min(bottom / h_px, 0.4),
        )

        # (Re)create the crosshair artists after clear(); animated=True keeps
        # them out of this normal draw so the background snapshot below is
        # clean, then we blit them in on top for cheap hover updates.
        self._crosshair_line = ax.axvline(0, color=c["crosshair"], linewidth=1, animated=True, visible=False)
        # The label: time (+ offset), and on the normalized chart the Non-24
        # time in its own color, side by side on one background box.
        self._day_len, self._tick_style = day_len, config.tick_style
        self._crosshair_text = TextArea(
            "", textprops=dict(color=c["crosshair_label_text"], fontsize=fs(8)))
        parts = [self._crosshair_text]
        self._crosshair_n24 = None
        if normalized:
            self._crosshair_n24 = TextArea(
                "", textprops=dict(color=c["crosshair_label_n24"], fontsize=fs(8)))
            parts.append(self._crosshair_n24)
        packer = HPacker(children=parts, sep=fs(6), pad=0, align="baseline")
        self._crosshair_box = AnnotationBbox(
            packer, (0, -0.8), xycoords="data", box_alignment=(0.5, 0.0), frameon=True,
            pad=0.3, annotation_clip=False, animated=True, visible=False,
            bboxprops=dict(boxstyle="round", edgecolor="none",
                           facecolor=to_rgba(c["crosshair_label_bg"], self.label_opacity)))
        ax.add_artist(self._crosshair_box)

        self._selection_artist = PolyCollection([], animated=True, **self._selection_props())
        ax.add_collection(self._selection_artist, autolim=False)

        self.draw()
        self._bg = self.copy_from_bbox(self.fig.bbox)
        self._blit_overlays()
