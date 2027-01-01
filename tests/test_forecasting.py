"""Hourly forecast pipeline: today's measurements, today's fixed forecast, totals, held values, load, band, battery, plan."""
import json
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
archive = load("archive")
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


def test_the_first_forecast_of_the_day_stays_without_one_from_the_day_before():
    first, today, _ = run(0)
    assert first.forecast[None] == {t: first.forecast["a"][t] + first.forecast["b"][t] for t in first.forecast["a"]}
    assert first.first == {"a", "b"} and first.fixed == {"a": DAY, "b": DAY} and first.fixed_at(None) == DAY
    assert first.day_ahead["a"] == {t: v for t, v in first.forecast["a"].items() if t < DAY_END}
    # the steps are kept with the values and add up to them
    steps = first.day_ahead_steps["a"]
    assert steps and all(abs(s["result"] - first.day_ahead["a"][t]) < 0.1 for t, s in steps.items())
    assert all(abs(sum(s[k] for k in explain.STEPS) - s["result"]) < 0.5 for s in steps.values())
    # later updates keep it; hours that have begun keep their held value
    later, today, _ = run(7, today)
    nxt, today, _ = run(8, today, {"a": {DAY_START + 7 * 3600: 0.0}})
    assert nxt.day_ahead == later.day_ahead == first.day_ahead and nxt.day_ahead_steps == first.day_ahead_steps
    assert nxt.held["a"][DAY_START + 7 * 3600] == later.held["a"][DAY_START + 7 * 3600]
    assert nxt.expected["a"][DAY_START + 7 * 3600] == 0.0       # measured
    # also across a restart, through the stored form
    day, stored = fc.first_from_store(json.loads(json.dumps(fc.first_to_store(today))), ARRAYS)
    assert day == DAY.date() and stored.keys() == today.first.keys()
    for sid, f in stored.items():
        kept = today.first[sid]
        assert (f.at, f.raw, f.hours) == (kept.at, kept.raw, kept.hours) and f.steps.keys() == kept.steps.keys()
        assert all(abs(f.steps[t]["result"] - s["result"]) < 0.5 for t, s in kept.steps.items())
    assert fc.first_from_store(fc.first_to_store(today), {"a"})[1].keys() == {"a"} and fc.first_from_store({}, ARRAYS) == (None, {})
    # a new day starts anew, also when the first update comes late: the past hours are there, not yesterday's
    at = DAY + timedelta(hours=24)
    _, tomorrow, _ = fc.pv(SITE, ARRAYS, {}, weather(), {}, today, {}, {}, at, at, DAY_END, DAY_END + 86400)
    assert min(tomorrow.first["a"].raw) == DAY_END and tomorrow.first["a"].at == at
    late = at + timedelta(hours=9)
    data, _, _ = fc.pv(SITE, ARRAYS, {}, weather(), {}, today, {}, {}, late, late, DAY_END, DAY_END + 86400)
    assert sorted(data.held["a"]) == [DAY_END + h * 3600 for h in range(24)]
    # a day cut to a few hours counts as none
    few = archive.Day("d", None, archived(nxt, ["a"]).hours[:5], [], [])
    assert fc.day_ahead_of(few, ARRAYS, DAY_START, DAY_END) == {}


def archived(data, sids, factor=1.0, issued=DAY - timedelta(minutes=30)):
    """The day as the archive holds it from the evening before, made from a run's forecast and its steps."""
    steps = {sid: {t: explain.packed(s) for t, s in explain.hour_steps(
        SITE, ARRAYS[sid].geometry, model.LearnedArray(), weather()).items()} for sid in sids}
    out = {}
    hours = {w.start: (w.ghi, w.temp) for w in weather() if w.start < DAY_END}
    archive.snapshot(out, DAY.date(), issued.isoformat(), hours,
                     {sid: {t: v * factor for t, v in data.forecast[sid].items()} for sid in sids}, steps=steps)
    return archive.day(out, DAY.date())


def test_today_is_measured_against_the_forecast_from_the_day_before():
    plain, _, _ = run(0)
    day = archived(plain, ["a"], 0.5)                     # "b" was added after it
    fixed = fc.day_ahead_of(day, ARRAYS, DAY_START, DAY_END)
    assert set(fixed) == {"a"} and fc.day_ahead_of(None, ARRAYS, DAY_START, DAY_END) == {}

    def at(hour, before, factor=1.0):
        now = DAY + timedelta(hours=hour)
        hours = [model.WeatherHour(w.start, w.ghi * factor, temp=w.temp) for w in weather()]
        return fc.pv(SITE, ARRAYS, {}, hours, {}, before, {}, {}, now, now, DAY_START, DAY_END, day_ahead=fixed)[:2]

    midnight, today = at(0, fc.Today())
    assert midnight.day_ahead["a"] == {h.ts: h.forecast["a"] for h in day.hours}       # what "tomorrow" showed last
    assert midnight.day_ahead_steps["a"] == explain.archived_steps(day.hours, "a")
    assert midnight.first == {"b"} == set(today.first)
    assert midnight.fixed_at("a") == DAY - timedelta(minutes=30) and midnight.fixed_at("b") == midnight.fixed_at(None) == DAY
    # newer weather moves the forecast and the expectation, not what the day is measured against
    later, _ = at(10, today, 0.6)
    assert later.forecast["a"] != midnight.forecast["a"] and later.expected["a"] != midnight.expected["a"]
    assert later.day_ahead == midnight.day_ahead and later.fixed == midnight.fixed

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
    for name in ("forecast", "day_ahead", "expected"):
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
