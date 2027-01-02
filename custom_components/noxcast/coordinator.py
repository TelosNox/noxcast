"""Coordinator: schedules learning and updates, fetches from Home Assistant and the web, keeps the state.

The computations live in pure modules (learning.py, forecasting.py and below); this is the shell
around them: statistics, weather, current states, stores, and turning the config into dataclasses.
"""
from __future__ import annotations

import asyncio
import copy
import logging
import math
import random
import time
from dataclasses import replace
from datetime import date, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event, async_track_time_change
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import (
    Series,
    TOTAL,
    CONF_API_KEY, CONF_ARCHIVE_TEMPERATURE, CONF_ARCHIVE_URL, CONF_SATELLITE, CONF_SATELLITE_API_KEY, CONF_SATELLITE_MODEL, CONF_SATELLITE_URL,
    DEFAULT_ARCHIVE_URL, DEFAULT_SATELLITE_MODEL, DEFAULT_SATELLITE_URL, CONF_WEATHER_MODELS, DEFAULT_WEATHER_MODELS,
    WEATHER_DAYS, WEATHER_MAX_AGE, WEATHER_RETRY, ARCHIVE_DAYS, ARCHIVE_RETRIES, ARCHIVE_RETRY, ENSEMBLE_INTERVAL, EVAL_DAYS, ENSEMBLE_MODELS, ERROR_DAYS, CONF_AZIMUTH, CONF_HEATING, CONF_ORIENTATIONS, CONF_TEMP_COEFF, CONF_NAME, CONF_PEAK_POWER, CONF_POWER_SENSORS, CONF_SENSOR_LIMITS,
    CONF_TILT, CONF_VALID_SINCE, DOMAIN,
    CONF_FORECAST_DAYS, FORECAST_DAYS, HISTORY_YEARS, MAX_FORECAST_DAYS, LEARN_TIME, POWER_UNIT_FACTORS, STALE_AFTER, STORAGE_VERSION, SUBENTRY_ARRAY, UPDATE_MINUTES,
    CONF_HOUSE_LOAD, CONF_BASE_LOAD, CONF_GRID, CONF_GRID_INVERT, CONF_DAY_TYPE, CONF_POWER_SENSOR, CONF_TIMING, SUBENTRY_CONSUMER,
    CONF_ELAPSED_TIME, CONF_ENERGY_SENSOR, CONF_REMAINING_TIME, ENERGY_UNIT_FACTORS, MINUTE_FACTORS,
    CONF_BATTERY_INVERT, CONF_BATTERY_POWER, CONF_CAPACITY, CONF_EFFICIENCY, CONF_MAX_CHARGE, CONF_MAX_DISCHARGE,
    CONF_PLAN_ENTITY,
    CONF_MAX_SOC, CONF_MAX_SOC_ENTITY,
    CONF_FEED_IN_MODE, CONF_MIN_SOC, CONF_MIN_SOC_ENTITY, CONF_RESERVE, CONF_SOC_SENSOR, SUBENTRY_BATTERY, CONF_SYSTEM, CONF_OUTPUT_LIMIT, CONF_REGULATION, CONF_RUN_MINUTES, CONF_RUN_POWER, CONF_KIND, CONF_START_SHARE,
    COMPARE_COOLDOWN, COMPARE_DAYS, COMPARE_PAUSE, WEATHER_MODEL_OPTIONS,
)
from . import archive as fc_archive
from . import archivecache as ac
from . import sites, store
from . import backtest as pv_backtest
from . import band as bd
from . import fine as fn
from . import events as ev
from . import explain
from . import flows as fl
from . import battery as bt
from . import curtailment as ct
from . import databasis
from . import installation as inst
from . import systems as sy
from . import forecasting as fc
from . import hindcast as hc
from . import learning as ln
from . import learnchange as lc
from . import load as lf
from . import lowcloud
from . import plan as pl
from . import plateau as pt
from . import swap as sw
from .forecasting import NoxcastData
from .learning import ArrayConfig, ConsumerConfig
from .model import HEATING_K, LEARNED_VERSION, ArrayGeometry, LearnedArray, Plane, WeatherHour, sun_paths_kept
from .solar import angle_of_incidence, sun_position
from .sources import (
    async_archive_irradiance, async_archive_weather, async_hourly_statistics,
)
from .sources import SourceError, async_ensemble, async_open_meteo, async_power_factors, async_previous_runs, transient

_LOGGER = logging.getLogger(__name__)


class ArchiveUnavailable(Exception):
    """An archive learning is set up with could not be fetched; learning keeps its previous state."""


class LearningStopped(Exception):
    """The site was reloaded or removed while its learning run waited for an archive: the stores are its successor's."""


DAY_TABLE_SECONDS = 600

__all__ = ["ArrayConfig", "ConsumerConfig", "NoxcastConfigEntry", "NoxcastCoordinator", "NoxcastData"]


def consumer_configs(entry: ConfigEntry) -> dict[str, ConsumerConfig]:
    return {sub_id: ConsumerConfig(sub_id, sub.data[CONF_NAME], sub.data.get(CONF_POWER_SENSOR) or None,
                                   sub.data.get(CONF_TIMING, lf.TIMING_FIXED), sub.data.get(CONF_ENERGY_SENSOR) or None,
                                   sub.data.get(CONF_REMAINING_TIME) or None, sub.data.get(CONF_ELAPSED_TIME) or None,
                                   float(sub.data[CONF_RUN_POWER]) if sub.data.get(CONF_RUN_POWER) else None,
                                   float(sub.data[CONF_RUN_MINUTES]) if sub.data.get(CONF_RUN_MINUTES) else None,
                                   sub.data.get(CONF_KIND, lf.KIND_PROFILE),
                                   float(sub.data[CONF_START_SHARE]) if sub.data.get(CONF_START_SHARE) is not None else None)
            for sub_id, sub in store.parts(entry).items()
            if sub.subentry_type == SUBENTRY_CONSUMER and (sub.data.get(CONF_POWER_SENSOR) or sub.data.get(CONF_ENERGY_SENSOR))}


def _number(state: State | None) -> float | None:
    """The state as a number; None without one (missing, unknown, unavailable, text)."""
    try:
        value = float(state.state) if state is not None else math.nan
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _models_from_dict(d: dict) -> dict:
    return {"program": lf.ProgramModel.from_dict(d["program"]) if d.get("program") else None,
            "session": lf.SessionModel.from_dict(d["session"]) if d.get("session") else None,
            "regulated": lf.RegulatedModel.from_dict(d["regulated"]) if d.get("regulated") else None}


type NoxcastConfigEntry = ConfigEntry[NoxcastCoordinator]


def _by_sensors(cap: inst.Cap, sensors_of: dict[str, tuple[str, ...]]) -> tuple:
    """A shared limit as learning sees it (ArrayConfig.caps): by the sensors of its arrays, each with its array's
    share where one counts only in part."""
    sensors = tuple(s for a in cap.arrays for s in sensors_of.get(a, ()))
    if not cap.shares:
        return sensors, cap.limit_w
    return sensors, cap.limit_w, tuple(k for a, k in zip(cap.arrays, cap.shares, strict=True)
                                       for _ in sensors_of.get(a, ()))


def array_configs(entry: ConfigEntry, installation: inst.Installation | None = None) -> dict[str, ArrayConfig]:
    """The arrays as learning sees them; installation adds the output limits of their systems."""
    caps = installation.caps if installation else ()
    sensors_of = {sid: tuple(sub.data[CONF_POWER_SENSORS]) for sid, sub in store.parts(entry).items()
                  if sub.subentry_type == SUBENTRY_ARRAY}
    configs = {}
    for sub_id, sub in store.parts(entry).items():
        if sub.subentry_type != SUBENTRY_ARRAY:
            continue
        d = sub.data
        valid = dt_util.parse_date(d[CONF_VALID_SINCE]) if d.get(CONF_VALID_SINCE) else None
        # further orientations: complete sections only (the config flow accepts no others)
        extra = tuple(Plane(float(o[CONF_TILT]), float(o[CONF_AZIMUTH]), float(o[CONF_PEAK_POWER]))
                      for o in (d.get(key) or {} for key in CONF_ORIENTATIONS)
                      if all(o.get(k) is not None for k in (CONF_TILT, CONF_AZIMUTH, CONF_PEAK_POWER)))
        configs[sub_id] = ArrayConfig(
            subentry_id=sub_id, name=d[CONF_NAME], sensors=tuple(d[CONF_POWER_SENSORS]),
            geometry=ArrayGeometry(float(d[CONF_TILT]), float(d[CONF_AZIMUTH]),
                                   float(d[CONF_PEAK_POWER]) + sum(p.peak_w for p in extra),
                                   float(d[CONF_HEATING]) if d.get(CONF_HEATING) is not None else HEATING_K, extra),
            valid_since=dt_util.start_of_local_day(valid).timestamp() if valid else None,
            temp_coeff=float(d[CONF_TEMP_COEFF]) / 100 if d.get(CONF_TEMP_COEFF) is not None else None,
            limits=tuple((s, float(w)) for s, w in sorted((d.get(CONF_SENSOR_LIMITS) or {}).items())
                         if s in d[CONF_POWER_SENSORS] and w is not None and float(w) > 0),
            caps=tuple(_by_sensors(c, sensors_of) for c in caps if sub_id in c.arrays))
    return configs


def installation_of(entry: ConfigEntry, max_soc: dict[str, float] | None = None,
                    limit_log: dict[str, list] | None = None) -> inst.Installation:
    """The installation as configured: the arrays' sensors with their limits, the systems and their batteries;
    max_soc and limit_log: the batteries' upper limits from entities, now and as recorded (inst.build)."""
    arrays, limits = {}, {}
    for sub_id, sub in store.parts(entry).items():
        if sub.subentry_type == SUBENTRY_ARRAY:
            arrays[sub_id] = list(sub.data[CONF_POWER_SENSORS])
            limits.update(sub.data.get(CONF_SENSOR_LIMITS) or {})
    subs = {sid: (sub.subentry_type, sub.title, dict(sub.data)) for sid, sub in store.parts(entry).items()}
    systems = sy.systems_of(subs)
    limit_w = sy.feed_in_limit_w(entry.data, subs)
    batteries = {sid: dict(sub.data) for sid, sub in store.parts(entry).items() if sub.subentry_type == SUBENTRY_BATTERY}
    return inst.build(arrays, limits, systems, batteries,
                      entry.data.get(CONF_FEED_IN_MODE, "none"), max_soc,
                      (sy.export_limited_arrays(entry.data, systems), limit_w) if limit_w else None,
                      bool(entry.data.get(CONF_GRID)), limit_log)


# days without any grid statistic after which the grid sensor counts as silent (a repair): long enough that a
# recorder outage or an update does not raise it, short enough to catch a sensor that stopped
GRID_SILENT_DAYS = 3


def _household_peak(power: dict, power_max: dict, factors: dict[str, float]) -> dict[float, float]:
    """Per hour the sum of the PV sensors' hourly maxima in W (the mean where there is no maximum): no export of
    the household can exceed it (installation.missing_grid)."""
    peak: dict[float, float] = {}
    for sensor, means in power.items():
        factor, highs = factors.get(sensor, 1.0), power_max.get(sensor) or {}
        for t, mean in means.items():
            w = highs.get(t)
            w = mean if w is None else w
            if w is not None:
                peak[t] = peak.get(t, 0.0) + max(w * factor, 0.0)
    return peak


def weather_days(forecast_days: int) -> int:
    """Days to ask Open-Meteo for. It counts days in UTC, so the last local day would end after its data west
    of UTC, and east of UTC in the hours after local midnight: one more day keeps it complete. The PV forecast
    stops at its horizon and the weather entity at a week, so the extra day shows nowhere."""
    return max(forecast_days, WEATHER_DAYS) + 1


# one site learns at a time: each run holds years of hours in memory, and all of them start at LEARN_TIME
LEARNING_TURN: HassKey[asyncio.Lock] = HassKey(f"{DOMAIN}_learning_turn")


class NoxcastCoordinator(DataUpdateCoordinator[NoxcastData]):
    """Single writer for learned state; learning runs in the executor on immutable inputs."""

    config_entry: NoxcastConfigEntry

    def __init__(self, hass: HomeAssistant, entry: NoxcastConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=None)
        self.site = sites.site_of(hass, entry)
        self.installation = installation_of(entry)
        self.arrays = array_configs(entry, self.installation)
        self.house_load: str | None = entry.data.get(CONF_HOUSE_LOAD) or None
        # a measured house load is learned; the fixed one stands in only where none is measured
        self.base_load: float | None = (float(entry.data[CONF_BASE_LOAD]) if not self.house_load
                                        and entry.data.get(CONF_BASE_LOAD) else None)
        self.grid: str | None = entry.data.get(CONF_GRID) or None
        self.grid_sign = -1.0 if entry.data.get(CONF_GRID_INVERT) else 1.0
        self.forecast_days = max(2, min(MAX_FORECAST_DAYS, int(entry.data.get(CONF_FORECAST_DAYS) or FORECAST_DAYS)))
        self.day_type_entity: str | None = entry.data.get(CONF_DAY_TYPE) or None
        self.day_types: dict = {}                    # local date -> day type from the day-type entity
        self.consumers = consumer_configs(entry)
        self.batteries = {sid: dict(sub.data) for sid, sub in store.parts(entry).items() if sub.subentry_type == SUBENTRY_BATTERY}
        subs = {sid: (sub.subentry_type, sub.title, dict(sub.data)) for sid, sub in store.parts(entry).items()}
        self.systems = sy.systems_of(subs)
        self.feed_in = sy.feed_in_rule(entry.data, self.systems, subs)   # what the battery forecast may feed in
        # array id -> the subentry that stores it (its system of the top level): its device and entities belong there
        self.homes = {sid: sub.home for sid, sub in store.parts(entry).items()}
        self.load_profile: lf.Profile | None = None
        self.floor_profile: lf.Profile | None = None    # base load from the hourly minimum, for sustained loads
        self.consumer_profiles: dict[str, lf.Profile] = {}
        self.run_profiles: dict[str, dict] = {}      # learned run of flexible consumers: power_w, minutes
        self.consumer_models: dict[str, dict] = {}   # learned program and session model per consumer
        self.load_events: dict | None = None         # recurring device runs in the house load (suggestions)
        self.band: dict | None = None                # learned forecast uncertainty (band.learn_band)
        self.forecast_error: dict | None = None      # archive.error_report, renewed when actuals are added
        self.load_backtest: dict | None = None
        self._load_learned_as: list | None = None    # the _load_settings() the learned load state belongs to
        self.pv_backtest: dict | None = None         # last result of backtest.run; never read by the forecast
        self._backtest_task: asyncio.Task | None = None
        self._hours_lock = asyncio.Lock()             # async_hour_tables: one export or download at a time
        # the last hour table of the day view: (array, table); one array only, it holds MBs, dropped after
        # DAY_TABLE_SECONDS, on relearning and when an excluded period changes
        self._day_table: tuple[str, dict] | None = None
        self._day_drop = None                     # cancels the pending drop of _day_table
        self._day_gen = 0                         # counts the drops: a table built across one is not kept
        self._day_lock = asyncio.Lock()           # clicks while the table is built wait for it instead of building more
        self.low_cloud: dict | None = None           # whether the rule for low cloud helps here (lowcloud.judge)
        self.model_compare: dict | None = None       # last successful weather model comparison (hindcast.run)
        # the running or last failed comparison: {"running", "done", "total", "error", "limited"}
        self.compare_state: dict = {"running": False, "done": 0, "total": 0, "error": None, "limited": False}
        self._compare_task: asyncio.Task | None = None
        self.learned: dict[str, LearnedArray] = {}
        self.exclusions: list[dict] = []          # {"start": ts, "end": ts, "note": str}
        self.last_learning: datetime | None = None
        # per array: what the last learning run changed (learnchange.changes), for the panel
        self.learning_changes: dict[str, dict] = {}
        self.last_learning_seconds: float | None = None  # duration of the last successful run, fetches included
        self.last_learning_error: str | None = None
        self.archive_errors: dict[str, str] = {}         # archive name -> error of the last learning run
        self._today = fc.Today()                  # today's hours and held values between updates
        self._unread_day: date | None = None      # the day whose archived forecast was reported as unreadable
        self._factors: dict[str, float] | None = None
        # last Open-Meteo answer: (fetched at, mean of the models, each model); stands in during outages
        self._weather: tuple[float, list[WeatherHour], dict[str, list[WeatherHour]]] | None = None
        self._weather_retry = None                # cancels the pending retry after a failed fetch
        self._ensemble: tuple[float, dict] = (0.0, {})   # (fetched, async_ensemble answer), only for the archive
        self._weather_retrying = False            # the refresh running now is that retry
        self._weather_warned = False              # the current outage is in the log already
        self._learn_lock = asyncio.Lock()
        self._unloaded = False
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        # separate file: larger and written less often than the learned state
        self._archive_store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.archive")
        self.forecast_archive: dict = {}
        # (local date, forecast of the days before it) as the energy dashboard reads it (energy.py)
        self.past_wh_hours: tuple[date, dict[str, float]] | None = None
        # local copy of the temperature, snowfall and satellite archives (archivecache.py); only refreshed per night
        self._weather_store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.weather_archive")
        self.weather_archive: dict = {}
        # 5-minute means per power sensor for sharper shading later (fine.py); bounded to three years
        self._fine_store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.fine")
        self.fine: dict = {}
        # the hours of replaced devices per array (swap.py): the only copy once their statistics are gone, so it is
        # never written over after a failed read
        self._frozen_store: Store[dict] = Store(hass, sw.FROZEN_VERSION, f"{DOMAIN}.{entry.entry_id}.frozen")
        self.frozen: dict[str, list] = {}
        self._frozen_ok = False
        self.battery_capacity: dict[str, dict] = {}  # battery subentry -> what it shows (battery.learn_capacity)
        # battery subentry -> its plan's entity and state: ok, unavailable, invalid (with "where"), mixed (with "unit")
        self.plan_status: dict[str, dict] = {}
        # what the last refresh gave the battery simulation, so a changed plan is computed again without the weather
        self._surplus_inputs: tuple | None = None
        self._cancel_replan = None
        # one battery simulation at a time: a replan and a refresh write into the same result
        self._surplus_lock = asyncio.Lock()
        # power limits seen in the measurements (plateau.py): {"detected": {sensor: Plateau.as_dict()}, "systems":
        # {system: Plateau.as_dict()} (output limits on the sum), "dismissed_systems": {system: W},
        # "dismissed": {sensor: W the user said is no limit}}; only suggested, see issues.py
        self.limits: dict = {"detected": {}, "dismissed": {}, "systems": {}, "dismissed_systems": {}}
        # battery subentry -> {"entity": its entity, "log": [[time, %], ...]} at each change of an upper limit that comes from an entity
        # (installation.log_limit): learning judges past hours by the limit that held then. Kept by Noxcast, since the
        # recorder keeps an entity's states only for days and a number entity has no long-term statistics
        # the grid sensor is set and read, but gave no statistics for GRID_SILENT_DAYS (_grid_silent; issues.py)
        self.grid_without_statistics = False
        self._limit_store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.charge_limits")
        self.limit_log: dict[str, list] = {}

    # ------------------------------------------------------------------ lifecycle

    async def async_load(self) -> None:
        """Restore learned state. A damaged store is ignored – everything can be relearned from history."""
        stored: dict = {}
        moved = False                                    # the site's pin is at another place than the stored state
        try:
            stored = await self._store.async_load() or {}
            self.exclusions = [e for e in stored.get("exclusions", []) if {"start", "end"} <= set(e)]
            arrays = stored.get("arrays", {}) if stored.get("learned_version", 1) == LEARNED_VERSION else {}
            for sub_id, data in arrays.items():
                if sub_id in self.arrays and data.get("geometry") == self._geometry_key(sub_id):
                    self.learned[sub_id] = databasis.dated(self.site, LearnedArray.from_dict(data["learned"]))
            moved = bool(stored) and stored.get("at") != self._site_key()
            if not moved:                                # else they judge forecasts for the old place
                self.band = bd.valid(stored.get("band"))
                self.low_cloud = lowcloud.valid(stored.get("low_cloud"))
                self.pv_backtest = pv_backtest.valid(stored.get("pv_backtest"))
                self.model_compare = hc.valid(stored.get("model_compare"))
            self.battery_capacity = dict(stored.get("battery_capacity") or {})
            self.learning_changes = {sid: c for sid, c in (stored.get("learning_changes") or {}).items()
                                     if sid in self.learned}
            limits = stored.get("limits") or {}
            self.limits = {"detected": dict(limits.get("detected") or {}),
                           "dismissed": {s: float(w) for s, w in (limits.get("dismissed") or {}).items()},
                           "systems": dict(limits.get("systems") or {}),
                           "dismissed_systems": {s: float(w) for s, w in (limits.get("dismissed_systems") or {}).items()}}
            runs = stored.get("runs") or {}
            if self.base_load and runs.get("key") == self._load_key():
                self.run_profiles = {sid: r for sid, r in runs["runs"].items() if sid in self.consumers}
                self._load_learned_as = runs.get("settings")
            load = stored.get("load") or {}
            if self.house_load and load.get("key") == self._load_key():
                self.load_profile = lf.Profile.from_dict(load["base"])
                self.floor_profile = lf.Profile.from_dict(load["floor"]) if load.get("floor") else None
                self.consumer_profiles = {sid: lf.Profile.from_dict(p) for sid, p in load.get("consumers", {}).items()
                                          if sid in self.consumers}
                self._load_learned_as = load.get("settings")
                # a backtest of other settings judges another forecast; the learned profiles serve until relearned
                self.load_backtest = load.get("backtest") if self._load_learned_as == self._load_settings() else None
                self.run_profiles = {sid: r for sid, r in (load.get("runs") or {}).items() if sid in self.consumers}
                self.load_events = load.get("events")
                self.consumer_models = {sid: _models_from_dict(m) for sid, m in (load.get("models") or {}).items()
                                        if sid in self.consumers}
            if stored.get("last_learning"):
                self.last_learning = dt_util.parse_datetime(stored["last_learning"])
            self.last_learning_seconds = stored.get("last_learning_seconds")
            day_start = dt_util.start_of_local_day().timestamp()
            for sub_id, hours in stored.get("hours", {}).items():
                if sub_id in self.arrays:
                    self._today.hours[sub_id] = {float(t): float(v) for t, v in hours.items() if float(t) >= day_start}
            if (cached := stored.get("weather")) and cached.get("at") == self._site_key():
                self._weather = (float(cached["fetched"]), [_weather_hour(r) for r in cached["mean"]], {})
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Stored Noxcast state could not be read; relearning from history", exc_info=True)
            self.learned, self._today.hours = {}, {}
        # unreadable, it must not cost what was learned: these arrays then keep the next forecast for the rest of the day
        try:
            self._today.day, self._today.first = fc.first_from_store({} if moved else stored.get("first") or {}, self.arrays)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Stored first forecast of today could not be read", exc_info=True)
        try:
            self.forecast_archive = fc_archive.from_store(await self._archive_store.async_load())
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Noxcast forecast archive could not be read; starting a new one", exc_info=True)
            self.forecast_archive = {}
        if moved:
            self.forecast_archive = {}
            self._archive_store.async_delay_save(self._archive_data, 5)
            self._store.async_delay_save(self._store_data, 5)
        try:
            self.fine = (await self._fine_store.async_load() or {}).get("days", {})
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Noxcast 5-minute archive could not be read; starting a new one", exc_info=True)
            self.fine = {}
        try:
            self.limit_log = dict((await self._limit_store.async_load() or {}).get("batteries", {}))
        except Exception:  # noqa: BLE001 – the past hours then go by the current limit, as before it was kept
            _LOGGER.warning("Noxcast record of the batteries' upper limits could not be read; starting a new one",
                            exc_info=True)
            self.limit_log = {}
        try:
            self.frozen = dict((await self._frozen_store.async_load() or {}).get("arrays", {}))
            self._frozen_ok = True
        except Exception:  # noqa: BLE001
            _LOGGER.error("Noxcast: the frozen hours of swapped devices could not be read; learning goes on without "
                          "them, and the file is left as it is", exc_info=True)
        self.arrays = {sid: replace(arr, segments=sw.segments(self.frozen.get(sid, ())))
                       for sid, arr in self.arrays.items()}
        try:
            self.weather_archive = dict(await self._weather_store.async_load() or {})
        except Exception:  # noqa: BLE001 – it is only a copy, fetched anew
            _LOGGER.warning("Noxcast weather archive copy could not be read; fetching it anew", exc_info=True)
            self.weather_archive = {}
        if self.band is None and self.forecast_archive and self.learned:     # stored in an older form
            self.band = await self.hass.async_add_executor_job(self._learn_band)
        await self._async_forecast_error()

        entry = self.config_entry
        entry.async_on_unload(self._set_unloaded)
        entry.async_on_unload(async_track_time_change(
            self.hass, self._async_nightly, hour=LEARN_TIME[0], minute=LEARN_TIME[1], second=0))
        # aligned to the clock, so the day change (00:00) happens on time
        entry.async_on_unload(async_track_time_change(
            self.hass, self._async_scheduled_refresh, minute=UPDATE_MINUTES, second=0))
        entry.async_on_unload(async_at_started(self.hass, self._async_started))
        if plans := sorted({d[CONF_PLAN_ENTITY] for d in self.batteries.values() if d.get(CONF_PLAN_ENTITY)}):
            entry.async_on_unload(async_track_state_change_event(self.hass, plans, self._on_plan_change))
        if levels := sorted({d[k] for d in self.batteries.values()
                             for k in (CONF_SOC_SENSOR, CONF_MIN_SOC_ENTITY, CONF_MAX_SOC_ENTITY) if d.get(k)}):
            entry.async_on_unload(async_track_state_change_event(self.hass, levels, self._on_level_change))
        entry.async_on_unload(self._stop_replan)
        entry.async_on_unload(self._cancel_weather_retry)
        entry.async_on_unload(self._drop_day_table)

    async def _async_scheduled_refresh(self, _now: datetime) -> None:
        failed = not self.last_update_success
        await self.async_refresh()
        if failed and not self.last_update_success:
            # Home Assistant tells the entities of the first failure only; without this they would never notice that
            # the forecast has become too old (forecast_available)
            self.async_update_listeners()

    @callback
    def _on_plan_change(self, event: Event[EventStateChangedData]) -> None:
        """A plan changed: computed again at once, a template that renders twice in a row only once."""
        old, new = event.data["old_state"], event.data["new_state"]
        if old is not None and new is not None and old.state == new.state and \
                old.attributes.get("plan") == new.attributes.get("plan"):
            return
        self._replan_soon()

    @callback
    def _on_level_change(self, event: Event[EventStateChangedData]) -> None:
        """A battery's level or limit can be read again: computed at once. At a start of Home Assistant other
        integrations often deliver it after Noxcast's first update, and the battery sensors would stay unavailable
        until the next one. Every other change waits for the next update."""
        if _number(event.data["new_state"]) is not None and _number(event.data["old_state"]) is None:
            self._replan_soon()

    @callback
    def _replan_soon(self) -> None:
        self._stop_replan()
        self._cancel_replan = async_call_later(self.hass, 2, self._async_replan)

    @callback
    def _stop_replan(self) -> None:
        if self._cancel_replan is not None:
            self._cancel_replan()
            self._cancel_replan = None

    async def _async_replan(self, _now: datetime) -> None:
        """The battery simulation again with the current plans and level, on the last forecast (no weather fetch)."""
        self._cancel_replan = None
        async with self._surplus_lock:
            if self._surplus_inputs is None:
                return
            # the result the inputs belong to: a refresh still running publishes it itself, with this plan
            result, runs, day_end, ahead = self._surplus_inputs
            now = dt_util.utcnow().timestamp()
            if now >= day_end:                    # the next refresh starts the new day
                return
            await self.hass.async_add_executor_job(
                fc.surplus, result, self.site, self.band, self._battery_units(), runs, now, day_end, self.feed_in, ahead)
            self._name_battery(result.battery)
        if result is self.data:
            self.async_update_listeners()

    def _name_battery(self, battery: dict | None) -> None:
        """What the card and the sensors need beyond the simulation: system names, the plans' state."""
        if not battery:
            return
        if battery.get("systems"):
            battery["system_names"] = {sid: s.name for sid, s in self.systems.items()}
        if self.plan_status:
            states = [st["state"] for st in self.plan_status.values()]
            names = []
            for st in self.plan_status.values():
                state = self.hass.states.get(st["entity"])
                names.append(state.name if state is not None else st["entity"])
            battery["plan_status"] = {"state": next((x for x in ("invalid", "mixed", "unavailable") if x in states), "ok"),
                                      "names": list(dict.fromkeys(names))}

    def _plan(self, sid: str, d: dict, now: float) -> tuple[bt.Window, ...]:
        """The battery's plan from its entity's attribute "plan" (battery.parse_plan); its state in plan_status."""
        entity = d.get(CONF_PLAN_ENTITY)
        if not entity:
            return ()
        state = self.hass.states.get(entity)
        # unknown without the attribute: a template sensor not rendered yet at start, not a wrong plan
        if state is None or state.state == STATE_UNAVAILABLE or (state.state == STATE_UNKNOWN
                                                                and "plan" not in state.attributes):
            self.plan_status[sid] = {"entity": entity, "state": "unavailable"}
            return ()
        if "plan" not in state.attributes:
            self.plan_status[sid] = {"entity": entity, "state": "invalid", "where": "plan"}
            return ()
        try:
            plan = bt.parse_plan(state.attributes["plan"], now,
                                 charge_w=float(d[CONF_MAX_CHARGE]) if d.get(CONF_MAX_CHARGE) else None)
        except bt.PlanError as err:
            self.plan_status[sid] = {"entity": entity, "state": "invalid", "where": err.where}
            return ()
        self.plan_status[sid] = {"entity": entity, "state": "ok"}
        return plan

    @callback
    def _async_started(self, _hass: HomeAssistant) -> None:
        if set(self.learned) != set(self.arrays) or (self.house_load and self.load_profile is None):
            self.config_entry.async_create_background_task(self.hass, self.async_learn(), "noxcast initial learning")
        elif self._load_learned_as != self._load_settings() and (
                self.house_load or self.base_load and any(c.timing == lf.TIMING_FLEXIBLE for c in self.consumers.values())):
            self.config_entry.async_create_background_task(self.hass, self._async_relearn_load(), "noxcast load learning")
        self.config_entry.async_create_background_task(self.hass, self._async_record_fine(), "noxcast 5-minute archive")
        self.config_entry.async_create_background_task(self.hass, self._async_check_grid(), "noxcast grid statistics")

    async def _async_nightly(self, _now: datetime) -> None:
        await self._async_record_fine()
        await self.async_learn(backtest=True)
        if not self._unloaded:       # the successor may have frozen hours this one does not know
            self._prune_frozen()

    @property
    def frozen_writable(self) -> bool:
        """Whether the frozen store was read: after a failed read it is never written, it may be the only copy."""
        return self._frozen_ok

    async def async_pv_history_now(self) -> tuple[ln.PvHistory, list[tuple[float, float]]]:
        """The whole history as learning sees it now, for freezing it at a swap (swapflow.py)."""
        async with self._hours_lock:
            return await self._async_pv_history(dt_util.utcnow(), record=False)

    async def async_add_frozen(self, frozen: dict[str, dict]) -> None:
        """Keep a swap's frozen hours per array, written before the entry changes and reloads."""
        for sid, f in frozen.items():
            self.frozen.setdefault(sid, []).append(f)
        await self._frozen_store.async_save({"arrays": self.frozen})

    async def async_drop_frozen(self, until: dict[str, float]) -> None:
        """Drop the frozen hours of the swap that ended at until, per array (an undone swap)."""
        for sid, end in until.items():
            self.frozen[sid] = [f for f in self.frozen.get(sid, []) if float(f["until"]) != end]
        await self._frozen_store.async_save({"arrays": self.frozen})

    def _prune_frozen(self) -> None:
        """Frozen hours older than the learning window go, like the live history."""
        if not self._frozen_ok or not any(self.frozen.values()):
            return
        sw.prune(self.frozen, (dt_util.utcnow() - timedelta(days=365 * HISTORY_YEARS)).timestamp())
        self._frozen_store.async_delay_save(lambda: {"arrays": self.frozen}, 60)

    async def _async_record_fine(self) -> None:
        """Keep yesterday's (and any missed day's) 5-minute means per power sensor while the statistics exist: the
        PV sensors, and the power sensors of the batteries whose charge maximum may curtail PV
        (installation.battery_hours)."""
        today = dt_util.now().date()
        pv_ids = sorted({s for a in self.arrays.values() for s in a.sensors})
        chargers = sorted({m.sensor for m in self._installation_now().meters()} - set(pv_ids))
        sensor_ids = pv_ids + chargers
        days = fn.missing_days(self.fine, set(sensor_ids), today)
        if not days:
            return
        try:
            if self._factors is None:
                self._factors = await async_power_factors(self.hass, pv_ids)
            factors = {**self._factors, **(await async_power_factors(self.hass, chargers) if chargers else {})}
            stats = await async_hourly_statistics(self.hass, sensor_ids, dt_util.start_of_local_day(days[0]), "mean",
                                                  "5minute", dt_util.start_of_local_day(today))
        except Exception as err:  # noqa: BLE001 – the archive simply misses these days
            _LOGGER.debug("5-minute statistics unavailable: %s", err)
            return
        bounds = [(day, dt_util.start_of_local_day(day).timestamp(),
                   dt_util.start_of_local_day(day + timedelta(days=1)).timestamp()) for day in days]
        # a sun position per 5-minute step and plane: after a few missed days too much for the event loop
        steps = await self.hass.async_add_executor_job(self._fine_steps, stats, factors, bounds, chargers)
        for day, sensor, day_steps in steps:
            # a day refetched for a newly kept sensor keeps what it holds: the statistics may reach less far back
            if sensor not in self.fine.get(day.isoformat(), {}):
                fn.add_day(self.fine, day, sensor, day_steps)
        fn.prune(self.fine, today - timedelta(days=fn.FINE_DAYS), set(sensor_ids) | sw.sensors(self.frozen))
        self._fine_store.async_delay_save(lambda: {"days": self.fine}, 60)

    def _fine_steps(self, stats: dict[str, Series], factors: dict[str, float], bounds: list[tuple[date, float, float]],
                    chargers: list[str] = ()) -> list[tuple[date, str, dict | None]]:
        """Executor. The useful 5-minute periods per day and sensor; the archive itself is changed on the event loop.
        A battery's power sensor counts while the sun is up: the battery may curtail arrays of any orientation."""
        out = []

        def daylight(ts: float) -> bool:
            return sun_position(self.site, ts).elevation > 0

        for sensor in chargers:
            series = {t: v * factors.get(sensor, 1.0) for t, v in stats.get(sensor, {}).items() if v is not None}
            out += [(day, sensor, fn.day_steps(series, a, b, daylight)) for day, a, b in bounds]
        for arr in self.arrays.values():
            planes = arr.geometry.planes

            def useful(ts: float, planes=planes) -> bool:
                sun = sun_position(self.site, ts)
                return sun.elevation > 0 and any(
                    angle_of_incidence(tilt, azimuth, 90.0 - sun.elevation, sun.azimuth) < 90.0 for tilt, azimuth, _ in planes)

            for sensor in arr.sensors:
                series = {t: v * factors.get(sensor, 1.0) for t, v in stats.get(sensor, {}).items() if v is not None}
                out += [(day, sensor, fn.day_steps(series, a, b, useful)) for day, a, b in bounds]
        return out

    def _geometry_key(self, sub_id: str) -> list:
        a = self.arrays[sub_id]
        key = [list(a.sensors), a.geometry.tilt, a.geometry.azimuth, a.geometry.peak_w, a.valid_since, a.temp_coeff,
               bool(self._option(CONF_ARCHIVE_TEMPERATURE, True)), bool(self._option(CONF_SATELLITE, True)),
               a.geometry.heating]
        # further orientations only when there are any, so the key of a single-plane array stays as it was
        if a.geometry.extra:
            key.append([[p.tilt, p.azimuth, p.peak_w] for p in a.geometry.extra])
        # power limits change what is learned (hours at the limit are lower bounds); only when there are any
        if a.limits:
            key.append([list(x) for x in a.limits])
        if a.caps:
            key.append([[list(cap[0]), cap[1]] + ([list(cap[2])] if len(cap) > 2 else []) for cap in a.caps])
        if (at := self._site_key()) is not None:
            key.append(at)
        return key

    def _site_key(self) -> list | None:
        """A further site's location, to the kilometre: what was learned or fetched for another place is of no use
        here, a pin set more precisely changes nothing. None at the Home Assistant location, where nothing asks for it."""
        return [round(self.site.latitude, 2), round(self.site.longitude, 2)] if sites.has_own(self.config_entry) else None

    def _load_key(self) -> list:
        """What the learned load state was measured with; with other sensors it is of no use."""
        return [self.house_load, sorted([c.subentry_id, c.series_id] for c in self.consumers.values())]

    def _load_settings(self) -> list:
        """What else decides what is learned from the same sensors: after a change the learned state still serves, but
        models, runs, day types or the backtest are missing or belong to the old settings (_async_relearn_load)."""
        return [self.day_type_entity, sorted([c.subentry_id, c.timing, c.kind] for c in self.consumers.values())]

    def _option(self, key: str, default=None):
        return self.config_entry.options.get(key, default)

    async def _async_archives(self, start: datetime, end: datetime, record: bool = True
                              ) -> tuple[dict | None, dict | None, dict | None]:
        """The enabled history archives (temperature, satellite, snowfall) from the local copy, refreshed by fetching
        only the hours it lacks (archivecache.py).

        record: a learning run. A failed fetch raises ArchiveUnavailable once something has been learned: learning
        without an archive it was set up with would quietly learn something else (efficiency absorbing the
        temperature, no clear-hour filter), so the previous learned state stays and the failure shows. After
        ac.GIVE_UP_NIGHTS nights in a row without any of an archive learning goes on with what the copy holds, so that an archive that keeps
        failing does not freeze the learned state for good. The errors become archive_errors (panel, sensor
        attribute). With False (export, day view) the copy stands in for a failed fetch and archive_errors stay."""
        lat, lon = self.site.latitude, self.site.longitude
        # a key each: the archives may belong to different providers
        key, satellite_key = self._option(CONF_API_KEY) or None, self._option(CONF_SATELLITE_API_KEY) or None
        errors: dict[str, str] = {}
        if record:
            self.archive_errors = errors
        temp = sat = snow = None
        if self._option(CONF_ARCHIVE_TEMPERATURE, True):
            url = self._option(CONF_ARCHIVE_URL) or DEFAULT_ARCHIVE_URL
            entry = await self._async_archive_copy(
                "weather", [url, lat, lon], start, end, errors, record,
                lambda a, b: async_archive_weather(self.hass, url, lat, lon, a, b, key), ("temperature", "snowfall"))
            temp, snow = ac.series(entry, "temperature") or None, ac.series(entry, "snowfall") or None
        if self._option(CONF_SATELLITE, True):
            url = self._option(CONF_SATELLITE_URL) or DEFAULT_SATELLITE_URL
            model = self._option(CONF_SATELLITE_MODEL) or DEFAULT_SATELLITE_MODEL
            entry = await self._async_archive_copy(
                "satellite", [url, model, lat, lon], start, end, errors, record,
                lambda a, b: async_archive_irradiance(self.hass, url, model, lat, lon, a, b, satellite_key), ("ghi",))
            sat = ac.series(entry, "ghi") or None
        if temp is not None or sat is not None or errors:
            self._weather_store.async_delay_save(lambda: self.weather_archive, 10)
        # nothing learned yet (a new installation): no state to keep, a forecast without the archive is better than none
        waiting, given_up = {}, {}
        for kind, label in (("weather", "temperature"), ("satellite", "satellite")):
            if label in errors:
                copy = self.weather_archive.get(kind) or {}
                nights = int(copy.get("failed", 0))
                (given_up if record and nights >= ac.GIVE_UP_NIGHTS else waiting)[label] = nights
        if waiting and record and self.learned:
            raise ArchiveUnavailable("; ".join(f"{name} archive unavailable ({errors[name]})" for name in waiting)
                                     + " – learning skipped, the previous learned values stay")
        for label, nights in given_up.items():
            copy = self.weather_archive.get("weather" if label == "temperature" else "satellite") or {}
            newest = max((t for name in copy.get("series") or {} for t in ac.series(copy, name)), default=None)
            errors[label] += (f" – unavailable for {nights} nights, learning runs "
                              + (f"with the local copy up to {dt_util.utc_from_timestamp(newest):%Y-%m-%d}"
                                 if newest is not None else "without this archive"))
        return temp, sat, snow

    async def _async_archive_copy(self, kind: str, key: list, start: datetime, end: datetime, errors: dict[str, str],
                                  record: bool, fetch, names: tuple[str, ...]) -> dict | None:
        """The copy of one archive, brought up to date where possible: the missing hours in pieces (ac.chunks), each
        kept as it arrives. On a failure the error goes into errors under the name the panel shows (temperature,
        satellite), the copy keeps the pieces that came, and a learning run that got none counts the night on it.

        A learning run asks again after an outage: Open-Meteo's archive may answer 502 to the first request and have
        the data moments later. The retries count per archive, not per piece, since other sites wait for their turn
        to learn meanwhile. An export or the day view has someone waiting and takes the copy instead."""
        label = "temperature" if kind == "weather" else kind
        retries = ARCHIVE_RETRIES if record else 0
        entry = before = self.weather_archive.get(kind)
        since = ac.fetch_from(entry, key, start.timestamp())
        for a, b in ac.chunks(since, end.timestamp()):
            # the last piece ends at end itself: the archives take dates, in end's time zone as before
            piece = dt_util.utc_from_timestamp(a), end if b >= end.timestamp() else dt_util.utc_from_timestamp(b)
            try:
                while True:
                    try:
                        answer = await fetch(*piece)
                        break
                    except Exception as err:  # noqa: BLE001
                        if not retries or not transient(err):
                            raise
                        retries -= 1
                        delay = random.uniform(*ARCHIVE_RETRY)      # not all installations at once
                        _LOGGER.debug("Noxcast %s archive failed (%s); retrying in %.0f s", label, err, delay)
                        await asyncio.sleep(delay)
                        if self._unloaded:
                            raise LearningStopped from None
            except LearningStopped:
                raise
            except Exception as err:  # noqa: BLE001
                errors[label] = str(err) or type(err).__name__
                _LOGGER.warning("Noxcast %s archive unavailable: %s", label, err)
                entry = ac.with_failure(entry, before, key, dt_util.utcnow().timestamp(), record)
                self.weather_archive[kind] = entry
                break
            values = answer if isinstance(answer, tuple) else (answer,)
            entry = ac.merged(entry, key, dict(zip(names, values)), a, start.timestamp())
            self.weather_archive[kind] = entry
        return entry if entry and entry.get("key") == key and entry.get("series") else None

    def _store_data(self) -> dict:
        today = self._today
        data = {
            "band": self.band,
            "low_cloud": self.low_cloud,
            "pv_backtest": self.pv_backtest,
            "model_compare": self.model_compare,
            "battery_capacity": {sid: v for sid, v in self.battery_capacity.items() if sid in self.batteries},
            "learning_changes": {sid: c for sid, c in self.learning_changes.items() if sid in self.arrays},
            "limits": self.limits,
            "exclusions": self.exclusions,
            "last_learning": self.last_learning.isoformat() if self.last_learning else None,
            "last_learning_seconds": self.last_learning_seconds,
            "learned_version": LEARNED_VERSION,
            "arrays": {sid: {"geometry": self._geometry_key(sid), "learned": la.as_dict()}
                       for sid, la in self.learned.items() if sid in self.arrays},
            # today's hours survive a restart even if the weather source no longer reports past hours
            "hours": {sid: {str(t): v for t, v in hours.items()} for sid, hours in today.hours.items()},
            "load": {"key": self._load_key(), "settings": self._load_learned_as, "base": self.load_profile.as_dict(),
                     "floor": self.floor_profile.as_dict() if self.floor_profile else None,
                     "consumers": {sid: p.as_dict() for sid, p in self.consumer_profiles.items()},
                     "backtest": self.load_backtest, "runs": self.run_profiles,
                     "models": {sid: {k: m.as_dict() for k, m in ms.items() if m} for sid, ms in self.consumer_models.items()},
                     "events": self.load_events}
            if self.load_profile else None,
            # only arrays without a forecast from the day before; the others take theirs from the archive
            "first": fc.first_to_store(today),
            # only the mean: the single models serve the archive, which can skip an outage
            "weather": {"fetched": self._weather[0], "mean": [_weather_row(w) for w in self._weather[1]],
                        **({"at": at} if (at := self._site_key()) is not None else {})}
            if self._weather else None,
        }
        # also without a run: the settings say that there was none to learn, else every start would look again
        if self.base_load and (self.run_profiles or self._load_learned_as):     # without a house load only the learned runs exist (_async_learn_runs)
            data["runs"] = {"key": self._load_key(), "settings": self._load_learned_as, "runs": self.run_profiles}
        if (at := self._site_key()) is not None:
            data["at"] = at
        return data

    # ------------------------------------------------------------------ learning

    @callback
    def _set_unloaded(self) -> None:
        self._unloaded = True

    @property
    def learning_running(self) -> bool:
        return self._learn_lock.locked()

    @property
    def satellite_filter(self) -> bool:
        return bool(self._option(CONF_SATELLITE, True))

    async def async_learn(self, backtest: bool = False) -> bool:
        """Relearn all arrays from history. Keeps the previous state on failure.

        backtest: afterwards start the backtest in the background (the nightly run), on the same history.
        """
        self._drop_day_table()
        if not self.arrays:
            return True
        async with self._learn_lock, self.hass.data.setdefault(LEARNING_TURN, asyncio.Lock()):
            if self._unloaded:       # reloaded or removed while another site learned: its successor has the store now
                return True
            start = time.monotonic()
            try:
                inputs = await self._async_learn()
            except LearningStopped:
                return True
            except ArchiveUnavailable as err:        # the archive's outage, logged already: no traceback
                self.last_learning_error = str(err)
                _LOGGER.warning("Noxcast learning skipped: %s", err)
                return False
            except Exception as err:  # noqa: BLE001
                self.last_learning_error = str(err) or type(err).__name__
                _LOGGER.exception("Noxcast learning failed; keeping the previous learned state")
                return False
        self.last_learning_error = None
        self.last_learning_seconds = round(time.monotonic() - start, 1)
        try:
            await self._async_learn_capacities()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Noxcast could not learn the battery capacity; keeping the previous one")
        self._store.async_delay_save(self._store_data, 5)
        await self.async_request_refresh()
        if backtest and (self._backtest_task is None or self._backtest_task.done()):
            self._backtest_task = self.config_entry.async_create_background_task(
                self.hass, self._async_backtest(*inputs), "noxcast backtest")
        return True

    async def _async_backtest(self, history: ln.PvHistory, now: float,
                              exclusions: list[tuple[float, float]]) -> None:
        """Compare the model with the past (backtest.py); a failure leaves the last result in place."""
        try:
            result = await self.hass.async_add_executor_job(
                self._run_backtest, dict(self.learned), self._eval_archive(), history, now, exclusions)
        except Exception:  # noqa: BLE001 – learning and forecast do not depend on it
            _LOGGER.exception("Noxcast backtest failed; keeping the last result")
            return
        self.pv_backtest = result
        self._store.async_delay_save(self._store_data, 5)

    def _installation_now(self) -> inst.Installation:
        """The installation with the batteries' current upper limits where an entity sets them: a battery held at
        80 % is full there, not at the household's level."""
        limits = {bid: self._limit(d.get(CONF_MAX_SOC), d.get(CONF_MAX_SOC_ENTITY), 100)
                  for bid, d in self.batteries.items() if d.get(CONF_MAX_SOC_ENTITY)}
        log = {bid: v["log"] for bid, v in self.limit_log.items()
               if bid in limits and v.get("entity") == self.batteries[bid].get(CONF_MAX_SOC_ENTITY)}
        return installation_of(self.config_entry, limits, log) if limits else self.installation

    async def _async_record_limits(self, now: float) -> None:
        """Note each battery's upper limit from its entity where it changed (installation.log_limit). A battery
        without a record yet starts from the entity's states the recorder still holds, so the days before Noxcast
        kept them count by the limit of their time as far as that reaches."""
        oldest = now - 365 * HISTORY_YEARS * 86400
        changed = False
        for bid, d in self.batteries.items():
            entity = d.get(CONF_MAX_SOC_ENTITY)
            if not entity:
                continue
            state = self.hass.states.get(entity)
            try:
                value = float(state.state)
            except (AttributeError, TypeError, ValueError):
                continue
            kept = self.limit_log.get(bid) or {}
            # a new entity starts a new record: the old one's values say nothing about it
            log = kept.get("log") if kept.get("entity") == entity else None
            if not log:
                log = await self._async_limit_history(entity, now)
            # stamped when the entity changed, not at this update: the hour of the change goes by the new limit
            # too. After a restart last_changed is the start, never before what was already recorded
            changed_at = min(state.last_changed.timestamp(), now)
            if log:
                changed_at = max(changed_at, float(log[-1][0]))
            new = {"entity": entity, "log": inst.log_limit(log, changed_at, value, oldest)}
            if new != kept:
                self.limit_log[bid] = new
                changed = True
        for bid in [b for b in self.limit_log if not self.batteries.get(b, {}).get(CONF_MAX_SOC_ENTITY)]:
            del self.limit_log[bid]
            changed = True
        if changed:
            self._limit_store.async_delay_save(lambda: {"batteries": self.limit_log}, 60)

    async def _async_limit_history(self, entity: str, now: float) -> list[list[float]]:
        """(time, %) of each change of the entity the recorder still holds; empty without history."""
        from homeassistant.components.recorder import get_instance, history
        try:
            states = await get_instance(self.hass).async_add_executor_job(
                history.state_changes_during_period, self.hass,
                dt_util.utc_from_timestamp(now - 365 * HISTORY_YEARS * 86400), None, entity, True, False, None, True)
        except Exception as err:  # noqa: BLE001 – the record then starts now
            _LOGGER.debug("No history for the upper limit %s: %s", entity, err)
            return []
        out: list[list[float]] = []
        for st in states.get(entity, []):
            try:
                value = float(st.state)
            except (TypeError, ValueError):
                continue
            if not out or out[-1][1] != value:
                out.append([st.last_changed.timestamp(), value])
        return out

    def _limited_arrays(self) -> set[str]:
        """Arrays with a fixed limit of their own or one shared with the other arrays of their system."""
        return set(self.installation.limited_arrays()) | {a for c in self.installation.caps for a in c.arrays}

    def _near_limit(self, history: ln.PvHistory) -> pv_backtest.NearLimit | None:
        """(array id, hour start) -> the hour was at the array's fixed limit; None without limits."""
        limited = self._limited_arrays()
        if not limited:
            return None
        peaks = {s: {t: v * history.factors.get(s, 1.0) for t, v in values.items() if v is not None}
                 for s, values in history.power_max.items()}
        hours = {sid: ct.limited_hours(self.installation, sid, peaks) for sid in limited}
        return lambda sid, t: t in hours.get(sid, ())

    def _detect_limits(self, history: ln.PvHistory, now: float,
                       exclusions: list[tuple[float, float]], fine_days: dict) -> dict[str, dict]:
        """Executor. Sensor -> limit seen in its measurements (plateau.py), for every array's sensors.

        Hours that learning leaves out do not count either: before the array's valid-since date, in excluded
        periods, and with a full battery, whose cut (zero export, feed-in limit) can look flat but is no fixed limit.
        fine_days: the days of the 5-minute archive within the window.
        """
        day_of = pv_backtest.local_day(dt_util.get_default_time_zone())
        out = {}
        for arr in self.arrays.values():
            change = pt.clear_change(self.site, arr.geometry)

            # a system following the load at a flat base load would look like a limit too
            def keep(t: float, since=arr.valid_since, own=history.full.get(arr.subentry_id, frozenset())
                     | history.held.get(arr.subentry_id, frozenset()) | history.charge.get(arr.subentry_id, frozenset())
                     | history.unsure.get(arr.subentry_id, frozenset())
                     | history.output.get(arr.subentry_id, frozenset())) -> bool:
                return ((since is None or t >= since) and t - t % 3600 not in own
                        and not any(a <= t < b for a, b in exclusions))

            for s in arr.sensors:
                f = history.factors.get(s, 1.0)
                mean, low, high = ({t: v * f for t, v in (series.get(s) or {}).items() if v is not None and keep(t)}
                                   for series in (history.power, history.power_min, history.power_max))
                found = pt.detect(mean, low, high, now, day_of, change,
                                  {t: v for t, v in fn.series(fine_days, s).items() if keep(t)})
                if found is not None:
                    out[s] = found.as_dict()
        return out

    def _detect_system_limits(self, history: ln.PvHistory, now: float,
                              exclusions: list[tuple[float, float]], fine_days: dict) -> dict[str, dict]:
        """Executor. System id -> output limit seen in the summed 5-minute means of its PV sensors (plateau.detect_sum),
        for systems without a battery below them and without an output limit, with two sensors or more (one alone is
        _detect_limits), whose arrays have been learned (the sum is read against their learned clear sky). Not for a
        system that follows the house load or delivers a fixed power: that cut is no limit. Not for a parent whose
        PV all sits in one subsystem: the subsystem gets the suggestion. The same hours are left out as in
        _detect_limits."""
        day_of = pv_backtest.local_day(dt_util.get_default_time_zone())
        out = {}
        def members(x: sy.System) -> set[str]:
            return {a for y in (x, *(self.systems[c] for c in x.children)) for a in y.arrays if a in self.arrays}

        for s in self.systems.values():
            tree = [s, *(self.systems[c] for c in s.children)]
            if s.get(CONF_OUTPUT_LIMIT) or any(x.battery for x in tree) or any(
                    sy.behaviour(self.systems, x.id, CONF_REGULATION) in ("load", "fixed") for x in tree):
                continue
            arrays = [self.arrays[a] for x in tree for a in x.arrays if a in self.arrays]
            sensors = [x for arr in arrays for x in arr.sensors]
            if len(sensors) < 2 or any(arr.subentry_id not in self.learned for arr in arrays) or any(
                    members(self.systems[c]) == members(s) for c in s.children):
                continue
            since = max((arr.valid_since for arr in arrays if arr.valid_since is not None), default=None)
            own = frozenset().union(*(history.full.get(arr.subentry_id, frozenset())
                                      | history.charge.get(arr.subentry_id, frozenset())
                                      | history.unsure.get(arr.subentry_id, frozenset()) for arr in arrays))

            def keep(t: float, since=since, own=own) -> bool:
                return ((since is None or t >= since) and t - t % 3600 not in own
                        and not any(a <= t < b for a, b in exclusions))

            steps = pt.summed_steps({x: {t: v for t, v in fn.series(fine_days, x).items() if keep(t)} for x in sensors})
            clear = pt.learned_clear(self.site, [(arr.geometry, self.learned[arr.subentry_id]) for arr in arrays])
            found = pt.detect_sum(steps, now, day_of, clear)
            if found is not None:
                out[s.id] = found.as_dict()
        return out

    async def async_dismiss_system_limit(self, system: str, peak_w: float) -> None:
        """The user said the system has no output limit at this level: no notice until the level moves."""
        kept = {s: w for s, w in self.limits["dismissed_systems"].items() if s in self.systems}
        self.limits["dismissed_systems"] = {**kept, system: float(peak_w)}
        await self._store.async_save(self._store_data())
        self.async_update_listeners()

    async def async_dismiss_limit(self, sensors: list[str], peak_w: float) -> None:
        """The user said these sensors have no limit at this level: no notice until the level moves (plateau.py).

        Saved at once: a reload right after (another notice answered with a limit) reads the file anew.
        """
        configured = {s for a in self.arrays.values() for s in a.sensors}
        dismissed = {s: w for s, w in self.limits["dismissed"].items() if s in configured}
        self.limits["dismissed"] = {**dismissed, **{s: float(peak_w) for s in sensors}}
        await self._store.async_save(self._store_data())
        self.async_update_listeners()

    def _run_backtest(self, learned: dict[str, LearnedArray], archive: dict, history: ln.PvHistory, now: float,
                      exclusions: list[tuple[float, float]]) -> dict:
        """Executor. On copies: whatever happens here cannot reach the learned state or the archive."""
        start = time.monotonic()
        result = pv_backtest.run(self.site, self.arrays, copy.deepcopy(learned), history, copy.deepcopy(archive), now,
                                 exclusions, dt_util.get_default_time_zone(),
                                 limits=self.installation.limited_arrays(), caps=self.installation.forecast_caps(),
                                 near_limit=self._near_limit(history))
        seconds = round(time.monotonic() - start, 1)
        _LOGGER.info("PV backtest took %.1f s: replay %s, hold-out %s", seconds, result["replay"]["total"],
                     result["holdout"]["total"])
        return {**result, "seconds": seconds}

    def _basis(self, learned: dict[str, LearnedArray], history: ln.PvHistory,
               exclusions: list[tuple[float, float]]) -> None:
        """Executor. What learning saw per array (databasis.summary), on the history it learned from."""
        for sid, la in learned.items():
            arr = self.arrays[sid]
            table = databasis.hour_table(self.site, arr, la, history, exclusions)
            la.basis = databasis.summary(self.site, table, arr.geometry.peak_w,
                                         ln.left_out(self.site, arr, history).snow_capped)

    async def _async_learn(self) -> tuple[ln.PvHistory, float, list[tuple[float, float]]]:
        """Learn everything; returns what the backtest needs: history, time, exclusions."""
        now = dt_util.utcnow()
        # one sun path cache for the whole run: basis, archive, limits and band go over the same hours again
        with sun_paths_kept():
            history, exclusions = await self._async_pv_history(now)
            if self.fine and history.satellite_ghi:
                # the inner dicts copied too: recording the 5-minute values (add_day, prune) changes them on the
                # event loop, also while a first learning run after a new array iterates them in the executor
                days = {d: dict(v) for d, v in self.fine.items()}
                try:
                    fine = await self.hass.async_add_executor_job(ln.fine_history, self.site, history, days)
                    history = replace(history, fine=fine)
                except Exception:  # noqa: BLE001 – the 5-minute proofs only refine the map; learn without them
                    _LOGGER.exception("Noxcast could not prepare the 5-minute values for learning")
            air_temp = history.air_temp
            learned = await self.hass.async_add_executor_job(
                ln.learn_arrays, self.site, self.arrays, history, now.timestamp(), exclusions)
            try:
                await self.hass.async_add_executor_job(self._basis, learned, history, exclusions)
            except Exception:  # noqa: BLE001 – only for the panel; learning and forecast do not depend on it
                _LOGGER.exception("Noxcast could not summarise the data basis")
            # a copy: add_history replaces days of the live dict, and merged() tells those by identity
            base = dict(self.forecast_archive)
            work = await self.hass.async_add_executor_job(self._record_archive, base, learned, history, now.timestamp())
            # the forecast may have stored a new snapshot or history stamp in the meantime (archive.py, merged)
            self.forecast_archive = fc_archive.merged(self.forecast_archive, base, work)
            previous = {sid: la for sid, la in self.learned.items() if sid in learned}
            self.learned.update(learned)          # applied in one step on the event loop
            try:
                self.learning_changes = await self.hass.async_add_executor_job(
                    self._learning_changes, previous, learned, dt_util.now().year)
            except Exception:  # noqa: BLE001 – only for the panel; learning and forecast do not depend on it
                self.learning_changes = {}        # the last comparison is a run older now: not shown as the last run
                _LOGGER.exception("Noxcast could not compare the learned state with the last run")
            try:
                # only the window's days of the 5-minute archive, which holds years; expanded in the executor
                first = (dt_util.now() - timedelta(days=pt.WINDOW_DAYS + 1)).date().isoformat()
                fine_days = {d: dict(v) for d, v in self.fine.items() if d >= first}
                self.limits["detected"] = await self.hass.async_add_executor_job(
                    self._detect_limits, history, now.timestamp(), exclusions, fine_days)
                self.limits["systems"] = await self.hass.async_add_executor_job(
                    self._detect_system_limits, history, now.timestamp(), exclusions, fine_days)
            except Exception:  # noqa: BLE001 – only a suggestion; learning and forecast do not depend on it
                _LOGGER.exception("Noxcast could not look for power limits; keeping the last result")
            self.band = await self.hass.async_add_executor_job(self._learn_band, history, exclusions)
            try:
                before = self.low_cloud
                # the whole archive: the last winter still counts when the next one begins
                self.low_cloud = await self.hass.async_add_executor_job(
                    lambda archive: lowcloud.judge(self.site, fc_archive.days(archive), before), self.forecast_archive)
                if lowcloud.active(before) != lowcloud.active(self.low_cloud):
                    _LOGGER.info("The rule for closed low cloud is now %s here: %s",
                                 "on" if self.low_cloud["active"] else "off", self.low_cloud)
            except Exception:  # noqa: BLE001 – the forecast goes on with the last verdict
                _LOGGER.exception("Noxcast could not check the rule for low cloud; keeping the last verdict")
        await self._async_forecast_error()
        if self.house_load:
            await self._async_learn_load(now, air_temp)
        elif self.base_load:
            await self._async_learn_runs(now)
        self.last_learning = now
        self._archive_store.async_delay_save(self._archive_data, 5)
        return history, now.timestamp(), exclusions

    def _learning_changes(self, previous: dict[str, LearnedArray], learned: dict[str, LearnedArray],
                          year: int) -> dict[str, dict]:
        """Per array what this run changed against the last one (learnchange.changes)."""
        return {sid: lc.changes(self.site, self.arrays[sid].geometry, previous.get(sid), la, year)
                for sid, la in learned.items() if sid in self.arrays}

    async def _async_pv_history(self, now: datetime, start: datetime | None = None, archives: bool = True,
                                record: bool = True) -> tuple[ln.PvHistory, list[tuple[float, float]]]:
        """The arrays' history as learning sees it and the exclusions.

        start: from when (default: the whole learning history); archives: also fetch the temperature and
        satellite archives, which only learning needs; record: see _async_archives.
        """
        start_given, start = start, start or now - timedelta(days=365 * HISTORY_YEARS)
        sensor_ids = sorted({s for a in self.arrays.values() for s in a.sensors})
        factors = await async_power_factors(self.hass, sensor_ids)
        self._factors = factors
        power = await async_hourly_statistics(self.hass, sensor_ids, start, "mean")
        # hourly minimum and maximum tell steady hours from hours with passing clouds or dropouts
        power_min = await async_hourly_statistics(self.hass, sensor_ids, start, "min")
        power_max = await async_hourly_statistics(self.hass, sensor_ids, start, "max")
        installation = self._installation_now()
        soc = await async_hourly_statistics(self.hass, installation.soc_sensors(), start, "max")
        charging = await self._async_charge_means(installation, start)
        # the kept 5-minute means are in W already: charge_power only turns the sign of an inverted sensor. A
        # battery sensor that is also a PV sensor is kept with the PV's periods only: its hours go by the hourly mean
        pv_sensors = set(sensor_ids)
        own = [m for m in installation.meters() if m.sensor not in pv_sensors]
        days = dict(self.fine)
        fine = inst.charge_power(own, await self.hass.async_add_executor_job(
            lambda: {c.sensor: fn.series(days, c.sensor) for c in own}), {})
        air_temp, satellite_ghi, snowfall = await self._async_archives(start, now, record) if archives else (None, None, None)
        grid_low = await self._async_grid_low(installation, start)
        blocked = {sid: installation.battery_hours(sid, soc, charging, fine, grid_low) for sid in self.arrays}
        full = {sid: frozenset(f) for sid, (f, _, _) in blocked.items()}
        output = await self.hass.async_add_executor_job(
            self._output_hours, installation, power, power_max, factors, charging, fine, days)
        charge = {sid: frozenset(m) for sid, (_, m, _) in blocked.items()}
        unsure = {sid: frozenset(u) for sid, (_, _, u) in blocked.items() if u}
        # with the grid sensor an hour without its value may count as held back too (installation.missing_grid);
        # the household's PV includes the frozen sensors of swapped devices, which fed in before their swap
        frozen = {sid: f for sid, f in self.frozen.items() if sid in self.arrays}
        merged = sw.merge(ln.PvHistory(power, power_min, power_max, factors), frozen)
        peak = _household_peak(merged.power, merged.power_max, merged.factors)
        gaps = {sid: frozenset(installation.missing_grid(
                    sid, grid_low, {t for s in self.arrays[sid].sensors for t in power.get(s, {})}, peak))
                for sid in self.arrays if sid in installation.held and self.grid}
        held = {sid: frozenset(installation.held_hours(sid, grid_low)) | gaps.get(sid, frozenset())
                for sid in self.arrays if sid in installation.held}
        if start_given is None:
            self.grid_without_statistics = self._grid_silent(installation, grid_low, now.timestamp())
        history = ln.PvHistory(power, power_min, power_max, factors, air_temp, satellite_ghi, full, charge, held,
                               unsure, snowfall, output=output, no_grid={s: g for s, g in gaps.items() if g})
        history = sw.merge(history, frozen)
        return history, [(e["start"], e["end"]) for e in self.exclusions]

    def _grid_silent(self, installation: inst.Installation, grid_low: dict[float, float], now: float) -> bool:
        """Whether learning reads the grid sensor but it gave no statistics for GRID_SILENT_DAYS (no state class,
        excluded from the recorder, or stopped): every hour it should judge is then a gap (issues.py)."""
        if not self.grid or not installation.needs_grid():
            return False
        return not any(t >= now - GRID_SILENT_DAYS * 86400 for t in grid_low)

    async def _async_check_grid(self) -> None:
        """The grid sensor's statistics of the last days at the start, so that the repair holds before the next
        learning run, which would otherwise be the first to set it."""
        installation = self._installation_now()
        now = dt_util.utcnow().timestamp()
        try:
            low = await self._async_grid_low(installation, dt_util.utc_from_timestamp(now - GRID_SILENT_DAYS * 86400))
        except Exception as err:  # noqa: BLE001 – learning checks again
            _LOGGER.debug("Grid statistics unavailable: %s", err)
            return
        self.grid_without_statistics = self._grid_silent(installation, low, now)

    async def async_hour_tables(self, only: str | None = None) -> dict[str, dict]:
        """Per learned array (or only that one) every daylight hour with its status and reasons (databasis.py), for
        the diagnostics download and the export; fetched anew, nothing is kept. One at a time: each fetches the whole
        history and both archives."""
        arrays = {sid: arr for sid, arr in self.arrays.items() if sid in self.learned and only in (None, sid)}
        if not arrays:
            return {}
        async with self._hours_lock:
            history, exclusions = await self._async_pv_history(dt_util.utcnow(), record=False)
            learned = dict(self.learned)

            def tables() -> dict[str, dict]:
                return {sid: databasis.hour_table(self.site, arr, learned[sid], history, exclusions)
                        for sid, arr in arrays.items()}
            return await self.hass.async_add_executor_job(tables)

    async def async_day(self, sid: str, day: date) -> dict | None:
        """The hour table rows of one solar day for the panel's day view; None without that array. The whole table
        is kept for a few minutes, so clicking through the calendar does not fetch the history again for each day."""
        async with self._day_lock:
            cached = self._day_table
            if cached and cached[0] == sid:
                table = cached[1]
            else:
                self._drop_day_table()
                gen = self._day_gen
                tables = await self.async_hour_tables(sid)
                if sid not in tables:
                    return None
                table = tables[sid]
                # relearned or an excluded period changed meanwhile: answer this click, keep nothing
                if gen == self._day_gen:
                    self._day_table = (sid, table)
                    self._day_drop = async_call_later(self.hass, DAY_TABLE_SECONDS, self._drop_day_table)
        return await self.hass.async_add_executor_job(databasis.day_rows, self.site, table, day)

    @callback
    def _drop_day_table(self, _now: datetime | None = None) -> None:
        self._day_table = None
        self._day_gen += 1
        if self._day_drop is not None:
            self._day_drop()
            self._day_drop = None

    async def _async_forecast_error(self) -> None:
        """Renew the forecast error sensor's figures; they change only when the nightly run adds actuals."""
        since = dt_util.now().date() - timedelta(days=ERROR_DAYS)
        try:
            self.forecast_error = await self.hass.async_add_executor_job(
                fc_archive.error_report, dict(self.forecast_archive), since,
                {sid: a.name for sid, a in self.arrays.items()})
        except Exception:  # noqa: BLE001
            # a diagnostic figure: it must not stop setup or the rest of the learning run
            _LOGGER.warning("Forecast error could not be computed from the archive", exc_info=True)

    def _record_archive(self, base: dict, learned: dict[str, LearnedArray], history: ln.PvHistory, now: float) -> dict:
        """Executor. On a copy: the event loop reads and stores the live archive meanwhile."""
        work = copy.deepcopy(base)
        ln.record_archive(work, self.site, self.arrays, learned, history, now, self.installation)
        return work

    def _eval_archive(self) -> dict:
        """The archived days the band and the backtest learn from (EVAL_DAYS)."""
        return fc_archive.recent(self.forecast_archive, dt_util.now().date() - timedelta(days=EVAL_DAYS))

    def _learn_band(self, history: ln.PvHistory | None = None,
                    exclusions: list[tuple[float, float]] | None = None) -> dict:
        """Forecast band from the archive, with the clear-sky output of the current learned model. Executor.

        With the learning run's history, the hours learning leaves out (days without output, snow, excluded
        periods) are left out of the band too; at startup, until the first learning run, the band takes every hour.
        """
        keep = None
        if history is not None:
            left = frozenset().union(*(ln.left_out(self.site, arr, history).hours for arr in self.arrays.values()))
            spans = exclusions or []

            def keep(ts: float) -> bool:
                return ts not in left and not any(a <= ts < b for a, b in spans)
        return bd.from_archive(self._eval_archive(), self.site, {sid: a.geometry for sid, a in self.arrays.items()},
                               self.learned, keep=keep, limits=self.installation.limited_arrays(),
                               caps=self.installation.forecast_caps())

    async def _async_load_series(self, start: datetime, period: str = "hour") -> dict[str, Series]:
        """House load and consumer power in W: {sensor: {hour start: mean W}}.

        Consumers without a power sensor use their energy sensor: the hourly change in Wh is the mean W, and an hour
        without a statistic counts as 0 (see load.fill_counter_gaps).
        """
        ids = [self.house_load] * bool(self.house_load) + [c.sensor for c in self.consumers.values() if c.sensor]
        energy = [c.energy for c in self.consumers.values() if not c.sensor]
        factors = await async_power_factors(self.hass, ids)
        stats = await async_hourly_statistics(self.hass, ids, start, "mean", period)
        if energy:
            factors.update(await async_power_factors(self.hass, energy, ENERGY_UNIT_FACTORS))
            stats.update(await async_hourly_statistics(self.hass, energy, start, "change", period))
        out = {sid: {t: max(v, 0.0) * factors.get(sid, 1.0) if sid in energy else v * factors.get(sid, 1.0)
                     for t, v in stats.get(sid, {}).items() if v is not None}
               for sid in ids + energy}
        # the house load's hours mark where a counter without a statistic stood still; without one, every hour since
        # start counts
        hours = out.get(self.house_load) if self.house_load else None
        if hours is None:
            first = int(start.timestamp()) // 3600 * 3600 + 3600
            hours = range(first, int(dt_util.utcnow().timestamp()) // 3600 * 3600, 3600)
        for sid in energy:
            out[sid] = lf.fill_counter_gaps(out[sid], hours)
        return out

    async def _async_load_floor(self, start: datetime) -> Series:
        """Hourly minimum of the house load in W (the base-load floor before consumers are subtracted)."""
        factor = (await async_power_factors(self.hass, [self.house_load])).get(self.house_load, 1.0)
        stats = await async_hourly_statistics(self.hass, [self.house_load], start, "min")
        return {t: v * factor for t, v in stats.get(self.house_load, {}).items() if v is not None}

    async def async_day_flows(self, start: float, end: float, pv: Series) -> dict | None:
        """Where the energy of [start, end) went (see flows.py); None without house load and batteries."""
        socs = {d[CONF_SOC_SENSOR]: float(d.get(CONF_CAPACITY) or 0) * 1000
                for d in self.batteries.values() if d.get(CONF_SOC_SENSOR)}
        if not self.house_load and not socs and not self.grid:
            return None
        a, b = dt_util.utc_from_timestamp(start - 3600), dt_util.utc_from_timestamp(end + 3600)
        load = battery = grid = None
        if self.grid:
            factor = (await async_power_factors(self.hass, [self.grid])).get(self.grid, 1.0) * self.grid_sign
            stats = await async_hourly_statistics(self.hass, [self.grid], a, "mean", end=b)
            grid = {t: v * factor for t, v in stats.get(self.grid, {}).items() if v is not None}
        if self.house_load:
            factor = (await async_power_factors(self.hass, [self.house_load])).get(self.house_load, 1.0)
            stats = await async_hourly_statistics(self.hass, [self.house_load], a, "mean", end=b)
            load = {t: v * factor for t, v in stats.get(self.house_load, {}).items() if v is not None}
        if socs:
            stats = await async_hourly_statistics(self.hass, list(socs), a, "mean", end=b)
            parts: dict[float, list[float]] = {}
            for sid, capacity in socs.items():
                soc = {t: v for t, v in stats.get(sid, {}).items() if v is not None}
                for t, wh in fl.battery_energy(soc, capacity).items():
                    parts.setdefault(t, []).append(wh)
            battery = {t: sum(v) for t, v in parts.items() if len(v) == len(socs)}   # every battery known
        return fl.day_flows(pv, load, battery, start, end, grid)

    async def _async_relearn_load(self) -> None:
        """Only the load part of a learning run, after a change of _load_settings: it takes seconds, so a consumer
        that is flexible now gets its run, and a regulated one its model, without waiting for the night. The
        temperature comes from the local archive copy. A failure leaves the learned state; the next run tries again."""
        async with self._learn_lock:
            if self._unloaded or self._load_learned_as == self._load_settings():     # a full run came first
                return
            now = dt_util.utcnow()
            try:
                if self.house_load:
                    url = self._option(CONF_ARCHIVE_URL) or DEFAULT_ARCHIVE_URL
                    copy = self.weather_archive.get("weather")
                    known = (self._option(CONF_ARCHIVE_TEMPERATURE, True) and copy
                             and copy.get("key") == [url, self.site.latitude, self.site.longitude])
                    await self._async_learn_load(now, ac.series(copy, "temperature") or None if known else None)
                else:
                    await self._async_learn_runs(now)
            except Exception:  # noqa: BLE001 – the nightly run learns it again
                _LOGGER.exception("Noxcast could not relearn the load after a change of its settings")
                return
        self._store.async_delay_save(self._store_data, 5)
        await self.async_request_refresh()

    async def _async_learn_runs(self, now: datetime) -> None:
        """Without a house load only the runs of flexible consumers are learned, from their own sensors: the
        planner needs a run's power and length, and the fixed base load leaves nothing else to learn."""
        flexible = {sid: c for sid, c in self.consumers.items() if c.timing == lf.TIMING_FLEXIBLE}
        if not flexible:
            self.run_profiles = {}
            self._load_learned_as = self._load_settings()
            return
        series = await self._async_load_series(now - timedelta(days=lf.PROFILE_DAYS + lf.BACKTEST_DAYS + 1))
        self.run_profiles = ln.learn_runs(flexible, {sid: series.get(c.series_id, {}) for sid, c in flexible.items()})
        self._load_learned_as = self._load_settings()

    async def _async_learn_load(self, now: datetime, air_temp: Series | None = None) -> None:
        """Base-load and consumer profiles from the recent weeks, plus a replay of the last days."""
        days = lf.PROFILE_DAYS + lf.BACKTEST_DAYS + 1
        series = await self._async_load_series(now - timedelta(days=days))
        if not series.get(self.house_load):
            _LOGGER.warning("No long-term statistics for the house load %s; load forecast disabled", self.house_load)
            return
        tz = zone = dt_util.get_default_time_zone()
        if self.day_type_entity:
            self.day_types = await self._async_day_types(now - timedelta(days=days), now)
            zone = lf.DayTypeZone(tz, self.day_types)
        floor = await self._async_load_floor(now - timedelta(days=days))
        # regulated consumers: a year of history, so the relation to the temperature spans the seasons
        year = None
        if air_temp and any(c.kind == lf.KIND_REGULATED and c.timing == lf.TIMING_FIXED for c in self.consumers.values()):
            year = await self._async_load_series(now - timedelta(days=lf.REGULATED_DAYS))
        try:
            fine = await self._async_load_series(now - timedelta(days=ev.DAYS), "5minute")
        except Exception as err:  # noqa: BLE001 – only the suggestions are missing
            _LOGGER.debug("5-minute statistics unavailable: %s", err)
            fine = None
        history = ln.LoadHistory(series, floor, year, fine)
        learned = await self.hass.async_add_executor_job(
            ln.learn_load, self.house_load, self.consumers, history, zone, tz, dt_util.start_of_local_day().timestamp(),
            now.timestamp(), air_temp)
        if not air_temp and self._option(CONF_ARCHIVE_TEMPERATURE, True):     # an outage: the relation learned before stays
            for sid, models in learned.models.items():
                c, old = self.consumers[sid], self.consumer_models.get(sid, {}).get("regulated")
                if old and c.kind == lf.KIND_REGULATED and c.timing == lf.TIMING_FIXED:
                    models.setdefault("regulated", old)
        self.load_profile, self.floor_profile = learned.profile, learned.floor
        self.consumer_profiles, self.consumer_models = learned.consumers, learned.models
        self.load_backtest, self.run_profiles = learned.backtest, learned.runs
        self._load_learned_as = self._load_settings()
        if fine is not None:                  # unavailable: the last suggestions stay
            self.load_events = learned.events

    async def _async_day_types(self, start: datetime, end: datetime) -> dict:
        """Day type per local date from the history of the day-type entity; empty if there is none."""
        from homeassistant.components.recorder import get_instance, history

        try:
            states = await get_instance(self.hass).async_add_executor_job(
                history.state_changes_during_period, self.hass, start, end, self.day_type_entity,
                True, False, None, True)
        except Exception as err:  # noqa: BLE001 – without history the weekday decides
            _LOGGER.warning("No history for the day-type entity %s: %s", self.day_type_entity, err)
            return {}
        changes = [(s.last_changed.timestamp(), s.state) for s in states.get(self.day_type_entity, [])]
        return lf.day_types_from_states(changes, dt_util.get_default_time_zone(), start.timestamp(), end.timestamp())

    def _zone(self, now: float):
        """The local time zone, with the known day types and today's from the entity's current state."""
        tz = dt_util.get_default_time_zone()
        if not self.day_type_entity:
            return tz
        types = dict(self.day_types)
        state = self.hass.states.get(self.day_type_entity)
        if state is not None and state.state not in ("unknown", "unavailable"):
            types[dt_util.as_local(dt_util.utc_from_timestamp(now)).date()] = lf.DAY_TYPE_STATES.get(state.state, state.state)
        return lf.DayTypeZone(tz, types)

    async def _async_load_forecast(self, now: float, end: float,
                                   temps: Series | None = None) -> lf.LoadForecast | None:
        """Load forecast with the correction from the last hours and the consumers running now."""
        if self.base_load:
            running = {sid: run for sid, c in self.consumers.items() if (run := await self._async_run(c, now))}
            return fc.fixed_load(self.base_load, self.consumers, running, dt_util.get_default_time_zone(), now, end)
        if not self.house_load or self.load_profile is None:
            return None
        try:
            # from midnight on, so today's program runs can be counted
            start = min(now - (lf.K_HOURS + 2) * 3600, dt_util.start_of_local_day().timestamp())
            series = await self._async_load_series(dt_util.utc_from_timestamp(start))
        except Exception as err:  # noqa: BLE001 – without recent values the profile alone is used
            _LOGGER.debug("Recent load statistics unavailable: %s", err)
            series = {}
        floor = None
        if self.floor_profile is not None and series:
            try:
                floor = await self._async_load_floor(dt_util.utc_from_timestamp(start))
            except Exception as err:  # noqa: BLE001 – without the floor only the correction factor applies
                _LOGGER.debug("Load floor statistics unavailable: %s", err)
        running = {sid: run for sid, c in self.consumers.items() if (run := await self._async_run(c, now))}
        return fc.load(self.house_load, self.consumers, self.load_profile, self.floor_profile, self.consumer_profiles,
                       self.consumer_models, series, floor, running, self._zone(now), dt_util.get_default_time_zone(),
                       now, end, dt_util.start_of_local_day().timestamp(), temps)

    def _limit(self, number, entity: str | None, default: float) -> float:
        """A limit in percent: the entity's current value if set and readable, else the number."""
        state = self.hass.states.get(entity) if entity else None
        try:
            return float(state.state)
        except (AttributeError, TypeError, ValueError):
            return float(number) if number is not None else default

    def _battery_units(self) -> list[bt.Battery]:
        """The configured batteries with their current state of charge, limits and plan."""
        units = []
        now = dt_util.utcnow().timestamp()
        self.plan_status = {}
        for sid, d in self.batteries.items():
            state = self.hass.states.get(d.get(CONF_SOC_SENSOR) or "")
            try:
                soc = float(state.state) / 100
            except (AttributeError, TypeError, ValueError):
                soc = None
            # the system says where the battery sits: before its output (DC, its arrays and the output limit
            # count) or at the house (AC, own inverter)
            system = self.systems.get(d.get(CONF_SYSTEM) or "")
            house = sy.charges_from_house(self.systems, d.get(CONF_SYSTEM))
            coupling = bt.COUPLING_AC if house else bt.COUPLING_DC
            eff = d.get(CONF_EFFICIENCY)
            # what the battery shows in its level and power beats the entered capacity; an entered efficiency stays
            learned = self.learned_capacities.get(sid) or {}
            eff = eff or (learned["efficiency"] * 100 if learned else None)
            units.append(bt.Battery(
                capacity_wh=learned.get("capacity_wh") or float(d.get(CONF_CAPACITY, 0)) * 1000, soc=soc,
                max_soc=self._limit(d.get(CONF_MAX_SOC), d.get(CONF_MAX_SOC_ENTITY), 100) / 100,
                min_soc=min(100.0, self._limit(d.get(CONF_MIN_SOC), d.get(CONF_MIN_SOC_ENTITY), 0) + float(d.get(CONF_RESERVE) or 0)) / 100,
                efficiency=float(eff) / 100 if eff else bt.DEFAULT_EFFICIENCY.get(coupling, 0.95),
                max_charge_w=float(d[CONF_MAX_CHARGE]) if d.get(CONF_MAX_CHARGE) else None,
                max_discharge_w=float(d[CONF_MAX_DISCHARGE]) if d.get(CONF_MAX_DISCHARGE) else None,
                output_w=float(system.get(CONF_OUTPUT_LIMIT)) if system and system.get(CONF_OUTPUT_LIMIT) else None,
                arrays=system.arrays if system and not house else (),
                shared=self._shared_cap(system),
                # the top-level system: its batteries are one storage, separate systems each their own
                unit=(system.parent or system.id) if system else None,
                fixed_w=sy.fixed_power(self.systems[system.parent or system.id]) if system else None,
                from_house=house, plan=self._plan(sid, d, now)))
        # the batteries of one system are one storage and follow one plan: different entities leave it out
        groups: dict[str | None, list[str]] = {}
        for sid, u in zip(self.batteries, units):
            groups.setdefault(u.unit, []).append(sid)
        for key, sids in groups.items():
            if len({self.batteries[s].get(CONF_PLAN_ENTITY) for s in sids}) > 1:
                for s in sids:
                    if s in self.plan_status:
                        self.plan_status[s] = {**self.plan_status[s], "state": "mixed", "unit": key or ""}
                units = [replace(u, plan=()) if sid in sids else u for sid, u in zip(self.batteries, units)]
        return units

    @staticmethod
    def _capacity_key(d: dict) -> list:
        """What a learned capacity belongs to: another capacity or other sensors mean another battery or measurement."""
        return [d.get(CONF_CAPACITY), d.get(CONF_SOC_SENSOR), d.get(CONF_BATTERY_POWER), bool(d.get(CONF_BATTERY_INVERT))]

    @property
    def learned_capacities(self) -> dict[str, dict]:
        """Per battery the learned capacity and round trip that still belong to its settings (battery.learn_capacity)."""
        return {sid: v for sid, v in self.battery_capacity.items()
                if sid in self.batteries and v.get("capacity_wh") and v.get("key") == self._capacity_key(self.batteries[sid])}

    async def _async_learn_capacities(self) -> None:
        """What each battery with a power sensor shows as capacity and round trip, from its recent level and power
        (battery.learn_capacity).

        Only runs since the battery's settings last changed count ("since"): after an expansion with the new capacity
        entered, the old battery's runs would otherwise hold the old capacity for months. A night without enough runs
        (statistics purged, a summer without deep cycles) keeps what was learned instead of falling back."""
        found = {sid: d for sid, d in self.batteries.items() if d.get(CONF_SOC_SENSOR) and d.get(CONF_BATTERY_POWER)}
        if not found:
            self.battery_capacity = {}
            return
        now = dt_util.utcnow()
        basis = {}
        for sid, d in found.items():
            prev, key = self.battery_capacity.get(sid) or {}, self._capacity_key(d)
            basis[sid] = prev if prev.get("key") == key and prev.get("since") else {"key": key, "since": now.timestamp()}
        start = now - timedelta(days=bt.CAPACITY_DAYS)
        power_ids = sorted({d[CONF_BATTERY_POWER] for d in found.values()})
        socs = await async_hourly_statistics(self.hass, sorted({d[CONF_SOC_SENSOR] for d in found.values()}), start, "mean")
        powers = await async_hourly_statistics(self.hass, power_ids, start, "mean")
        factors = await async_power_factors(self.hass, power_ids)
        out = {}
        for sid, d in found.items():
            since = basis[sid]["since"]
            sign = (-1.0 if d.get(CONF_BATTERY_INVERT) else 1.0) * factors.get(d[CONF_BATTERY_POWER], 1.0)
            soc = {t: v / 100 for t, v in socs.get(d[CONF_SOC_SENSOR], {}).items() if v is not None and t >= since}
            power = {t: v * sign for t, v in powers.get(d[CONF_BATTERY_POWER], {}).items() if v is not None and t >= since}
            learned = await self.hass.async_add_executor_job(bt.learn_capacity, soc, power)
            out[sid] = {**basis[sid], **learned} if learned else basis[sid]
        self.battery_capacity = out

    def _shared_cap(self, system: sy.System | None) -> tuple[str, float, tuple[str, ...]] | None:
        """The output limit a battery's system shares with the other subsystems of its system (battery.Battery)."""
        return sy.shared_limit(self.systems, system.id) if system else None

    def run_profile(self, sid: str) -> pl.RunProfile | None:
        """A flexible consumer's run: configured values first, learned ones otherwise."""
        c = self.consumers[sid]
        return pl.run_profile(sid, c.run_power, c.run_minutes, self.run_profiles.get(sid))

    def _value(self, entity_id: str | None, table: dict[str, float]) -> float | None:
        state = self.hass.states.get(entity_id) if entity_id else None
        try:
            return float(state.state) * table.get(state.attributes.get("unit_of_measurement"), 1.0)
        except (AttributeError, TypeError, ValueError):
            return None

    async def _async_run(self, c: ConsumerConfig, now: float) -> lf.Run | None:
        """The consumer's run now: power from its sensor or energy / elapsed time, minutes still to go."""
        power, energy = self._value(c.sensor, POWER_UNIT_FACTORS), self._value(c.energy, ENERGY_UNIT_FACTORS)
        elapsed = self._value(c.elapsed, MINUTE_FACTORS)
        if power is None and energy is not None and elapsed and elapsed > 0:
            energy = lf.run_energy(energy, await self._async_energy_since(c.energy, now - elapsed * 60))
        return lf.current_run(power, self._value(c.remaining, MINUTE_FACTORS), energy, elapsed)

    async def _async_energy_since(self, entity_id: str, start: float) -> list[float]:
        """The energy sensor's values in Wh since start, including the one it had then; empty without history."""
        from homeassistant.components.recorder import get_instance, history
        try:
            states = await get_instance(self.hass).async_add_executor_job(
                history.state_changes_during_period, self.hass, dt_util.utc_from_timestamp(start), None, entity_id,
                False, False, None, True)
        except Exception as err:  # noqa: BLE001 – without history the run counts with its learned profile only
            _LOGGER.debug("No history for the energy sensor %s: %s", entity_id, err)
            return []
        out = []
        for s in states.get(entity_id, []):
            try:
                out.append(float(s.state) * ENERGY_UNIT_FACTORS.get(s.attributes.get("unit_of_measurement"), 1.0))
            except (TypeError, ValueError):
                continue
        return out

    def _archive_data(self) -> dict:
        return fc_archive.to_store(self.forecast_archive)

    def _day_ahead(self, day: date, day_start: float, day_end: float) -> dict[str, fc.Fixed]:
        """Today's forecast as the archive keeps it from the day before, per array."""
        try:
            return fc.day_ahead_of(fc_archive.day(self.forecast_archive, day), self.arrays, day_start, day_end)
        except Exception as err:  # noqa: BLE001 – a damaged day must not stop the forecast: today's first one stands in
            if self._unread_day != day:                 # once a day, not with every update
                _LOGGER.warning("The archived forecast of today could not be read (%s); today is compared with its first "
                                "forecast instead", err)
            self._unread_day = day
            return {}

    def _archive_forecast(self, weather: list[WeatherHour], result: NoxcastData,
                          alt: dict[str, tuple[dict, dict]] | None = None,
                          alt_weather: dict[str, list[WeatherHour]] | None = None,
                          steps: dict[str, dict[float, dict]] | None = None, models: list[str] | None = None,
                          ens: dict[str, dict[float, list[float]]] | None = None) -> None:
        """Keep overwriting tomorrow's forecast; the last version before midnight is the day-ahead forecast."""
        tomorrow = dt_util.start_of_local_day() + timedelta(days=1)
        a = tomorrow.timestamp()
        b = dt_util.start_of_local_day(tomorrow.date() + timedelta(days=1)).timestamp()
        hours = {w.start: (w.ghi, w.temp) for w in weather if a <= w.start < b}
        alt = {name: ({t: g for t, g in ghi.items() if a <= t < b}, fc) for name, (ghi, fc) in (alt or {}).items()}

        def wx(series: list[WeatherHour]) -> dict[float, dict]:
            return {w.start: fc_archive.details(w.cloud, w.sun, w.wind, w.wind_dir, w.low) for w in series if a <= w.start < b}

        def split(series: list[WeatherHour]) -> dict[float, tuple[float | None, float | None]]:
            return {w.start: (w.dni, w.dhi) for w in series if a <= w.start < b}

        def reported(series: list[WeatherHour]) -> dict[float, tuple[float, float | None, float | None]]:
            return {w.start: w.reported for w in series if a <= w.start < b and w.reported}

        # the band as published with this forecast (surplus() has set it), tomorrow only
        band = result.band or {}
        hour_band = {t: r for t, r in (band.get("hours") or {}).items() if a <= t < b}

        # a new top-level dict: executor jobs may be iterating the current one (archive.py)
        archive = dict(self.forecast_archive)
        if fc_archive.snapshot(archive, tomorrow.date(), dt_util.utcnow().isoformat(), hours,
                               result.arrays, alt, wx(weather),
                               {name: wx(series) for name, series in (alt_weather or {}).items()},
                               {sid: {t: explain.packed(st) for t, st in h.items()} for sid, h in (steps or {}).items()},
                               models, ens, split(weather),
                               {name: split(series) for name, series in (alt_weather or {}).items()},
                               hour_band, (band.get("days") or {}).get(1), reported(weather),
                               {name: reported(series) for name, series in (alt_weather or {}).items()}):
            fc_archive.prune(archive, dt_util.now().date() - timedelta(days=ARCHIVE_DAYS))
            self.forecast_archive = archive
            self._archive_store.async_delay_save(self._archive_data, 300)

    async def async_add_exclusion(self, start: datetime, end: datetime, note: str = "") -> None:
        self.exclusions.append({"start": start.timestamp(), "end": end.timestamp(), "note": note})
        self._drop_day_table()
        self._store.async_delay_save(self._store_data, 5)

    async def async_remove_exclusion(self, start: float, end: float) -> bool:
        """Drop the excluded period with these bounds (seconds, ±1 s); False if there is none."""
        keep = [e for e in self.exclusions if abs(e["start"] - start) > 1 or abs(e["end"] - end) > 1]
        if len(keep) == len(self.exclusions):
            return False
        self.exclusions = keep
        self._drop_day_table()
        self._store.async_delay_save(self._store_data, 5)
        return True

    # ------------------------------------------------------------------ weather model comparison

    @property
    def compare_candidates(self) -> list[str]:
        """Every offered model and the configured ones (also a model typed in by hand)."""
        return list(dict.fromkeys([*WEATHER_MODEL_OPTIONS, *self.weather_models]))

    def compare_blocked(self) -> tuple[str | None, float | None]:
        """Why a comparison cannot start now, and until when (UNIX seconds) for the waiting time."""
        if self.compare_state["running"]:
            return "running", None
        if not self.learned:
            return "not_learned", None
        # only a usable result for the models chosen now starts the waiting time: "not enough data" may be
        # repeated once there is more, and after a change of models the comparison may be run for the new choice
        last = self.model_compare or {}
        done = last.get("computed_at") if last.get("status") == hc.OK and set(last.get("current") or []) == set(
            self.weather_models) else None
        if done is not None and dt_util.utcnow().timestamp() < done + COMPARE_COOLDOWN.total_seconds():
            return "cooldown", done + COMPARE_COOLDOWN.total_seconds()
        return None, None

    def async_start_compare(self) -> str | None:
        """Start a comparison in the background; returns why not, if it cannot start."""
        reason, _ = self.compare_blocked()
        if reason:
            return reason
        candidates = self.compare_candidates
        self.compare_state = {"running": True, "done": 0, "total": len(candidates), "error": None, "limited": False}
        self._compare_task = self.config_entry.async_create_background_task(
            self.hass, self._async_compare(candidates), "noxcast weather model comparison")
        return None

    async def _async_compare(self, candidates: list[str]) -> None:
        """Fetch each model's day-ahead forecasts of the past year, one request per model, then score them.

        Only a successful run replaces the stored result and starts the waiting time. A refusal for the
        request limit stops at once: the forecast needs the same quota. A model Open-Meteo refuses for
        itself (an answer 4xx, e.g. unknown here) is skipped with the reason; any other failure stops the run.
        """
        state = self.compare_state
        end = dt_util.now().date() - timedelta(days=1)
        start = end - timedelta(days=COMPARE_DAYS - 1)
        weather: dict[str, list[WeatherHour]] = {}
        refused: dict[str, str] = {}
        try:
            for i, model in enumerate(candidates):
                if i:
                    await asyncio.sleep(COMPARE_PAUSE)
                try:
                    weather[model] = await async_previous_runs(self.hass, self.site.latitude, self.site.longitude,
                                                               model, start, end)
                except SourceError as err:
                    # the limit, a blocked address or key, and server errors concern every model: stop
                    if err.limited or err.status is None or err.status >= 500 or err.status in (401, 403, 408):
                        raise
                    weather[model], refused[model] = [], str(err)
                state["done"] = i + 1
            if len(refused) == len(candidates):
                raise SourceError(next(iter(refused.values())))
            now = dt_util.utcnow()
            history, exclusions = await self._async_pv_history(
                now, dt_util.start_of_local_day(start), archives=False)
            result = await self.hass.async_add_executor_job(
                hc.run, self.site, self.arrays, copy.deepcopy(dict(self.learned)), history, weather,
                self.weather_models, exclusions, dt_util.get_default_time_zone(), now.timestamp(),
                self.installation.limited_arrays(), self.installation.forecast_caps())
        except SourceError as err:
            state.update(running=False, error=str(err), limited=err.limited)
            _LOGGER.warning("Weather model comparison stopped: %s", err)
            return
        except Exception as err:  # noqa: BLE001 – the forecast does not depend on it
            state.update(running=False, error=str(err) or type(err).__name__)
            _LOGGER.exception("Weather model comparison failed")
            return
        for item in result["skipped"]:
            if item["model"] in refused:
                item["error"] = refused[item["model"]]
        if result["status"] != hc.OK and (self.model_compare or {}).get("status") == hc.OK:
            # a usable result is not replaced by "too few days" (e.g. after the history was cut short)
            state.update(running=False, error=f"{result['status']}: {result.get('days', 0)} of {result.get('needed', 0)} days")
            return
        self.model_compare = result
        state.update(running=False, error=None)
        self._store.async_delay_save(self._store_data, 5)
        _LOGGER.info("Weather model comparison: %s, recommendation %s", result["status"], result.get("recommendation"))

    # ------------------------------------------------------------------ forecast

    @property
    def weather_models(self) -> list[str]:
        return list(self._option(CONF_WEATHER_MODELS) or DEFAULT_WEATHER_MODELS)

    async def _async_fetch_weather(self) -> tuple[float, list[WeatherHour], dict[str, list[WeatherHour]]]:
        """Open-Meteo forecast; when it fails, the last answer stands in for up to WEATHER_MAX_AGE."""
        try:
            mean, per_model = await async_open_meteo(self.hass, self.site.latitude, self.site.longitude,
                                                     weather_days(self.forecast_days),
                                                     self.weather_models)
        except Exception as err:  # noqa: BLE001
            age = dt_util.utcnow().timestamp() - self._weather[0] if self._weather else None
            if age is None or age > WEATHER_MAX_AGE.total_seconds():
                raise
            self._weather_failed(err, age)
            return self._weather
        if self._weather_warned:
            _LOGGER.info("Open-Meteo answers again")
        self._weather_warned = False
        self._cancel_weather_retry()
        fetched = (dt_util.utcnow().timestamp(), mean, per_model)
        if mean:
            self._weather = fetched
        return fetched

    async def _async_ensemble(self, now: float) -> dict[str, dict[float, list[float]]]:
        """The ensemble runs for the archive, fetched every ENSEMBLE_INTERVAL; a failure only leaves them out.

        Nothing but the archive depends on them, so an outage is no reason to warn or to fail the forecast.
        """
        fetched, runs = self._ensemble
        if now - fetched < ENSEMBLE_INTERVAL.total_seconds():
            return runs
        try:
            runs = await async_ensemble(self.hass, self.site.latitude, self.site.longitude, ENSEMBLE_MODELS)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Open-Meteo ensemble failed (%s); tomorrow's archive keeps the earlier spread", err)
            # try again with the next update but one, not with every update while the source is down
            self._ensemble = (now - ENSEMBLE_INTERVAL.total_seconds() + 3600, runs)
            return runs
        self._ensemble = (now, runs)
        return runs

    def _weather_failed(self, err: Exception, age: float) -> None:
        """One retry a few minutes later; the log hears of an outage once, when the retry fails too.

        The updates run on the full and half hour, when Open-Meteo is busiest and often answers 503; a moment
        later it usually answers again. The random delay keeps installations from retrying all at once.
        """
        if self._weather_warned:
            _LOGGER.debug("Open-Meteo still failing (%s); forecast from %.1f h ago", err, age / 3600)
        elif self._weather_retrying:
            self._weather_warned = True
            _LOGGER.warning("Open-Meteo failed (%s); using the forecast from %.1f h ago until it answers again",
                            err, age / 3600)
        elif self._weather_retry is None:
            delay = random.uniform(*WEATHER_RETRY)
            _LOGGER.debug("Open-Meteo failed (%s); retrying in %.0f s", err, delay)
            self._weather_retry = async_call_later(self.hass, delay, self._async_weather_retry)
        else:
            _LOGGER.debug("Open-Meteo failed (%s); a retry is pending", err)

    async def _async_weather_retry(self, _now: datetime) -> None:
        self._weather_retry = None
        self._weather_retrying = True
        try:
            await self.async_refresh()
        finally:
            self._weather_retrying = False

    @callback
    def _cancel_weather_retry(self) -> None:
        if self._weather_retry is not None:
            self._weather_retry()
            self._weather_retry = None

    async def _async_today_actual(self, day_start: float, now: float) -> tuple[tuple, tuple | None]:
        """Today's measured hours per array and the running hour (see forecasting.today_actual), twice: from complete
        sums for the correction and the archive, and from every sensor that has values for
        display (None if the statistics could not be read)."""
        sensor_ids = sorted({s for a in self.arrays.values() for s in a.sensors})
        hour_now = now - now % 3600
        try:
            if self._factors is None:
                self._factors = await async_power_factors(self.hass, sensor_ids)
            power = await async_hourly_statistics(self.hass, sensor_ids, dt_util.utc_from_timestamp(day_start), "mean")
            recent = await async_hourly_statistics(self.hass, sensor_ids,
                                                   dt_util.utc_from_timestamp(max(hour_now - 3600, day_start)),
                                                   "mean", "5minute")
        except Exception as err:  # noqa: BLE001 – without measurements there is simply no correction
            _LOGGER.debug("Today's statistics unavailable: %s", err)
            return ({}, {}), None
        return tuple(fc.today_actual(self.arrays, power, recent, self._factors, day_start, now, complete)
                     for complete in (True, False))

    async def _async_grid_low(self, installation: inst.Installation, start: datetime, period: str = "hour"
                              ) -> dict[float, float]:
        """The household's lowest grid import per period (W, export negative), where a system follows the load
        without a battery or the household's feed-in limit (installation.held_hours), or full batteries are judged
        by it (installation.full_at_ceiling); empty without the grid sensor."""
        if not self.grid or not installation.needs_grid():
            return {}
        factor = (await async_power_factors(self.hass, [self.grid])).get(self.grid, 1.0) * self.grid_sign
        # import positive: the lowest import is the minimum, or the maximum of a sensor that counts export positive
        stats = await async_hourly_statistics(self.hass, [self.grid], start, "min" if factor > 0 else "max", period)
        return {t: v * factor for t, v in stats.get(self.grid, {}).items() if v is not None}

    @staticmethod
    def _output_hours(installation: inst.Installation, power: dict, power_max: dict, factors: dict[str, float],
                      charging: dict[str, dict[float, float]], fine: dict[str, dict[float, float]],
                      days: dict) -> dict[str, frozenset[float]]:
        """Per array the hour starts at an output limit with a battery below it (installation.output_hours), from the
        PV's hourly maxima (the mean where there is none) and the kept 5-minute means."""
        if not installation.outlets:
            return {}
        sensors = installation.outlet_sensors()
        peak: dict[str, dict[float, float]] = {}
        for s in sensors:
            high = power_max.get(s) or {}
            peak[s] = {t: (high[t] if high.get(t) is not None else mean) * factors.get(s, 1.0)
                       for t, mean in (power.get(s) or {}).items() if mean is not None}
        fine_pv = {s: fn.series(days, s) for s in sensors}
        arrays = {a for o in installation.outlets for a in o.arrays}
        return {a: frozenset(h) for a in arrays if (h := installation.output_hours(a, peak, charging, fine_pv, fine))}

    async def _async_charge_means(self, installation: inst.Installation, start: datetime, period: str = "hour"
                                  ) -> dict[str, dict[float, float]]:
        """Battery power sensor -> mean charge power per period (W), for the batteries whose maximum charge power
        may curtail PV (installation.charge_power). Means, not maxima: a spike of a second says nothing."""
        chargers = installation.meters()
        if not chargers:
            return {}
        factors = await async_power_factors(self.hass, [c.sensor for c in chargers])
        mean = await async_hourly_statistics(self.hass, [c.sensor for c in chargers], start, "mean", period)
        return inst.charge_power(chargers, mean, factors)

    async def _async_curtailed(self, day_start: float, now: float) -> dict[str, set[float]]:
        """Per array today's hours with possibly curtailed PV: a battery that may curtail it was full or charged at
        its maximum power where no other battery took more (see forecasting.curtailed_hours and
        installation.blocked), or an output limit with a battery below it was reached (installation.output_hours)."""
        installation = self._installation_now()
        soc_ids = installation.soc_sensors()
        low = await self._async_grid_low_today(installation, day_start, now)
        # today's hours without a grid value count as held back only where today's grid power was read at all
        # whole UTC hours, as the statistics key them: a day may start at :30 (UTC+5:30)
        hours = range(int(-(-day_start // 3600) * 3600), int(now - now % 3600) + 1, 3600) if low else ()
        held = {sid: installation.held_hours(sid, low, hours) for sid in self.arrays if sid in installation.held}
        charging = await self._async_charging_today(installation, day_start)
        for sid, hours in (await self._async_output_today(installation, day_start, charging)).items():
            held[sid] = held.get(sid, set()) | hours
        if not soc_ids:
            return held
        live: dict[str, float] = {}
        for sid in soc_ids:
            try:
                live[sid] = float(self.hass.states.get(sid).state)
            except (AttributeError, TypeError, ValueError):
                pass
        hour_now = now - now % 3600
        try:
            hourly = await async_hourly_statistics(self.hass, soc_ids, dt_util.utc_from_timestamp(day_start), "max")
            recent = await async_hourly_statistics(self.hass, soc_ids,
                                                   dt_util.utc_from_timestamp(max(hour_now - 3600, day_start)),
                                                   "max", "5minute")
        except Exception as err:  # noqa: BLE001 – the live state still covers the running hour
            _LOGGER.debug("Today's state of charge statistics unavailable: %s", err)
            hourly, recent = {}, {}
        full: dict[inst.Store, set[float]] = {}
        at_max: dict[inst.Store, set[float]] = {}
        out: dict[str, set[float]] = {}
        for sid in self.arrays:
            for s in installation.stores_of(sid):
                if s not in full:
                    full[s] = fc.curtailed_hours(
                        {s.sensor: hourly.get(s.sensor) or {}}, {s.sensor: recent.get(s.sensor) or {}},
                        [live[s.sensor]] if s.sensor in live else [], s.full_at, now)
                if s.charger and s not in at_max:
                    at_max[s] = {t - t % 3600 for t, w in charging.get(s.charger.sensor, {}).items()
                                 if s.charger.at_max(w)}
            hours_full, hours_max, _ = installation.blocked(sid, full, at_max)
            out[sid] = installation.full_at_ceiling(sid, hours_full, low) | hours_max | held.get(sid, set())
            # as in learning; the running hour's first 5-minute value comes only after some minutes
            out[sid] |= installation.unmeasured(sid, {t for t in hours_full if t < hour_now}, {}, charging)
        return out

    async def _async_output_today(self, installation: inst.Installation, day_start: float,
                                  charging: dict[str, dict[float, float]]) -> dict[str, set[float]]:
        """Per array today's hours at an output limit with a battery below it, from the 5-minute means of PV and
        charge (installation.output_hours); the running period is not compiled yet and waits for the next update."""
        if not installation.outlets:
            return {}
        sensors = installation.outlet_sensors()
        try:
            factors = await async_power_factors(self.hass, sensors)
            stats = await async_hourly_statistics(self.hass, sensors, dt_util.utc_from_timestamp(day_start), "mean",
                                                  "5minute")
        except Exception as err:  # noqa: BLE001 – without them the correction reads those hours as clouds
            _LOGGER.debug("Today's PV statistics unavailable: %s", err)
            return {}
        pv = {s: {t: v * factors.get(s, 1.0) for t, v in (stats.get(s) or {}).items() if v is not None} for s in sensors}
        arrays = {a for o in installation.outlets for a in o.arrays}
        return {a: installation.output_hours(a, {}, {}, pv, charging) for a in arrays}

    async def _async_grid_low_today(self, installation: inst.Installation, day_start: float, now: float
                                    ) -> dict[float, float]:
        """Today's lowest grid import per hour (W, export negative) for held_hours and full_at_ceiling: hourly
        minima, 5-minute minima for the hours not yet compiled, and the current state for the running hour."""
        if not self.grid or not installation.needs_grid():
            return {}
        hour_now = now - now % 3600
        try:
            factor = (await async_power_factors(self.hass, [self.grid])).get(self.grid, 1.0) * self.grid_sign
            low = await self._async_grid_low(installation, dt_util.utc_from_timestamp(day_start))
            for t, w in (await self._async_grid_low(installation, dt_util.utc_from_timestamp(
                    max(hour_now - 3600, day_start)), "5minute")).items():
                hour = t - t % 3600
                low[hour] = min(low.get(hour, w), w)
        except Exception as err:  # noqa: BLE001 – without them the correction reads held-back hours as clouds
            _LOGGER.debug("Today's grid statistics unavailable: %s", err)
            return {}
        try:
            live = float(self.hass.states.get(self.grid).state) * factor
            low[hour_now] = min(low.get(hour_now, live), live)
        except (AttributeError, TypeError, ValueError):
            pass
        return low

    async def _async_charging_today(self, installation: inst.Installation, day_start: float
                                    ) -> dict[str, dict[float, float]]:
        """Battery power sensor -> today's mean charge power per 5-minute period (W). The running period is not
        compiled yet and stays out: a single reading of the sensor may be a spike far above what the battery takes."""
        if not installation.meters():
            return {}
        try:
            return await self._async_charge_means(installation, dt_util.utc_from_timestamp(day_start), "5minute")
        except Exception as err:  # noqa: BLE001 – the full state still counts
            _LOGGER.debug("Today's battery power statistics unavailable: %s", err)
            return {}

    async def _async_limited(self, day_start: float, now: float) -> dict[str, set[float]]:
        """Per array today's hours in which a sensor was at its fixed limit (see curtailment.limited_hours).

        Hourly maxima, 5-minute maxima for the hours not yet compiled, and the current state for the running hour.
        """
        limited = self._limited_arrays()
        cap_arrays = {a for c in self.installation.caps for a in c.arrays}
        sensors = sorted({i.sensor for a in limited | cap_arrays for i in self.installation.inputs_of(a)})
        if not sensors:
            return {}
        factors = self._factors or {}
        hour_now = now - now % 3600
        try:
            hourly = await async_hourly_statistics(self.hass, sensors, dt_util.utc_from_timestamp(day_start), "max")
            recent = await async_hourly_statistics(self.hass, sensors,
                                                   dt_util.utc_from_timestamp(max(hour_now - 3600, day_start)),
                                                   "max", "5minute")
        except Exception as err:  # noqa: BLE001 – without them the correction reads every hour as clouds
            _LOGGER.debug("Today's power maxima unavailable: %s", err)
            hourly, recent = {}, {}
        peaks: dict[str, dict[float, float]] = {}
        for s in sensors:
            f = factors.get(s, 1.0)
            values = {t: v * f for t, v in (hourly.get(s) or {}).items() if v is not None}
            for t, v in (recent.get(s) or {}).items():
                if v is not None:
                    hour = t - t % 3600
                    values[hour] = max(values.get(hour, v * f), v * f)
            try:
                live = float(self.hass.states.get(s).state) * f
                values[hour_now] = max(values.get(hour_now, live), live)
            except (AttributeError, TypeError, ValueError):
                pass
            peaks[s] = values
        return {a: ct.limited_hours(self.installation, a, peaks) for a in limited}

    async def _async_update_data(self) -> NoxcastData:
        try:
            fetched, weather, per_model = await self._async_fetch_weather()
        except Exception as err:  # noqa: BLE001 – any source failure keeps the last forecast
            raise UpdateFailed(f"Weather source failed: {err}") from err

        utc_now = dt_util.utcnow()
        local_now = dt_util.as_local(utc_now)
        day_start = dt_util.start_of_local_day().timestamp()
        day_end = dt_util.start_of_local_day(local_now.date() + timedelta(days=1)).timestamp()
        horizon = dt_util.start_of_local_day(local_now.date() + timedelta(days=self.forecast_days)).timestamp()
        # after the fetch, so the stored answer that stands in during an outage stays what the source reported
        if lowcloud.active(self.low_cloud):
            weather, per_model = await self.hass.async_add_executor_job(
                lambda: (lowcloud.capped(self.site, weather), {m: lowcloud.capped(self.site, h) for m, h in per_model.items()}))
        outlook = [w for w in weather if w.start >= day_start]
        lead = [w for w in weather if w.start < day_start]    # the past days: their snow may still lie today
        weather = [w for w in outlook if w.start < horizon]
        if not weather:
            raise UpdateFailed("Weather source returned no hours for the forecast horizon")
        # each model on its own, only for the archive (tomorrow) and only when several are averaged
        tomorrow = (day_end, dt_util.start_of_local_day(local_now.date() + timedelta(days=2)).timestamp())
        models = {m: [w for w in hours if tomorrow[0] <= w.start < tomorrow[1]]
                  for m, hours in per_model.items()} if len(per_model) > 1 else {}

        now = utc_now.timestamp()
        await self._async_record_limits(now)
        (actual, running), counted = await self._async_today_actual(day_start, now)
        curtailed = await self._async_curtailed(day_start, now)
        limited = await self._async_limited(day_start, now)
        learned = dict(self.learned)        # the same model for the forecast and its archived steps
        result, self._today, alt_forecasts = await self.hass.async_add_executor_job(
            fc.pv, self.site, self.arrays, learned, weather, models, self._today, actual, running, utc_now,
            local_now, day_start, day_end, frozenset(), self.installation, limited, curtailed, lead, counted,
            self._day_ahead(local_now.date(), day_start, day_end))
        result.updated, result.weather_fetched = utc_now, dt_util.utc_from_timestamp(fetched)
        result.outlook = outlook

        if fc_archive.add_day_actuals(self.forecast_archive, local_now.date(), actual, now):
            # rarely: the values only matter across a restart before the nightly run, which writes them again
            self._archive_store.async_delay_save(self._archive_data, 3600)
        if local_now.hour in fc_archive.HISTORY_HOURS and fc_archive.add_history(
                self.forecast_archive, local_now.date(), local_now.replace(minute=0, second=0, microsecond=0).timestamp(),
                result.expected[TOTAL], result.correction):
            self._archive_store.async_delay_save(self._archive_data, 300)

        # the load until the end of tomorrow; further only for the battery's 48-hour outlook
        load_end = dt_util.start_of_local_day(local_now.date() + timedelta(days=2)).timestamp()
        load = await self._async_load_forecast(now, max(load_end, now + bt.AHEAD_HOURS * 3600),
                                               {w.start: w.temp for w in weather})
        result.load = lf.until(load, load_end) if load is not None else None
        runs = [r for sid, c in self.consumers.items() if c.timing == lf.TIMING_FLEXIBLE and (r := self.run_profile(sid))]
        ahead = (load.hours, horizon) if load is not None else None
        async with self._surplus_lock:
            self._surplus_inputs = (result, runs, day_end, ahead)
            await self.hass.async_add_executor_job(
                fc.surplus, result, self.site, self.band, self._battery_units(), runs, now, day_end, self.feed_in, ahead)
            self._name_battery(result.battery)

        alt = {m: ({w.start: w.ghi for w in hours}, alt_forecasts[m]) for m, hours in models.items()}
        # how tomorrow's forecast comes about, archived with it (the same weather and model as result)
        steps = await self.hass.async_add_executor_job(
            explain.replay, self.site, {sid: arr.geometry for sid, arr in self.arrays.items()}, learned,
            [w for w in weather if tomorrow[0] <= w.start < tomorrow[1]], [*lead, *(w for w in weather if w.start < tomorrow[0])])
        self._archive_forecast(weather, result, alt, models, steps, list(per_model) or self.weather_models,
                               await self._async_ensemble(now))
        self._store.async_delay_save(self._store_data, 60)
        return result

    @property
    def load_known(self) -> bool:
        """A load forecast can exist: from the measured house load or the fixed base load."""
        return bool(self.house_load or self.base_load)

    @property
    def forecast_available(self) -> bool:
        """A forecast exists and is recent enough; short weather outages do not blank the sensors."""
        data = self.data
        return bool(data and data.updated and dt_util.utcnow() - data.updated < STALE_AFTER)


_WEATHER_FIELDS = ("start", "ghi", "dni", "dhi", "temp", "cloud", "sun", "wind", "wind_dir", "precip", "code", "humidity", "snow", "low", "depth")


def _weather_row(w: WeatherHour) -> list:
    return [getattr(w, f) for f in _WEATHER_FIELDS]


def _weather_hour(row: list) -> WeatherHour:
    return WeatherHour(**dict(zip(_WEATHER_FIELDS, row)))
