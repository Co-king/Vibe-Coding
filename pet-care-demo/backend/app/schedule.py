from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WorkingHours

LOCAL = ZoneInfo("Asia/Hong_Kong")


async def bounds(session: AsyncSession, day: date) -> tuple[datetime, datetime] | None:
    hours = await session.get(WorkingHours, day.weekday())
    if hours is None:
        return None
    return datetime.combine(day, hours.opens_at, LOCAL), datetime.combine(
        day, hours.closes_at, LOCAL
    )


def utc_naive(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(tzinfo=None)


async def free_windows(
    session: AsyncSession,
    hours: tuple[datetime, datetime] | None,
    exclude_id: int | None = None,
    pet_id: int | None = None,
) -> list[tuple[datetime, datetime]]:
    if hours is None:
        return []
    opening, closing = hours
    cursor = max(opening, datetime.now(LOCAL))
    if cursor >= closing:
        return []
    rows = await session.execute(
        text("""
        SELECT a.appointment_time,
               TIMESTAMPADD(MINUTE, s.duration_minutes, a.appointment_time)
        FROM appointments a JOIN services s ON s.id = a.service_id
        WHERE (:exclude_id IS NULL OR a.id <> :exclude_id)
          AND (:pet_id IS NULL OR a.pet_id = :pet_id)
          AND a.status <> 'cancelled' AND a.appointment_time < :closing
          AND TIMESTAMPADD(MINUTE, s.duration_minutes, a.appointment_time) > :opening
        ORDER BY a.appointment_time
    """),
        {"exclude_id": exclude_id, "pet_id": pet_id,
         "opening": utc_naive(opening), "closing": utc_naive(closing)},
    )
    windows = []
    for start_at, end_at in rows:
        start = start_at.replace(tzinfo=UTC).astimezone(LOCAL)
        end = end_at.replace(tzinfo=UTC).astimezone(LOCAL)
        if cursor < start:
            windows.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < closing:
        windows.append((cursor, closing))
    return windows
