# Sleeplog Visualizer – version log

Versions are numbered `YYYY.MM.DD.N`. Brief keywords only; details are in `docs/Notes.md`.

## 2026-12-04 – first Python version (no version number yet)
- Python/PySide6 port of the old Processing Sleeplog: Chart and Data table, plaintext .txt logs
- Recording vs. display time zone (DST fix), faster scrolling, notes column + .json format
- Save / Load tab, Sleepmeter FE import, overlap handling (overwrite / skip), Settings overhaul

## 2026-12-05 – v2026.12.05.1 – .2
- Settings tab as a grid page (DirComp style), settings apply live
- Save adds the file extension
- Ask Save / Discard / Cancel on close with unsaved settings

## 2026-12-07 – v2026.12.07.1 – .34
- Names: Data tab → Sleep table, "Records (the sleep logs)" zone; Sleepmeter FE time zone offer
- Per-theme colors, disabled fade, window size saved
- Analysis groundwork: Statistics side panel, Analysis tab (later Plots), Ignore naps
- Block selection chart ↔ table, crosshair label, DST cues on the chart
- Scatter plots, histograms, plot zoom/pan, rectangle and axis-drag selections
- Normalized (Non-24) chart, day length, anchor time
- Multi-range selection, scrollbar markers, button colors
- Phase 5: trend line and prediction; day length fit fix
- Short wakes merged, naps/short wakes in plots, Count per cycle histogram

## 2026-12-08 – v2026.12.08.1 – .40
- Phase 6: moon phases (chart markers, moon wave, moon plots, correlation)
- Settings colors moved into their groups
- Phase 7: periodogram; Phase shift plot; trend lines; Plot legends
- Projection methods + back-test, Fourier epicycles; faster chart drawing
- Everything merged into main (v.21)
- Startup splash; SleepChart ideas: Circadian, Two-process, Nap compensation, log-scale histogram,
  sleep and shift column, marked sleeps, Verify log
- Export selected rows, Save / Load reorganized, Chart and Plots as PDF
- Sleepmeter FE .csv export, .json default format

## 2026-12-09 – v2026.12.09.1 – .4
- "(log)" axis labels, Use periodogram peak, periodogram peak in Statistics
- Planet day lengths (Earth and Mars)
- README

## 2026-12-10 – v2026.12.10.1 – .15
- Sleep and dream quality ratings, Quality plots
- Chart PDF in the old Sleeplog look, PDF export settings, moon in PDF
- Progress bars (open / save / import / export)
- Selection statistics, Total sleep / awake, Phase shift guide lines
- Shift+click selection, delete several rows, Quick options group

## 2026-12-11 – v2026.12.11.1 – .17
- Plots crosshair, selection over merged blocks, nap / short wake stats rows
- Sleep / wake handling section (naps to sleep before, short wakes to wake after)
- Non-24 days limits; fix day numbering after split nights (tau too long)
- Statistics colors and tooltips; Phase shift trend lines across midnight

## 2026-12-13 – v2026.12.13.1 – .32
- Time of day rose / circle, Date-crossing chart (tracks, dividers)
- Splash Cancel button
- Moon phase rose / circle, moon icons, plot font size settings
- Tabs: Chart | Plots | Sleep log | Import / Export | Settings
- Button and drop-down list colors, tooltip colors

## 2026-12-14 – v2026.12.14.1 – .3
- GUI streamlining: Plots → Graphs, plot menu, Length rose / circle, moon trend lines
- Export to PDF buttons, Sleep log bottom line
- Sunday / today row colors, date formats (Display, Records with Auto-detect)

## 2026-12-15 – v2026.12.15.1 – .29
- Startup and Settings tab speed, splash progress
- Chart scrolling ~2x faster
- Rose / circle zoom
- Awake window overlay (+ probability / fuzzy prediction, tried and taken out again)
- Unlogged / unpredicted colors, prediction copies in Overlays, Epicycles setting
- Robust (Theil-Sen) fit, backward day numbering, export file type follows filter
- Quit fixes (Cancel stays on tab, no hang at exit)
