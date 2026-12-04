"""
Persisted app settings: recording timezone, display timezone, chart layout,
last-used file path. Saved as JSON next to the app (settings.json).

Two separate timezone concepts, because they answer different questions:
  - recording_tz: "what timezone were you actually in when you wrote each
    line?" Needed to correctly interpret the raw log and compute real
    elapsed time (duration) across a DST transition.
  - display_tz:   "what should the chart heading and clock times show?"
    Defaults to a fixed UTC+1 (no DST) so the chart heading never jumps,
    per your request -- but can be set to track a real zone's DST too,
    if that's ever preferred.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from timezone_settings import TimezoneSettings, TZMode, DSTRule

SETTINGS_PATH = Path(__file__).parent / "settings.json"


@dataclass
class AppSettings:
    days_per_line: int = 2
    row_height_px: int = 24
    last_log_path: str | None = None

    # Recording timezone (interprets the raw log; default: real Oslo w/ auto DST)
    rec_tz_mode: str = TZMode.IANA.value
    rec_iana_name: str = "Europe/Oslo"
    rec_manual_utc_offset_hours: int = 1
    rec_manual_dst_rule: str = DSTRule.EU.value

    # Display timezone (what the chart/table show; default: fixed UTC+1, no jumps)
    disp_tz_mode: str = TZMode.MANUAL.value
    disp_iana_name: str = "Europe/Oslo"
    disp_manual_utc_offset_hours: int = 1
    disp_manual_dst_rule: str = DSTRule.NONE.value

    def recording_tz(self) -> TimezoneSettings:
        return TimezoneSettings(
            mode=TZMode(self.rec_tz_mode),
            iana_name=self.rec_iana_name,
            manual_utc_offset_hours=self.rec_manual_utc_offset_hours,
            manual_dst_rule=DSTRule(self.rec_manual_dst_rule),
        )

    def display_tz(self) -> TimezoneSettings:
        return TimezoneSettings(
            mode=TZMode(self.disp_tz_mode),
            iana_name=self.disp_iana_name,
            manual_utc_offset_hours=self.disp_manual_utc_offset_hours,
            manual_dst_rule=DSTRule(self.disp_manual_dst_rule),
        )

    def set_recording_tz(self, tz: TimezoneSettings):
        self.rec_tz_mode = tz.mode.value
        self.rec_iana_name = tz.iana_name
        self.rec_manual_utc_offset_hours = tz.manual_utc_offset_hours
        self.rec_manual_dst_rule = tz.manual_dst_rule.value

    def set_display_tz(self, tz: TimezoneSettings):
        self.disp_tz_mode = tz.mode.value
        self.disp_iana_name = tz.iana_name
        self.disp_manual_utc_offset_hours = tz.manual_utc_offset_hours
        self.disp_manual_dst_rule = tz.manual_dst_rule.value

    @classmethod
    def load(cls, path: Path = SETTINGS_PATH) -> "AppSettings":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
        except (json.JSONDecodeError, TypeError):
            return cls()

    def save(self, path: Path = SETTINGS_PATH):
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
