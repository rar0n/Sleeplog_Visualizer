"""
Timezone handling for the sleep log chart heading and DST markers.

Two selectable modes (chosen in Settings):

  IANA mode:
      A real IANA zone (e.g. "Europe/Oslo") is used. DST transitions are
      fully automatic via the zoneinfo/tzdata database -- no guessing
      needed, this is the "correct" option if you know your zone name.

  MANUAL mode:
      A fixed UTC offset (e.g. UTC+1) plus an optional simple DST rule:
      "EU rule" (last Sunday of March 02:00 -> last Sunday of October 03:00,
      clocks forward 1h) since that's what Norway/most of Europe uses, or
      "None" (no DST at all, offset is constant year-round).

Both modes expose the same interface: given a naive local-wall-clock
datetime (as stored in the log), tell me the UTC offset in effect and
whether DST is active. The chart code only needs that.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, date
from enum import Enum
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones as _available_timezones


@lru_cache(maxsize=1)
def available_timezones() -> frozenset[str]:
    """Cached: scanning the tzdata package on every call is expensive
    (this was previously being called on every single timestamp conversion)."""
    return frozenset(_available_timezones())


@lru_cache(maxsize=64)
def _cached_zoneinfo(name: str) -> ZoneInfo:
    return ZoneInfo(name)


class TZMode(str, Enum):
    IANA = "iana"
    MANUAL = "manual"


class DSTRule(str, Enum):
    NONE = "none"
    EU = "eu"  # last Sunday March -> last Sunday October


@dataclass
class TimezoneSettings:
    mode: TZMode = TZMode.IANA
    iana_name: str = "Europe/Oslo"
    manual_utc_offset_hours: int = 1  # winter-time Norway default, per your request
    manual_dst_rule: DSTRule = DSTRule.EU

    # ---------- construction / validation ----------

    def validated_iana_name(self) -> str:
        if self.iana_name not in available_timezones():
            raise ValueError(f"Unknown IANA timezone: {self.iana_name!r}")
        return self.iana_name

    @staticmethod
    def common_zone_names() -> list[str]:
        """A short curated list for a dropdown, rather than dumping ~600 zones."""
        return sorted(
            z
            for z in available_timezones()
            if z.startswith(("Europe/", "America/", "Asia/", "Australia/", "Africa/", "UTC"))
        )

    # ---------- core queries ----------

    def utc_offset(self, naive_local_dt: datetime) -> timedelta:
        """UTC offset in effect at this naive local wall-clock time."""
        if self.mode == TZMode.IANA:
            aware = naive_local_dt.replace(tzinfo=_cached_zoneinfo(self.validated_iana_name()))
            return aware.utcoffset()
        else:
            base = timedelta(hours=self.manual_utc_offset_hours)
            if self.manual_dst_rule == DSTRule.NONE:
                return base
            return base + (timedelta(hours=1) if self._eu_dst_active(naive_local_dt) else timedelta(0))

    def is_dst(self, naive_local_dt: datetime) -> bool:
        if self.mode == TZMode.IANA:
            aware = naive_local_dt.replace(tzinfo=_cached_zoneinfo(self.validated_iana_name()))
            dst = aware.dst()
            return bool(dst) and dst != timedelta(0)
        else:
            if self.manual_dst_rule == DSTRule.NONE:
                return False
            return self._eu_dst_active(naive_local_dt)

    def dst_transition_between(self, dt_a: datetime, dt_b: datetime) -> bool:
        """True if a DST transition occurs strictly between dt_a and dt_b (dt_a < dt_b)."""
        return self.is_dst(dt_a) != self.is_dst(dt_b)

    def standard_utc_offset(self, year: int) -> timedelta:
        """The non-DST (winter/standard) UTC offset for this zone, for a given year."""
        if self.mode == TZMode.MANUAL:
            return timedelta(hours=self.manual_utc_offset_hours)
        # IANA: sample a date guaranteed to be outside DST (Jan 15) that year
        sample = datetime(year, 1, 15, 12, 0)
        aware = sample.replace(tzinfo=_cached_zoneinfo(self.validated_iana_name()))
        return aware.utcoffset()

    def to_utc(self, naive_local_dt: datetime) -> datetime:
        """Interpret naive_local_dt as wall-clock time in this zone; return aware UTC instant."""
        from datetime import timezone as _tz
        offset = self.utc_offset(naive_local_dt)
        return (naive_local_dt - offset).replace(tzinfo=_tz.utc)

    def from_utc(self, aware_utc_dt: datetime) -> datetime:
        """Project an aware UTC instant into this zone's display convention; return naive datetime."""
        if self.mode == TZMode.IANA:
            local = aware_utc_dt.astimezone(_cached_zoneinfo(self.validated_iana_name()))
            return local.replace(tzinfo=None)
        else:
            # Manual mode: apply standard offset, plus DST rule if applicable.
            base = self.standard_utc_offset(aware_utc_dt.year)
            guess = aware_utc_dt.replace(tzinfo=None) + base
            if self.manual_dst_rule == DSTRule.NONE:
                return guess
            if self._eu_dst_active(guess):
                guess2 = aware_utc_dt.replace(tzinfo=None) + base + timedelta(hours=1)
                if self._eu_dst_active(guess2 - timedelta(hours=1)):
                    return guess2
            return guess

    def label(self) -> str:
        """Short label for the chart heading, e.g. 'UTC+1' or 'Europe/Oslo'."""
        if self.mode == TZMode.IANA:
            return self.iana_name
        sign = "+" if self.manual_utc_offset_hours >= 0 else ""
        return f"UTC{sign}{self.manual_utc_offset_hours}"

    # ---------- EU DST rule (last Sunday of March/October) ----------

    @staticmethod
    def _last_sunday(year: int, month: int) -> date:
        # find last day of month, walk back to the last Sunday
        if month == 12:
            next_month_first = date(year + 1, 1, 1)
        else:
            next_month_first = date(year, month + 1, 1)
        last_day = next_month_first - timedelta(days=1)
        offset = (last_day.weekday() - 6) % 7  # weekday(): Mon=0..Sun=6
        return last_day - timedelta(days=offset)

    def _eu_dst_active(self, naive_local_dt: datetime) -> bool:
        year = naive_local_dt.year
        dst_start = datetime.combine(self._last_sunday(year, 3), datetime.min.time()) + timedelta(hours=2)
        dst_end = datetime.combine(self._last_sunday(year, 10), datetime.min.time()) + timedelta(hours=3)
        return dst_start <= naive_local_dt < dst_end
