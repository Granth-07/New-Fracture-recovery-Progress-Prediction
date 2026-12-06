from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "UTC"


def validate_iana_timezone(value: str) -> str:
    """Validate and normalize an IANA timezone identifier (e.g. 'Asia/Kolkata', 'UTC')."""
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 64:
        raise ValueError("Timezone must be a valid IANA identifier (1-64 characters).")
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise ValueError(f"Unknown IANA timezone '{cleaned}'.") from exc
    return cleaned


def resolve_schedule_date(tz_name: str | None, now_utc: datetime | None = None) -> date:
    """Return the calendar date in the specified IANA timezone for a UTC instant."""
    effective_tz = validate_iana_timezone(tz_name or DEFAULT_TIMEZONE)
    instant = now_utc or datetime.now(UTC)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    else:
        instant = instant.astimezone(UTC)
    return instant.astimezone(ZoneInfo(effective_tz)).date()
