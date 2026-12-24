"""The sites of a Home Assistant: one config entry each, with its own location, household, arrays and learned state.

Most installations have one site, the Home Assistant location; its entry stores no site of its own and nothing here
shows. An entry added for a further site stores its name, location and elevation (config_flow.async_step_site). At most
one entry has none: the config flow gives the first one a fixed unique ID.
"""
from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_SITE_ELEVATION, CONF_SITE_LATITUDE, CONF_SITE_LONGITUDE, CONF_SITE_NAME, DOMAIN
from .solar import Site

NAME = "Noxcast"
SITE_KEYS = (CONF_SITE_NAME, CONF_SITE_LATITUDE, CONF_SITE_LONGITUDE, CONF_SITE_ELEVATION)


def has_own(entry: ConfigEntry) -> bool:
    """The entry was added for a further site and stores its location."""
    return CONF_SITE_NAME in entry.data


def stored(entry: ConfigEntry) -> dict[str, Any]:
    """The site's settings, to carry over where a form replaces the household's settings."""
    return {k: entry.data[k] for k in SITE_KEYS if k in entry.data}


def site_of(hass: HomeAssistant, entry: ConfigEntry) -> Site:
    """Where the entry's arrays stand: its own location, else Home Assistant's."""
    if has_own(entry):
        d = entry.data
        return Site(float(d[CONF_SITE_LATITUDE]), float(d[CONF_SITE_LONGITUDE]), float(d.get(CONF_SITE_ELEVATION) or 0))
    return Site(hass.config.latitude, hass.config.longitude, float(hass.config.elevation or 0))


def device_name(entry: ConfigEntry, array: str | None = None) -> str:
    """The name of the entry's device or of an array's: a further site has its name in it, so that two roofs called
    "South" stay apart. Entity IDs come from it, so the first site's names stay as they always were."""
    return " ".join(x for x in (NAME, entry.data.get(CONF_SITE_NAME), array) if x)


def entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """The entries in use, the Home Assistant location first. A disabled one is no site to choose."""
    return sorted(hass.config_entries.async_entries(DOMAIN, include_ignore=False, include_disabled=False), key=has_own)


def name(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """What to call the site next to others: the entry's title, and for the first one, which is titled Noxcast unless
    the user renamed it, the name of the Home Assistant location."""
    return hass.config.location_name or entry.title if entry.title == NAME and not has_own(entry) else entry.title


def first(hass: HomeAssistant) -> ConfigEntry | None:
    """The site a request without a name is about: the Home Assistant location, also while it is disabled. Only once
    its entry is removed does the oldest further site take its place."""
    every = hass.config_entries.async_entries(DOMAIN, include_ignore=False)
    return next((e for e in every if not has_own(e)), None) or next(iter(entries(hass)), None)


def named(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Whether to say which site it is: next to others, and for a further site also when it is the only one left, since
    what was set up for the Home Assistant location may show it now."""
    return has_own(entry) or len(entries(hass)) > 1


def pick(hass: HomeAssistant, site: str | None) -> list[ConfigEntry]:
    """The entry with this ID, or the first site without one; as a list, empty when it is not there or not loaded.
    Another site never stands in for it: its numbers would read as this one's."""
    if not site and (e := first(hass)):
        site = e.entry_id
    loaded = {e.entry_id for e in hass.config_entries.async_loaded_entries(DOMAIN)}
    return [e for e in entries(hass) if e.entry_id == site and e.entry_id in loaded]
