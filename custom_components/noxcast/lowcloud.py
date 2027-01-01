"""A closed deck of low cloud lets less light through than the weather models say (pure Python).

Under a forecast deck of low cloud the irradiance of ICON and ECMWF IFS is too high in the dark season, measured at 13
DWD stations (docs/concept.md, Closed low cloud). So the forecast irradiance of these hours is held at CLEARNESS of a clear sky.

Only in the dark season, while the sun stays below LOW_NOON at noon (in Germany from mid or end of October to
February, longer in the north): a low deck is thick then and lasts all day. Under a higher sun the models were about right for the same
cloud cover, and the rule would have made those hours a quarter to a half too dark.

It changes the clouds, not the PV output, and only ever downwards: an hour the models already see darker keeps their
value. What the weather source reported stays with the hour (WeatherHour.reported) and in the archive, so the day view
can say that the hour was lowered and the rule can be checked against newer days.

Only forecasts pass through here. Learning uses measured irradiance, and the model comparison has no low cloud: the
previous-runs archive does not hold it.
"""
from __future__ import annotations

from dataclasses import replace

from .model import WeatherHour, clearsky_weather
from .solar import Site, sun_position

LOW_CLOUD = 80.0         # % low cloud cover from which the deck counts as closed
CLEARNESS = 0.3          # share of the clear-sky irradiance that remains at most
LOW_NOON = 28.0          # ° elevation of the sun at noon below which the rule applies


def dark_season(site: Site, ts: float) -> bool:
    """Whether the sun stays low even at noon of the day around ts. Noon by longitude alone: the equation of time
    moves it by a quarter of an hour at most, which changes the elevation by less than 0.2°."""
    noon = 43200.0 - site.longitude * 240.0
    return sun_position(site, round((ts - noon) / 86400.0) * 86400.0 + noon).elevation < LOW_NOON


def capped(site: Site, weather: list[WeatherHour]) -> list[WeatherHour]:
    """The hours with the irradiance under a closed low cloud deck held at CLEARNESS; the others as they are.

    A lowered hour carries no split into direct and diffuse light: the reported one belongs to the brighter sky, and
    the model derives a new one from the irradiance (almost all of it diffuse at this clearness).
    """
    out = []
    for w in weather:
        if w.low is not None and w.low >= LOW_CLOUD and w.ghi > 0 and w.reported is None and dark_season(site, w.start):
            most = CLEARNESS * clearsky_weather(site, w.start).ghi
            if w.ghi > most:
                w = replace(w, ghi=most, dni=None, dhi=None, reported=(w.ghi, w.dni, w.dhi))
        out.append(w)
    return out
