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
