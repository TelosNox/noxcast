"""The irradiance under a closed deck of low cloud (lowcloud.py), and its way into the archive and the day view."""
from dataclasses import replace
from datetime import date

from conftest import load

model, solar, lowcloud, archive, explain = (load(n) for n in ("model", "solar", "lowcloud", "archive", "explain"))
SITE = solar.Site(50.0, 10.0, 100.0)
NOON = 1794916800.0                       # 2026-11-17 12:00 UTC
CLEAR = model.clearsky_weather(SITE, NOON).ghi


def _hour(share, low, start=NOON):
    return model.WeatherHour(start, share * CLEAR, 200.0, 100.0, 8.0, low=low)


def test_a_closed_low_deck_is_held_at_its_clearness():
    (w,) = lowcloud.capped(SITE, [_hour(0.6, 100.0)])
    assert abs(w.ghi - 0.3 * CLEAR) < 1e-6 and w.dni == 0.0 and abs(w.dhi - w.ghi) < 1e-6          # all light diffuse
    assert w.reported == (0.6 * CLEAR, 200.0, 100.0) and w.temp == 8.0 and w.low == 100.0


def test_the_rule_sets_in_gradually():
    half, barely = lowcloud.capped(SITE, [_hour(0.6, 80.0), _hour(0.6, 60.1)])
    assert abs(half.ghi - 0.45 * CLEAR) < 1e-6 and half.dni == 100.0 and abs(half.dhi - (100.0 + 0.3 * CLEAR) / 2) < 1e-6
    assert abs(barely.ghi - 0.6 * CLEAR) < 1.0 and abs(barely.dni - 200.0) < 1.0 and abs(barely.dhi - 100.0) < 1.0


def test_a_source_without_a_split_stays_without_one():
    (w,) = lowcloud.capped(SITE, [replace(_hour(0.6, 90.0), dni=None, dhi=None)])
    assert w.ghi < 0.6 * CLEAR and w.dni is None and w.dhi is None


def test_other_hours_stay_as_the_source_reported_them():
    hours = [_hour(0.6, 60.0), _hour(0.6, None), _hour(0.2, 100.0), model.WeatherHour(NOON + 12 * 3600, 0.0, low=100.0)]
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


def _days(n, light, on=False, low=100, start=NOON - 12 * 3600 - 10 * 86400, skip=None):
    """n archived days whose source says 60 % of the clear sky, while the satellite measured `light` of it."""
    days = []
    for d in range(n):
        hours = []
        for t in (start + (d * 24 + h) * 3600 for h in range(24)):
            clear = model.clearsky_weather(SITE, t).ghi
            (w,) = lowcloud.capped(SITE, [model.WeatherHour(t, 0.6 * clear, low=low)]) if on else [model.WeatherHour(t, 0.6 * clear)]
            sat = None if skip == (d, (t - start) / 3600 % 24) else light(d) * clear
            hours.append(archive.Hour(t, w.ghi, 8.0, {"low": low} if clear > 0 else {}, {}, None, {}, False, sat, None, {},
                                      reported=list(w.reported) if w.reported else None))
        days.append(archive.Day(str(d), None, hours, [], []))
    return days


def test_the_rule_stays_on_until_there_are_enough_days():
    v = lowcloud.judge(SITE, _days(lowcloud.MIN_DAYS - 1, lambda d: 0.6))
    assert v["active"] and v["worse"] is None and v["days"] == lowcloud.MIN_DAYS - 1
    assert lowcloud.active(None) and lowcloud.active(v) and lowcloud.valid(v) == v and lowcloud.valid({"version": 0}) is None


def test_the_rule_goes_off_only_where_it_does_harm():
    helps = lowcloud.judge(SITE, _days(50, lambda d: 0.25))
    assert helps["active"] and helps["worse"] == 0.0 and helps["with"] < helps["without"]
    harms = lowcloud.judge(SITE, _days(50, lambda d: 0.6))
    assert not harms["active"] and harms["worse"] == 1.0 and harms["without"] < 0.001 < harms["with"]


def test_the_verdict_does_not_depend_on_whether_the_rule_was_on():
    assert lowcloud.judge(SITE, _days(50, lambda d: 0.35, on=True)) == lowcloud.judge(SITE, _days(50, lambda d: 0.35))


def test_between_the_two_limits_the_last_verdict_holds():
    unclear = _days(50, lambda d: 0.6 if d // 5 % 2 or d < 5 else 0.3)
    first = lowcloud.judge(SITE, unclear)
    assert lowcloud.ON_SHARE < first["worse"] < lowcloud.OFF_SHARE and first["active"]
    assert not lowcloud.judge(SITE, unclear, {**first, "active": False})["active"]
    assert lowcloud.judge(SITE, _days(50, lambda d: 0.25), {**first, "active": False})["active"]


def test_incomplete_days_and_other_seasons_do_not_count():
    assert lowcloud.judge(SITE, _days(50, lambda d: 0.3, skip=(3, 12)))["days"] == 49
    assert lowcloud.judge(SITE, _days(50, lambda d: 0.3, skip=(3, 0)))["days"] == 50          # a dark hour may be missing
    assert lowcloud.judge(SITE, _days(50, lambda d: 0.3, low=None))["days"] == 0              # a source without low cloud
    assert lowcloud.judge(SITE, _days(50, lambda d: 0.3, start=NOON + 150 * 86400))["days"] == 0


def test_the_running_winter_outweighs_the_last_one():
    start = NOON - 12 * 3600 - 10 * 86400
    last = _days(50, lambda d: 0.6, start=start - 365 * 86400)          # the rule does harm
    now = _days(50, lambda d: 0.25, start=start)                        # the rule helps
    both = lowcloud.judge(SITE, last + now)
    # the source says 60 % of the clear sky: no error last winter, 0.35 of the clear sky this one; a year halves the weight
    assert both["days"] == 100 and abs(both["without"] - 0.35 / (0.25 + 0.5 * 0.6)) < 0.03


def test_too_few_days_keep_the_last_verdict():
    off = lowcloud.judge(SITE, _days(50, lambda d: 0.6))
    later = lowcloud.judge(SITE, _days(20, lambda d: 0.6), off)
    assert not later["active"] and later["worse"] is None and later["days"] == 20


def test_a_damaged_day_is_left_out():
    days = _days(50, lambda d: 0.3)
    days[3].hours[12] = replace(days[3].hours[12], wx=None)
    days[4].hours[12] = replace(days[4].hours[12], ghi="x")
    assert lowcloud.judge(SITE, days)["days"] == 48


def test_where_the_rule_can_apply():
    assert lowcloud.has_dark_season(SITE) and lowcloud.has_dark_season(solar.Site(-45.0, 170.0))
    assert not lowcloud.has_dark_season(solar.Site(36.0, -5.0))
