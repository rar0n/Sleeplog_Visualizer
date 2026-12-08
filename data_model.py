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


LOG_LINE_RE = re.compile(r"^(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2})(?:\s+.*)?$")
DATE_FMT = "%Y.%m.%d %H:%M"

# Sleep marks (SleepLog.marks values) and their table labels.
MARKS = {"alarm": "Alarm", "delayed": "Delayed", "both": "Alarm + delayed"}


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
    """

    timestamps: list[datetime] = field(default_factory=list)
    group_breaks: set[int] = field(default_factory=set)
    notes: dict[int, str] = field(default_factory=dict)
    marks: dict[int, str] = field(default_factory=dict)
    source_path: Path | None = None

    # ---------- parsing (plaintext) ----------

    @staticmethod
    def parse_lines(lines: list[str]) -> ParseResult:
        timestamps: list[datetime] = []
        non_ascending: list[int] = []
        group_breaks: set[int] = set()
        skipped = 0
        pending_blank = False

        for lineno, raw in enumerate(lines, start=1):
            line = raw.strip()
            if not line:
                if timestamps:
                    pending_blank = True
                skipped += 1
                continue
            if line.startswith("#"):
                skipped += 1
                continue
            match = LOG_LINE_RE.match(line)
            if not match:
                raise SleepLogError(
                    f"Line {lineno}: '{line}' doesn't start with the expected "
                    f"format 'yyyy.MM.dd HH:mm'"
                )
            try:
                dt = datetime.strptime(match.group(1), DATE_FMT)
            except ValueError as e:
                raise SleepLogError(f"Line {lineno}: {e}") from e

            if pending_blank and timestamps:
                group_breaks.add(len(timestamps) - 1)
            pending_blank = False

            if timestamps and dt <= timestamps[-1]:
                non_ascending.append(lineno)
            timestamps.append(dt)

        return ParseResult(
            timestamps=timestamps,
            non_ascending_lines=non_ascending,
            total_lines=len(lines),
            skipped_lines=skipped,
            group_breaks=group_breaks,
        )

    # ---------- load / save (plaintext) ----------

    @classmethod
    def load(cls, path: str | Path) -> tuple["SleepLog", ParseResult]:
        path = Path(path)
        if path.suffix.lower() == ".json":
            return cls.load_json(path)
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        result = cls.parse_lines(lines)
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
        result = ParseResult(
            timestamps=timestamps,
            non_ascending_lines=non_ascending,
            total_lines=len(timestamps),
            skipped_lines=0,
            group_breaks=group_breaks,
        )
        log = cls(timestamps=timestamps, group_breaks=group_breaks, notes=notes, marks=marks,
                  source_path=path)
        return log, result

    # ---------- import ----------

    def import_and_append(self, path: str | Path) -> ParseResult:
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
            result = self.parse_lines(lines)
            other = None

        if self.timestamps and result.timestamps:
            if result.timestamps[0] <= self.timestamps[-1]:
                # Caller decides whether to reject/merge/sort; we surface it
                result.non_ascending_lines.insert(0, 0)  # 0 = "vs existing log tail"

        offset = len(self.timestamps)
        self.timestamps.extend(result.timestamps)
        self.group_breaks |= {offset + b for b in result.group_breaks}
        if other is not None and other.notes:
            pair_offset = offset // 2
            self.notes.update({pair_offset + k: v for k, v in other.notes.items()})
        if other is not None and other.marks:
            self.marks.update({offset // 2 + k: v for k, v in other.marks.items()})
        return result

    # ---------- merging (overlap-aware) ----------

    def _to_pairs(self, src: int) -> list[_Pair]:
        ts = self.timestamps
        pairs = []
        for i in range(0, len(ts), 2):
            wake = ts[i + 1] if i + 1 < len(ts) else None
            last_idx = i + 1 if wake is not None else i
            pairs.append(_Pair(ts[i], wake, self.notes.get(i // 2, ""),
                               last_idx in self.group_breaks, src,
                               self.marks.get(i // 2, "")))
        return pairs

    def _set_from_pairs(self, pairs: list[_Pair]) -> None:
        self.timestamps, self.group_breaks, self.notes, self.marks = [], set(), {}, {}
        for n, p in enumerate(pairs):
            self.timestamps.append(p.sleep)
            if p.wake is not None:
                self.timestamps.append(p.wake)
            if p.note:
                self.notes[n] = p.note
            if p.mark:
                self.marks[n] = p.mark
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
            if p in self.notes:
                out.notes[n] = self.notes[p]
            if p in self.marks:
                out.marks[n] = self.marks[p]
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
        self.notes = {(k + 1 if k >= (idx + 1) // 2 else k): v for k, v in self.notes.items()}
        self.marks = {(k + 1 if k >= (idx + 1) // 2 else k): v for k, v in self.marks.items()}
        return idx

    def edit_entry(self, index: int, dt: datetime) -> None:
        self.timestamps[index] = dt

    def delete_entry(self, index: int) -> None:
        del self.timestamps[index]
        self.group_breaks = {(b - 1 if b > index else b) for b in self.group_breaks if b != index}
        pair = index // 2
        self.notes = {(k - 1 if k > pair else k): v for k, v in self.notes.items() if k != pair}
        self.marks = {(k - 1 if k > pair else k): v for k, v in self.marks.items() if k != pair}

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
