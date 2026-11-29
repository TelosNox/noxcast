"""Local copy of the weather archives learning reads (pure Python, no Home Assistant imports).

Air temperature, snowfall and satellite irradiance of past hours hardly change, yet learning used to fetch the whole
history from Open-Meteo every night, and a single failed answer took the temperature from every hour. Noxcast keeps
what it fetched and asks only for the hours after the copy plus the last REFRESH_DAYS days: the archives fill their
latest days from preliminary data first and correct most of it within days. Later revisions (final ERA5 after
months) are too small for learning to notice and reach the copy only when it is fetched whole again.

A copy belongs to the source it was fetched from: another archive, satellite model or location gives other values
for the same hours, so a changed key fetches the whole history again. Each series is stored as one hourly list from
its first hour, about 9 000 numbers per year.

A missing range is fetched in pieces of CHUNK_DAYS, oldest first, and each piece is kept as it arrives: two years in
one request time out on a slow connection, and the next night continues after the last piece that came. A night
whose learning gets nothing of an archive counts on the copy ("failed", at most once per NIGHT_GAP, so that a few
manual relearns during a short outage do not count as nights); a run that got some pieces made progress and starts
the count anew. After GIVE_UP_NIGHTS such nights in a row learning stops waiting and uses what the copy holds
(possibly nothing), since a learned state that never updates again is worse.
"""
from __future__ import annotations

from .const import Series

HOUR = 3600
REFRESH_DAYS = 14
CHUNK_DAYS = 120
GIVE_UP_NIGHTS = 3
NIGHT_GAP = 20 * HOUR


def series(entry: dict | None, name: str) -> Series:
    """The stored series by hour start; empty without one."""
    if not entry or name not in (entry.get("series") or {}):
        return {}
    stored = entry["series"][name]
    t0 = float(stored["t0"])
    return {t0 + i * HOUR: float(v) for i, v in enumerate(stored["v"]) if v is not None}


def fetch_from(entry: dict | None, key: list, start: float) -> float:
    """From when to fetch, so that the copy covers start up to now: start without a usable copy (none, another
    source, or one beginning later), else REFRESH_DAYS before the newest stored value."""
    if not entry or entry.get("key") != key or float(entry.get("since", start)) > start + 86400:
        return start
    newest = max((t for name in entry.get("series") or {} for t in series(entry, name)), default=None)
    if newest is None:
        return start
    first = newest - REFRESH_DAYS * 86400
    return max(start, first - first % 86400)


def chunks(since: float, end: float) -> list[tuple[float, float]]:
    """The pieces of at most CHUNK_DAYS from since to end, oldest first."""
    out, a = [], since
    while True:
        b = min(a + CHUNK_DAYS * 86400, end)
        out.append((a, b))
        if b >= end:
            return out
        a = b


def failed_nights(entry: dict | None, key: list) -> int:
    """Nights in a row whose learning got nothing of this archive."""
    return int(entry.get("failed", 0)) if entry and entry.get("key") == key else 0


def with_failure(entry: dict | None, before: dict | None, key: list, now: float, learning: bool) -> dict:
    """The copy after a failed fetch. entry: the copy with the pieces that came this time (it is before when none
    came); before: the copy at the start of the fetch. Only a learning run that got nothing counts, once per
    NIGHT_GAP; a learning run that got some pieces starts the count anew and still marks the night, so that another
    run the same night (the scheduled one after a manual one) does not count it as failed; any other run keeps the
    count it found."""
    out = dict(entry) if entry and entry.get("key") == key else {"key": key}
    failed, at = failed_nights(before, key), float((before or {}).get("failed_at", 0.0))
    if learning and entry is not before:
        failed, at = 0, now                             # progress: the count starts anew
    elif learning and now - at >= NIGHT_GAP:
        failed, at = failed + 1, now
    out.update(failed=failed, failed_at=at)
    return out


def merged(entry: dict | None, key: list, fetched: dict[str, Series], fetch_start: float, start: float) -> dict:
    """The copy with the fetched hours from fetch_start on replacing what it held there, and nothing before start.

    fetched: series name -> values by hour start. A copy of another source is dropped, and so is the count of
    failed nights (with_failure sets it)."""
    keep = entry if entry and entry.get("key") == key and fetch_start > start else None
    out: dict = {"key": key, "since": start, "series": {}}
    for name in set(fetched) | set((keep or {}).get("series") or {}):
        new = fetched.get(name) or {}
        # an answer without this series (an archive asked again for the temperature alone) keeps what was there
        values = {t: v for t, v in series(keep, name).items() if start <= t and (t < fetch_start or not new)}
        values.update({t: v for t, v in new.items() if t >= start})
        out["series"][name] = _packed(values)
    return out


def _packed(values: Series) -> dict:
    if not values:
        return {"t0": 0, "v": []}
    t0 = min(values) - min(values) % HOUR
    n = int((max(values) - t0) // HOUR) + 1
    return {"t0": t0, "v": [values.get(t0 + i * HOUR) for i in range(n)]}
