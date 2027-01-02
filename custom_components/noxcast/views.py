"""What the sidebar panel and the day card show: the websocket payloads, built from plain data.

Pure functions, no Home Assistant imports. panel.py validates a command, gathers the inputs from the
coordinator (and the recorder), calls one of these and sends the result. The payloads are what the
frontend reads (custom_components/noxcast/frontend/*.js): keys and rounding are part of that contract
and change only together with the frontend.

Payload conventions (schema WS_SCHEMA_VERSION in const.py, sent as "v" in every answer; raise it with
every change the frontend has to follow):
- Every value is named. No positional tuples: what was [ts, a, b] is an object.
- A time series is a column table: {"t": [hour starts], "<name>": [values], ...}, all lists of equal
  length, by time. One name per quantity: "wh" (energy of the hour), "w" (mean power), "p10"/"p90",
  "soc" (fraction), "ghi"/"clear" (W/m²), "temp" (°C), "pv"/"load" (Wh). Columns keep the bulk of the
  payloads (hourly Wh of every array) compact: no brackets per hour, the names once per series.
  The frontend reads them with tsRows(series, names...) at the boundary.
- Lists indexed by hour of day (0-23), such as load profiles, are plain lists; maps keyed by timestamp
  or id stay maps.

Local days come in as timestamps or as a callable (date -> local midnight), so the time zone stays
with the caller.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from typing import Any

from . import archive as fc_archive
from . import arraycheck as ac
from . import backtest
from . import band as bd
from . import battery as bt
from . import explain
from . import plan as pl
from .const import (TOTAL, Series, CONF_BATTERY_INVERT, CONF_BATTERY_POWER, CONF_CAPACITY, CONF_MAX_SOC, CONF_MAX_SOC_ENTITY,
                    CONF_MIN_SOC, CONF_MIN_SOC_ENTITY, CONF_RESERVE, CONF_SOC_SENSOR, START_SHARE_DEFAULT)
from .intraday import STATISTICS_DELAY_S
from .model import MIN_CLEAR_COVERAGE, MIN_CLEAR_HOURS, LearnedArray, clearsky_weather, facade_cells
from .model import certainty as model_certainty
from .solar import Site


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def columns(rows, *names: str) -> dict[str, list]:
    """A time series as a column table: rows (t, value per name) -> {"t": [...], name: [...], ...}."""
    out: dict[str, list] = {"t": [], **{n: [] for n in names}}
    for row in rows:
        for key, v in zip(out, row, strict=True):
            out[key].append(v)
    return out


def series(hours: Series, a: float = float("-inf"), b: float = float("inf")) -> dict:
    """{"t": hour starts, "wh": values rounded to 0.1} by time, optionally only hours in [a, b)."""
    return columns(((t, round(v, 1)) for t, v in sorted(hours.items()) if a <= t < b), "wh")


def band_series(band: dict | None, a: float = float("-inf"), b: float = float("inf")) -> dict:
    """{"t", "p10", "p90"} of the total, by time."""
    return columns(((t, round(lo, 1), round(hi, 1)) for t, (lo, hi) in sorted((band or {}).get("hours", {}).items())
                    if a <= t < b), "p10", "p90")


# ---------------------------------------------------------------- noxcast/learned

def learned_arrays(arrays: dict, learned: dict[str, LearnedArray], last_learning: datetime | None,
                   changes: dict[str, dict] | None = None) -> list[dict]:
    """Geometry and learned state per array, with the facade cells filled for display and what the last learning
    run changed (learnchange.changes)."""
    out = []
    for sub_id, arr in arrays.items():
        la = learned.get(sub_id)
        out.append({
            "id": sub_id, "name": arr.name, "tilt": arr.geometry.tilt, "azimuth": arr.geometry.azimuth,
            "peak_w": arr.geometry.peak_w, "planes": arr.geometry.describe(),
            "learned": learned_dict(la) if la else None,
            "facade_cells": facade_cells(la) if la else {},
            "cell_certainty": cell_certainty(la) if la else {},
            "last_learning": last_learning.isoformat() if last_learning else None,
            "changes": (changes or {}).get(sub_id),
        })
    return out


def cell_certainty(la: LearnedArray) -> dict[str, str]:
    """Per learned cell: sure, fair or unsure from its own hours, or derived where its value comes from the shape
    rules, a power limit or a clear hour that proved it brighter (model.certainty). A map learned before cell_info
    existed gives none."""
    return {key: model_certainty(*entry) for key, entry in (la.cell_info or {}).items()}


# how far learning has come per array: explainable steps, not a score (EARLY_* in arraycheck)
SETTLED_COVERAGE = 0.6      # below: the shading map still fills as the sun's path moves through the year


def learning_stage(la: LearnedArray | None) -> str:
    """waiting (no run yet), early (efficiency provisional), growing (shading map filling), settled."""
    if la is None or not la.samples:
        return "waiting"
    if ac.efficiency_provisional(la):
        return "early"
    return "growing" if la.coverage < SETTLED_COVERAGE else "settled"


def satellite_state(la: LearnedArray | None, satellite: bool, failing: bool = False) -> str:
    """Whether clear hours can be told by satellite: off (option), unknown (not counted yet), sparse (too few hours
    have a satellite value for the filter to be used), failing (the archive gave no new values in the last run), ok."""
    if not satellite:
        return "off"
    if failing:
        return "failing"
    if la is None or la.satellite_hours is None:
        return "unknown"
    return "sparse" if la.satellite_hours < MIN_CLEAR_COVERAGE * la.samples else "ok"


def usable_clear_hours(la: LearnedArray | None, satellite: bool) -> int | None:
    """The clear hours learning can go by; None while the satellite filter cannot be used. Otherwise enough of them
    would read as reached while the efficiency stays provisional, also when an outage of the archive is the reason shown."""
    return la.clear_hours if la is not None and satellite_state(la, satellite) == "ok" else None


def learning_status(arrays: dict, learned: dict[str, LearnedArray], last: datetime | None, seconds: float | None,
                    error: str | None, running: bool, next_run: datetime, satellite: bool,
                    satellite_failing: bool = False) -> dict:
    """Learning runs and, per array, how far learning has come. satellite: the satellite filter is on.
    satellite_failing: its archive did not answer in the last run."""
    rows = []
    for sid, arr in arrays.items():
        la = learned.get(sid)
        days = (la.learned_at - la.first_sample) / 86400 if la and la.learned_at and la.first_sample else 0
        rows.append({"id": sid, "name": arr.name, "stage": learning_stage(la), "hours": la.samples if la else 0,
                     # whole days only: rounded up, 13.6 days would read as the 14 needed
                     "days": int(days), "coverage": round(la.coverage, 3) if la else 0.0,
                     "clear": usable_clear_hours(la, satellite),
                     "satellite": satellite_state(la, satellite, satellite_failing)})
    return {"running": running, "last": last.isoformat() if last else None, "seconds": seconds, "error": error,
            "next": next_run.isoformat(), "arrays": rows,
            "thresholds": {"days": ac.EARLY_DAYS, "hours": ac.EARLY_HOURS, "clear": MIN_CLEAR_HOURS,
                           "coverage": SETTLED_COVERAGE}}


def learned_dict(la: LearnedArray) -> dict:
    """The learned state as stored, with months and sun sectors named: "YYYY-MM" / "SE" -> {"efficiency", "hours"}."""
    out = la.as_dict()
    out["efficiency_provisional"] = ac.efficiency_provisional(la)
    out["efficiency_months"] = {m: {"efficiency": e, "hours": n} for m, (e, n) in (la.efficiency_months or {}).items()}
    out["efficiency_directions"] = {s: {"efficiency": e, "hours": n}
                                    for s, (e, n) in (la.efficiency_directions or {}).items()}
    return out


# ---------------------------------------------------------------- noxcast/today (day card)

GAP_SHARE = 0.05            # of an array's forecast so far: less without a measurement is not worth a note
GAP_MIN_H = 0.02            # hours at peak power: an inverter that wakes up late in a dull dawn is no fault
GAP_DIM = 0.03              # share of peak power: in weaker hours an inverter may sleep, and a dull winter day has many


def unmeasured(sub_id: str, arr, data) -> bool:
    """Whether measurements of the array are missing today in ended hours with a relevant forecast: a sensor without
    values or without statistics. Its hours count only what was measured, so the figures need a note. Statistics that
    could not be read at all say nothing about the sensors."""
    if data.updated is None or data.day_start is None or not data.readable:
        return False
    until = data.updated.timestamp() - STATISTICS_DELAY_S
    ended = {t: v for t, v in data.day_ahead.get(sub_id, {}).items() if t >= data.day_start and t + 3600 <= until}
    have = data.actual.get(sub_id, {})
    gap = sum(v for t, v in ended.items() if t not in have and v >= GAP_DIM * arr.geometry.peak_w)
    return gap > max(GAP_SHARE * sum(ended.values()), GAP_MIN_H * arr.geometry.peak_w)


def today_arrays(arrays: dict, data, tomorrow_start: float, tomorrow_end: float,
                 day_start: float | None = None) -> list[dict]:
    """Per array: expected, held and day-ahead forecast per hour, effects, tomorrow, and the energy measured so far.

    day_start: the day the card shows; data computed for another day (an entry whose midnight run has not
    finished yet) has no measured energy for it (None)."""
    out = []
    same_day = day_start is None or data.day_start == day_start
    for sub_id, arr in arrays.items():
        measured = data.measured.get(sub_id) if same_day else None
        effects = data.effects.get(sub_id, {})
        tomorrow = {t: v for t, v in data.forecast.get(sub_id, {}).items() if tomorrow_start <= t < tomorrow_end}
        out.append({
            "id": sub_id, "name": arr.name, "peak_w": arr.geometry.peak_w,
            "expected": series(data.expected.get(sub_id, {})),
            "day_ahead": series(data.day_ahead.get(sub_id, {})),
            "forecast": series(data.held.get(sub_id, {})),
            "tomorrow": series(tomorrow),
            # clear-sky output without the learned shade, until the end of the card's day: the chart's scale and
            # outline, above the forecast plus its shade loss
            "clear": series({t: v for t, v in data.clear_free.get(sub_id, {}).items() if t < tomorrow_start}),
            "loss": series(effects.get("loss", {})),
            "gain": series(effects.get("gain", {})),
            "periods": effects.get("periods", []),
            "tomorrow_wh": round(sum(tomorrow.values())),
            "measured_wh": None if measured is None else round(measured, 1),
            # what the card draws as measured: today's measured hours and the measured part of the running hour, from
            # the sensors that have values
            "unmeasured": same_day and unmeasured(sub_id, arr, data),
            "actual": series(data.counted.get(sub_id, {}) if same_day else {}),
            "running": {"start": run[0], "w": round(run[1], 1), "share": round(run[2], 3)}
            if same_day and (run := data.counted_running.get(sub_id)) else None,
            "updated": data.updated.isoformat() if data.updated else None,
        })
    return out


def plan_payload(b: dict, status: dict) -> dict:
    """The battery with plan for the card (battery.Window): its state, the entities it comes from and, with windows,
    the level with plan, the grid charging per hour and the windows. Without one that can be read: only the state."""
    out: dict[str, Any] = {"state": status["state"], "names": status["names"]}
    planned = b.get("plan")
    if planned:
        sim = planned["sim"]
        out.update(points=columns(((t, round(f, 4)) for t, f in sim.points), "soc"), full=sim.full_at,
                   empty=sim.empty_at,
                   grid_charge=columns(((t, h.get("grid_charge", 0.0)) for t, h in sim.hours.items()
                                        if h.get("grid_charge")), "wh"),
                   windows=[{**bt.window_dict(w), "grid_wh": round(wh, 1), "soc_end": round(f, 4) if f is not None else None}
                            for w, wh, f in bt.window_charges(planned.get("ahead") or sim, planned["windows"])])
    return out


def today_totals(data, consumers: dict, days: int, today: date, day_start: Callable[[date], float]) -> dict:
    """What Noxcast computed for the whole site: days, load, band, battery, plan (in this key order)."""
    out: dict[str, Any] = {"days": day_totals(data, days, today, day_start)}
    if data.load is not None:
        out["load"] = series(data.load.hours)
    if data.band:
        out["band"] = band_series(data.band)
    b = data.battery
    if b:
        sim, storage = b["sim"], b["storage"]
        p90 = (b.get("band") or {}).get("lost_p90", {})
        full = b.get("lost_full")
        if full is None:
            full = bt.lost_when_full(sim, storage.max_soc)
        out["battery"] = {
            "points": columns(((t, round(f, 4)) for t, f in sim.points), "soc"),
            "full": sim.full_at, "empty": sim.empty_at,
            "lost_today": round(sum(h["lost"] for t, h in sim.hours.items() if t < b["day_end"]), 1),
            # of that, fed into the grid (the rest is curtailed)
            "fed_in_today": round(sum(h.get("fed_in", 0.0) for t, h in sim.hours.items() if t < b["day_end"]), 1),
            "charge_start": b["charge_start"], "max": storage.max_soc, "min": storage.min_soc,
            # surplus lost with a full battery per hour (Wh), expected and with PV at P90: the card's warning
            "lost": columns(((t, full.get(t, 0.0), p90.get(t, 0.0)) for t in sorted(set(full) | set(p90))), "wh", "p90"),
        }
        # several independent systems: each one's full, empty and highest level (battery.system_figures)
        if systems := bt.system_figures(b, b.get("system_names") or {}):
            out["battery"]["systems"] = systems
        if status := b.get("plan_status"):
            out["battery"]["plan"] = plan_payload(b, status)
    names = {sid: c.name for sid, c in consumers.items()}
    out["plan"] = [{"name": names.get(sid, sid), "now": round(p["now"].pv_share, 3),
                    "start": p["today"].start if p["today"] else None, "end": p["today"].end if p["today"] else None,
                    "pv": round(p["today"].pv_share, 3) if p["today"] else None}
                   for sid, p in (getattr(data, "plan", None) or {}).items()]
    return out


def day_totals(data, days: int, today: date, day_start: Callable[[date], float]) -> list[dict]:
    """Forecast PV energy per local day over the horizon, with clear-sky energy and the P10-P90 band where known.

    clear_wh is clear sky with the learned shade: the weather card's bar says how sunny a day is, and shade is no
    weather. clear_free_wh is clear sky without shade: the overview's days, where line, clouds and shade nest.

    Today counts its forecast too (past hours as they were forecast), not the expected curve, so the days
    stay comparable. A day needs almost all of its hours, so a horizon cut off mid-day does not show as a bad day.
    Today also carries the energy of the expected curve (actual + corrected rest) and of the day-ahead forecast, the
    two numbers the sensors and the day card show for today, under the same rule of almost all hours; None on later
    days or before they exist. The weather card shows one of them for today, so its bar there is not strictly
    comparable with the other days.
    """
    def energy(hours: dict, a: float, b: float) -> int | None:
        values = [v for t, v in hours.items() if a <= t < b]
        return round(sum(values)) if len(values) >= 20 else None

    out = []
    band = (data.band or {}).get("days", {})
    for offset in range(days):
        day = today + timedelta(days=offset)
        a = day_start(day)
        b = day_start(day + timedelta(days=1))
        values = [v for t, v in data.forecast.get(TOTAL, {}).items() if a <= t < b]
        if len(values) < 20:
            continue
        clear = sum(v for t, v in data.clear.get(TOTAL, {}).items() if a <= t < b)
        free = sum(v for t, v in data.clear_free.get(TOTAL, {}).items() if a <= t < b)
        p = band.get(offset) or band.get(str(offset))
        out.append({"date": day.isoformat(), "start": a, "wh": round(sum(values)), "clear_wh": round(clear) or None,
                    "clear_free_wh": round(free) or None,
                    "p10": round(p[0] * 1000) if p else None, "p90": round(p[1] * 1000) if p else None,
                    "expected_wh": energy(data.expected.get(TOTAL, {}), a, b) if offset == 0 else None,
                    "day_ahead_wh": energy(data.day_ahead.get(TOTAL, {}), a, b) if offset == 0 else None})
    return out


# ---------------------------------------------------------------- noxcast/accuracy

def left_out_days(learned: dict | None) -> dict[str, dict[str, str]]:
    """Per date the arrays whose actual value learning left out, and why: "snow" (snow may have covered the array)
    or "no_output" (it delivered almost nothing: an outage or a very dark day). Snow comes first: a day under snow
    that delivered nothing is the textbook snow case, as in databasis."""
    out: dict[str, dict[str, str]] = {}
    for sid, la in (learned or {}).items():
        for d in la.dead_days:
            out.setdefault(d, {})[sid] = "no_output"
        for d in la.snow_days:
            out.setdefault(d, {})[sid] = "snow"
    return out


def accuracy_days(archive: dict, site: Site, learned: dict | None = None) -> list[dict]:
    """Archived day-ahead forecasts with actuals, hour by hour, plus clear-sky irradiance for the weather class.

    "left_out" names per array why learning left the day out (left_out_days), so the view can mark the day and
    show the error without it: an actual value that the sun did not decide is no measure of the forecast.
    """
    left = left_out_days(learned)
    days = []
    for day in fc_archive.days(archive):
        hours = []
        for h in day.hours:
            hours.append({
                "t": h.ts, "ghi": h.ghi, "clear": round(clearsky_weather(site, h.ts).ghi, 1),
                "forecast": h.forecast, "actual": h.actual,
                "alt": {name: s.forecast for name, s in h.alt.items()},
                "curtailed": h.curtailed, "sat_ghi": h.sat_ghi, "measured": h.measured,
            })
        days.append({"date": day.date, "issued": day.issued, "models": day.models, "hours": hours,
                     "left_out": left.get(day.date, {})})
    return days


def band_coverage(archive: dict, site: Site) -> dict:
    """How often the actual value fell below, inside or above the published P10–P90 range (band.coverage), on
    the days the band learns from."""
    return bd.coverage(archive, lambda ts: clearsky_weather(site, ts).ghi)


def array_names(arrays: dict) -> list[dict]:
    return [{"id": sid, "name": arr.name, "peak_w": arr.geometry.peak_w} for sid, arr in arrays.items()]


# ---------------------------------------------------------------- noxcast/load

# ---------------------------------------------------------------- noxcast/backtest

def backtest_entry(arrays: dict, result: dict | None) -> dict:
    """The last result of backtest.run for the arrays still configured; replay and holdout are None before the first."""
    def part(name: str) -> dict | None:
        p = (result or {}).get(name)
        return {"total": p["total"], "arrays": {sid: r for sid, r in p["arrays"].items() if sid in arrays}} if p else None
    hold = part("holdout")
    # per array: does the data basis suffice? (backtest.data_verdict) for the panel's data basis
    verdicts = {sid: v for sid, r in ((hold or {}).get("arrays") or {}).items()
                if (v := backtest.data_verdict(r)) is not None}
    return {"arrays": array_names(arrays), "computed_at": (result or {}).get("computed_at"),
            "replay": part("replay"), "holdout": hold, "verdicts": verdicts}


# ---------------------------------------------------------------- noxcast/weather_models

def compare_entry(result: dict | None, state: dict, blocked: str | None, until: float | None, current: list[str],
                  candidates: list[str]) -> dict:
    """The weather model comparison for the accuracy view: result (hindcast.run) or None, the state of a running
    or failed run, why none may start now (blocked: running, not_learned, cooldown until a time) and the models."""
    return {"result": result, "state": dict(state), "blocked": blocked, "until": until, "current": list(current),
            "candidates": list(candidates)}


def load_entry(house_load: str, profile, consumers: dict, consumer_profiles: dict, consumer_models: dict, forecast,
               backtest: dict | None, events: dict | None, last_learning: datetime | None) -> dict:
    """Load forecast of one entry: profiles, consumers with their learned model, the forecast by part, backtest."""
    return {
        "house_load": house_load,
        "profile": profile.as_dict() if profile else None,
        "consumers": [{"id": sid, "name": c.name, "timing": c.timing, "sensor": c.sensor or getattr(c, "energy", None),
                       "kind": getattr(c, "kind", "profile"),
                       "model": model_summary((consumer_models or {}).get(sid, {}).get(getattr(c, "kind", "profile")),
                                              getattr(c, "kind", "profile")),
                       "profile": consumer_profiles[sid].as_dict() if sid in consumer_profiles else None}
                      for sid, c in consumers.items()],
        "forecast": None if forecast is None else {
            "k": forecast.k,
            "sustained": forecast.sustained,
            "sustained_since": forecast.sustained_since,
            "base": columns(sorted(forecast.base.items()), "w"),
            "consumers": {sid: columns(sorted(s.items()), "w") for sid, s in forecast.consumers.items()},
        },
        "backtest": backtest,
        "events": load_events(events),
        "last_learning": last_learning.isoformat() if last_learning else None,
    }


def load_events(events: dict | None) -> dict | None:
    """Recurring device runs as stored (events.suggestions), the usual start hours named: {"q1", "q3"}."""
    if not events:
        return events
    return {**events, "groups": [{**g, "hours": {"q1": g["hours"][0], "q3": g["hours"][1]}}
                                 for g in events.get("groups", [])]}


def model_summary(m, kind: str) -> dict | None:
    """The learned figures of a fixed program, regulated consumer or session for the panel."""
    if m is None:
        return None
    if kind == "program":
        per_day = {k: round(sum(v), 2) for k, v in m.starts.items()}
        # expected mean W per local hour on a workday: start rates folded with the run's power curve
        expected = [round(sum(m.starts["workday"][(h - i) % 24] * w for i, w in enumerate(m.shape)), 1) for h in range(24)]
        return {"runs": m.runs, "per_day": per_day, "runs_max": m.runs_max, "energy_wh": round(sum(m.shape)),
                "hours": len(m.shape), "expected": expected}
    if kind == "regulated":
        return {"mode": m.mode, "threshold": m.threshold, "base_wh": m.base_wh, "slope_wh": m.slope_wh,
                "r2": m.r2, "days": m.days}
    return {"power": m.power, "p_on": m.p_on, "remaining": m.remaining,
            "expected": [round((p or 0) * m.power, 1) for p in m.p_on["workday"]]}


# ---------------------------------------------------------------- noxcast/diagnostics

def sensor_roles(arrays: dict, house_load: str | None, consumers: dict, batteries: dict[str, dict],
                 battery_names: dict[str, str]) -> list[tuple[str, str, str]]:
    """(entity, role, owner) for every sensor Noxcast reads."""
    roles = [(s, "pv", arr.name) for arr in arrays.values() for s in arr.sensors]
    if house_load:
        roles.append((house_load, "house_load", "Noxcast"))
    for c in consumers.values():
        for attr, role in (("sensor", "consumer_power"), ("energy", "consumer_energy"),
                           ("remaining", "remaining_time"), ("elapsed", "elapsed_time")):
            if getattr(c, attr, None):
                roles.append((getattr(c, attr), role, c.name))
    for sid, d in batteries.items():
        for key, role in (("soc_sensor", "battery_soc"), ("max_soc_entity", "battery_max"), ("min_soc_entity", "battery_min")):
            if d.get(key):
                roles.append((d[key], role, battery_names.get(sid, "")))
    return roles


def sensor_row(entity_id: str, role: str, owner: str, state, rows: list[dict], has_statistics: bool,
               max_hours: int, now: datetime) -> dict:
    """One sensor: its state (state, attributes, last_updated or None) and hourly statistics coverage."""
    first = rows[0]["start"] if rows else None
    # counted from the sensor's first hour in the window: a sensor added a week ago is complete, not at 23 %
    if first is not None:
        first_ts = first.timestamp() if hasattr(first, "timestamp") else float(first)
        max_hours = max(1, min(max_hours, int((now.timestamp() - first_ts) // 3600)))
    return {
        "entity_id": entity_id, "role": role, "owner": owner,
        "state": state.state if state else None,
        "unit": state.attributes.get("unit_of_measurement") if state else None,
        "state_class": state.attributes.get("state_class") if state else None,
        "statistics": has_statistics,
        "coverage": round(min(1.0, len(rows) / max_hours), 3) if has_statistics else None,
        "first": (first.isoformat() if hasattr(first, "isoformat") else _iso(first)) if first else None,
        "updated": state.last_updated.isoformat() if state else None,
    }


def diagnostics_entry(title: str, *, weather_models, data, last_learning: datetime | None, learning_seconds: float | None,
                      backtest_seconds: float | None, learning_error: str | None, archive_errors: dict, arrays: dict, learned: dict[str, LearnedArray], exclusions: list[dict],
                      archive: dict, fine: dict, sensors: list[dict], low_cloud: dict | None = None, satellite: bool = True) -> dict:
    """Data quality of one entry: weather source, learning runs, arrays, exclusions, archive, sensors.
    low_cloud: whether the rule for closed low cloud helps here (lowcloud.judge), None before the first learning run
    and where the rule never applies; satellite: whether learning fetches it, without which there is no new verdict."""
    return {
        "title": title,
        "weather": {"source": "open_meteo", "models": weather_models,
                    "updated": data.weather_fetched.isoformat() if data and data.weather_fetched else None,
                    "hours": len((data.forecast or {}).get(TOTAL, {})) if data else 0},
        "learning": {"last": last_learning.isoformat() if last_learning else None,
                     "seconds": learning_seconds, "backtest_seconds": backtest_seconds,
                     "error": learning_error, "archive_errors": archive_errors},
        "arrays": [{"name": arr.name, "samples": learned[sid].samples if sid in learned else 0,
                    "coverage": learned[sid].coverage if sid in learned else None,
                    "efficiency": learned[sid].efficiency if sid in learned else None,
                    "hints": learned[sid].hints if sid in learned else []}
                   for sid, arr in arrays.items()],
        "exclusions": [{"start": _iso(e["start"]), "end": _iso(e["end"]), "note": e.get("note", "")} for e in exclusions],
        "archive": {"days": len(archive), "complete": fc_archive.complete_days(archive)},
        "fine": {"days": sum(1 for d in fine.values() if any(d.values()))},
        "sensors": sensors,
        "low_cloud": None if low_cloud is None else {**low_cloud, "satellite": satellite},
    }


# ---------------------------------------------------------------- noxcast/battery

def soc_capacities(batteries: dict[str, dict]) -> dict[str, float]:
    """State of charge sensor -> capacity in Wh, for every battery with a sensor."""
    return {d[CONF_SOC_SENSOR]: float(d.get(CONF_CAPACITY) or 0) * 1000
            for d in batteries.values() if d.get(CONF_SOC_SENSOR)}


def unit_entry(u: bt.Unit, name: str, hours: list[float], plan: tuple = ()) -> dict:
    """One independent system for the what-if (battery.Unit): its storage, own PV, capped PV and discharge limit.
    plan: the windows it follows (battery.Window), as the forecast with plan counts them."""
    st = u.storage
    return {"key": u.key, "name": name, "held_wh": round(u.held_wh, 1), "fixed_w": u.fixed_w, "from_house": u.from_house,
            "storage": {"capacity_wh": st.capacity_wh, "soc": st.soc, "max": st.max_soc, "min": st.min_soc,
                        "efficiency": st.efficiency, "max_charge_w": st.max_charge_w, "max_discharge_w": st.max_discharge_w,
                        "plan": [bt.window_dict(w) for w in plan]},
            # as battery.simulate_units: without a limit of the hour, the storage's own discharge power
            "hours": columns(((t, round(u.pv.get(t, 0.0), 1), round(u.caps.capped.get(t, 0.0), 1),
                               None if (w := u.caps.discharge.get(t, st.max_discharge_w) if u.caps.discharge
                                        else st.max_discharge_w) is None else round(w, 1))
                              for t in hours), "pv", "capped", "discharge")}


def battery_entry(batteries: dict[str, dict], names: dict[str, str], data, now: float,
                  learned: dict[str, dict] | None = None) -> dict:
    """The storage, PV and load per hour for what-if runs and the current simulation (see battery.day_simulation).
    learned: per battery what it shows as capacity and round trip (battery.learn_capacity)."""
    out: dict[str, Any] = {"batteries": [{"name": names.get(sid, ""), "capacity_kwh": d.get(CONF_CAPACITY),
                                          "soc_sensor": d.get(CONF_SOC_SENSOR), "learned": (learned or {}).get(sid),
                                          "power_sensor": bool(d.get(CONF_BATTERY_POWER))}
                                         for sid, d in batteries.items()]}
    b = data.battery if data is not None else None
    if b:
        st, sim = b["storage"], b["sim"]
        pv = dict(data.forecast.get(TOTAL, {}))
        pv.update(data.expected.get(TOTAL, {}))
        load = data.load.hours
        hours = sorted(t for t in load if t + 3600 > now)
        caps = b.get("limits") or bt.Limits()       # output caps: PV that only the battery can take, discharge limit per hour
        grid = b.get("feed_in") or bt.FeedIn()
        shape = b.get("shape") or {}
        # with a plan, the what-if counts with it as the card and the overview do (battery.Window)
        plans = (b.get("plan") or {}).get("plans") or {}
        shown = b["plan"]["sim"] if b.get("plan") else sim
        out.update({
            "storage": {"capacity_wh": st.capacity_wh, "soc": st.soc, "max": st.max_soc, "min": st.min_soc,
                        "efficiency": st.efficiency, "max_charge_w": st.max_charge_w,
                        "max_discharge_w": st.max_discharge_w, "held_wh": round(b.get("held_wh", 0.0), 1),
                        "plan": [bt.window_dict(w) for w in plans.get("", ())]},
            "hours": columns(((t, round(pv.get(t, 0.0), 1), round(load[t], 1), round(caps.capped.get(t, 0.0), 1),
                               # as battery.day_simulation: without a cap of the hour, the storage's own discharge power
                               None if (w := caps.discharge.get(t, st.max_discharge_w)) is None else round(w, 1))
                              for t in hours),
                             "pv", "load", "capped", "discharge"),
            # how the PV of each hour spreads over its quarters (battery.shape_of): the what-if simulates in quarter
            # hours with it, as Noxcast does, so its "as planned" run is the one the card and the overview show
            "shape": columns(((t, *(round(q, 4) for q in shape[t])) for t in hours if t in shape), "q0", "q1", "q2", "q3"),
            "day_end": b["day_end"], "charge_start": b["charge_start"],
            # the course Noxcast expects: with a plan the one with it, as in the card
            "sim": {"full": shown.full_at, "empty": shown.empty_at, "lost_wh": round(shown.lost_wh),
                    "grid_wh": round(shown.grid_wh), "charged_wh": round(shown.charged_wh),
                    "fed_in_wh": round(shown.fed_in_wh), "curtailed_wh": round(shown.curtailed_wh)},
            # what of the surplus without room goes into the grid (battery.FeedIn): the limit in W (None = free),
            # and per hour the PV shares of systems that always and that never feed in
            "feed_in": {"limit_w": grid.limit_w,
                        "hours": columns(((t, round(grid.free.get(t, 0.0), 4), round(grid.never.get(t, 0.0), 4))
                                          for t in hours if t in grid.free or t in grid.never), "free", "never")},
        })
        if b.get("plan"):
            out["plan_names"] = (b.get("plan_status") or {}).get("names", [])
            out["sim"]["grid_charge_wh"] = round(shown.grid_charge_wh)
        # several independent systems, simulated each on its own (battery.simulate_units), the what-if the same way;
        # with a plan their figures are those with it, as the ones above
        if systems := bt.system_figures({"systems": b["plan"]["systems"]} if b.get("plan") else b,
                                        b.get("system_names") or {}):
            out["systems"] = systems
        if b.get("units"):                       # also for a single system simulated on its own (battery.on_its_own)
            out["units"] = [unit_entry(u, (b.get("system_names") or {}).get(u.key, u.key), hours, plans.get(u.key, ()))
                            for u in b["units"]]
    return out


def _ts(v) -> float:
    return v.timestamp() if hasattr(v, "timestamp") else float(v)


def soc_review(stats: dict[str, list[dict]], capacities: dict[str, float], day_of: Callable[[float], str]) -> list[dict]:
    """Lowest and highest state of charge per day (battery.soc_days) from hourly min / max statistics in %."""
    series_ = [(cap, [(_ts(r["start"]), r["min"] / 100, r["max"] / 100) for r in stats.get(eid, [])
                      if r.get("min") is not None and r.get("max") is not None])
               for eid, cap in capacities.items()]
    return bt.soc_days(series_, day_of)


# ---------------------------------------------------------------- noxcast/card_config

def card_config(arrays: dict, house_load: str | None, grid: str | None, grid_invert: bool, feed_in: bool,
                batteries: dict[str, dict], names: dict[str, str], weather: str | None) -> dict:
    """The sensors the day card shows, as configured in the integration."""
    out_batteries = []
    for sid, d in batteries.items():
        out_batteries.append({k: v for k, v in {
            "name": names.get(sid),
            "entity": d.get(CONF_BATTERY_POWER), "invert": bool(d.get(CONF_BATTERY_INVERT)), "soc": d.get(CONF_SOC_SENSOR),
            "capacity": d.get(CONF_CAPACITY), "max_soc": d.get(CONF_MAX_SOC_ENTITY) or d.get(CONF_MAX_SOC),
            "min_soc": d.get(CONF_MIN_SOC_ENTITY) or d.get(CONF_MIN_SOC), "reserve": d.get(CONF_RESERVE),
        }.items() if v not in (None, "")})
    return {
        "pv": {"groups": [{"entities": list(arr.sensors), "name": arr.name, "array": arr.name} for arr in arrays.values()]},
        "home": {"entity": house_load} if house_load else {},
        "grid": {"entity": grid, "invert": bool(grid_invert)} if grid else {},
        "batteries": out_batteries,
        "export": bool(feed_in),
        "weather": weather,
    }


# ---------------------------------------------------------------- noxcast/day

def _shared(arrays: dict, sid: str) -> list[tuple[list[str], float]]:
    """The limits an array shares with other arrays (learning.ArrayConfig.caps, by sensors) as (arrays, W)."""
    own = set(getattr(arrays[sid], "sensors", ()))
    out = []
    for cap in getattr(arrays[sid], "caps", ()):
        if set(cap[0]) > own:
            out.append(([a for a, x in arrays.items() if set(getattr(x, "sensors", ())) <= set(cap[0])], cap[1]))
    return out


def day_view(site: Site, arrays: dict, learned: dict[str, LearnedArray], archive_day: fc_archive.Day | None, data,
             a: float, b: float, now: float) -> dict:
    """One day [a, b): per array the forecasts, actual, steps of each hour; weather; band; history.

    Past days come from the day-ahead archive (forecast, actual, weather of the forecast). Today and the
    coming days come from the current data; today's past hours fall back to the archived weather, since a
    weather source may no longer report them.

    The steps explain the forecast the day is measured against, "day_ahead"; "steps_from" says which it is:
    "day_ahead" (made the day before, today and past days), "first" (today without one: the array's first forecast
    of the day), "current" (a coming day: the current weather) or "replay" (a past day archived without steps:
    its weather replayed with the current learned model, which may differ from the forecast then).
    """
    current = data is not None and b > now                 # today and the coming days
    arch = archive_day.hours if archive_day else []
    weather = {w.start: w for w in explain.archived_weather(archive_day)}
    if current:
        weather.update({w.start: w for w in data.weather if a <= w.start < b})
    hours = [weather[t] for t in sorted(weather) if a <= t < b]
    # snow of the hours before may still lie on the modules (model.snow_cover)
    before = [w for w in (*data.lead, *data.weather) if w.start < a] if current else []
    live = explain.replay(site, {sid: arr.geometry for sid, arr in arrays.items()}, learned, hours, before)
    out = []
    for sid, arr in arrays.items():
        stored = explain.archived_steps(arch, sid)
        today = current and a <= now < b
        # empty while the data still belong to the day before (the midnight update has not finished)
        fixed = {t: v for t, v in data.day_ahead.get(sid, {}).items() if a <= t < b} if today else {}
        if fixed and data.day_ahead_steps.get(sid):
            # also without a limit now: the fixed value keeps the cap it was published with
            steps = explain.with_limit(data.day_ahead_steps[sid], fixed)
            source = "first" if sid in data.first else "day_ahead"
        elif not current and stored:
            steps, source = stored, "day_ahead"
        else:
            steps, source = live[sid], "current" if current else "replay"
        # the forecast these steps explain, where a fixed limit capped it after the steps
        if source == "current" and sid in data.capped:
            steps = explain.with_limit(steps, data.forecast.get(sid, {}))
        elif not fixed and source == "day_ahead" and (limit := getattr(arr, "limit_w", None)) is not None:
            # capped wherever the forecast was above the limit, whether or not the actual reached it; a capped
            # value is never above the limit, so an archived forecast above it differs for another reason
            steps = explain.with_limit(steps, {h.ts: h.forecast[sid] for h in arch
                                               if sid in h.forecast and h.forecast[sid] <= limit + explain.LIMIT_TOLERANCE_WH})
        elif not fixed and source == "day_ahead" and (groups := _shared(arrays, sid)):
            # a limit shared with other arrays capped their sum: the same, on the sum of the group's forecasts
            steps = explain.with_limit(steps, {h.ts: h.forecast[sid] for h in arch if sid in h.forecast and all(
                sum(h.forecast.get(m, 0.0) for m in members) <= w + explain.LIMIT_TOLERANCE_WH for members, w in groups)})
        entry = {"id": sid, "name": arr.name, "peak_w": arr.geometry.peak_w,
                 "steps": {str(int(t)): s for t, s in sorted(steps.items()) if a <= t < b}, "steps_from": source,
                 "efficiency": (learned.get(sid) or LearnedArray()).efficiency,
                 # hours whose steps come from irradiance lowered under low cloud (lowcloud.py): of the
                 # weather those steps were made from, which for today is the evening before's and not the strip's;
                 # a first forecast of the day does not keep its weather, so nothing is said about it
                 "low_cloud": [] if source == "first" else sorted(
                     h.ts for h in arch if h.reported and a <= h.ts < b) if source == "day_ahead" else [
                     w.start for w in hours if w.reported]}
        if any("snow" in s for s in entry["steps"].values()) and not ((learned.get(sid) or LearnedArray()).snow or {}).get("slide"):
            # snow covers the array, but it has not learned how fast snow slides off it: the cover assumes
            # model.SNOW_SLIDE (snow_cover)
            entry["snow_unlearned"] = True
        if not current and any(sid in (h.actual or {}) for h in arch):
            # why the actual value differs from the forecast the steps add up to (explain.deviation)
            parts = explain.deviation(arch, sid, {t: s["result"] for t, s in steps.items()})
            entry["deviation"] = {str(int(t)): p for t, p in sorted(parts.items()) if a <= t < b}
        entry["day_ahead"] = series(fixed or {h.ts: h.forecast[sid] for h in arch if sid in h.forecast})
        entry["actual"] = columns(((h.ts, h.actual[sid]) for h in arch if sid in (h.actual or {})), "wh")
        if current:
            entry["forecast"] = series(data.forecast.get(sid, {}), a, b)
            if today:
                entry["held"] = series(data.held.get(sid, {}), a, b)
                entry["expected"] = series(data.expected.get(sid, {}), a, b)
                # only hours all sensors of the array have; "counted" takes the sensors that have a value
                entry["actual"] = series(data.actual.get(sid, {}), a, b)
                entry["counted"] = series(data.counted.get(sid, {}), a, b)
                entry["unmeasured"] = unmeasured(sid, arr, data)
                entry["correction"] = data.correction.get(sid)
                entry["periods"] = (data.effects.get(sid) or {}).get("periods", [])
        out.append(entry)
    band = band_series(data.band if data is not None else None, a, b)
    sky = explain.clearness(site, hours)
    # forecasts of the day as they were at each snapshot: {"at": snapshot time, "t", "wh"}
    history = [{"at": s, **columns(snap, "wh")} for s, snap in (archive_day.history if archive_day else [])]
    return {"arrays": out, "band": band, "history": history,
            # reported: the weather source's irradiance in an hour lowered under low cloud (lowcloud.py)
            "weather": columns(((t, round(g, 1), round(c, 1), weather[t].temp,
                                 round(weather[t].reported[0], 1) if weather[t].reported else None)
                                for t, (g, c) in sorted(sky.items())), "ghi", "clear", "temp", "reported")}


def day_pv(view: dict) -> Series:
    """Measured PV of all arrays per hour of a day view, for the energy paths; today what the day view counts."""
    pv: Series = {}
    for arr in view["arrays"]:
        actual = arr.get("counted") or arr.get("actual") or {"t": [], "wh": []}
        for t, v in zip(actual["t"], actual["wh"], strict=True):
            pv[t] = pv.get(t, 0.0) + v
    return pv


# ---------------------------------------------------------------- noxcast/overview

ACCURACY_DAYS = 14          # the overview's accuracy figure: the shortest range of the accuracy view
SEARCH_DAYS = 7             # how far before that range the last complete day may lie
UNAVAILABLE = (None, "unavailable", "unknown")
# an appliance that is not running has no remaining or elapsed time: "unknown" is its normal idle state, not a fault
IDLE_UNKNOWN_ROLES = ("remaining_time", "elapsed_time")


def _unavailable(role: str, state: str | None) -> bool:
    return state in UNAVAILABLE and not (state == "unknown" and role in IDLE_UNKNOWN_ROLES)


def _total(per_array: dict[str, Series], ids: list[str]) -> Series:
    """Hourly sum over the arrays, only for hours every array has."""
    hours = set().union(*(per_array.get(i, {}) for i in ids)) if ids else set()
    return {t: sum(per_array[i][t] for i in ids) for t in hours if all(t in per_array.get(i, {}) for i in ids)}


def overview_today(arrays: dict, data, a: float, b: float) -> dict:
    """Today's total per hour in [a, b): latest forecast (held once the hour began), the day-ahead forecast, expected
    (actual + corrected rest), measured, clear sky without shade and the P10 / P90 band; None where a series has no value for the hour.

    actual is what the sensors with a value measured, never a forecast: a failed sensor adds nothing. The hour is judged
    by judged / judged_forecast, measurement and day-ahead forecast of only the arrays measured completely, so an
    outage does not read as a dull day."""
    ids = list(arrays)
    held, day_ahead = _total(data.held, ids), _total(data.day_ahead, ids)
    actual: Series = {}
    judged: dict[float, tuple[float, float]] = {}
    for sid in ids:
        for t, v in data.counted.get(sid, {}).items():
            actual[t] = actual.get(t, 0.0) + v
        for t, v in data.actual.get(sid, {}).items():
            if (fixed := data.day_ahead.get(sid, {}).get(t)) is not None:
                act, fore = judged.get(t, (0.0, 0.0))
                judged[t] = (act + v, fore + fixed)
    expected, clear = data.expected.get(TOTAL, {}), data.clear_free.get(TOTAL, {})
    band = (data.band or {}).get("hours", {})

    def r(v):
        return None if v is None else round(v, 1)
    hours = sorted(t for t in set(held) | set(expected) if a <= t < b)
    return columns(((t, r(held.get(t)), r(day_ahead.get(t)), r(expected.get(t)), r(actual.get(t)), r(clear.get(t)),
                     r(band[t][0]) if t in band else None, r(band[t][1]) if t in band else None,
                     *(map(r, judged[t]) if t in judged else (None, None))) for t in hours),
                   "forecast", "day_ahead", "expected", "actual", "clear", "p10", "p90", "judged", "judged_forecast")


def overview_running(data) -> dict | None:
    """The measured part of the running hour, summed over the arrays that have one: start, mean power, share."""
    runs = list(data.counted_running.values())
    if not runs:
        return None
    return {"start": runs[0][0], "w": round(sum(r[1] for r in runs), 1), "share": round(min(r[2] for r in runs), 3)}


def recent_accuracy(archive: dict, arrays: dict, today: date, span: int = ACCURACY_DAYS) -> dict:
    """Day-ahead forecast against actual of all arrays: yesterday, and error and bias over the last `span` days.

    Days count as in the accuracy view: the range ends with the last complete day; every hour has a forecast and an actual value of every array, the actual
    day total is above zero; error = sum |forecast - actual| / sum actual, bias = sum (forecast - actual) / sum actual.
    """
    # only the dates in question are parsed: the request runs in the event loop, the archive holds months
    last = today.isoformat()
    keys = [k for k in fc_archive.dates(archive) if (today - timedelta(days=span + SEARCH_DAYS)).isoformat() <= k < last]
    ids, days = list(arrays), []
    for key in keys:
        d = fc_archive.day(archive, key)
        if not ids or len(d.hours) < 20:
            continue
        if any(h.actual is None or any(i not in h.actual or i not in h.forecast for i in ids) for h in d.hours):
            continue
        f = sum(h.forecast[i] for h in d.hours for i in ids)
        act = sum(h.actual[i] for h in d.hours for i in ids)
        if act > 0:
            days.append({"date": d.date, "forecast_wh": f, "actual_wh": act, "curtailed": sum(1 for h in d.hours if h.curtailed)})
    # the range ends with the last complete day, as in the accuracy view (yesterday is complete only after learning)
    if days:
        first = (date.fromisoformat(days[-1]["date"]) - timedelta(days=span - 1)).isoformat()
        days = [d for d in days if d["date"] >= first]
    total = sum(d["actual_wh"] for d in days)
    yesterday = (today - timedelta(days=1)).isoformat()
    y = next((d for d in days if d["date"] == yesterday), None)
    return {
        "yesterday": {**y, "forecast_wh": round(y["forecast_wh"]), "actual_wh": round(y["actual_wh"])} if y else None,
        "days": len(days), "span": span,
        "error": round(sum(abs(d["forecast_wh"] - d["actual_wh"]) for d in days) / total, 3) if total else None,
        "bias": round(sum(d["forecast_wh"] - d["actual_wh"] for d in days) / total, 3) if total else None,
    }


def overview_consumers(consumers: dict, plan: dict) -> list[dict]:
    """Per flexible consumer: share of PV if started now, whether to start now (as the binary sensor), best windows."""
    def window(w):
        return {"start": w.start, "end": w.end, "pv": round(w.pv_share, 3)} if w else None
    out = []
    for sid, p in (plan or {}).items():
        c = consumers.get(sid)
        share = getattr(c, "start_share", None)
        threshold = (START_SHARE_DEFAULT if share is None else share) / 100
        out.append({"name": c.name if c else sid, "now": round(p["now"].pv_share, 3),
                    "start_now": pl.start_now(p["now"], p["today"], threshold),
                    "today": window(p["today"]), "tomorrow": window(p.get("tomorrow"))})
    return out


def overview_entry(arrays: dict, data, consumers: dict, days: int, today: date, day_start: Callable[[date], float],
                   archive: dict, status: dict, sensors: list[tuple[str, str, str, str | None]],
                   batteries: dict[str, dict], remaining: str | None) -> dict:
    """What the overview shows: today per hour, the days ahead, battery, consumers, accuracy and status.

    sensors are (entity, role, owner, state) of every sensor Noxcast reads; the overview lists the unavailable
    ones. "live" names the entities the page reads itself between two answers: the PV power sensors, the state of
    charge sensors with their capacity (Wh) and Noxcast's sensor of the expected rest of today, whose update also
    tells the page that Noxcast computed anew.
    """
    a, b = day_start(today), day_start(today + timedelta(days=1))
    out: dict[str, Any] = {"today": overview_today(arrays, data, a, b) if data is not None else None,
                           "day_end": b, "days": [], "battery": None, "load": None, "running": None, "unmeasured": [], "reference": "day_ahead"}
    if data is not None:
        # without a forecast from the day before an array is measured against its first one of today
        if data.first:
            out["reference"] = "first" if data.first == set(data.fixed) else "mixed"
        # data of another day (its midnight run has not finished yet) has nothing measured today
        if data.day_start == a:
            out["running"] = overview_running(data)
            out["unmeasured"] = [arr.name for sid, arr in arrays.items() if unmeasured(sid, arr, data)]
        totals = today_totals(data, consumers, days, today, day_start)
        out.update(days=totals["days"], battery=totals.get("battery"), load=totals.get("load"))
    out["consumers"] = overview_consumers(consumers, data.plan if data is not None else {})
    out["accuracy"] = recent_accuracy(archive, arrays, today)
    out["status"] = {**status, "sensors": len(sensors), "unavailable": [{"entity_id": e, "role": role, "owner": owner}
                                               for e, role, owner, state in sensors if _unavailable(role, state)]}
    out["live"] = {"pv": [s for arr in arrays.values() for s in arr.sensors],
                   "soc": [{"entity": e, "capacity": c} for e, c in soc_capacities(batteries).items()],
                   "remaining": remaining}
    return out
