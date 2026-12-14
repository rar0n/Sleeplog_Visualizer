"""
Verify log (Sleep log -> Verify log...): a check of the sleep log for
entries that are probably mistakes, after SuperMemo's SleepChart.

verify_log() returns Issue items (table row, kind, text); VerifyDialog
lists them, and a double-click (or Go to row) selects that row in the
Sleep log. Checks, DST-aware through the Records (recording) zone:
  - order: an entry not after the one before it (sleeps overlap, or a
    wake-up before its own sleep)
  - long sleep: a sleep longer than the limit (default 22 h)
  - short sleep: a sleep shorter than the limit (default 0 = off)
  - long wake: awake longer than the limit (default 48 h): a gap in the
    log, or a sleep left out
  - dangling: the last sleep has no wake-up
  - DST gap: a time that doesn't exist in the Records zone (skipped by a
    spring-forward change)
The limits are remembered (quiet keys verify_*).
"""
from __future__ import annotations

from dateformat import DT

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout,
)

from custom_widgets import SliderSpinBox, SpinSlider, spin_slider_inline
from settings_page import italic_note

if TYPE_CHECKING:
    from main_window import MainWindow

KIND_LABELS = {
    "order": "Out of order",
    "long_sleep": "Long sleep",
    "short_sleep": "Short sleep",
    "long_wake": "Long wake",
    "dangling": "No wake-up",
    "dst_gap": "Time skipped by DST",
}


@dataclass(frozen=True)
class Issue:
    row: int    # Sleep log row (pair index)
    kind: str   # KIND_LABELS key
    text: str


def _hm(hours: float) -> str:
    sign = "-" if hours < 0 else ""
    m = int(round(abs(hours) * 60))
    return f"{sign}{m // 60}:{m % 60:02d}"


def verify_log(log, recording_tz, long_sleep_hours: float = 22.0,
               long_wake_hours: float = 48.0, short_sleep_minutes: int = 0) -> list[Issue]:
    """The log's probable mistakes, in log order (see the module doc).
    A limit of 0 turns its check off."""
    ts = log.timestamps
    if not ts:
        return []
    utc = [recording_tz.to_utc(t) for t in ts]
    issues: list[Issue] = []
    fmt = DT()  # Settings -> Time Zones -> Date format
    for i in range(len(ts)):
        row = i // 2
        what = "sleep" if i % 2 == 0 else "wake-up"
        local = recording_tz.from_utc(utc[i])
        if local.replace(tzinfo=None) != ts[i].replace(tzinfo=None):
            issues.append(Issue(row, "dst_gap",
                                f"{what.capitalize()} {ts[i].strftime(fmt)} doesn't exist in the "
                                f"Records zone (a DST change skips it); read as "
                                f"{local.strftime(fmt)}."))
        if i and utc[i] <= utc[i - 1]:
            prev = "its sleep" if i % 2 else "the wake-up before"
            issues.append(Issue(row, "order",
                                f"{what.capitalize()} {ts[i].strftime(fmt)} is not after {prev} "
                                f"({ts[i - 1].strftime(fmt)})."))
    for p in range(len(ts) // 2):
        a, b = 2 * p, 2 * p + 1
        hours = (utc[b] - utc[a]).total_seconds() / 3600.0
        if hours <= 0:
            continue  # already an order issue
        if long_sleep_hours > 0 and hours > long_sleep_hours:
            issues.append(Issue(p, "long_sleep",
                                f"Sleep {_hm(hours)} long ({ts[a].strftime(fmt)} to "
                                f"{ts[b].strftime(fmt)}): over {_hm(long_sleep_hours)}."))
        if short_sleep_minutes > 0 and hours * 60.0 < short_sleep_minutes:
            issues.append(Issue(p, "short_sleep",
                                f"Sleep only {int(round(hours * 60))} min ({ts[a].strftime(fmt)})."))
        if b + 1 < len(ts) and long_wake_hours > 0:
            awake = (utc[b + 1] - utc[b]).total_seconds() / 3600.0
            if awake > long_wake_hours:
                issues.append(Issue(p, "long_wake",
                                    f"Awake {_hm(awake)} after this sleep ({ts[b].strftime(fmt)} to "
                                    f"{ts[b + 1].strftime(fmt)}): a gap in the log, or a sleep "
                                    f"left out?"))
    if len(ts) % 2:
        issues.append(Issue(len(ts) // 2, "dangling",
                            f"The last sleep ({ts[-1].strftime(fmt)}) has no wake-up yet."))
    issues.sort(key=lambda x: x.row)
    return issues


class VerifyDialog(QDialog):
    """Lists verify_log's issues; double-click a line to go to its row."""

    def __init__(self, window: "MainWindow", go_to_row):
        super().__init__(window)
        self.window = window
        self.go_to_row = go_to_row
        self.setWindowTitle("Verify log")
        self.resize(820, 480)
        s = window.settings
        layout = QVBoxLayout(self)
        limits = QHBoxLayout()
        self.spins: dict[str, SliderSpinBox] = {}
        for key, title, lo, hi, suffix, tip in (
                ("verify_long_sleep_hours", "Sleep over", 0, 72, " h",
                 "Sleeps longer than this are listed (0 = off)."),
                ("verify_long_wake_hours", "Awake over", 0, 240, " h",
                 "Wakes longer than this (a gap in the log, or a sleep left out) are listed "
                 "(0 = off)."),
                ("verify_short_sleep_minutes", "Sleep under", 0, 120, " min",
                 "Sleeps shorter than this are listed (0 = off).")):
            spin = SliderSpinBox()
            spin.setRange(lo, hi)
            spin.setSuffix(suffix)
            spin.setSpecialValueText("off")
            spin.setValue(int(getattr(s, key)))
            spin.setToolTip(tip + " Remembered.")
            label = QLabel(title)
            label.setToolTip(spin.toolTip())
            limits.addWidget(spin_slider_inline(label, spin, SpinSlider(spin, live=False)))
            spin.valueChanged.connect(self._on_limits)
            self.spins[key] = spin
        limits.addStretch(1)
        layout.addLayout(limits)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(["Row", "Check", "Details"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.header().setStretchLastSection(True)
        self.tree.setWordWrap(True)
        self.tree.itemDoubleClicked.connect(lambda item, _col: self._go(item))
        layout.addWidget(self.tree, 1)
        layout.addWidget(italic_note(
            "Double-click a line (or Go to row) to select its row in the Sleep log. Fix it "
            "there, then Check again."))
        buttons = QDialogButtonBox()
        self.go_btn = buttons.addButton("Go to row", QDialogButtonBox.ActionRole)
        again = buttons.addButton("Check again", QDialogButtonBox.ActionRole)
        buttons.addButton(QDialogButtonBox.Close)
        self.go_btn.clicked.connect(lambda: self._go(self.tree.currentItem()))
        again.clicked.connect(self.refresh)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def _on_limits(self, *_):
        s = self.window.settings
        for key, spin in self.spins.items():
            setattr(s, key, int(spin.value()))
        s.save_quiet(tuple(self.spins))
        self.refresh()

    def refresh(self):
        s = self.window.settings
        issues = verify_log(self.window.log, self.window.recording_tz,
                            float(s.verify_long_sleep_hours), float(s.verify_long_wake_hours),
                            int(s.verify_short_sleep_minutes))
        self.tree.clear()
        for it in issues:
            item = QTreeWidgetItem([str(it.row + 1), KIND_LABELS[it.kind], it.text])
            item.setData(0, Qt.UserRole, it.row)
            item.setTextAlignment(0, Qt.AlignRight | Qt.AlignVCenter)
            self.tree.addTopLevelItem(item)
        pairs = (len(self.window.log.timestamps) + 1) // 2
        if issues:
            counts: dict[str, int] = {}
            for it in issues:
                counts[it.kind] = counts.get(it.kind, 0) + 1
            parts = ", ".join(f"{KIND_LABELS[k][0].lower()}{KIND_LABELS[k][1:]} {n}"
                              for k, n in counts.items())
            self.summary.setText(f"{len(issues)} possible mistake{'s' if len(issues) != 1 else ''} "
                                 f"in {pairs} rows: {parts}.")
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        else:
            self.summary.setText(f"No problems found in {pairs} rows.")
        self.go_btn.setEnabled(bool(issues))

    def _go(self, item):
        if item is None:
            return
        self.go_to_row(int(item.data(0, Qt.UserRole)))
