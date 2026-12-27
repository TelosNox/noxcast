"""Several sites in one Home Assistant: an entry each, apart in data, entities and repairs; one site sees none of it."""
from __future__ import annotations

import asyncio
import re
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.noxcast import band as bd
from custom_components.noxcast import diagnostics, issues, model, sites
from custom_components.noxcast.const import DOMAIN
from custom_components.noxcast.coordinator import NoxcastCoordinator
from test_integration import ARRAY, INVERTER, system_flow

pytestmark = pytest.mark.usefixtures("recorder_mock", "enable_custom_integrations")

HUT = {"site_name": "Holiday home", "location": {"latitude": 47.0, "longitude": 11.0}}
CO = "custom_components.noxcast.coordinator."


@pytest.fixture(autouse=True)
def sources():
    """No network: the forecast is overcast, the archives are empty, a place is 600 m high."""
    start = dt_util.start_of_local_day().timestamp()
    weather = [model.WeatherHour(start + h * 3600, 0.0) for h in range(72)]
    with patch(CO + "async_open_meteo", return_value=(weather, {"icon_seamless": weather})) as forecast, \
         patch(CO + "async_ensemble", return_value={}), \
         patch(CO + "async_archive_irradiance", return_value={}), \
         patch(CO + "async_archive_weather", return_value=({}, {})), \
         patch(CO + "async_power_factors", return_value={}), \
         patch(CO + "async_hourly_statistics", return_value={}), \
         patch("custom_components.noxcast.config_flow.async_elevation", return_value=600.0) as elevation:
        yield {"forecast": forecast, "elevation": elevation}


async def add(hass: HomeAssistant, *inputs: dict):
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    for data in inputs:
        res = await hass.config_entries.flow.async_configure(res["flow_id"], data)
    await hass.async_block_till_done()
    return res


async def reconfigure(hass: HomeAssistant, entry):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})


async def two(hass: HomeAssistant):
    return (await add(hass, {}))["result"], (await add(hass, HUT, {}))["result"]


async def ask(client, kind: str, **data):
    await client.send_json_auto_id({"type": f"{DOMAIN}/{kind}", **data})
    answer = await client.receive_json()
    assert answer["success"], answer
    return answer["result"]


async def test_one_site_meets_no_word_of_it(hass: HomeAssistant, hass_ws_client) -> None:
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert res["step_id"] == "user"                                    # the household at once, no site asked
    entry = (await hass.config_entries.flow.async_configure(res["flow_id"], {}))["result"]
    await hass.async_block_till_done()
    assert entry.title == "Noxcast" and entry.unique_id == DOMAIN and not sites.stored(entry)
    assert (await reconfigure(hass, entry))["step_id"] == "reconfigure"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issues.NO_ARRAYS).translation_placeholders == {"site": ""}
    client = await hass_ws_client(hass)
    assert [s["id"] for s in (await ask(client, "sites"))["sites"]] == [entry.entry_id]


async def test_a_further_site_has_its_own_place_names_and_data(hass: HomeAssistant, hass_ws_client, sources) -> None:
    home = (await add(hass, {}))["result"]
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert res["step_id"] == "site"
    res = await hass.config_entries.flow.async_configure(res["flow_id"], HUT)
    assert res["step_id"] == "user"                                    # then the household, as for the first one
    res = await hass.config_entries.flow.async_configure(res["flow_id"], {})
    assert res["description_placeholders"]["url"] == "/noxcast?section=installation&site=Holiday%20home"
    hut = res["result"]
    await hass.async_block_till_done()

    c = hut.runtime_data
    assert (c.site.latitude, c.site.longitude, c.site.altitude) == (47.0, 11.0, 600.0)
    assert home.runtime_data.site.latitude == hass.config.latitude
    assert {call.args[1:3] for call in sources["forecast"].call_args_list} == {
        (47.0, 11.0), (hass.config.latitude, hass.config.longitude)}

    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    for entry in (home, hut):
        await system_flow(hass, entry, *INVERTER, "add_array", ARRAY)
    ids = {e: {x.entity_id for x in er.async_entries_for_config_entry(er.async_get(hass), e.entry_id)} for e in (home, hut)}
    assert {"sensor.noxcast_forecast_today", "sensor.noxcast_roof_forecast_today"} <= ids[home]
    assert {"sensor.noxcast_holiday_home_forecast_today", "sensor.noxcast_holiday_home_roof_forecast_today"} <= ids[hut]

    client = await hass_ws_client(hass)
    assert (await ask(client, "sites"))["sites"] == [{"id": home.entry_id, "name": hass.config.location_name, "first": True},
                                                     {"id": hut.entry_id, "name": "Holiday home", "first": False}]
    here, there = await ask(client, "learned"), await ask(client, "learned", site=hut.entry_id)
    assert here["latitude"] == hass.config.latitude and there["latitude"] == 47.0
    assert len(here["arrays"]) == len(there["arrays"]) == 1 and here["arrays"][0]["id"] != there["arrays"][0]["id"]
    assert (await ask(client, "card_config", site=hut.entry_id))["weather"].startswith("weather.noxcast_holiday_home")
    assert [e["entry_id"] for e in (await ask(client, "installation", site=hut.entry_id))["entries"]] == [hut.entry_id]
    # a site that is gone is none, not another one
    assert await ask(client, "card_config", site="gone") is None


def places(text: str, *coordinates: float) -> list[str]:
    """The forms of the coordinates a text holds: in full, or rounded or cut to at least one decimal."""
    forms = {form for c in map(abs, coordinates) for n in range(1, 7)
             for form in (f"{c:.{n}f}", f"{int(c * 10**n) / 10**n:.{n}f}")}
    return sorted(f for f in forms if re.search(rf"(?<![\d.:]){re.escape(f)}(?!\d)", text))


# a fixed time: the download is full of times and of watts that follow the sun, and any of them can look like a
# coordinate ("11:30:47.03", "847.0") on some day
@pytest.mark.freeze_time("2026-06-21 19:05:30")
async def test_the_diagnostics_name_no_place(hass: HomeAssistant) -> None:
    hut_at, home_at = (47.318642, 11.274913), (hass.config.latitude, hass.config.longitude)
    home, hut = (await add(hass, {}))["result"], (await add(hass, {
        **HUT, "location": dict(zip(("latitude", "longitude"), hut_at))}, {}))["result"]
    for sensor in ARRAY["power_sensors"]:
        hass.states.async_set(sensor, "0", {"unit_of_measurement": "W", "state_class": "measurement"})
    for entry in (home, hut):
        await system_flow(hass, entry, *INVERTER, "add_array", ARRAY)
    assert (hut.runtime_data.site.latitude, hut.runtime_data.site.longitude) == hut_at
    assert places(str(dict(hut.data)), *hut_at) and "Holiday" in str(dict(hut.data))      # there is something to leave out

    for entry in (home, hut):
        data = await diagnostics.async_get_config_entry_diagnostics(hass, entry)
        assert data["own_site"] is (entry is hut) and data["arrays"] and data["forecast_archive"]
        text = str(data)
        assert "Holiday" not in text and hass.config.location_name not in text
        assert places(text, *hut_at, *home_at) == []


@pytest.mark.parametrize("leak", ["47.318642", "47.3186", "47.32", "47.31", "47.3", "-11.27", "[47.3, 11.3]", "at=47.32,11.27"])
def test_places_finds_a_coordinate_in_every_form(leak: str) -> None:
    assert places(f"{{'x': {leak}}}", 47.318642, -11.274913)


def test_places_takes_no_time_or_power_for_a_coordinate() -> None:
    assert places("11:30:47.318642 847.3 147.32 47.35 1.2026.47.3", 47.318642) == []


async def test_the_site_form_says_what_is_wrong(hass: HomeAssistant, sources) -> None:
    await two(hass)
    for given, error in (({**HUT, "site_name": " "}, {"site_name": "site_name_needed"}),
                         ({**HUT, "site_name": "holiday HOME"}, {"site_name": "site_name_taken"})):
        res = await add(hass, given)
        assert res["type"] is FlowResultType.FORM and res["step_id"] == "site" and res["errors"] == error
    sources["elevation"].side_effect = TimeoutError
    assert (await add(hass, {**HUT, "site_name": "Barn"}))["errors"] == {"elevation": "elevation_unavailable"}
    assert (await add(hass, {**HUT, "site_name": "Barn", "elevation": 12}))["step_id"] == "user"


async def test_a_site_can_be_renamed_and_moved(hass: HomeAssistant, sources) -> None:
    _, hut = await two(hass)
    hass.states.async_set("sensor.house", "1", {"unit_of_measurement": "W", "state_class": "measurement"})
    key = hut.runtime_data._site_key()
    res = await reconfigure(hass, hut)
    assert res["step_id"] == "reconfigure_site"
    sources["elevation"].return_value = 30.0
    res = await hass.config_entries.flow.async_configure(res["flow_id"], {
        "site_name": "Barn", "location": {"latitude": 52.0, "longitude": 11.0}, "elevation": 600.0})
    assert res["step_id"] == "reconfigure"
    res = await hass.config_entries.flow.async_configure(res["flow_id"], {"house_load": "sensor.house"})
    await hass.async_block_till_done()
    assert res["reason"] == "reconfigure_successful" and hut.title == "Barn" and hut.data["house_load"] == "sensor.house"
    assert hut.runtime_data.site.latitude == 52.0 and hut.runtime_data.site.altitude == 30.0   # looked up for the new place
    assert hut.runtime_data._site_key() != key                         # so what was learned there no longer counts


async def test_the_household_form_of_the_panel_keeps_the_site(hass: HomeAssistant, hass_ws_client) -> None:
    _, hut = await two(hass)
    client = await hass_ws_client(hass)
    form = await ask(client, "part_form", entry_id=hut.entry_id, part="house")
    await ask(client, "part_save", entry_id=hut.entry_id, part="house", input={"feed_in_mode": "free"},
              revision=form["revision"])
    await hass.async_block_till_done()
    assert hut.data["feed_in_mode"] == "free" and hut.data["site_name"] == "Holiday home" and hut.data["latitude"] == 47.0


async def test_each_site_has_its_own_repairs(hass: HomeAssistant) -> None:
    home, hut = await two(hass)
    issues.async_update_issues(hass, home)
    reg = ir.async_get(hass)
    other = f"{issues.NO_ARRAYS}@{hut.entry_id}"
    assert reg.async_get_issue(DOMAIN, issues.NO_ARRAYS).translation_placeholders == {"site": f" – {hass.config.location_name}"}
    assert reg.async_get_issue(DOMAIN, other).translation_placeholders == {"site": " – Holiday home"}
    issues.async_clear_issues(hass, home)
    assert reg.async_get_issue(DOMAIN, issues.NO_ARRAYS) is None and reg.async_get_issue(DOMAIN, other)
    issues.async_update_issues(hass, home)
    await hass.config_entries.async_remove(hut.entry_id)
    assert reg.async_get_issue(DOMAIN, issues.NO_ARRAYS) and reg.async_get_issue(DOMAIN, other) is None


async def test_services_act_on_the_named_site_or_on_all(hass: HomeAssistant) -> None:
    home, hut = await two(hass)
    a, b = home.runtime_data, hut.runtime_data
    with patch.object(a, "async_learn", AsyncMock(return_value=True)) as here, \
         patch.object(b, "async_learn", AsyncMock(return_value=True)) as there:
        await hass.services.async_call(DOMAIN, "relearn", {"config_entry_id": hut.entry_id}, blocking=True)
        assert (here.await_count, there.await_count) == (0, 1)
        await hass.services.async_call(DOMAIN, "relearn", {}, blocking=True)
        assert (here.await_count, there.await_count) == (1, 2)
        await hass.services.async_call(DOMAIN, "exclude_period", {
            "start_date": "2026-10-01", "end_date": "2026-10-02", "config_entry_id": hut.entry_id}, blocking=True)
    assert not a.exclusions and len(b.exclusions) == 1


async def test_no_site_stands_in_for_the_home_assistant_location(hass: HomeAssistant, hass_ws_client) -> None:
    home, hut = await two(hass)
    client = await hass_ws_client(hass)
    await hass.config_entries.async_set_disabled_by(home.entry_id, config_entries.ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert await ask(client, "card_config") is None                    # disabled: its cards are empty
    assert [(s["id"], s["first"]) for s in (await ask(client, "sites"))["sites"]] == [(hut.entry_id, False)]
    assert (await ask(client, "learned", site=hut.entry_id))["latitude"] == 47.0

    await hass.config_entries.async_remove(home.entry_id)
    await hass.async_block_till_done()
    assert (await ask(client, "card_config"))["site"] == "Holiday home"   # the only one left, and it says so

    again = (await add(hass, {}))["result"]                            # no site asked: the Home Assistant location is back
    assert again.unique_id == DOMAIN and not sites.has_own(again)
    assert er.async_get(hass).async_get("sensor.noxcast_forecast_today").config_entry_id == again.entry_id
    assert (await ask(client, "card_config"))["site"] == hass.config.location_name


async def test_what_was_computed_for_another_place_goes_when_the_pin_moves(hass: HomeAssistant) -> None:
    _, hut = await two(hass)
    band = {"version": bd.VERSION}

    async def moved_to(latitude: float):
        hut.runtime_data.model_compare, hut.runtime_data.forecast_archive = {"status": "x"}, {"2026-10-01": {}}
        stored = hut.runtime_data._store_data() | {"band": band}
        hass.config_entries.async_update_entry(hut, data={**hut.data, "latitude": latitude})
        await hass.async_block_till_done()
        fresh = NoxcastCoordinator(hass, hut)
        with patch.object(fresh._store, "async_load", return_value=stored), \
             patch.object(fresh._archive_store, "async_load", return_value={}), \
             patch(CO + "bd.valid", side_effect=lambda b: b), patch(CO + "hc.valid", side_effect=lambda c: c), \
             patch(CO + "fc_archive.from_store", return_value={"2026-10-01": {}}), \
             patch.object(fresh, "_async_forecast_error", AsyncMock()):
            await fresh.async_load()
        return fresh

    kept = await moved_to(47.001)                                      # the pin set more precisely
    assert kept.band == band and kept.model_compare and kept.forecast_archive
    gone = await moved_to(52.0)
    assert gone.band is None and gone.model_compare is None and gone.forecast_archive == {}
    await hass.async_block_till_done()


async def test_sites_learn_one_after_another_and_a_removed_one_not_at_all(hass: HomeAssistant) -> None:
    home, hut = await two(hass)
    a, b = home.runtime_data, hut.runtime_data
    started, go = asyncio.Event(), asyncio.Event()

    async def learning():
        started.set()
        await go.wait()
        raise ValueError("no history")

    for c in (a, b):
        c.arrays = {"x": None}
    with patch.object(a, "_async_learn", side_effect=learning), patch.object(b, "_async_learn", AsyncMock()) as there:
        first = hass.async_create_task(a.async_learn())
        await started.wait()
        second = hass.async_create_task(b.async_learn())
        await asyncio.sleep(0)
        assert there.await_count == 0                                  # it waits for its turn
        await hass.config_entries.async_remove(hut.entry_id)
        go.set()
        assert await first is False and await second is True
        assert there.await_count == 0


async def test_a_failed_learning_run_names_the_site(hass: HomeAssistant) -> None:
    home, hut = await two(hass)
    a, b = home.runtime_data, hut.runtime_data
    b.last_learning_error = "archive down"
    with patch.object(a, "async_learn", AsyncMock(return_value=True)), \
         patch.object(b, "async_learn", AsyncMock(return_value=False)), \
         pytest.raises(HomeAssistantError, match=r"Learning failed \(Holiday home\): archive down"):
        await hass.services.async_call(DOMAIN, "relearn", {}, blocking=True)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "relearn", {"config_entry_id": "gone"}, blocking=True)
