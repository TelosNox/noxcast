"""What lies between the modules and the house: the installation as configured (pure Python, no Home Assistant).

Power flows from the inputs (PV power sensors) through the systems (systems.py) to the house, and every level can
hold a limit. The chain of ceilings (docs/concept.md, Installation model) decides what each one means:

- A limit is fixed when no battery sits below it: the PV can never exceed it, so it caps the forecast and the
  hours at it are lower bounds in learning. That holds for an input (MPPT, micro-inverter) and for the output limit
  of a system without a battery, alone or shared by its subsystems.
- A battery's full state is a state, no cap: the hours it may have cut are left out of learning instead. Which
  batteries count for an array follows from where they sit (Reach): the battery of its own system takes its PV
  first; batteries of systems under the same control take what reaches them over AC. The PV is curtailed only when
  the own battery takes no more and none of the others does either, or when the own system's output limit keeps
  the rest from reaching them (blocked), and only when the output then met the next ceiling (systems.after_full,
  Installation.after): with free feed-in and no output limit the rest goes out and a full battery cuts nothing. An
  output limit with a battery below it is measured (output_hours: a lower bound); zero export and a feed-in limit
  by the household's grid power (as held_hours). Where that cannot be measured (no grid sensor, a battery without
  power sensor below the limit) every full hour stays out, the safe side.
- A battery charging at its maximum power takes no more either, where the rest cannot go out
  (systems.charge_curtails): a ceiling of output plus charge power. The hour delivered at least what was measured,
  so it is a lower bound in learning like a fixed limit (battery_hours). Leaving it out instead would select on the
  measured PV itself, dropping the bright hours and bending the learned efficiency down (#248, E1). The charge power
  is read from means, never from a period's maximum: a power sensor, above all one computed from several others,
  shows spikes of a second far above what the battery can take, and one of them would turn the whole hour into a
  lower bound. Where the 5-minute means are kept (fine.py) they decide; older hours have only their hourly mean,
  which says less, so an hour in between is left out (battery_hours). Charging at its maximum holds back none
  of the own PV where the own arrays' fixed limits together stay at or below that maximum: what it charges beyond
  them came from elsewhere.
- An output limit with a battery below it is the other half of that ceiling: the PV leaves the system through the
  output or into the battery, nowhere else. Its output is measured as the PV less what the batteries charge (a
  discharge counts as nothing: the controller lowers it before it cuts PV); a period in which it reached the limit delivered at least what was measured, whatever the
  battery took, so it is a lower bound in learning too (Outlet, output_hours). Overestimating the output only turns
  an exact hour into a lower bound; missing one teaches a cut as shade.
"""
from __future__ import annotations

import math

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from . import systems as sy
from .const import (
    CONF_BATTERY_INVERT, CONF_BATTERY_POWER, CONF_FEED_IN_MODE, CONF_FULL_MARGIN, CONF_MAX_CHARGE, CONF_MAX_SOC, CONF_SOC_SENSOR,
    DEFAULT_FULL_MARGIN,
)

HOUR = 3600.0
CHARGE_MARGIN = 0.05             # a battery charges at its maximum from 95 % of it (5-minute mean)
# an hour known only by its mean: from 85 % of the maximum the battery stood at it for most of the hour; from 70 % it
# may have for a part of it (a ramp up to the maximum, a plateau broken by clouds), so the hour is left out; below,
# it held nothing back
HOUR_AT_MAX = 0.85
HOUR_UNSURE = 0.70
# a device that follows the house load regulates the grid to about zero: below this import at some time in an hour
# it may have held PV back. Zero-export controllers keep an import of 10-100 W as margin; marking an hour too many
# only turns an exact value into a lower bound, missing one teaches too little PV
HELD_IMPORT_W = 100.0
# an hour in which the household's export came this close to its feed-in limit may have held PV back: a share of
# the limit, at least HELD_IMPORT_W (controllers keep a margin below the limit as below zero)
LIMIT_MARGIN = 0.05
# a system's output counts as at its limit from 95 % of it, as a fixed limit (curtailment.LIMIT_MARGIN). The output is
# measured on the DC side (PV less charge), a few percent above the AC output the limit holds: the margin covers it
OUTPUT_MARGIN = 0.05
FINE_STEP = 300.0                # seconds, the periods of the 5-minute archive (fine.STEP)


def limit_threshold(limit_w: float) -> float:
    """Grid power (W, export negative) below which an hour counts as at the feed-in limit."""
    return -(limit_w - max(HELD_IMPORT_W, LIMIT_MARGIN * limit_w))


@dataclass(frozen=True)
class Input:
    """One PV power sensor, part of an array (the learning unit)."""

    sensor: str
    array: str                           # array subentry id
    limit_w: float | None = None         # fixed limit in W (MPPT, micro-inverter), None = none known


@dataclass(frozen=True)
class Charger:
    """A battery's power sensor (> 0 = charging, unless inverted) and its maximum charge power in W."""

    sensor: str
    invert: bool
    max_w: float

    def at_max(self, charging_w: float | None) -> bool:
        """At its maximum, judged by a 5-minute mean (or a value as short)."""
        return charging_w is not None and charging_w >= (1 - CHARGE_MARGIN) * self.max_w


@dataclass(frozen=True)
class Meter:
    """A battery's power sensor (> 0 = charging, unless inverted), where its maximum is not needed."""

    sensor: str
    invert: bool


@dataclass(frozen=True)
class Store:
    """A battery whose full state may curtail PV: its state-of-charge sensor and from what % it counts as full;
    charger: set where charging at its maximum power curtails PV too and the sensor and maximum are known."""

    sensor: str
    full_pct: float
    charger: Charger | None = None
    # where the upper limit comes from an entity: (time, level from which it counts as full) at each change of the
    # limit as Noxcast recorded it (limit_log), oldest first; full_pct is the level of the current limit
    levels: tuple[tuple[float, float], ...] = ()

    def full_at(self, start: float, length: float = HOUR) -> float:
        """The level from which the battery counts as full in the period from start: the lowest that held in it, so
        an hour in which the limit was lowered counts as full from the lower one (the safe side). Before the first
        recorded change the oldest known level holds, the nearest there is; without changes, full_pct."""
        if not self.levels:
            return self.full_pct
        before = [w for t, w in self.levels if t <= start]
        inside = [w for t, w in self.levels if start < t < start + length]
        return min([before[-1] if before else self.levels[0][1], *inside])


@dataclass(frozen=True)
class Reach:
    """The batteries that take an array's PV before it is curtailed (chain of ceilings).

    own: the battery of the array's own system, which takes its PV first. others: those of systems under the same
    control, which take what reaches them over AC. own_charge: charging at its maximum can hold back own PV: the
    own arrays' fixed limits together exceed that maximum, or are not all known. overflow: the own system's output
    limit is below what its arrays can give (or that is not known), so a blocked own battery curtails whatever the
    others could still take.
    """

    own: tuple[Store, ...] = ()
    others: tuple[Store, ...] = ()
    own_charge: bool = True
    overflow: bool = False


Hours = set[float]


def blocked(reach: Reach, full: Mapping[Store, Hours], at_max: Mapping[Store, Hours],
            unsure: Mapping[Store, Hours]) -> tuple[Hours, Hours, Hours]:
    """(full, at its maximum, unsure) period starts in which the array's PV may have been curtailed, from each
    battery's own periods; disjoint, the first wins.

    A battery is blocked when full or charging at its maximum. The own battery has to be blocked (an array without
    one sends everything onwards); then, unless the own system's output limit holds the rest back (overflow), every
    other battery too. Such a period counts as full when a full battery took part, which learning leaves out;
    otherwise as at its maximum, a lower bound. Where only an unsure charge period, or another battery whose charge
    power is not known, completes the block, it is unsure.
    """
    def union(stores: Iterable[Store], *of: Mapping[Store, Hours]) -> Hours:
        return set().union(*(m.get(s, set()) for s in stores for m in of))

    def every(stores: tuple[Store, ...], *of: Mapping[Store, Hours]) -> Hours:
        return set.intersection(*(union((s,), *of) for s in stores))

    out_full: Hours = set()
    out_max: Hours = set()
    out_unsure: Hours = set()
    if reach.own or reach.others:
        own_full = union(reach.own, full)
        own_max = union(reach.own, at_max) - own_full if reach.own_charge else set()
        own_unsure = union(reach.own, unsure) - own_full - own_max if reach.own_charge else set()
        if reach.others and not (reach.own and reach.overflow):
            sure = every(reach.others, full, at_max)
            # a battery without a known charge power may have been at its maximum whenever the others were
            # blocked: such a period is left out rather than counted as exact
            anyone = union(reach.own + reach.others, full, at_max, unsure)
            maybe = set.intersection(*(union((s,), full, at_max, unsure) if s.charger else anyone
                                       for s in reach.others))
            if reach.own:
                sure &= own_full | own_max
                maybe &= own_full | own_max | own_unsure
            out_full = sure & (own_full | union(reach.others, full))
            out_max = sure - out_full
            out_unsure = maybe - sure
        else:
            out_full, out_max, out_unsure = own_full, own_max, own_unsure
    return out_full, out_max - out_full, out_unsure - out_full - out_max


@dataclass(frozen=True)
class Cap:
    """A fixed limit on the summed output of arrays: a system with an output limit and no battery below it."""

    system: str
    arrays: tuple[str, ...]
    limit_w: float
    phase: str | None = None             # the phase it holds for, where the system's limit holds per phase
    # per array the part of its output on that phase (a three-phase device: a third); empty: all of every one
    shares: tuple[float, ...] = ()

    def shared(self) -> tuple:
        """As curtailment.cap_group takes it: (arrays, W), with the shares where an array counts only in part."""
        return (self.arrays, self.limit_w, self.shares) if self.shares else (self.arrays, self.limit_w)


@dataclass(frozen=True)
class Outlet:
    """An output limit with batteries below it: what the arrays' PV gives, less what the batteries charge, leaves
    through it. Not fixed, so no forecast cap; a measured state, read period by period (output_hours)."""

    system: str
    arrays: tuple[str, ...]
    limit_w: float
    meters: tuple[Meter, ...]            # the power sensors of every battery below the limit
    phase: str | None = None             # as Cap.phase
    shares: Mapping[str, float] = field(default_factory=dict)   # array or meter sensor -> as Cap.shares; else all


@dataclass(frozen=True)
class Installation:
    inputs: Mapping[str, Input] = field(default_factory=dict)                # by sensor
    reach: Mapping[str, Reach] = field(default_factory=dict)                 # array -> batteries that take its PV
    caps: tuple[Cap, ...] = ()
    # array -> grid power (W, export negative) below which its system may have held PV back: HELD_IMPORT_W for
    # one that follows the load without a battery, limit_threshold under the household's feed-in limit
    held: Mapping[str, float] = field(default_factory=dict)
    outlets: tuple[Outlet, ...] = ()
    # array -> what a full battery's hours need to have curtailed its PV (systems.after_full): None, nothing (the
    # rest went out; an output limit with a battery below counts through output_hours); a grid power (W, export
    # negative) the household's lowest import fell below (zero export, the feed-in limit). An array not named
    # cannot be judged: every full hour counts
    after: Mapping[str, float | None] = field(default_factory=dict)

    def held_hours(self, array: str, grid_low: Mapping[float, float], hours: Iterable[float] = (),
                   peak: Mapping[float, float] | None = None) -> set[float]:
        """Period starts in which the array's system may have held PV back: the household's lowest grid import
        (W, export negative) in the period fell below the array's threshold (for a low load, or the export
        reached the feed-in limit), and the periods without a grid value that may have (missing_grid)."""
        if array not in self.held:
            return set()
        return ({t for t, w in grid_low.items() if w < self.held[array]}
                | self.missing_grid(array, grid_low, hours, peak))

    def missing_grid(self, array: str, grid_low: Mapping[float, float], hours: Iterable[float],
                     peak: Mapping[float, float] | None = None) -> set[float]:
        """Of hours, the periods to judge where the grid power is measured, those without a grid value (a gap in
        the grid sensor's statistics, or before it was recorded) in which the array's system may have held PV
        back, the safe side as in full_at_ceiling. A system following the load may have in each of them: only the
        grid shows the load. At the feed-in limit only where the household's PV could reach it: the export never
        exceeds the PV. A battery discharging into the grid or PV Noxcast does not know could; both are rare
        enough to accept against keeping these hours exact. peak: the household's PV per period (W, the sum of its sensors' maxima); without it, or
        for a period it lacks, every gap counts."""
        if array not in self.held:
            return set()
        gaps = {t for t in hours if t not in grid_low}
        threshold = self.held[array]
        if threshold >= 0 or peak is None:
            return gaps
        return {t for t in gaps if peak.get(t, math.inf) >= -threshold}

    def full_at_ceiling(self, array: str, hours: Iterable[float], grid_low: Mapping[float, float]) -> Hours:
        """The hours with a full battery (blocked) in which the array's PV may have been curtailed: those in which
        its output met the next ceiling (after). An hour without a grid value counts, the safe side."""
        if array not in self.after:
            return set(hours)
        threshold = self.after[array]
        if threshold is None:
            return set()
        return {t for t in hours if t not in grid_low or grid_low[t] < threshold}

    def needs_grid(self) -> bool:
        """Whether learning reads the household's grid power: held_hours, or full hours judged by it (after)."""
        return bool(self.held) or any(w is not None for w in self.after.values())

    def inputs_of(self, array: str) -> list[Input]:
        return [i for i in self.inputs.values() if i.array == array]

    def stores_of(self, array: str) -> tuple[Store, ...]:
        """The batteries whose state may curtail the array: those of its systems."""
        r = self.reach.get(array, Reach())
        return tuple(dict.fromkeys(r.own + r.others))

    def blocked(self, array: str, full: Mapping[Store, Hours], at_max: Mapping[Store, Hours],
                unsure: Mapping[Store, Hours] | None = None) -> tuple[Hours, Hours, Hours]:
        """blocked() for the array."""
        return blocked(self.reach.get(array, Reach()), full, at_max, unsure or {})

    def soc_sensors(self) -> list[str]:
        """Every state-of-charge sensor that may curtail some array."""
        return sorted({s.sensor for a in {i.array for i in self.inputs.values()} for s in self.stores_of(a)})

    def chargers(self) -> list[Charger]:
        """Every battery power sensor whose maximum may curtail some array."""
        return sorted({st.charger for r in self.reach.values() for st in r.own + r.others if st.charger},
                      key=lambda c: c.sensor)

    def meters(self) -> list[Meter]:
        """Every battery power sensor learning reads: those whose maximum may curtail some array, and those below
        an output limit (Outlet)."""
        found = {c.sensor: Meter(c.sensor, c.invert) for c in self.chargers()}
        found.update({m.sensor: m for o in self.outlets for m in o.meters})
        return [found[s] for s in sorted(found)]

    def outlet_sensors(self) -> list[str]:
        """The PV sensors of the arrays below an output limit with a battery."""
        return sorted({i.sensor for o in self.outlets for a in o.arrays for i in self.inputs_of(a)})

    def output_hours(self, array: str, peak: Mapping[str, Mapping[float, float]],
                     charge: Mapping[str, Mapping[float, float]], fine_pv: Mapping[str, Mapping[float, float]],
                     fine_charge: Mapping[str, Mapping[float, float]]) -> Hours:
        """Hour starts in which an output limit with a battery below it, over the array, was reached: the PV less
        what the batteries charged came to the limit (OUTPUT_MARGIN), so the array delivered at least what was
        measured.

        peak: PV sensor -> highest power per hour (W); charge: battery power sensor -> mean charge power per hour
        (W, charging positive, charge_power). fine_pv, fine_charge: the same as 5-minute means where they are kept;
        an hour they cover goes by them. Otherwise by the PV's maximum less the charge's mean: the battery charges
        most when the PV peaks, so this overestimates the output, the safe side.
        """
        out: Hours = set()
        for o in self.outlets:
            if array not in o.arrays:
                continue
            sensors = [i.sensor for a in o.arrays for i in self.inputs_of(a)]
            meters = [m.sensor for m in o.meters]
            shares = {i.sensor: o.shares[a] for a in o.arrays if a in o.shares for i in self.inputs_of(a)}
            shares.update({m: o.shares[m] for m in meters if m in o.shares})
            reached = (1 - OUTPUT_MARGIN) * o.limit_w
            fine = _output(sensors, meters, fine_pv, fine_charge, shares)
            # an hour goes by its 5-minute means only when all of them are there: one without a plane's sun has
            # gaps, and its periods at the limit may sit in them
            count: dict[float, int] = {}
            for t in fine:
                count[t - t % HOUR] = count.get(t - t % HOUR, 0) + 1
            known = {h for h, n in count.items() if n >= HOUR // FINE_STEP}
            fine = {t: w for t, w in fine.items() if t - t % HOUR in known}
            out |= {t - t % HOUR for t, w in fine.items() if w >= reached}
            out |= {t for t, w in _output(sensors, meters, peak, charge, shares).items()
                    if t not in known and w >= reached}
        return out

    def battery_hours(self, array: str, soc: Mapping[str, Mapping[float, float | None]],
                      hourly: Mapping[str, Mapping[float, float]], fine: Mapping[str, Mapping[float, float]],
                      grid_low: Mapping[float, float] | None = None) -> tuple[Hours, Hours, Hours]:
        """(full, at its maximum, unsure) hour starts in which the array's PV may have been curtailed (blocked):
        learning leaves out the first and the last, and counts the second as delivering at least what was measured.

        soc: sensor -> highest % per hour. hourly, fine: power sensor -> mean charge power per hour, per 5-minute
        period, W (charge_power). An hour with kept 5-minute means counts as at the maximum when one of them is
        (Charger.at_max); one without is judged by its hourly mean (HOUR_AT_MAX, HOUR_UNSURE). grid_low: the
        household's lowest grid import per hour (W, export negative) that tells a full hour at the next ceiling
        (full_at_ceiling); a full hour below it was free.
        """
        full: dict[Store, Hours] = {}
        at_max: dict[Store, Hours] = {}
        unsure: dict[Store, Hours] = {}
        for s in self.stores_of(array):
            full[s] = {t for t, v in soc.get(s.sensor, {}).items() if v is not None and v >= s.full_at(t)}
            if s.charger is not None:
                at_max[s], unsure[s] = _charge_hours(s.charger, hourly, fine)
        hours_full, hours_max, hours_unsure = self.blocked(array, full, at_max, unsure)
        ceiling = self.full_at_ceiling(array, hours_full, grid_low or {})
        return ceiling | self._unmeasured(array, hours_full, hourly, fine), hours_max, hours_unsure

    def _unmeasured(self, array: str, hours: Iterable[float], hourly: Mapping[str, Mapping[float, float]],
                    fine: Mapping[str, Mapping[float, float]]) -> Hours:
        """Of the full hours those in which an output limit over the array could not be measured (output_hours): a
        battery's power sensor below it has no value (a gap, or the sensor came later). Whether the limit cut them is
        not known, so they stay out, as they all do without such a sensor."""
        meters = {m.sensor for o in self.outlets if array in o.arrays for m in o.meters}
        known = {s: set(hourly.get(s, {})) | {t - t % HOUR for t in fine.get(s, {})} for s in meters}
        return {t for t in hours if any(t not in have for have in known.values())}

    def array_limit(self, array: str) -> float | None:
        """The fixed limit of an array's measured sum: the sum of its sensors' limits, if every sensor has one,
        and the output limit of a system that holds only this array, whichever is lower.

        Exact when the sensors reach their limits together (same orientation). With one sensor unlimited the
        sum is unbounded, so there is no cap from the sensors.
        """
        inputs = self.inputs_of(array)
        found = [sum(i.limit_w for i in inputs)] if inputs and all(i.limit_w is not None for i in inputs) else []
        # an array alone under a limit of which it takes a part (a three-phase device per phase) reaches it later
        found += [c.limit_w / (c.shares[0] if c.shares else 1.0) for c in self.caps if c.arrays == (array,)]
        return min(found) if found else None

    def shared_caps(self, array: str) -> list[Cap]:
        """The fixed limits the array shares with others: they mark lower bounds, and cap the sum of the arrays'
        forecasts (curtailment.cap_group)."""
        return [c for c in self.caps if array in c.arrays and len(c.arrays) > 1]

    def forecast_caps(self) -> list[tuple]:
        """The fixed limits shared by several arrays as (arrays, W), with the arrays' shares where they count only
        in part (Cap.shared): they cap the sum of the arrays' forecasts (curtailment.cap_group)."""
        return [c.shared() for c in self.caps if len(c.arrays) > 1]

    def limited_arrays(self) -> dict[str, float]:
        """Array id -> fixed limit (W), for arrays that have one."""
        return {a: w for a in {i.array for i in self.inputs.values()} if (w := self.array_limit(a)) is not None}


def _charge_hours(c: Charger, hourly: Mapping[str, Mapping[float, float]],
                  fine: Mapping[str, Mapping[float, float]]) -> tuple[Hours, Hours]:
    """(hour starts at its maximum, unsure hour starts) of one battery (Installation.battery_hours)."""
    periods = fine.get(c.sensor, {})
    known = {t - t % HOUR for t in periods}
    at_max = {t - t % HOUR for t, w in periods.items() if c.at_max(w)}
    unsure: Hours = set()
    for t, w in hourly.get(c.sensor, {}).items():
        if t in known:
            continue
        if w >= HOUR_AT_MAX * c.max_w:
            at_max.add(t)
        elif w >= HOUR_UNSURE * c.max_w:
            unsure.add(t)
    return at_max, unsure - at_max


def _output(sensors: list[str], meters: list[str], pv: Mapping[str, Mapping[float, float]],
            charge: Mapping[str, Mapping[float, float]], shares: Mapping[str, float] | None = None
            ) -> dict[float, float]:
    """Period start -> the PV of the sensors less what the batteries charged (W), where every sensor has a value;
    shares: sensor -> the part of it that counts (Outlet.shares), all where not named.

    A discharge counts as nothing: below the limit the controller lowers the discharge before it cuts PV, so PV and
    discharge together at the limit say nothing about the PV."""
    if not sensors or any(s not in pv for s in sensors) or any(m not in charge for m in meters):
        return {}
    k = shares or {}
    common = set(pv[sensors[0]]).intersection(*(pv[s] for s in sensors[1:]), *(charge[m] for m in meters))
    return {t: sum(pv[s][t] * k.get(s, 1.0) for s in sensors) - sum(max(charge[m][t], 0.0) * k.get(m, 1.0) for m in meters)
            for t in common}


def charge_power(chargers: Iterable[Charger | Meter], values: Mapping[str, Mapping[float, float | None]],
                 factors: Mapping[str, float]) -> dict[str, dict[float, float]]:
    """Power sensor -> mean charge power per period in W (charging positive, also for an inverted sensor), from the
    sensors' period means; factors: the sensor's unit to W (none for values already in W)."""
    out: dict[str, dict[float, float]] = {}
    for c in chargers:
        f = factors.get(c.sensor, 1.0) * (-1.0 if c.invert else 1.0)
        out[c.sensor] = {t: v * f for t, v in values.get(c.sensor, {}).items() if v is not None}
    return out


def _reach(systems: Mapping[str, sy.System], batteries: Mapping[str, Mapping[str, Any]],
           max_soc: Mapping[str, float], ceilings: Mapping[str, float | None],
           household: Mapping[str, Any] | None = None,
           limit_log: Mapping[str, Sequence[Sequence[float]]] | None = None) -> dict[str, Reach]:
    """Array -> the batteries that take its PV (systems.curtailed_arrays); ceilings: array -> the sum of its
    sensors' fixed limits, None where one is not known.

    A battery counts as full from its margin (CONF_FULL_MARGIN) below its own upper limit; max_soc: the current
    upper limit per battery where it comes from an entity; limit_log: battery id -> (time, upper limit) at each
    change Noxcast recorded of it, which judges the past hours by the limit that held then.
    """
    own: dict[str, tuple[Store, str]] = {}
    others: dict[str, list[Store]] = {}
    for sid, arrays in sy.curtailed_arrays(systems).items():
        d = batteries.get(systems[sid].battery or "")
        if not d or not d.get(CONF_SOC_SENSOR):
            continue
        charger = (Charger(d[CONF_BATTERY_POWER], bool(d.get(CONF_BATTERY_INVERT)), float(d[CONF_MAX_CHARGE]))
                   if d.get(CONF_BATTERY_POWER) and d.get(CONF_MAX_CHARGE)
                   and sy.charge_curtails(systems, sid, household) else None)
        margin = float(DEFAULT_FULL_MARGIN if d.get(CONF_FULL_MARGIN) is None else d[CONF_FULL_MARGIN])
        bid = systems[sid].battery or ""
        levels = tuple((float(t), float(w) - margin) for t, w in (limit_log or {}).get(bid, ()))
        store = Store(d[CONF_SOC_SENSOR], float(max_soc.get(bid, d.get(CONF_MAX_SOC) or 100)) - margin, charger,
                      levels)
        for a in arrays:
            if a in systems[sid].arrays:
                own[a] = (store, sid)
            else:
                others.setdefault(a, []).append(store)
    out: dict[str, Reach] = {}
    for a in set(own) | set(others):
        if a not in own:
            out[a] = Reach((), tuple(dict.fromkeys(others[a])))
            continue
        store, sid = own[a]
        rest = tuple(s for s in dict.fromkeys(others.get(a, ())) if s != store)
        parts = [ceilings.get(x) for x in systems[sid].arrays]
        ceiling = sum(p for p in parts if p is not None) if parts and None not in parts else None
        limit = next((w for p, _, w, _ in sy.ceiling_groups(systems, sid) if p is None), None)
        out[a] = Reach((store,), rest,
                       own_charge=store.charger is None or ceiling is None or ceiling > store.charger.max_w,
                       overflow=bool(limit) and (ceiling is None or ceiling > float(limit)))
    return out


def _caps(systems: Mapping[str, sy.System], arrays: Iterable[str]) -> tuple[Cap, ...]:
    """The output limits and fixed powers that are fixed caps: no battery in the system or its subsystems
    (systems.ceiling_groups). A limit per phase holds for each phase's subsystems, fixed where none of them has a
    battery; a three-phase one counts with a third of its arrays."""
    known = set(arrays)
    out = []
    for s in sorted(systems.values(), key=lambda s: s.id):
        for phase, tree, limit, shares in sy.ceiling_groups(systems, s.id):
            if any(x.battery for x in tree):
                continue
            members = [(a, shares.get(x.id, 1.0)) for x in tree for a in x.arrays if a in known]
            if members:
                parts = tuple(k for _, k in members) if shares else ()
                out.append(Cap(s.id, tuple(a for a, _ in members), limit, phase, parts))
    return tuple(out)


def _outlets(systems: Mapping[str, sy.System], arrays: Iterable[str],
             batteries: Mapping[str, Mapping[str, Any]]) -> tuple[Outlet, ...]:
    """The output limits with a battery in the system or its subsystems (the others are fixed, _caps), where every
    such battery has a power sensor: without one the output is not known. Per phase as _caps: a three-phase
    subsystem's PV and charge count with a third."""
    known = set(arrays)
    out = []
    for s in sorted(systems.values(), key=lambda s: s.id):
        for phase, tree, limit, shares in sy.ceiling_groups(systems, s.id):
            found = [(x, batteries.get(x.battery) or {}) for x in tree if x.battery]
            if not found or not all(d.get(CONF_BATTERY_POWER) for _, d in found):
                continue
            members = tuple(a for x in tree for a in x.arrays if a in known)
            if members:
                meters = tuple(Meter(d[CONF_BATTERY_POWER], bool(d.get(CONF_BATTERY_INVERT))) for _, d in found)
                parts = {a: shares[x.id] for x in tree if x.id in shares for a in x.arrays if a in known}
                parts.update({d[CONF_BATTERY_POWER]: shares[x.id] for x, d in found if x.id in shares})
                out.append(Outlet(s.id, members, limit, meters, phase, parts))
    return tuple(out)


def build(arrays: Mapping[str, Iterable[str]], limits: Mapping[str, float] | None = None,
          systems: Mapping[str, sy.System] | None = None, batteries: Mapping[str, Mapping[str, Any]] | None = None,
          feed_in_mode: str = "free", max_soc: Mapping[str, float] | None = None,
          export_limit: tuple[Iterable[str], float] | None = None, grid: bool = False,
          limit_log: Mapping[str, Sequence[Sequence[float]]] | None = None) -> Installation:
    """The installation from the configuration: arrays (id -> sensors), limits (sensor -> W), the systems and the
    battery subentries' data; feed_in_mode: the household's feed-in rule; max_soc: battery id -> current upper
    limit in % where an entity sets it; export_limit: the arrays under the household's feed-in limit and the limit
    in W; grid: whether the household's grid power is measured; limit_log: battery id -> the recorded changes of
    an upper limit that comes from an entity (log_limit)."""
    limits = limits or {}
    inputs = {}
    for array, sensors in arrays.items():
        for s in sensors:
            w = limits.get(s)
            inputs[s] = Input(s, array, float(w) if w is not None and w > 0 else None)
    systems = systems or {}
    ceilings: dict[str, float | None] = {}
    for array in arrays:
        group = [i.limit_w for i in inputs.values() if i.array == array]
        ceilings[array] = sum(w for w in group if w is not None) if group and None not in group else None
    household = {CONF_FEED_IN_MODE: feed_in_mode}
    reach = _reach(systems, batteries or {}, max_soc or {}, ceilings, household, limit_log)
    outlets = _outlets(systems, arrays, batteries or {})
    limit_w = float(export_limit[1]) if export_limit and export_limit[1] > 0 else None
    return Installation(inputs, reach, _caps(systems, arrays), _held(systems, export_limit, household), outlets,
                        _after(systems, household, reach, outlets, grid, limit_w))


def _after(systems: Mapping[str, sy.System], household: Mapping[str, Any], reach: Mapping[str, Reach],
           outlets: tuple[Outlet, ...], grid: bool, limit_w: float | None) -> dict[str, float | None]:
    """Installation.after for the arrays a battery takes PV from: what the PV met once the batteries were full
    (systems.after_full). An output limit with a battery below it needs its Outlet (every battery's power sensor);
    zero export and the feed-in limit need the grid sensor. Without them the array is left unnamed."""
    out: dict[str, float | None] = {}
    for sid, s in systems.items():
        mode, held = sy.after_full(household, systems, sid)
        for a in s.arrays:
            if a not in reach or set(held) - {o.system for o in outlets if a in o.arrays}:
                continue
            if mode == "free":
                out[a] = None
            elif grid and mode == "none":
                out[a] = HELD_IMPORT_W
            elif grid and limit_w:
                out[a] = limit_threshold(limit_w)
    return out


def _held(systems: Mapping[str, sy.System], export_limit: tuple[Iterable[str], float] | None,
          household: Mapping[str, Any] | None = None) -> dict[str, float]:
    """Array -> the grid threshold of Installation.held; where both apply the higher, which marks more hours."""
    out = {a: HELD_IMPORT_W for a in sy.held_back_arrays(systems, household)}
    if export_limit and export_limit[1] > 0:
        below = limit_threshold(float(export_limit[1]))
        for a in export_limit[0]:
            out[a] = max(out.get(a, below), below)
    return out


def log_limit(log: Sequence[Sequence[float]], t: float, value: float, oldest: float) -> list[list[float]]:
    """A battery's recorded upper limit (time, %) with the value read at t: a new entry only where it changed.
    Entries before oldest go, except the last of them, which still holds at oldest."""
    out = [[float(a), float(b)] for a, b in log]
    if not out or out[-1][1] != value:
        out.append([float(t), float(value)])
    keep = next((i for i, (a, _) in enumerate(out) if a > oldest), len(out))
    return out[max(keep - 1, 0):]
