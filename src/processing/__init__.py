from datetime import UTC, datetime


def utc_dt(ts: int) -> str:
    """Переводит Unix-метку в дату YYYY-MM-DD в UTC для партиционирования."""
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d")
