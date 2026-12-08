"""
Themed scrollbars with selection markers, ported from rar0n/DirComp's
custom_widgets.py (_ThemedScrollBar / _SelectionMarkerScrollBar and their
helpers, kept as close to the original as possible so fixes can move both
ways). Used for the chart's and the Sleep table's vertical scrollbars: a
thin tick in the selection color at every selected row, and a handle
"magnifier" (Settings -> GUI -> Scrollbars: handle style plain / fisheye /
circle) that spreads the markers under an oversized handle.

Colors: _SCROLLBAR_COLORS (groove, handle) and the look values in
_SCROLLBAR_STYLE are set from the active theme by apply_scrollbar_theme()
(MainWindow.apply_theme); the bars then repaint.
"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen, QRegion
from PySide6.QtWidgets import QApplication, QProxyStyle, QScrollBar, QStyle, QStyleOptionSlider


def _bevel_edge_colors(hex_color: str, delta: int = 60) -> tuple[str, str]:
    """The (light_edge, dark_edge) border colors for a 3D bevel around
    `hex_color`, guaranteed to actually show *some* contrast even at the
    extremes -- a pure white or pure black button base. _darken_hex's
    multiplicative shading (and Qt's own automatic outset/inset border
    shading, which this replaces) both effectively clamp at one end:
    white can't get any lighter, black can't get any darker, so a
    button in either of those colors used to render with just a flat
    single-tone border and no visible shine/shadow at all. Additive
    +/-delta instead always pushes one edge or the other into visible
    territory: white still clamps to itself on the light edge (nothing
    lighter than white), but the dark edge genuinely darkens; black
    mirrors that the other way. Ordinary mid-tone colors get a light
    edge and a dark edge on both sides, same as before."""
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (0, 2, 4))

    def clamp(c):
        return max(0, min(255, c))

    light = "".join(f"{clamp(c + delta):02X}" for c in (r, g, b))
    dark = "".join(f"{clamp(c - delta):02X}" for c in (r, g, b))
    return f"#{light}", f"#{dark}"


_SCROLLBAR_COLORS = {"groove": "#1A1A1A", "handle": "#E8E8E8"}
# Opacity the handle is filled at, over whatever's already been painted
# in the groove beneath it -- low enough that content underneath (the
# file trees' and the Statistics view's selection marker ticks) is still
# clearly visible-but-dimmed through the handle,
# high enough that the handle itself still unambiguously reads as "the
# handle" and not just a faint tint. The live value (a per-theme
# setting -- Settings tab -> File List View / Statistics View -> "Scrollbar handle
# opacity", see ThemeOpsMixin's color sets) is _SCROLLBAR_STYLE below,
# a dict updated in place like _SCROLLBAR_COLORS; the constants here are
# the built-in default (77.5% before it became a setting).
_DEFAULT_SCROLLBAR_HANDLE_OPACITY_PCT = 78
_SCROLLBAR_HANDLE_OPACITY = _DEFAULT_SCROLLBAR_HANDLE_OPACITY_PCT / 100.0
# How much the track itself covers the selection markers drawn in it (the
# groove, outside/under the handle, and the magnified window inside a
# clamped handle -- see _SelectionMarkerScrollBar) -- independent of the
# handle's own opacity above, same as that one dims the markers rather
# than the handle it's named for. Same direction as handle_opacity: 0%
# leaves the markers fully solid, higher fades them out. Capped at 90
# (not 100) so the track can never fully hide them the way the handle
# can -- there'd be no point to a marker setting that can erase the
# marker outright. Also a per-theme setting (Settings tab -> File List
# View -> "Scrollbar track opacity"), alongside handle_opacity in
# _SCROLLBAR_STYLE.
_DEFAULT_SCROLLBAR_TRACK_OPACITY_PCT = 0
# Marker luminance difference threshold (Settings tab -> File List View ->
# "Marker Δ luminance threshold"; per theme, like the two
# opacities): a selection marker that, as it is actually seen (faded by the
# track opacity, or by the handle's), differs in luminance (0..255) from
# the track by less than this gets its luminance inverted (see _contrasting_marker_color), so e.g. a black row
# on a dark track stays visible. 0 = off.
_DEFAULT_SCROLLBAR_MARKER_LUMA_THRESHOLD = 0
# How the FLV scrollbar handle shows the selection markers beneath it
# (Settings tab -> File List View / Statistics View -> Scrollbar Tweaks -> "Scrollbar handle style"). Unlike
# the two opacities above this is a per-theme widget value (saved inside each
# theme's set under "widgets"; see settings_ops._per_theme_widgets). The index of a name here is also
# its radio button's id in that Settings-tab QButtonGroup, and what gets
# persisted, so append rather than reorder.
#   "plain"   -- no magnification: markers under the handle are drawn at
#                their plain track position, but solid and before the
#                handle, so only handle_opacity dims them.
#   "fisheye" -- raised-cosine fisheye (see _SelectionMarkerScrollBar).
#   "circle"  -- the experimental mirrored quarter-circle transfer curve.
# ("hard_cutoff", the original on-screen-rows-only magnifier, is still
# implemented in _SelectionMarkerScrollBar but deliberately not offered.)
_SCROLLBAR_HANDLE_STYLES = ("plain", "fisheye", "circle")
_DEFAULT_SCROLLBAR_HANDLE_STYLE = "fisheye"
_SCROLLBAR_STYLE = {
    "handle_opacity": _DEFAULT_SCROLLBAR_HANDLE_OPACITY_PCT,
    "track_opacity": _DEFAULT_SCROLLBAR_TRACK_OPACITY_PCT,
    "marker_luma_threshold": _DEFAULT_SCROLLBAR_MARKER_LUMA_THRESHOLD,
    "handle_style": _DEFAULT_SCROLLBAR_HANDLE_STYLE,
}


def _luma(color: QColor) -> float:
    """Luminance of `color`, 0..255 (the same weights the Duplicate File
    Colors' "Inverse luminance" text color uses)."""
    return 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()


def _contrasting_marker_color(color: QColor, groove: QColor, weight: float) -> QColor:
    """`color` (a selection marker) as it should be drawn on a track whose
    groove color is `groove`. `weight` (0..1) is how much of the marker's
    own color reaches the screen: an ordinary track marker is drawn at
    alpha (100 - track opacity)%, and a marker under the handle is seen
    through the handle's fill, so (100 - handle opacity)%. Either way what
    is seen is `weight` * marker + a part that is the same for the marker
    and for the bare groove next to it (the groove itself, or the handle
    color mixed in), so the marker stands out from its surroundings by
    weight * |marker luminance - groove luminance|. If that is below
    _SCROLLBAR_STYLE["marker_luma_threshold"] the marker's luminance is
    inverted (hue and saturation kept: HSL lightness L -> 255 - L). A
    marker near mid-gray hardly changes that way, so if the inverted color
    still falls short, black or white is used instead, whichever is
    farther from the groove."""
    threshold = _SCROLLBAR_STYLE["marker_luma_threshold"]
    if threshold <= 0 or weight <= 0:
        return color
    groove_luma = _luma(groove)
    if weight * abs(_luma(color) - groove_luma) >= threshold:
        return color
    hsl = color.toHsl()
    inverted = QColor.fromHsl(max(hsl.hslHue(), 0), hsl.hslSaturation(), 255 - hsl.lightness(), color.alpha())
    if weight * abs(_luma(inverted) - groove_luma) >= threshold:
        return inverted
    extreme = QColor(0, 0, 0) if groove_luma >= 128 else QColor(255, 255, 255)
    extreme.setAlpha(color.alpha())
    return extreme


# Factor applied to the platform style's own minimum handle length
# (QStyle.PM_ScrollBarSliderMin) for every themed scrollbar. The handle
# is clamped to that minimum on long lists, and the fisheye works better
# with a bit more room to spread markers over.
_SLIDER_MIN_FACTOR = 1.5


class _SliderMinStyle(QProxyStyle):
    """The platform's own style, with only the scrollbar handle's minimum
    length scaled by _SLIDER_MIN_FACTOR. A proxy style rather than
    resizing handle_rect by hand in paintEvent: Qt's mouse hit-testing
    and drag math use the style's own subControlRect, so overriding the
    metric here keeps the drawn handle and the grabbable one identical.

    (Needs QProxyStyle, QStyleFactory and QApplication imported at the
    top of the real custom_widgets.py.)"""

    def pixelMetric(self, metric, option=None, widget=None):
        value = super().pixelMetric(metric, option, widget)
        if metric == QStyle.PM_ScrollBarSliderMin:
            value = int(round(value * _SLIDER_MIN_FACTOR))
        return value


class _ThemedScrollBar(QScrollBar):
    """Base scrollbar look shared by every scrollbar this app themes:
    dark groove/track, light handle, a raised 3D bevel on the handle and
    a sunken one on the groove -- matching the button bevel look (see
    _bevel_button_stylesheet) instead of the platform's native scrollbar,
    which read as barely-there gray-on-gray next to it. Works for either
    orientation -- the bevel math (light top+left edges, dark bottom+
    right, as if lit from the upper left) doesn't care which way the bar
    runs, and _paint_groove_and_handle below draws whichever of
    SC_ScrollBarAddLine/SubLine apply for that orientation via the style
    itself rather than anything orientation-specific of its own.

    Fully custom-painted rather than a QSS-styled native paint, because
    of the handle's opacity (see _SCROLLBAR_STYLE): Qt's own
    native handle paint (whatever it delegates to drawComplexControl for
    SC_ScrollBarSlider) is always fully opaque, QSS included, so
    there's no way to get "translucent handle over hand-painted content"
    out of the native path at all. This widget paints the groove, then
    lets a subclass paint anything of its own into that same groove
    (see _SelectionMarkerScrollBar's marker ticks), then paints the
    handle itself last, on top, translucent -- every time, by hand."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Own the proxy from Python: QWidget.setStyle doesn't take
        # ownership, so without this reference it would be collected.
        self._slider_min_style = _SliderMinStyle(QApplication.style().objectName())
        self.setStyle(self._slider_min_style)

    def _paint_groove_and_handle(self, painter: QPainter, style, opt):
        """Draws the dark groove + sunken bevel and the native arrow
        buttons, and returns (groove_rect, handle_rect) so a caller can
        paint its own content into groove_rect *before* calling
        _paint_handle to finish with the translucent handle on top --
        that ordering is what lets that content show through the handle
        rather than being hidden under it."""
        groove_rect = style.subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarGroove, self)
        handle_rect = style.subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, self)

        painter.fillRect(self.rect(), QColor(_SCROLLBAR_COLORS["groove"]))
        g_light, g_dark = _bevel_edge_colors(_SCROLLBAR_COLORS["groove"])
        pen = QPen()
        pen.setWidth(1)
        pen.setColor(QColor(g_dark))
        painter.setPen(pen)
        painter.drawLine(self.rect().topLeft(), self.rect().topRight())
        painter.drawLine(self.rect().topLeft(), self.rect().bottomLeft())
        pen.setColor(QColor(g_light))
        painter.setPen(pen)
        painter.drawLine(self.rect().bottomLeft(), self.rect().bottomRight())
        painter.drawLine(self.rect().topRight(), self.rect().bottomRight())

        # Arrow buttons only -- native style, left alone; this never
        # touches SC_ScrollBarGroove or SC_ScrollBarSlider, both drawn
        # by hand (here, and in _paint_handle below).
        opt.subControls = QStyle.SC_ScrollBarAddLine | QStyle.SC_ScrollBarSubLine
        style.drawComplexControl(QStyle.CC_ScrollBar, opt, painter, self)
        return groove_rect, handle_rect

    def _paint_handle(self, painter: QPainter, handle_rect):
        """Light, raised bevel, translucent fill -- meant to be called
        last, after anything else this paintEvent draws into the groove,
        so it's the topmost layer and whatever's underneath still shows
        through it, dimmed, rather than being fully hidden."""
        if not handle_rect.isValid():
            return
        painter.setOpacity(_SCROLLBAR_STYLE["handle_opacity"] / 100.0)
        painter.fillRect(handle_rect, QColor(_SCROLLBAR_COLORS["handle"]))
        painter.setOpacity(1.0)
        h_light, h_dark = _bevel_edge_colors(_SCROLLBAR_COLORS["handle"])
        pen = QPen()
        pen.setWidth(1)
        pen.setColor(QColor(h_light))
        painter.setPen(pen)
        painter.drawLine(handle_rect.topLeft(), handle_rect.topRight())
        painter.drawLine(handle_rect.topLeft(), handle_rect.bottomLeft())
        pen.setColor(QColor(h_dark))
        painter.setPen(pen)
        painter.drawLine(handle_rect.bottomLeft(), handle_rect.bottomRight())
        painter.drawLine(handle_rect.topRight(), handle_rect.bottomRight())

    def paintEvent(self, event):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        style = self.style()
        painter = QPainter(self)
        _groove_rect, handle_rect = self._paint_groove_and_handle(painter, style, opt)
        self._paint_handle(painter, handle_rect)
        painter.end()


class _SelectionMarkerScrollBar(_ThemedScrollBar):
    """A file list tree's vertical scrollbar: the dark-groove/light-
    handle 3D theme from _ThemedScrollBar, plus a thin colored tick
    drawn at the relative position of every currently-selected row --
    each in that row's own diff-tag color (see constants.TAG_COLORS) --
    so a long tree with scattered selections (e.g. a recursive Missing/
    Matching search that hit files all over the tree) shows at a glance
    where they all are without having to scroll around looking. Doesn't
    change how scrolling itself behaves.

    Markers are supplied by UiBuilderMixin._update_selection_markers,
    recomputed whenever the owning tree's selection or expand/collapse
    state changes (see ui_builder._build_directory_widgets) -- expand/
    collapse shifts every row below it, and lazy population
    (ListingMixin) only ever happens on expand, so both need to trigger
    a recompute, not just a selection change on its own.

    Handle "magnifier": on a long list the handle is clamped to the
    style's minimum length, so it covers more of the track than the rows
    actually on screen do (natural handle length = groove * page / span,
    which can be a pixel or two). Left alone, the markers seen through
    such a handle are a much wider stretch of the list than the FLV is
    showing. _magnifier_style (Settings tab -> Global Options ->
    "Scrollbar handle style", held in _SCROLLBAR_STYLE["handle_style"])
    picks what the handle does about that -- peak magnification itself
    is the same number for the magnifying styles: handle length /
    natural length (= (M/T) / (V/L) in handle-min / track / visible /
    total terms).
      - "plain": no magnification. Markers under the handle stay at
        their plain track position; they're just painted solid before
        the handle (rather than with the ordinary markers' track
        opacity) so only handle_opacity dims them.
      - "circle": the same window and independent top/bottom halves as
        the fisheye below, but with the experimental mirrored quarter-
        circle transfer curve of _circle_row_to_y in place of the
        raised cosine (which ignores `mag`, and clumps rows near the
        window's edges instead of tapering smoothly).
      - "fisheye" (the default, see _fisheye_window/
        _fisheye_row_to_y): a window of rows *symmetric around the row
        at the middle of the FLV's view*, as wide as the (clamped,
        oversized) handle spans at the plain track's per-row rate, is
        redrawn spread across the handle instead of being hidden under
        it: most of the handle's space goes to the rows near the view's
        center, tapering by a raised-cosine curve down towards no
        distortion at the handle's own top/bottom edges. The mapping
        depends only on a row's distance from the view's center, never
        on where the handle sits on the track, and is mirror-symmetric
        around the handle's center. A row outside the window is left
        as an ordinary track marker at its plain position.

        Nominal peak `mag` and nominal edge 1x are the *shape* this is
        built from, not literally what's displayed: the handle has a
        fixed pixel budget (its own height) for however many rows fall
        in its covered span, so the density has to average out to
        exactly 1x across that whole span -- a mathematical
        certainty, not a tuning choice. A curve that's >= 1x
        everywhere (never actually shrinking a row's rate below the
        plain track's own rate) can only average to 1x if it's
        constant 1x throughout -- so hitting a real peak above 1x
        necessarily means the achieved edge value comes out *below*
        1x too, both scaled down from their nominal targets by the same
        factor, 2/(1 + mag) (e.g. at mag=5, nominal peak 5x and nominal
        edge 1x actually render as ~1.67x and ~0.33x). That leaves a
        small step right at the handle's edge, up to the ordinary
        track's full 1x rate just outside it -- much smaller than the
        old hard-cutoff's all-or-nothing jump, but not literally
        seamless. (A shape that hits the nominal peak and edge
        exactly, by dipping below 1x somewhere in between to
        compensate, was tried and rejected: the compensating dip goes
        negative -- meaningless as a density -- for any mag much above
        ~3, which ordinary large trees exceed easily, so it would cap
        out well below where this feature is actually needed.)
      - "hard_cutoff" (the original approach, kept in
        _hard_cutoff_row_to_y but not offered as a Settings-tab
        choice): only the rows
        currently on screen [pos, pos + page] are shown at all, spread
        linearly over the full handle; everything outside that window
        is simply not drawn on the handle. Simpler, but a selection
        outside the current view vanishes from the handle instead of
        just shrinking.
    Either way: because the visible rows are the fraction [pos, pos +
    page] of the whole span, the magnified content moves on its own as
    the handle moves, from top edge (scrolled to the top) to bottom
    edge (scrolled to the bottom) -- no separate "window position"
    formula needed. Track markers that would lie under the handle are
    not drawn there (the magnified ones replace them); markers outside
    the handle are unchanged. If the handle is already its natural
    length (short list) the fisheye/circle still run, at mag 1 (a plain
    linear mapping), so markers under the handle are always drawn the
    same way and get handle_opacity only. Markers inside the window are
    also drawn at their true position on the track outside the handle
    -- the handle is a lens on top of the overview, not a replacement
    for that part of it (skipping them left a gap in the track that led
    or trailed the handle).

    Marker opacity: the ordinary track markers and the magnified ones
    are dimmed by two different, non-compounding settings -- each gets
    exactly one:
      - Ordinary track markers fade according to
        _SCROLLBAR_STYLE["track_opacity"] (Settings tab -> File List
        View -> "Scrollbar track opacity", see its own comment above
        _SCROLLBAR_STYLE for the 0=solid/90=faded direction). They
        never overlap the handle (see the clip region below), so a
        plain painter.setOpacity blend against the groove color already
        painted there is enough, and handle_opacity plays no part in
        how solid they look.
      - Magnified markers, being right where the handle sits, instead
        pick up *only* the handle's own opacity (_SCROLLBAR_STYLE
        ["handle_opacity"]) -- track_opacity has no effect on them at
        all, same as handle_opacity has none on the ordinary ones. This
        falls out for free from paint order rather than any hand-
        rolled blend: they're painted solid, in the groove, *before*
        _paint_handle -- exactly like the groove color itself -- so
        when the handle's own translucent fill is painted over them
        next, Qt's normal alpha compositing dims them by handle_opacity
        the same way it dims the groove underneath the rest of the
        handle. (An earlier version painted them *after* the handle
        with a hand-rolled blend to avoid double-dimming; this ordering
        avoids the double-dimming a different way, by construction,
        while also making the dimming be handle_opacity's rather than
        track_opacity's.)"""

    @property
    def _magnifier_style(self) -> str:
        """Which row->handle-position mapping the handle uses -- "plain",
        "fisheye" or "circle" (the Settings-tab choice, held in
        _SCROLLBAR_STYLE["handle_style"] so every scrollbar follows it
        at once), or the still-implemented but not offered "hard_cutoff"
        (see the class docstring)."""
        return _SCROLLBAR_STYLE["handle_style"]

    def __init__(self, parent=None, orientation=Qt.Vertical):
        super().__init__(orientation, parent)
        self._markers: list[tuple[float, QColor]] = []
        self._total_rows = 0

    # Orientation helpers: everything below measures positions *along*
    # the track (top->bottom for the File List View's vertical
    # scrollbar, left->right for the Statistics View's horizontal one)
    # and draws marker ticks *across* it.
    def _lo(self, rect) -> int:
        return rect.top() if self.orientation() == Qt.Vertical else rect.left()

    def _len(self, rect) -> int:
        return rect.height() if self.orientation() == Qt.Vertical else rect.width()

    def _cross_span(self, groove_rect) -> tuple:
        if self.orientation() == Qt.Vertical:
            return groove_rect.left() + 1, groove_rect.right() - 1
        return groove_rect.top() + 1, groove_rect.bottom() - 1

    def _draw_tick(self, painter, along, c1, c2):
        if self.orientation() == Qt.Vertical:
            painter.drawLine(c1, along, c2, along)
        else:
            painter.drawLine(along, c1, along, c2)

    def fisheye_window_fraction(self):
        """(lo, hi): the part of the track (0..1 fractions) the handle's
        magnifier covers right now -- the handle's own length centered
        on the middle of the view -- so a host that buckets its markers
        can give that part finer resolution (see the Statistics View's
        markers, statistics_ops). None if there's no valid handle."""
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        style = self.style()
        groove = style.subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarGroove, self)
        handle = style.subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, self)
        g_len = self._len(groove)
        page = self.pageStep()
        span = self.maximum() - self.minimum() + page
        if g_len <= 0 or span <= 0 or not handle.isValid():
            return None
        center = (self.sliderPosition() - self.minimum() + page / 2.0) / span
        half = self._len(handle) / (2.0 * g_len)
        return max(0.0, center - half), min(1.0, center + half)

    def set_markers(self, markers: "list[tuple[float, QColor]]", total_rows: int = 0):
        """markers: (fraction 0..1 along the visible rows, color) per
        selected row -- fraction = row / (total_rows - 1). total_rows:
        number of visible rows those fractions refer to; needed for the
        handle magnifier (0 = unknown -> no magnifier, markers just show
        through the handle as before)."""
        self._markers = markers
        self._total_rows = total_rows
        self.update()

    @staticmethod
    def _track_marker_alpha() -> float:
        """0..1 alpha a marker tick is drawn at -- see _SCROLLBAR_STYLE's
        "track_opacity" comment for the 0=solid/90=faded direction (the
        reverse of a plain "marker opacity" would read, but the same
        direction as handle_opacity, which is the point)."""
        return (100 - _SCROLLBAR_STYLE["track_opacity"]) / 100.0

    def _magnifier_window(self, groove_rect, handle_rect):
        """(offset, page, span, mag) in scrollbar units if the handle
        should act as a magnifier right now, else None. offset..offset+
        page is the part of 0..span that's on screen in the FLV; mag is
        the peak magnification factor (handle length / natural length),
        used as-is by the fisheye mapping and implicitly by the hard-
        cutoff one (which achieves the same peak by construction,
        rather than reading this value)."""
        page = self.pageStep()
        span = self.maximum() - self.minimum() + page
        if self._total_rows < 2 or page <= 0 or span <= 0 or not handle_rect.isValid():
            return None
        natural = self._len(groove_rect) * page / span
        if natural <= 0:
            return None
        if self._len(handle_rect) <= natural + 1.0 and self._magnifier_style == "hard_cutoff":
            return None
        # The fisheye runs even when the handle isn't clamped (mag 1,
        # i.e. a plain linear mapping) so markers under the handle are
        # always drawn the same way -- and get only handle_opacity.
        mag = max(1.0, self._len(handle_rect) / natural)
        return self.sliderPosition() - self.minimum(), page, span, mag

    def _hard_cutoff_row_to_y(self, row, offset, page, unit_per_row, handle_rect):
        """Original magnifier mapping: row's y inside handle_rect if
        it's one of the rows currently on screen (linear, filling the
        whole handle), else None to mean "don't draw this one" -- the
        window [offset, offset + page] simply clips off everything
        else. Kept for a possible future "magnifier style" setting;
        not called anywhere right now (see _magnifier_style)."""
        rel = ((row + 0.5) * unit_per_row - offset) / page
        if rel < 0.0 or rel > 1.0:
            return None
        h_top = self._lo(handle_rect)
        h_height = self._len(handle_rect)
        # Keep clear of the handle's 1px bevel edges, so a row at the
        # very top/bottom of the view still shows.
        return min(max(h_top + int(rel * h_height), h_top + 2), h_top + h_height - 2)

    def _fisheye_window(self, groove_rect, handle_rect, rows, center_row):
        """(row_lo, row_hi): the rows the fisheye covers, a window of
        fixed size *symmetric around center_row* (the row in the middle
        of the FLV's current view). Its half-width is however many rows
        the (clamped, oversized) handle spans at the plain track's
        per-row rate: handle_height / 2 / (groove_height / (rows-1)).

        Deliberately NOT derived from where the handle happens to sit
        on the track, and NOT clamped to 0..rows-1: an earlier version
        took the rows whose plain position fell under the handle's
        screen rect, which made the window lopsided around center_row
        (and squeezed against the list's ends), so how a marker moved
        across the handle depended on the handle's position. This way
        a marker N rows from the view's center lands at the same place
        on the handle wherever the handle is on the track, and the
        mapping is mirror-symmetric around the handle's center.

        Rows outside this window are ordinary track markers."""
        half = self._len(handle_rect) * (rows - 1) / (2.0 * self._len(groove_rect))
        return center_row - half, center_row + half

    def _circle_row_to_y(self, row, center_row, mag, row_lo, row_hi, handle_rect):
        """Experimental alternative to _fisheye_row_to_y: a quarter-
        circle transfer curve instead of the raised-cosine one --
        the "circle" _magnifier_style, labelled experimental in the
        Settings tab. Ignores `mag` entirely, same as the prototype
        it's fixed from.

        x^2 + y^2 = 1, with x = normalized *distance from center_row*
        (0 at center_row, 1 at whichever edge is on that side) and
        y = sqrt(1 - (1-x)^2) = the corresponding *output* distance
        from the handle's own center (also 0..1, but at a different
        rate than x -- that's the whole point of using a curved
        transfer function instead of a straight line). This is the
        mirror image of the first attempt (y = 1 - sqrt(1-x^2)), which
        had it backwards: that version had a *flat* (zero-slope)
        tangent at x=0/center_row and a *vertical* (infinite-slope) one
        at x=1/the edge -- rows right at the center, where you're
        actually looking, got crammed together, while rows right at
        the edge got stretched apart more and more steeply. Flipping
        which end of the arc the vertical tangent sits on fixes the
        direction (steep at the center, easing off toward the edges)
        at the cost of moving the other pathology to the opposite end:
        the edge tangent is now exactly flat (zero slope), so rows
        right next to row_lo/row_hi will visually clump together
        rather than tapering smoothly into the plain track markers
        just outside the handle, the way the raised-cosine version
        does. Each side is computed independently and halved onto its
        own half of the handle -- same reasoning as _fisheye_row_to_y:
        that's what pins center_row to exactly the handle's middle
        regardless of how (a)symmetric row_lo/center_row/row_hi are,
        rather than letting whichever side has more row-mass pull the
        center off 0.5."""
        if row <= center_row:
            radius = center_row - row_lo
            t = (center_row - row) / radius if radius > 0.0 else 0.0
            t = min(max(t, 0.0), 1.0)  # guard float overshoot before sqrt
            circle_out = math.sqrt(max(0.0, 1.0 - (1.0 - t) * (1.0 - t)))
            out_y = 0.5 * (1.0 - circle_out)  # t=0 (center) -> 0.5; t=1 (row_lo) -> 0.0
        else:
            radius = row_hi - center_row
            t = (row - center_row) / radius if radius > 0.0 else 0.0
            t = min(max(t, 0.0), 1.0)
            circle_out = math.sqrt(max(0.0, 1.0 - (1.0 - t) * (1.0 - t)))
            out_y = 0.5 + 0.5 * circle_out  # t=0 (center) -> 0.5; t=1 (row_hi) -> 1.0

        h_top = self._lo(handle_rect)
        h_height = self._len(handle_rect)
        return min(max(h_top + int(out_y * h_height), h_top + 2), h_top + h_height - 2)

    def _fisheye_row_to_y(self, row, center_row, mag, row_lo, row_hi, handle_rect):
        """row's y inside handle_rect under the raised-cosine fisheye,
        for a row already known to be within [row_lo, row_hi] (see
        _fisheye_window -- callers must filter first, this doesn't
        check).

        The two sides of center_row are mapped *independently*, each
        onto exactly its own half of the handle (top half for rows
        above center_row, bottom half for rows below) -- rather than
        joining them into one shared budget split by however much row-
        mass happens to sit on each side. That's what pins center_row
        to the handle's exact vertical middle regardless of how
        (a)symmetric row_lo/center_row/row_hi are, which a shared-
        budget version doesn't: it lets whichever side has more row-
        mass claim more than half the handle, dragging center_row's own
        drawn position off-middle. One consequence: since each side's
        own row-count (radius_l vs radius_r) is generally different but
        each still fills exactly half the handle, the two sides end up
        with different achieved magnification strengths from each
        other -- the side with fewer hidden rows to place gets *more*
        per-row space than the side with more, not the same amount.

        Within one side, unnormalized density is
        1 + (mag-1)*0.5*(1+cos(pi*t)) (t = distance from center_row /
        that side's own radius) -- nominal peak `mag` at center_row,
        tapering to nominal 1x at that side's own edge (row_lo or
        row_hi). Rescaling that side's cumulative total to exactly fill
        its half of the handle -- required, fixed pixel budget for a
        fixed row range -- is what pulls its *achieved* peak and edge
        below those nominal numbers, both by the same factor 2/(1+mag)
        (see the class docstring's "Handle magnifier" section for why:
        a curve that's never below 1x can only average to 1x by being
        constant 1x, so real magnification above 1x anywhere pulls the
        true edge value below nominal 1x too). This factor is the same
        on both sides even though radius_l != radius_r -- it falls out
        of the shape alone, not the width it's stretched over -- so
        what differs between the two sides is the *baseline* rate each
        is scaled from (handle_height/2 divided by that side's own row
        count), not this factor itself.

        Closed-form rather than summing density row by row (which
        would be an O(total_rows) scan per repaint on huge trees):
        density(x) = A + B*cos(pi*x/radius) has antiderivative
        F(x) = A*x + B*(radius/pi)*sin(pi*x/radius), so the cumulative
        distribution up to any row is one direct evaluation of F, not a
        loop."""
        a = 1.0 + (mag - 1.0) / 2.0
        b = (mag - 1.0) / 2.0

        def f(x, radius):
            if radius <= 0.0:
                return 0.0
            x = min(max(x, 0.0), radius)
            return a * x + b * (radius / math.pi) * math.sin(math.pi * x / radius)

        h_top = self._lo(handle_rect)
        h_height = self._len(handle_rect)

        if row <= center_row:
            radius = center_row - row_lo
            total = f(radius, radius)
            cdf = total - f(center_row - row, radius)
            half_frac = cdf / total if total > 0.0 else (row - row_lo) / max(radius, 1e-9)
            frac = 0.5 * half_frac
        else:
            radius = row_hi - center_row
            total = f(radius, radius)
            cdf = f(row - center_row, radius)
            half_frac = cdf / total if total > 0.0 else (row - center_row) / max(radius, 1e-9)
            frac = 0.5 + 0.5 * half_frac

        return min(max(h_top + int(frac * h_height), h_top + 2), h_top + h_height - 2)

    def paintEvent(self, event):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        style = self.style()
        painter = QPainter(self)
        groove_rect, handle_rect = self._paint_groove_and_handle(painter, style, opt)

        if self._markers and groove_rect.isValid() and self._len(groove_rect) > 0:
            handle_style = self._magnifier_style
            plain = handle_style == "plain"
            window = None if plain else self._magnifier_window(groove_rect, handle_rect)
            groove_color = QColor(_SCROLLBAR_COLORS["groove"])
            track_weight = self._track_marker_alpha()
            handle_weight = (100 - _SCROLLBAR_STYLE["handle_opacity"]) / 100.0
            mpen = QPen()
            mpen.setWidth(2)
            # across-the-track extent of a tick, and the track's own
            # start/length along it (see the orientation helpers)
            x1, x2 = self._cross_span(groove_rect)
            groove_top = self._lo(groove_rect)
            groove_height = self._len(groove_rect)

            fisheye = None  # (row_lo, row_hi, center_row) for fisheye/circle
            if window is not None and handle_style != "hard_cutoff":
                w_offset, w_page, w_span, _w_mag = window
                w_rows = self._total_rows
                center_row = (w_offset + w_page / 2.0) / (w_span / w_rows)
                row_lo, row_hi = self._fisheye_window(groove_rect, handle_rect, w_rows, center_row)
                fisheye = (row_lo, row_hi, center_row)

            # Ordinary track markers, at their plain position, dimmed by
            # track_opacity only. Whenever the handle draws its own
            # markers (every style but a magnifier that had to give up),
            # the handle's rect is clipped out here so nothing painted
            # with track_opacity ever ends up under the handle's own
            # translucent fill -- that overlap is what used to stack
            # track_opacity on top of handle_opacity.
            handle_draws_markers = plain or window is not None
            painter.save()
            painter.setOpacity(self._track_marker_alpha())
            if handle_draws_markers:
                painter.setClipRegion(QRegion(groove_rect).subtracted(QRegion(handle_rect)))
            for fraction, color in self._markers:
                y = groove_top + int(fraction * groove_height)
                mpen.setColor(_contrasting_marker_color(color, groove_color, track_weight))
                painter.setPen(mpen)
                self._draw_tick(painter, y, x1, x2)
            painter.restore()

            # Markers under the handle. Painted *before* the handle (same
            # side of the paint order as the groove and the ordinary
            # track markers above), solid/full-color, no opacity applied
            # here at all -- so that when _paint_handle fills this same
            # rect next with its own translucent color, Qt composites
            # the handle over these markers exactly the way it
            # composites the handle over the plain groove elsewhere.
            # That's what makes handle_opacity (and only handle_opacity)
            # the thing that dims them, in every style; track_opacity,
            # applied only to the ordinary markers above, never touches
            # this block.
            if handle_draws_markers:
                painter.save()
                painter.setClipRect(handle_rect)
                if plain:
                    # No magnification: each marker at the same plain
                    # position the ordinary pass would have drawn it at
                    # (clipped to the handle here, to the rest of the
                    # groove above).
                    for fraction, color in self._markers:
                        y = groove_top + int(fraction * groove_height)
                        mpen.setColor(_contrasting_marker_color(color, groove_color, handle_weight))
                        painter.setPen(mpen)
                        self._draw_tick(painter, y, x1, x2)
                elif handle_style == "hard_cutoff":
                    offset, page, span, _mag = window
                    rows = self._total_rows
                    unit_per_row = span / rows
                    for fraction, color in self._markers:
                        row = round(fraction * (rows - 1))
                        y = self._hard_cutoff_row_to_y(row, offset, page, unit_per_row, handle_rect)
                        if y is None:
                            continue
                        mpen.setColor(_contrasting_marker_color(color, groove_color, handle_weight))
                        painter.setPen(mpen)
                        self._draw_tick(painter, y, x1, x2)
                else:
                    _offset, _page, _span, mag = window
                    rows = self._total_rows
                    row_lo, row_hi, center_row = fisheye
                    row_to_y = self._circle_row_to_y if handle_style == "circle" else self._fisheye_row_to_y
                    for fraction, color in self._markers:
                        row = fraction * (rows - 1)
                        # Only rows inside the symmetric window around
                        # the view's center go through the transfer
                        # curve -- everything else was already painted
                        # above, at its ordinary track position.
                        if row < row_lo or row > row_hi:
                            continue
                        y = row_to_y(row, center_row, mag, row_lo, row_hi, handle_rect)
                        mpen.setColor(_contrasting_marker_color(color, groove_color, handle_weight))
                        painter.setPen(mpen)
                        self._draw_tick(painter, y, x1, x2)
                painter.restore()

        self._paint_handle(painter, handle_rect)

        painter.end()


# ---------- Sleeplog Visualizer glue ----------

MarkerScrollBar = _SelectionMarkerScrollBar

SCROLLBAR_HANDLE_STYLES = [("plain", "Plain"), ("fisheye", "Fisheye"), ("circle", "More fisheye")]


def apply_scrollbar_theme(ui_colors: dict, handle_opacity: int, track_opacity: int,
                          marker_luma_threshold: int, handle_style: str):
    """Point every themed scrollbar at the active theme (colors from its
    "ui" group, the rest from its look) and repaint them."""
    _SCROLLBAR_COLORS["groove"] = ui_colors.get("scrollbar_groove", _SCROLLBAR_COLORS["groove"])
    _SCROLLBAR_COLORS["handle"] = ui_colors.get("scrollbar_handle", _SCROLLBAR_COLORS["handle"])
    _SCROLLBAR_STYLE["handle_opacity"] = int(handle_opacity)
    _SCROLLBAR_STYLE["track_opacity"] = min(int(track_opacity), 90)
    _SCROLLBAR_STYLE["marker_luma_threshold"] = int(marker_luma_threshold)
    _SCROLLBAR_STYLE["handle_style"] = (handle_style if handle_style in _SCROLLBAR_HANDLE_STYLES
                                        else _DEFAULT_SCROLLBAR_HANDLE_STYLE)
    app = QApplication.instance()
    if app is not None:
        for w in app.allWidgets():
            if isinstance(w, _ThemedScrollBar):
                w.update()
