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


def test_the_note_belongs_to_the_forecast_the_steps_explain():
    """Today's steps are from the evening before, while the weather strip shows the current data."""
    from types import SimpleNamespace
    views = load("views")
    forecasting = load("forecasting")
    geo = model.ArrayGeometry(30.0, 180.0, 1000.0)
    t0 = NOON - 12 * 3600
    hours = [t0 + h * 3600 for h in range(24)]
    a = {}
    archive.snapshot(a, date(2026, 11, 17), "2026-11-16T22:30:00+00:00", {t: (50.0, 8.0) for t in hours},
                     {"roof": dict.fromkeys(hours, 10.0)}, reported={NOON: (123.0, None, None)},
                     steps={"roof": {t: [100.0, -90.0, 0.0, 0.0, 0.0, 0.0] for t in hours}})
    day = archive.day(a, "2026-11-17")
    now_lowered = [model.WeatherHour(t, 50.0, temp=8.0, reported=(99.0, None, None) if t == NOON + 3600 else None) for t in hours]
    arrays = {"roof": SimpleNamespace(name="Roof", geometry=geo)}
    fixed = forecasting.day_ahead_of(day, arrays, t0, t0 + 86400)["roof"]
    data = forecasting.NoxcastData(weather=now_lowered, day_ahead={"roof": fixed.hours}, day_ahead_steps={"roof": fixed.steps})

    def low(archived, current, now):
        return views.day_view(SITE, arrays, {}, archived, current, t0, t0 + 86400, now)["arrays"][0]
    today = low(day, data, NOON)
    assert today["steps_from"] == "day_ahead" and today["low_cloud"] == [NOON]
    assert low(day, None, NOON + 5 * 86400)["low_cloud"] == [NOON]                        # a past day
    data.day_ahead, data.day_ahead_steps = {}, {}
    coming = low(None, data, t0 - 3600)
    assert coming["steps_from"] == "current" and coming["low_cloud"] == [NOON + 3600]
