# Sleeplog Visualizer (Python port)

## Run it
```
python -m venv venv && source venv/bin/activate   # or your preferred venv tool
pip install PySide6 matplotlib pandas tzdata
python main.py
```

## Changes since your first test
- **Performance**: scrolling was freezing the UI for ~1.6s per tick. Root cause was
  `available_timezones()` (scans the whole tzdata package) being called on every single
  timestamp conversion. Now cached — scrolling is ~75ms/frame, no more freezes.
  Also batched chart bar-drawing (was one matplotlib artist per sleep/wake segment,
  now one per color per row) and stopped re-running `tight_layout()` every frame.
- **DST/timezone bug fixed properly**: there are now two separate timezone concepts in
  Settings:
  - **Recording timezone** — what zone you were actually in when you wrote each log line
    (default: `Europe/Oslo`, automatic real DST). Used to correctly interpret your raw
    log and compute true elapsed sleep duration across a DST transition.
  - **Display timezone** — what the chart/table actually show (default: fixed UTC+1, no
    DST) so the chart heading never jumps. You can instead set it to track a real zone's
    DST if you ever want that.
  This fixes both bugs you found: the chart now shows 03:56 (not 04:56) for that entry,
  and the table's Duration column correctly shows 5:26 instead of 6:26 for a sleep that
  spanned the spring-forward transition.
- **Blank-line "sleep cycle" groups preserved on Save**: the parser now records exactly
  which entries had a blank line after them in the source, and Save reproduces that —
  it no longer force-inserts a blank line after every single pair.
- **Notes column + JSON format**: the Data table now has a multi-line Notes column
  (double-click a cell to get a proper multi-line editor). Plaintext `.txt` can't store
  notes, so `.json` is now a supported save/load/import format that keeps everything
  (timestamps, groups, notes). Saving notes to `.txt` will warn you first.

## Known stage-1 limitations (still to come)
- PDF export not yet wired up
- Direct click/drag editing on the chart itself (table editing works now)
- Row height / vertical zoom tuning to match the original's density options

## Chart navigation
- **Scroll wheel** over the chart: move through rows (3 rows per notch).
- **Ctrl + scroll wheel**: zoom — changes "Days per line" (scroll up = fewer days/more zoomed-in, scroll down = more days/zoomed-out). If that direction feels backwards on your hardware, it's a one-line flip in `ChartTab.on_wheel()` in `main.py`.

## This round's changes

### Chart tab
- Row height is now a fixed pixel amount (Settings → Chart → "Default row height"), not a fraction of the window -- resizing the window changes how many rows are visible, not how tall each row looks (verified: 800px window → 27 visible rows, 1400px → 53, both at the same per-row pixel height).
- Zooming out (more days/line) shrinks row height by 1px per extra day, down to a 6px floor. Width is unaffected.
- Row-to-row gap is now ~1px regardless of zoom (computed as a fraction of the current row height rather than a fixed data-unit gap).
- Click a segment: shows type / start / end / duration in a status line under the chart.
- Hover: a full-height crosshair follows the cursor with a date/time readout (24h format). This uses matplotlib's blitting (only two small overlay artists redraw on mouse-move, not the whole chart), so it stays cheap even as your log grows into the thousands of entries.

### Data tab
- Table columns are now: Date asleep, Time asleep, Date awake, Time awake, Duration, Notes. Clicking a date cell opens a calendar date-picker.
- "Add Row" now adds a fully blank row -- nothing is auto-filled. The row is provisional until all four date/time fields are filled in, at which point it's inserted into the log in sorted order.
- Import is more robust: any trailing text after the `yyyy.MM.dd HH:mm` token on a line is now ignored instead of causing a parse error.

## Save / Load, Sleepmeter FE import, Settings overhaul

### Tabs
Chart | Data | Save / Load | Settings. Load, Save and Import & Append moved from the Data tab to the new **Save / Load** tab, which also has a Messages box that logs what each load/import did (and any warnings).

### Sleepmeter FE import
- **Import Sleepmeter FE...** reads the app's .csv export, using the same parsing as `sleeplogconverter.py`: record splitting on lines that start with a quoted date, holes turned into extra wake/re-sleep pairs, newest-first order reversed, timezone offsets ignored.
- Options (remembered in settings): cycle starts at **Sleep time** (default) or **Bedtime** (holes still counted from sleep time), and whether to import **notes** into the Notes column (first pair of each sleep; multi-line notes keep their line breaks).
- Each Sleepmeter record becomes one sleep cycle (blank-line group).
- The converter's ordering checks (bedtime after sleep, duplicates, overlaps, overlapping holes) run on every import and show up under Messages.

### Overlapping data
When data is merged into a non-empty log (Load → Merge, Import & Append, or Sleepmeter import) and some of it overlaps existing entries in time, you choose:
- **Overwrite existing**: remove the overlapping existing sleep/wake pairs and use the imported ones.
- **Skip overlapping**: keep existing pairs and leave out the overlapping imported ones.
- **Cancel**.
Overlap is decided per sleep/wake pair by time span. Non-overlapping data is always added, and the result is sorted by time. Import & Append no longer requires the new data to come after the end of the log.

Load on a non-empty table asks whether to **Replace** it or **Merge** into it.

### Settings
- Settings file is now `sleeplog_settings.json` in the program's folder (an old `settings.json` there is read once if the new file doesn't exist).
- Settings tab is a scrollable page of sections (**Global Settings**, **Time Zones**, **Chart**), each with titled groups. Apply stays pinned below the page.
- Spin boxes, combo boxes and sliders only react to the scroll wheel once clicked/focused; while just hovered, the wheel scrolls the page.
- **Theme** (Global Settings → Appearance): Dark or Light. Applies to the whole UI (Fusion style) and the chart colors. Themes are defined in `themes.py`; per-theme color overrides are already part of the settings format (`theme_color_overrides`), ready for future color settings.

## Settings grid layout, live settings, Save extension (2026.12.05.1)

### Save
- Save adds the extension when you leave it out: the file type chosen in the dialog decides (`.json` by default, "All files" also gets `.json`). If the name with the extension already exists, it asks before replacing it. Before, a name without extension was written as plain text with no extension, and notes were dropped without the warning.
- The dialog pre-selects JSON, or plain text when the current file is a `.txt`.

### Settings tab
- One scrolling page of sections (Global Settings, Time Zones, Chart), each with titled blocks that sit side by side when there is room and stack when there isn't (DirComp's FlowLayout and width grid).
- Changes apply at once. Save Settings writes `sleeplog_settings.json`; Load Settings reads it back (undoing unsaved changes); Reload Defaults resets the active theme's look from `default_settings.json`. A status line under the buttons says what happened.
- Theme is a radio button per theme. Chart row height is per theme; time zones are shared.
- Number settings are a spin box with a slider. The wheel only changes a spin box, combo box or slider after you click it; otherwise it scrolls the page (whole app).
- Closing the program with unsaved settings asks Save / Discard / Cancel. Working state (current file, days per line, Sleepmeter import options) is always kept.

### Save / Load tab
- Sleeplog file and Sleepmeter FE blocks side by side, Messages below.

## 2026.12.07.1: names, Save extension, Sleepmeter time zone

- The **Data** tab is now called **Sleep table**.
- Settings: the **Recording** time zone is now called **Sleep logged timezone**
  (the settings file key is still `recording_tz`, so saved settings keep working).
- **Sleepmeter FE import and time zones**: the file stores a UTC offset with every
  time ("2024-01-31 07:15+01:00"). The import now checks those offsets against the
  Sleep logged timezone. If they all match, Messages just says so. If not, it offers a
  zone that fits every time in the file: a manual offset first (one offset: fixed;
  two offsets one hour apart: the lower one with the EU DST rule), otherwise a named
  zone, preferring the current zone's region. "Use the file's time zone" changes the
  setting live, like an edit on the Settings tab (Save Settings keeps it). If no single
  zone fits (a log with travel), nothing is offered and Messages says so. The ±2 h
  around a DST change count either way, since the repeated hour can't be told apart.
- **Save...** adding the extension: the fix from 2026.12.05.1 is on `main` and works
  (tested headless). Messages now says "(added .json)" when it added one, so it's
  visible.
