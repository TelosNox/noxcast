"""Learning and forecasting for one PV array (pure Python, no Home Assistant imports).

Model:  P = peak_w · efficiency₂₅ · f_temp · (beam_poa · T(sun) · D(sun) + diffuse_poa(S) + R(sun) · DNI) / 1000

- efficiency₂₅: system efficiency at 25 °C cell temperature, learned from hours with strong
  expected output.
- f_temp = 1 + temp_coeff · (T_cell − 25 °C), T_cell = T_air + heating · POA / 1000 W/m².
  The temperature coefficient comes from the datasheet. Without it, it is learned from the upper
  envelope of actual/expected per cell-temperature bin, only from satellite-confirmed clear hours,
  shrunk towards a typical value and rejected when implausible; otherwise the typical value is used.
  The heating at 1000 W/m² depends on the mounting (free behind about 30 K, close to a roof
  clearly more) and is configured per array; hourly data do not separate it reliably from
  seasonal effects.
- T: beam transmission (1 = unshaded) per sun-position cell, learned from hours where direct
  light is geometrically possible. The 90th percentile per cell represents clear conditions;
  clouds and occasional curtailment fall below it. Optionally, satellite irradiance pre-selects
  clear hours. The map holds shade only: per azimuth it rises with elevation to a free band and may
  fall again (overhang); values from 0.9 count as free, 0.7-0.9 only next to a clear core.
- Facade: a row of buildings opposite the array, as one straight edge: its height seen at right
  angles to the row (an angle) and the row's direction; towards the sides the row is further away,
  tan(edge) = tan(height angle) · cos(azimuth − row direction). Fitted to clear hours, kept only if
  it clearly explains the shade in its sector, and drawn on along the row as long as the data do
  not contradict it. Learned cells stay as they are; the facade fills the cells without a learned
  value, sun positions a few clear winter days cannot reach.
- D: direction factor (may exceed 1) on coarse bins, the median of what remains at unshaded
  positions on clear hours: geometry and model errors that are not shade.
  Efficiency, D, R and the clear-hour refinement of T use only steady hours when the power
  sensors' hourly minimum and maximum are known: a satellite pixel can call an hour clear while
  clouds pass over the installation, and such hours (cloud-edge peaks cut at the inverter limit,
  restarts, dropouts) only add noise. With several sensors per array one steady sensor is enough
  (a cloud reaches all of them, a shadow edge not), and sensors far apart mark a partial shadow.
  With a single sensor nothing tells the two apart: there T also takes unsteady hours, very clear
  ones and not at low sun, in the cells where steady ones are missing (fill_edges).
  On steady clear hours T is finally fitted so that the forecast, integrated over the sub-steps
  of each hour, meets the hourly means: an edge crossed within the hour is then placed by the
  shifting sun path over many days instead of being smeared over the hour.
- R: reflected light per coarse sun-position bin, relative to the direct normal irradiance: sunlit
  walls or roofs in front of the module. It does not depend on how the sun meets the module, so
  it is learned where the module itself gets little direct light; elsewhere it cannot be told
  apart from D. Only additive, never negative.
  D and R are learned against the measured irradiance split as in the forecast.
- Several orientations in one array (modules facing different ways on the same power sensors):
  beam_poa and diffuse_poa are the peak-weighted sums over the planes, each plane clipped at zero
  on its own; T, D, R and S stay per array (see array_irradiance and docs/concept.md).
- S: sky view, the share of the isotropic sky diffuse the plane sees (houses opposite, an overhang
  above). Learned from overcast hours, which carry almost only diffuse light; the other parameters
  are learned again with it, since clear hours contain diffuse light too.

Everything is written for periods of an hour, the resolution of long-term statistics and of the weather. Learning
and forecasting also take another period length (seconds): a sample is then the mean of such a period, and a
minimum number of hours stays the same observed time (see _periods).
"""
from __future__ import annotations

import bisect
import contextlib
import functools
import math
import threading
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta

from .solar import (
    Site, SunPosition, clearsky_simplified_solis, erbs, extra_radiation, plane_of_array, sun_position,
)

from .const import Series

AZ_STEP = 10.0
EL_STEP = 5.0
HOUR = 3600.0                    # seconds, the default period
THUNDER = 95                     # WMO weather codes from here on: thunderstorm
SUBSTEPS = 6                     # 10-minute sub-steps per hour
MIN_BEAM_W = 60.0                # expected beam power (W) needed to observe shading
MIN_CELL_SAMPLES = 4
RECENT_DAYS = 60                 # window for change detection per cell
CELL_INFO_MOVED = 0.005          # a later step that moves a cell by more names that step as its origin (cell_info)
CHANGE_THRESHOLD = 0.25
DEFAULT_EFFICIENCY = 0.9
EFFICIENCY_PLAUSIBLE = (0.5, 1.2)  # outside: peak power or sensor unit wrong, or (with a limit) too few hours show it
HALF_LIFE_DAYS = 365.0

TEMP_REF = 25.0
HEATING_K = 30.0                 # cell heating in K at 1000 W/m² on the plane, free behind (default)
DEFAULT_TEMP_COEFF = -0.0035     # per K, typical crystalline module
TEMP_COEFF_PLAUSIBLE = (-0.005, -0.002)   # learned values outside are rejected
TEMP_BIN_K = 5.0
TEMP_MIN_BIN_SAMPLES = 15
TEMP_FULL_TRUST_BINS = 8         # bins needed to trust the learned coefficient completely
FALLBACK_AIR_TEMP = 15.0         # when a forecast has no temperature
CLEAR_KT = 0.8                   # satellite clearness index for a clear hour
MIN_CLEAR_COVERAGE = 0.3         # use the satellite filter only if it covers this share of samples
MIN_CLEAR_HOURS = 50             # clear hours the satellite filter needs; fewer: all hours, 95th percentile
MIN_UNSHADED_HOURS = 20          # clear hours at unshaded positions needed for the efficiency median
FREE_TRANSMISSION = 0.95         # a learned cell at least this bright counts as unshaded
STEADY_BAND = 0.15               # steady hour: a sensor's minimum and maximum within ±15 % of its mean
SPLIT_RATIO = 0.6                # sensors of one array this far apart (relative to their peaks): a shadow on part of it
SPLIT_MIN_SHARE = 0.05           # ... above this share of the sensor's peak (low light is noise)
MIN_STEADY_HOURS = 30            # steady clear hours needed to learn efficiency, D and R from them alone
# Unsteady hours for the shading map of an array with one sensor (fill_edges). Below this elevation the sun's own rise
# and fall make nearly every hour unsteady, edge or not, and broken cloud passes for clear, so it would read as shade.
EDGE_MIN_EL = 20.0
EDGE_KT = 0.9                    # clearer than CLEAR_KT: no steady power vouches for these hours
EDGE_RECENT = 6                  # and more of them than steady ones must show a change (tree cut, new obstacle)
SHADE_CORE = 0.7                 # below: shade (temperature, haze and model errors do not reach this far)
SHADE_FREE = 0.9                 # from here: free (dead band for temperature, haze and model errors)
SHADE_NEAR_CELLS = 2             # 0.7-0.9 is shade only with a core within this many cells
SHADE_FIT_PRIOR = 0.01           # shading fit: pull towards the per-cell estimate, relative to a typical cell's weight
SHADE_FIT_BEAM_SHARE = 0.7       # ... hours whose expected light is mostly direct (else diffuse-model errors enter)
SHADE_FIT_SWEEPS = 400
SHADE_PROOF_MARGIN = 0.05        # a clear period proves direct light down to this share of its clear-sky direct light
                                 #   below the measured (model errors)
SHADE_PROOF_PERIODS = 2          # clear periods that must prove a cell's bound
SHADE_PROOF_OWN = 0.5           # a period with this share of its path in the sun's cell proves it also dark
SHADE_PROOF_SHARE = 0.25         # ... and at least this share of its periods (cloud enhancement in an hour that the
                                 #   satellite calls clear makes single periods too bright)
# how sure a learned shading cell is (certainty): its own hours and how far they scatter
SURE_HOURS, FAIR_HOURS = 12, 6          # clear hours behind a cell's median
SURE_SPREAD, FAIR_SPREAD = 0.10, 0.24   # P75 − P25 of their transmission (±0.05, ±0.12)
SURE_ALL_HOURS, FAIR_ALL_HOURS = 30, 12  # all hours behind a P90: clouds scatter them, so count, not spread
DIRECTION_AZ_STEP = 20.0         # coarse bins of the direction factor
DIRECTION_EL_STEP = 15.0
DIRECTION_MIN_SAMPLES = 8
DIRECTION_LIMITS = (0.8, 1.2)
REFLECTION_MAX_BEAM_SHARE = 0.3  # learn reflection only where beam on the plane is below this share of DNI
REFLECTION_MIN_DNI = 100.0       # W/m²
REFLECTION_LIMIT = 0.3           # W/m² on the plane per W/m² DNI
OVERCAST_KT = 0.4                # satellite clearness below this: almost only diffuse light
SKY_VIEW_MIN_CLEARSKY = 100.0    # W/m² clear-sky GHI, so that overcast hours carry a usable signal
SKY_VIEW_MIN_HOURS = 30
SKY_VIEW_LIMITS = (0.2, 1.0)
SKY_VIEW_ITERATIONS = 4
FACADE_WIDTH = 8.0               # soft facade edge (°): the sun's bright aureole and an uneven roofline
FACADE_MAX_ANGLE = 85.0          # the row is drawn on at most this far from its direction
FACADE_MIN_GAIN = 0.2            # the facade must remove this share of the error in its sector against no shade
FACADE_MIN_SPAN = 30.0           # ... over at least this many degrees of azimuth
FACADE_MAX_EL = FACADE_WIDTH / 2 + 40.0   # sun positions above can not be behind a facade


@dataclass(frozen=True)
class Plane:
    """A further module orientation within one array (modules whose power is measured together)."""
    tilt: float
    azimuth: float
    peak_w: float


@dataclass(frozen=True)
class ArrayGeometry:
    tilt: float                  # main plane
    azimuth: float
    peak_w: float                # the whole array, all planes together
    heating: float = HEATING_K   # cell heating in K at 1000 W/m², depends on the mounting
    extra: tuple[Plane, ...] = ()  # further orientations; the main plane has peak_w minus their peak

    @property
    def planes(self) -> tuple[tuple[float, float, float], ...]:
        """(tilt, azimuth, share of peak_w) per plane, the main plane first."""
        if not self.extra:
            return ((self.tilt, self.azimuth, 1.0),)
        rest = sum(p.peak_w for p in self.extra)
        return ((self.tilt, self.azimuth, (self.peak_w - rest) / self.peak_w),
                *((p.tilt, p.azimuth, p.peak_w / self.peak_w) for p in self.extra))

    def describe(self) -> list[dict]:
        """Every plane with tilt, azimuth and peak power, the main plane first (panel, diagnostics)."""
        main = self.peak_w - sum(p.peak_w for p in self.extra)
        return [{"tilt": self.tilt, "azimuth": self.azimuth, "peak_w": main},
                *({"tilt": p.tilt, "azimuth": p.azimuth, "peak_w": p.peak_w} for p in self.extra)]


@dataclass(frozen=True)
class WeatherHour:
    start: float                 # UNIX seconds, start of the hour
    ghi: float                   # mean global horizontal irradiance over the hour, W/m²
    dni: float | None = None     # optional; split from GHI (Erbs) when missing
    dhi: float | None = None
    temp: float | None = None    # air temperature °C
    # archived for evaluating sources, not used by the model:
    cloud: float | None = None   # total cloud cover %, middle of the hour
    sun: float | None = None     # sunshine share of the hour, 0-1
    wind: float | None = None    # wind speed m/s (10 m), middle of the hour
    wind_dir: float | None = None  # wind direction ° (from), middle of the hour
    # for the weather entity only:
    precip: float | None = None  # precipitation in the hour, mm
    code: int | None = None      # WMO weather code of the hour (thunderstorm and fog cannot be averaged)
    humidity: float | None = None  # relative humidity %, middle of the hour
    # for snow on the modules (snow_cover):
    snow: float | None = None    # snowfall in the hour, cm
    # for the closed low cloud deck (lowcloud.py; after snow: stored weather rows are positional):
    low: float | None = None     # low cloud cover %, middle of the hour
    # for snow on the modules (snow_cover): snow depth on the ground, m, middle of the hour
    depth: float | None = None
    # (GHI, DNI, DHI) of the weather source where the irradiance was lowered under a closed low cloud deck
    # (lowcloud.capped); None: ghi, dni and dhi are the source's own
    reported: tuple[float, float | None, float | None] | None = None


# format of LearnedArray in the store: raise when a field changes meaning. Learned state is only a cache of the
# history, so a state of another version is dropped and relearned at startup instead of being migrated.
LEARNED_VERSION = 2


@dataclass
class LearnedArray:
    efficiency: float = DEFAULT_EFFICIENCY                     # at 25 °C cell temperature
    temp_coeff: float = DEFAULT_TEMP_COEFF                     # per K
    temp_learned: bool = False
    temp_source: str = "default"                               # datasheet | learned | default | none
    cells: dict[str, float] = field(default_factory=dict)      # "az_idx,el_idx" -> transmission
    direction: dict[str, float] = field(default_factory=dict)  # coarse "az_idx,el_idx" -> beam factor (non-shade)
    sky_view: float = 1.0                                      # share of the isotropic sky diffuse seen
    sky_view_learned: bool | None = False                      # False: too few overcast hours, 1.0 is an assumption;
                                                               # None: stored before the flag existed
    reflection: dict[str, float] = field(default_factory=dict) # coarse "az_idx,el_idx" -> plane W/m² per W/m² DNI
    coverage: float = 0.0                                      # share of reachable cells learned
    samples: int = 0
    clear_filter: bool = False                                 # satellite pre-filter was applied
    # what the satellite filter had to go by, for the panel: hours with a satellite value and enough sun, and the clear ones among
    # them; None: learned without satellite values, or stored before the counts existed
    satellite_hours: int | None = None
    clear_hours: int | None = None
    steady_filter: bool = False                                # only steady hours for efficiency, D and R
    agreement: float | None = None                             # correlation satellite vs. installation
    first_sample: float | None = None
    learned_at: float | None = None
    # explanations for the panel, not used by the forecast (arraycheck.py)
    months: list[dict] = field(default_factory=list)           # clear-sky balance per month
    efficiency_months: dict[str, list] = field(default_factory=dict)   # "YYYY-MM" -> [efficiency, hours]
    geometry_check: dict | None = None                         # best fitting tilt / azimuth
    efficiency_directions: dict[str, list] = field(default_factory=dict)   # sun sector "E", "SE", ... -> [efficiency, hours]
    max_power_w: float | None = None                           # highest hourly mean power learned from
    max_power_t: float | None = None                           # ... and its hour start
    hints: list[str] = field(default_factory=list)             # implausible values worth checking, see arraycheck.hints
    # a row of buildings opposite: {"direction", "height", "start", "end", "gain"}, see learn_facade
    facade: dict | None = None
    # cells whose hours were mostly at a power limit: shade there is hidden down to the limit, so the cell holds
    # the physics default (no shade, 1.0) instead of a learned value
    limit_cells: list[str] = field(default_factory=list)
    # per learned cell, for the panel only: [hours, origin, spread]. hours: the hours its value rests on; origin:
    # "all" (P90 of all hours), "clear" (median of clear hours), "fit" (moved by the sub-step fit), "shaped" (set by
    # the shape rules), "limit" (hidden by a power limit, held at 1.0), "proof" (raised by clear 5-minute periods,
    # _prove_free); spread: P75 − P25 of its hours' transmission,
    # None where no hours of its own
    cell_info: dict[str, list] = field(default_factory=dict)
    # learned | typical: hours at a power limit hid the efficiency, or the few hours below it gave an implausible one
    efficiency_source: str = "learned"
    # days left out of learning because the array delivered almost nothing (dead_days), as solar days in ISO form
    # (solar_date), oldest first: an outage, snow or a very dark day
    dead_days: list[str] = field(default_factory=list)
    # days with hours left out because snow may have covered the array (snow_hours), the same way
    snow_days: list[str] = field(default_factory=list)
    # how fast snow slides off the array, from the snowfalls it cleared from (learn_snow): {"slide": share of the
    # slant height per hour of sliding weather, "windows": snowfalls, "each": the slide of each}; None or only {"windows"} (fewer than
    # SNOW_LEARN_WINDOWS): not learned, and the forecast assumes SNOW_SLIDE (snow_cover)
    snow: dict | None = None
    # what learning saw (databasis.summary): shares per category and anomalies, for the panel; never read by the
    # forecast. Set by the nightly run, not by learn_array (the hold-out learns many times)
    basis: dict | None = None
    # per device before a system swap (learning.learn_ratios), oldest first: {"until": its last hour's end, "ratio":
    # the newest device's efficiency over its own, "learned": False while too few shared free hours hold it at 1,
    # "hours": [its hours, the newest device's hours] the ratio rests on}. The efficiency above is the newest's.
    segment_ratios: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: dict) -> LearnedArray:
        # unknown rather than the default False, so a learned value stored earlier is not shown as unlearned
        data = {"sky_view_learned": None, **data}
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


# ---------------------------------------------------------------------------- helpers

def mean_weather(series: list[list[WeatherHour]]) -> list[WeatherHour]:
    """Hour by hour mean of several models; wind direction as vector mean.

    The weather code cannot be averaged: a thunderstorm in any model counts, otherwise the first
    model's code is kept (fog); rain and snow follow from the averaged precipitation.
    """
    if len(series) == 1:
        return series[0]
    by_start: dict[float, list[WeatherHour]] = {}
    for hours in series:
        for w in hours:
            by_start.setdefault(w.start, []).append(w)

    def avg(values: list[float | None]) -> float | None:
        v = [x for x in values if x is not None]
        return sum(v) / len(v) if v else None

    out = []
    for start, ws in sorted(by_start.items()):
        split = [w for w in ws if w.dni is not None and w.dhi is not None]
        x = sum(w.wind * math.sin(math.radians(w.wind_dir)) for w in ws if w.wind is not None and w.wind_dir is not None)
        y = sum(w.wind * math.cos(math.radians(w.wind_dir)) for w in ws if w.wind is not None and w.wind_dir is not None)
        out.append(WeatherHour(
            start=start, ghi=avg([w.ghi for w in ws]),
            # the irradiance split only when every model has it, otherwise GHI and split would disagree
            dni=avg([w.dni for w in split]) if len(split) == len(ws) else None,
            dhi=avg([w.dhi for w in split]) if len(split) == len(ws) else None,
            temp=avg([w.temp for w in ws]), cloud=avg([w.cloud for w in ws]), sun=avg([w.sun for w in ws]),
            wind=avg([w.wind for w in ws]), wind_dir=math.degrees(math.atan2(x, y)) % 360 if x or y else None,
            precip=avg([w.precip for w in ws]), humidity=avg([w.humidity for w in ws]), snow=avg([w.snow for w in ws]),
            low=avg([w.low for w in ws]), depth=avg([w.depth for w in ws]),
            code=max((w.code for w in ws if w.code is not None and w.code >= THUNDER), default=ws[0].code)))
    return out


def _substeps(period: float) -> int:
    """Sub-steps of a period: about 10 minutes long, a short period is a single one."""
    return max(1, round(period / HOUR * SUBSTEPS))


_paths: dict[tuple[Site, float, float], tuple[SunPosition, ...]] = {}
_paths_users = 0
_paths_lock = threading.Lock()


@contextlib.contextmanager
def sun_paths_kept() -> Iterator[None]:
    """Keeps the sun paths of hourly and longer periods inside the block, and frees them when no such block is left.

    Learning, its hold-outs and the backtest go over the same hours many times, and the sun position was a third
    of their time. A run goes through its periods in order, so a bounded cache (LRU) smaller than the history would
    drop each path before it is used again; this one holds the whole run, two years of hours about 18 MB.
    Sub-hour periods (5-minute learning) stay uncached: 12 times the paths, a single sun position each.
    """
    global _paths_users
    with _paths_lock:
        _paths_users += 1
    try:
        yield
    finally:
        with _paths_lock:
            _paths_users -= 1
            if not _paths_users:
                _paths.clear()


def sun_path_cache[**P, R](run: Callable[P, R]) -> Callable[P, R]:
    """run with sun_paths_kept()."""
    @functools.wraps(run)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        with sun_paths_kept():
            return run(*args, **kwargs)
    return wrapped


def _sun_path(site: Site, start: float, period: float) -> tuple[SunPosition, ...]:
    """The sun at the middle of each sub-step of a period, also below the horizon."""
    key = (site, start, period)
    path = _paths.get(key)
    if path is None:
        n = _substeps(period)
        path = tuple(sun_position(site, start + (i + 0.5) * period / n) for i in range(n))
        if _paths_users and period >= HOUR:
            _paths[key] = path
    return path


def _periods(hours: float, period: float) -> float:
    """So many hours of observation in periods: a threshold means the same observed time at any period."""
    return hours * HOUR / period


def _cell(azimuth: float, elevation: float) -> tuple[int, int]:
    return int(azimuth // AZ_STEP), int(elevation // EL_STEP)


def _key(az_idx: int, el_idx: int) -> str:
    return f"{az_idx},{el_idx}"


def weighted_quantile(values: list[float], weights: list[float], q: float) -> float:
    pairs = sorted(zip(values, weights))
    total = sum(w for _, w in pairs)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= q * total:
            return v
    return pairs[-1][0]


def _quantile(values: list[float], q: float) -> float:
    return weighted_quantile(values, [1.0] * len(values), q)


def censored_quantile(values: list[float], weights: list[float], floors: list[bool], q: float) -> float | None:
    """Weighted q-quantile when some values are only lower bounds (floors: the period was at a power limit).

    Kaplan-Meier: a lower bound stays in the weight still to be distributed until its value is passed, then its
    weight goes to the measured values above it in proportion. None when the bounds hide the quantile (more
    than 1 - q of the weight is known only as "at least"). Without bounds this is weighted_quantile.
    """
    if not any(floors):
        return weighted_quantile(values, weights, q)
    # a measured value before a bound of the same value: the bound says "at least", so it may be higher
    items = sorted(zip(values, floors, weights), key=lambda x: (x[0], x[1]))
    remaining = sum(weights)
    above = 1.0                                          # share of the distribution above the values passed
    for v, floor, w in items:
        if not floor and remaining > 0:
            above *= 1 - w / remaining
            if 1 - above >= q - 1e-9:
                return v
        remaining -= w
    return None


def _correlation(xs: list[float], ys: list[float]) -> float | None:
    n = len(xs)
    if n < 20:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None


def steady_hours(series: list[tuple[dict[float, float | None], dict[float, float | None],
                                    dict[float, float | None]]]) -> set[float]:
    """Hours with a calm sky over the array: [(mean, min, max) per sensor] -> hour starts.

    From the hourly minimum and maximum of long-term statistics. Passing clouds, a peak cut at the
    inverter limit, a restart or a dropout show as a minimum or maximum far from the mean. With
    several sensors (modules or inputs of one array) an hour counts when at least one of them was
    steady – a cloud reaches all of them, a shadow edge moving over one input does not – or when
    the sensors are far apart relative to their peaks: one part shaded, the other not. Such hours
    are what the shading map needs, and a steady test on the sum would drop them.
    """
    if not series:
        return set()
    present = set.intersection(*({t for t, m in mean.items() if m is not None and m > 0} for mean, _, _ in series))
    hours: set[float] = set()
    for mean, low, high in series:
        hours |= {t for t in present if low.get(t) is not None and high.get(t) is not None
                  and low[t] >= (1 - STEADY_BAND) * mean[t] and high[t] <= (1 + STEADY_BAND) * mean[t]}
    if len(series) > 1:
        peaks = [_quantile([mean[t] for t in present], 0.95) if present else 0.0 for mean, _, _ in series]
        if all(peaks):
            for t in present:
                shares = [mean[t] / peak for (mean, _, _), peak in zip(series, peaks)]
                if max(shares) >= SPLIT_MIN_SHARE and min(shares) < SPLIT_RATIO * max(shares):
                    hours.add(t)
    return hours


def temperature_factor(temp_coeff: float, air_temp: float | None, poa_w: float, heating: float = HEATING_K) -> float:
    """Output factor relative to 25 °C cell temperature; heating: cell heating in K at 1000 W/m²."""
    t_air = FALLBACK_AIR_TEMP if air_temp is None else air_temp
    t_cell = t_air + heating * poa_w / 1000.0
    return max(1.0 + temp_coeff * (t_cell - TEMP_REF), 0.5)


def array_irradiance(geo: ArrayGeometry, sun: SunPosition, dni: float, dhi: float, ghi: float,
                     dni_extra: float = 1367.0, sky_view: float = 1.0) -> tuple[float, float, float]:
    """Effective (beam, diffuse) irradiance on the array's modules in W/m² of its peak power, and the heating.

    With several orientations each plane is computed on its own and the results are weighted by
    the plane's share of the peak power. Each plane clips at zero by itself: a sun behind one
    module gives that module no beam, it does not take any from the others. This is what the
    equivalent plane (normalised sum of module normals) cannot do, see docs/concept.md.

    The heating (K at 1000 W/m²) is that of the mounting for one plane. With several planes each
    module heats with its own irradiance, and since the temperature factor is linear in it, the sum
    over planes of share · f(POA_i) · POA_i equals f(POA) · POA of the weighted mean POA when the
    heating is scaled by Σ share · POA_i² / POA². The planes' shares of the irradiance come from
    the model without shade, direction factor and reflection (learned per array, not per plane).
    """
    if not geo.extra:
        beam, diff = plane_of_array(geo.tilt, geo.azimuth, sun, dni, dhi, ghi, dni_extra, sky_view=sky_view)
        return beam, diff, geo.heating
    beam = diff = square = 0.0
    for tilt, azimuth, share in geo.planes:
        b, d = plane_of_array(tilt, azimuth, sun, dni, dhi, ghi, dni_extra, sky_view=sky_view)
        beam += share * b
        diff += share * d
        square += share * (b + d) ** 2
    poa = beam + diff
    return beam, diff, geo.heating * square / (poa * poa) if poa > 0 else geo.heating


def clearsky_heating(site: Site, geo: ArrayGeometry, start: float, sky_view: float = 1.0, period: float = HOUR) -> float:
    """Heating (K at 1000 W/m²) for the mean clear-sky irradiance of a period, see array_irradiance."""
    if not geo.extra:
        return geo.heating
    acc = _Heating(geo)
    dni_extra = extra_radiation(start + period / 2)
    for sun in _sun_path(site, start, period):
        if sun.elevation <= 0:
            continue
        ghi, dni, dhi = clearsky_simplified_solis(sun.elevation, site.pressure, dni_extra)
        acc.add(*array_irradiance(geo, sun, dni, dhi, ghi, dni_extra, sky_view=sky_view))
    return acc.value


class _Heating:
    """Hourly heating from sub-steps: weighted by the squared irradiance, as its effect on the output."""

    def __init__(self, geo: ArrayGeometry) -> None:
        self.default = geo.heating
        self.planes = bool(geo.extra)                    # one plane: the mounting's heating, unchanged
        self.num = self.den = 0.0

    def add(self, beam: float, diff: float, heating: float) -> None:
        if not self.planes:
            return
        square = (beam + diff) ** 2
        self.num += heating * square
        self.den += square

    @property
    def value(self) -> float:
        return self.num / self.den if self.den > 0 else self.default


def clearsky_hour(site: Site, geo: ArrayGeometry, start: float, sky_view: float = 1.0,
                  period: float = HOUR) -> tuple[float, float, float, float, float]:
    """Means of clear-sky (beam, diffuse) on the plane over a period, mean sun (azimuth, elevation) and GHI.

    The sun position is averaged over the sub-steps where the sun is up, so an hourly mean value
    belongs to the sun path within that hour, not to the hour start.
    """
    beam = diff = ghi_sum = 0.0
    sx = sy = el_sum = 0.0
    up = 0
    pressure = site.pressure
    dni_extra = extra_radiation(start + period / 2)
    for sun in _sun_path(site, start, period):
        if sun.elevation <= 0:
            continue
        ghi, dni, dhi = clearsky_simplified_solis(sun.elevation, pressure, dni_extra)
        b, d, _ = array_irradiance(geo, sun, dni, dhi, ghi, dni_extra, sky_view=sky_view)
        beam += b
        diff += d
        ghi_sum += ghi
        sx += math.sin(math.radians(sun.azimuth))
        sy += math.cos(math.radians(sun.azimuth))
        el_sum += sun.elevation
        up += 1
    if not up:
        return 0.0, 0.0, 0.0, -1.0, 0.0
    az = math.degrees(math.atan2(sx, sy)) % 360.0
    n = _substeps(period)
    return beam / n, diff / n, az, el_sum / up, ghi_sum / n


# ---------------------------------------------------------------------------- learning

# A day on which an array delivered at most this share of its clear-sky energy was off, under snow or too dark for
# the inverter to start: it says nothing about shade or efficiency. On the exported history (one installation,
# 337 days) only such days fell below it; the darkest day with a bright sky and deep winter shade gave 3.7 %.
DEAD_DAY_SHARE = 0.02
# Clear-sky energy a day needs before it can count, in hours at peak power: near the polar night nothing is told.
DEAD_DAY_MIN_CLEAR_H = 0.5


def solar_day(site: Site, t: float) -> int:
    """The day number of a moment by local solar time: a day runs from solar midnight to solar midnight, so its
    daylight never splits, and no time zone is needed."""
    return int((t + site.longitude * 240.0) // 86400)


_EPOCH = date(1970, 1, 1)                 # solar day numbers count from here


def solar_date(day: int) -> str:
    """A solar day number as ISO date, the way the panel names a day. Not the time of its solar noon: that time
    would give the longitude of the site."""
    return (_EPOCH + timedelta(days=day)).isoformat()


def solar_day_of(day: date) -> int:
    """The solar day number of a date from solar_date."""
    return (day - _EPOCH).days


def first_use(power: Series, valid_since: float | None = None) -> float | None:
    """The first period learning uses: the array's first production (before it, it was not installed yet), not
    before valid_since; None while it never produced."""
    producing = [t for t, p in power.items() if p is not None and p > 5]
    return max(min(producing), valid_since or 0) if producing else None


def dead_days(site: Site, geo: ArrayGeometry, power: Series, *, valid_since: float | None = None,
              period: float = HOUR) -> list[int]:
    """Solar days (solar_day) on which the array delivered at most DEAD_DAY_SHARE of its clear-sky energy.

    power: the array's mean power (W) per period. The clear sky is pure physics (default efficiency, no learned
    shade), so a learned model that already took such days for shade cannot hide them. Days before the array first
    produced, or before valid_since, are not counted: they are the time before commissioning, not an outage.
    """
    start = first_use(power, valid_since)
    if start is None:
        return []
    periods = sorted(t for t, p in power.items() if p is not None and t >= start)
    sky = [w for t in periods if (w := clearsky_weather(site, t, period=period)).ghi > 0]
    clear = forecast(site, geo, LearnedArray(), sky, period)
    days: dict[int, list[float]] = {}
    for t in periods:
        row = days.setdefault(solar_day(site, t), [0.0, 0.0])
        row[0] += max(power[t], 0.0)
        row[1] += clear.get(t, 0.0)
    # forecast gives energy per period (Wh), power is a mean (W): compare like with like
    scale = period / HOUR
    minimum = DEAD_DAY_MIN_CLEAR_H * geo.peak_w
    return sorted(d for d, (actual, sky) in days.items()
                  if sky >= minimum and actual * scale <= DEAD_DAY_SHARE * sky)


# Snow on the modules. Nothing here was fitted to data (the installation behind the defaults hardly sees snow); these
# are physical assumptions to be checked on installations with winters, which the panel's list of left-out days serves.
SNOW_START_CM = 1.0              # snowfall of a solar day at the site from which modules may be covered; a dusting
                                 # slides off or melts in the first sun
SNOW_RECOVER_SHARE = 0.5         # an hour at this share of what free modules give under the measured sky: uncovered
SNOW_RECOVER_KT = 0.5            # ... in an hour this clear (satellite clearness), else the share says nothing
SNOW_THAW_KH = 24.0              # degree hours above 0 °C after the last snowfall that melt it off a tilted module
SNOW_MAX_DAYS = 7.0              # longest window; a longer full cover delivers nothing and counts as a dead day
SNOW_THAW_LOOK_H = 24            # after a thaw ended a window: hours in which the first bright one may still show
                                 # the array free, so the snowfall is learned (a thaw often ends it overnight)
SNOW_MAX_AIR_C = 3.0             # snowfall of an hour warmer than this at 2 m reaches the modules as rain or slush:
                                 # a reanalysis books a shower's precipitation as snow at 7-8 °C
# How snow slides off in the forecast (snow_cover): the model of Marion et al. (2013, Solar Energy 97), as in pvlib
# (snow.coverage_nrel) and NREL's SAM. Its start (1 cm of snow in one hour) hardly ever fires where snow falls slowly,
# so the cover starts by SNOW_START_CM per day instead.
SNOW_SLIDE = 0.197               # share of the slant height that slides off per hour of sliding weather, times
                                 # sin(tilt): Marion's value for glass modules, until the array learns its own
SNOW_SLIDE_RANGE = (0.02, 0.4)   # learned slide: slower than this would cover for weeks, faster is a dusting
SNOW_CAN_SLIDE = -80.0           # W/(m²·°C): snow slides once the air is warmer than the light on the module
                                 # divided by this (at 0 °C always, at -5 °C from 400 W/m²)
SNOW_DEPTH_MIN = 0.01            # m of snow on the ground below which the modules are free: forecast snow that does
                                 # not stay covers nothing


def snow_hours(site: Site, geo: ArrayGeometry, power: Series, snowfall: Series | None, air_temp: Series | None,
               satellite_ghi: Series | None = None, valid_since: float | None = None) -> set[float]:
    """Hour starts in which snow may have covered the array (snow_windows)."""
    return snow_windows(site, geo, power, snowfall, air_temp, satellite_ghi, valid_since)[0]


def snow_windows(site: Site, geo: ArrayGeometry, power: Series, snowfall: Series | None, air_temp: Series | None,
                 satellite_ghi: Series | None = None, valid_since: float | None = None
                 ) -> tuple[set[float], list[float]]:
    """The hours snow may have covered and the windows capped at SNOW_MAX_DAYS (snow_scan)."""
    out, capped, _ = snow_scan(site, geo, power, snowfall, air_temp, satellite_ghi, valid_since)
    return out, capped


def snow_scan(site: Site, geo: ArrayGeometry, power: Series, snowfall: Series | None, air_temp: Series | None,
              satellite_ghi: Series | None = None, valid_since: float | None = None
              ) -> tuple[set[float], list[float], list[tuple[float, float]]]:
    """Hour starts in which snow may have covered the array, and the ends of the windows that closed only at
    SNOW_MAX_DAYS although they had a measured hour bright enough to show free modules: the recovery rule had its
    chance and did not fire. The panel points at those, since a rule that never fires on an array (shade, a weak
    inverter) takes a week of hours from learning after every snowfall. A dull week or one without data is no such
    case: the rule could not see anything.

    The hours: left out of learning, since shade and efficiency would
    take the missing light for their own.

    power: mean W per period of any length; it is judged per hour. snowfall: cm per hour at the site
    (reanalysis archive), keyed by hour start; an hour with an air temperature above SNOW_MAX_AIR_C counts as no
    snow (one without a temperature still counts). A window opens with the first hour
    of snow on a solar day with at least SNOW_START_CM and closes with the first of: an hour of the array at
    SNOW_RECOVER_SHARE of free modules (the physics model with the default efficiency, no shade) under a sky of at
    least SNOW_RECOVER_KT, from the satellite or, without one, under the clear sky; SNOW_THAW_KH degree hours above
    0 °C after the last snow; SNOW_MAX_DAYS. Only snow on such a day counts as the last snow: the many traces of a
    reanalysis would otherwise renew the window all winter. Shade the array really has can only delay the end, never hide snow.
    The hour that ends a window is kept; hours before first_use are not counted. Without a snowfall archive nothing
    is left out.

    Third: per window that the array itself ended (an hour of free modules, not thaw or SNOW_MAX_DAYS) the last
    snow and that hour (learn_snow). A window that thaw ended
    counts too if the first bright hour within SNOW_THAW_LOOK_H after it shows free modules, before new snow: thaw
    often ends a window overnight, and an array that rarely has a bright hour (one facing north) would else never
    learn. The hours between the thaw and that hour only judge: snow may have slid off any time after the thaw. Only
    windows whose covered hours all have a satellite value count, since under the clear sky a dull day would read as
    snow.
    """
    start = first_use(power, valid_since)
    if snowfall and air_temp:
        snowfall = {t: cm for t, cm in snowfall.items() if air_temp.get(t, -math.inf) <= SNOW_MAX_AIR_C}
    if not snowfall or start is None:
        return set(), [], []
    daily: dict[int, float] = {}
    for t, cm in snowfall.items():
        if cm:
            daily[solar_day(site, t)] = daily.get(solar_day(site, t), 0.0) + cm
    starts = sorted(t for t, cm in snowfall.items() if cm and daily[solar_day(site, t)] >= SNOW_START_CM)
    if not starts:
        return set(), [], []
    hourly: dict[float, list[float]] = {}
    for t, p in power.items():
        if p is not None:
            hourly.setdefault(t - t % HOUR, []).append(p)
    # the model only for hours a window can reach (each new snow extends it by at most SNOW_MAX_DAYS)
    reach = SNOW_MAX_DAYS * 86400 + SNOW_THAW_LOOK_H * HOUR
    snowy = starts
    begin = max(starts[0], start - start % HOUR)
    hours = [t for t in sorted(hourly) if t >= begin and (k := bisect.bisect_right(snowy, t))
             and t < snowy[k - 1] + reach]
    clear_sky = {t: clearsky_weather(site, t).ghi for t in hours}
    sky = [WeatherHour(t, satellite_ghi[t] if satellite_ghi and t in satellite_ghi else clear_sky[t], None, None,
                       (air_temp or {}).get(t)) for t in hours]
    free = forecast(site, geo, LearnedArray(), sky)

    def judged(t: float) -> tuple[bool, bool]:
        """(bright: free modules could show in hour t, free: the array delivered as free modules)."""
        kt = 1.0
        if satellite_ghi and t in satellite_ghi:
            kt = satellite_ghi[t] / clear_sky[t] if clear_sky[t] > 0 else 0.0
        expected = free.get(t, 0.0)
        bright = kt >= SNOW_RECOVER_KT and expected > 0.05 * geo.peak_w
        return bright, bright and sum(hourly[t]) / len(hourly[t]) >= SNOW_RECOVER_SHARE * expected

    def learnable(covered: list[float]) -> bool:
        return bool(covered) and bool(satellite_ghi) and all(h in satellite_ghi for h in covered)

    out: set[float] = set()
    capped: list[float] = []
    cleared: list[tuple[float, float]] = []
    data_end = max(hourly, default=0.0)
    pending = iter(starts)
    nxt = next(pending, None)
    while nxt is not None:
        t = last_snow = nxt
        warmth = 0.0
        chance = False                           # an hour in which free modules could have shown
        covered: list[float] = []                # daylight hours since the last snow
        while t < last_snow + SNOW_MAX_DAYS * 86400:
            if snowfall.get(t) and daily[solar_day(site, t)] >= SNOW_START_CM:
                last_snow, warmth, covered = t, 0.0, []
            else:
                warmth += max((air_temp or {}).get(t, 0.0), 0.0)
            if t > last_snow and warmth >= SNOW_THAW_KH:
                for u in (t + k * HOUR for k in range(SNOW_THAW_LOOK_H)):
                    if snowfall.get(u) and daily[solar_day(site, u)] >= SNOW_START_CM:
                        break                    # new snow: whatever follows belongs to it
                    if u not in free:
                        continue
                    bright, clear = judged(u)
                    if bright:
                        if clear and learnable(covered):
                            cleared.append((last_snow, u))
                        break
                break
            if t in free:
                bright, clear = judged(t)
                if clear:
                    if learnable(covered):
                        cleared.append((last_snow, t))
                    break
                chance = chance or bright
                if free.get(t, 0.0) > 0:
                    out.add(t)
                    covered.append(t)
            t += HOUR
        else:
            if chance and t - HOUR <= data_end:  # a window the history ends in is unfinished, not capped
                capped.append(t)
        while nxt is not None and nxt <= t:
            nxt = next(pending, None)
    return out, capped, cleared


SNOW_LEARN_WINDOWS = 2           # snowfalls the array cleared from before the forecast uses its own slide


def _slides(temp: float | None, poa: float) -> bool:
    """Whether snow slides in an hour of this air temperature and light on the module (W/m², SNOW_CAN_SLIDE); an
    hour without a temperature slides, so a missing value cannot keep snow on the modules."""
    return temp is None or temp > poa / SNOW_CAN_SLIDE


def learn_snow(site: Site, geo: ArrayGeometry, learned: LearnedArray, cleared: list[tuple[float, float]],
               satellite_ghi: Series | None, air_temp: Series | None) -> dict | None:
    """How fast snow slides off the array, from the snowfalls it cleared from (snow_scan: last snow, first free
    hour). Per snowfall the slide that brings the cover from full to SNOW_RECOVER_SHARE (the share at which
    snow_scan sees the array free) in the hours of sliding weather between them, with the light on the module from
    the learned model under the satellite's sky, within SNOW_SLIDE_RANGE. Their median weighted by what the learned
    model gives in each window: snowfalls differ (wet snow at a few degrees slides off within hours, snow after a
    week of frost needs a thaw), and the one that held back most energy matters most for the forecast. The first
    free hour is the first bright one, so snow may have slid off earlier: the slide errs to the slow side.
    None with no snowfall; only {"windows": n} with fewer than SNOW_LEARN_WINDOWS, so the panel can say how far
    learning got (snow_cover then uses SNOW_SLIDE)."""
    tilt = math.sin(math.radians(geo.tilt))
    if not cleared or tilt <= 0 or geo.peak_w <= 0:
        return None
    lo, hi = SNOW_SLIDE_RANGE
    slides, weights = [], []
    for last, free in cleared:
        # the free hour too: snow_cover lets an hour slide before its share counts
        span = [last + k * HOUR for k in range(1, int((free - last) // HOUR) + 1)]
        sky = [WeatherHour(t, max((satellite_ghi or {}).get(t, 0.0), 0.0), temp=(air_temp or {}).get(t)) for t in span]
        fc = forecast(site, geo, learned, sky)
        n = sum(_slides((air_temp or {}).get(t), fc.get(t, 0.0) / geo.peak_w * 1000) for t in span)
        slides.append(min(max((1 - SNOW_RECOVER_SHARE) / (n * tilt), lo), hi) if n else hi)
        weights.append(sum(fc.values()) + 1.0)  # + 1 Wh: windows in the dark still count, alike
    if len(slides) < SNOW_LEARN_WINDOWS:
        return {"windows": len(slides)}
    return {"slide": round(weighted_quantile(slides, weights, 0.5), 3), "windows": len(slides),
            "each": [round(s, 3) for s in slides]}


def snow_starts(site: Site, weather: list[WeatherHour]) -> set[float]:
    """Hour starts of the weather whose snow may cover modules (snow_cover's rule): snow at up to SNOW_MAX_AIR_C on a
    solar day with at least SNOW_START_CM of such snow."""
    falls = {w.start: w.snow for w in weather if w.snow and (w.temp is None or w.temp <= SNOW_MAX_AIR_C)}
    daily: dict[int, float] = {}
    for t, cm in falls.items():
        daily[solar_day(site, t)] = daily.get(solar_day(site, t), 0.0) + cm
    return {t for t in falls if daily[solar_day(site, t)] >= SNOW_START_CM}


def snow_cover(site: Site, geo: ArrayGeometry, learned: LearnedArray, weather: list[WeatherHour], fc: Series
               ) -> dict[float, float]:
    """Per hour start with a forecast under snow the share of it the array delivers (below 1 only).

    Marion's model: a solar day with at least SNOW_START_CM of snow in hours up to SNOW_MAX_AIR_C covers the modules
    fully from each such hour; in every later hour of sliding weather (_slides, with the light on the module from
    fc) the cover shrinks by the slide times sin(tilt), the array's learned one or SNOW_SLIDE. SNOW_THAW_KH degree
    hours above 0 °C after the last snow melt what is left (Marion has no melting: a flat module would else stay
    covered through any thaw). Where the weather has a snow depth below SNOW_DEPTH_MIN, nothing lies. The array
    delivers the free share, 1 − cover."""
    starts = snow_starts(site, weather)
    if not starts:
        return {}
    step = ((learned.snow or {}).get("slide") or SNOW_SLIDE) * math.sin(math.radians(geo.tilt))
    out: dict[float, float] = {}
    cover, warmth = 0.0, 0.0
    for w in sorted(weather, key=lambda w: w.start):
        f = fc.get(w.start, 0.0)
        if w.start in starts:
            cover, warmth = 1.0, 0.0
        elif cover:
            warmth += max(w.temp or 0.0, 0.0)
            if warmth >= SNOW_THAW_KH:
                cover = 0.0
            elif _slides(w.temp, f / geo.peak_w * 1000 if geo.peak_w > 0 else 0.0):
                cover = max(cover - step, 0.0)
        if w.depth is not None and w.depth < SNOW_DEPTH_MIN:
            cover = 0.0
        if cover and f > 0:
            out[w.start] = round(1.0 - cover, 3)
    return out


@dataclass(frozen=True)
class Proofs:
    """Short periods whose measured light proves the shading map too dark where it is (_prove_free)."""

    samples: list[tuple[float, float]]   # (period start, mean power W), usable as the hourly samples are
    satellite_ghi: Series                # W/m² per period; periods without one prove nothing
    air_temp: Series | None
    period: float


def _proof_rows(site: Site, geo: ArrayGeometry, proofs: Proofs, sky_view: float, now: float) -> list[tuple]:
    """The clear periods of proofs as rows like _learn's: (t, p, beam, diff, az, el, weight, age, kt, temp, heating,
    floor).

    The satellite has one clearness per hour, so a period of a clear hour may still lie under a broken cloud, whose
    diffuse light is more than the clear sky's. diff is the clear-sky diffuse light plus, below clearness 1, the
    missing share of the clear-sky light on the plane, as if all light the clouds took from the beam came back
    diffuse: on the hour's average the direct light a proof subtracts it from is then not too high (a single period
    under a bright cloud edge may still be; SHADE_PROOF_SHARE is for those). At clearness 1 nothing changes."""
    rows = []
    for t, p in proofs.samples:
        ghi = proofs.satellite_ghi.get(t)
        if ghi is None:
            continue
        beam, diff, az, el, cs_ghi = clearsky_hour(site, geo, t, sky_view, proofs.period)
        if el <= 0 or cs_ghi <= 50 or ghi / cs_ghi < CLEAR_KT:
            continue
        temp = proofs.air_temp.get(t) if proofs.air_temp else None
        heating = clearsky_heating(site, geo, t, sky_view, proofs.period) if temp is not None else geo.heating
        cloud = max(1.0 - ghi / cs_ghi, 0.0) * (beam + diff)
        rows.append((t, p, beam, diff + cloud, az, el, 1.0, max(now - t, 0) / 86400.0, ghi / cs_ghi, temp,
                     heating, False))
    return rows


def usable_samples(power: Series, *, exclusions: list[tuple[float, float]] = (), valid_since: float | None = None,
                   full: Collection[float] = frozenset()) -> list[tuple[float, float]]:
    """Filter hourly mean power (W) for learning: commissioning, validity, curtailment, exclusions.

    full: hour starts in which no battery that takes the array's PV took more and one was full
    (installation.battery_hours).
    """
    reasons = sample_reasons(power, exclusions=exclusions, valid_since=valid_since,
                             left={"full": full} if full else {})
    return [(t, power[t]) for t, why in reasons.items() if not why]


def sample_reasons(power: Series, *, exclusions: list[tuple[float, float]] = (), valid_since: float | None = None,
                   left: dict[str, Collection[float]] | None = None) -> dict[float, tuple[str, ...]]:
    """Per period with a value, oldest first: every reason learning leaves it out for; empty = used.

    The one rule behind usable_samples, so that what the data basis shows (databasis.py) is what learning did.
    left: further reasons by name, each with the hour starts it covers (a full battery, snow, a day without output).
    """
    start = first_use(power, valid_since)
    out = {}
    for t, p in sorted(power.items()):
        if p is None:
            continue
        why = []
        if start is None or t < start:
            why.append("before_use")
        if p < 0:
            why.append("negative")
        hour = t - t % HOUR
        why += [name for name, hours in (left or {}).items() if hour in hours]
        if any(a <= t < b for a, b in exclusions):
            why.append("excluded")
        out[t] = tuple(why)
    return out


def _learn_temp_coeff(rows: list[tuple], period: float = HOUR) -> tuple[float, bool]:
    """(cell temperature, ratio, _[, floor]) rows -> temperature coefficient from the upper envelope per bin.

    A row with floor True is a lower bound (an hour at a power limit). A bin whose envelope the bounds hide is
    left out: hot clear bins are the ones a limit cuts, and counting their plateau would bend the slope.
    """
    bins: dict[int, list[tuple[float, bool]]] = {}
    for t_cell, ratio, _, *floor in rows:
        bins.setdefault(int(t_cell // TEMP_BIN_K), []).append((ratio, bool(floor and floor[0])))
    env = [((b + 0.5) * TEMP_BIN_K, q) for b, v in sorted(bins.items())
           if len(v) >= _periods(TEMP_MIN_BIN_SAMPLES, period)
           and (q := censored_quantile([r for r, _ in v], [1.0] * len(v), [f for _, f in v], 0.9)) is not None]
    if len(env) < 4 or env[-1][0] - env[0][0] < 15:
        return DEFAULT_TEMP_COEFF, False
    xs, ys = [x for x, _ in env], [y for _, y in env]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    coeff = slope / max(ys)
    trust = min(1.0, len(env) / TEMP_FULL_TRUST_BINS)
    coeff = trust * coeff + (1 - trust) * DEFAULT_TEMP_COEFF
    if not TEMP_COEFF_PLAUSIBLE[0] <= coeff <= TEMP_COEFF_PLAUSIBLE[1]:
        return DEFAULT_TEMP_COEFF, False                 # irradiance-dependent model errors, not temperature
    return coeff, True


def learn(site: Site, geo: ArrayGeometry, samples: list[tuple[float, float]], now: float, *,
          air_temp: Series | None = None, satellite_ghi: Series | None = None,
          datasheet_temp_coeff: float | None = None, half_life_days: float = HALF_LIFE_DAYS,
          steady: set[float] | None = None, period: float = HOUR, floors: set[float] | None = None,
          limit_w: float | None = None, proofs: Proofs | None = None, fill_edges: bool = False) -> LearnedArray:
    """Learn efficiency, temperature coefficient, shading map and sky view from (period start, mean power W) samples.

    air_temp: air temperature (°C) at the middle of each period.
    satellite_ghi: measured mean GHI (W/m²) per period used to pre-select clear periods (optional).
    datasheet_temp_coeff: Pmax temperature coefficient per K; used as fixed value instead of learning it.
      Learning over cell-temperature bins also picks up irradiance-dependent model errors, so a known
      datasheet value is more robust.
    steady: hour starts in which the power stayed steady (see steady_hours); efficiency, direction
      factor and reflection then use only those of the clear hours.
    period: length of a sample in seconds; air_temp, satellite_ghi and steady use the same period starts.
    floors: period starts in which the array was at a fixed power limit. Their power is a lower bound ("at least
      this much"): quantiles treat it as such (censored_quantile), fits only where the model falls short of it.
      Leaving such periods out would select the hours on their measured value; keeping them as measured would
      take the plateau for the sun.
    limit_w: the array's fixed limit (W) when every sensor has one. Hours count as strong for the efficiency from
      40 % of the expected output's maximum or of the limit, whichever is lower: above the limit every hour is a
      lower bound, so with a strong limit the efficiency is identifiable only from the hours below it.
    proofs: short clear periods whose measured light raises shading cells darker than it allows (_prove_free).
    fill_edges: the array has a single power sensor, so steady misses its shadow edges: cells with too few steady
      hours take the unsteady ones too (EDGE_MIN_EL, EDGE_KT).

    The sky view needs satellite irradiance. It and the other parameters depend on each other, so
    they are learned alternately until the sky view settles.
    """
    floors = floors or set()
    args = dict(air_temp=air_temp, satellite_ghi=satellite_ghi, datasheet_temp_coeff=datasheet_temp_coeff,
                half_life_days=half_life_days, steady=steady, period=period, floors=floors, limit_w=limit_w,
                proofs=proofs, fill_edges=fill_edges)
    learned = _learn(site, geo, samples, now, sky_view=1.0, **args)
    if satellite_ghi is None:
        return learned
    # overcast hours hardly ever reach a limit; one that does says nothing exact about the diffuse light
    measured = [s for s in samples if s[0] not in floors] if floors else samples
    for _ in range(SKY_VIEW_ITERATIONS):
        sky = learn_sky_view(site, geo, learned, measured, satellite_ghi, air_temp, period)
        if sky is None or abs(sky - learned.sky_view) < 0.01:
            break
        learned = _learn(site, geo, samples, now, sky_view=sky, **args)
    # whether there are enough overcast hours depends only on the samples, not on the other parameters
    learned.sky_view_learned = sky is not None
    learned.facade = learn_facade(site, geo, learned, samples, satellite_ghi, air_temp, period, floors)
    return learned


def learn_sky_view(site: Site, geo: ArrayGeometry, learned: LearnedArray, samples: list[tuple[float, float]],
                   satellite_ghi: Series, air_temp: Series | None = None, period: float = HOUR) -> float | None:
    """Share of the isotropic sky diffuse the plane sees, from overcast hours (None without enough of them).

    What the installation produced beyond beam and ground reflection, relative to the sky diffuse a
    free plane would get from the measured irradiance.
    """
    seen = free = 0.0
    hours = 0
    n = _substeps(period)
    for t, p in samples:
        ghi = satellite_ghi.get(t)
        cs_ghi = clearsky_hour(site, geo, t, period=period)[4]
        if ghi is None or cs_ghi < SKY_VIEW_MIN_CLEARSKY or ghi / cs_ghi >= OVERCAST_KT:
            continue
        dni_extra = extra_radiation(t + period / 2)
        rest = sky = 0.0
        heat = _Heating(geo)
        for sun in _sun_path(site, t, period):
            if sun.elevation <= 0:
                continue
            dni, dhi = erbs(ghi, sun.zenith, dni_extra)
            beam, ground, _ = array_irradiance(geo, sun, dni, dhi, ghi, dni_extra, sky_view=0.0)
            _, diff, _ = array_irradiance(geo, sun, dni, dhi, ghi, dni_extra)
            if geo.extra:
                heat.add(*array_irradiance(geo, sun, dni, dhi, ghi, dni_extra, sky_view=learned.sky_view))
            rest += beam * transmission(learned, sun.azimuth, sun.elevation) * direction_factor(
                learned, sun.azimuth, sun.elevation) + ground + reflection_factor(
                learned, sun.azimuth, sun.elevation) * dni
            sky += diff - ground
        rest, sky = rest / n, sky / n
        temp = air_temp.get(t) if air_temp else None
        f = temperature_factor(learned.temp_coeff, temp, rest + sky * learned.sky_view, heat.value) \
            if temp is not None else 1.0
        seen += p * 1000 / (geo.peak_w * learned.efficiency * f) - rest
        free += sky
        hours += 1
    if hours < _periods(SKY_VIEW_MIN_HOURS, period) or free <= 0:
        return None
    return round(min(max(seen / free, SKY_VIEW_LIMITS[0]), SKY_VIEW_LIMITS[1]), 3)


def _learn(site: Site, geo: ArrayGeometry, samples: list[tuple[float, float]], now: float, *,
           air_temp: Series | None, satellite_ghi: Series | None,
           datasheet_temp_coeff: float | None, half_life_days: float, sky_view: float,
           steady: set[float] | None = None, period: float = HOUR, floors: set[float] = frozenset(),
           limit_w: float | None = None, proofs: Proofs | None = None, fill_edges: bool = False) -> LearnedArray:
    rows = []
    for t, p in samples:
        beam, diff, az, el, cs_ghi = clearsky_hour(site, geo, t, sky_view, period)
        if el <= 0:
            continue
        age = max(now - t, 0) / 86400.0
        kt = None
        if satellite_ghi is not None and satellite_ghi.get(t) is not None and cs_ghi > 50:
            kt = satellite_ghi[t] / cs_ghi
        temp = air_temp.get(t) if air_temp else None
        heating = clearsky_heating(site, geo, t, sky_view, period) if temp is not None else geo.heating
        rows.append((t, p, beam, diff, az, el, 0.5 ** (age / half_life_days), age, kt, temp, heating, t in floors))
    if not rows:
        return LearnedArray(sky_view=sky_view, learned_at=now)
    limited = any(r[11] for r in rows)

    # optional satellite pre-filter: only clear hours are used for efficiency and shading
    with_kt = [r for r in rows if r[8] is not None]
    clear_filter = satellite_ghi is not None and len(with_kt) >= MIN_CLEAR_COVERAGE * len(rows)
    basis = [r for r in with_kt if r[8] >= CLEAR_KT] if clear_filter else rows
    if len(basis) < _periods(MIN_CLEAR_HOURS, period):                     # too few clear hours: fall back to all hours
        basis, clear_filter = rows, False
    # steady hours only, when there are enough of them: the satellite may call an hour clear while
    # clouds pass over the installation
    calm = [r for r in basis if r[0] in steady] if clear_filter and steady is not None else []
    steady_filter = len(calm) >= _periods(MIN_STEADY_HOURS, period)
    if not steady_filter:
        calm = basis

    # With the satellite filter, expectations are scaled to the measured irradiance (clearness kt) and
    # medians are used: clouds are already removed, so a high percentile would only pick satellite errors.
    # Without it, high percentiles separate clear conditions from clouds and occasional curtailment.
    def scale(r) -> float:
        return min(r[8], 1.2) if clear_filter else 1.0

    exp = {r[0]: geo.peak_w * (r[2] + r[3]) / 1000 * scale(r) for r in basis}
    limit = 0.4 * max(exp.values()) if limit_w is None else 0.4 * min(max(exp.values()), limit_w)
    strong = [r for r in basis if exp[r[0]] > limit and r[1] / exp[r[0]] <= 1.5]

    # temperature coefficient from the upper envelope per cell-temperature bin
    temp_rows = [(r[9] + r[10] * (r[2] + r[3]) / 1000, r[1] / exp[r[0]], r[6], r[11])
                 for r in strong if r[9] is not None]
    if datasheet_temp_coeff is not None:
        temp_coeff, temp_learned, temp_source = datasheet_temp_coeff, False, "datasheet"
    elif clear_filter:
        # only clear hours: with cloudy hours, summer clouds and winter sun share temperature bins
        temp_coeff, temp_learned = _learn_temp_coeff(temp_rows, period)
        temp_source = "learned" if temp_learned else "default"
    else:
        temp_coeff, temp_learned, temp_source = DEFAULT_TEMP_COEFF, False, "default"
    # no temperature history (archive switched off): the efficiency absorbs the heat. A datasheet value stays as
    # configured anyway: it is a property of the module, and the forecast applies it to the forecast temperature.
    if not temp_rows and datasheet_temp_coeff is None:
        temp_coeff, temp_source = 0.0, "none"

    def f_temp(r) -> float:
        return temperature_factor(temp_coeff, r[9], r[2] + r[3], r[10]) if r[9] is not None else 1.0

    # efficiency at 25 °C from strong expected hours
    typical = [False]                                    # the efficiency is the typical value, not learned

    def eff_quantile(source, q: float) -> float:
        """The quantile. Where hours at a limit hide it, the data say only that it is at least the quantile with
        those hours taken as measured; then the typical efficiency, unless that bound is higher."""
        typical[0] = False
        ratios = [(r[1] / (exp[r[0]] * f_temp(r)), r[6], r[11]) for r in source]
        if not ratios:
            return DEFAULT_EFFICIENCY
        values, weights = [v for v, _, _ in ratios], [w for _, w, _ in ratios]
        value = censored_quantile(values, weights, [f for _, _, f in ratios], q)
        if value is not None:
            return value
        bound = weighted_quantile(values, weights, q)
        typical[0] = bound < DEFAULT_EFFICIENCY
        return max(bound, DEFAULT_EFFICIENCY)

    efficiency = eff_quantile(strong, 0.95)

    # beam transmission per sun-position cell: all hours (P90), refined by clear hours (median) where enough exist
    def observe(source, scaled: bool) -> dict[tuple[int, int], list[tuple[float, float, float]]]:
        obs: dict[tuple[int, int], list[tuple[float, float, float]]] = {}
        for r in source:
            t, p, beam, diff, az, el, weight, age = r[:8]
            k = scale(r) if scaled else 1.0
            beam_w = geo.peak_w * beam / 1000 * k
            if beam_w <= MIN_BEAM_W:
                continue
            tr = (p / (efficiency * f_temp(r)) - geo.peak_w * diff / 1000 * k) / beam_w
            obs.setdefault(_cell(az, el), []).append((min(max(tr, -0.2), 1.3), weight, age, r[11]))
        return obs

    hidden: set[str] = set()                             # cells whose quantile the hours at a limit hide
    darkened: set[str] = set()                           # cells whose recent hours are darker (a new obstacle)
    info: dict[str, list] = {}                           # key -> [hours, origin, spread] (LearnedArray.cell_info)

    def cell_values(obs, q: float, origin: str, mark: bool = False,
                    min_recent: int = 3) -> dict[str, float]:
        """Quantile per cell; a cell the bounds hide gets 1.0 (no shade down to the limit) and goes to hidden.
        min_recent: recent hours that replace the value when they differ clearly (a new obstacle, a tree cut)."""
        out = {}
        for (ai, ei), items in obs.items():
            if len(items) < _periods(MIN_CELL_SAMPLES, period):
                continue
            key = _key(ai, ei)
            values = [v for v, _, _, _ in items]
            info[key] = [len(items), origin, round(_quantile(values, 0.75) - _quantile(values, 0.25), 3)]
            value = censored_quantile([v for v, _, _, _ in items], [w for _, w, _, _ in items],
                                      [f for _, _, _, f in items], q)
            if value is None:
                hidden.add(key)
                out[key] = 1.0
                continue
            hidden.discard(key)
            recent = [(v, f) for v, _, a, f in items if a <= RECENT_DAYS]
            if len(recent) >= _periods(min_recent, period):
                recent_value = censored_quantile([v for v, _ in recent], [1.0] * len(recent),
                                                 [f for _, f in recent], q)
                if recent_value is None:
                    # hidden by the limit: at least the recent hours taken as measured (a tree cut, now at the limit)
                    bound = _quantile([v for v, _ in recent], q)
                    if bound - value > CHANGE_THRESHOLD:
                        value = bound
                # e.g. a tree was cut or a building added
                elif abs(recent_value - value) > CHANGE_THRESHOLD:
                    if mark and recent_value < value:
                        darkened.add(key)
                    value = recent_value
            out[key] = round(min(max(value, 0.0), 1.0), 3)
        return out

    def envelope() -> dict[str, float]:
        """P90 over all hours; with the satellite only in cells that also have clear hours, since
        in a cell with hardly any clear hour (winter noon) the P90 is a cloud, not a shadow."""
        hidden.clear()
        out = cell_values(observe(rows, scaled=False), 0.9, "all")
        if not clear_filter:
            return out
        seen = {_key(*c) for c, items in observe(basis, scaled=False).items()
                if len(items) >= _periods(MIN_CELL_SAMPLES, period)}
        hidden.intersection_update(seen)
        return {k: v for k, v in out.items() if k in seen}

    cells = envelope()
    if clear_filter:
        # median over clear hours whose sun position is unshaded; the median does not ignore shadows.
        # Unshaded means known as free; while the map knows too few positions (new installation) also those it
        # has not learned yet, and with less still all clear hours: shadows pull it slightly low, the safe side,
        # while a high percentile over clear hours would only pick satellite errors.
        # A cell the limit hides is not known as free: its hours would be nearly all lower bounds, and the median
        # needs the measured ones. Without hidden cells this is the map as learned.
        probe = LearnedArray(cells={k: v for k, v in cells.items() if k not in hidden} if hidden else cells)
        unshaded = [r for r in strong if known_free(probe, r[4], r[5])]
        if len(unshaded) < _periods(MIN_UNSHADED_HOURS, period):
            unshaded = [r for r in strong if transmission(probe, r[4], r[5]) >= FREE_TRANSMISSION
                        and _key(*_cell(r[4], r[5])) not in hidden]
        steady_unshaded = [r for r in unshaded if r[0] in steady] if steady_filter else []
        if len(steady_unshaded) >= _periods(MIN_UNSHADED_HOURS, period):
            unshaded = steady_unshaded
        source = unshaded if len(unshaded) >= _periods(MIN_UNSHADED_HOURS, period) else strong
        if source:
            efficiency = eff_quantile(source, 0.5)
            # With a limit the median rests on the hours below it, low sun and off-axis ones. Outside the plausible
            # range those few hours show shade or model errors at low sun, not the modules: the typical value.
            if limited and not EFFICIENCY_PLAUSIBLE[0] <= efficiency <= EFFICIENCY_PLAUSIBLE[1]:
                efficiency, typical[0] = DEFAULT_EFFICIENCY, True
            cells = envelope()
        # only the clear hours tell a new obstacle: over all hours a cloudy recent season looks darker as well
        steady_obs = observe(calm, scaled=True)
        cells.update(cell_values(steady_obs, 0.5, "clear", mark=True))
        if fill_edges and steady_filter:
            # A shadow edge makes its hour unsteady like a cloud, and a single sensor cannot tell them apart: such
            # cells would keep the P90 over all hours, far too bright. Only this median takes the unsteady hours: the
            # fit below and the other parameters would take their noise for real. Three of them may be clouds, so a
            # change needs more.
            unsteady = observe([r for r in basis if r[8] >= EDGE_KT], scaled=True)
            cells.update(cell_values({c: items for c, items in unsteady.items() if c[1] * EL_STEP >= EDGE_MIN_EL
                                      and len(steady_obs.get(c, ())) < _periods(MIN_CELL_SAMPLES, period)},
                                     0.5, "clear", min_recent=EDGE_RECENT))
        if steady_filter:
            before = dict(cells)
            cells = _fit_cells(site, geo, calm, cells, lambda r: efficiency * f_temp(r), scale, period, hidden)
            for k, v in cells.items():
                if k not in before or abs(v - before[k]) > CELL_INFO_MOVED:
                    info.setdefault(k, [0, "fit", None])[1] = "fit"
        if proofs is not None:
            cells, proved = _prove_free(site, geo, _proof_rows(site, geo, proofs, sky_view, now), cells,
                                        lambda r: efficiency * f_temp(r), proofs.period, hidden, darkened)
            for k in proved:
                info.setdefault(k, [0, "proof", None])[1] = "proof"

    before = dict(cells)
    cells = shape_cells(cells)
    hidden &= set(cells)
    for k, v in cells.items():
        if k in hidden:
            info.setdefault(k, [0, "limit", None])[1] = "limit"
        elif k not in before or abs(v - before[k]) > CELL_INFO_MOVED:
            info.setdefault(k, [0, "shaped", None])[1] = "shaped"
    info = {k: v for k, v in info.items() if k in cells}
    direction: dict[str, float] = {}
    reflection: dict[str, float] = {}
    if clear_filter:
        # what remains at unshaded positions on clear hours is not shade; kept apart from the shading
        # map, smooth and coarse. Modelled with the measured irradiance split as in the forecast.
        probe = LearnedArray(cells=cells, sky_view=sky_view)
        parts = []                                       # (bin, plane-equivalent observed, beam, diffuse, dni)
        for r in calm:
            t, p, _, _, az, el = r[:6]
            if transmission(probe, az, el) < 0.999:
                continue
            beam, diff, dni, heating = _measured_parts(site, geo, probe, t, satellite_ghi[t], period)
            if dni < REFLECTION_MIN_DNI:
                continue
            f = temperature_factor(temp_coeff, r[9], beam + diff, heating) if r[9] is not None else 1.0
            observed = p * 1000 / (geo.peak_w * efficiency * f)
            parts.append(((int(az // DIRECTION_AZ_STEP), int(el // DIRECTION_EL_STEP)), observed, beam, diff, dni,
                          r[11]))

        def median(items: list[tuple[float, bool]]) -> float | None:
            return censored_quantile([v for v, _ in items], [1.0] * len(items), [f for _, f in items], 0.5)

        # reflected light where the module itself gets little direct light: sunlit walls in front
        refl_obs: dict[tuple[int, int], list[tuple[float, bool]]] = {}
        for b, observed, beam, diff, dni, floor in parts:
            if beam < REFLECTION_MAX_BEAM_SHARE * dni:
                refl_obs.setdefault(b, []).append(((observed - beam - diff) / dni, floor))
        refl_bins = {b: min(max(m, 0.0), REFLECTION_LIMIT) for b, v in refl_obs.items()
                     if len(v) >= _periods(DIRECTION_MIN_SAMPLES, period) and (m := median(v)) is not None}
        reflection = {_key(*b): round(v, 3) for b, v in refl_bins.items() if v >= 0.005}

        # the rest on the beam part, in both directions: geometry and model errors. A bin the limit hides keeps
        # the default 1: the factor may exceed 1 there, but nothing shows by how much.
        dir_obs: dict[tuple[int, int], list[tuple[float, bool]]] = {}
        for b, observed, beam, diff, dni, floor in parts:
            if geo.peak_w * beam / 1000 <= MIN_BEAM_W:
                continue
            dir_obs.setdefault(b, []).append(((observed - diff - refl_bins.get(b, 0.0) * dni) / beam, floor))
        direction = {_key(*b): round(min(max(m, DIRECTION_LIMITS[0]), DIRECTION_LIMITS[1]), 3)
                     for b, v in dir_obs.items()
                     if len(v) >= _periods(DIRECTION_MIN_SAMPLES, period) and (m := median(v)) is not None}
    learned = LearnedArray(efficiency=round(efficiency, 4), temp_coeff=round(temp_coeff, 5), temp_learned=temp_learned,
                           temp_source=temp_source,
                           cells=cells, direction=direction, reflection=reflection, sky_view=sky_view,
                           samples=len(rows), clear_filter=clear_filter, steady_filter=steady_filter,
                           satellite_hours=None if satellite_ghi is None else len(with_kt),
                           clear_hours=None if satellite_ghi is None else sum(r[8] >= CLEAR_KT for r in with_kt),
                           first_sample=rows[0][0], learned_at=now, limit_cells=sorted(hidden), cell_info=info,
                           efficiency_source="typical" if typical[0] else "learned")

    # agreement between satellite clearness and the installation's own clearness (unshaded hours)
    if with_kt:
        xs, ys = [], []
        for r in with_kt:
            t, p, beam, diff, az, el = r[:6]
            e = geo.peak_w * (beam + diff) / 1000
            if r[11] or el < 15 or geo.peak_w * beam / 1000 < 150 or transmission(learned, az, el) < 0.95:
                continue
            xs.append(min(r[8], 1.3))
            ys.append(min(p / (efficiency * f_temp(r) * e), 1.3))
        corr = _correlation(xs, ys)
        learned.agreement = round(corr, 3) if corr is not None else None

    reachable = reachable_cells(site, geo)
    learned.coverage = round(len(reachable & {tuple(map(int, k.split(","))) for k in cells}) / len(reachable), 3) \
        if reachable else 0.0
    return learned


def _bilinear(azimuth: float, elevation: float) -> list[tuple[tuple[int, int], float]]:
    """Cells and weights of the bilinear interpolation in transmission()."""
    fa, fe = azimuth / AZ_STEP - 0.5, elevation / EL_STEP - 0.5
    a0, e0 = math.floor(fa), math.floor(fe)
    da, de = fa - a0, fe - e0
    return [((ai % 36, ei), wa * we) for ai, wa in ((a0, 1 - da), (a0 + 1, da))
            for ei, we in ((e0, 1 - de), (e0 + 1, de)) if wa * we > 0 and ei >= 0]


def _path_coefficients(site: Site, geo: ArrayGeometry, start: float, k: float,
                       period: float = HOUR) -> dict[tuple[int, int], float]:
    """Clear-sky beam on the plane per cell the period's sun path crosses (bilinear weights as in transmission()),
    scaled by k: the period's direct light is the sum over these cells of coefficient x transmission."""
    n = _substeps(period)
    dni_extra = extra_radiation(start + period / 2)
    coef: dict[tuple[int, int], float] = {}
    for sun in _sun_path(site, start, period):
        if sun.elevation <= 0:
            continue
        ghi, dni, dhi = clearsky_simplified_solis(sun.elevation, site.pressure, dni_extra)
        beam, _, _ = array_irradiance(geo, sun, dni, dhi, ghi, dni_extra)
        for cell, w in _bilinear(sun.azimuth, sun.elevation):
            coef[cell] = coef.get(cell, 0.0) + beam * k / n * w
    return coef


def _mostly_direct(geo: ArrayGeometry, coef: dict[tuple[int, int], float], diff: float) -> bool:
    """Enough direct light to see shade, and mostly direct: else errors of the diffuse model (sun nearly behind the
    plane) would be read as shade or as light."""
    beam = sum(coef.values())
    return geo.peak_w * beam / 1000 > MIN_BEAM_W and beam >= SHADE_FIT_BEAM_SHARE * (beam + diff)


def _fit_cells(site: Site, geo: ArrayGeometry, rows: list[tuple], cells: dict[str, float],
               factor: Callable[[tuple], float], scale: Callable[[tuple], float],
               period: float = HOUR, fixed: set[str] = frozenset()) -> dict[str, float]:
    """Shading cells such that the forecast, integrated over the sub-steps of each hour, meets the hourly means.

    The per-cell estimate gives each hour to the cell of its mid-hour sun position, so a shadow
    edge crossed during the hour is smeared over about one and a half cells, and the forecast,
    which integrates over sub-steps, smears it again. Here every hour is an equation over the cells
    its sun path crossed (bilinear weights as in transmission()); over many days the path of a
    given clock hour shifts across the edge, which places it within the hour. Least squares with
    bounds 0..1 and a weak pull towards the per-cell estimate (cells the hours barely touch),
    solved by projected Gauss-Seidel; one reweighting damps hours that do not fit
    (a cloud the steady test missed). Only hours whose expected light on the plane is mostly
    direct take part; otherwise errors of the diffuse model (sun nearly behind the plane) would
    darken the cells. rows: steady clear hours; factor(row): efficiency x temperature factor;
    scale(row): satellite clearness.

    An hour at a power limit (row[11]) says only "at least". The fit needs exact hours: its sun path spans
    several cells, and the bound is met by any bright one of them, so only the measured hours, those that
    stayed below the limit, would decide the others and darken them. The cells such hours cross therefore
    keep their per-cell estimate, which counts the hour as a lower bound (censored_quantile), and so do the
    fixed cells (those the limit hides). A measured hour that crosses such a cell leaves the fit too: the held
    cell's default (no shade) is not known to be right, and the fit would put the hour's shade into the
    neighbours instead (E1, #248).
    """
    eqs = []
    hold = {tuple(map(int, k.split(","))) for k in fixed}
    for r in rows:
        t, p, _, diff = r[:4]
        k = scale(r)
        coef = _path_coefficients(site, geo, t, k, period)
        if not _mostly_direct(geo, coef, diff * k):
            continue
        if r[11]:
            hold.update(c for c, a in coef.items() if a > 0)
            continue
        eqs.append((p * 1000 / (geo.peak_w * factor(r)) - diff * k, coef, r[6]))
    if hold:
        eqs = [e for e in eqs if not hold.intersection(e[1])]
    if len(eqs) < _periods(MIN_STEADY_HOURS, period):
        return cells
    probe = LearnedArray(cells=cells)                     # cells without an estimate start from their neighbours
    prior = {c: cells[_key(*c)] if _key(*c) in cells else transmission(probe, (c[0] + 0.5) * AZ_STEP,
                                                                       (c[1] + 0.5) * EL_STEP)
             for _, coef, _ in eqs for c in coef}

    def solve(weights: list[float]) -> dict[tuple[int, int], float]:
        normal: dict[tuple[int, int], dict[tuple[int, int], float]] = {c: {} for c in prior}
        rhs = dict.fromkeys(prior, 0.0)
        for (y, coef, w), extra in zip(eqs, weights):
            for c, a in coef.items():
                rhs[c] += w * extra * a * y
                row = normal[c]
                for c2, a2 in coef.items():
                    row[c2] = row.get(c2, 0.0) + w * extra * a * a2
        pull = SHADE_FIT_PRIOR * _quantile([row[c] for c, row in normal.items()], 0.5)
        for c, row in normal.items():
            row[c] += pull
            rhs[c] += pull * prior[c]
        value = dict(prior)
        for _ in range(SHADE_FIT_SWEEPS):
            change = 0.0
            for c, row in normal.items():
                v = (rhs[c] - sum(a * value[c2] for c2, a in row.items() if c2 != c)) / row[c]
                v = min(max(v, 0.0), 1.0)
                change = max(change, abs(v - value[c]))
                value[c] = v
            if change < 1e-4:
                break
        return value

    value = solve([1.0] * len(eqs))
    residuals = [y - sum(a * value[c] for c, a in coef.items()) for y, coef, _ in eqs]
    centre = _quantile(residuals, 0.5)
    spread = 1.4826 * _quantile([abs(x - centre) for x in residuals], 0.5)
    if spread > 0:
        value = solve([min(1.0, 2 * spread / max(abs(x), 1e-9)) for x in residuals])
    out = dict(cells)
    out.update({_key(*c): round(v, 3) for c, v in value.items()})
    return out


def _measured_parts(site: Site, geo: ArrayGeometry, learned: LearnedArray, start: float, ghi: float,
                    period: float = HOUR) -> tuple[float, float, float, float]:
    """Means over the period of shaded beam and diffuse on the plane and of DNI, from measured GHI (Erbs split), and the heating."""
    dni_extra = extra_radiation(start + period / 2)
    beam_sum = diff_sum = dni_sum = 0.0
    heat = _Heating(geo)
    for sun in _sun_path(site, start, period):
        if sun.elevation <= 0 or ghi <= 0:
            continue
        dni, dhi = erbs(ghi, sun.zenith, dni_extra)
        beam, diff, heating = array_irradiance(geo, sun, dni, dhi, ghi, dni_extra, sky_view=learned.sky_view)
        beam_sum += beam * transmission(learned, sun.azimuth, sun.elevation)
        diff_sum += diff
        dni_sum += dni
        heat.add(beam, diff, heating)
    n = _substeps(period)
    return beam_sum / n, diff_sum / n, dni_sum / n, heat.value


def _isotonic(values: list[float], increasing: bool = True) -> list[float]:
    """Least-squares monotone fit (pool adjacent violators)."""
    sign = 1 if increasing else -1
    blocks: list[list[float]] = []                       # [mean, count]
    for v in values:
        blocks.append([sign * v, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, c2 = blocks.pop()
            m1, c1 = blocks.pop()
            blocks.append([(m1 * c1 + m2 * c2) / (c1 + c2), c1 + c2])
    return [sign * m for m, c in blocks for _ in range(int(c))]


def _rise_fall(values: list[float]) -> list[float]:
    """Best fit that rises to a free band and may fall again above it."""
    best: tuple[float, list[float]] | None = None
    for k in range(len(values)):
        up = _isotonic(values[:k + 1], True)
        down = _isotonic(values[k:], False)
        fit = up + down[1:]
        fit[k] = max(up[-1], down[0])
        sse = sum((f - v) ** 2 for f, v in zip(fit, values))
        if best is None or sse < best[0]:
            best = (sse, fit)
    return best[1] if best else []


def certainty(hours: int, origin: str, spread: float | None, period: float = HOUR) -> str:
    """How sure a learned cell is (an entry of LearnedArray.cell_info): sure, fair or unsure from its own hours, or
    derived where its value comes from the shape rules, a power limit or a clear hour that proved it brighter."""
    if origin in ("shaped", "limit", "proof") or not hours:
        return "derived"
    if origin == "all":
        return "sure" if hours >= _periods(SURE_ALL_HOURS, period) else \
            "fair" if hours >= _periods(FAIR_ALL_HOURS, period) else "unsure"
    if hours >= _periods(SURE_HOURS, period) and spread is not None and spread <= SURE_SPREAD:
        return "sure"
    if hours >= _periods(FAIR_HOURS, period) and spread is not None and spread <= FAIR_SPREAD:
        return "fair"
    return "unsure"


def _prove_free(site: Site, geo: ArrayGeometry, proofs: list[tuple], cells: dict[str, float],
                factor: Callable[[tuple], float], period: float, fixed: set[str] = frozenset(),
                darkened: set[str] = frozenset()) -> tuple[dict[str, float], set[str]]:
    """Cells raised where clear periods measured more direct light than the map lets through; and the raised keys.

    Measured light proves that the sun was not behind an obstacle, while missing light may be a cloud: a clear
    period (satellite) is a proof whether or not its hour was steady. That matters at shadow edges, which make an
    hour unsteady by themselves: the hour before the evening shadow crosses cells that steady hours never reach, and
    the fit darkens them from their neighbours. proofs are short periods (the 5-minute archive): within one the sun
    stays within about a cell, while an hour crosses three or four and cannot tell which of them let its light
    through.

    A period's path lacks at most the clear-sky direct light less the measured direct light, plus SHADE_PROOF_MARGIN
    of the clear-sky direct light for model errors; satellite clearness below 1 does not lower the expectation, so a
    hazy period never proves more than a clear one. Even if every other cell of the path were free, a cell with
    coefficient a then lets at least 1 - lacking / a through (bilinear weights as in transmission()). Only the cell
    the sun stands in gets that bound: its neighbours carry small weights, and bounds for them would wear a sharp
    shadow edge away from the bright side. A cell is raised to the bound that at least SHADE_PROOF_PERIODS and
    SHADE_PROOF_SHARE of its periods reach, so that single bright periods (a cloud edge reflecting) prove nothing. A
    sharp edge stays: periods beside it put little weight on the dark cell, and those on it measured little light.

    Light proves only what was there when it was measured. Where the recent periods (RECENT_DAYS) prove less than
    all by more than CHANGE_THRESHOLD, or the recent hours darkened the cell (darkened, as in cell_values), only the
    recent periods count: a new obstacle is not undone by light from before it. Nothing is lowered; cells the map has
    no value for (the facade or the neighbours fill them later) and fixed ones (a power limit hides them) are left
    as they are.
    """
    found: dict[str, list[float]] = {}
    for r in proofs:
        t, p, _, diff = r[:4]
        k = max(r[8], 1.0)
        coef = _path_coefficients(site, geo, t, k, period)
        if not _mostly_direct(geo, coef, diff * k):
            continue
        clear = sum(coef.values())
        lacking = clear * (1.0 + SHADE_PROOF_MARGIN) - (p * 1000 / (geo.peak_w * factor(r)) - diff * k)
        c = _cell(r[4], r[5])
        key, a = _key(*c), coef.get(c, 0.0)
        if key not in cells or key in fixed or a <= 0.0:
            continue
        # a period whose light the sun's cell mostly carries proves its bound also when it measured none: 0 then,
        # so that a new opaque obstacle shows among the recent periods; elsewhere a dark neighbour may have taken it
        if a > lacking or a >= SHADE_PROOF_OWN * clear:
            found.setdefault(key, []).append((max(1.0 - max(lacking, 0.0) / a, 0.0), r[7]))

    def proved(bounds: list[float]) -> float | None:
        if len(bounds) < SHADE_PROOF_PERIODS:
            return None
        return sorted(bounds)[-max(SHADE_PROOF_PERIODS, math.ceil(SHADE_PROOF_SHARE * len(bounds)))]

    out = dict(cells)
    raised = set()
    for key, items in found.items():
        bound = proved([b for b, _ in items])
        recent = proved([b for b, age in items if age <= RECENT_DAYS])
        if key in darkened or (bound is not None and recent is not None and bound - recent > CHANGE_THRESHOLD):
            bound = recent
        if bound is None:
            continue
        bound = round(bound, 3)
        if bound > out[key]:
            out[key] = bound
            if bound - cells[key] > CELL_INFO_MOVED:
                raised.add(key)
    return out, raised


def shape_cells(cells: dict[str, float]) -> dict[str, float]:
    """Physical shape rules for a learned shading map.

    Obstacles on the ground shade low sun, overhangs shade high sun: per azimuth column the
    transmission rises with elevation to a free band and may fall again above it, never up and down
    in between. Dips in such a column are raised, a clear shadow core is never changed. Values from
    SHADE_FREE count as free (temperature, haze and model errors); values between SHADE_CORE and
    SHADE_FREE are shade only next to a core, in any direction, since side walls give edges across
    azimuth. A core without any shaded neighbour is noise.
    """
    columns: dict[int, list[tuple[int, float]]] = {}
    for key, v in cells.items():
        ai, ei = map(int, key.split(","))
        columns.setdefault(ai, []).append((ei, v))
    raised: dict[tuple[int, int], float] = {}
    for ai, items in columns.items():
        items.sort()
        fit = _rise_fall([v for _, v in items])
        for (ei, v), f in zip(items, fit):
            raised[(ai, ei)] = v if v < SHADE_CORE else max(v, f)

    def near(ai: int, ei: int, radius: int) -> list[float]:
        return [raised[n] for x in range(-radius, radius + 1) for y in range(-radius, radius + 1)
                if (x, y) != (0, 0) and (n := ((ai + x) % 36, ei + y)) in raised]

    out = {}
    for (ai, ei), v in raised.items():
        if v >= SHADE_FREE:
            v = 1.0
        elif v >= SHADE_CORE:
            if not any(n < SHADE_CORE for n in near(ai, ei, SHADE_NEAR_CELLS)):
                v = 1.0
        out[_key(ai, ei)] = round(v, 3)
    return out


def reachable_cells(site: Site, geo: ArrayGeometry, year_start: float = 1767225600.0) -> set[tuple[int, int]]:
    """Cells that hourly samples can fill within a year (same criteria as learning)."""
    visits: dict[tuple[int, int], int] = {}
    for k in range(365 * 24):
        beam, _, az, el, _ = clearsky_hour(site, geo, year_start + k * 3600)
        if el > 0 and geo.peak_w * beam / 1000 > MIN_BEAM_W:
            c = _cell(az, el)
            visits[c] = visits.get(c, 0) + 1
    return {c for c, n in visits.items() if n >= MIN_CELL_SAMPLES}


# ---------------------------------------------------------------------------- forecasting

def facade_transmission(facade: dict | None, azimuth: float, elevation: float) -> float | None:
    """Transmission behind the facade's edge (soft over FACADE_WIDTH), None outside its sector."""
    if not facade or (azimuth - facade["start"]) % 360 > facade["end"] - facade["start"]:
        return None
    c = max(math.cos(math.radians(azimuth - facade["direction"])), 0.0)
    edge = math.degrees(math.atan(math.tan(math.radians(facade["height"])) * c))
    return min(max((elevation - edge) / FACADE_WIDTH + 0.5, 0.0), 1.0)


def facade_cells(learned: LearnedArray) -> dict[str, float]:
    """Cells without a learned value that the facade fills (values at the cell centres), for display."""
    f = learned.facade
    if not f:
        return {}
    out = {}
    for ai in range(int(f["start"] // AZ_STEP), int(f["end"] // AZ_STEP) + 1):
        for ei in range(int(FACADE_MAX_EL // EL_STEP) + 1):
            key = _key(ai % 36, ei)
            v = facade_transmission(f, (ai + 0.5) * AZ_STEP, (ei + 0.5) * EL_STEP)
            if key not in learned.cells and v is not None:
                out[key] = round(v, 3)
    return out


def learn_facade(site: Site, geo: ArrayGeometry, learned: LearnedArray, samples: list[tuple[float, float]],
                 satellite_ghi: Series | None, air_temp: Series | None = None, period: float = HOUR,
                 floors: set[float] = frozenset()) -> dict | None:
    """A row of buildings opposite, fitted to clear hours with the learned parameters, or None.

    Per row direction and height the clear hours are forecast with the facade and without any shade.
    The facade's sector grows from its direction to both sides, 10° at a time, as long as the facade
    explains those hours at least as well as a free sky; azimuths without such hours do not stop it,
    which draws the row on into sun positions only winter reaches. Only a facade that removes
    FACADE_MIN_GAIN of the error in its sector over FACADE_MIN_SPAN degrees is kept. An hour at a power limit
    (floors) counts as an error only where the forecast stays below it.
    """
    if not satellite_ghi:
        return None
    n = _substeps(period)
    hours = []                                            # (azimuth column, actual, [(az, el, beam, rest, heat, temp)])
    for t, p in samples:
        ghi = satellite_ghi.get(t)
        cs = clearsky_weather(site, t, period=period).ghi
        if ghi is None or cs <= 50 or ghi / cs < CLEAR_KT:
            continue
        dni_extra = extra_radiation(t + period / 2)
        temp = air_temp.get(t) if air_temp else None
        steps, low = [], False
        for sun in _sun_path(site, t, period):
            if sun.elevation <= 0:
                continue
            dni, dhi = erbs(ghi, sun.zenith, dni_extra)
            beam, diff, heating = array_irradiance(geo, sun, dni, dhi, ghi, dni_extra, sky_view=learned.sky_view)
            steps.append((sun.azimuth, sun.elevation, beam * direction_factor(learned, sun.azimuth, sun.elevation),
                          diff + reflection_factor(learned, sun.azimuth, sun.elevation) * dni, heating, temp))
            low = low or (sun.elevation < FACADE_MAX_EL and beam > 0)
        if low:                                           # only hours a facade could shade tell facades apart
            hours.append((int(sun_position(site, t + period / 2).azimuth // AZ_STEP), p, steps, t in floors))
    if not hours:
        return None

    def miss(forecast: float, p: float, floor: bool) -> float:
        return 0.0 if floor and forecast >= p else (forecast - p) ** 2

    def energy(steps, shade) -> float:
        total = 0.0
        for az, el, beam, rest, heating, temp in steps:
            poa = beam * shade(az, el) + rest
            total += poa * temperature_factor(learned.temp_coeff, temp, poa, heating)
        return geo.peak_w * learned.efficiency * total / 1000 / n

    free: dict[int, float] = {}
    for col, p, steps, floor in hours:
        free[col] = free.get(col, 0.0) + miss(energy(steps, lambda az, el: 1.0), p, floor)

    def evaluate(direction: float, height: float) -> tuple[float, dict] | None:
        f = {"direction": direction, "height": height, "start": 0.0, "end": 360.0}
        err: dict[int, float] = {}
        for col, p, steps, floor in hours:
            if abs((col + 0.5) * AZ_STEP - direction) < FACADE_MAX_ANGLE:
                err[col] = err.get(col, 0.0) + miss(energy(steps, lambda az, el: facade_transmission(f, az, el)), p,
                                                    floor)
        centre = int(direction // AZ_STEP)
        if err.get(centre, 0.0) > free.get(centre, 0.0):
            return None
        cols = [centre]
        for step in (-1, 1):
            c = centre + step
            while abs((c + 0.5) * AZ_STEP - direction) < FACADE_MAX_ANGLE and err.get(c, 0.0) <= free.get(c, 0.0):
                cols.append(c)
                c += step
        shaded, open_ = sum(err.get(c, 0.0) for c in cols), sum(free.get(c, 0.0) for c in cols)
        if open_ <= 0 or (max(cols) - min(cols) + 1) * AZ_STEP < FACADE_MIN_SPAN:
            return None
        f.update(start=min(cols) * AZ_STEP, end=(max(cols) + 1) * AZ_STEP, gain=1 - shaded / open_)
        return sum(free.values()) - open_ + shaded, f

    best = None
    for direction in range(int(geo.azimuth) - 80, int(geo.azimuth) + 81, 10):
        for height in range(4, 41, 3):
            r = evaluate(float(direction), float(height))
            if r and (best is None or r[0] < best[0]):
                best = r
    if best is None:
        return None
    d0, h0 = best[1]["direction"], best[1]["height"]
    for direction in range(int(d0) - 6, int(d0) + 7, 2):
        for height in (h0 + x / 2 for x in range(-4, 5)):
            r = evaluate(float(direction), height)
            if r and r[0] < best[0]:
                best = r
    f = best[1]
    if f["gain"] < FACADE_MIN_GAIN:
        return None
    return {k: round(v, 3) if k == "gain" else round(v, 1) for k, v in f.items()}


def transmission(learned: LearnedArray, azimuth: float, elevation: float) -> float:
    """Bilinear interpolation between cell centres; a missing cell takes the facade there if one is
    learned, else missing cells fall back to neighbours, then 1."""
    fa = azimuth / AZ_STEP - 0.5
    fe = elevation / EL_STEP - 0.5
    a0, e0 = math.floor(fa), math.floor(fe)
    da, de = fa - a0, fe - e0
    num = den = 0.0
    for ai, wa in ((a0, 1 - da), (a0 + 1, da)):
        for ei, we in ((e0, 1 - de), (e0 + 1, de)):
            v = learned.cells.get(_key(ai % 36, ei))
            if v is None and ei >= 0 and learned.facade:
                v = facade_transmission(learned.facade, (ai + 0.5) * AZ_STEP, (ei + 0.5) * EL_STEP)
            if v is not None and wa * we > 0:
                num += v * wa * we
                den += wa * we
    if den > 0:
        return num / den
    ai, ei = _cell(azimuth, elevation)
    near = [learned.cells[k] for k in (_key((ai + x) % 36, ei + y) for x in (-1, 0, 1) for y in (-1, 0, 1))
            if k in learned.cells]
    return sum(near) / len(near) if near else 1.0


def known_free(learned: LearnedArray, azimuth: float, elevation: float, margin: bool = False) -> bool:
    """The map knows this sun position as unshaded: its cell is learned (or the facade covers it) and lets at
    least FREE_TRANSMISSION through; with `margin`, no learned neighbour is shaded either.

    transmission() treats a position the map has not learned as free. That is right for the forecast, but
    wrong where learning takes such hours for unshaded: soft tree shade in cells with few clear hours then
    pulls the efficiency median down. The margin keeps the geometry check away from shadow edges, which a
    tree's crown blurs over more than one cell; for the efficiency it cost accuracy in the backtest.
    """
    def known(a: int, e: int) -> float | None:
        v = learned.cells.get(_key(a % 36, e))
        if v is None and e >= 0 and learned.facade:
            v = facade_transmission(learned.facade, (a % 36 + 0.5) * AZ_STEP, (e + 0.5) * EL_STEP)
        return v

    ai, ei = _cell(azimuth, elevation)
    if known(ai, ei) is None or transmission(learned, azimuth, elevation) < FREE_TRANSMISSION:
        return False
    return not margin or all(v >= FREE_TRANSMISSION for v in (known(ai + x, ei + y)
                                                              for x in (-1, 0, 1) for y in (-1, 0, 1)) if v is not None)


def direction_factor(learned: LearnedArray, azimuth: float, elevation: float) -> float:
    """Bilinear between coarse bin centres; bins without data count as 1."""
    return _coarse(learned.direction, azimuth, elevation, 1.0)


def reflection_factor(learned: LearnedArray, azimuth: float, elevation: float) -> float:
    """Reflected light on the plane per W/m² DNI; bilinear between coarse bin centres, missing bins 0."""
    return _coarse(learned.reflection, azimuth, elevation, 0.0)


def _coarse(values: dict[str, float], azimuth: float, elevation: float, default: float) -> float:
    if not values:
        return default
    fa = azimuth / DIRECTION_AZ_STEP - 0.5
    fe = elevation / DIRECTION_EL_STEP - 0.5
    a0, e0 = math.floor(fa), math.floor(fe)
    da, de = fa - a0, fe - e0
    value = 0.0
    for ai, wa in ((a0, 1 - da), (a0 + 1, da)):
        for ei, we in ((e0, 1 - de), (e0 + 1, de)):
            value += wa * we * values.get(_key(ai % 18, ei), default)
    return value


def clearsky_weather(site: Site, start: float, temp: float | None = None, period: float = HOUR) -> WeatherHour:
    """Mean clear-sky irradiance of a period as a weather hour (reference for clearness)."""
    ghi = dni = dhi = 0.0
    dni_extra = extra_radiation(start + period / 2)
    for sun in _sun_path(site, start, period):
        if sun.elevation > 0:
            g, n, d = clearsky_simplified_solis(sun.elevation, site.pressure, dni_extra)
            ghi, dni, dhi = ghi + g, dni + n, dhi + d
    n = _substeps(period)
    return WeatherHour(start, ghi / n, dni / n, dhi / n, temp)


def clearsky_profile(site: Site, geo: ArrayGeometry, learned: LearnedArray, start: float, temp: float | None = None,
                     steps: int = 12) -> list[float]:
    """Clear-sky power (W) of one hour in equal steps, e.g. to compare a partly measured hour."""
    dni_extra = extra_radiation(start + 1800)
    out = []
    for i in range(steps):
        sun = sun_position(site, start + (i + 0.5) * 3600 / steps)
        if sun.elevation <= 0:
            out.append(0.0)
            continue
        ghi, dni, dhi = clearsky_simplified_solis(sun.elevation, site.pressure, dni_extra)
        beam, diff, heating = array_irradiance(geo, sun, dni, dhi, ghi, dni_extra, sky_view=learned.sky_view)
        poa = beam * transmission(learned, sun.azimuth, sun.elevation) * direction_factor(
            learned, sun.azimuth, sun.elevation) + diff + reflection_factor(learned, sun.azimuth, sun.elevation) * dni
        out.append(geo.peak_w * learned.efficiency * temperature_factor(learned.temp_coeff, temp, poa, heating)
                   * poa / 1000)
    return out


def sun_paths(site: Site, starts: list[float], period: float = HOUR) -> dict[float, tuple[SunPosition, ...]]:
    """The sun path of each period, for forecast() when it runs many times on the same hours."""
    return {t: _sun_path(site, t, period) for t in starts}


def forecast(site: Site, geo: ArrayGeometry, learned: LearnedArray, weather: list[WeatherHour],
             period: float = HOUR, paths: dict[float, tuple[SunPosition, ...]] | None = None) -> Series:
    """Expected energy per period (Wh), keyed by period start (UNIX seconds); weather: means of those periods.

    paths: precomputed sun paths (sun_paths()); a period without one computes its own.
    """
    out = {}
    n = _substeps(period)
    for wh in weather:
        dni_extra = extra_radiation(wh.start + period / 2)
        total = 0.0
        path = paths.get(wh.start) if paths else None
        for sun in path if path is not None else _sun_path(site, wh.start, period):
            if sun.elevation <= 0 or wh.ghi <= 0:
                continue
            if wh.dni is None or wh.dhi is None:
                dni, dhi = erbs(wh.ghi, sun.zenith, dni_extra)
            else:
                dni, dhi = wh.dni, wh.dhi
            beam, diff, heating = array_irradiance(geo, sun, dni, dhi, wh.ghi, dni_extra,
                                                   sky_view=learned.sky_view)
            poa = beam * transmission(learned, sun.azimuth, sun.elevation) * direction_factor(
                learned, sun.azimuth, sun.elevation) + diff + reflection_factor(learned, sun.azimuth, sun.elevation) * dni
            total += geo.peak_w * learned.efficiency * temperature_factor(
                learned.temp_coeff, wh.temp, poa, heating) * poa / 1000
        out[wh.start] = total / n * (period / HOUR)
    return out


def measured_forecast(site: Site, geo: ArrayGeometry, learned: LearnedArray,
                      hours: list[tuple[float, float, float | None]], period: float = HOUR) -> Series:
    """The model on measured weather: what the forecast would have been with a perfect weather forecast."""
    return forecast(site, geo, learned, [WeatherHour(t, g, None, None, temp) for t, g, temp in hours], period)
