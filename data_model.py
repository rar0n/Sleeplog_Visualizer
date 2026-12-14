"""
Sleep log data model.

Handles parsing the plaintext log format, validation (ascending timestamps),
loading/saving, and importing+appending new entries.

Log file format (unchanged from the original Processing app):
    # comment lines start with '#', blank lines ignored
    yyyy.MM.dd HH:mm      <- odd entries (1st, 3rd, ...): went to sleep
    yyyy.MM.dd HH:mm      <- even entries (2nd, 4th, ...): woke up

Timestamps are stored internally as naive local-wall-clock datetimes
(i.e. exactly what's on the line, no timezone attached yet). Timezone
interpretation happens only at chart-render time, via TimezoneSettings.
This mirrors the original app: the log itself is just "local time as
written", and DST/timezone handling is applied when drawing.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


# Any date order and separator (Settings -> Time Zones -> Records -> Date
# format): date, space(s) or T, H:MM or HH:MM, then anything.
ANY_LINE_RE = re.compile(r"^(\d{1,4})[./\-](\d{1,2})[./\-](\d{1,4})[ T]+(\d{1,2}):(\d{2})(?:\s+.*)?$")
DATE_FMT = "%Y.%m.%d %H:%M"

# Sleep marks (SleepLog.marks values) and their table labels.
MARKS = {"alarm": "Alarm", "delayed": "Delayed", "both": "Alarm + delayed"}

# Per-pair data besides the times (SleepLog attributes, each a dict pair
# index -> value), JSON only. They travel with their pair on insert,
# delete, merge and subset.
PAIR_FIELDS = ("notes", "marks", "sleep_quality", "dreams")
SLEEP_QUALITY_RANGE = (0, 10)   # Sleepmeter FE's quality field
DREAM_MOOD_RANGE = (-5, 5)      # Sleepmeter FE's dream mood


# ---------- dreams (Sleepmeter FE's dreams field) ----------
# "NONE", or dreams joined by "|"; each dream is TYPE:MOOD[:THEME...],
# e.g. "GOOD:0:TEST|NIGHTMARE:-5". The mood (-5..+5) is the dream quality.

def parse_dreams(raw: str) -> list[tuple[str, int, list[str]]]:
    """(type, mood, themes) per dream; unreadable parts are left out."""
    out = []
    for part in (raw or "").split("|"):
        bits = part.strip().split(":")
        if len(bits) < 2 or not bits[0] or bits[0] == "NONE":
            continue
        try:
            mood = int(bits[1])
        except ValueError:
            continue
        out.append((bits[0], mood, [b for b in bits[2:] if b]))
    return out


def dream_quality(raw: str) -> float | None:
    """The dreams' mood: the mean of them when there are several, None
    when there are none."""
    dreams = parse_dreams(raw)
    return sum(d[1] for d in dreams) / len(dreams) if dreams else None


def set_dream_mood(raw: str, mood: int | None) -> str:
    """`raw` with every dream's mood set to `mood` (a dream of unknown type
    is added when there is none). None = no dreams ("")."""
    if mood is None:
        return ""
    dreams = parse_dreams(raw) or [("UNKNOWN", 0, [])]
    return "|".join(":".join([t, str(int(mood)), *themes]) for t, _, themes in dreams)


def dream_text(raw: str) -> str:
    """The dreams in words, one per line: "Good, mood 0 (Test)"."""
    def word(s: str) -> str:
        return s.replace("_", " ").capitalize()
    lines = []
    for kind, mood, themes in parse_dreams(raw):
        lines.append(f"{word(kind)}, mood {mood:+d}" if mood else f"{word(kind)}, mood 0")
        if themes:
            lines[-1] += " (" + ", ".join(word(t) for t in themes) + ")"
    return "\n".join(lines)


MERGE_OVERWRITE = "overwrite"
MERGE_SKIP = "skip"


@dataclass
class _Pair:
    """One sleep/wake pair while merging. `wake` is None for a dangling
    trailing sleep entry. `src` is 0 for the existing log, 1 for incoming."""
    sleep: datetime
    wake: datetime | None
    note: str
    break_after: bool
    src: int
    mark: str = ""
    extra: dict = field(default_factory=dict)  # sleep_quality / dreams values

    @property
    def end(self) -> datetime:
        return self.wake if self.wake is not None else self.sleep

    def overlaps(self, other: "_Pair") -> bool:
        # Overlapping time spans; identical spans (incl. zero-length) also count.
        if self.sleep == other.sleep:
            return True
        return self.sleep < other.end and other.sleep < self.end


@dataclass
class MergeResult:
    added_pairs: int = 0
    skipped_pairs: int = 0       # incoming pairs dropped (skip mode)
    replaced_pairs: int = 0      # existing pairs removed (overwrite mode)
    dropped_dangling: int = 0    # unpaired entries that couldn't stay at the end


class SleepLogError(Exception):
    """Raised for unrecoverable parse errors (bad line format)."""


@dataclass
class ParseResult:
    timestamps: list[datetime]
    non_ascending_lines: list[int]  # 1-indexed source line numbers, for warnings
    total_lines: int
    skipped_lines: int  # blank/comment
    group_breaks: set[int] = field(default_factory=set)  # entry index after which a blank line followed
    # How the dates were read (dateformat.YMD / DMY / MDY), and whether the
    # numbers left it open (every day and month 12 or less: Auto-detect
    # then used the Display format's order).
    date_order: str = "ymd"
    date_order_guessed: bool = False


@dataclass
class SleepLog:
    """
    Holds the full ordered list of sleep/wake timestamps.
    Entry i is "went to sleep" if i is even (0-indexed), "woke up" if odd.

    `group_breaks` marks entry indices *after* which a blank line appears in
    the source file. This is how you separate a "sleep cycle" (a run of
    several sleep/wake pairs, e.g. a nap plus the main sleep, with no blank
    line between them) from the next one -- the blank line goes only
    between cycles, not necessarily between every pair.

    `notes` maps a *pair index* (0-based: pair 0 = entries [0,1], pair 1 =
    entries [2,3], ...) to a free-form multi-line note. Notes only survive
    in the JSON format -- the plaintext format has no place to put them.

    `marks` maps a pair index to a mark: "alarm" (woken by an alarm),
    "delayed" (stayed up / slept on purpose at another time) or "both".
    Marked sleeps can be left out of trend fits and projections. JSON only,
    like notes.

    `sleep_quality` (0..10) and `dreams` (Sleepmeter FE's dreams field,
    "TYPE:MOOD[:THEME...]|...", see parse_dreams; the mood -5..+5 is the
    dream quality) map a pair index to the ratings from Sleepmeter FE (on
    a record's first pair) or the Sleep log. JSON only.
    """

    timestamps: list[datetime] = field(default_factory=list)
    group_breaks: set[int] = field(default_factory=set)
    notes: dict[int, str] = field(default_factory=dict)
    marks: dict[int, str] = field(default_factory=dict)
    sleep_quality: dict[int, int] = field(default_factory=dict)
    dreams: dict[int, str] = field(default_factory=dict)
    source_path: Path | None = None

    def pair_data(self) -> bool:
        """Has any per-pair data that only JSON keeps (PAIR_FIELDS)."""
        return any(getattr(self, name) for name in PAIR_FIELDS)

    def _shift_pairs(self, fn) -> None:
        """Re-key every PAIR_FIELDS dict: fn(pair) -> new pair, or None to drop."""
        for name in PAIR_FIELDS:
            old = getattr(self, name)
            new = {}
            for k, v in old.items():
                k2 = fn(k)
                if k2 is not None:
                    new[k2] = v
            setattr(self, name, new)

    # ---------- parsing (plaintext) ----------

    @staticmethod
    def parse_lines(lines: list[str], date_order: str = "auto") -> ParseResult:
        """Sleeplog text lines -> timestamps. date_order: dateformat.YMD /
        DMY / MDY, or "auto": found from all the file's dates
        (dateformat.guess_order). Any of . - / between the date's numbers."""
        from dateformat import RECORD_AUTO, guess_order, make_date
        timestamps: list[datetime] = []
        non_ascending: list[int] = []
        group_breaks: set[int] = set()
        skipped = 0
        pending_blank = False
        # First pass: each entry line's numbers (dates are read after, once
        # the order is known).
        entries: list[tuple[int, tuple[str, str, str], int, int, bool]] = []
        for lineno, raw in enumerate(lines, start=1):
            line = raw.strip()
            if not line:
                if entries:
                    pending_blank = True
                skipped += 1
                continue
            if line.startswith("#"):
                skipped += 1
                continue
            match = ANY_LINE_RE.match(line)
            if not match:
                raise SleepLogError(
                    f"Line {lineno}: '{line}' doesn't start with a date and time "
                    f"(like 'yyyy.MM.dd HH:mm')"
                )
            a, b, c, hh, mm = match.groups()
            entries.append((lineno, (a, b, c), int(hh), int(mm), pending_blank))
            pending_blank = False
        guessed = False
        if date_order == RECORD_AUTO:
            sure = guess_order([e[1] for e in entries], fallback="?")
            guessed = sure == "?"
            date_order = guess_order([e[1] for e in entries]) if guessed else sure
        for lineno, parts, hh, mm, blank_before in entries:
            try:
                day = make_date(parts, date_order)
                dt = datetime(day.year, day.month, day.day, hh, mm)
            except ValueError as e:
                raise SleepLogError(f"Line {lineno}: {e}") from e
            if blank_before and timestamps:
                group_breaks.add(len(timestamps) - 1)
            if timestamps and dt <= timestamps[-1]:
                non_ascending.append(lineno)
            timestamps.append(dt)

        return ParseResult(
            timestamps=timestamps,
            non_ascending_lines=non_ascending,
            total_lines=len(lines),
            skipped_lines=skipped,
            group_breaks=group_breaks,
            date_order=date_order,
            date_order_guessed=guessed,
        )

    # ---------- load / save (plaintext) ----------

    @classmethod
    def load(cls, path: str | Path, date_order: str = "auto") -> tuple["SleepLog", ParseResult]:
        path = Path(path)
        if path.suffix.lower() == ".json":
            return cls.load_json(path)
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        result = cls.parse_lines(lines, date_order)
        return cls(timestamps=result.timestamps, group_breaks=result.group_breaks, source_path=path), result

    def save(self, path: str | Path | None = None) -> Path:
        path = Path(path) if path is not None else self.source_path
        if path is None:
            raise ValueError("No path given and no source_path set")
        if path.suffix.lower() == ".json":
            return self.save_json(path)

        lines = [
            "# Sleep log entries",
            "#",
            "# Odd entries (1,3,5...) time went to sleep",
            "# Even entries (2,4,6..) time woke up",
            "#   (Ignoring blank lines and comments)",
            "# Blank lines separate sleep 'cycles' (groups of pairs)",
            "# Date format yyyy.MM.dd HH:mm",
            "#",
        ]
        for i, ts in enumerate(self.timestamps):
            lines.append(ts.strftime(DATE_FMT))
            if i in self.group_breaks:
                lines.append("")
        path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
        self.source_path = path
        return path

    # ---------- load / save (JSON, supports notes) ----------

    def save_json(self, path: str | Path) -> Path:
        path = Path(path)
        data = {
            "timestamps": [ts.strftime(DATE_FMT) for ts in self.timestamps],
            "group_breaks": sorted(self.group_breaks),
            "notes": {str(k): v for k, v in self.notes.items()},
        }
        if self.marks:
            data["marks"] = {str(k): v for k, v in sorted(self.marks.items())}
        if self.sleep_quality:
            data["sleep_quality"] = {str(k): v for k, v in sorted(self.sleep_quality.items())}
        if self.dreams:
            data["dreams"] = {str(k): v for k, v in sorted(self.dreams.items())}
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        self.source_path = path
        return path

    @classmethod
    def load_json(cls, path: str | Path) -> tuple["SleepLog", ParseResult]:
        path = Path(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        timestamps = []
        non_ascending = []
        for i, s in enumerate(data.get("timestamps", [])):
            dt = datetime.strptime(s, DATE_FMT)
            if timestamps and dt <= timestamps[-1]:
                non_ascending.append(i + 1)
            timestamps.append(dt)
        group_breaks = set(data.get("group_breaks", []))
        notes = {int(k): v for k, v in data.get("notes", {}).items()}
        marks = {int(k): v for k, v in data.get("marks", {}).items() if v in MARKS}
        lo, hi = SLEEP_QUALITY_RANGE
        quality = {int(k): int(v) for k, v in data.get("sleep_quality", {}).items()
                   if isinstance(v, (int, float)) and lo <= v <= hi}
        dreams = {int(k): str(v) for k, v in data.get("dreams", {}).items() if parse_dreams(str(v))}
        result = ParseResult(
            timestamps=timestamps,
            non_ascending_lines=non_ascending,
            total_lines=len(timestamps),
            skipped_lines=0,
            group_breaks=group_breaks,
        )
        log = cls(timestamps=timestamps, group_breaks=group_breaks, notes=notes, marks=marks,
                  sleep_quality=quality, dreams=dreams, source_path=path)
        return log, result

    # ---------- import ----------

    def import_and_append(self, path: str | Path, date_order: str = "auto") -> ParseResult:
        """
        Import entries from another file and append them to this log.
        Entries being appended must (as a whole) sort after the current
        last entry; caller should check `result.non_ascending_lines` and
        also verify the first new timestamp > self.timestamps[-1].
        """
        new_path = Path(path)
        if new_path.suffix.lower() == ".json":
            other, result = self.load_json(new_path)
        else:
            lines = new_path.read_text(encoding="utf-8").splitlines()
            result = self.parse_lines(lines, date_order)
            other = None

        if self.timestamps and result.timestamps:
            if result.timestamps[0] <= self.timestamps[-1]:
                # Caller decides whether to reject/merge/sort; we surface it
                result.non_ascending_lines.insert(0, 0)  # 0 = "vs existing log tail"

        offset = len(self.timestamps)
        self.timestamps.extend(result.timestamps)
        self.group_breaks |= {offset + b for b in result.group_breaks}
        if other is not None:
            for name in PAIR_FIELDS:
                getattr(self, name).update({offset // 2 + k: v
                                            for k, v in getattr(other, name).items()})
        return result

    # ---------- merging (overlap-aware) ----------

    def _to_pairs(self, src: int) -> list[_Pair]:
        ts = self.timestamps
        pairs = []
        for i in range(0, len(ts), 2):
            wake = ts[i + 1] if i + 1 < len(ts) else None
            last_idx = i + 1 if wake is not None else i
            p = i // 2
            extra = {name: getattr(self, name)[p] for name in ("sleep_quality", "dreams")
                     if p in getattr(self, name)}
            pairs.append(_Pair(ts[i], wake, self.notes.get(p, ""),
                               last_idx in self.group_breaks, src,
                               self.marks.get(p, ""), extra))
        return pairs

    def _set_from_pairs(self, pairs: list[_Pair]) -> None:
        self.timestamps, self.group_breaks = [], set()
        for name in PAIR_FIELDS:
            setattr(self, name, {})
        for n, p in enumerate(pairs):
            self.timestamps.append(p.sleep)
            if p.wake is not None:
                self.timestamps.append(p.wake)
            if p.note:
                self.notes[n] = p.note
            if p.mark:
                self.marks[n] = p.mark
            for name, value in p.extra.items():
                getattr(self, name)[n] = value
            nxt = pairs[n + 1] if n + 1 < len(pairs) else None
            # Keep each source's cycle grouping, and always start a new group
            # where data from the two sources meets.
            if nxt is not None and (p.break_after or nxt.src != p.src):
                self.group_breaks.add(len(self.timestamps) - 1)

    @staticmethod
    def _overlap_indices(a: list[_Pair], b: list[_Pair]) -> tuple[set[int], set[int]]:
        """Indices of pairs in `a` that overlap something in `b`, and vice versa.
        Uses bisect on b's sleep times plus b's longest span, so it stays fast
        for logs with thousands of pairs."""
        import bisect

        hit_a, hit_b = set(), set()
        if not a or not b:
            return hit_a, hit_b
        order = sorted(range(len(b)), key=lambda k: b[k].sleep)
        sleeps = [b[k].sleep for k in order]
        max_span = max(b[k].end - b[k].sleep for k in order)
        for i, p in enumerate(a):
            hi = bisect.bisect_right(sleeps, p.end)
            lo = bisect.bisect_left(sleeps, p.sleep - max_span)
            for pos in range(lo, hi):
                k = order[pos]
                if p.overlaps(b[k]):
                    hit_a.add(i)
                    hit_b.add(k)
        return hit_a, hit_b

    def find_overlaps(self, other: "SleepLog") -> tuple[int, int, tuple[datetime, datetime] | None]:
        """How much of `other` overlaps this log in time?
        Returns (incoming pairs overlapping, existing pairs overlapped,
        (first, last) datetime of the overlapped existing data, or None)."""
        mine, theirs = self._to_pairs(0), other._to_pairs(1)
        hit_in, hit_mine = self._overlap_indices(theirs, mine)
        if not hit_in:
            return 0, 0, None
        lo = min(mine[k].sleep for k in hit_mine)
        hi = max(mine[k].end for k in hit_mine)
        return len(hit_in), len(hit_mine), (lo, hi)

    def merge(self, other: "SleepLog", mode: str = MERGE_SKIP) -> MergeResult:
        """Merge `other` into this log, keeping everything sorted by sleep time.

        Overlap is decided per sleep/wake pair by time span. With
        MERGE_OVERWRITE, existing pairs that overlap any incoming pair are
        removed and all incoming pairs are added. With MERGE_SKIP, incoming
        pairs that overlap existing data are dropped. Notes and cycle
        grouping (blank lines) travel with their pairs.
        """
        res = MergeResult()
        mine, theirs = self._to_pairs(0), other._to_pairs(1)

        hit_mine, hit_in = self._overlap_indices(mine, theirs)

        if mode == MERGE_OVERWRITE:
            kept = [q for k, q in enumerate(mine) if k not in hit_mine]
            res.replaced_pairs = len(mine) - len(kept)
            incoming = theirs
        else:
            kept = mine
            incoming = [p for i, p in enumerate(theirs) if i not in hit_in]
            res.skipped_pairs = len(theirs) - len(incoming)
        res.added_pairs = len(incoming)

        # Stable sort: ties keep existing data first.
        merged = sorted(kept + incoming, key=lambda p: (p.sleep, p.src))

        # A dangling (unpaired) entry can only live at the very end of the
        # flat timestamp list; any that would end up elsewhere are dropped.
        final = []
        for n, p in enumerate(merged):
            if p.wake is None and n != len(merged) - 1:
                res.dropped_dangling += 1
                continue
            final.append(p)
        self._set_from_pairs(final)
        return res

    def subset(self, pairs) -> "SleepLog":
        """A new log of the given pair indices (rows), in order, with their
        notes, marks and cycle breaks; a break also goes between rows that
        weren't next to each other. A dangling last sleep comes along."""
        rows = sorted({p for p in pairs if 0 <= 2 * p < len(self.timestamps)})
        out = SleepLog()
        for n, p in enumerate(rows):
            if n and p != rows[n - 1] + 1 and out.timestamps:
                out.group_breaks.add(len(out.timestamps) - 1)
            for i in (2 * p, 2 * p + 1):
                if i < len(self.timestamps):
                    out.timestamps.append(self.timestamps[i])
                    if i in self.group_breaks and i % 2 == 1:
                        out.group_breaks.add(len(out.timestamps) - 1)
            for name in PAIR_FIELDS:
                if p in getattr(self, name):
                    getattr(out, name)[n] = getattr(self, name)[p]
        if out.timestamps:
            out.group_breaks.discard(len(out.timestamps) - 1)
        return out

    # ---------- editing ----------

    def add_entry(self, dt: datetime) -> int:
        """Insert a timestamp keeping the list sorted. Returns its index."""
        import bisect

        idx = bisect.bisect_left(self.timestamps, dt)
        self.timestamps.insert(idx, dt)
        self.group_breaks = {b + 1 if b >= idx else b for b in self.group_breaks}
        self._shift_pairs(lambda k: k + 1 if k >= (idx + 1) // 2 else k)
        return idx

    def insert_pair(self, sleep: datetime, wake: datetime) -> int:
        """Insert a sleep/wake pair before the first pair that falls asleep
        later (before a dangling last sleep, if any); the other pairs keep
        their notes, marks and ratings. Returns its pair index.
        (Two add_entry calls would move the per-pair data twice.)"""
        import bisect

        ts = self.timestamps
        full = len(ts) // 2
        p = bisect.bisect_right([ts[2 * q] for q in range(full)], sleep)
        i = 2 * p
        ts[i:i] = [sleep, wake]
        self.group_breaks = {b + 2 if b >= i else b for b in self.group_breaks}
        self._shift_pairs(lambda k: k + 1 if k >= p else k)
        return p

    def delete_pair(self, pair: int) -> None:
        """Delete pair `pair` (its sleep and wake, or a dangling last sleep)
        with its notes, marks and ratings; later pairs keep theirs. If it
        ended a cycle, the pair before it now does."""
        i = 2 * pair
        n = min(2, len(self.timestamps) - i)
        if n <= 0:
            return
        del self.timestamps[i:i + n]
        ended = (i + n - 1) in self.group_breaks
        self.group_breaks = {b - n if b >= i + n else b for b in self.group_breaks
                             if not i <= b < i + n}
        if ended and i > 0 and i < len(self.timestamps):
            self.group_breaks.add(i - 1)
        self._shift_pairs(lambda k: None if k == pair else (k - 1 if k > pair else k))

    def edit_entry(self, index: int, dt: datetime) -> None:
        self.timestamps[index] = dt

    def delete_entry(self, index: int) -> None:
        del self.timestamps[index]
        self.group_breaks = {(b - 1 if b > index else b) for b in self.group_breaks if b != index}
        pair = index // 2
        self._shift_pairs(lambda k: None if k == pair else (k - 1 if k > pair else k))

    def is_ascending(self) -> bool:
        return all(
            self.timestamps[i] < self.timestamps[i + 1]
            for i in range(len(self.timestamps) - 1)
        )

    # ---------- convenience ----------

    @property
    def entry_count(self) -> int:
        return len(self.timestamps)

    def pairs(self):
        """Yield (sleep_start, wake_time) pairs, ignoring a dangling odd entry."""
        for i in range(0, len(self.timestamps) - 1, 2):
            yield self.timestamps[i], self.timestamps[i + 1]
