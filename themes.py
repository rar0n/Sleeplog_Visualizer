"""
Application themes: built-in colors per theme, the per-theme overrides the
user sets in Settings, and applying the result (Qt palette, app stylesheet).

A theme is a named set of colors in groups:

  - "ui":    the GUI (Qt palette roles, plus group borders and notes)
  - "chart": the actogram chart (bars, grid, text, selection, trend line...)
  - "plot":  analysis plots (histograms, scatter plots)

A color is named "group.key" (e.g. "chart.asleep"). Built-in values live in
BUILTIN_THEMES; the theme list (and the Settings tab's Theme radio buttons)
come from its keys, so adding a theme is adding one entry. The user's
per-theme overrides are stored in each theme's look in the settings
(settings_manager: themes[<name>]["colors"] = {"chart.asleep": "#123456"})
and layered on top by resolve_theme(). Reload Defaults puts back the shipped
overrides of default_settings.json (usually none).

Checklist for a new color key (otherwise it is missing in a theme, or never
shows up in Settings):
  1. a value in EVERY theme in BUILTIN_THEMES;
  2. a row in COLOR_TABLES (label, Fg key, Bg key, tooltip), which builds the
     Settings color tables; in_use=False hides it until its feature exists;
  3. read it from MainWindow.theme where it is drawn, and make sure
     MainWindow.apply_theme() repaints that place.
Non-color look values (opacity, line width) are per-theme too, but live in
settings_manager.BUILTIN_LOOK.

Disabled controls: the palette's Disabled group is derived, not stored --
each Fg/Bg color is faded toward the window background by the theme's
"Disabled fade" (look["disabled_fade_pct"]), see apply_ui_theme().
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication, QToolTip

from constants import NOTE_OBJECT_NAME

DEFAULT_THEME = "Dark"

BUILTIN_THEMES: dict[str, dict[str, dict[str, str]]] = {
    "Dark": {
        "ui": {
            "window": "#2b2b2b",
            "window_text": "#dcdcdc",
            "base": "#1e1e1e",
            "alternate_base": "#262626",
            "text": "#dcdcdc",
            "button": "#353535",
            "button_text": "#dcdcdc",
            "save_button": "#353535",
            "save_button_text": "#dcdcdc",
            "load_button": "#353535",
            "load_button_text": "#dcdcdc",
            "defaults_button": "#353535",
            "defaults_button_text": "#dcdcdc",
            "highlight": "#3d6fb4",
            "highlighted_text": "#ffffff",
            "tooltip_base": "#353535",
            "tooltip_text": "#dcdcdc",
            "link": "#6ea8ff",
            "sunday_text": "#ff5a5a",
            "today_text": "#ff9933",
            "window_pct_text": "#000000",
            "placeholder_text": "#808080",
            "note_text": "#909090",
            "group_border": "#4a4a4a",
            "mid": "#444444",
            "dark": "#1a1a1a",
            "light": "#505050",
            "scrollbar_groove": "#1A1A1A",
            "scrollbar_handle": "#E8E8E8",
            "scrollbar_marker": "#6F90FF",
        },
        "chart": {
            "background": "#181818",
            "asleep": "#1a1a1a",
            "awake": "#b0b0b0",
            "unlogged": "#640000",
            "unpredicted": "#3a1c1c",
            "dst_label": "#ff7878",
            "dst_tint": "#ffb000",
            "grid_minor": "#464646",
            "grid_major": "#969696",
            "text": "#969696",
            "crosshair": "#ffcc55",
            "crosshair_label_text": "#ffcc55",
            "crosshair_label_bg": "#000000",
            "crosshair_label_n24": "#7fd4ff",
            "selection": "#3060ff",
            "selection_edge": "#6f90ff",
            "trend_line": "#ff9a3c",
            "backtest_line": "#c77dff",
            "marked": "#e05050",
            "stats_text": "#dcdcdc",
            "stats_total": "#ff9933",
            "stats_sleep": "#8fa8ec",
            "stats_nap": "#b99be6",
            "stats_wake": "#e0c070",
            "stats_brief": "#e88aae",
            "stats_cycle": "#7fd18d",
            "stats_window": "#7fd4c8",
            "prediction": "#3f6f4a",
            "window_awake": "#3fbf5f",
            "window_part": "#e0b030",
            "window_asleep": "#d04040",
            "moon": "#f2e6a6",
        },
        "plot": {
            "background": "#181818",
            "text": "#969696",
            "grid": "#464646",
            "sleep": "#5b7fd6",
            "wake": "#d6a75b",
            "ma_sleep": "#c9d6f5",
            "ma_wake": "#f5e2bd",
            "n24": "#6cc27a",
            "ma_n24": "#c4f0cb",
            "moon": "#e8dc9a",
            "periodogram": "#8fb4ff",
            "breakeven": "#6cc27a",
            "phase_guide": "#8a8a8a",
            "pressure": "#e0e0e0",
            "threshold": "#d65b8a",
            "nap": "#a07ad6",
            "ma_nap": "#ddccf5",
            "brief": "#d65b8a",
            "ma_brief": "#f5c4d6",
            "sq": "#4fc3c8",
            "ma_sq": "#bdeff1",
            "dq": "#e0904f",
            "ma_dq": "#f7d3b5",
            "hover": "#ffffff",
            "hover_info_text": "#e6e6e6",
            "hover_info_bg": "#000000",
            "crosshair": "#ffcc55",
            "asleep": "#4fb39a",
            "stair_short": "#e06464",
            "stair_mid": "#a8a8a8",
            "stair_long": "#6fa3b0",
            "stair_midnight": "#3a3a3a",
        },
    },
    "Light": {
        "ui": {
            "window": "#efefef",
            "window_text": "#1e1e1e",
            "base": "#ffffff",
            "alternate_base": "#f5f5f5",
            "text": "#1e1e1e",
            "button": "#e4e4e4",
            "button_text": "#1e1e1e",
            "save_button": "#e4e4e4",
            "save_button_text": "#1e1e1e",
            "load_button": "#e4e4e4",
            "load_button_text": "#1e1e1e",
            "defaults_button": "#e4e4e4",
            "defaults_button_text": "#1e1e1e",
            "highlight": "#3d7bd9",
            "highlighted_text": "#ffffff",
            "tooltip_base": "#ffffdc",
            "tooltip_text": "#1e1e1e",
            "link": "#1a5fb4",
            "sunday_text": "#d0201c",
            "today_text": "#e07000",
            "window_pct_text": "#000000",
            "placeholder_text": "#8a8a8a",
            "note_text": "#707070",
            "group_border": "#c4c4c4",
            "mid": "#b8b8b8",
            "dark": "#a0a0a0",
            "light": "#ffffff",
            "scrollbar_groove": "#D8D8D8",
            "scrollbar_handle": "#7A7A7A",
            "scrollbar_marker": "#1A3FBF",
        },
        "chart": {
            "background": "#ffffff",
            "asleep": "#202020",
            "awake": "#d0d0d0",
            "unlogged": "#e8a0a0",
            "unpredicted": "#f2d4d4",
            "dst_label": "#c02020",
            "dst_tint": "#ff9000",
            "grid_minor": "#d8d8d8",
            "grid_major": "#808080",
            "text": "#404040",
            "crosshair": "#d07000",
            "crosshair_label_text": "#8a4a00",
            "crosshair_label_bg": "#ffffff",
            "crosshair_label_n24": "#00608a",
            "selection": "#3060ff",
            "selection_edge": "#1a3fbf",
            "trend_line": "#d05a00",
            "backtest_line": "#7b2cbf",
            "marked": "#ff6b6b",
            "stats_text": "#1e1e1e",
            "stats_total": "#e07000",
            "stats_sleep": "#2f52a8",
            "stats_nap": "#6a3fa8",
            "stats_wake": "#8a6000",
            "stats_brief": "#a8355f",
            "stats_cycle": "#237a3b",
            "stats_window": "#16857a",
            "prediction": "#9fd0a8",
            "window_awake": "#2e9e4a",
            "window_part": "#d09000",
            "window_asleep": "#c03030",
            "moon": "#c9a400",
        },
        "plot": {
            "background": "#ffffff",
            "text": "#404040",
            "grid": "#d8d8d8",
            "sleep": "#3a5fb8",
            "wake": "#c08020",
            "ma_sleep": "#132a66",
            "ma_wake": "#6a4208",
            "n24": "#2e8b46",
            "ma_n24": "#1d5e2e",
            "moon": "#8a7400",
            "periodogram": "#1f4fa8",
            "breakeven": "#2e8b45",
            "phase_guide": "#9a9a9a",
            "pressure": "#202020",
            "threshold": "#b0306a",
            "nap": "#7a4fb8",
            "ma_nap": "#4a2a7a",
            "brief": "#b8406e",
            "ma_brief": "#6e1f3f",
            "sq": "#1f8f95",
            "ma_sq": "#0d5257",
            "dq": "#c0651e",
            "ma_dq": "#6e3608",
            "hover": "#000000",
            "hover_info_text": "#1e1e1e",
            "hover_info_bg": "#ffffff",
            "crosshair": "#d07000",
            "asleep": "#2f8f78",
            "stair_short": "#e06666",
            "stair_mid": "#b7b7b7",
            "stair_long": "#76a5af",
            "stair_midnight": "#cccccc",
        },
    },
}


@dataclass(frozen=True)
class ColorRow:
    """One row of a Settings color table: an item with an Fg and/or a Bg
    color ("group.key", or None for no swatch in that column)."""
    label: str
    fg: str | None
    bg: str | None
    tooltip: str
    in_use: bool = True  # False: the feature isn't built yet; row hidden


# Buttons with colors of their own (Settings -> GUI -> Button colors):
# name -> (label, tooltip). Their colors are "ui.<name>_button" (face) and
# "ui.<name>_button_text"; not in BUILTIN_THEMES: until set, each follows
# Buttons (general) (resolve_theme / builtin_color). Buttons get them with
# color_button().
OWN_BUTTONS: dict[str, tuple[str, str]] = {
    "open_log": ("Open...", "Sleep log tab: Open..."),
    "save_log": ("Save", "Sleep log tab: Save."),
    "save_log_as": ("Save as...", "Sleep log tab: Save as..."),
    "add_row": ("Add Row", "Sleep log tab: Add Row."),
    "delete_rows": ("Delete Selected Rows", "Sleep log tab: Delete Selected Rows."),
    "verify_log": ("Verify log...", "Sleep log tab: Verify log..."),
    "clear_all": ("Clear all", "Sleep log tab: Clear all."),
    "import_sleepmeter": ("Import Sleepmeter FE", "Import / Export: Import Sleepmeter FE (.csv)..."),
    "import_sleeplog": ("Import Sleeplog", "Import / Export: Import Sleeplog (.txt)..."),
    "export_sleepmeter": ("Export Sleepmeter FE", "Import / Export: Export Sleepmeter FE (.csv)..."),
    "export_rows": ("Selected Sleep log rows", "Import / Export: Selected Sleep log rows..."),
    "export_sleeplog": ("Export Sleeplog", "Import / Export: Export Sleeplog (.txt)..."),
    "pdf_chart": ("Chart as PDF", "Import / Export: Chart as PDF..."),
    "pdf_plots": ("Graphs as PDF", "Import / Export: Graphs as PDF..."),
    "chart_pdf": ("Export to PDF (Chart)", "Chart side panel, bottom right: Export to PDF..."),
    "graphs_pdf": ("Export to PDF (Graphs)", "Graphs tab, bottom right: Export to PDF..."),
    "tau_measured": ("Use measured", "Chart side panel: Use measured (day length)."),
    "tau_periodogram": ("Use periodogram peak", "Chart side panel: Use periodogram peak."),
    "clear_selection": ("Clear selection", "Chart side panel: Clear selection."),
    "reset_view": ("Reset view", "Graphs tab: each plot's Reset view."),
    "set_range": ("Auto range", "Graphs tab: each plot's Auto range (fit the y axis once)."),
}

# Drop-down lists with box colors of their own (Settings -> GUI -> Drop-down
# list colors): name -> (label, tooltip); colors "ui.combo_<name>" and
# "ui.combo_<name>_text", following Box until set. color_combo() tags them.
OWN_COMBOS: dict[str, tuple[str, str]] = {
    "plot_type": ("Plot type (every plot)", "Graphs tab: each plot's analysis list."),
    "data_range": ("Data range", "Graphs tab: Data (All / Selection / Last N days)."),
    "planet": ("Planet", "Chart side panel: the planet's day length."),
    "chart_projection": ("Projection method (chart)", "Chart side panel: projection method."),
    "pdf_paper": ("PDF paper", "Chart / Graphs as PDF dialog: Paper."),
    "settings": ("Settings tab (all its lists)", "Settings tab: every drop-down list there."),
}


# Colors that follow another until set (not in BUILTIN_THEMES): ui key ->
# the ui key it follows. The own button colors, and the drop-down lists'.
FOLLOWS: dict[str, str] = {
    **{f"{name}_button": "button" for name in OWN_BUTTONS},
    **{f"{name}_button_text": "button_text" for name in OWN_BUTTONS},
    "combo": "button", "combo_text": "button_text",            # the closed box
    "combo_list": "base", "combo_list_text": "text",           # the open list
    "combo_selected": "highlight", "combo_selected_text": "highlighted_text",
    # (after "combo": resolve_theme fills them in this order)
    **{f"combo_{name}": "combo" for name in OWN_COMBOS},
    **{f"combo_{name}_text": "combo_text" for name in OWN_COMBOS},
}


# Settings color tables: {table title: rows}. Each table is one block in
# the Settings tab (see settings_tab.ColorTable).
COLOR_TABLES: dict[str, list[ColorRow]] = {
    "Buttons": [
        ColorRow("Buttons (general)", "ui.button_text", "ui.button",
                 "Text and face of buttons, combo boxes and tabs. Disabled ones fade toward "
                 "the window background (Disabled fade)."),
        ColorRow("Save Settings", "ui.save_button_text", "ui.save_button",
                 "Text and face of the Settings tab's Save Settings button."),
        ColorRow("Load Settings", "ui.load_button_text", "ui.load_button",
                 "Text and face of the Settings tab's Load Settings button."),
        ColorRow("Reload Defaults", "ui.defaults_button_text", "ui.defaults_button",
                 "Text and face of the Settings tab's Reload Defaults button."),
        *[ColorRow(label, f"ui.{name}_button_text", f"ui.{name}_button",
                   f"Text and face of the {tip} Follows Buttons (general) until set.")
          for name, (label, tip) in OWN_BUTTONS.items()],
    ],
    "Drop-down lists": [
        ColorRow("Box", "ui.combo_text", "ui.combo",
                 "Text and face of the closed drop-down lists. Follows Buttons (general) until "
                 "set."),
        ColorRow("List", "ui.combo_list_text", "ui.combo_list",
                 "Text and background of an open drop-down list. Follows Fields / tables until "
                 "set."),
        ColorRow("Item under the pointer", "ui.combo_selected_text", "ui.combo_selected",
                 "The item under the pointer (or the current one) in an open drop-down list. "
                 "Follows Highlight until set."),
        *[ColorRow(label, f"ui.combo_{name}_text", f"ui.combo_{name}",
                   f"Text and face of the {tip} Follows Box until set.")
          for name, (label, tip) in OWN_COMBOS.items()],
    ],
    "GUI": [
        ColorRow("Window", "ui.window_text", "ui.window",
                 "Text and background of the program window, labels and tabs."),
        ColorRow("Fields / tables", "ui.text", "ui.base",
                 "Text and background of input fields, lists and tables."),
        ColorRow("Table (alternate rows)", None, "ui.alternate_base",
                 "Background of every other row in tables that alternate row colors."),
        ColorRow("Scrollbar", "ui.scrollbar_handle", "ui.scrollbar_groove",
                 "The chart's and the Sleep log's scrollbars: handle (Fg) and track (Bg)."),
        ColorRow("Scrollbar marker", "ui.scrollbar_marker", None,
                 "The ticks in the chart's and the Sleep log's scrollbars that mark the "
                 "selected rows."),
        ColorRow("Highlight", "ui.highlighted_text", "ui.highlight",
                 "Selected text, selected table rows and checked radio buttons."),
        ColorRow("Tooltips", "ui.tooltip_text", "ui.tooltip_base",
                 "Text and background of tooltips."),
        ColorRow("Notes", "ui.note_text", None,
                 "The italic explanations under blocks, like this table's own."),
        ColorRow("Group border", "ui.group_border", None,
                 "The frame around sections and blocks."),
        ColorRow("Placeholder text", "ui.placeholder_text", None,
                 "Hint text shown in empty input fields."),
        ColorRow("Link", "ui.link", None, "Links in text."),
        ColorRow("Sundays (dates)", "ui.sunday_text", None,
                 "The chart's row dates on Sundays (rows starting on a Sunday)."),
        ColorRow("Today (date)", "ui.today_text", None,
                 "The chart's row date of today's row (always labelled)."),
        ColorRow("Awake window chances", "ui.window_pct_text", None,
                 "The chance of being fully awake written in the chart's awake window on "
                 "predicted days."),
        ColorRow("Bevel (light)", None, "ui.light", "Light edge of 3D-looking frames."),
        ColorRow("Bevel (mid)", None, "ui.mid", "Middle shade of 3D-looking frames and lines."),
        ColorRow("Bevel (dark)", None, "ui.dark", "Dark edge (shadow) of 3D-looking frames."),
    ],
    "Chart": [
        ColorRow("Chart area", "chart.text", "chart.background",
                 "Dates, hour labels, title, and the chart's background."),
        ColorRow("Asleep", None, "chart.asleep", "Blocks where you were asleep."),
        ColorRow("Awake", None, "chart.awake", "Blocks where you were awake."),
        ColorRow("Unlogged", None, "chart.unlogged", "Time before or between logged entries."),
        ColorRow("Unlogged and unpredicted", None, "chart.unpredicted",
                 "Past the end of the prediction (rows past the log's end go on to it): neither "
                 "logged nor predicted. Before the prediction's end it is Unlogged."),
        ColorRow("Grid (major)", "chart.grid_major", None, "Day borders and the chart frame."),
        ColorRow("Grid (minor)", "chart.grid_minor", None, "The 6-hour lines."),
        ColorRow("DST change", "chart.dst_label", None,
                 "The dashed marker and \"+1h\" / \"\u22121h\" where local time changes to or "
                 "from summer time (daylight saving)."),
        ColorRow("DST tint", None, "chart.dst_tint",
                 "Faint tint over the parts of the chart where local time is summer time. Its "
                 "strength is the DST tint opacity setting."),
        ColorRow("Crosshair", "chart.crosshair", None, "The hover line."),
        ColorRow("Crosshair label", "chart.crosshair_label_text", "chart.crosshair_label_bg",
                 "The time label above the hover line: text (Fg) and background (Bg). The "
                 "background's translucency is the Crosshair label opacity setting."),
        ColorRow("Crosshair label (Non-24)", "chart.crosshair_label_n24", None,
                 "The Non-24 time in the crosshair label, shown on the normalized chart "
                 "(hours since the hovered day's start). It shares the label's background."),
        ColorRow("Selection", "chart.selection_edge", "chart.selection",
                 "Selection marker: edge (Fg) and fill (Bg). The fill's translucency is "
                 "the Selection opacity setting."),
        ColorRow("Trend line", "chart.trend_line", None,
                 "The trend line through the main sleeps' onsets (Chart tab side panel)."),
        ColorRow("Back-test line", "chart.backtest_line", None,
                 "The back-test line: the projection as it stood before the back-tested "
                 "onsets (Chart tab side panel)."),
        ColorRow("Marked sleeps", "chart.marked", None,
                 "Hatching over sleeps marked in the Sleep log: / Alarm, \\ Delayed, x both."),
        ColorRow("Statistics text", "chart.stats_text", None,
                 "Text in the Chart tab's Statistics panel."),
        ColorRow("Statistics totals", "chart.stats_total", None,
                 "The last totals row of the Statistics panel, Total sleep + awake."),
        ColorRow("Statistics sleep", "chart.stats_sleep", None,
                 "Sleep rows of the Statistics panel."),
        ColorRow("Statistics naps", "chart.stats_nap", None,
                 "Nap rows of the Statistics panel."),
        ColorRow("Statistics wake", "chart.stats_wake", None,
                 "Wake rows of the Statistics panel."),
        ColorRow("Statistics short wakes", "chart.stats_brief", None,
                 "Short wake rows of the Statistics panel."),
        ColorRow("Statistics cycle", "chart.stats_cycle", None,
                 "Cycle: mean, Day length (τ) and Periodogram peak in the Statistics panel."),
        ColorRow("Statistics awake window", "chart.stats_window", None,
                 "Window: rows of the Statistics panel (with the chart's Awake window on)."),
        ColorRow("Moon phases", "chart.moon", None,
                 "Moon phase markers (Chart tab side panel → Overlays): outline and lit part."),
        ColorRow("Prediction", None, "chart.prediction",
                 "Predicted sleep blocks past the log's end. Their translucency is the "
                 "Prediction opacity setting."),
        ColorRow("Awake window", "chart.window_awake", "chart.window_part",
                 "Awake window tint: days awake (Fg) and partly awake (Bg). Its strength is "
                 "the Awake window opacity setting."),
        ColorRow("Awake window (asleep)", None, "chart.window_asleep",
                 "Awake window tint on days asleep the whole window."),
    ],
    "Plots": [
        ColorRow("Plot area", "plot.text", "plot.background",
                 "Labels and background of analysis plots."),
        ColorRow("Plot grid", "plot.grid", None, "Grid lines and frame of analysis plots."),
        ColorRow("Sleep", None, "plot.sleep", "Bars and points for sleep."),
        ColorRow("Wake", None, "plot.wake", "Bars and points for wake."),
        ColorRow("Moving average (sleep)", "plot.ma_sleep", None,
                 "The moving average line through the sleep points of Length over dates."),
        ColorRow("Moving average (wake)", "plot.ma_wake", None,
                 "The moving average line through the wake points of Length over dates."),
        ColorRow("Naps", None, "plot.nap",
                 "Bars and points for naps (when Ignore naps is on)."),
        ColorRow("Moving average (naps)", "plot.ma_nap", None,
                 "The moving average line through the nap points of Length over dates."),
        ColorRow("Time asleep", None, "plot.asleep",
                 "Time of day rose / circle: Time asleep (days asleep at each time of day)."),
        ColorRow("Short wakes", None, "plot.brief",
                 "Bars and points for short wakes (when Ignore short wakes is on)."),
        ColorRow("Moving average (short wakes)", "plot.ma_brief", None,
                 "The moving average line through the short wake points of Length over dates."),
        ColorRow("Sleep quality", None, "plot.sq",
                 "Points for sleep quality ratings (the Quality plots)."),
        ColorRow("Trend line (sleep quality)", "plot.ma_sq", None,
                 "The trend line through the sleep quality points of the Quality plots."),
        ColorRow("Dream quality", None, "plot.dq",
                 "Points for dream quality ratings (the dreams' mood; the Quality plots)."),
        ColorRow("Trend line (dream quality)", "plot.ma_dq", None,
                 "The trend line through the dream quality points of the Quality plots."),
        ColorRow("Moon", "plot.moon", None,
                 "The moon phase wave on Length over dates (Moon checkbox)."),
        ColorRow("Non-24 day length", None, "plot.n24",
                 "Points and bars for the Non-24 day length (one main sleep's onset to the "
                 "next)."),
        ColorRow("Moving average (Non-24)", "plot.ma_n24", None,
                 "The moving average line through the Non-24 day length points of Length "
                 "over dates: the day length over time."),
        ColorRow("Periodogram", "plot.periodogram", None,
                 "The periodogram's power curve."),
        ColorRow("Breakeven line", "plot.breakeven", "plot.phase_guide", None,
                 "Circadian plot: where hours awake + sleep length = the day length."),
        ColorRow("Phase shift guides", "plot.phase_guide", None,
                 "Phase shift plot: the faint guide lines of equal length."),
        ColorRow("Sleep pressure", "plot.pressure", None,
                 "Two-process model plot: the sleep pressure curve."),
        ColorRow("Model thresholds", "plot.threshold", None,
                 "Two-process model plot: the thresholds where sleep starts (upper) and "
                 "ends (lower)."),
        ColorRow("Hover", None, "plot.hover",
                 "Histogram bars under the pointer are tinted toward this color, by the "
                 "Hover tint setting."),
        ColorRow("Hover info", "plot.hover_info_text", "plot.hover_info_bg",
                 "The hovered bar's info box (top center of histograms): text (Fg) and "
                 "background (Bg). The background's translucency is the Background opacity "
                 "setting (Plot legends and hover info)."),
        ColorRow("Crosshair", "plot.crosshair", None,
                 "The Graphs tab's crosshair (Crosshair checkbox): the line at the pointer and "
                 "the lines from it to the y axis where it crosses trend and average lines."),
    ],
}


# Colors set in their own Settings blocks (next to the controls they go
# with) instead of in a color table; a table row whose colors are all here
# is left out of its table.
INLINE_COLORS = {
    "ui.scrollbar_handle", "ui.scrollbar_groove", "ui.scrollbar_marker",
    "chart.selection_edge", "chart.selection", "chart.crosshair", "chart.crosshair_label_text",
    "chart.crosshair_label_bg", "chart.crosshair_label_n24", "chart.dst_label", "chart.dst_tint",
    "chart.trend_line", "chart.backtest_line", "chart.prediction", "chart.moon", "chart.marked",
    "chart.window_awake", "chart.window_part", "chart.window_asleep",
    "chart.stats_text", "chart.stats_total", "chart.stats_sleep", "chart.stats_nap",
    "chart.stats_wake", "chart.stats_brief", "chart.stats_cycle", "chart.stats_window",
    "plot.text", "plot.background", "plot.grid", "plot.ma_sleep", "plot.ma_nap", "plot.ma_wake",
    "plot.ma_brief", "plot.ma_n24", "plot.moon", "plot.periodogram", "plot.breakeven", "plot.pressure", "plot.threshold", "plot.hover", "plot.hover_info_text",
    "plot.hover_info_bg", "plot.crosshair",
    "plot.asleep", "plot.stair_short", "plot.stair_mid", "plot.stair_long", "plot.stair_midnight",
}


def theme_names() -> list[str]:
    return list(BUILTIN_THEMES.keys())


def builtin_color(name: str, dotted: str) -> str | None:
    group, _, key = dotted.partition(".")
    theme = BUILTIN_THEMES.get(name) or BUILTIN_THEMES[DEFAULT_THEME]
    if group == "ui" and key in FOLLOWS:
        key = FOLLOWS[key]
    return theme.get(group, {}).get(key)


def resolve_theme(name: str, overrides: dict[str, dict[str, str]] | None = None) -> dict[str, dict[str, str]]:
    """Return the built-in theme `name` (falling back to the default) with
    any per-theme overrides ("group.key": "#rrggbb") applied. Unknown keys
    (e.g. from an older settings file) are ignored."""
    theme = deepcopy(BUILTIN_THEMES.get(name) or BUILTIN_THEMES[DEFAULT_THEME])
    mine = (overrides or {}).get(name) or {}
    for dotted, value in mine.items():
        group, _, key = dotted.partition(".")
        if group in theme and key in theme[group] and QColor(value).isValid():
            theme[group][key] = value
    ui = theme["ui"]
    for key, general in FOLLOWS.items():  # set, or as the one it follows (overridden)
        value = mine.get(f"ui.{key}")
        ui[key] = value if value and QColor(value).isValid() else ui[general]
    return theme


def fade(color: str | QColor, toward: str | QColor, amount: float) -> QColor:
    """Linear blend of `color` toward `toward` (0 = unchanged, 1 = `toward`)."""
    a, b = QColor(color), QColor(toward)
    t = min(max(amount, 0.0), 1.0)
    return QColor(
        round(a.red() + (b.red() - a.red()) * t),
        round(a.green() + (b.green() - a.green()) * t),
        round(a.blue() + (b.blue() - a.blue()) * t),
    )


_ROLE_MAP = {
    "window": QPalette.Window,
    "window_text": QPalette.WindowText,
    "base": QPalette.Base,
    "alternate_base": QPalette.AlternateBase,
    "text": QPalette.Text,
    "button": QPalette.Button,
    "button_text": QPalette.ButtonText,
    "highlight": QPalette.Highlight,
    "highlighted_text": QPalette.HighlightedText,
    "tooltip_base": QPalette.ToolTipBase,
    "tooltip_text": QPalette.ToolTipText,
    "link": QPalette.Link,
    "placeholder_text": QPalette.PlaceholderText,
    "mid": QPalette.Mid,
    "dark": QPalette.Dark,
    "light": QPalette.Light,
}

# Roles faded toward the window background when disabled. Window itself
# (the target) and the bevel shades stay as they are.
_DISABLED_FADED = (
    QPalette.WindowText, QPalette.Text, QPalette.ButtonText, QPalette.Button,
    QPalette.Base, QPalette.AlternateBase, QPalette.Highlight,
    QPalette.HighlightedText, QPalette.PlaceholderText, QPalette.Link,
)

# The current disabled fade (0..1), for widgets that paint their own
# disabled look (custom_widgets' sliders, the color swatches).
_disabled_fade = 0.5


def disabled_fade() -> float:
    return _disabled_fade


def apply_ui_theme(app: QApplication, theme: dict[str, dict[str, str]], disabled_fade_pct: int = 50):
    """Apply the theme's GUI colors to the whole application: the palette
    (with a Disabled group faded `disabled_fade_pct` % toward the window
    background) and a small app stylesheet for group borders and notes.
    Expects the Fusion style (set once in main.py), which honours QPalette
    fully on every platform; native styles, the Windows ones especially,
    ignore parts of it."""
    global _disabled_fade
    _disabled_fade = min(max(disabled_fade_pct, 0), 100) / 100.0
    ui = theme["ui"]
    pal = QPalette()
    for key, role in _ROLE_MAP.items():
        if key in ui:
            pal.setColor(QPalette.All, role, QColor(ui[key]))
    window = ui["window"]
    for role in _DISABLED_FADED:
        pal.setColor(QPalette.Disabled, role, fade(pal.color(QPalette.Active, role), window, _disabled_fade))
    app.setPalette(pal)
    QToolTip.setPalette(pal)
    # Drop-down lists: their own palette (box = Button roles, open list =
    # Base / Text, item under the pointer = Highlight).
    combo = QPalette(pal)
    for role, key in ((QPalette.Button, "combo"), (QPalette.ButtonText, "combo_text"),
                      (QPalette.Base, "combo_list"), (QPalette.Text, "combo_list_text"),
                      (QPalette.Window, "combo_list"), (QPalette.WindowText, "combo_list_text"),
                      (QPalette.Highlight, "combo_selected"),
                      (QPalette.HighlightedText, "combo_selected_text")):
        color = QColor(ui[key])
        combo.setColor(QPalette.Active, role, color)
        combo.setColor(QPalette.Inactive, role, color)
        combo.setColor(QPalette.Disabled, role, fade(color, window, _disabled_fade))
    app.setPalette(combo, "QComboBox")
    app.setPalette(combo, "QComboBoxPrivateContainer")
    app.setPalette(combo, "QComboBoxListView")
    # Group frames and italic notes (settings_page.italic_note sets the
    # object name). In the app stylesheet, so a theme change restyles
    # every one at once.
    sheet = (
        f"QGroupBox {{ border: 1px solid {ui['group_border']}; border-radius: 4px; "
        f"margin-top: 0px; padding-top: 2px; }}\n"
        f"QLabel#{NOTE_OBJECT_NAME} {{ color: {ui['note_text']}; font-style: italic; }}\n"
        f"QLabel#{NOTE_OBJECT_NAME}:disabled {{ color: {fade(ui['note_text'], window, _disabled_fade).name()}; }}\n"
        # Every tooltip in the tooltip colors, also over widgets with a
        # palette of their own (buttons, plots).
        f"QToolTip {{ color: {ui['tooltip_text']}; background-color: {ui['tooltip_base']}; "
        f"border: 1px solid {ui['group_border']}; }}\n"
        # The open drop-down lists (the palette alone doesn't reach Fusion's
        # popup items).
        f"QComboBox QAbstractItemView {{ color: {ui['combo_list_text']}; "
        f"background-color: {ui['combo_list']}; "
        f"selection-color: {ui['combo_selected_text']}; "
        f"selection-background-color: {ui['combo_selected']}; }}\n"
    )
    # Only when it changed: setting the app stylesheet re-polishes every
    # widget (about 2 s with a long log at startup, where main.py has
    # already set the same sheet before the window was built).
    if app.styleSheet() != sheet:
        app.setStyleSheet(sheet)


def color_button(button, name: str, ui: dict[str, str] | None = None):
    """Give `button` its own colors "ui.<name>_button(_text)" (OWN_BUTTONS,
    or "save" etc. for the Settings tab's): tagged for MainWindow's
    apply_button_colors, colored at once when `ui` (the theme's ui group)
    is given."""
    button.setProperty("sl_button_colors", name)
    if ui is not None:
        button.setPalette(button_palette(ui, f"{name}_button_text", f"{name}_button"))


def color_combo(combo, name: str, ui: dict[str, str] | None = None):
    """Give drop-down list `combo` its own box colors "ui.combo_<name>(_text)"
    (OWN_COMBOS): tagged for MainWindow.apply_button_colors, colored at once
    when `ui` is given."""
    combo.setProperty("sl_combo_colors", name)
    if ui is not None:
        combo.setPalette(combo_palette(combo, ui, name))


def combo_palette(combo, ui: dict[str, str], name: str) -> QPalette:
    """The drop-down lists' palette with this one's box colors."""
    pal = QPalette(QApplication.palette(combo))
    window = ui["window"]
    for role, key in ((QPalette.Button, f"combo_{name}"),
                      (QPalette.ButtonText, f"combo_{name}_text")):
        color = QColor(ui[key])
        pal.setColor(QPalette.Active, role, color)
        pal.setColor(QPalette.Inactive, role, color)
        pal.setColor(QPalette.Disabled, role, fade(color, window, _disabled_fade))
    return pal


def button_palette(ui: dict[str, str], fg_key: str, bg_key: str) -> QPalette:
    """The app palette with the Button / ButtonText roles taken from
    ui[bg_key] / ui[fg_key] (disabled: faded like everything else), for a
    button with colors of its own."""
    pal = QPalette(QApplication.instance().palette())
    window = ui["window"]
    for role, key in ((QPalette.Button, bg_key), (QPalette.ButtonText, fg_key)):
        color = QColor(ui[key])
        pal.setColor(QPalette.Active, role, color)
        pal.setColor(QPalette.Inactive, role, color)
        pal.setColor(QPalette.Disabled, role, fade(color, window, _disabled_fade))
    return pal
