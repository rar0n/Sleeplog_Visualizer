"""
The date format for everything the program shows (Settings -> Time Zones
-> Date format, settings key date_format, shared by all themes): the Sleep
log table (also how typed dates are read), hover and crosshair texts, the
chart's row dates, info lines, messages, PDF pages and the date pickers.
Files keep their own formats (Sleeplog yyyy.MM.dd, Sleepmeter FE, JSON),
whatever is chosen here.

D() / DT() give the strftime format of a date / date and time; use them in
f-strings as f"{when:{DT()}}". qt_date() is the same for QDateEdit.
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
DEFAULT = "yyyy.mm.dd"

_key = DEFAULT


def set_date_format(key: str) -> None:
    global _key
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
