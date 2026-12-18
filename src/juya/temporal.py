"""Conservative three-time cutoffs; dates retain precision, never masquerade as instants."""

from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

SHANGHAI = timezone(timedelta(hours=8))


def before_cutoff(bound: datetime, endpoint: datetime, *, exclusive: bool, date_bound: bool = False) -> bool:
    """A day upper bound may equal day-end; an exact next-midnight instant may not."""
    return bound < endpoint or (bound == endpoint and (not exclusive or date_bound))


def cutoff(value: str) -> datetime:
    if len(value) == 10:
        return datetime.combine(date.fromisoformat(value) + timedelta(days=1), datetime.min.time(), SHANGHAI)
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Timestamp requires explicit timezone")
    return result.astimezone(UTC)


def time_bound(value: dict[str, Any]) -> datetime | None:
    if not value.get("basis"):
        raise ValueError("Time needs an explicit provenance basis")
    precision = value.get("precision")
    if precision == "unknown":
        if value.get("value") or value.get("upper"):
            raise ValueError("Unknown time cannot carry a fabricated value")
        return None
    if precision not in {"day", "instant", "range", "upper_bound"}:
        raise ValueError("Unsupported time precision")
    text = value["value"]
    if precision == "day" and len(text) != 10:
        raise ValueError("Day precision requires a calendar date")
    if precision == "instant" and len(text) == 10:
        raise ValueError("Instant precision requires a timezone timestamp")
    lower = cutoff(text)
    if precision == "range":
        upper = cutoff(value["upper"])
        if upper < lower:
            raise ValueError("Reversed time interval")
        return upper
    return lower
