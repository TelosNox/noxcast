"""A deck of low cloud lets less light through than the weather models say (pure Python).

Under a forecast deck of low cloud the irradiance of ICON and ECMWF IFS is too high in the dark season, measured at 13
DWD stations (docs/concept.md, Closed low cloud). So the forecast irradiance of these hours moves towards CLEARNESS of a clear
sky: not at all up to LOW_START % low cloud, all the way at LOW_FULL %, in proportion in between. The measured light falls just as
steadily with the cover; a fixed threshold made the forecast jump whenever a new weather run moved an hour across it.

Only in the dark season, while the sun stays below LOW_NOON at noon (in Germany from mid or end of October to
February, longer in the north): a low deck is thick then and lasts all day. Under a higher sun the models were about right for the same
cloud cover, and the rule would have made those hours a quarter to a half too dark.

It changes the clouds, not the PV output, and only ever downwards: an hour the models already see darker keeps their
value. What the weather source reported stays with the hour (WeatherHour.reported) and in the archive, so the day view
can say that the hour was lowered and the rule can be checked against newer days.

Most places gain from the rule, a few lose: at one of 27 stations much more light came through the deck. So every learning
run checks it for the place (judge): the archived day-ahead forecasts with and without the rule, whether it was on or
not, against the satellite. It is switched off only where it clearly does harm, and on again when that is gone.

Only forecasts pass through here. Learning uses measured irradiance, and the model comparison has no low cloud: the
previous-runs archive does not hold it.
"""
from __future__ import annotations

import random
from dataclasses import replace

from .archive import Day
from .model import HALF_LIFE_DAYS, WeatherHour, clearsky_weather
from .solar import Site, sun_position

LOW_START = 60.0         # % low cloud cover from which the irradiance is lowered
LOW_FULL = 100.0         # % low cloud cover at which the deck is closed: no more than CLEARNESS remains
CLEARNESS = 0.3          # share of the clear-sky irradiance that remains at most under a closed deck
LOW_NOON = 28.0          # ° elevation of the sun at noon below which the rule applies

VERSION = 2              # of the verdict; 2: gradual from LOW_START to LOW_FULL instead of fully from 80 %
MIN_DAYS = 45            # days of the dark season needed for a verdict: after 30 days 3 of 27 stations got a wrong one
OFF_SHARE = 0.9          # share of the resamples in which the rule does worse, from which it is switched off
ON_SHARE = 0.5           # share below which a rule that is off is switched on again
BLOCK_DAYS = 5           # days resampled together: the same weather often lasts several days
RESAMPLES = 2000
SOLSTICE = 1797854400.0  # 2026-12-21 12:00 UTC; the sun's noon elevation at the solstices is the same every year
LIT = 20.0               # W/m² clear-sky irradiance from which an hour has to be complete


def dark_season(site: Site, ts: float) -> bool:
    """Whether the sun stays low even at noon of the day around ts. Noon by longitude alone: the equation of time
    moves it by a quarter of an hour at most, which changes the elevation by less than 0.2°."""
    noon = 43200.0 - site.longitude * 240.0
    return sun_position(site, round((ts - noon) / 86400.0) * 86400.0 + noon).elevation < LOW_NOON


def has_dark_season(site: Site) -> bool:
    """Whether the rule can ever apply at this place: not in the far south of Europe, where the winter sun stays higher."""
    return any(dark_season(site, ts) for ts in (SOLSTICE, SOLSTICE + 182.6 * 86400.0))


def capped(site: Site, weather: list[WeatherHour]) -> list[WeatherHour]:
    """The hours with the irradiance under low cloud lowered towards CLEARNESS; the others as they are.

    The hour is a mix of the sky the source reported and a closed deck, by the cloud cover. The light under the deck is
    all diffuse, so direct and diffuse light mix the same way and nothing jumps at LOW_START.
    """
    out = []
    for w in weather:
        if w.low is not None and w.low > LOW_START and w.ghi > 0 and w.reported is None and dark_season(site, w.start):
            most = CLEARNESS * clearsky_weather(site, w.start).ghi
            if w.ghi > most:
                deck = min((w.low - LOW_START) / (LOW_FULL - LOW_START), 1.0)
                split = w.dni is not None and w.dhi is not None
                w = replace(w, ghi=w.ghi + deck * (most - w.ghi), dni=(1 - deck) * w.dni if split else None,
                            dhi=w.dhi + deck * (most - w.dhi) if split else None, reported=(w.ghi, w.dni, w.dhi))
        out.append(w)
    return out


def _day_error(site: Site, day: Day) -> tuple[float, float, float] | None:
    """(error without the rule, error with it, measured) of a day's irradiance in Wh/m²; None if the day does not count."""
    if not day.hours or not dark_season(site, day.hours[len(day.hours) // 2].ts):
        return None
    hours, measured = [], 0.0
    for h in day.hours:
        source = h.reported[0] if h.reported else h.ghi
        low = h.wx.get("low")
        if h.sat_ghi is None or source is None or (source > 0 and low is None):
            if clearsky_weather(site, h.ts).ghi >= LIT:
                return None
            continue
        hours.append(WeatherHour(h.ts, source, low=low))
        measured += h.sat_ghi
    plain = sum(w.ghi for w in hours)
    ruled = sum(w.ghi for w in capped(site, hours))
    return (abs(plain - measured), abs(ruled - measured), measured) if measured > 0 else None


def _counted(site: Site, days: list[Day]) -> list[tuple[float, tuple[float, float, float]]]:
    """(first hour, _day_error) of every day that counts."""
    out = []
    for d in days:
        try:
            errors = _day_error(site, d)
        except (TypeError, ValueError, AttributeError, LookupError):
            continue                                  # a damaged archive day must not stop the check of all others
        if errors:
            out.append((d.hours[0].ts, errors))
    return out


def judge(site: Site, days: list[Day], previous: dict | None = None) -> dict:
    """Whether the rule helps at this place: {"version", "active", "days", "needed", "without", "with", "worse"}.

    days: the archived days, by date; previous: the last verdict. without / with: daily error of the irradiance relative to
    the satellite's; worse: share of the resampled days in which the rule does worse. The three are None and the last
    verdict holds (without one the rule is on) while there are fewer than MIN_DAYS days of the dark season. A day counts
    half after a year (HALF_LIFE_DAYS, as in learning), since the weather models change: the winter that runs outweighs
    the last one. Between ON_SHARE and OFF_SHARE the last verdict holds, so the rule does not flip from night to night.
    """
    dated = _counted(site, days)
    rows = [tuple(v * 0.5 ** ((dated[-1][0] - ts) / 86400.0 / HALF_LIFE_DAYS) for v in r) for ts, r in dated]
    was = active(previous)
    out = {"version": VERSION, "active": was, "days": len(rows), "needed": MIN_DAYS, "without": None, "with": None, "worse": None}
    if len(rows) < MIN_DAYS:
        return out
    blocks = [sum(w - p for p, w, _ in rows[i:i + BLOCK_DAYS]) for i in range(0, len(rows), BLOCK_DAYS)]
    rng = random.Random(0)
    worse = sum(sum(rng.choices(blocks, k=len(blocks))) > 0 for _ in range(RESAMPLES)) / RESAMPLES
    measured = sum(m for _, _, m in rows)
    return {**out, "active": worse < (OFF_SHARE if was else ON_SHARE), "worse": round(worse, 3),
            "without": round(sum(p for p, _, _ in rows) / measured, 4), "with": round(sum(w for _, w, _ in rows) / measured, 4)}


def active(verdict: dict | None) -> bool:
    """Whether the rule applies; without a verdict it does."""
    return verdict is None or bool(verdict.get("active", True))


def valid(verdict: dict | None) -> dict | None:
    """A stored verdict if it has the current form; an older one is dropped until the next learning run."""
    return verdict if isinstance(verdict, dict) and verdict.get("version") == VERSION else None
