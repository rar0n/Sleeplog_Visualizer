"""
StatsPanel: the Statistics block in the Chart tab's side panel. A grid of
rows (Sleep: mean, Wake: mean, Cycle length, Day length...) with one column
for all data and one for the selection. Values come from
analysis.summarize(); the median / SD / count of each row are in its
tooltip, so the grid stays narrow. The nap and short wake rows show
whatever the ignore settings (their tooltips say how they are counted now);
below a divider at the bottom, the totals (Total sleep / awake, Naps and
Short wakes total time), then the note.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QGroupBox, QLabel, QVBoxLayout

import analysis as A
from settings_page import italic_note

DASH = "–"


def _spread_tip(name: str, sp: A.Spread) -> str:
    if not sp.n:
        return f"{name}: no data."
    parts = [f"{name}: {sp.n} values", f"mean {A.fmt_hm(sp.mean)}", f"median {A.fmt_hm(sp.median)}"]
    if sp.sd is not None:
        parts.append(f"SD {A.fmt_hm(sp.sd)}")
    return ", ".join(parts) + " (h:mm)."


# (row key, label, row tooltip). "per_cycle" only shows when the log has
# blank-line groups, "asleep_mean" only with short wakes ignored. Rows whose
# meaning depends on the ignore settings get their tooltip from row_tip().
ROWS = [
    ("span", "Days", "Days from the first to the last logged entry."),
    ("sleep_n", "Sleeps", "Number of sleeps (main sleeps when naps are ignored)."),
    ("sleep_mean", "Sleep: mean", "Average length of one sleep (main sleeps when naps are ignored)."),
    ("sleep_median", "Sleep: median", "Middle value of the sleep lengths: half are shorter, half longer."),
    ("per_cycle", "Sleep: per cycle",
     "Average sleep per cycle, a cycle being one blank-line group in the log, naps included."),
    ("naps_n", "Naps", ""),
    ("naps_mean", "Nap: mean", "Average length of one nap (a sleep under the nap limit)."),
    ("asleep_mean", "Sleep: time asleep",
     "Average time actually asleep per sleep: its length less the merged short wakes "
     "(shown when short wakes are ignored)."),
    ("brief_n", "Short wakes", ""),
    ("brief_mean", "Short wake: mean",
     "Average length of one short wake (a wake under the short wake limit)."),
    ("wake_mean", "Wake: mean", ""),
    ("wake_median", "Wake: median", ""),
    ("cycle_mean", "Cycle: mean", ""),
    ("per_day", "Sleep per 24 h",
     "Total time asleep (naps included, merged short wakes left out), divided by the logged days."),
    ("moon", "Moon ↔ sleep length",
     "Circular-linear correlation r (0 = none, 1 = fully tied) between the main sleeps' "
     "lengths and the moon phase at their onsets. Hover the value for its p value: under "
     "0.05 is usually taken as more than chance. More in the Graphs tab: Length vs. moon "
     "phase and Moon phase histogram."),
    ("tau", "Day length (τ)",
     "Estimated day length: a straight line fitted through the times you fell asleep "
     "(main sleeps), over real time, each onset-to-onset span within the Non-24 days "
     "limits counted as one day. Over 24 h means a drift later each day."),
    ("pg", "Periodogram peak",
     "The strongest period of the main sleeps' asleep/awake rhythm, by the method and period "
     "range in Settings → Graphs → Periodogram (the Chart's Use periodogram peak, and a "
     "Periodogram plot of Sleep)."),
    # The awake window's counts (shown while the chart's Awake window is on;
    # set_window_values, not from the Summary).
    ("win_awake", "Window: fully awake",
     "Days whose awake window (Settings → Chart → Awake window) was awake for at least the "
     "Count as full share."),
    ("win_part", "Window: partly awake",
     "Days whose awake window was partly awake: neither fully awake nor fully asleep by the "
     "Count as full share."),
    ("win_asleep", "Window: not awake",
     "Days whose awake window was asleep for at least the Count as full share (100%: the "
     "whole window)."),
    ("win_mean", "Window: mean awake",
     "Average time awake in the window, over the counted days."),
]
WINDOW_KEYS = ("win_awake", "win_part", "win_asleep", "win_mean")

# Ragnar's order (2026-12-15): sleep, naps, wakes, short wakes; a divider,
# the cycle rows; a divider and the awake window rows (while it is on); the
# divider and the totals (TOTAL_ROWS).
_ORDER = ("span", "sleep_n", "sleep_mean", "sleep_median", "asleep_mean", "per_day",
          "naps_n", "naps_mean", "wake_mean", "wake_median", "brief_n", "brief_mean",
          "cycle_mean", "per_cycle", "tau", "pg", "moon", *WINDOW_KEYS)
ROWS = sorted(ROWS, key=lambda r: _ORDER.index(r[0]))
CYCLE_KEYS = ("cycle_mean", "per_cycle", "tau", "pg", "moon")


def row_group(key: str) -> str:
    """"main", "cycle", "window" or "total": a divider goes between groups."""
    if key in CYCLE_KEYS:
        return "cycle"
    if key in WINDOW_KEYS:
        return "window"
    if key in TOTAL_KEYS:
        return "total"
    return "main"

# The totals, below a divider at the bottom of the panel (and last in the
# PDF table), in the Statistics totals color.
TOTAL_ROWS = [
    ("naps_total", "Naps total time", ""),
    ("brief_total", "Short wakes total time", ""),
    ("total_sleep", "Total sleep",
     "All the time asleep (naps included, merged short wakes left out); for the selection, "
     "the part inside it. h:mm; hover for days and the share of the logged time."),
    ("total_awake", "Total awake",
     "All the logged time not asleep: from the first sleep to the last wake-up (for the "
     "selection, its own span), less Total sleep. h:mm; hover for days and share."),
    ("total_span", "Total sleep + awake",
     "All the logged time, Total sleep plus Total awake: from the first sleep to the last "
     "wake-up (for the selection, its own span). h:mm; hover for days."),
]
TOTAL_KEYS = tuple(key for key, _text, _tip in TOTAL_ROWS)

# Text color group (chart.stats_<group>) per row; rows not listed use
# chart.stats_text (General / other).
ROW_COLORS = {
    **dict.fromkeys(("sleep_n", "sleep_mean", "sleep_median", "per_cycle", "asleep_mean",
                     "per_day"), "stats_sleep"),
    **dict.fromkeys(("naps_n", "naps_mean"), "stats_nap"),
    **dict.fromkeys(("wake_mean", "wake_median"), "stats_wake"),
    **dict.fromkeys(("brief_n", "brief_mean"), "stats_brief"),
    **dict.fromkeys(("cycle_mean", "tau", "pg"), "stats_cycle"),
    **dict.fromkeys(WINDOW_KEYS, "stats_window"),
    # Totals: each in its type's color, the last (Total sleep + awake) in
    # the Totals color (Ragnar's ask).
    "naps_total": "stats_nap", "brief_total": "stats_brief", "total_sleep": "stats_sleep",
    "total_awake": "stats_wake", "total_span": "stats_total",
}


def row_tip(key: str, tip: str, ignore_naps: bool, merge_wakes: bool,
            naps_to_sleep: bool = False, brief_to_wake: bool = False) -> str:
    """A row's tooltip for the current Ignore naps / Ignore short wakes and
    the Add to the sleep before / wake after settings."""
    naps_added = naps_to_sleep and ignore_naps
    brief_added = brief_to_wake and merge_wakes
    between = ("main sleeps (naps count as sleeps)" if not ignore_naps
               else "main sleeps, less the naps in it (added to the sleep before)" if naps_added
               else "main sleeps (ignored naps count as awake)")
    brief = (" Short wakes count as wakes too." if not merge_wakes
             else " Plus the merged short wakes of the sleep before it." if brief_added
             else " Merged short wakes count as sleep, not as wakes.")
    nap_state = ("ignored: counted as awake time, left out of the sleep rows above"
                 if ignore_naps else "not ignored: also counted in the Sleep rows above")
    brief_state = ("ignored: merged into the sleeps around them" if merge_wakes
                   else "not ignored: also counted in the Wake rows")
    tips = {
        "naps_n": "Number of sleeps shorter than the nap limit (Settings → Sleep / wake handling → Naps). "
                  f"Shown whatever the setting; naps are now {nap_state}.",
        "brief_n": "Number of wakes shorter than the short wake limit between two sleeps "
                   "(Settings → Sleep / wake handling → Short wakes, \"wake after sleep onset\"). Shown "
                   f"whatever the setting; short wakes are now {brief_state}.",
        "wake_mean": f"Average time awake between {between}.{brief}",
        "wake_median": f"Middle value of the times awake between {between}.{brief}",
        "cycle_mean": "Average time from falling asleep to falling asleep the next time ("
                      + ("main sleeps" if ignore_naps else "every sleep, naps included")
                      + "). Spans outside Settings → Sleep / wake handling → Non-24 days are "
                        "gaps, left out.",
        "naps_total": "All the time asleep in naps (sleeps under the nap limit), whatever the "
                      "Ignore naps setting; part of Total sleep either way. For the selection, "
                      "the part inside it.",
        "brief_total": "All the time in short wakes (wakes under the short wake limit), "
                       "whatever the Ignore short wakes setting; part of Total awake either "
                       "way. For the selection, the part inside it.",
    }
    text = tips.get(key, tip)
    added = []
    if key in ("sleep_mean", "sleep_median"):
        if naps_added:
            added.append("Each includes the naps after it, up to the next main sleep.")
        if brief_added:
            added.append("Its merged short wakes are left out (added to the wake after it).")
    return " ".join([text] + added)


def _values(sm: A.Summary | None) -> dict[str, tuple[str, str]]:
    """{row key: (text, tooltip)} for one column."""
    if sm is None:
        return {}
    v: dict[str, tuple[str, str]] = {
        "span": (f"{sm.span_days:.1f}", A.fmt_span(sm.first, sm.last)),
        "sleep_n": (str(sm.sleeps.n), ""),
        "sleep_mean": (A.fmt_hm(sm.sleeps.mean), _spread_tip("Sleep", sm.sleeps)),
        "sleep_median": (A.fmt_hm(sm.sleeps.median), _spread_tip("Sleep", sm.sleeps)),
        "naps_n": (str(sm.naps.n), ""),
        "naps_mean": (A.fmt_hm(sm.naps.mean), _spread_tip("Nap", sm.naps)),
        "wake_mean": (A.fmt_hm(sm.wakes.mean), _spread_tip("Wake", sm.wakes)),
        "wake_median": (A.fmt_hm(sm.wakes.median), _spread_tip("Wake", sm.wakes)),
        "cycle_mean": (A.fmt_hm(sm.cycle_length.mean), _spread_tip("Cycle", sm.cycle_length)),
        "per_day": (A.fmt_hm(sm.sleep_per_day), ""),
        "tau": (A.fmt_hms(sm.day_length), A.fmt_hms(sm.day_length, 3)),
    }
    for key, hours in (("total_sleep", sm.total_sleep), ("total_awake", sm.total_awake),
                       ("naps_total", sm.naps_total), ("brief_total", sm.brief_total)):
        if hours is not None:
            share = (f", {100.0 * hours / sm.total_span:.0f}% of {A.fmt_hm(sm.total_span)} logged"
                     if sm.total_span else "")
            v[key] = (A.fmt_hm(hours), f"{hours / 24.0:.1f} days{share}.")
    if sm.total_span:
        v["total_span"] = (A.fmt_hm(sm.total_span), f"{sm.total_span / 24.0:.1f} days.")
    if sm.brief_wakes is not None:
        v["brief_n"] = (str(sm.brief_wakes.n), "")
        v["brief_mean"] = (A.fmt_hm(sm.brief_wakes.mean), _spread_tip("Short wake", sm.brief_wakes))
    if sm.asleep is not None:
        v["asleep_mean"] = (A.fmt_hm(sm.asleep.mean), _spread_tip("Time asleep", sm.asleep))
    if sm.moon_corr is not None:
        r, p, n = sm.moon_corr
        verdict = "likely more than chance" if p < 0.05 else "consistent with chance"
        v["moon"] = (f"r {r:.2f}", f"r = {r:.3f}, p = {p:.3g}, {n} sleeps: {verdict}.")
    if sm.pg_peak is not None:
        hours, method = sm.pg_peak
        v["pg"] = (A.fmt_hms(hours), f"{A.PERIODOGRAM_METHODS.get(method, method)}: "
                                     f"{A.fmt_hms(hours, 3)}")
    if sm.per_cycle is not None:
        v["per_cycle"] = (A.fmt_hm(sm.per_cycle.mean), _spread_tip("Sleep per cycle", sm.per_cycle))
    return v


def row_visible(key: str, ignore_naps: bool, merge_wakes: bool, has_cycles: bool) -> bool:
    """Whether a row applies: time asleep only with short wakes ignored (it
    is the sleep length less the merged ones), per cycle only with groups.
    The nap and short wake rows show whatever the ignore settings."""
    if key in WINDOW_KEYS:
        return False  # StatsPanel.set_window_values / table_rows(windows=...) show them
    if key == "asleep_mean":
        return merge_wakes
    if key == "per_cycle":
        return has_cycles
    return True


def _window_values(sm) -> dict[str, tuple[str, str]]:
    """{row key: (text, tooltip)} of the Window: rows for one column
    (an awake.WindowSummary or None)."""
    v = {}
    if sm is not None and sm.days:
        for key, n in (("win_awake", sm.awake), ("win_part", sm.part),
                       ("win_asleep", sm.asleep)):
            v[key] = (f"{n} ({100.0 * n / sm.days:.0f}%)", f"{n} of {sm.days} days.")
        v["win_mean"] = (A.fmt_hm(sm.mean_awake),
                         f"Of {A.fmt_hm(sm.window_hours)}, over {sm.days} days.")
    return v


def table_rows(summaries: list[A.Summary | None], ignore_naps: bool,
               merge_wakes: bool, windows: list | None = None
               ) -> list[tuple[str, list[str], str, str]]:
    """(label, one text per summary, color key in the theme's "chart" group,
    its row_group: a divider goes where it changes) for the rows that apply
    (PDF export).
    `windows`: the awake window's WindowSummary per column (as
    StatsPanel.window_summaries), or None to leave the Window: rows out."""
    cols = [_values(sm) for sm in summaries]
    if windows is not None:
        for col, sm in zip(cols, list(windows) + [None] * len(cols)):
            col.update(_window_values(sm))
    has_cycles = bool(summaries) and summaries[0] is not None and summaries[0].per_cycle is not None
    return [(text, [c.get(key, (DASH, ""))[0] for c in cols],
             ROW_COLORS.get(key, "stats_text"), row_group(key))
            for key, text, _tip in ROWS + TOTAL_ROWS
            if (windows is not None if key in WINDOW_KEYS
                else row_visible(key, ignore_naps, merge_wakes, has_cycles))]


class StatsPanel(QGroupBox):
    def __init__(self):
        super().__init__("")
        outer = QVBoxLayout(self)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(2)
        for col, text in ((1, "All"), (2, "Selection")):
            head = QLabel(f"<b>{text}</b>")
            head.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(head, 0, col)
        self._labels: dict[str, tuple[QLabel, QLabel, QLabel]] = {}
        self._tips: dict[str, str] = {}
        # A divider (None) between the groups (row_group).
        rows, prev = [], None
        for row in [*ROWS, *TOTAL_ROWS]:
            group = row_group(row[0])
            if prev is not None and group != prev:
                rows.append(group)
            rows.append(row)
            prev = group
        self.dividers: dict[str, QFrame] = {}  # group below it -> line
        for r, row in enumerate(rows, start=1):
            if isinstance(row, str):
                line = QFrame()
                line.setFrameShape(QFrame.HLine)
                line.setFrameShadow(QFrame.Plain)
                self.dividers[row] = line
                grid.addWidget(line, r, 0, 1, 3)
                continue
            key, text, tip = row
            name = QLabel(text)
            name.setToolTip(row_tip(key, tip, False, False))
            self._tips[key] = tip
            cells = []
            for col in (1, 2):
                cell = QLabel(DASH)
                cell.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                cell.setTextInteractionFlags(Qt.TextSelectableByMouse)
                grid.addWidget(cell, r, col)
                cells.append(cell)
            grid.addWidget(name, r, 0)
            self._labels[key] = (name, cells[0], cells[1])
        grid.setColumnStretch(0, 1)
        outer.addLayout(grid)
        self.note = italic_note("Times are h:mm. Hover a value for its median, spread and count.")
        outer.addWidget(self.note)
        self.set_window_values(None, None)

    def set_colors(self, chart: dict[str, str], tooltip_text: str = "#000000",
                   tooltip_base: str = "#ffffdc"):
        """Theme colors (the theme's "chart" group): General / other text,
        and a color per row group (ROW_COLORS)."""
        text = chart["stats_text"]
        # Tooltips take the widget's style sheet: keep their text in the
        # theme's tooltip text color (Ragnar: colored text was hard to read
        # on the Light theme's yellow tooltips).
        # Once a style sheet styles QToolTip, the palette background is
        # dropped (Ragnar saw the system yellow), so set both and a border.
        tip = (f"QToolTip {{ color: {tooltip_text}; background-color: {tooltip_base}; "
               f"border: 1px solid {tooltip_text}; padding: 2px; }}")
        self.setStyleSheet(f"QLabel {{ color: {text}; }} {tip}")
        for line in self.dividers.values():
            line.setStyleSheet(f"color: {text};")
        for key, labels in self._labels.items():
            color = chart.get(ROW_COLORS.get(key, "stats_text"), text)
            for w in labels:
                w.setStyleSheet(f"QLabel {{ color: {color}; }} {tip}")

    def show_summaries(self, all_data: A.Summary | None, selection: A.Summary | None,
                       ignore_naps: bool, merge_wakes: bool = False,
                       naps_to_sleep: bool = False, brief_to_wake: bool = False):
        cols = (_values(all_data), _values(selection))
        has_cycles = all_data is not None and all_data.per_cycle is not None
        for key, (name, *cells) in self._labels.items():
            if key in WINDOW_KEYS:
                continue  # set_window_values
            visible = row_visible(key, ignore_naps, merge_wakes, has_cycles)
            for w in (name, *cells):
                w.setVisible(visible)
            name.setToolTip(row_tip(key, self._tips[key], ignore_naps, merge_wakes,
                                    naps_to_sleep, brief_to_wake))
            for cell, values in zip(cells, cols):
                text, tip = values.get(key, (DASH, ""))
                cell.setText(text)
                cell.setToolTip(tip)

    def set_window_values(self, all_days, selection):
        """The awake window rows (awake.WindowSummary for all data and the
        selection, or None); both None hides them (Awake window off)."""
        show = all_days is not None
        # For the PDF statistics page (table_rows' windows), None when off.
        self.window_summaries = [all_days, selection] if show else None
        cols = [_window_values(sm) for sm in (all_days, selection)]
        if "window" in self.dividers:
            self.dividers["window"].setVisible(show)
        for key in WINDOW_KEYS:
            name, *cells = self._labels[key]
            for w in (name, *cells):
                w.setVisible(show)
            for cell, values in zip(cells, cols):
                text, tip = values.get(key, (DASH, ""))
                cell.setText(text)
                cell.setToolTip(tip)
