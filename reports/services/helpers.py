from datetime import date, datetime, time
from typing import Optional, Tuple, Union
from django.utils import timezone


def parse_date_filter(val: Optional[Union[date, datetime, str]]) -> Optional[date]:
    """Parse string or date into date object."""
    if not val:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, str):
        val = val.strip()
        if not val:
            return None
        try:
            return date.fromisoformat(val)
        except ValueError:
            return None
    return None


def get_datetime_range(
    date_from: Optional[Union[date, str]],
    date_to: Optional[Union[date, str]]
) -> Tuple[Optional[datetime], Optional[datetime]]:
    """
    Convert date boundaries to timezone-aware start and end datetimes
    covering the entire days (00:00:00 to 23:59:59.999999).
    """
    df = parse_date_filter(date_from)
    dt = parse_date_filter(date_to)

    start_dt = None
    if df is not None:
        naive_start = datetime.combine(df, time.min)
        start_dt = timezone.make_aware(naive_start) if timezone.is_naive(naive_start) else naive_start

    end_dt = None
    if dt is not None:
        naive_end = datetime.combine(dt, time.max)
        end_dt = timezone.make_aware(naive_end) if timezone.is_naive(naive_end) else naive_end

    return start_dt, end_dt
