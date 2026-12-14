"""
Reusable widgets and app-wide input filters, copied from DirComp's
custom_widgets.py (rar0n/DirComp) with only the parts this app uses:

- SliderSpinBox / SliderDoubleSpinBox + SpinSlider: a spin box with a
  slider (and a step button at each end) that follows it, even when the
  spin box is set from code under blockSignals. spin_slider_inline /
  spin_slider_cell / spin_row_strip place them in a row.
- Tooltips: install_wrapped_tooltips() wraps every plain-text tooltip at
  about 56 characters, so no setToolTip call wraps by hand.
- Wheel guard: install_spinbox_wheel_guard() makes spin boxes, combo boxes
  (and lists/tables marked with set_wheel_needs_focus) take the mouse wheel
  only once they have focus; while just hovered, the wheel scrolls the page.
  Sliders follow the same rule through _FocusWheelSlider.
- FlowLayout: the Settings page's layout engine -- blocks side by side
  when there is room, stacked when not, in the arrangement with the least
  height (see its docstring).

Both install_* functions are called from main.py right after the
QApplication is created, before any window is built.
"""

import textwrap

from PySide6.QtCore import Qt, QPoint, QObject, QEvent, QRect, QSize
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QAbstractItemView, QComboBox, QStyle,
    QLabel, QStyleOptionSlider, QStylePainter, QToolTip, QWidget,
    QDoubleSpinBox, QHBoxLayout, QLayout, QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout,
)

from themes import disabled_fade




# ------------------------------------------------ spin boxes with sliders

# Slider width rule (see SpinSlider._apply_width): every slider's
# slide area is the same _SPIN_SLIDER_WIDTH px (the two end buttons come
# on top of that), whatever its spin box's range -- so a column of them
# lines up. A huge range (800-5000, 2-500) therefore has fewer pixels
# than values and leans on its arrow buttons, the spin box itself and,
# where it makes sense, a coarser slider_step.
_SPIN_SLIDER_WIDTH = 210
# Left indent (px) of a slider that sits under its spin box's title: none,
# it lines up with the title's left edge.
SPIN_SLIDER_INDENT = 0
_SPIN_SLIDER_MIN_HEIGHT = 22


class _SliderHost:
    """Mixin for SliderSpinBox/SliderDoubleSpinBox: tells every attached
    SpinSlider whenever the spin box changes. valueChanged alone is not
    enough -- this app sets spin boxes from code under blockSignals()
    in several places (selection tint, hover opacity, the file-list
    split following its splitter handle, ...), which would leave a
    signal-driven slider showing a stale position. Python-level
    setValue/setRange/setToolTip/... overrides see those calls regardless
    of blocked signals (enabled state, being an event, comes through
    changeEvent); user edits (typing, arrows, wheel) come through
    valueChanged instead, which SpinSlider is connected to as well.
    """

    _sliders = None

    def attach_slider(self, slider):
        if self._sliders is None:
            self._sliders = []
        self._sliders.append(slider)

    def _notify_sliders(self, state_only: bool = False):
        for slider in list(self._sliders or ()):
            try:
                if state_only:
                    slider.mirror_spin_state()
                else:
                    slider.sync_from_spin()
            except RuntimeError:  # slider's C++ object already gone (UI rebuild)
                self._sliders.remove(slider)

    def setValue(self, value):
        super().setValue(value)
        self._notify_sliders()

    def setRange(self, minimum, maximum):
        super().setRange(minimum, maximum)
        self._notify_sliders()

    def setMinimum(self, minimum):
        super().setMinimum(minimum)
        self._notify_sliders()

    def setMaximum(self, maximum):
        super().setMaximum(maximum)
        self._notify_sliders()

    def setToolTip(self, text):
        super().setToolTip(text)
        self._notify_sliders(state_only=True)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.EnabledChange:
            self._notify_sliders(state_only=True)


class SliderSpinBox(_SliderHost, QSpinBox):
    """QSpinBox that a SpinSlider can follow -- otherwise identical."""


class SliderDoubleSpinBox(_SliderHost, QDoubleSpinBox):
    """QDoubleSpinBox that a SpinSlider can follow -- otherwise identical."""


class _FocusWheelSlider(QSlider):
    """Horizontal slider that only takes the mouse wheel while it has
    keyboard focus (click or Tab to it). The Settings tab is one long
    scroll area, and a slider that grabs every wheel tick passing over
    it makes scrolling the page change settings by accident; unfocused,
    the wheel is handed on so the page scrolls instead.

    While disabled, its track is also tinted toward the GUI background
    by the theme's Disabled fade (themes.disabled_fade()), so the whole
    slider reads as disabled -- the style itself only dims the handle, and the end
    buttons' arrows (SpinSlider) dim on their own."""

    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setFocusPolicy(Qt.StrongFocus)

    def paintEvent(self, event):
        if self.isEnabled():
            super().paintEvent(event)
            return
        # Groove first, the tint over just the groove, then the handle
        # on top of that -- so only the track fades, not the handle.
        painter = QStylePainter(self)
        style = self.style()
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        handle_only = QStyleOptionSlider(opt)
        handle_only.subControls = QStyle.SC_SliderHandle
        opt.subControls = QStyle.SC_SliderGroove | QStyle.SC_SliderTickmarks
        painter.drawComplexControl(QStyle.CC_Slider, opt)
        groove = style.subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        tint = QColor(self.palette().color(QPalette.Window))
        tint.setAlphaF(disabled_fade())
        painter.fillRect(groove, tint)
        painter.drawComplexControl(QStyle.CC_Slider, handle_only)
        painter.end()

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class SpinSlider(QWidget):
    """A slider with a small step button at each end, bound two-way to
    an existing SliderSpinBox/SliderDoubleSpinBox (which stays in charge:
    same object, same valueChanged signal, same range -- every existing
    handler, setValue/blockSignals call and settings load keeps working
    exactly as before, and the slider just follows). The buttons step by
    the spin box's own singleStep and are as tall as the spin box itself,
    since the spin box's built-in arrows are too small to hit
    comfortably. Enabled state and tooltip are mirrored from the spin
    box, so greying one greys the other.

    slider_step: distance between slider positions, in spin box units
    (default: 1 for a QSpinBox, one last-decimal for a QDoubleSpinBox).
    A coarser one (e.g. 50 on an 800-5000 px range) keeps the slider
    from needing pixel precision; the buttons and the spin box still
    give the fine steps.

    live: True applies every step of a drag right away. False shows the
    new number in the spin box while dragging but holds back its
    valueChanged until the handle is released -- for settings whose
    handler is expensive (re-fonting or re-binning whole views).
    Clicks on the groove, the arrow buttons and the keyboard always
    apply immediately either way.

    Width: always _SPIN_SLIDER_WIDTH (see there); `width` overrides it.

    min_width: makes the slider shrinkable -- `width` (or the default) is
    then its full width, which it gets whenever there's room, and a
    narrowing layout squeezes its groove down to `min_width` before
    anything else (for a slider in a row that has to narrow with the
    window, like the Main tab's Quick Options)."""

    def __init__(self, spin, width: int = None, slider_step: float = None,
                 live: bool = True, parent=None, min_width: int = None):
        super().__init__(parent)
        if not isinstance(spin, _SliderHost):
            raise TypeError("SpinSlider needs a SliderSpinBox or SliderDoubleSpinBox")
        self._spin = spin
        self._is_double = isinstance(spin, QDoubleSpinBox)
        self._step = slider_step or (10 ** -spin.decimals() if self._is_double else 1)
        self._width_override = width
        self._min_width = min_width
        self._live = live
        self._pending_release = False

        size = max(spin.sizeHint().height(), _SPIN_SLIDER_MIN_HEIGHT)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self._down_button = self._make_step_button(Qt.LeftArrow, -1, size)
        self._slider = _FocusWheelSlider(self)
        self._slider.setFixedHeight(size)
        self._up_button = self._make_step_button(Qt.RightArrow, +1, size)
        layout.addWidget(self._down_button)
        layout.addWidget(self._slider)
        layout.addWidget(self._up_button)
        if min_width is None:
            self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        else:
            self._slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._slider.valueChanged.connect(self._on_slider_moved)
        self._slider.sliderReleased.connect(self._on_slider_released)
        spin.valueChanged.connect(self.sync_from_spin)
        spin.attach_slider(self)
        self.sync_from_spin()
        self.mirror_spin_state()

    def _make_step_button(self, arrow, direction: int, size: int) -> QToolButton:
        button = QToolButton(self)
        button.setArrowType(arrow)
        button.setFixedSize(size, size)
        button.setFocusPolicy(Qt.NoFocus)
        button.setAutoRepeat(True)
        button.setAutoRepeatDelay(350)
        button.setAutoRepeatInterval(60)
        button.clicked.connect(lambda _checked=False, d=direction: self._spin.stepBy(d))
        return button

    # -- value <-> slider position. Positions are 0..n (n = range / step),
    # so one integer slider serves int and float spin boxes alike.

    def _to_position(self, value) -> int:
        return int(round((value - self._spin.minimum()) / self._step))

    def _to_value(self, position: int):
        spin = self._spin
        value = spin.minimum() + position * self._step
        value = min(max(value, spin.minimum()), spin.maximum())
        return round(value, spin.decimals()) if self._is_double else int(round(value))

    def sync_from_spin(self, *_):
        """Range + position from the spin box, without emitting anything.
        Called on every spin box change (see _SliderHost) and by its
        valueChanged."""
        top = max(1, self._to_position(self._spin.maximum()))
        slider = self._slider
        slider.blockSignals(True)
        if slider.maximum() != top:
            slider.setRange(0, top)
            slider.setPageStep(max(1, top // 10))
        slider.setValue(self._to_position(self._spin.value()))
        slider.blockSignals(False)
        self._apply_width(top)

    def mirror_spin_state(self):
        self.setEnabled(self._spin.isEnabled())
        self.setToolTip(self._spin.toolTip())

    def _apply_width(self, top: int):
        width = self._width_override or _SPIN_SLIDER_WIDTH
        if self._min_width is not None:
            # Shrinkable: full width at most, min_width at least; the
            # whole control is capped too, so extra room isn't spread
            # out between the slider and its buttons.
            if self._slider.maximumWidth() != width:
                self._slider.setMinimumWidth(min(self._min_width, width))
                self._slider.setMaximumWidth(width)
                buttons = self._down_button.width() + self._up_button.width()
                self.setMaximumWidth(width + buttons + 2 * self.layout().spacing())
            return
        if self._slider.width() != width or self._slider.minimumWidth() != width:
            self._slider.setFixedWidth(width)

    def _on_slider_moved(self, position: int):
        value = self._to_value(position)
        if not self._live and self._slider.isSliderDown():
            # Dragging: update the number, hold the handlers back until release.
            self._pending_release = True
            self._spin.blockSignals(True)
            self._spin.setValue(value)
            self._spin.blockSignals(False)
            return
        self._spin.setValue(value)
        self.sync_from_spin()  # snaps the handle back if the value was clamped

    def _on_slider_released(self):
        if self._pending_release:
            self._pending_release = False
            self._spin.valueChanged.emit(self._spin.value())


def spin_slider_cell(title, spin, slider: "SpinSlider") -> QWidget:
    """[title][spin box] on one line with the slider on a line of its
    own underneath, lined up with the title's left edge
    (SPIN_SLIDER_INDENT = 0) -- the layout for a spin box that shares
    its line with other controls.
    `title` is the spin box's QLabel (or None). Add the returned cell to
    the row with Qt.AlignTop, and put the row's other controls through
    spin_row_strip so they line up with the spin box's own line."""
    cell = QWidget()
    outer = QVBoxLayout(cell)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(2)
    top = QHBoxLayout()
    top.setContentsMargins(0, 0, 0, 0)
    if title is not None:
        top.addWidget(title)
    top.addWidget(spin)
    top.addStretch(1)
    outer.addLayout(top)
    below = QHBoxLayout()
    below.setContentsMargins(0, 0, 0, 0)
    below.addSpacing(SPIN_SLIDER_INDENT)
    below.addWidget(slider)
    below.addStretch(1)
    outer.addLayout(below)
    return cell


def spin_slider_inline(title, spin, slider: "SpinSlider", spacing: int = 12,
                       indent: int = 0) -> QWidget:
    """[title][spin box][slider] all on one line -- the layout for a
    spin box that is the only one on its row and sits at the end of it
    (nothing follows it), so the slider has room next to it instead of
    below. `title` is the spin box's QLabel (or None). The row's other
    controls just go into the row layout directly, all vertically
    centered (use Qt.AlignVCenter when adding the returned widget)."""
    cell = QWidget()
    layout = QHBoxLayout(cell)
    layout.setContentsMargins(0, 0, 0, 0)
    if title is not None:
        layout.addWidget(title, 0, Qt.AlignVCenter)
    layout.addWidget(spin, 0, Qt.AlignVCenter)
    layout.addSpacing(spacing)
    layout.addWidget(slider, 0, Qt.AlignVCenter)
    # For align_spin_sliders(): this row's parts, and how far the row is
    # indented in front of the cell (a dependent option under its checkbox).
    cell.spin_title, cell.spin_box, cell.spin_indent = title, spin, indent
    return cell


def align_spin_sliders(root: QWidget):
    """Line up every spin_slider_inline row under `root`: all titles get the
    same width (the widest, less each row's indent) and all spin boxes the
    widest spin box's width, so the spin boxes and their (equal, 200 px)
    sliders sit right above each other, also across stacked blocks."""
    rows = [w for w in root.findChildren(QWidget) if hasattr(w, "spin_title")]
    titled = [c for c in rows if c.spin_title is not None]
    if titled:
        title_w = max(c.spin_title.sizeHint().width() + c.spin_indent for c in titled)
        for c in titled:
            c.spin_title.setFixedWidth(title_w - c.spin_indent)
    cells = [c for c in rows if getattr(c, "spin_box", None) is not None]
    if cells:
        # A spin box with a slider next to it drops its own up/down arrows
        # (the slider's end buttons step it; wheel and keys still work), and
        # all get the width of the widest text (prefix, value, suffix) any
        # of them can show, so the sliders have room to show their handle
        # at both ends.
        for c in cells:
            if getattr(c.spin_box, "_sliders", None):
                c.spin_box.setButtonSymbols(QAbstractSpinBox.NoButtons)
        spin_w = max(_spin_text_width(c.spin_box) for c in cells)
        for c in cells:
            c.spin_box.setFixedWidth(spin_w)


def _spin_text_width(spin) -> int:
    """The width a spin box needs for its longest text, plus its frame and
    (when it shows them) its arrow buttons."""
    fm = spin.fontMetrics()
    texts = [spin.textFromValue(v) for v in (spin.minimum(), spin.maximum(), spin.value())]
    text = max(fm.horizontalAdvance(spin.prefix() + t + spin.suffix()) for t in texts)
    buttons = 0 if spin.buttonSymbols() == QAbstractSpinBox.NoButtons else 20
    return text + 14 + buttons


def titled_row(title, *items, spacing: int = 6, indent: int = 0) -> QWidget:
    """[title][items...] on one line, the title in the same column as the
    spin_slider_inline titles (align_spin_sliders lines them up), so rows of
    color swatches or combo boxes start where the spin boxes do. `items`
    are widgets, strings (small labels) or ints (extra spacing). A string
    starting with "!" is an invisible label that keeps its width, so a
    lone swatch can line up with a labelled one on the next line. An
    expanding widget (a SpinSlider made with min_width) takes the rest of
    the line; add the row without a trailing stretch then."""
    cell = QWidget()
    layout = QHBoxLayout(cell)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    layout.addWidget(title, 0, Qt.AlignVCenter)
    for item in items:
        if isinstance(item, int):
            layout.addSpacing(item)
        elif isinstance(item, str):
            label = QLabel(item.lstrip("!"))
            if item.startswith("!"):
                policy = label.sizePolicy()
                policy.setRetainSizeWhenHidden(True)
                label.setSizePolicy(policy)
                label.hide()
            layout.addWidget(label, 0, Qt.AlignVCenter)
        else:
            grows = item.sizePolicy().horizontalPolicy() == QSizePolicy.Expanding
            layout.addWidget(item, 1 if grows else 0, Qt.AlignVCenter)
    cell.spin_title, cell.spin_box, cell.spin_indent = title, None, indent
    return cell


def spin_row_strip(like_spin, *items, spacing: int = 6) -> QWidget:
    """The other controls of a row that also holds a spin_slider_cell,
    in one strip as tall as `like_spin` with each item vertically
    centered -- so they sit level with the spin box's own line rather
    than centered on the (taller) cell. `items` are widgets, or ints for
    extra spacing. Add the strip to the row with Qt.AlignTop."""
    strip = QWidget()
    layout = QHBoxLayout(strip)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for item in items:
        if isinstance(item, int):
            layout.addSpacing(item)
        else:
            layout.addWidget(item, 0, Qt.AlignVCenter)
    strip.setMinimumHeight(like_spin.sizeHint().height())
    return strip


# --------------------------------------------------------------- tooltips

_TOOLTIP_WRAP_WIDTH = 56


def _wrap_tooltip(text: str, width: int = _TOOLTIP_WRAP_WIDTH) -> str:
    """Plain tooltip text with hard line breaks at word boundaries, so
    a long one shows as a compact block about `width` characters wide
    instead of one very long line. Line breaks already in the text are
    kept as they are; a single word longer than the width (a path, say)
    is left whole rather than chopped."""
    lines = []
    for paragraph in text.split("\n"):
        lines.extend(
            textwrap.wrap(paragraph, width=width, break_long_words=False, break_on_hyphens=False)
            or [""]
        )
    return "\n".join(lines)


class _WrappedToolTipFilter(QObject):
    """Application-wide event filter that shows every plain-text
    tooltip -- a widget's own toolTip(), or a table/tree item's
    ToolTipRole -- through _wrap_tooltip, so no individual setToolTip
    call anywhere in the app needs to wrap its own text. Rich-text
    tooltips (starting with a tag) are left to Qt, which lays those
    out itself; tooltips with nothing to show fall through to the
    normal handling (including the item views' elided-text tooltips)."""

    def eventFilter(self, obj, event):
        if event.type() != QEvent.ToolTip or not isinstance(obj, QWidget):
            return False
        text = obj.toolTip()
        duration = obj.toolTipDuration()
        rect = QRect()
        if not text:
            # Item views deliver the event to their viewport, which has
            # no tooltip of its own -- the text lives on the item under
            # the cursor.
            view = obj.parent()
            if isinstance(view, QAbstractItemView) and obj is view.viewport():
                index = view.indexAt(event.pos())
                if index.isValid():
                    text = index.data(Qt.ToolTipRole) or ""
        if not text or text.lstrip().startswith("<"):
            return False
        QToolTip.showText(event.globalPos(), _wrap_tooltip(text), obj, rect, duration)
        return True


_tooltip_filter = None


class _SpinBoxWheelGuard(QObject):
    """Application-wide event filter that makes every spin box (plain
    QSpinBox/QDoubleSpinBox and the Slider* ones alike, wherever in the
    app they live) take the mouse wheel only while it has keyboard
    focus (click or Tab into it) -- the same rule _FocusWheelSlider
    follows. Without this a wheel tick passing over a spin box, e.g.
    while scrolling the Settings tab, changes its value by accident.

    Two parts. Spin boxes are polished with StrongFocus instead of
    Qt's default WheelFocus: with WheelFocus the very first wheel tick
    over an unfocused box would hand it focus (and the next tick then
    spin it). And a wheel event that reaches an unfocused spin box (or
    its inner line edit) is marked ignored, which is what makes Qt pass
    it on to the parent -- so the page scrolls instead.

    Drop-down lists (QComboBox, editable ones like the folder history
    included) follow the same rule, on every tab.

    So do lists and tables marked with set_wheel_needs_focus (the
    File Filter List and every Settings-tab table): views that sit
    inside a scrolling page. That one is opt-in, because the main views
    (the File List View trees) must keep scrolling on hover."""

    @staticmethod
    def _owning_spin(obj):
        if isinstance(obj, QAbstractSpinBox):
            return obj
        parent = obj.parent() if isinstance(obj, QWidget) else None
        if isinstance(parent, QAbstractSpinBox):
            return parent
        # A drop-down, or its line edit if it is editable (not its popup
        # list, which scrolls freely while open).
        for candidate in (obj, parent):
            if isinstance(candidate, QComboBox):
                return candidate
        # A marked list/table: the wheel arrives at its viewport (or at a
        # widget inside a cell, then bubbles to the viewport).
        for candidate in (obj, parent):
            if isinstance(candidate, QAbstractItemView) and candidate.property(_WHEEL_NEEDS_FOCUS):
                return candidate
        return None

    @staticmethod
    def _has_focus(widget) -> bool:
        """True while `widget` or anything inside it (a spin box's line
        edit, a list's open item editor) has keyboard focus."""
        if widget.hasFocus():
            return True
        focused = QApplication.focusWidget()
        return focused is not None and widget.isAncestorOf(focused)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Polish and isinstance(obj, (QAbstractSpinBox, QComboBox)):
            obj.setFocusPolicy(Qt.StrongFocus)
        elif kind == QEvent.Wheel:
            spin = self._owning_spin(obj)
            # Focus anywhere inside counts (the spin box's inner line
            # edit, a list item being edited), so a control being used
            # keeps its wheel.
            if spin is not None and not self._has_focus(spin):
                event.ignore()
                return True
        return False


_spinbox_wheel_guard = None

# Dynamic property that opts a list/table into the wheel guard.
_WHEEL_NEEDS_FOCUS = "wheelNeedsFocus"


def set_wheel_needs_focus(view):
    """Marks a list or table that sits inside a scrolling page (Settings
    tab) so it takes the mouse wheel only while it has focus (click or
    Tab into it); unfocused, the wheel scrolls the page instead -- see
    _SpinBoxWheelGuard. Qt's WheelFocus would let the first wheel tick
    hand it focus, so that is lowered to StrongFocus; NoFocus (display
    tables) is left alone, and such a view then never takes the wheel."""
    view.setProperty(_WHEEL_NEEDS_FOCUS, True)
    if view.focusPolicy() == Qt.WheelFocus:
        view.setFocusPolicy(Qt.StrongFocus)


def install_spinbox_wheel_guard():
    """Installs the application-wide spin box wheel guard, once. Call it
    right after the QApplication is created, before any window is
    built, so every spin box gets polished through it."""
    global _spinbox_wheel_guard
    app = QApplication.instance()
    if app is None or _spinbox_wheel_guard is not None:
        return
    _spinbox_wheel_guard = _SpinBoxWheelGuard(app)
    app.installEventFilter(_spinbox_wheel_guard)


def install_wrapped_tooltips():
    """Installs the application-wide tooltip wrapping filter, once."""
    global _tooltip_filter
    app = QApplication.instance()
    if app is None or _tooltip_filter is not None:
        return
    _tooltip_filter = _WrappedToolTipFilter(app)
    app.installEventFilter(_tooltip_filter)


# Long work on the GUI thread (the FlowLayout order search, startup steps)
# calls busy_tick() now and then; while the startup splash is up it moves
# its bar and answers Cancel (splash.StartupSplash.tick). None: nothing.
_busy_hook = None


def set_busy_hook(fn) -> None:
    global _busy_hook
    _busy_hook = fn


def busy_tick() -> None:
    if _busy_hook is not None:
        _busy_hook()


class FlowLayout(QLayout):
    """The Settings tab's one layout engine ("Tetris" packer), used at
    every level -- a section's Level 2 blocks, and a Level 2 block's
    Level 3 blocks alike: items sit side by side when there's room and
    stack when there isn't, following the window as it is resized (it
    reports a height for a given width, which QVBoxLayout/QScrollArea
    use). Blocks can't rotate, but they can move: each width gets
    whichever arrangement uses the least vertical space, then the least
    width, then departs least from the original order.

    Placement (see _pack): each item, in turn, goes where its bottom edge
    ends up highest -- ties to the higher, then the more leftward spot --
    either beside the items already placed, or down in the free space
    below a shorter one (e.g. a small block tucked in under a short block
    on the left, beside a tall one on its right, rather than on a new
    line below both; or two small blocks side by side under one wide one).
    An item that can reflow (one holding a nested FlowLayout -- see
    _item_info) may be narrowed for that, down to its own minimum, which
    makes it taller; that is the recursion -- a nested layout is asked for
    its height at the width the outer one is trying.

    With `reorder` on, the order of the items is searched as well (every
    order is a candidate, though hopeless ones are cut off early -- see
    _search), and the lowest overall result wins, as long as
    nothing goes below its minimum width. What an order may NOT do is
    swap blocks that end up side by side at the same height: those always
    keep the original left-to-right order -- a block only comes before an
    earlier one by moving down, below something. With `pin_first` on (the
    default) the FIRST item is never moved: it stays top-left at its
    preferred width, whatever the others do (so "Theme" is always the
    first block of Global Settings). Among equally low results: the
    narrowest, then the original order (the fewest blocks moved out of
    it), then everything as far up and left as possible.

    Its preferred size is everything on one line and its minimum width
    that of its widest item, so it only ever pushes the page wider than
    the window for a single block that is itself too wide.

    See SettingsTabMixin._settings_subsection_flow."""

    # Above this many items only the original order is tried (still with
    # the gap-filling placement); below it the orders are searched with
    # pruning (_search), which is fast in practice.
    _MAX_REORDER_ITEMS = 12
    # Up to this many items every order is tried (6 -> 120 orders).
    _EXACT_MAX_ITEMS = 6
    # Seconds the order search (_search) may run for one width before it
    # settles for the best arrangement found so far.
    _SEARCH_BUDGET = 0.03
    # ... and where one search serves a whole stretch of widths (see
    # _breakpoints) it may take longer.
    _SEARCH_BUDGET_BUCKETED = 0.4
    # Above this many items the breakpoint shortcut (_breakpoints) is off.
    _MAX_BREAKPOINT_ITEMS = 12

    # Searched orders kept between runs: repr(signature) -> item indexes in
    # order. load_order_cache() at start, save_order_cache() at the end; the
    # signature holds every size, so a changed font or block gets a new search.
    _disk_orders: dict = {}
    _disk_dirty = False

    @classmethod
    def load_order_cache(cls, path) -> None:
        import json
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cls._disk_orders = {k: v for k, v in data.items() if isinstance(v, list)}
        except (OSError, ValueError):
            cls._disk_orders = {}
        cls._disk_dirty = False

    @classmethod
    def save_order_cache(cls, path, limit: int = 400) -> None:
        """Writes the orders if any are new (at most `limit`, newest kept)."""
        import json
        if not cls._disk_dirty:
            return
        items = list(cls._disk_orders.items())[-limit:]
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(dict(items), f)
            cls._disk_dirty = False
        except OSError:
            pass

    def __init__(
        self, parent=None, h_spacing: int = 16, v_spacing: int = 0, reorder: bool = True,
        pin_first: bool = True,
    ):
        super().__init__(parent)
        self._items = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self._reorder = reorder
        self._pin_first = pin_first
        # width -> best arrangement, and (item index, width) -> height;
        # both only valid until the layout is next invalidated (an item
        # added/removed/shown/hidden, or a size hint somewhere inside
        # changing -- Qt propagates that up to here).
        self._arrange_cache = {}
        self._height_cache = {}
        # Searched arrangements that outlive invalidate(): (width, the items'
        # sizes) -> the order found. Qt invalidates the layout many times
        # while a page is first shown and scrolled (polish, fonts, size
        # hints settling) mostly with nothing really changed; without this
        # each time meant a new order search (seconds on the Settings tab).
        self._order_cache = {}
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)
        self.invalidate()

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            self.invalidate()
            return item
        return None

    def invalidate(self):
        self._arrange_cache = {}
        self._height_cache = {}
        super().invalidate()

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, apply=True)

    def sizeHint(self):
        width = height = count = 0
        for item in self._items:
            if item.isEmpty():
                continue
            hint = item.sizeHint().expandedTo(item.minimumSize())
            width += hint.width()
            height = max(height, hint.height())
            count += 1
        if count > 1:
            width += self._h_spacing * (count - 1)
        margins = self.contentsMargins()
        return QSize(width + margins.left() + margins.right(), height + margins.top() + margins.bottom())

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    # ------------------------------------------------------------ arranging

    def _item_info(self):
        """(item index, preferred width, minimum width, reflows) for each
        visible item. An item that can reflow (one with a nested
        FlowLayout inside it -- Qt propagates hasHeightForWidth up
        through the QVBoxLayouts/QGroupBoxes in between) may be narrowed
        down to its own minimum; one that can't (a plain table/frame)
        always gets its preferred width."""
        info = []
        for index, item in enumerate(self._items):
            if item.isEmpty():  # a hidden widget takes no room
                continue
            hint = item.sizeHint().expandedTo(item.minimumSize())
            reflows = item.hasHeightForWidth()
            min_width = min(item.minimumSize().width(), hint.width()) if reflows else hint.width()
            info.append((index, hint.width(), min_width, reflows))
        return info

    def _item_height(self, entry, width: int) -> int:
        index, _pref, _min_width, reflows = entry
        if not reflows:
            item = self._items[index]
            return item.sizeHint().expandedTo(item.minimumSize()).height()
        key = (index, width)
        height = self._height_cache.get(key)
        if height is None:
            # heightForWidth rather than sizeHint().height(): for an item
            # with a hasHeightForWidth chain nested a couple of
            # QVBoxLayouts deep, Qt's own box-layout sizeHint() doesn't
            # always match what heightForWidth returns for the same
            # width -- heightForWidth is the one Qt keeps consistent.
            height = self._items[index].heightForWidth(width)
            self._height_cache[key] = height
            if _busy_hook is not None:
                _busy_hook()
        return height

    def _place(self, entry, placed, avail: int):
        """Where `entry` goes given what is already `placed`: the spot where
        its bottom edge ends up highest -- ties to the higher, then the more
        leftward, then the wider. Returns (entry, x, y, width, height), or
        None if it can't be placed anywhere without going below its minimum
        width."""
        hs, vs = self._h_spacing, self._v_spacing
        _index, pref, min_width, reflows = entry
        best = None
        fixed_width = not reflows or min_width >= pref  # can only ever be `pref` wide
        # Where it could start: the left edge, or just right of
        # something already placed (with the usual gap).
        for x in sorted({0} | {px + pw + hs for _e, px, _py, pw, _ph in placed}):
            # How wide: its preferred width, or -- if it can reflow --
            # narrowed to end at the content edge, or just short of
            # something already placed further right.
            if fixed_width:
                widths = {pref} if pref <= avail - x else set()
            else:
                widths = set()
                for bound in {avail} | {px - hs for _e, px, _py, _pw, _ph in placed if px > x}:
                    room = bound - x
                    if pref <= room:
                        widths.add(pref)
                    elif reflows and room >= min_width:
                        widths.add(room)
            if not widths and x == 0:
                # Alone on a line and still too wide: one that can't
                # reflow keeps its own width (overflowing, as a single
                # too-wide block always has); one that can goes down
                # to its minimum.
                widths.add(pref if not reflows else min_width)
            for width in widths:
                # Just below whatever it would otherwise overlap.
                y = 0
                for _e, px, py, pw, ph in placed:
                    if px < x + width + hs and x < px + pw + hs:
                        y = max(y, py + ph + vs)
                height = self._item_height(entry, width)
                key = (y + height, y, x, -width)
                if best is None or key < best[0]:
                    best = (key, x, y, width, height)
        if best is None:
            return None
        _key, x, y, width, height = best
        return (entry, x, y, width, height)

    def _pack(self, entries, avail: int):
        """Places `entries`, in this order, into a content width of
        `avail` -- see the class docstring. Returns ([(entry, x, y, width,
        height)] relative to the content area's top-left, total height),
        or None if some item can't be placed anywhere without going below
        its minimum width."""
        placed = []
        for entry in entries:
            spot = self._place(entry, placed, avail)
            if spot is None:
                return None
            placed.append(spot)
        total = max((py + ph for _e, _px, py, _pw, ph in placed), default=0)
        return placed, total

    @staticmethod
    def _same_row_order_kept(placed) -> bool:
        """True if every pair of items placed side by side at the same
        height is in its original left-to-right order."""
        for i, (a, ax, ay, _aw, _ah) in enumerate(placed):
            for b, bx, by, _bw, _bh in placed[i + 1:]:
                if ay == by and (ax < bx) != (a[0] < b[0]):
                    return False
        return True

    @staticmethod
    def _inversions(order) -> int:
        """How far `order` (item indexes) is from the original order."""
        return sum(1 for i in range(len(order)) for j in range(i + 1, len(order)) if order[i] > order[j])

    @staticmethod
    def _result_key(placed, height):
        """What decides between two complete placements: lowest, then
        narrowest, then fewest blocks moved out of the original order,
        then everything as far up and then left as possible."""
        return (
            height,
            max(px + pw for _e, px, _py, pw, _ph in placed),
            FlowLayout._inversions([e[0] for e, _x, _y, _w, _h in placed]),
            sum(py for _e, _px, py, _pw, _ph in placed),
            sum(px for _e, px, _py, _pw, _ph in placed),
        )

    def _search(self, entries, avail: int, budget: float):
        """The best placement over the orders of `entries` (see the class
        docstring for the rules). Up to _EXACT_MAX_ITEMS items every order
        is tried. Beyond that, a depth-first branch-and-bound: items are
        placed one at a time, and a branch is dropped as soon as it can no
        longer beat the best complete placement found so far. Pass 1 looks
        only for the lowest height, pass 2 then picks, among placements of
        that height, the best by the finer criteria (see _result_key).
        Seeded with the original order and a few good guesses so the bound
        is tight from the start, and stops after `budget` seconds with the
        best found by then."""
        from itertools import permutations
        from time import perf_counter
        head = entries[:1] if self._pin_first else ()
        tail = entries[1:] if self._pin_first else entries
        best = {"key": None, "result": ([], 0)}

        def consider(placed, height):
            key = self._result_key(placed, height)
            if best["key"] is None or key < best["key"]:
                best["key"], best["result"] = key, (placed, height)

        def pack_order(order):
            result = self._pack(list(order), avail)
            if result is None:
                return
            placed, height = result
            if order != entries and not self._same_row_order_kept(placed):
                return
            consider(placed, height)

        if len(entries) <= self._EXACT_MAX_ITEMS:
            for rest in permutations(tail):
                pack_order(head + rest)
            return best["result"]

        deadline = perf_counter() + budget
        for order in (
            entries,
            head + tuple(sorted(tail, key=lambda e: -self._item_height(e, e[1]))),
            head + tuple(sorted(tail, key=lambda e: -e[1])),
        ):
            pack_order(order)

        def dfs(placed, remaining, total, right, inversions, sum_y, sum_x, height_only):
            if perf_counter() > deadline:
                return
            if _busy_hook is not None:
                _busy_hook()  # the splash: bar and Cancel (throttled there)
            if not remaining:
                consider(list(placed), total)
                return
            options = []
            for i, entry in enumerate(remaining):
                spot = self._place(entry, placed, avail)
                if spot is None:
                    continue
                _e, x, y, w, h = spot
                # Items side by side at the same height keep their
                # original left-to-right order.
                if any(py == y and (px < x) != (pe[0] < entry[0]) for pe, px, py, _pw, _ph in placed):
                    continue
                new_total = max(total, y + h)
                new_right = max(right, x + w)
                new_inversions = inversions + sum(1 for pe, *_rest in placed if pe[0] > entry[0])
                new_sum_y, new_sum_x = sum_y + y, sum_x + x
                if best["key"] is not None:
                    if height_only:
                        # Pass 1: only a lower arrangement is of interest.
                        if new_total >= best["key"][0]:
                            continue
                    elif (new_total, new_right, new_inversions, new_sum_y, new_sum_x) > best["key"]:
                        # Every part of the key only grows as items are
                        # added: already worse than the best, part by part.
                        continue
                options.append((new_total, y, x, i, spot, new_right, new_inversions, new_sum_y, new_sum_x))
            options.sort(key=lambda o: o[:4])
            for new_total, _y, _x, i, spot, new_right, new_inversions, new_sum_y, new_sum_x in options:
                dfs(placed + [spot], remaining[:i] + remaining[i + 1:], new_total, new_right,
                    new_inversions, new_sum_y, new_sum_x, height_only)

        placed = []
        for entry in head:
            spot = self._place(entry, placed, avail)
            if spot is None:
                return best["result"]
            placed.append(spot)
        total = max((py + ph for _e, _px, py, _pw, ph in placed), default=0)
        right = max((px + pw for _e, px, _py, pw, _ph in placed), default=0)
        sum_y = sum(py for _e, _px, py, _pw, _ph in placed)
        sum_x = sum(px for _e, px, _py, _pw, _ph in placed)
        dfs(placed, tuple(tail), total, right, 0, sum_y, sum_x, True)
        dfs(placed, tuple(tail), total, right, 0, sum_y, sum_x, False)
        return best["result"]

    def _breakpoints(self, entries):
        """The sorted content widths at which some combination of items
        starts to fit side by side (every sum of item widths plus gaps) --
        None if that can't be said (an item can change its width, so widths
        vary continuously, or there are too many items). With no such item
        the arrangement only changes at these widths. (An item that can
        reflow but has a minimum width equal to its preferred one -- a
        block of fixed width -- doesn't change its width either.)"""
        if len(entries) > self._MAX_BREAKPOINT_ITEMS or any(e[3] and e[2] < e[1] for e in entries):
            return None
        sums = {0}
        for _index, pref, _min, _reflows in entries:
            sums |= {s + pref + (self._h_spacing if s else 0) for s in sums}
        return sorted(sums)

    def _arrange(self, avail: int):
        """The lowest placement of the visible items for a content width
        of `avail`: ([(entry, x, y, width, height)], total height). Cached
        per width until the next invalidate() -- and, where the items can't
        reflow, per stretch of widths between two breakpoints, so dragging
        the window edge only re-searches when something starts to fit or
        stops fitting."""
        cached = self._arrange_cache.get(avail)
        if cached is not None:
            return cached
        entries = tuple(self._item_info())
        breakpoints = self._breakpoints(entries)
        bucket = None
        if breakpoints is not None:
            from bisect import bisect_right
            bucket = ("bucket", bisect_right(breakpoints, avail))
            cached = self._arrange_cache.get(bucket)
            if cached is not None:
                self._arrange_cache[avail] = cached
                return cached
        if self._reorder and 1 < len(entries) <= self._MAX_REORDER_ITEMS:
            # Same items, same sizes, same width (or bucket) as a search
            # before: pack that order again (cheap) instead of searching.
            sig = (bucket if bucket is not None else avail, entries,
                   tuple(self._item_height(e, e[1]) for e in entries))
            order = self._order_cache.get(sig)
            if order is None:  # found in an earlier run (order_cache_file)?
                saved = FlowLayout._disk_orders.get(repr(sig))
                by_index = {e[0]: e for e in entries}
                if saved is not None and all(i in by_index for i in saved):
                    order = tuple(by_index[i] for i in saved)
            best = self._pack(list(order), avail) if order is not None else None
            if best is None:
                # A search per width is only affordable where widths between
                # breakpoints share one result (bucketed); otherwise stay brief.
                budget = self._SEARCH_BUDGET_BUCKETED if bucket is not None else self._SEARCH_BUDGET
                best = self._search(entries, avail, budget)
                if len(self._order_cache) > 256:
                    self._order_cache.clear()
                self._order_cache[sig] = tuple(e for e, *_rest in best[0])
                FlowLayout._disk_orders[repr(sig)] = [e[0] for e, *_rest in best[0]]
                FlowLayout._disk_dirty = True
        else:
            result = self._pack(list(entries), avail)
            best = result if result is not None else ([], 0)
        self._arrange_cache[avail] = best
        if bucket is not None:
            self._arrange_cache[bucket] = best
        return best

    def _do_layout(self, rect, apply: bool) -> int:
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        placed, height = self._arrange(max(0, area.width()))
        if apply:
            for entry, x, y, width, item_h in placed:
                self._items[entry[0]].setGeometry(
                    QRect(QPoint(area.x() + x, area.y() + y), QSize(width, item_h))
                )
        return height + margins.top() + margins.bottom()
