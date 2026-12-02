"""The clock: calendars, operating windows and route deadlines (charter rule B4).

One function, :func:`route_status`, answers whether every deadline on a route
(client cut-off, rail, CLS pay-in, fund dealing) can still be met. Nothing else
in the code computes deadlines.

Fail closed: an unknown date, an unverified window or a missing cut-off makes
the route UNRESOLVED, never REACHABLE.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from permutatio.refdata import DEFAULT_DATA_DIR


class LegStatus(StrEnum):
    REACHABLE = "REACHABLE"
    NOT_REACHABLE = "NOT_REACHABLE"
    UNRESOLVED = "UNRESOLVED"
    DISABLED = "DISABLED"


_PRECEDENCE = [LegStatus.DISABLED, LegStatus.NOT_REACHABLE, LegStatus.UNRESOLVED]


@dataclass(frozen=True)
class Leg:
    """One deadline on a route: a window and the value date it must meet."""

    window_id: str
    value_date: date


@dataclass(frozen=True)
class LegResult:
    window_id: str
    status: LegStatus
    reason: str
    deadline_utc: datetime | None


@dataclass(frozen=True)
class RouteResult:
    status: LegStatus
    legs: tuple[LegResult, ...]
    versions: dict[str, str]


@dataclass(frozen=True)
class Calendar:
    id: str
    version: str
    status: str
    coverage: tuple[date, date] | None
    weekends_closed: bool
    closed: frozenset[date]

    def business_day(self, day: date) -> tuple[LegStatus, str]:
        if self.status == "DISABLED":
            return LegStatus.DISABLED, f"calendar {self.id} is disabled"
        if self.status != "SOURCED":
            return LegStatus.UNRESOLVED, f"calendar {self.id} is not sourced"
        if self.coverage is None or not (self.coverage[0] <= day <= self.coverage[1]):
            return LegStatus.UNRESOLVED, f"{day} is outside calendar {self.id} coverage"
        if self.weekends_closed and day.weekday() >= 5:
            return LegStatus.NOT_REACHABLE, f"{day} is a weekend on {self.id}"
        if day in self.closed:
            return LegStatus.NOT_REACHABLE, f"{day} is a closing day on {self.id}"
        return LegStatus.REACHABLE, "business day"


@dataclass(frozen=True)
class Window:
    id: str
    calendars: tuple[str, ...]
    tz: str
    cutoff: time | None
    always_open: bool
    status: str


class Clock:
    def __init__(self, data_dir: Path = DEFAULT_DATA_DIR) -> None:
        self.calendars: dict[str, Calendar] = {}
        for path in sorted((data_dir / "calendars").glob("*.json")):
            doc: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            cov = doc.get("coverage")
            self.calendars[doc["id"]] = Calendar(
                id=doc["id"],
                version=doc["version"],
                status=doc["status"],
                coverage=(date.fromisoformat(cov["from"]), date.fromisoformat(cov["to"]))
                if cov
                else None,
                weekends_closed=bool(doc["weekends_closed"]),
                closed=frozenset(date.fromisoformat(d["date"]) for d in doc["closed_dates"]),
            )
        windows_doc: dict[str, Any] = json.loads(
            (data_dir / "windows.json").read_text(encoding="utf-8")
        )
        self.windows_version: str = windows_doc["version"]
        self.windows: dict[str, Window] = {
            w["id"]: Window(
                id=w["id"],
                calendars=tuple(w["calendars"]),
                tz=w["tz"],
                cutoff=time.fromisoformat(w["cutoff"]) if w["cutoff"] else None,
                always_open=bool(w["always_open"]),
                status=w["status"],
            )
            for w in windows_doc["windows"]
        }

    def versions(self) -> dict[str, str]:
        out = {f"calendar:{c.id}": c.version for c in self.calendars.values()}
        out["windows"] = self.windows_version
        return out

    def leg_status(self, leg: Leg, now_utc: datetime) -> LegResult:
        if now_utc.tzinfo is None:
            raise ValueError("now_utc must be timezone-aware")
        window = self.windows.get(leg.window_id)
        if window is None:
            return LegResult(leg.window_id, LegStatus.UNRESOLVED, "unknown window", None)
        if window.status == "DISABLED":
            return LegResult(window.id, LegStatus.DISABLED, "window is disabled", None)
        if window.status not in ("SOURCED", "SYNTHETIC", "POLICY"):
            return LegResult(window.id, LegStatus.UNRESOLVED, f"window is {window.status}", None)
        tz = ZoneInfo(window.tz)
        local_today = now_utc.astimezone(tz).date()
        if leg.value_date < local_today:
            return LegResult(window.id, LegStatus.NOT_REACHABLE, "value date has passed", None)
        if window.always_open:
            return LegResult(window.id, LegStatus.REACHABLE, "always open", None)
        for cal_id in window.calendars:
            calendar = self.calendars.get(cal_id)
            if calendar is None:
                return LegResult(
                    window.id, LegStatus.UNRESOLVED, f"unknown calendar {cal_id}", None
                )
            status, reason = calendar.business_day(leg.value_date)
            if status is not LegStatus.REACHABLE:
                return LegResult(window.id, status, reason, None)
        if window.cutoff is None:
            return LegResult(window.id, LegStatus.UNRESOLVED, "no cut-off recorded", None)
        deadline = datetime.combine(leg.value_date, window.cutoff, tzinfo=tz).astimezone(
            ZoneInfo("UTC")
        )
        if now_utc > deadline:
            return LegResult(window.id, LegStatus.NOT_REACHABLE, "cut-off has passed", deadline)
        return LegResult(window.id, LegStatus.REACHABLE, "before cut-off", deadline)

    def route_status(self, legs: list[Leg], now_utc: datetime) -> RouteResult:
        """The single answer to "is this route still reachable" (rule B4)."""
        if not legs:
            raise ValueError("a route needs at least one leg")
        results = tuple(self.leg_status(leg, now_utc) for leg in legs)
        overall = LegStatus.REACHABLE
        for status in _PRECEDENCE:
            if any(r.status is status for r in results):
                overall = status
                break
        return RouteResult(overall, results, self.versions())

    def next_business_day(self, calendar_id: str, day: date) -> date | None:
        """The next open day on a calendar, or None if it cannot be determined."""
        calendar = self.calendars[calendar_id]
        candidate = day
        for _ in range(15):
            candidate += timedelta(days=1)
            status, _reason = calendar.business_day(candidate)
            if status is LegStatus.REACHABLE:
                return candidate
            if status is not LegStatus.NOT_REACHABLE:
                return None
        return None
