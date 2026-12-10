"""
Import Sleepmeter FE (Android) .csv exports into a SleepLog, and export a
SleepLog in the same format (export_sleepmeter, at the end).

Parsing is carried over from the standalone sleeplogconverter.py:

  - The CSV is split into records by finding lines that start with a quoted
    datetime ("2024-01-31 07:15+01:00 ...). Notes may contain newlines and
    commas, so the csv module can't be used directly.
  - Fields: wake, sleep, bedtime, holes, type, dreams, aid, hindrances,
    tags, quality, notes. Notes is the last field and may contain commas,
    so a record is split on at most 10 commas.
  - Datetimes are "yyyy-MM-dd HH:mm" followed by a UTC offset. The log
    stores local wall-clock time, so the offset is not stored; it is only
    collected (tz_samples) to check the Records time zone against, and
    to offer a zone that fits the file (suggest_timezone).
  - Holes are "start-end|start-end" in minutes after sleep time; each hole
    becomes an extra wake/re-sleep pair inside the same sleep cycle.
  - Records are newest-first in the file; they are reversed to
    chronological order.
  - The cycle can start at sleep time (default) or bedtime. Holes are
    always computed from sleep time.

Each Sleepmeter record becomes one sleep cycle in the log (its pairs
grouped together, with a blank-line group break after it). Non-empty notes
go into the Notes column of the cycle's first pair.

Ratings (include_ratings): the quality field (0..10) is the sleep quality,
the dreams field ("NONE", or TYPE:MOOD[:THEME...] per dream joined by "|",
e.g. "GOOD:0:TEST"; the mood -5..+5 is the dream quality) is kept as it is.
Both go on the cycle's first pair (SleepLog.sleep_quality / .dreams).
Sleepmeter writes quality 5 when it was never set, so with
skip_default_quality a 5 counts as not rated.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from data_model import SLEEP_QUALITY_RANGE, SleepLog, parse_dreams
from timezone_settings import DSTRule, TimezoneSettings, TZMode

SLEEPMETER_FMT = "%Y-%m-%d %H:%M"
SLEEPLOG_FMT = "%Y.%m.%d %H:%M"

# A record starts with a double-quoted datetime at the start of a line.
RECORD_START_RE = re.compile(r'(?:^|\n)"20\d\d-\d\d-\d\d \d\d:\d\d[+-]')
# The UTC offset right after the datetime: "+01:00" (also "+0100").
OFFSET_RE = re.compile(r"([+-])(\d\d):?(\d\d)")

FIELDS_BEFORE_NOTES = 10
FIELDNAMES = ["wake", "sleep", "bedtime", "holes", "type",
              "dreams", "aid", "hindrances", "tags", "quality", "notes"]


class SleepmeterImportError(Exception):
    """Raised when the file can't be read as a Sleepmeter FE export at all."""


@dataclass
class SleepmeterResult:
    log: SleepLog
    record_count: int = 0          # records found in the file
    cycle_count: int = 0           # records successfully converted
    warnings: list[str] = field(default_factory=list)
    # (local wall-clock time, UTC offset the phone recorded with it) for the
    # sleep, wake and bedtime of every imported record. Used to offer the
    # file's time zone as the Records time zone (see suggest_timezone).
    tz_samples: list[tuple[datetime, timedelta]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Parsing helpers (from sleeplogconverter.py)
# ---------------------------------------------------------------------------

def split_into_records(raw: str) -> list[str]:
    """Split the raw file body (after the header line) into one string per
    record. Newlines inside a record (multi-line notes) are kept, since the
    Notes column is multi-line."""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    first_newline = raw.find("\n")
    if first_newline < 0:
        return []
    body = raw[first_newline + 1:]

    boundaries = []
    for m in RECORD_START_RE.finditer(body):
        pos = m.start()
        if body[pos] != '"':
            pos += 1  # skip the leading \n
        boundaries.append(pos)

    records = []
    for i, start in enumerate(boundaries):
        end = boundaries[i + 1] if i + 1 < len(boundaries) else len(body)
        records.append(body[start:end].strip())
    return records


def strip_quotes(val: str) -> str:
    """Remove one layer of surrounding double-quotes, or an unclosed opening quote."""
    val = val.strip()
    if val.startswith('"') and val.endswith('"') and len(val) >= 2:
        return val[1:-1]
    if val.startswith('"'):
        return val[1:]
    return val


def parse_row(line: str) -> dict[str, str]:
    parts = line.split(",", FIELDS_BEFORE_NOTES)
    return {name: (strip_quotes(parts[i]) if i < len(parts) else "")
            for i, name in enumerate(FIELDNAMES)}


def parse_dt(raw: str) -> datetime:
    """Parse a Sleepmeter datetime, ignoring the timezone offset."""
    return datetime.strptime(raw[:16], SLEEPMETER_FMT)


def parse_offset(raw: str) -> timedelta | None:
    """The UTC offset after a Sleepmeter datetime ("...07:15+01:00"), or
    None if there is none."""
    m = OFFSET_RE.match(raw.strip()[16:])
    if not m:
        return None
    sign = -1 if m.group(1) == "-" else 1
    return sign * timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))


def fmt_dt(dt: datetime) -> str:
    return dt.strftime(SLEEPLOG_FMT)


def parse_holes(holes_str: str, sleep_dt: datetime) -> list[tuple[datetime, datetime]]:
    """Holes field -> [(woke_dt, resleep_dt), ...], minutes counted from sleep_dt."""
    holes = []
    for part in (holes_str or "").strip().split("|"):
        part = part.strip()
        if not part:
            continue
        start_str, end_str = part.split("-")
        holes.append((sleep_dt + timedelta(minutes=int(start_str)),
                      sleep_dt + timedelta(minutes=int(end_str))))
    return holes


def build_cycle(row: dict[str, str], use_bedtime: bool) -> tuple[list[datetime], list[str]]:
    """One record -> (timestamps for the cycle, warnings)."""
    warnings = []
    wake_dt = parse_dt(row["wake"])
    sleep_dt = parse_dt(row["sleep"])
    start_dt = parse_dt(row["bedtime"]) if use_bedtime else sleep_dt

    holes = parse_holes(row.get("holes", ""), sleep_dt)
    for i in range(len(holes) - 1):
        if holes[i + 1][0] <= holes[i][1]:
            warnings.append(
                f"Overlapping or adjacent holes in the sleep starting {fmt_dt(sleep_dt)} "
                f"(holes {i + 1} and {i + 2}); imported as-is.")

    stamps = [start_dt]
    for woke, resleep in holes:
        stamps += [woke, resleep]
    stamps.append(wake_dt)
    return stamps, warnings


def check_order(rows: list[dict[str, str]]) -> list[str]:
    """Ordering sanity checks on chronological rows (the converter's -a option)."""
    warnings = []
    prev_wake = prev_sleep = None
    for row in rows:
        try:
            sleep_dt, wake_dt, bed_dt = parse_dt(row["sleep"]), parse_dt(row["wake"]), parse_dt(row["bedtime"])
        except ValueError:
            continue
        label = fmt_dt(sleep_dt)
        if bed_dt > sleep_dt:
            warnings.append(f"Bedtime is after sleep time for the sleep starting {label}.")
        if sleep_dt >= wake_dt:
            warnings.append(f"Sleep time is not before wake time for the sleep starting {label}.")
        if prev_sleep is not None:
            if sleep_dt == prev_sleep:
                warnings.append(f"Duplicate sleep: {label} \u2192 {fmt_dt(wake_dt)}.")
            elif sleep_dt < prev_sleep:
                warnings.append(f"Sleep time goes backwards at {label} (previous was {fmt_dt(prev_sleep)}).")
        if prev_wake is not None and sleep_dt < prev_wake:
            warnings.append(f"Sleep starting {label} overlaps the previous one (woke {fmt_dt(prev_wake)}).")
        prev_sleep, prev_wake = sleep_dt, wake_dt
    return warnings


def parse_quality(raw: str) -> int | None:
    """The quality field as 0..10, or None if it isn't one."""
    try:
        value = int(str(raw).strip())
    except ValueError:
        return None
    lo, hi = SLEEP_QUALITY_RANGE
    return value if lo <= value <= hi else None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def import_sleepmeter(path: str | Path, use_bedtime: bool = False,
                      include_notes: bool = True, include_ratings: bool = True,
                      skip_default_quality: bool = True) -> SleepmeterResult:
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:
        raise SleepmeterImportError(f"'{path.name}' is not a UTF-8 text file: {e}") from e

    records = split_into_records(raw)
    if not records:
        raise SleepmeterImportError(
            f"No Sleepmeter FE records found in '{path.name}'. Expected a .csv export "
            f"whose lines start with a quoted date like \"2024-01-31 07:15+01:00\".")

    result = SleepmeterResult(log=SleepLog(), record_count=len(records))
    rows = []
    for rec in records:
        try:
            rows.append(parse_row(rec))
        except Exception as e:  # noqa: BLE001 -- keep going, report it
            result.warnings.append(f"Could not parse a record, skipped ({e}): {rec[:60]}")

    rows.reverse()  # Sleepmeter FE is newest-first
    result.warnings += check_order(rows)

    log = result.log
    for row in rows:
        try:
            stamps, warns = build_cycle(row, use_bedtime)
        except Exception as e:  # noqa: BLE001
            result.warnings.append(f"Skipped record (wake={row.get('wake', '?')}): {e}")
            continue
        result.warnings += warns
        for key in ("sleep", "wake", "bedtime"):
            offset = parse_offset(row.get(key, ""))
            if offset is not None:
                result.tz_samples.append((parse_dt(row[key]), offset))
        first_pair = len(log.timestamps) // 2
        log.timestamps.extend(stamps)
        log.group_breaks.add(len(log.timestamps) - 1)
        notes = (row.get("notes") or "").replace('""', '"').strip()
        if include_notes and notes:
            log.notes[first_pair] = notes
        if include_ratings:
            quality = parse_quality(row.get("quality", ""))
            if quality is not None and not (skip_default_quality and quality == EXPORT_QUALITY_DEFAULT):
                log.sleep_quality[first_pair] = quality
            dreams = (row.get("dreams") or "").strip()
            if parse_dreams(dreams):
                log.dreams[first_pair] = dreams
        result.cycle_count += 1

    # No trailing blank line after the very last cycle
    log.group_breaks.discard(len(log.timestamps) - 1)
    return result


# ---------------------------------------------------------------------------
# The file's time zone
# ---------------------------------------------------------------------------

def _fits(tz: TimezoneSettings, local: datetime, offset: timedelta) -> bool:
    """True if `tz` gives `offset` at wall-clock time `local`. Within two
    hours of a DST change either side's offset counts: the hour that is
    repeated when clocks go back can't be told apart from the time alone."""
    try:
        return any(tz.utc_offset(local + timedelta(hours=h)) == offset for h in (0, -2, 2))
    except ValueError:  # unknown zone name
        return False


def count_mismatches(tz: TimezoneSettings, samples: list[tuple[datetime, timedelta]]) -> int:
    """How many of `samples` (local time, recorded offset) `tz` disagrees with."""
    return sum(not _fits(tz, local, offset) for local, offset in samples)


def _fits_all(tz: TimezoneSettings, samples: list[tuple[datetime, timedelta]]) -> bool:
    """Stops at the first sample that doesn't fit (most zones fail at once)."""
    return all(_fits(tz, local, offset) for local, offset in samples)


def describe_offsets(samples: list[tuple[datetime, timedelta]]) -> str:
    """The distinct offsets in `samples`, e.g. "UTC+01:00 and UTC+02:00"."""
    def fmt(off: timedelta) -> str:
        minutes = int(off.total_seconds() // 60)
        sign = "+" if minutes >= 0 else "-"
        return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"
    names = [fmt(o) for o in sorted({o for _, o in samples})]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def suggest_timezone(samples: list[tuple[datetime, timedelta]],
                     current: TimezoneSettings) -> TimezoneSettings | None:
    """A time zone that fits every recorded offset in `samples`, or None.

    Tried in order:
      1. A manual UTC offset: one offset -> that offset, no DST; two offsets
         one hour apart -> the lower one with the EU DST rule. Unambiguous,
         so it comes first. Whole hours only (the manual setting's unit).
      2. A named zone (common_zone_names) that fits, preferring the region
         of the current zone (e.g. another "Europe/..." zone).
    None if nothing fits all samples (e.g. a log with trips across zones)."""
    if not samples:
        return None
    offsets = sorted({o for _, o in samples})
    candidates = []
    whole = all(o.total_seconds() % 3600 == 0 for o in offsets)
    if whole and len(offsets) == 1:
        candidates.append(TimezoneSettings(
            mode=TZMode.MANUAL, iana_name=current.iana_name,
            manual_utc_offset_hours=int(offsets[0].total_seconds() // 3600),
            manual_dst_rule=DSTRule.NONE))
    elif whole and len(offsets) == 2 and offsets[1] - offsets[0] == timedelta(hours=1):
        candidates.append(TimezoneSettings(
            mode=TZMode.MANUAL, iana_name=current.iana_name,
            manual_utc_offset_hours=int(offsets[0].total_seconds() // 3600),
            manual_dst_rule=DSTRule.EU))
    for tz in candidates:
        if _fits_all(tz, samples):
            return tz

    region = current.iana_name.split("/")[0] + "/"
    names = TimezoneSettings.common_zone_names()
    names = [n for n in names if n.startswith(region)] + [n for n in names if not n.startswith(region)]
    for name in names:
        tz = TimezoneSettings(mode=TZMode.IANA, iana_name=name,
                              manual_utc_offset_hours=current.manual_utc_offset_hours,
                              manual_dst_rule=current.manual_dst_rule)
        if _fits_all(tz, samples):
            return tz
    return None


# ---------------------------------------------------------------------------
# Export (the same .csv format)
# ---------------------------------------------------------------------------

# As in a real Sleepmeter FE export (Ragnar's file, 2026-12-08): plain
# header, quoted times with a +HHMM offset, holes unquoted, the fields we
# don't have as Sleepmeter writes them by default, notes quoted.
EXPORT_HEADER = "wake,sleep,bedtime,holes,type,dreams,aid,hindrances,tags,quality,notes"
EXPORT_TYPE = "NIGHT_SLEEP"
EXPORT_NONE = "NONE"     # no dreams; aid, hindrances, tags
EXPORT_QUALITY_DEFAULT = 5  # what Sleepmeter writes when the quality was never set


def _sm_time(dt: datetime, tz: TimezoneSettings) -> str:
    off = tz.utc_offset(dt)
    minutes = int(off.total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    h, m = divmod(abs(minutes), 60)
    return f"{dt.strftime(SLEEPMETER_FMT)}{sign}{h:02d}{m:02d}"


def sleepmeter_records(log: SleepLog, hole_max_minutes: int = 0, nap_max_minutes: int = 0
                       ) -> list[tuple[list[int], datetime, datetime]]:
    """(pair indices, sleep time, wake time) per record, oldest first.
    Sleeps with a wake shorter than `hole_max_minutes` between them are one
    record (0 = every sleep its own record, as Settings' Ignore short wakes
    off); then records asleep less than `nap_max_minutes` are left out
    (0 = keep all, as Ignore naps off). A last sleep without a wake-up is
    left out."""
    ts = log.timestamps
    out: list[list[int]] = []
    for p in range(len(ts) // 2):
        if out and hole_max_minutes > 0:
            gap = (ts[2 * p] - ts[2 * out[-1][-1] + 1]).total_seconds() / 60.0
            if 0 <= gap < hole_max_minutes:
                out[-1].append(p)
                continue
        out.append([p])
    if nap_max_minutes > 0:
        out = [r for r in out
               if sum((ts[2 * q + 1] - ts[2 * q]).total_seconds() for q in r) / 60.0
               >= nap_max_minutes]
    return [(r, ts[2 * r[0]], ts[2 * r[-1] + 1]) for r in out]


def export_sleepmeter(log: SleepLog, path: str | Path, recording_tz: TimezoneSettings,
                      include_notes: bool = True, hole_max_minutes: int = 0,
                      nap_max_minutes: int = 0) -> int:
    """Writes `log` as a Sleepmeter FE .csv (newest first, times with their
    UTC offset in the Records zone, bedtime = sleep time, the wakes inside
    a record as holes in minutes after sleep time, notes joined). Returns
    the number of records. The ratings go along: the sleep quality (5,
    Sleepmeter's default, when not rated) and the dreams."""
    ts = log.timestamps
    lines = [EXPORT_HEADER]
    records = sleepmeter_records(log, hole_max_minutes, nap_max_minutes)
    for pairs, sleep, wake in reversed(records):
        holes = []
        for a, b in zip(pairs, pairs[1:]):
            start = int((ts[2 * a + 1] - sleep).total_seconds() // 60)
            end = int((ts[2 * b] - sleep).total_seconds() // 60)
            holes.append(f"{start}-{end}")
        notes = "\n".join(log.notes[p] for p in pairs if log.notes.get(p)) if include_notes else ""
        times = [f'"{_sm_time(t, recording_tz)}"' for t in (wake, sleep, sleep)]
        # Ratings: the first rated pair's quality; every pair's dreams.
        quality = next((log.sleep_quality[p] for p in pairs if p in log.sleep_quality),
                       EXPORT_QUALITY_DEFAULT)
        dreams = "|".join(log.dreams[p] for p in pairs if parse_dreams(log.dreams.get(p, "")))
        fields = times + ["|".join(holes), EXPORT_TYPE, dreams or EXPORT_NONE] + [
            EXPORT_NONE] * 3 + [str(quality), '"' + notes.replace('"', '""') + '"']
        lines.append(",".join(fields))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(records)
