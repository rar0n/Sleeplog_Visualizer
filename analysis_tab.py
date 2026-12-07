"""
AnalysisTab: a grid of analysis plots (rows x columns from Settings ->
Analysis -> Plot grid, 1x1 up to 8x8). The Data range (All / Selection /
Last N days) on top is shared by every plot; each plot cell (PlotCell) has
its own Plot and Sleep/Wake pickers above its canvas and a stats line
below. Numbers come from MainWindow.analysis() (analysis.py), colors from
the theme's "plot" group.

Plots so far (draw_plot):
  - Duration histogram: how long sleeps (main sleeps when naps are
    ignored) or wake periods last, in 30-minute bins, with mean and median.
  - Time of day histogram: when you fall asleep (Sleep) or wake up (Wake),
    in 30-minute bins over the 24 h clock (display time zone).
  - Length vs. time falling asleep / waking up: scatter of the clock time
    of that moment against the length of the sleep (Sleep) or of the time
    awake right before falling asleep / right after waking up (Wake).
  - Length over dates: each sleep's or wake's length over time, with a
    7-day moving average line.

The tab redraws only while it is visible (on showing, log, selection or
setting changes). Each cell's Plot / Sleep-Wake choice is working state,
saved quietly (settings.analysis_cells); the data range is not saved.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

import analysis as A

if TYPE_CHECKING:
    from main_window import MainWindow

SCATTER_ASLEEP = "Length vs. time falling asleep"
SCATTER_WAKING = "Length vs. time waking up"
SCATTER_DATES = "Length over dates"
PLOTS = ["Duration histogram", "Time of day histogram", SCATTER_ASLEEP, SCATTER_WAKING,
         SCATTER_DATES]
KINDS = ["Sleep", "Wake"]
RANGE_ALL, RANGE_SELECTION, RANGE_LAST = "All", "Selection", "Last N days"
GRID_MAX = 8


def default_cell(i: int) -> list[str]:
    """Choice for a new cell i, varied so a fresh 2x2 grid isn't four copies."""
    return [PLOTS[i % len(PLOTS)], KINDS[(i // len(PLOTS)) % len(KINDS)]]


def _clock_axis(set_lim, set_ticks, set_labels):
    set_lim(0, 24)
    set_ticks(range(0, 25, 3))
    set_labels([f"{h:02d}" for h in range(0, 25, 3)])


def _count_axis(ax, c, label_pt):
    ax.set_ylabel("Count", color=c["text"], fontsize=label_pt)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))


def _clock_vs_duration(result: A.LogAnalysis, sleep: bool, at_onset: bool, start, end):
    """(clock hour, hours) points. The moment is falling asleep (at_onset)
    or waking up, of each main sleep in range; the length is that sleep's,
    or for Wake the time awake right before falling asleep / right after
    waking up."""
    mains = result.main_sleeps
    points = []
    for j, s in enumerate(mains):
        if not A.in_range(s.start, start, end):
            continue
        moment = s.start if at_onset else s.end
        if sleep:
            hours = s.hours
        else:
            k = j - 1 if at_onset else j  # wakes[k] runs from mains[k] to mains[k+1]
            if not (0 <= k < len(result.wakes)):
                continue
            hours = result.wakes[k].hours
        points.append((A.clock_hours(moment), hours))
    return points


def _moving_average(xs: list[datetime], ys: list[float], days: float) -> list[float]:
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


def draw_plot(fig: Figure, ax, plot: str, sleep: bool, result: A.LogAnalysis | None,
              start: datetime | None, end: datetime | None, range_text: str,
              c: dict[str, str], naps_note: str, small: int) -> str:
    """Draw one analysis plot; returns its stats line. `small` (0, 1, 2)
    shrinks fonts for crowded grids."""
    title_pt, label_pt, tick_pt = ((10, 9, 9), (9, 8, 7), (8, 7, 6))[small]
    ax.clear()
    fig.set_facecolor(c["background"])
    ax.set_facecolor(c["background"])
    for spine in ax.spines.values():
        spine.set_color(c["grid"])
    ax.tick_params(colors=c["text"], labelcolor=c["text"], labelsize=tick_pt)

    if result is None:
        ax.text(0.5, 0.5, "Nothing to plot: load or import a sleep log first.",
                ha="center", va="center", color=c["text"], transform=ax.transAxes,
                fontsize=label_pt)
        ax.set_xticks([])
        ax.set_yticks([])
        return ""

    color = c["sleep"] if sleep else c["wake"]
    what = "Sleep" if sleep else "Wake"
    info = ""
    if plot == "Time of day histogram":
        values = [A.clock_hours(p.start if sleep else p.end) for p in result.main_sleeps
                  if A.in_range(p.start, start, end)]
        ax.hist(values, bins=[h / 2 for h in range(49)], color=color, edgecolor=c["background"])
        _clock_axis(ax.set_xlim, ax.set_xticks, ax.set_xticklabels)
        ax.set_xlabel("Falling asleep, time of day" if sleep else "Waking up, time of day",
                      color=c["text"], fontsize=label_pt)
        title = f"{'Falling asleep' if sleep else 'Waking up'}: time of day"
        info = f"{len(values)} {'sleeps' if sleep else 'wake-ups'}"
        _count_axis(ax, c, label_pt)
    elif plot in (SCATTER_ASLEEP, SCATTER_WAKING):
        at_onset = plot == SCATTER_ASLEEP
        points = _clock_vs_duration(result, sleep, at_onset, start, end)
        values = points
        if points:
            ax.scatter([x for x, _ in points], [y for _, y in points], s=12, color=color,
                       alpha=0.7, edgecolors="none")
        _clock_axis(ax.set_xlim, ax.set_xticks, ax.set_xticklabels)
        moment = "falling asleep" if at_onset else "waking up"
        ax.set_xlabel(f"Time of {moment}", color=c["text"], fontsize=label_pt)
        ax.set_ylabel(f"{what} length, hours", color=c["text"], fontsize=label_pt)
        point = "sleep onset" if at_onset else "wake-up time"
        if sleep:
            title = f"Sleep length vs. {point}"
        else:
            title = f"Wake {'before' if at_onset else 'after'} vs. {point}"
        info = f"{len(points)} points"
    elif plot == SCATTER_DATES:
        periods = result.main_sleeps if sleep else result.wakes
        periods = [p for p in periods if A.in_range(p.start, start, end)]
        values = periods
        if periods:
            xs = [p.start for p in periods]
            ys = [p.hours for p in periods]
            ax.scatter(xs, ys, s=10, color=color, alpha=0.6, edgecolors="none")
            ax.plot(xs, _moving_average(xs, ys, 7.0), color=c["text"], linewidth=1.2)
            ax.xaxis.set_major_locator(AutoDateLocator(maxticks=8))
            ax.xaxis.set_major_formatter(ConciseDateFormatter(ax.xaxis.get_major_locator()))
        ax.set_xlabel("Date", color=c["text"], fontsize=label_pt)
        ax.set_ylabel(f"{what} length, hours", color=c["text"], fontsize=label_pt)
        title = f"{what} length over time"
        sp = A.Spread.of([p.hours for p in periods])
        info = (f"{sp.n} values, mean {A.fmt_hm(sp.mean)}; line: 7-day average"
                if sp.n else "")
    else:
        periods = result.main_sleeps if sleep else result.wakes
        values = [p.hours for p in periods if A.in_range(p.start, start, end)]
        top = max(values, default=1.0)
        ax.hist(values, bins=[h / 2 for h in range(int(top * 2) + 2)], color=color,
                edgecolor=c["background"])
        ax.set_xlabel(f"{what} length, hours", color=c["text"], fontsize=label_pt)
        title = f"{what} length"
        sp = A.Spread.of(values)
        if sp.n:
            info = (f"{sp.n} values, mean {A.fmt_hm(sp.mean)} (solid), "
                    f"median {A.fmt_hm(sp.median)} (dashed)"
                    + (f", SD {A.fmt_hm(sp.sd)}" if sp.sd is not None else ""))
        for value, style in ((sp.mean, "-"), (sp.median, "--")):
            if value is not None:
                ax.axvline(value, color=c["text"], linestyle=style, linewidth=1)
        _count_axis(ax, c, label_pt)

    ax.set_title(f"{title} ({range_text})", color=c["text"], fontsize=title_pt)
    ax.grid(True, color=c["grid"], linewidth=0.5, alpha=0.6)
    ax.set_axisbelow(True)
    if not values:
        ax.text(0.5, 0.5, "No data in this range.", ha="center", va="center",
                color=c["text"], transform=ax.transAxes, fontsize=label_pt)
        return "No data in this range."
    if sleep and naps_note:
        info += f"; {naps_note}"
    return info


class PlotCell(QWidget):
    """One plot of the grid: Plot and Sleep/Wake pickers, canvas, stats line."""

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
            "awake right before falling asleep / right after waking up.")
        self.kind_combo = QComboBox()
        self.kind_combo.addItems(KINDS)
        self.kind_combo.setToolTip(
            "Sleep: sleeps (main sleeps when naps are ignored). "
            "Wake: the times awake between main sleeps.")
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
        self.ax = self.fig.add_subplot(111)
        layout.addWidget(self.canvas, stretch=1)
        self.info_label = QLabel("")
        self.info_label.setWordWrap(True)
        layout.addWidget(self.info_label)
        self.plot_combo.currentIndexChanged.connect(self._on_choice)
        self.kind_combo.currentIndexChanged.connect(self._on_choice)

    def choice(self) -> list[str]:
        return [self.plot_combo.currentText(), self.kind_combo.currentText()]

    def _on_choice(self, *_):
        self.tab.cell_choice_changed(self)

    def draw(self, result, start, end, range_text, colors, naps_note, small):
        info = draw_plot(self.fig, self.ax, self.plot_combo.currentText(),
                         self.kind_combo.currentText() == "Sleep", result, start, end,
                         range_text, colors, naps_note, small)
        self.info_label.setText(info)
        try:
            self.fig.tight_layout()
        except ValueError:
            pass  # too small to lay out; keep the default margins
        self.canvas.draw()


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
            "For every plot: all data, the selection (chart or Sleep table), or only the "
            "last days of the log.")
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
        colors = w.theme["plot"]
        result = w.analysis() if w.log.timestamps else None
        start = end = None
        range_text = ""
        if result is not None:
            start, end, range_text = self._range(result)
        naps_note = (f"naps under {w.settings.nap_max_minutes} min left out"
                     if w.settings.ignore_naps else "")
        crowd = max(self._rows, self._cols)
        small = 0 if crowd == 1 else (1 if crowd <= 3 else 2)
        for cell in self.cells:
            cell.draw(result, start, end, range_text, colors, naps_note, small)
