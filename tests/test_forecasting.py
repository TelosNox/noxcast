"""Hourly forecast pipeline: today's measurements, morning fix, totals, held values, load, band, battery, plan."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from conftest import load

fc = load("forecasting")
ln = load("learning")
lf = load("load")
bt = load("battery")
pl = load("plan")
model = load("model")
explain = load("explain")
solar = load("solar")

SITE = solar.Site(48.0, 8.0, 300.0)
ARRAYS = {"a": ln.ArrayConfig("a", "A", ("pv1",), model.ArrayGeometry(30, 180, 1000), None),
          "b": ln.ArrayConfig("b", "B", ("pv2",), model.ArrayGeometry(30, 90, 500), None)}
DAY = datetime(2026, 6, 1, tzinfo=timezone.utc)
DAY_START = DAY.timestamp()
DAY_END = DAY_START + 86400


def weather():
    return [model.WeatherHour(DAY_START + h * 3600, model.clearsky_weather(SITE, DAY_START + h * 3600).ghi * 0.8, temp=15.0)
            for h in range(48)]


def run(hour, before=None, actual=None):
    now = DAY + timedelta(hours=hour)
    return fc.pv(SITE, ARRAYS, {}, weather(), {}, before or fc.Today(), actual or {}, {}, now, now, DAY_START, DAY_END)


def test_curtailed_hours_from_the_highest_state_of_charge():
    now = DAY_START + 12 * 3600 + 20 * 60
    hourly = {"soc1": {DAY_START + 9 * 3600: 90.0, DAY_START + 10 * 3600: 96.0},
              "soc2": {DAY_START + 9 * 3600: 95.0, DAY_START + 10 * 3600: None}}
    recent = {"soc1": {DAY_START + 11 * 3600 + 300: 97.0, DAY_START + 12 * 3600: 80.0}}
    assert fc.curtailed_hours(hourly, recent, [80.0], 95.0, now) == {
        DAY_START + 9 * 3600, DAY_START + 10 * 3600, DAY_START + 11 * 3600}
    # the live state counts for the running hour
    assert DAY_START + 12 * 3600 in fc.curtailed_hours({}, {}, [80.0, 95.0], 95.0, now)
    assert fc.curtailed_hours({}, {}, [], 95.0, now) == set()
    # an upper limit lowered at 11:00 to 85 %: each hour goes by the level that held then
    level = lambda t: 95.0 if t < DAY_START + 11 * 3600 else 85.0  # noqa: E731
    assert fc.curtailed_hours(hourly, recent, [86.0], level, now) == {
        DAY_START + 9 * 3600, DAY_START + 10 * 3600, DAY_START + 11 * 3600, DAY_START + 12 * 3600}
    assert fc.curtailed_hours({"soc1": {DAY_START + 9 * 3600: 90.0}}, {}, [], level, now) == set()


def test_today_actual_takes_the_just_ended_and_running_hour_from_5_minute_values():
    now = DAY_START + 12 * 3600 + 20 * 60
    hourly = {"pv1": {DAY_START + 10 * 3600: 400.0}}
    recent = {"pv1": {DAY_START + 11 * 3600 + i * 300: 500.0 for i in range(12)}
              | {DAY_START + 12 * 3600 + i * 300: 600.0 for i in range(4)}}
    hours, running = fc.today_actual({"a": ARRAYS["a"]}, hourly, recent, {"pv1": 1.0}, DAY_START, now)
    assert hours["a"] == {DAY_START + 10 * 3600: 400.0, DAY_START + 11 * 3600: 500.0}
    assert running["a"] == (DAY_START + 12 * 3600, 600.0, 4 / 12)


def test_a_failed_sensor_adds_nothing_for_display_and_drops_the_hour_for_the_correction():
    now = DAY_START + 12 * 3600 + 20 * 60
    arrays = {"a": SimpleNamespace(sensors=("pv1", "pv2")), "b": SimpleNamespace(sensors=("pv3",))}
    hourly = {"pv1": {DAY_START + 10 * 3600: 400.0}, "pv2": {DAY_START + 10 * 3600: None}}
    recent = {"pv1": {DAY_START + 12 * 3600 + i * 300: 0.6 for i in range(4)}}
    factors = {"pv1": 1.0}
    assert fc.today_actual(arrays, hourly, recent, factors, DAY_START, now) == ({"a": {}, "b": {}}, {})
    hours, running = fc.today_actual(arrays, hourly, recent, factors, DAY_START, now, complete=False)
    assert hours == {"a": {DAY_START + 10 * 3600: 400.0}, "b": {}}
    assert running == {"a": (DAY_START + 12 * 3600, 0.6, 4 / 12)}
    # the expectation takes past hours as measured, without a measurement as nothing, and the forecast only ahead
    at = DAY + timedelta(hours=12)
    plain = fc.pv(SITE, ARRAYS, {}, weather(), {}, fc.Today(), {}, {}, at, at, DAY_START, DAY_END)[0]
    shown = fc.pv(SITE, ARRAYS, {}, weather(), {}, fc.Today(), {}, {}, at, at, DAY_START, DAY_END,
                  counted=({"a": {DAY_START + 10 * 3600: 400.0}}, {}))[0]
    assert shown.measured["a"] == 400.0 and plain.measured["a"] is None
    past = {t: v for t, v in shown.expected["a"].items() if t + 3600 <= at.timestamp()}
    last = DAY_START + 11 * 3600                    # its statistics may still be on their way
    assert past.pop(last) == plain.forecast["a"][last] and past.pop(DAY_START + 10 * 3600) == 400.0
    assert set(past.values()) == {0.0}
    ahead = lambda d: {t: v for t, v in d.expected["a"].items() if t + 3600 > at.timestamp()}  # noqa: E731
    assert ahead(shown) == ahead(plain)
    # statistics that could not be read leave open what was measured: the forecast stays
    assert plain.expected["a"][DAY_START + 9 * 3600] == plain.forecast["a"][DAY_START + 9 * 3600] and shown.actual == {}


def test_measured_energy_counts_only_measurements():
    now = DAY_START + 7 * 3600 + 30 * 60
    actual = {DAY_START - 3600: 50.0, DAY_START + 5 * 3600: 0.0, DAY_START + 6 * 3600: 12.0}
    # before the modules deliver: the running hour adds nothing without a measurement, not its forecast
    assert fc.measured_wh(actual, None, DAY_START, now) == 12.0
    assert fc.measured_wh(actual, (DAY_START + 7 * 3600, 30.0, 0.5), DAY_START, now) == 27.0
    assert fc.measured_wh({}, None, DAY_START, now) is None              # nothing measured is not 0 Wh
    data, _, _ = run(7.5, actual={"a": actual})
    assert data.measured == {"a": 12.0, "b": None} and data.running == {}


def test_morning_fix_totals_and_held_hours():
    early, today, _ = run(5)
    assert early.morning_fixed is None and today.morning_fixed is None
    assert early.forecast[None] == {t: early.forecast["a"][t] + early.forecast["b"][t] for t in early.forecast["a"]}
    later, today, _ = run(7, today)
    assert today.morning_fixed == DAY + timedelta(hours=7) and later.morning["a"] == today.morning["a"]
    assert max(today.morning["a"]) < DAY_END
    # the steps are fixed with the morning values and add up to them
    steps = today.morning_steps["a"]
    assert steps and later.morning_steps is today.morning_steps
    assert all(abs(s["result"] - today.morning["a"][t]) < 0.1 for t, s in steps.items())
    assert all(abs(sum(s[k] for k in explain.STEPS) - s["result"]) < 0.5 for s in steps.values())
    # the next hour keeps the fixed morning; hours that have begun keep their held value
    nxt, today2, _ = run(8, today, {"a": {DAY_START + 7 * 3600: 0.0}})
    assert nxt.morning["a"] == later.morning["a"] and today2.morning_fixed == today.morning_fixed
    assert today2.morning_steps == today.morning_steps
    assert nxt.held["a"][DAY_START + 7 * 3600] == later.held["a"][DAY_START + 7 * 3600]
    assert nxt.expected["a"][DAY_START + 7 * 3600] == 0.0       # measured
    # a new day drops the fix until the morning hour
    _, today3, _ = fc.pv(SITE, ARRAYS, {}, weather(), {}, today2, {}, {}, DAY + timedelta(hours=27),
                         DAY + timedelta(hours=27), DAY_END, DAY_END + 86400)
    assert today3.morning_fixed is None and today3.morning == {} and today3.morning_steps == {}


def test_array_added_after_the_morning_fix_is_fixed_at_its_first_update():
    def at(hour, before, arrays, factor):
        now = DAY + timedelta(hours=hour)
        hours = [model.WeatherHour(w.start, w.ghi * factor, temp=w.temp) for w in weather()]
        return fc.pv(SITE, arrays, {}, hours, {}, before, {}, {}, now, now, DAY_START, DAY_END)

    _, today, _ = at(7, fc.Today(), {"a": ARRAYS["a"]}, 1.0)
    added, today, _ = at(9, today, ARRAYS, 1.0)          # "b" is set up at 9
    assert set(today.morning) == {"a", "b"} and today.morning_steps["b"]
    assert today.morning_late == {"b": DAY + timedelta(hours=9)}
    assert added.fixed_at("a") == DAY + timedelta(hours=7) and added.fixed_at("b") == DAY + timedelta(hours=9)
    assert added.fixed_at(None) == DAY + timedelta(hours=9)
    # new weather at 10 moves the forecast, not the fixed values of the late array
    later, today, _ = at(10, today, ARRAYS, 0.5)
    assert later.morning["b"] == added.morning["b"] != {t: v for t, v in later.forecast["b"].items() if t < DAY_END}
    assert later.morning[None] == added.morning[None]
    # the next day starts without late arrays
    _, nxt, _ = fc.pv(SITE, ARRAYS, {}, weather(), {}, today, {}, {}, DAY + timedelta(hours=31),
                      DAY + timedelta(hours=31), DAY_END, DAY_END + 86400)
    assert nxt.morning_late == {} and nxt.morning_fixed == DAY + timedelta(hours=31)

def test_surplus_band_battery_and_plan():
    result, _, _ = run(9)
    hours = sorted(t for t in result.forecast[None] if t >= DAY_START + 9 * 3600)
    result.load = lf.LoadForecast({t: 100.0 for t in hours}, {}, {}, 1.0)
    band = {"version": 2, "daily": {"all": [-0.3, 0.1, 20]}, "hourly": {"all": [-0.4, 0.1, 200]}}
    battery = bt.Battery(2000, 0.8, 1.0, 0.1, 0.95)
    runs = [pl.RunProfile("w", 500, 60)]
    fc.surplus(result, SITE, band, [battery], runs, DAY_START + 9 * 3600, DAY_END)
    assert set(result.band) == {"hours", "days", "rest"} and result.band["days"][1][0] < result.band["days"][1][1]
    assert result.battery["sim"].full_at and set(result.battery["band"]) == {"lost_today", "full_at", "lost_p90"}
    # the strong case loses at least as much as expected, hour by hour
    p90 = result.battery["band"]["lost_p90"]
    expected = bt.lost_when_full(result.battery["sim"], battery.max_soc)
    assert all(p90.get(t, 0.0) >= v - 1e-6 for t, v in expected.items()) and sum(p90.values()) > 0
    assert result.plan["w"]["today"].pv_share == 1.0
    fc.surplus(result, SITE, None, [], [], DAY_START + 9 * 3600, DAY_END)
    assert result.band is None and result.battery is None and result.plan == {}
    # without a battery the surplus still counts: under zero export all of it is curtailed
    sim = result.surplus["sim"]
    assert sim.surplus_wh > 0 and sim.fed_in_wh == sim.surplus_wh and not sim.points
    fc.surplus(result, SITE, None, [], [], DAY_START + 9 * 3600, DAY_END, feed_in=(0.0, (), ()))
    sim = result.surplus["sim"]
    assert sim.curtailed_wh == sim.surplus_wh > 0 and sim.fed_in_wh == 0.0


def test_consumers_are_planned_only_on_pv_that_reaches_the_house():
    # 1000 Wh of PV behind an 800 W cap, 100 Wh load: 200 above the cap only the battery can take
    t = DAY_START + 12 * 3600
    battery = bt.Battery(1000, 1.0, efficiency=1.0, output_w=800, arrays=("a",))
    sim = bt.simulate(battery, {t: 1000.0}, {t: 100.0}, t, t + 3600, caps := bt.limits([battery], {"a": {t: 1000.0}}, [t]))
    house, lost = fc.usable({t: 1000.0}, {"sim": sim, "limits": caps}, t)
    assert house == {t: 800.0} and lost == {t: 700.0}          # full battery: the 200 are curtailed, not usable
    # the house draws more than the cap lets through: the battery takes the capped PV, nothing is usable
    battery = bt.Battery(1000, 0.5, efficiency=1.0, output_w=800, arrays=("a",))
    sim = bt.simulate(battery, {t: 1000.0}, {t: 1500.0}, t, t + 3600, caps)
    assert fc.usable({t: 1000.0}, {"sim": sim, "limits": caps}, t) == ({t: 800.0}, {t: 0.0})
    assert fc.usable({t: 1000.0}, None, t) == ({t: 1000.0}, {})
    # half of the running hour is left: half of the capped PV, which the battery with room takes completely
    battery = bt.Battery(1000, 0.5, efficiency=1.0, output_w=800, arrays=("a",))
    sim = bt.simulate(battery, {t: 1000.0}, {t: 100.0}, t + 1800, t + 3600, caps)
    assert fc.usable({t: 1000.0}, {"sim": sim, "limits": caps}, t + 1800)[1] == {t: sim.hours[t]["lost"]}


def test_load_forecast_counts_running_consumers():
    now = DAY_START + 9 * 3600
    profile = lf.Profile()
    consumers = {"w": ln.ConsumerConfig("w", "Washer", "washer", lf.TIMING_FLEXIBLE)}
    out = fc.load("house", consumers, profile, None, {}, {}, {}, None, {"w": lf.Run(1200.0, 30.0)}, timezone.utc,
                  timezone.utc, now, now + 6 * 3600, DAY_START)
    assert out.consumers["w"][now] == 600.0                      # half an hour of 1200 W


def test_quarter_hours_add_up_to_the_hour_and_follow_its_shape():
    # six 10-minute sub-steps: the second and fifth span two steps and count half in each
    q = fc.quarter_hours({0.0: 600.0, 3600.0: 80.0, 7200.0: 0.0}, {0.0: [1, 2, 3, 3, 2, 1], 3600.0: [0] * 6}.get)
    assert [round(q[t], 6) for t in (0.0, 900.0, 1800.0, 2700.0)] == [100.0, 200.0, 200.0, 100.0]
    assert [q[t] for t in (3600.0, 4500.0, 5400.0, 6300.0)] == [20.0] * 4       # no shape: spread evenly
    assert [q[t] for t in (7200.0, 8100.0, 9000.0, 9900.0)] == [0.0] * 4


def test_the_forecast_in_quarter_hours_adds_up_to_every_published_hour():
    result, _, _ = run(10, actual={"a": {DAY_START + 8 * 3600: 300.0}})
    for name in ("forecast", "morning", "expected"):
        for sid, hours in getattr(result, name).items():
            quarters = result.quarters[name][sid]
            assert len(quarters) == 4 * len(hours)
            for t, wh in hours.items():
                assert abs(sum(quarters[t + i * 900] for i in range(4)) - wh) < 1e-6
    # the sun rises within an hour: its first quarter gets less than its last
    first = min(t for t, wh in result.forecast["a"].items() if wh > 0)
    assert result.quarters["forecast"]["a"][first] < result.quarters["forecast"]["a"][first + 2700]


def test_every_quarter_of_an_hour_gets_the_hour_s_clearness():
    # the weather is an hourly mean: darker clouds lower every quarter alike, and the sunrise does not move
    def shares(k):
        days = [model.WeatherHour(w.start, w.ghi * k, temp=w.temp) for w in weather()]
        result, _, _ = fc.pv(SITE, ARRAYS, {}, days, {}, fc.Today(), {}, {}, DAY, DAY, DAY_START, DAY_END)
        hours, quarters = result.forecast["b"], result.quarters["forecast"]["b"]
        return {t: quarters[t] / hours[t - t % 3600] for t in quarters if hours[t - t % 3600] > 1}
    bright, dark = shares(1.0), shares(0.3)
    assert bright.keys() == dark.keys() and all(abs(bright[t] - dark[t]) < 1e-9 for t in bright)


def test_fixed_load_is_the_entered_base_load_plus_what_runs_now():
    consumers = {"dw": ln.ConsumerConfig("dw", "Dishwasher", "sensor.dw", lf.TIMING_FIXED, kind=lf.KIND_PROGRAM),
                 "wm": ln.ConsumerConfig("wm", "Washer", "sensor.wm", lf.TIMING_FLEXIBLE)}
    now = DAY_START + 10.5 * 3600
    out = fc.fixed_load(120, consumers, {"dw": lf.Run(800.0, 90.0)}, timezone.utc, now, DAY_END)
    assert out.k == 1.0 and out.sustained == 0.0
    assert set(out.base.values()) == {120.0} and min(out.base) == DAY_START + 10 * 3600 and len(out.base) == 14
    # the running program counts until it ends, nothing is learned for later hours; the flexible one counts zero
    assert out.consumers["dw"][DAY_START + 11 * 3600] == 800.0 and out.consumers["dw"][DAY_START + 12 * 3600] == 0.0
    assert set(out.consumers["wm"].values()) == {0.0}
    assert out.hours[DAY_START + 15 * 3600] == 120.0
