"""
Awake window (no Qt, like analysis.py).

Awake window (Settings -> Chart -> Awake window): a time of day From..To
(it may cross midnight) on chosen weekdays. window_days() says for each
such day inside the log how much of the window was awake, from the main
sleeps (so Ignore naps / Ignore short wakes decide what counts as asleep:
an ignored nap is awake, a merged short wake is asleep). A day counts as
fully awake when at least `share` of its window was awake, not awake when
at least `share` of it was asleep, else partly (share 100% = all or
nothing). Times are display times, like the chart's
axis. A window that crosses midnight belongs to the weekday it starts on.

Predicted days (past the log's end, with the prediction on) are counted
the same way from the prediction's sleep blocks (future_window_days); the
Statistics counts are the logged days only.

(A probability of being awake / fuzzy prediction was tried in
v2026.12.15.7-.12 and taken out on Ragnar's request, to be rethought;
see docs/Notes.md.)
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import analysis as A

WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# ---------- awake window ----------

def parse_hm(text: str, default: float = 0.0) -> float:
    """"HH:MM" -> hours."""
    try:
        h, m = str(text).split(":")[:2]
        return min(max(int(h) + int(m) / 60.0, 0.0), 24.0)
    except (ValueError, TypeError):
        return default


def days_text(weekdays) -> str:
    """Mon-Fri, Sat+Sun, Mon, Wed, Fri ..."""
    on = [i for i in range(7) if i < len(weekdays) and weekdays[i]]
    if len(on) == 7:
        return "every day"
    if not on:
        return "no days"
    runs, start = [], on[0]
    for a, b in zip(on, on[1:] + [None]):
        if b != a + 1:
            runs.append((start, a))
            start = b
    parts = []
    for a, b in runs:
        if a == b:
            parts.append(WEEKDAY_NAMES[a])
        elif b == a + 1:
            parts.append(f"{WEEKDAY_NAMES[a]}+{WEEKDAY_NAMES[b]}")
        else:
            parts.append(f"{WEEKDAY_NAMES[a]}–{WEEKDAY_NAMES[b]}")
    return ", ".join(parts)


def window_spans(first: datetime, last: datetime, from_h: float, to_h: float,
                 weekdays) -> list[tuple[date, datetime, datetime]]:
    """(day, window start, window end) for every chosen weekday whose
    window lies inside first..last (display time). From == To = 24 h."""
    length = (to_h - from_h) % 24.0 or 24.0
    out = []
    d = first.date() - timedelta(days=1)
    while True:
        start = datetime.combine(d, datetime.min.time()) + timedelta(hours=from_h)
        if first.tzinfo is not None:
            start = start.replace(tzinfo=first.tzinfo)
        if start > last:
            return out
        end = start + timedelta(hours=length)
        if start >= first and end <= last and weekdays[d.weekday()]:
            out.append((d, start, end))
        d += timedelta(days=1)


@dataclass(frozen=True)
class WindowDay:
    day: date
    start: datetime
    end: datetime
    awake_hours: float
    kind: str                 # "awake", "part", "asleep"
    predicted: bool = False   # past the log's end (kind from the predicted sleeps)

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600.0


def classify(awake: float, total: float, share: float) -> str:
    """Fully awake when at least `share` of the window was awake, not
    awake when at least `share` of it was asleep, else partly (Count as
    full from; share is 50% or more, so the two can't both hold)."""
    if total <= 0:
        return "asleep"
    if awake >= total * share - 1e-6:
        return "awake"
    if total - awake >= total * share - 1e-6:
        return "asleep"
    return "part"


def asleep_in(sleeps: list[tuple[datetime, datetime]], starts: list[datetime],
              ws: datetime, we: datetime) -> float:
    """Hours of ws..we inside `sleeps` (sorted spans; `starts` their starts)."""
    asleep = 0.0
    i = max(bisect.bisect_left(starts, ws) - 1, 0)
    while i < len(sleeps) and sleeps[i][0] < we:
        a, b = sleeps[i]
        lo, hi = max(a, ws), min(b, we)
        if hi > lo:
            asleep += (hi - lo).total_seconds() / 3600.0
        i += 1
    return asleep


def window_days(sleeps: list[tuple[datetime, datetime]], first: datetime, last: datetime,
                from_h: float, to_h: float, weekdays, share: float) -> list[WindowDay]:
    """The chosen days inside the log with their awake time in the window.
    `sleeps`: asleep spans (display time), sorted by start."""
    starts = [a for a, _b in sleeps]
    out = []
    for d, ws, we in window_spans(first, last, from_h, to_h, weekdays):
        total = (we - ws).total_seconds() / 3600.0
        awake = max(total - asleep_in(sleeps, starts, ws, we), 0.0)
        out.append(WindowDay(d, ws, we, awake, classify(awake, total, share)))
    return out


@dataclass
class WindowSummary:
    days: int = 0
    awake: int = 0
    part: int = 0
    asleep: int = 0
    mean_awake: float | None = None
    window_hours: float = 0.0

    def text(self) -> str:
        if not self.days:
            return "no such days"
        pct = 100.0 * self.awake / self.days
        return (f"fully awake on {self.awake} of {self.days} days ({pct:.0f}%), partly "
                f"{self.part}, not awake {self.asleep}; mean awake {A.fmt_hm(self.mean_awake)} "
                f"of {A.fmt_hm(self.window_hours)}")


def summarize_window(days: list[WindowDay]) -> WindowSummary:
    past = [d for d in days if not d.predicted]
    if not past:
        return WindowSummary()
    return WindowSummary(len(past), sum(d.kind == "awake" for d in past),
                         sum(d.kind == "part" for d in past),
                         sum(d.kind == "asleep" for d in past),
                         sum(d.awake_hours for d in past) / len(past), past[0].hours)


def future_window_days(predicted: list[tuple[datetime, datetime]], start: datetime,
                       end: datetime, from_h: float, to_h: float, weekdays,
                       share: float) -> list[WindowDay]:
    """Chosen days whose window lies past the log's end (start..end),
    classified by the predicted sleeps (the prediction's blocks) like the
    logged days."""
    sleeps = sorted(predicted)
    starts = [a for a, _b in sleeps]
    out = []
    for d, ws, we in window_spans(start, end, from_h, to_h, weekdays):
        total = (we - ws).total_seconds() / 3600.0
        awake = max(total - asleep_in(sleeps, starts, ws, we), 0.0)
        out.append(WindowDay(d, ws, we, awake, classify(awake, total, share), True))
    return out
