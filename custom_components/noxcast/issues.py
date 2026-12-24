"""Repairs issues: problems a user should see without opening the panel's diagnostics.

Each issue exists exactly while its condition holds; it is recomputed after every forecast update
(which also follows every learning run) and removed when the entry is deleted. A reload or restart keeps
them, because deleting an issue also forgets that the user ignored it.
"""
from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from . import plateau as pt
from . import systems as sy
from . import sites, store, views
from .const import CONF_BATTERY_POWER, CONF_OUTPUT_LIMIT, CONF_PLAN_ENTITY, DOMAIN
from .coordinator import NoxcastConfigEntry

NO_ARRAYS = "no_arrays"
MISSING_SENSORS = "missing_sensors"
WEATHER_UNAVAILABLE = "weather_unavailable"
ARRAY_CHECK = "array_check_"          # + subentry id
LIMIT_SUGGESTION = "limit_suggestion_"  # + subentry id; fixable (repairs.py)
SYSTEM_LIMIT_SUGGESTION = "system_limit_suggestion_"  # + system id; fixable (repairs.py)
BATTERY_WITHOUT_PV = "battery_without_pv_"  # + battery subentry id
BATTERY_PLAN_INVALID = "battery_plan_invalid_"  # + battery subentry id: its plan cannot be read (battery.parse_plan)
BATTERY_PLAN_MIXED = "battery_plan_mixed_"  # + system id: batteries of one storage with different plans
UNENTERED_SOC = "unentered_soc"       # old state-of-charge sensors no battery has (systems.drop_old_soc)
GRID_SENSOR_NEEDED = "grid_sensor_needed"  # a system may hold PV back, only the grid power shows when (held_systems)
GRID_WITHOUT_STATISTICS = "grid_without_statistics"  # learning reads the grid sensor, which has no statistics
# only the hints that are configuration errors for sure, as the panel's "Check" badge: direction and season
# can come from shade as well, so they stay in the panel and the diagnostics
CERTAIN_HINTS = {"dark", "peak", "high"}


def _battery_names(entry: NoxcastConfigEntry) -> dict[str, str]:
    parts = store.parts(entry)
    return {sid: parts[sid].title for sid in entry.runtime_data.batteries if sid in parts}


def limit_suggestions(entry: NoxcastConfigEntry) -> dict[str, dict]:
    """Array id -> suggested limit (plateau.suggestion) for arrays without one that the user has not rejected."""
    c = entry.runtime_data
    limits = c.limits
    out = {}
    for sid, arr in c.arrays.items():
        sensors = list(arr.sensors)
        # a limit already known, of a sensor or of the array's system, needs no suggestion
        if any(i.limit_w is not None for i in c.installation.inputs_of(sid)) or any(
                sid in cap.arrays for cap in c.installation.caps):
            continue
        suggested = pt.suggestion(sensors, limits.get("detected") or {})
        if suggested and not pt.dismissed(sensors, suggested, limits.get("dismissed") or {}):
            out[sid] = suggested
    return out


def system_limit_suggestions(entry: NoxcastConfigEntry) -> dict[str, dict]:
    """System id -> suggested output limit (plateau.detect_sum) for systems without a battery and without a limit
    that explains it, which the user has not rejected. An array's own suggestion comes first: answering it may
    explain the flat sum as well."""
    c = entry.runtime_data
    pending = limit_suggestions(entry)
    rejected = c.limits.get("dismissed_systems") or {}
    out = {}
    for sid, found in (c.limits.get("systems") or {}).items():
        s = c.systems.get(sid)
        if s is None or s.get(CONF_OUTPUT_LIMIT):
            continue
        tree = [s, *(c.systems[x] for x in s.children if x in c.systems)]
        arrays = [a for x in tree for a in x.arrays if a in c.arrays]
        if not arrays or any(x.battery for x in tree) or any(a in pending for a in arrays):
            continue
        # known already: every array has a limit of its own, or a system above holds them all under one
        if all(c.installation.array_limit(a) is not None for a in arrays) or any(
                set(arrays) <= set(cap.arrays) for cap in c.installation.caps):
            continue
        if sid in rejected and abs(float(found["peak_w"]) - rejected[sid]) <= 0.05 * rejected[sid]:
            continue
        out[sid] = dict(found)
    return out


def _system_limit_placeholders(entry: NoxcastConfigEntry, sid: str, suggested: dict) -> dict[str, str]:
    c = entry.runtime_data
    s = c.systems[sid]
    tree = [s, *(c.systems[x] for x in s.children if x in c.systems)]
    names = [c.arrays[a].name for x in tree for a in x.arrays if a in c.arrays]
    return {"name": s.name, "arrays": ", ".join(names), "peak": f"{suggested['peak_w']:.0f}",
            "limit": f"{suggested['limit_w']:.0f}", "flat_days": str(suggested["flat_days"]),
            "window_days": str(suggested["window_days"])}


def _limit_placeholders(name: str, sensors: list[str], suggested: dict) -> dict[str, str]:
    return {"name": name, "sensors": ", ".join(sensors), "peak": f"{suggested['peak_w']:.0f}",
            "limit": f"{suggested['limit_w']:.0f}", "flat_days": str(suggested["flat_days"]),
            "window_days": str(suggested["window_days"])}


@callback
def held_systems(entry: NoxcastConfigEntry) -> list[str]:
    """The names of the systems that may hold PV back where only the household's grid power shows when, without
    the grid sensor: they follow the load or zero export without a battery to take the rest, or follow the
    household's feed-in limit (installation.held_hours). Their held-back hours would be learned as shade. Such a
    device needs a meter at the grid connection anyway; only its entity is missing in Noxcast."""
    c = entry.runtime_data
    if c.grid:
        return []
    subs = {sid: (sub.subentry_type, sub.title, dict(sub.data)) for sid, sub in store.parts(entry).items()}
    arrays = set(sy.held_back_arrays(c.systems, entry.data))
    if sy.feed_in_limit_w(entry.data, subs):
        arrays |= set(sy.export_limited_arrays(entry.data, c.systems))
    return sorted({s.name for s in c.systems.values() if arrays & set(s.arrays)})


def wanted_issues(hass: HomeAssistant, entry: NoxcastConfigEntry) -> dict[str, tuple[ir.IssueSeverity, dict[str, str]]]:
    """Issue id -> (severity, placeholders) for every problem that holds now."""
    c = entry.runtime_data
    out: dict[str, tuple[ir.IssueSeverity, dict[str, str]]] = {}
    if not c.arrays:
        out[NO_ARRAYS] = (ir.IssueSeverity.WARNING, {})
    # before Home Assistant has started, entities of other integrations may still be on their way
    if hass.is_running:
        roles = views.sensor_roles(c.arrays, c.house_load, c.consumers, c.batteries, _battery_names(entry))
        # the card's grid and battery power sensors are no inputs of the forecast, so sensor_roles leaves them out
        shown = [c.grid] + [d.get(k) for d in c.batteries.values() for k in (CONF_BATTERY_POWER, CONF_PLAN_ENTITY)]
        ids = {entity_id for entity_id, _, _ in roles} | {e for e in shown if e}
        missing = sorted(e for e in ids if hass.states.get(e) is None)
        if missing:
            out[MISSING_SENSORS] = (ir.IssueSeverity.ERROR, {"sensors": ", ".join(missing)})
    # the stored forecast stands in for a day; a failed update means even that is too old
    if not c.last_update_success:
        out[WEATHER_UNAVAILABLE] = (ir.IssueSeverity.ERROR, {})
    for sid, arr in c.arrays.items():
        la = c.learned.get(sid)
        if la is not None and CERTAIN_HINTS & set(la.hints):
            out[ARRAY_CHECK + sid] = (ir.IssueSeverity.WARNING, {"name": arr.name})
    # a battery before the output of a device with PV, but no array in its system: the migration could not know
    # which arrays sit behind it (until answered, it computes as before)
    subs = {sid: (sub.subentry_type, sub.title, dict(sub.data)) for sid, sub in store.parts(entry).items()}
    for sid in sy.battery_without_pv(subs):
        system = c.systems.get(subs[sid][2].get("system") or "")
        out[BATTERY_WITHOUT_PV + sid] = (ir.IssueSeverity.WARNING, {"name": subs[sid][1],
                                                                    "system": system.name if system else ""})
    # a plan Noxcast leaves out rather than guess at; a plan that is only unavailable for now shows in the card
    names = _battery_names(entry)
    mixed: dict[str, list[str]] = {}
    for sid, st in c.plan_status.items():
        if st["state"] == "invalid":
            out[BATTERY_PLAN_INVALID + sid] = (ir.IssueSeverity.WARNING, {"name": names.get(sid, ""), "entity": st["entity"],
                                                                         "where": st["where"]})
        elif st["state"] == "mixed":
            mixed.setdefault(st["unit"], []).append(names.get(sid, ""))
    for unit, batteries in mixed.items():
        system = c.systems.get(unit)
        out[BATTERY_PLAN_MIXED + (unit or "none")] = (ir.IssueSeverity.WARNING, {
            "name": system.name if system else "Noxcast", "batteries": ", ".join(sorted(batteries))})
    # the household's old battery sensors left every array out of learning while full; the update dropped those no
    # battery had, so the hours their battery curtails count in learning until it is entered with its system
    if unentered := sy.unentered_soc(entry.data, subs):
        out[UNENTERED_SOC] = (ir.IssueSeverity.WARNING, {"sensors": ", ".join(unentered)})
    if held := held_systems(entry):
        out[GRID_SENSOR_NEEDED] = (ir.IssueSeverity.WARNING, {"systems": ", ".join(held)})
    # every hour it should judge then counts only as "at least this much" (installation.missing_grid)
    if c.grid and c.grid_without_statistics:
        out[GRID_WITHOUT_STATISTICS] = (ir.IssueSeverity.WARNING, {"sensor": c.grid})
    for sid, suggested in limit_suggestions(entry).items():
        arr = c.arrays[sid]
        out[LIMIT_SUGGESTION + sid] = (ir.IssueSeverity.WARNING,
                                       _limit_placeholders(arr.name, list(arr.sensors), suggested))
    for sid, suggested in system_limit_suggestions(entry).items():
        out[SYSTEM_LIMIT_SUGGESTION + sid] = (ir.IssueSeverity.WARNING, _system_limit_placeholders(entry, sid, suggested))
    return out


def _translation_key(issue_id: str) -> str:
    for prefix in (ARRAY_CHECK, LIMIT_SUGGESTION, SYSTEM_LIMIT_SUGGESTION, BATTERY_WITHOUT_PV, BATTERY_PLAN_INVALID,
                   BATTERY_PLAN_MIXED):
        if issue_id.startswith(prefix):
            return prefix.rstrip("_")
    return issue_id


def _suffix(entry: NoxcastConfigEntry) -> str:
    """What a further site's issue IDs end with, so that two sites with the same problem have an issue each. The
    first site's IDs stay as they were: the user may have ignored one."""
    return f"@{entry.entry_id}" if sites.has_own(entry) else ""


@callback
def async_update_issues(hass: HomeAssistant, entry: NoxcastConfigEntry) -> None:
    """Create the issues that hold now and delete the ones that no longer do."""
    wanted = wanted_issues(hass, entry)
    keep = set(wanted)
    if not hass.is_running:               # sensors are not checked yet: an existing issue may still hold
        keep.add(MISSING_SENSORS)
    # only next to other sites does the title say which one it is about
    site = f" – {sites.name(hass, entry)}" if len(sites.entries(hass)) > 1 else ""
    for issue_id, (severity, placeholders) in wanted.items():
        # the fix flow (repairs.py) finds the array and the values again from the issue's data
        prefix = next((p for p in (LIMIT_SUGGESTION, SYSTEM_LIMIT_SUGGESTION) if issue_id.startswith(p)), None)
        limit = prefix is not None
        data = {"entry_id": entry.entry_id, "subentry_id": issue_id.removeprefix(prefix)} if prefix else None
        ir.async_create_issue(hass, DOMAIN, issue_id + _suffix(entry), is_fixable=limit, is_persistent=False, severity=severity,
                              translation_key=_translation_key(issue_id), translation_placeholders={**placeholders, "site": site},
                              data=data)
    async_clear_issues(hass, entry, keep=keep)


@callback
def async_clear_issues(hass: HomeAssistant, entry: NoxcastConfigEntry, keep: set[str] | None = None) -> None:
    """Delete the site's issues except those in keep; the other sites keep theirs."""
    registry, suffix = ir.async_get(hass), _suffix(entry)
    kept = {i + suffix for i in keep or ()}
    for domain, issue_id in list(registry.issues):
        own = issue_id.endswith(suffix) if suffix else "@" not in issue_id
        if domain == DOMAIN and own and issue_id not in kept:
            ir.async_delete_issue(hass, DOMAIN, issue_id)
