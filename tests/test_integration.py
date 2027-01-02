"""Home Assistant level tests: config flow, array subentry, learning and sensors."""
from __future__ import annotations

import functools
import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.noxcast import async_migrate_entry, diagnostics, energy, model, plan, solar
from custom_components.noxcast.const import DOMAIN, WS_SCHEMA_VERSION
from custom_components.noxcast.sources import SourceError

import snapshot

pytestmark = pytest.mark.usefixtures("recorder_mock", "enable_custom_integrations")

@pytest.fixture(autouse=True)
def _no_satellite_archive():
    """The satellite filter is on by default: without network its archive answers empty, unless a test patches it."""
    with patch("custom_components.noxcast.coordinator.async_archive_irradiance", return_value={}):
        yield


ARRAY = {"name": "Roof", "power_sensors": ["sensor.pv1", "sensor.pv2"], "tilt": 30, "azimuth": 180, "peak_power": 1000}
INVERTER = ({"name": "Inverter", "template": "inverter"}, {})      # a new system: what it is, then its settings


async def system_flow(hass: HomeAssistant, entry, *steps, subentry_id: str | None = None):
    """The system flow: a dict is a form's input, a str the menu item chosen. subentry_id: the system of the top
    level to open (reconfigure); None adds a new one."""
    context = {"source": config_entries.SOURCE_USER} if subentry_id is None else \
        {"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": subentry_id}
    res = await hass.config_entries.subentries.async_init((entry.entry_id, "system"), context=context)
    for step in steps:
        res = await hass.config_entries.subentries.async_configure(
            res["flow_id"], {"next_step_id": step} if isinstance(step, str) else step)
    await hass.async_block_till_done()
    return res


def parts_of(hass: HomeAssistant, entry, kind: str) -> dict:
    """Part id -> data of every part of a kind, wherever it is stored."""
    from custom_components.noxcast import store

    return {pid: dict(p.data) for pid, p in store.parts(hass.config_entries.async_get_entry(entry.entry_id)).items()
            if p.subentry_type == kind}


async def edit_part(hass: HomeAssistant, entry, part: str, *steps):
    """Open a part from the menu of the system it sits in (through its subsystem, if any)."""
    from custom_components.noxcast import store

    e = hass.config_entries.async_get_entry(entry.entry_id)
    parts, home = store.parts(e), store.locations(e)[part]
    system = parts[part].data.get("system")
    path = ([f"open_{system}"] if system and system != home else []) + [f"open_{part}"]
    return await system_flow(hass, entry, *path, *steps, subentry_id=home)


def _clear_hours(site: solar.Site, start: float, hours: int) -> list[model.WeatherHour]:
    out = []
    for h in range(hours):
        t = start + h * 3600
        ghi = 0.0
        for i in range(model.SUBSTEPS):
            sun = solar.sun_position(site, t + (i + 0.5) * 600)
            ghi += solar.clearsky_simplified_solis(sun.elevation, site.pressure, solar.extra_radiation(t))[0] / model.SUBSTEPS
        out.append(model.WeatherHour(t, ghi))
    return out


def _statistics(site: solar.Site, days: int):
    geo = model.ArrayGeometry(30, 180, 1000)
    start = dt_util.start_of_local_day().timestamp() - days * 86400
    series = {}
    for h in range(days * 24):
        t = start + h * 3600
        beam, diff, *_ = model.clearsky_hour(site, geo, t)
        series[t] = 0.5 * geo.peak_w * 0.92 * (beam + diff) / 1000      # two sensors, half each
    return {"sensor.pv1": series, "sensor.pv2": dict(series)}


async def test_setup_learn_and_forecast(hass: HomeAssistant, hass_ws_client) -> None:
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)

    async def fake_stats(_hass, ids, _start, kind, period="hour"):
        return _statistics(site, 30) if kind == "mean" and period == "hour" else {}

    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})

    async def fake_factors(_hass, ids):
        return {i: 1.0 for i in ids}

    models = {"icon_seamless": weather, "ecmwf_ifs": weather}
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, models)), \
         patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors), \
         patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats), \
         patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        # the closing message links the Installation tab, where the systems come next
        assert result["description"] == "installation"
        assert result["description_placeholders"] == {"url": "/noxcast?section=installation"}
        entry = result["result"]
        await hass.async_block_till_done()

        sub = await system_flow(hass, entry, *INVERTER, "add_array", ARRAY)
        assert sub["type"] is FlowResultType.MENU                     # saved, back in the system's menu

        coordinator = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        await coordinator.async_learn()
        await hass.async_block_till_done()
        diag = await diagnostics.async_get_config_entry_diagnostics(hass, coordinator.config_entry)
        sid, learned = next(iter(coordinator.learned.items()))
        last = date.fromisoformat(learned.basis["days"]["day"][-2])         # a calendar day of the nightly summary
        day = await coordinator.async_day(sid, last)
        with patch.object(coordinator, "async_hour_tables") as fetch:       # the next day comes from the kept table
            again = await coordinator.async_day(sid, last - timedelta(days=1))
        fetch.assert_not_called()
        await coordinator.async_add_exclusion(dt_util.now() - timedelta(days=3), dt_util.now() - timedelta(days=2))
        assert coordinator._day_table is None                               # an excluded period drops it

    assert day["rows"] and len(day["rows"]) < 24 and again["rows"] and again["rows"][0][0] < day["rows"][0][0]
    learned = next(iter(coordinator.learned.values()))
    assert abs(learned.efficiency - 0.92) < 0.03
    table = next(iter(diag["arrays"].values()))["hours"]                # every daylight hour with its status
    assert diag["hours_error"] is None and len(table["rows"]) > 100
    assert diag["band"] == coordinator.band and diag["band_coverage"]["min_days"] == 30
    assert {row[1] for row in table["rows"]} >= {"used"}
    dumped = json.dumps(diag)
    assert "latitude" not in dumped and "sensor.pv1" not in dumped     # entity IDs only as aliases
    aliases = next(iter(diag["arrays"].values()))["sensors"]
    assert len(set(aliases)) == 2 and all(a.startswith("sensor.entity_") for a in aliases)
    tomorrow = (dt_util.now().date() + timedelta(days=1)).isoformat()
    assert len(coordinator.forecast_archive[tomorrow]["hours"]) >= 23        # day-ahead forecast archived
    lit = [h for h in coordinator.forecast_archive[tomorrow]["hours"].values() if h["ghi"] > 0]
    assert lit and all(set(h["alt"]) == {"icon_seamless", "ecmwf_ifs"} for h in lit)    # each model on its own
    image = next(s for s in hass.states.async_all("image") if s.entity_id.endswith("shading_map"))
    assert image.state not in ("unknown", "unavailable")

    states = {s.entity_id: s for s in hass.states.async_all("sensor")}
    today = [s for e, s in states.items() if e.endswith("forecast_today")]
    assert today and all(s.state not in ("unknown", "unavailable") for s in today)
    expected = [s for e, s in states.items() if e.endswith("expected_today")]
    assert len(expected) == 2 and all(s.state not in ("unknown", "unavailable") for s in expected)
    assert all("fixed_at" in s.attributes for s in today)
    tomorrow = [s for e, s in states.items() if e.endswith("forecast_tomorrow")]
    assert len(tomorrow) == 2                                # total + array
    assert all(float(s.state) > 1 for s in tomorrow)
    # 23 or 25 hours on the day the clocks change
    day = dt_util.now().date() + timedelta(days=1)
    hours = (dt_util.start_of_local_day(day + timedelta(days=1)).timestamp() - dt_util.start_of_local_day(day).timestamp()) / 3600
    assert all(s.attributes["schema_version"] == 1 and len(s.attributes["hourly"]) == hours for s in tomorrow)
    for s in tomorrow:
        quarters = s.attributes["quarter_hourly"]
        assert len(quarters) == 4 * hours and abs(sum(quarters.values()) - float(s.state)) < 0.01

    client = await hass_ws_client(hass)                      # data for the sidebar panel
    await client.send_json_auto_id({"type": "noxcast/learned"})
    msg = await client.receive_json()
    assert msg["success"]
    arr = msg["result"]["arrays"][0]
    assert arr["name"] == "Roof" and arr["learned"]["efficiency"] > 0.8 and "cells" in arr["learned"]
    assert arr["planes"] == [{"tilt": 30, "azimuth": 180, "peak_w": 1000}]
    assert msg["result"]["sections"] == {"load": False, "battery": False}   # no house load, no battery: tabs hidden
    await client.send_json_auto_id({"type": "noxcast/accuracy"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["entries"][0]["arrays"][0]["name"] == "Roof"
    band = msg["result"]["entries"][0]["band"]                # how often the range held: empty before the first days
    assert band["min_days"] == 30 and band["target"] == [0.1, 0.8, 0.1]
    await client.send_json_auto_id({"type": "noxcast/load"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["entries"] == []          # no house load configured
    await client.send_json_auto_id({"type": "noxcast/diagnostics"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["entries"][0]["sensors"][0]["role"] == "pv"
    assert msg["result"]["version"]                          # the installed version, shown under Diagnostics
    await client.send_json_auto_id({"type": "noxcast/overview"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["version"] and msg["result"]["today"]["t"]
    assert msg["result"]["live"]["remaining"].startswith("sensor.") and msg["result"]["status"]["unavailable"] == []
    assert hass.states.get(msg["result"]["live"]["remaining"]).state not in ("unknown", "unavailable")
    await client.send_json_auto_id({"type": "noxcast/card_config"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["pv"]["groups"][0]["name"] == "Roof"
    assert msg["result"]["pv"]["groups"][0]["entities"] and msg["result"]["batteries"] == []
    assert msg["result"]["export"] is False                  # zero export unless the integration says otherwise
    weather_id = msg["result"]["weather"]                    # the cards show Noxcast's own weather
    assert weather_id and weather_id.startswith("weather.")
    state = hass.states.get(weather_id)
    assert state.state not in ("unknown", "unavailable")
    for kind, n in (("daily", 2), ("hourly", 24)):
        res = await hass.services.async_call("weather", "get_forecasts", {"type": kind}, target={"entity_id": weather_id},
                                             blocking=True, return_response=True)
        assert len(res[weather_id]["forecast"]) >= n
    await client.send_json_auto_id({"type": "noxcast/today"})    # the day card: the day the data was computed for
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["day_start"] == dt_util.start_of_local_day().timestamp()
    assert msg["result"]["arrays"][0]["tomorrow_wh"] > 0
    for offset in (0, 1, -1):                                 # the day view: today, tomorrow, a past day
        await client.send_json_auto_id({"type": "noxcast/day", "offset": offset})
        msg = await client.receive_json()
        assert msg["success"]
        day = msg["result"]["entries"][0]
        assert day["arrays"][0]["name"] == "Roof" and isinstance(day["history"], list)
        assert day["flows"] is None                           # neither house load nor batteries configured
        if offset >= 0:
            steps = day["arrays"][0]["steps"]
            assert steps and all(abs(s["clear"] + s["clouds"] + s["shade"] + s["reflection"] + s["direction"]
                                     + s["heat"] - s["result"]) < 1 for s in steps.values())


async def test_fixed_base_load_without_house_load_sensor(hass: HomeAssistant, hass_ws_client) -> None:
    """A balcony system without a meter for the whole house: the entered base load drives the battery forecast."""
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)

    start = dt_util.start_of_local_day().timestamp() - 30 * 86400
    washer = {start + d * 86400 + h * 3600: 2000.0 if h in (10, 11) and d % 3 == 0 else 0.0   # 2 h runs, every 3rd day
              for d in range(30) for h in range(24)}

    async def fake_stats(_hass, ids, _start, kind, period="hour"):
        return {**_statistics(site, 30), "sensor.washer": washer} if kind == "mean" and period == "hour" else {}

    async def fake_factors(_hass, ids, table=None):
        return {i: 1.0 for i in ids}

    for sensor in ARRAY["power_sensors"] + ["sensor.washer"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    hass.states.async_set("sensor.soc", "40", {"unit_of_measurement": "%"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})), \
         patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors), \
         patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats), \
         patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"base_load_w": 150})
        assert result["type"] is FlowResultType.CREATE_ENTRY and result["result"].data["base_load_w"] == 150
        entry = result["result"]
        await hass.async_block_till_done()
        await system_flow(hass, entry, {"name": "Balcony", "template": "pv_battery"},
                          {"output_limit_w": 800, "charges_from": "own_pv"}, "add_array", ARRAY)
        system = next(iter(parts_of(hass, entry, "system")))
        await system_flow(hass, entry, "add_battery", {"name": "Balcony", "soc_sensor": "sensor.soc", "capacity": 2},
                          subentry_id=system)
        # a flexible consumer with its own sensor and no entered run: its run is learned from that sensor
        res = await hass.config_entries.subentries.async_init((entry.entry_id, "consumer"),
                                                              context={"source": config_entries.SOURCE_USER})
        res = await hass.config_entries.subentries.async_configure(
            res["flow_id"], {"name": "Washer", "power_sensor": "sensor.washer", "timing": "flexible"})
        await hass.config_entries.subentries.async_configure(res["flow_id"], {})
        await hass.async_block_till_done()
        washer_id = next(iter(parts_of(hass, entry, "consumer")))
        coordinator = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert coordinator.house_load is None and coordinator.base_load == 150.0
        await coordinator.async_learn()
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    data = coordinator.data
    assert data.load is not None and set(data.load.base.values()) == {150.0}
    assert data.battery is not None                                  # the battery forecast runs on the fixed load
    states = {s.entity_id: s for s in hass.states.async_all("sensor")}
    tomorrow = next(s for e, s in states.items() if e.endswith("load_tomorrow"))
    assert tomorrow.attributes["fixed_w"] == 150.0 and abs(float(tomorrow.state) - 0.15 * 24) < 0.16   # 23–25 hours
    assert any(e.endswith("battery_full_at") or e.endswith("surplus_today") for e in states)
    run = coordinator.run_profile(washer_id)
    assert run is not None and run.power_w == 2000.0 and run.minutes == 120.0
    assert any(e.endswith("start_now") for e in hass.states.async_entity_ids("binary_sensor"))   # the planner's switch
    stored = coordinator._store_data()
    assert stored["runs"]["runs"] == {washer_id: {"power_w": 2000.0, "minutes": 120.0}} and stored["load"] is None
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "noxcast/learned"})
    msg = await client.receive_json()
    assert msg["result"]["sections"] == {"load": False, "battery": True}    # nothing learned to show in the Load tab


async def test_changed_consumer_is_relearned_at_once_and_rest_of_today_adds_up(hass: HomeAssistant, freezer) -> None:
    """A consumer changed from fixed to flexible gets its run with the reload, not with the next nightly run; the parts
    of Load rest of today add up to its value within the running hour."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.noxcast import store
    from custom_components.noxcast.coordinator import NoxcastCoordinator

    now = dt_util.start_of_local_day().replace(hour=9, minute=45)
    freezer.move_to(now)
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)
    start = dt_util.start_of_local_day().timestamp() - 60 * 86400
    hours = [start + i * 3600 for i in range(60 * 24 + 9)]
    washer = {t: 2000.0 if i % 24 in (9, 10) else 0.0 for i, t in enumerate(hours)}
    house = {t: 300.0 + w for t, w in washer.items()}

    async def fake_stats(_hass, ids, since, kind, period="hour", *args, **kwargs):
        if period != "hour":
            return {}
        series = {"sensor.washer": washer, "sensor.house": house if kind != "min" else dict.fromkeys(house, 300.0)}
        return {**_statistics(site, 30), **{i: {t: v for t, v in s.items() if t >= since.timestamp()}
                                            for i, s in series.items() if i in ids}}

    async def fake_factors(_hass, ids, table=None):
        return {i: 1.0 for i in ids}

    for sensor in ARRAY["power_sensors"] + ["sensor.washer", "sensor.house"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    subentries = [config_entries.ConfigSubentryData(data=data, subentry_type=kind, title=data["name"], unique_id=None,
                                                    subentry_id=sid) for sid, kind, data in (
        ("roof", "array", ARRAY),
        ("washer", "consumer", {"name": "Washer", "power_sensor": "sensor.washer", "timing": "fixed"}))]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            data={"house_load": "sensor.house"}, subentries_data=subentries)
    entry.add_to_hass(hass)
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})), \
         patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors), \
         patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats), \
         patch("custom_components.noxcast.coordinator.async_archive_irradiance", return_value={}), \
         patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        c = entry.runtime_data
        assert c.load_profile is not None and c.load_backtest["cases"] and not c.run_profiles
        await c.async_refresh()
        await hass.async_block_till_done()
        rest = next(s for s in hass.states.async_all("sensor") if s.entity_id.endswith("load_rest_of_today"))
        a = rest.attributes
        assert abs(float(rest.state) - a["base"] - sum(a["consumers"].values())) < 0.003
        # a quarter of the running hour (the washer's 9 h) and its whole 10 h
        assert abs(a["consumers"]["Washer"] - 2.5) < 0.01

        learned_at = c.last_learning
        await c._store.async_save(c._store_data())
        part = parts_of(hass, entry, "consumer")
        sid = next(iter(part))
        with patch.object(NoxcastCoordinator, "async_learn") as full:
            store.async_store(hass, entry, {k: (t, title, {**d, "timing": "flexible"} if k == sid else dict(d))
                                            for k, (t, title, d) in store.flat(entry).items()})
            await hass.async_block_till_done(wait_background_tasks=True)
            full.assert_not_called()
        again = entry.runtime_data
        assert again is not c and again.last_learning == learned_at         # the arrays were not learned again
        assert again.run_profiles == {sid: {"power_w": 2000.0, "minutes": 120.0}}
        assert again.load_backtest["cases"] and again.load_backtest["bias_kwh"] == 0.0
        assert again._store_data()["load"]["settings"] == again._load_settings()

        from custom_components.noxcast import load as lf

        # learned again without temperatures, a regulated consumer keeps its relation to them
        model = lf.RegulatedModel("heat", 15.0, 100.0, 500.0, [1 / 24] * 24, 0.9, 60)
        again.consumers[sid] = replace(again.consumers[sid], timing="fixed", kind="regulated")
        again.consumer_models[sid] = {"regulated": model}
        await again._async_learn_load(dt_util.utcnow())
        assert again.consumer_models[sid]["regulated"] is model
        # with a fixed base load the settings are stored also where no run could be learned
        again.house_load, again.base_load, again.run_profiles = None, 300.0, {}
        assert again._store_data()["runs"] == {"key": again._load_key(), "settings": again._load_settings(), "runs": {}}


async def test_battery_and_planning_entities_come_late_go_stale_and_leave_with_their_consumer(
        hass: HomeAssistant, freezer) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

    from custom_components.noxcast import store

    noon = dt_util.start_of_local_day() + timedelta(hours=12, minutes=5)
    freezer.move_to(noon)
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    fetch = AsyncMock(return_value=(_clear_hours(site, dt_util.start_of_local_day().timestamp(), 72), {}))
    for sensor in ARRAY["power_sensors"] + ["sensor.washer"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    hass.states.async_set("sensor.soc", "unavailable")
    washer = {"name": "Washer", "power_sensor": "sensor.washer", "timing": "flexible", "run_power": 1000, "run_minutes": 60}
    subentries = [config_entries.ConfigSubentryData(data=data, subentry_type=kind, title=sid, unique_id=None,
                                                    subentry_id=sid) for sid, kind, data in (
        ("roof", "array", ARRAY), ("washer", "consumer", washer),
        ("battery", "battery", {"soc_sensor": "sensor.soc", "array": "roof", "capacity": 2, "coupling": "dc"}))]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            data={"base_load_w": 150}, subentries_data=subentries)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    # left behind by a consumer deleted long ago
    registry.async_get_or_create("sensor", DOMAIN, "gone_best_today", config_entry=entry)

    def state(unique_id: str, domain: str = "sensor") -> str | None:
        entity_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
        return hass.states.get(entity_id).state if entity_id else None

    def shown() -> list[bool]:
        """Available: PV, load, battery, planning and start now."""
        return [value != "unavailable" for value in (
            state(f"{entry.entry_id}_energy_tomorrow"), state(f"{entry.entry_id}_load_tomorrow"),
            state(f"{entry.entry_id}_battery_max_soc"), state("washer_pv_share_now"),
            state("washer_start_now", "binary_sensor"))]

    with patch("custom_components.noxcast.coordinator.async_open_meteo", fetch), \
         patch("custom_components.noxcast.coordinator.async_power_factors", return_value={}), \
         patch("custom_components.noxcast.coordinator.async_hourly_statistics", return_value={}), \
         patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert registry.async_get_entity_id("sensor", DOMAIN, "gone_best_today") is None
        assert shown() == [True, True, False, True, True]
        # the battery's integration is ready now: no new weather and no wait for the next update
        fetched = fetch.await_count
        hass.states.async_set("sensor.soc", "40", {"unit_of_measurement": "%"})
        await hass.async_block_till_done()
        freezer.tick(3)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert shown() == [True] * 5 and fetch.await_count == fetched

        # an outage so long that Open-Meteo's last answer no longer stands in: every update fails
        c = entry.runtime_data
        fetch.side_effect = SourceError("no answer")
        updated = c.data.updated
        for hours, expected in ((0.5, True), (5.9, True), (6.1, False)):
            freezer.move_to(updated + timedelta(hours=hours))
            c._weather = None
            await c._async_scheduled_refresh(dt_util.utcnow())
            await hass.async_block_till_done()
            assert not c.last_update_success and shown() == [expected] * 5, hours
        fetch.side_effect = None
        await c._async_scheduled_refresh(dt_util.utcnow())
        await hass.async_block_till_done()
        assert shown() == [True] * 5

        store.async_store(hass, entry, {k: (t, title, {**d, "timing": "fixed"} if k == "washer" else dict(d))
                                        for k, (t, title, d) in store.flat(entry).items()})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not [e for e in registry.entities.values() if e.unique_id.startswith("washer_")]
        assert state(f"{entry.entry_id}_load_tomorrow") not in (None, "unavailable")


async def test_array_validation_rejects_energy_sensor(hass: HomeAssistant) -> None:
    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    hass.states.async_set("sensor.pv_kwh", "1", {"unit_of_measurement": "kWh", "state_class": "total_increasing"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {})
        entry = result["result"]
        sub = await system_flow(hass, entry, *INVERTER, "add_array", {**ARRAY, "power_sensors": ["sensor.pv_kwh"]})
    assert sub["type"] is FlowResultType.FORM
    assert sub["errors"] == {"power_sensors": "sensor_unit"}


async def test_options_test_archive_on_save(hass: HomeAssistant) -> None:
    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {})
        entry = result["result"]
        await hass.async_block_till_done()

        flow = await hass.config_entries.options.async_init(entry.entry_id)
        assert flow["type"] is FlowResultType.FORM
        options = {"weather_models": ["icon_seamless", "ecmwf_ifs"], "archive_temperature": True,
                   "archive_url": "https://archive.invalid/v1/archive",
                   "satellite": True, "satellite_url": "https://satellite.invalid/v1/archive",
                   "satellite_model": "satellite_radiation_seamless", "api_key": "T", "satellite_api_key": "S"}
        both = {"icon_seamless": weather, "ecmwf_ifs": weather}
        with patch("custom_components.noxcast.config_flow.async_open_meteo", return_value=(weather, {"icon_seamless": weather})):
            partial = await hass.config_entries.options.async_configure(flow["flow_id"], options)
        assert partial["errors"] == {"weather_models": "model_partial"}       # one model unknown to Open-Meteo
        with patch("custom_components.noxcast.config_flow.async_open_meteo", return_value=(weather, both)), \
             patch("custom_components.noxcast.config_flow.async_archive_temperature", side_effect=OSError), \
             patch("custom_components.noxcast.config_flow.async_archive_irradiance", return_value={1.0: 500.0}):
            bad = await hass.config_entries.options.async_configure(flow["flow_id"], options)
        assert bad["errors"] == {"archive_url": "archive_failed"}
        with patch("custom_components.noxcast.config_flow.async_open_meteo", return_value=(weather, both)),              patch("custom_components.noxcast.config_flow.async_archive_temperature", return_value={1.0: 12.0}),              patch("custom_components.noxcast.config_flow.async_archive_irradiance", return_value={}):
            uncovered = await hass.config_entries.options.async_configure(flow["flow_id"], options)
        assert uncovered["errors"] == {"satellite_url": "satellite_empty"}      # no coverage: says to switch it off
        with patch("custom_components.noxcast.config_flow.async_open_meteo", return_value=(weather, both)), \
             patch("custom_components.noxcast.config_flow.async_archive_temperature", return_value={1.0: 12.0}) as weather_test, \
             patch("custom_components.noxcast.config_flow.async_archive_irradiance", return_value={1.0: 500.0}) as satellite_test, \
             patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})), \
             patch("custom_components.noxcast.coordinator.async_archive_irradiance", return_value={}):
            done = await hass.config_entries.options.async_configure(flow["flow_id"], options)
            await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert hass.config_entries.async_get_entry(entry.entry_id).options["satellite"] is True
    assert weather_test.call_args.args[-1] == "T" and satellite_test.call_args.args[-1] == "S"      # each its own key


async def test_change_during_reload_is_not_lost(hass: HomeAssistant) -> None:
    """A subentry saved while a reload builds the coordinator (no update listener yet) triggers one more reload."""
    from types import MappingProxyType

    from custom_components.noxcast.coordinator import NoxcastCoordinator

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    original = NoxcastCoordinator.async_load
    added = []

    async def load_and_edit(self):
        await original(self)
        if not added:                                           # the second edit lands mid-reload
            added.append(True)
            hass.config_entries.async_add_subentry(self.config_entry, config_entries.ConfigSubentry(
                data=MappingProxyType(ARRAY), subentry_type="array", title="Roof", unique_id=None))

    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {})
        entry = result["result"]
        await hass.async_block_till_done()
        with patch.object(NoxcastCoordinator, "async_load", load_and_edit):
            await hass.config_entries.async_reload(entry.entry_id)
            await hass.async_block_till_done()
    assert added and len(hass.config_entries.async_get_entry(entry.entry_id).runtime_data.arrays) == 1


async def test_migration_drops_the_weather_source(hass: HomeAssistant) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=1, unique_id=DOMAIN, title="Noxcast",
                            data={"weather_source": "entity", "weather_entity": "weather.home", "soc_full_pct": 95},
                            options={"compare_open_meteo": True, "satellite": False})
    entry.add_to_hass(hass)
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.minor_version == 11
    assert dict(entry.data) == {"feed_in_mode": "none"}
    assert dict(entry.options) == {"satellite": True}             # off was the old default: on since 1.10


@pytest.mark.parametrize(("urls", "archive", "satellite"), [
    ({"archive_url": "https://archive.invalid/v1"}, "K", None),
    ({"satellite_url": "https://satellite.invalid/v1"}, None, "K"),
    ({"archive_url": "https://archive.invalid/v1", "satellite_url": "https://satellite.invalid/v1"}, "K", "K"),
    ({}, "K", "K"),
])
async def test_migration_gives_the_key_to_the_archive_it_belongs_to(hass: HomeAssistant, urls, archive, satellite) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=10, unique_id=DOMAIN, title="Noxcast", data={},
                            options={"api_key": "K", **urls})
    entry.add_to_hass(hass)
    assert await async_migrate_entry(hass, entry)
    assert entry.minor_version == 11
    assert (entry.options.get("api_key"), entry.options.get("satellite_api_key")) == (archive, satellite)


async def test_each_archive_gets_only_its_own_key(hass: HomeAssistant) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.noxcast.coordinator import NoxcastCoordinator

    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=11, unique_id=DOMAIN, title="Noxcast", data={},
                            options={"api_key": "T", "satellite_api_key": "S"})
    entry.add_to_hass(hass)
    c, now = NoxcastCoordinator(hass, entry), dt_util.utcnow()
    with patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})) as weather, \
         patch("custom_components.noxcast.coordinator.async_archive_irradiance", return_value={}) as irradiance:
        await c._async_archives(now - timedelta(days=2), now, record=False)
    assert {call.args[-1] for call in weather.call_args_list} == {"T"}
    assert {call.args[-1] for call in irradiance.call_args_list} == {"S"}


async def test_migration_replaces_discontinued_icon_models(hass: HomeAssistant) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            data={"soc_full_pct": 95},
                            options={"weather_models": ["icon_d2", "ecmwf_ifs", "icon_eu", "icon_seamless"]})
    entry.add_to_hass(hass)
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})) as fetch:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.minor_version == 11 and entry.options["weather_models"] == ["icon_seamless", "ecmwf_ifs"]
    assert fetch.call_args.args[-1] == ["icon_seamless", "ecmwf_ifs"]


async def test_stored_weather_stands_in_when_open_meteo_fails(hass: HomeAssistant) -> None:
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
    coordinator = result["result"].runtime_data
    fetched = coordinator.data.weather_fetched
    with patch("custom_components.noxcast.coordinator.async_open_meteo", side_effect=OSError):
        await coordinator.async_refresh()
    assert coordinator.last_update_success and coordinator.data.weather_fetched == fetched
    stored = coordinator._store_data()["weather"]
    assert stored and len(stored["mean"]) == len(weather)


async def test_forecast_today_is_the_last_forecast_tomorrow_all_day(hass: HomeAssistant, freezer) -> None:
    """Newer weather, a restart and a damaged archive day at any time of the day change nothing or stop nothing."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    day = dt_util.start_of_local_day(date(2026, 6, 22))
    freezer.move_to(day - timedelta(minutes=30))
    clear = _clear_hours(site, (day - timedelta(days=1)).timestamp(), 96)
    fetch = AsyncMock(return_value=([replace(w, ghi=w.ghi * 0.8) for w in clear], {}))
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            data={"soc_full_pct": 95}, subentries_data=[config_entries.ConfigSubentryData(
                                data=ARRAY, subentry_type="array", title="Roof", unique_id=None)])
    entry.add_to_hass(hass)

    def states() -> list[tuple[str, dict, str]]:
        reg = er.async_get(hass)
        found = [hass.states.get(e.entity_id) for e in er.async_entries_for_config_entry(reg, entry.entry_id)
                 if e.unique_id.endswith("_energy_today")]
        return sorted((s.state, s.attributes["hourly"], s.attributes["fixed_at"]) for s in found)

    with patch("custom_components.noxcast.coordinator.async_open_meteo", fetch):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data
        sid = next(iter(c.arrays))
        evening = {t: v for t, v in c.data.forecast[sid].items() if t >= day.timestamp() and t < day.timestamp() + 86400}
        assert c.data.first == {sid}                                  # the installation day has no forecast from before
        fetch.return_value = ([replace(w, ghi=w.ghi * 0.4) for w in clear], {})
        seen = []
        for hours in (0, 3, 6, 14):
            freezer.move_to(day + timedelta(hours=hours, seconds=1))
            await c.async_refresh()
            await hass.async_block_till_done()
            assert c.data.first == set() and c.data.day_ahead[sid] == pytest.approx(evening, abs=0.06)
            assert sum(c.data.expected[sid].values()) < 0.8 * sum(evening.values())
            seen.append(states())
        assert len(seen[0]) == 2 and all(s == seen[0] for s in seen)
        assert all(at == dt_util.as_utc(day - timedelta(minutes=30)).isoformat() for _, _, at in seen[0])
        # a restart takes it from the archive again; nothing of it is stored twice
        assert c._store_data()["first"]["arrays"] == {}
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data
        assert states() == seen[0]
        # a damaged day does not stop the forecast: its arrays keep the next one
        c.forecast_archive = {**c.forecast_archive, day.date().isoformat(): {"issued": "x", "hours": {"1": None}}}
        await c.async_refresh()
        assert c.last_update_success and c.data.first == {sid}


async def test_array_with_further_orientations(hass: HomeAssistant) -> None:
    """Extra orientations are accepted, empty ones are not stored, incomplete or doubled ones are rejected."""
    import probatio
    from homeassistant.data_entry_flow import InvalidData
    from homeassistant.helpers import config_validation as cv

    from custom_components.noxcast.model import Plane

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        entry = result["result"]
        await hass.async_block_till_done()

        async def configure(data: dict):
            return await system_flow(hass, entry, *INVERTER, "add_array", data)

        form = await system_flow(hass, entry, *INVERTER, "add_array")
        fields = probatio.to_field_list(form["data_schema"], custom_serializer=cv.custom_serializer)
        sections = [f for f in fields if f["name"].startswith("orientation_")]
        assert len(sections) == 3 and all(f["type"] == "expandable" and f["expanded"] is False for f in sections)
        hass.config_entries.subentries.async_abort(form["flow_id"])
        empty = next(iter(parts_of(hass, entry, "system")))          # the form saved its system already
        hass.config_entries.async_remove_subentry(hass.config_entries.async_get_entry(entry.entry_id), empty)
        await hass.async_block_till_done()

        bad = await configure({**ARRAY, "orientation_2": {"tilt": 30, "azimuth": 90}})
        assert bad["type"] is FlowResultType.FORM and bad["errors"] == {"base": "orientation_incomplete"}
        bad = await configure({**ARRAY, "orientation_2": {"tilt": 30, "azimuth": 180, "peak_power": 400}})
        assert bad["errors"] == {"base": "orientation_duplicate"}                # same as the main plane
        with pytest.raises(InvalidData):
            await configure({**ARRAY, "orientation_2": {"tilt": 95, "azimuth": 90, "peak_power": 400}})
        for sid in parts_of(hass, entry, "system"):                    # the systems the rejected forms saved
            hass.config_entries.async_remove_subentry(hass.config_entries.async_get_entry(entry.entry_id), sid)
        await hass.async_block_till_done()

        sub = await configure({**ARRAY, "orientation_2": {"tilt": 30, "azimuth": 90, "peak_power": 400},
                               "orientation_3": {}, "orientation_4": {"tilt": 30, "azimuth": 270, "peak_power": 500}})
        assert sub["type"] is FlowResultType.MENU

    sid, stored = next(iter(parts_of(hass, entry, "array").items()))
    assert "orientation_3" not in stored and stored["orientation_2"]["azimuth"] == 90
    coordinator = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
    geo = coordinator.arrays[sid].geometry
    assert geo.extra == (Plane(30, 90, 400), Plane(30, 270, 500)) and geo.peak_w == 1900
    assert [p["peak_w"] for p in geo.describe()] == [1000, 400, 500]
    assert coordinator._geometry_key(sid)[-1] == [[30, 90, 400], [30, 270, 500]]

    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        form = await edit_part(hass, entry, sid)
        fields = probatio.to_field_list(form["data_schema"], custom_serializer=cv.custom_serializer)
        expanded = {f["name"]: f["expanded"] for f in fields if f.get("type") == "expandable"}
        assert expanded == {"orientation_2": True, "orientation_3": False, "orientation_4": True, "limits": False,
                            "advanced": False}
        done = await hass.config_entries.subentries.async_configure(form["flow_id"], {**ARRAY, "orientation_2": {}})
        assert done["type"] is FlowResultType.MENU
        await hass.async_block_till_done()
    stored = parts_of(hass, entry, "array")[sid]
    assert "orientation_2" not in stored and "orientation_4" not in stored          # removed again: one plane

    # a battery in the array's system: the system's output limit counts for PV and battery together
    hass.states.async_set("sensor.soc", "50", {"unit_of_measurement": "%"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        own = stored["system"]
        settings = await system_flow(hass, entry, {"name": "Balcony", "template": "pv_battery"})
        assert settings["step_id"] == "settings"
        names = [f["name"] for f in probatio.to_field_list(settings["data_schema"], custom_serializer=cv.custom_serializer)]
        assert "charges_from" in names and "balance" not in names and "phase" not in names
        menu = await hass.config_entries.subentries.async_configure(settings["flow_id"], {"output_limit_w": 1600,
                                                                                          "charges_from": "own_pv"})
        assert menu["type"] is FlowResultType.MENU and "add_battery" in menu["menu_options"]
        await hass.async_block_till_done()
        system = next(sid for sid, d in parts_of(hass, entry, "system").items() if d["name"] == "Balcony")
        assert (await edit_part(hass, entry, sid, {**ARRAY, "system": system}))["type"] is FlowResultType.MENU
        battery = {"name": "Balcony", "soc_sensor": "sensor.soc", "capacity": 2,
                   "limits": {"max_soc": 100, "min_soc": 10, "reserve": 0}}
        done = await system_flow(hass, entry, "add_battery", battery, subentry_id=system)
        assert done["type"] is FlowResultType.MENU and "add_battery" not in done["menu_options"]  # one per system
    entry = hass.config_entries.async_get_entry(entry.entry_id)
    assert parts_of(hass, entry, "array")[sid]["system"] == system != own   # moved to the new system
    # stored inside the system's entry, the old system's entry is gone with nothing left in it... it stays, empty
    assert set(entry.subentries[system].data["parts"]) == {sid, next(iter(parts_of(hass, entry, "battery")))}
    unit = entry.runtime_data._battery_units()[0]
    assert unit.output_w == 1600 and unit.arrays == (sid,) and unit.efficiency == 0.95
    stored = next(iter(parts_of(hass, entry, "battery").values()))
    assert stored["min_soc"] == 10 and stored["system"] == system and "limits" not in stored   # flat as before


async def test_a_system_holds_its_subsystems_in_one_entry(hass: HomeAssistant) -> None:
    """The menu adds a subsystem with its PV array; everything is stored in the system's entry, the array's
    entities belong to it, and removing the subsystem removes the array with its device."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        entry = (await hass.config_entries.flow.async_configure(result["flow_id"], {}))["result"]
        await hass.async_block_till_done()

        menu = await system_flow(hass, entry, {"name": "Stream", "template": "coupled"}, {})
        assert menu["type"] is FlowResultType.MENU and {"add_sub", "add_array", "finish"} <= set(menu["menu_options"])
        menu = await hass.config_entries.subentries.async_configure(menu["flow_id"], {"next_step_id": "add_sub"})
        for step in ({"name": "Ultra", "template": "pv_battery"}, {}, {"next_step_id": "add_array"}, ARRAY):
            menu = await hass.config_entries.subentries.async_configure(menu["flow_id"], step)
        assert "back" in menu["menu_options"] and "add_sub" not in menu["menu_options"]       # two levels at most
        menu = await hass.config_entries.subentries.async_configure(menu["flow_id"], {"next_step_id": "back"})
        ultra = next(sid for sid, d in parts_of(hass, entry, "system").items() if d["name"] == "Ultra")
        assert f"open_{ultra}" in menu["menu_options"] and "add_array" not in menu["menu_options"]
        done = await hass.config_entries.subentries.async_configure(menu["flow_id"], {"next_step_id": "finish"})
        assert done["type"] is FlowResultType.ABORT and done["reason"] == "saved"
        await hass.async_block_till_done()

        entry = hass.config_entries.async_get_entry(entry.entry_id)
        stream = next(iter(entry.subentries))
        assert [s.title for s in entry.subentries.values()] == ["Stream"]           # one entry for all of it
        array = next(iter(parts_of(hass, entry, "array")))
        assert set(entry.subentries[stream].data["parts"]) == {ultra, array}
        ents = [e for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
                if e.unique_id.startswith(array)]
        assert ents and all(e.config_subentry_id == stream for e in ents)

        # remove the subsystem from the menu: its array goes with it, and so do its device and entities
        res = await system_flow(hass, entry, "remove", {"part": ultra}, "remove_yes", subentry_id=stream)
        assert res["type"] is FlowResultType.MENU
    assert not parts_of(hass, entry, "array") and ultra not in parts_of(hass, entry, "system")
    assert not [d for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
                if (DOMAIN, array) in d.identifiers]


async def test_forms_store_flat_data(hass: HomeAssistant) -> None:
    """Mounting and sections are only for the form: arrays, consumers and batteries are stored as before."""
    import probatio
    from homeassistant.helpers import config_validation as cv

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    hass.states.async_set("sensor.washer", "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    hass.states.async_set("sensor.washer_left", "30", {"unit_of_measurement": "min"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        entry = result["result"]
        await hass.async_block_till_done()

        async def flow(kind: str, *steps: dict, subentry_id: str | None = None):
            context = {"source": config_entries.SOURCE_USER} if subentry_id is None else \
                {"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": subentry_id}
            res = await hass.config_entries.subentries.async_init((entry.entry_id, kind), context=context)
            for data in steps:
                res = await hass.config_entries.subentries.async_configure(res["flow_id"], data)
            await hass.async_block_till_done()
            return res

        def data(kind: str) -> tuple[str, dict]:
            if kind in ("array", "battery", "system"):
                return next(iter(parts_of(hass, entry, kind).items()))
            sub = next(s for s in hass.config_entries.async_get_entry(entry.entry_id).subentries.values()
                       if s.subentry_type == kind)
            return sub.subentry_id, dict(sub.data)

        # an array: the mounting becomes the heating; an own value in K wins
        res = await system_flow(hass, entry, *INVERTER, "add_array", {**ARRAY, "mounting": "roof"})
        assert res["type"] is FlowResultType.MENU
        sid, stored = data("array")
        assert stored["heating"] == 50.0 and "mounting" not in stored and "advanced" not in stored
        res = await edit_part(hass, entry, sid)
        fields = probatio.to_field_list(res["data_schema"], custom_serializer=cv.custom_serializer)
        assert next(f for f in fields if f["name"] == "mounting")["default"] == "roof"
        await hass.config_entries.subentries.async_configure(
            res["flow_id"], {**ARRAY, "mounting": "roof", "advanced": {"heating": 42, "valid_since": "2026-01-01"}})
        await hass.async_block_till_done()
        assert data("array")[1]["heating"] == 42 and data("array")[1]["valid_since"] == "2026-01-01"

        # a power limit: one value for every sensor, stored per sensor; an empty one removes it
        await edit_part(hass, entry, sid, {**ARRAY, "limits": {"sensor_limit_w": 800}})
        assert data("array")[1]["sensor_limits"] == {s: 800.0 for s in ARRAY["power_sensors"]}
        coordinator = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert coordinator.installation.array_limit(sid) == 800.0 * len(ARRAY["power_sensors"])
        res = await edit_part(hass, entry, sid)
        fields = probatio.to_field_list(res["data_schema"], custom_serializer=cv.custom_serializer)
        limits = next(f for f in fields if f["name"] == "limits")
        assert limits["expanded"] is True
        await hass.config_entries.subentries.async_configure(res["flow_id"], {**ARRAY, "limits": {}})
        await hass.async_block_till_done()
        assert "sensor_limits" not in data("array")[1]

        # a consumer: the second step shows only the fields of its timing
        first = await flow("consumer", {"name": "Washer", "power_sensor": "sensor.washer", "timing": "flexible"})
        assert first["step_id"] == "flexible"
        names = [f["name"] for f in probatio.to_field_list(first["data_schema"], custom_serializer=cv.custom_serializer)]
        assert "kind" not in names and "start_share" in names
        await hass.config_entries.subentries.async_configure(
            first["flow_id"], {"run_power": 2000, "remaining_time": "sensor.washer_left"})
        await hass.async_block_till_done()
        cid, stored = data("consumer")
        assert stored == {"name": "Washer", "power_sensor": "sensor.washer", "timing": "flexible", "run_power": 2000,
                          "remaining_time": "sensor.washer_left"}
        # reconfigured as fixed: the flexible fields go, the fixed ones come
        done = await flow("consumer", {"name": "Washer", "power_sensor": "sensor.washer", "timing": "fixed"},
                          {"kind": "program"}, subentry_id=cid)
        assert done["type"] is FlowResultType.ABORT
        assert data("consumer")[1] == {"name": "Washer", "power_sensor": "sensor.washer", "timing": "fixed",
                                       "kind": "program"}

        # a battery with the sections left closed keeps the default limits
        hass.states.async_set("sensor.soc", "50", {"unit_of_measurement": "%"})
        res = await system_flow(hass, entry, {"name": "Home", "template": "ac_battery"}, {}, "add_battery",
                                {"name": "Home", "soc_sensor": "sensor.soc", "capacity": 5})
        assert res["type"] is FlowResultType.MENU
        bid, stored = data("battery")
        assert stored["max_soc"] == 100 and stored["min_soc"] == 0 and stored["reserve"] == 0
        assert not set(stored) & {"limits", "power"}
        # it belongs to the system whose menu it was added from
        system = parts_of(hass, entry, "system")[stored["system"]]
        assert system["template"] == "ac_battery"

        # removing it from the menu: the system stays, empty
        sid = stored["system"]
        # choosing it only asks; cancelling keeps it
        res = await system_flow(hass, entry, "remove", {"part": bid}, subentry_id=sid)
        assert res["type"] is FlowResultType.MENU and res["step_id"] == "remove_confirm"
        res = await hass.config_entries.subentries.async_configure(res["flow_id"], {"next_step_id": "menu"})
        assert res["step_id"] == "menu" and parts_of(hass, entry, "battery")
        res = await system_flow(hass, entry, "remove", {"part": bid}, "remove_yes", subentry_id=sid)
        assert res["type"] is FlowResultType.MENU and not parts_of(hass, entry, "battery")
        assert "parts" not in hass.config_entries.async_get_entry(entry.entry_id).subentries[sid].data


def _state(c) -> dict:
    # everything the coordinator computed but the backtest's own result, which the forecast never reads and is
    # part of the websocket answers
    return {
        "learned": c.learned, "band": c.band, "load_profile": c.load_profile, "floor_profile": c.floor_profile,
        "consumer_profiles": c.consumer_profiles, "consumer_models": c.consumer_models, "run_profiles": c.run_profiles,
        "load_events": c.load_events, "load_backtest": c.load_backtest,
        "store": {k: v for k, v in c._store_data().items() if k not in ("pv_backtest", "last_learning_seconds", "learned_version")},
        "archive": c._archive_data(), "fine": c.fine, "data": c.data,
        "runs": {sid: c.run_profile(sid) for sid, cc in c.consumers.items() if cc.timing == "flexible"},
    }


WS_COMMANDS = ("learned", "today", "accuracy", "load", "diagnostics", "battery", "card_config", "backtest", "overview")


async def _ws_answers(hass: HomeAssistant, client) -> dict:
    """Every websocket answer of the panel and the day card, as sent (key order included)."""
    out = {}
    for cmd in WS_COMMANDS:
        await client.send_json_auto_id({"type": f"{DOMAIN}/{cmd}"})
        msg = await client.receive_json()
        assert msg["success"], (cmd, msg)
        assert msg["result"]["v"] == WS_SCHEMA_VERSION, cmd
        for entry in msg["result"].get("entries", []) if cmd == "diagnostics" else []:     # durations are not results
            del entry["learning"]["seconds"], entry["learning"]["backtest_seconds"]
        if cmd in ("diagnostics", "overview"):           # the installed version changes with every release
            assert msg["result"].pop("version")
        if cmd == "overview":                            # the duration of the run is not a result
            msg["result"]["status"]["seconds"] = None
        for key in ("latitude", "longitude"):     # the test location; as a number the privacy check would flag it
            if key in msg["result"]:
                assert msg["result"][key] == getattr(hass.config, key), key
                msg["result"][key] = "test location"
        out[cmd] = msg["result"]
    days = {}                               # by date: the same day at midday and the next morning lines up
    for offset in range(-31, 3):
        await client.send_json_auto_id({"type": f"{DOMAIN}/day", "offset": offset})
        msg = await client.receive_json()
        assert msg["success"], (offset, msg)
        assert msg["result"]["v"] == WS_SCHEMA_VERSION, offset
        days[msg["result"]["date"]] = msg["result"]
    assert len(days) == 34, list(days)                  # one answer per offset, no date twice
    out["day"] = days
    return out


async def test_learning_and_forecast_are_pinned(hass: HomeAssistant, hass_storage, freezer, hass_ws_client,
                                                request: pytest.FixtureRequest) -> None:
    """Learning (PV, band, load, consumers, events), hourly updates (intraday, battery, plan) and the nightly
    run on synthetic data, compared with tests/snapshots/pinned.json: the state after each step and every
    websocket answer at midday and the next morning. A refactoring must leave the snapshot as it is; a deliberate
    change updates it (pytest --update-snapshots), and the diff shows what changed."""
    import math
    import random

    from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

    from custom_components.noxcast import archive
    from custom_components.noxcast.const import LEARN_TIME
    from custom_components.noxcast.coordinator import NoxcastCoordinator

    tz = dt_util.get_default_time_zone()

    def local(y, m, d, h, mi):
        return datetime(y, m, d, h, mi, tzinfo=tz).astimezone(dt_util.UTC)

    times = [local(2026, 6, 10, 5, 30), local(2026, 6, 10, 12, 5), local(2026, 6, 10, 13, 40),
             local(2026, 6, 11, 1, 30), local(2026, 6, 11, 9, 10)]
    client = await hass_ws_client(hass)               # before the clock moves back: the access token stays valid
    freezer.move_to(times[0])
    rng = random.Random(7)
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    t_end = local(2026, 6, 12, 0, 0).timestamp()
    t0 = t_end - 75 * 86400
    hours = [t0 + i * 3600 for i in range(int((t_end - t0) // 3600))]
    kind = {d: rng.choices(["clear", "mixed", "overcast"], [0.4, 0.35, 0.25])[0] for d in range(80)}
    day = {t: int((t - t0) // 86400) for t in hours}
    cloud = {t: 1.0 if kind[day[t]] == "clear" else rng.uniform(0.4, 0.95) if kind[day[t]] == "mixed"
             else rng.uniform(0.15, 0.35) for t in hours}
    loc = {t: datetime.fromtimestamp(t, tz) for t in hours}
    temp = {t: 14 + 6 * math.sin(2 * math.pi * (loc[t].hour - 9) / 24) - 0.1 * (75 - day[t]) for t in hours}
    sky = {t: model.clearsky_weather(site, t).ghi for t in hours}
    ghi = {t: sky[t] * cloud[t] for t in hours}
    geos = {"S": model.ArrayGeometry(30, 180, 3000, 35.0),
            "EW": model.ArrayGeometry(20, 90, 2400, model.HEATING_K, (model.Plane(20, 270, 1200),))}
    pv = {n: model.forecast(site, g, model.LearnedArray(efficiency=0.9), [model.WeatherHour(t, ghi[t], temp=temp[t])
                                                                           for t in hours]) for n, g in geos.items()}
    stats = {("sensor.pv1", "mean"): {t: v * 0.55 for t, v in pv["S"].items()},
             ("sensor.pv2", "mean"): {t: v * 0.45 for t, v in pv["S"].items()},
             ("sensor.pv3", "mean"): pv["EW"]}
    for sid in ("sensor.pv1", "sensor.pv2", "sensor.pv3"):
        mean = stats[(sid, "mean")]
        stats[(sid, "min")] = {t: v * (0.95 if kind[day[t]] == "clear" else 0.5) for t, v in mean.items()}
        stats[(sid, "max")] = {t: v * (1.05 if kind[day[t]] == "clear" else 1.4) for t, v in mean.items()}
    stats[("sensor.soc", "max")] = {t: min(100.0, 20 + (22 if kind[day[t]] == "clear" else 8) * max(0, loc[t].hour - 8))
                                    for t in hours}
    washer = {t: ((1900 if loc[t].hour == 10 else 450) if day[t] % 4 == 1 and loc[t].hour in (10, 11) else 0.0)
              for t in hours}
    dishwasher = {t: (1.1 if loc[t].hour == 20 else 0.35 if loc[t].hour == 21 else 0.0) if day[t] % 3 else 0.0
                  for t in hours}                                                  # kWh per hour
    heat_pump = {t: max(0.0, 16 - temp[t]) * 70 for t in hours}
    tv = {t: 125.0 if 19 <= loc[t].hour <= 22 and day[t] % 5 else 0.0 for t in hours}
    base = {t: 230 + (380 if loc[t].hour == 7 else 0) + (520 if 18 <= loc[t].hour <= 21 else 0) + rng.uniform(-40, 60)
            for t in hours}
    stats[("sensor.house", "mean")] = {t: base[t] + washer[t] + dishwasher[t] * 1000 + heat_pump[t] + tv[t]
                                       for t in hours}
    stats[("sensor.house", "min")] = {t: base[t] * 0.8 + heat_pump[t] * 0.9 for t in hours}
    stats[("sensor.washer", "mean")], stats[("sensor.dw", "change")] = washer, dishwasher
    stats[("sensor.hp", "mean")], stats[("sensor.tv", "mean")] = heat_pump, tv
    fine = {}
    for (sid, kind_), series in stats.items():
        if kind_ in ("mean", "change"):
            fine[(sid, kind_)] = {t + i * 300: v / 12 if kind_ == "change" else v * (1 + 0.04 * math.sin(i))
                                  for t, v in series.items() if t >= t_end - 14 * 86400 for i in range(12)}

    async def fake_stats(_hass, ids, start, kind, period="hour", end=None):
        a, b = start.timestamp(), end.timestamp() if end else math.inf
        now = dt_util.utcnow().timestamp()
        src, step = (stats, 4200) if period == "hour" else (fine, 300)        # hours are compiled a bit later
        return {sid: {t: v for t, v in src[(sid, kind)].items() if a <= t < b and t + step <= now}
                for sid in ids if (sid, kind) in src}

    async def fake_factors(_hass, ids, table=None):
        return {i: 1000.0 if i == "sensor.dw" and table else 1.0 for i in ids}

    async def fake_archive(series, *args):
        return {t: v for t, v in series.items() if args[-3].timestamp() <= t < args[-2].timestamp()}

    async def fake_weather(series, *args):
        return await fake_archive(series, *args), {}

    weather, alt = [], {"icon_seamless": [], "ecmwf_ifs": []}
    for i in range(9 * 24):
        t = local(2026, 6, 9, 0, 0).timestamp() + i * 3600
        c, g = 0.3 + 0.35 * (1 + math.sin(i / 7)), model.clearsky_weather(site, t).ghi
        tt = 18 + 6 * math.sin(2 * math.pi * ((i % 24) - 9) / 24)
        details = {"cloud": 100 * (1 - c), "sun": c, "wind": 3.0 + i % 5, "wind_dir": float(i * 37 % 360)}
        weather.append(model.WeatherHour(t, g * c, temp=tt, **details))
        alt["icon_seamless"].append(model.WeatherHour(t, g * c * 0.9, temp=tt - 1, **details))
        alt["ecmwf_ifs"].append(model.WeatherHour(t, g * min(1.0, c * 1.1), temp=tt + 1, **details))

    # fixed ids: they are keys of everything learned and stored, so random ones would change the snapshot
    subentries = [config_entries.ConfigSubentryData(data=data, subentry_type=kind_, title=data.get("name", kind_),
                                                    unique_id=None, subentry_id=sid) for sid, (kind_, data) in zip((
        "S", "EW", "washer", "dryer", "dishwasher", "heat_pump", "tv", "battery", "battery2"), (
        ("array", {"name": "South", "power_sensors": ["sensor.pv1", "sensor.pv2"], "tilt": 30, "azimuth": 180,
                   "peak_power": 3000, "heating": 35, "temp_coeff": -0.35, "valid_since": "2026-04-10"}),
        ("array", {"name": "EastWest", "power_sensors": ["sensor.pv3"], "tilt": 20, "azimuth": 90, "peak_power": 2400,
                   "orientation_2": {"tilt": 20, "azimuth": 270, "peak_power": 1200}}),
        ("consumer", {"name": "Washer", "power_sensor": "sensor.washer", "timing": "flexible"}),
        ("consumer", {"name": "Dryer", "power_sensor": "sensor.dryer", "timing": "flexible", "run_power": 1500,
                      "run_minutes": 90, "start_share": 50}),
        ("consumer", {"name": "Dishwasher", "energy_sensor": "sensor.dw", "timing": "fixed", "kind": "program",
                      "remaining_time": "sensor.dw_remaining", "elapsed_time": "sensor.dw_elapsed"}),
        ("consumer", {"name": "Heat pump", "power_sensor": "sensor.hp", "timing": "fixed", "kind": "regulated"}),
        ("consumer", {"name": "TV", "power_sensor": "sensor.tv", "timing": "fixed", "kind": "session"}),
        ("battery", {"soc_sensor": "sensor.soc", "array": "S", "capacity": 5, "max_soc": 100, "min_soc": 10, "reserve": 5,
                     "coupling": "dc", "max_charge_w": 2000, "max_discharge_w": 1500, "plan_entity": "sensor.akku_plan"}),
        ("battery", {"soc_sensor": "sensor.soc2", "capacity": 2, "max_soc_entity": "sensor.max_soc", "min_soc": 20,
                     "coupling": "ac", "efficiency": 88, "plan_entity": "sensor.akku_plan"})))]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            entry_id="pinned", data={"soc_sensors": ["sensor.soc"], "soc_full_pct": 95,
                                                     "house_load": "sensor.house"},
                            options={"archive_temperature": True, "satellite": True}, subentries_data=subentries)
    entry.add_to_hass(hass)
    assert set(entry.subentries) >= {"S", "EW"}
    past = {}                                       # day-ahead forecasts of the last weeks, for the band
    for back in range(1, 30):
        d = date(2026, 6, 10) - timedelta(days=back)
        a = datetime(d.year, d.month, d.day, tzinfo=tz).timestamp()
        f = rng.uniform(0.6, 1.4)
        archive.snapshot(past, d, "2026-01-01T00:00:00+00:00",
                         {a + i * 3600: (min(sky[a + i * 3600], ghi[a + i * 3600] * f), temp[a + i * 3600]) for i in range(24)},
                         {n: {a + i * 3600: pv[n][a + i * 3600] * f for i in range(24)} for n in ("S", "EW")})
    hass_storage[f"{DOMAIN}.{entry.entry_id}.archive"] = {"version": 1, "minor_version": 1, "key": "a",
                                                           "data": archive.to_store(past)}
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {"version": 1, "minor_version": 1, "key": "m", "data": {
        "exclusions": [{"start": t_end - 30 * 86400, "end": t_end - 29 * 86400, "note": "x"}]}}
    for eid, value, unit in (("sensor.soc", "55", "%"), ("sensor.soc2", "80", "%"), ("sensor.max_soc", "90", "%"),
                             ("sensor.washer", "0", "W"), ("sensor.hp", "0.8", "kW"), ("sensor.dw_remaining", "45", "min"),
                             ("sensor.dw", "0.6", "kWh"), ("sensor.dw_elapsed", "30", "min"), ("sensor.tv", "130", "W"),
                             ("sensor.dryer", "0", "W")):
        hass.states.async_set(eid, value, {"unit_of_measurement": unit})
    # the user's automation: a discharge pause in the evening, a night charge from the grid
    hass.states.async_set("sensor.akku_plan", "on", {"plan": [
        {"start": local(2026, 6, 10, 18, 0).isoformat(), "end": local(2026, 6, 10, 20, 0).isoformat(), "mode": "hold"},
        {"start": local(2026, 6, 11, 2, 0).isoformat(), "end": local(2026, 6, 11, 4, 0).isoformat(), "mode": "charge",
         "power_w": 1500, "target_soc": 80}]})

    states, answers = [], {}
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, alt)), \
         patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors), \
         patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats), \
         patch("custom_components.noxcast.coordinator.async_archive_weather",
               side_effect=functools.partial(fake_weather, temp)), \
         patch("custom_components.noxcast.coordinator.async_archive_irradiance",
               side_effect=functools.partial(fake_archive, ghi)), \
         patch.object(NoxcastCoordinator, "_async_started"), \
         patch.object(NoxcastCoordinator, "_async_energy_since", return_value=[0.0, 300.0]):  # dishwasher since start
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data
        states.append(snapshot.plain(_state(c)))
        assert await c.async_learn()
        await c.async_refresh()
        states.append(snapshot.plain(_state(c)))
        for when in times[1:3]:
            freezer.move_to(when)
            await c.async_refresh()
            states.append(snapshot.plain(_state(c)))
        answers["midday"] = await _ws_answers(hass, client)
        freezer.move_to(times[3])
        assert c.pv_backtest is None                # only the nightly run starts it, not a learning run
        # the scheduled nightly run itself: called directly, its timer still fired later, as a second learning run
        # racing the websocket answers below
        assert (times[3].astimezone(tz).hour, times[3].astimezone(tz).minute) == LEARN_TIME
        async_fire_time_changed(hass, times[3])
        # timer jobs run as background tasks: the nightly run, its backtest and the 01:30 refresh
        await hass.async_block_till_done(wait_background_tasks=True)
        assert c._backtest_task is not None and c._backtest_task.done()
        await c.async_refresh()
        states.append(snapshot.plain(_state(c)))
        freezer.move_to(times[4])
        await c.async_refresh()
        states.append(snapshot.plain(_state(c)))
        answers["morning"] = await _ws_answers(hass, client)
        await hass.async_block_till_done()
    data = c.data
    assert c.band and data.load and data.battery and data.plan
    # per flexible consumer: best windows as timestamps, and "start now" by its own or the default threshold
    reg = er.async_get(hass)
    for sid, threshold in (("washer", 70), ("dryer", 50)):
        p = data.plan[sid]
        for day in ("today", "tomorrow"):
            state = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, f"{sid}_best_{day}"))
            w = p[day]
            assert state.state == ("unknown" if w is None else dt_util.utc_from_timestamp(w.start).isoformat()), state
        now = hass.states.get(reg.async_get_entity_id("binary_sensor", DOMAIN, f"{sid}_start_now"))
        assert now.attributes["threshold"] == threshold
        assert now.state == ("on" if plan.start_now(p["now"], p["today"], threshold / 100) else "off")
    # hourly series for tariff and charge planners: P10 / P90 per hour, grid and feed-in per hour of the outlook
    eid = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_energy_tomorrow")
    attrs = hass.states.get(eid).attributes
    assert set(attrs["hourly_p10"]) == set(attrs["hourly_p90"]) and attrs["hourly_p10"]
    assert all(attrs["hourly_p10"][k] <= attrs["hourly_p90"][k] for k in attrs["hourly_p10"])
    attrs = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_battery_lowest_soc_48h")).attributes
    assert attrs["grid_hourly"] and set(attrs["grid_hourly"]) == set(attrs["fed_in_hourly"])
    assert len(attrs["grid_hourly"]) == len(data.battery["ahead"].hours)
    # with plan: the outlook beside the one without; a changed plan is computed again without a refresh
    plan_charge = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_battery_grid_charge_48h_plan")
    assert "plan" not in data.battery and float(hass.states.get(plan_charge).state) == 0     # its windows are over
    assert answers["midday"]["today"]["battery"]["plan"]["windows"]                # at midday they were ahead
    hass.states.async_set("sensor.akku_plan", "on", {"plan": [
        {"start": local(2026, 6, 11, 20, 0).isoformat(), "end": local(2026, 6, 11, 22, 0).isoformat(), "mode": "charge",
         "power_w": 1000}]})
    async_fire_time_changed(hass, times[4] + timedelta(seconds=3))
    await hass.async_block_till_done()
    state = hass.states.get(plan_charge)
    assert float(state.state) > 0 and [c["start"] for c in state.attributes["charges"]] == [
        dt_util.as_local(local(2026, 6, 11, 20, 0)).isoformat()]
    hass.states.async_set("sensor.akku_plan", "on", {"plan": [{"start": "20:00", "end": "22:00", "mode": "charge"}]})
    async_fire_time_changed(hass, times[4] + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert float(hass.states.get(plan_charge).state) == 0
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"battery_plan_invalid_{next(iter(c.batteries))}")
    # grid energy until the charge start, and the state of charge that would cover it
    state = hass.states.get(reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_grid_until_charge_start"))
    st = data.battery["storage"]
    assert float(state.state) == round(data.battery["sim"].grid_wh / 1000, 3)
    assert state.attributes["missing_soc"] == round(data.battery["sim"].grid_wh / (st.capacity_wh / 100 * st.efficiency ** 0.5), 1)
    for part in ("replay", "holdout"):
        assert c.pv_backtest[part]["total"]["status"] == "ok", c.pv_backtest
        assert set(c.pv_backtest[part]["arrays"]) == {"S", "EW"}
    assert c._store_data()["pv_backtest"] == c.pv_backtest
    assert c.last_learning_seconds is not None and c._store_data()["last_learning_seconds"] == c.last_learning_seconds
    assert c.load_events is not None and all(c.consumer_models.values())
    midday, morning = snapshot.steps([answers["midday"], answers["morning"]])
    snapshot.check("pinned", {"states": snapshot.steps(states), "answers": {"midday": midday, "morning": morning}},
                   request.config.getoption("--update-snapshots"))


async def test_nightly_backtest_runs_on_its_own(hass: HomeAssistant, hass_ws_client) -> None:
    """It produces a result that survives a restart, and a failure leaves learning and the last result alone."""
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)

    async def fake_stats(_hass, ids, _start, kind, period="hour", end=None):
        return _statistics(site, 30) if kind == "mean" and period == "hour" else {}

    async def fake_factors(_hass, ids):
        return {i: 1.0 for i in ids}

    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})), \
         patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors), \
         patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats), \
         patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        entry = result["result"]
        await hass.async_block_till_done()
        await system_flow(hass, entry, *INVERTER, "add_array", ARRAY)
        c = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert await c.async_learn() and c._backtest_task is None        # a manual learning run does not start it

        with patch("custom_components.noxcast.backtest.run", side_effect=RuntimeError("boom")):
            c.last_learning = None
            await c._async_nightly(dt_util.now())
            await c._backtest_task
        assert c.pv_backtest is None and c.last_learning is not None and c.last_learning_error is None and c.learned

        await c._async_nightly(dt_util.now())
        await c._backtest_task
        res = c.pv_backtest
        assert res["holdout"]["total"] == {"status": "not_enough_data", "reason": "no_satellite", "days": 0, "needed": 0}
        assert res["replay"]["total"]["status"] == "not_enough_data"     # nothing archived yet

        with patch("custom_components.noxcast.backtest.run", side_effect=RuntimeError("boom")):
            await c._async_nightly(dt_util.now())
            await c._backtest_task
        assert c.pv_backtest is res                                      # the last result stays

        client = await hass_ws_client(hass)
        await client.send_json_auto_id({"type": f"{DOMAIN}/backtest"})
        msg = await client.receive_json()
        assert msg["success"] and msg["result"]["v"] == WS_SCHEMA_VERSION
        answer = msg["result"]["entries"][0]
        assert answer["arrays"][0]["name"] == "Roof" and answer["holdout"]["total"]["reason"] == "no_satellite"
        assert "seconds" not in answer

        await c._store.async_save(c._store_data())                       # a restart reads it back
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        again = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert again.pv_backtest == json.loads(json.dumps(res)) and again.last_learning_seconds == c.last_learning_seconds

        # learned state in another format is relearned; a store from before the version counts as version 1
        for version, kept in ((model.LEARNED_VERSION + 1, False), (None, model.LEARNED_VERSION == 1)):
            stored = again._store_data()
            stored["learned_version"] = version
            if version is None:
                del stored["learned_version"]
            await again._store.async_save(stored)
            with patch("custom_components.noxcast.coordinator.NoxcastCoordinator.async_learn", AsyncMock(return_value=True)) as learn:
                assert await hass.config_entries.async_reload(entry.entry_id)
                await hass.async_block_till_done()
            again = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
            assert bool(again.learned) is kept and learn.called is not kept, version
            if not kept:
                assert await again.async_learn() and again.learned


async def test_weather_model_comparison_waits_only_after_success(hass: HomeAssistant, hass_ws_client) -> None:
    """A run asks once per model, skips a model Open-Meteo refuses, stops at the request limit, and only a usable
    result starts the waiting time."""

    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)

    async def fake_stats(_hass, ids, _start, kind, period="hour", end=None):
        return _statistics(site, 30) if kind == "mean" and period == "hour" else {}

    async def fake_factors(_hass, ids):
        return {i: 1.0 for i in ids}

    asked: list[str] = []

    async def previous_runs(_hass, _lat, _lon, name, _start, _end):
        asked.append(name)
        if name == "gfs_seamless":
            raise SourceError("previous-runs-api.open-meteo.com answered 400 No data", 400)
        if name == limit_at:
            raise SourceError("previous-runs-api.open-meteo.com answered 429 Daily API request limit exceeded", 429, True)
        return _clear_hours(site, dt_util.start_of_local_day().timestamp() - 30 * 86400, 30 * 24)

    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})),          patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors),          patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats),          patch("custom_components.noxcast.coordinator.async_archive_weather", return_value=({}, {})) as archive,          patch("custom_components.noxcast.coordinator.async_previous_runs", side_effect=previous_runs),          patch("custom_components.noxcast.coordinator.COMPARE_PAUSE", 0):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        entry = result["result"]
        await hass.async_block_till_done()
        c = entry.runtime_data
        assert c.compare_blocked() == ("not_learned", None)
        await system_flow(hass, entry, *INVERTER, "add_array", ARRAY)
        c = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert await c.async_learn()
        client = await hass_ws_client(hass)

        # the request limit stops the run at once; nothing is stored and it may be repeated
        limit_at, archive.call_count = "ecmwf_ifs025", 0
        await client.send_json_auto_id({"type": f"{DOMAIN}/compare_weather_models"})
        assert (await client.receive_json())["result"]["started"] is True
        await c._compare_task
        assert asked == ["icon_seamless", "ecmwf_ifs", "ecmwf_ifs025"]
        assert c.model_compare is None and c.compare_state["limited"] is True and not c.compare_state["running"]
        assert "429" in c.compare_state["error"] and c.compare_blocked() == (None, None)

        # too few days: a result, but no waiting time
        limit_at, asked[:] = None, []
        assert c.async_start_compare() is None
        await c._compare_task
        assert asked == c.compare_candidates and archive.call_count == 0          # no learning archives fetched
        assert c.model_compare["status"] == "not_enough_data" and c.compare_blocked() == (None, None)
        skipped = {s["model"]: s for s in c.model_compare["skipped"]}
        assert skipped["gfs_seamless"]["error"].endswith("400 No data")

        # a usable result starts the waiting time, also after a restart
        with patch("custom_components.noxcast.hindcast.MIN_DAYS", 20):
            assert c.async_start_compare() is None
            await c._compare_task
        assert c.model_compare["status"] == "ok" and c.model_compare["current"] == ["icon_seamless", "ecmwf_ifs"]
        reason, until = c.compare_blocked()
        assert reason == "cooldown" and until == pytest.approx(c.model_compare["computed_at"] + 7 * 86400)
        await client.send_json_auto_id({"type": f"{DOMAIN}/compare_weather_models"})
        assert (await client.receive_json())["result"] == {"v": WS_SCHEMA_VERSION, "started": False, "reasons": ["cooldown"]}
        await client.send_json_auto_id({"type": f"{DOMAIN}/weather_models"})
        answer = (await client.receive_json())["result"]["entries"][0]
        assert answer["blocked"] == "cooldown" and answer["result"]["status"] == "ok" and answer["state"]["error"] is None
        assert "icon_d2" not in answer["candidates"] and answer["current"] == ["icon_seamless", "ecmwf_ifs"]

        await c._store.async_save(c._store_data())
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        again = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert again.model_compare == json.loads(json.dumps(c.model_compare)) and again.compare_blocked()[0] == "cooldown"

        # other models chosen since: the comparison may run for them; too few days do not replace the usable result
        hass.config_entries.async_update_entry(entry, options={**entry.options, "weather_models": ["gfs_seamless"]})
        await hass.async_block_till_done()
        c = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert c.model_compare["status"] == "ok" and c.compare_blocked() == (None, None)
        usable = c.model_compare
        assert c.async_start_compare() is None
        await c._compare_task
        assert c.model_compare is usable and c.compare_state["error"].startswith("not_enough_data")


async def test_old_array_entry_loads_unchanged(hass: HomeAssistant) -> None:
    """An array stored before orientations existed keeps its geometry and geometry key (no relearning)."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            data={"soc_full_pct": 95},
                            subentries_data=[config_entries.ConfigSubentryData(
                                data=ARRAY, subentry_type="array", title="Roof", unique_id=None)])
    entry.add_to_hass(hass)
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    coordinator = entry.runtime_data
    sub_id, arr = next(iter(coordinator.arrays.items()))
    assert arr.geometry == model.ArrayGeometry(30.0, 180.0, 1000.0)
    assert coordinator._geometry_key(sub_id) == [ARRAY["power_sensors"], 30.0, 180.0, 1000.0, None, None,
                                                 True, True, model.HEATING_K]       # satellite filter on since 1.10


async def test_migration_to_systems(hass: HomeAssistant, hass_ws_client) -> None:
    from custom_components.noxcast.store import parts as store_parts

    """1.4 -> 1.5: every array and battery gets its system; the batteries compute as before, entities stay."""
    from homeassistant.helpers import issue_registry as ir
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    hass.states.async_set("sensor.soc", "50", {"unit_of_measurement": "%"})
    hass.states.async_set("sensor.soc2", "40", {"unit_of_measurement": "%"})
    entry = MockConfigEntry(
        domain=DOMAIN, version=1, minor_version=4, unique_id=DOMAIN, title="Noxcast",
        data={"feed_in": True, "soc_sensors": ["sensor.soc", "sensor.shed"]},
        subentries_data=[config_entries.ConfigSubentryData(data=d, subentry_type=kind, title=d["name"], unique_id=None,
                                                           subentry_id=sid) for sid, kind, d in (
            ("roof", "array", ARRAY),
            ("balcony", "array", {**ARRAY, "name": "Balcony", "power_sensors": ["sensor.pv3"]}),
            ("b1", "battery", {"name": "Balcony battery", "soc_sensor": "sensor.soc", "capacity": 2, "coupling": "dc",
                               "array": "balcony", "output_limit_w": 1600, "max_soc": 100, "min_soc": 0, "reserve": 0}),
            ("b2", "battery", {"name": "Cellar battery", "soc_sensor": "sensor.soc2", "capacity": 5, "coupling": "dc",
                               "max_soc": 100, "min_soc": 0, "reserve": 0}))])
    entry.add_to_hass(hass)
    # an entity of the balcony array that the platform does not create again (e.g. renamed by the user before):
    # it must move with the array, not be deleted
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, config_subentry_id="balcony",
                                                    identifiers={(DOMAIN, "balcony")})
    legacy = er.async_get(hass).async_get_or_create("sensor", DOMAIN, "balcony_legacy", config_entry=entry,
                                                    config_subentry_id="balcony", device_id=device.id)
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.minor_version == 11 and entry.data["feed_in_mode"] == "free" and "feed_in" not in entry.data
    kept = er.async_get(hass).async_get(legacy.entity_id)
    assert kept is not None and kept.id == legacy.id and kept.config_subentry_id in entry.subentries
    assert dr.async_get(hass).async_get(device.id).config_subentry_id == kept.config_subentry_id
    units = {u.capacity_wh: u for u in entry.runtime_data._battery_units()}
    assert units[2000].output_w == 1600 and units[2000].arrays == ("balcony",)       # as before the migration
    assert units[5000].output_w is None and units[5000].arrays == ()
    assert len(entry.runtime_data.systems) == 4             # roof, balcony with battery, cellar battery, the parent
    # 1.6: one entry per system of the top level (roof, the parent), everything else inside
    assert sorted(s.title for s in entry.subentries.values()) == ["Batteries", "Roof"]
    assert {"roof", "balcony", "b1", "b2"} <= set(store_parts(entry)) and "balcony" not in entry.subentries
    # the cellar battery charges before an output, but no array is known for it: a repair asks
    assert ir.async_get(hass).async_get_issue(DOMAIN, "battery_without_pv_b2") is not None
    assert ir.async_get(hass).async_get_issue(DOMAIN, "battery_without_pv_b1") is None
    # 1.8: the household's old battery sensors go; one that no battery has waits for its battery
    assert "soc_sensors" not in entry.data and entry.data["unentered_soc_sensors"] == ["sensor.shed"]
    old = ir.async_get(hass).async_get_issue(DOMAIN, "unentered_soc")
    assert old is not None and old.translation_placeholders == {"site": "", "sensors": "sensor.shed"}

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "noxcast/installation"})
    msg = await client.receive_json()
    assert msg["success"] and msg["result"]["v"] == WS_SCHEMA_VERSION
    tree = msg["result"]["entries"][0]
    assert tree["feed_in"] == "free"
    names = {s["name"]: s for s in tree["systems"]}
    assert set(names) == {"Roof", "Batteries"}
    assert [c["name"] for c in names["Batteries"]["children"]] == ["Balcony battery", "Cellar battery"]
    assert names["Batteries"]["children"][0]["arrays"][0]["name"] == "Balcony"
    # the flow diagram, in the language asked for
    await client.send_json_auto_id({"type": "noxcast/installation", "language": "de"})
    diagram = (await client.receive_json())["result"]["entries"][0]["diagram"]
    assert diagram.startswith("<svg") and 'data-node="house"' in diagram and "Netz" in diagram
    # move the balcony array to the roof system; the answer is the installation as it is now
    roof = next(s["id"] for s in tree["systems"] if s["name"] == "Roof")
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        await client.send_json_auto_id({"type": "noxcast/move_part", "entry_id": entry.entry_id, "part": "balcony",
                                        "to": roof})
        msg = await client.receive_json()
        assert msg["success"] and parts_of(hass, entry, "array")["balcony"]["system"] == roof
        # stored in the roof's entry now, and its entities went with it
        from homeassistant.helpers import entity_registry as er
        assert "balcony" in entry.subentries[roof].data["parts"]
        balcony = [e for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
                   if e.unique_id.startswith("balcony")]
        assert balcony and all(e.config_subentry_id == roof for e in balcony)
        moved = msg["result"]["entries"][0]
        assert [a["name"] for a in next(s for s in moved["systems"] if s["id"] == roof)["arrays"]] == ["Balcony", "Roof"]
        await hass.async_block_till_done()
    assert entry.state is config_entries.ConfigEntryState.LOADED
    # not into the parent of the batteries: it has subsystems
    parent = next(s["id"] for s in tree["systems"] if s["name"] == "Batteries")
    await client.send_json_auto_id({"type": "noxcast/move_part", "entry_id": entry.entry_id, "part": "balcony",
                                    "to": parent})
    msg = await client.receive_json()
    assert not msg["success"] and msg["error"]["code"] == "not_possible"


async def test_later_days_follow_the_forecast_horizon(hass: HomeAssistant) -> None:
    """Days 3 to 6 get sensors only within forecast_days, disabled until the user turns them on."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            data={"soc_full_pct": 95, "forecast_days": 5},
                            subentries_data=[config_entries.ConfigSubentryData(
                                data=ARRAY, subentry_type="array", title="Roof", unique_id=None)])
    entry.add_to_hass(hass)
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    sub_id = next(iter(entry.runtime_data.arrays))
    reg = er.async_get(hass)
    for owner in (entry.entry_id, sub_id):
        for n, exists in ((3, True), (4, True), (5, False), (6, False)):
            entity_id = reg.async_get_entity_id("sensor", DOMAIN, f"{owner}_energy_day_{n}")
            assert (entity_id is not None) is exists, (owner, n)
            if exists:
                assert reg.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_expected_remaining_replaces_the_old_sensor(hass: HomeAssistant) -> None:
    """The rest of today is the rest of the expectation: new unique ID, the 0.1.0 entities are removed."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    entry = MockConfigEntry(domain=DOMAIN, version=1, minor_version=3, unique_id=DOMAIN, title="Noxcast",
                            data={"soc_full_pct": 95},
                            subentries_data=[config_entries.ConfigSubentryData(
                                data=ARRAY, subentry_type="array", title="Roof", unique_id=None)])
    entry.add_to_hass(hass)
    reg = er.async_get(hass)
    sub_id = next(iter(entry.subentries))
    old = [reg.async_get_or_create("sensor", DOMAIN, f"{owner}_energy_remaining_today", config_entry=entry,
                                   config_subentry_id=sid).entity_id
           for owner, sid in ((entry.entry_id, None), (sub_id, sub_id))]
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert all(reg.async_get(entity_id) is None for entity_id in old)
    for owner in (entry.entry_id, sub_id):
        assert reg.async_get_entity_id("sensor", DOMAIN, f"{owner}_energy_expected_remaining_today") is not None


async def test_reconfigure_reloads_once(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    """The update listener reloads after a reconfigure; the flow must not reload as well (an error from HA 2026.12)."""
    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        entry = result["result"]
        await hass.async_block_till_done()
        assert "soc_sensors" not in entry.data                  # a new entry has no old battery sensors
        # an old sensor the migration found no battery for stays while its repair holds
        hass.config_entries.async_update_entry(entry, data={**entry.data, "unentered_soc_sensors": ["sensor.shed"]})
        await hass.async_block_till_done()

        reload = hass.config_entries.async_reload
        with patch.object(hass.config_entries, "async_reload", wraps=reload) as reloads:
            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {"forecast_days": 4})
            await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    assert entry.data["forecast_days"] == 4 and entry.data["unentered_soc_sensors"] == ["sensor.shed"]
    assert entry.state is config_entries.ConfigEntryState.LOADED
    assert reloads.call_count == 1
    # asyncio left out: on a slow machine it warns about a task that took long, by name, and Home Assistant names the
    # reload's task "config entry update listener …"
    logged = [caplog.handler.format(r) for r in caplog.records if r.name != "asyncio"]        # with tracebacks
    assert logged and not [text for text in logged if "update listener" in text]


async def test_open_meteo_failure_is_retried_and_logged_once(hass: HomeAssistant, caplog, freezer) -> None:
    import logging

    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    freezer.move_to(dt_util.start_of_local_day() + timedelta(hours=12, minutes=5))   # away from the :00/:30 refresh
    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    fetch = AsyncMock(return_value=(weather, {}))
    with patch("custom_components.noxcast.coordinator.async_open_meteo", fetch), \
         patch("custom_components.noxcast.coordinator.random.uniform", return_value=90.0):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        coordinator = result["result"].runtime_data
        await hass.async_block_till_done()
        caplog.set_level(logging.INFO, logger="custom_components.noxcast")

        def warnings():
            return [r for r in caplog.records if r.levelno >= logging.WARNING and "Open-Meteo" in r.getMessage()]

        fetch.side_effect = RuntimeError("503 Service Unavailable")
        calls = fetch.await_count
        await coordinator.async_refresh()
        assert coordinator.last_update_success and not warnings()      # the last answer stands in, retry pending
        await coordinator.async_refresh()                               # another failure before the retry: no warning
        calls += 1
        assert not warnings()
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=91))
        await hass.async_block_till_done()
        assert fetch.await_count == calls + 2 and len(warnings()) == 1
        await coordinator.async_refresh()                               # still down: no retry, no second warning
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=200))
        await hass.async_block_till_done()
        assert fetch.await_count == calls + 3 and len(warnings()) == 1

        fetch.side_effect = None
        await coordinator.async_refresh()
        assert "Open-Meteo answers again" in caplog.text
        fetch.side_effect = RuntimeError("503")
        await coordinator.async_refresh()                               # a new outage: retried again, not logged
        assert len(warnings()) == 1 and coordinator._weather_retry is not None
        await hass.config_entries.async_unload(result["result"].entry_id)
        assert coordinator._weather_retry is None


async def test_energy_since_reads_the_counter_history(hass: HomeAssistant) -> None:
    """The run energy of a meter that keeps counting comes from its value at the program start."""
    from types import SimpleNamespace

    from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

    from custom_components.noxcast.coordinator import NoxcastCoordinator
    from custom_components.noxcast import load as lf

    start = dt_util.utcnow().timestamp() - 1
    for value in ("51.6", "unknown", "51.8", "52.1"):
        hass.states.async_set("sensor.meter", value, {"unit_of_measurement": "kWh"})
    await async_wait_recording_done(hass)
    values = await NoxcastCoordinator._async_energy_since(SimpleNamespace(hass=hass), "sensor.meter", start)
    assert values == [51_600.0, 51_800.0, 52_100.0]
    assert lf.run_energy(52_100.0, values) == 500.0
    assert await NoxcastCoordinator._async_energy_since(SimpleNamespace(hass=hass), "sensor.none", start) == []


async def test_rare_settings_sit_in_sections_and_are_stored_flat(hass: HomeAssistant) -> None:
    """The household's feed-in limit and a system's fixed power, deviation and phases sit in sections that open
    where they hold a value; what they hold is stored at the top level, and a missing value shows on top."""
    import probatio
    from homeassistant.helpers import config_validation as cv

    weather = [model.WeatherHour(dt_util.utcnow().timestamp(), 100.0)]
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        missing = await hass.config_entries.flow.async_configure(result["flow_id"], {"feed_in_mode": "percent"})
        assert missing["errors"] == {"base": "feed_in_pct_needed"}
        entry = (await hass.config_entries.flow.async_configure(
            result["flow_id"], {"feed_in_mode": "percent", "feed_in_limit": {"feed_in_limit_pct": 60}}))["result"]
        assert entry.data["feed_in_limit_pct"] == 60 and "feed_in_limit" not in entry.data
        await hass.async_block_till_done()

        settings = await system_flow(hass, entry, {"name": "Stream", "template": "coupled"})
        fields = probatio.to_field_list(settings["data_schema"], custom_serializer=cv.custom_serializer)
        assert {f["name"]: f["expanded"] for f in fields if f.get("type") == "expandable"} == {
            "fixed": False, "deviation": False, "phases": False}
        assert {"regulation", "balance", "output_limit_w"} <= {f["name"] for f in fields}
        wrong = await hass.config_entries.subentries.async_configure(settings["flow_id"], {"regulation": "fixed"})
        assert wrong["errors"] == {"base": "fixed_power_needed"}
        menu = await hass.config_entries.subentries.async_configure(settings["flow_id"], {
            "regulation": "fixed", "fixed": {"fixed_power_w": 300}, "deviation": {"own_feed_in": "export"}})
        assert menu["type"] is FlowResultType.MENU
        await hass.async_block_till_done()
    stream = next(d for d in parts_of(hass, entry, "system").values() if d["name"] == "Stream")
    assert stream["fixed_power_w"] == 300 and stream["own_feed_in"] == "export" and "deviation" not in stream


async def test_an_archive_outage_skips_learning_and_later_runs_fetch_only_new_hours(hass: HomeAssistant) -> None:
    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)

    async def fake_stats(_hass, ids, _start, kind, period="hour"):
        return _statistics(site, 30) if kind == "mean" and period == "hour" else {}

    async def fake_factors(_hass, ids):
        return {i: 1.0 for i in ids}

    asked = []

    async def fake_weather(*args):
        asked.append(args[-3])
        a, b = args[-3].timestamp(), args[-2].timestamp()
        return {t: 15.0 for t in range(int(a - a % 3600), int(b), 3600)}, {}

    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    models = {"icon_seamless": weather, "ecmwf_ifs": weather}
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, models)), \
         patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors), \
         patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats), \
         patch("custom_components.noxcast.coordinator.async_archive_weather", side_effect=fake_weather) as archive:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        entry = (await hass.config_entries.flow.async_configure(result["flow_id"], {}))["result"]
        await hass.async_block_till_done()
        await system_flow(hass, entry, *INVERTER, "add_array", ARRAY)
        c = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert await c.async_learn()
        learned = dict(c.learned)
        assert all(la.temp_source != "none" for la in learned.values())

        archive.side_effect = SourceError("archive answered 500", 500)
        calls = archive.call_count
        with patch("custom_components.noxcast.coordinator.ARCHIVE_RETRY", (0, 0)):
            assert not await c.async_learn()
            assert archive.call_count == calls + 3                   # asked twice again
            # an export or the day view does not wait for a retry
            end = dt_util.utcnow()
            await c._async_archives(end - timedelta(days=30), end, record=False)
            assert archive.call_count == calls + 4
        assert c.learned == learned                                  # nothing relearned without temperature
        assert "temperature archive unavailable" in c.last_learning_error and "temperature" in c.archive_errors

        # a refusal is not asked again
        archive.side_effect = SourceError("archive answered 400", 400)
        calls = archive.call_count
        assert not await c.async_learn() and archive.call_count == calls + 1

        # reloaded during the pause: the run ends there and leaves the copy as it is
        def unloaded(*args):
            c._unloaded = True
            raise SourceError("archive answered 502", 502)

        archive.side_effect = unloaded
        calls, copies = archive.call_count, dict(c.weather_archive)
        with patch("custom_components.noxcast.coordinator.ARCHIVE_RETRY", (0, 0)), \
             patch.object(c._weather_store, "async_delay_save") as saved, \
             patch.object(c, "_prune_frozen") as pruned:
            await c._async_nightly(dt_util.utcnow())
        assert archive.call_count == calls + 1 and c.weather_archive == copies
        assert not saved.called and not pruned.called and c.learned == learned
        c._unloaded = False

        # one failed answer no longer costs the night
        def once(*args):
            archive.side_effect = fake_weather
            raise SourceError("archive answered 502", 502)

        archive.side_effect = once
        asked.clear()
        calls = archive.call_count
        with patch("custom_components.noxcast.coordinator.ARCHIVE_RETRY", (0, 0)):
            assert await c.async_learn()
        assert archive.call_count == calls + 2
        assert c.last_learning_error is None and c.archive_errors == {}
        # only the latest days again, not the two years of history
        assert dt_util.utcnow() - asked[0] < timedelta(days=16)
        await hass.async_block_till_done()


async def test_a_satellite_archive_that_keeps_failing_no_longer_holds_learning_back(hass: HomeAssistant) -> None:
    """Right after the satellite is switched on there is no local copy: the history is fetched in pieces, each kept
    as it arrives, and after a few nights in a row without any of the archive learning goes on without it.

    Deterministic on purpose: the clock stays put (moving it fires the nightly timer), a night passes by ageing the
    copy's failure mark, and every run waits for the background tasks around it (initial learning, refresh), so
    the requests seen are those of the run itself. The counting rules have their own tests (test_archivecache)."""
    from custom_components.noxcast import archivecache as ac

    site = solar.Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))
    weather = _clear_hours(site, dt_util.start_of_local_day().timestamp(), 72)

    async def fake_stats(_hass, ids, _start, kind, period="hour"):
        return _statistics(site, 30) if kind == "mean" and period == "hour" else {}

    async def fake_factors(_hass, ids):
        return {i: 1.0 for i in ids}

    async def fake_weather(*args):
        a, b = args[-3].timestamp(), args[-2].timestamp()
        return {t: 15.0 for t in range(int(a - a % 3600), int(b), 3600)}, {}

    asked: list[tuple[datetime, datetime]] = []
    answered = [None]                  # how many requests of a run answer; None: all

    async def fake_satellite(*args):
        a, b = args[-3], args[-2]
        asked.append((a, b))
        if answered[0] is not None and len(asked) > answered[0]:
            raise TimeoutError
        return {t: 500.0 for t in range(int(a.timestamp() - a.timestamp() % 3600), int(b.timestamp()), 3600)}

    async def learn() -> tuple[bool, list]:
        """One learning run and the satellite requests it made."""
        await hass.async_block_till_done(wait_background_tasks=True)
        asked.clear()
        ok = await c.async_learn()
        calls = list(asked)
        await hass.async_block_till_done(wait_background_tasks=True)
        return ok, calls

    def copy() -> dict:
        return c.weather_archive["satellite"]

    def next_night() -> None:
        copy()["failed_at"] -= ac.NIGHT_GAP

    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    models = {"icon_seamless": weather, "ecmwf_ifs": weather}
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, models)),          patch("custom_components.noxcast.coordinator.async_power_factors", side_effect=fake_factors),          patch("custom_components.noxcast.coordinator.async_hourly_statistics", side_effect=fake_stats),          patch("custom_components.noxcast.coordinator.async_archive_weather", side_effect=fake_weather),          patch("custom_components.noxcast.coordinator.async_archive_irradiance", side_effect=fake_satellite), \
         patch("custom_components.noxcast.coordinator.ARCHIVE_RETRIES", 0):       # retries have their own test
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        entry = (await hass.config_entries.flow.async_configure(result["flow_id"], {}))["result"]
        await hass.async_block_till_done()
        hass.config_entries.async_update_entry(entry, options={**entry.options, "satellite": True})
        await hass.async_block_till_done()
        await system_flow(hass, entry, *INVERTER, "add_array", ARRAY)
        c = hass.config_entries.async_get_entry(entry.entry_id).runtime_data
        assert (await learn())[0] and c.learned
        c.weather_archive.pop("satellite")                  # as right after the update: learned, but no copy yet

        # every request times out: the first nights keep the learned state, a relearn the same night counts none
        answered[0] = 0
        for night in range(1, ac.GIVE_UP_NIGHTS):
            for _ in range(2):
                ok, calls = await learn()
                assert not ok and len(calls) == 1 and "satellite archive unavailable" in c.last_learning_error
            key = copy()["key"]
            assert ac.failed_nights(copy(), key) == night and not ac.series(copy(), "ghi")
            next_night()
        ok, calls = await learn()
        assert ok and len(calls) == 1 and c.last_learning_error is None
        assert c.archive_errors["satellite"].endswith(
            f"unavailable for {ac.GIVE_UP_NIGHTS} nights, learning runs without this archive")

        # the next night only the first piece comes: it is kept, the count starts anew, and learning waits again
        next_night()
        answered[0] = 1
        ok, calls = await learn()
        assert not ok and len(calls) == 2
        first_start, first_end = calls[0]
        assert first_end - first_start == timedelta(days=ac.CHUNK_DAYS) and calls[1][0] == first_end
        kept = ac.series(copy(), "ghi")
        assert min(kept) >= first_start.timestamp() - 3600 and max(kept) < first_end.timestamp()
        assert ac.failed_nights(copy(), key) == 0
        # another run the same night that gets nothing does not count the night as failed
        answered[0] = 0
        assert not (await learn())[0] and ac.failed_nights(copy(), key) == 0

        # all pieces answer: the next night continues after the kept piece instead of starting over
        next_night()
        answered[0] = None
        ok, calls = await learn()
        assert ok and c.archive_errors == {} and c.last_learning_error is None
        assert calls[0][0] == dt_util.utc_from_timestamp(max(kept) - max(kept) % 86400 - ac.REFRESH_DAYS * 86400)
        assert len(calls) > 1 and all(b - a <= timedelta(days=ac.CHUNK_DAYS) for a, b in calls)
        assert all(calls[i][1] == calls[i + 1][0] for i in range(len(calls) - 1))
        assert min(ac.series(copy(), "ghi")) == min(kept) and ac.failed_nights(copy(), key) == 0


async def test_energy_dashboard_gets_past_forecasts(hass: HomeAssistant, freezer) -> None:
    """Past days come from the archive, from today on the current forecast counts; midnight adds the day that ended."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    freezer.move_to("2026-06-22 10:00:00+00:00")
    today = dt_util.start_of_local_day()

    def stored(day: datetime, wh: float) -> dict:
        return {"issued": None, "hours": {str(int(day.timestamp()) + h * 3600): {"ghi": 1.0, "forecast": {"a": wh, "b": 1.0}}
                                          for h in range(24)}}

    def iso(day: datetime) -> str:
        return dt_util.as_utc(day + timedelta(hours=12)).isoformat()

    yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    assert await energy.async_get_solar_forecast(hass, entry.entry_id) is None        # not loaded yet
    entry.runtime_data = c = SimpleNamespace(
        forecast_archive={d.date().isoformat(): stored(d, wh) for d, wh in ((yesterday, 100.0), (today, 200.0))},
        past_wh_hours=None, data=SimpleNamespace(total={(today + timedelta(hours=12)).timestamp(): 300.4}))
    hours = (await energy.async_get_solar_forecast(hass, entry.entry_id))["wh_hours"]
    assert hours[iso(yesterday)] == 101 and hours[iso(today)] == 300
    assert list(hours) == sorted(hours) and len(hours) == 25

    freezer.move_to("2026-06-23 10:00:00+00:00")
    c.data = SimpleNamespace(total={(tomorrow + timedelta(hours=12)).timestamp(): 400.0})
    hours = (await energy.async_get_solar_forecast(hass, entry.entry_id))["wh_hours"]
    assert hours[iso(today)] == 201 and hours[iso(tomorrow)] == 400


async def test_a_verdict_against_the_rule_for_low_cloud_takes_it_out_of_the_forecast(hass: HomeAssistant, freezer) -> None:
    """The rule (lowcloud.py) lowers the forecast and its single models until the learning run switches it off."""
    await hass.config.async_update(latitude=51.0, longitude=10.0, time_zone="Europe/Berlin")
    day = dt_util.start_of_local_day(date(2026, 11, 17))
    freezer.move_to(day + timedelta(hours=8))
    site = solar.Site(51.0, 10.0, float(hass.config.elevation or 0))
    weather = [replace(w, low=100.0) for w in _clear_hours(site, day.timestamp(), 72)]
    with patch("custom_components.noxcast.coordinator.async_open_meteo", return_value=(weather, {"a": weather, "b": weather})):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
        c = result["result"].runtime_data

        def noon() -> tuple:
            (w,) = [w for w in c.data.weather if w.start == (day + timedelta(hours=12)).timestamp()]
            (h,) = [h for h in c.forecast_archive[(day + timedelta(days=1)).date().isoformat()]["hours"].items()
                    if float(h[0]) == (day + timedelta(hours=36)).timestamp()]
            return w.reported is not None, "reported" in h[1], "reported" in h[1]["alt"]["a"]
        assert c.low_cloud is None and noon() == (True, True, True)
        c.low_cloud = {"version": 2, "active": False, "days": 60, "needed": 45, "without": 0.24, "with": 0.28, "worse": 0.99}
        await c.async_refresh()
        assert noon() == (False, False, False)
        assert c._store_data()["low_cloud"] == c.low_cloud
