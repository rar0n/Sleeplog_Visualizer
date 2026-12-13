"""
Building blocks for "page" layouts (the Settings tab, and the Import / Export
tab): titled blocks at three levels, FlowLayouts that put blocks side by
side when there is room, the Level 2 width grid, and italic notes.
Follows DirComp's Settings tab (docs/New-project-GUI-conventions.md, s. 3).

Title levels (sizes in constants.py):
  1 = section  (18 pt): big area, e.g. "Global Settings"; title on a line of its own.
  2 = group    (12 pt): a block of related controls inside its section's frame.
  3 = subgroup (10 pt): a block nested in a Level 2 block.
The title is a real QLabel above a title-less QGroupBox(""). Each title has
an empty band above it as tall as the title (Level 1: two bands), except the
very first title on a page (space_above=False). Level 2/3 blocks keep their
band also when first in their frame, so a block that wraps to a new line
is set apart the same way. Nesting a level inside the
frame of the level above gives the indent.

Width grid (L2Grid): Level 2 blocks get one of the width classes
full / two_thirds / half / third of a base width B, with the flow gap g
taken out, so that 2/3 + 1/3, 1/2 + 1/2 or three 1/3 fill a row exactly:
third = (B - 2g)/3, half = (B - g)/2, 2/3 = 2*third + g.
"""
from __future__ import annotations

from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import QGroupBox, QLabel, QVBoxLayout, QWidget

from constants import (
    BLOCK_GAP, GROUP_TITLE_PT, NOTE_OBJECT_NAME, SECTION_TITLE_PT, SUBGROUP_TITLE_PT,
)
from custom_widgets import FlowLayout, SliderDoubleSpinBox, SliderSpinBox


def titled_block(title: str, content: QWidget, pt: int, space_above: bool, bands: int = 1) -> QWidget:
    """A bold `pt`-point title label directly above `content`, with `bands`
    title-heights of empty space above the title when `space_above`."""
    container = QWidget()
    layout = QVBoxLayout(container)
    font = QFont(container.font())
    font.setPointSizeF(float(pt))
    font.setBold(True)
    top = QFontMetrics(font).height() * bands if space_above else 0
    layout.setContentsMargins(0, top, 0, 0)
    layout.setSpacing(4)
    header = QLabel(title)
    header.setFont(font)
    layout.addWidget(header)
    layout.addWidget(content)
    return container


def section(title: str, group: QGroupBox, space_above: bool = True) -> QWidget:
    """Level 1: a section title above its (title-less) frame."""
    return titled_block(title, group, SECTION_TITLE_PT, space_above, bands=2)


def group_block(title: str, group: QGroupBox, space_above: bool = True) -> QWidget:
    """Level 2: a block of related controls inside a section's frame."""
    return titled_block(title, group, GROUP_TITLE_PT, space_above)


def subgroup_block(title: str, group: QWidget, space_above: bool = True) -> QWidget:
    """Level 3: a block nested in a Level 2 block."""
    return titled_block(title, group, SUBGROUP_TITLE_PT, space_above)


def flow(*blocks: QWidget, reorder: bool = True, pin_first: bool = True) -> FlowLayout:
    """A FlowLayout for a frame's blocks: side by side while there is room,
    wrapping when there isn't, in the arrangement with the least height.
    reorder=False where the order means something."""
    layout = FlowLayout(h_spacing=BLOCK_GAP, reorder=reorder, pin_first=pin_first)
    for block in blocks:
        layout.addWidget(block)
    return layout


def frame_with_flow(*blocks: QWidget, reorder: bool = True) -> tuple[QGroupBox, FlowLayout]:
    """A title-less section frame holding a FlowLayout with `blocks`."""
    frame = QGroupBox("")
    outer = QVBoxLayout(frame)
    layout = flow(*blocks, reorder=reorder)
    outer.addLayout(layout)
    return frame, layout


def italic_note(text: str) -> QLabel:
    """A short italic, word-wrapped explanation under a block, in the
    theme's note color (styled through the app stylesheet, themes.py)."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName(NOTE_OBJECT_NAME)
    return label


class L2Grid:
    """Collects Level 2 blocks with their width class, then fixes their
    widths in one pass (apply), once everything on the page is built.

    The base width B is the natural width of the base block(s) times how
    many of them fill a row (e.g. a "half" block: B = 2 * w + gap), so the
    block whose content needs the most room decides the grid."""

    CLASSES = ("full", "two_thirds", "half", "third")

    def __init__(self, gap: int = BLOCK_GAP):
        self.gap = gap
        self._blocks: list[tuple[QWidget, str]] = []
        self.widths: dict[str, int] = {}

    def block(self, title: str, group: QGroupBox, width_class: str, space_above: bool = True) -> QWidget:
        assert width_class in self.CLASSES, width_class
        block = group_block(title, group, space_above)
        self._blocks.append((block, width_class))
        return block

    def _base_from(self, block: QWidget, width_class: str) -> int:
        block.ensurePolished()
        w = max(block.sizeHint().width(), block.minimumSizeHint().width())
        g = self.gap
        if width_class == "full":
            return w
        if width_class == "half":
            return 2 * w + g
        if width_class == "third":
            return 3 * w + 2 * g
        return (3 * (w - g)) // 2 + 2 * g  # two_thirds = 2*third + g

    def apply(self, page: QWidget):
        standardize_spin_widths(page)
        if not self._blocks:
            return
        base = max(self._base_from(b, c) for b, c in self._blocks)
        g = self.gap
        third = (base - 2 * g) // 3
        self.widths = {
            "full": base,
            "half": (base - g) // 2,
            "third": third,
            "two_thirds": 2 * third + g,
        }
        for block, width_class in self._blocks:
            block.setFixedWidth(self.widths[width_class])


def standardize_spin_widths(page: QWidget):
    """Every slider spin box on `page` gets one standard width -- what
    "100%" needs (three digits and a unit) -- so columns line up. A spin box
    whose values need more keeps its own (wider) width."""
    spins = page.findChildren(SliderSpinBox) + page.findChildren(SliderDoubleSpinBox)
    if not spins:
        return
    reference = SliderSpinBox(page)
    reference.setRange(0, 100)
    reference.setSuffix("%")
    reference.hide()  # measuring only; never shown
    reference.ensurePolished()
    standard = reference.sizeHint().width()
    reference.deleteLater()
    for spin in spins:
        spin.ensurePolished()
        spin.setFixedWidth(max(standard, spin.sizeHint().width()))
