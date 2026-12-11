"""
Shared constants: app name/author/version (shown in the window title) and
the Settings page's title levels and spacing (see settings_page.py).
"""

APP_NAME = "Sleeplog Visualizer"
APP_AUTHOR = "raron"
# Date-based: YYYY.MM.DD.N, N counts the pushed batches that day.
APP_VERSION = "2026.12.11.15"
WINDOW_TITLE = f"{APP_NAME}  (C) {APP_AUTHOR} {APP_VERSION}"

# Settings page title levels (see settings_page.titled_block):
# 1 = section, 2 = group (block), 3 = subgroup inside a group.
SECTION_TITLE_PT = 18
GROUP_TITLE_PT = 12
SUBGROUP_TITLE_PT = 10

# Horizontal gap between blocks side by side in a FlowLayout. The width
# grid (settings_page.L2Grid) takes it into account.
BLOCK_GAP = 16

# Explanatory notes under a block are italic and word-wrapped; their
# color is the theme's "ui.note_text" (themes.apply_ui_theme styles them
# by this object name).
NOTE_OBJECT_NAME = "italicNote"

# Color swatch buttons (settings_tab.ColorSwatch), square, in pixels.
SWATCH_PX = 22
