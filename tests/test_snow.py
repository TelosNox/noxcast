"""Snow in the forecast: Marion's sliding model, with the slide each array learns from the snowfalls it cleared from."""
import math

import pytest
from conftest import load
from test_dead_days import GEO, SITE, START, _cold, _snow_power

model = load("model")
explain = load("explain")
fc = load("forecasting")

H = 3600.0
LEARNED = {"slide": 0.1, "windows": 3}
STEP = model.SNOW_SLIDE * math.sin(math.radians(GEO.tilt))


def _sky(days):
    return {t: model.clearsky_weather(SITE, t).ghi for t in _snow_power(days, {})}


def test_snowfalls_the_array_cleared_from_teach_how_fast_snow_slides_off():
    snowfall = {START + 86400: 3.0, START + 10 * 86400: 3.0}
    power = _snow_power(14, {1: 0.3, 2: 0.3, 10: 0.3, 11: 0.3})
    _, _, cleared = model.snow_scan(SITE, GEO, power, snowfall, _cold(14), _sky(14))
    assert len(cleared) == 2
    for last, free in cleared:
        assert 1.5 * 86400 <= free - last <= 2.5 * 86400   # until the morning two days later shows free modules
    slow = model.learn_snow(SITE, GEO, model.LearnedArray(), cleared, _sky(14), _cold(14))
    assert slow["windows"] == 2 and model.SNOW_SLIDE_RANGE[0] <= slow["slide"] < model.SNOW_SLIDE
    assert len(slow["each"]) == 2                      # each snowfall's own slide, for the diagnostics
    # free a day earlier: the same cover slid off in fewer hours, so faster
    power = _snow_power(14, {1: 0.3, 10: 0.3})
    _, _, cleared = model.snow_scan(SITE, GEO, power, snowfall, _cold(14), _sky(14))
    fast = model.learn_snow(SITE, GEO, model.LearnedArray(), cleared, _sky(14), _cold(14))
    assert fast["slide"] > slow["slide"]
    # steady frost in the dark: snow slides only in the hours the light warms the module
    assert model.learn_snow(SITE, GEO, model.LearnedArray(), cleared, _sky(14), _cold(14, -40.0))["slide"] == \
        model.SNOW_SLIDE_RANGE[1]


def test_the_snowfall_that_held_back_most_energy_decides_the_slide():
    # a week under snow that a thaw ended, and a wet snowfall that slid off within three hours of the morning
    temp = {**_cold(14), **{START + 3 * 86400 + h * H: 4.0 for h in range(-6, 30)}}
    week = (START + 86400 + 2 * H, START + 4 * 86400 + 8 * H)
    wet = (START + 10 * 86400 + 6 * H, START + 10 * 86400 + 9 * H)
    temp.update({wet[0] + h * H: 2.0 for h in range(4)})
    slow = model.learn_snow(SITE, GEO, model.LearnedArray(), [week, week], _sky(14), temp)["slide"]
    both = model.learn_snow(SITE, GEO, model.LearnedArray(), [week, wet], _sky(14), temp)["slide"]
    assert both == slow < model.SNOW_SLIDE      # the plain median would take the mean of a slow and a fast slide


def test_nothing_is_learned_without_satellite_or_from_one_snowfall():
    snowfall = {START + 86400: 3.0, START + 10 * 86400: 3.0}
    power = _snow_power(14, {1: 0.3, 2: 0.3, 10: 0.3, 11: 0.3})
    assert model.snow_scan(SITE, GEO, power, snowfall, _cold(14))[2] == []
    # one snowfall: the forecast keeps the standard slide, the panel learns how far learning got
    once = model.learn_snow(SITE, GEO, model.LearnedArray(), cleared_once(), _sky(14), _cold(14))
    assert once == {"windows": 1}
    assert model.snow_cover(SITE, GEO, model.LearnedArray(snow=once), _weather(2.0), _day_fc()) == \
        model.snow_cover(SITE, GEO, model.LearnedArray(), _weather(2.0), _day_fc())
    assert model.learn_snow(SITE, GEO, model.LearnedArray(), [], _sky(14), _cold(14)) is None


def cleared_once():
    snowfall = {START + 86400: 3.0}
    power = _snow_power(14, {1: 0.3, 2: 0.3})
    return model.snow_scan(SITE, GEO, power, snowfall, _cold(14), _sky(14))[2]


def _weather(temp, snow_at=START, cm=2.0, depth=None):
    return [model.WeatherHour(START + h * H, 300.0, temp=temp, snow=cm if START + h * H == snow_at else None,
                              depth=depth) for h in range(24)]


def _day_fc():
    return {START + h * H: 100.0 if 8 <= h <= 16 else 0.0 for h in range(24)}


def test_snow_slides_off_hour_by_hour_once_it_is_warm_enough():
    # 2 °C: every hour after the snow slides, the standard slide times sin(tilt)
    cover = model.snow_cover(SITE, GEO, model.LearnedArray(), _weather(2.0), _day_fc())
    assert cover == {START + h * H: pytest.approx(h * STEP, abs=0.001) for h in range(8, 11)}
    # the array's own, slower slide keeps it covered until 24 K h of thaw melt the rest at noon
    slow = model.snow_cover(SITE, GEO, model.LearnedArray(snow={"slide": 0.03, "windows": 2}), _weather(2.0), _day_fc())
    assert sorted(slow) == [START + h * H for h in range(8, 12)]
    # a flat module: nothing slides, the thaw alone ends the cover
    flat = model.ArrayGeometry(tilt=0, azimuth=180, peak_w=1000)
    assert sorted(model.snow_cover(SITE, flat, model.LearnedArray(), _weather(2.0), _day_fc())) == \
        [START + h * H for h in range(8, 12)]
    # -2 °C and 100 W/m² on the module: too cold to slide (from -1.25 °C at that light)
    assert model.snow_cover(SITE, GEO, model.LearnedArray(), _weather(-2.0), _day_fc()) == \
        {START + h * H: 0.0 for h in range(8, 17)}


def test_no_cover_in_warm_air_from_a_dusting_or_without_snow_on_the_ground():
    assert model.snow_cover(SITE, GEO, model.LearnedArray(), _weather(5.0), _day_fc()) == {}
    assert model.snow_cover(SITE, GEO, model.LearnedArray(), _weather(-2.0, cm=0.5), _day_fc()) == {}
    assert model.snow_cover(SITE, GEO, model.LearnedArray(), _weather(-2.0, depth=0.0), _day_fc()) == {}
    assert len(model.snow_cover(SITE, GEO, model.LearnedArray(), _weather(-2.0, depth=0.05), _day_fc())) == 9


def test_the_snow_step_explains_the_snowed_forecast():
    weather = [model.WeatherHour(START + h * H, model.clearsky_weather(SITE, START + h * H).ghi, temp=-2.0,
                                 snow=2.0 if h == 1 else None) for h in range(24)]
    learned = model.LearnedArray(snow=LEARNED)
    published = fc.snowed(SITE, GEO, learned, weather, model.forecast(SITE, GEO, learned, weather))
    steps = explain.hour_steps(SITE, GEO, learned, weather)
    snowy = [t for t, s in steps.items() if "snow" in s]
    assert snowy and any(published[t] < model.forecast(SITE, GEO, learned, weather)[t] for t in snowy)
    for t, s in steps.items():
        assert s["result"] == pytest.approx(published[t], abs=0.1)
        assert sum(v for k, v in s.items() if k != "result") == pytest.approx(s["result"], abs=0.5)
        assert explain.unpacked(explain.packed(s)) == pytest.approx(s, abs=0.5)
    # snow of the hours before still lies on the modules: the steps of a later start continue its cover
    later = explain.hour_steps(SITE, GEO, learned, weather[5:], weather[:5])
    assert [t for t, s in later.items() if "snow" in s] == [t for t in snowy if t >= START + 5 * H]
    assert [t for t, s in explain.hour_steps(SITE, GEO, learned, weather[5:]).items() if "snow" in s] == []


def test_snow_of_the_evening_before_covers_the_morning():
    learned = model.LearnedArray(snow=LEARNED)
    yesterday = [model.WeatherHour(START - (24 - h) * H, 0.0, temp=-2.0, snow=3.0 if h == 20 else None) for h in range(24)]
    today = _weather(-2.0, cm=0.0)
    fcast = _day_fc()
    assert fc.snowed(SITE, GEO, learned, today, fcast) == fcast
    covered = fc.snowed(SITE, GEO, learned, today, fcast, yesterday)
    assert [t for t, v in covered.items() if v != fcast[t]] == [START + h * H for h in range(8, 17)]


def test_the_deviation_keeps_a_cover_the_forecast_got_right_out_of_the_weather():
    archive = load("archive")
    steps = [500.0, -100.0, 0.0, 0.0, 0.0, 0.0, -320.0]      # 400 Wh under the sky, 80 % of it lost to snow
    hour = archive.Hour(START + 10 * H, 0.0, None, {}, {"a": 80.0}, {"a": 80.0}, {}, False, 400.0, {"a": 400.0},
                        {"a": steps})
    parts = explain.deviation([hour], "a", {hour.ts: 80.0})
    assert parts[hour.ts]["weather"] == pytest.approx(0.0) and parts[hour.ts]["model"] == pytest.approx(0.0)


def test_snow_starts_follow_the_cover_rule():
    assert model.snow_starts(SITE, _weather(-2.0)) == {START}
    assert model.snow_starts(SITE, _weather(5.0)) == set()                 # rain or slush
    assert model.snow_starts(SITE, _weather(-2.0, cm=0.5)) == set()       # a dusting


def _thaw_overnight(days=6):
    """-3 °C, but +6 °C in the night from day 2 to day 3: thaw ends the window before day 3's light."""
    temp = _cold(days)
    for h in range(2 * 24 + 18, 3 * 24 + 6):
        temp[START + h * H] = 6.0
    return temp


def test_a_thaw_at_night_still_teaches_snow_when_the_next_bright_hour_shows_free_modules():
    snowfall = {START + 86400: 3.0}
    power = _snow_power(6, {1: 0.3, 2: 0.3})
    out, _, cleared = model.snow_scan(SITE, GEO, power, snowfall, _thaw_overnight(), _sky(6))
    assert len(cleared) == 1
    # from the last snow to the first bright hour after the thaw, day 3's dawn: the snow may have gone in the night
    last, free = cleared[0]
    assert last == START + 86400 and int((free - START) // 86400) == 3
    assert not any(START + 3 * 86400 <= t for t in out)      # the hours after the thaw are learned from as before
    # still dim in the first bright hour after the thaw: when the snow went is unknown, nothing is learned
    dim = _snow_power(6, {1: 0.3, 2: 0.3, 3: 0.3})
    assert model.snow_scan(SITE, GEO, dim, snowfall, _thaw_overnight(), _sky(6))[2] == []
    # new snow before the next bright hour belongs to its own window
    again = {**snowfall, START + 3 * 86400 + 2 * H: 2.0}
    temp = {**_thaw_overnight(), START + 3 * 86400 + 2 * H: -1.0}
    _, _, cleared = model.snow_scan(SITE, GEO, power, again, temp, _sky(6))
    assert all(last >= START + 3 * 86400 for last, _ in cleared)
