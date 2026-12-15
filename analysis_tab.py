"""
AnalysisTab (the Graphs tab): a grid of analysis plots (rows x columns from Settings ->
Analysis -> Plot grid, 1x1 up to 8x8). The Data range (All / Selection /
Last N days) and a "Link x axes" checkbox (a copy of the setting) on top
are shared by every plot; each plot cell (PlotCell) has its own Plot and
Show checkboxes (Sleep / Naps / Wake / Non-24 day length, any combination) and a Reset view button above
its canvas, and Y axis auto range / Auto range (fit once) plus a stats line below. Numbers
come from MainWindow.analysis() (analysis.py), colors from the theme's
"plot" group, the look (bin width, lines, points) from the theme's look.

Plots (plot_layers + draw_plot):
  - Duration histogram: how long sleeps (main sleeps when naps are
    ignored) or wake periods last, with mean and median lines.
  - Time of day histogram: when you fall asleep (Sleep) or wake up (Wake),
    over the 24 h clock (display time zone).
  - Time of day rose / circle: the same on a 24 h clock face (00:00 at the
    top, clockwise, 12:00 at the bottom), as petals or as an outline, plus
    Time asleep (on how many days you were asleep at each time of day).
    No selection; the wheel inside the circle scales it around its center
    (the outer edge moves), outside the circle it raises / lowers the inner
    radius (amplifies differences; the center then shows that value); rings
    at 1-2-5 steps. Reset view undoes it. Crosshair: a line from the center to the
    pointer and the bin's values (bottom right).
  - Moon phase rose / circle: the same on a lunar month (new moon at the
    top, clockwise, full moon at the bottom): the moon phase when falling
    asleep / waking up; Time asleep = hours asleep per day at each phase.
  - Length vs. time falling asleep / waking up rose / circle: the 24 h
    clock face; radius = mean length of the sleeps (wakes, naps...) that
    start / end in each bin; the circle also has a point per sleep.
  - Date-crossing chart: one row per main sleep, one column per 24 h day;
    the column steps right as sleeps move past midnight (staircase_layers
    has the rule). Naps and short wakes on the rows; the wheel zooms both
    axes and dragging selects a rectangle.
  - Length vs. time falling asleep / waking up: scatter of the clock time
    of that moment against the length of the sleep (Sleep) or of the time
    awake right before falling asleep / right after waking up (Wake).
  - Length over dates: each sleep's or wake's length over time, with a
    moving average line (Settings -> Analysis -> Moving average).
  - Quality vs. sleep length / short wakes / time falling asleep / hours
    awake before, Quality over dates: each rated sleep's Sleep quality
    (0-10) or Dream quality (the dreams' mood, -5..+5) from the Sleep
    table; unrated sleeps are left out (ratings are usually sparse).
    These show only the Sleep quality / Dream quality checkboxes.
Several kinds ticked are drawn on the same axes; histograms then either
overlap (shorter bars in front, so every height shows) or sit side by side,
per the theme's Histograms setting. "Non-24 day length" (main sleep onset
to the next) is offered on Length over dates (its moving average is the
day length over time) and the Duration histogram.

Mouse, in a plot:
  - Left-drag selects: in the plot an x range (on histograms snapped
    outward to whole bins), or on scatter / line plots with Y axis auto
    range off a rectangle (x and y range); below the x axis always an x
    range; left of
    the y axis it sets the y view to the dragged range (Auto range off).
    The stats line describes what's selected. A click inside the selection
    zooms to it (x, and y for a rectangle); a click outside clears it.
  - Wheel zooms around the pointer: over the plot along x (with Y axis
    auto range off, scatter / line plots along both); below the x axis
    along x only; left of the y axis, or with Ctrl, along y only (which
    turns Y axis auto range off).
  - Right-drag pans (x, and y when Auto range is off). A right-click that
    moves no more than the Right-drag tolerance opens the menu on release:
    Select in chart / Select in Sleep log (every sleep, wake or Non-24
    day behind the selected bars or points, as one or more block ranges;
    replaces the selection there and scrolls to the first; stays on this
    tab); Zoom to selection; Reset view; Clear plot selection.
  - Crosshair (the tab's checkbox, plot_crosshair): a thin vertical line
    at the pointer; where it crosses a trend, average or fit line (gid
    TRACK_GID), a dashed line to the y axis and that line's value at the
    top right (left of the legend if that is up there), in its color.
    Blitted over the picture saved on each draw (draw_event). On
    histograms the bin under the line shows its info box at any height.
  - Auto range on: y follows what's visible. Off: y stays put, and Set
    range fits it once. Reset view shows everything again.
  - Link x axes: zooming, panning and x selections in one plot do the
    same in every plot with the same kind of x axis (dates, time of day,
    length).
The view is kept when a plot redraws with new data; changing the plot type
resets it. A plot's range selection is dropped when it redraws.

The tab redraws only while it is visible (on showing, log, selection or
setting changes). Each cell's Plot / Show choice is working state, saved
quietly (settings.analysis_cells); data range, views and Auto range are not
saved.
"""
from __future__ import annotations

from dateformat import D, DT

import math
import statistics
import textwrap
import time
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter, date2num, num2date
from matplotlib.collections import LineCollection, PathCollection, PolyCollection
from matplotlib.colors import to_rgba
from matplotlib.container import BarContainer
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.text import Annotation
from matplotlib.offsetbox import AnchoredOffsetbox, TextArea, VPacker
from matplotlib.patches import Patch, Rectangle
from matplotlib.ticker import FuncFormatter, Locator, MaxNLocator
from matplotlib.transforms import offset_copy
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton,
    QProgressBar, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

import analysis as A
from custom_widgets import busy_tick

if TYPE_CHECKING:
    from main_window import MainWindow

HIST_DURATION = "Duration histogram"
HIST_LOGLEN = "Duration histogram (log scale)"
HIST_CLOCK = "Time of day histogram"
# The time of day histogram on a 24 h clock face (00:00 at the top,
# clockwise, 12:00 at the bottom): petals (rose) or an outline (circle).
ROSE_CLOCK = "Time of day rose"
CIRCLE_CLOCK = "Time of day circle"
# The same on a lunar month: new moon at the top, clockwise, full moon at
# the bottom (moon phase at falling asleep / waking up; Time asleep: hours
# asleep per day at each phase).
ROSE_MOON = "Moon phase rose"
CIRCLE_MOON = "Moon phase circle"
MOON_POLAR = {ROSE_MOON, CIRCLE_MOON}
# Length vs. time falling asleep / waking up on the 24 h clock face: the
# mean length of the sleeps (wakes...) that start / end in each bin, as
# petals (rose) or an outline (circle, which also has a point per sleep).
ROSE_LEN_ASLEEP = "Length vs. time falling asleep rose"
CIRCLE_LEN_ASLEEP = "Length vs. time falling asleep circle"
ROSE_LEN_WAKING = "Length vs. time waking up rose"
CIRCLE_LEN_WAKING = "Length vs. time waking up circle"
LENGTH_POLAR = {ROSE_LEN_ASLEEP, CIRCLE_LEN_ASLEEP, ROSE_LEN_WAKING, CIRCLE_LEN_WAKING}
ROSE_PLOTS = {ROSE_CLOCK, ROSE_MOON, ROSE_LEN_ASLEEP, ROSE_LEN_WAKING}
POLAR_PLOTS = {ROSE_CLOCK, CIRCLE_CLOCK, ROSE_MOON, CIRCLE_MOON, *LENGTH_POLAR}
# One row per main sleep; the column (a 24 h day) moves one to the right
# each time a sleep crosses midnight (see staircase_layers).
STAIRCASE = "Date-crossing chart"
SCATTER_ASLEEP = "Length vs. time falling asleep"
SCATTER_WAKING = "Length vs. time waking up"
SCATTER_DATES = "Length over dates"
SCATTER_PHASE = "Phase shift"
HIST_COUNT = "Count per cycle histogram"
SCATTER_MOON = "Length vs. moon phase"
HIST_MOON = "Moon phase histogram"
PERIODOGRAM = "Periodogram"
CIRCADIAN = "Circadian (hours since waking)"
TWO_PROCESS = "Two-process model"
NAP_COMP = "Nap compensation"
# Ratings (Sleep log Sleep quality / Dream quality, from Sleepmeter FE):
# each rated sleep's rating (y) against something about that sleep (x).
QUAL_LENGTH = "Quality vs. sleep length"
QUAL_BRIEF = "Quality vs. short wakes"
QUAL_ONSET = "Quality vs. time falling asleep"
QUAL_AWAKE = "Quality vs. hours awake before"
QUAL_DATES = "Quality over dates"
QUALITY_PLOTS = [QUAL_LENGTH, QUAL_BRIEF, QUAL_ONSET, QUAL_AWAKE, QUAL_DATES]
# The plot list's menu (PlotTypeCombo): group -> runs of plots (a line
# between runs). PLOTS is the same, flat (saved choices use these names).
PLOT_MENU = [
    ("Orthogonal (X-Y)", [
        [HIST_DURATION, HIST_LOGLEN, HIST_CLOCK, HIST_COUNT],
        [SCATTER_ASLEEP, SCATTER_WAKING, SCATTER_PHASE, SCATTER_DATES],
        [SCATTER_MOON, HIST_MOON],
        [PERIODOGRAM, CIRCADIAN, TWO_PROCESS, NAP_COMP],
        QUALITY_PLOTS]),
    ("Circle plots", [[CIRCLE_CLOCK, CIRCLE_LEN_ASLEEP, CIRCLE_LEN_WAKING], [CIRCLE_MOON]]),
    ("Rose plots", [[ROSE_CLOCK, ROSE_LEN_ASLEEP, ROSE_LEN_WAKING], [ROSE_MOON]]),
    ("Other", [[STAIRCASE]]),
]
PLOTS = [p for _, runs in PLOT_MENU for run in runs for p in run]
HISTOGRAMS = {HIST_DURATION, HIST_LOGLEN, HIST_CLOCK, HIST_COUNT, HIST_MOON}
# Duration histogram (log scale): x = log10(minutes), bins this many per
# tenfold (2.3% wide: about 1 min at 45 min, 10 min at 7 h), so rounding
# in the logged times (peaks on whole hours, 5-minute marks) shows.
LOG_BINS_PER_DECADE = 100
LOG_TICKS_MIN = [1, 2, 3, 5, 10, 15, 20, 30, 45, 60, 75, 90, 105, 120, 150, 180, 210, 240, 270,
                 300, 330, 360, 390, 420, 450, 480, 540, 600, 660, 720, 840, 960, 1080, 1200,
                 1320, 1440, 1800, 2160, 2880]
MOON_PLOTS = {SCATTER_MOON, HIST_MOON}
MOON_BINS = 16  # Moon phase histogram: bins per lunar month (about 1.85 days each)
TIMELINE_PLOTS = {SCATTER_DATES, TWO_PROCESS, QUAL_DATES}
# Kind of x axis per plot, for Link x axes.
X_KIND = {HIST_DURATION: "length", HIST_LOGLEN: "loglength", HIST_CLOCK: "clock", SCATTER_ASLEEP: "clock",
          SCATTER_WAKING: "clock", SCATTER_PHASE: "clock", SCATTER_DATES: "date", HIST_COUNT: "count",
          SCATTER_MOON: "moon", HIST_MOON: "moon", PERIODOGRAM: "period",
          CIRCADIAN: "awake", TWO_PROCESS: "date", NAP_COMP: "length",
          QUAL_LENGTH: "length", QUAL_BRIEF: "count", QUAL_ONSET: "clock", QUAL_AWAKE: "awake",
          QUAL_DATES: "date", ROSE_CLOCK: "polar", CIRCLE_CLOCK: "polar",
          ROSE_MOON: "moonpolar", CIRCLE_MOON: "moonpolar",
          **{p: "polar" for p in LENGTH_POLAR},
          STAIRCASE: "staircase"}
# What a plot shows (checkboxes, any combination): layer kind -> checkbox text.
KIND_NAMES = {"sleep": "Sleep", "nap": "Naps", "wake": "Wake", "brief": "Short wakes",
              "n24": "Non-24 day length", "asleep": "Time asleep", "moon": "Moon", "sq": "Sleep quality",
              "dq": "Dream quality"}
# The Quality plots show only these (and only they show them); the cell
# hides the other kind's checkboxes.
RATING_KINDS = {"sq", "dq"}
RATING_LIMITS = {"sq": (0.0, 10.0), "dq": (-5.0, 5.0)}
# Count per cycle only counts the ignored items: naps and short wakes.
COUNT_KINDS = {"nap", "brief"}


def kind_fits(kind: str, plot: str, ignore_naps: bool, merge_wakes: bool) -> bool:
    """Can `plot` show `kind`? Non-24 only on N24_PLOTS; Naps / Short wakes
    only while ignored (otherwise they are ordinary sleeps / wakes); Count
    per cycle only Naps and Short wakes; the Quality plots only the ratings."""
    if (plot in QUALITY_PLOTS) != (kind in RATING_KINDS):
        return False
    if plot in QUALITY_PLOTS:
        return True
    if plot in LENGTH_POLAR:  # as the Length vs. time scatter plots
        plot = SCATTER_ASLEEP
    if plot in POLAR_PLOTS or plot == STAIRCASE:
        # Clock faces: as the Time of day histogram, plus Time asleep.
        # Date-crossing chart: sleeps, naps and short wakes on the rows.
        if kind in ("n24", "moon") or (kind == "wake" and plot == STAIRCASE):
            return False
        if kind == "asleep":
            return plot in POLAR_PLOTS
    elif kind == "asleep":
        return False  # time asleep per hour: only on the clock faces
    if plot == HIST_COUNT and kind not in COUNT_KINDS:
        return False
    if plot == NAP_COMP and kind != "nap":
        return False  # naps per cycle against the main sleep
    if plot in (PERIODOGRAM, TWO_PROCESS) and kind in ("wake", "n24", "moon"):
        return False  # one asleep/awake series: wake is its mirror image
    if plot == CIRCADIAN and kind not in ("sleep", "nap"):
        return False  # x is the time awake before a sleep or nap
    if kind == "moon":  # new / full moon lines on Length over dates
        return plot == SCATTER_DATES
    if kind == "n24":
        return plot in N24_PLOTS
    if kind == "nap":
        return ignore_naps or plot == NAP_COMP  # it splits naps off itself
    if kind == "brief":
        return merge_wakes
    return True
# Plots the Non-24 day length (main sleep onset to the next) fits on.
N24_PLOTS = {SCATTER_DATES, HIST_DURATION, HIST_LOGLEN, SCATTER_MOON, HIST_MOON, SCATTER_PHASE,
             SCATTER_ASLEEP, SCATTER_WAKING}
RANGE_ALL, RANGE_SELECTION, RANGE_LAST = "All", "Selection", "Last N days"
GRID_MAX = 8
PROGRESS_DELAY_S = 0.25  # a redraw slower than this shows the progress bar
ZOOM_STEP = 0.8  # view size factor per wheel notch (zooming in)
DASHES = {"solid": "-", "dashed": "--", "dotted": ":", "dashdot": "-."}


def default_cell(i: int) -> list[str]:
    """Choice for a new cell i, varied so a fresh 2x2 grid isn't four copies."""
    return [PLOTS[i % len(PLOTS)], ("Sleep", "Wake")[(i // len(PLOTS)) % 2]]


def parse_kinds(text: str) -> list[str]:
    """Saved kinds ("Sleep+Wake+Non-24 day length"; older files: "Sleep",
    "Wake" or "Sleep + Wake") as layer kinds in KIND_NAMES order."""
    names = {part.strip() for part in str(text).split("+")}
    kinds = [k for k, name in KIND_NAMES.items() if name in names]
    return kinds or ["sleep"]


@dataclass
class Layer:
    """One kind's data in a plot ("sleep", "wake" or "n24": the Non-24 day
    length, from a main sleep's onset to the next one's): x values (hours,
    clock hours or dates), y values for scatters, and the period behind
    each point."""
    kind: str
    xs: list = field(default_factory=list)
    ys: list[float] = field(default_factory=list)
    periods: list[A.Period] = field(default_factory=list)
    pg: A.Periodogram | None = None  # Periodogram: x = period hours, y = power
    parts: tuple[str, ...] = ()      # Periodogram: the kinds in its series
    model: object = None             # Two-process model: (TwoProcess, curves) or None;
                                     # Time asleep: days covered; Date-crossing: rows
    widths: list[float] = field(default_factory=list)  # Date-crossing chart: bar lengths, hours

    @property
    def sleep(self) -> bool:
        """Asleep (a sleep or a nap), as opposed to wake / Non-24 day."""
        return self.kind in ("sleep", "nap")

    def xnums(self) -> list[float]:
        """x as plain numbers (dates as matplotlib date numbers)."""
        if self.xs and isinstance(self.xs[0], datetime):
            return list(date2num(self.xs))
        return list(self.xs)


def _clock_vs_duration(result: A.LogAnalysis, kind: str, at_onset: bool, start, end,
                       n24_limits: tuple[float, float] = (12.0, 72.0)) -> Layer:
    """Clock hour of falling asleep (at_onset) or waking up of each main
    sleep (or nap) in range, against its length, or for Wake the time
    awake right before falling asleep / right after waking up. Non-24: each
    day (n24_periods: a day's first onset to the next day's; a split night
    is one day) against the clock time of its first sleep's onset / wake-up.
    Without split nights that is the sleep + the wake after it."""
    if kind == "n24":
        layer = Layer("n24")
        for day in n24_periods(result, start, end, n24_limits):
            first = next((p for p in result.main_sleeps if p.start_utc == day.start_utc), None)
            if first is None:
                continue
            layer.xs.append(A.clock_hours(first.start if at_onset else first.end))
            layer.ys.append(day.hours)
            layer.periods.append(day)
        return layer
    sleep = kind == "sleep"
    if kind in ("nap", "brief"):
        layer = Layer(kind)
        for s in (result.naps if kind == "nap" else result.brief):
            if A.in_range(s.start, start, end):
                layer.xs.append(A.clock_hours(s.start if at_onset else s.end))
                layer.ys.append(s.hours)
                layer.periods.append(s)
        return layer
    mains = result.main_sleeps
    layer = Layer("sleep" if sleep else "wake")
    for j, s in enumerate(mains):
        if not A.in_range(s.start, start, end):
            continue
        moment = s.start if at_onset else s.end
        if sleep:
            period = s
        else:
            k = j - 1 if at_onset else j  # wakes[k] runs from mains[k] to mains[k+1]
            if not (0 <= k < len(result.wakes)):
                continue
            period = result.wakes[k]
        layer.xs.append(A.clock_hours(moment))
        layer.ys.append(period.hours)
        layer.periods.append(period)
    return layer


def _since_waking(result: A.LogAnalysis, kind: str, start, end, max_hours: float) -> Layer:
    """Circadian plot: each main sleep (or nap) in range against the hours
    awake before it, from the main sleep before (naps, when ignored, are
    part of that wake, as everywhere). Longer than max_hours (Non-24 days:
    Longest day) = a gap in the log: left out."""
    layer = Layer(kind)
    mains = result.main_sleeps
    if kind == "nap":
        ends = [m.end for m in mains]
        for n in result.naps:
            if not A.in_range(n.start, start, end):
                continue
            i = bisect_left(ends, n.start) - 1
            if i < 0:
                continue
            awake = (n.start - ends[i]).total_seconds() / 3600.0
            if 0 <= awake <= max_hours:
                layer.xs.append(awake)
                layer.ys.append(n.hours)
                layer.periods.append(n)
        return layer
    for j in range(1, len(mains)):
        s = mains[j]
        if not A.in_range(s.start, start, end) or j - 1 >= len(result.wakes):
            continue
        awake = result.wakes[j - 1].hours
        if 0 <= awake <= max_hours:
            layer.xs.append(awake)
            layer.ys.append(s.hours)
            layer.periods.append(s)
    return layer


def _nap_compensation(result: A.LogAnalysis, start, end,
                      limits: tuple[float, float]) -> Layer:
    """Per cycle (main sleep onset to the next; spans outside the Non-24
    day limits are gaps): x = the main sleep's length, y = the naps in the
    cycle, minutes in all. The period behind a point = the cycle."""
    layer = Layer("nap")
    if not result.ignore_naps:
        # Naps aren't split off for the rest of the app: split them off here
        # by the same limit (Settings -> Sleep / wake handling -> Naps: shorter than).
        limit = result.nap_max_minutes / 60.0
        result = replace(result, main_sleeps=[p for p in result.sleeps if p.hours >= limit],
                         naps=[p for p in result.sleeps if p.hours < limit])
    starts = sorted(p.start for p in result.naps)
    by_start = {p.start: p for p in result.naps}
    mains = {p.start: p for p in result.main_sleeps}
    for day in n24_periods(result, start, end, limits):
        main = mains.get(day.start)
        if main is None:
            continue
        i, j = bisect_left(starts, day.start), bisect_left(starts, day.end)
        layer.xs.append(main.episode_hours)  # its own length: naps added would count twice
        layer.ys.append(sum(by_start[t].hours for t in starts[i:j]) * 60.0)
        layer.periods.append(day)
    return layer


def _quality_layer(result: A.LogAnalysis, kind: str, plot: str, start, end,
                   max_awake: float) -> Layer:
    """Quality plots: each rated sleep (main sleeps and naps) in range, its
    rating (y: Sleep quality 0..10, or Dream quality, the dreams' mood
    -5..+5) against x: its length, its short wakes (merged ones, Ignore
    short wakes), the clock time falling asleep, the hours awake since the
    main sleep before (over Longest day = a gap: left out), or its date.
    Sleeps without the rating are left out."""
    layer = Layer(kind)
    ends = [m.end for m in result.main_sleeps]
    for p in sorted(result.sleeps, key=lambda q: q.start):
        value = p.sleep_quality if kind == "sq" else p.dream_quality
        if value is None or not A.in_range(p.start, start, end):
            continue
        if plot == QUAL_LENGTH:
            x = p.hours
        elif plot == QUAL_BRIEF:
            x = len(p.brief_wakes)
        elif plot == QUAL_ONSET:
            x = A.clock_hours(p.start)
        elif plot == QUAL_AWAKE:
            i = bisect_left(ends, p.start) - 1
            if i < 0:
                continue
            x = (p.start - ends[i]).total_seconds() / 3600.0
            if not 0 <= x <= max_awake:
                continue
        else:
            x = p.start
        layer.xs.append(x)
        layer.ys.append(float(value))
        layer.periods.append(p)
    return layer


def nap_fit(xs, ys, bin_hours: float = 0.5):
    """Nap compensation: (bin centers, mean nap minutes, counts) per bin of
    main sleep length, and the exponential y = a exp(-b x) fitted to the
    bins with naps (log-linear, weighted by count) as (a, b), or None; and
    the slope (minutes of naps per hour less main sleep) of the straight
    line over 4-8 h, or None."""
    x, y = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    if len(x) == 0:
        return None
    edges = np.arange(0.0, math.ceil(x.max() / bin_hours) * bin_hours + bin_hours, bin_hours)
    counts = np.histogram(x, bins=edges)[0]
    sums = np.histogram(x, bins=edges, weights=y)[0]
    ok = counts > 0
    centers = ((edges[:-1] + edges[1:]) / 2.0)[ok]
    means, counts = sums[ok] / counts[ok], counts[ok]
    expo = None
    pos = means > 0
    if pos.sum() >= 3:
        b, ln_a = np.polyfit(centers[pos], np.log(means[pos]), 1, w=np.sqrt(counts[pos]))
        expo = (float(math.exp(ln_a)), float(-b))
    slope = None
    mid = (x >= 4.0) & (x <= 8.0)
    if mid.sum() >= 5 and np.ptp(x[mid]) > 0:
        slope = float(-np.polyfit(x[mid], y[mid], 1)[0])
    return centers, means, counts, expo, slope


def circadian_lines(xs: list[float], ys: list[float], top: float, bin_hours: float = 1.0):
    """Per bin of hours awake (0..top): (centers, share of the starts in %,
    mean length or nan where fewer than 2)."""
    edges = np.arange(0.0, top + bin_hours, bin_hours)
    x, y = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
    counts = np.histogram(x, bins=edges)[0]
    sums = np.histogram(x, bins=edges, weights=y)[0]
    share = counts / max(len(x), 1) * 100.0
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(counts >= 2, sums / np.maximum(counts, 1), np.nan)
    return (edges[:-1] + edges[1:]) / 2.0, share, mean


def breakeven_point(centers, mean, day: float) -> tuple[float, float] | None:
    """Where the mean length line meets awake + asleep = `day`: (hours
    awake, sleep length), the last crossing from below (long sleeps after
    long wakes), interpolated; None if it never crosses."""
    f = [m + c - day for c, m in zip(centers, mean)]
    best = None
    for i in range(len(f) - 1):
        a, b = f[i], f[i + 1]
        if np.isnan(a) or np.isnan(b) or (a > 0) == (b > 0):
            continue
        t = a / (a - b)
        xc = centers[i] + t * (centers[i + 1] - centers[i])
        best = (xc, day - xc)
    return best


def n24_periods(result: A.LogAnalysis, start, end,
                limits: tuple[float, float] = (12.0, 72.0)) -> list[A.Period]:
    """Non-24 days: from each day's first main sleep onset to the next
    day's (A.day_spans: a split night is one day; in range by its start),
    leaving out gaps longer than `limits` allows (hours: Settings
    -> Sleep / wake handling -> Non-24 days), which are taken as gaps in the log."""
    out = []
    for a, b in A.day_spans(result.main_sleeps, limits):
        if A.in_range(a.start, start, end):
            out.append(A.Period("n24", a.start_utc, b.start_utc, a.start, b.start, a.pair_index,
                                a.cycle_index))
    return out


def _count_per_cycle(result: A.LogAnalysis, kind: str, start, end,
                     limits: tuple[float, float]) -> Layer:
    """How many naps / short wakes start in each cycle (main sleep onset to
    the next, as the Non-24 days: spans outside `limits` are gaps). x = the
    count, the period behind it = the cycle."""
    items = sorted(p.start for p in (result.naps if kind == "nap" else result.brief))
    layer = Layer(kind)
    for day in n24_periods(result, start, end, limits):
        n = bisect_left(items, day.end) - bisect_left(items, day.start)
        layer.xs.append(n)
        layer.periods.append(day)
    return layer


def periodogram_layer(kinds: list[str], result: A.LogAnalysis, start, end,
                      o: "PlotOptions") -> Layer:
    """The Periodogram's one layer: the asleep/awake series of the main
    sleeps (Sleep), plus the ignored naps (Naps), less the ignored short
    wakes (Short wakes), in the data range."""
    pool = []
    if "sleep" in kinds:
        pool += result.main_sleeps
    if "nap" in kinds and result.ignore_naps:
        pool += result.naps
    sleeps = [p for p in pool if A.in_range(p.start, start, end)]
    cut = ([p for p in result.brief if A.in_range(p.start, start, end)]
           if "brief" in kinds and result.merge_wakes else [])
    spans = None
    if isinstance(start, A.TimeRanges) and o.to_utc is not None:
        spans = [(o.to_utc(a), o.to_utc(b)) for a, b in start.spans]
    lo, hi = o.pg_range
    pg = A.periodogram(sleeps, cut, spans, o.pg_method, lo, hi, o.n24_limits[1])
    parts = tuple(k for k in ("sleep", "nap", "brief") if k in kinds
                  and (k == "sleep" or (result.ignore_naps if k == "nap" else result.merge_wakes)))
    return Layer("sleep", list(pg.periods), list(pg.power), pg=pg, parts=parts)


def two_process_layer(kinds: list[str], result: A.LogAnalysis, start, end,
                      o: "PlotOptions") -> Layer:
    """Two-process model plot: the model fitted to the main sleeps in range
    (plus naps with Naps, less short wakes with Short wakes), its sleep
    pressure and thresholds over the range and run on for Predicted days.
    x = the sleeps' starts (for selections)."""
    mains = [p for p in result.main_sleeps if A.in_range(p.start, start, end)]
    pool = list(mains)
    if "nap" in kinds and result.ignore_naps:
        pool += [p for p in result.naps if A.in_range(p.start, start, end)]
    cut = ([p for p in result.brief if A.in_range(p.start, start, end)]
           if "brief" in kinds and result.merge_wakes else [])
    parts = tuple(k for k in ("sleep", "nap", "brief") if k in kinds
                  and (k == "sleep" or (result.ignore_naps if k == "nap" else result.merge_wakes)))
    pool.sort(key=lambda p: p.start_utc)
    layer = Layer("sleep", [p.start for p in pool], [0.5] * len(pool), pool, parts=parts)
    model = A.two_process_model(mains, pool, cut, o.n24_limits) if len(pool) >= 3 else None
    if model is not None:
        layer.model = (model, A.two_process_curves(model, pool, cut, o.predict_days * 24.0))
    return layer


def _asleep_layer(result: A.LogAnalysis, start, end) -> Layer:
    """Time asleep per minute of the day: ys[m] = on how many days you were
    asleep at clock minute m (sleeps and naps, short wakes cut out when
    they are ignored), over the sleeps starting in range; model = the days
    those sleeps span (first falling asleep to last waking up)."""
    got = _asleep_minutes(result, start, end, False)
    if got is None:
        return Layer("asleep")
    sleeps, first, last, t0, asleep = got
    n = len(asleep)
    folded = np.zeros(-(-n // 1440) * 1440, dtype=np.int64)
    folded[:n] = asleep
    per_minute = folded.reshape(-1, 1440).sum(axis=0)
    days = max((last - first).total_seconds() / 86400.0, 1.0 / 1440.0)
    return Layer("asleep", [], [float(v) for v in per_minute], sleeps, model=days)


def _asleep_minutes(result: A.LogAnalysis, start, end, utc: bool):
    """(sleeps, first, last, t0, asleep): asleep[m] = 1 if asleep in minute m
    after t0 (midnight before the first sleep), for the sleeps starting in
    range (sleeps and naps, merged short wakes cut out); display time, or
    UTC when `utc`. None without sleeps."""
    sleeps = [p for p in result.sleeps if A.in_range(p.start, start, end)]
    if not sleeps:
        return None
    a_of = (lambda p: p.start_utc) if utc else (lambda p: p.start)
    b_of = (lambda p: p.end_utc) if utc else (lambda p: p.end)
    first = min(a_of(p) for p in sleeps)
    last = max(b_of(p) for p in sleeps)
    t0 = first.replace(hour=0, minute=0, second=0, microsecond=0)
    n = int((last - t0).total_seconds() // 60) + 1
    diff = np.zeros(n + 1, dtype=np.int32)

    def add(a: datetime, b: datetime, v: int):
        i = min(max(int((a - t0).total_seconds() // 60), 0), n)
        j = min(max(int((b - t0).total_seconds() // 60), 0), n)
        if j > i:
            diff[i] += v
            diff[j] -= v

    for p in sleeps:
        add(a_of(p), b_of(p), 1)
    if result.merge_wakes:  # merged short wakes inside the sleeps are awake
        for b in result.brief:
            if A.in_range(b.start, start, end) and first <= a_of(b) <= last:
                add(a_of(b), b_of(b), -1)
    asleep = np.clip(np.cumsum(diff)[:n], 0, 1)  # overlapping entries count once
    return sleeps, first, last, t0, asleep


def _moon_asleep_layer(result: A.LogAnalysis, start, end) -> Layer:
    """Time asleep by moon phase: ys[d] = hours asleep per 24 h while the
    Moon's elongation was in degree d (0 = new, 180 = full), over the time
    from the first sleep to the last waking up; model = those days."""
    got = _asleep_minutes(result, start, end, True)
    if got is None:
        return Layer("asleep")
    sleeps, first, last, t0, asleep = got
    i0 = int((first - t0).total_seconds() // 60)
    asleep = asleep[i0:]
    n = len(asleep)
    # The elongation every hour, unwrapped and interpolated to the minutes
    # (it moves about half a degree an hour).
    hours = np.arange(0, n // 60 + 2) * 60.0
    elong = np.unwrap(np.radians([A.moon_elongation(first + timedelta(minutes=float(m)))
                                  for m in hours]))
    deg = np.degrees(np.interp(np.arange(n, dtype=float), hours, elong)) % 360.0
    idx = np.minimum(deg.astype(np.int64), 359)
    total = np.bincount(idx, minlength=360).astype(float)
    sleep = np.bincount(idx, weights=asleep.astype(float), minlength=360)
    with np.errstate(invalid="ignore", divide="ignore"):
        per_day = np.where(total > 0, 24.0 * sleep / total, np.nan)
    days = max((last - first).total_seconds() / 86400.0, 1.0 / 1440.0)
    return Layer("asleep", [], [float(v) for v in per_day], sleeps, model=days)


# Date-crossing chart: where each sleep's middle goes (settings.stair_track).
STAIR_TRACKS = {"actual": "Each sleep's own day", "mean": "Running mean",
                "median": "Running median", "ema": "Exponential average",
                "periodogram": "Periodogram peak"}


def _two_sided_ema(values: np.ndarray, day: np.ndarray, tau_days: float) -> np.ndarray:
    """Exponential average of `values` (at day numbers `day`) with a time
    constant of tau_days, run forward and backward and the two averaged,
    so it follows the data without lagging behind it (a one-way average
    trails a drift by about tau days). Weights fall off by exp(-days/tau)."""
    n = len(values)
    fwd, bwd = np.empty(n), np.empty(n)
    fwd[0] = values[0]
    for i in range(1, n):
        keep = math.exp(-max(day[i] - day[i - 1], 0.0) / tau_days)
        fwd[i] = keep * fwd[i - 1] + (1.0 - keep) * values[i]
    bwd[-1] = values[-1]
    for i in range(n - 2, -1, -1):
        keep = math.exp(-max(day[i + 1] - day[i], 0.0) / tau_days)
        bwd[i] = keep * bwd[i + 1] + (1.0 - keep) * values[i]
    return (fwd + bwd) / 2.0


def _smoothed_anchors(mains: list[A.Period], anchors: list[float], day_no: list[int],
                      track: str, days: int, pg: tuple | None) -> list[float]:
    """Each sleep's middle (x, hours) moved by whole days to lie nearest a
    smoothed track through the actual ones (`anchors`, by day number):
    their running mean or median over `days` days around it, their
    exponential average with a time constant of `days` days, or for the
    Periodogram peak a line drifting by (peak - 24 h) per day, put through
    the running median of the anchors less that drift (the peak of the
    sleeps shown, from Settings -> Graphs -> Periodogram; actual places
    without one)."""
    a = np.asarray(anchors, dtype=float)
    d = np.asarray(day_no, dtype=float)
    half = max(int(days), 1) / 2.0
    slope = 0.0
    if track == "periodogram":
        peak = A.periodogram_peak(mains, pg) if pg is not None else None
        if peak is None:
            return anchors
        slope = peak[0] - 24.0
    resid = a - slope * d
    if track == "ema":
        levels = _two_sided_ema(resid, d, max(float(days), 0.5))
    out = []
    for i in range(len(a)):
        if track == "ema":
            level = levels[i]
        else:
            sel = np.abs(d - d[i]) <= half
            level = np.mean(resid[sel]) if track == "mean" else np.median(resid[sel])
        target = level + slope * d[i]
        out.append(float(a[i] + 24.0 * round((target - a[i]) / 24.0)))
    return out


def staircase_layers(kinds: list[str], result: A.LogAnalysis, start, end,
                     oldest_top: bool = True,
                     limits: tuple[float, float] = (12.0, 72.0), track: str = "actual",
                     track_days: int = 7, pg: tuple | None = None) -> list[Layer]:
    """Date-crossing chart: one row per main sleep. x = hours from the left
    edge, a column = one 24 h day, a sleep drawn from its start to its end
    at its clock times, running on into the next column past midnight.
    Where a sleep goes ("follow the drift", Ragnar's choice 2026-12-13):
    each sleep's anchor is its middle (main sleeps are already joined over
    ignored short wakes). It moves on from the anchor before by the time
    between them less 24 h per day in between, the days counted exactly as
    the Statistics' Cycle mean counts them (analysis.day_starts, with the
    Non-24 day limits). So the rows drift by (day length - 24 h) per day:
    a day over 24 h drifts right and steps one column right past
    midnight, under 24 h drifts left and steps left, and 24 h stays in its
    column (or pair of columns). `track` other than "actual" (STAIR_TRACKS)
    places each sleep instead at its clock time moved by whole days to lie
    nearest a smoothed track (see _smoothed_anchors), so its own position
    shows as a wiggle around the trend. Columns are renumbered so the
    leftmost is the first.
    Naps go on the first row whose dates (its sleep's start to end date)
    include the nap's date, at that date's column; short wakes on the row
    of the sleep they are in. y = row; oldest_top puts the first sleep on
    the top row (largest y), else at the bottom (y = 0). Every layer's model
    is {"rows": start times by y, "cols": columns, "crossed": sleeps that
    crossed midnight}; widths are the bar lengths in hours."""
    mains = [p for p in result.main_sleeps if A.in_range(p.start, start, end)]
    n = len(mains)
    # Day numbers exactly as the Statistics' Cycle mean and tau count them
    # (analysis.day_starts): a day starts once the shortest Non-24 day has
    # passed since the onset that started the day before; up to the longest
    # day it is one day however long, a split night stays in its day, and a
    # longer span is a gap of that many typical (median) days.
    day_no = [k for k, _h, _day in A.day_starts(mains, limits)]
    x_starts, anchors = [], []
    anchor = prev_mid = None
    for i, p in enumerate(mains):
        mid = p.start + (p.end - p.start) / 2
        if anchor is None:
            anchor = A.clock_hours(mid)
        else:
            # On by the time since the anchor before (display clock, so x
            # stays on the clock) less 24 h per day in between: the drift.
            elapsed = (mid - prev_mid).total_seconds() / 3600.0
            anchor += elapsed - 24.0 * (day_no[i] - day_no[i - 1])
        prev_mid = mid
        anchors.append(anchor)
    if track != "actual" and len(anchors) > 1:
        anchors = _smoothed_anchors(mains, anchors, day_no, track, track_days, pg)
    for p, a in zip(mains, anchors):
        mid = p.start + (p.end - p.start) / 2
        x_starts.append(a - (mid - p.start).total_seconds() / 3600.0)
    shift = 24.0 * math.floor(min(x_starts) / 24.0) if x_starts else 0.0
    rows = []  # (column, start date, end date) per sleep
    crossed = last_col = 0
    for p, x in zip(mains, x_starts):
        col = int(round((x - shift - A.clock_hours(p.start)) / 24.0))
        days = max((p.end.date() - p.start.date()).days, 0)
        rows.append((col, p.start.date(), p.end.date()))
        last_col = max(last_col, col + days)
        crossed += days > 0

    def y_of(i: int) -> float:
        return float(n - 1 - i if oldest_top else i)

    def place(a: datetime, b: datetime, r: int) -> tuple[float, float]:
        """(x, length) of a span from a to b drawn on row r."""
        c = rows[r][0] + (a.date() - rows[r][1]).days
        x0 = c * 24.0 + A.clock_hours(a)
        x1 = (c + (b.date() - a.date()).days) * 24.0 + A.clock_hours(b)
        return x0, max(x1 - x0, 0.0)

    by_y = [None] * n
    for i, p in enumerate(mains):
        by_y[int(y_of(i))] = p.start
    meta = {"rows": by_y, "cols": last_col + 1, "crossed": crossed}
    layers = []
    spans: list[tuple[datetime, datetime, int]] = []  # sleeps and naps with their rows
    if "sleep" in kinds or not ({"nap", "brief"} & set(kinds)):
        layer = Layer("sleep", periods=mains, model=meta)
        for i, p in enumerate(mains):
            x, w = place(p.start, p.end, i)
            layer.xs.append(x)
            layer.widths.append(w)
            layer.ys.append(y_of(i))
        layers.append(layer)
    spans += [(p.start, p.end, i) for i, p in enumerate(mains)]
    if n and result.ignore_naps:
        starts = [r[1] for r in rows]
        naps = Layer("nap", model=meta)
        for q in result.naps:
            if not A.in_range(q.start, start, end):
                continue
            day = q.start.date()
            r = bisect_right(starts, day) - 1  # the last row starting by that date
            while r > 0 and rows[r - 1][2] >= day:
                r -= 1  # an earlier row also reaches that date: the first one
            r = max(r, 0)
            spans.append((q.start, q.end, r))
            if "nap" in kinds:
                x, w = place(q.start, q.end, r)
                naps.xs.append(x)
                naps.widths.append(w)
                naps.ys.append(y_of(r))
                naps.periods.append(q)
        if "nap" in kinds:
            layers.append(naps)
    if n and "brief" in kinds and result.merge_wakes:
        spans.sort(key=lambda t: t[0])
        span_starts = [t[0] for t in spans]
        brief = Layer("brief", model=meta)
        for b in result.brief:
            if not A.in_range(b.start, start, end):
                continue
            k = bisect_right(span_starts, b.start) - 1
            if k < 0 or b.start >= spans[k][1]:
                continue  # not inside a sleep shown here
            x, w = place(b.start, b.end, spans[k][2])
            brief.xs.append(x)
            brief.widths.append(w)
            brief.ys.append(y_of(spans[k][2]))
            brief.periods.append(b)
        layers.append(brief)
    if not layers:
        layers.append(Layer("sleep", model=meta))
    return layers


def plot_layers(plot: str, kinds: list[str], result: A.LogAnalysis, start, end,
                n24_limits: tuple[float, float] = (12.0, 72.0),
                options: "PlotOptions | None" = None) -> list[Layer]:
    """The layers of `kinds` that `plot` can show (kind_fits); Sleep if none
    of them fits (Count per cycle: none)."""
    kinds = [k for k in kinds if k != "moon"
             and kind_fits(k, plot, result.ignore_naps, result.merge_wakes)]
    if not kinds:
        if plot in (HIST_COUNT, NAP_COMP):
            return [Layer("nap")]  # nothing ignored: no naps to count
        kinds = ["sq"] if plot in QUALITY_PLOTS else ["sleep"]
    if plot in QUALITY_PLOTS:
        return [_quality_layer(result, kind, plot, start, end, n24_limits[1]) for kind in kinds]
    if plot == PERIODOGRAM:
        return [periodogram_layer(kinds, result, start, end,
                                  options or PlotOptions({}, "", 0, n24_limits=n24_limits))]
    if plot == TWO_PROCESS:
        return [two_process_layer(kinds, result, start, end,
                                  options or PlotOptions({}, "", 0, n24_limits=n24_limits))]
    if plot == STAIRCASE:
        if options is None:
            return staircase_layers(kinds, result, start, end, True, n24_limits)
        return staircase_layers(kinds, result, start, end, options.stair_oldest_top,
                                options.n24_limits, options.stair_track,
                                options.stair_track_days,
                                (options.pg_method, *options.pg_range, options.n24_limits[1]))
    layers = []
    for kind in kinds:
        sleep = kind == "sleep"
        if kind == "asleep":
            layers.append(_moon_asleep_layer(result, start, end) if plot in MOON_POLAR
                          else _asleep_layer(result, start, end))
        elif plot in MOON_POLAR:  # moon phase (degrees) at falling asleep / waking up
            pool = {"nap": result.naps, "brief": result.brief}.get(kind, result.main_sleeps)
            mains = [p for p in pool if A.in_range(p.start, start, end)]
            onset = kind != "wake"
            layers.append(Layer(kind, [A.moon_elongation(p.start_utc if onset else p.end_utc)
                                       for p in mains], periods=mains))
        elif plot == HIST_COUNT:
            layers.append(_count_per_cycle(result, kind, start, end, n24_limits))
        elif plot == HIST_CLOCK or (plot in POLAR_PLOTS and plot not in LENGTH_POLAR):
            pool = {"nap": result.naps, "brief": result.brief}.get(kind, result.main_sleeps)
            mains = [p for p in pool if A.in_range(p.start, start, end)]
            onset = kind != "wake"
            layers.append(Layer(kind, [A.clock_hours(p.start if onset else p.end) for p in mains],
                                periods=mains))
        elif plot in (SCATTER_ASLEEP, SCATTER_WAKING) or plot in LENGTH_POLAR:
            onset = plot in (SCATTER_ASLEEP, ROSE_LEN_ASLEEP, CIRCLE_LEN_ASLEEP)
            layers.append(_clock_vs_duration(result, kind, onset, start, end, n24_limits))
        elif plot == CIRCADIAN:
            layers.append(_since_waking(result, kind, start, end, n24_limits[1]))
        elif plot == NAP_COMP:
            layers.append(_nap_compensation(result, start, end, n24_limits))
        else:
            if kind == "n24":
                periods = n24_periods(result, start, end, n24_limits)
            elif kind in ("nap", "brief"):
                pool = result.naps if kind == "nap" else result.brief
                periods = [p for p in pool if A.in_range(p.start, start, end)]
            else:
                periods = [p for p in (result.main_sleeps if sleep else result.wakes)
                           if A.in_range(p.start, start, end)]
            if plot == SCATTER_DATES:
                layers.append(Layer(kind, [p.start for p in periods], [p.hours for p in periods],
                                    periods))
            elif plot == SCATTER_PHASE:
                # Each period's start (x) and end (y) clock time. Wakes with
                # Swap off: flipped, so every kind is x = falling asleep,
                # y = waking up (Settings -> Graphs -> Phase shift).
                # Non-24 days: falling asleep (x) against falling asleep the
                # next time (y), never flipped.
                swap = options is None or options.phase_swap_wake
                asleep = kind in ("sleep", "nap", "n24") or swap
                layers.append(Layer(kind, [A.clock_hours(p.start if asleep else p.end)
                                           for p in periods],
                                    [A.clock_hours(p.end if asleep else p.start)
                                     for p in periods], periods))
            elif plot == HIST_LOGLEN:  # log10 of the length in minutes
                periods = [p for p in periods if p.hours > 0]
                layers.append(Layer(kind, [math.log10(p.hours * 60.0) for p in periods],
                                    periods=periods))
            elif plot in MOON_PLOTS:  # moon age at the period's start
                ages = [A.moon_age(p.start_utc) for p in periods]
                layers.append(Layer(kind, ages, [p.hours for p in periods], periods))
            else:
                layers.append(Layer(kind, [p.hours for p in periods], periods=periods))
    return layers


def moving_average(xs: list[datetime], ys: list[float], days: float) -> list[float]:
    """Centered moving average over a time window of `days`."""
    half = timedelta(days=days / 2)
    out = []
    lo = hi = 0
    total = 0.0
    for x in xs:
        while hi < len(xs) and xs[hi] <= x + half:
            total += ys[hi]
            hi += 1
        while xs[lo] < x - half:
            total -= ys[lo]
            lo += 1
        out.append(total / (hi - lo))
    return out


def _layer_name(layer: Layer, plot: str) -> str:
    if layer.kind == "asleep":
        return "days asleep"
    if layer.kind in RATING_KINDS:
        return "rated sleeps" if layer.kind == "sq" else "sleeps with dreams"
    if layer.kind == "n24":
        return "Non-24 days"
    if plot == HIST_COUNT:
        return f"cycles ({'naps' if layer.kind == 'nap' else 'short wakes'})"
    if layer.kind in ("nap", "brief"):
        word = "naps" if layer.kind == "nap" else "short wakes"
        return f"{word} starting" if plot == HIST_CLOCK else word
    if plot == HIST_CLOCK:
        return "falling asleep" if layer.sleep else "waking up"
    if plot == SCATTER_ASLEEP and not layer.sleep:
        return "wake before"
    if plot == SCATTER_WAKING and not layer.sleep:
        return "wake after"
    return "sleep" if layer.sleep else "wake"


@dataclass
class PlotOptions:
    colors: dict[str, str]
    naps_note: str
    small: int                  # 0, 1, 2: font size step for crowded grids
    look: dict = field(default_factory=dict)  # the theme's look (settings_manager.BUILTIN_LOOK)
    ma_enabled: bool = True
    ma_days: int = 7
    n24_limits: tuple[float, float] = (12.0, 72.0)  # hours; outside = a gap
    trend_enabled: bool = True     # least-squares lines on the X-Y scatters
    legends: bool = True           # Plot legends checkbox on the tab
    phase_swap_wake: bool = True   # Phase shift: wakes as (waking up, falling asleep)
    phase_line: str = "trend"      # Phase shift lines: "trend" or "hourly"
    phase_guides: tuple[float, ...] = ()  # Phase shift guide lengths (h), empty = off
    pg_method: str = "lomb_scargle"                 # Periodogram (analysis.PERIODOGRAM_METHODS)
    pg_range: tuple[float, float] = (16.0, 36.0)    # its trial periods, hours
    to_utc: object = None                           # display time -> aware UTC
    day_length: float | None = None                 # Circadian: measured day length (h)
    predict_days: int = 7                           # Two-process model: run on this far
    merge_wakes: bool = False                       # Quality vs. short wakes: counted at all
    circ_bin_minutes: int = 60                      # Time of day rose / circle bins
    moon_rose_bins: int = 16                        # Moon phase rose / circle: bins per month
    moon_icons: bool = True                         # moon icons by the phase labels
    moon_phases: str = "quarters"                   # which phases are labelled (A.MOON_MARKER_SETS)
    moon_view: str = "north"                        # icons seen from (chart_widget.MOON_VIEWS)
    moon_wave_fixed: bool = True                    # Moon wave: top of the view, fixed height
    stair_oldest_top: bool = True                   # Date-crossing chart: first sleep on top
    stair_color_by_length: bool = True              # ... bars colored short / mid / long
    stair_short_hours: float = 7.0
    stair_long_hours: float = 9.0
    stair_middle_mode: str = "fixed"                # STAIR_MIDDLE_MODES
    stair_middle_margin_hours: float = 1.0
    stair_line_min_px: int = 6                      # midnight lines thinned when closer
    stair_track: str = "actual"                     # Date-crossing: STAIR_TRACKS
    stair_track_days: int = 7

    def get(self, key, default):
        return self.look.get(key, default)

    def font_sizes(self) -> tuple[float, float, float]:
        """(title, axis title, tick label) sizes in points: Settings -> Graphs
        -> Plots font sizes (at a 1x1 grid; axis titles 1 pt under the
        title), stepped down for crowded grids."""
        title = float(self.get("plot_title_pt", 10))
        tick = float(self.get("plot_tick_pt", 9))
        step = ((10, 9, 9), (9, 8, 7), (8, 7, 6))[self.small]
        return (title * step[0] / 10.0, title * step[1] / 10.0, tick * step[2] / 9.0)


def hist_edges(plot: str, layers: list[Layer], bin_hours: float) -> np.ndarray:
    """Bin edges from 0: up to 24 h on the clock, else past the longest value."""
    if plot == HIST_MOON:
        return np.linspace(0.0, A.SYNODIC_DAYS, MOON_BINS + 1)
    if plot == HIST_COUNT:  # one bar per whole count, centered on it
        top = max((v for l in layers for v in l.xs), default=0)
        return np.arange(int(top) + 2) - 0.5
    if plot == HIST_LOGLEN:
        vals = [v for l in layers for v in l.xs] or [0.0, 3.0]
        lo = math.floor(min(vals) * LOG_BINS_PER_DECADE) / LOG_BINS_PER_DECADE
        hi = math.ceil(max(vals) * LOG_BINS_PER_DECADE + 1e-9) / LOG_BINS_PER_DECADE
        n = max(1, int(round((hi - lo) * LOG_BINS_PER_DECADE)))
        return lo + np.arange(n + 1) / LOG_BINS_PER_DECADE
    top = 24.0 if plot == HIST_CLOCK else max((v for l in layers for v in l.xs), default=1.0)
    n = max(1, math.ceil(top / bin_hours - 1e-9))
    if plot != HIST_CLOCK and n * bin_hours <= top:
        n += 1  # the longest value sits on an edge: give it a bin
    edges = np.arange(n + 1) * bin_hours
    if plot == HIST_CLOCK:
        edges[-1] = min(edges[-1], 24.0)
    return edges


def set_log_y(ax):
    """Log y axis: plain tick numbers and "(log)" after the axis label."""
    ax.set_yscale("log")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: f"{v:g}"))
    label = ax.get_ylabel()
    if label and not label.endswith("(log)"):
        ax.set_ylabel(f"{label} (log)")


def draw_plot(fig: Figure, ax, plot: str, layers: list[Layer] | None, range_text: str,
              o: PlotOptions, moons: tuple[list[datetime], list[float]] | None = None):
    """Draw one analysis plot. Returns (stats line, histogram (edges,
    [counts per layer]) or None)."""
    c = o.colors
    title_pt, label_pt, tick_pt = o.font_sizes()
    ax.clear()
    fig.set_facecolor(c["background"])
    ax.set_facecolor(c["background"])
    for spine in ax.spines.values():
        spine.set_color(c["grid"])
    ax.tick_params(colors=c["text"], labelcolor=c["text"], labelsize=tick_pt)

    if layers is None:
        ax.text(0.5, 0.5, "Nothing to plot: load or import a sleep log first.",
                ha="center", va="center", color=c["text"], transform=ax.transAxes,
                fontsize=label_pt)
        ax.set_xticks([])
        ax.set_yticks([])
        return "", None
    if plot in POLAR_PLOTS:
        return _draw_polar(fig, ax, plot, layers, range_text, o)
    if plot == STAIRCASE:
        return _draw_staircase(fig, ax, layers, range_text, o)

    both = len(layers) > 1
    words = {"sleep": "sleep", "nap": "nap", "wake": "wake", "brief": "short wake",
             "n24": "Non-24 day", "sq": "sleep quality", "dq": "dream quality"}
    parts = [words[layer.kind] for layer in layers]
    what = (", ".join(parts[:-1]) + " and " + parts[-1]) if both else parts[0]
    what = what[0].upper() + what[1:]
    infos = []
    hist = None

    def color(layer: Layer) -> str:
        return c[layer.kind]

    def label(layer: Layer) -> str:
        if layer.kind in ("n24", "nap", "brief", "sq", "dq"):
            return KIND_NAMES[layer.kind]
        return _layer_name(layer, plot).capitalize()

    if plot in HISTOGRAMS:
        edges = hist_edges(plot, layers, o.get("hist_bin_minutes", 30) / 60.0)
        counts = [np.histogram(layer.xs, bins=edges)[0] for layer in layers]
        hist = (edges, counts)
        lefts, widths = edges[:-1], np.diff(edges)
        bar_kw = dict(align="edge", edgecolor=c["background"], linewidth=0.5)
        if not both:
            ax.bar(lefts, counts[0], widths, color=color(layers[0]), **bar_kw)
        elif o.get("hist_overlap", "front") == "side":
            n = len(layers)
            for i, layer in enumerate(layers):
                ax.bar(lefts + i * widths / n, counts[i], widths / n, color=color(layer), **bar_kw)
        else:
            # Per bin, the tallest bar at the back and each shorter one in
            # front of it: every height shows. Container r holds the r-th
            # tallest bar of each bin.
            front_alpha = o.get("hist_front_opacity_pct", 100) / 100.0
            stack = np.array(counts)                    # layers x bins
            order = np.argsort(-stack, axis=0, kind="stable")  # tallest first
            for r in range(len(layers)):
                idx = order[r]
                heights = stack[idx, np.arange(stack.shape[1])]
                ax.bar(lefts, heights, widths, color=[color(layers[j]) for j in idx],
                       alpha=1.0 if r == 0 else front_alpha, zorder=2 + r, **bar_kw)
        for layer in layers:
            sp = A.Spread.of(layer.xs)
            if plot == HIST_COUNT:
                if sp.n:
                    infos.append(f"{KIND_NAMES[layer.kind]}: {sp.n} cycles, {sum(layer.xs)} in "
                                 f"all, {sp.mean:.2f} per cycle")
            elif plot == HIST_CLOCK:
                infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}")
            elif plot == HIST_MOON:
                infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}"
                             + _rayleigh_text(layer.xs))
            elif plot == HIST_LOGLEN:
                infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}")
            elif sp.n:
                infos.append(f"{sp.n} {_layer_name(layer, plot)}, mean {A.fmt_hm(sp.mean)}, "
                             f"median {A.fmt_hm(sp.median)}"
                             + (f", SD {A.fmt_hm(sp.sd)}" if sp.sd is not None else ""))
            if plot == HIST_DURATION and not both and sp.n:
                for value, style, name in ((sp.mean, "-", "Mean"), (sp.median, "--", "Median")):
                    ax.axvline(value, color=c["text"], linestyle=style, linewidth=1, zorder=4,
                               label=f"{name} {A.fmt_hm(value)}")
        if plot == HIST_MOON:
            _moon_axis(ax, o)
            ax.set_xlabel("Moon phase at the start", color=c["text"], fontsize=label_pt)
            title = f"{what} starts by moon phase"
        elif plot == HIST_COUNT:
            ax.set_xlim(edges[0], edges[-1])
            ax.xaxis.set_major_locator(MaxNLocator(integer=True))
            ax.set_xlabel("How many in one cycle (main sleep onset to the next)",
                          color=c["text"], fontsize=label_pt)
            names = [KIND_NAMES[layer.kind] for layer in layers]
            names = names[:1] + [n.lower() for n in names[1:]]
            title = (" and ".join(names) if names else "Naps / short wakes") + " per cycle"
        elif plot == HIST_LOGLEN:
            ax.set_xlim(edges[0], edges[-1])
            ticks, gap = [], (edges[-1] - edges[0]) / 9.0  # at most about 9 labels
            for m in LOG_TICKS_MIN:
                v = math.log10(m)
                if edges[0] <= v <= edges[-1] and (not ticks or v - math.log10(ticks[-1]) >= gap):
                    ticks.append(m)
            ax.set_xticks([math.log10(m) for m in ticks])
            ax.set_xticklabels([f"{m}m" if m < 60 else A.fmt_hm(m / 60.0) for m in ticks])
            ax.set_xlabel("Length (log scale)", color=c["text"], fontsize=label_pt)
            title = f"{what} length, log scale"
            infos.append(f"bins {100 * (10 ** (1 / LOG_BINS_PER_DECADE) - 1):.1f}% wide: "
                         "peaks on round times come from rounding when logging")
        elif plot == HIST_CLOCK:
            _clock_axis(ax)
            ax.set_xlabel("Time of day", color=c["text"], fontsize=label_pt)
            names = [label(layer) for layer in layers]
            names = [names[0]] + [n[0].lower() + n[1:] if n != KIND_NAMES["n24"] else n
                                  for n in names[1:]]
            title = (", ".join(names[:-1]) + " and " + names[-1] if both else names[0]) + ": time of day"
        else:
            ax.set_xlim(0, edges[-1])
            ax.set_xlabel("Length, hours", color=c["text"], fontsize=label_pt)
            title = f"{what} length"
        ax.set_ylabel("Count", color=c["text"], fontsize=label_pt)
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    elif plot in (SCATTER_ASLEEP, SCATTER_WAKING):
        for layer in layers:
            if layer.xs:
                ax.scatter(layer.xs, layer.ys, s=o.get("scatter_size", 12), color=color(layer),
                           alpha=o.get("scatter_opacity_pct", 70) / 100.0, edgecolors="none",
                           label=label(layer))
            infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}"
                         + (_trend_line(ax, layer, c, o) if o.trend_enabled else ""))
        _clock_axis(ax)
        point = "sleep onset" if plot == SCATTER_ASLEEP else "wake-up time"
        ax.set_xlabel(f"Time of {'falling asleep' if plot == SCATTER_ASLEEP else 'waking up'}",
                      color=c["text"], fontsize=label_pt)
        ax.set_ylabel("Length, hours", color=c["text"], fontsize=label_pt)
        if both:
            title = f"Lengths vs. {point}"
        elif layers[0].kind == "sleep":
            title = f"Sleep length vs. {point}"
        else:
            title = f"{label(layers[0])} vs. {point}"
    elif plot == SCATTER_PHASE:
        if o.phase_guides:
            # Lengths along the guides: start -> end for every layer except
            # wakes flipped by Swap off (and Non-24 days, onset -> onset).
            flips = [layer.kind in ("wake", "brief") and not o.phase_swap_wake
                     for layer in layers if layer.xs]
            _phase_guides(ax, o.phase_guides, bool(flips) and all(flips),
                          c.get("phase_guide", c["grid"]), label_pt)
        for layer in layers:
            if layer.xs:
                ax.scatter(layer.xs, layer.ys, s=o.get("scatter_size", 12), color=color(layer),
                           alpha=o.get("scatter_opacity_pct", 70) / 100.0, edgecolors="none",
                           label=label(layer))
            infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}"
                         + (_trend_line(ax, layer, c, o, phase=True,
                                        flipped=layer.kind in ("wake", "brief")
                                        and not o.phase_swap_wake) if o.trend_enabled
                            else ""))
        _clock_axis(ax)
        ax.set_ylim(0, 24)
        ax.set_yticks(range(0, 25, 3))
        ax.set_yticklabels([f"{h:02d}" for h in range(0, 25, 3)])
        wakes = [layer.kind in ("wake", "brief") for layer in layers]
        days = [layer.kind == "n24" for layer in layers]
        if all(days):
            xl, yl = "Time falling asleep", "Next time falling asleep"
        elif any(days):
            xl, yl = "Start", "End (Non-24 day: next time falling asleep)"
        elif not o.phase_swap_wake or not any(wakes):
            xl, yl = "Time falling asleep", "Time waking up"
        elif all(wakes):
            xl, yl = "Time waking up", "Time falling asleep"
        else:
            xl, yl = "Start (sleep: falling asleep, wake: waking up)", "End"
        ax.set_xlabel(xl, color=c["text"], fontsize=label_pt)
        ax.set_ylabel(yl, color=c["text"], fontsize=label_pt)
        title = "Phase shift"
        if any(wakes) and not o.phase_swap_wake:
            infos.append("Wake / Short wakes: woke up (y), then fell asleep again (x)")
    elif plot == SCATTER_MOON:
        for layer in layers:
            if layer.xs:
                ax.scatter(layer.xs, layer.ys, s=o.get("scatter_size", 12), color=color(layer),
                           alpha=o.get("scatter_opacity_pct", 70) / 100.0, edgecolors="none",
                           label=label(layer))
            r = A.circular_linear_corr([x / A.SYNODIC_DAYS * 360.0 for x in layer.xs], layer.ys)
            infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}"
                         + (f": r = {r[0]:.2f}, p = {_p_text(r[1])}" if r else "")
                         + (_moon_trend(ax, layer, c, o) if o.trend_enabled else ""))
        _moon_axis(ax, o)
        ax.set_xlabel("Moon phase at the start", color=c["text"], fontsize=label_pt)
        ax.set_ylabel("Length, hours", color=c["text"], fontsize=label_pt)
        title = f"{what} length vs. moon phase"
        infos.append("r: circular-linear correlation (0 = none, 1 = fully tied to the phase)")
    elif plot in QUALITY_PLOTS:
        title = _draw_quality(ax, plot, layers, c, o, color, label, infos, what, label_pt)
    elif plot == CIRCADIAN:
        title = _draw_circadian(ax, layers, c, o, color, label, infos, tick_pt, label_pt)
    elif plot == TWO_PROCESS:
        title = _draw_two_process(ax, layers[0], c, infos, label_pt)
    elif plot == NAP_COMP:
        title = _draw_nap_comp(ax, layers[0], c, o, infos, label_pt)
    elif plot == PERIODOGRAM:
        layer = layers[0]
        pg = layer.pg
        name = A.PERIODOGRAM_METHODS.get(pg.method, pg.method)
        title = f"Periodogram ({name})"
        lo, hi = o.pg_range
        ax.set_xlim(min(lo, hi), max(lo, hi))
        if layer.xs:
            if min(lo, hi) < 24.0 < max(lo, hi):
                ax.axvline(24.0, color=c["grid"], linestyle=":", linewidth=1, zorder=1,
                           label="24 h")
            ax.plot(layer.xs, pg.threshold, color=c["text"], linestyle="--", linewidth=0.8,
                    alpha=0.8, zorder=2, label="5% significance level")
            ax.plot(layer.xs, layer.ys, color=c["periodogram"], linewidth=1.2, zorder=3,
                    label="Power by period")
            if pg.peak_hours is not None:
                ax.axvline(pg.peak_hours, color=c["periodogram"], linewidth=0.8, alpha=0.6,
                           zorder=2)
                ax.annotate(A.fmt_hms(pg.peak_hours), (pg.peak_hours, pg.peak_power),
                            xytext=(4, 2), textcoords="offset points", color=c["text"],
                            fontsize=tick_pt, zorder=5)
            sig = ("above" if pg.significant else "below") + " the 5% level"
            series = " + ".join(n for k, n in (("sleep", "sleeps"), ("nap", "naps"))
                                if k in layer.parts) or "nothing"
            if "brief" in layer.parts:
                series += ", short wakes cut out"
            infos.append(series[0].upper() + series[1:] + ": ")
            infos[-1] += (f"peak {A.fmt_hms(pg.peak_hours)} ({pg.peak_hours:.3f} h), {sig}; "
                         f"{pg.days:.1f} days of log, {pg.step_minutes:g}-min samples")
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.set_xlabel("Period, hours", color=c["text"], fontsize=label_pt)
        ax.set_ylabel("Qp" if pg.method == "chi_square" else "Power (normalized)",
                      color=c["text"], fontsize=label_pt)
    else:  # SCATTER_DATES
        for layer in layers:
            kind = layer.kind
            if layer.xs:
                ax.scatter(layer.xs, layer.ys, s=o.get("scatter_size", 12), color=color(layer),
                           alpha=o.get("scatter_opacity_pct", 70) / 100.0, edgecolors="none",
                           label=label(layer))
                if o.ma_enabled:
                    ax.plot(layer.xs, moving_average(layer.xs, layer.ys, o.ma_days),
                            color=c[f"ma_{kind}"], linewidth=o.get(f"ma_{kind}_width", 1.5),
                            linestyle=DASHES.get(o.get(f"ma_{kind}_style", "solid"), "-"),
                            zorder=4, label=f"{label(layer)}: {o.ma_days}-day average",
                            gid=TRACK_GID)
            sp = A.Spread.of(layer.ys)
            infos.append(f"{sp.n} {_layer_name(layer, plot)}, mean {A.fmt_hm(sp.mean)}")
        if any(layer.xs for layer in layers):
            ax.xaxis.set_major_locator(AutoDateLocator(minticks=3, maxticks=8))
            ax.xaxis.set_major_formatter(ConciseDateFormatter(ax.xaxis.get_major_locator()))
        ax.set_xlabel("Date", color=c["text"], fontsize=label_pt)
        ax.set_ylabel("Length, hours", color=c["text"], fontsize=label_pt)
        title = f"{what} length over time"
        if moons:
            # The Moon's lit fraction as a wave along the top of the plot,
            # Moon wave height (share of the y range) from new to full, its
            # crests just under the top edge.
            lo, hi = ax.get_ylim()
            times, lit = moons
            if o.moon_wave_fixed:  # in axes units: stays at the top of any zoomed view
                lo, hi, transform = 0.0, 1.0, ax.get_xaxis_transform()
            else:
                transform = ax.transData
            amp = (hi - lo) * o.get("moon_wave_pct", 25) / 200.0
            mid = hi - (hi - lo) * 0.02 - amp
            ax.plot(times, [mid + amp * (2.0 * f - 1.0) for f in lit], color=c["moon"],
                    linewidth=1.2, alpha=0.9, zorder=1, label="Moon (crest = full, trough = new)",
                    transform=transform)
            if not o.moon_wave_fixed:
                ax.set_ylim(lo, hi)

    ax.set_title(f"{title} ({range_text})", color=c["text"], fontsize=title_pt)
    ax.grid(True, color=c["grid"], linewidth=0.5, alpha=0.6)
    ax.set_axisbelow(True)
    # Legend: the kinds (when more than one, or with lines to explain) and
    # every labelled line or patch (means, averages, trends, fits, levels).
    extra = [(h, lab) for h, lab in zip(*ax.get_legend_handles_labels())
             if not lab.startswith("_") and not isinstance(h, PathCollection)]
    if o.legends and any(layer.xs for layer in layers) and (both or extra):
        handles = [] if plot in (PERIODOGRAM, TWO_PROCESS, NAP_COMP) else [
            Patch(color=color(layer), label=label(layer)) for layer in layers]
        if plot == NAP_COMP:
            handles = [h for h, lab in zip(*ax.get_legend_handles_labels())
                       if isinstance(h, PathCollection)]
        handles += [h for h, _ in extra]
        ax.legend(handles=handles, fontsize=tick_pt, facecolor=c["background"],
                  # Moon phase histogram: bars of much the same height
                  # everywhere, so on them at the bottom, keeping their
                  # tops clear: on the side with the taller bars
                  loc=(_moon_legend_side(ax) if plot == HIST_MOON else "upper right")
                  if plot in HISTOGRAMS else "best",
                  framealpha=o.get("legend_opacity_pct", 85) / 100.0,
                  edgecolor=c["grid"], labelcolor=c["text"]).set_zorder(5)
    if not any(layer.xs for layer in layers):
        empty = "No data in this range."
        if plot in QUALITY_PLOTS:
            empty = ("No " + " or ".join(KIND_NAMES[layer.kind].lower() for layer in layers)
                     + " ratings in this range (Sleep log, or Sleepmeter FE import with "
                     "Ratings).")
        ax.text(0.5, 0.5, "\n".join(textwrap.wrap(empty, 48)), ha="center", va="center",
                color=c["text"], transform=ax.transAxes, fontsize=label_pt)
        return empty, hist
    info = "; ".join(infos)
    if (o.naps_note and any(layer.kind in ("sleep", "n24") for layer in layers)
            and not any(layer.kind == "nap" or "nap" in layer.parts for layer in layers)):
        info += f"; {o.naps_note}"
    return info, hist


def _hhmm(h: float) -> str:
    m = int(round(h * 60)) % 1440 if h < 24 else 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def moon_polar_values(layers: list[Layer], bins: int) -> tuple[np.ndarray, list[np.ndarray]]:
    """Moon phase rose / circle: (bin edges in degrees of elongation, values
    per layer): counts per bin, or for Time asleep the hours asleep per day
    in that bin (its degrees weighted by their share of the bin)."""
    n = max(2, min(int(bins), 360))
    edges = np.linspace(0.0, 360.0, n + 1)
    values = []
    for layer in layers:
        if layer.kind == "asleep":
            per = np.asarray(layer.ys, dtype=float) if layer.ys else np.full(360, np.nan)
            out = []
            for a, b in zip(edges[:-1], edges[1:]):
                lo, hi = int(math.floor(a)), int(math.ceil(b))
                deg = np.arange(lo, hi)
                w = np.minimum(deg + 1, b) - np.maximum(deg, a)
                v = per[deg % 360]
                ok = ~np.isnan(v) & (w > 0)
                out.append(float(np.sum(v[ok] * w[ok]) / np.sum(w[ok])) if ok.any() else 0.0)
            values.append(np.array(out))
        else:
            values.append(np.histogram(np.asarray(layer.xs, dtype=float) % 360.0,
                                       bins=edges)[0].astype(float))
    return edges, values


MOON_PHASE_NAMES = ["New", "Waxing crescent", "First quarter", "Waxing gibbous", "Full",
                    "Waning gibbous", "Last quarter", "Waning crescent"]


def polar_values(layers: list[Layer], bin_minutes: int,
                 mean_ys: bool = False) -> tuple[np.ndarray, list[np.ndarray]]:
    """Clock faces: (bin edges in hours, values per layer): counts per bin,
    or for Time asleep the days asleep in that bin (its minutes averaged);
    mean_ys (Length vs. time rose / circle): the mean length (ys) of the
    points in each bin (0 where there are none)."""
    step = max(1, min(int(bin_minutes), 720))
    edges = np.arange(0, 1440 + 1e-9, step, dtype=float)
    if edges[-1] < 1440:
        edges = np.append(edges, 1440.0)
    values = []
    for layer in layers:
        if mean_ys:
            xs = np.asarray(layer.xs, dtype=float)
            ys = np.asarray(layer.ys, dtype=float)
            sums = np.histogram(xs, bins=edges / 60.0, weights=ys)[0] if xs.size else \
                np.zeros(len(edges) - 1)
            counts = np.histogram(xs, bins=edges / 60.0)[0] if xs.size else \
                np.zeros(len(edges) - 1)
            values.append(np.divide(sums, counts, out=np.zeros_like(sums, dtype=float),
                                    where=counts > 0))
        elif layer.kind == "asleep":
            per = np.asarray(layer.ys, dtype=float) if layer.ys else np.zeros(1440)
            values.append(np.array([per[int(a):int(b)].mean()
                                    for a, b in zip(edges[:-1], edges[1:])]))
        else:
            values.append(np.histogram(layer.xs, bins=edges / 60.0)[0].astype(float))
    return edges / 60.0, values


def _draw_polar(fig, ax, plot: str, layers: list[Layer], range_text: str, o: "PlotOptions"):
    """Time of day rose / circle: the 24 h clock, 00:00 at the top, clockwise
    (12:00 at the bottom); petal length or the outline's distance from the
    center = count per bin (Time asleep: days asleep then). Moon phase rose /
    circle: the lunar month, new moon at the top, full moon at the bottom
    (Time asleep: hours asleep per day at that phase)."""
    c = o.colors
    title_pt, label_pt, tick_pt = o.font_sizes()
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    moon = plot in MOON_POLAR
    length = plot in LENGTH_POLAR
    if moon:
        edges, values = moon_polar_values(layers, o.moon_rose_bins)
        theta = np.radians(edges)
    else:
        edges, values = polar_values(layers, o.circ_bin_minutes, mean_ys=length)
        theta = edges / 24.0 * 2.0 * math.pi

    def where(a: float, b: float) -> str:  # a bin as text
        if not moon:
            return f"{_hhmm(a)}–{_hhmm(b)}"
        return (f"{MOON_PHASE_NAMES[int((a + b) / 2.0 / 45.0 + 0.5) % 8].lower()}, "
                f"day {a / 360.0 * A.SYNODIC_DAYS:.1f}–{b / 360.0 * A.SYNODIC_DAYS:.1f}")
    lefts, widths = theta[:-1], np.diff(theta)
    both = len(layers) > 1
    has = any(v.sum() > 0 for v in values)

    def name(layer: Layer) -> str:
        if layer.kind in ("nap", "brief", "asleep", "n24") or length:
            return KIND_NAMES[layer.kind]
        return _layer_name(layer, HIST_CLOCK).capitalize()

    points = length and plot not in ROSE_PLOTS  # circle: a point per sleep too
    if points:
        for layer in layers:  # the Scatter points look
            ax.scatter(np.asarray(layer.xs, dtype=float) / 24.0 * 2.0 * math.pi,
                       layer.ys, s=o.get("scatter_size", 12), color=c[layer.kind],
                       alpha=o.get("scatter_opacity_pct", 60) / 100.0, linewidths=0, zorder=4)
    if has and plot in ROSE_PLOTS:
        bar_kw = dict(align="edge", edgecolor=c["background"], linewidth=0.5)
        if not both:
            ax.bar(lefts, values[0], widths, color=c[layers[0].kind], **bar_kw)
        elif o.get("hist_overlap", "front") == "side":
            n = len(layers)
            for i, layer in enumerate(layers):
                ax.bar(lefts + i * widths / n, values[i], widths / n, color=c[layer.kind],
                       **bar_kw)
        else:  # as the histograms: per bin the tallest petal at the back
            front_alpha = o.get("hist_front_opacity_pct", 100) / 100.0
            stack = np.array(values)
            order = np.argsort(-stack, axis=0, kind="stable")
            for r in range(len(layers)):
                idx = order[r]
                ax.bar(lefts, stack[idx, np.arange(stack.shape[1])], widths,
                       color=[c[layers[j].kind] for j in idx],
                       alpha=1.0 if r == 0 else front_alpha, zorder=2 + r, **bar_kw)
    elif has:  # the circles: a closed outline through the bins' middles
        mids = lefts + widths / 2.0
        for layer, v in zip(layers, values):
            th, r = np.append(mids, mids[0]), np.append(v, v[0])
            ax.fill(th, r, color=c[layer.kind], alpha=0.15, zorder=2, linewidth=0)
            ax.plot(th, r, color=c[layer.kind], linewidth=1.6, zorder=3,
                    marker="o", markersize=2.5)
    if moon:  # new moon at the top, full at the bottom; ticks every 1/8 month
        phases = _moon_phases(o)
        ax.set_xticks(np.arange(8) / 8.0 * 2.0 * math.pi)
        ax.set_xticklabels([])
        # The phase labels drawn here (matplotlib's own sit too close at the
        # sides and too far at the top to fit an icon between): just off
        # the circle (axes units: center (0.5, 0.5), edge 0.5 out), aligned
        # away from it; with Show moon phases in plots an icon in between.
        size = _icon_size(o) if o.moon_icons else 0.0
        for deg, label in phases:
            label = MOON_FULL_NAMES[label]
            a = math.radians(deg)
            sx, cy = math.sin(a), math.cos(a)
            edge = (0.5 + 0.5 * sx, 0.5 + 0.5 * cy)
            if o.moon_icons:
                tr = offset_copy(ax.transAxes, fig=ax.figure, x=sx * (size / 2 + 2),
                                 y=cy * (size / 2 + 2), units="points")
                _moon_icon(ax, deg, edge, tr, o, size)
            gap = size + 4
            xy_text = (sx * gap, cy * gap)
            ha = "left" if sx > 0.3 else "right" if sx < -0.3 else "center"
            va = "bottom" if cy > 0.3 else "top" if cy < -0.3 else "center"
            if abs(sx) >= 0.3 or len(phases) > 4:  # two lines, narrower (all eight:
                # also New / Full, clear of the crescents beside them)
                label = label.replace(" ", "\n")
            if o.moon_icons and abs(sx) < 0.3:
                # Top / bottom: the label right of its icon, not above /
                # below it, so the circle gets that height.
                xy_text = (size / 2 + 4, cy * (size / 2 + 2))
                ha, va = "left", "center"
            ax.annotate(label, edge, xycoords="axes fraction", xytext=xy_text,
                        textcoords="offset points", fontsize=tick_pt, color=c["text"],
                        ha=ha, va=va, annotation_clip=False, clip_on=False)
    else:
        ax.set_xticks(np.arange(24) / 24.0 * 2.0 * math.pi)
        ax.set_xticklabels([f"{h:02d}" if h % 3 == 0 else "" for h in range(24)])
    ax.tick_params(axis="x", pad=0)
    ax.tick_params(axis="y", labelsize=tick_pt * 0.85)
    top = max((float(v.max()) for v in values if v.size), default=0.0)
    if points:
        top = max([top] + [float(max(layer.ys)) for layer in layers if layer.ys])
    ax.set_ylim(0.0, top * 1.05 if top > 0 else 1.0)
    ax.yaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 5, 10], integer=top >= 4))
    if length:
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: f"{v:g} h"))
    ax.set_rlabel_position(67.5 if moon else 52.5)  # clear of the labels
    ax.yaxis.set_zorder(10)  # the radius rings and numbers over the petals
    ax.grid(True, color=c["grid"], linewidth=0.5, alpha=0.6)
    ax.spines["polar"].set_color(c["grid"])
    names = [name(layer) for layer in layers]
    names = [names[0]] + [n[0].lower() + n[1:] for n in names[1:]]
    joined = ", ".join(names[:-1]) + " and " + names[-1] if both else names[0]
    # Moon: room for the New label (and icon) drawn above the circle.
    title_pad = 12 + ((_icon_size(o) + 4 if o.moon_icons else tick_pt * 1.4 + 4) if moon else 0)
    if length:
        at = "time falling asleep" if plot in (ROSE_LEN_ASLEEP, CIRCLE_LEN_ASLEEP) \
            else "time waking up"
        subject = f"{joined} length vs. {at}"
    else:
        subject = f"{joined}: {'moon phase' if moon else 'time of day'}"
    ax.set_title(f"{subject} ({range_text})",
                 color=c["text"], fontsize=title_pt, pad=title_pad)
    # For the crosshair (PlotCell._paint_polar_crosshair): each bin's angles,
    # its text and each layer's value there.
    def value_text(layer: Layer, v: float) -> str:
        if length:
            return f"mean {A.fmt_hm(v)}" if v > 0 else "none"
        if layer.kind != "asleep":
            return f"{v:.0f}"
        if moon:
            return f"{A.fmt_hm(v)} a day"
        days = float(layer.model or 0.0)
        return f"{v:.0f} days ({100.0 * v / days:.0f}%)" if days > 0 else f"{v:.0f}"

    ax._sl_polar = dict(
        theta=theta, bins=[where(a, b) for a, b in zip(edges[:-1], edges[1:])],
        rows=[(name(layer), c[layer.kind], [value_text(layer, float(x)) for x in v])
              for layer, v in zip(layers, values)],
        top=np.max(np.array(values), axis=0) if values else None) if has else None
    if not has:
        ax.set_yticks([])
        ax.text(0.5, 0.5, "No data in this range.", ha="center", va="center",
                color=c["text"], transform=ax.transAxes, fontsize=label_pt)
        return "No data in this range.", None
    infos = []
    for layer, v in zip(layers, values):
        k = int(np.argmax(v))
        peak = where(edges[k], edges[k + 1])
        if length:
            if layer.ys:
                scatter = SCATTER_ASLEEP if plot in (ROSE_LEN_ASLEEP, CIRCLE_LEN_ASLEEP) \
                    else SCATTER_WAKING
                infos.append(f"{len(layer.xs)} {_layer_name(layer, scatter)}, mean "
                             f"{A.fmt_hm(statistics.fmean(layer.ys))}; longest on average at "
                             f"{peak} ({A.fmt_hm(v[k])})")
            continue
        if layer.kind == "asleep" and moon:
            j = int(np.argmin(v))
            infos.append(f"Time asleep over {float(layer.model or 0.0):.0f} days: most at "
                         f"{peak} ({A.fmt_hm(v[k])} a day), least at "
                         f"{where(edges[j], edges[j + 1])} ({A.fmt_hm(v[j])} a day)")
            continue
        if layer.kind == "asleep":
            days = float(layer.model or 0.0)
            j = int(np.argmin(v))
            low = where(edges[j], edges[j + 1])
            infos.append(f"Time asleep over {days:.0f} days: most at {peak} "
                         f"({100.0 * v[k] / days:.0f}% of days), least at {low} "
                         f"({100.0 * v[j] / days:.0f}%)")
        else:
            text = f"{len(layer.xs)} {_layer_name(layer, HIST_CLOCK)}, most at {peak}"
            if moon:
                text += _rayleigh_text([x / 360.0 * A.SYNODIC_DAYS for x in layer.xs])
            infos.append(text)
    if length:
        infos.append("radius = mean length of those starting in each bin"
                     if plot in (ROSE_LEN_ASLEEP, CIRCLE_LEN_ASLEEP)
                     else "radius = mean length of those ending in each bin")
    if any(layer.kind == "asleep" for layer in layers):
        infos.append("Time asleep: radius = hours asleep per day at that moon phase" if moon
                     else "Time asleep: radius = days asleep at that time of day")
    if o.legends and both:
        alone = len(fig.axes) == 1
        ax.legend(handles=[Patch(color=c[layer.kind], label=name(layer)) for layer in layers],
                  fontsize=tick_pt, facecolor=c["background"],
                  # left of the clock face (moon: at its bottom, clear of the
                  # phase labels around the circle; in the axes' own frame, so
                  # also right in a PDF page of several plots)
                  # (on screen, one plot per figure: the figure's bottom left)
                  loc=("lower left" if alone else "lower right") if moon else "upper right",
                  bbox_to_anchor=((0.005, 0.01) if alone else (-0.04, 0.0)) if moon
                  else (-0.04, 1.0),
                  bbox_transform=fig.transFigure if moon and alone else ax.transAxes,
                  framealpha=o.get("legend_opacity_pct", 85) / 100.0, edgecolor=c["grid"],
                  labelcolor=c["text"]).set_zorder(5)
    info = "; ".join(infos)
    if o.naps_note and not any(layer.kind in ("nap", "asleep") for layer in layers):
        info += f"; {o.naps_note}"
    return info, None


class StairLocator(Locator):
    """Date-crossing chart x ticks: hours inside a day when zoomed in to a
    few days, else whole columns (days)."""

    def __call__(self):
        v0, v1 = self.axis.get_view_interval()
        return self.tick_values(v0, v1)

    def tick_values(self, vmin, vmax):
        vmin, vmax = min(vmin, vmax), max(vmin, vmax)
        width = vmax - vmin
        steps = [1, 2, 3, 6, 12] if width <= 96 else [24 * d for d in (
            1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000)]
        step = next((st for st in steps if width / st <= 9), steps[-1])
        first = math.ceil(vmin / step - 1e-9) * step
        return np.arange(first, vmax + 1e-9, step)


class StairRowLocator(Locator):
    """Date-crossing chart y ticks: a label on every row when the labels fit
    one under the other at their font size; where a label would overlap the
    one before it, that row's label, tick and divider are left out (so every
    k-th row, k as small as fits). With offset -0.5: the dividers, on the
    row boundaries."""

    def __init__(self, font_pt: float, offset: float = 0.0):
        self.font_pt = font_pt
        self.offset = offset  # -0.5: the row boundaries below the labels (dividers)

    def __call__(self):
        v0, v1 = self.axis.get_view_interval()
        return self.tick_values(v0, v1)

    def tick_values(self, vmin, vmax):
        vmin, vmax = min(vmin, vmax), max(vmin, vmax)
        ax = self.axis.axes
        rows_px = ax.bbox.height / max(vmax - vmin, 1e-9)  # pixels per row
        label_px = self.font_pt * ax.figure.dpi / 72.0 * 1.15
        step = max(1, math.ceil(label_px / max(rows_px, 1e-9) - 1e-9))
        first = math.ceil(vmin / step - 1e-9) * step
        ticks = np.arange(max(first, 0), vmax + 1e-9, step) + self.offset
        if self.offset and ticks.size:  # the top boundary of the last cell too
            ticks = np.append(ticks, ticks[-1] + step)
        return ticks


def _stair_x_text(ax, v: float) -> str:
    """Day (column) number at a midnight line, else the clock hour."""
    lo, hi = ax.get_xlim()
    day = int(round(v / 24.0)) + 1
    if abs(hi - lo) > 96 or abs(v / 24.0 - round(v / 24.0)) < 1e-6:
        return f"Day {day}" if abs(hi - lo) <= 96 else str(day)
    return f"{int(round(v % 24.0)) % 24:02d}"


# Date-crossing chart: what the middle length color is centered on
# (settings.stair_middle_mode), besides "fixed" (Short under / Long over).
STAIR_MIDDLE_MODES = {"fixed": "Fixed limits", "mean": "Mean sleep length",
                      "median": "Median sleep length",
                      "asleep": "Mean time asleep (minus short wakes)"}


def stair_limits(o: "PlotOptions", sleeps: list[A.Period]) -> tuple[float, float, str]:
    """(short under, long over, what the middle is) for the length colors:
    the fixed limits, or a statistic of the sleeps shown +/- the margin
    (the Statistics panel's per-sleep Mean / Median / Time asleep: mean)."""
    mode = o.stair_middle_mode
    if mode == "fixed" or not sleeps:
        return o.stair_short_hours, o.stair_long_hours, ""
    if mode == "median":
        center = statistics.median(p.hours for p in sleeps)
    elif mode == "asleep":
        center = statistics.fmean(p.asleep_hours for p in sleeps)
    else:
        center = statistics.fmean(p.hours for p in sleeps)
    m = o.stair_middle_margin_hours
    return center - m, center + m, f"{STAIR_MIDDLE_MODES[mode].lower()} {A.fmt_hm(center)}"


def stair_color(o: "PlotOptions", hours: float, limits: tuple[float, float]) -> str:
    c = o.colors
    if not o.stair_color_by_length:
        return c["sleep"]
    if hours < limits[0]:
        return c["stair_short"]
    return c["stair_long"] if hours > limits[1] else c["stair_mid"]


class MidnightLines(LineCollection):
    """The Date-crossing chart's midnight lines, thinned at draw time so
    they stand at least `min_px` apart (screen pixels, PDF points): every
    2nd line, then every 4th, 8th... (at full density they hide the sleeps
    as a grey area). min_px 0 = every line."""

    def __init__(self, cols: int, y0: float, y1: float, min_px: float = 6.0, **kwargs):
        self.cols, self.y0, self.y1 = cols, y0, y1
        super().__init__([], **kwargs)
        self.min_px = min_px

    def draw(self, renderer):
        ax = self.axes
        x0, x1 = ax.get_xlim()
        per_day = ax.bbox.width * 24.0 / max(abs(x1 - x0), 1e-9)
        step = 1
        while step * per_day < self.min_px and step < self.cols:
            step *= 2
        self.set_segments([((c * 24.0, self.y0), (c * 24.0, self.y1))
                           for c in range(0, self.cols + 1, step)])
        super().draw(renderer)


def _draw_staircase(fig, ax, layers: list[Layer], range_text: str, o: "PlotOptions"):
    """Date-crossing chart (staircase_layers): bars per row, grey lines at
    each column's midnight, row labels = each sleep's start."""
    c = o.colors
    title_pt, label_pt, tick_pt = o.font_sizes()
    meta = layers[0].model or {"rows": [], "cols": 1, "crossed": 0}
    rows = meta["rows"]
    n = len(rows)
    ax.set_title(f"Date-crossing chart ({range_text})", color=c["text"], fontsize=title_pt)
    if not n:
        ax.set_xticks([])
        ax.set_yticks([])
        ax.text(0.5, 0.5, "No data in this range.", ha="center", va="center",
                color=c["text"], transform=ax.transAxes, fontsize=label_pt)
        return "No data in this range.", None
    heights = {"sleep": 0.72, "nap": 0.5, "brief": 0.72}
    xmax = 24.0
    limits = (o.stair_short_hours, o.stair_long_hours, "")
    if layers[0].kind == "sleep":
        limits = stair_limits(o, layers[0].periods)
    for z, layer in enumerate(layers):
        h = heights[layer.kind] / 2.0
        verts = [((x, y - h), (x + w, y - h), (x + w, y + h), (x, y + h))
                 for x, w, y in zip(layer.xs, layer.widths, layer.ys)]
        if layer.kind == "sleep":
            colors = [stair_color(o, p.hours, limits) for p in layer.periods]
        else:
            colors = c[layer.kind]
        # An outline in the bar's own color, 1 px wide (screen pixels; 1 pt
        # in a PDF): zoomed far out a bar stays at least that thick and
        # long instead of vanishing (rows then thinner than a pixel).
        ax.add_collection(PolyCollection(verts, facecolors=colors, edgecolors=colors,
                                         linewidths=72.0 / fig.dpi, zorder=2 + z))
        xmax = max([xmax] + [x + w for x, w in zip(layer.xs, layer.widths)])
    cols = max(int(meta["cols"]), math.ceil(xmax / 24.0 - 1e-9))
    ax.add_collection(MidnightLines(
        cols, -0.5, n - 0.5, colors=c["stair_midnight"], linewidths=0.7, zorder=1,
        min_px=o.stair_line_min_px), autolim=False)
    ax.set_xlim(0.0, cols * 24.0)
    ax.set_ylim(-0.6, n - 0.4)
    ax.xaxis.set_major_locator(StairLocator())
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _pos: _stair_x_text(ax, v)))
    ax.yaxis.set_major_locator(StairRowLocator(tick_pt))
    # Divider lines between the rows (cells), half a row below each label:
    # between every row while every row is labelled, else between groups.
    ax.yaxis.set_minor_locator(StairRowLocator(tick_pt, offset=-0.5))
    ax.yaxis.grid(False, which="major")
    ax.yaxis.grid(True, which="minor", color=c["grid"], linewidth=0.5, alpha=0.6)
    ax.tick_params(axis="y", which="minor", length=0)
    ax.set_axisbelow(True)

    def row_text(v, _pos):
        i = int(round(v))
        return f"{rows[i]:{DT()}}" if 0 <= i < n and rows[i] is not None else ""

    ax.yaxis.set_major_formatter(FuncFormatter(row_text))
    ax.set_xlabel("Day (column)",
                  color=c["text"], fontsize=label_pt)
    ax.set_ylabel("Sleep start (one row per main sleep)", color=c["text"], fontsize=label_pt)
    ax.xaxis.grid(False)  # the midnight lines are its x grid
    infos = [f"{n} sleeps over {cols} columns, {meta['crossed']} crossed midnight"]
    if limits[2] and o.stair_color_by_length:
        infos.append(f"middle color: {limits[2]} \u00b1 {A.fmt_hm(o.stair_middle_margin_hours)}")
    for layer in layers[1:] if layers[0].kind == "sleep" else layers:
        word = "naps" if layer.kind == "nap" else "short wakes"
        infos.append(f"{len(layer.xs)} {word}")
    if o.legends:
        handles = []
        if layers[0].kind == "sleep":
            if o.stair_color_by_length:
                lo, hi = A.fmt_hm(limits[0]), A.fmt_hm(limits[1])
                handles += [Patch(color=c["stair_short"], label=f"Under {lo} h"),
                            Patch(color=c["stair_mid"], label=f"{lo} – {hi} h"),
                            Patch(color=c["stair_long"], label=f"Over {hi} h")]
            else:
                handles.append(Patch(color=c["sleep"], label="Sleep"))
        handles += [Patch(color=c[layer.kind], label=KIND_NAMES[layer.kind])
                    for layer in layers if layer.kind != "sleep"]
        # In the corner the staircase leaves empty: it runs from the oldest
        # row (top or bottom) toward the right (day over 24 h) or the left.
        xs = layers[0].xs
        right = len(xs) < 2 or xs[-1] >= xs[0]
        loc = ("lower " if o.stair_oldest_top else "upper ") + ("left" if right else "right")
        if len(handles) > 1:
            ax.legend(handles=handles, fontsize=tick_pt, facecolor=c["background"],
                      loc=loc,
                      framealpha=o.get("legend_opacity_pct", 85) / 100.0,
                      edgecolor=c["grid"], labelcolor=c["text"]).set_zorder(6)
    info = "; ".join(infos)
    if o.naps_note and not any(layer.kind == "nap" for layer in layers):
        info += f"; {o.naps_note}"
    return info, None


# The gid of trend, moving average and fit lines: the crosshair reads their
# values where it crosses them (PlotCell._paint_crosshair).
TRACK_GID = "sl_track"


def line_y_at(line, x: float) -> float | None:
    """The y of a drawn line at data x (linear between its points; the
    first crossing when it passes x more than once), or None."""
    xy = np.asarray(line.get_xydata(), dtype=float)
    if len(xy) < 2:
        return None
    a, b = xy[:-1, 0], xy[1:, 0]
    ya, yb = xy[:-1, 1], xy[1:, 1]
    ok = (np.isfinite(a) & np.isfinite(b) & np.isfinite(ya) & np.isfinite(yb)
          & (np.minimum(a, b) <= x) & (x <= np.maximum(a, b)))
    idx = np.flatnonzero(ok)
    if not idx.size:
        return None
    i = int(idx[0])
    t = 0.0 if b[i] == a[i] else (x - a[i]) / (b[i] - a[i])
    return float(ya[i] + t * (yb[i] - ya[i]))


def crosshair_value(plot: str, y: float) -> str:
    """A tracked line's y as text, in the plot's y units."""
    if plot == SCATTER_PHASE:
        m = int(round((y % 24.0) * 60)) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"
    if plot in QUALITY_PLOTS:
        return f"{y:.1f}"
    if plot == NAP_COMP:
        return f"{y:.0f} min"
    return A.fmt_hm(y)


def crosshair_x_text(plot: str, ax, x: float, y: float | None) -> str:
    """Where the crosshair is along x, as text in the plot's x units (the
    date and time on the timelines, the clock time, the length...); on the
    Date-crossing chart also the row's sleep."""
    kind = X_KIND.get(plot, "")
    if kind == "date":
        try:
            return f"{num2date(x).replace(tzinfo=None):{DT()}}"
        except (ValueError, OverflowError):
            return ""
    if kind == "clock":
        return _hhmm(x % 24.0)
    if kind in ("length", "awake"):
        return f"{A.fmt_hm(max(x, 0.0))} h"
    if kind == "loglength":
        return f"{A.fmt_hm(10 ** x / 60.0)} h"
    if kind == "moon":
        name = MOON_PHASE_NAMES[int(x / A.SYNODIC_DAYS * 8.0 + 0.5) % 8].lower()
        return f"moon day {x % A.SYNODIC_DAYS:.1f} ({name})"
    if kind == "period":
        return f"period {A.fmt_hm(x)} h"
    if kind == "count":
        return f"{x:.1f}"
    if plot == STAIRCASE:
        text = f"day {int(math.floor(x / 24.0)) + 1}, {_hhmm(x % 24.0)}"
        fmt = ax.yaxis.get_major_formatter()
        row = fmt(y, None) if y is not None else ""
        return f"{text} \u00b7 {row}" if row else text
    return ""


class InfoBox:
    """A rounded box at the top of the axes with lines of text in colors of
    their own (a histogram bar's info: each kind's line in its bar color):
    a column of TextAreas in an AnchoredOffsetbox, anchored at axes
    (x, 0.97) by its top left / center / right (ha)."""
    LOCS = {"left": "upper left", "center": "upper center", "right": "upper right"}

    def __init__(self, ax, lines: list[tuple[str, str]], x: float, ha: str, size: float,
                 bg: str, alpha: float):
        self.ax = ax
        pack = VPacker(children=[TextArea(text, textprops=dict(color=color, fontsize=size))
                                 for text, color in lines], align="left", pad=0, sep=1)
        self.box = AnchoredOffsetbox(self.LOCS[ha], child=pack, pad=0.3, borderpad=0,
                                     frameon=True, bbox_to_anchor=(x, 0.97),
                                     bbox_transform=ax.transAxes)
        self.box.patch.set_boxstyle("round,pad=0.2")
        self.box.patch.set_facecolor(bg)
        self.box.patch.set_edgecolor("none")
        self.box.patch.set_alpha(alpha)
        self.box.set_zorder(6)
        ax.add_artist(self.box)

    def place(self, x: float, ha: str, y: float = 0.97):
        self.box.loc = AnchoredOffsetbox.codes[self.LOCS[ha]]
        self.box.set_bbox_to_anchor((x, y), self.ax.transAxes)

    def get_window_extent(self, renderer):
        return self.box.get_window_extent(renderer)

    def remove(self):
        self.box.remove()


def _trend_line(ax, layer: Layer, c: dict, o: PlotOptions, phase: bool = False,
                flipped: bool = False) -> str:
    """Least-squares line through the layer's points, in its moving average
    look (color ma_<kind>, style, width). Phase shift: the length from x to
    y (around the clock) is fitted against x and drawn wrapped at midnight,
    so it follows the diagonal band. Returns a note for the info line."""
    n = len(layer.xs)
    if n < 3:
        return ""
    x = np.asarray(layer.xs, dtype=float)
    y = np.asarray(layer.ys, dtype=float)
    if phase:
        # Hours from x to y around the clock (a sleep's or wake's length, or
        # for an unswapped wake 24 h - its length), kept within 12 h of their
        # circular mean: a 26 h wake is 26, not 2, and a 3 h one is 3, not 27
        # (plain "mod 24" turned such points into outliers on the far side of
        # the band and skewed the line).
        d = (y - x) % 24.0
        ang = d / 24.0 * 2 * np.pi
        mean = (np.arctan2(np.sin(ang).mean(), np.cos(ang).mean()) / (2 * np.pi) * 24.0) % 24.0
        y = mean + ((d - mean + 12.0) % 24.0 - 12.0)
    if np.ptp(x) <= 0:
        return ""
    kind = layer.kind
    name = KIND_NAMES.get(kind, kind.capitalize())
    hourly = phase and o.phase_line == "hourly"
    style = dict(color=c[f"ma_{kind}"], linewidth=o.get(f"ma_{kind}_width", 1.5),
                 linestyle=DASHES.get(o.get(f"ma_{kind}_style", "solid"), "-"), zorder=4,
                 label=f"{name}: {'average per hour' if hourly else 'trend'}", gid=TRACK_GID)
    if hourly:
        return _hourly_phase_line(ax, x, y, style, kind, flipped)
    if not phase:
        return _clock_trend(ax, x, y, style)
    # Phase shift: the length d (x to y) against the start x, fitted like
    # Length vs. time (clock_trend_fit: a harmonic that meets itself at
    # midnight, or a line along the hours with data). A straight line over
    # 0-24 h ended at a different length than it began, so the drawn trend
    # didn't join up at midnight (Ragnar saw it on Wake).
    f, start, span = clock_trend_fit(x, y)
    if f is None:
        return ""
    ts = start + np.linspace(0.0, span, max(int(span * 20), 2))
    xs = ts % 24.0
    lengths = f(xs)
    ys = (xs + lengths) % 24.0
    jumps = np.where((np.abs(np.diff(ys)) > 12.0) | (np.diff(xs) < 0))[0]
    ax.plot(np.insert(xs, jumps + 1, np.nan), np.insert(ys, jumps + 1, np.nan), **style)

    def clock(h):
        m = int(round(h * 60)) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"

    if flipped:  # a wake's end vs its start: fitted 24 h - its length
        lengths = 24.0 - lengths
    lo, hi = int(np.argmin(lengths)), int(np.argmax(lengths))
    start_word = "falling asleep" if kind in ("sleep", "nap", "n24") or flipped else "waking up"
    if kind == "n24":
        def fmt(v):
            return f"{((v + 12.0) % 24.0 - 12.0) * 60:+.0f} min"
        return (f" (trend: next onset {fmt(lengths[lo])} when falling asleep at "
                f"{clock(xs[lo])} to {fmt(lengths[hi])} at {clock(xs[hi])})")
    return (f" (trend: {A.fmt_hm(lengths[lo])} long when {start_word} at {clock(xs[lo])} to "
            f"{A.fmt_hm(lengths[hi])} at {clock(xs[hi])})")


def clock_trend_fit(x, y):
    """Length against the time of day, fitted so the line doesn't jump at
    midnight. Finds the hours with data: the whole day, or (when the points
    leave a gap of 6 h or more) the arc from that gap's end round to its
    start. Over 12 h or more of the clock: y = a + b cos(wt) + c sin(wt) (w
    = one turn per 24 h), which meets itself at midnight (a straight line
    can't: its 00:00 and 24:00 ends differ). Over less: a straight line
    along the arc, counted on from its start across midnight (a curve
    through a few clustered hours would swing wildly outside them).
    Returns (f(t) for clock hours t, start, span)."""
    x = np.asarray(x, dtype=float) % 24.0
    y = np.asarray(y, dtype=float)
    pts = np.sort(x)
    gaps = np.diff(np.append(pts, pts[0] + 24.0))
    k = int(np.argmax(gaps))
    if gaps[k] >= 6.0:
        start, span = float(pts[(k + 1) % len(pts)]), float(24.0 - gaps[k])
    else:
        start, span = 0.0, 24.0
    if span >= 12.0:
        w = 2.0 * np.pi / 24.0
        design = np.column_stack([np.ones_like(x), np.cos(w * x), np.sin(w * x)])
        (a, b, c), *_ = np.linalg.lstsq(design, y, rcond=None)
        return (lambda t: a + b * np.cos(w * t) + c * np.sin(w * t)), start, span
    u = (x - start) % 24.0
    if np.ptp(u) <= 0:
        return None, start, span
    slope, icpt = np.polyfit(u, y, 1)
    return (lambda t: icpt + slope * ((np.asarray(t) - start) % 24.0)), start, span


def _clock_trend(ax, x, y, style) -> str:
    """The trend line of Length vs. time falling asleep / waking up (see
    clock_trend_fit), drawn over the hours with data, wrapped at midnight.
    Returns the info note: the line's shortest and longest length and when."""
    if len(x) < 3:
        return ""
    f, start, span = clock_trend_fit(x, y)
    if f is None:
        return ""
    t = start + np.linspace(0.0, span, max(int(span * 20), 2))
    ys = f(t % 24.0)
    xs = t % 24.0
    jumps = np.where(np.diff(xs) < 0)[0]
    xs_d = np.insert(xs, jumps + 1, np.nan)
    ys_d = np.insert(ys, jumps + 1, np.nan)
    ax.plot(xs_d, ys_d, **style)

    def clock(h):
        m = int(round(h * 60)) % 1440
        return f"{m // 60:02d}:{m % 60:02d}"

    lo, hi = int(np.argmin(ys)), int(np.argmax(ys))
    return (f" (trend: {A.fmt_hm(ys[lo])} at {clock(xs[lo])} to "
            f"{A.fmt_hm(ys[hi])} at {clock(xs[hi])})")


def _moon_trend(ax, layer: Layer, c: dict, o: PlotOptions) -> str:
    """Length vs. moon phase trend line: the lunar month is a circle like the
    clock, so it is clock_trend_fit on the moon age scaled to 24 "hours" (a
    curve that meets itself at new moon over half a month or more of data,
    else a straight line over the days with data), in the moving average
    look. Returns the info note: shortest and longest on the line, and when."""
    if len(layer.xs) < 3:
        return ""
    scale = 24.0 / A.SYNODIC_DAYS
    x = np.asarray(layer.xs, dtype=float) * scale
    y = np.asarray(layer.ys, dtype=float)
    if np.ptp(x) <= 0:
        return ""
    f, start, span = clock_trend_fit(x, y)
    if f is None:
        return ""
    kind = layer.kind
    t = start + np.linspace(0.0, span, max(int(span * 20), 2))
    ys = f(t % 24.0)
    xs = (t % 24.0) / scale
    jumps = np.where(np.diff(xs) < 0)[0]
    ax.plot(np.insert(xs, jumps + 1, np.nan), np.insert(ys, jumps + 1, np.nan),
            color=c[f"ma_{kind}"], linewidth=o.get(f"ma_{kind}_width", 1.5),
            linestyle=DASHES.get(o.get(f"ma_{kind}_style", "solid"), "-"), zorder=4,
            label=f"{KIND_NAMES.get(kind, kind.capitalize())}: trend", gid=TRACK_GID)
    lo, hi = int(np.argmin(ys)), int(np.argmax(ys))
    return (f" (trend: {A.fmt_hm(ys[lo])} at day {xs[lo]:.1f} to "
            f"{A.fmt_hm(ys[hi])} at day {xs[hi]:.1f})")


def _draw_quality(ax, plot, layers, c, o: PlotOptions, color, label, infos, what,
                  label_pt) -> str:
    """The Quality plots: rated sleeps as points, per kind a trend line
    (Trend lines setting; on Quality over dates the moving average instead,
    Moving average setting), on Quality vs. short wakes the mean per count;
    the info line gives the count, mean and correlation r."""
    per = {QUAL_LENGTH: "per hour longer", QUAL_BRIEF: "per short wake",
           QUAL_ONSET: "per hour later", QUAL_AWAKE: "per hour awake longer",
           QUAL_DATES: "per 30 days"}[plot]
    for layer in layers:
        kind = layer.kind
        line = dict(color=c[f"ma_{kind}"], linewidth=o.get(f"ma_{kind}_width", 1.5),
                    linestyle=DASHES.get(o.get(f"ma_{kind}_style", "solid"), "-"), zorder=4,
                    gid=TRACK_GID)
        if layer.xs:
            ax.scatter(layer.xs, layer.ys, s=o.get("scatter_size", 12) * 1.5, color=color(layer),
                       alpha=o.get("scatter_opacity_pct", 70) / 100.0, edgecolors="none",
                       label=label(layer), zorder=3)
        n = len(layer.xs)
        text = f"{KIND_NAMES[kind]}: {n} {_layer_name(layer, plot)}"
        if n:
            text += f", mean {statistics.fmean(layer.ys):.1f}"
        x = np.asarray(layer.xnums(), dtype=float)
        y = np.asarray(layer.ys, dtype=float)
        if n >= 3 and np.ptp(x) > 0 and np.ptp(y) > 0:
            r = float(np.corrcoef(x, y)[0, 1])
            text += f", r = {r:+.2f}"
        if plot == QUAL_BRIEF and n:
            counts = sorted(set(layer.xs))
            means = [float(np.mean(y[x == k])) for k in counts]
            ax.plot(counts, means, marker="o", markersize=4, **line,
                    label=f"{KIND_NAMES[kind]}: mean per count")
        elif plot == QUAL_DATES and o.ma_enabled and n:
            ax.plot(layer.xs, moving_average(layer.xs, layer.ys, o.ma_days), **line,
                    label=f"{KIND_NAMES[kind]}: {o.ma_days}-day average")
        elif o.trend_enabled and n >= 3 and np.ptp(x) > 0:
            slope, icpt = np.polyfit(x, y, 1)
            xs = np.array([x.min(), x.max()])
            ax.plot(xs, icpt + slope * xs, **line, label=f"{KIND_NAMES[kind]}: trend")
            text += f" (trend {slope * (30.0 if plot == QUAL_DATES else 1.0):+.2f} {per})"
        infos.append(text)
    kinds = {layer.kind for layer in layers}
    lo = min(RATING_LIMITS[k][0] for k in kinds)
    hi = max(RATING_LIMITS[k][1] for k in kinds)
    ax.set_ylim(lo - 0.5, hi + 0.5)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    if kinds == {"sq"}:
        ylabel = "Sleep quality (0-10)"
    elif kinds == {"dq"}:
        ylabel = "Dream quality (mood, -5 to +5)"
    else:
        ylabel = "Rating"
        infos.append("sleep quality 0-10, dream quality (mood) -5 to +5")
    ax.set_ylabel(ylabel, color=c["text"], fontsize=label_pt)
    if plot == QUAL_LENGTH:
        ax.set_xlabel("Sleep length, hours", color=c["text"], fontsize=label_pt)
        subject = "sleep length"
    elif plot == QUAL_BRIEF:
        top = max((v for layer in layers for v in layer.xs), default=0)
        ax.set_xlim(-0.5, max(top, 3) + 0.5)
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.set_xlabel("Short wakes in the sleep", color=c["text"], fontsize=label_pt)
        subject = "short wakes"
        if not o.merge_wakes:
            infos.append("short wakes are counted only with Settings → Sleep / wake handling → Ignore "
                         "short wakes on (every sleep shows 0 now)")
    elif plot == QUAL_ONSET:
        _clock_axis(ax)
        ax.set_xlabel("Time falling asleep", color=c["text"], fontsize=label_pt)
        subject = "time falling asleep"
    elif plot == QUAL_AWAKE:
        ax.set_xlabel("Hours awake before", color=c["text"], fontsize=label_pt)
        infos.append("hours awake: since the main sleep before")
        subject = "hours awake before"
    else:
        if any(layer.xs for layer in layers):
            ax.xaxis.set_major_locator(AutoDateLocator(minticks=3, maxticks=8))
            ax.xaxis.set_major_formatter(ConciseDateFormatter(ax.xaxis.get_major_locator()))
        ax.set_xlabel("Date", color=c["text"], fontsize=label_pt)
        subject = ""
    if any(layer.xs for layer in layers):
        infos.append("r: correlation, -1 to +1 (0 = none)")
    name = "Quality" if len(kinds) > 1 else KIND_NAMES[next(iter(kinds))]
    return f"{name} over time" if not subject else f"{name} vs. {subject}"


def _draw_circadian(ax, layers, c, o, color, label, infos, tick_pt, label_pt) -> str:
    """Circadian plot (after SuperMemo's SleepChart): points = each sleep's
    length against the hours awake before it; per hour of being awake a
    solid line = the mean length of sleeps started then, a dashed line =
    the share of sleeps started then (right axis, %); the breakeven line
    awake + asleep = the day length (24 h, and the measured Non-24 day
    when it differs), its crossing with the sleep line = the balanced cycle."""
    all_x = [x for layer in layers for x in layer.xs]
    all_y = [y for layer in layers for y in layer.ys]
    top = 24.0
    if all_x:
        top = float(min(max(24.0, math.ceil(np.percentile(all_x, 99.5))), 48.0))
    ymax = max(all_y, default=10.0) * 1.05 or 10.0
    lines = []
    for layer in layers:
        if not layer.xs:
            infos.append(f"0 {_layer_name(layer, CIRCADIAN)}")
            continue
        ax.scatter(layer.xs, layer.ys, s=o.get("scatter_size", 12), color=color(layer),
                   alpha=o.get("scatter_opacity_pct", 70) / 100.0, edgecolors="none",
                   label=label(layer), zorder=2)
        centers, share, mean = circadian_lines(layer.xs, layer.ys, top)
        lines.append((layer, centers, share, mean))
        peak = int(np.argmax(share))
        infos.append(f"{len(layer.xs)} {_layer_name(layer, CIRCADIAN)}, most often after "
                     f"{centers[peak] - 0.5:.0f}-{centers[peak] + 0.5:.0f} h awake")
    # Shares of all starts shown (sleeps and naps together, as in SleepChart).
    total = sum(len(layer.xs) for layer, _, _, _ in lines)
    lines = [(layer, cn, sh * len(layer.xs) / total, me) for layer, cn, sh, me in lines]
    max_share = max((float(np.max(sh)) for _, _, sh, _ in lines), default=0.0)
    scale = ymax * 0.9 / max_share if max_share > 0 else 1.0
    for layer, centers, share, mean in lines:
        kind = layer.kind
        style = dict(color=c[f"ma_{kind}"], linewidth=o.get(f"ma_{kind}_width", 1.5), zorder=4)
        name = label(layer)
        ax.plot(centers, mean, linestyle="-", label=f"{name}: mean length", gid=TRACK_GID,
                **style)
        ax.plot(centers, share * scale, linestyle="--",
                label=f"{name}: share of starts (right axis)", **style)
    sec = ax.secondary_yaxis("right", functions=(lambda v: v / scale, lambda v: v * scale))
    sec.tick_params(colors=c["text"], labelcolor=c["text"], labelsize=tick_pt)
    sec.set_ylabel("Share of starts, %", color=c["text"], fontsize=label_pt)
    for spine in sec.spines.values():
        spine.set_color(c["grid"])
    days = [(24.0, "-")]
    if o.day_length and abs(o.day_length - 24.0) > 0.25:
        days.append((o.day_length, "--"))
    xs = np.array([0.0, top])
    for day, ls in days:
        ax.plot(xs, day - xs, color=c["breakeven"], linewidth=1.2, linestyle=ls, zorder=3,
                label=f"Awake + asleep = {A.fmt_hm(day)}")
        sleep = next(((cn, me) for l, cn, _, me in lines if l.kind == "sleep"), None)
        if sleep is not None:
            point = breakeven_point(sleep[0], sleep[1], day)
            if point is not None:
                ax.plot([point[0]], [point[1]], marker="o", color=c["breakeven"], zorder=5,
                        markersize=4)
                infos.append(f"balanced {A.fmt_hm(day)} day: {A.fmt_hm(point[0])} awake "
                             f"+ {A.fmt_hm(point[1])} asleep")
    ax.set_xlim(0, top)
    ax.set_ylim(0, ymax)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True, nbins=12))
    ax.set_xlabel("Hours awake before falling asleep", color=c["text"], fontsize=label_pt)
    ax.set_ylabel("Length, hours", color=c["text"], fontsize=label_pt)
    return "Circadian: sleep vs. hours awake"


def _hourly_phase_line(ax, x, d, style, kind: str, flipped: bool) -> str:
    """Phase shift, Average per hour: per hour of x (start), the mean length
    d (start to end, already kept near its circular mean), joined from hour
    to hour around the clock (hours with fewer than 2 points skipped) and
    drawn wrapped at midnight, like SleepChart's phase lines."""
    hours = np.floor(x).astype(int) % 24
    centers, ends = [], []
    for h in range(24):
        sel = hours == h
        if sel.sum() >= 2:
            centers.append(h + 0.5)
            ends.append(h + 0.5 + float(d[sel].mean()))
    if len(centers) < 2:
        return ""
    # Closed around the clock: repeat the first hour after the last.
    xs = np.array(centers + [centers[0] + 24.0])
    ys = np.array(ends + [ends[0] + 24.0])
    fine = np.linspace(xs[0], xs[-1], 481)
    yf = np.interp(fine, xs, ys)
    fine, yf = fine % 24.0, yf % 24.0
    order = np.argsort(fine, kind="stable")
    fine, yf = fine[order], yf[order]
    jumps = np.where((np.abs(np.diff(yf)) > 12.0) | (np.diff(fine) > 1.0))[0]
    fine = np.insert(fine, jumps + 1, np.nan)
    yf = np.insert(yf, jumps + 1, np.nan)
    ax.plot(fine, yf, **style)
    lengths = np.array(ends) - np.array(centers)
    if flipped:
        lengths = 24.0 - lengths
    i, j = int(np.argmin(lengths)), int(np.argmax(lengths))
    what = "next onset" if kind == "n24" else "length"
    fmt = ((lambda v: f"{((v + 12.0) % 24.0 - 12.0) * 60:+.0f} min") if kind == "n24"
           else A.fmt_hm)
    return (f" (average per hour: {what} {fmt(lengths[i])} at {centers[i] - 0.5:02.0f}h to "
            f"{fmt(lengths[j])} at {centers[j] - 0.5:02.0f}h)")


def _draw_nap_comp(ax, layer: Layer, c: dict, o: "PlotOptions", infos: list[str],
                   label_pt: float) -> str:
    """Nap compensation (after SleepChart's Napping graph): per cycle, the
    minutes of naps against the main sleep's length; per half hour of
    sleep length the mean (dots sized by count), and the exponential fit."""
    ax.set_xlabel("Main sleep length, hours", color=c["text"], fontsize=label_pt)
    ax.set_ylabel("Naps in the cycle, minutes", color=c["text"], fontsize=label_pt)
    if not layer.xs:
        infos.append("no cycles in this range")
        return "Nap compensation"
    ax.scatter(layer.xs, layer.ys, s=o.get("scatter_size", 12), color=c["nap"],
               alpha=o.get("scatter_opacity_pct", 70) / 100.0 * 0.6, edgecolors="none", zorder=2,
               label="Naps in one cycle")
    fit = nap_fit(layer.xs, layer.ys)
    with_naps = sum(1 for y in layer.ys if y > 0)
    infos.append(f"{len(layer.xs)} cycles, {with_naps} with naps")
    if fit is not None:
        centers, means, counts, expo, slope = fit
        sizes = 10 + 60 * counts / counts.max()
        style = dict(color=c["ma_nap"], linewidth=o.get("ma_nap_width", 1.5), zorder=4)
        ax.plot(centers, means, linestyle=":", marker="o", markersize=5,
                label="Mean per half hour (dot size = cycles)", gid=TRACK_GID, **style)
        ax.scatter(centers, means, s=sizes, color=c["ma_nap"], zorder=5, edgecolors="none")
        if expo is not None and o.trend_enabled:
            xs = np.linspace(0.0, max(layer.xs), 200)
            ax.plot(xs, expo[0] * np.exp(-expo[1] * xs), linestyle="-", gid=TRACK_GID,
                    label=f"Fit: {expo[0]:.0f} min \u00d7 e^({-expo[1]:+.2f} \u00d7 hours)", **style)
        if slope is not None:
            infos.append(f"4-8 h sleeps: per hour less main sleep, {slope:+.0f} min of naps")
    ax.set_xlim(0, max(layer.xs) * 1.03)
    return "Nap compensation"


def _draw_two_process(ax, layer: Layer, c: dict, infos: list[str], label_pt: float) -> str:
    """Two-process model plot: sleeps as shaded spans, sleep pressure S
    (rises awake, falls asleep) and the two thresholds the body clock moves
    (sleep starts when S reaches the upper, ends at the lower); the model
    run on past the log dashed, its sleeps lighter."""
    ax.set_ylabel("Sleep pressure", color=c["text"], fontsize=label_pt)
    ax.set_xlabel("Date", color=c["text"], fontsize=label_pt)
    if layer.model is None:
        infos.append("not enough sleeps to fit the model (at least 3, plus 2 days to settle)")
        return "Two-process model"
    model, (times, s, up, low, logged, ran, k) = layer.model
    for spans, alpha, name in ((logged, 0.45, "Logged sleep"), (ran, 0.22, "Model's sleep")):
        if spans:
            x = date2num([a for a, _ in spans])
            w = date2num([b for _, b in spans]) - x
            ax.broken_barh(list(zip(x, w)), (0.0, 1.0), facecolors=c["sleep"], alpha=alpha,
                           zorder=1, label=name)
    for lo, hi, ls in ((0, k + 1, "-"), (k, len(times), "--")):
        if hi - lo < 2:
            continue
        past = ls == "-"
        ax.plot(times[lo:hi], s[lo:hi], color=c["pressure"], linewidth=1.2, linestyle=ls,
                zorder=4, label="Sleep pressure" if past else "Model run on (dashed)")
        ax.plot(times[lo:hi], up[lo:hi], color=c["threshold"], linewidth=1.0, linestyle=ls,
                zorder=3, label="Upper threshold: sleep starts" if past else "_")
        ax.plot(times[lo:hi], low[lo:hi], color=c["threshold"], linewidth=1.0, linestyle=ls,
                alpha=0.7, zorder=3, label="Lower threshold: sleep ends" if past else "_")
    ax.xaxis.set_major_locator(AutoDateLocator(minticks=3, maxticks=8))
    ax.xaxis.set_major_formatter(ConciseDateFormatter(ax.xaxis.get_major_locator()))
    series = " + ".join(n for kk, n in (("sleep", "sleeps"), ("nap", "naps"))
                        if kk in layer.parts)
    if "brief" in layer.parts:
        series += ", short wakes cut out"
    infos.append(f"{series[0].upper() + series[1:]}: body clock {A.fmt_hms(model.tau)}, "
                 f"amplitude {model.amp:.2f}, thresholds {model.upper:.2f} / {model.lower:.2f}, "
                 f"onsets and wake-ups about {A.fmt_hm(model.rms)} off")
    return "Two-process model"


# Short names of the moon phases on the moon plots' axes.
MOON_LABELS = {"new": "New", "waxing_crescent": "Wax. cr.", "first": "First q.",
               "waxing_gibbous": "Wax. gib.", "full": "Full", "waning_gibbous": "Wan. gib.",
               "last": "Last q.", "waning_crescent": "Wan. cr."}


# ... written out on the straight axes (Moon phase histogram, Length vs.
# moon phase), where there is room.
MOON_FULL_NAMES = {"New": "New moon", "Wax. cr.": "Waxing crescent", "First q.": "First quarter",
                   "Wax. gib.": "Waxing gibbous", "Full": "Full moon",
                   "Wan. gib.": "Waning gibbous", "Last q.": "Last quarter",
                   "Wan. cr.": "Waning crescent"}


def _moon_phases(o: "PlotOptions | None") -> list[tuple[float, str]]:
    """(elongation degrees, label) of the phases the moon plots label:
    Settings -> Global Settings -> Moon -> Moon phases."""
    names = A.MOON_MARKER_SETS.get(o.moon_phases if o is not None else "quarters",
                                   A.MOON_MARKER_SETS["quarters"])
    return [(A.MOON_PHASE_DEG[n], MOON_LABELS[n]) for n in names]


def _moon_icon(ax, deg: float, xy: tuple[float, float], transform, o: "PlotOptions",
               size: float):
    """One moon icon (dark disc with an outline, then the lit part, as on
    the chart) at `xy` in `transform`, not clipped."""
    from chart_widget import moon_marker_path
    c = o.colors
    kw = dict(linestyle="none", transform=transform, clip_on=False, zorder=12)
    lines = ax.plot([xy[0]], [xy[1]], marker="o", markersize=size,
                    markerfacecolor=c["background"], markeredgecolor=c["moon"],
                    markeredgewidth=0.8, **kw)
    if deg % 360.0 != 0.0:
        lines += ax.plot([xy[0]], [xy[1]], marker=moon_marker_path(deg, o.moon_view),
                         markersize=size, markerfacecolor=c["moon"], markeredgecolor="none",
                         markeredgewidth=0, **kw)
    for line in lines:  # inside the labels' pad: tight_layout needn't make room
        line.set_in_layout(False)


def _icon_size(o: "PlotOptions") -> float:
    return o.font_sizes()[2] * 1.05


def _moon_legend_side(ax) -> str:
    """ "lower left" or "lower right": the bottom corner whose bars (the
    tallest in each bin, over the outer quarter of the axis) are taller on
    average, so the legend lies on bars rather than over their tops."""
    tops: dict[float, float] = {}
    for cont in ax.containers:
        if isinstance(cont, BarContainer):
            for p in cont.patches:
                x = round(p.get_x() + p.get_width() / 2.0, 6)
                tops[x] = max(tops.get(x, 0.0), p.get_height())
    if not tops:
        return "lower right"
    xs = sorted(tops)
    n = max(1, len(xs) // 4)
    left = sum(tops[x] for x in xs[:n]) / n
    right = sum(tops[x] for x in xs[-n:]) / n
    return "lower left" if left > right else "lower right"


def _moon_axis(ax, o: "PlotOptions | None" = None):
    """x axis of the moon plots: moon age in days, labelled by phase (the
    chosen phases; with Show moon phases in plots, an icon between the axis
    and each label)."""
    phases = _moon_phases(o)
    ax.set_xlim(0, A.SYNODIC_DAYS)  # (Moon phases setting: which are labelled)
    ticks = [d / 360.0 * A.SYNODIC_DAYS for d, _ in phases] + [A.SYNODIC_DAYS]
    ax.set_xticks(ticks)
    names = [MOON_FULL_NAMES[name] for _, name in phases] + ["New moon"]
    # Two lines each, so they fit side by side also in a crowded grid.
    names = [n.replace(" ", "\n") for n in names]
    labels = ax.set_xticklabels(names)
    # The end labels inside the axis: the first left-aligned, the last
    # right-aligned (fixed ticks: tick 0 stays the first also when zoomed).
    labels[0].set_horizontalalignment("left")
    labels[-1].set_horizontalalignment("right")
    if o is None or not o.moon_icons:
        return
    size = _icon_size(o)
    ax.tick_params(axis="x", pad=size + 4)
    tr = offset_copy(ax.get_xaxis_transform(), fig=ax.figure, x=0.0, y=-(size / 2 + 2),
                     units="points")
    for x, (deg, _) in zip(ticks, phases + [(0.0, "")]):
        _moon_icon(ax, deg, (x, 0.0), tr, o, size)


def moon_text(age: float) -> str:
    """A moon age (days) as text: "day 3.2 (waxing crescent)"."""
    names = ["new", "waxing crescent", "first quarter", "waxing gibbous", "full",
             "waning gibbous", "last quarter", "waning crescent"]
    k = int(((age / A.SYNODIC_DAYS) * 8 + 0.5)) % 8
    return f"day {age:.1f} ({names[k]})"


def _p_text(p: float) -> str:
    return "< 0.001" if p < 0.001 else f"{p:.3f}" if p < 0.01 else f"{p:.2f}"


def _rayleigh_text(ages: list[float]) -> str:
    """Rayleigh test of the moon ages: do they bunch at one phase?"""
    res = A.rayleigh_test([a / A.SYNODIC_DAYS * 360.0 for a in ages])
    if res is None:
        return ""
    r, mean_deg, p = res
    return (f": clustering R = {r:.2f} around {moon_text(mean_deg / 360.0 * A.SYNODIC_DAYS)}, "
            f"p = {_p_text(p)}")


def _guide_lengths(center: int, spread: int) -> tuple[float, ...]:
    """The Phase shift guide lengths: center, and center -/+ spread."""
    lengths = [center - spread, center, center + spread] if spread else [center]
    return tuple(float(h) for h in lengths if h > 0)


def _phase_guides(ax, lengths, flipped: bool, color: str, label_pt: float):
    """Faint diagonals where y - x (clock times, wrapped) = a length: points
    of that length lie on them (24 h on y = x). flipped: y is the start, x
    the end (wakes with Swap off), so the lines run the other way."""
    first = True
    for hours in lengths:
        off = (-hours if flipped else hours) % 24.0
        segs = [((0.0, 24.0 - off), (off, 24.0))]
        if off > 0:
            segs.append(((24.0 - off, 24.0), (0.0, off)))
        for xs, ys in segs:
            ax.plot(xs, ys, color=color, linewidth=0.8, alpha=0.45, linestyle=":",
                    zorder=1, label=("Guides: " + ", ".join(f"{h:g} h" for h in lengths)
                                     if first else None))
            first = False
        # The length near the upper end of the line's longer part.
        xs, ys = max(segs, key=lambda seg: seg[0][1] - seg[0][0])
        x = xs[0] + 0.8 * (xs[1] - xs[0])
        ax.text(x, ys[0] + (x - xs[0]), f"{hours:g} h", color=color, alpha=0.8,
                fontsize=max(label_pt - 2, 5), ha="right", va="bottom", zorder=1)


def _clock_axis(ax):
    ax.set_xlim(0, 24)
    ax.set_xticks(range(0, 25, 3))
    ax.set_xticklabels([f"{h:02d}" for h in range(0, 25, 3)])


class PlotTypeCombo(QComboBox):
    """The plot list as a menu with submenus (PLOT_MENU: Orthogonal, Circle,
    Rose, Other) instead of one long list. Still a QComboBox (PLOTS as its
    items, currentText / currentIndexChanged, its colors, the keyboard);
    only the popup is the menu."""

    def showPopup(self):
        menu = QMenu(self)
        current = self.currentText()
        for title, runs in PLOT_MENU:
            sub = menu.addMenu(title)
            if any(current in run for run in runs):
                sub.setTitle(f"{title}  \u2190")  # where the current plot is
            for i, run in enumerate(runs):
                if i:
                    sub.addSeparator()
                for plot in run:
                    act = sub.addAction(plot)
                    act.setCheckable(True)
                    act.setChecked(plot == current)
                    act.triggered.connect(lambda _=False, p=plot: self.setCurrentText(p))
        menu.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def hidePopup(self):
        pass  # the menu closes itself


class PlotCell(QWidget):
    """One plot of the grid: pickers and Reset view, the canvas (mouse: see
    the module docstring), Y axis auto range / Auto range and the stats line."""

    def __init__(self, tab: "AnalysisTab", index: int, choice: list[str]):
        super().__init__()
        self.tab = tab
        self.index = index
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        row = QHBoxLayout()
        self.plot_combo = PlotTypeCombo()
        from themes import color_combo  # Settings -> GUI -> Drop-down list colors
        color_combo(self.plot_combo, "plot_type", tab.window.theme["ui"])
        self.plot_combo.addItems(PLOTS)
        self.plot_combo.setToolTip(
            "Which analysis this plot shows, in groups: Orthogonal (X-Y) plots, Circle plots, "
            "Rose plots, Other. The scatter plots put the clock time of falling "
            "asleep or waking up against the length of that sleep, or (Wake) of the time "
            "awake right before falling asleep / right after waking up. In the plot: drag to "
            "select, wheel to zoom, right-drag to pan, right-click for the menu. Phase shift: the "
            "clock time of falling asleep against the clock time of waking up (Wake: waking "
            "up against falling asleep again); on a Non-24 log the points march around the "
            "clock. Periodogram: how "
            "strongly the log repeats with each period (Settings -> Graphs -> Periodogram); "
            "its peak is the measured day length. Naps adds the ignored naps as sleep, Short "
            "wakes cuts the ignored short wakes out as wake. The Quality plots put each rated "
            "sleep's Sleep quality or Dream quality (Sleep log) against its length, short "
            "wakes, time falling asleep, hours awake before, or the date. Time of day rose / "
            "circle: the Time of day histogram on a 24 h clock face (00:00 at the top, "
            "clockwise); the wheel inside the circle scales it around its center, outside it "
            "raises the inner radius so small differences show. Moon phase rose / circle: the same on a lunar month (new moon "
            "at the top, clockwise, full moon at the bottom). Length vs. time falling asleep / "
            "waking up rose / circle: on the clock face, the mean length of the sleeps (or "
            "wakes...) that start / end at each time of day; the circle also has a point for "
            "each. Date-crossing chart: one row per main sleep, one column per "
            "24 h day; the next column is used when a sleep crosses midnight (wheel zooms "
            "both ways, drag selects a rectangle; Settings -> Graphs -> Date-crossing chart).")
        tips = {
            "sleep": "Sleeps (main sleeps when naps are ignored).",
            "nap": "Naps: sleeps shorter than the nap limit, when Ignore naps is on (Settings "
                   "-> Sleep / wake handling -> Naps; otherwise they are ordinary sleeps and this is greyed out).",
            "wake": "The times awake between main sleeps (ignored naps count as awake).",
            "moon": "The Moon's phase as a wave along the top of the plot: crest = full "
                    "moon, bottom = new moon (height: Settings -> Global Settings -> Moon). "
                    "Only on Length over dates; "
                    "the Moon phase plots put any kind against the moon phase.",
            "brief": "Short wakes: wakes shorter than the limit inside a sleep, when Ignore "
                     "short wakes is on (Settings -> Sleep / wake handling -> Short wakes; otherwise they are "
                     "ordinary wakes and this is greyed out). Count per cycle counts them.",
            "n24": "Non-24 day length: from one main sleep's onset to the next (spans outside "
                   "Settings -> Sleep / wake handling -> Non-24 days are left out as gaps). On Length over dates its "
                   "moving average line is the day length over time. On the Length vs. time "
                   "plots each day is placed at its first sleep's onset / wake-up (without "
                   "split nights it is that sleep + the wake after it).",
            "asleep": "Time asleep: on how many days you were asleep at each time of day "
                      "(sleeps and naps; ignored short wakes count as awake). Only on the "
                      "Time of day rose / circle; on the Moon phase rose / circle: hours "
                      "asleep per day at each moon phase.",
            "sq": "Sleep quality ratings (0-10, Sleep log / Sleepmeter FE). Only the rated "
                  "sleeps are shown.",
            "dq": "Dream quality ratings (the dreams' mood, -5 to +5, Sleep log / Sleepmeter "
                  "FE). Only sleeps with dreams are shown.",
        }
        if choice and choice[0] in PLOTS:
            self.plot_combo.setCurrentText(choice[0])
        chosen = parse_kinds(choice[1]) if len(choice) > 1 else ["sleep"]
        self.kind_checks: dict[str, QCheckBox] = {}
        for kind, name in KIND_NAMES.items():
            check = QCheckBox(name)
            check.setToolTip(tips[kind] + " Tick several to show them on the same axes.")
            check.setChecked(kind in chosen)
            check.toggled.connect(lambda on, k=kind: self._on_kind(k, on))
            self.kind_checks[kind] = check
        self.reset_button = QPushButton("Reset view")
        self.reset_button.setToolTip("Show the whole plot again (undo zooming and panning).")
        self.reset_button.clicked.connect(lambda: self.reset_view(propagate=True))
        row.addWidget(self.plot_combo)
        for check in self.kind_checks.values():
            row.addWidget(check)
        row.addStretch(1)
        row.addWidget(self.reset_button)
        layout.addLayout(row)

        self.fig = Figure(figsize=(4, 3))
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.canvas.setMinimumSize(80, 60)
        # The menu opens on a right-button release (see _on_release), so a
        # right-drag can pan.
        self.canvas.setContextMenuPolicy(Qt.PreventContextMenu)
        self.ax = self.fig.add_subplot(111)
        layout.addWidget(self.canvas, stretch=1)

        bottom = QHBoxLayout()
        self.log_check = QCheckBox("Log")
        self.log_check.setToolTip(
            "Logarithmic count axis, so bins with few entries still show next to tall ones. "
            "Histograms (the count axis) and the Periodogram (its power axis, so the "
            "5% level and smaller peaks show too); saved with the plot.")
        self.log_check.setChecked(len(choice) > 2 and choice[2] == "log")
        self.log_check.toggled.connect(self._on_log)
        self.auto_check = QCheckBox("Y axis auto range")
        self.auto_check.setChecked(True)
        self.auto_check.setToolTip(
            "On: the y axis fits what's visible as you zoom and pan. Off: it stays where it "
            "is; Auto range fits it once, and on scatter / line plots dragging selects a "
            "rectangle and the wheel zooms both axes. Zooming y by hand (left of the y axis, "
            "or Ctrl + wheel) turns this off.")
        self.auto_check.toggled.connect(self._on_auto)
        self.set_range_button = QPushButton("Auto range")
        from themes import color_button  # Settings -> GUI -> Button colors
        ui = tab.window.theme["ui"]
        color_button(self.reset_button, "reset_view", ui)
        color_button(self.set_range_button, "set_range", ui)
        self.set_range_button.setToolTip("Fit the y axis to what's visible now (once).")
        self.set_range_button.clicked.connect(self._fit_y_now)
        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        bottom.addWidget(self.log_check, 0, Qt.AlignTop)
        bottom.addWidget(self.auto_check, 0, Qt.AlignTop)
        bottom.addWidget(self.set_range_button, 0, Qt.AlignTop)
        bottom.addWidget(self.info_label, 1)
        layout.addLayout(bottom)

        self.plot_combo.currentIndexChanged.connect(self._on_choice)
        self._sync_n24_enabled()

        self.layers: list[Layer] | None = None
        self._options: PlotOptions | None = None
        self._hist = None
        self._base_info = ""
        self._drawn_plot: str | None = None
        self.rlim: tuple[float, float] | None = None  # clock faces: zoomed radius range
        self._full_rlim: tuple[float, float] = (0.0, 1.0)
        self._full_xlim: tuple[float, float] | None = None
        self.xlim: tuple[float, float] | None = None  # zoomed x view; None = everything
        self.ylim: tuple[float, float] | None = None  # fixed y view while Auto range is off
        self.span: tuple[float, float] | None = None  # selected x range, data units
        self.yspan: tuple[float, float] | None = None  # y range of a rectangle selection
        self._drag: dict | None = None
        self._span_patch = None
        self._band: tuple[float, float] | None = None  # y range picked left of the y axis
        self._band_patch = None
        self._hover_key = None   # (bin, layer) of the hovered histogram bar
        self._hover_text = None  # its info box, top center
        self._sel_text = None    # the selected bars' info box, top right
        self._pan: dict | None = None
        # Crosshair (the tab's Crosshair checkbox): blitted over the picture
        # saved on each draw, so moving it redraws only a few small artists.
        self._xh_bg = None            # the plot's picture without the crosshair
        self._xh_x: float | None = None  # its data x, None = hidden
        self._xh_y: float | None = None  # its data y (Date-crossing chart: horizontal line)
        self._xh: dict | None = None  # its artists, made on first use after a draw
        self.canvas.mpl_connect("draw_event", self._on_draw_event)
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_release_event", self._on_release)
        self.canvas.mpl_connect("scroll_event", self._on_scroll)
        self.canvas.mpl_connect("figure_leave_event", self._on_leave)
        self._sync_buttons()

    def choice(self) -> list[str]:
        """[plot, kinds]: what is saved per cell (kinds as "Sleep+Wake+...")."""
        return [self.plot_combo.currentText(), "+".join(KIND_NAMES[k] for k in self.kinds()),
                "log" if self.log_check.isChecked() else ""]

    def kinds(self) -> list[str]:
        return [k for k, check in self.kind_checks.items() if check.isChecked()]

    def _on_kind(self, kind: str, on: bool):
        if not on and not self.kinds():
            # At least one kind stays ticked.
            check = self.kind_checks[kind]
            check.blockSignals(True)
            check.setChecked(True)
            check.blockSignals(False)
            return
        self.tab.cell_choice_changed(self)

    def _sync_n24_enabled(self):
        """Grey out the kinds this plot can't show now (kind_fits); if none
        of the ticked ones fits, tick one that does (Sleep, or on Count per
        cycle Naps / Short wakes), so the boxes match what is drawn."""
        s = self.tab.window.settings
        fits = {k: kind_fits(k, self.plot, bool(s.ignore_naps), bool(s.merge_wakes))
                for k in KIND_NAMES}
        quality = self.plot in QUALITY_PLOTS
        for kind, check in self.kind_checks.items():
            check.setEnabled(fits[kind])
            # The ratings only on the Quality plots, the rest only elsewhere.
            check.setVisible((kind in RATING_KINDS) == quality)
        if not any(fits[k] for k in self.kinds()):
            for kind in ("sleep", "nap", "brief", "sq"):
                if fits[kind]:
                    check = self.kind_checks[kind]
                    check.blockSignals(True)
                    check.setChecked(True)
                    check.blockSignals(False)
                    break

    @property
    def plot(self) -> str:
        return self.plot_combo.currentText()

    @property
    def x_kind(self) -> str:
        return X_KIND[self.plot]

    def _on_choice(self, *_):
        self.tab.cell_choice_changed(self)

    # ---------- drawing ----------

    def draw(self, result, start, end, range_text, options: PlotOptions):
        if self.plot != self._drawn_plot:
            self.xlim = None  # another plot type: start from the whole view
            self.ylim = None
            self.rlim = None
        polar = self.plot in POLAR_PLOTS
        if polar != (self.ax.name == "polar"):
            # The clock faces need polar axes, the rest plain ones.
            self.fig.delaxes(self.ax)
            self.ax = self.fig.add_subplot(111, projection="polar" if polar else None)
        self._drawn_plot = self.plot
        self._sync_n24_enabled()
        self.layers = (plot_layers(self.plot, self.kinds(), result, start, end, options.n24_limits,
                                   options)
                       if result is not None else None)
        self._options = options
        self.span = self.yspan = None  # other data: the old range may mean nothing now
        self._span_patch = self._band_patch = None
        self._band = self._drag = None
        self._hover_key = self._hover_text = self._sel_text = None
        self._xh = None  # ax.clear() in draw_plot dropped the crosshair's artists
        self._base_info, self._hist = draw_plot(self.fig, self.ax, self.plot, self.layers,
                                                range_text, options, self._moons())
        self.info_label.setText(self._base_info)
        self.log_check.setEnabled(self._hist is not None or self.plot == PERIODOGRAM)
        if self.log_y:
            set_log_y(self.ax)
        try:
            self.fig.tight_layout()
        except ValueError:
            pass  # too small to lay out; keep the default margins
        self._full_xlim = tuple(self.ax.get_xlim())
        if polar:
            # Clock faces: only the radius range zooms (wheel; see _on_scroll).
            self._full_rlim = tuple(self.ax.get_ylim())
            if self.rlim is not None:
                self._set_rlim(*self.rlim)
            self._show_inner_radius()
        else:
            if self.xlim is not None:
                self.ax.set_xlim(*self.xlim)
            self._apply_y()
        self._sync_buttons()
        self.canvas.draw()

    def _moons(self) -> tuple[list[datetime], list[float]] | None:
        """The Moon's lit fraction (0 new .. 1 full) every 3 hours over this
        Length over dates plot's dates (display time), when its Moon box is
        ticked."""
        if (self.plot != SCATTER_DATES or "moon" not in self.kinds() or not self.layers
                or not any(layer.xs for layer in self.layers)):
            return None
        xs = [x for layer in self.layers for x in layer.xs]
        w = self.tab.window
        a, b = w.display_tz.to_utc(min(xs)), w.display_tz.to_utc(max(xs))
        times, lit = [], []
        u = a
        while True:
            times.append(w.display_tz.from_utc(u))
            lit.append(A.moon_illumination(u))
            if u >= b:
                return times, lit
            u = min(u + timedelta(hours=3), b)

    @property
    def _polar(self) -> bool:
        return self._drawn_plot in POLAR_PLOTS

    def _sync_buttons(self):
        polar = self._polar
        self.auto_check.setEnabled(not polar)  # clock faces: the wheel sets the radius
        self.set_range_button.setEnabled(not polar and not self.auto_check.isChecked())
        self.reset_button.setEnabled(self.xlim is not None or self.ylim is not None
                                     or self.rlim is not None)

    # ---------- y range ----------

    def _visible_y(self) -> tuple[float, float] | None:
        """y limits that fit the data inside the current x view."""
        if not self.layers:
            return None
        x0, x1 = self.ax.get_xlim()
        if self._hist is not None:
            edges, counts = self._hist
            inside = (edges[1:] > x0) & (edges[:-1] < x1)
            top = max((int(c[inside].max()) for c in counts if inside.any()), default=0)
            if self.log_y:
                return 0.8, max(top, 1) * 1.6  # just below 1: single counts still show
            return 0.0, max(top, 1) * 1.08
        if self.plot == STAIRCASE:  # the rows with a bar in view
            ys = [y for layer in self.layers for x, w, y in zip(layer.xs, layer.widths, layer.ys)
                  if x <= x1 and x + w >= x0]
            return (min(ys) - 0.6, max(ys) + 0.6) if ys else None
        ys = [y for layer in self.layers for x, y in zip(layer.xnums(), layer.ys) if x0 <= x <= x1]
        if not ys:
            return None
        if self.plot == PERIODOGRAM:  # room above the peak for its label
            levels = [v for layer in self.layers if layer.pg
                      for x, v in zip(layer.xs, layer.pg.threshold) if x0 <= x <= x1]
            top = max(ys + levels)
            if self.log_y:
                low = min((y for y in ys if y > 0), default=top * 1e-3)
                return max(low, top * 1e-4) * 0.8, top * 3.0
            return 0.0, top * 1.15 if top > 0 else 1.0
        if self.plot in QUALITY_PLOTS:  # the whole rating scale
            kinds = {layer.kind for layer in self.layers}
            return (min(RATING_LIMITS[k][0] for k in kinds) - 0.5,
                    max(RATING_LIMITS[k][1] for k in kinds) + 0.5)
        lo, hi = min(ys), max(ys)
        pad = max((hi - lo) * 0.06, 0.25)
        if self.plot == TWO_PROCESS:
            return -0.02, 1.05
        if self.plot == NAP_COMP:
            return 0.0, hi + pad
        if self.plot == CIRCADIAN:  # from 0, so the share-of-starts lines (scaled to it) show
            return 0.0, hi * 1.05
        if self.plot == SCATTER_PHASE:  # clock times: the whole day, or within it
            if self.xlim is None:
                return 0.0, 24.0
            return max(lo - pad, 0.0), min(hi + pad, 24.0)
        return max(lo - pad, 0.0), hi + pad

    def _apply_y(self):
        if self._polar:
            return  # the radius: _on_scroll / reset_view
        if self.auto_check.isChecked() or self.ylim is None:
            fit = self._visible_y()
            if fit is not None:
                self.ax.set_ylim(*fit)
            if not self.auto_check.isChecked():
                self.ylim = tuple(self.ax.get_ylim())
        else:
            self.ax.set_ylim(*self.ylim)

    def _on_auto(self, on: bool):
        if on:
            self.ylim = None
            self._apply_y()
            self.canvas.draw_idle()
        else:
            self.ylim = tuple(self.ax.get_ylim())
        self._sync_buttons()

    def _fit_y_now(self):
        fit = self._visible_y()
        if fit is not None:
            self.ax.set_ylim(*fit)
            self.ylim = fit
            self.canvas.draw_idle()

    # ---------- x view (zoom, pan, linking) ----------

    def set_x_view(self, xlim, propagate: bool = True):
        """Show x range `xlim` (None = everything); y follows if Auto range."""
        if self.layers is None or self._full_xlim is None:
            return
        if xlim is not None:
            f0, f1 = self._full_xlim
            x0, x1 = xlim
            # Not narrower than an hour on a date axis (the date ticks give up
            # below that) or a millionth of the whole otherwise.
            dates = isinstance(self.ax.xaxis.get_major_locator(), AutoDateLocator)
            least = min(f1 - f0, 1.0 / 24.0 if dates else (f1 - f0) * 1e-6)
            width = min(max(x1 - x0, least), f1 - f0)
            if width > x1 - x0:  # keep the middle where it was
                x0 = (x0 + x1 - width) / 2.0
            x0 = min(max(x0, f0), f1 - width)  # stay inside the whole view
            xlim = (x0, x0 + width)
            if abs(width - (f1 - f0)) < 1e-9 * max(1.0, abs(f1 - f0)):
                xlim = None
        self.xlim = xlim
        self.ax.set_xlim(*(xlim or self._full_xlim))
        if self.auto_check.isChecked():
            self._apply_y()
        self._sync_buttons()
        self.canvas.draw_idle()
        if propagate:
            self.tab.link_x(self)

    def reset_view(self, propagate: bool = False):
        """Everything in view again, with Auto range back on."""
        self.ylim = None
        if self.rlim is not None:
            self.rlim = None
            self._set_rlim(*self._full_rlim)
            self._show_inner_radius()
        self.auto_check.blockSignals(True)
        self.auto_check.setChecked(True)
        self.auto_check.blockSignals(False)
        self.set_x_view(None, propagate=propagate)
        self._apply_y()
        self._sync_buttons()
        self.canvas.draw_idle()

    def _y_fwd(self, y: float) -> float:
        """y in the axis' own scale (log10 on a Log y axis), for zoom/pan math."""
        return math.log10(max(y, 1e-9)) if self.log_y else y

    def _y_back(self, v: float) -> float:
        return 10.0 ** v if self.log_y else v

    @property
    def log_y(self) -> bool:
        return ((self._hist is not None or self._drawn_plot == PERIODOGRAM)
                and self.log_check.isChecked())

    def _on_log(self, on: bool):
        self.ylim = None  # the old (linear or log) range means little on the other scale
        self.tab.cell_choice_changed(self)

    def _on_scroll(self, event):
        if self.layers is None or event.x is None:
            return
        factor = ZOOM_STEP ** event.step  # step > 0: wheel away from you = zoom in
        ctrl = bool(QApplication.keyboardModifiers() & Qt.ControlModifier)
        if self._polar:
            self._zoom_radius(factor, not self._inside_circle(event))
            return
        region = self._region(event)
        zoom_y = region == "left" or ctrl or (region == "plot" and (
            self._drawn_plot == STAIRCASE
            or (self._hist is None and not self.auto_check.isChecked())))
        zoom_x = not (region == "left" or ctrl)
        # Over a scatter / line plot with Y axis auto range off both axes zoom
        # around the pointer (on: y stays fitted, x only); under the x axis
        # only x, left of the y axis (or with Ctrl) only y.
        x, y = self.ax.transData.inverted().transform((event.x, event.y))
        if zoom_y:
            y, (y0, y1) = self._y_fwd(y), (self._y_fwd(v) for v in self.ax.get_ylim())
            self.ylim = (self._y_back(y - (y - y0) * factor), self._y_back(y + (y1 - y) * factor))
            self.ax.set_ylim(*self.ylim)
            if self.auto_check.isChecked():
                self.auto_check.blockSignals(True)
                self.auto_check.setChecked(False)  # a hand-set y would snap back otherwise
                self.auto_check.blockSignals(False)
            self._sync_buttons()
            if not zoom_x:
                self.canvas.draw_idle()
                return
        x0, x1 = self.ax.get_xlim()
        self.set_x_view((x - (x - x0) * factor, x + (x1 - x) * factor))

    def _zoom_radius(self, factor: float, outside: bool):
        """Clock faces. Inside the circle the wheel scales it around its
        center: only the outer edge moves (with the inner radius at 0 the
        shapes keep their true proportions). Outside the circle it moves the
        inner radius instead, the outer edge staying, which amplifies the
        differences between the bins (the center is then that value, shown
        there). Never past the full range; Reset view puts back 0 .. the
        largest value."""
        f0, f1 = self._full_rlim
        r0, r1 = self.ax.get_ylim()
        least = (f1 - f0) * 0.02
        if outside:
            r0 = min(max(r1 - (r1 - r0) * factor, f0), r1 - least)
        else:
            r1 = min(max(r0 + (r1 - r0) * factor, r0 + least), f1)
        full = abs(r0 - f0) < 1e-9 and abs(r1 - f1) < 1e-9
        self.rlim = None if full else (r0, r1)
        self._set_rlim(r0, r1)
        self._show_inner_radius()
        self._sync_buttons()
        self.canvas.draw_idle()

    def _inside_circle(self, event) -> bool:
        """Is the pointer within the clock face's rim (axes units: center
        (0.5, 0.5), radius 0.5)?"""
        x, y = self.ax.transAxes.inverted().transform((event.x, event.y))
        return (x - 0.5) ** 2 + (y - 0.5) ** 2 <= 0.25

    def _set_rlim(self, r0: float, r1: float):
        """A clock face's radius range. matplotlib (3.11) keeps a line's
        transformed path from before a polar rmin change, so outlines drawn
        earlier stayed at the old radii (or vanished) after a zoom: setting
        the transform again makes them recompute it."""
        self.ax.set_ylim(r0, r1)
        for line in self.ax.get_lines():
            line.set_transform(line.get_transform())

    def _show_inner_radius(self):
        """Zoomed clock faces: the center is the inner radius, not 0, so say
        so there (in the radius labels' own format)."""
        text = getattr(self, "_inner_text", None)
        if text is not None and text.axes is self.ax:
            text.remove()
        self._inner_text = None
        if self.rlim is None or self.rlim[0] <= 1e-9:
            return
        value = float(f"{self.rlim[0]:.3g}")  # 3 digits, in the rings' format
        fmt = self.ax.yaxis.get_major_formatter()
        try:
            label = fmt(value, 0) if isinstance(fmt, FuncFormatter) else ""
        except Exception:  # noqa: BLE001 - any formatter quirk: plain number
            label = ""
        label = label or f"{value:g}"
        labels = self.ax.yaxis.get_ticklabels()
        size = labels[0].get_fontsize() if labels else 8
        color = labels[0].get_color() if labels else "grey"
        self._inner_text = self.ax.text(
            0.5, 0.5, label, transform=self.ax.transAxes, ha="center", va="center",
            fontsize=size, color=color, zorder=11,
            bbox=dict(boxstyle="round,pad=0.2", fc=self.ax.get_facecolor(), ec="none",
                      alpha=0.8))

    # ---------- mouse buttons ----------

    def _region(self, event) -> str | None:
        """Where a press lands: "plot" (inside the axes), "below" (under the
        x axis), "left" (left of the y axis), or None."""
        if event.x is None:
            return None
        box = self.ax.bbox
        inside_x = box.x0 <= event.x <= box.x1
        inside_y = box.y0 <= event.y <= box.y1
        if inside_x and inside_y:
            return "plot"
        if inside_x and event.y < box.y0:
            return "below"
        if inside_y and event.x < box.x0:
            return "left"
        return None

    def _data_xy(self, event) -> tuple[float, float]:
        """Pointer position in data units, also outside the axes."""
        x, y = self.ax.transData.inverted().transform((event.x, event.y))
        return float(x), float(y)

    def _on_press(self, event):
        if self.layers is None:
            return
        region = self._region(event)
        if region is None:
            return
        if self._polar:  # no selections on the clock faces; right-click: the menu
            if event.button == 3:
                self._pan = dict(px=event.x, py=event.y, moving=False, polar=True)
            return
        if event.button == 3 and region == "plot":
            self._pan = dict(px=event.x, py=event.y, xlim=self.ax.get_xlim(),
                             ylim=self.ax.get_ylim(), moving=False)
        elif event.button == 1:
            x, y = self._data_xy(event)
            if region == "left":
                mode = "yzoom"
            elif region == "plot" and (self._drawn_plot == STAIRCASE or (
                    self._hist is None and not self.auto_check.isChecked())):
                mode = "rect"  # scatter / line plots with a fixed y range: a 2D selection
            else:
                mode = "x"
            self._drag = dict(mode=mode, x0=x, y0=y, before=(self.span, self.yspan),
                              band=self._band)
            self._set_hover(None)
            if mode == "yzoom":
                self._show_band((y, y))
            else:
                self._set_span((x, x), (y, y) if mode == "rect" else None, link=False)

    def _on_leave(self, _event):
        self._set_hover(None)
        self._crosshair_move(None)

    # ---------- crosshair ----------

    def _crosshair_on(self) -> bool:
        """Crosshair on (rose / circle plots: always, for the hover)."""
        return ((bool(self.tab.window.settings.plot_crosshair) or self._polar)
                and self.layers is not None and self._options is not None)

    def crosshair_changed(self):
        """The Crosshair checkbox changed: redraw, which saves (or drops) the
        picture it is drawn over."""
        self._xh_x = None
        self.canvas.draw_idle()

    def _on_draw_event(self, _event):
        """After every draw: keep the new picture for the crosshair, and put
        the crosshair back on it where the pointer is."""
        self._xh_bg = self.canvas.copy_from_bbox(self.fig.bbox) if self._crosshair_on() else None
        if self._xh_bg is not None and self._xh_x is not None:
            self._paint_crosshair()  # into this draw's picture, shown with it

    def _crosshair_move(self, event, blit: bool = True):
        """Move the crosshair to the pointer (event None or outside the plot
        area: hide it). blit=False only notes the place, for a redraw that
        is already coming (a drag)."""
        x = y = None
        if (self._xh_bg is not None and event is not None and event.x is not None
                and self._pan is None and self._region(event) == "plot"):
            x, y = self._data_xy(event)
        if self._xh_bg is None or (x is None and self._xh_x is None):
            self._xh_x = None
            return
        self._xh_x = x
        self._xh_y = y
        if not blit:
            return
        self.canvas.restore_region(self._xh_bg)
        if x is not None:
            self._paint_crosshair()
        self.canvas.blit(self.fig.bbox)

    def _crosshair_artists(self) -> dict:
        """The crosshair's artists, made once per draw: the vertical line and,
        per tracked line (TRACK_GID: trend, average, fit), a line to the y
        axis, a dot where it crosses, and a value at the top right. They are
        NOT added to the axes (only pointed at them): as children they would
        count in the legend's "best" place, which then moved on every redraw
        of it (a second legend), and in the data limits."""
        if self._xh is None:
            ax = self.ax
            c = self._options.colors
            color = c.get("crosshair", c["text"])
            size = self._options.font_sizes()[2]
            opacity = self._options.get("legend_opacity_pct", 85) / 100.0

            def attach(artist, transform):
                artist.set_figure(self.fig)
                artist.axes = ax
                artist.set_transform(transform)
                artist.set_clip_path(ax.patch)
                return artist

            def line(transform=None, **kw):
                return attach(Line2D([], [], animated=True, **kw), transform or ax.transData)

            tracked = [ln for ln in ax.get_lines() if ln.get_gid() == TRACK_GID]
            vline = line(ax.get_xaxis_transform(), color=color, linewidth=0.8, zorder=7)
            # Date-crossing chart: also a horizontal line (its rows).
            hline_y = line(ax.get_yaxis_transform(), color=color, linewidth=0.8, zorder=7)
            parts = []
            for ln in tracked:
                hline = line(color=color, linewidth=0.7, linestyle=(0, (4, 3)), zorder=7)
                dot = line(color=ln.get_color(), marker="o", markersize=4, linestyle="none",
                           zorder=8)
                text = Annotation(
                    "", xy=(0.98, 0.97), xycoords="axes fraction", xytext=(0, 0),
                    textcoords="offset points", ha="right", va="top", fontsize=size,
                    color=ln.get_color(), zorder=8, animated=True, annotation_clip=False,
                    bbox=dict(boxstyle="round,pad=0.2", facecolor=c["background"],
                              edgecolor="none", alpha=opacity))
                text.set_figure(self.fig)
                text.axes = ax
                parts.append((ln, hline, dot, text))
            # Rose / circle plots: a line from the center to the pointer, and
            # the bin's text plus one line per layer, right of the circle.
            radial = line(color=color, linewidth=0.8, zorder=7)
            polar = getattr(ax, "_sl_polar", None) if self._polar else None
            texts = []
            for row_color in ([c["text"]] + [r[1] for r in polar["rows"]] if polar else []):
                text = Annotation(
                    "", xy=(0.995, 0.01), xycoords="figure fraction", xytext=(0, 0),
                    textcoords="offset points", ha="right", va="bottom", fontsize=size,
                    color=row_color, zorder=8, animated=True, annotation_clip=False,
                    bbox=dict(boxstyle="round,pad=0.2", facecolor=c["background"],
                              edgecolor="none", alpha=opacity))
                text.set_figure(self.fig)
                text.axes = ax
                texts.append(text)
            # Where the pointer is along x (date / time, length...), first
            # in the column of values, in the text color.
            xtext = Annotation(
                "", xy=(0.98, 0.97), xycoords="axes fraction", xytext=(0, 0),
                textcoords="offset points", ha="right", va="top", fontsize=size,
                color=c["text"], zorder=8, animated=True, annotation_clip=False,
                bbox=dict(boxstyle="round,pad=0.2", facecolor=c["background"],
                          edgecolor="none", alpha=opacity))
            xtext.set_figure(self.fig)
            xtext.axes = ax
            self._xh = dict(vline=vline, hline=hline_y, parts=parts, size=size, xtext=xtext,
                            radial=radial, polar=polar, polar_texts=texts)
        return self._xh

    def _paint_petals(self, k: int):
        """Rose plots: draw bin k's petals again, tinted toward the hover
        color (as the histograms' bars)."""
        o = self._options
        amount = o.get("hover_tint_pct", 40) / 100.0
        if amount <= 0:
            return
        hover = np.array(to_rgba(o.colors["hover"])[:3])
        for cont in self.ax.containers:
            if not isinstance(cont, BarContainer) or k >= len(cont.patches):
                continue
            patch = cont.patches[k]
            old = patch.get_facecolor()
            mixed = np.array(old[:3]) * (1 - amount) + hover * amount
            patch.set_facecolor((*mixed, old[3]))
            self.ax.draw_artist(patch)
            patch.set_facecolor(old)

    def _paint_polar_crosshair(self, art: dict):
        """Rose / circle plots: the line from the center to the pointer and
        what the bin under it holds."""
        ax = self.ax
        polar = art["polar"]
        if polar is None or self._xh_y is None:
            return
        theta = self._xh_x % (2.0 * math.pi)
        r0, r1 = ax.get_ylim()
        r = min(max(self._xh_y, r0), r1)
        k = int(np.searchsorted(polar["theta"], theta, side="right")) - 1
        k = min(max(k, 0), len(polar["bins"]) - 1)
        crosshair = bool(self.tab.window.settings.plot_crosshair)
        if not crosshair and self._xh_y > max(float(polar["top"][k]), r0):
            return  # without the crosshair: only over a petal / inside the outline
        self._paint_petals(k)
        if crosshair:
            art["radial"].set_data([theta, theta], [r0, r])
            ax.draw_artist(art["radial"])
        lines = [polar["bins"][k]] + [f"{name}: {vals[k]}" for name, _, vals in polar["rows"]]
        legend = ax.get_legend()
        if legend is not None and legend.get_visible():
            ax.draw_artist(legend)
        step = art["size"] * 1.7
        n = len(lines)
        for row, (text, line) in enumerate(zip(art["polar_texts"], lines)):
            text.set_text(line)
            text.xyann = (0.0, (n - 1 - row) * step)  # bottom right of the plot, upward
            ax.draw_artist(text)

    def _boxes(self) -> list:
        """Window extents of what the crosshair values must not cover: the
        legend and the histograms' info boxes."""
        renderer = self.canvas.get_renderer()
        out = []
        legend = self.ax.get_legend()
        if legend is not None and legend.get_visible():
            out.append(legend.get_window_extent(renderer))
        for box in (self._hover_text, self._sel_text):
            if box is not None:
                out.append(box.get_window_extent(renderer))
        return out

    def _place_values(self, texts: list, step_pt: float):
        """Put the crosshair values (a column of annotations) at the top
        right; if that covers the legend or an info box, left of the legend,
        then top left, then under the legend: the first place that is free."""
        if not texts:
            return
        renderer = self.canvas.get_renderer()
        avoid = self._boxes()
        inv = self.ax.transAxes.inverted()
        places = [(0.98, 0.97, "right")]
        legend = self.ax.get_legend()
        if legend is not None and avoid:
            lb = avoid[0]
            lx0, ly0 = (float(v) for v in inv.transform((lb.x0, lb.y0)))
            lx1 = float(inv.transform((lb.x1, lb.y1))[0])
            places += [(float(lx0) - 0.01, 0.97, "right"), (0.02, 0.97, "left"),
                       (float(lx1), float(ly0) - 0.02, "right")]
        else:
            places.append((0.02, 0.97, "left"))

        def put(x, y, ha):
            for row, text in enumerate(texts):
                text.set_horizontalalignment(ha)
                text.xy = (x, y)
                text.xyann = (0.0, -row * step_pt)

        for x, y, ha in places:
            put(x, y, ha)
            ext = [t.get_window_extent(renderer) for t in texts]
            if not any(e.overlaps(b) for e in ext for b in avoid):
                return
        put(*places[0])

    def _paint_crosshair(self):
        """Draw the crosshair over the saved picture: its lines, then the
        legend and info boxes again (so the lines go behind them), then the
        values."""
        ax = self.ax
        x = self._xh_x
        art = self._crosshair_artists()
        if self._polar:
            self._paint_polar_crosshair(art)
            return
        art["vline"].set_data([x, x], [0.0, 1.0])
        ax.draw_artist(art["vline"])
        y_ptr = getattr(self, "_xh_y", None)
        if self._drawn_plot == STAIRCASE and y_ptr is not None:
            art["hline"].set_data([0.0, 1.0], [y_ptr, y_ptr])
            ax.draw_artist(art["hline"])
        left = min(ax.get_xlim())
        step = art["size"] * 1.7
        hits = [(part, y) for part in art["parts"] if part[0].get_visible()
                for y in [line_y_at(part[0], x)] if y is not None]
        texts = []
        for (ln, hline, dot, text), y in hits:
            hline.set_data([left, x], [y, y])
            dot.set_data([x], [y])
            ax.draw_artist(hline)
            ax.draw_artist(dot)
            name = ln.get_label()
            name = "" if name.startswith("_") else f"{name} = "
            text.set_text(name + crosshair_value(self.plot, y))
            texts.append(text)
        where = crosshair_x_text(self._drawn_plot, ax, x, y_ptr)
        if where:
            art["xtext"].set_text(where)
            texts.insert(0, art["xtext"])
        legend = ax.get_legend()
        if legend is not None and legend.get_visible():
            ax.draw_artist(legend)
        for box in (self._hover_text, self._sel_text):
            if box is not None:
                ax.draw_artist(box.box)
        self._place_values(texts, step)
        for text in texts:
            ax.draw_artist(text)

    def _on_motion(self, event):
        self._crosshair_move(event, blit=self._drag is None and self._pan is None)
        if self._pan is not None and event.x is not None:
            p = self._pan
            if p.get("polar"):
                return
            dx, dy = event.x - p["px"], event.y - p["py"]
            tol = int(self.tab.window.settings.right_drag_tolerance_px)
            if not p["moving"] and max(abs(dx), abs(dy)) <= tol:
                return
            p["moving"] = True
            bbox = self.ax.bbox
            (x0, x1), (y0, y1) = p["xlim"], p["ylim"]
            shift_x = -dx * (x1 - x0) / max(bbox.width, 1)
            if not self.auto_check.isChecked():
                # Through the y scale (linear or log): the view moves with the pointer.
                f0, f1 = self._y_fwd(y0), self._y_fwd(y1)
                shift = -dy * (f1 - f0) / max(bbox.height, 1)
                self.ylim = (self._y_back(f0 + shift), self._y_back(f1 + shift))
                self.ax.set_ylim(*self.ylim)
            self.set_x_view((x0 + shift_x, x1 + shift_x))
            return
        d = self._drag
        if d is None:
            self._hover(event)
            return
        if event.x is None:
            return
        x, y = self._data_xy(event)
        if d["mode"] == "yzoom":
            self._show_band((min(d["y0"], y), max(d["y0"], y)))
            return
        xs = (min(d["x0"], x), max(d["x0"], x))
        ys = (min(d["y0"], y), max(d["y0"], y)) if d["mode"] == "rect" else None
        self._set_span(xs, ys, link=False)

    def _on_release(self, event):
        if event.button == 3 and self._pan is not None:
            moved = self._pan["moving"]
            self._pan = None
            if not moved:
                self._context_menu()
            return
        d = self._drag
        if event.button != 1 or d is None:
            return
        self._drag = None
        x, y = d["x0"], d["y0"]
        old_band = d["band"]
        if d["mode"] == "yzoom":
            band = self._band
            if band is not None and band[1] > band[0]:
                return  # a y range: it stays shown; a click inside zooms to it
            self._show_band(None)  # a click: inside the previous y range zooms to it
            if old_band is not None and old_band[0] <= y <= old_band[1]:
                self.set_y_view(old_band)
            return
        if self.span is not None and self.span[1] <= self.span[0]:
            # A click: inside the previous selection zooms to it, inside a y
            # range zooms y to it, on a histogram bar selects it, else clears.
            # Inside both an x range and a y range: zoom to where they cross.
            (span, yspan) = d["before"]
            in_span = span is not None and span[0] <= x <= span[1] and (
                yspan is None or yspan[0] <= y <= yspan[1])
            in_band = old_band is not None and old_band[0] <= y <= old_band[1]
            if in_span:
                self._set_span(None, None)
                if in_band:
                    self._show_band(None)
                    self.set_y_view(old_band)
                elif yspan is not None:
                    self.set_y_view(yspan)
                self.set_x_view(span)
            elif in_band:
                self._show_band(None)
                self._set_span(span, yspan, link=False)  # the x range stays
                self.set_y_view(old_band)
            else:
                self._set_span(None, None)
                self._show_band(None)
                bar = self._bar_at(x, y)
                if bar is not None:
                    edges = self._hist[0]
                    self._set_span((float(edges[bar[0]]), float(edges[bar[0] + 1])))
            self._hover(event)
            return
        self.tab.link_span(self)

    def set_y_view(self, ylim):
        """A hand-picked y range (turns Auto range off)."""
        self.ylim = tuple(ylim)
        self.ax.set_ylim(*self.ylim)
        if self.auto_check.isChecked():
            self.auto_check.blockSignals(True)
            self.auto_check.setChecked(False)
            self.auto_check.blockSignals(False)
        self._sync_buttons()
        self.canvas.draw_idle()

    def _show_band(self, band):
        """The y range picked (or being dragged) left of the y axis; None hides it."""
        self._band = band
        if self._band_patch is not None:
            self._band_patch.remove()
            self._band_patch = None
        if band is not None and self._options is not None:
            self._band_patch = self.ax.axhspan(*band, color=self._options.colors["text"],
                                               alpha=0.18, zorder=0.5)
        self.canvas.draw_idle()

    # ---------- histogram bar info ----------

    def _bar_at(self, x: float, y: float) -> tuple[int, int | None] | None:
        """The histogram bar under data point (x, y): (bin, layer index, or
        None where the bin's bars overlap), or None if not on a bar."""
        if self._hist is None or self.layers is None:
            return None
        edges, counts = self._hist
        i = int(np.searchsorted(edges, x, side="right")) - 1
        if not (0 <= i < len(edges) - 1) or y < 0:
            return None
        side = (len(counts) > 1 and self._options is not None
                and self._options.get("hist_overlap", "front") == "side")
        if side:
            n = len(counts)
            j = min(int((x - edges[i]) / max(edges[i + 1] - edges[i], 1e-12) * n), n - 1)
            return (i, j) if y <= counts[j][i] else None
        return (i, None) if y <= max(c[i] for c in counts) else None

    def _bin_range_text(self, x0: float, x1: float) -> str:
        if self.plot in MOON_PLOTS:
            return f"moon day {x0:.1f} \u2013 {x1:.1f}"
        if self.plot == HIST_COUNT:
            lo, hi = math.ceil(x0), math.floor(x1)
            return f"{lo} per cycle" if lo == hi else f"{lo} \u2013 {hi} per cycle"
        if self.plot == HIST_CLOCK:
            return f"{A.fmt_hm(x0):0>5} \u2013 {A.fmt_hm(x1):0>5}"
        if self.plot == HIST_LOGLEN:
            return f"{A.fmt_hm(10 ** x0 / 60.0)} \u2013 {A.fmt_hm(10 ** x1 / 60.0)} h"
        return f"{A.fmt_hm(x0)} \u2013 {A.fmt_hm(x1)} h"

    def _bar_lines(self, mask, only: int | None = None) -> list[tuple[str, str]]:
        """One (text, color) line per layer: how many of its values fall in
        the bins of `mask`, and their share of the layer's total; in the
        layer's bar color."""
        counts = self._hist[1]
        colors = self._options.colors
        lines = []
        for j, (layer, c) in enumerate(zip(self.layers, counts)):
            if only is not None and j != only:
                continue
            n, total = int(c[mask].sum()), int(c.sum())
            pct = f" ({100.0 * n / total:.0f}%)" if total else ""
            lines.append((f"{n} {_layer_name(layer, self.plot)}{pct}",
                          colors.get(layer.kind, colors["text"])))
        return lines

    def _info_box(self, title: str, lines: list[tuple[str, str]], x: float, ha: str,
                  kind: str) -> "InfoBox":
        """An info box at the top of the axes: the title line in the Hover
        info text color (for the hovered bar and the selection alike, `kind`
        is only a label), then one line
        per (text, color), each in its own (bar) color."""
        o = self._options
        c = o.colors
        size = o.font_sizes()[2]
        return InfoBox(self.ax, [(title, c["hover_info_text"])] + lines, x, ha, size,
                       c["hover_info_bg"], o.get("legend_opacity_pct", 85) / 100.0)

    def _hover(self, event):
        """Show what the histogram bar under the pointer holds (top center)."""
        if self._hist is None or self._pan is not None:
            return
        key = None
        if event.x is not None and self._region(event) == "plot":
            x, y = self._data_xy(event)
            if self._xh_bg is not None:
                # Crosshair on: the bin under its line, whatever the height
                # (every kind in it, also when the bars stand side by side).
                key = self._bar_at(x, 0.0)
                key = (key[0], None) if key is not None else None
            else:
                key = self._bar_at(x, y)
        self._set_hover(key)

    def _bar_patches(self, key) -> list:
        """The bar rectangles of hover key (bin, layer or None)."""
        i, j = key
        containers = [c for c in self.ax.containers if isinstance(c, BarContainer)]
        if j is not None and len(containers) > 1:
            containers = containers[j:j + 1]  # side by side: one bar per layer
        return [c.patches[i] for c in containers if i < len(c.patches)]

    def _tint(self, key, on: bool):
        """Blend the key's bars toward the hover color, or restore them."""
        o = self._options
        amount = o.get("hover_tint_pct", 40) / 100.0 if o is not None else 0.0
        if key is None or self._hist is None or amount <= 0:
            return
        hover = np.array(to_rgba(o.colors["hover"])[:3])
        for patch in self._bar_patches(key):
            if on:
                patch._sl_color = patch.get_facecolor()
                r, g, b, a = patch._sl_color
                mixed = np.array((r, g, b)) * (1 - amount) + hover * amount
                patch.set_facecolor((*mixed, a))
            elif hasattr(patch, "_sl_color"):
                patch.set_facecolor(patch._sl_color)

    def _set_hover(self, key):
        if key == self._hover_key:
            return
        self._tint(self._hover_key, False)
        self._tint(key, True)
        self._hover_key = key
        if self._hover_text is not None:
            self._hover_text.remove()
            self._hover_text = None
        if key is not None and self._hist is not None and self._options is not None:
            edges = self._hist[0]
            i, j = key
            mask = np.zeros(len(edges) - 1, dtype=bool)
            mask[i] = True
            self._hover_text = self._info_box(self._bin_range_text(edges[i], edges[i + 1]),
                                              self._bar_lines(mask, j), 0.5, "center", "hover")
            self._place_hover()
        self.canvas.draw_idle()

    def _place_hover(self):
        """Top center, unless that covers the selection's box or the legend:
        then top left, then under the legend."""
        if self._hover_text is None:
            return
        renderer = self.canvas.get_renderer()
        avoid = []
        if self._sel_text is not None:
            avoid.append(self._sel_text.get_window_extent(renderer))
        legend = self.ax.get_legend()
        places = [(0.5, 0.97, "center"), (0.02, 0.97, "left")]
        if legend is not None and legend.get_visible():
            lb = legend.get_window_extent(renderer)
            avoid.append(lb)
            inv = self.ax.transAxes.inverted()
            ly0 = float(inv.transform((lb.x0, lb.y0))[1])
            lx1 = float(inv.transform((lb.x1, lb.y1))[0])
            places.append((float(lx1), float(ly0) - 0.02, "right"))
        for x, y, ha in places:
            self._hover_text.place(x, ha, y)
            ext = self._hover_text.get_window_extent(renderer)
            if not any(ext.overlaps(b) for b in avoid):
                return
        self._hover_text.place(0.5, "center")

    def _show_sel_text(self):
        """The selected bars' info box: top right, left of the legend."""
        if self._sel_text is not None:
            self._sel_text.remove()
            self._sel_text = None
        if (self._hist is None or self.span is None or self._options is None
                or self.span[1] <= self.span[0]):
            return
        edges = self._hist[0]
        x0, x1 = self.span
        eps = 1e-9
        mask = (edges[:-1] >= x0 - eps) & (edges[1:] <= x1 + eps)
        right = 0.98
        legend = self.ax.get_legend()
        if legend is not None:
            box = legend.get_window_extent(self.canvas.get_renderer())
            right = float(self.ax.transAxes.inverted().transform((box.x0, box.y1))[0]) - 0.01
        self._sel_text = self._info_box("Selected " + self._bin_range_text(x0, x1),
                                        self._bar_lines(mask), right, "right", "sel")
        self._place_hover()

    # ---------- range selection ----------

    def _x_value(self, x: float):
        """A data x as the layers' x type (naive datetime on the timeline)."""
        if self.plot in TIMELINE_PLOTS:
            return num2date(x).replace(tzinfo=None)
        return x

    def _snap(self, span):
        """On histograms, widen the span outward to whole bins."""
        if span is None or self._hist is None or span[1] <= span[0]:
            return span
        edges = self._hist[0]
        i0 = max(int(np.searchsorted(edges, span[0], side="right")) - 1, 0)
        i1 = min(int(np.searchsorted(edges, span[1], side="left")), len(edges) - 1)
        return float(edges[i0]), float(edges[max(i1, i0 + 1)])

    def _set_span(self, span, yspan=None, link: bool = True):
        """Select x range `span` (and y range `yspan`: a rectangle), or clear
        with None. `link` passes the x range on to linked plots."""
        self.span = self._snap(span)
        self.yspan = yspan if self.span is not None else None
        if self._span_patch is not None:
            self._span_patch.remove()
            self._span_patch = None
        if self.span is not None and self._options is not None:
            color = self._options.colors["text"]
            if self.yspan is not None:
                (x0, x1), (y0, y1) = self.span, self.yspan
                self._span_patch = self.ax.add_patch(Rectangle(
                    (x0, y0), x1 - x0, y1 - y0, facecolor=to_rgba(color, 0.18), zorder=0.5,
                    edgecolor=to_rgba(color, 0.6), linewidth=1))
            else:
                self._span_patch = self.ax.axvspan(*self.span, color=color, alpha=0.18,
                                                   zorder=0.5)
        self.info_label.setText(self._span_info() or self._base_info)
        self._show_sel_text()
        self.canvas.draw_idle()
        if link:
            self.tab.link_span(self)

    def _in_span(self, layer: Layer) -> list[int]:
        """Indices of the layer's points inside the selection (on
        histograms: inside its whole bins; with a rectangle: also inside
        its y range)."""
        lo, hi = (self._x_value(x) for x in self.span)
        if self._hist is not None:
            return [i for i, x in enumerate(layer.xs) if lo <= x < hi]
        idx = [i for i, x in enumerate(layer.xs) if lo <= x <= hi]
        if self.yspan is not None:
            y0, y1 = self.yspan
            idx = [i for i in idx if y0 <= layer.ys[i] <= y1]
        return idx

    def _span_info(self) -> str:
        if self.span is None or self.layers is None or self.span[1] <= self.span[0]:
            return ""
        x0, x1 = self.span
        if self.plot == PERIODOGRAM:
            layer = self.layers[0]
            idx = self._in_span(layer)
            if not idx:
                return f"Selected {A.fmt_hms(x0)} \u2013 {A.fmt_hms(x1)} h: no points"
            k = max(idx, key=lambda i: layer.ys[i])
            return (f"Selected {A.fmt_hms(x0)} \u2013 {A.fmt_hms(x1)} h: highest at "
                    f"{A.fmt_hms(layer.xs[k])} (power {layer.ys[k]:.1f})")
        if self.plot in TIMELINE_PLOTS:
            rng = f"{self._x_value(x0):{D()}} \u2013 {self._x_value(x1):{D()}}"
        elif self.plot == HIST_DURATION:
            rng = f"{A.fmt_hm(x0)} \u2013 {A.fmt_hm(x1)} h"
        elif self.plot == HIST_LOGLEN:
            rng = f"{A.fmt_hm(10 ** x0 / 60.0)} \u2013 {A.fmt_hm(10 ** x1 / 60.0)} h"
        elif self.plot in (HIST_COUNT, SCATTER_MOON, HIST_MOON):
            rng = self._bin_range_text(x0, x1)
        elif self.plot == QUAL_BRIEF:
            rng = f"{math.ceil(x0)} – {math.floor(x1)} short wakes"
        else:
            rng = f"{A.fmt_hm(x0)} \u2013 {A.fmt_hm(x1)}"
        if self.plot in QUALITY_PLOTS:
            if self.yspan is not None:
                rng += f", rated {self.yspan[0]:.1f} – {self.yspan[1]:.1f}"
            parts = []
            for layer in self.layers:
                idx = self._in_span(layer)
                vals = [layer.ys[i] for i in idx]
                parts.append(f"{len(idx)} {_layer_name(layer, self.plot)}"
                             + (f", mean {statistics.fmean(vals):.1f}" if vals else ""))
            return f"Selected {rng}: " + "; ".join(parts)
        if self.plot == STAIRCASE:
            parts, firsts = [], []
            for layer in self.layers:
                idx = self._in_span(layer)
                firsts += [layer.periods[i].start for i in idx]
                sp = A.Spread.of([layer.periods[i].hours for i in idx])
                word = {"sleep": "sleeps", "nap": "naps", "brief": "short wakes"}[layer.kind]
                parts.append(f"{len(idx)} {word}"
                             + (f", mean length {A.fmt_hm(sp.mean)}" if sp.n else ""))
            when = (f" {min(firsts):{D()}} – {max(firsts):{D()}}" if firsts else "")
            return f"Selected{when}: " + "; ".join(parts)
        if self.yspan is not None and self.plot == SCATTER_PHASE:
            rng += f", ending {A.fmt_hm(self.yspan[0])} \u2013 {A.fmt_hm(self.yspan[1])}"
        elif self.yspan is not None:
            rng += f", {A.fmt_hm(self.yspan[0])} \u2013 {A.fmt_hm(self.yspan[1])} h long"
        parts = []
        for layer in self.layers:
            idx = self._in_span(layer)
            hours = [layer.periods[i].hours for i in idx]
            if self.plot == HIST_CLOCK and layer.kind == "wake":
                hours = []  # these points are wake-up times of sleeps: no wake length
            sp = A.Spread.of(hours)
            parts.append(f"{len(idx)} {_layer_name(layer, self.plot)}"
                         + (f", mean length {A.fmt_hm(sp.mean)}" if sp.n else ""))
        return f"Selected {rng}: " + "; ".join(parts)

    def span_blocks(self):
        """The plot selection as chart blocks: the blocks of every period
        behind a selected bar or point (a sleep, a wake, or for a Non-24
        day its sleep and the wake after it), merged into ranges
        (analysis.Selection), or None."""
        if (self.span is None or self.layers is None or self.span[1] <= self.span[0]
                or self.plot == PERIODOGRAM):
            return None  # periods, not log entries
        periods = [layer.periods[i] for layer in self.layers for i in self._in_span(layer)]
        times = self.tab.window.analysis().times
        ranges = []
        for p in periods:
            first = bisect_left(times, p.start)
            last = bisect_right(times, p.end) - 2  # the block ending at p.end
            if 0 <= first <= last < len(times) - 1:
                ranges.append((first, last))
        if ranges and self.plot == STAIRCASE:
            # A rectangle of rows: one range from its first entry to its last
            # (the wakes and anything else in between included).
            return A.normalize_selection([(min(r[0] for r in ranges),
                                           max(r[1] for r in ranges))])
        return A.normalize_selection(ranges)

    def _zoom_to_selection(self):
        span, yspan = self.span, self.yspan
        if span is None:
            return
        if yspan is not None:
            self.set_y_view(yspan)
        self.set_x_view(span)

    def _context_menu(self):
        menu = QMenu(self)
        blocks = self.span_blocks()
        window = self.tab.window
        n = len(blocks) if blocks else 0
        for text, where in ((f"Select in chart ({n} range{'s' if n != 1 else ''})", "chart"),
                            ("Select in Sleep log", "table")):
            # Replaces the selection there and scrolls to its first range;
            # stays on this tab.
            act = QAction(text, menu)
            act.setEnabled(blocks is not None)
            act.triggered.connect(lambda _=False, w=where: window.show_selection_in(blocks, w))
            menu.addAction(act)
        menu.addSeparator()
        zoom = QAction("Zoom to selection", menu)
        zoom.setEnabled(self.span is not None)
        zoom.triggered.connect(self._zoom_to_selection)
        menu.addAction(zoom)
        reset = QAction("Reset view", menu)
        reset.setEnabled(self.reset_button.isEnabled())
        reset.triggered.connect(lambda: self.reset_view(propagate=True))
        menu.addAction(reset)
        clear = QAction("Clear plot selection", menu)
        clear.setEnabled(self.span is not None)
        clear.triggered.connect(lambda: self._set_span(None, None))
        menu.addAction(clear)
        menu.exec(QCursor.pos())


class AnalysisTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Data:"))
        self.range_combo = QComboBox()
        from themes import color_combo
        color_combo(self.range_combo, "data_range")
        self.range_combo.addItems([RANGE_ALL, RANGE_SELECTION, RANGE_LAST])
        self.range_combo.setToolTip(
            "For every plot: all data, the current selection (made in the chart or the Sleep "
            "table), or only the last days of the log.")
        controls.addWidget(self.range_combo)
        self.days_spin = QSpinBox()
        self.days_spin.setRange(2, 3650)
        self.days_spin.setValue(30)
        self.days_spin.setSuffix(" days")
        self.days_spin.setToolTip("How many days, counted back from the end of the log.")
        controls.addWidget(self.days_spin)
        controls.addSpacing(16)
        self.link_x_check = QCheckBox("Link x axes")
        self.link_x_check.setChecked(bool(window.settings.link_x_axes))
        self.link_x_check.setToolTip(
            "Zooming or panning along x in one plot does the same in every other plot with "
            "the same kind of x axis (dates, time of day, or length). Same setting as in "
            "Settings → Graphs.")
        self.link_x_check.toggled.connect(window.set_link_x_axes)
        controls.addWidget(self.link_x_check)
        controls.addSpacing(16)
        self.ma_check = QCheckBox("Moving average")
        self.ma_check.setChecked(bool(window.settings.moving_average_enabled))
        self.ma_check.setToolTip(
            "Moving average lines on the Length over dates plots. Same setting as in "
            "Settings \u2192 Graphs \u2192 Average and trend lines (days, line looks).")
        self.ma_check.toggled.connect(lambda on: window.set_plot_lines(moving_average=on))
        controls.addWidget(self.ma_check)
        self.trend_check = QCheckBox("Trend lines")
        self.trend_check.setChecked(bool(window.settings.plot_trend_lines))
        self.trend_check.setToolTip(
            "Least-squares trend lines on the X-Y scatter plots (Length vs. time falling "
            "asleep / waking up, Length vs. moon phase, Phase shift). On Length vs. moon "
            "phase the line goes round the lunar month the same way. On the Length vs. time plots the line goes "
            "round the clock and meets itself at midnight (a curve when the points cover "
            "12 h or more of the day, else a straight line over the hours they cover). "
            "Same setting as in Settings \u2192 Graphs \u2192 Average and trend lines.")
        self.trend_check.toggled.connect(lambda on: window.set_plot_lines(trend=on))
        controls.addWidget(self.trend_check)
        self.legend_check = QCheckBox("Plot legends")
        self.legend_check.setChecked(bool(window.settings.plot_legends))
        self.legend_check.setToolTip(
            "Show the legend (which color is which kind) on plots with more than one kind.")
        self.legend_check.toggled.connect(self._on_legends)
        controls.addWidget(self.legend_check)
        self.crosshair_check = QCheckBox("Crosshair")
        self.crosshair_check.setChecked(bool(window.settings.plot_crosshair))
        self.crosshair_check.setToolTip(
            "A thin vertical line at the pointer in the plots. Where it crosses a trend or "
            "average line, a line runs from there to the y axis, and that line's value is "
            "written at the top right in the line's color. Rose / circle plots: a line from "
            "the center to the pointer, and the values of the bin under it at the bottom "
            "right. Color: Settings \u2192 Graphs "
            "\u2192 Crosshair.")
        self.crosshair_check.toggled.connect(self._on_crosshair)
        controls.addWidget(self.crosshair_check)
        controls.addStretch(1)
        self.grid_note = QLabel("")
        controls.addWidget(self.grid_note)
        layout.addLayout(controls)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        layout.addWidget(self.grid_host, stretch=1)
        # Bottom line (status_row.StatusRow, keeps its height): status text and
        # progress bar, Export to PDF at the right. The bar shows while a slow
        # redraw runs (big logs, big grids): one step per plot, appearing once
        # the redraw has taken PROGRESS_DELAY_S; and while a PDF is written.
        from status_row import StatusRow
        from themes import color_button
        pdf_btn = QPushButton("Export to PDF...")
        pdf_btn.setToolTip("The plots of this tab as a PDF: the grid on one page, or one plot "
                           "per page (also on Import / Export).")
        pdf_btn.clicked.connect(lambda: window.save_load_tab.on_export_pdf("plots"))
        color_button(pdf_btn, "graphs_pdf")  # Settings -> GUI -> Button colors
        self.status_row = StatusRow(pdf_btn)
        layout.addWidget(self.status_row)
        self.cells: list[PlotCell] = []
        self._rows = self._cols = 1

        self.range_combo.currentIndexChanged.connect(self._on_range)
        self.days_spin.valueChanged.connect(self.refresh)
        self._dirty = True
        self._sync_days_enabled()
        self.rebuild_grid()

    # ---------- grid ----------

    def rebuild_grid(self):
        """(Re)make the cells for Settings -> Analysis -> Plot grid."""
        s = self.window.settings
        rows = min(max(int(s.analysis_grid_rows), 1), GRID_MAX)
        cols = min(max(int(s.analysis_grid_cols), 1), GRID_MAX)
        for cell in self.cells:
            self.grid.removeWidget(cell)
            cell.hide()
            cell.setParent(None)
            cell.deleteLater()
        self.cells = []
        saved = list(s.analysis_cells or [])
        for i in range(rows * cols):
            choice = saved[i] if i < len(saved) and isinstance(saved[i], list) else default_cell(i)
            cell = PlotCell(self, i, choice)
            self.grid.addWidget(cell, i // cols, i % cols)
            self.cells.append(cell)
        for r in range(GRID_MAX):
            self.grid.setRowStretch(r, 1 if r < rows else 0)
        for col in range(GRID_MAX):
            self.grid.setColumnStretch(col, 1 if col < cols else 0)
        self._rows, self._cols = rows, cols
        self.grid_note.setText(f"Grid {rows} × {cols} (Settings → Graphs)")
        self.refresh()

    def cell_choice_changed(self, cell: PlotCell):
        s = self.window.settings
        cells = list(s.analysis_cells or [])
        while len(cells) <= cell.index:
            cells.append(default_cell(len(cells)))
        cells[cell.index] = cell.choice()
        s.analysis_cells = cells
        s.save_quiet()
        self.refresh()

    def link_span(self, source: PlotCell):
        """Link x axes: give every plot with the same kind of x axis the
        source plot's x selection (each snaps it to its own bins)."""
        if not self.window.settings.link_x_axes:
            return
        for cell in self.cells:
            if cell is not source and cell.x_kind == source.x_kind and cell.layers is not None:
                cell._set_span(source.span, None, link=False)

    def link_x(self, source: PlotCell):
        """Link x axes: give every plot with the same kind of x axis the
        source plot's x view."""
        if not self.window.settings.link_x_axes:
            return
        for cell in self.cells:
            if cell is not source and cell.x_kind == source.x_kind:
                cell.set_x_view(source.xlim, propagate=False)

    # ---------- refreshing ----------

    def _on_crosshair(self, on: bool):
        s = self.window.settings
        s.plot_crosshair = bool(on)
        s.save_quiet()
        self.window.settings_tab.sync_plot_crosshair()
        for cell in self.cells:
            cell.crosshair_changed()

    def _on_legends(self, on: bool):
        s = self.window.settings
        s.plot_legends = bool(on)
        s.save_quiet()
        self.window.settings_tab.sync_legends()
        self.refresh()

    def _on_range(self, *_):
        self._sync_days_enabled()
        self.refresh()

    def _sync_days_enabled(self):
        self.days_spin.setEnabled(self.range_combo.currentText() == RANGE_LAST)

    def on_selection_changed(self):
        if self.range_combo.currentText() == RANGE_SELECTION:
            self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if self._dirty:
            self.refresh()

    def refresh(self, *_):
        """Redraw now if visible, otherwise on the next show."""
        if not self.isVisible():
            self._dirty = True
            return
        self._dirty = False
        self._draw()

    def _range(self, result: A.LogAnalysis):
        """(start, end, description) of the chosen data range, display time."""
        choice = self.range_combo.currentText()
        if choice == RANGE_SELECTION:
            times = self.window.selected_times
            if times:
                n = len(times.spans)
                text = (f"selection {times.first:{D()}} – {times.last:{D()}}" if n == 1
                        else f"selection, {n} ranges {times.first:{D()}} – {times.last:{D()}}")
                return times, None, text  # a TimeRanges works as `start` (analysis.in_range)
            return None, None, "all data, nothing selected"
        if choice == RANGE_LAST and result.sleeps:
            end = result.sleeps[-1].end
            start = end - timedelta(days=self.days_spin.value())
            return start, None, f"last {self.days_spin.value()} days"
        return None, None, "all data"

    def plot_options(self, result, start, end, colors: dict, crowd: int) -> PlotOptions:
        """The plots' drawing options (Settings), for `colors` (a theme's
        plot colors) and a grid of `crowd` rows or columns (font steps)."""
        w = self.window
        s = w.settings
        limits = s.n24_limits()
        day_length = None
        if result is not None and any(c.plot == CIRCADIAN for c in self.cells):
            mains = [p for p in result.main_sleeps if A.in_range(p.start, start, end)]
            day_length = A.estimate_day_length(mains, limits=limits)
        return PlotOptions(
            colors=colors,
            naps_note=(f"naps under {s.nap_max_minutes} min left out" if s.ignore_naps else ""),
            small=0 if crowd == 1 else (1 if crowd <= 3 else 2),
            look=s.look(),
            ma_enabled=bool(s.moving_average_enabled),
            ma_days=int(s.moving_average_days),
            trend_enabled=bool(s.plot_trend_lines),
            legends=bool(s.plot_legends),
            phase_swap_wake=bool(s.phase_swap_wake),
            phase_line=str(s.phase_line),
            phase_guides=(_guide_lengths(int(s.phase_guide_center_hours),
                                         int(s.phase_guide_spread_hours))
                          if s.phase_guides else ()),
            n24_limits=s.n24_limits(),
            pg_method=str(s.periodogram_method),
            pg_range=(float(s.periodogram_min_hours), float(s.periodogram_max_hours)),
            to_utc=w.display_tz.to_utc,
            day_length=day_length,
            predict_days=int(s.predict_days),
            merge_wakes=bool(s.merge_wakes),
            circ_bin_minutes=int(s.circ_bin_minutes),
            moon_rose_bins=int(s.moon_rose_bins),
            moon_icons=bool(s.plot_moon_icons),
            moon_phases=str(s.moon_markers),
            moon_view=str(s.moon_view),
            moon_wave_fixed=bool(s.moon_wave_fixed),
            stair_oldest_top=bool(s.stair_oldest_top),
            stair_color_by_length=bool(s.stair_color_by_length),
            stair_short_hours=float(s.stair_short_hours),
            stair_long_hours=float(s.stair_long_hours),
            stair_middle_mode=str(s.stair_middle_mode),
            stair_middle_margin_hours=float(s.stair_middle_margin_hours),
            stair_line_min_px=int(s.stair_line_min_px),
            stair_track=str(s.stair_track),
            stair_track_days=int(s.stair_track_days))

    def _draw(self):
        w = self.window
        result = w.plot_analysis() if w.log.timestamps else None
        start = end = None
        range_text = ""
        if result is not None:
            start, end, range_text = self._range(result)
        options = self.plot_options(result, start, end, w.theme["plot"],
                                    max(self._rows, self._cols))
        began = time.monotonic()
        bar = self.status_row.bar
        n = len(self.cells)
        for i, cell in enumerate(self.cells):
            cell._sync_n24_enabled()  # Naps follows Ignore naps
            cell.draw(result, start, end, range_text, options)
            busy_tick()  # startup splash: bar, Cancel
            if i + 1 < n and time.monotonic() - began > PROGRESS_DELAY_S:
                bar.setFormat("Drawing plots: %v of %m")
                bar.setRange(0, n)
                bar.setValue(i + 1)
                bar.show()  # keeps its room when hidden: nothing moves
                bar.repaint()  # paint now, without running other events
        bar.hide()
