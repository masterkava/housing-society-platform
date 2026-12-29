from datetime import date, datetime, timedelta, timezone

# India has one time zone and no daylight saving.
INDIA = timezone(timedelta(hours=5, minutes=30), "Asia/Kolkata")


def india_date(instant: datetime) -> date:
    """The legal and accounting date at that moment (DATABASE_DESIGN.md section 1)."""
    return instant.astimezone(INDIA).date()
