"""Price intervals are elapsed time, not local wall clock labels."""
from datetime import datetime, timedelta, UTC
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed
from custom_components.ostrom_advanced.coordinator import OstromPriceCoordinator
from custom_components.ostrom_advanced.api import OstromApiError
from custom_components.ostrom_advanced.utils import get_cheapest_3h_block, get_cheapest_4h_block, hourly_prices

BERLIN = ZoneInfo("Europe/Berlin")


def rows(day, minutes):
    start = day.astimezone(UTC)
    count = int(((day + timedelta(days=1)).timestamp() - day.timestamp()) / (minutes * 60))
    return [{"date": (start + timedelta(minutes=i * minutes)).isoformat(),
             "total_price": abs(i-18)} for i in range(count)]


@pytest.mark.parametrize("month,day,count", [(1, 1, 96), (3, 29, 92), (10, 25, 100)])
async def test_quarters(hass, month, day, count):
    midnight = datetime(2026, month, day, tzinfo=BERLIN)
    client = AsyncMock()
    client.async_get_spot_prices.return_value = rows(midnight, 15)[::-1]
    coord = OstromPriceCoordinator(hass, client, resolution="QUARTER_HOUR")
    now = datetime(2026, month, day, 2, 15, tzinfo=BERLIN, fold=1) if month == 10 else midnight
    with patch.object(coord, "_schedule_next_update"), patch(
        "homeassistant.util.dt.now", return_value=now
    ), patch("homeassistant.util.dt.start_of_local_day", return_value=midnight):
        data = await coord._async_update_data()
    slots = data["today_slots"]
    assert len(slots) == count
    assert data["current_slot"]["start"].timestamp() == now.timestamp()
    assert all(s["end"].timestamp()-s["start"].timestamp() == 900 for s in slots)
    assert len(hourly_prices(slots)) == count // 4
    assert hourly_prices(slots)[midnight.timestamp()] == 16.5
    assert get_cheapest_3h_block(slots).timestamp() == slots[12]["start"].timestamp()
    assert get_cheapest_4h_block(slots).timestamp() == slots[10]["start"].timestamp()
    assert get_cheapest_3h_block(slots[:6]+slots[7:13]) is None
    assert not data["tomorrow_slots"]
    await coord.async_shutdown()


@pytest.mark.parametrize("status", [400, 429, 502])
async def test_fallback(hass, status):
    midnight = datetime(2026, 1, 1, tzinfo=BERLIN)
    client = AsyncMock()
    client.async_get_spot_prices.side_effect = [OstromApiError("error", status), rows(midnight, 60)]
    coord = OstromPriceCoordinator(hass, client, resolution="QUARTER_HOUR")
    with patch.object(coord, "_schedule_next_update"), patch(
        "homeassistant.util.dt.now", return_value=midnight
    ), patch("homeassistant.util.dt.start_of_local_day", return_value=midnight):
        if status == 400:
            data = await coord._async_update_data()
            assert len(data["today_slots"]) == 24
            assert data["resolution"] == "HOUR"
        else:
            with pytest.raises(UpdateFailed):
                await coord._async_update_data()
            assert client.async_get_spot_prices.await_count == 1
    await coord.async_shutdown()

async def test_separate_feeds(hass):
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    from custom_components.ostrom_advanced.const import DOMAIN, CONF_PRICE_RESOLUTION
    from .test_init import TEST_ENTRY_DATA

    entry = MockConfigEntry(domain=DOMAIN, data=TEST_ENTRY_DATA,
                            options={CONF_PRICE_RESOLUTION: 'QUARTER_HOUR'})
    entry.add_to_hass(hass)
    async def prices(start, end, resolution):
        return rows(dt_util.start_of_local_day(), 15 if resolution == 'QUARTER_HOUR' else 60)
    with patch('custom_components.ostrom_advanced.api.OstromApiClient.async_get_spot_prices', side_effect=prices):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        sensors = hass.states.async_all('sensor')
        assert sorted(len(s.attributes['today_slots']) for s in sensors if 'today_slots' in s.attributes) == [24,96]
        assert await hass.config_entries.async_unload(entry.entry_id)
