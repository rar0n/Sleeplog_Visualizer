"""
Application themes.

A theme is a named set of colors in two groups:

  - "ui":    colors for Qt's palette (window background, text, buttons, ...)
  - "chart": colors for the actogram chart (bars, grid, text, ...)

Built-in themes live in BUILTIN_THEMES; the theme list (and the Settings
tab's Theme radio buttons) come from its keys, so adding a theme is adding
one entry. Per-theme color overrides are stored in each theme's look in the
settings (settings_manager: themes[<name>]["colors"] = {"chart.asleep":
"#123456", ...}) and layered on top of the built-in values by
`resolve_theme()`. Nothing edits those overrides yet; the structure is here
so color settings can be added per theme later.
"""

from __future__ import annotations

from copy import deepcopy

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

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
            "highlight": "#3d6fb4",
            "highlighted_text": "#ffffff",
            "tooltip_base": "#353535",
            "tooltip_text": "#dcdcdc",
            "link": "#6ea8ff",
            "placeholder_text": "#808080",
            "disabled_text": "#7a7a7a",
            "mid": "#444444",
            "dark": "#1a1a1a",
            "light": "#505050",
        },
        "chart": {
            "background": "#181818",
            "asleep": "#1a1a1a",
            "awake": "#b0b0b0",
            "unlogged": "#640000",
            "dst_label": "#ff7878",
            "grid_minor": "#464646",
            "grid_major": "#969696",
            "text": "#969696",
            "crosshair": "#ffcc55",
            "selection": "#3060ff",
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
            "highlight": "#3d7bd9",
            "highlighted_text": "#ffffff",
            "tooltip_base": "#ffffdc",
            "tooltip_text": "#1e1e1e",
            "link": "#1a5fb4",
            "placeholder_text": "#8a8a8a",
            "disabled_text": "#9a9a9a",
            "mid": "#b8b8b8",
            "dark": "#a0a0a0",
            "light": "#ffffff",
        },
        "chart": {
            "background": "#ffffff",
            "asleep": "#202020",
            "awake": "#d0d0d0",
            "unlogged": "#e8a0a0",
            "dst_label": "#c02020",
            "grid_minor": "#d8d8d8",
            "grid_major": "#808080",
            "text": "#404040",
            "crosshair": "#d07000",
            "selection": "#3060ff",
        },
    },
}


def theme_names() -> list[str]:
    return list(BUILTIN_THEMES.keys())


def resolve_theme(name: str, overrides: dict[str, dict[str, str]] | None = None) -> dict[str, dict[str, str]]:
    """Return the built-in theme `name` (falling back to the default) with
    any per-theme overrides ("group.key": "#rrggbb") applied."""
    theme = deepcopy(BUILTIN_THEMES.get(name) or BUILTIN_THEMES[DEFAULT_THEME])
    for dotted, value in ((overrides or {}).get(name) or {}).items():
        group, _, key = dotted.partition(".")
        if group in theme and key in theme[group]:
            theme[group][key] = value
    return theme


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


def apply_ui_theme(app: QApplication, theme: dict[str, dict[str, str]]):
    """Apply the theme's UI colors to the whole application. Expects the
    Fusion style (set once in main.py), which honours QPalette fully on every
    platform; native styles, the Windows ones especially, ignore parts of it."""
    ui = theme["ui"]
    pal = QPalette()
    for key, role in _ROLE_MAP.items():
        if key in ui:
            pal.setColor(QPalette.All, role, QColor(ui[key]))
    disabled = QColor(ui.get("disabled_text", ui["text"]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, disabled)
    app.setPalette(pal)
