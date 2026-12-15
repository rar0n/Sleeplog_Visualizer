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
- Changes apply at once. Save Settings writes `sleeplog_settings.json`; Load Settings reads it back (undoing unsaved changes); Reload Defaults resets the active theme's look from `default_settings.json`. A status line right of the buttons (lower left) says what happened.
- Theme is a radio button per theme. Chart row height is per theme; time zones are shared.
- Number settings are a spin box with a slider. The wheel only changes a spin box, combo box or slider after you click it; otherwise it scrolls the page (whole app).
- Closing the program with unsaved settings asks Save / Discard / Cancel. Working state (current file, days per line, Sleepmeter import options) is always kept.

### Save / Load tab
- Sleeplog file and Sleepmeter FE blocks side by side, Messages below.


## Analysis groundwork (2026.12.07.3)

### Chart tab
- A side panel on the right of the chart, in a splitter: drag the divider to widen or narrow it, or all the way right to hide it. The chart keeps resizing with the window.
- **Statistics** block with an **All** and a **Selection** column: days, number of sleeps, sleep mean/median, sleep per cycle (blank-line groups, naps included), naps and nap mean (when naps are ignored), wake mean/median, cycle length (falling asleep to falling asleep), sleep per 24 h, and the estimated day length (τ). Hover a value for its median, SD and count; hover τ for milliseconds.
- The Selection column follows the current row drag-selection for now; the block selection comes in the next phase.
- Day length estimate: the times you fell asleep (main sleeps), unwrapped across midnight and fitted with a straight line over real time. Gaps in the log don't bias it.

### Analysis tab (new)
- One big plot with a picker: **Duration histogram** (with mean and median lines) and **Time of day histogram** (falling asleep or waking up), 30-minute bins.
- **Show**: Sleep or Wake. **Data**: All, the chart's Selection, or the Last N days.
- Colors from Settings → Analysis → Colors (per theme).

### Settings → Analysis (new)
- **Ignore naps** (on by default) with **Naps: shorter than** (120 min by default). Shared by all themes. Naps are left out of the main-sleep stats, the wake times and τ; time spent napping counts as awake. Per-cycle stats always include naps.
- **Colors**: plot area, grid, sleep and wake bars.

### Other
- The chart now also redraws after a table edit that changes a time without changing the number of entries (it used to keep the old picture until something else changed).


## Block selection, plot grid (2026.12.07.4)

### Selection
- Press inside a sleep or wake block on the chart and drag: the selection runs from the start of the block you pressed in to the end of the block under the cursor, whole blocks only, and is drawn live while dragging. Every row that shows part of it is marked, so the double-plotted copies light up too. It stays visible after you let go.
- A click without dragging selects that one block. Clicking outside the logged data, **Esc** in the chart, or **Clear selection** clears it.
- The label above the chart shows the selected range and how many blocks and sleeps it holds; the Statistics panel's Selection column and the Analysis tab's "Selection" data range follow it.
- Synced with the Data table: a chart selection selects the rows of the pairs it touches; selecting rows in the table (one contiguous range) selects those sleeps and the wakes between them on the chart, and scrolls the chart there.
- Replaces the old row-span drag. The selection is cleared when entries are added or removed, or another log is loaded.
- Fix: the crosshair's time label above the chart could leave stale copies behind (it was drawn outside the area being refreshed).

### Analysis tab grid
- Settings → Analysis → **Plot grid**: rows and columns, 1 to 8 each (shared by all themes).
- Each plot has its own Plot and Sleep/Wake pickers (remembered between sessions); the **Data** range on top is shared. Fonts get smaller in bigger grids.

## Crosshair label (2026.12.07.5)
- The time label above the hover line has a background now, and shows the display time zone's offset at that moment, e.g. `2026-01-07 06:00 UTC+1` (`UTC+2 DST` in summer when the display zone has DST).
- Colors: Settings → Chart → Colors → **Crosshair label** (text Fg, background Bg). The line itself keeps its own **Crosshair** color.
- Settings → Chart → Crosshair → **Crosshair label opacity** (80% by default, per theme; 0% = no background).
- Near the left and right ends the label is aligned so it stays inside the chart.

## DST on the chart (2026.12.07.6)
- The chart's clock stays the **Display** zone (default fixed UTC+1, no DST), so every block keeps its true length, also across DST changes.
- New cues for local time (the **Sleep logged** zone, e.g. Europe/Oslo):
  - a faint **tint** over the parts of the chart where local time is summer time (Settings → Chart → Summer time (DST) → **DST tint opacity**, 12% by default, 0% = off; color: **DST tint** in the chart color table);
  - a dashed **marker with +1h / −1h** where local time changes (color: **DST change**, the former "DST label"). This replaces the old "DST" text, which was tied to the Display zone and so never showed with the default fixed UTC+1.
- Crosshair label (2026.12.07.7): Settings → Chart → Crosshair → **Crosshair label: local clock time** (shared, off by default). Off: the label shows the chart's own clock, matching the hour axis (`2026-07-01 22:00 UTC+1`). On: it shows the moment as the local clock read it, summer time included (`2026-07-01 23:00 UTC+2 DST`), an hour off the axis in summer.

## Scatter plots (2026.12.07.10)
New plot types in the Analysis grid:
- **Length vs. time falling asleep**: the clock time you fell asleep against how long that sleep lasted (Sleep), or how long you had been awake before it (Wake).
- **Length vs. time waking up**: the clock time you woke up against how long that sleep lasted (Sleep), or how long you stayed awake after it (Wake).
- **Length over dates**: each sleep's or wake's length over time, with a 7-day moving average line.
All use main sleeps (naps left out when Ignore naps is on) and follow the Data range.

## Selections, context menus, overlay, moving average (2026.12.07.11)

### Selections
- The chart and the Sleep table each keep their own selection now. The one you made last is the **current selection**: the Statistics panel's Selection column and the Analysis tab's "Selection" range use it.
- To carry a selection over, **right-click**:
  - Chart: *Show selection in Sleep table* (marks the rows and scrolls to them), *... and go there* (also switches tab), *Show selection in Analysis plots* (sets Data to Selection and switches), *Clear selection*.
  - Sleep table: *Show selection in chart* (marks the blocks and scrolls to them), *... and go there*, *Clear selection*.
- Clear selection, Esc in the chart, or clicking outside the logged data clears it everywhere.

### Analysis plots
- **Drag along a plot** to select an x range; the line under the plot then describes what's inside (counts and mean length). A click clears it.
- Right-click a plot: on **Length over dates**, *Show selection in chart* / *Show selection in Sleep table* turn the range into a selection there (from the first selected sleep or wake's start to the last one's end). The other plots don't map to log entries (a duration range picks scattered sleeps), so those items are greyed out there.
- **Show: Sleep + Wake** overlays both on the same axes (histograms share their bins, translucent; a legend tells them apart).

### Settings → Analysis → Moving average (shared)
- **Moving average line** (on by default) and **Moving average: days** (7 by default), used by the Length over dates plots.

## Plot zoom, line styles, histogram overlap (2026.12.07.12)

### In an analysis plot
- **Wheel** zooms around the pointer: over the plot along **x**; to the **left of the y axis**, or with **Ctrl**, along **y** (this turns Auto range off, so it doesn't snap back).
- **Left-drag** selects an x range; on histograms it snaps outward to whole bins. A **click inside** the selection zooms to it; a click outside clears it.
- **Right-drag** pans (x, and y too when Auto range is off). A right-click that moves no more than the **Right-drag tolerance** (Settings → Analysis → Mouse, 2 px by default) opens the menu when the button is released: Show selection in chart / Sleep table (Length over dates only), Zoom to selection, Reset view, Clear plot selection.
- **Reset view** (top right of each plot) shows everything again and turns Auto range back on.
- **Auto range** (under the plot, on by default): y fits what's visible. Off: y stays; **Set range** fits it once.
- **Link x axes** (Analysis tab top bar, same as Settings → Analysis → Plot grid): zooming/panning x in one plot does the same in all plots with the same kind of x axis (dates, time of day, length).
- The view is kept when a plot redraws with new data, and reset when its plot type changes.

### Settings → Analysis (per theme unless noted)
- **Moving average lines**: style (solid, dashed, dotted, dash-dot) and width for Sleep and Wake; colors **Moving average (sleep/wake)** in the Analysis colors table. The chart's trend lines (phase 5) will get their own.
- **Histograms**: **Bin width** (5–120 min, 30 by default); **Sleep + Wake**: *Overlapped, shorter in front* (both heights show even when opaque) or *Side by side*; **Front bar opacity** (100% by default).
- **Scatter points**: **Point size** and **Point opacity**.
- **Mouse** (shared): Right-drag tolerance.

## Plot selections: rectangles, axis drags, linked selections (2026.12.07.13)
- The line under a plot no longer carries the "(click inside to zoom, right-click for more)" hint.
- **Drag below the x axis**: always an x range (as before).
- **Drag left of the y axis**: sets the plot's y view to that range (turns Auto range off).
- **Drag inside a scatter plot with Auto range off**: a 2D rectangle; only points inside both ranges count. A click inside it zooms both axes to it. Histograms keep x ranges snapped to whole bins, since a y range of a bar count doesn't pick anything.
- **Link x axes** now links selections too: an x selection is given to every plot with the same kind of x axis (each histogram snaps it to its own bins). A rectangle passes on only its x range.

## Y range picks, histogram bar info (2026.12.07.14)
- **Drag left of the y axis** now marks a y range (a band across the plot) and keeps it shown. A **click inside the band** (left of the axis or in the plot) zooms y to it and turns Auto range off; a click elsewhere clears it.
- **Histograms: hover a bar** to see its bin and counts (with share of all) in a box at the top center. In *Side by side* mode it describes the half-bar you are on; overlapped bars show both.
- **Click a bar** to select its bin (linked plots get it too, with Link x axes). The selection's box (top right, left of the legend, which now always sits top right on histograms) shows the selected range and counts, for drag selections too. A second click on a selected bar zooms to it. If the hover box would cover the selection box, it moves to the top left.
- **Settings → Analysis → Histograms → Bar info opacity** (per theme, 80%), and the **Bar info** Fg/Bg row in the Analysis colors table.

## Hover tint, split info box colors (2026.12.07.15)
- The bar under the pointer is tinted toward the **Hover** color (Analysis colors table) by **Settings → Analysis → Histograms → Hover tint** (per theme, 40%; 0% turns it off). In *Side by side* mode only the hovered half-bar; overlapped, both bars of the bin.
- The single "Bar info" color row is split into **Hover info** (top center box) and **Selection info** (top right box), each with Fg/Bg; **Bar info opacity** still sets both backgrounds.

## Plots tab, font sizes, saved positions (2026.12.07.16)
- The **Analysis** tab and its Settings section are now called **Plots** (code names such as `analysis_tab.py` stay).
- **Settings → Chart → Rows → Label font size** (per theme, 8 pt = the old size): the chart's date labels; the title, hour labels, DST markers and crosshair label scale with it, and so do the chart's margins.
- **Settings → Plots → Text → Label font size** (per theme, 9 pt = the old size at a 1×1 grid): axis labels; titles, tick labels and the bar info boxes scale with it. Plot margins follow on their own (tight layout). Crowded grids still step everything down a little.
- **x range + y range together**: a click inside both zooms to where they cross (as with a rectangle). A click inside only one zooms to that one; a y-only zoom keeps the x range selected.
- **Settings → Global Settings → Positions → Save chart and Sleep table position** (shared, on by default): on close the chart's top row (by its start time) and the Sleep table's top row are saved as working state, and restored on the next start.

## Normalized (Non-24) chart (2026.12.07.18)
- Chart tab top bar: **Normalize to Non-24 day length** (checkbox), the day length box and **Use measured**.
- On: each row starts one day length after the row above (instead of 24 h), so sleep that runs on that period stands straight. Ticks mark quarters of that day (labelled 00/06/12/18); the title shows the length; the crosshair label still shows real time. Selection, DST tint and stats work as before.
- Day length: type `H:MM:SS.fff` (e.g. `24:39:35.244`), `H:MM` or decimal hours (12–48 h), then Enter. An unreadable entry turns red and the chart keeps the last length.
- **Use measured**: the day length from the main sleeps' onsets (as in Statistics → Day length (τ)), of the selection if there is one, else of all data. The first time the mode is turned on with no length set, it starts from the measured one.
- Mode and length are working state (kept on close). Switching keeps the top row's time in view.
- Row dates are the date each row starts; with a day longer than 24 h a date is skipped now and then.

## Normalized chart: hour ticks and day anchor (2026.12.07.19)
- **Settings → Chart → Normalized (Non-24) chart** (shared by all themes):
  - **Hour ticks**: *Mars-style* (default): each day split into 24 stretched/compressed hours, ticks at 00/06/12/18. *Non-24 wrap-around*: the same quarter-day ticks, labelled with the real time since the day's start (clock-style, seconds dropped): a 24:39:36 day shows 00, 06:09, 12:19, 18:29, then 00 at each day boundary, and the right edge shows the day length (24:39). (Changed in 2026.12.07.20; .19 put ticks every 6 real hours.)
  - **Days start at the start of the log** (default: 00:00, Display zone, on the log's first day) or **Days anchored to 00:00 on** a date: days run from that date in steps of the day length, backwards too, so the first row is the last day start at or before the log's first day.

## Non-24 time in the crosshair label (2026.12.07.21)
- With **Normalize to Non-24 day length** on, the crosshair label shows the Non-24 time after the normal time, on the same background: hours since the hovered day's start, real hours with *Non-24 wrap-around* ticks (can pass 24) or stretched to 24 with *Mars-style*. Off: the label is as before.
- Its color: **Crosshair label (Non-24)** (Fg) in the Chart colors table, per theme. The label is now one box (matplotlib offsetbox) holding both parts.
- (2026.12.07.23) The crosshair label stays inside the chart: it is centered on the line and slides along at the left and right edges instead of running past them.

## Anchor time, Settings order and alignment, Clear all (2026.12.07.24)
- **Non-24 anchor**: Settings → Chart → Normalized (Non-24) chart → **Days anchored to** a day *and a time* (Display zone): the moment a Non-24 day begins (Non-24 00:00). Chart right-click → **Set Non-24 anchor** → *Set anchor day* (the hovered day, anchor time kept) or *Set anchor time* (the hovered day and time, to the minute). Both switch to the anchored mode, show in Settings and count as unsaved settings (Save Settings keeps them).
- **Settings**: the GUI section now comes right after Time Zones. Every spin box + slider row lines up: titles share one width (indented rows give up their indent), spin boxes share one width, sliders are all 200 px plus end buttons (custom_widgets.align_spin_sliders, run once the page is built).
- **Sleep table → Clear all**: deletes every row, note and cycle break after a confirmation (Cancel is the default). The file is only changed if you save afterwards. The chart then shows "No sleep log: load, import or add rows."

## Non-24 day length in the plots (2026.12.07.25)
- Each plot's **Show** picker is now three checkboxes: **Sleep**, **Wake**, **Non-24 day length**, in any combination (at least one stays ticked). Saved per cell as before (`analysis_cells`, e.g. `"Sleep+Wake+Non-24 day length"`; the old `"Sleep + Wake"` still loads).
- **Non-24 day length** = from one main sleep's onset to the next one's (spans outside Settings → Plots → Non-24 days are left out as gaps; 48 h fixed until .26). Offered on **Length over dates** (points plus a moving average line: the day length over time) and the **Duration histogram**; greyed out on the other plots (if it was the only one ticked there, Sleep is ticked too).
- Histograms with three kinds: overlapped (each bin's bars sorted, tallest at the back) or side by side in thirds.
- New per-theme look: Non-24 line style and width (Settings → Plots → Moving average lines; dash-dot, 1.5 pt). New colors: **Non-24 day length** (points/bars) and **Moving average (Non-24)** in the Plots colors table.

## Log count axis, Non-24 day limits (2026.12.07.26)
- **Log** checkbox (bottom left of each plot, before Auto range): logarithmic count axis on histograms (greyed out on scatter plots), from just below 1 so single counts show. Wheel zoom and pan on y work in the log scale. Saved per plot (`analysis_cells` third item `"log"`).
- **Settings → Plots → Non-24 days** (shared): **Shortest day** (12 h) and **Longest day** (72 h; was a fixed 48 h). Onset-to-onset spans outside them are taken as gaps in the log. A forgotten sleep makes one long day that the log can't tell from a gap, so keep Longest day high enough for yours.

## Multi-range selection, scrollbar markers (2026.12.07.27, branch claude/multi-select-markers)
- **Chart**: drag selects a range of blocks as before; **Ctrl+drag adds** another range (overlapping or touching ranges merge); **Ctrl+click** on a selected block removes it. The side panel shows "Selected: N ranges, first → last (X blocks, Y sleeps)" and the Selection statistics cover all ranges (onset-to-onset lengths only inside a range).
- **Sleep table**: Ctrl/Shift-click picks scattered rows; each run of rows is one range. Right-click "Show in chart" carries all ranges over.
- **Plots**: right-click on any plot selection (histogram bins, x range, rectangle) → **Select in chart (N ranges)** / **Select in Sleep table**. Every sleep/wake period in the selection maps to its blocks; this replaces the chart selection, scrolls the chart to the first range and stays on the Plots tab. The Plots "Selection" data range uses all ranges.
- **Scrollbar markers** (chart and Sleep table): a tick on the track for each selected row, in the **Scrollbar marker** color (GUI colors table). Ported from DirComp (`marker_scrollbar.py`, copied from DirComp custom_widgets `_ThemedScrollBar` / `_SelectionMarkerScrollBar`).
- **Settings → GUI → Scrollbars** (per theme): **Handle style** (Plain / Fisheye / More fisheye; the last was called Circle before 2026.12.08.6, saved key still `circle`), **Handle opacity** (78%), **Track opacity** (0%), **Marker Δ luminance thr.** (0: markers drawn only where they differ enough from the track). New color rows **Scrollbar** (Fg handle, Bg groove) and **Scrollbar marker** (2026.12.07.28) in the GUI colors table.

## Button colors (2026.12.07.29)
- **Settings → GUI → Button colors** (per theme), a table of its own next to Colors: **Buttons (general)** (moved here from the GUI Colors table, same `ui.button` / `ui.button_text` keys) and **Save Settings**, **Load Settings**, **Reload Defaults** (`ui.save_button*`, `ui.load_button*`, `ui.defaults_button*`; default = the general button colors). The three buttons get their own palette (themes.button_palette), so disabled fade still applies.
- The color picker now opens with the focus in its HTML field (current hex selected), so Qt's focus frame on the black Basic colors cell no longer looks like the selected color.

## Trend line and prediction (2026.12.07.30, phase 5)
- **Chart tab → side panel → Trend line**: checkboxes **Trend line** and **Prediction** (remembered between runs), and a line with the fitted day length, the number of sleeps, the mean sleep and the next predicted onset.
- **Trend line**: a least-squares straight line through the main sleeps' onsets (naps left out as set under Naps). Each sleep is numbered by the days since the first, so a missing sleep skips a number instead of bending the line. Fitted to the chart's selection (if "Fit to the chart selection" is on and there is one) or else the last N days (0 = whole log). On the chart each onset is joined to the next one a row down, so the line keeps its slope across the double plot and on the normalized chart (where a matching day length makes it vertical).
- **Prediction**: faint sleep blocks after the log's last entry, at the trend line's onsets, each as long as the fitted sleeps on average; the chart gets extra rows for them.
- **Settings → Chart → Trend line and prediction**: Fit to the last (14 d; shared), Predicted days (7 d; shared), Fit to the chart selection (on; shared), Line style + width (dashed, 1.5 pt; per theme, separate from the plots' moving average lines), Prediction opacity (70%; per theme). The color rows Trend line and Prediction in the chart's color table are now shown.

## Day length fit fix (2026.12.07.31)
- The trend line, Statistics "Day length (τ)" and "Use measured" unwrapped each onset's clock time to within 12 h of the one before. A day longer than 36 h (e.g. 40 h awake: +16 h) was then read as 8 h *earlier*, so the fitted day came out too short, even under 24 h. Now (analysis.numbered_onsets) every onset-to-onset span within Settings → Plots → Non-24 days (12–72 h) counts as one day however long; a longer span is a gap counted as that many typical (median) days; a shorter one (split sleep) adds none. The day length is the least-squares slope of onset time over day number. The chart's trend line and Use measured use your Non-24 day limits; the Statistics panel uses 12–72 h.

## Short wakes merged (2026.12.07.32)
- **Settings → Plots → Short wakes** (shared): **Merge sleeps split by a short wake** (on) and **Short wake: shorter than** (30 min). Sleeps with only such a wake between them are one sleep episode, first onset to final wake-up (as in sleep research: the short wakes are "wake after sleep onset"). Its length is the time asleep (short wakes left out); the short wakes are not added to the wake periods either, which run from the final wake-up to the next onset. Merging comes before the nap check, so two short halves can make a main sleep. Used by the stats, plots, day length and trend line; the chart and Sleep table still show the entries as logged.
- Statistics: new rows **Short wakes** (count) and **Short wake: mean**, shown when merging is on.

## Naps in plots, short wakes as sleep (2026.12.07.33)
- Rule (Ragnar, 2026-12-07): an ignored item is merged into what surrounds it, so sleep + wake = cycle adds up; an item that is not ignored is shown as its own. Ignored naps: their time is part of the wake period (as before). Merged short wakes: part of the sleep.
- **Plots: Naps checkbox** (Sleep / Naps / Wake / Non-24 day length): naps as their own layer on every plot (lengths, clock time of nap onset, Length over dates with a moving average). Greyed out when Ignore naps is off (naps are ordinary sleeps then). New colors **Naps** / **Moving average (naps)** and a Naps row under Moving average lines (dotted).
- **Settings → Plots → Short wakes → Count short wakes as sleep** (on, shared): a merged sleep's length is first onset to final wake-up. Off: the short wakes are left out of both sleep and wake lengths (total sleep time). Statistics: **Sleep: time asleep** (shown with the option on); **Sleep per 24 h** is always time asleep.
- Time of day histogram titles name the ticked kinds.

## Naps and short wakes symmetric (2026.12.07.34)
- Ragnar's rule: **ignored** naps count as awake (part of the wake period), **ignored** short wakes count as sleep (part of the merged sleep, first onset to final wake-up); not ignored, each is its own item (a nap is a sleep with its own onset, so Cycle: mean roughly halves with one nap per cycle; a short wake is an ordinary wake). Day length (τ) and the trend line don't halve: onset spans under the Shortest day (12 h) add no day. Statistics still totals them where relevant (Sleep per 24 h = time asleep, naps in, short wakes out; Short wakes rows; Sleep: time asleep).
- Setting renamed **Ignore short wakes (merge them into the sleep)** (key still `merge_wakes`); the .33 "Count short wakes as sleep" option is gone (always counts as sleep).
- Plots: **Short wakes** checkbox (like Naps; greyed out unless Ignore short wakes is on) on all plots except where they don't fit; new colors Short wakes / Moving average (short wakes), a Short wakes row in Moving average lines.
- New plot **Count per cycle histogram**: how many naps and/or short wakes start in each cycle (main sleep onset to the next; spans outside Non-24 days are gaps). One bar per whole count; a bar selection selects those cycles (Select in chart works).

## Moon phases (2026.12.08.1, phase 6)
- Computed in-app (analysis.moon_elongation): low-precision Sun and Moon longitudes (Meeus, main terms), about 0.3 degrees, so new/full moon times within about an hour (checked against published 2026 dates). moon_events() finds new / quarter / full moons by bisection.
- **Chart → side panel → Overlays → Moon phases** (remembered): ○ new moon and ● full moon at their times. Color: Moon phases in the chart's color table. The side panel group is now called Overlays.
- **Plots**: **Length vs. moon phase** (scatter: any kind's length against the moon phase at its start; info: circular-linear correlation r and p per kind) and **Moon phase histogram** (how many sleeps/wakes/... start in each of 16 phase bins; info: Rayleigh test, i.e. do they bunch at one phase, R, around which phase, p). Non-24 day length works on both. **Moon** checkbox on Length over dates: full moon solid, new moon dotted lines (color Moon in the Plots table).
- **Statistics**: row **Moon ↔ sleep length** (r of the main sleeps' lengths vs the moon phase at onset; tooltip: p, n, "likely more than chance" under p 0.05).
- Versions now 2026.12.08.N (new day).

## Moon markers and wave (2026.12.08.2)
- Chart moon markers are drawn shapes (chart_widget.moon_marker_path): a dark disc (chart background) with an outline, the lit part filled in the Moon phases color, as seen from the northern hemisphere. **Settings → Chart → Moon phases → Markers** (shared): New and full moon / + first and last quarter (default) / All eight phases (crescents and gibbous moons too).
- Length over dates, **Moon** checkbox: the Moon's lit fraction as a wave around the middle of the y axis, amplitude a quarter of the axis range (top = full, bottom = new), instead of vertical lines.

## Moon wave height, one Moving average block (2026.12.08.3)
- **Settings → Plots → Moon wave → Moon wave height** (per theme, 25%): the wave's height from new to full moon as a share of the y axis range (was fixed 50%).
- **Settings → Plots → Moving average**: the old "Moving average" and "Moving average lines" blocks are one. The master checkbox **Moving average lines** is on top; the days and the per-kind line style/width rows are indented under it and greyed out when it is off.

## Colors in their blocks, moon wave on top (2026.12.08.4)
- Length over dates, **Moon**: the wave now sits at the top of the plot (its top just under the upper edge, height from Moon wave height).
- **Settings**: colors that belong to one block are color swatches in that block instead of rows in the color tables (themes.INLINE_COLORS; ColorTable hides rows whose colors are all inline). Each line is a titled row (custom_widgets.titled_row) whose title and first control line up with the spin rows, so stacked blocks align.
  - GUI → Scrollbars: Handle style line ends with Handle / Track swatches; Marker color row.
  - Chart: Selection, Crosshair (line, label text/background, Non-24 part), DST cues, Trend line, Prediction, Moon phases.
  - Plots: the "Plot grid" block is now **Plots** (first): Plot area (Text, Background), Grid lines, then the grid settings. Moving average: a low swatch after each width spin. Histograms: Hover color, Hover info, Selection info. Moon wave: Wave color.
  - Still in tables: GUI colors, Button colors, chart area/asleep/awake/unlogged/grid, plot Sleep/Wake/Naps/Short wakes/Non-24.
- Moving average row titles lost their trailing colon.

## Color row tweaks (2026.12.08.5)
- Moving average swatches are normal size again.
- Summer time (DST): the color line comes first, Tint before Change; DST tint opacity is the second line.
- Crosshair line and Hover color swatches line up above the Text swatch of the row below (titled_row: a "!label" item is an invisible label that keeps its width).
- Plots block: one Plot area line with Grid lines, Background and Text (the separate Grid lines row is gone).

## Scrollbar style name (2026.12.08.6)
- Handle style "Circle" is now shown as **More fisheye** (saved value still `circle`, so old settings files keep working).

## Short sliders on style rows (2026.12.08.7)
- Rows with a line style: name, color swatch, style, thickness spin, then a short slider that fills the rest of the line (ends where the full sliders end). Settings → Plots → Moving average (each kind) and Settings → Chart → Trend line. Moon markers: swatch before the combo too.
- settings_tab._short_slider (SpinSlider with min_width, expanding); titled_row gives an expanding item the rest of the line; _titled_line(fill=True) leaves out the trailing stretch.

## Opacity below its color (2026.12.08.8)
- Rule (Ragnar): an opacity/translucency line sits right below the color it applies to. Selection opacity under Selection colors, Crosshair label opacity under Crosshair label, Prediction opacity under Prediction color, Hover tint under Hover color, Bar info opacity under Hover info / Selection info (DST and Scrollbars already were).

## Phase 7: Periodogram (2026.12.08.9)
- **Plots → Periodogram**: how strongly the log repeats with each period. The log becomes a 0/1 asleep series (analysis.sleep_series); x = trial period (hours), y = power. The peak (labelled H:MM:SS, interpolated) is the measured day length; dotted line = 24 h, dashed = 5% significance level. Log checkbox works here too (power axis). Drag-select shows the highest point in the range; it maps to no log entries (no Select in chart).
- Checkboxes: Sleep = main sleeps; Naps (when ignored) adds them as sleep; Short wakes (when ignored) cuts them out as wake. Wake / Non-24 / Moon don't fit (the series is one asleep/awake signal).
- Gaps: from a sleep's end to the next sleep's start where onset-to-onset is over Non-24 days → Longest day; left out. A Selection data range uses only its spans.
- **Settings → Plots → Periodogram** (shared): Method Lomb-Scargle (default; even frequency grid, 5x oversampled, 300–1500 points; samples 10/20/30 min for logs up to 120/400/longer days; level = Horne-Baliunas false-alarm 5%) or Chi-square (Sokolove-Bushell, 5-min samples and period steps, level = chi-square 95% point with P-1 dof via Wilson-Hilferty); Shortest / Longest period (16 / 36 h); Curve color (plot.periodogram).
- analysis.periodogram keeps the last 16 results (redraws are free). No scipy: numpy only.

## Faster periodogram, progress bar (2026.12.08.10)
- Lomb-Scargle now uses FFTs: the samples sit on a regular 10-min grid (some missing), so all its sums are DFTs of the zero-padded series and its sample mask (exact, 5x oversampled; thinned to 4000 points keeping each group's top). About 0.1 s for 6 years (was several seconds with the old per-frequency sums). Chi-square uses 10-min steps for logs over 400 days.
- **Plots tab progress bar** (bottom, "Drawing plots: n of m"): appears when a redraw (refresh, data range, plot type change) has taken over 0.25 s (analysis_tab.PROGRESS_DELAY_S), one step per plot, hidden when done. Painted with repaint() only, so no other events run mid-draw.

## Periodogram peak precision (2026.12.08.11)
- Lomb-Scargle's peak is now found on the full 5x-oversampled grid before the curve is thinned for drawing (matches a brute-force search to the second on a 6-year test log). Ragnar saw 25:29 -> 25:26 going from .9 to .10: .9 used 30-min samples and a 1500-point grid, coarser than the data's own resolution on multi-year logs, so its peak could miss the top of a lumpy peak.

## Phase shift plot (2026.12.08.12)
- **Plots → Phase shift** (Ragnar's idea, from an old program of his): clock time of falling asleep (x) against clock time of waking up (y), both 00-24. On a Non-24 log the points march diagonally around the clock and wrap. Sleep, Naps, Wake (x = waking up, y = falling asleep again) and Short wakes fit; Non-24 day length doesn't. y stays 0-24 until zoomed; rectangle selection and Select in chart work as on the other scatters. Links x with the other clock plots.

## Phase shift axes, trend lines, Plots tab line checkboxes (2026.12.08.13)
- Phase shift: every kind on the same axes, x = falling asleep, y = waking up (Ragnar). A wake / short wake is placed at (falling asleep again, the waking up before it), so its band slopes like the sleeps'.
- **Trend lines** (setting plot_trend_lines, shared, default on): least-squares line per kind on Length vs. time falling asleep / waking up and Phase shift, in that kind's line look (color / style / width rows shared with the moving averages). On Phase shift the length from x to y (around the clock) is fitted against x and the line is drawn wrapped at midnight; info: length at a 12:00 start and the change per hour later.
- Settings block "Moving average" is now **Average and trend lines** (Moving average lines + days, Trend lines (X-Y scatter plots), the per-kind look rows; rows greyed only when both are off).
- **Plots tab top bar**: Moving average and Trend lines checkboxes after Link x axes, copies of the Settings ones (MainWindow.set_plot_lines keeps all four in step).

## Phase shift swap, rectangle select, 2D wheel zoom (2026.12.08.14)
- **Settings → Plots → Phase shift → Swap x and y for wake times** (phase_swap_wake, shared, default on = the 2026.12.08.12 look Ragnar preferred): wakes as (waking up, falling asleep); off = the .13 look (same axes as sleeps). Mixed sleep + wake plots label the axes Start / End.
- Rectangle selection on scatter / line plots now works with Auto range on too (was only with it off). Below the x axis still selects an x range only.
- Wheel over a scatter / line plot zooms both axes around the pointer (turns Auto range off); over a histogram x only; below the x axis x only; left of the y axis or with Ctrl y only.

## Y axis auto range locks y, Plot legends (2026.12.08.15)
- Ragnar's rule: **Y axis auto range** (renamed from Auto range) on = y stays fitted: wheel over the plot zooms x only, drag selects an x range. Off: rectangle selection and 2D wheel zoom on scatter / line plots. Left of the y axis / Ctrl + wheel still zoom y and turn it off (explicit y actions).
- **Plot legends** checkbox on the Plots tab top bar (quiet key plot_legends, default on): legends on multi-kind plots.

## Projection methods and back-test (2026.12.08.16)
- **Settings → Chart → Trend line and prediction → Method** (projection_method, shared; copy in the Chart side panel's Overlays group, MainWindow.set_projection_method keeps them in step), analysis.project():
  - **Linear trend** (default, as before): least-squares line through the numbered onsets.
  - **Weighted trend**: weights halve every **Half-life** days (projection_half_life_days 7) back from the last onset.
  - **Periodogram peak**: day length = Lomb-Scargle peak of the fitted days (periodogram period range), the line placed by least squares at that slope.
  - **Last onset + median day**: median onset-to-onset step, from the last onset itself.
- **Use naps** (projection_use_naps, needs Ignore naps): predicts a nap per predicted day when at least half the fitted days had one (median time after the main sleep's end, median length; drawn like the predicted sleeps); periodogram counts naps as sleep. **Use short wakes** (projection_use_brief, needs Ignore short wakes): predicted sleep length = time asleep; periodogram cuts short wakes out.
- **Back-test** (backtest_onsets 14, 0 = off): each of the last N onsets predicted from the sleeps before it (same fit window; whole log when fitting to a selection), analysis.backtest -> mean absolute error and bias. The side panel text gives the chosen method's error; its tooltip lists all four methods (early = prediction before the real onset).
- On Ragnar's 3-week excerpt the periodogram method back-tests best (about 1:40 vs 3:20 linear): its first "main sleep" is a 2:09 sleep 17 h before the next, which pulls the short early linear fits; the periodogram is less sensitive to single onsets.

## Faster selecting with trend / prediction on (2026.12.08.17)
- Ragnar noticed selecting was much slower with the trend line / prediction on. Cause: each new selection refitted the trend (fit to selection) and re-ran the back-test of all four methods over the whole log (up to ~4 s on a 6-year log with the periodogram method).
- The back-test no longer depends on the selection: always the log's last onsets with the Fit to the last window, cached per log/options (ChartTab._backtest), all methods at once, so switching method is free too.
- The chart redraw for the refitted trend is deferred one event-loop pass (ChartTab._schedule_refresh, coalesced), so the selection and stats show first. Selecting on the 6-year test log: about 0.2 s more than with the overlays off (was 0.5-3.7 s). The remaining chart redraw cost is for the chart drawing optimization step.

## Back-test line (2026.12.08.18)
- **Chart side panel → Overlays → Back-test line** (quiet key chart_backtest_line): the projection as it stood before the last Back-test onsets, fitted with the current method to the sleeps before them (Fit to the last window ending at the last sleep before them), drawn from its fit through the back-tested onsets and on to the prediction's end (or one day past the log). Same style/width as the trend line; color **Back-test line** (chart.backtest_line, swatch in Settings → Chart → Trend line and prediction).
- Back-test numbers: the side panel text = the current method; its tooltip = all four.

## Faster chart drawing (2026.12.08.19)
- Measured on a 6-year synthetic log (about 4,800 entries), 1600x1000 window, offscreen: scroll step 208 -> 81 ms, refresh 197 -> 91 ms, scroll with all overlays 208 -> 79 ms, selection with overlays 284 -> 121 ms.
- Bars: one PolyCollection per color over all shown rows (was one broken_barh per color per row, each autoscaling); DST tint and predicted blocks the same way (chart_widget._rect).
- build_rows results cached (chart_widget._ROWS_CACHE, keyed by the display log object and the config): refresh() and render() each built every row of the whole log on every scroll.
- trend_segments only walks onsets near the shown rows (bisect); ChartTab._onsets caches a trend's onsets list per (trend, end).
- Moon markers drawn with plot() markers instead of scatter().
- Left as is: ax.clear() and the per-row date labels (Text) are most of what remains.

## Fourier epicycles projection (2026.12.08.20)
- Ragnar's idea: fit the sleep data with Fourier epicycles, with a varying number of them, with or without naps and short wakes. New method **Fourier epicycles** (projection_method "fourier"; **Epicycles** fourier_terms 6, 1-32, Settings → Chart → Trend line and prediction, enabled only for this method).
- analysis.fourier_fit: the asleep/awake series (sleep_series, 10-min samples, 30 for fits over 120 days; naps as sleep / short wakes cut out per Use naps / Use short wakes) = mean + N sine waves. Greedy: each next period is the Lomb-Scargle peak of the residual (exact period, not an FFT bin), then all waves refitted together by least squares, so gaps don't matter.
- The curve is "asleep" above the level that gives the log's own asleep share (quantile). Runs at least half the mean main sleep (min 1 h) are main sleeps: their starts are the trend line's onsets (OnsetTrend.fixed_onsets, so the line follows the curve and can wiggle); runs of 20 min+ past the fit's end are the predicted blocks (OnsetTrend.blocks, naps included if the curve has them). Worked out to FOURIER_HORIZON_DAYS 100 past the fit; beyond, steps of tau.
- Day length shown = period of the biggest wave within the day limits. The side panel lists the first periods.
- Speed: 14-day fits are instant; a whole 6-year log is about 0.4 s per fit at 6 epicycles, so its back-test (14 fits) takes some seconds after a settings change (cached after that).
- Back-test on Ragnar's 3-week excerpt: about 2:15-2:30 average error (periodogram peak 1:41, linear 3:22). More epicycles fit the past closer but are not automatically better forward.
## 2026.12.07.1: names, Save extension, Sleepmeter time zone

- The **Data** tab is now called **Sleep table**.
- Settings: the **Recording** time zone is now called **Records (the sleep logs)**
  (the settings file key is still `recording_tz`, so saved settings keep working).
- **Sleepmeter FE import and time zones**: the file stores a UTC offset with every
  time ("2024-01-31 07:15+01:00"). The import now checks those offsets against the
  Records time zone. If they all match, Messages just says so. If not, it offers a
  zone that fits every time in the file: a manual offset first (one offset: fixed;
  two offsets one hour apart: the lower one with the EU DST rule), otherwise a named
  zone, preferring the current zone's region. "Use the file's time zone" changes the
  setting live, like an edit on the Settings tab (Save Settings keeps it). If no single
  zone fits (a log with travel), nothing is offered and Messages says so. The ±2 h
  around a DST change count either way, since the repeated hour can't be told apart.
- **Save...** adding the extension: the fix from 2026.12.05.1 is on `main` and works
  (tested headless). Messages now says "(added .json)" when it added one, so it's
  visible.

## Merged into main (2026.12.08.21)
- Branch claude/project-thread-fqljxj (PR 2: Sleep table tab name, Records time zone name, Sleepmeter FE time zone offer; section "2026.12.07.1: names, Save extension, Sleepmeter time zone" above) merged into this branch, then everything (PR 3 colors, analysis phases 1-7, projections, multi-select, chart speed-up, Fourier) fast-forwarded into main on Ragnar's request.
- The tab is **Sleep table** again (it was still "Data" on the analysis branches); comments and tooltips that said "Sleep logged zone" now say "Records" time zone, matching the Settings name.

## Startup splash, background back-tests, Phase shift trend fix (2026.12.08.22, branch claude/sleepchart-ideas)
- Ragnar: startup took long with a long log and the overlays on. Measured on a 6-year test log (trend line, prediction, back-test line, moon on; whole-log fit): about 17 s before, 2.9 s now. Causes: the chart was drawn twice while starting (once by the theme, before the log's analysis, once by on_log_changed), and every draw with a new log ran the back-test of all five methods (70 fits; whole-log Fourier fits about 0.4 s each).
- **Splash screen** (splash.py, copied from DirComp; colors from the resolved theme, splash.startup_colors): name, version, the current step ("Reading the sleep log", "Building the chart", ..., "Drawing the chart (trend line, prediction, overlays)", "Opening window") and a progress bar. MainWindow(settings, splash), _startup_step, end_startup; while starting, apply_chart_colors doesn't redraw.
- **Back-tests in the background**: chart_tab._Worker (one daemon thread, so closing never waits), current method first; the side panel says "Back-test: working it out..." until its result is in, the tooltip fills in as each method finishes (polled every 100 ms). analysis.periodogram's cache has a lock.
- **Phase shift trend line**: the length from x to y was taken "mod 24", so a wake over 24 h (or under 0) landed on the far side of the band as a big outlier and skewed the fit. Now each is taken within 12 h of the circular mean of all of them.

## Circadian plot (2026.12.08.23, SleepChart idea 1)
- New plot **Circadian (hours since waking)**, after SuperMemo's SleepChart "Circadian" graph. Points: each main sleep's length (y) against the hours awake before it (x: the wake period from the main sleep before; ignored naps are part of it), and with **Naps** each nap against the hours since the main sleep before it. Wakes longer than Non-24 days → Longest day are gaps (left out).
- Per hour awake (1-h bins): solid line = mean length of the sleeps started then (bins with 2+), dashed = share of all starts shown (sleeps and naps together), on a right-hand % axis (secondary axis scaled to the left one, so zoom keeps them in step). Line colors/widths: the Average and trend lines rows of each kind.
- **Breakeven line** (new color plot.breakeven, Settings → Plots → Circadian plot): awake + asleep = 24 h (solid), and the measured day length of the data shown (dashed, when it differs by over 15 min). Where the sleep mean-length line crosses it (last crossing from below) is marked and named in the info line ("balanced 24:58 day: 18:16 awake + 6:42 asleep").
- y always from 0 (Y axis auto range), x 0..24 h or up to the 99.5th percentile (max 48 h). Drag selects an x range (sleeps started after that many hours awake), as on other scatter plots.

## Phase shift: average per hour, Non-24 layer (2026.12.08.24, SleepChart idea 2)
- **Settings → Plots → Phase shift → Lines** (phase_line, shared): *Straight trend* (as before) or *Average per hour*: per hour of start time, the mean start-to-end length (kept near its circular mean, so wraps don't skew it), joined hour to hour around the clock (hours with fewer than 2 points skipped) and wrapped at midnight, like SleepChart's phase lines. The info line gives the shortest and longest hourly average.
- **Non-24 day length** is now offered on Phase shift: falling asleep (x) against the next time falling asleep (y). Its band sits above the diagonal by the daily shift; the info line gives the shift in minutes ("next onset +40 min later"), per hour with Average per hour. (SleepChart's red line is waking to next waking; onset to onset was used here to match the Non-24 day elsewhere.)

## Two-process model (2026.12.08.25, SleepChart idea 3)
- analysis.TwoProcess / fit_two_process / two_process_model / two_process_curves: Borbely's model. Sleep pressure S (0..1) rises awake toward 1 (time constant TAU_WAKE 18.2 h) and falls asleep toward 0 (TAU_SLEEP 4.2 h); the body clock C(t) = cos(2 pi (t - phase) / tau) moves two thresholds: sleep starts when S reaches upper + amp C, ends when it falls to lower + amp C.
- Fit: S is worked out along the logged sleeps (from 0.5, first 48 h left out to settle; onsets after a gap left out). tau = the linear trend's day length. Grid over phase (15 min) x amplitude (0-0.5 by 0.01); the thresholds are weighted means of what each onset / wake-up needed, weighted by how fast S - amp C moves there, so the misfit is in hours (first order), not in S. A first version fitted S directly: thresholds a few % off meant 2-6 h timing errors (S rises slowly near the threshold).
- **Projection method "Two-process model"** (projection_method "two_process"): trend line = from each fitted wake-up, where the model puts the next onset (one step ahead from the real S; can zigzag); prediction = the model run on from the log's end (5-min steps), its own blocks. Use naps / Use short wakes change the sleeps S is worked out from. Side panel text adds amplitude, thresholds and the fit's typical error.
- **Plot "Two-process model"** (timeline): sleeps shaded, S and the two thresholds over the data range, the model run on for Predicted days dashed with its sleeps lighter. Sleep / Naps / Short wakes as for the periodogram. Colors plot.pressure, plot.threshold (Settings → Plots → Two-process model).
- Back-test on the 6-year synthetic log: 0:45-0:53 average error (linear 0:38); on Ragnar's 3-week excerpt 3-5 h (few days to fit). Its value is more the picture than the forecast.

## Nap compensation plot (2026.12.08.26, SleepChart idea 4)
- New plot **Nap compensation** (after SleepChart's Napping graph; only the Naps box applies, needs Ignore naps): per cycle (main sleep onset to the next; outside the Non-24 day limits = gap), x = that main sleep's length, y = the minutes of naps in the cycle. Faint points per cycle; big dots = mean per half hour of sleep length (size = number of cycles), joined dotted; with Trend lines on, an exponential curve a·e^(-b·hours) fitted log-linear to the bins with naps (weighted by count). The info line adds the straight-line slope over 4-8 h sleeps ("per hour less main sleep, +20 min of naps" in SleepChart's example). Colors: Naps / Moving average (naps).

## Length histogram fine bins and log scale (2026.12.08.27, SleepChart idea 5)
- New plot **Duration histogram (log scale)**: x = log10 of the length in minutes, 100 bins per tenfold (each 2.3% wide: about 1 min at 45 min, 10 min at 7 h), ticks labelled in minutes / h:mm (at most about 9). Short naps and long wakes fit on one axis, and peaks on round times show rounding in the logged times (SleepChart's "Distribution" point: clusters at whole hours come from logging, not from 90-minute cycles). Selections and hover show real lengths.
- Settings → Plots → Histograms → **Bin width** now goes down to 1 min (was 5), step 1.

## Sleep and shift column on the chart (2026.12.08.28, SleepChart idea 6)
- **Settings → Chart → Rows → Sleep and shift column** (chart_row_stats, shared): Off (default) / Each row / Last 7 rows. A column right of the chart (extra right margin chart_widget.ROW_STATS_MARGIN_PX, scaled with the label font) with, per row's first day (row start + one chart day): hours asleep (all logged sleeps incl. naps, clipped to the day) and the shift in minutes of the first main-sleep onset in it from the previous onset beyond a whole number of chart days (nearest, at least 1: a Non-24 day with no onset in it is skipped, not a -24 h shift). On the normalized chart the day is the Non-24 day length, so near 0 = on your usual rhythm. Last 7 rows = mean of the row and the 6 above (like SleepChart's "6.8+65 min").
- chart_widget.row_stats (prefix sums + bisect), cached per rows/log/onsets in ActogramCanvas._row_stats; ChartTab.refresh passes the main-sleep onsets.

## Marked sleeps (2026.12.08.29, SleepChart idea 7)
- **Sleep table → Mark column** (combo: none / Alarm / Delayed / Alarm + delayed) and right-click rows → Mark as ... / Clear mark (all selected rows). Stored in SleepLog.marks (pair index -> "alarm" | "delayed" | "both"), re-indexed like notes on add/delete/merge/import, saved in .json only ("marks" key; .txt save warns, like notes). Clear all clears them.
- A sleep (episode of pairs merged by Ignore short wakes) takes "delayed" from its first pair (the onset) and "alarm" from its last (the wake-up): analysis.episode_mark. Period.mark, and Period.fit_mark (= mark when fits skip marked sleeps).
- **Settings → Plots → Marked sleeps**: "Leave marked sleeps out of fits" (fit_skip_marked, default on): delayed onsets are no fit points (they keep their day numbers, so the numbering doesn't jump), alarm sleeps leave the mean sleep length (analysis.mean_sleep_hours) and the two-process model's wake-up thresholds; delayed onsets leave its onset thresholds and are not back-test targets. Periodogram/Fourier series still count them as sleep (the time asleep was real). "Leave marked sleeps out of the plots" (plot_skip_marked, default off): MainWindow.plot_analysis() = analysis.without_marked (marked sleeps and the wakes touching them dropped). Chart statistics keep them.
- Chart: hatching over marked sleep bars (/ alarm, \ delayed, x both), color chart.marked (swatch "Chart hatching" in the Marked sleeps block).

## Verify log (2026.12.08.30, SleepChart idea 8)
- **Sleep table → Verify log...** (verify.py): a non-modal list of probable mistakes, DST-aware through the Records zone: out of order (overlapping sleeps, wake-up before its sleep), long sleep (over 22 h), long wake (over 48 h: a gap or a left-out sleep), short sleep (under N min, off by default), a time a spring-forward DST change skips, and a last sleep with no wake-up. Double-click / Go to row selects the row in the table; the list updates as the table is edited (and on Check again).
- Limits in the dialog (spin + slider, 0 = off), remembered as quiet keys verify_long_sleep_hours / verify_long_wake_hours / verify_short_sleep_minutes.

## Plot legends and Nap compensation without Ignore naps (2026.12.08.31, Ragnar's asks)
- Legends now also explain the lines: any labelled line or span (not scatter points) joins the legend, with the kinds' color patches, whenever there is more than one kind or at least one such line (Plot legends checkbox still turns them all off). Labelled: Duration histogram mean / median (with values), moving averages ("Sleep: 7-day average"), trend lines and hourly phase lines, moon wave, periodogram curve / 5% level / 24 h, Circadian mean length / share of starts / awake + asleep lines, Nap compensation points / half-hour means / fit (formula in the label), Two-process logged and model sleep, sleep pressure, both thresholds, run on. The matching explanations left the info line under the plot.
- Nap compensation works with Ignore naps off: it splits naps off itself by the "Naps: shorter than" limit (kind_fits lets Naps through for it).

## Two-process prediction keeps the day length; Fit to the last up to 1105 days (2026.12.08.32, Ragnar's asks)
- On chaotic stretches the best two-process fit often had almost no body clock (amplitude ~0.01-0.05); run on, such a model sleeps on pressure alone in 28-33 h days, so the prediction drifted far too fast (seen on generated chaotic logs, /tmp gen_chaos). fit_two_process now tries each amplitude's best phase, best fit first (RUNON_CANDIDATES 51), and takes the first whose run-on (RUNON_DAYS 20) has a mean onset to onset within RUNON_TOLERANCE 0.15 h (or 1%) of the clock's tau (TwoProcess.runon_day_error); else the closest. Stable logs pick the same fit as before.
- Settings → Chart → Trend line and prediction → Fit to the last: range 0-1105 days (about 3 years), was 365.

## Export selected rows (2026.12.08.33, Ragnar's ask)
- Sleep table right-click → **Export selected rows as...**: the selected rows (every range of a multi-selection) saved as a new .json or .txt file with the Save dialog's checks (SaveLoadTab.ask_save_path, shared with Save: extension added, replace, notes/marks lost in .txt, non-ascending). SleepLog.subset(pairs) keeps notes, marks and cycle breaks, and adds a break between rows that weren't next to each other. The open log and its file are unchanged; the result shows in the status bar and the Save / Load messages. Default name sleeplog_<first>-<last>.json. Use with the chart menu's "Show selection in Sleep table".

## Fourier: keep the day length option (2026.12.08.34, Ragnar's ask)
- Settings → Chart → Trend line and prediction, under Epicycles: "Keep the day length past the log (the day and its harmonics only)" (fourier_keep_day, shared, default off = the prediction as before, which Ragnar likes). On: past the log's end the curve is refitted (same samples) with only tau and tau/2..tau/terms (periods >= 3 h), so every predicted day is one measured day; the fitted part (trend line through the log) is unchanged. On Ragnar's 4-month excerpt the plain curve predicts 26:51-27:49 h days on 30/60-day fits (tau ~25:15); with the option they match tau. Back-test (next onset) 14 d: 4:39 -> 1:58, 30 d: 2:10 -> 1:54, 60 d: 2:47 -> 3:09, whole: same. Enabled only with the Fourier method.

## Save / Load reorganized, PDF export (2026.12.08.35, Ragnar's asks)
- Save / Load tab groups: **Sleep log file** (current file, Open..., Save = to the current file with the same checks or Save as when it has none, Save as...), **Import into the current log** (Sleeplog file..., Sleepmeter FE with its options), **Export** (Selected Sleep table rows..., Chart as PDF..., Plots as PDF...), Messages. SaveLoadTab._save_checks shared by Save / Save as / export.
- pdf_export.py: drawn again for the paper at 72 dpi (points), vector, so independent of the window. Paper A4/Letter, portrait/landscape, printer-friendly colors (Light theme + the user's Light overrides) or the current theme's.
  - Chart: rows = whole log / chart selection / rows on screen / from-to dates; rows per page (default 45, portrait A4) or all on one page; a short last page keeps the row height. _PaperCanvas (ActogramCanvas with page size, no Agg draw/blit) renders each page with the chart's config, overlay, marks and row stats; footer with file, date range, page n of N, export time.
  - Plots: rows x columns per page (1x1 = one large plot per page, up to 3x3; Ragnar's ask), in the tab's order, each with its info line under the x label and the view shown on screen (x/y limits, log y). AnalysisTab.plot_options(result, start, end, colors, crowd) shared with the tab.
- Dialog choices are quiet keys: pdf_paper, pdf_print_colors, pdf_chart_landscape, pdf_chart_range, pdf_chart_rows, pdf_chart_one_page, pdf_plots_landscape, pdf_plots_rows, pdf_plots_cols.

## Chart PDF: include the prediction (2026.12.08.36, Ragnar's ask)
- Chart as PDF dialog: "Include the prediction when the rows reach the log's end" (quiet key pdf_chart_prediction, default on). pdf_export.chart_row_span: a range (selection, dates, rows on screen) that reaches the log's last row gets the rows past it (the predicted days, when the chart shows a prediction or trend line); off leaves them out, also for Whole log. Fix: a selection's range now ends at its last block's end.

## Chart right-click: Export chart as PDF (2026.12.08.37, Ragnar's ask)
- Chart right-click menu: "Export chart as PDF..." ("... (selection)..." with a selection) opens the Chart as PDF dialog (SaveLoadTab.on_export_pdf(what, chart_range)), with Rows preset to Chart selection when there is one; otherwise the remembered range.

## v2026.12.08.38 - context menu, PDF stats page, legend opacity, Sleepmeter FE export, .json default

- Chart right-click menu: "Show selection in Sleep table" (goes there), "Show selection in Plots", Export chart as PDF, Set Non-24 anchor ("Set anchor day at 00:00" / anchor time), "Clear selection" last.
- Plots PDF: the info text under each plot spans the plot's width (no room kept for buttons).
- Chart PDF: option "Add a statistics page at the end" (quiet key pdf_chart_stats, default on): side-panel stats (All / These pages / Selection, via stats_panel.table_rows), trend line / prediction method, its settings and back-test, and the analysis settings.
- Settings → Plots: new group "Plot legends" with "Show plot legends" (synced with the Plots tab checkbox) and per-theme look legend_opacity_pct 85 ("Background opacity"), used by the Plots tab and the Plots PDF.
- Save / Load: Open and Save default to .json; Open also reads Sleeplog .txt and Sleepmeter FE .csv, Save as also writes .txt and .csv (a .csv is an export: the log keeps its file). Save on a log from .txt/.csv asks for a .json name. Import buttons "Import Sleeplog (.txt)..." and "Import Sleepmeter FE (.csv)..."; new exports "Export Sleeplog (.txt)..." and "Export Sleepmeter FE (.csv)..." (export_copy, keeps the current file). Selected-rows export can write .csv too.
- sleepmeter_import.export_sleepmeter: newest first, times with UTC offset in the Records zone, bedtime = sleep time, short wakes (up to EXPORT_HOLE_MAX_MINUTES 120) between two sleeps become holes in one record, notes kept. EXPORT_HEADER is a guess until checked against a real Sleepmeter FE file. Round trip on a 4-month log gives identical timestamps.

## v2026.12.08.39 - PDF fixes, Sleepmeter FE export follows Ignore naps / short wakes (Ragnar's asks)
- Chart PDF statistics page: the "These pages" column header puts its date range on a second line (it ran into "Selection").
- Chart PDF: a short last page ends at its last row, with the time axis right under it (the empty chart outline below is gone; row height unchanged).
- Sleepmeter FE export uses Settings → Plots' Ignore short wakes and Ignore naps (EXPORT_HOLE_MAX_MINUTES and the blank-line group rule are gone): short wakes on = sleeps with a wake shorter than the limit between them become one record with holes, off = every sleep its own record; Ignore naps on = records asleep less than the nap limit are left out, off = naps are stored as ordinary sleeps (Sleepmeter's nap type is never used).
- Save / Load → Export: rows / Chart PDF / Plots PDF first, then Export Sleeplog (.txt), then a "Sleepmeter FE (Android)" block with copies of Ignore naps and Ignore short wakes (same settings, kept in step with the Settings tab both ways: SaveLoadTab.sync_export_options / _on_export_options drive the Settings tab's own controls) and the export button.

## v2026.12.08.40 - Sleepmeter FE export in the real file's format; PDF stats header
- Sleepmeter FE export now matches a real Sleepmeter FE file (Ragnar's example): plain lower-case header `wake,sleep,...,notes`, quoted times with a +HHMM offset (no colon), holes unquoted, type NIGHT_SLEEP, dreams/aid/hindrances/tags NONE, quality 5, notes quoted. Bedtime = sleep time (the log has no bedtime). Import → export of the example gives the same lines apart from bedtime and the dream field; import of the export gives identical times and notes.
- Chart PDF statistics page: when the pages run past the log's end (predicted days), the "These pages" header says "Including prediction" instead of the date range.

## v2026.12.09.1 - "(log)" on log y axes; no AutoDateLocator warning (Ragnar's asks)
- Plots: a log y axis adds " (log)" to its label ("Count (log)"), in the tab and the Plots PDF (analysis_tab.set_log_y, shared).
- Date x axes: AutoDateLocator(minticks=3, maxticks=8). With the default minticks 5 a view of 4-5 days fit neither hourly (12 h x 8 ticks = 4 days at most) nor daily ticks, and matplotlib warned "AutoDateLocator was unable to pick an appropriate interval" while zooming. Zooming in also stops at 1 hour wide on date axes (a millionth of the whole on others). Swept zoom from the whole log down to 1 h in 7% steps with warnings as errors: none.

## v2026.12.09.2 - Chart: Use periodogram peak (Ragnar's ask)
- Chart tab, next to "Use measured": **Use periodogram peak** fills in the Non-24 day length with the strongest period of the main sleeps' periodogram, by Settings → Plots → Periodogram's method (Lomb-Scargle or chi-square) and period range; of the selection's range (first to last day) if there is one, else all data. Computed on press (analysis.periodogram, cached; ~0.15 s on a 4-month log), so it needs no Periodogram plot. The message line names the method and the value. Like Use measured it sets the day length without switching the normalized chart on.

## v2026.12.09.3 - Periodogram peak in Statistics; planet day lengths (Ragnar's asks)
- Statistics (side panel and the chart PDF's statistics page): row "Periodogram peak" after Day length (τ), per column (All / These pages / Selection): the main sleeps' periodogram peak by Settings → Plots → Periodogram's method and period range, the same value as Use periodogram peak. analysis.summarize(..., pg=(method, lo, hi, gap)) / summarize_blocks(a, sel, pg) / periodogram_peak; ChartTab.pg_args(). Cached periodogram: a selection change costs ~0.01 s.
- Chart tab: planet drop-down after Days per line (quiet key chart_planet, default Earth): Earth, Mars, Jupiter, Saturn, Uranus, Neptune, their mean solar days from Ragnar's Non-24 clock desklet (analysis.PLANET_DAYS, seconds). With "Normalize to Non-24 day length" off the chart rows use the planet's day (title "Sleep chart in Mars days of 24:39:35.244", ChartConfig.day_name) and the day length field shows it (read-only); Use measured / Use periodogram peak are disabled then. With it on the drop-down is disabled and the field / buttons work as before (ChartTab._sync_day_controls). The PDF's analysis settings name the planet and the periodogram method / range.

## v2026.12.09.4 - planets: Earth and Mars only (Ragnar's call)
- The chart's planet drop-down keeps Earth and Mars; Jupiter, Saturn, Uranus and Neptune made too busy a chart. A saved chart_planet that is no longer offered falls back to Earth.

## v2026.12.10.1 - Ratings, PDF progress, 14 days per line, table widths (Ragnar's asks)
- **Ratings.** SleepLog.sleep_quality (pair -> 0..10) and SleepLog.dreams (pair -> Sleepmeter FE's dreams field as written, "TYPE:MOOD[:THEME...]|...", e.g. "GOOD:0:TEST"; the mood -5..+5 is the Dream quality, the mean when there are several dreams). JSON keys "sleep_quality" / "dreams"; .txt can't keep them (Save warns, as for notes). data_model.PAIR_FIELDS lists every per-pair dict (notes, marks, sleep_quality, dreams); insert/delete/merge/subset move them all.
- Sleepmeter FE format (checked against the sleepdiary.github.io description of the format): the quality field is the sleep quality 0..10 and is 5 whenever it was never set; the dreams field is NONE or dreams as above. Ragnar read "GOOD:0:TEST" as the sleep quality: it is a dream (type GOOD, mood 0, theme TEST). Import: Save / Load → Sleepmeter FE: "Ratings" (sm_include_ratings) and "Sleep quality 5 = not rated" (sm_skip_default_quality, default on, since Sleepmeter writes 5 for every unrated sleep). Ratings go on the record's first pair. Export writes the record's first rated pair's quality (5 when none) and all its pairs' dreams joined, so ratings round-trip.
- Sleep table: Sleep quality and Dream quality columns before Mark (RatingDelegate: a combo, blank = not rated). Setting a Dream quality sets every dream's mood (an UNKNOWN dream is added when there were none); blank removes the dreams. The Dream quality tooltip lists the dreams.
- Fixed while there: deleting a row removed the NEXT row's note/mark too (two delete_entry calls each re-keyed the pair data), and committing an Add Row in the middle shifted later notes by two. Now SleepLog.delete_pair / insert_pair, one re-key each.
- Plots: Quality vs. sleep length / short wakes / time falling asleep / hours awake before, Quality over dates. Kinds Sleep quality / Dream quality (only these checkboxes show on the Quality plots; elsewhere they're hidden). Only rated sleeps (main sleeps and naps) are points; trend line per kind (Trend lines), mean per count on short wakes, moving average on dates; info line: count, mean, Pearson r. Short wakes are counted only with Ignore short wakes on (the plot says so). Colors plot.sq / plot.dq and their trend lines plot.ma_sq / plot.ma_dq (Settings → Plots color table).
- Save / Load: a progress bar at the bottom of the page while a chart or plots PDF is written (page n of m), also on the status bar for an export from the chart's menu. The dialog hides while it runs.
- Chart: Days per line up to 14 (chart_widget.MAX_DAYS_PER_LINE).
- Chart PDF at many days per line: a row is at most 1/7 of a day's width tall (pdf_export.ROW_ASPECT_MIN), so more rows go on a page instead of tall blocks. Row date labels are thinned to every 2nd/3rd day when rows are thinner than the label (1st of the month always), and the hour labels to every 12 h or every day start when they'd overlap; both on screen and paper.
- Sleep table: date, time, Duration and rating columns are fixed to their widest possible content (font's widest digit) plus two spaces; headers on two lines ("Date / asleep") so they don't force the width. Notes takes the rest.

## v2026.12.10.2 - Chart PDF look (Ragnar's asks, after his old Sleeplog PDFs)
- Left margin just wide enough for the first row's "2026.06.01" (10 characters at the label size + 10 pt), labels 3 pt left of the chart (was 90 px and 1 chart hour).
- White line between rows 0.4 pt (pdf_export.PAPER_ROW_GAP_PT; the screen keeps 1.5 px).
- Every row labelled on paper: the label shrinks to fit the row (down to 4 pt) instead of being thinned; Sunday labels red (SUNDAY_RED). DST markings unchanged.
- ActogramCanvas attributes for this: row_gap_px, sunday_color, label_fit_rows, left_margin_px (paper only).

## v2026.12.10.3 - PDF export settings (Ragnar's asks; his old Processing Sleeplog as the model)
- Save / Load: Chart as PDF / Plots as PDF in their own "PDF export" group.
- Settings → PDF export (saved by Save Settings, all themes): Page title (pt), Dates (pt, at most: on thinner rows every date shrinks to fit its row, none are skipped, as the old program), Rows per page at 2 days per line (92, about 3 months on A4, Ragnar's old export), Thinner rows with more days per line (100%), Thinnest row (2 pt).
- Rows per page = rows at 2 days x (days per line / 2) ^ (pct / 100) (pdf_export.chart_rows_per_page). 100% keeps a day's shape: Ragnar's old export gave 92 rows at 2 days and 329 at 7 days per line (322 by this formula); then capped by the thinnest row. Replaces the dialog's Rows per page spin (pdf_chart_rows removed; the dialog shows the resulting number) and the 1/7-day-width cap of v.1.
- Row gap on paper: 0.4 pt, at most 15% of the row.

## v2026.12.10.4 - DST labels fit the row on paper (Ragnar)
- Chart PDF: the "+1h" / "−1h" DST labels are 0.9 x the row-fitted date size (at most the screen size), so they stay inside thin rows.

## v2026.12.10.5 - Moon phases in the PDF and Settings (Ragnar's asks)
- Settings: PDF export section moved right below Time Zones.
- Chart PDF: moon markers sized to fit the row (0.85 x row height, thinner outline), like the dates; dialog checkbox "Moon phases" (quiet key pdf_chart_moon, default on), drawn whether or not the chart shows them.
- Settings → Chart → Moon phases: "Show moon phases on the chart" (= chart_moon, two-way with the side panel's Moon phases box) and "Seen from" Northern / Southern / Equator (moon_view). Southern = mirrored; Equator = turned a quarter (waxing lit at the bottom, waning at the top): the tropical "boat" crescent as seen in the evening; the real tilt there turns through the night, so it's a convention.

## v2026.12.10.6 - Moon enable, PDF hour labels and day lines, PDF file name (Ragnar's asks)
- Settings → Chart → Moon phases: "Show moon phases on the chart" enables the rest of the group. Seen from: Northern, Equator, Southern.
- PDF export dialog: its moon checkbox is now a copy of that same setting (chart_moon); pdf_chart_moon removed.
- Chart PDF: hour labels at the page title's size (Settings → PDF export → Page title); only the day lines (00) go through the chart, 0.5 pt (PAPER_DAY_LINE_PT); no 06/12/18 lines. Rows stay separated by white lines (Ragnar prefers them to his old black ones: less ink).
- Chart PDF default file name ends in " N days per line" (e.g. "sleeplog_chart 2 days per line.pdf").

## v2026.12.10.7 - PDF trend line width, sharper PDF text (Ragnar's asks)
- Settings → PDF export → Text and lines → Trend lines (pdf_trend_line_pt, 0.6 pt): trend and back-test lines in the chart PDF.
- "Higher resolution": both our PDFs and Ragnar's old ones are pure vector (pdfimages lists no images), so there is no resolution to raise; his old pages are just ~3.9x A4 in size (2293 x 3080 pt). What looked soft was matplotlib's Type 3 fonts, which viewers draw without hinting. pdf_export sets pdf.fonttype = 42 (TrueType embedding) for all PDF exports. (This container's matplotlibrc uses Inter, an OpenType-CFF font; poppler warns about the font type there but renders fine. Ragnar's default DejaVu Sans is TrueType.)

## v2026.12.10.8 - Progress bar for open / save / import / export (Ragnar's ask)
- Save / Load's bottom bar (SaveLoadTab.show_progress / progress_done, also on the status bar) now shows for every file action: "Reading <file>" (Open, Import Sleeplog, Sleepmeter FE), "Merging <file>", "Updating the Sleep table" → "Updating the chart and plots" (after any load/import), and "Writing <file>" (Save, Save as, exports, Sleepmeter FE export, selected rows; SaveLoadTab._write). It hides before every question box. Most steps are quick, so on small logs it only flashes; the redraw after a load is the longest step.

## v2026.12.10.9 - Selection statistics fixes, totals, PDF selection (Ragnar's asks)
- Selecting one block that is part of a merged sleep (after a short wake) now counts that sleep: analysis.summarize counts a period if it starts in the range or a selection span starts inside it (_range_spans). Before, the merged episode started before the selection and nothing showed. With Ignore short wakes off, a block shorter than the nap limit really is a nap and still shows under naps.
- Statistics rows "Total sleep" and "Total awake" (Summary.total_sleep / total_awake / total_span, analysis._totals): time asleep (sleeps minus ignored short wakes, clipped to the range) and the rest of the logged span (first sleep start to last end, inside the range). Tooltip: days and percent of the logged span.
- PDF stats page: columns All and Selection (with its dates) only; the "including prediction" column is gone.
- Chart PDF dialog: "Mark the chart selection" (quiet key pdf_chart_mark_selection, default on, enabled only with a selection) draws the selection rectangles on the PDF pages.

## v2026.12.10.10 - Statistics totals placement and colors (Ragnar's asks)
- Total sleep / Total awake rows moved right below Sleeps (also on the PDF stats page, which follows stats_panel.ROWS).
- New per-theme colors chart.stats_text (Normal text, = the theme's text color) and chart.stats_total (Totals text, bright orange: Dark #ff9933, Light #e07000). Settings → Chart → Statistics block (inline swatches, in INLINE_COLORS); StatsPanel.set_colors, called from MainWindow.apply_chart_colors.

## v2026.12.10.11 - Phase shift guide lines (Ragnar's ask)
- Ragnar saw a diagonal y = x in Phase shift (Wake). Checked on his real log: the plot is right; clock times drop the date, so wakes near 24 h (12 of 137 within 1.5 h of the line, ~60 wakes of 19-25 h forming a band below it) land on y = x.
- Settings → Plots → Phase shift: "Guide lines of equal length" (phase_guides, default on), Center (phase_guide_center_hours 24), Spread ± (phase_guide_spread_hours 4, 0 = center only), color plot.phase_guide (inline). analysis_tab._phase_guides draws dotted wrapped diagonals y = x + L (mod 24), labelled, with one legend entry; reversed when every shown layer is a wake flipped by Swap off.

## v2026.12.10.12 - Shift+click selection (Ragnar's ask)
- Chart: Shift+click (and Shift+drag) selects from the block the last selection started at (the anchor) to the clicked block, both included, like most programs; ranges added before with Ctrl stay (Ctrl+click, then Shift+click extends that new range). ActogramCanvas._shift_anchor/_shift_base; set_selection (from the table/menus) puts the anchor at the start of the last range. Ctrl+click add/remove unchanged.
- Sleep table: Shift/Ctrl+click were already Qt's ExtendedSelection; show_selection now also moves the current index to the last range's start.

## v2026.12.10.13 - Delete several rows (Ragnar's ask)
- Sleep table "Delete Selected Rows" deletes every selected row (logged and pending), bottom up so notes/marks/ratings stay with their rows; asks first when more than one. Same as "Delete selected rows" in the table's right-click menu. Clears the selection afterwards.

## v2026.12.10.14 - Ignore naps / short wakes on the Chart tab (Ragnar's ask)
- Chart side panel, Statistics block, under the table: copies of Settings → Plots → Ignore naps and Ignore short wakes, with their limits in the text ("under 120 min"). ChartTab.sync_analysis_options (called where save_load_tab.sync_export_options is) / _on_analysis_copy drives the Settings checkboxes.

## v2026.12.10.15 - Quick options group (Ragnar's ask)
- The Ignore naps / Ignore short wakes copies moved to their own side-panel group "Quick options", between Statistics and Overlays (more quick copies can go there later).

## v2026.12.11.13 - Statistics colors, Total sleep + awake (Ragnar's ask)
- New per-theme colors chart.stats_sleep / stats_nap / stats_wake / stats_brief / stats_cycle (INLINE_COLORS); stats_panel.ROW_COLORS maps row keys to them (rest = stats_text, totals = stats_total). StatsPanel.set_colors(theme["chart"]). The swatches are in Settings → Chart → Statistics panel (v.14; briefly under GUI in v.13). v.14 totals order: Naps total, Short wakes total, Total sleep, Total awake, Total sleep + awake; nap_spin step 1.
- Totals row "Total sleep + awake" (key total_span = Summary.total_span, the logged time).
- table_rows returns (label, values, color key); the PDF stats page colors rows the same way and draws the divider above the totals.
- Moving average days range 1-180 (was 2-90).
- v.15: the Statistics labels' style sheets also set QToolTip { color: ui.tooltip_text } (tooltips inherit the widget style sheet, so row colors leaked into them).
- v.16: totals rows use their type colors (naps_total stats_nap, brief_total stats_brief, total_sleep stats_sleep, total_awake stats_wake); only total_span uses stats_total. QToolTip rule also sets background-color ui.tooltip_base + border (a QToolTip style sheet drops the palette background). table_rows returns (label, values, color key, is_total).
- v.17: Phase shift trend (not hourly) = clock_trend_fit of the length d against x (harmonic or arc line) instead of a straight line over 0-24 h, whose ends didn't meet at midnight (Ragnar saw a gap on Wake). Info note: shortest/longest length and when.

## v2026.12.14.1 - GUI streamlining (Ragnar's list)
- Tab "Plots" renamed "Graphs", and the Settings section; the "Plots" sub-group in its General settings keeps its name. Texts saying "Plots tab" / "Settings → Plots" follow; "Plots as PDF..." is now "Graphs as PDF..." (default file name ..._graphs.pdf). Stale "Settings → Plots → Ignore naps / short wakes / Moon wave" paths point to where those settings are now.
- Plot list: still a QComboBox (saved choices, colors, keyboard), but its popup is a menu with submenus (analysis_tab.PlotTypeCombo, PLOT_MENU): Orthogonal (X-Y), Circle plots, Rose plots, Other (Date-crossing chart); a line between related runs; the current plot's group has an arrow.
- New plots Length vs. time falling asleep / waking up rose and circle (LENGTH_POLAR): 24 h clock face, radius = mean length of the sleeps (wakes, naps, short wakes, Non-24 days: the same kinds as the Length vs. time scatter plots) that start / end in each bin (Settings → Graphs → Rose / circle plots bin width); the circle also draws a point per sleep in the Scatter points look. Crosshair shows the bin's means.
- Length vs. moon phase: trend line per kind with Trend lines on (_moon_trend: clock_trend_fit with the lunar month scaled to 24 h, so it meets itself at new moon), info note with shortest / longest and the moon day.
- Crosshair: the x position as the first line of the value column (crosshair_x_text): date + time on Length over dates / Two-process / Quality over dates, clock time, length, moon day + phase, period; Date-crossing chart: day, time and the row's sleep.
- Settings → Time Zones → Date format (date_format, global): yyyy.mm.dd (default), yyyy-mm-dd, dd.mm.yyyy, dd/mm/yyyy, mm/dd/yyyy. Used by the Sleep log table (also how typed dates are read), chart row dates, hover/crosshair texts, info lines, messages, Verify log, PDF pages, date pickers. Files keep their own formats. Before this the chart hover used yyyy-mm-dd and the rest yyyy.mm.dd.
- Graphs tab bottom line (status_row.StatusRow, fixed height): last message, progress bar (plot drawing and PDF export), Export to PDF... at the right. Chart tab: Export to PDF... at the bottom right of the side panel (outside its scroll area) with a progress bar left of it. Button colors rows chart_pdf / graphs_pdf.
- Sleep log tab: Open... / Save / Save as... moved to the bottom left, then the file name, then the status line and progress bar (keeps its room when hidden).
- The window status bar is gone: QMainWindow.statusBar() made it on first use, which shrank every tab by its height (the jump Ragnar wanted gone). Its messages were copies of the Messages / status lines.

## v2026.12.14.2 - Sunday / today dates, Date format in Display (Ragnar's asks)
- Settings → GUI → Colors: "Sundays (dates)" (ui.sunday_text, Dark #ff5a5a, Light #d0201c) and "Today (date)" (ui.today_text, orange: Dark #ff9933, Light #e07000), Fg only. The chart's row dates use them (ActogramCanvas.sunday_color / today_color, set in apply_chart_colors). Today's row = the row up to the next row's start that holds today (display time); its date is always shown. The PDF keeps its own paper red for Sundays and no today mark.
- Date format moved into the Display block (TimezoneBlock.add_row) and gets "System locale (set in the OS)" (dateformat.LOCALE: QLocale.system() short format, numbers only, 4-digit year). Its drop-down list follows the shared Settings row of Drop-down list colors.

## v2026.12.14.3 - Records date format, lenient dates (Ragnar's asks)
- Settings → Time Zones → Records → Date format (records_date_format, global): Auto-detect (default), Year first, Day first, Month first. Used when reading Sleeplog .txt files (Open, Import, the log reopened at start). SleepLog.parse_lines reads in two passes: every line's numbers (data_model.ANY_LINE_RE: any of . - / in the date, H:MM or HH:MM, space or T), then the order (dateformat.guess_order: 4-digit first number = year first; a first number over 12 = day first; a second over 12 = month first; else the Display format's order, day first when Display is year first) and the dates. ParseResult.date_order / date_order_guessed; a guessed order gets a Messages line. Saving still writes yyyy.MM.dd HH:mm. JSON / Sleepmeter FE unchanged.
- Sleep log table: dates are read with dateformat.parse_date (any format, ambiguous = Display's order) and shown in the Display format. Pending (new) rows keep their dates in the file format and show them in the Display format (in v.1-.2 a new row's dates were stored in the Display format but read back as yyyy.MM.dd, so a new row failed with another Display format).

## v2026.12.15.1 - Startup and Settings tab speed, splash ticks (branch claude/startup-performance)
Measured headless with a 7-year test log (6900 entries, naps, short wakes, trend/prediction/moon on). Before -> after:
- Startup 7.0 s -> 4.5 s on the first run, 2.6 s after it (layout cache). First visit to Settings 4.0 s -> 0.14 s; its first scroll 2.1 s -> 0.01 s.
- FlowLayout (custom_widgets): Qt invalidates a layout many times while a page is first shown and scrolled, mostly with nothing changed, and every invalidate threw away the searched block order, so the order search (up to 0.4 s per flow) ran again and again. Orders are now kept past invalidate() by (width or width bucket, the items' sizes) and reused (a plain pack). They are also saved between runs in sleeplog_layout_cache.json (program folder, gitignored; written at the end of startup and on close), so the search runs once per size, not per start. A changed font or block gives new sizes, so a new search.
- MainWindow.prepare_settings_page (main.py, under the splash, step "Laying out the settings"): lays out the hidden Settings page at its real width, so the first visit finds everything arranged.
- themes.apply_ui_theme sets the app stylesheet only when it changed: setting it re-polishes every widget (1.7-2 s at start, where main.py had already set the same sheet before the window was built).
- Sleep log: the Mark column is fixed width (fitted to the longest mark) instead of ResizeToContents, which read every row's Mark on each column resize (1.1 s at start).
- Splash: the bar has 100 units per step and creeps on inside a step; long work calls custom_widgets.busy_tick() (FlowLayout search and height measuring, each Settings section, the chart / stats / each plot at start), which moves the bar and answers Cancel at most every 40 ms. Longest wait for Cancel measured ~0.3 s (was a whole step, 2+ s). While the splash runs the event loop it also holds back input to the main window, so a click there can't run a handler mid-step.
- Chart scrolling: 0.06 s per wheel step here, first one included; not reproduced as slow (see the thread).

## v2026.12.15.2 - Splash Cancel fixed (Ragnar's report)
- v.1's hold-back filter (splash._HoldBack) also held input, and walked QObject parents to tell the splash's events from the main window's. A click reaches the splash's native window (a QWidgetWindow, a QWindow with no QObject parent) before the button, so it was eaten there and Cancel never fired. Now a QWindow counts as the splash's when it is splash.windowHandle(). Tested with a click posted to the window queue (QTest clicks are sent at once, outside the filter, so they had passed the broken version too).
- Chart scrolling measured at Ragnar's settings (3 days/line, 8 moon phases, trend, Fourier 24 terms / 21 days): about 0.08 s per wheel step, most of it matplotlib clearing and rebuilding the axes (ticks, lines) on every scroll.

## v2026.12.15.3 - Chart scrolling, level 1: keep the frame (Ragnar's ask)
Measured headless at Ragnar's settings (7-year log, 3 days/line, 8 moon phases, trend, Fourier 24 terms / 21 days): about 115-120 ms -> 60-70 ms per wheel step; in the first seconds after start, while the back-tests run, 94-106 ms -> 73-79 ms.
- ActogramCanvas.render keeps the axes frame (ticks, tick labels, title, day grid lines, margins) when nothing that decides it has changed (frame_key: days/line, day length, tick style, display zone, colors, fonts, row stats column, margins, canvas size, dpi). It then removes only the previous row artists (self._row_artists: the children added while drawing rows, overlays and row stats) instead of ax.clear(), and redraws. show_empty and any key change do the full build. The fast picture was checked pixel-identical to a full redraw (mid-log and at the log end with prediction).
- Day grid lines are drawn at zorder 2.01 so they stay above the row blocks whichever path drew them (matplotlib draws equal zorders in the order added).
- FontProperties for row labels, DST labels and row stats are cached (_font), and moon markers per row are picked by bisect from the sorted moon list instead of scanning all moons for every row.
- Back-tests now run in one separate process (chart_tab._ProcessWorker, spawn, lazy, falls back to the thread) instead of a thread: the thread held the GIL and slowed scrolling right after start. Closing the window terminates it (chart_tab.shutdown_backtests from MainWindow.closeEvent); close while back-tests run takes ~0.01 s.
- Level 2 (shift the drawn picture by the scrolled rows and draw only the new ones) is left until Ragnar has tried this.

## v2026.12.15.4 - Rose / circle plot zoom (Ragnar: rings went back and forth, Ctrl vs plain wheel unclear)
- One wheel mechanic, no Ctrl: the wheel zooms the radius range around the ring under the pointer, which stays put on screen (like the other plots zoom around the pointer). Outside the circle it zooms around the outer edge, so the inner radius rises (the old plain wheel). Never past the full range, so zooming out ends at 0 .. the largest value; Reset view as before.
- Radius rings only at 1-2-5 steps (MaxNLocator steps [1, 2, 5, 10]); matplotlib's default ladder also has 1.5, 3, 4, 6, 8, so each notch changed the step (40, 30, 25, 20, 15, 10, 8, 6...).
- When zoomed, the center shows the inner radius (3 digits, in the rings' format), since the center is no longer 0.
- Fixed: a circle's outline vanished or stayed at the old radii after a wheel zoom. matplotlib 3.11 keeps a Line2D's transformed path across a polar rmin change; PlotCell._set_rlim sets each line's transform again after set_ylim.

## v2026.12.15.5 - Rose / circle zoom centered on the circle (Ragnar's ask: no distortion)
- The wheel now scales the circle around its center: the inner radius stays 0 and only the outer edge moves (zoom in = the outer edge comes in, values beyond it are clipped at the rim). This replaces v.4's zoom around the pointer and the raised inner radius (which drew the center as a value above 0, distorting shapes), and the center label that went with it. 1-2-5 rings and the outline fix stay.

## v2026.12.15.6 - Rose / circle zoom: inside vs outside the circle (Ragnar's idea, replaces Ctrl)
- Wheel inside the circle: scales it around its center (only the outer edge moves; at inner radius 0 the shapes keep their true proportions).
- Wheel outside the circle's rim (PlotCell._inside_circle, axes units): raises / lowers the inner radius, the outer edge staying, which amplifies the differences between bins; the center then shows that inner radius (3 digits, in the rings' format). Reset view puts back 0 .. the largest value.

## v2026.12.15.7 - Awake window, probability of being awake, fuzzy prediction (branch claude/awake-probability-overlays, Ragnar's ideas)
- New file awake.py (no Qt). Chart side panel → Overlays → **Awake window** (quiet key chart_awake_window; copy in Settings → Chart → Awake window → Show).
- **Settings → Chart → Awake window** (shared): From / To (awake_window_from/_to "HH:MM", Display zone like the hour axis; To before From = past midnight, counted for the weekday it starts on), Days Mon..Sun (awake_window_days, default Mon-Fri), Awake from (awake_window_share_pct, 100 = whole window), Tint only inside the chart selection (awake_window_selection). Colors chart.window_awake / window_part / window_asleep and Awake window opacity (awake_window_opacity_pct, 30) per theme.
- Asleep = inside a main sleep (analysis main_sleeps), so Ignore naps makes naps awake and Ignore short wakes makes merged short wakes asleep. Only days whose whole window lies inside the log count. Awake = at least the share awake; partly = some awake; asleep = none.
- Side panel text under the method: counts for all and the selection, and each predicted day's chance (the share of futures awake for at least the share of the window). On the chart a predicted day's window is tinted in the Awake color at its chance's strength with the % written in it (when the row is tall enough). Tint at zorder 2.6 over the bars, like the DST tint.
- **Probability of sleep** (awake.forecast) whenever the prediction is on: `uncertainty_samples` (300) futures around the projection's predicted blocks (the centre, from the chosen method; naps follow their main sleep), 5-min slots past the log's end, fixed seed (same picture every redraw). Spread from Settings → Chart → Trend line and prediction → **Uncertainty from** (prediction_uncertainty):
  - Monte Carlo: each predicted sleep moves by one more drawn day length's difference from the fitted days' mean (random walk, so the spread grows), length + a drawn sleep length's difference from the mean. Recent days count more only with the Weighted trend (its Half-life), like the centre.
  - Back-test (Ragnar's idea: accuracy by distance from the back-test's start): awake.horizon_errors restarts the method from each of the last **Back-test starts** (uncertainty_origins, 30) sleeps (fit window as Fit to the last), runs it on for Predicted days and records real onset − nearest projected onset by hours since the start. A future picks one run and takes its error at each predicted sleep's distance from the log's last wake-up (farther than any run: another run that reaches; farther than all: the longest run's last error grown like a random walk). Runs in the back-test process; Monte Carlo is drawn until they are in.
- **Prediction look** (prediction_style): Sharp blocks (default, pixel-identical to before), Fuzzy (each slot's opacity = P(asleep) / the highest P(asleep) × Prediction opacity, Ragnar's rule: the likeliest part is fully visible before the opacity setting), Fuzzy + 50% outline. Steps of 1/32 so equal neighbours merge into one rectangle.
- Crosshair label past the log's end: "awake 73%" (any look, needs the prediction on).
- Measured headless (134-day log, 2 days/line, 10 predicted days, fuzzy + window): ~50-60 ms per scroll step (the forecast and window days are cached; only drawing per step).

## v2026.12.15.8 - Awake window: predicted days, Statistics rows, Count as full (Ragnar's asks)
- Predicted days are tinted like logged days, by the prediction's sleep blocks (the sharp ones, whatever the Prediction look); their chance of being fully awake is still written in the window (was: Awake color at the chance's strength). Needs the prediction on.
- "Awake from" renamed **Count as full from** (50-100%): fully awake = at least that share awake, not awake = at least that share asleep, partly = in between (awake.classify; 100% = all or nothing, as before).
- Statistics panel rows Window: fully awake / partly awake / not awake (count and %), Window: mean awake, for All and Selection, shown while the Awake window is on (StatsPanel.set_window_values; also on the chart PDF's statistics page, v.9). Own text color **Awake window** (chart.stats_window, Settings → Chart → Statistics panel). The side panel text now has only the window and the predicted chances.
- v2026.12.15.9 (Ragnar's ask): the Window: rows are also on the chart PDF's statistics page while the Awake window is on (stats_panel.table_rows windows = StatsPanel.window_summaries), All and Selection like the panel; the window settings are in its Analysis settings line.
- v2026.12.15.10 (Ragnar's asks): Settings → Chart → Trend line and prediction starts with Fit to the chart selection, Use naps, Use short wakes. Awake window block: "Tint only inside the chart selection" indented under Show; Show enables the rest of the block. Chances text color: Settings → GUI → Colors → Awake window chances (ui.window_pct_text, black in both themes; ActogramCanvas.window_pct_color, the PDF copies it).

## v2026.12.15.11 - Probability rework (Ragnar: back-test chances too certain, Monte Carlo foggy)
- Bug: the probability used the projection's copy of the log's last sleep (an onset before the log's end whose block reached past it), so right after the last wake-up some timelines were "asleep" (Ragnar saw 65% awake there). Only predicted sleeps (and naps, Fourier / two-process blocks) that start after the log's end are used now, as the sharp prediction always did.
- Monte Carlo rebuilt (awake.spread_pool / forecast): was a random walk of drawn day lengths (spread far too fast: real onsets swing back toward the trend). Now each timeline draws its own day length error from the fit's standard error (least-squares through the day-starting onsets, awake._tau_se) and moves each predicted sleep by that error × days since the fit's last onset (the drift Ragnar asked to include), plus a drawn scatter of the fitted onsets around the trend (bounded) and a drawn sleep length.
- Back-test: the starts (Back-test starts, now 60) are spread evenly over Back-test span (uncertainty_span_days, 180 d, 0 = whole log; awake.origin_indices), not the last N sleeps in a row (they shared most of their history). Each start's errors (real onset − nearest predicted onset: nearest is fine, Ragnar only needs the chance of being awake) are pooled by day since the start (awake.error_spread); a day's spread (mean absolute deviation from its median) is widened to the widest nearer day, so it never shrinks; past the days with data (< 5 errors) the last good day's spread grows with the square root of the days. Each predicted sleep draws an error from its day (was: each timeline followed one of 30 runs, so only 30 shapes).
- Fuzzy looks: Contrast (prediction_contrast 2.0: opacity = (P / highest P) ^ contrast) and Hide below (prediction_hide_pct 5%), shared; enabled only in the fuzzy looks. "Futures" renamed "Possible future timelines".
- Progress bar (Chart tab, left of Export to PDF): "Back-tests n%" for the methods' back-tests, "Uncertainty n%" for the back-test starts (sent in chunks of 8, ChartTab.RUN_CHUNK, so the bar moves).

## v2026.12.15.12 - Layout tweaks (Ragnar's asks)
- Chart color **Unlogged and unpredicted** (chart.unpredicted; Dark #3a1c1c, Light #f2d4d4; Settings → Chart → Colors): the rows past the log's end run on to the prediction's end (Unlogged up to there); what is past that is this color. ActogramCanvas.render splits the last unlogged segment at config.extend_until; click info says "Unlogged and unpredicted".
- Statistics panel order: Days, sleep rows (Sleeps, mean, median, time asleep, per 24 h), naps, wakes, short wakes; divider; cycle rows (Cycle: mean, Sleep: per cycle, Day length, Periodogram peak, Moon ↔ sleep length); divider + Window: rows (while the Awake window is on); divider + totals. stats_panel.row_group; table_rows' 4th item is now the group, and the PDF stats page draws a divider wherever it changes (same groups as the panel).
- Chart side panel → Overlays: copies of Prediction look (Look), Uncertainty from (Uncertainty), Hide below and Contrast with sliders, under the method drop-down (ChartTab.sync_prediction_copies; they drive the Settings controls).

## v2026.12.15.13 - Probability taken out (Ragnar: rethink it later)
- Removed on Ragnar's request: the probability of being awake / sleep (Monte Carlo and back-test uncertainty), the fuzzy prediction looks, Contrast, Hide below, Possible future timelines, Back-test starts / span, their Overlays copies, the crosshair "awake n%", the chances written in predicted awake windows and their GUI color (ui.window_pct_text). The prediction is the sharp blocks again (pixel-identical to before the branch, except the new Unlogged and unpredicted color past its end).
- Kept: the Awake window (settings, tint, predicted days tinted by the predicted sleeps, Statistics Window: rows and PDF rows), the Statistics groups, Unlogged and unpredicted, the Back-tests progress bar (for the methods' back-tests).
- The Window: statistics count logged days only; predicted days are tinted but never counted (Ragnar's rule).
- For the rethink: the removed code is in git at v2026.12.15.12 (commit a01b556: awake.py forecast / spread_pool / error_spread / horizon_errors, chart_widget._draw_fuzzy). Lessons: a random walk of day lengths spreads far too fast (onsets swing back to the trend); tau error × days + bounded scatter behaved better; back-test errors should be pooled per day since the start over many spread-out starts; the projection's copy of the last logged sleep must not be counted as a possible sleep after it; fuzzy opacity needed a contrast power to avoid haze.
- v2026.12.15.14: fix (Ragnar): Awake window off and on again left the Window: rows and the side text hidden. Turning it off hid them, and turning it on gave the same cache key, so ChartTab._awake_windows returned the cached days without showing them. It now shows the cached counts (_win_stats) on a cache hit too.
- v2026.12.15.15 (Ragnar's color logic): "Unlogged and unpredicted" (chart.unpredicted) removed; Unlogged is now "Unlogged or unpredicted" (before the log, and after it or after the prediction; time between entries was and is awake — v.16 fixed the tooltip that said "between"). The predicted days (log's end to the prediction's end) get their own background, **Prediction awake color** (chart.prediction_awake; Dark #7c7c7c, Light #e6e6e6), under "Prediction sleep color" (renamed from Prediction color) in Settings → Chart → Trend line and prediction; the predicted sleeps are drawn over it. Segment state "predicted" in ActogramCanvas.render.
- v2026.12.15.17 (Ragnar): the predicted days now end at the last predicted sleep's wake-up (ChartTab._overlay: end = the latest predicted block's end), not at log end + Predicted days, which either cut into the last predicted sleep or left a predicted-awake stretch after it. Rows, the Prediction awake background, the awake window's predicted days and the trend line all run to that end.
- v2026.12.15.18 (Ragnar's report, older bug from the Fourier method's start): Fourier epicycles (and the two-process model, same path) predicted a sleep right after the last logged sleep. The curve's own copy of the last logged sleep often ends after the real wake-up; its tail was clipped at the log's end and kept as a predicted sleep (e.g. 05:26-06:00 on a log ending 05:26). Only curve blocks that start after the log's end are predicted sleeps now.
- v2026.12.15.19 (Ragnar's asks): Chart side panel Overlays has a copy of Epicycles (spin + slider under the method drop-down), enabled only with the Fourier epicycles method; it drives Settings -> Chart -> Trend line and prediction -> Epicycles and is synced back by settings_tab._sync_epicycles_copy (from _on_trend_options, _sync_projection_enabled, sync_from_settings). Epicycles max 32 -> 50 (analysis.FOURIER_MAX_TERMS).
- v2026.12.15.20 (Ragnar's report: the Overlays text was sometimes cut off at the bottom; not reproduced headless): the side panel labels are chart_tab._WrapLabel, which refits its height (_fit_label) whenever its width changes, plus once more after the layout settles. Likely cause: the height was worked out for a width the label had before it was laid out (a never-shown widget is 640 px wide), giving too few lines.
- v2026.12.15.21 (Ragnar's ask): Overlays copies of Fit to the last, Predicted days, Half-life (Weighted trend only) and Epicycles (Fourier only) in a grid under the method drop-down: chart_tab.trend_copies / sync_trend_copies, settings_tab._sync_trend_copies.
- v2026.12.15.22 (Ragnar: Overlays group bottom edge missing after v.21): _fit_label pinned the group's minimum height from the layout's cached size hint, which did not yet include the label's new minimum height, so the group could end above its contents. The layout is invalidated first now. Not reproduced headless (edge drawn there).
- v2026.12.15.23 (Ragnar's idea; the edge came back and was lost again when the back-test text arrived): the Overlays info texts (trend_label, window_label) sit in chart_tab.info_scroll, a fixed 6-line, framed, vertically scrolling box, so the group no longer changes height with the text.
- v2026.12.15.24 (Ragnar: info text seemed to start with a blank line): the labels were vertically centered in a too-tall height; now top-aligned, size policy Minimum, and _fit_label measures the wrapped text with fontMetrics().boundingRect (QLabel.heightForWidth gave lines too many).
- v2026.12.15.25 (branch claude/robust-trend-export-fix, Ragnar's asks): (1) Export selected rows / Save as: picking another file type in the dialog now changes a suggested name's extension (save_load_tab.follow_chosen_type; Qt's dialog left the default .json). (2) Linear / Weighted trend: option projection_robust (default on, Settings -> Chart -> Trend line and prediction, "Robust fit"): Theil-Sen slope (weighted median of pair slopes, pair weight w_i*w_j) + median intercept (analysis._robust_line_fit), so chaotic onsets barely move the line. (3) Projection fits number days BACKWARD from the last onset (day_starts(backward=True); a day's fit point is still its first onset), so lengthening Fit to the last doesn't move recent day boundaries. On Ragnar's Nov-Dec 2026 excerpt the 14-onset back-test mean error fell 2.75 -> 2.24 h (linear) and 2.47 -> 2.04 h (weighted); on the regular synthetic log about the same.
- v2026.12.15.26: backward day numbering picks each day's LONGEST sleep as its fit point (counted from the end, the first onset of a split day was a nap with Ignore naps off: Shortest day 18 h, naps off moved the next onset ~1.5 h on Ragnar's excerpt).
- v2026.12.15.27 (Ragnar): quitting with unsaved settings and pressing Cancel stays on the current tab (only a failed Save still opens the Settings tab, where its status line says why).
- v2026.12.15.28 (Ragnar: window closed but the program kept running until Ctrl+C; not reproduced headless): main.py leaves with os._exit after app.exec() (all saving is done in closeEvent), and the back-test pool shutdown cancels its call queue's join thread, so a terminated worker can't block exit.
- v2026.12.15.29: before os._exit, main.py runs multiprocessing.util._run_finalizers (daemon thread, 2 s limit) so the back-test pool's semaphores are freed; the resource tracker printed "leaked semaphore objects" after the prompt was back (looked like a hang to Ragnar).
