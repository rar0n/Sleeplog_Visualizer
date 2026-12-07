"""
AnalysisTab: a grid of analysis plots (rows x columns from Settings ->
Analysis -> Plot grid, 1x1 up to 8x8). The Data range (All / Selection /
Last N days) on top is shared by every plot; each plot cell (PlotCell) has
its own Plot and Show (Sleep / Wake / Sleep + Wake) pickers above its
canvas and a stats line below. Numbers come from MainWindow.analysis()
(analysis.py), colors from the theme's "plot" group.

Plots (plot_layers + draw_plot):
  - Duration histogram: how long sleeps (main sleeps when naps are
    ignored) or wake periods last, in 30-minute bins, with mean and median.
  - Time of day histogram: when you fall asleep (Sleep) or wake up (Wake),
    in 30-minute bins over the 24 h clock (display time zone).
  - Length vs. time falling asleep / waking up: scatter of the clock time
    of that moment against the length of the sleep (Sleep) or of the time
    awake right before falling asleep / right after waking up (Wake).
  - Length over dates: each sleep's or wake's length over time, with a
    moving average line (Settings -> Analysis -> Moving average).
"Sleep + Wake" overlays both on the same axes (common bins for the
histograms).

Selecting in a plot: drag along the x axis to select a range; the stats
line then describes what's inside it. Right-click for the menu: on the
timeline plot (Length over dates) the range can be shown in the chart or
the Sleep table (it becomes the selection there), and the plot selection
can be cleared. A plot's selection is dropped when it redraws.

The tab redraws only while it is visible (on showing, log, selection or
setting changes). Each cell's Plot / Show choice is working state, saved
quietly (settings.analysis_cells); the data range is not saved.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter, num2date
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLabel, QMenu, QSizePolicy, QSpinBox, QVBoxLayout,
    QWidget,
)

import analysis as A

if TYPE_CHECKING:
    from main_window import MainWindow

HIST_DURATION = "Duration histogram"
HIST_CLOCK = "Time of day histogram"
SCATTER_ASLEEP = "Length vs. time falling asleep"
SCATTER_WAKING = "Length vs. time waking up"
SCATTER_DATES = "Length over dates"
PLOTS = [HIST_DURATION, HIST_CLOCK, SCATTER_ASLEEP, SCATTER_WAKING, SCATTER_DATES]
TIMELINE_PLOTS = {SCATTER_DATES}
KIND_SLEEP, KIND_WAKE, KIND_BOTH = "Sleep", "Wake", "Sleep + Wake"
KINDS = [KIND_SLEEP, KIND_WAKE, KIND_BOTH]
RANGE_ALL, RANGE_SELECTION, RANGE_LAST = "All", "Selection", "Last N days"
GRID_MAX = 8


def default_cell(i: int) -> list[str]:
    """Choice for a new cell i, varied so a fresh 2x2 grid isn't four copies."""
    return [PLOTS[i % len(PLOTS)], KINDS[(i // len(PLOTS)) % 2]]


@dataclass
class Layer:
    """One kind's data in a plot: x values (hours, clock hours or dates),
    y values for scatters, and the period behind each point."""
    sleep: bool
    xs: list = field(default_factory=list)
    ys: list[float] = field(default_factory=list)
    periods: list[A.Period] = field(default_factory=list)


def _clock_vs_duration(result: A.LogAnalysis, sleep: bool, at_onset: bool, start, end) -> Layer:
    """Clock hour of falling asleep (at_onset) or waking up of each main
    sleep in range, against that sleep's length, or for Wake the time
    awake right before falling asleep / right after waking up."""
    mains = result.main_sleeps
    layer = Layer(sleep)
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


def plot_layers(plot: str, kind: str, result: A.LogAnalysis, start, end) -> list[Layer]:
    kinds = [True] if kind == KIND_SLEEP else [False] if kind == KIND_WAKE else [True, False]
    layers = []
    for sleep in kinds:
        if plot == HIST_CLOCK:
            mains = [p for p in result.main_sleeps if A.in_range(p.start, start, end)]
            layers.append(Layer(sleep, [A.clock_hours(p.start if sleep else p.end) for p in mains],
                                periods=mains))
        elif plot in (SCATTER_ASLEEP, SCATTER_WAKING):
            layers.append(_clock_vs_duration(result, sleep, plot == SCATTER_ASLEEP, start, end))
        else:
            periods = [p for p in (result.main_sleeps if sleep else result.wakes)
                       if A.in_range(p.start, start, end)]
            if plot == SCATTER_DATES:
                layers.append(Layer(sleep, [p.start for p in periods], [p.hours for p in periods],
                                    periods))
            else:
                layers.append(Layer(sleep, [p.hours for p in periods], periods=periods))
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
    ma_enabled: bool = True
    ma_days: int = 7


def draw_plot(fig: Figure, ax, plot: str, layers: list[Layer] | None, range_text: str,
              o: PlotOptions) -> str:
    """Draw one analysis plot; returns its stats line."""
    c = o.colors
    title_pt, label_pt, tick_pt = ((10, 9, 9), (9, 8, 7), (8, 7, 6))[o.small]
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
        return ""

    both = len(layers) > 1
    alpha = 0.6 if both else 1.0
    what = "Sleep and wake" if both else ("Sleep" if layers[0].sleep else "Wake")
    infos = []

    def color(layer: Layer) -> str:
        return c["sleep"] if layer.sleep else c["wake"]

    def label(layer: Layer) -> str:
        return _layer_name(layer, plot).capitalize()

    if plot == HIST_CLOCK:
        for layer in layers:
            ax.hist(layer.xs, bins=[h / 2 for h in range(49)], color=color(layer),
                    edgecolor=c["background"], alpha=alpha, label=label(layer))
            infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}")
        _clock_axis(ax)
        ax.set_xlabel("Time of day", color=c["text"], fontsize=label_pt)
        title = ("Falling asleep and waking up" if both else label(layers[0])) + ": time of day"
        _count_axis(ax, c, label_pt)
    elif plot in (SCATTER_ASLEEP, SCATTER_WAKING):
        for layer in layers:
            if layer.xs:
                ax.scatter(layer.xs, layer.ys, s=12, color=color(layer), alpha=0.7,
                           edgecolors="none", label=label(layer))
            infos.append(f"{len(layer.xs)} {_layer_name(layer, plot)}")
        _clock_axis(ax)
        point = "sleep onset" if plot == SCATTER_ASLEEP else "wake-up time"
        ax.set_xlabel(f"Time of {'falling asleep' if plot == SCATTER_ASLEEP else 'waking up'}",
                      color=c["text"], fontsize=label_pt)
        ax.set_ylabel("Length, hours", color=c["text"], fontsize=label_pt)
        if both:
            title = f"Lengths vs. {point}"
        elif layers[0].sleep:
            title = f"Sleep length vs. {point}"
        else:
            title = f"{label(layers[0])} vs. {point}"
    elif plot == SCATTER_DATES:
        for layer in layers:
            if layer.xs:
                ax.scatter(layer.xs, layer.ys, s=10, color=color(layer), alpha=0.6,
                           edgecolors="none", label=label(layer))
                if o.ma_enabled:
                    ax.plot(layer.xs, moving_average(layer.xs, layer.ys, o.ma_days),
                            color=c["text"], linewidth=1.2,
                            linestyle="-" if layer.sleep else "--")
            sp = A.Spread.of(layer.ys)
            infos.append(f"{sp.n} {_layer_name(layer, plot)}, mean {A.fmt_hm(sp.mean)}")
        if any(layer.xs for layer in layers):
            ax.xaxis.set_major_locator(AutoDateLocator(maxticks=8))
            ax.xaxis.set_major_formatter(ConciseDateFormatter(ax.xaxis.get_major_locator()))
        ax.set_xlabel("Date", color=c["text"], fontsize=label_pt)
        ax.set_ylabel("Length, hours", color=c["text"], fontsize=label_pt)
        title = f"{what} length over time"
        if o.ma_enabled:
            infos.append(f"line: {o.ma_days}-day average" + (" (dashed: wake)" if both else ""))
    else:
        values = [v for layer in layers for v in layer.xs]
        top = max(values, default=1.0)
        bins = [h / 2 for h in range(int(top * 2) + 2)]
        for layer in layers:
            ax.hist(layer.xs, bins=bins, color=color(layer), edgecolor=c["background"],
                    alpha=alpha, label=label(layer))
            sp = A.Spread.of(layer.xs)
            if sp.n:
                infos.append(f"{sp.n} {_layer_name(layer, plot)}, mean {A.fmt_hm(sp.mean)}, "
                             f"median {A.fmt_hm(sp.median)}"
                             + (f", SD {A.fmt_hm(sp.sd)}" if sp.sd is not None else ""))
            if not both:
                for value, style in ((sp.mean, "-"), (sp.median, "--")):
                    if value is not None:
                        ax.axvline(value, color=c["text"], linestyle=style, linewidth=1)
                if sp.n:
                    infos[-1] += " (lines: solid mean, dashed median)"
        ax.set_xlabel(f"{what} length, hours", color=c["text"], fontsize=label_pt)
        title = f"{what} length"
        _count_axis(ax, c, label_pt)

    ax.set_title(f"{title} ({range_text})", color=c["text"], fontsize=title_pt)
    ax.grid(True, color=c["grid"], linewidth=0.5, alpha=0.6)
    ax.set_axisbelow(True)
    if both and any(layer.xs for layer in layers):
        ax.legend(fontsize=tick_pt, facecolor=c["background"], edgecolor=c["grid"],
                  labelcolor=c["text"])
    if not any(layer.xs for layer in layers):
        ax.text(0.5, 0.5, "No data in this range.", ha="center", va="center",
                color=c["text"], transform=ax.transAxes, fontsize=label_pt)
        return "No data in this range."
    info = "; ".join(infos)
    if o.naps_note and any(layer.sleep for layer in layers):
        info += f"; {o.naps_note}"
    return info


def _clock_axis(ax):
    ax.set_xlim(0, 24)
    ax.set_xticks(range(0, 25, 3))
    ax.set_xticklabels([f"{h:02d}" for h in range(0, 25, 3)])


def _count_axis(ax, c, label_pt):
    ax.set_ylabel("Count", color=c["text"], fontsize=label_pt)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))


class PlotCell(QWidget):
    """One plot of the grid: pickers, canvas (drag to select an x range,
    right-click for the menu), stats line."""

    def __init__(self, tab: "AnalysisTab", index: int, choice: list[str]):
        super().__init__()
        self.tab = tab
        self.index = index
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        row = QHBoxLayout()
        self.plot_combo = QComboBox()
        self.plot_combo.addItems(PLOTS)
        self.plot_combo.setToolTip(
            "Which analysis this plot shows. The scatter plots put the clock time of falling "
            "asleep or waking up against the length of that sleep, or (Wake) of the time "
            "awake right before falling asleep / right after waking up. Drag along the plot "
            "to select a range; right-click for more.")
        self.kind_combo = QComboBox()
        self.kind_combo.addItems(KINDS)
        self.kind_combo.setToolTip(
            "Sleep: sleeps (main sleeps when naps are ignored). Wake: the times awake "
            "between main sleeps. Sleep + Wake: both on the same axes.")
        if choice and choice[0] in PLOTS:
            self.plot_combo.setCurrentText(choice[0])
        if len(choice) > 1 and choice[1] in KINDS:
            self.kind_combo.setCurrentText(choice[1])
        row.addWidget(self.plot_combo)
        row.addWidget(self.kind_combo)
        row.addStretch(1)
        layout.addLayout(row)
        self.fig = Figure(figsize=(4, 3))
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.canvas.setMinimumSize(80, 60)
        self.canvas.setContextMenuPolicy(Qt.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._context_menu)
        self.ax = self.fig.add_subplot(111)
        layout.addWidget(self.canvas, stretch=1)
        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)
        self.plot_combo.currentIndexChanged.connect(self._on_choice)
        self.kind_combo.currentIndexChanged.connect(self._on_choice)

        self.layers: list[Layer] | None = None
        self._options: PlotOptions | None = None
        self._base_info = ""
        self.span: tuple[float, float] | None = None  # selected x range, data units
        self._drag_x0: float | None = None
        self._span_patch = None
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_release_event", self._on_release)

    def choice(self) -> list[str]:
        return [self.plot_combo.currentText(), self.kind_combo.currentText()]

    @property
    def plot(self) -> str:
        return self.plot_combo.currentText()

    def _on_choice(self, *_):
        self.tab.cell_choice_changed(self)

    def draw(self, result, start, end, range_text, options: PlotOptions):
        self.layers = (plot_layers(self.plot, self.kind_combo.currentText(), result, start, end)
                       if result is not None else None)
        self._options = options
        self.span = None  # other data: the old range may mean nothing now
        self._span_patch = None
        self._base_info = draw_plot(self.fig, self.ax, self.plot, self.layers, range_text, options)
        self.info_label.setText(self._base_info)
        try:
            self.fig.tight_layout()
        except ValueError:
            pass  # too small to lay out; keep the default margins
        self.canvas.draw()

    # ---------- range selection along x ----------

    def _x_value(self, x: float):
        """A data x as the layers' x type (naive datetime on the timeline)."""
        if self.plot in TIMELINE_PLOTS:
            return num2date(x).replace(tzinfo=None)
        return x

    def _on_press(self, event):
        if event.button != 1 or event.inaxes != self.ax or self.layers is None:
            return
        self._drag_x0 = event.xdata
        self._set_span((event.xdata, event.xdata))

    def _on_motion(self, event):
        if self._drag_x0 is None or event.inaxes != self.ax or event.xdata is None:
            return
        self._set_span((min(self._drag_x0, event.xdata), max(self._drag_x0, event.xdata)))

    def _on_release(self, event):
        if event.button != 1 or self._drag_x0 is None:
            return
        self._drag_x0 = None
        if self.span is not None and self.span[1] <= self.span[0]:
            self._set_span(None)  # a plain click clears

    def _set_span(self, span):
        self.span = span
        if self._span_patch is not None:
            self._span_patch.remove()
            self._span_patch = None
        if span is not None and self._options is not None:
            self._span_patch = self.ax.axvspan(span[0], span[1], color=self._options.colors["text"],
                                               alpha=0.18, zorder=0.5)
        self.info_label.setText(self._span_info() or self._base_info)
        self.canvas.draw_idle()

    def _in_span(self, layer: Layer) -> list[int]:
        """Indices of the layer's points whose x is inside the span."""
        lo, hi = (self._x_value(x) for x in self.span)
        return [i for i, x in enumerate(layer.xs) if lo <= x <= hi]

    def _span_info(self) -> str:
        if self.span is None or self.layers is None or self.span[1] <= self.span[0]:
            return ""
        x0, x1 = self.span
        if self.plot in TIMELINE_PLOTS:
            rng = f"{self._x_value(x0):%Y.%m.%d} – {self._x_value(x1):%Y.%m.%d}"
        elif self.plot == HIST_DURATION:
            rng = f"{A.fmt_hm(x0)} – {A.fmt_hm(x1)} h"
        else:
            rng = f"{A.fmt_hm(x0)} – {A.fmt_hm(x1)}"
        parts = []
        for layer in self.layers:
            hours = [layer.periods[i].hours for i in self._in_span(layer)]
            if self.plot == HIST_CLOCK:
                # The points are main sleeps; the length shown is the sleep's.
                hours = hours if layer.sleep else []
            sp = A.Spread.of(hours)
            n = len(self._in_span(layer))
            parts.append(f"{n} {_layer_name(layer, self.plot)}"
                         + (f", mean length {A.fmt_hm(sp.mean)}" if sp.n else ""))
        return f"Selected {rng}: " + "; ".join(parts) + "  (right-click for more)"

    def span_blocks(self) -> tuple[int, int] | None:
        """On the timeline: the selected range as chart blocks (first, last),
        from the first selected period's start to the last one's end."""
        if self.plot not in TIMELINE_PLOTS or self.span is None or self.layers is None:
            return None
        periods = [layer.periods[i] for layer in self.layers for i in self._in_span(layer)]
        if not periods:
            return None
        times = self.tab.window.analysis().times
        first = min(bisect_left(times, p.start) for p in periods)
        last = max(bisect_right(times, p.end) - 1 for p in periods) - 1
        if not (0 <= first <= last < len(times) - 1):
            return None
        return first, last

    def _context_menu(self, pos):
        menu = QMenu(self)
        blocks = self.span_blocks()
        timeline = self.plot in TIMELINE_PLOTS
        window = self.tab.window
        for text, where in (("Show selection in chart", "chart"),
                            ("Show selection in Sleep table", "table")):
            act = QAction(text, menu)
            act.setEnabled(blocks is not None)
            act.triggered.connect(lambda _=False, w=where: window.show_selection_in(blocks, w))
            menu.addAction(act)
        if not timeline:
            note = QAction("(only Length over dates maps to log entries)", menu)
            note.setEnabled(False)
            menu.addAction(note)
        menu.addSeparator()
        clear = QAction("Clear plot selection", menu)
        clear.setEnabled(self.span is not None)
        clear.triggered.connect(lambda: self._set_span(None))
        menu.addAction(clear)
        menu.exec(self.canvas.mapToGlobal(pos))


class AnalysisTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Data:"))
        self.range_combo = QComboBox()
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
        controls.addStretch(1)
        self.grid_note = QLabel("")
        controls.addWidget(self.grid_note)
        layout.addLayout(controls)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        layout.addWidget(self.grid_host, stretch=1)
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
        self.grid_note.setText(f"Grid {rows} × {cols} (Settings → Analysis)")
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

    # ---------- refreshing ----------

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
            rng = self.window.selected_range
            if rng:
                return rng[0], rng[1], f"selection {rng[0]:%Y.%m.%d} – {rng[1]:%Y.%m.%d}"
            return None, None, "all data, nothing selected"
        if choice == RANGE_LAST and result.sleeps:
            end = result.sleeps[-1].end
            start = end - timedelta(days=self.days_spin.value())
            return start, None, f"last {self.days_spin.value()} days"
        return None, None, "all data"

    def _draw(self):
        w = self.window
        s = w.settings
        result = w.analysis() if w.log.timestamps else None
        start = end = None
        range_text = ""
        if result is not None:
            start, end, range_text = self._range(result)
        crowd = max(self._rows, self._cols)
        options = PlotOptions(
            colors=w.theme["plot"],
            naps_note=(f"naps under {s.nap_max_minutes} min left out" if s.ignore_naps else ""),
            small=0 if crowd == 1 else (1 if crowd <= 3 else 2),
            ma_enabled=bool(s.moving_average_enabled),
            ma_days=int(s.moving_average_days))
        for cell in self.cells:
            cell.draw(result, start, end, range_text, options)
