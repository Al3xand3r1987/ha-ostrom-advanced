from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .const import LOGGER


def calculate_next_update_time(interval_minutes: int, offset_seconds: int) -> datetime:
    """Calculate the next update time based on interval and offset.

    Args:
        interval_minutes: Polling interval in minutes
        offset_seconds: Seconds after full interval to trigger update (0-59)

    Returns:
        Next update time as datetime
    """
    # Cap offset_seconds to valid range (0-59) to prevent ValueError
    offset_seconds = min(max(0, offset_seconds), 59)

    now = dt_util.now()
    try:
        minutes_past_hour = now.minute

        # Determine the current interval start time with the offset applied
        interval_count = minutes_past_hour // interval_minutes
        interval_start_minute = interval_count * interval_minutes
        interval_start_time = now.replace(
            minute=interval_start_minute, second=offset_seconds, microsecond=0
        )

        if now < interval_start_time:
            next_time = interval_start_time
        else:
            next_minute = interval_start_minute + interval_minutes
            if next_minute >= 60:
                # Handle hour rollover explicitly
                next_hour = now.hour + 1
                if next_hour >= 24:
                    # Handle day rollover: add one day and reset to midnight
                    next_time = now.replace(
                        hour=0, minute=0, second=offset_seconds, microsecond=0
                    ) + timedelta(days=1)
                else:
                    next_time = now.replace(
                        hour=next_hour,
                        minute=0,
                        second=offset_seconds,
                        microsecond=0,
                    )
            else:
                next_time = now.replace(
                    minute=next_minute, second=offset_seconds, microsecond=0
                )

        # Ensure we never schedule in the past (DST edge cases)
        if next_time <= now:
            next_time = next_time + timedelta(minutes=interval_minutes)

        return next_time
    except (ValueError, OverflowError) as err:
        LOGGER.error(
            "Time calculation error (DST transition?): %s, using fallback", err
        )
        return now + timedelta(minutes=interval_minutes, seconds=offset_seconds)


def get_cheapest_3h_block(slots: list[dict[str, Any]]) -> datetime | None:
    """Get start time of cheapest 3-hour block from slots.

    Args:
        slots: List of price slots with 'start' and 'total_price' keys

    Returns:
        Start datetime of cheapest 3-hour block, or None if not enough slots
    """
    return _cheapest_block(slots, 3)


def _windows(slots: list[dict[str, Any]], hours: int):
    """Yield only continuous, equal-duration windows in absolute time."""
    if not slots:
        return
    step = slots[0]['end'].timestamp() - slots[0]['start'].timestamp()
    if step not in (900, 3600):
        return
    size = int(hours * 3600 / step)
    for i in range(len(slots) - size + 1):
        block = slots[i:i + size]
        start = block[0]['start']
        stamp = start.timestamp()
        if all(s['start'].timestamp() == stamp + j * step and
               s['end'].timestamp() == stamp + (j + 1) * step
               for j, s in enumerate(block)):
            yield start, sum(s['total_price'] for s in block) / size


def _cheapest_block(slots, hours):
    return min(_windows(slots, hours), key=lambda x: x[1], default=(None, None))[0]


def hourly_prices(slots: list[dict[str, Any]]) -> dict[float, float]:
    """Mean of each complete clock hour, distinguishing both autumn folds."""
    return {start.timestamp(): price for start, price in _windows(slots, 1)
            if start.minute == 0}


def get_cheapest_4h_block(slots: list[dict[str, Any]]) -> datetime | None:
    """Get start time of cheapest 4-hour block from slots.

    Args:
        slots: List of price slots with 'start' and 'total_price' keys

    Returns:
        Start datetime of cheapest 4-hour block, or None if not enough slots
    """
    return _cheapest_block(slots, 4)
