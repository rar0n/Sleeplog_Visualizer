"""
The date format for everything the program shows (Settings -> Time Zones
-> Date format, settings key date_format, shared by all themes): the Sleep
log table (also how typed dates are read), hover and crosshair texts, the
chart's row dates, info lines, messages, PDF pages and the date pickers.
Files keep their own formats (Sleeplog yyyy.MM.dd, Sleepmeter FE, JSON),
whatever is chosen here.

D() / DT() give the strftime format of a date / date and time; use them in
f-strings as f"{when:{DT()}}". qt_date() is the same for QDateEdit. "locale"
= the operating system's short date format (read when chosen / at start).
"""
from __future__ import annotations

# key (as saved) -> (label in Settings, strftime format, Qt display format)
DATE_FORMATS: dict[str, tuple[str, str, str]] = {
    "yyyy.mm.dd": ("2026.12.31 (yyyy.mm.dd)", "%Y.%m.%d", "yyyy.MM.dd"),
    "yyyy-mm-dd": ("2026-12-31 (ISO, yyyy-mm-dd)", "%Y-%m-%d", "yyyy-MM-dd"),
    "dd.mm.yyyy": ("31.12.2026 (dd.mm.yyyy)", "%d.%m.%Y", "dd.MM.yyyy"),
    "dd/mm/yyyy": ("31/12/2026 (dd/mm/yyyy)", "%d/%m/%Y", "dd/MM/yyyy"),
    "mm/dd/yyyy": ("12/31/2026 (mm/dd/yyyy, US)", "%m/%d/%Y", "MM/dd/yyyy"),
}
LOCALE = "locale"  # the operating system's short date format (QLocale.system())
LOCALE_LABEL = "System locale (set in the OS)"
DEFAULT = "yyyy.mm.dd"

_key = DEFAULT


def _locale_formats() -> tuple[str, str]:
    """(strftime, Qt) of the OS locale's short date format, numbers only and
    with a 4-digit year (short formats often have 2: "dd.MM.yy")."""
    import re
    from PySide6.QtCore import QLocale
    qt = QLocale.system().dateFormat(QLocale.ShortFormat)
    qt = re.sub(r"y+", "yyyy", qt)
    qt = re.sub(r"M+", "MM", qt)
    qt = re.sub(r"d+", "dd", qt)
    qt = re.sub(r"[^yMd./\- ]", "", qt).strip() or "yyyy-MM-dd"
    py = qt.replace("yyyy", "%Y").replace("MM", "%m").replace("dd", "%d")
    return py, qt


def locale_example() -> str:
    """The locale's format as text, for the Settings list."""
    from datetime import date
    return date(2026, 12, 31).strftime(_locale_formats()[0])


def set_date_format(key: str) -> None:
    global _key
    if key == LOCALE:
        py, qt = _locale_formats()
        DATE_FORMATS[LOCALE] = (LOCALE_LABEL, py, qt)
    _key = key if key in DATE_FORMATS else DEFAULT


def key() -> str:
    return _key


def D() -> str:  # noqa: N802 - short on purpose, used inside f-strings
    """strftime format of a date."""
    return DATE_FORMATS[_key][1]


def DT() -> str:  # noqa: N802
    """strftime format of a date and time (24 h clock)."""
    return DATE_FORMATS[_key][1] + " %H:%M"


def qt_date() -> str:
    """QDateEdit display format of a date."""
    return DATE_FORMATS[_key][2]


# ---------- reading dates (lenient) ----------
# The order of a date's three numbers; the separator (. - / or space) is
# never checked, so "2026-12-31" and "2026.12.31" read the same.
YMD, DMY, MDY = "ymd", "dmy", "mdy"
ORDER_OF = {"%Y": YMD, "%d": DMY, "%m": MDY}  # by a format's first field
# Settings -> Time Zones -> Records -> Date format (records_date_format):
# how dates in a Sleeplog text file are read. Saving always writes the
# standard Sleeplog format (yyyy.MM.dd HH:mm).
RECORD_AUTO = "auto"
RECORD_FORMATS: dict[str, str] = {
    RECORD_AUTO: "Auto-detect",
    YMD: "Year first (2026.12.31, 2026-12-31)",
    DMY: "Day first (31.12.2026, 31/12/2026)",
    MDY: "Month first (12/31/2026, US)",
}
_DATE_RE = None


def display_order() -> str:
    """The Display date format's order (ymd / dmy / mdy)."""
    return ORDER_OF.get(D()[:2], YMD)


def split_date(text: str) -> tuple[str, str, str] | None:
    """The three numbers of a date ("31.12.2026", "2026-12-31", "12/31/26"), or None."""
    global _DATE_RE
    if _DATE_RE is None:
        import re
        _DATE_RE = re.compile(r"^\s*(\d{1,4})[./\- ](\d{1,2})[./\- ](\d{1,4})\s*$")
    m = _DATE_RE.match(text)
    return m.groups() if m else None


def guess_order(parts_list, fallback: str | None = None) -> str:
    """The order that fits every date's numbers (split_date results): a
    4-digit first number is year first; else a first number over 12 means
    day first and a second number over 12 month first. Neither: `fallback`
    (default: the Display format's order, or day first when that is year
    first, as day first is the most common outside the US)."""
    if any(len(p[0]) == 4 for p in parts_list):
        return YMD
    if any(int(p[0]) > 12 for p in parts_list):
        return DMY
    if any(int(p[1]) > 12 for p in parts_list):
        return MDY
    if fallback:
        return fallback
    order = display_order()
    return DMY if order == YMD else order


def make_date(parts: tuple[str, str, str], order: str):
    """A date from split_date numbers in `order`; ValueError if impossible.
    A 2-digit year is 2000 + it."""
    from datetime import date
    a, b, c = (int(p) for p in parts)
    if order == YMD:
        y, m, d = a, b, c
    elif order == DMY:
        d, m, y = a, b, c
    else:
        m, d, y = a, b, c
    if y < 100:
        y += 2000
    return date(y, m, d)


def parse_date(text: str):
    """A date typed in the Sleep log table, in any of the formats: the
    numbers decide the order where they can (guess_order); where they
    can't (both 12 or less), the Display format's order. ValueError if it
    isn't a date."""
    parts = split_date(text)
    if parts is None:
        raise ValueError(f"not a date: {text!r}")
    return make_date(parts, guess_order([parts]))
