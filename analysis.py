"""
Sleep analysis: the math behind the stats panel and the Analysis tab. No Qt
here, so it can be tested on its own.

analyze(log, recording_tz, display_tz, ignore_naps, nap_max_minutes,
merge_wakes, merge_max_minutes) turns the SleepLog into periods:

  - sleeps:      every sleep/wake pair's sleep part; with "Merge short wakes"
                 on, sleeps split by a wake shorter than the limit are one
                 sleep (episode: first onset to final wake-up), like naps
                 are merged into the wake when ignored. The short wakes
                 ("wake after sleep onset") count as sleep in its length
                 (Period.hours; Period.asleep_hours leaves them out) and
                 are listed in `brief` (kind "brief"). Merging comes before
                 the nap check.
  - naps:        sleeps shorter than the nap limit, when "Ignore naps" is on
                 (otherwise empty).
  - main_sleeps: the sleeps that are not naps.
  - wakes:       the time from the end of one main sleep to the start of the
                 next. A nap in between counts as awake ("ignored").
  - cycles:      the blank-line groups of the log (SleepLog.group_breaks),
                 each with its total sleep, naps included. None when the log
                 has no blank lines at all.

Durations use real elapsed time (via the recording time zone, so a DST
change inside a sleep is counted right). Clock times and range filtering use
the display time zone, like the chart.

summarize(analysis, start, end) gives the stats for all data or for a range
(display time; a period counts when it starts inside the range);
summarize_blocks() does the same for a chart selection (entry indices).

Day length (tau): the main sleeps' onsets numbered by day (numbered_onsets:
each onset-to-onset span within the Non-24 day limits is one day, a longer
one a gap of several typical days, a shorter one none), then a least-squares
line of onset time over day number (onset_trend); its slope is tau.
"""
from __future__ import annotations

from dateformat import D, DT

import math
import statistics
import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone

from timezone_settings import TimezoneSettings


@dataclass(frozen=True)
class Period:
    kind: str                # "sleep" or "wake"
    start_utc: datetime      # aware UTC instants: for durations
    end_utc: datetime
    start: datetime          # naive display time: for clock times and ranges
    end: datetime
    pair_index: int          # the log's pair index (sleep at entry 2*i)
    cycle_index: int | None  # blank-line group, None if the log has none
    is_nap: bool = False
    brief_wakes: tuple[float, ...] = ()  # merged short wakes inside it, hours
    count_brief: bool = True  # its length counts the short wakes as sleep
    # The log's mark (SleepLog.marks): "delayed" from its first pair (the
    # onset was moved on purpose), "alarm" from its last (woken by an
    # alarm), "both". fit_mark is the same when Settings leave marked sleeps
    # out of fits, else "".
    mark: str = ""
    fit_mark: str = ""
    # Ratings (SleepLog.sleep_quality / .dreams) of a sleep: the first rated
    # pair's sleep quality (0..10), the mean mood of all its pairs' dreams
    # (-5..+5). None = not rated / no dreams.
    sleep_quality: float | None = None
    dream_quality: float | None = None
    last_pair: int = -1  # a sleep's last pair (merged over short wakes); -1 = pair_index
    # Hours added to its length by Settings -> Sleep / wake handling: a main
    # sleep's following naps (Add to the sleep before); a wake's preceding
    # short wakes (Add to the wake after), less the naps taken out of it.
    added: float = 0.0

    @property
    def skip_onset(self) -> bool:
        """Fits leave its onset out (marked delayed)."""
        return self.fit_mark in ("delayed", "both")

    @property
    def skip_length(self) -> bool:
        """Fits leave its length and wake-up out (marked alarm)."""
        return self.fit_mark in ("alarm", "both")

    @property
    def hours(self) -> float:
        """Its length: start to end, less the merged short wakes unless they
        count as sleep, plus `added` (naps / short wakes moved into it)."""
        return self.episode_hours + self.added

    @property
    def episode_hours(self) -> float:
        """Its own length (start to end, less merged short wakes unless they
        count as sleep), without anything added from naps / short wakes."""
        span = (self.end_utc - self.start_utc).total_seconds() / 3600.0
        return span if self.count_brief else span - sum(self.brief_wakes)

    @property
    def asleep_hours(self) -> float:
        """Time asleep: start to end less any merged short wakes."""
        return (self.end_utc - self.start_utc).total_seconds() / 3600.0 - sum(self.brief_wakes)


@dataclass(frozen=True)
class Cycle:
    index: int
    start: datetime          # display time of its first sleep
    sleep_hours: float       # all sleep in the group, naps included
    sleep_count: int


@dataclass
class LogAnalysis:
    sleeps: list[Period] = field(default_factory=list)
    main_sleeps: list[Period] = field(default_factory=list)
    naps: list[Period] = field(default_factory=list)
    wakes: list[Period] = field(default_factory=list)
    cycles: list[Cycle] | None = None
    times: list[datetime] = field(default_factory=list)  # every entry, display time
    ignore_naps: bool = False
    nap_max_minutes: int = 0
    brief: list[Period] = field(default_factory=list)  # merged short wakes ("brief")
    merge_wakes: bool = False
    merge_max_minutes: int = 0
    naps_to_sleep: bool = False  # Sleep / wake handling: naps added to the sleep before
    brief_to_wake: bool = False  # short wakes added to the wake after
    # Every wake shorter than the short wake limit between two logged
    # sleeps, merged or not (= brief when Ignore short wakes is on); for the
    # Statistics panel, which shows them whatever the ignore settings.
    short_wakes: list[Period] = field(default_factory=list)


def episode_mark(marks: dict, first: int, last: int) -> str:
    """The mark of a sleep made of pairs first..last: delayed if its first
    pair is (the onset), alarm if its last pair is (the wake-up)."""
    head, tail = marks.get(first, ""), marks.get(last, "")
    delayed = head in ("delayed", "both")
    alarm = tail in ("alarm", "both")
    return "both" if delayed and alarm else "delayed" if delayed else "alarm" if alarm else ""


def episode_ratings(qualities: dict, dreams: dict, first: int, last: int
                    ) -> tuple[float | None, float | None]:
    """(sleep quality, dream quality) of a sleep made of pairs first..last:
    the first rated pair's quality; the mean mood of every dream in it."""
    from data_model import parse_dreams
    sq = next((float(qualities[p]) for p in range(first, last + 1) if p in qualities), None)
    if not dreams:
        return sq, None
    moods = [d[1] for p in range(first, last + 1) for d in parse_dreams(dreams.get(p, ""))]
    return sq, (sum(moods) / len(moods) if moods else None)


def without_marked(a: "LogAnalysis") -> "LogAnalysis":
    """A copy of `a` without marked sleeps and the wakes next to them
    (Settings: leave marked sleeps out of the plots)."""
    from dataclasses import replace
    if not any(p.mark for p in a.sleeps):
        return a
    marked = [p for p in a.sleeps if p.mark]
    starts = {p.start_utc for p in marked}
    ends = {p.end_utc for p in marked}
    return replace(a, sleeps=[p for p in a.sleeps if not p.mark],
                   main_sleeps=[p for p in a.main_sleeps if not p.mark],
                   naps=[p for p in a.naps if not p.mark],
                   wakes=[w for w in a.wakes if w.start_utc not in ends and w.end_utc not in starts])


def mean_sleep_hours(main_sleeps: list[Period], use_brief: bool = False) -> float:
    """Mean main-sleep length (time asleep with use_brief), leaving out
    sleeps marked alarm when fits skip them (all if that leaves none)."""
    pool = [p for p in main_sleeps if not p.skip_length] or main_sleeps
    return sum((p.asleep_hours if use_brief else p.episode_hours) for p in pool) / len(pool)


def analyze(log, recording_tz: TimezoneSettings, display_tz: TimezoneSettings,
            ignore_naps: bool = False, nap_max_minutes: int = 0,
            merge_wakes: bool = False, merge_max_minutes: int = 0,
            brief_as_sleep: bool = True, skip_marked: bool = False,
            naps_to_sleep: bool = False, brief_to_wake: bool = False) -> LogAnalysis:
    ts = log.timestamps
    utc = [recording_tz.to_utc(t) for t in ts]
    disp = [display_tz.from_utc(u) for u in utc]

    # Cycle (blank-line group) of each pair: a break after entry i ends the
    # group; the pair holding entry i+1 starts the next one.
    breaks = set(getattr(log, "group_breaks", ()) or ())
    has_groups = bool(breaks)
    pair_cycle: list[int | None] = []
    group = 0
    for p in range(len(ts) // 2):
        if has_groups and p > 0 and any(b in breaks for b in (2 * p - 1, 2 * p - 2)):
            group += 1
        pair_cycle.append(group if has_groups else None)

    nap_limit_h = nap_max_minutes / 60.0
    result = LogAnalysis(times=disp, ignore_naps=ignore_naps, nap_max_minutes=nap_max_minutes,
                         merge_wakes=merge_wakes, merge_max_minutes=merge_max_minutes)
    # Sleep episodes: pairs split by a wake under the merge limit join up.
    merge_h = merge_max_minutes / 60.0 if merge_wakes else 0.0
    short_h = merge_max_minutes / 60.0
    episodes: list[list] = []  # [first pair, last pair, brief wakes]
    for p in range(len(ts) // 2):
        if p > 0:
            w0, w1 = 2 * p - 1, 2 * p
            gap = (utc[w1] - utc[w0]).total_seconds() / 3600.0
            if 0.0 <= gap < short_h:
                result.short_wakes.append(Period("brief", utc[w0], utc[w1], disp[w0], disp[w1],
                                                 p - 1, pair_cycle[p]))
        if episodes:
            gap = (utc[2 * p] - utc[2 * episodes[-1][1] + 1]).total_seconds() / 3600.0
            if 0.0 <= gap < merge_h:
                w0, w1 = 2 * episodes[-1][1] + 1, 2 * p
                result.brief.append(Period("brief", utc[w0], utc[w1], disp[w0], disp[w1],
                                           episodes[-1][1], pair_cycle[p]))
                episodes[-1][1] = p
                episodes[-1][2].append(gap)
                continue
        episodes.append([p, p, []])
    marks = getattr(log, "marks", None) or {}
    qualities = getattr(log, "sleep_quality", None) or {}
    dreams = getattr(log, "dreams", None) or {}
    for first, last, brief in episodes:
        a, b = 2 * first, 2 * last + 1
        mark = episode_mark(marks, first, last)
        sq, dq = episode_ratings(qualities, dreams, first, last)
        period = Period("sleep", utc[a], utc[b], disp[a], disp[b], first, pair_cycle[first],
                        False, tuple(brief), brief_as_sleep, mark, mark if skip_marked else "",
                        sq, dq, last)
        if ignore_naps and period.hours < nap_limit_h:
            period = Period("sleep", utc[a], utc[b], disp[a], disp[b], first, pair_cycle[first],
                            True, tuple(brief), brief_as_sleep, mark,
                            mark if skip_marked else "", sq, dq, last)
        nap = period.is_nap
        result.sleeps.append(period)
        (result.naps if nap else result.main_sleeps).append(period)

    _add_naps_and_short_wakes(result, ignore_naps and naps_to_sleep,
                              merge_wakes and brief_to_wake)
    for prev, nxt in zip(result.main_sleeps, result.main_sleeps[1:]):
        wake = Period("wake", prev.end_utc, nxt.start_utc, prev.end, nxt.start,
                      prev.pair_index, prev.cycle_index)
        if result.naps_to_sleep or result.brief_to_wake:
            naps = (sum(n.asleep_hours for n in result.naps
                        if prev.end_utc <= n.start_utc < nxt.start_utc)
                    if result.naps_to_sleep else 0.0)
            brief = sum(prev.brief_wakes) if result.brief_to_wake else 0.0
            wake = replace(wake, added=brief - naps)
        result.wakes.append(wake)

    if has_groups:
        by_group: dict[int, list[Period]] = {}
        for s in result.sleeps:
            by_group.setdefault(s.cycle_index, []).append(s)
        result.cycles = [Cycle(g, ss[0].start, sum(s.episode_hours for s in ss), len(ss))
                         for g, ss in sorted(by_group.items())]
    return result


def _add_naps_and_short_wakes(result: LogAnalysis, naps_to_sleep: bool, brief_to_wake: bool):
    """Settings -> Sleep / wake handling. Naps to sleep: each main sleep's
    length gets the time asleep of the naps after it, up to the next main
    sleep (one cycle: main sleep onset to the next). Short wakes to wake:
    each main sleep's merged short wakes leave its length (they go to the
    wake after it, see analyze). Start and end times stay as they are."""
    result.naps_to_sleep, result.brief_to_wake = naps_to_sleep, brief_to_wake
    if not (naps_to_sleep or brief_to_wake):
        return
    mains = result.main_sleeps
    new: dict[int, Period] = {}
    for i, p in enumerate(mains):
        changes = {}
        if naps_to_sleep:
            end = mains[i + 1].start_utc if i + 1 < len(mains) else None
            changes["added"] = sum(n.asleep_hours for n in result.naps
                                   if p.end_utc <= n.start_utc and (end is None or n.start_utc < end))
        if brief_to_wake and p.brief_wakes:
            changes["count_brief"] = False
        if changes:
            new[id(p)] = replace(p, **changes)
    if new:
        result.main_sleeps = [new.get(id(p), p) for p in mains]
        result.sleeps = [new.get(id(p), p) for p in result.sleeps]


# ---------- stats ----------

@dataclass(frozen=True)
class Spread:
    """Count, mean, median and standard deviation of a list of hours."""
    n: int
    mean: float | None
    median: float | None
    sd: float | None

    @classmethod
    def of(cls, values: list[float]) -> "Spread":
        if not values:
            return cls(0, None, None, None)
        sd = statistics.stdev(values) if len(values) > 1 else None
        return cls(len(values), statistics.fmean(values), statistics.median(values), sd)


@dataclass(frozen=True)
class Summary:
    first: datetime | None
    last: datetime | None
    span_days: float
    sleeps: Spread           # per sleep: main sleeps (all sleeps if naps aren't ignored)
    naps: Spread             # nap-sized sleeps (under the nap limit), ignored or not
    per_cycle: Spread | None  # sleep per blank-line group, naps included
    wakes: Spread
    cycle_length: Spread     # main sleep onset to the next onset
    sleep_per_day: float | None  # hours of sleep (naps included) per 24 h
    day_length: float | None     # tau estimate, hours
    brief_wakes: Spread | None = None  # short wakes (under the limit, merged or not), each one
    asleep: Spread | None = None       # main sleeps' time asleep (short wakes out)
    moon_corr: tuple[float, float, int] | None = None  # sleep length vs moon phase: r, p, n
    pg_peak: tuple[float, str] | None = None  # periodogram peak (hours, method), main sleeps
    total_sleep: float | None = None   # hours asleep in the range (naps in, short wakes out)
    total_awake: float | None = None   # the range's logged time not asleep, hours
    total_span: float | None = None    # the range's logged time, hours
    naps_total: float | None = None    # hours asleep in nap-sized sleeps, in the range
    brief_total: float | None = None   # hours of short wakes in the range


# ---------- selections: one or more block ranges ----------

# A selection: sorted, non-overlapping, non-touching (first, last) block
# ranges (block k = log entry k to k+1). Several ranges come from Ctrl+drag
# in the chart, scattered table rows, or a plot's "Select in chart".
Selection = tuple[tuple[int, int], ...]


def normalize_selection(sel) -> Selection | None:
    """A selection from one (first, last) pair or any iterable of them:
    sorted, with overlapping or adjacent ranges merged; None if empty."""
    if sel is None:
        return None
    if len(sel) == 2 and all(isinstance(v, int) for v in sel):
        sel = [sel]
    ranges = sorted((min(a, b), max(a, b)) for a, b in sel)
    out: list[list[int]] = []
    for a, b in ranges:
        if out and a <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return tuple((a, b) for a, b in out) or None


def selection_blocks(sel: Selection | None) -> int:
    return sum(b - a + 1 for a, b in sel) if sel else 0


@dataclass(frozen=True)
class TimeRanges:
    """Display-time spans [start, end): where a selection lies. Passed as
    `start` (with end None) wherever a (start, end) range is taken, so
    in_range() and everything built on it handle several spans."""
    spans: tuple[tuple[datetime, datetime], ...]

    def index_of(self, t: datetime) -> int | None:
        for i, (a, b) in enumerate(self.spans):
            if a <= t < b:
                return i
        return None

    @property
    def first(self) -> datetime:
        return self.spans[0][0]

    @property
    def last(self) -> datetime:
        return self.spans[-1][1]


def selection_times(a: "LogAnalysis", sel: Selection | None) -> TimeRanges | None:
    """The display-time spans of a selection's ranges (None if none fit)."""
    if not sel:
        return None
    spans = tuple(r for r in (block_range(a, f, l) for f, l in sel) if r is not None)
    return TimeRanges(spans) if spans else None


def in_range(p_start: datetime, start, end: datetime | None) -> bool:
    """Is `p_start` in [start, end)? `start` may also be a TimeRanges."""
    if isinstance(start, TimeRanges):
        return start.index_of(p_start) is not None
    return (start is None or p_start >= start) and (end is None or p_start < end)


def summarize(a: LogAnalysis, start: datetime | None = None, end: datetime | None = None,
              pg: tuple[str, float, float, float] | None = None,
              limits: tuple[float, float] = (12.0, 72.0)) -> Summary:
    """Stats of the periods starting in [start, end) (or a TimeRanges).
    pg = (method, lo hours, hi hours, gap hours): also the main sleeps'
    periodogram peak (as Use periodogram peak / a Periodogram plot of Sleep)."""
    spans = _range_spans(start, end)

    def hit(p: Period) -> bool:
        # A period counts when it starts in the range, or (a selection) when
        # the selection starts inside it: a block selected in the middle of a
        # sleep joined up over short wakes still shows that sleep.
        if in_range(p.start, start, end):
            return True
        return isinstance(start, TimeRanges) and any(p.start < s0 < p.end for s0, _ in spans)

    sleeps = [s for s in a.sleeps if hit(s)]
    main = [s for s in a.main_sleeps if hit(s)]
    nap_sized = nap_sized_sleeps(a)
    naps = [s for s in nap_sized if hit(s)]
    wakes = [w for w in a.wakes if hit(w)]
    cycles = None
    if a.cycles is not None:
        cycles = Spread.of([c.sleep_hours for c in a.cycles if in_range(c.start, start, end)])
    # Onset to next onset, only within one span of a multi-range selection.
    span = start.index_of if isinstance(start, TimeRanges) else (lambda _t: 0)
    # Whole days (day_spans: a split night is one day, gaps left out).
    lengths = [(b.start_utc - x.start_utc).total_seconds() / 3600.0
               for x, b in day_spans(main, limits) if span(x.start) == span(b.start)]

    total_sleep, total_span = _totals(a, spans)
    naps_total = brief_total = None
    if a.sleeps:
        naps_total = max(sum(_overlap_hours(p, spans) for p in nap_sized)
                         - sum(_overlap_hours(b, spans) for p in nap_sized for b in a.brief
                               if p.start_utc <= b.start_utc and b.end_utc <= p.end_utc), 0.0)
        brief_total = sum(_overlap_hours(b, spans) for b in a.short_wakes)
    total_awake = (max(total_span - total_sleep, 0.0) if total_span is not None
                   and total_sleep is not None else None)
    first = sleeps[0].start if sleeps else None
    last = sleeps[-1].end if sleeps else None
    span_h = (sleeps[-1].end_utc - sleeps[0].start_utc).total_seconds() / 3600.0 if sleeps else 0.0
    per_day = sum(s.asleep_hours for s in sleeps) * 24.0 / span_h if span_h >= 24.0 else None
    return Summary(first, last, span_h / 24.0, Spread.of([s.hours for s in main]),
                   Spread.of([s.hours for s in naps]), cycles, Spread.of([w.hours for w in wakes]),
                   Spread.of(lengths), per_day, estimate_day_length(main, limits=limits),
                   Spread.of([b.hours for b in a.short_wakes if in_range(b.start, start, end)]),
                   Spread.of([s.asleep_hours for s in main]), _moon_corr(main),
                   periodogram_peak(main, pg) if pg else None, total_sleep, total_awake,
                   total_span, naps_total, brief_total)


def nap_sized_sleeps(a: LogAnalysis) -> list[Period]:
    """The sleeps under the nap limit: the ignored naps, or with Ignore naps
    off the sleeps that would be (counted as ordinary sleeps)."""
    if a.ignore_naps:
        return a.naps
    limit = a.nap_max_minutes / 60.0
    return [s for s in a.sleeps if s.hours < limit]


def block_units(a: LogAnalysis) -> list[tuple[int, int]] | None:
    """The chart's blocks (block k = entry k to k+1) grouped as the ignore
    settings see them, in order and covering every block: each main sleep
    with the short wakes merged into it (Ignore short wakes), and each time
    awake between main sleeps with the naps in it (Ignore naps). A chart
    selection grows to whole units. None when neither setting is on."""
    if not (a.merge_wakes or a.ignore_naps) or len(a.times) < 2:
        return None
    n_blocks = len(a.times) - 1
    units: list[tuple[int, int]] = []
    pos = 0
    for p in a.main_sleeps:
        first = 2 * p.pair_index
        last = 2 * (p.last_pair if p.last_pair >= 0 else p.pair_index)
        if first > pos:
            units.append((pos, first - 1))
        units.append((first, last))
        pos = last + 1
    if pos < n_blocks:
        units.append((pos, n_blocks - 1))
    return units


def _range_spans(start, end) -> list[tuple[datetime, datetime]] | None:
    """The range as display-time spans; None = the whole log."""
    if isinstance(start, TimeRanges):
        return list(start.spans)
    if start is None and end is None:
        return None
    return [(start or datetime.min, end or datetime.max)]


def _overlap_hours(p: Period, spans) -> float:
    """Hours of `p` inside `spans` (None = all of it). Whole periods use the
    UTC length (DST-correct); a clipped one the display-time overlap."""
    full = (p.end_utc - p.start_utc).total_seconds() / 3600.0
    if spans is None:
        return full
    inside = sum(max((min(b, p.end) - max(a, p.start)).total_seconds(), 0.0) for a, b in spans)
    whole = (p.end - p.start).total_seconds()
    return full if inside >= whole - 1e-6 else inside / 3600.0


def _totals(a: LogAnalysis, spans) -> tuple[float | None, float | None]:
    """(hours asleep, hours logged) in the range: every sleep and nap, less
    the merged short wakes, clipped to the range; logged = from the first
    sleep to the last wake-up (the whole log) or the range's own length
    within that."""
    if not a.sleeps:
        return None, None
    asleep = (sum(_overlap_hours(p, spans) for p in a.sleeps)
              - sum(_overlap_hours(b, spans) for b in a.brief))
    t0, t1 = a.sleeps[0].start, max(p.end for p in a.sleeps)
    if spans is None:
        logged = (max(p.end_utc for p in a.sleeps) - a.sleeps[0].start_utc).total_seconds() / 3600.0
    else:
        logged = sum(max((min(b, t1) - max(x, t0)).total_seconds(), 0.0)
                     for x, b in spans) / 3600.0
    return max(asleep, 0.0), logged


def periodogram_peak(main: list[Period], pg: tuple[str, float, float, float]
                     ) -> tuple[float, str] | None:
    """(peak hours, method) of the main sleeps' periodogram, or None (too
    few sleeps, no peak)."""
    method, lo, hi, gap = pg
    if len(main) < 3:
        return None
    peak = periodogram(main, [], None, method, lo, hi, gap).peak_hours
    return (float(peak), method) if peak is not None else None


def _moon_corr(sleeps: list[Period]) -> tuple[float, float, int] | None:
    """Circular-linear correlation of the sleeps' lengths with the moon phase
    at their onsets: (r, p, n), or None with too few."""
    res = circular_linear_corr([moon_elongation(s.start_utc) for s in sleeps],
                               [s.hours for s in sleeps])
    return (res[0], res[1], len(sleeps)) if res else None


def block_range(a: LogAnalysis, first: int, last: int) -> tuple[datetime, datetime] | None:
    """Display-time range of the blocks first..last (block k = entry k to
    entry k+1), or None if out of range."""
    if not (0 <= first <= last < len(a.times) - 1):
        return None
    return a.times[first], a.times[last + 1]


def summarize_blocks(a: LogAnalysis, sel: Selection | None,
                     pg: tuple[str, float, float, float] | None = None,
                     limits: tuple[float, float] = (12.0, 72.0)) -> Summary | None:
    """Stats for a selection: the periods that start inside its ranges."""
    times = selection_times(a, sel)
    return summarize(a, times, pg=pg, limits=limits) if times else None


def clock_hours(dt: datetime) -> float:
    """Time of day as hours, 0 <= h < 24."""
    return dt.hour + dt.minute / 60.0 + dt.second / 3600.0


def unwrapped_onsets(sleeps: list[Period]) -> list[tuple[float, float]]:
    """(days since the first onset, unwrapped onset clock hour) per sleep.
    Each onset's clock hour is moved by whole days to lie within 12 h of
    the one before, so a drifting (Non-24) rhythm becomes a straight-ish
    line instead of a saw tooth."""
    out: list[tuple[float, float]] = []
    if not sleeps:
        return out
    t0 = sleeps[0].start
    prev = None
    for s in sleeps:
        phase = clock_hours(s.start)
        if prev is not None:
            phase += 24.0 * round((prev - phase) / 24.0)
        out.append(((s.start - t0).total_seconds() / 86400.0, phase))
        prev = phase
    return out


def estimate_day_length(main_sleeps: list[Period], min_points: int = 4,
                        limits: tuple[float, float] = (12.0, 72.0)) -> float | None:
    """Least-squares day length (hours) from main-sleep onsets (see
    onset_trend); None with too few points or no usable slope."""
    trend = onset_trend(main_sleeps, min_points, limits)
    return trend.tau_hours if trend is not None else None


def day_starts(main_sleeps: list[Period],
               limits: tuple[float, float] = (12.0, 72.0),
               backward: bool = False) -> list[tuple[int, float, bool]]:
    """(day number, hours since the first onset, starts a day) per main
    sleep. A main sleep starts a new day when at least the shortest day
    (limits[0]) has passed since the onset that started the current day,
    not since the onset just before it: a split night (two main sleeps a
    few hours apart) is one day, and the sleep after it is the next day as
    usual. (Measured from the previous onset, a split night made two spans
    both under the limit, and a whole day went missing: days came out
    too long.) Up to the longest day (limits[1]) it is one day, however long:
    40 h awake is a long day, not two; a longer span is a gap in the log,
    counted as that many typical days (the median day)."""
    if not main_sleeps:
        return []
    t0 = main_sleeps[0].start
    hours = [(p.start - t0).total_seconds() / 3600.0 for p in main_sleeps]
    if not backward:
        return _day_marks(hours, limits)
    # backward=True (the projections' fits): the same counting from the
    # LAST onset back, so the recent days' boundaries don't move when the
    # fit reaches further back (Ragnar: 13 -> 14 days changed the line a
    # lot). A day's fit point is its LONGEST sleep: counted from the end,
    # the first onset of a split day can be a short sleep (a nap with
    # Ignore naps off) hours before the real night.
    last = hours[-1]
    rev = _day_marks([last - h for h in reversed(hours)], limits)
    top = rev[-1][0]
    ks = [top - k for k, _h, _d in reversed(rev)]
    best: dict[int, int] = {}
    for i, k in enumerate(ks):
        p = main_sleeps[i]
        if k not in best or p.end - p.start > main_sleeps[best[k]].end - main_sleeps[best[k]].start:
            best[k] = i
    return [(k, h, best[k] == i) for i, (k, h) in enumerate(zip(ks, hours))]


def _day_marks(hours: list[float], limits: tuple[float, float]) -> list[tuple[int, float, bool]]:
    """day_starts' counting on onset hours (ascending, from 0)."""
    lo, hi = limits
    # Typical day: the median of the spans between day starts that are
    # whole days (found with no gap handling first).
    spans, anchor = [], 0.0
    for h in hours[1:]:
        if h - anchor >= lo:
            spans.append(h - anchor)
            anchor = h
    days = [d for d in spans if d <= hi]
    typical = statistics.median(days) if days else 24.0
    out = [(0, 0.0, True)]
    k, anchor = 0, 0.0
    for h in hours[1:]:
        dt = h - anchor
        if dt > hi:
            k += max(1, round(dt / typical))
        elif dt >= lo:
            k += 1
        else:
            out.append((k, h, False))  # later in the same day (split night)
            continue
        anchor = h
        out.append((k, h, True))
    return out


def numbered_onsets(main_sleeps: list[Period],
                    limits: tuple[float, float] = (12.0, 72.0)) -> list[tuple[int, float]]:
    """(day number, hours since the first onset) per main sleep, see
    day_starts (a main sleep later in the same day shares its number)."""
    return [(k, h) for k, h, _day in day_starts(main_sleeps, limits)]


def day_spans(main_sleeps: list[Period], limits: tuple[float, float] = (12.0, 72.0)
              ) -> list[tuple[Period, Period]]:
    """(day start, next day start) main sleeps for each whole day (one
    numbered day apart, see day_starts): the Non-24 days. Gaps are left out."""
    marks = day_starts(main_sleeps, limits)
    starts = [(k, p) for (k, _h, day), p in zip(marks, main_sleeps) if day]
    return [(a, b) for (ka, a), (kb, b) in zip(starts, starts[1:]) if kb == ka + 1]


def _slope(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx <= 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx


@dataclass(frozen=True)
class OnsetTrend:
    """A straight line through main-sleep onsets: onset k (k = 0 for the
    last sleep of the fit) is at ref + k * tau_hours, display time."""
    ref: datetime            # fitted onset of the fit's last sleep
    tau_hours: float         # fitted day length (onset to onset)
    sleep_hours: float       # mean main-sleep length in the fit
    first_k: int             # k of the fit's first sleep (<= 0)
    points: int              # sleeps in the fit
    method: str = "linear"   # PROJECTION_METHODS key
    # Predicted naps (projection with Use naps): (share of cycles with a
    # nap, hours from the main sleep's end to the nap, nap length), or None.
    naps: tuple[float, float, float] | None = None
    # Fourier (epicycles) projection: the fitted curve's onsets, from the
    # fit's first sleep on through FOURIER_HORIZON_DAYS past its end (onset
    # k is fixed_onsets[k - first_k]; past the list, steps of tau_hours),
    # and its predicted sleep blocks past the fit's end (display time).
    fixed_onsets: tuple[datetime, ...] | None = None
    blocks: tuple[tuple[datetime, datetime], ...] | None = None
    terms: tuple[float, ...] = ()  # Fourier: the epicycles' periods (hours)
    model: "TwoProcess | None" = None  # Two-process model: its fitted parameters

    def nap_after(self, k: int) -> tuple[datetime, datetime] | None:
        """The predicted nap in cycle k (after onset k's sleep), if naps are
        predicted and come in at least half the cycles."""
        if self.naps is None or self.naps[0] < 0.5:
            return None
        _, offset, length = self.naps
        start = self.onset(k) + timedelta(hours=self.sleep_hours + offset)
        if start + timedelta(hours=length) > self.onset(k + 1):
            return None
        return start, start + timedelta(hours=length)

    def onset(self, k: int) -> datetime:
        fixed = self.fixed_onsets
        if fixed:
            i = k - self.first_k
            if i < 0:
                return fixed[0] + timedelta(hours=i * self.tau_hours)
            if i >= len(fixed):
                return fixed[-1] + timedelta(hours=(i - len(fixed) + 1) * self.tau_hours)
            return fixed[i]
        return self.ref + timedelta(hours=k * self.tau_hours)

    def onsets_until(self, end: datetime) -> list[datetime]:
        """Fitted onsets from the fit's first sleep up to `end`."""
        out = []
        k = self.first_k
        while True:
            t = self.onset(k)
            if t > end:
                return out
            out.append(t)
            k += 1


def onset_trend(main_sleeps: list[Period], min_points: int = 4,
                limits: tuple[float, float] = (12.0, 72.0)) -> OnsetTrend | None:
    """Least-squares line through the onsets of `main_sleeps`, each numbered
    by the days (cycles) since the first (numbered_onsets: a long day is
    one day, a gap in the log skips numbers), so the slope is the mean day.
    None with too few sleeps or a day length outside DAY_LENGTH_RANGE."""
    return project(main_sleeps, "linear", limits, min_points=min_points)


# ---------- projections ----------

FOURIER_MAX_TERMS = 50  # Epicycles setting's maximum (Settings and Chart side panel)

PROJECTION_METHODS = {
    "linear": "Linear trend",
    "weighted": "Weighted trend (recent days count more)",
    "periodogram": "Periodogram peak",
    "median": "Last onset + median day",
    "fourier": "Fourier epicycles",
    "two_process": "Two-process model (sleep pressure + body clock)",
}
FOURIER_HORIZON_DAYS = 100  # how far past the fit a Fourier curve is worked out


def _line_fit(ks: list[float], hs: list[float],
              weights: list[float] | None = None) -> tuple[float, float] | None:
    """(slope, intercept) of the (weighted) least-squares line h = a + b k."""
    w = weights or [1.0] * len(ks)
    sw = sum(w)
    if sw <= 0:
        return None
    mk = sum(wi * k for wi, k in zip(w, ks)) / sw
    mh = sum(wi * h for wi, h in zip(w, hs)) / sw
    skk = sum(wi * (k - mk) ** 2 for wi, k in zip(w, ks))
    if skk <= 0:
        return None
    b = sum(wi * (k - mk) * (h - mh) for wi, k, h in zip(w, ks, hs)) / skk
    return b, mh - b * mk


def _weighted_median(values, weights) -> float:
    import numpy as np
    order = np.argsort(values)
    v, w = np.asarray(values, float)[order], np.asarray(weights, float)[order]
    c = np.cumsum(w)
    return float(v[np.searchsorted(c, c[-1] / 2.0)])


def _robust_line_fit(ks: list[float], hs: list[float],
                     weights: list[float] | None = None) -> tuple[float, float] | None:
    """(slope, intercept) by Theil-Sen: the (weighted) median of the slopes
    between every two fit points and the median of h - b k, so a few odd
    onsets (a day counted wrong, a chaotic stretch) barely move the line,
    where least squares pulls it hard toward them. Weights: a pair counts
    w_i * w_j."""
    import numpy as np
    k = np.asarray(ks, float)
    h = np.asarray(hs, float)
    w = np.ones_like(k) if weights is None else np.asarray(weights, float)
    if len(k) < 2:
        return None
    i, j = np.triu_indices(len(k), 1)
    dk = k[j] - k[i]
    ok = dk > 0
    if not ok.any():
        return None
    slopes = (h[j] - h[i])[ok] / dk[ok]
    b = _weighted_median(slopes, (w[i] * w[j])[ok])
    a = _weighted_median(h - b * k, w)
    return b, a


def nap_pattern(main_sleeps: list[Period], naps: list[Period]) -> tuple[float, float, float] | None:
    """(share of cycles with a nap, median hours from the main sleep's end
    to the nap, median nap length) over the span of `main_sleeps`."""
    if len(main_sleeps) < 2:
        return None
    a, b = main_sleeps[0].start, main_sleeps[-1].start
    inside = [n for n in naps if a <= n.start < b]
    if not inside:
        return 0.0, 0.0, 0.0
    ends = [m.end for m in main_sleeps]
    offsets = []
    for n in inside:
        prev = [e for e in ends if e <= n.start]
        if prev:
            offsets.append((n.start - prev[-1]).total_seconds() / 3600.0)
    if not offsets:
        return 0.0, 0.0, 0.0
    return (len(inside) / (len(main_sleeps) - 1), statistics.median(offsets),
            statistics.median(n.hours for n in inside))


def project(main_sleeps: list[Period], method: str = "linear",
            limits: tuple[float, float] = (12.0, 72.0), *, min_points: int = 4,
            half_life_days: float = 7.0, naps: list[Period] | None = None,
            brief: list[Period] | None = None, use_naps: bool = False,
            use_brief: bool = False,
            pg_range: tuple[float, float] = (16.0, 36.0),
            fourier_terms: int = 6, fourier_keep_day: bool = False,
            robust: bool = False) -> OnsetTrend | None:
    """A projection of the onsets of `main_sleeps` (the fit), by `method`
    (PROJECTION_METHODS), as an OnsetTrend: onset k at ref + k * tau.
    - linear: least-squares line through the numbered onsets (see
      numbered_onsets: a long day is one day, a gap skips numbers).
    - weighted: the same with weights halving every half_life_days back
      from the last onset, so a recent change of pace shows sooner.
    - robust (linear, weighted): Theil-Sen instead of least squares
      (_robust_line_fit), so odd onsets barely move the line.
    Days are numbered back from the fit's last onset (day_starts backward).
    - periodogram: the day length is the Lomb-Scargle peak of the sleep
      series (naps added as sleep with use_naps, short wakes cut out with
      use_brief), the line's position the least-squares fit at that slope.
    - median: the median day (onset to onset, within `limits`) from the last
      onset itself.
    - two_process: Borbely's two-process model fitted to the sleeps (see
      fit_two_process); onsets and blocks from running it on.
    - fourier: the sleep series (naps and short wakes as for periodogram)
      as a sum of fourier_terms sine waves ("epicycles"), see fourier_fit;
      onsets and predicted blocks are where the curve says asleep.
    Sleep length: the mean main sleep, its time asleep with use_brief.
    use_naps also predicts naps (OnsetTrend.naps). None with too few
    sleeps or a day length outside DAY_LENGTH_RANGE."""
    if len(main_sleeps) < min_points:
        return None
    t0 = main_sleeps[0].start
    if method == "fourier":
        return _fourier_projection(main_sleeps, limits, naps, brief, use_naps, use_brief,
                                   fourier_terms, fourier_keep_day)
    if method == "two_process":
        return _two_process_projection(main_sleeps, limits, naps, brief, use_naps, use_brief)
    marks = day_starts(main_sleeps, limits, backward=True)
    last_k = marks[-1][0]
    # Only the onsets that start a day are fit points (not the second part
    # of a split night); onsets marked delayed keep their day numbers but
    # are no fit points either.
    points = [(k, h) for (k, h, day), p in zip(marks, main_sleeps)
              if day and not p.skip_onset]
    if len(points) < max(2, min_points):
        return None
    ks = [float(k) for k, _ in points]
    hs = [h for _, h in points]
    fit = None
    if method == "weighted":
        last = hs[-1]
        weights = [0.5 ** ((last - h) / 24.0 / max(half_life_days, 0.1)) for h in hs]
        fit = (_robust_line_fit if robust else _line_fit)(ks, hs, weights)
    elif method == "periodogram":
        pool, cut = _fit_pool(main_sleeps, naps, brief, use_naps, use_brief)
        pg = periodogram(pool, cut, None, "lomb_scargle", pg_range[0], pg_range[1], limits[1])
        if pg.peak_hours is not None:
            tau = pg.peak_hours
            fit = tau, sum(h - tau * k for k, h in zip(ks, hs)) / len(ks)
    elif method == "median":
        steps = [(h1 - h0) / (k1 - k0) for (k0, h0), (k1, h1) in zip(zip(ks, hs), zip(ks[1:], hs[1:]))
                 if k1 > k0]
        if steps:
            tau = statistics.median(steps)
            fit = tau, hs[-1] - tau * ks[-1]
    else:
        fit = (_robust_line_fit if robust else _line_fit)(ks, hs)
    if fit is None:
        return None
    tau, intercept = fit
    lo, hi = DAY_LENGTH_RANGE
    if not lo <= tau <= hi:
        return None
    ref = t0 + timedelta(hours=intercept + tau * last_k)
    n = len(ks)
    sleep = mean_sleep_hours(main_sleeps, use_brief)
    pattern = nap_pattern(main_sleeps, naps) if use_naps and naps is not None else None
    return OnsetTrend(ref, tau, sleep, -last_k, n, method, pattern)


def _fit_pool(main_sleeps, naps, brief, use_naps, use_brief):
    """The sleeps and the cut-out short wakes a series fit uses."""
    t0, t1 = main_sleeps[0].start, main_sleeps[-1].end
    pool = list(main_sleeps)
    if use_naps and naps:
        pool += [n for n in naps if t0 <= n.start <= t1]
    cut = [p for p in brief if t0 <= p.start <= t1] if use_brief and brief else []
    return pool, cut


def fourier_fit(t, x, terms: int, step_hours: float, lo_hours: float = 3.0,
                hi_hours: float | None = None):
    """x(t) (hours, samples may be missing) as mean + `terms` sine waves.
    Greedy, like drawing with epicycles from the biggest circle down: the
    period of each next wave is the Lomb-Scargle peak of what the waves so
    far leave unexplained, then all of them are fitted again together
    (least squares, so gaps in the log don't matter). Periods lo..hi hours
    (hi: half the span, at most 30 days). Returns (periods, coefficients
    [mean, a1, b1, a2, b2, ...] for mean + sum a cos(2 pi t/p) + b sin(...))."""
    import numpy as np
    span = float(t[-1] - t[0]) if len(t) else 0.0
    hi = min(hi_hours or span / 2.0, span / 2.0, 30 * 24.0)
    periods: list[float] = []
    coef = np.array([float(x.mean())]) if len(x) else np.array([0.0])
    resid = x - coef[0]
    design = None
    for _ in range(max(0, int(terms))):
        if hi <= lo_hours:
            break
        _, _, _, (peak, _) = lomb_scargle(t, resid, step_hours, lo_hours, hi)
        if peak is None or any(abs(peak - p) < 1e-6 for p in periods):
            break
        periods.append(float(peak))
        design = (_fourier_design(t, periods) if design is None
                  else np.column_stack([design, _fourier_design(t, [peak])[:, 1:]]))
        coef, *_ = np.linalg.lstsq(design, x, rcond=None)
        resid = x - design @ coef
    return periods, coef


def _fourier_design(t, periods):
    import numpy as np
    cols = [np.ones(len(t))]
    for p in periods:
        w = 2 * math.pi / p
        cols += [np.cos(w * t), np.sin(w * t)]
    return np.column_stack(cols)


def _runs(above, t, step: float, merge_hours: float, min_hours: float):
    """(start, end) hours of the runs where `above` holds, runs closer than
    merge_hours joined, shorter than min_hours dropped."""
    import numpy as np
    d = np.diff(np.concatenate(([0], above.astype(np.int8), [0])))
    starts, ends = np.flatnonzero(d == 1), np.flatnonzero(d == -1)
    out: list[list[float]] = []
    for a, b in zip(starts, ends):
        ta, tb = t[a] - step / 2, t[b - 1] + step / 2
        if out and ta - out[-1][1] < merge_hours:
            out[-1][1] = tb
        else:
            out.append([ta, tb])
    return [(a, b) for a, b in out if b - a >= min_hours]


def _fourier_projection(main_sleeps, limits, naps, brief, use_naps, use_brief,
                        terms, keep_day: bool = False) -> OnsetTrend | None:
    import numpy as np
    pool, cut = _fit_pool(main_sleeps, naps, brief, use_naps, use_brief)
    # 10-minute samples; 30 for fits over 120 days (a third of the work).
    span_days = (main_sleeps[-1].end_utc - main_sleeps[0].start_utc).total_seconds() / 86400.0
    step_min = 10.0 if span_days <= 120 else 30.0
    t, x = sleep_series(pool, cut, None, step_min, limits[1])
    if len(t) < 100 or x.var() <= 0:
        return None
    step = step_min / 60.0
    periods, coef = fourier_fit(t, x, terms, step)
    if not periods:
        return None
    # Asleep where the curve is over the level that makes it asleep as
    # much of the time as the log was (a few waves can't reach 0 and 1).
    level = float(np.quantile(_fourier_design(t, periods) @ coef, 1.0 - float(x.mean())))
    first = min(p.start_utc for p in pool)
    p0 = min(pool, key=lambda p: p.start_utc)
    origin = p0.start  # display time of `first` (the Display zone is a fixed offset)
    end_h = (main_sleeps[-1].end_utc - first).total_seconds() / 3600.0
    grid = np.arange(0.0, end_h + FOURIER_HORIZON_DAYS * 24.0, step) + step / 2.0
    above = (_fourier_design(grid, periods) @ coef) > level
    mean_sleep = mean_sleep_hours(main_sleeps, use_brief)
    # Main sleeps: runs at least half the mean main sleep (at least 1 h).
    runs = _runs(above, grid, step, 0.5, max(1.0, mean_sleep / 2.0))
    if len(runs) < 2:
        return None
    # Day length: the biggest epicycle with a period within the day limits,
    # else the median onset to onset of the curve.
    amps = [(math.hypot(coef[1 + 2 * i], coef[2 + 2 * i]), p) for i, p in enumerate(periods)
            if model_limits(limits)[0] <= p <= model_limits(limits)[1]]
    if amps:
        tau = max(amps)[1]
    else:
        days = [b[0] - a[0] for a, b in zip(runs, runs[1:])]
        tau = float(statistics.median(days))
    if keep_day:
        # Past the log: only the day's wave and its harmonics (tau / n), fitted
        # to the same samples, so every predicted day is tau long.
        harmonics = [tau / n for n in range(1, max(1, int(terms)) + 1) if tau / n >= 3.0]
        design = _fourier_design(t, harmonics)
        coef_h, *_ = np.linalg.lstsq(design, x, rcond=None)
        level_h = float(np.quantile(design @ coef_h, 1.0 - float(x.mean())))
        future = grid > end_h
        above = above.copy()
        above[future] = (_fourier_design(grid[future], harmonics) @ coef_h) > level_h
        runs = _runs(above, grid, step, 0.5, max(1.0, mean_sleep / 2.0))
        if len(runs) < 2:
            return None

    def at(h):
        return origin + timedelta(hours=float(h))
    onsets = tuple(at(a) for a, _ in runs)
    blocks = tuple((at(a), at(b)) for a, b in _runs(above, grid, step, 0.5, 1.0 / 3.0)
                   if b > end_h)
    last_start = (main_sleeps[-1].start_utc - first).total_seconds() / 3600.0
    k_last = min(range(len(runs)), key=lambda i: abs(runs[i][0] - last_start))
    return OnsetTrend(onsets[k_last], tau, mean_sleep, -k_last, len(main_sleeps), "fourier",
                      None, onsets, blocks, tuple(periods))


# ---------- two-process model ----------

TAU_WAKE = 18.2   # hours: sleep pressure rises toward 1 while awake (Daan, Beersma, Borbely)
TAU_SLEEP = 4.2   # hours: and falls toward 0 while asleep
MODEL_STEP = 5.0 / 60.0  # simulation step, hours
RUNON_TOLERANCE = 0.15  # hours: a fitted model's run-on day must be this close to tau
RUNON_CANDIDATES = 51   # fits tried for that, best first
RUNON_DAYS = 20         # days run on to measure it


@dataclass(frozen=True)
class TwoProcess:
    """Borbely's two-process model of sleep regulation, fitted to a log.
    Sleep pressure S (homeostatic, 0..1) rises while awake and falls while
    asleep; the body clock C(t) = cos(2 pi (t - phase) / tau) (1 = most
    alert) moves two thresholds: sleep begins when S reaches upper + amp C
    and ends when it falls to lower + amp C. Times are hours since
    `origin` (aware UTC); `display_offset` turns them into display time."""
    origin: datetime
    display_offset: timedelta
    tau: float
    phase: float
    amp: float
    upper: float
    lower: float
    rms: float       # hours: about how far off the fitted onsets/wake-ups are
    points: int

    def clock(self, t):
        import numpy as np
        return np.cos(2 * math.pi * (np.asarray(t) - self.phase) / self.tau)

    def to_display(self, h: float) -> datetime:
        return (self.origin + timedelta(hours=float(h))).replace(tzinfo=None) + self.display_offset

    def hours(self, when_utc: datetime) -> float:
        return (when_utc - self.origin).total_seconds() / 3600.0

    def runon_day_error(self, t: float, s: float) -> float | None:
        """Hours between the mean onset to onset of the model run on from
        (t, s, awake) for RUNON_DAYS days and its body clock's day; None
        with under 3 sleeps."""
        sleeps = [(a, b) for a, b in self.run(t, s, False, t + RUNON_DAYS * self.tau)
                  if b - a >= 1.0]
        if len(sleeps) < 3:
            return None
        return abs((sleeps[-1][0] - sleeps[0][0]) / (len(sleeps) - 1) - self.tau)

    def run(self, t: float, s: float, asleep: bool, until: float, stop_after_onset: bool = False):
        """Runs the model from time t (pressure s, asleep or awake) to
        `until`. Returns the (start, end) hours of the sleeps it gives (an
        open one ends at `until`), or with stop_after_onset only the first
        onset ([(onset, onset)], or [] if none)."""
        out: list[list[float]] = []
        if asleep:
            out.append([t, until])
        dt = MODEL_STEP
        up, down = math.exp(-dt / TAU_WAKE), math.exp(-dt / TAU_SLEEP)
        w = 2 * math.pi / self.tau
        while t < until:
            t += dt
            c = math.cos(w * (t - self.phase))
            if asleep:
                s *= down
                if s <= self.lower + self.amp * c:
                    asleep = False
                    out[-1][1] = t
            else:
                s = 1.0 - (1.0 - s) * up
                if s >= self.upper + self.amp * c:
                    if stop_after_onset:
                        return [(t, t)]
                    asleep = True
                    out.append([t, until])
        return [] if stop_after_onset else [(a, b) for a, b in out]


def _asleep_intervals(pool: list[Period], cut: list[Period], origin: datetime):
    """The asleep spans (hours since origin), merged, short wakes cut out."""
    spans = sorted(((p.start_utc - origin).total_seconds() / 3600.0,
                    (p.end_utc - origin).total_seconds() / 3600.0) for p in pool)
    merged: list[list[float]] = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    for p in sorted(cut, key=lambda q: q.start_utc):
        a = (p.start_utc - origin).total_seconds() / 3600.0
        b = (p.end_utc - origin).total_seconds() / 3600.0
        out = []
        for x, y in merged:
            if b <= x or a >= y:
                out.append([x, y])
                continue
            if a > x:
                out.append([x, a])
            if b < y:
                out.append([b, y])
        merged = out
    return merged


def sleep_pressure(intervals, s0: float = 0.5):
    """S at each interval's start and end, from s0 at the first one's
    start: [(start, s_start, end, s_end)]."""
    out = []
    s = s0
    prev_end = None
    for a, b in intervals:
        if prev_end is not None:
            s = 1.0 - (1.0 - s) * math.exp(-(a - prev_end) / TAU_WAKE)
        s_on = s
        s = s * math.exp(-(b - a) / TAU_SLEEP)
        out.append((a, s_on, b, s))
        prev_end = b
    return out


def fit_two_process(pool: list[Period], cut: list[Period], tau: float,
                    gap_hours: float, burn_in_hours: float = 48.0) -> TwoProcess | None:
    """Fits the model's body-clock phase and amplitude and its two
    thresholds to the log, for the day length tau. S is worked out along the
    logged sleeps (sleep_pressure). For each trial phase (15-min steps) and
    amplitude (0 to 0.5), the threshold each onset (wake-up) needed is
    S - amp C there; the thresholds are their means weighted by how fast
    S - amp C moves there, so what is minimized is (to first order) how
    many hours off the model's onsets and wake-ups are, not how far off S
    is. A crossing the model would not make there (moving the wrong way)
    counts as 12 h off. Left out: the first `burn_in_hours` (S still
    settling) and onsets after a gap in the log (awake over gap_hours)."""
    import numpy as np
    if len(pool) < 3 or not (12.0 <= tau <= 48.0):
        return None
    first = min(pool, key=lambda p: p.start_utc)
    origin = first.start_utc
    offset = first.start - origin.replace(tzinfo=None)
    intervals = _asleep_intervals(pool, cut, origin)
    sp = sleep_pressure(intervals)

    def hour(t):
        return round((t - origin).total_seconds() / 3600.0, 3)
    # Marked sleeps (fits skip them): no onset point if delayed, no wake-up
    # point if woken by an alarm.
    skip_on = {hour(p.start_utc) for p in pool if p.skip_onset}
    skip_off = {hour(p.end_utc) for p in pool if p.skip_length}
    on_t, on_s, off_t, off_s = [], [], [], []
    prev_end = None
    for a, s_on, b, s_off in sp:
        if (a >= burn_in_hours and prev_end is not None and a - prev_end <= gap_hours
                and round(a, 3) not in skip_on):
            on_t.append(a)
            on_s.append(s_on)
        if b >= burn_in_hours and round(b, 3) not in skip_off:
            off_t.append(b)
            off_s.append(s_off)
        prev_end = b
    if len(on_t) < 3 or len(off_t) < 3:
        return None
    on_t, on_s, off_t, off_s = map(np.asarray, (on_t, on_s, off_t, off_s))
    w = 2 * math.pi / tau
    phases = np.arange(0.0, tau, 0.25)[:, None, None]
    amps = np.arange(0.0, 0.501, 0.01)[None, :, None]

    def part(t, s, rate):
        # Needed threshold per point, and how fast S - amp C moves there
        # (awake: S rises at (1 - S)/TAU_WAKE; asleep: falls at S/TAU_SLEEP).
        c = np.cos(w * (t[None, None, :] - phases))
        sn = np.sin(w * (t[None, None, :] - phases))
        need = s[None, None, :] - amps * c
        speed = rate[None, None, :] + amps * w * sn
        return need, speed

    need_on, speed_on = part(on_t, on_s, (1.0 - on_s) / TAU_WAKE)
    need_off, speed_off = part(off_t, off_s, -off_s / TAU_SLEEP)
    speed_off = -speed_off  # falling: positive when S - amp C goes down
    total = np.zeros(need_on.shape[:2])
    levels = []
    for need, speed in ((need_on, speed_on), (need_off, speed_off)):
        ok = speed > 1e-3
        wt = np.where(ok, 1.0 / np.maximum(speed, 1e-3) ** 2, 0.0)
        level = (wt * need).sum(-1) / np.maximum(wt.sum(-1), 1e-12)
        err = np.where(ok, (need - level[..., None]) / np.maximum(speed, 1e-3), 12.0)
        total += (np.clip(err, -12.0, 12.0) ** 2).sum(-1)
        levels.append(level)
    n = len(on_t) + len(off_t)

    def model_at(i, j):
        upper, lower = float(levels[0][i, j]), float(levels[1][i, j])
        if upper <= lower:
            return None
        return TwoProcess(origin, offset, float(tau), float(phases[i, 0, 0]),
                          float(amps[0, j, 0]), upper, lower,
                          math.sqrt(float(total[i, j]) / n), n)

    # On a chaotic stretch the best fit can have almost no body clock
    # (amplitude near 0): run on, such a model sleeps on its own pressure
    # alone, in days of 28-33 h, far from the log's. So take the best fit
    # (each amplitude's best phase, best first) whose run-on keeps the
    # day length: mean onset to onset within RUNON_TOLERANCE of tau; else
    # the one of them closest to it.
    end_t, end_s = sp[-1][2], sp[-1][3]
    best_phase = np.argmin(total, axis=0)                # per amplitude
    order = np.argsort(total[best_phase, np.arange(total.shape[1])])
    fallback, fallback_off = None, None
    for j in order[:RUNON_CANDIDATES]:
        model = model_at(int(best_phase[j]), int(j))
        if model is None:
            continue
        off = model.runon_day_error(end_t, end_s)
        if off is not None and off <= max(RUNON_TOLERANCE, 0.01 * tau):
            return model
        if off is not None and (fallback_off is None or off < fallback_off):
            fallback, fallback_off = model, off
    if fallback is not None:
        return fallback
    i, j = np.unravel_index(int(np.argmin(total)), total.shape)
    return model_at(int(i), int(j))


def two_process_model(main_sleeps: list[Period], pool: list[Period], cut: list[Period],
                      limits: tuple[float, float]) -> TwoProcess | None:
    """The model fitted to `pool` (sleeps, naps if used) less `cut`, with
    the day length of the linear trend of `main_sleeps`."""
    line = project(main_sleeps, "linear", limits) if len(main_sleeps) >= 4 else None
    return fit_two_process(pool, cut, line.tau_hours if line is not None else 24.0, limits[1])


def two_process_curves(model: TwoProcess, pool: list[Period], cut: list[Period],
                       run_hours: float, max_points: int = 20000):
    """The model over the log (and run on `run_hours` past its end) for a
    plot: (times as display datetimes, S, upper threshold, lower threshold,
    the logged sleeps and the run-on sleeps as (start, end) display times,
    index of the first run-on sample)."""
    import numpy as np
    intervals = _asleep_intervals(pool, cut, model.origin)
    sp = sleep_pressure(intervals)
    end = sp[-1][2]
    future = model.run(end, sp[-1][3], False, end + run_hours) if run_hours > 0 else []
    allv = [[a, b] for a, b in intervals] + [[a, b] for a, b in future if b > a]
    sp_all = sleep_pressure(allv)
    t_lo, t_hi = sp_all[0][0], end + run_hours
    step = max(MODEL_STEP, (t_hi - t_lo) / max_points)
    t = np.arange(t_lo, t_hi, step)
    starts = np.array([x[0] for x in sp_all])
    i = np.searchsorted(starts, t, side="right") - 1
    a = starts[i]
    s_on = np.array([x[1] for x in sp_all])[i]
    b = np.array([x[2] for x in sp_all])[i]
    s_off = np.array([x[3] for x in sp_all])[i]
    asleep = t < b
    s = np.where(asleep, s_on * np.exp(-(t - a) / TAU_SLEEP),
                 1.0 - (1.0 - s_off) * np.exp(-(t - b) / TAU_WAKE))
    c = model.clock(t)
    times = [model.to_display(h) for h in t]
    logged = [(model.to_display(x), model.to_display(y)) for x, y in intervals]
    ran = [(model.to_display(x), model.to_display(y)) for x, y in future if y > x]
    first_run = int(np.searchsorted(t, end))
    return (times, s, model.upper + model.amp * c, model.lower + model.amp * c, logged, ran,
            first_run)


def _two_process_projection(main_sleeps, limits, naps, brief, use_naps, use_brief):
    pool, cut = _fit_pool(main_sleeps, naps, brief, use_naps, use_brief)
    model = two_process_model(main_sleeps, pool, cut, limits)
    if model is None:
        return None
    intervals = _asleep_intervals(pool, cut, model.origin)
    sp = sleep_pressure(intervals)
    mean_sleep = mean_sleep_hours(main_sleeps, use_brief)
    min_main = max(1.0, mean_sleep / 2.0)
    # The line through the fitted days: from each wake-up, where the model
    # put the next onset (one step ahead, from the real sleep pressure).
    past = []
    mains_h = {round(model.hours(p.start_utc), 3) for p in main_sleeps}
    for (a, s_on, b, s_off), nxt in zip(sp, sp[1:]):
        if round(nxt[0], 3) not in mains_h:
            continue  # the next sleep is a nap: the line follows main sleeps
        if nxt[0] - b > model_limits(limits)[1]:
            continue
        hit = model.run(b, s_off, False, b + model_limits(limits)[1], stop_after_onset=True)
        if hit:
            past.append(hit[0][0])
    # Run on from the end of the log.
    a, s_on, b, s_off = sp[-1]
    future = model.run(b, s_off, False, b + FOURIER_HORIZON_DAYS * 24.0)
    mains_future = [(x, y) for x, y in future if y - x >= min_main]
    onsets_h = sorted(past) + [x for x, _ in mains_future]
    if len(onsets_h) < 2:
        return None
    onsets = tuple(model.to_display(h) for h in onsets_h)
    blocks = tuple((model.to_display(x), model.to_display(y)) for x, y in future
                   if y - x >= 1.0 / 3.0)
    last = model.hours(main_sleeps[-1].start_utc)
    k_last = min(range(len(onsets_h)), key=lambda i: abs(onsets_h[i] - last))
    return OnsetTrend(onsets[k_last], model.tau, mean_sleep, -k_last, len(main_sleeps),
                      "two_process", None, onsets, blocks, (), model)


def next_onset(trend: OnsetTrend, after: datetime) -> datetime | None:
    """The first projected onset after `after`."""
    k = 0
    while k < 2000:
        t = trend.onset(k)
        if t > after:
            return t
        k += 1
    return None


def backtest(main_sleeps: list[Period], method: str, fit_days: int,
             limits: tuple[float, float] = (12.0, 72.0), tests: int = 14,
             **kwargs) -> tuple[float, float, int] | None:
    """How well `method` would have predicted the last `tests` onsets: each
    fitted to the sleeps before it (the last fit_days days of them, 0 = all)
    and asked for the next onset after the sleep before it ended. Returns
    (mean absolute error, mean error (+ = real onset later), count) in
    hours, or None. Onsets after a gap in the log are skipped."""
    errors = []
    hi = limits[1]
    for j in range(max(1, len(main_sleeps) - tests), len(main_sleeps)):
        prev, real = main_sleeps[j - 1], main_sleeps[j]
        if (real.start - prev.start).total_seconds() / 3600.0 > hi or real.skip_onset:
            continue
        history = main_sleeps[:j]
        if fit_days > 0:
            since = prev.start - timedelta(days=fit_days)
            history = [p for p in history if p.start >= since]
        extra = dict(kwargs)
        for key in ("naps", "brief"):
            if extra.get(key):
                extra[key] = [p for p in extra[key] if p.start < real.start]
        trend = project(history, method, limits, **extra)
        if trend is None:
            continue
        guess = next_onset(trend, prev.end)
        if guess is None:
            continue
        errors.append((real.start - guess).total_seconds() / 3600.0)
    if not errors:
        return None
    return (sum(abs(e) for e in errors) / len(errors), sum(errors) / len(errors), len(errors))


# ---------- moon phase ----------

SYNODIC_DAYS = 29.530588853  # mean new moon to new moon
_J2000 = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)


def moon_elongation(when_utc: datetime) -> float:
    """The Moon's elongation from the Sun in ecliptic longitude, degrees
    0..360 (0 = new, 90 = first quarter, 180 = full, 270 = last quarter).
    Low-precision series (Meeus, Astronomical Algorithms ch. 25/47, main
    terms): about 0.3 degrees, i.e. new/full moon times within about an
    hour."""
    d = (when_utc - _J2000).total_seconds() / 86400.0
    r = math.radians
    g = r(357.529 + 0.98560028 * d)                 # Sun's mean anomaly
    sun = 280.459 + 0.98564736 * d + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)
    mp = r(134.963 + 13.064993 * d)                 # Moon's mean anomaly
    dm = r(297.850 + 12.190749 * d)                 # mean elongation
    moon = (218.316 + 13.176396 * d + 6.289 * math.sin(mp) + 1.274 * math.sin(2 * dm - mp)
            + 0.658 * math.sin(2 * dm) + 0.214 * math.sin(2 * mp) - 0.186 * math.sin(g)
            - 0.114 * math.sin(2 * r(93.272 + 13.229350 * d)))
    return (moon - sun) % 360.0


def moon_age(when_utc: datetime) -> float:
    """Moon phase as days since new moon on a mean synodic month, 0..29.53."""
    return moon_elongation(when_utc) / 360.0 * SYNODIC_DAYS


def moon_illumination(when_utc: datetime) -> float:
    """Lit fraction of the Moon's disc, 0 (new) .. 1 (full)."""
    return (1.0 - math.cos(math.radians(moon_elongation(when_utc)))) / 2.0


# Elongation (degrees) of each named moon phase moon_events() can find.
MOON_PHASE_DEG = {"new": 0.0, "waxing_crescent": 45.0, "first": 90.0, "waxing_gibbous": 135.0,
                  "full": 180.0, "waning_gibbous": 225.0, "last": 270.0,
                  "waning_crescent": 315.0}
# Settings -> Chart -> Moon phases: which phases the chart marks.
MOON_MARKER_SETS = {"new_full": ("new", "full"),
                    "quarters": ("new", "first", "full", "last"),
                    "eight": tuple(MOON_PHASE_DEG)}


def moon_events(start_utc: datetime, end_utc: datetime,
                kinds: tuple[str, ...] = ("new", "full")) -> list[tuple[datetime, str]]:
    """Moon phases between two UTC instants, in time order: "new", "first"
    (quarter), "full", "last" (quarter) and the in-between "waxing_crescent",
    "waxing_gibbous", "waning_gibbous", "waning_crescent" (at 45-degree
    steps of elongation, see MOON_PHASE_DEG)."""
    targets = MOON_PHASE_DEG
    want = [(k, targets[k]) for k in kinds]
    out = []
    step = timedelta(hours=12)
    t = start_utc
    prev = moon_elongation(t)
    while t < end_utc:
        t2 = t + step
        cur = moon_elongation(t2)
        for kind, deg in want:
            a, b = (prev - deg) % 360.0, (cur - deg) % 360.0
            if a > 300.0 and b < 60.0:  # crossed `deg` going up
                lo, hi = t, t2
                for _ in range(30):  # bisect to about a second
                    mid = lo + (hi - lo) / 2
                    if (moon_elongation(mid) - deg) % 360.0 > 180.0:
                        lo = mid
                    else:
                        hi = mid
                if start_utc <= hi <= end_utc:
                    out.append((hi, kind))
        t, prev = t2, cur
    out.sort()
    return out


def circular_linear_corr(angles_deg: list[float], values: list[float]) -> tuple[float, float] | None:
    """Circular-linear correlation (Mardia 1976) of an angle (e.g. the moon
    phase) with a value (e.g. sleep length): r 0..1 and its p value
    (n r^2 is about chi-square with 2 degrees of freedom: p = exp(-n r^2 / 2)).
    None with fewer than 5 pairs or no spread."""
    n = len(values)
    if n < 5:
        return None
    cs = [math.cos(math.radians(a)) for a in angles_deg]
    sn = [math.sin(math.radians(a)) for a in angles_deg]

    def corr(x, y):
        mx, my = sum(x) / n, sum(y) / n
        sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
        sxx = sum((a - mx) ** 2 for a in x)
        syy = sum((b - my) ** 2 for b in y)
        return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None

    rxc, rxs, rcs = corr(values, cs), corr(values, sn), corr(cs, sn)
    if rxc is None or rxs is None or rcs is None or abs(rcs) >= 1:
        return None
    r2 = (rxc ** 2 + rxs ** 2 - 2 * rxc * rxs * rcs) / (1 - rcs ** 2)
    r2 = min(max(r2, 0.0), 1.0)
    return math.sqrt(r2), math.exp(-n * r2 / 2.0)


def rayleigh_test(angles_deg: list[float]) -> tuple[float, float, float] | None:
    """Do the angles cluster? Rayleigh test: (mean resultant length R 0..1,
    mean angle in degrees, p value). None with fewer than 5 angles."""
    n = len(angles_deg)
    if n < 5:
        return None
    c = sum(math.cos(math.radians(a)) for a in angles_deg) / n
    s = sum(math.sin(math.radians(a)) for a in angles_deg) / n
    r = math.hypot(c, s)
    z = n * r * r
    # Zar (Biostatistical Analysis) approximation of the p value.
    p = math.exp(math.sqrt(1 + 4 * n + 4 * (n * n - (n * r) ** 2)) - (1 + 2 * n))
    return r, math.degrees(math.atan2(s, c)) % 360.0, min(max(p, 0.0), 1.0)


# ---------- periodogram ----------

PERIODOGRAM_METHODS = {"lomb_scargle": "Lomb-Scargle", "chi_square": "Chi-square"}
_Z95 = 1.6448536269514722  # one-sided 5% point of the normal distribution


@dataclass
class Periodogram:
    """Power per trial period (hours) of the asleep/awake series. threshold:
    the 5% significance level per period (a flat line for Lomb-Scargle, a
    curve for chi-square). peak: the strongest period (interpolated)."""
    method: str
    periods: list[float]
    power: list[float]
    threshold: list[float]
    peak_hours: float | None
    peak_power: float | None
    days: float      # hours of usable data / 24
    step_minutes: float

    @property
    def significant(self) -> bool:
        if self.peak_hours is None:
            return False
        i = min(range(len(self.periods)), key=lambda k: abs(self.periods[k] - self.peak_hours))
        return self.peak_power > self.threshold[i]


def sleep_series(sleeps: list[Period], cut: list[Period], spans_utc, step_minutes: float,
                 gap_hours: float):
    """The log as a 0/1 series (1 = asleep) sampled every `step_minutes`:
    (hours since the first sample, values) for the samples that count. A
    sample counts inside one of `spans_utc` ((start, end) aware UTC; None =
    the sleeps' own span) and not in a gap: from one sleep's end to the next
    sleep's start when onset to onset is over `gap_hours` (the log has a
    hole there). Samples inside a `cut` period (short wakes shown as wake)
    are awake."""
    import numpy as np
    sleeps = sorted(sleeps, key=lambda p: p.start_utc)
    if len(sleeps) < 2:
        return np.array([]), np.array([])
    t0 = sleeps[0].start_utc
    def h(t):
        return (t - t0).total_seconds() / 3600.0
    starts = np.array([h(p.start_utc) for p in sleeps])
    ends = np.array([h(p.end_utc) for p in sleeps])
    step = step_minutes / 60.0
    t = np.arange(0.0, ends.max(), step) + step / 2.0
    i = np.searchsorted(starts, t, side="right") - 1
    asleep = (i >= 0) & (t < ends[np.clip(i, 0, None)])
    if cut:
        cs = np.array([h(p.start_utc) for p in cut])
        ce = np.array([h(p.end_utc) for p in cut])
        order = np.argsort(cs)
        cs, ce = cs[order], ce[order]
        j = np.searchsorted(cs, t, side="right") - 1
        asleep &= ~((j >= 0) & (t < ce[np.clip(j, 0, None)]))
    valid = np.ones(len(t), dtype=bool)
    for k in range(len(sleeps) - 1):
        if starts[k + 1] - starts[k] > gap_hours:
            valid &= ~((t >= ends[k]) & (t < starts[k + 1]))
    if spans_utc:
        inside = np.zeros(len(t), dtype=bool)
        for a, b in spans_utc:
            inside |= (t >= h(a)) & (t < h(b))
        valid &= inside
    return t[valid], asleep[valid].astype(float)


def _peak(periods, power) -> tuple[float | None, float | None]:
    """The highest point, refined by a parabola through it and its
    neighbours (not at the ends of the range)."""
    if len(power) == 0:
        return None, None
    import numpy as np
    k = int(np.argmax(np.asarray(power)))
    if 0 < k < len(power) - 1:
        y0, y1, y2 = power[k - 1], power[k], power[k + 1]
        den = y0 - 2 * y1 + y2
        if den < 0:
            d = 0.5 * (y0 - y2) / den
            x = periods[k] + d * (periods[k + 1] - periods[k - 1]) / 2.0
            return x, y1 - 0.25 * (y0 - y2) * d
    return periods[k], power[k]


def lomb_scargle(t, x, step_hours: float, lo_hours: float, hi_hours: float,
                 max_points: int = 4000):
    """Normalized Lomb-Scargle power (Horne & Baliunas) for periods lo..hi
    hours, and its 5% false-alarm level. The samples sit on a regular grid
    (t = whole steps, some missing), so every sum the method needs is a
    DFT: one zero-padded FFT of the series and one of the sample mask give
    the exact power on a frequency grid 5x finer than the data's natural
    resolution, at FFT speed (a few years of log in a fraction of a
    second). Thinned to at most max_points, keeping each stretch's top;
    the peak (last item) comes from the full grid."""
    import numpy as np
    n = len(t)
    var = float(x.var()) if n else 0.0
    if n < 10 or var <= 0:
        return [], [], [], (None, None)
    idx = np.rint((t - t[0]) / step_hours).astype(np.int64)
    length = int(idx[-1]) + 1
    span = length * step_hours
    f_lo, f_hi = 1.0 / hi_hours, 1.0 / lo_hours
    # Padding: 5x oversampling, and at least 300 frequencies in the band.
    pad = max(5 * length, int(300 / ((f_hi - f_lo) * step_hours)) + 1)
    pad = 1 << (pad - 1).bit_length()
    y = np.zeros(pad)
    m = np.zeros(pad)
    y[idx] = x - x.mean()
    m[idx] = 1.0
    fy = np.fft.rfft(y)
    fm = np.fft.rfft(m)
    k_lo = max(1, int(math.ceil(f_lo * step_hours * pad)))
    k_hi = int(f_hi * step_hours * pad)
    if k_hi < k_lo or 2 * k_hi >= len(fm):
        return [], [], [], (None, None)
    k = np.arange(k_lo, k_hi + 1)
    yc, ys = fy[k].real, -fy[k].imag          # sum y cos(wt), sum y sin(wt)
    c2, s2 = fm[2 * k].real, -fm[2 * k].imag  # sum cos(2wt), sum sin(2wt)
    r = np.hypot(c2, s2)
    two_tau = np.arctan2(s2, c2)
    ct, st = np.cos(two_tau / 2), np.sin(two_tau / 2)
    yc_t = ct * yc + st * ys                  # sum y cos(w(t - tau))
    ys_t = ct * ys - st * yc                  # sum y sin(w(t - tau))
    cc = np.maximum((n + r) / 2.0, 1e-12)
    ss = np.maximum((n - r) / 2.0, 1e-12)
    power = (yc_t ** 2 / cc + ys_t ** 2 / ss) / (2 * var)
    periods = step_hours * pad / k
    # The peak from the full grid, before thinning (ascending periods).
    peak = _peak(list(periods[::-1]), list(power[::-1]))
    if len(k) > max_points:  # thin out, keeping the highest of each group
        g = int(math.ceil(len(k) / max_points))
        cut = len(k) // g * g
        groups = power[:cut].reshape(-1, g)
        pick = groups.argmax(1) + np.arange(0, cut, g)
        power, periods = power[pick], periods[pick]
    independent = max((f_hi - f_lo) * span, 1.0)
    level = -math.log(1.0 - 0.95 ** (1.0 / independent))
    return list(periods[::-1]), list(power[::-1]), [level] * len(power), peak


def chi_square(t, x, step_hours: float, lo_hours: float, hi_hours: float):
    """Sokolove-Bushell chi-square periodogram Qp for whole-sample periods
    lo..hi hours (samples may be missing: each phase bin's own count is
    used), and the 5% point of chi-square with P-1 degrees of freedom."""
    import numpy as np
    n = len(t)
    var = float(((x - x.mean()) ** 2).sum()) if n else 0.0
    if n < 10 or var <= 0:
        return [], [], []
    idx = np.rint((t - t[0]) / step_hours).astype(np.int64)
    mean = x.mean()
    periods, power, level = [], [], []
    for p in range(max(2, int(math.ceil(lo_hours / step_hours))), int(hi_hours / step_hours) + 1):
        phase = idx % p
        counts = np.bincount(phase, minlength=p)
        sums = np.bincount(phase, weights=x, minlength=p)
        ok = counts > 0
        means = sums[ok] / counts[ok]
        q = n * float((counts[ok] * (means - mean) ** 2).sum()) / var
        k = int(ok.sum()) - 1
        periods.append(p * step_hours)
        power.append(q)
        # Wilson-Hilferty: chi-square 95% point with k degrees of freedom.
        level.append(k * (1 - 2 / (9 * k) + _Z95 * math.sqrt(2 / (9 * k))) ** 3 if k > 0 else 0.0)
    return periods, power, level


def periodogram(sleeps: list[Period], cut: list[Period], spans_utc, method: str,
                lo_hours: float, hi_hours: float, gap_hours: float) -> Periodogram:
    """Periodogram of the asleep/awake series of `sleeps` (see sleep_series)
    by `method` (PERIODOGRAM_METHODS) over periods lo..hi hours. The last
    few results are kept: redrawing a plot (theme, zoom, grid) costs nothing."""
    key = (tuple(sleeps), tuple(cut), tuple(spans_utc) if spans_utc else None, method,
           float(lo_hours), float(hi_hours), float(gap_hours))
    with _PG_LOCK:  # back-tests run in a thread of their own (chart_tab)
        for k, result in _PG_CACHE:
            if k == key:
                return result
    result = _periodogram(sleeps, cut, spans_utc, method, lo_hours, hi_hours, gap_hours)
    with _PG_LOCK:
        _PG_CACHE.insert(0, (key, result))
        del _PG_CACHE[16:]
    return result


_PG_CACHE: list = []
_PG_LOCK = threading.Lock()


def _periodogram(sleeps, cut, spans_utc, method, lo_hours, hi_hours, gap_hours) -> Periodogram:
    lo_hours, hi_hours = min(lo_hours, hi_hours), max(lo_hours, hi_hours)
    if method == "chi_square":
        # 5-minute period steps; 10 for logs over a year (half the work).
        span = 0.0
        if sleeps:
            span = (max(p.end_utc for p in sleeps)
                    - min(p.start_utc for p in sleeps)).total_seconds() / 86400.0
        step = 5.0 if span <= 400 else 10.0
        t, x = sleep_series(sleeps, cut, spans_utc, step, gap_hours)
        periods, power, level = chi_square(t, x, step / 60.0, lo_hours, hi_hours)
    else:
        step = 10.0
        t, x = sleep_series(sleeps, cut, spans_utc, step, gap_hours)
        periods, power, level, (peak, top) = lomb_scargle(t, x, step / 60.0, lo_hours, hi_hours)
    if method == "chi_square":
        peak, top = _peak(periods, power)
    return Periodogram(method, periods, power, level, peak, top, len(t) * step / 60.0 / 24.0, step)


# ---------- formatting ----------

def fmt_hm(hours: float | None) -> str:
    """7.75 -> "7:45"; None -> "–"."""
    if hours is None or math.isnan(hours):
        return "–"
    minutes = int(round(hours * 60))
    sign = "-" if minutes < 0 else ""
    minutes = abs(minutes)
    return f"{sign}{minutes // 60}:{minutes % 60:02d}"


def fmt_hms(hours: float | None, decimals: int = 0) -> str:
    """24.6599 -> "24:39:35" (with `decimals` fractional seconds)."""
    if hours is None or math.isnan(hours):
        return "–"
    total = round(hours * 3600.0, decimals)
    h = int(total // 3600)
    m = int((total - h * 3600) // 60)
    s = total - h * 3600 - m * 60
    sec = f"{s:0{3 + decimals if decimals else 2}.{decimals}f}"
    return f"{h}:{m:02d}:{sec}"


# Mean solar days (noon to noon), seconds: the planets the chart offers
# (from Ragnar's Non-24 clock desklet, rar0n/non24-clock-desklet README:
# IAU WGCCRE 2015 rotation rates, Jupiter System III, Mars = the sol).
# The others (Jupiter 9:55:33.12, Saturn 10:39:23.98, Uranus 17:14:22.55,
# Neptune 15:57:59.32) made too busy a chart; Ragnar kept Earth and Mars.
PLANET_DAYS = {"Earth": 86400.0, "Mars": 88775.244}

DAY_LENGTH_RANGE = (12.0, 48.0)  # hours a normalized chart day may have


def model_limits(limits: tuple[float, float]) -> tuple[float, float]:
    """`limits` (the Non-24 day limits, (0, inf) when switched off) kept within
    what the Settings spin boxes allow (6-168 h), for the projections that
    use them as a period range or a how-far-to-simulate horizon."""
    return max(limits[0], 6.0), min(limits[1], 168.0)


def parse_day_length(text: str) -> float | None:
    """A day length in hours from "H:MM:SS.fff", "H:MM:SS", "H:MM" or decimal
    hours ("24.66"); None if unreadable or outside DAY_LENGTH_RANGE."""
    text = text.strip().replace(",", ".")
    if not text:
        return None
    try:
        if ":" in text:
            parts = text.split(":")
            if len(parts) > 3 or any(p == "" for p in parts):
                return None
            h = int(parts[0])
            m = int(parts[1])
            sec = float(parts[2]) if len(parts) == 3 else 0.0
            if not (0 <= m < 60 and 0 <= sec < 60):
                return None
            hours = h + m / 60.0 + sec / 3600.0
        else:
            hours = float(text)
    except ValueError:
        return None
    lo, hi = DAY_LENGTH_RANGE
    return hours if lo <= hours <= hi else None


def fmt_span(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return "–"
    return f"{start:{D()}} – {end:{D()}}"

