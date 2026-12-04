"""
Import Sleepmeter FE (Android) .csv exports into a SleepLog.

Parsing is carried over from the standalone sleeplogconverter.py:

  - The CSV is split into records by finding lines that start with a quoted
    datetime ("2024-01-31 07:15+01:00 ...). Notes may contain newlines and
    commas, so the csv module can't be used directly.
  - Fields: wake, sleep, bedtime, holes, type, dreams, aid, hindrances,
    tags, quality, notes. Notes is the last field and may contain commas,
    so a record is split on at most 10 commas.
  - Datetimes are "yyyy-MM-dd HH:mm" followed by a UTC offset, which is
    ignored (the log stores local wall-clock time).
  - Holes are "start-end|start-end" in minutes after sleep time; each hole
    becomes an extra wake/re-sleep pair inside the same sleep cycle.
  - Records are newest-first in the file; they are reversed to
    chronological order.
  - The cycle can start at sleep time (default) or bedtime. Holes are
    always computed from sleep time.

Each Sleepmeter record becomes one sleep cycle in the log (its pairs
grouped together, with a blank-line group break after it). Non-empty notes
go into the Notes column of the cycle's first pair.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from data_model import SleepLog

SLEEPMETER_FMT = "%Y-%m-%d %H:%M"
SLEEPLOG_FMT = "%Y.%m.%d %H:%M"

# A record starts with a double-quoted datetime at the start of a line.
RECORD_START_RE = re.compile(r'(?:^|\n)"20\d\d-\d\d-\d\d \d\d:\d\d[+-]')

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


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def import_sleepmeter(path: str | Path, use_bedtime: bool = False,
                      include_notes: bool = True) -> SleepmeterResult:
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
        first_pair = len(log.timestamps) // 2
        log.timestamps.extend(stamps)
        log.group_breaks.add(len(log.timestamps) - 1)
        notes = (row.get("notes") or "").strip()
        if include_notes and notes:
            log.notes[first_pair] = notes
        result.cycle_count += 1

    # No trailing blank line after the very last cycle
    log.group_breaks.discard(len(log.timestamps) - 1)
    return result
