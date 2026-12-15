"""
Sleeplog Visualizer: entry point. Creates the QApplication, installs the
app-wide event filters (wheel guard, tooltip wrapping), applies the theme
palette before any widget is built, then shows the main window.
See docs/File-structure.txt for what each file does.
"""
from __future__ import annotations

import os
import sys

from PySide6.QtWidgets import QApplication

from custom_widgets import install_spinbox_wheel_guard, install_wrapped_tooltips
from custom_widgets import set_busy_hook
from constants import APP_AUTHOR, APP_NAME, APP_VERSION
from main_window import STARTUP_STEPS, MainWindow
from settings_manager import AppSettings
from splash import StartupSplash, startup_colors
from themes import apply_ui_theme, resolve_theme


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    install_spinbox_wheel_guard()
    install_wrapped_tooltips()
    settings = AppSettings.load()
    theme = resolve_theme(settings.theme, settings.color_overrides())
    # Palette first: anything styled at build time reads it.
    apply_ui_theme(app, theme, int(settings.look_value("disabled_fade_pct")))
    # A splash with what is being done while the window is built and the
    # log analyzed and drawn (seconds with a long log and overlays on).
    splash = StartupSplash(APP_NAME, f"(C) {APP_AUTHOR}  {APP_VERSION}", STARTUP_STEPS,
                           startup_colors(theme))
    splash.show_centered()
    set_busy_hook(splash.tick)  # long work inside a step moves the bar, answers Cancel
    win = MainWindow(settings, splash)
    splash.step("Opening window")
    splash.wait_min_visible()
    win.show_as_saved()
    app.processEvents()  # the window's first layout and paint, still under the splash
    splash.step("Laying out the settings")
    win.prepare_settings_page()
    win.end_startup()
    splash.finish()
    code = app.exec()
    # Leave at once: everything worth keeping was saved in closeEvent. A
    # normal exit waits (atexit) for the back-test process pool's helper
    # threads, which could hang forever once its worker was terminated
    # mid-job (Ragnar: window gone, program still running until Ctrl+C).
    if "multiprocessing.util" in sys.modules:
        # Free the pool's semaphores and queues now (os._exit skips that;
        # the resource tracker then warned about "leaked semaphore objects"
        # after the shell prompt was back). In a daemon thread with a time
        # limit, so this can never hang the exit either.
        import threading
        import multiprocessing.util as mp_util
        done = threading.Thread(target=mp_util._run_finalizers, daemon=True)
        done.start()
        done.join(2.0)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


if __name__ == "__main__":
    main()
