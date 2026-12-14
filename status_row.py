"""
StatusRow: the bottom line of a tab: a status text and a progress bar
(left, stretching) and an optional button at the right (the Chart and
Graphs tabs' "Export to PDF..."). The row keeps its height whether the bar
shows or not (the bar keeps its room when hidden), so the content above it
doesn't jump when work starts.

SaveLoadTab.show_progress puts open / save / import / PDF export progress
on the StatusRow of the tab that's showing (MainWindow.status_rows()).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QWidget


class StatusRow(QWidget):
    def __init__(self, button: QPushButton | None = None, text_stretch: int = 1,
                 parent: QWidget | None = None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 0)
        self.label = QLabel("")
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        # A long message is cut at the right instead of widening the window.
        self.label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.bar = QProgressBar()
        self.bar.setTextVisible(True)
        self.bar.setMaximumHeight(18)
        policy = self.bar.sizePolicy()
        policy.setRetainSizeWhenHidden(True)  # no jump when it shows
        self.bar.setSizePolicy(policy)
        self.bar.hide()
        row.addWidget(self.label, text_stretch)
        row.addWidget(self.bar, 1)
        self.button = button
        if button is not None:
            row.addSpacing(8)
            row.addWidget(button)
        # Height of the tallest child, also with the bar hidden.
        self.setMinimumHeight(max(self.bar.sizeHint().height(),
                                  button.sizeHint().height() if button else 0,
                                  self.label.sizeHint().height()) + 2)

    def show_progress(self, text: str, done: int, total: int, fmt: str | None = None):
        """Shows `text` and the bar at done / total, painted at once (the
        work runs on the GUI thread, so the event loop doesn't get to it)."""
        self.label.setText(text)
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(done)
        self.bar.setFormat(fmt if fmt is not None else "%p%")
        self.bar.show()
        self.label.repaint()
        self.bar.repaint()

    def hide_progress(self, text: str | None = None):
        self.bar.hide()
        if text is not None:
            self.label.setText(text)

    def set_text(self, text: str):
        self.label.setText(text)
        self.label.setToolTip(text)
