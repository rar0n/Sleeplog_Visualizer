"""
AnalysisTab: one big analysis plot with a picker. Controls on top: Plot
(which plot), Show (Sleep / Wake), Data (All / Selection / Last N days);
the plot below; a stats line under it. The numbers come from
MainWindow.analysis() (analysis.py), colors from the theme's "plot" group.

Plots so far:
  - Duration histogram: how long sleeps (main sleeps when naps are
    ignored) or wake periods last, in 30-minute bins.
  - Time of day histogram: when you fall asleep (Sleep) or wake up (Wake),
    in 30-minute bins over the 24 h clock (display time zone).

The tab redraws only while it is visible (on showing, log or setting
changes). Plot choice and data range are working state, not saved.
"""
from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QHBoxLayout, QLabel, QRadioButton, QSpinBox, QVBoxLayout, QWidget,
)

import analysis as A

if TYPE_CHECKING:
    from main_window import MainWindow

PLOTS = ["Duration histogram", "Time of day histogram"]
RANGE_ALL, RANGE_SELECTION, RANGE_LAST = "All", "Selection", "Last N days"


class AnalysisTab(QWidget):
    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Plot:"))
        self.plot_combo = QComboBox()
        self.plot_combo.addItems(PLOTS)
        self.plot_combo.setToolTip("Which analysis to plot.")
        controls.addWidget(self.plot_combo)
        controls.addSpacing(16)

        controls.addWidget(QLabel("Show:"))
        self.sleep_radio = QRadioButton("Sleep")
        self.wake_radio = QRadioButton("Wake")
        self.sleep_radio.setChecked(True)
        self.sleep_radio.setToolTip("Plot sleeps (main sleeps when naps are ignored).")
        self.wake_radio.setToolTip("Plot the times awake between main sleeps.")
        self._kind_group = QButtonGroup(self)
        for r in (self.sleep_radio, self.wake_radio):
            self._kind_group.addButton(r)
            controls.addWidget(r)
        controls.addSpacing(16)

        controls.addWidget(QLabel("Data:"))
        self.range_combo = QComboBox()
        self.range_combo.addItems([RANGE_ALL, RANGE_SELECTION, RANGE_LAST])
        self.range_combo.setToolTip(
            "All data, the chart's selection, or only the last days of the log.")
        controls.addWidget(self.range_combo)
        self.days_spin = QSpinBox()
        self.days_spin.setRange(2, 3650)
        self.days_spin.setValue(30)
        self.days_spin.setSuffix(" days")
        self.days_spin.setToolTip("How many days, counted back from the end of the log.")
        controls.addWidget(self.days_spin)
        controls.addStretch(1)
        layout.addLayout(controls)

        self.fig = Figure(figsize=(8, 5))
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.ax = self.fig.add_subplot(111)
        layout.addWidget(self.canvas, stretch=1)
        self.info_label = QLabel("")
        layout.addWidget(self.info_label)

        self.plot_combo.currentIndexChanged.connect(self.refresh)
        self.sleep_radio.toggled.connect(self.refresh)
        self.range_combo.currentIndexChanged.connect(self._on_range)
        self.days_spin.valueChanged.connect(self.refresh)
        self._dirty = True
        self._sync_days_enabled()

    # ---------- refreshing ----------

    def _on_range(self, *_):
        self._sync_days_enabled()
        self.refresh()

    def _sync_days_enabled(self):
        self.days_spin.setEnabled(self.range_combo.currentText() == RANGE_LAST)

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
            if self.window.selected_range:
                start, end = self.window.selected_range
                return start, end, f"selection {start:%Y.%m.%d} – {end:%Y.%m.%d}"
            return None, None, "all data (nothing selected on the chart)"
        if choice == RANGE_LAST and result.sleeps:
            end = result.sleeps[-1].end
            start = end - timedelta(days=self.days_spin.value())
            return start, None, f"last {self.days_spin.value()} days"
        return None, None, "all data"

    def _draw(self):
        w = self.window
        c = w.theme["plot"]
        fig, ax = self.fig, self.ax
        ax.clear()
        fig.set_facecolor(c["background"])
        ax.set_facecolor(c["background"])
        for spine in ax.spines.values():
            spine.set_color(c["grid"])
        ax.tick_params(colors=c["text"], labelcolor=c["text"])

        if not w.log.timestamps:
            ax.text(0.5, 0.5, "Nothing to plot: load or import a sleep log first.",
                    ha="center", va="center", color=c["text"], transform=ax.transAxes)
            ax.set_xticks([])
            ax.set_yticks([])
            self.info_label.setText("")
            self.canvas.draw_idle()
            return

        result = w.analysis()
        start, end, range_text = self._range(result)
        sleep = self.sleep_radio.isChecked()
        periods = result.main_sleeps if sleep else result.wakes
        periods = [p for p in periods if A.in_range(p.start, start, end)]
        color = c["sleep"] if sleep else c["wake"]
        what = "Sleep" if sleep else "Wake"
        plot = self.plot_combo.currentText()

        if plot == "Time of day histogram":
            values = [A.clock_hours(p.start if sleep else p.end) for p in result.main_sleeps
                      if A.in_range(p.start, start, end)]
            ax.hist(values, bins=[h / 2 for h in range(49)], color=color, edgecolor=c["background"])
            ax.set_xlim(0, 24)
            ax.set_xticks(range(0, 25, 3))
            ax.set_xticklabels([f"{h:02d}" for h in range(0, 25, 3)])
            ax.set_xlabel("Falling asleep, time of day" if sleep else "Waking up, time of day",
                          color=c["text"])
            title = f"{'Falling asleep' if sleep else 'Waking up'}: time of day"
            info = f"{len(values)} {'sleeps' if sleep else 'wake-ups'}"
        else:
            values = [p.hours for p in periods]
            top = max(values, default=1.0)
            bins = [h / 2 for h in range(int(top * 2) + 2)]
            ax.hist(values, bins=bins, color=color, edgecolor=c["background"])
            ax.set_xlabel(f"{what} length, hours", color=c["text"])
            title = f"{what} length"
            sp = A.Spread.of(values)
            info = (f"{sp.n} values, mean {A.fmt_hm(sp.mean)}, median {A.fmt_hm(sp.median)}"
                    + (f", SD {A.fmt_hm(sp.sd)}" if sp.sd is not None else ""))
            for value, style in ((sp.mean, "-"), (sp.median, "--")):
                if value is not None:
                    ax.axvline(value, color=c["text"], linestyle=style, linewidth=1)

        ax.set_ylabel("Count", color=c["text"])
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        ax.set_title(f"{title} ({range_text})", color=c["text"], fontsize=10)
        ax.grid(True, color=c["grid"], linewidth=0.5, alpha=0.6)
        ax.set_axisbelow(True)
        if w.settings.ignore_naps and sleep:
            info += f"; naps under {w.settings.nap_max_minutes} min left out"
        if not values:
            ax.text(0.5, 0.5, "No data in this range.", ha="center", va="center",
                    color=c["text"], transform=ax.transAxes)
        self.info_label.setText(info + ("  (solid line: mean, dashed: median)"
                                        if plot == "Duration histogram" and values else ""))
        fig.tight_layout()
        self.canvas.draw_idle()
