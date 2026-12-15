"""
SaveLoadTab (the "Import / Export" tab), in groups: Import into the
current log (Sleepmeter FE .csv, Sleeplog .txt), Export (selected Sleep log rows, Chart / Plots as
PDF, pdf_export.py), and a Messages box logging what each action did. The
blocks sit side by side when there is room (settings_page.flow).

Whenever incoming data is merged into a non-empty log and some of it
overlaps existing entries in time, the user chooses per import whether to
overwrite the existing entries or skip the overlapping incoming ones.
"""
from __future__ import annotations

from dateformat import D, DT

from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

from data_model import SleepLog, SleepLogError, MERGE_OVERWRITE, MERGE_SKIP
from custom_widgets import SliderSpinBox, align_spin_sliders, SpinSlider, spin_slider_inline
from settings_page import flow, group_block, italic_note, subgroup_block
from sleepmeter_import import (
    SleepmeterImportError, count_mismatches, describe_offsets, export_sleepmeter,
    import_sleepmeter, suggest_timezone,
)
from themes import color_button
from timezone_settings import DSTRule, TimezoneSettings, TZMode

if TYPE_CHECKING:
    from main_window import MainWindow


# Open: this app's own format (JSON) first; the others can be picked too.
LOG_FILE_FILTER = ("Sleeplog Visualizer (*.json);;Sleeplog plain text (*.txt);;"
                   "Sleepmeter FE export (*.csv);;All sleep logs (*.json *.txt *.csv);;All files (*)")
TXT_FILE_FILTER = ("Sleeplog plain text (*.txt);;Sleeplog Visualizer (*.json);;"
                   "All sleep logs (*.json *.txt);;All files (*)")
# Save dialog: file type -> extension added when the name has none of ours.
SAVE_FILTERS = {
    "Sleeplog Visualizer, keeps notes, marks and ratings (*.json)": ".json",
    "Sleeplog plain text, no notes, marks or ratings (*.txt)": ".txt",
    "Sleepmeter FE export, keeps notes and ratings (*.csv)": ".csv",
    "All files (*)": ".json",
}
LOG_EXTENSIONS = (".json", ".txt", ".csv")


def with_log_extension(path: str, chosen_filter: str) -> str:
    """`path` with the extension of the chosen file type added when it ends
    in none of .json, .txt, .csv (any case). A name like "sleep.2024" gets
    one too: only those decide the format."""
    if Path(path).suffix.lower() in LOG_EXTENSIONS:
        return path
    return path + SAVE_FILTERS.get(chosen_filter, ".json")


def follow_chosen_type(path: str, default: str, chosen_filter: str) -> str:
    """The dialog doesn't change the suggested name's extension when another
    file type is picked (Qt's own dialog), so a .json default stayed .json
    with the plain text type chosen. When the name still ends in the
    default name's extension and the chosen type (not All files) has
    another one, the chosen type wins."""
    want = SAVE_FILTERS.get(chosen_filter)
    if not want or chosen_filter.startswith("All files"):
        return path
    suffix = Path(path).suffix.lower()
    if suffix and suffix == Path(default).suffix.lower() and suffix != want:
        return str(Path(path).with_suffix(want))
    return path


class SaveLoadTab(QWidget):
    """Load / Save / Import & Append for Sleeplog files, plus Sleepmeter FE import.

    Whenever incoming data is merged into a non-empty log and some of it
    overlaps existing entries in time, the user chooses per import whether
    to overwrite the existing entries or skip the overlapping incoming ones.
    """

    def __init__(self, window: "MainWindow"):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 12)

        # (Open / Save / Save as and the current file's name are on the
        # Sleep log tab, data_tab.py; they call on_load / on_save_current /
        # on_save here.)

        # --- Import (merge into the current log): Sleepmeter FE first ---
        import_group = QGroupBox("")
        ig = QVBoxLayout(import_group)
        txt_group = QGroupBox("")
        tg = QVBoxLayout(txt_group)
        import_row = QHBoxLayout()
        import_btn = QPushButton("Import Sleeplog (.txt)...")
        import_btn.setToolTip("Merge a Sleeplog plain-text file (or another .json log) into the "
                              "current log. Where they overlap you choose which side wins.")
        import_btn.clicked.connect(self.on_import)
        color_button(import_btn, "import_sleeplog")
        import_row.addWidget(import_btn)
        import_row.addStretch()
        tg.addLayout(import_row)

        sm_group = QGroupBox("")
        sg = QVBoxLayout(sm_group)
        boxed = QHBoxLayout()
        grid = QGridLayout()
        boxed.addLayout(grid)
        boxed.addStretch(1)
        start_label = QLabel("Sleep start")
        start_label.setToolTip("Which Sleepmeter time starts each sleep in the log.")
        self.sm_sleeptime_radio = QRadioButton("Sleep time")
        self.sm_sleeptime_radio.setToolTip("Start each sleep at the time you fell asleep.")
        self.sm_bedtime_radio = QRadioButton("Bedtime")
        self.sm_bedtime_radio.setToolTip(
            "Start each sleep at bedtime. Holes (night wakings) are still measured from sleep time.")
        sm_start_group = QButtonGroup(self)
        sm_start_group.addButton(self.sm_sleeptime_radio)
        sm_start_group.addButton(self.sm_bedtime_radio)
        (self.sm_bedtime_radio if window.settings.sm_use_bedtime else self.sm_sleeptime_radio).setChecked(True)
        grid.addWidget(start_label, 0, 0)
        grid.addWidget(self.sm_sleeptime_radio, 0, 1)
        grid.addWidget(self.sm_bedtime_radio, 0, 2)
        self.sm_notes_check = QCheckBox("Notes (import into the Notes column)")
        self.sm_notes_check.setToolTip(
            "Copy each Sleepmeter record's notes to the first sleep/wake pair of that sleep. "
            "Multi-line notes keep their line breaks.")
        self.sm_notes_check.setChecked(window.settings.sm_include_notes)
        grid.addWidget(self.sm_notes_check, 1, 0, 1, 3)
        self.sm_ratings_check = QCheckBox("Ratings (Sleep quality and Dream quality columns)")
        self.sm_ratings_check.setToolTip(
            "Copy each record's sleep quality (0-10) and dreams (type, mood -5 to +5, themes; the "
            "mood is the Dream quality) to the first sleep/wake pair of that sleep.")
        self.sm_ratings_check.setChecked(bool(window.settings.sm_include_ratings))
        grid.addWidget(self.sm_ratings_check, 2, 0, 1, 3)
        self.sm_skip5_check = QCheckBox("Sleep quality 5 = not rated")
        self.sm_skip5_check.setToolTip(
            "Sleepmeter FE writes quality 5 for every sleep you didn't rate, so on: a 5 is left "
            "out (blank). Off: every 5 is imported as a rating. Export writes 5 for a blank.")
        self.sm_skip5_check.setChecked(bool(window.settings.sm_skip_default_quality))
        skip_line = QHBoxLayout()
        skip_line.addSpacing(20)  # depends on Ratings
        skip_line.addWidget(self.sm_skip5_check)
        skip_line.addStretch(1)
        grid.addLayout(skip_line, 3, 0, 1, 3)
        self.sm_skip5_check.setEnabled(self.sm_ratings_check.isChecked())
        self.sm_ratings_check.toggled.connect(self.sm_skip5_check.setEnabled)
        sg.addLayout(boxed)
        sm_btn_row = QHBoxLayout()
        sm_btn = QPushButton("Import Sleepmeter FE (.csv)...")
        sm_btn.setToolTip("Read a Sleepmeter FE .csv export and merge it into the current log.")
        sm_btn.clicked.connect(self.on_import_sleepmeter)
        color_button(sm_btn, "import_sleepmeter")
        sm_btn_row.addWidget(sm_btn)
        sm_btn_row.addStretch()
        sg.addLayout(sm_btn_row)
        # Remembered at once (working state, see settings_manager).
        self.sm_bedtime_radio.toggled.connect(self._remember_sm_options)
        self.sm_notes_check.toggled.connect(self._remember_sm_options)
        self.sm_ratings_check.toggled.connect(self._remember_sm_options)
        self.sm_skip5_check.toggled.connect(self._remember_sm_options)

        ig.addWidget(subgroup_block("Sleepmeter FE (Android)", sm_group, space_above=False))
        ig.addWidget(subgroup_block("Sleeplog (.txt)", txt_group))

        # --- Export ---
        export_group = QGroupBox("")
        eg = QVBoxLayout(export_group)
        export_row = QHBoxLayout()
        txt_btn = QPushButton("Export Sleeplog (.txt)...")
        txt_btn.setToolTip("Write the whole log as a Sleeplog plain-text file (no notes, "
                           "marks or ratings). The open log keeps its own file.")
        txt_btn.clicked.connect(lambda: self.export_copy(".txt"))
        rows_btn = QPushButton("Selected Sleep log rows...")
        rows_btn.setToolTip("Save the rows selected in the Sleep log as a new .json or .txt "
                            "file (also on the table's right-click menu).")
        rows_btn.clicked.connect(self.on_export_rows)
        chart_btn = QPushButton("Chart as PDF...")
        chart_btn.setToolTip("The sleep chart as a PDF, drawn for the paper: whole log, chart "
                             "selection, the rows on screen or a date range, over as many pages "
                             "as it takes.")
        chart_btn.clicked.connect(lambda: self.on_export_pdf("chart"))
        plots_btn = QPushButton("Graphs as PDF...")
        plots_btn.setToolTip("The Graphs tab as a PDF: its grid on one page, or one plot per page.")
        plots_btn.clicked.connect(lambda: self.on_export_pdf("plots"))
        for b, name in ((txt_btn, "export_sleeplog"), (rows_btn, "export_rows"),
                        (chart_btn, "pdf_chart"), (plots_btn, "pdf_plots")):
            color_button(b, name)
        for b in (rows_btn, txt_btn):
            export_row.addWidget(b)
        export_row.addStretch()
        # Sleepmeter FE first, as under Import; then the Sleeplog files.
        eg.addWidget(subgroup_block("Sleepmeter FE (Android)", self._sm_export_group(),
                                    space_above=False))
        sl_group = QGroupBox("")
        sl_layout = QVBoxLayout(sl_group)
        sl_layout.addLayout(export_row)
        eg.addWidget(subgroup_block("Sleeplog (.txt / .json)", sl_group))
        eg.addWidget(italic_note("Exports write new files; the open log and its file stay as "
                                 "they are."))

        pdf_group = QGroupBox("")
        pg = QVBoxLayout(pdf_group)
        pdf_row = QHBoxLayout()
        pdf_row.addWidget(chart_btn)
        pdf_row.addWidget(plots_btn)
        pdf_row.addStretch()
        pg.addLayout(pdf_row)
        pg.addWidget(italic_note("Rows per page, font sizes: Settings \u2192 PDF export. The "
                                 "progress shows at the bottom of this page."))

        blocks = flow(
            group_block("Import into the current log", import_group, space_above=False),
            group_block("Export", export_group, space_above=False),
            group_block("PDF export", pdf_group, space_above=False),
            reorder=False)
        layout.addLayout(blocks)

        # --- Messages ---
        msg_group = QGroupBox("")
        mg = QVBoxLayout(msg_group)
        self.messages = QPlainTextEdit()
        self.messages.setReadOnly(True)
        mg.addWidget(self.messages)
        layout.addWidget(group_block("Messages", msg_group), stretch=1)

        # PDF export progress, at the bottom; shown only while exporting.
        progress_row = QHBoxLayout()
        self.progress_label = QLabel("")
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(True)
        progress_row.addWidget(self.progress_label)
        progress_row.addWidget(self.progress_bar, 1)
        self.progress_widget = QWidget()
        self.progress_widget.setLayout(progress_row)
        progress_row.setContentsMargins(0, 4, 0, 0)
        policy = self.progress_widget.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # the page doesn't jump when it shows
        self.progress_widget.setSizePolicy(policy)
        self.progress_widget.hide()
        layout.addWidget(self.progress_widget)

        self.update_current_file()

    def _remember_sm_options(self, *_):
        s = self.window.settings
        s.sm_use_bedtime = self.sm_bedtime_radio.isChecked()
        s.sm_include_notes = self.sm_notes_check.isChecked()
        s.sm_include_ratings = self.sm_ratings_check.isChecked()
        s.sm_skip_default_quality = self.sm_skip5_check.isChecked()
        s.save_quiet(("sm_use_bedtime", "sm_include_notes", "sm_include_ratings",
                      "sm_skip_default_quality"))

    # ---------- helpers ----------

    def pdf_progress(self, done: int, total: int):
        """PDF export progress (pdf_export calls it before each page)."""
        self.show_progress(f"Exporting PDF: page {min(done + 1, total)} of {total}", done, total)

    def show_progress(self, text: str, done: int, total: int):
        """The progress bar at the bottom of the tab that's showing: the
        Graphs or Chart tab's (their Export to PDF), the Sleep log's (Open /
        Save), else this page's (open, save, import, export, PDF). No window
        status bar: it appeared on first use and made every tab jump. The
        work runs on this thread, so the bar is repainted at once rather
        than through the event loop."""
        data = getattr(self.window, "data_tab", None)
        row = next((t.status_row for t in (getattr(self.window, "analysis_tab", None),
                                           getattr(self.window, "chart_tab", None))
                    if t is not None and t.isVisible()), None)
        if row is not None:
            # Working from the Graphs or Chart tab (Export to PDF): its own bottom line.
            # (the Chart's has no text, only the bar: the text goes in the bar, short)
            short = text.replace("Exporting PDF: ", "PDF ")
            row.show_progress(text, done, total, None if row.label.isVisible() else short)
        elif data is not None and data.isVisible():
            # Working from the Sleep log tab (Open / Save): its own status line.
            data.status_label.setText(text)
            data.progress_bar.setRange(0, max(total, 1))
            data.progress_bar.setValue(done)
            data.progress_bar.show()
            data.status_label.repaint()
            data.progress_bar.repaint()
        else:
            self.progress_label.setText(text)
            self.progress_bar.setRange(0, max(total, 1))
            self.progress_bar.setValue(done)
            self.progress_widget.show()
            self.progress_widget.repaint()

    def progress_done(self):
        self.progress_widget.hide()
        data = getattr(self.window, "data_tab", None)
        if data is not None:
            data.progress_bar.hide()
        for tab in (getattr(self.window, "analysis_tab", None),
                    getattr(self.window, "chart_tab", None)):
            if tab is not None:
                tab.status_row.hide_progress()

    pdf_progress_done = progress_done

    def _write(self, write, path: str, error_title: str) -> bool:
        """Runs write() (writes `path`) with the progress bar showing; an
        OSError is shown as `error_title`. True = written."""
        self.show_progress(f"Writing {Path(path).name}", 0, 1)
        try:
            write()
        except OSError as e:
            self.progress_done()
            QMessageBox.critical(self, error_title, str(e))
            return False
        self.show_progress(f"Writing {Path(path).name}", 1, 1)
        self.progress_done()
        return True

    def log_message(self, text: str):
        stamp = datetime.now().strftime("%H:%M:%S")
        self.messages.appendPlainText(f"[{stamp}] {text}")
        data = getattr(self.window, "data_tab", None)
        if data is not None:  # the latest also on the Sleep log tab's status line
            data.status_label.setText(f"[{stamp}] {text}")
        graphs = getattr(self.window, "analysis_tab", None)
        if graphs is not None:  # and on the Graphs tab's
            graphs.status_row.set_text(f"[{stamp}] {text}")

    def update_current_file(self):
        log = self.window.log
        src = str(log.source_path) if log.source_path else "(none)"
        label = getattr(self.window, "data_tab", None)
        if label is not None:
            label.file_label.setText(f"{src}  \u2014  {log.entry_count} entries")

    def _start_dir(self) -> str:
        p = self.window.log.source_path or self.window.settings.last_log_path
        return str(Path(p).parent) if p else ""

    def _ask_overlap_mode(self, incoming: SleepLog, what: str) -> str | None:
        """Ask overwrite/skip if `incoming` overlaps the current log.
        Returns MERGE_OVERWRITE, MERGE_SKIP, or None for cancel."""
        n_in, n_mine, span = self.window.log.find_overlaps(incoming)
        if not n_in:
            return MERGE_SKIP  # nothing overlaps; mode doesn't matter
        lo, hi = span
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Overlapping data")
        box.setText(
            f"{n_in} sleep period(s) in {what} overlap {n_mine} existing period(s) "
            f"between {lo.strftime(D())} and {hi.strftime(D())}.")
        box.setInformativeText(
            "Overwrite: remove the overlapping existing entries and use the imported ones.\n"
            "Skip: keep the existing entries and leave out the overlapping imported ones.\n"
            "Non-overlapping data is added either way.")
        overwrite = box.addButton("Overwrite existing", QMessageBox.AcceptRole)
        skip = box.addButton("Skip overlapping", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(skip)
        box.exec()
        clicked = box.clickedButton()
        if clicked is overwrite:
            return MERGE_OVERWRITE
        if clicked is skip:
            return MERGE_SKIP
        return None

    def _merge_into_current(self, incoming: SleepLog, what: str) -> bool:
        mode = self._ask_overlap_mode(incoming, what)
        if mode is None:
            self.log_message(f"Cancelled merging {what}.")
            return False
        self.show_progress(f"Merging {what}", 0, 1)
        res = self.window.log.merge(incoming, mode)
        self.progress_done()
        parts = [f"added {res.added_pairs} sleep period(s)"]
        if res.replaced_pairs:
            parts.append(f"overwrote {res.replaced_pairs} existing")
        if res.skipped_pairs:
            parts.append(f"skipped {res.skipped_pairs} overlapping")
        if res.dropped_dangling:
            parts.append(f"dropped {res.dropped_dangling} unpaired entr(y/ies) that no longer were last")
        self.log_message(f"Merged {what}: " + ", ".join(parts) + ".")
        return True

    def _set_new_log(self, log: SleepLog):
        self.window.log = log
        self._after_change()

    def _after_change(self):
        self.show_progress("Updating the Sleep log", 0, 2)
        self.window.data_tab.reload()
        self.show_progress("Updating the chart and plots", 1, 2)
        self.window.on_log_changed()
        self.update_current_file()
        self.progress_done()

    def _report_parse_warnings(self, result, path):
        if result is not None and result.non_ascending_lines:
            msg = f"Non-ascending timestamps in {Path(path).name} at source line(s): {result.non_ascending_lines}"
            self.log_message(msg)
            QMessageBox.warning(self, "Date order warning", msg)

    def _read_sleeplog(self, path: str):
        self.show_progress(f"Reading {Path(path).name}", 0, 1)
        try:
            log, result = SleepLog.load(path, self.window.settings.records_date_format)
        except (SleepLogError, ValueError, OSError) as e:
            self.progress_done()
            QMessageBox.critical(self, "Read error", f"{Path(path).name}: {e}")
            self.log_message(f"Could not read {path}: {e}")
            return None, None
        finally:
            self.progress_done()
        if result is not None and result.date_order_guessed and result.timestamps:
            # Auto-detect couldn't tell day and month apart (all 12 or less).
            from dateformat import RECORD_FORMATS
            self.log_message(f"{Path(path).name}: every day and month in it is 12 or less, so "
                             f"its dates were read as "
                             f"{RECORD_FORMATS[result.date_order].split(' (')[0].lower()} (as "
                             f"Settings \u2192 Time Zones \u2192 Display). If that's wrong, pick "
                             f"the order under Records and open it again.")
        return log, result

    @staticmethod
    def _tz_text(tz: TimezoneSettings) -> str:
        """A time zone in words, as the Settings tab shows it."""
        if tz.mode == TZMode.IANA:
            return f"{tz.iana_name} (automatic DST)"
        sign = "+" if tz.manual_utc_offset_hours >= 0 else ""
        dst = ", EU DST rule" if tz.manual_dst_rule == DSTRule.EU else ", no DST"
        return f"UTC{sign}{tz.manual_utc_offset_hours} (manual{dst})"

    def _offer_file_timezone(self, samples, name: str):
        """Sleepmeter FE stores the UTC offset with every time. If the Sleep
        logged timezone (Settings) disagrees with any of them, offer a zone
        that fits the whole file. Accepting changes the setting live, like
        an edit on the Settings tab: it is kept after Save Settings."""
        if not samples:
            return
        current = self.window.settings.recording_tz()
        wrong = count_mismatches(current, samples)
        offsets = describe_offsets(samples)
        if not wrong:
            self.log_message(f"Time zone: the file's offsets ({offsets}) match the Records "
                             f"time zone, {self._tz_text(current)}.")
            return
        suggested = suggest_timezone(samples, current)
        intro = (f"{name} was recorded at {offsets}. The Records (the sleep logs) time zone in Settings, "
                 f"{self._tz_text(current)}, disagrees with {wrong} of its {len(samples)} times.")
        if suggested is None:
            self.log_message(f"Time zone: {intro} No single time zone fits the whole file "
                             f"(travel?), so the setting is left as it is.")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Question)
        box.setWindowTitle("Time zone in the file")
        box.setText(intro)
        box.setInformativeText(
            f"Use {self._tz_text(suggested)}, which fits every time in the file?\n\n"
            "It is the time zone the whole log is read in, for DST-correct durations. "
            "The change is kept after Save Settings on the Settings tab.")
        use = box.addButton("Use the file's time zone", QMessageBox.AcceptRole)
        keep = box.addButton("Keep Settings", QMessageBox.RejectRole)
        box.setDefaultButton(use)
        box.exec()
        if box.clickedButton() is not use:
            self.log_message(f"Time zone: kept {self._tz_text(current)} (the file disagrees for "
                             f"{wrong} of {len(samples)} times).")
            return
        settings_tab = self.window.settings_tab
        self.window.settings.set_recording_tz(suggested)
        self.window.apply_time_zones()
        settings_tab.sync_from_settings()
        settings_tab._changed()
        self.log_message(f"Time zone: Records time zone set to {self._tz_text(suggested)}. "
                         f"Save Settings to keep it.")

    # ---------- actions ----------

    def on_load(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open sleep log", self._start_dir(), LOG_FILE_FILTER)
        if not path:
            return
        csv = Path(path).suffix.lower() == ".csv"
        if csv:  # a Sleepmeter FE export: read as by its Import button
            res = self._read_sleepmeter(path)
            log, result = (res.log if res else None), None
        else:
            log, result = self._read_sleeplog(path)
        if log is None:
            return

        if self.window.log.entry_count:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Question)
            box.setWindowTitle("Load sleep log")
            box.setText("The table already has data. Replace it with the loaded file, "
                        "or merge the file into it?")
            replace = box.addButton("Replace", QMessageBox.AcceptRole)
            merge = box.addButton("Merge", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.setDefaultButton(replace)
            box.exec()
            if box.clickedButton() is merge:
                self._report_parse_warnings(result, path)
                if self._merge_into_current(log, Path(path).name):
                    self._after_change()
                return
            if box.clickedButton() is not replace:
                return

        self._report_parse_warnings(result, path)
        if csv:
            log.source_path = Path(path)  # not our format: Save asks for a .json name
        else:
            self.window.settings.last_log_path = path
            self.window.settings.save_quiet(("last_log_path",))
        self._set_new_log(log)
        self.log_message(f"Loaded {log.entry_count} entries from {path}"
                         + (" (Save writes a new .json)" if csv else ""))

    def ask_save_path(self, log: SleepLog, title: str, default: str,
                      first: str = ".json") -> tuple[str, str] | None:
        """The save dialog and its checks for writing `log`: file type
        (extension added if left out), replace, notes/marks lost in .txt,
        non-ascending entries. Returns (path, the name as typed) or None."""
        filters = list(SAVE_FILTERS)
        selected = next((f for f, ext in SAVE_FILTERS.items() if ext == first), filters[0])
        path, chosen = QFileDialog.getSaveFileName(
            self, title, default, ";;".join(filters), selected)
        if not path:
            return None
        typed = path
        path = follow_chosen_type(path, default, chosen)
        path = with_log_extension(path, chosen)
        if path != typed and Path(path).exists():
            # The dialog only asked about the name as typed.
            resp = QMessageBox.question(
                self, "Replace file?",
                f"{Path(path).name} already exists. Replace it?",
                QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
            if resp != QMessageBox.Yes:
                return None
        return (path, typed) if self._save_checks(log, path) else None

    def _save_checks(self, log: SleepLog, path: str) -> bool:
        """Asks before losing notes/marks in .txt or saving non-ascending
        entries. True = go ahead."""
        if path.lower().endswith(".csv") and log.marks:
            resp = QMessageBox.question(
                self, "Marks will be lost",
                "The Sleepmeter FE format can't store marks (Alarm / Delayed). Continue "
                "without them?", QMessageBox.Save | QMessageBox.Cancel)
            if resp != QMessageBox.Save:
                return False
        if path.lower().endswith(".txt") and log.pair_data():
            parts = [w for w, has in (("notes", log.notes), ("marks", log.marks),
                                      ("ratings", log.sleep_quality or log.dreams)) if has]
            what = ", ".join(parts[:-1]) + " and " + parts[-1] if len(parts) > 1 else parts[0]
            resp = QMessageBox.question(
                self, f"{what.capitalize()} will be lost",
                f"The plaintext format can't store {what}. Save as .json instead to keep them, "
                f"or continue and lose the {what}?",
                QMessageBox.Save | QMessageBox.Cancel)
            if resp != QMessageBox.Save:
                return False
        if not log.is_ascending():
            resp = QMessageBox.question(self, "Non-ascending data",
                                         "Some entries are not in ascending order. Save anyway?")
            if resp != QMessageBox.Yes:
                return False
        return True

    def on_save(self, default: str | None = None):
        """Save as: .json (default), .txt or a Sleepmeter FE .csv. A .csv is
        an export: the log keeps its own file."""
        source = self.window.log.source_path
        default = default or (str(source) if source else self._start_dir())
        got = self.ask_save_path(self.window.log, "Save sleep log as", default,
                                 (Path(default).suffix.lower() if default else "") or ".json")
        if got is None:
            return
        path, typed = got
        if path.lower().endswith(".csv"):
            self._write_sleepmeter(self.window.log, path)
            return
        if not self._write(lambda: self.window.log.save(path), path, "Save error"):
            return
        self.window.settings.last_log_path = path
        self.window.settings.save_quiet(("last_log_path",))
        self.update_current_file()
        added = f" (added {Path(path).suffix})" if path != typed else ""
        self.log_message(f"Saved {self.window.log.entry_count} entries to {path}{added}")

    def on_save_current(self):
        """Save to the current file, with the same checks; Save as when the
        log has no file yet."""
        log = self.window.log
        path = str(log.source_path) if log.source_path else ""
        if not path or Path(path).suffix.lower() != ".json":
            # Not in this app's format yet: Save as, with the name as .json.
            self.on_save(str(Path(path).with_suffix(".json")) if path else None)
            return
        if not self._save_checks(log, path):
            return
        if not self._write(lambda: log.save(path), path, "Save error"):
            return
        self.update_current_file()
        self.log_message(f"Saved {log.entry_count} entries to {path}")

    def on_export_rows(self):
        rows = self.window.data_tab.selected_rows()
        if not rows:
            QMessageBox.information(
                self, "Export selected rows",
                "Select rows in the Sleep log first (or a range in the chart, then its "
                "right-click menu: Show selection in Sleep log).")
            return
        self.export_rows(rows)

    def on_export_pdf(self, what: str, chart_range: str | None = None):
        from pdf_export import PdfExportDialog
        if not self.window.log.timestamps:
            QMessageBox.information(self, "Export PDF", "Load or import a sleep log first.")
            return
        PdfExportDialog(self.window, what, self, chart_range).exec()

    def _sm_export_group(self) -> QGroupBox:
        """Export Sleepmeter FE: copies of Settings → Graphs' Ignore naps and
        Ignore short wakes (the same settings, kept in step both ways) and
        the export button."""
        s = self.window.settings
        group = QGroupBox("")
        g = QVBoxLayout(group)
        self.smx_naps_check = QCheckBox("Ignore naps")
        self.smx_naps_check.setToolTip(
            "On: sleeps shorter than the limit are naps and are left out of the export (they "
            "count as awake, as in the stats). Off: every sleep is a record. The same setting "
            "as Settings → Sleep / wake handling → Ignore naps.")
        self.smx_nap_spin = SliderSpinBox()
        self.smx_nap_spin.setRange(5, 600)
        self.smx_nap_spin.setSingleStep(5)
        self.smx_nap_spin.setSuffix(" min")
        # Holes: wakes under the Short wakes limit always go out as holes (as
        # Sleepmeter stores them), whether or not they are ignored in the
        # stats; so only the limit is shown, not the Ignore short wakes box.
        self.smx_merge_check = QCheckBox("Ignore short wakes")
        self.smx_merge_check.hide()
        self.smx_merge_check.setToolTip(
            "Sleeps with a wake shorter than this between them are one Sleepmeter record, "
            "the wakes stored as its holes (minutes after falling asleep, start-end); longer "
            "wakes end the record. The same limit as Settings → Sleep / wake handling → Short "
            "wakes, used here whether or not short wakes are ignored.")
        self.smx_merge_spin = SliderSpinBox()
        self.smx_merge_spin.setRange(1, 120)
        self.smx_merge_spin.setSuffix(" min")
        self.smx_nap_title = QLabel("Naps: shorter than")
        self.smx_merge_title = QLabel("Holes: wakes shorter than")
        for check, spin, title in ((self.smx_naps_check, self.smx_nap_spin, self.smx_nap_title),
                                   (self.smx_merge_check, self.smx_merge_spin,
                                    self.smx_merge_title)):
            holes = check is self.smx_merge_check
            if not holes:
                g.addWidget(check)
            spin.setToolTip(check.toolTip())
            title.setToolTip(check.toolTip())
            line = QHBoxLayout()
            if not holes:
                line.addSpacing(20)  # dependent option, indented under its checkbox
            line.addWidget(spin_slider_inline(title, spin, SpinSlider(spin, live=False),
                                              indent=0 if holes else 20))
            line.addStretch(1)
            g.addLayout(line)
        align_spin_sliders(group)
        self.sync_export_options()
        self.smx_naps_check.toggled.connect(self._on_export_options)
        self.smx_nap_spin.valueChanged.connect(self._on_export_options)
        self.smx_merge_check.toggled.connect(self._on_export_options)
        self.smx_merge_spin.valueChanged.connect(self._on_export_options)
        row = QHBoxLayout()
        btn = QPushButton("Export Sleepmeter FE (.csv)...")
        color_button(btn, "export_sleepmeter")
        btn.setToolTip(
            "Write the whole log as a Sleepmeter FE .csv: one record per sleep (wakes under "
            "the Holes limit as its holes; naps as sleeps unless Ignore naps is on), times with their UTC offset in the "
            "Records zone, bedtime = sleep time, notes and ratings kept. Newest first, as Sleepmeter "
            "writes it.")
        btn.clicked.connect(lambda: self.export_copy(".csv"))
        row.addWidget(btn)
        row.addStretch()
        g.addLayout(row)
        return group

    def sync_export_options(self):
        """Shows the settings' Ignore naps / Ignore short wakes values."""
        s = self.window.settings
        for widget, setter, value in ((self.smx_naps_check, "setChecked", bool(s.ignore_naps)),
                                      (self.smx_nap_spin, "setValue", int(s.nap_max_minutes)),
                                      (self.smx_merge_check, "setChecked", bool(s.merge_wakes)),
                                      (self.smx_merge_spin, "setValue",
                                       int(s.merge_max_minutes))):
            widget.blockSignals(True)
            getattr(widget, setter)(value)
            widget.blockSignals(False)
        self.smx_nap_spin.setEnabled(self.smx_naps_check.isChecked())
        self.smx_nap_title.setEnabled(self.smx_naps_check.isChecked())

    def _on_export_options(self, *_):
        """Drives the Settings tab's own controls, whose handlers apply the
        change everywhere and sync back here."""
        st = self.window.settings_tab
        for mine, theirs, setter, getter in (
                (self.smx_naps_check, st.ignore_naps_check, "setChecked", "isChecked"),
                (self.smx_nap_spin, st.nap_spin, "setValue", "value"),
                (self.smx_merge_check, st.merge_check, "setChecked", "isChecked"),
                (self.smx_merge_spin, st.merge_spin, "setValue", "value")):
            value = getattr(mine, getter)()
            if getattr(theirs, getter)() != value:
                getattr(theirs, setter)(value)
        self.sync_export_options()

    def _write_sleepmeter(self, log: SleepLog, path: str):
        s = self.window.settings
        out = []
        if not self._write(lambda: out.append(export_sleepmeter(
                log, path, self.window.recording_tz, bool(s.sm_include_notes),
                hole_max_minutes=int(s.merge_max_minutes),  # holes also when not ignored
                nap_max_minutes=int(s.nap_max_minutes) if s.ignore_naps else 0)),
                path, "Export error"):
            return
        n = out[0]
        text = f"Exported {n} Sleepmeter FE record{'s' if n != 1 else ''} to {path}"
        self.log_message(text)

    def export_copy(self, ext: str):
        """The whole log as a Sleeplog .txt or a Sleepmeter FE .csv; the open
        log keeps its file."""
        log = self.window.log
        if not log.timestamps:
            QMessageBox.information(self, "Export", "Load or import a sleep log first.")
            return
        start = self._start_dir()
        stem = Path(log.source_path).stem if log.source_path else "sleeplog"
        name = stem + ("_sleepmeter.csv" if ext == ".csv" else ".txt")
        got = self.ask_save_path(log, "Export Sleepmeter FE" if ext == ".csv" else "Export Sleeplog",
                                 str(Path(start) / name) if start else name, ext)
        if got is None:
            return
        path, _typed = got
        if path.lower().endswith(".csv"):
            self._write_sleepmeter(log, path)
            return
        copy = log.subset(range(len(log.timestamps) // 2 + 1))
        if not self._write(lambda: copy.save(path), path, "Export error"):
            return
        text = f"Exported {copy.entry_count} entries to {path}"
        self.log_message(text)

    def export_rows(self, rows: list[int]):
        """Save the Sleep log rows `rows` (pairs) as a new file; the
        current log and its file stay as they are."""
        log = self.window.log.subset(rows)
        if not log.timestamps:
            return
        start = self._start_dir()
        name = f"sleeplog_{log.timestamps[0]:%Y%m%d}-{log.timestamps[-1]:%Y%m%d}.json"
        got = self.ask_save_path(log, "Export selected rows", str(Path(start) / name) if start
                                 else name)
        if got is None:
            return
        path, typed = got
        if path.lower().endswith(".csv"):
            self._write_sleepmeter(log, path)
            return
        if not self._write(lambda: log.save(path), path, "Export error"):
            return
        n = (len(log.timestamps) + 1) // 2
        text = f"Exported {n} row{'s' if n != 1 else ''} ({log.entry_count} entries) to {path}"
        self.log_message(text)

    def on_import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Sleeplog file", self._start_dir(),
                                              TXT_FILE_FILTER)
        if not path:
            return
        log, result = self._read_sleeplog(path)
        if log is None:
            return
        self._report_parse_warnings(result, path)
        log.source_path = None
        if not self.window.log.entry_count:
            src = self.window.log.source_path
            log.source_path = src
            self._set_new_log(log)
            self.log_message(f"Imported {log.entry_count} entries from {path}")
            return
        if self._merge_into_current(log, Path(path).name):
            self._after_change()

    def _read_sleepmeter(self, path: str):
        """Read a Sleepmeter FE .csv, report it in Messages; the result or None."""
        s = self.window.settings
        self.show_progress(f"Reading {Path(path).name}", 0, 1)
        try:
            res = import_sleepmeter(path, use_bedtime=s.sm_use_bedtime, include_notes=s.sm_include_notes,
                                    include_ratings=bool(s.sm_include_ratings),
                                    skip_default_quality=bool(s.sm_skip_default_quality))
        except (SleepmeterImportError, OSError) as e:
            self.progress_done()
            QMessageBox.critical(self, "Sleepmeter FE", str(e))
            self.log_message(f"Sleepmeter FE read failed: {e}")
            return None
        self.progress_done()
        name = Path(path).name
        rated = ""
        if s.sm_include_ratings:
            rated = (f", {len(res.log.sleep_quality)} with a sleep quality, "
                     f"{len(res.log.dreams)} with dreams")
        self.log_message(f"Read {res.cycle_count} of {res.record_count} sleep record(s) from {name}"
                         f" (start = {'bedtime' if s.sm_use_bedtime else 'sleep time'}{rated}).")
        for w in res.warnings:
            self.log_message(f"  Warning: {w}")
        if not res.cycle_count:
            return None
        self._offer_file_timezone(res.tz_samples, name)
        return res

    def on_import_sleepmeter(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Sleepmeter FE export", self._start_dir(),
            "Sleepmeter FE export (*.csv);;All files (*)")
        if not path:
            return
        res = self._read_sleepmeter(path)
        if res is None:
            return
        if not self.window.log.entry_count:
            res.log.source_path = self.window.log.source_path
            self._set_new_log(res.log)
            self.log_message(f"Imported {res.log.entry_count} entries into the empty log. "
                             f"Use Save to write them to a file.")
        elif self._merge_into_current(res.log, Path(path).name):
            self._after_change()
        if res.warnings:
            QMessageBox.warning(self, "Sleepmeter FE import",
                                f"Imported with {len(res.warnings)} warning(s). See Messages for details.")
