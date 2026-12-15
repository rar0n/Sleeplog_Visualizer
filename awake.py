"""
Awake window and awake probability (no Qt, like analysis.py).

Awake window (Settings -> Chart -> Awake window): a time of day From..To
(it may cross midnight) on chosen weekdays. window_days() says for each
such day inside the log how much of the window was awake, from the main
sleeps (so Ignore naps / Ignore short wakes decide what counts as asleep:
an ignored nap is awake, a merged short wake is asleep). A day counts as
fully awake when at least `share` of its window was awake, not awake when
at least `share` of it was asleep, else partly (share 100% = all or
nothing). Times are display times, like the chart's
axis. A window that crosses midnight belongs to the weekday it starts on.

Awake probability (the fuzzy prediction): forecast() runs `samples`
possible futures around the projection's predicted blocks (the centre,
from the chosen projection method) and gives, per 5-minute slot past the
log's end, the share of futures asleep there. How far the futures spread
comes from one of:
  - "montecarlo": the fitted days' own day lengths and sleep lengths,
    drawn at random (recent days count more with the Weighted trend, by
    its half-life).
    Each predicted day moves the future's onsets by one drawn day length's
    difference from the mean day, so the spread grows the further out.
  - "backtest": rolling back-tests (horizon_errors): the projection method
    restarted at many past points of the log, each run on for the
    predicted days and compared with what really came. A future takes one
    such run's errors by distance from its start (hours since its last
    sleep), so its spread and bias are those measured at that distance.
Both draw the sleep lengths the same way. The random generator has a
fixed seed, so the same inputs always give the same picture.
"""
from __future__ import annotations

import bisect
import math
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import numpy as np

import analysis as A

WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
UNCERTAINTY_METHODS = {
    "montecarlo": "Monte Carlo (the fitted days' own spread)",
    "backtest": "Back-test (errors by distance from the start)",
}
PREDICTION_STYLES = {
    "sharp": "Sharp blocks",
    "fuzzy": "Fuzzy (opacity = probability asleep)",
    "fuzzy_outline": "Fuzzy + 50% outline",
}
SLOT_MINUTES = 5
SEED = 24601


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
    p_awake: float | None = None  # predicted days: chance of being fully awake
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


# ---------- probability of being asleep / awake ----------

@dataclass(frozen=True)
class CenterBlock:
    """A predicted sleep (the projection's), display time."""
    start: datetime
    end: datetime
    is_nap: bool = False


@dataclass
class Forecast:
    """P(asleep) per slot from `start` on, and the futures behind it."""
    start: datetime
    step_hours: float
    p_asleep: np.ndarray            # per slot, 0..1
    asleep: np.ndarray              # samples x slots, bool
    source: str = "montecarlo"      # the uncertainty method used
    note: str = ""

    @property
    def end(self) -> datetime:
        return self.start + timedelta(hours=self.step_hours * len(self.p_asleep))

    def index(self, t: datetime) -> int | None:
        i = int(math.floor((t - self.start).total_seconds() / 3600.0 / self.step_hours))
        return i if 0 <= i < len(self.p_asleep) else None

    def p_awake_at(self, t: datetime) -> float | None:
        i = self.index(t)
        return None if i is None else 1.0 - float(self.p_asleep[i])

    def slot_range(self, a: datetime, b: datetime) -> tuple[int, int] | None:
        """Slots covering a..b, clipped; None if outside."""
        n = len(self.p_asleep)
        i0 = int(math.floor((a - self.start).total_seconds() / 3600.0 / self.step_hours))
        i1 = int(math.ceil((b - self.start).total_seconds() / 3600.0 / self.step_hours))
        i0, i1 = max(i0, 0), min(i1, n)
        return (i0, i1) if i1 > i0 else None

    def window_chance(self, a: datetime, b: datetime, share: float) -> float | None:
        """Share of the futures awake for at least `share` of a..b."""
        r = self.slot_range(a, b)
        if r is None or a < self.start or b > self.end:
            return None
        i0, i1 = r
        awake_share = 1.0 - self.asleep[:, i0:i1].mean(axis=1)
        return float(np.mean(awake_share >= share - 1e-6))


def _weights(sleeps: list[A.Period], half_life_days: float) -> list[float]:
    if not sleeps:
        return []
    last = sleeps[-1].start
    hl = max(half_life_days, 0.1)
    return [0.5 ** ((last - p.start).total_seconds() / 86400.0 / hl) for p in sleeps]


def spread_pool(main_sleeps: list[A.Period], limits: tuple[float, float], use_brief: bool,
                half_life_days: float):
    """(day-length residuals, their weights, sleep-length residuals, their
    weights) of the fitted main sleeps, hours."""
    spans = [(a, b) for a, b in A.day_spans(main_sleeps, limits)
             if not a.skip_onset and not b.skip_onset]
    days = [(b.start - a.start).total_seconds() / 3600.0 for a, b in spans]
    day_w = _weights([b for _a, b in spans], half_life_days)
    usable = [p for p in main_sleeps if not p.skip_length]
    lengths = [p.asleep_hours if use_brief else p.hours for p in usable]
    len_w = _weights(usable, half_life_days)
    mean_day = (sum(w * d for w, d in zip(day_w, days)) / sum(day_w)) if days else 0.0
    mean_len = (sum(w * x for w, x in zip(len_w, lengths)) / sum(len_w)) if lengths else 0.0
    return ([d - mean_day for d in days], day_w, [x - mean_len for x in lengths], len_w)


def horizon_errors(main_sleeps: list[A.Period], method: str, fit_days: int,
                   limits: tuple[float, float], origins: int, horizon_days: float,
                   **kwargs) -> list[list[tuple[float, float]]]:
    """Rolling back-tests: from each of the last `origins` main sleeps'
    starts (the origin: the sleep before it ended), the projection fitted
    to the sleeps before it (fit_days of them, 0 = all) and run on for
    horizon_days. For each real onset in that time: (hours since the
    origin, real onset - nearest projected onset, hours; + = real later).
    One list per origin that had at least one onset to compare."""
    out = []
    n = len(main_sleeps)
    hi = limits[1]
    for j in range(max(4, n - origins), n):
        prev = main_sleeps[j - 1]
        origin = prev.end
        history = main_sleeps[:j]
        if fit_days > 0:
            since = prev.start - timedelta(days=fit_days)
            history = [p for p in history if p.start >= since]
        extra = dict(kwargs)
        for key in ("naps", "brief"):
            if extra.get(key):
                extra[key] = [p for p in extra[key] if p.start < origin]
        trend = A.project(history, method, limits, **extra)
        if trend is None:
            continue
        limit = origin + timedelta(days=horizon_days)
        guesses = []
        k = 0
        while k < 4000:
            t = trend.onset(k)
            if t > limit + timedelta(hours=trend.tau_hours):
                break
            if t > origin - timedelta(hours=trend.tau_hours):
                guesses.append(t)
            k += 1
        if not guesses:
            continue
        errs = []
        before = prev.start
        for p in main_sleeps[j:]:
            if p.start > limit:
                break
            gap = (p.start - before).total_seconds() / 3600.0
            before = p.start
            if gap > hi:
                break  # a gap in the log: the rest can't be compared
            if p.skip_onset:
                continue
            i = bisect.bisect_left(guesses, p.start)
            near = min((g for g in guesses[max(i - 1, 0):i + 1]),
                       key=lambda g: abs((p.start - g).total_seconds()))
            errs.append(((p.start - origin).total_seconds() / 3600.0,
                         (p.start - near).total_seconds() / 3600.0))
        if errs:
            out.append(errs)
    return out


def _error_at(run: list[tuple[float, float]], h: float) -> float:
    """A back-test run's error at h hours from its start (linear between
    its onsets, flat before the first)."""
    if h <= run[0][0]:
        return run[0][1]
    for (h0, e0), (h1, e1) in zip(run, run[1:]):
        if h <= h1:
            return e0 + (e1 - e0) * (h - h0) / max(h1 - h0, 1e-9)
    return run[-1][1]


def forecast(center: list[CenterBlock], start: datetime, end: datetime, pool, *,
             samples: int = 300, method: str = "montecarlo",
             runs: list[list[tuple[float, float]]] | None = None,
             origin: datetime | None = None) -> Forecast | None:
    """P(asleep) per SLOT_MINUTES slot from `start` (the log's end) to
    `end`. `center`: the projection's predicted blocks (they may begin
    before `start`; only what is past it counts). `pool`: spread_pool().
    method "backtest" needs `runs` (horizon_errors) and `origin` (the time
    the runs' hours count from: the end of the log's last sleep)."""
    if not center or end <= start:
        return None
    step = SLOT_MINUTES / 60.0
    n = int(math.ceil((end - start).total_seconds() / 3600.0 / step))
    if n <= 0:
        return None
    day_res, day_w, len_res, len_w = pool
    use_bt = method == "backtest" and runs
    rng = random.Random(SEED)
    asleep = np.zeros((samples, n), dtype=bool)
    center = sorted(center, key=lambda b: b.start)
    origin = origin or start
    longest = max((r[-1][0] for r in runs), default=0.0) if use_bt else 0.0
    for s in range(samples):
        offset = 0.0
        run = rng.choice(runs) if use_bt else None
        main_shift = 0.0
        main_len = 0.0
        for b in center:
            if b.is_nap:
                a = b.start + timedelta(hours=main_shift)
                e = b.end + timedelta(hours=main_shift)
            else:
                if use_bt:
                    h = (b.start - origin).total_seconds() / 3600.0
                    if h <= run[-1][0]:
                        shift = _error_at(run, h)
                    else:
                        cover = [r for r in runs if r[-1][0] >= h]
                        if cover:
                            shift = _error_at(rng.choice(cover), h)
                        else:  # past every run: the longest one's, growing like a random walk
                            far = max(runs, key=lambda r: r[-1][0])
                            shift = far[-1][1] * math.sqrt(h / max(longest, 1e-6))
                else:
                    if day_res:
                        offset += rng.choices(day_res, day_w)[0]
                    shift = offset
                main_len = rng.choices(len_res, len_w)[0] if len_res else 0.0
                main_shift = shift
                a = b.start + timedelta(hours=shift)
                e = b.end + timedelta(hours=shift + main_len)
            r0 = (a - start).total_seconds() / 3600.0 / step
            r1 = (e - start).total_seconds() / 3600.0 / step
            i0, i1 = max(int(round(r0)), 0), min(int(round(r1)), n)
            if i1 > i0:
                asleep[s, i0:i1] = True
    note = ""
    if method == "backtest" and not use_bt:
        note = "no back-test runs yet: Monte Carlo"
    return Forecast(start, step, asleep.mean(axis=0), asleep,
                    "backtest" if use_bt else "montecarlo", note)


def future_window_days(fc: Forecast | None, predicted: list[tuple[datetime, datetime]],
                       start: datetime, end: datetime, from_h: float, to_h: float, weekdays,
                       share: float) -> list[WindowDay]:
    """Chosen days whose window lies past the log's end (start..end),
    classified by the predicted sleeps (the prediction's blocks) like the
    logged days, with the chance of being fully awake (the share of the
    forecast's futures awake for at least `share` of it) when there is a
    forecast."""
    sleeps = sorted(predicted)
    starts = [a for a, _b in sleeps]
    out = []
    for d, ws, we in window_spans(start, end, from_h, to_h, weekdays):
        total = (we - ws).total_seconds() / 3600.0
        awake = max(total - asleep_in(sleeps, starts, ws, we), 0.0)
        p = fc.window_chance(ws, we, share) if fc is not None else None
        out.append(WindowDay(d, ws, we, awake, classify(awake, total, share), p, True))
    return out
