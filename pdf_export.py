"""
PDF export (Import / Export -> Export): the sleep chart and the Graphs tab drawn
again for paper, as vector graphics (matplotlib's PDF backend), not as a
screenshot: fonts are in points, so the result doesn't depend on the
window's size and stays sharp at any zoom.

Chart: rows from the whole log, the chart selection, the rows on screen or
a date range, `rows` per page (or all on one page), with the chart's
overlays (trend line, prediction, moon, marks, sleep and shift column) and
days per line / Non-24 normalization. Plots: rows x columns of them per
page (1x1 = one large plot per page, up to 3x3), in the tab's order, each
with its info line and its view (zoom, log scale). Colors: printer-friendly (the Light theme's, with the user's
Light overrides) or the current theme's. PdfExportDialog asks and
remembers the choices (quiet keys pdf_*).
"""
from __future__ import annotations

from dateformat import D, DT, qt_date

import textwrap
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import matplotlib
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog,
    QGridLayout, QHBoxLayout, QLabel, QMessageBox, QRadioButton, QVBoxLayout,
)

from chart_widget import (
    ActogramCanvas, build_rows, chart_margins_px, compute_visible_rows, effective_row_height_px,
)
from custom_widgets import SliderSpinBox, SpinSlider, spin_slider_inline
from settings_page import italic_note
from themes import resolve_theme

if TYPE_CHECKING:
    from main_window import MainWindow

PAPER_INCHES = {"A4": (8.27, 11.69), "Letter": (8.5, 11.0)}
PT = 72.0  # the figures are laid out at 72 dpi: one pixel = one point
PLOTS_PER_PAGE_MAX = 3  # rows and columns of plots on a page
# Fonts embedded as TrueType (42) instead of matplotlib's default Type 3:
# PDF viewers draw Type 3 glyphs without hinting / smoothing, so text looked
# blurry, "lower resolution", although everything is vector either way.
matplotlib.rcParams["pdf.fonttype"] = 42
PAPER_DAY_LINE_PT = 0.5  # the line at each day's start (00); no lines at 06/12/18
PAPER_ROW_GAP_PT = 0.4   # white line between chart rows on paper (at most)
SUNDAY_RED = "#d0201c"   # Sunday row labels on paper
CHART_RANGES = {"all": "Whole log", "selection": "Chart selection", "visible": "Rows on screen",
                "dates": "From / to dates"}


def page_inches(paper: str, landscape: bool) -> tuple[float, float]:
    w, h = PAPER_INCHES.get(paper, PAPER_INCHES["A4"])
    return (h, w) if landscape else (w, h)


def export_theme(window: "MainWindow", print_colors: bool) -> dict:
    s = window.settings
    return resolve_theme("Light", s.color_overrides()) if print_colors else window.theme


class _PaperCanvas(ActogramCanvas):
    """An ActogramCanvas that is never shown: its size is the page's, in
    points (render() lays out its margins from width()/height()), and the
    screen-only steps (Agg draw, blitting) are skipped."""

    def __init__(self, width_pt: float, height_pt: float):
        super().__init__()
        self._size = (width_pt, height_pt)
        self.fig.set_dpi(PT)
        self.fig.set_size_inches(width_pt / PT, height_pt / PT)

    def width(self) -> int:  # noqa: D102 - Qt override
        return int(self._size[0])

    def height(self) -> int:  # noqa: D102 - Qt override
        return int(self._size[1])

    def draw(self):
        pass

    def _pt_px(self) -> float:
        return 1.0  # laid out in points

    def copy_from_bbox(self, bbox):
        return None

    def _blit_overlays(self):
        pass


def chart_row_span(window: "MainWindow", rows, how: str, first: date | None = None,
                   last: date | None = None, prediction: bool = True) -> tuple[int, int]:
    """Rows [r0, r1) of `rows` (build_rows) for a CHART_RANGES choice. The
    rows past the log's end (the prediction, when the chart shows one) come
    along when the range reaches the log's last row and `prediction` is on,
    and are left out when it is off."""
    r0, r1 = _row_span(window, rows, how, first, last)
    ts = window.chart_tab._cached_display_log().timestamps
    log_rows = sum(1 for start, _ in rows if start <= ts[-1]) if ts else len(rows)
    if not prediction:
        return r0, max(min(r1, log_rows), min(r0 + 1, len(rows)))
    if r1 >= log_rows:
        return r0, len(rows)
    return r0, r1


def _row_span(window: "MainWindow", rows, how: str, first: date | None,
              last: date | None) -> tuple[int, int]:
    tab = window.chart_tab
    n = len(rows)
    if how == "visible":
        s = window.settings
        cfg_dpl = s.days_per_line
        row_px = effective_row_height_px(s.row_height_px, cfg_dpl)
        visible = compute_visible_rows(tab.canvas.height(), row_px, tab.canvas.font_pt)
        r0 = min(tab.vscroll.value(), max(n - 1, 0))
        return r0, min(n, r0 + visible)
    if how == "selection" and tab.canvas.selection:
        ts = tab._cached_display_log().timestamps
        a = ts[min(f for f, _ in tab.canvas.selection)]
        b = ts[min(max(l for _, l in tab.canvas.selection) + 1, len(ts) - 1)]  # last block's end
        span = rows[1][0] - rows[0][0] if n > 1 else timedelta(days=1)
        width = span * window.settings.days_per_line
        hit = [i for i, (start, _) in enumerate(rows) if start < b and start + width > a]
        if hit:
            return hit[0], hit[-1] + 1
    if how == "dates" and first is not None and last is not None:
        hit = [i for i, (start, _) in enumerate(rows) if first <= start.date() <= last]
        if hit:
            return hit[0], hit[-1] + 1
    return 0, n


def chart_rows_per_page(settings, days_per_line: int) -> int:
    """Settings -> PDF export: rows at 2 days per line x (days / 2) ^
    (Thinner rows / 100). 100% keeps a day's shape (as the old Processing
    Sleeplog: 92 rows at 2 days, about 322 at 7)."""
    p = max(0, min(100, int(settings.pdf_row_thin_pct))) / 100.0
    return max(1, round(int(settings.pdf_rows_2days) * (max(days_per_line, 1) / 2.0) ** p))


def export_chart_pdf(window: "MainWindow", path: str, paper: str, landscape: bool,
                     print_colors: bool, how: str, rows_per_page: int, one_page: bool,
                     first: date | None = None, last: date | None = None,
                     prediction: bool = True, stats: bool = False, progress=None,
                     moon: bool | None = None, mark_selection: bool = False) -> int:
    """Writes the chart to `path`; returns the number of pages. progress(done,
    total) is called before each page (and with total, total at the end)."""
    tab = window.chart_tab
    tab.refresh()  # the overlay and row stats as the chart has them now
    src = tab.canvas
    config = tab._config()
    display_log = tab._cached_display_log()
    rows = build_rows(display_log, config)
    r0, r1 = chart_row_span(window, rows, how, first, last, prediction)
    count = max(1, r1 - r0)
    per_page = count if one_page else max(1, int(rows_per_page or
                                                 chart_rows_per_page(window.settings,
                                                                     config.days_per_line)))
    w_in, h_in = page_inches(paper, landscape)
    canvas = _PaperCanvas(w_in * PT, h_in * PT)
    s = window.settings
    theme = export_theme(window, print_colors)
    canvas.set_colors(theme["chart"], src.selection_opacity, src.label_opacity,
                      src.dst_tint_opacity)
    canvas.font_pt = src.font_pt
    canvas.overlay = src.overlay
    canvas.moon_view = src.moon_view
    if moon is not None and moon != bool(src.overlay and src.overlay.moons):
        # Moon markers on paper whether or not the chart shows them.
        from dataclasses import replace
        from chart_widget import ChartOverlay
        if moon:
            end = config.extend_until or display_log.timestamps[-1]
            moons = tab._moon_markers(end)
            canvas.overlay = (replace(src.overlay, moons=moons) if src.overlay is not None
                              else ChartOverlay(moons=moons))
        else:
            canvas.overlay = replace(src.overlay, moons=[])
    canvas.row_stats_mode = src.row_stats_mode
    canvas.main_onsets = src.main_onsets
    canvas.marks = src.marks
    _, right, top, bottom = chart_margins_px(canvas.font_pt, canvas.row_stats_mode != "off")
    footer_pt = 18.0
    page_h = h_in * PT
    avail = page_h - top - bottom - footer_pt
    # Paper look (Ragnar's old Sleeplog PDFs): thin white lines between
    # rows, every row's date at a size that fits the row (Settings -> PDF
    # export -> Dates at most), Sundays in red, and a left margin just wide
    # enough for "2026.06.01".
    row_pt = avail / per_page
    min_row = float(s.pdf_min_row_pt)
    if not one_page and row_pt < min_row:
        per_page = max(1, int(avail // min_row))
        row_pt = avail / per_page
    label_pt = min(float(s.pdf_date_pt), row_pt * 0.92)
    canvas.left_margin_px = 10 * 0.6 * label_pt + 10.0
    canvas.row_gap_px = min(PAPER_ROW_GAP_PT, row_pt * 0.15)
    canvas.sunday_color = SUNDAY_RED
    canvas.label_fit_rows = True
    canvas.label_max_pt = float(s.pdf_date_pt)
    canvas.title_pt = float(s.pdf_title_pt)
    canvas.tick_pt = float(s.pdf_title_pt)  # hour labels as large as the title (Ragnar)
    canvas.day_line_width = PAPER_DAY_LINE_PT
    if canvas.overlay is not None:  # trend / back-test lines: Settings -> PDF export
        from dataclasses import replace as _replace
        canvas.overlay = _replace(canvas.overlay, line_width=float(s.pdf_trend_line_pt))
    name = Path(window.log.source_path).name if window.log.source_path else "unsaved log"
    pages = (count + per_page - 1) // per_page + (1 if stats else 0)
    with PdfPages(path) as pdf:
        for page in range(pages - (1 if stats else 0)):
            if progress:
                progress(page, pages)
            off = r0 + page * per_page
            n = min(per_page, r1 - off)
            canvas.render(display_log, window.display_tz, config, row_offset=off, row_count=n,
                          row_height_px=row_pt, local_tz=window.recording_tz)
            if mark_selection and src.selection:
                # The chart selection as on screen (static here; on screen
                # it is a blitted overlay).
                from matplotlib.collections import PolyCollection
                canvas.selection = src.selection
                props = canvas._selection_props()
                props["linewidths"] = 0.6
                canvas.ax.add_collection(PolyCollection(canvas._selection_rects(), zorder=5,
                                                        **props), autolim=False)
            canvas.fig.subplots_adjust(bottom=(bottom + footer_pt) / page_h)
            if n < per_page:  # a short last page keeps the row height and ends at its
                pos = canvas.ax.get_position()  # last row, with the time axis under it
                h = pos.height * n / per_page
                canvas.ax.set_position([pos.x0, pos.y1 - h, pos.width, h])
            first_row, last_row = rows[off][0], rows[off + n - 1][0]
            for old in list(canvas.fig.texts):
                old.remove()  # the last page's footer
            canvas.fig.text(0.5, 6.0 / page_h,
                            f"{name}  ·  {first_row:{D()}} – {last_row:{D()}}  ·  "
                            f"page {page + 1} of {pages}  ·  exported {datetime.now():{DT()}}",
                            ha="center", va="bottom", fontsize=6.5,
                            color=theme["chart"]["text"])
            pdf.savefig(canvas.fig, facecolor=canvas.fig.get_facecolor())
        if stats:
            if progress:
                progress(pages - 1, pages)
            span = (rows[r0][0], rows[r1 - 1][0] + (rows[1][0] - rows[0][0] if len(rows) > 1
                                                    else timedelta(days=1)) * config.days_per_line)
            fig = stats_page(window, theme, w_in, h_in, span, name)
            fig.text(0.5, 6.0 / page_h,
                     f"{name}  \u00b7  statistics  \u00b7  page {pages} of {pages}  \u00b7  "
                     f"exported {datetime.now():{DT()}}",
                     ha="center", va="bottom", fontsize=6.5, color=theme["chart"]["text"])
            pdf.savefig(fig, facecolor=fig.get_facecolor())
    canvas.deleteLater()
    if progress:
        progress(pages, pages)
    return pages


def stats_page(window: "MainWindow", theme: dict, w_in: float, h_in: float, span,
               name: str) -> Figure:
    """The chart PDF's last page: the side panel's statistics for all data,
    the exported rows and the selection; the trend line / prediction
    method, its settings, fit and back-tests; the analysis settings."""
    import analysis as A
    from stats_panel import table_rows
    s = window.settings
    tab = window.chart_tab
    c = theme["chart"]
    result = window.analysis()
    pg = tab.pg_args()
    # All data, and the selection if there is one (Ragnar: a column for the
    # exported pages only repeated All, or mixed in the prediction).
    limits = s.n24_limits()
    summaries = [A.summarize(result, pg=pg, limits=limits)]
    heads = ["All"]
    if window.selection:
        summaries.append(A.summarize_blocks(result, window.selection, pg, limits))
        times = A.selection_times(result, window.selection)
        heads.append("Selection" + (f"\n{times.first:{D()}} \u2013 {times.last:{D()}}"
                                    if times else ""))
    # The awake window's rows, as the Statistics panel has them (Awake window on).
    rows = table_rows(summaries, bool(s.ignore_naps), bool(s.merge_wakes),
                      getattr(tab.stats_panel, "window_summaries", None))

    fig = Figure(figsize=(w_in, h_in), dpi=PT, facecolor=c["background"])
    y = [h_in * PT - 40.0]  # the next line's top, points from the bottom

    def line(text: str, size: float = 8.0, bold: bool = False, x: float = 40.0,
             gap: float = 3.0, wrap: int = 0):
        for part in (textwrap.wrap(text, wrap) if wrap else [text]):
            fig.text(x / (w_in * PT), y[0] / (h_in * PT), part, fontsize=size, color=c["text"],
                     va="top", ha="left", fontweight="bold" if bold else "normal")
            y[0] -= size * 1.35 + gap

    line("Statistics", 13, True, gap=6)
    line(f"{name}  \u00b7  Display zone {window.display_tz.label()}  \u00b7  Records zone "
         f"{window.recording_tz.label()}", 7.5, gap=10)
    # The statistics table, columns at fixed points.
    col_x = [40.0, 200.0, 330.0, 460.0][:len(heads) + 1]
    for x, head in zip(col_x[1:], heads):
        fig.text(x / (w_in * PT), y[0] / (h_in * PT), head, fontsize=7.5, fontweight="bold",
                 color=c["text"], va="top", ha="left", linespacing=1.3)
    y[0] -= 30.0
    prev_group = None
    for label, values, color_key, group in rows:
        if prev_group is not None and group != prev_group:  # a divider between groups
            y[0] -= 2.0
            fig.add_artist(Line2D([col_x[0] / (w_in * PT), (col_x[-1] + 90.0) / (w_in * PT)],
                                  [y[0] / (h_in * PT)] * 2, color=c.get("stats_text", c["text"]),
                                  linewidth=0.5, transform=fig.transFigure))
            y[0] -= 4.0
        prev_group = group
        color = c.get(color_key, c["text"])
        fig.text(col_x[0] / (w_in * PT), y[0] / (h_in * PT), label, fontsize=8, color=color,
                 va="top")
        for x, v in zip(col_x[1:], values):
            fig.text(x / (w_in * PT), y[0] / (h_in * PT), v, fontsize=8, color=color,
                     va="top")
        y[0] -= 12.5
    y[0] -= 4.0
    line("Times are h:mm. Day length: a straight line through the main sleeps' onsets.", 6.5,
         gap=14)

    line("Trend line and prediction", 10, True, gap=5)
    if s.chart_trend_line or s.chart_prediction or s.chart_backtest_line:
        trend, text = tab.trend()
        for future in list(getattr(tab, "_bt_futures", {}).values()):
            try:
                future.result(timeout=20)  # let running back-tests finish
            except Exception:  # noqa: BLE001 - a failed back-test just shows nothing
                pass
        tab._collect_backtests()
        method = str(s.projection_method)
        settings = [f"Method: {A.PROJECTION_METHODS.get(method, method)}",
                    "Fit: " + ("the chart selection" if s.trend_fit_selection and tab.canvas.selection
                               else ("the whole log" if not int(s.trend_fit_days)
                                     else f"the last {int(s.trend_fit_days)} days")),
                    f"Predicted days: {int(s.predict_days)}"]
        if method == "weighted":
            settings.append(f"Half-life: {int(s.projection_half_life_days)} days")
        if method in ("linear", "weighted") and s.projection_robust:
            settings.append("robust fit")
        if method == "fourier":
            settings.append(f"Epicycles: {int(s.fourier_terms)}"
                            + (", day length kept past the log" if s.fourier_keep_day else ""))
        if method == "periodogram":
            settings.append(f"Periods {int(s.periodogram_min_hours)}-{int(s.periodogram_max_hours)} h")
        if s.ignore_naps and s.projection_use_naps:
            settings.append("naps used")
        if s.merge_wakes and s.projection_use_brief:
            settings.append("short wakes used")
        if s.fit_skip_marked and window.log.marks:
            settings.append("marked sleeps left out of the fit")
        line("; ".join(settings) + ".", 8, wrap=110)
        line(text, 8, wrap=110, gap=6)
        bt, tip = tab._backtest_text(method)
        if bt.strip():
            line(bt.strip(), 8, wrap=110)
        if tip:
            for part in tip.split("\n"):
                if part.strip():
                    line(part.strip(), 7, x=52.0, wrap=120, gap=1.5)
    else:
        line("Off (Chart tab side panel: Trend line / Prediction).", 8)
    y[0] -= 10.0
    line("Analysis settings", 10, True, gap=5)
    notes = [("Naps: sleeps under " + f"{int(s.nap_max_minutes)} min"
              + (", added to the sleep before" if s.naps_to_sleep else "") if s.ignore_naps
              else "Naps: not split off"),
             ("Short wakes: under " + f"{int(s.merge_max_minutes)} min merged into the sleep"
              + (", their time added to the wake after" if s.brief_to_wake else "")
              if s.merge_wakes else "Short wakes: not merged"),
             (f"Non-24 days: {int(s.n24_min_hours)}-{int(s.n24_max_hours)} h"
              if s.n24_limits_enabled else "Non-24 days: no limits"),
             f"Days per line: {int(s.days_per_line)}"]
    if s.tau_mode and tab.day_length() != 24.0:
        notes.append(f"Chart normalized to a {A.fmt_hms(tab.day_length(), 3)} day")
    elif tab.planet() != "Earth":
        notes.append(f"Chart in {tab.planet()} days ({A.fmt_hms(tab.day_length(), 3)})")
    if getattr(tab.stats_panel, "window_summaries", None) is not None:
        import awake as W
        notes.append(f"Awake window: {s.awake_window_from}-{s.awake_window_to}, "
                     f"{W.days_text((list(s.awake_window_days) + [False] * 7)[:7])}, "
                     f"count as full from {int(s.awake_window_share_pct)}%")
    notes.append("Periodogram: " + A.PERIODOGRAM_METHODS.get(s.periodogram_method,
                                                             s.periodogram_method)
                 + f", {int(s.periodogram_min_hours)}-{int(s.periodogram_max_hours)} h")
    line("; ".join(notes) + ".", 8, wrap=110)
    return fig


def export_plots_pdf(window: "MainWindow", path: str, paper: str, landscape: bool,
                     print_colors: bool, rows: int = 2, cols: int = 2, progress=None) -> int:
    """Writes the Graphs tab to `path`; returns the number of pages.
    progress(done, total) as for export_chart_pdf."""
    import analysis_tab as T
    tab = window.analysis_tab
    tab._draw()  # the cells' layers and views as they are now
    result = window.plot_analysis() if window.log.timestamps else None
    start = end = None
    range_text = ""
    if result is not None:
        start, end, range_text = tab._range(result)
    colors = export_theme(window, print_colors)["plot"]
    cells = list(tab.cells)
    w_in, h_in = page_inches(paper, landscape)
    rows = max(1, min(PLOTS_PER_PAGE_MAX, int(rows)))
    cols = max(1, min(PLOTS_PER_PAGE_MAX, int(cols)))
    options = tab.plot_options(result, start, end, colors, max(rows, cols))
    title_pt, label_pt, tick_pt = options.font_sizes()
    info_pt = float(window.settings.pdf_plot_info_pt)  # Settings -> PDF export; 0 = none

    def draw(fig, ax, cell, wrap_pt: float):
        polar = cell.plot in T.POLAR_PLOTS
        if polar:  # the clock faces need polar axes in the same place
            spec = ax.get_subplotspec()
            ax.remove()
            ax = fig.add_subplot(spec, projection="polar")
        info, _ = T.draw_plot(fig, ax, cell.plot, cell.layers, range_text, options,
                              cell._moons())
        if cell.log_y:
            T.set_log_y(ax)
        ax.set_xlim(*cell.ax.get_xlim())  # the view shown on screen
        ax.set_ylim(*cell.ax.get_ylim())
        if info and info_pt > 0:
            chars = max(30, int(wrap_pt / (info_pt * 0.56)))
            # Under the x axis label (clock faces: under the circle), from the
            # plot's left edge across its width.
            ax.annotate("\n".join(textwrap.wrap(info, chars)), (0, -0.06 if polar else 0),
                        xycoords="axes fraction" if polar else ("axes fraction",
                                                                 ax.xaxis.label),
                        xytext=(0, -4),
                        textcoords="offset points",
                        ha="left", va="top", fontsize=info_pt, color=colors["text"],
                        annotation_clip=False)

    per_page = rows * cols
    pages = 0
    total = max(1, (len(cells) + per_page - 1) // per_page)
    with PdfPages(path) as pdf:
        for first in range(0, len(cells), per_page):
            if progress:
                progress(pages, total)
            fig = Figure(figsize=(w_in, h_in), dpi=PT)
            axes = fig.subplots(rows, cols, squeeze=False).ravel()
            for ax, cell in zip(axes, cells[first:first + per_page]):
                draw(fig, ax, cell, w_in * PT / cols * 0.84)
            for ax in axes[len(cells[first:first + per_page]):]:
                ax.set_visible(False)  # the last page's empty places
            _layout(fig)
            pdf.savefig(fig, facecolor=fig.get_facecolor())
            pages += 1
    if progress:
        progress(total, total)
    return pages


def _layout(fig):
    try:
        fig.tight_layout(pad=1.5)
    except ValueError:
        pass  # too crowded to lay out: matplotlib's default margins


class PdfExportDialog(QDialog):
    """Asks how to export the chart or the plots (remembered), then the
    file name, and writes the PDF."""

    def __init__(self, window: "MainWindow", what: str, save_tab, chart_range: str | None = None):
        super().__init__(window)
        self.window, self.what, self.save_tab = window, what, save_tab
        s = window.settings
        chart = what == "chart"
        self.setWindowTitle("Chart as PDF" if chart else "Graphs as PDF")
        layout = QVBoxLayout(self)
        grid = QGridLayout()
        layout.addLayout(grid)
        row = 0

        self.paper = QComboBox()
        from themes import color_combo  # Settings -> GUI -> Drop-down list colors
        color_combo(self.paper, "pdf_paper", window.theme["ui"])
        self.paper.addItems(list(PAPER_INCHES))
        self.paper.setCurrentText(s.pdf_paper if s.pdf_paper in PAPER_INCHES else "A4")
        self.landscape = QCheckBox("Landscape")
        self.landscape.setChecked(bool(s.pdf_chart_landscape if chart else s.pdf_plots_landscape))
        grid.addWidget(QLabel("Paper"), row, 0)
        line = QHBoxLayout()
        line.addWidget(self.paper)
        line.addSpacing(12)
        line.addWidget(self.landscape)
        line.addStretch(1)
        grid.addLayout(line, row, 1)
        row += 1
        self.print_colors = QCheckBox("Printer-friendly colors (white background, Light theme)")
        self.print_colors.setToolTip("Off: the current theme's colors, as on screen.")
        self.print_colors.setChecked(bool(s.pdf_print_colors))
        grid.addWidget(self.print_colors, row, 0, 1, 2)
        row += 1

        if chart:
            self.range_group = QButtonGroup(self)
            self.range_radios: dict[str, QRadioButton] = {}
            grid.addWidget(QLabel("Rows"), row, 0)
            box = QVBoxLayout()
            for key, text in CHART_RANGES.items():
                radio = QRadioButton(text)
                self.range_group.addButton(radio)
                self.range_radios[key] = radio
                if key == "dates":
                    line = QHBoxLayout()
                    line.addWidget(radio)
                    ts = window.log.timestamps
                    self.date_from, self.date_to = QDateEdit(), QDateEdit()
                    for edit, value in ((self.date_from, ts[0]), (self.date_to, ts[-1])):
                        edit.setCalendarPopup(True)
                        edit.setDisplayFormat(qt_date())
                        edit.setDate(QDate(value.year, value.month, value.day))
                        edit.dateChanged.connect(lambda *_: self.range_radios["dates"].setChecked(True))
                    line.addWidget(self.date_from)
                    line.addWidget(QLabel("to"))
                    line.addWidget(self.date_to)
                    line.addStretch(1)
                    box.addLayout(line)
                else:
                    box.addWidget(radio)
            has_sel = bool(window.chart_tab.canvas.selection)
            self.range_radios["selection"].setEnabled(has_sel)
            key = chart_range or s.pdf_chart_range
            key = key if key in CHART_RANGES else "all"
            if key == "selection" and not has_sel:
                key = "all"
            self.range_radios[key].setChecked(True)
            grid.addLayout(box, row, 1)
            row += 1
            dpl = int(s.days_per_line)
            self.rows_label = QLabel(
                f"Rows per page: {chart_rows_per_page(s, dpl)} at {dpl} days per line "
                f"(Settings \u2192 PDF export)")
            self.rows_label.setToolTip(
                "Set by Settings \u2192 PDF export: rows per page at 2 days per line, and how much "
                "thinner rows get with more days per line (with a thinnest row).")
            grid.addWidget(self.rows_label, row, 0, 1, 2)
            row += 1
            self.prediction = QCheckBox("Include the prediction when the rows reach the log's end")
            self.prediction.setToolTip(
                "The predicted days past the log's end (Chart side panel: Prediction / Trend "
                "line) are added after the last logged row.")
            self.prediction.setChecked(bool(s.pdf_chart_prediction))
            grid.addWidget(self.prediction, row, 0, 1, 2)
            row += 1
            self.stats = QCheckBox("Add a statistics page at the end")
            self.stats.setToolTip(
                "The side panel's statistics (all data, the exported rows, the selection), "
                "the trend line / prediction method with its settings and back-tests, and the "
                "analysis settings.")
            self.stats.setChecked(bool(s.pdf_chart_stats))
            grid.addWidget(self.stats, row, 0, 1, 2)
            row += 1
            self.moon = QCheckBox("Show moon phases on the chart")
            self.moon.setToolTip(
                "Moon phase markers, sized to the rows. The same setting as Settings \u2192 "
                "Chart \u2192 Moon phases \u2192 Show (and the Chart side panel's box): "
                "changing it here changes it there too.")
            self.moon.setChecked(bool(s.chart_moon))
            self.moon.toggled.connect(window.chart_tab.moon_check.setChecked)
            grid.addWidget(self.moon, row, 0, 1, 2)
            row += 1
            self.mark_sel = QCheckBox("Mark the chart selection")
            self.mark_sel.setToolTip(
                "Draw the chart's selection on the pages as on screen (selection colors). The "
                "statistics page has a Selection column whenever there is a selection.")
            self.mark_sel.setEnabled(has_sel)
            self.mark_sel.setChecked(has_sel and bool(s.pdf_chart_mark_selection))
            grid.addWidget(self.mark_sel, row, 0, 1, 2)
            row += 1
            self.one_page = QCheckBox("Fit all rows on one page")
            self.one_page.setChecked(bool(s.pdf_chart_one_page))
            self.one_page.toggled.connect(lambda on: self.rows_label.setEnabled(not on))
            self.rows_label.setEnabled(not self.one_page.isChecked())
            grid.addWidget(self.one_page, row, 0, 1, 2)
            row += 1
            layout.addWidget(italic_note(
                "Days per line, Non-24 normalization and the overlays (trend line, prediction, "
                "marks, sleep and shift column) are as on the chart."))
        else:
            self.plot_spins = {}
            for key, title, tip in (
                    ("pdf_plots_rows", "Plots per page: rows",
                     "Rows of plots on a page (1-3)."),
                    ("pdf_plots_cols", "Plots per page: columns",
                     "Columns of plots on a page (1-3). 1 x 1 = one large plot per page.")):
                spin = SliderSpinBox()
                spin.setRange(1, PLOTS_PER_PAGE_MAX)
                spin.setValue(int(getattr(s, key)))
                spin.setToolTip(tip)
                label = QLabel(title)
                label.setToolTip(tip)
                grid.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False)),
                               row, 0, 1, 2)
                spin.valueChanged.connect(self._sync_pages)
                self.plot_spins[key] = spin
                row += 1
            self.pages_label = QLabel()
            grid.addWidget(self.pages_label, row, 0, 1, 2)
            row += 1
            self._sync_pages()
            layout.addWidget(italic_note(
                "The plots fill the pages in the tab's order. Each keeps its data range, zoom "
                "and log scale."))

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Export...")
        buttons.accepted.connect(self._export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _sync_pages(self, *_):
        n = len(self.window.analysis_tab.cells)
        per = self.plot_spins["pdf_plots_rows"].value() * self.plot_spins["pdf_plots_cols"].value()
        pages = (n + per - 1) // per
        self.pages_label.setText(f"{n} plot{'s' if n != 1 else ''} on {pages} "
                                 f"page{'s' if pages != 1 else ''}")

    def _remember(self):
        s = self.window.settings
        s.pdf_paper = self.paper.currentText()
        s.pdf_print_colors = self.print_colors.isChecked()
        if self.what == "chart":
            s.pdf_chart_landscape = self.landscape.isChecked()
            s.pdf_chart_range = next(k for k, r in self.range_radios.items() if r.isChecked())
            s.pdf_chart_one_page = self.one_page.isChecked()
            s.pdf_chart_prediction = self.prediction.isChecked()
            s.pdf_chart_stats = self.stats.isChecked()
            if self.mark_sel.isEnabled():
                s.pdf_chart_mark_selection = self.mark_sel.isChecked()
        else:
            s.pdf_plots_landscape = self.landscape.isChecked()
            s.pdf_plots_rows = int(self.plot_spins["pdf_plots_rows"].value())
            s.pdf_plots_cols = int(self.plot_spins["pdf_plots_cols"].value())
        s.save_quiet(("pdf_paper", "pdf_print_colors", "pdf_chart_landscape", "pdf_chart_range",
                      "pdf_chart_one_page", "pdf_chart_prediction", "pdf_chart_stats", "pdf_chart_mark_selection", "pdf_plots_landscape",
                      "pdf_plots_rows", "pdf_plots_cols"))

    def default_name(self) -> str:
        log = self.window.log
        stem = Path(log.source_path).stem if log.source_path else "sleeplog"
        if self.what == "chart":  # e.g. "sleeplog_chart 2 days per line.pdf"
            n = int(self.window.settings.days_per_line)
            return f"{stem}_chart {n} day{'s' if n != 1 else ''} per line.pdf"
        return f"{stem}_{'graphs' if self.what == 'plots' else self.what}.pdf"

    def _export(self):
        self._remember()
        start = self.save_tab._start_dir()
        default = str(Path(start) / self.default_name()) if start else self.default_name()
        path, _ = QFileDialog.getSaveFileName(self, self.windowTitle(), default,
                                              "PDF files (*.pdf);;All files (*)")
        if not path:
            return
        if Path(path).suffix.lower() != ".pdf":
            path += ".pdf"
        s = self.window.settings
        self.hide()  # the Import / Export page's progress bar shows under it
        progress = self.save_tab.pdf_progress
        try:
            if self.what == "chart":
                f, t = self.date_from.date(), self.date_to.date()
                pages = export_chart_pdf(
                    self.window, path, s.pdf_paper, s.pdf_chart_landscape, s.pdf_print_colors,
                    s.pdf_chart_range, 0, s.pdf_chart_one_page,
                    date(f.year(), f.month(), f.day()), date(t.year(), t.month(), t.day()),
                    s.pdf_chart_prediction, s.pdf_chart_stats, progress=progress,
                    moon=bool(s.chart_moon),
                    mark_selection=self.mark_sel.isChecked())
            else:
                pages = export_plots_pdf(self.window, path, s.pdf_paper, s.pdf_plots_landscape,
                                         s.pdf_print_colors, s.pdf_plots_rows, s.pdf_plots_cols,
                                         progress=progress)
        except (OSError, ValueError) as e:
            self.save_tab.pdf_progress_done()
            self.show()
            QMessageBox.critical(self, "Export error", str(e))
            return
        self.save_tab.pdf_progress_done()
        text = f"Exported the {self.what} to {path} ({pages} page{'s' if pages != 1 else ''})"
        self.save_tab.log_message(text)
        self.accept()
