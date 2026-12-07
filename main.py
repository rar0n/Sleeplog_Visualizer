"""
Sleeplog Visualizer: entry point. Creates the QApplication, installs the
app-wide event filters (wheel guard, tooltip wrapping), applies the theme
palette before any widget is built, then shows the main window.
See docs/File-structure.txt for what each file does.
"""
from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from custom_widgets import install_spinbox_wheel_guard, install_wrapped_tooltips
from main_window import MainWindow
from settings_manager import AppSettings
from themes import apply_ui_theme, resolve_theme


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    install_spinbox_wheel_guard()
    install_wrapped_tooltips()
    settings = AppSettings.load()
    # Palette first: anything styled at build time reads it.
    apply_ui_theme(app, resolve_theme(settings.theme, settings.color_overrides()),
                   int(settings.look_value("disabled_fade_pct")))
    win = MainWindow(settings)
    win.show_as_saved()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
