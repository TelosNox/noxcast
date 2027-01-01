"""The irradiance under a closed deck of low cloud (lowcloud.py), and its way into the archive and the day view."""
from datetime import date

from conftest import load

model, solar, lowcloud, archive, explain = (load(n) for n in ("model", "solar", "lowcloud", "archive", "explain"))
SITE = solar.Site(50.0, 10.0, 100.0)
NOON = 1794916800.0                       # 2026-11-17 12:00 UTC
CLEAR = model.clearsky_weather(SITE, NOON).ghi


def _hour(share, low, start=NOON):
    return model.WeatherHour(start, share * CLEAR, 200.0, 100.0, 8.0, low=low)


def test_a_closed_low_deck_is_held_at_its_clearness():
    (w,) = lowcloud.capped(SITE, [_hour(0.6, 80.0)])
    assert abs(w.ghi - 0.3 * CLEAR) < 1e-6 and w.dni is None and w.dhi is None
    assert w.reported == (0.6 * CLEAR, 200.0, 100.0) and w.temp == 8.0 and w.low == 80.0


def test_other_hours_stay_as_the_source_reported_them():
    hours = [_hour(0.6, 79.9), _hour(0.6, None), _hour(0.2, 100.0), model.WeatherHour(NOON + 12 * 3600, 0.0, low=100.0)]
    assert lowcloud.capped(SITE, hours) == hours


def test_only_in_the_dark_season():
    day = 86400.0
    assert lowcloud.dark_season(SITE, NOON) and lowcloud.dark_season(SITE, NOON + 60 * day)
    assert not lowcloud.dark_season(SITE, NOON - 40 * day) and not lowcloud.dark_season(SITE, NOON + 110 * day)
    assert lowcloud.dark_season(solar.Site(-45.0, 170.0), NOON + 210 * day)               # the southern winter
    assert not lowcloud.dark_season(solar.Site(-45.0, 170.0), NOON)
    bright = _hour(0.6, 100.0, NOON + 150 * day)
    assert lowcloud.capped(SITE, [bright]) == [bright]


def test_the_rule_is_applied_once():
    once = lowcloud.capped(SITE, [_hour(0.6, 95.0)])
    assert lowcloud.capped(SITE, once) == once


def test_the_archive_keeps_what_the_source_reported():
    t0 = NOON - 12 * 3600
    weather = {t0 + h * 3600: (50.0, 8.0) for h in range(24)}
    a = {}
    archive.snapshot(a, date(2026, 11, 17), "x", weather, {"roof": {}}, alt={"icon": ({NOON: 50.0}, {"roof": {}})},
                     reported={NOON: (123.44, None, None)}, alt_reported={"icon": {NOON: (130.0, 20.0, 110.0)}})
    day = archive.day(a, "2026-11-17")
    assert [h.ts for h in day.hours if h.reported] == [NOON]
    stored = a["2026-11-17"]["hours"][str(int(NOON))]
    assert stored["reported"] == [123.4, None, None] and stored["alt"]["icon"]["reported"] == [130.0, 20.0, 110.0]
    replayed = {w.start: w for w in explain.archived_weather(day)}
    assert replayed[NOON].ghi == 50.0 and replayed[NOON].reported == (123.4, None, None) and replayed[t0].reported is None
