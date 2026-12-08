"""
Color settings widgets for the Settings tab: ColorSwatch (one color button)
and ColorTable (a block's table of Item | Fg | Bg swatches, built from one
themes.COLOR_TABLES entry). See docs/New-project-GUI-conventions.md s. 2.

Neither widget stores a color. A swatch reads the live value through its
`get_hex` callable every time it paints, so after a bulk change (theme
switch, Load Settings, Reload Defaults) ColorTable.refresh() -- a plain
repaint -- shows the new values. A pick calls `on_pick(dotted, hex)`,
which the Settings tab turns into settings.set_color + apply_theme.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractItemView, QColorDialog, QHBoxLayout, QHeaderView, QLineEdit, QPushButton,
    QSizePolicy, QTableWidget, QTableWidgetItem, QWidget,
)

from constants import SWATCH_PX
from custom_widgets import set_wheel_needs_focus
from themes import INLINE_COLORS, ColorRow, disabled_fade, fade

# Width of the Fg / Bg columns: a swatch plus some air.
_SWATCH_COLUMN_PX = SWATCH_PX + 18
# Width the table asks for in the page grid; it is then fitted to its block.
_TABLE_HINT_WIDTH = 220


class ColorSwatch(QPushButton):
    """A small flat square button showing a color. Clicking opens Qt's own
    color dialog (not the native one: it has "Pick Screen Color", and its
    custom-color editor starts from the current color) with the current
    color preloaded. Disabled, the color fades toward the window
    background like every other disabled control."""

    def __init__(self, get_hex: Callable[[], str], on_pick: Callable[[str], None],
                 title: str = "Pick a color", parent=None, height: int | None = None):
        super().__init__(parent)
        self._get_hex = get_hex
        self._on_pick = on_pick
        self._title = title
        self.setFixedSize(SWATCH_PX, height or SWATCH_PX)
        self.setFlat(True)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._pick)

    def current(self) -> QColor:
        return QColor(self._get_hex())

    def paintEvent(self, _event):
        painter = QPainter(self)
        color = self.current()
        border = self.palette().color(QPalette.WindowText)
        if not self.isEnabled():
            window = self.palette().color(QPalette.Window)
            color = fade(color, window, disabled_fade())
            border = fade(border, window, disabled_fade())
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.fillRect(rect, color)
        pen = QPen(border)
        pen.setWidth(2 if self.hasFocus() else 1)
        painter.setPen(pen)
        painter.drawRect(rect)
        painter.end()

    def _pick(self):
        dialog = QColorDialog(self.current(), self)
        dialog.setWindowTitle(self._title)
        dialog.setOption(QColorDialog.DontUseNativeDialog, True)
        dialog.setCurrentColor(self.current())
        # Qt gives the first Basic colors cell (black) the focus frame, which
        # looks like the selected color. Put the focus in the HTML field
        # instead, with the current color's hex selected.
        QTimer.singleShot(0, lambda: _focus_html_field(dialog))
        if dialog.exec() != QColorDialog.Accepted:
            return
        picked = dialog.selectedColor()
        if picked.isValid():
            self._on_pick(picked.name())
        try:
            self.update()
        except RuntimeError:
            pass  # the pick rebuilt the page and this button is gone


def _focus_html_field(dialog: QColorDialog):
    """Focus the color dialog's HTML (#rrggbb) field, text selected."""
    for edit in dialog.findChildren(QLineEdit):
        if edit.text().startswith("#"):
            edit.setFocus(Qt.OtherFocusReason)
            edit.selectAll()
            return


def _centered(widget: QWidget) -> QWidget:
    cell = QWidget()
    layout = QHBoxLayout(cell)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(widget, 0, Qt.AlignCenter)
    return cell


class ColorTable(QTableWidget):
    """Item | Fg | Bg for the rows of one color table (rows with
    in_use=False are left out). Shows every row, so it never scrolls: the
    height fits the rows, scrollbars are off, and the Item column stretches
    to the width the block gives it (elided if narrow)."""

    def __init__(self, rows: list[ColorRow], get_hex: Callable[[str], str],
                 on_pick: Callable[[str, str], None]):
        super().__init__(0, 3)
        self.rows = [r for r in rows if r.in_use
                     and not all(k in INLINE_COLORS for k in (r.fg, r.bg) if k)]
        self.setHorizontalHeaderLabels(["Item", "Fg", "Bg"])
        self.horizontalHeaderItem(1).setToolTip("Foreground: text, lines and marks.")
        self.horizontalHeaderItem(2).setToolTip("Background: areas and fills.")
        self.verticalHeader().hide()
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setTextElideMode(Qt.ElideRight)
        self.setWordWrap(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Safety net only: the table shows all its rows, so there is
        # nothing to scroll; this keeps a wheel tick over it scrolling the
        # page even if a row ever ends up clipped.
        set_wheel_needs_focus(self)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2):
            header.setSectionResizeMode(col, QHeaderView.Fixed)
            header.resizeSection(col, _SWATCH_COLUMN_PX)
        header.setHighlightSections(False)
        row_height = SWATCH_PX + 8
        self.verticalHeader().setDefaultSectionSize(row_height)
        self.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)

        self.swatches: list[ColorSwatch] = []
        self.setRowCount(len(self.rows))
        for i, row in enumerate(self.rows):
            item = QTableWidgetItem(row.label)
            item.setToolTip(row.tooltip)
            self.setItem(i, 0, item)
            for col, dotted in ((1, row.fg), (2, row.bg)):
                if dotted is None:
                    continue
                part = "Fg" if col == 1 else "Bg"
                swatch = ColorSwatch(
                    lambda d=dotted: get_hex(d),
                    lambda value, d=dotted: on_pick(d, value),
                    title=f"{row.label} ({part})")
                swatch.setToolTip(f"{row.label} ({part}): {row.tooltip}")
                self.setCellWidget(i, col, _centered(swatch))
                self.swatches.append(swatch)
        self.setFixedHeight(self._content_height())

    def _content_height(self) -> int:
        rows = sum(self.rowHeight(i) for i in range(self.rowCount()))
        return rows + self.horizontalHeader().sizeHint().height() + 2 * self.frameWidth()

    def sizeHint(self) -> QSize:
        return QSize(_TABLE_HINT_WIDTH, self._content_height())

    def minimumSizeHint(self) -> QSize:
        return QSize(3 * _SWATCH_COLUMN_PX, self._content_height())

    def refresh(self):
        """Repaint every swatch from the live values (after a bulk change)."""
        for swatch in self.swatches:
            swatch.update()
