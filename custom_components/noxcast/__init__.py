"""Noxcast – transparent PV generation forecast."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import probatio as vol

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util
from homeassistant.util.ulid import ulid_now

from .const import (
    CONF_API_KEY, CONF_ARCHIVE_URL, CONF_SATELLITE, CONF_SATELLITE_API_KEY, CONF_SATELLITE_URL, CONF_WEATHER_MODELS,
    DEFAULT_ARCHIVE_URL, DEFAULT_SATELLITE_URL, DISCONTINUED_MODELS, DOMAIN, SERVICE_EXCLUDE_PERIOD, SERVICE_RELEARN,
)
from .coordinator import NoxcastConfigEntry, NoxcastCoordinator
from . import issues, sites, store, systems
from .panel import async_setup_panel

PLATFORMS = [Platform.BINARY_SENSOR, Platform.IMAGE, Platform.SENSOR, Platform.WEATHER]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

EXCLUDE_SCHEMA = vol.Schema({
    vol.Required("start_date"): cv.date,
    vol.Required("end_date"): cv.date,
    vol.Optional("note", default=""): cv.string,
    vol.Optional("config_entry_id"): cv.string,
})
RELEARN_SCHEMA = vol.Schema({vol.Optional("config_entry_id"): cv.string})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register domain services."""

    def _coordinators(call: ServiceCall) -> list[NoxcastCoordinator]:
        """The site the call names, else all of them."""
        loaded = hass.config_entries.async_loaded_entries(DOMAIN)
        if (site := call.data.get("config_entry_id")) is None:
            return [e.runtime_data for e in loaded]
        found = [e.runtime_data for e in loaded if e.entry_id == site]
        if not found:
            raise ServiceValidationError("This Noxcast site is not loaded")
        return found

    async def exclude_period(call: ServiceCall) -> None:
        if call.data["end_date"] < call.data["start_date"]:
            raise ServiceValidationError("end_date must not be before start_date")
        start = dt_util.start_of_local_day(call.data["start_date"])
        end = dt_util.start_of_local_day(call.data["end_date"]) + timedelta(days=1)
        for coordinator in _coordinators(call):
            await coordinator.async_add_exclusion(start, end, call.data["note"])
        await relearn(call)

    async def relearn(call: ServiceCall) -> None:
        coordinators = _coordinators(call)
        if not coordinators:
            raise ServiceValidationError("Noxcast is not loaded")
        # one site's failure does not keep the others from learning
        if failed := [c for c in coordinators if not await c.async_learn()]:
            raise HomeAssistantError("; ".join(
                f"Learning failed{f' ({sites.name(hass, c.config_entry)})' if len(coordinators) > 1 else ''}: "
                f"{c.last_learning_error}" for c in failed))

    # both change what is learned, and a run is long and calls the weather archive
    async_register_admin_service(hass, DOMAIN, SERVICE_EXCLUDE_PERIOD, exclude_period, schema=EXCLUDE_SCHEMA)
    async_register_admin_service(hass, DOMAIN, SERVICE_RELEARN, relearn, schema=RELEARN_SCHEMA)
    await async_setup_panel(hass)
    return True


def _config_state(entry: NoxcastConfigEntry) -> tuple:
    return (dict(entry.data), dict(entry.options), {sid: (sub.title, dict(sub.data)) for sid, sub in entry.subentries.items()})


def replace_discontinued(models: list[str]) -> list[str]:
    """The weather models with discontinued ones replaced by their successor, each once, order kept."""
    return list(dict.fromkeys(DISCONTINUED_MODELS.get(m, m) for m in models))


def split_api_key(options: Mapping[str, Any]) -> dict[str, Any]:
    """The options with a key per archive instead of one sent to both. An archive at its default address needs none, so
    the key belongs to the other one; with both or neither changed nobody can tell, and both keep it."""
    out = dict(options)
    if not (key := out.get(CONF_API_KEY)):
        return out
    own_archive = (out.get(CONF_ARCHIVE_URL) or DEFAULT_ARCHIVE_URL) != DEFAULT_ARCHIVE_URL
    own_satellite = (out.get(CONF_SATELLITE_URL) or DEFAULT_SATELLITE_URL) != DEFAULT_SATELLITE_URL
    if own_satellite or not own_archive:
        out[CONF_SATELLITE_API_KEY] = key
    if own_satellite and not own_archive:
        del out[CONF_API_KEY]
    return out


def _apply(hass: HomeAssistant, entry: NoxcastConfigEntry, changes: systems.Changes) -> None:
    """The parts with the changes made, stored nested (store.async_store); nothing happens without changes."""
    store.async_store(hass, entry, systems.apply(store.flat(entry), changes))


async def async_migrate_entry(hass: HomeAssistant, entry: NoxcastConfigEntry) -> bool:
    """1.1 -> 1.11: Open-Meteo is the only weather source, Noxcast's own weather entity feeds the cards (1.3),
    the ICON models Open-Meteo discontinues become ICON (icon_seamless, 1.4), the installation becomes
    systems (1.5, see systems.migrate), and each system of the top level one entry with its parts inside
    (1.6, store.async_store; the devices and entities of the arrays move along), and "when the battery is full"
    a deviation from the household's feed-in rule (1.7, systems.feed_in_rules), and the household's old
    state-of-charge sensors gone (1.8, systems.drop_old_soc), and the household's "full" level a margin per
    battery (1.9, systems.drop_soc_full), and the satellite filter on (1.10: it was off by default, and learning
    without it overestimates the efficiency; switched off by hand, it comes back on once), and a
    key per archive (1.11, split_api_key)."""
    if entry.version > 1:
        return False
    if entry.minor_version < 3:
        data = {k: v for k, v in entry.data.items() if k not in ("weather_source", "weather_entity")}
        options = {k: v for k, v in entry.options.items() if k != "compare_open_meteo"}
        hass.config_entries.async_update_entry(entry, data=data, options=options, minor_version=3)
    if entry.minor_version < 4:
        options = dict(entry.options)
        if options.get(CONF_WEATHER_MODELS):
            options[CONF_WEATHER_MODELS] = replace_discontinued(list(options[CONF_WEATHER_MODELS]))
        hass.config_entries.async_update_entry(entry, options=options, minor_version=4)
    if entry.minor_version < 5:
        title = "Akkus" if (hass.config.language or "").startswith("de") else "Batteries"
        data, changes = systems.migrate(entry.data, store.flat(entry), ulid_now, title)
        _apply(hass, entry, changes)
        hass.config_entries.async_update_entry(entry, data=data, minor_version=5)
    if entry.minor_version < 6:
        # "when full" of subsystems and groups becomes a deviation first, so that normalize lifts and keeps it
        _apply(hass, entry, systems.feed_in_rules(entry.data, store.flat(entry)))
        _apply(hass, entry, systems.normalize(store.flat(entry), ulid_now))
        hass.config_entries.async_update_entry(entry, minor_version=6)
    if entry.minor_version < 7:
        _apply(hass, entry, systems.feed_in_rules(entry.data, store.flat(entry)))
        hass.config_entries.async_update_entry(entry, minor_version=7)
    if entry.minor_version < 8:
        data = systems.drop_old_soc(entry.data, store.flat(entry))
        hass.config_entries.async_update_entry(entry, data=data, minor_version=8)
    if entry.minor_version < 9:
        data, changes = systems.drop_soc_full(entry.data, store.flat(entry))
        _apply(hass, entry, changes)
        hass.config_entries.async_update_entry(entry, data=data, minor_version=9)
    if entry.minor_version < 10:
        # off was the default nobody chose, and saving the options stored it; who needs it off sees it in the
        # satellite agreement (arraycheck hint "satellite") and switches it off again
        hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_SATELLITE: True}, minor_version=10)
    if entry.minor_version < 11:
        hass.config_entries.async_update_entry(entry, options=split_api_key(entry.options), minor_version=11)
    return True


# the unique IDs of a flexible consumer's entities: its subentry id and one of these (sensor.py, binary_sensor.py)
PLANNING_KEYS = ("pv_share_now", "best_today", "best_tomorrow", "start_now")


def _remove_orphans(hass: HomeAssistant, entry: NoxcastConfigEntry, coordinator: NoxcastCoordinator) -> None:
    """Planning entities of consumers that are gone or no longer flexible: they sit on the site's device, so nothing
    else removes them with their consumer."""
    flexible = {sid for sid, c in coordinator.consumers.items() if c.timing == "flexible"}
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        owner = next((entity.unique_id.removesuffix(f"_{k}") for k in PLANNING_KEYS
                      if entity.unique_id.endswith(f"_{k}")), None)
        if owner is not None and owner not in flexible:
            registry.async_remove(entity.entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: NoxcastConfigEntry) -> bool:
    # every array and battery belongs to a system: a new array without one gets its own (before the listener,
    # so this causes no reload)
    _apply(hass, entry, systems.normalize(store.flat(entry), ulid_now))
    built_from = _config_state(entry)
    coordinator = NoxcastCoordinator(hass, entry)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    _remove_orphans(hass, entry, coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    # repairs: recomputed after every update (also after learning) and once Home Assistant has started
    @callback
    def _update_issues(_hass: HomeAssistant | None = None) -> None:
        issues.async_update_issues(hass, entry)

    _update_issues()
    entry.async_on_unload(coordinator.async_add_listener(_update_issues))
    entry.async_on_unload(async_at_started(hass, _update_issues))
    # a change saved while this setup ran (e.g. a second subentry edited during the reload of the
    # first) found no listener; reload once more so it is not lost until the next restart
    if _config_state(entry) != built_from:
        hass.config_entries.async_schedule_reload(entry.entry_id)
    return True


async def _async_reload(hass: HomeAssistant, entry: NoxcastConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: NoxcastConfigEntry) -> bool:
    # repairs stay over a reload, which recomputes them: deleting them would forget which ones the user ignored.
    # A disabled entry recomputes nothing, so its repairs would stay without reason.
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded and entry.disabled_by:
        issues.async_clear_issues(hass, entry)
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: NoxcastConfigEntry) -> None:
    issues.async_clear_issues(hass, entry)
