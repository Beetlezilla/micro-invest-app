from datetime import datetime, timezone


def utcnow() -> datetime:
    """Naive UTC — SQLite round-trips naive datetimes, so we standardise on them."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
