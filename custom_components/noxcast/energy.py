"""Solar forecast for the Home Assistant energy dashboard."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from . import archive as fc_archive
from .const import Series


def _wh_hours(series: Series) -> dict[str, float]:
    return {dt_util.utc_from_timestamp(t).isoformat(): round(wh) for t, wh in series.items()}


async def async_get_solar_forecast(hass: HomeAssistant, config_entry_id: str) -> dict[str, dict[str, float]] | None:
    """The day-ahead forecast of the archived days, then the current forecast from today on."""
    entry = hass.config_entries.async_get_entry(config_entry_id)
    if entry is None or not hasattr(entry, "runtime_data") or entry.runtime_data.data is None:
        return None
    coordinator = entry.runtime_data
    today = dt_util.now().date()
    # Home Assistant asks for everything at each view of the dashboard; past days no longer change
    if coordinator.past_wh_hours is None or coordinator.past_wh_hours[0] != today:
        archive = dict(coordinator.forecast_archive)
        past = await hass.async_add_executor_job(lambda: _wh_hours(fc_archive.past_forecast(archive, today)))
        coordinator.past_wh_hours = (today, past)
    return {"wh_hours": {**coordinator.past_wh_hours[1], **_wh_hours(coordinator.data.total)}}
