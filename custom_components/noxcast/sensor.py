"""Forecast and diagnostic sensors for the total and for each PV array."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import battery as bt
from . import load as lf
from . import sites
from .const import ATTR_SCHEMA_VERSION, CONF_PLAN_ENTITY, DOMAIN, MAX_FORECAST_DAYS, TOTAL, Series
from .coordinator import NoxcastConfigEntry, NoxcastCoordinator
from .shade import STEP_MIN, day_profile, shade_periods, shaded_minutes, unknown_periods


def _day_bounds(offset: int) -> tuple[float, float]:
    start = dt_util.start_of_local_day() + timedelta(days=offset)
    return start.timestamp(), (start + timedelta(days=1)).timestamp()


MIN_DAY_HOURS = 20          # a day total needs (almost) all hours; partial days would look like bad weather


def day_energy(hours: Series, offset: int) -> float | None:
    a, b = _day_bounds(offset)
    day = [wh for t, wh in hours.items() if a <= t < b]
    return round(sum(day) / 1000, 3) if len(day) >= MIN_DAY_HOURS else None


def remaining_today(hours: Series) -> float:
    now = dt_util.utcnow().timestamp()
    _, end = _day_bounds(0)
    total = 0.0
    for t, wh in hours.items():
        if t + 3600 <= now or t >= end:
            continue
        total += wh * min(1.0, (t + 3600 - now) / 3600) if t < now else wh
    return round(total / 1000, 3)


def hourly_attribute(hours: Series, offset: int) -> dict[str, float]:
    a, b = _day_bounds(offset)
    return {dt_util.as_local(dt_util.utc_from_timestamp(t)).isoformat(): round(wh / 1000, 3)
            for t, wh in hours.items() if a <= t < b}


@dataclass(frozen=True, kw_only=True)
class ForecastDescription(SensorEntityDescription):
    value: Callable[[Series], float | None]
    series: str = "forecast"            # forecast (latest), day_ahead (made the day before), expected (actual + corrected)
    day_offset: int | None = None       # day of the hourly attribute


FORECASTS = (
    ForecastDescription(key="energy_today", translation_key="energy_today", value=lambda h: day_energy(h, 0),
                        series="day_ahead", day_offset=0),
    ForecastDescription(key="energy_expected_today", translation_key="energy_expected_today",
                        value=lambda h: day_energy(h, 0), series="expected", day_offset=0),
    ForecastDescription(key="energy_tomorrow", translation_key="energy_tomorrow", value=lambda h: day_energy(h, 1), day_offset=1),
    ForecastDescription(key="energy_day_after", translation_key="energy_day_after", value=lambda h: day_energy(h, 2), day_offset=2),
    ForecastDescription(key="energy_expected_remaining_today", translation_key="energy_expected_remaining_today", value=remaining_today,
                        series="expected", day_offset=0),
)
# the rest of the forecast horizon (forecast_days, up to 7 with today): created per configured day, off by default,
# without P10 / P90, since the band is learned from day-ahead forecasts only
LATER_DAYS = tuple(
    ForecastDescription(key=f"energy_day_{n}", translation_key=f"energy_day_{n}", value=lambda h, n=n: day_energy(h, n),
                        day_offset=n, entity_registry_enabled_default=False)
    for n in range(3, MAX_FORECAST_DAYS))


async def async_setup_entry(hass: HomeAssistant, entry: NoxcastConfigEntry,
                            async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    # 0.1.0 named the rest of the expectation "energy_remaining_today"; its entities would stay behind as orphans
    registry = er.async_get(hass)
    for old in er.async_entries_for_config_entry(registry, entry.entry_id):
        if old.domain == "sensor" and old.unique_id.endswith("_energy_remaining_today"):
            registry.async_remove(old.entity_id)
    forecasts = FORECASTS + tuple(d for d in LATER_DAYS if d.day_offset < coordinator.forecast_days)
    total_device = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=sites.device_name(entry), manufacturer="Noxcast",
                              entry_type=DeviceEntryType.SERVICE)
    async_add_entities([ForecastSensor(coordinator, d, TOTAL, total_device) for d in forecasts]
                       + [LastLearningSensor(coordinator, total_device), ForecastErrorSensor(coordinator, total_device)])
    if coordinator.load_known:
        async_add_entities([LoadSensor(coordinator, total_device, 0), LoadSensor(coordinator, total_device, 1)])
        if coordinator.batteries:
            async_add_entities([BatterySensor(coordinator, total_device, d) for d in BATTERY_SENSORS])
            if any(d.get(CONF_PLAN_ENTITY) for d in coordinator.batteries.values()):
                async_add_entities([BatterySensor(coordinator, total_device, d) for d in PLAN_SENSORS])
        else:
            async_add_entities([SurplusSensor(coordinator, total_device, BATTERY_SENSORS[0])])
        flexible = [(sid, c.name) for sid, c in coordinator.consumers.items() if c.timing == "flexible"]
        async_add_entities([PlanSensor(coordinator, total_device, sid, name) for sid, name in flexible]
                           + [WindowSensor(coordinator, total_device, sid, name, day)
                              for sid, name in flexible for day in ("today", "tomorrow")])

    for sub_id, arr in coordinator.arrays.items():
        device = DeviceInfo(identifiers={(DOMAIN, sub_id)}, name=sites.device_name(entry, arr.name), manufacturer="Noxcast",
                            entry_type=DeviceEntryType.SERVICE)
        async_add_entities(
            [ForecastSensor(coordinator, d, sub_id, device) for d in forecasts]
            + [LearnedSensor(coordinator, sub_id, device, "efficiency", lambda la: round(la.efficiency * 100, 1)),
               LearnedSensor(coordinator, sub_id, device, "shading_coverage", lambda la: round(la.coverage * 100, 1)),
               LearnedSensor(coordinator, sub_id, device, "temp_coeff", lambda la: round(la.temp_coeff * 100, 3), "%/K"),
               LearnedSensor(coordinator, sub_id, device, "agreement", lambda la: la.agreement, None),
               ShadeTodaySensor(coordinator, sub_id, device)],
            config_subentry_id=coordinator.homes.get(sub_id, sub_id))


class NoxcastEntity(CoordinatorEntity[NoxcastCoordinator]):
    _attr_has_entity_name = True
    _unrecorded_attributes = frozenset({"hourly", "quarter_hourly", "hourly_p10", "hourly_p90", "grid_hourly",
                                        "fed_in_hourly", "backtest", "levels", "grid_charge_hourly"})  # keep the recorder database small

    def __init__(self, coordinator: NoxcastCoordinator, unique_id: str, device: DeviceInfo) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = unique_id
        self._attr_device_info = device


class ForecastSensor(NoxcastEntity, SensorEntity):
    """Forecast energy for a day; hourly values as attribute with a versioned schema."""

    entity_description: ForecastDescription
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, description: ForecastDescription, sub_id: str | None, device: DeviceInfo) -> None:
        owner = sub_id or coordinator.config_entry.entry_id
        super().__init__(coordinator, f"{owner}_{description.key}", device)
        self.entity_description = description
        self._sub_id = sub_id

    @property
    def available(self) -> bool:
        # a single failed weather update must not blank the forecast
        return self.coordinator.forecast_available

    def _hours(self) -> Series:
        data = self.coordinator.data
        if data is None:
            return {}
        return getattr(data, self.entity_description.series).get(self._sub_id, {})

    @property
    def native_value(self) -> float | None:
        return self.entity_description.value(self._hours())

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.day_offset is None:
            return None
        data = self.coordinator.data
        quarters = data.quarters.get(self.entity_description.series, {}).get(self._sub_id, {}) if data else {}
        attrs = {"schema_version": ATTR_SCHEMA_VERSION,
                 "hourly": hourly_attribute(self._hours(), self.entity_description.day_offset),
                 "quarter_hourly": hourly_attribute(quarters, self.entity_description.day_offset)}
        if self.entity_description.series == "day_ahead" and data is not None:
            fixed = data.fixed_at(self._sub_id)
            attrs["fixed_at"] = fixed.isoformat() if fixed else None
        if self.entity_description.series == "expected" and data is not None and self._sub_id is not TOTAL:
            attrs["correction"] = data.correction.get(self._sub_id)
        # a fixed power limit: what the cap takes off this value (Wh), and the array's own limit (none where it
        # only shares one with other arrays)
        uncapped = data.uncapped.get(self.entity_description.series, {}).get(self._sub_id) if data is not None else None
        if uncapped is not None and (self._sub_id is TOTAL or self._sub_id in data.capped):
            if self._sub_id is not TOTAL:
                attrs["limit_w"] = data.limits.get(self._sub_id)
            above = (self.entity_description.value(uncapped) or 0.0) - (self.native_value or 0.0)
            attrs["limited_wh"] = round(max(above, 0.0) * 1000)
        # P10 / P90 for the total, learned from the forecast archive (band.py)
        band = data.band if data is not None and self._sub_id is TOTAL else None
        if band:
            key = self.entity_description.key
            value = band["rest"] if key == "energy_expected_remaining_today" else band["days"].get(
                {"energy_expected_today": 0, "energy_tomorrow": 1, "energy_day_after": 2}.get(key, -1))
            if value:
                attrs["p10"], attrs["p90"] = value
                # the same per hour, from the running hour on; each hour is its own quantile, so they do not add up
                # to the day's p10 / p90 (a weak day is not weak in every hour at once)
                hours = band.get("hours") or {}
                offset = self.entity_description.day_offset
                attrs["hourly_p10"] = hourly_attribute({t: v[0] for t, v in hours.items()}, offset)
                attrs["hourly_p90"] = hourly_attribute({t: v[1] for t, v in hours.items()}, offset)
        return attrs


class LearnedSensor(NoxcastEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def available(self) -> bool:
        return True                                       # learned state does not depend on the weather source

    def __init__(self, coordinator, sub_id: str, device: DeviceInfo, key: str, value: Callable,
                 unit: str | None = PERCENTAGE) -> None:
        super().__init__(coordinator, f"{sub_id}_{key}", device)
        self._attr_native_unit_of_measurement = unit
        self._attr_translation_key = key
        self._sub_id = sub_id
        self._value = value

    @property
    def native_value(self) -> float | None:
        learned = self.coordinator.learned.get(self._sub_id)
        return self._value(learned) if learned else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        learned = self.coordinator.learned.get(self._sub_id)
        if not learned:
            return None
        first = dt_util.utc_from_timestamp(learned.first_sample).isoformat() if learned.first_sample else None
        return {"samples": learned.samples, "first_sample": first, "shading_cells": len(learned.cells),
                "temperature_learned": learned.temp_learned,
                "temperature_source": learned.temp_source, "clear_filter": learned.clear_filter,
                "steady_filter": learned.steady_filter,
                "direction_factor": [min(learned.direction.values()), max(learned.direction.values())]
                if learned.direction else None,
                "sky_view": learned.sky_view, "sky_view_learned": learned.sky_view_learned,
                "reflection_max": max(learned.reflection.values()) if learned.reflection else None}


class ShadeTodaySensor(NoxcastEntity, SensorEntity):
    """Shaded minutes on today's sun path; shaded and not yet learned periods as attributes."""

    _attr_translation_key = "shade_today"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_icon = "mdi:weather-sunny-off"

    def __init__(self, coordinator, sub_id: str, device: DeviceInfo) -> None:
        super().__init__(coordinator, f"{sub_id}_shade_today", device)
        self._sub_id = sub_id
        self._key: tuple | None = None
        self._steps: list = []

    @property
    def available(self) -> bool:
        return True

    def _profile(self) -> list:
        learned = self.coordinator.learned.get(self._sub_id)
        day_start = dt_util.start_of_local_day().timestamp()
        key = (learned.learned_at if learned else None, day_start)
        if key != self._key:
            arr = self.coordinator.arrays[self._sub_id]
            self._steps = day_profile(self.coordinator.site, arr.geometry, learned, day_start)
            self._key = key
        return self._steps

    @property
    def native_value(self) -> int:
        return shaded_minutes(self._profile())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        def iso(ts: float) -> str:
            return dt_util.as_local(dt_util.utc_from_timestamp(ts)).isoformat()
        steps = self._profile()
        return {"schema_version": ATTR_SCHEMA_VERSION, "step_minutes": STEP_MIN,
                "periods": [{"start": iso(p["start"]), "end": iso(p["end"]),
                             "min_transmission": p["min_transmission"]} for p in shade_periods(steps)],
                "not_learned": [{"start": iso(p["start"]), "end": iso(p["end"])} for p in unknown_periods(steps)]}


class LastLearningSensor(NoxcastEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "last_learning"

    def __init__(self, coordinator, device: DeviceInfo) -> None:
        super().__init__(coordinator, f"{coordinator.config_entry.entry_id}_last_learning", device)

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.last_learning

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"last_error": self.coordinator.last_learning_error,
                "archive_errors": self.coordinator.archive_errors,
                "excluded_periods": len(self.coordinator.exclusions)}


class ForecastErrorSensor(NoxcastEntity, SensorEntity):
    """Day-ahead daily energy error over the last days, from the forecast archive."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1
    _attr_translation_key = "forecast_error"

    def __init__(self, coordinator, device: DeviceInfo) -> None:
        super().__init__(coordinator, f"{coordinator.config_entry.entry_id}_forecast_error", device)

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> float | None:
        report = self.coordinator.forecast_error
        return report["error"] if report else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        # computed in the executor (coordinator._async_forecast_error), never on the event loop
        report = self.coordinator.forecast_error or {"days": 0, "per_array": {}, "comparison": {}}
        return {"days": report["days"], "archived_days": len(self.coordinator.forecast_archive),
                "per_array": report["per_array"], "comparison": report["comparison"]}


class LoadSensor(NoxcastEntity, SensorEntity):
    """House load forecast: rest of today (offset 0) or tomorrow (offset 1), with its parts as attributes."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:home-lightning-bolt-outline"

    def __init__(self, coordinator, device: DeviceInfo, offset: int) -> None:
        key = "load_remaining_today" if offset == 0 else "load_tomorrow"
        super().__init__(coordinator, f"{coordinator.config_entry.entry_id}_{key}", device)
        self._attr_translation_key = key
        self._offset = offset

    def _forecast(self) -> lf.LoadForecast | None:
        data = self.coordinator.data
        return data.load if data is not None else None

    @property
    def available(self) -> bool:
        return self.coordinator.forecast_available and self._forecast() is not None

    @property
    def native_value(self) -> float | None:
        fc = self._forecast()
        if fc is None:
            return None
        a, b = _day_bounds(self._offset)
        if self._offset == 0:
            return round(lf.remaining(fc.hours, dt_util.utcnow().timestamp(), b) / 1000, 3)
        hours = [wh for t, wh in fc.hours.items() if a <= t < b]
        return round(sum(hours) / 1000, 3) if len(hours) >= MIN_DAY_HOURS else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fc = self._forecast()
        if fc is None:
            return None
        a, b = _day_bounds(self._offset)
        now = dt_util.utcnow().timestamp()

        def day_sum(series: Series) -> float:
            if self._offset == 0:                  # as the value: the running hour with what is left of it
                return round(lf.remaining(series, now, b) / 1000, 3)
            return round(sum(wh for t, wh in series.items() if a <= t < b) / 1000, 3)

        names = {sid: c.name for sid, c in self.coordinator.consumers.items()}
        profile = self.coordinator.load_profile
        return {
            "schema_version": ATTR_SCHEMA_VERSION,
            "hourly": hourly_attribute(fc.hours, self._offset),
            "base": day_sum(fc.base),
            "consumers": {names.get(sid, sid): day_sum(series) for sid, series in fc.consumers.items()},
            "correction": fc.k if self._offset == 0 else None,
            "sustained_w": fc.sustained if self._offset == 0 else None,
            "sustained_since": _iso(fc.sustained_since) if self._offset == 0 else None,
            "profile_days": profile.days if profile else 0,
            "fixed_w": self.coordinator.base_load,     # the entered base load, when no house load is measured
            "backtest": self.coordinator.load_backtest,
        }



def _iso(ts: float | None) -> str | None:
    return dt_util.as_local(dt_util.utc_from_timestamp(ts)).isoformat() if ts is not None else None


def _systems(b: dict, key: str, fmt) -> dict:
    """With several independent systems: {"systems": {name: value}}, the whole value is the earliest (or average)."""
    figures = bt.system_figures(b, b.get("system_names") or {})
    return {"systems": {f["name"]: fmt(f[key]) if f[key] is not None else None for f in figures}} if figures else {}


def _today(b: dict, key: str) -> float:
    """Sum of an hourly simulation value over the rest of today, in kWh."""
    return round(sum(h[key] for t, h in b["sim"].hours.items() if t < b["day_end"] and h[key] > 0) / 1000, 3)


def _lowest(b: dict) -> tuple[float, float] | None:
    """(time, level 0..1) of the lowest state of charge in the 48-hour outlook; the first one if it repeats."""
    sim = b.get("ahead")
    return min(sim.points, key=lambda p: p[1]) if sim and sim.points else None


def _ahead(b: dict) -> dict:
    """The 48-hour outlook: lowest level and when, its end, and the level at every full hour in %."""
    sim, low = b.get("ahead"), _lowest(b)
    if not sim or low is None:
        return {}
    return {"lowest_at": _iso(low[0]), "until": _iso(sim.points[-1][0]),
            "hourly": {_iso(t): round(s * 100, 1) for t, s in sim.points[1:] if t % 3600 == 0},
            # per hour start in kWh, the running hour from now on: what the grid supplies, and what goes into it
            "grid_hourly": {_iso(t): round(h["grid"] / 1000, 3) for t, h in sim.hours.items()},
            "fed_in_hourly": {_iso(t): round(h["fed_in"] / 1000, 3) for t, h in sim.hours.items()}}


def _missing_soc(b: dict) -> float:
    """Percent points of state of charge that would cover the grid energy until the charge start: what the
    battery delivers from one point of its capacity, after losses. More than the battery holds shows as more than
    100; a discharge power limit can leave grid energy that no charge covers."""
    st = b["storage"]
    per_point = st.capacity_wh / 100 * (max(0.01, min(1.0, st.efficiency)) ** 0.5)
    return round(b["sim"].grid_wh / per_point, 1) if per_point > 0 else 0.0


def _planned(b: dict) -> dict:
    """The 48-hour outlook with plan: without a plan that can be read it is the one without (the plan is left out)."""
    return b.get("plan") or {"sim": b["sim"], "ahead": b.get("ahead"), "windows": []}


def _plan_attrs(b: dict) -> dict:
    """What every sensor with plan says about the plan: its state and the windows it counts with."""
    return {"plan_state": (b.get("plan_status") or {}).get("state", "ok"),
            "windows": [{**bt.window_dict(w), "start": _iso(w.start), "end": _iso(w.end)} for w in _planned(b)["windows"]]}


def _planned_lowest(b: dict) -> tuple[float, float] | None:
    sim = _planned(b).get("ahead")
    return min(sim.points, key=lambda p: p[1]) if sim and sim.points else None


def _planned_ahead(b: dict) -> dict:
    """The outlook with plan: lowest level and when, the level per quarter hour in %, grid charging per hour (kWh)."""
    sim, low = _planned(b).get("ahead"), _planned_lowest(b)
    if not sim or low is None:
        return _plan_attrs(b)
    return {"lowest_at": _iso(low[0]), "until": _iso(sim.points[-1][0]), **_plan_attrs(b),
            "levels": {_iso(t): round(f * 100, 1) for t, f in sim.points},
            "grid_charge_hourly": {_iso(t): round(h.get("grid_charge", 0.0) / 1000, 3) for t, h in sim.hours.items()}}


def _planned_charges(b: dict) -> dict:
    """Per charge window: what it charges from the grid and the level at its end, to check its length against."""
    sim = _planned(b).get("ahead")
    charges = bt.window_charges(sim, [w for w in _planned(b)["windows"] if w.mode == bt.CHARGE]) if sim else []
    return {**_plan_attrs(b),
            "charges": [{"start": _iso(w.start), "end": _iso(w.end), "grid_kwh": round(wh / 1000, 3),
                         "soc_end": round(f * 100, 1) if f is not None else None} for w, wh, f in charges]}


@dataclass(frozen=True, kw_only=True)
class BatteryDescription(SensorEntityDescription):
    value: Callable[[dict], Any]
    attrs: Callable[[dict], dict] = lambda b: {}


BATTERY_SENSORS = (
    BatteryDescription(key="surplus_today", translation_key="surplus_today", device_class=SensorDeviceClass.ENERGY,
                       native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, icon="mdi:solar-power",
                       value=lambda b: _today(b, "surplus"),
                       attrs=lambda b: {"to_battery": _today(b, "battery"), "lost": _today(b, "lost"),
                                        "fed_in": _today(b, "fed_in"), "curtailed": _today(b, "curtailed")}),
    BatteryDescription(key="surplus_lost_today", translation_key="surplus_lost_today", device_class=SensorDeviceClass.ENERGY,
                       native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, icon="mdi:transmission-tower-import",
                       value=lambda b: _today(b, "lost"),
                       attrs=lambda b: {"from": _iso(b["sim"].lost_from) if b["sim"].lost_from and b["sim"].lost_from < b["day_end"] else None,
                                        **({"p10_pv": b["band"]["lost_today"][0], "p90_pv": b["band"]["lost_today"][1]} if b.get("band") else {}),
                                        # what of it goes into the grid and what is curtailed (feed-in rule, output caps)
                                        "fed_in": _today(b, "fed_in"), "curtailed": _today(b, "curtailed")}),
    BatteryDescription(key="battery_full_at", translation_key="battery_full_at", device_class=SensorDeviceClass.TIMESTAMP,
                       icon="mdi:battery-charging-100",
                       value=lambda b: dt_util.utc_from_timestamp(b["sim"].full_at) if b["sim"].full_at else None,
                       attrs=lambda b: ({"p10_pv": _iso(b["band"]["full_at"][0]), "p90_pv": _iso(b["band"]["full_at"][1])} if b.get("band") else {})
                       | _systems(b, "full", _iso)),
    BatteryDescription(key="battery_max_soc", translation_key="battery_max_soc", native_unit_of_measurement=PERCENTAGE,
                       icon="mdi:battery-arrow-up",
                       value=lambda b: round(b["sim"].max_soc * 100),
                       attrs=lambda b: {"at": _iso(b["sim"].max_soc_at)} | _systems(b, "max_soc", lambda v: round(v * 100))),
    BatteryDescription(key="battery_empty_at", translation_key="battery_empty_at", device_class=SensorDeviceClass.TIMESTAMP,
                       icon="mdi:battery-alert-variant-outline",
                       value=lambda b: dt_util.utc_from_timestamp(b["sim"].empty_at) if b["sim"].empty_at else None,
                       attrs=lambda b: _systems(b, "empty", _iso)),
    BatteryDescription(key="battery_soc_at_charge_start", translation_key="battery_soc_at_charge_start",
                       native_unit_of_measurement=PERCENTAGE, icon="mdi:battery-clock",
                       value=lambda b: round((b["sim"].soc_at(b["charge_start"]) or 0) * 100),
                       attrs=lambda b: {"charge_start": _iso(b["charge_start"]), "grid": round(b["sim"].grid_wh / 1000, 3)}),
    BatteryDescription(key="grid_until_charge_start", translation_key="grid_until_charge_start",
                       device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                       icon="mdi:transmission-tower-import",
                       value=lambda b: round(b["sim"].grid_wh / 1000, 3),
                       attrs=lambda b: {"charge_start": _iso(b["charge_start"]), "missing_soc": _missing_soc(b)}),
    BatteryDescription(key="battery_lowest_soc_48h", translation_key="battery_lowest_soc_48h",
                       native_unit_of_measurement=PERCENTAGE, icon="mdi:battery-clock-outline",
                       value=lambda b: round(low[1] * 100) if (low := _lowest(b)) else None,
                       attrs=_ahead),
)

# with a plan (battery.Window): the same outlook with the user's grid charging and discharge pauses; the sensors
# above stay without it, so an automation that decides on them does not see its own decision
PLAN_SENSORS = (
    BatteryDescription(key="battery_lowest_soc_48h_plan", translation_key="battery_lowest_soc_48h_plan",
                       native_unit_of_measurement=PERCENTAGE, icon="mdi:battery-clock-outline",
                       value=lambda b: round(low[1] * 100) if (low := _planned_lowest(b)) else None,
                       attrs=_planned_ahead),
    BatteryDescription(key="battery_grid_charge_48h_plan", translation_key="battery_grid_charge_48h_plan",
                       device_class=SensorDeviceClass.ENERGY, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
                       icon="mdi:battery-charging-high",
                       value=lambda b: round(sim.grid_charge_wh / 1000, 3) if (sim := _planned(b).get("ahead")) else None,
                       attrs=_planned_charges),
    BatteryDescription(key="battery_empty_at_plan", translation_key="battery_empty_at_plan",
                       device_class=SensorDeviceClass.TIMESTAMP, icon="mdi:battery-alert-variant-outline",
                       value=lambda b: dt_util.utc_from_timestamp(sim.empty_at)
                       if (sim := _planned(b).get("ahead")) and sim.empty_at else None,
                       attrs=lambda b: {**_plan_attrs(b), "without_plan": _iso(b["ahead"].empty_at) if b.get("ahead") else None}),
)


class BatterySensor(NoxcastEntity, SensorEntity):
    """Battery simulation until tomorrow's charge start: surplus, loss, full and empty times."""

    entity_description: BatteryDescription

    def __init__(self, coordinator, device: DeviceInfo, description: BatteryDescription) -> None:
        super().__init__(coordinator, f"{coordinator.config_entry.entry_id}_{description.key}", device)
        self.entity_description = description

    def _b(self) -> dict | None:
        data = self.coordinator.data
        return data.battery if data is not None else None

    @property
    def available(self) -> bool:
        return self.coordinator.forecast_available and self._b() is not None

    @property
    def native_value(self):
        b = self._b()
        return self.entity_description.value(b) if b else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        b = self._b()
        if not b:
            return None
        s = b["storage"]
        return {"schema_version": ATTR_SCHEMA_VERSION, **self.entity_description.attrs(b),
                "capacity": round(s.capacity_wh / 1000, 2), "limits": [round(s.min_soc * 100, 1), round(s.max_soc * 100, 1)]}


class SurplusSensor(BatterySensor):
    """Surplus rest of today without batteries: the same entity and attributes, with nothing going into a battery."""

    def _b(self) -> dict | None:
        data = self.coordinator.data
        return data.surplus if data is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        b = self._b()
        return {"schema_version": ATTR_SCHEMA_VERSION, **self.entity_description.attrs(b)} if b else None


class PlanSensor(NoxcastEntity, SensorEntity):
    """PV share of a flexible consumer if started now; the best windows today and tomorrow as attributes."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:washing-machine"
    _attr_translation_key = "flex_pv_share_now"

    def __init__(self, coordinator, device: DeviceInfo, sid: str, name: str) -> None:
        super().__init__(coordinator, f"{sid}_pv_share_now", device)
        self._sid = sid
        self._attr_translation_placeholders = {"name": name}

    def _p(self) -> dict | None:
        data = self.coordinator.data
        return data.plan.get(self._sid) if data is not None else None

    @property
    def available(self) -> bool:
        return self.coordinator.forecast_available and self._p() is not None

    @property
    def native_value(self) -> int | None:
        p = self._p()
        return round(p["now"].pv_share * 100) if p else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        p = self._p()
        if not p:
            return None

        def window(w) -> dict | None:
            return None if w is None else {"start": _iso(w.start), "end": _iso(w.end), "pv_share": round(w.pv_share * 100),
                                           "lost_share": round(w.lost_share * 100)}

        run = p["run"]
        return {"schema_version": ATTR_SCHEMA_VERSION, "lost_share_now": round(p["now"].lost_share * 100),
                "best_today": window(p["today"]), "best_tomorrow": window(p["tomorrow"]),
                "run_power_w": run.power_w, "run_minutes": run.minutes,
                "run_learned": not (self.coordinator.consumers[self._sid].run_power and self.coordinator.consumers[self._sid].run_minutes)}


class WindowSensor(NoxcastEntity, SensorEntity):
    """Start of a flexible consumer's best window today or tomorrow, for automations; unknown if no run fits
    or none gets plan.MIN_SHARE from surplus."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-start"

    def __init__(self, coordinator, device: DeviceInfo, sid: str, name: str, day: str) -> None:
        super().__init__(coordinator, f"{sid}_best_{day}", device)
        self._sid, self._day = sid, day
        self._attr_translation_key = f"flex_best_{day}"
        self._attr_translation_placeholders = {"name": name}

    def _w(self):
        data = self.coordinator.data
        p = data.plan.get(self._sid) if data is not None else None
        return p, (p[self._day] if p else None)

    @property
    def available(self) -> bool:
        return self.coordinator.forecast_available and self._w()[0] is not None

    @property
    def native_value(self) -> datetime | None:
        _, w = self._w()
        return dt_util.utc_from_timestamp(w.start) if w else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        _, w = self._w()
        if w is None:
            return None
        return {"schema_version": ATTR_SCHEMA_VERSION, "end": _iso(w.end), "pv_share": round(w.pv_share * 100),
                "lost_share": round(w.lost_share * 100)}
