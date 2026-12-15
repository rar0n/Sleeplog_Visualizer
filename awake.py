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
possible timelines around the projection's predicted blocks (the centre,
from the chosen projection method) and gives, per 5-minute slot past the
log's end, the share of timelines asleep there. How far the timelines spread
comes from one of:
  - "montecarlo": each timeline gets its own day length error (drawn
    from the fit's standard error), which moves its onsets further the
    more days out, plus each onset a drawn scatter of the fitted onsets
    around the trend (recent days count more with the Weighted trend, by
    its half-life). Near days stay sharp; later ones drift apart.
  - "backtest": rolling back-tests (horizon_errors): the projection method
    restarted at many points of the log (origin_indices), each run on for
    the predicted days and compared with what really came. The errors are
    pooled by day since the start (error_spread, never narrower further
    out); each predicted sleep draws one from its day.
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
    """P(asleep) per slot from `start` on, and the timelines behind it."""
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
        """Share of the timelines awake for at least `share` of a..b."""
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


@dataclass
class SpreadPool:
    """What the Monte Carlo timelines draw from (hours)."""
    scatter: list[float]          # fitted onsets' distance from the trend's onsets
    scatter_w: list[float]
    tau_se: float                 # standard error of the fitted day length
    tau: float
    ref: datetime                 # the trend's onset of the fit's last day (k = 0)
    lengths: list[float]          # sleep lengths' difference from their mean
    lengths_w: list[float]


def _tau_se(main_sleeps: list[A.Period], limits: tuple[float, float]) -> float:
    """Standard error of the least-squares day length through the onsets
    that start a day (numbered as in analysis.day_starts)."""
    pts = [(float(k), h) for (k, h, day), p in zip(A.day_starts(main_sleeps, limits), main_sleeps)
           if day and not p.skip_onset]
    n = len(pts)
    if n < 3:
        return 0.0
    mk = sum(k for k, _ in pts) / n
    mh = sum(h for _, h in pts) / n
    skk = sum((k - mk) ** 2 for k, _ in pts)
    if skk <= 0:
        return 0.0
    b = sum((k - mk) * (h - mh) for k, h in pts) / skk
    a = mh - b * mk
    ssr = sum((h - a - b * k) ** 2 for k, h in pts)
    return math.sqrt(ssr / (n - 2) / skk)


def spread_pool(main_sleeps: list[A.Period], trend: "A.OnsetTrend", limits: tuple[float, float],
                use_brief: bool, half_life_days: float) -> SpreadPool:
    """The Monte Carlo pool of the fitted main sleeps around `trend`."""
    days = [p for (_k, _h, day), p in zip(A.day_starts(main_sleeps, limits), main_sleeps)
            if day and not p.skip_onset]
    scatter = []
    if days:
        onsets = trend.onsets_until(days[-1].start + timedelta(hours=2 * trend.tau_hours))
        for p in days:
            i = bisect.bisect_left(onsets, p.start)
            near = [o for o in onsets[max(i - 1, 0):i + 1]]
            if near:
                o = min(near, key=lambda o: abs((p.start - o).total_seconds()))
                scatter.append((p.start - o).total_seconds() / 3600.0)
    scatter_w = _weights(days, half_life_days)[:len(scatter)]
    if scatter:  # around 0: the trend is the centre
        mean = sum(w * x for w, x in zip(scatter_w, scatter)) / sum(scatter_w)
        scatter = [x - mean for x in scatter]
    usable = [p for p in main_sleeps if not p.skip_length]
    lengths = [p.asleep_hours if use_brief else p.hours for p in usable]
    len_w = _weights(usable, half_life_days)
    mean_len = (sum(w * x for w, x in zip(len_w, lengths)) / sum(len_w)) if lengths else 0.0
    return SpreadPool(scatter, scatter_w, _tau_se(main_sleeps, limits), trend.tau_hours,
                      trend.ref, [x - mean_len for x in lengths], len_w)


def origin_indices(main_sleeps: list[A.Period], origins: int, span_days: int) -> list[int]:
    """`origins` back-test starts (main sleep indices) spread evenly over
    the last span_days of the log (0 = the whole log), the log's last
    sleep included."""
    n = len(main_sleeps)
    if n < 6:
        return []
    first = 4
    if span_days > 0:
        since = main_sleeps[-1].start - timedelta(days=span_days)
        first = max(first, next((i for i, p in enumerate(main_sleeps) if p.start >= since), n - 1))
    count = n - first
    if count <= 0:
        return []
    if origins >= count:
        return list(range(first, n))
    step = (count - 1) / max(origins - 1, 1)
    return sorted({n - 1 - int(round(i * step)) for i in range(origins)})


def horizon_errors(main_sleeps: list[A.Period], method: str, fit_days: int,
                   limits: tuple[float, float], indices: list[int], horizon_days: float,
                   **kwargs) -> list[list[tuple[float, float]]]:
    """Rolling back-tests: from each main sleep j in `indices` (the origin:
    the end of the sleep before it; see origin_indices), the projection fitted
    to the sleeps before it (fit_days of them, 0 = all) and run on for
    horizon_days. For each real onset in that time: (hours since the
    origin, real onset - nearest projected onset, hours; + = real later).
    One list per origin that had at least one onset to compare."""
    out = []
    n = len(main_sleeps)
    hi = limits[1]
    for j in indices:
        if not 4 <= j < n:
            continue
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


@dataclass
class ErrorSpread:
    """Back-test errors pooled by day since the start (hours; + = the real
    onset later): day d's errors, widened where needed so the spread never
    shrinks further out, and filled in past the last day with data."""
    days: list[list[float]]

    def draw(self, rng: random.Random, hours: float) -> float:
        if not self.days:
            return 0.0
        d = min(max(int(hours // 24), 0), len(self.days) - 1)
        return rng.choice(self.days[d])


MIN_ERRORS = 5  # errors a day needs to stand on its own


def _spread(values: list[float]) -> tuple[float, float]:
    """(median, mean absolute deviation from it)."""
    med = sorted(values)[len(values) // 2]
    return med, sum(abs(v - med) for v in values) / len(values)


def error_spread(runs: list[list[tuple[float, float]]], horizon_hours: float) -> ErrorSpread:
    """Pools every run's errors by day since its start (see ErrorSpread)."""
    n_days = max(int(math.ceil(horizon_hours / 24.0)), 1)
    raw: list[list[float]] = [[] for _ in range(n_days)]
    for run in runs:
        for h, e in run:
            d = int(h // 24)
            if 0 <= d < n_days:
                raw[d].append(e)
    out: list[list[float]] = []
    widest = 0.0
    last_good = None
    for d in range(n_days):
        vals = raw[d]
        if len(vals) < MIN_ERRORS:
            if last_good is None:
                vals = [v for day in raw for v in day]  # too little anywhere: all of it
                if not vals:
                    return ErrorSpread([])
            else:
                vals = out[last_good]
                med, mad = _spread(vals)
                # Past the data: the spread grows like the square root of the days.
                grow = math.sqrt((d + 1) / (last_good + 1))
                vals = [med + (v - med) * grow for v in vals]
        else:
            last_good = d
        med, mad = _spread(vals)
        if mad < widest and mad > 0:  # never narrower than nearer days
            vals = [med + (v - med) * widest / mad for v in vals]
            mad = widest
        widest = max(widest, mad)
        out.append(vals)
    return ErrorSpread(out)


def forecast(center: list[CenterBlock], start: datetime, end: datetime,
             pool: SpreadPool | None, *, samples: int = 300, method: str = "montecarlo",
             errors: ErrorSpread | None = None,
             origin: datetime | None = None) -> Forecast | None:
    """P(asleep) per SLOT_MINUTES slot from `start` (the log's end) to
    `end`. `center`: the projection's predicted sleeps (starting after
    `start`). Each timeline moves every predicted main sleep (its naps go
    along) and draws its length:
      - montecarlo (`pool`): by the timeline's own day length error
        (normal, the fit's standard error) times the days since the fit's
        last onset, plus a drawn scatter of the fitted onsets around the
        trend: steady near by, drifting apart further out.
      - backtest (`errors`, error_spread): by a drawn back-test error of
        that day since `origin` (the end of the log's last sleep)."""
    if not center or end <= start:
        return None
    step = SLOT_MINUTES / 60.0
    n = int(math.ceil((end - start).total_seconds() / 3600.0 / step))
    if n <= 0:
        return None
    use_bt = method == "backtest" and errors is not None and errors.days
    rng = random.Random(SEED)
    asleep = np.zeros((samples, n), dtype=bool)
    center = sorted(center, key=lambda b: b.start)
    origin = origin or start
    lengths = (pool.lengths, pool.lengths_w) if pool is not None and pool.lengths else None
    for s in range(samples):
        tau_err = rng.gauss(0.0, pool.tau_se) if pool is not None and pool.tau_se > 0 else 0.0
        main_shift = 0.0
        main_len = 0.0
        for b in center:
            if b.is_nap:
                a = b.start + timedelta(hours=main_shift)
                e = b.end + timedelta(hours=main_shift)
            else:
                if use_bt:
                    shift = errors.draw(rng, (b.start - origin).total_seconds() / 3600.0)
                elif pool is not None:
                    k = (b.start - pool.ref).total_seconds() / 3600.0 / max(pool.tau, 1.0)
                    shift = tau_err * max(k, 0.0)
                    if pool.scatter:
                        shift += rng.choices(pool.scatter, pool.scatter_w)[0]
                else:
                    shift = 0.0
                main_len = rng.choices(*lengths)[0] if lengths else 0.0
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
        note = "back-tests not ready: Monte Carlo"
    return Forecast(start, step, asleep.mean(axis=0), asleep,
                    "backtest" if use_bt else "montecarlo", note)


def future_window_days(fc: Forecast | None, predicted: list[tuple[datetime, datetime]],
                       start: datetime, end: datetime, from_h: float, to_h: float, weekdays,
                       share: float) -> list[WindowDay]:
    """Chosen days whose window lies past the log's end (start..end),
    classified by the predicted sleeps (the prediction's blocks) like the
    logged days, with the chance of being fully awake (the share of the
    forecast's timelines awake for at least `share` of it) when there is a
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
