"""Fixed power limits per PV sensor: the installation, the cuts per period, the forecast cap and its band."""
from datetime import datetime, timedelta, timezone

import pytest

from conftest import load

fc = load("forecasting")
ct = load("curtailment")
inst = load("installation")
archive = load("archive")
explain = load("explain")
bd = load("band")
ln = load("learning")
btest = load("backtest")
model = load("model")
solar = load("solar")

SITE = solar.Site(48.0, 8.0, 300.0)
ARRAYS = {"a": ln.ArrayConfig("a", "A", ("pv1", "pv2"), model.ArrayGeometry(30, 180, 1000), None),
          "b": ln.ArrayConfig("b", "B", ("pv3",), model.ArrayGeometry(30, 90, 500), None)}
DAY = datetime(2026, 6, 1, tzinfo=timezone.utc)
DAY_START = DAY.timestamp()
DAY_END = DAY_START + 86400
LIMITED = inst.build({"a": ["pv1", "pv2"], "b": ["pv3"]}, {"pv1": 200, "pv2": 200})


def weather(k: float = 0.8):
    return [model.WeatherHour(DAY_START + h * 3600, model.clearsky_weather(SITE, DAY_START + h * 3600).ghi * k, temp=15.0)
            for h in range(48)]


def run(hour, installation=None, actual=None, limited=None, curtailed=frozenset(), k=0.8):
    now = DAY + timedelta(hours=hour)
    return fc.pv(SITE, ARRAYS, {}, weather(k), {}, fc.Today(), actual or {}, {}, now, now, DAY_START, DAY_END,
                 curtailed, installation, limited)


def test_an_array_has_a_limit_only_when_every_sensor_has_one():
    assert LIMITED.array_limit("a") == 400 and LIMITED.array_limit("b") is None
    assert LIMITED.limited_arrays() == {"a": 400}
    partly = inst.build({"a": ["pv1", "pv2"]}, {"pv1": 200, "pv2": 0})          # 0 is no limit
    assert partly.array_limit("a") is None and partly.limited_arrays() == {}


def test_cuts_take_the_limit_closest_to_the_modules_first():
    subs = {"s": ("system", "S", {"name": "S", "template": "pv_battery"}), "b": ("array", "B", {"system": "s"}),
            "bat": ("battery", "Battery", {"system": "s", "soc_sensor": "soc", "max_soc": 100})}
    house = inst.build({"a": ["pv1", "pv2"], "b": ["pv3"]}, {"pv1": 200, "pv2": 200}, sy.systems_of(subs),
                       {"bat": subs["bat"][2]})
    obs = ct.Observed({"pv1": ct.Stat(150, 192), "pv2": ct.Stat(100, 120), "pv3": ct.Stat(300)}, soc={"soc": 97})
    cuts = ct.cuts(house, obs)
    assert cuts["a"].reason is ct.Reason.INPUT_LIMIT and cuts["a"].fixed and cuts["a"].node == "pv1"
    # free feed-in and no output limit: the full battery's PV goes out, nothing is cut
    assert "b" not in cuts
    # zero export: the output may have met the house load; without the grid power only possibly
    zero = inst.build({"a": ["pv1", "pv2"], "b": ["pv3"]}, {"pv1": 200, "pv2": 200}, sy.systems_of(subs),
                      {"bat": subs["bat"][2]}, "none")
    cut = ct.cuts(zero, obs)["b"]
    assert cut.reason is ct.Reason.BATTERY_FULL and not cut.fixed and not cut.certain
    below = ct.Observed({"pv1": ct.Stat(150, 189)}, soc={"soc": 50})       # under 95 % of the limit: free
    assert ct.cuts(house, below) == {}
    # without a configured battery a state of charge says nothing
    assert ct.cuts(LIMITED, ct.Observed({}, soc={"soc": 100})) == {}


def test_limited_hours_from_the_period_maxima():
    peaks = {"pv1": {0.0: 191.0, 3600.0: 150.0}, "pv2": {7200.0: 199.0}, "pv3": {0.0: 1000.0}}
    assert ct.limited_hours(LIMITED, "a", peaks) == {0.0, 7200.0}
    assert ct.limited_hours(LIMITED, "b", peaks) == set()


def test_cap_takes_only_the_part_of_an_hour_above_the_limit():
    ramp = [0.0, 100.0, 200.0, 300.0, 400.0, 500.0]                     # mean 250
    assert ct.cap_hour(250.0, 1000.0, ramp) == 250.0                    # never above: exactly unchanged
    assert ct.cap_hour(250.0, 300.0, ramp) == (0 + 100 + 200 + 300 + 300 + 300) / 6
    assert ct.cap_hour(250.0, 300.0, None) == 250.0 and ct.cap_hour(500.0, 300.0, [0.0] * 6) == 300.0
    assert ct.cap_hour(0.0, 300.0, ramp) == 0.0


def test_forecast_is_capped_last_and_keeps_the_uncapped_values():
    plain, _, _ = run(10)
    capped, _, _ = run(10, LIMITED)
    assert plain.uncapped == {} and plain.limits == {}
    assert capped.limits == {"a": 400}
    assert max(capped.forecast["a"].values()) <= 400 + 1e-9 < max(plain.forecast["a"].values())
    assert capped.uncapped["forecast"]["a"] == plain.forecast["a"]
    assert capped.forecast["b"] == plain.forecast["b"]                  # an array without limit stays as it is
    assert capped.forecast[None] == {t: capped.forecast["a"][t] + capped.forecast["b"][t] for t in capped.forecast["a"]}
    assert capped.uncapped["forecast"][None] == plain.forecast[None]
    for name in ("day_ahead", "expected", "held"):
        assert max(getattr(capped, name)["a"].values()) <= 400 + 1e-9
    # the clear-sky output stays the uncapped upper bound
    assert capped.clear["a"] == plain.clear["a"]


def test_a_day_ahead_forecast_stays_as_it_was_capped_back_then():
    """A learning run in the night changes the shape the cap follows; the fixed value must not move with it."""
    evening, _, _ = run(0, LIMITED)
    steps = {t: explain.packed(s) for t, s in evening.day_ahead_steps["a"].items()}
    stored = {"issued": None, "hours": {str(int(t)): {"forecast": {"a": round(v, 1)}, **({"steps": {"a": steps[t]}} if t in steps else {})}
                                        for t, v in evening.day_ahead["a"].items()}}
    day = archive.day({"d": stored}, "d")
    fixed = fc.day_ahead_of(day, ("a",), DAY_START, DAY_END)
    at = datetime.fromtimestamp(DAY_START, timezone.utc) + timedelta(hours=10)
    learned = {"a": model.LearnedArray(efficiency=0.5)}
    later, _, _ = fc.pv(SITE, ARRAYS, learned, weather(), {}, fc.Today(), {}, {}, at, at, DAY_START, DAY_END,
                        inst=LIMITED, day_ahead=fixed)
    assert later.day_ahead["a"] == {h.ts: h.forecast["a"] for h in day.hours}
    top = max(later.day_ahead["a"].values())
    # the steps lead to the value before the cap, from which the limit's share is shown
    assert top <= 400.1 < max(later.uncapped["day_ahead"]["a"].values())
    assert later.fixed_at("a") is None and "a" not in later.first
    # nor does a shadow edge learned in the night push its quarter hours above the limit
    edge = {f"{a},{e}": 0.05 for a in range(36) for e in range(6, 12) if a % 2}
    for cells in ({}, edge):
        later, _, _ = fc.pv(SITE, ARRAYS, {"a": model.LearnedArray(cells=cells)}, weather(), {}, fc.Today(), {}, {}, at, at,
                            DAY_START, DAY_END, inst=LIMITED, day_ahead=fixed)
        quarters = later.quarters["day_ahead"]["a"]
        assert max(quarters.values()) <= 400.1 / 4
        for t, wh in later.day_ahead["a"].items():
            assert abs(sum(quarters[t + i * 900] for i in range(4)) - wh) < 1e-6


def test_measured_hours_stay_measured_and_hours_at_the_limit_only_raise_the_correction():
    t9, t10 = DAY_START + 9 * 3600, DAY_START + 10 * 3600
    actual = {"a": {t9: 395.0, t10: 398.0}}
    plain, _, _ = run(11, LIMITED, actual)
    assert plain.expected["a"][t9] == 395.0                              # what was measured is not capped
    # the uncapped forecast is far above the limit: measuring the limit says nothing about clouds
    assert plain.correction["a"] is not None and plain.correction["a"] < -0.3
    skipped, _, _ = run(11, LIMITED, actual, {"a": {t9, t10}})
    assert skipped.correction["a"] is None


def test_the_band_varies_the_clouds_of_the_uncapped_forecast_and_is_capped_afterwards():
    band = {"version": 2, "daily": {"all": [-0.3, 0.1, 20]}, "hourly": {"all": [-0.4, 0.1, 200]}}
    now = DAY_START + 9 * 3600
    plain, _, _ = run(9, k=0.5)
    fc.surplus(plain, SITE, band, [], [], now, DAY_END)
    capped, _, _ = run(9, LIMITED, k=0.5)
    fc.surplus(capped, SITE, band, [], [], now, DAY_END)
    limit_total = {t: 400 + capped.clear["b"].get(t, 0.0) * bd.CLEARNESS_MAX for t in capped.band["hours"]}
    for t, (lo, hi) in capped.band["hours"].items():
        assert lo <= capped.forecast[None][t] + 1e-6 and capped.forecast[None][t] <= hi + 1e-6
        assert hi <= limit_total[t] + 1e-6
        assert hi <= plain.band["hours"][t][1] + 1e-6
    assert capped.band["days"][1][1] < plain.band["days"][1][1]
    assert capped.band["days"][1][0] <= capped.band["days"][1][1] and set(capped.band["days"]) == set(plain.band["days"])


def test_archive_flags_hours_at_the_limit_and_the_band_skips_them():
    day = {"2026-06-01": {"hours": {str(DAY_START): {"forecast": {"a": 400.0}},
                                                               str(DAY_START + 3600): {"forecast": {"a": 300.0}}}}}
    archive.add_actuals(day, "a", {DAY_START: 395.0, DAY_START + 3600: 250.0}, DAY_START + 7200,
                        limited={DAY_START})
    hours = archive.days(day)[0].hours
    assert [h.limited for h in hours] == [True, False] and not any(h.curtailed for h in hours)
    assert "limited" in archive.MEASURED_FIELDS


def test_record_archive_flags_the_hours_of_a_limited_array():
    t = DAY_START + 12 * 3600
    store = {"2026-06-01": {"hours": {str(t): {"forecast": {"a": 400.0, "b": 200.0}}}}}
    history = ln.PvHistory({"pv1": {t: 199.0}, "pv2": {t: 196.0}, "pv3": {t: 200.0}}, {},
                           {"pv1": {t: 200.0}, "pv2": {t: 199.0}, "pv3": {t: 210.0}}, {})
    ln.record_archive(store, SITE, ARRAYS, {}, history, t + 7200, LIMITED)
    hour = store["2026-06-01"]["hours"][str(t)]
    assert hour["limited"] is True and hour["actual"] == {"a": 395.0, "b": 200.0}
    plain = {"2026-06-01": {"hours": {str(t): {"forecast": {"a": 400.0}}}}}
    ln.record_archive(plain, SITE, ARRAYS, {}, history, t + 7200)
    assert "limited" not in plain["2026-06-01"]["hours"][str(t)]


def test_band_learning_leaves_out_hours_whose_forecast_was_capped():
    store = {}
    for d in range(50):
        hours = {}
        for h in (11, 12):
            t = DAY_START + d * 86400 + h * 3600
            hours[str(t)] = {"ghi": 800.0, "forecast": {"a": 400.0 if h == 12 else 300.0}, "actual": {"a": 200.0}}
        store[(DAY.date() + timedelta(days=d)).isoformat()] = {"hours": hours}
    kwargs = dict(clear_ghi=lambda ts: 900.0, clear_wh=lambda ts, ids: 1000.0)
    every = bd.learn_band(store, **kwargs)
    skipped = bd.learn_band(store, **kwargs, limits={"a": 400.0})
    assert every["hourly"]["all"][2] == 100 and skipped["hourly"]["all"][2] == 50
    assert skipped["hourly"]["all"][0] == -0.1                          # only the uncapped hours: (200 - 300) / 1000


def test_the_archived_model_on_measured_weather_is_capped_like_the_forecast():
    t = DAY_START + 12 * 3600
    store = {"2026-06-01": {"hours": {str(t): {"forecast": {"a": 400.0}}}}}
    history = ln.PvHistory({"pv1": {t: 199.0}, "pv2": {t: 196.0}}, {}, {"pv1": {t: 200.0}, "pv2": {t: 199.0}}, {},
                           {t: 20.0}, {t: 900.0})
    learned = {"a": model.LearnedArray(), "b": model.LearnedArray()}
    ln.record_archive(store, SITE, {"a": ARRAYS["a"]}, learned, history, t + 7200, LIMITED)
    assert store["2026-06-01"]["hours"][str(t)]["measured"]["a"] <= 400.0 + 1e-6
    plain = {"2026-06-01": {"hours": {str(t): {"forecast": {"a": 400.0}}}}}
    ln.record_archive(plain, SITE, {"a": ARRAYS["a"]}, learned, history, t + 7200)
    assert plain["2026-06-01"]["hours"][str(t)]["measured"]["a"] > 600.0


sy = load("systems")
bt = load("battery")
STREAM = {"p": ("system", "Stream", {"name": "Stream", "template": "coupled", "regulation": "load", "output_limit_w": 800}),
          "u": ("system", "Ultra", {"name": "Ultra", "template": "pv_battery", "parent": "p", "charges_from": "own_pv"}),
          "a": ("system", "AC Pro", {"name": "AC Pro", "template": "ac_battery", "parent": "p", "charges_from": "house"}),
          "r": ("system", "Roof", {"name": "Roof", "template": "inverter", "regulation": "all"}),
          "south": ("array", "South", {"system": "u"}), "roof": ("array", "Roof", {"system": "r"}),
          "bu": ("battery", "Ultra battery", {"system": "u", "soc_sensor": "soc.u", "max_soc": 100}),
          "ba": ("battery", "AC Pro battery", {"system": "a", "soc_sensor": "soc.a", "max_soc": 90})}
BATTERIES = {k: v[2] for k, v in STREAM.items() if v[0] == "battery"}


def test_a_full_battery_counts_for_the_arrays_it_can_curtail():
    systems = sy.systems_of(STREAM)
    arrays = {"south": ["pv.s"], "roof": ["pv.r"]}
    free = inst.build(arrays, {}, systems, BATTERIES, "free")
    # the Ultra follows the load together with the AC Pro: both batteries; the roof delivers everything
    assert set(free.stores_of("south")) == {inst.Store("soc.u", 97.0), inst.Store("soc.a", 87.0)}
    assert free.stores_of("roof") == ()
    # zero export: the roof's inverter holds the export at zero without knowing the battery at the house grid,
    # so that battery being full changes nothing for the roof
    zero = inst.build(arrays, {}, systems, BATTERIES, "none")
    assert zero.stores_of("roof") == () and set(zero.stores_of("south")) == set(free.stores_of("south"))
    assert free.soc_sensors() == ["soc.a", "soc.u"]
    # a battery's own margin below its upper limit sets when it counts as full
    own = {**BATTERIES, "ba": {**BATTERIES["ba"], "full_margin": 8}}
    assert inst.Store("soc.a", 82.0) in inst.build(arrays, {}, systems, own, "free").stores_of("south")
    # the Ultra's PV goes into its own battery first, then over AC to the AC Pro: only both full curtail it
    soc = {"soc.u": {0.0: 98.0, 3600.0: 98.0, 7200.0: 50.0}, "soc.a": {3600.0: 89.0, 7200.0: 89.0}}
    assert free.battery_hours("south", soc, {}, {})[0] == {3600.0}
    assert free.battery_hours("roof", soc, {}, {}) == (set(), set(), set())
    assert ct.cuts(free, ct.Observed({"pv.s": ct.Stat(300)}, soc={"soc.a": 90.0})) == {}
    cut = ct.cuts(free, ct.Observed({"pv.s": ct.Stat(300), "pv.r": ct.Stat(300)}, soc={"soc.a": 90.0, "soc.u": 97.0}))
    assert cut["south"].reason is ct.Reason.BATTERY_FULL and cut["south"].node == "soc.u" and "roof" not in cut
    # an output limit below what the Ultra's PV can give keeps the rest from the AC Pro: its own full battery
    # curtails it alone
    capped = {**STREAM, "u": ("system", "Ultra", {**STREAM["u"][2], "output_limit_w": 400})}
    narrow = inst.build(arrays, {"pv.s": 600}, sy.systems_of(capped), BATTERIES, "free")
    assert narrow.battery_hours("south", soc, {}, {})[0] == {0.0, 3600.0}


def test_output_limit_without_battery_is_a_fixed_limit():
    one = {"s": ("system", "Inverter", {"name": "Inverter", "template": "inverter", "output_limit_w": 600}),
           "x": ("array", "X", {"system": "s"})}
    single = inst.build({"x": ["pv1", "pv2"]}, {"pv1": 400, "pv2": 400}, systems=sy.systems_of(one))
    assert single.array_limit("x") == 600 and single.limited_arrays() == {"x": 600}     # the tighter one wins
    two = {**one, "y": ("array", "Y", {"system": "s"})}
    shared = inst.build({"x": ["pv1"], "y": ["pv2"]}, systems=sy.systems_of(two))
    # shared by two arrays: lower bounds when they reach it together, and a cap of their sum (cap_group)
    assert shared.array_limit("x") is None and [c.arrays for c in shared.shared_caps("x")] == [("x", "y")]
    peaks = {"pv1": {0.0: 400.0, 3600.0: 100.0}, "pv2": {0.0: 200.0, 3600.0: 100.0}}
    assert ct.limited_hours(shared, "x", peaks) == {0.0} == ct.limited_hours(shared, "y", peaks)
    cut = ct.cuts(shared, ct.Observed({"pv1": ct.Stat(380), "pv2": ct.Stat(200)}))
    assert cut["y"].reason is ct.Reason.OUTPUT_LIMIT and cut["y"].fixed and cut["y"].node == "s"
    # a battery below it, or a limit per phase, makes it no fixed limit
    battery = {**one, "b": ("battery", "B", {"system": "s", "soc_sensor": "soc"})}
    assert inst.build({"x": ["pv1"]}, systems=sy.systems_of(battery)).caps == ()
    phase = {**one, "s": ("system", "Inverter", {"name": "Inverter", "output_limit_w": 600, "limit_per_phase": True})}
    assert inst.build({"x": ["pv1"]}, systems=sy.systems_of(phase)).caps == ()


def test_a_fixed_power_holds_the_output_as_a_limit_does():
    # a balcony inverter set to deliver 300 W, whatever the PV gives
    fixed = {"s": ("system", "Balcony", {"name": "Balcony", "template": "inverter", "regulation": "fixed",
                                         "fixed_power_w": 300}),
             "x": ("array", "X", {"system": "s"}), "y": ("array", "Y", {"system": "s"})}
    single = inst.build({"x": ["pv1"]}, systems=sy.systems_of({k: fixed[k] for k in ("s", "x")}))
    assert single.array_limit("x") == 300 and single.limited_arrays() == {"x": 300}
    shared = inst.build({"x": ["pv1"], "y": ["pv2"]}, systems=sy.systems_of(fixed))
    assert shared.forecast_caps() == [(("x", "y"), 300.0)]
    # with an output limit as well, the tighter one holds
    both = {**fixed, "s": ("system", "Balcony", {**fixed["s"][2], "output_limit_w": 250})}
    assert inst.build({"x": ["pv1"], "y": ["pv2"]}, systems=sy.systems_of(both)).forecast_caps() == [(("x", "y"), 250.0)]
    # another regulation, or a stray power, holds nothing
    load = {**fixed, "s": ("system", "Balcony", {**fixed["s"][2], "regulation": "load"})}
    assert inst.build({"x": ["pv1"], "y": ["pv2"]}, systems=sy.systems_of(load)).caps == ()
    # with a battery: an outlet where its power is known, and charging at its maximum holds PV back
    battery = {**fixed, "b": ("battery", "B", {"system": "s", "soc_sensor": "soc", "battery_power": "p.b",
                                               "max_charge_w": 800})}
    systems = sy.systems_of(battery)
    built = inst.build({"x": ["pv1"], "y": ["pv2"]}, {}, systems, {"b": battery["b"][2]}, "free")
    assert built.caps == () and [(o.arrays, o.limit_w) for o in built.outlets] == [(("x", "y"), 300.0)]
    assert sy.charge_curtails(systems, "s")
    status = {e["setting"]: e["status"] for e in sy.effects({"feed_in_mode": "free"}, systems, battery)
              if e["node"] == "s"}
    assert status["fixed_power"] == status["regulation"] == "simplified"
    plain = {e["setting"]: e["status"] for e in sy.effects({"feed_in_mode": "free"}, sy.systems_of(fixed), fixed)
             if e["node"] == "s"}
    assert plain["fixed_power"] == plain["regulation"] == "exact"


def test_an_output_limit_with_a_battery_bounds_the_hours_its_output_reached():
    # a hybrid inverter: 11 kW out, two strings, a DC battery that charges below its maximum
    hybrid = {"s": ("system", "Hybrid", {"name": "Hybrid", "template": "pv_battery", "output_limit_w": 11000}),
              "x": ("array", "X", {"system": "s"}), "y": ("array", "Y", {"system": "s"}),
              "b": ("battery", "B", {"system": "s", "soc_sensor": "soc", "battery_power": "p.b",
                                     "battery_power_invert": True, "max_charge_w": 5000})}
    systems = sy.systems_of(hybrid)
    batteries = {"b": hybrid["b"][2]}
    built = inst.build({"x": ["pv1"], "y": ["pv2"]}, {}, systems, batteries, "free")
    assert built.caps == () and [(o.arrays, o.limit_w) for o in built.outlets] == [(("x", "y"), 11000.0)]
    assert [m.sensor for m in built.meters()] == ["p.b"] and built.outlet_sensors() == ["pv1", "pv2"]
    # hour 0: 13 kW of PV, 2 kW into the battery, 11 kW out: at the limit, although the battery is neither full nor
    # at its maximum. Hour 1: 12 kW of PV, 4 kW into the battery, 8 kW out: free. Hour 2: 10 kW of PV and 1 kW
    # discharged: the controller lowers the discharge before it cuts PV, so it counts as nothing
    peak = {"pv1": {0.0: 6500.0, 3600.0: 6000.0, 7200.0: 5000.0}, "pv2": {0.0: 6500.0, 3600.0: 6000.0, 7200.0: 5000.0}}
    charge = inst.charge_power(built.meters(), {"p.b": {0.0: -2000.0, 3600.0: -4000.0, 7200.0: 1000.0}}, {})
    assert built.output_hours("x", peak, charge, {}, {}) == {0.0} == built.output_hours("y", peak, charge, {}, {})
    assert not any(0.0 in hours for hours in built.battery_hours("x", {}, charge, {}))    # the battery alone misses it
    # kept 5-minute means decide an hour that has all of them: here the output stayed below the limit all hour
    steps = [k * 300.0 for k in range(12)]
    fine_pv = {"pv1": {t: 5000.0 for t in steps}, "pv2": {t: 5000.0 for t in steps}}
    fine_charge = {"p.b": {t: 2000.0 for t in steps}}
    assert built.output_hours("x", peak, charge, fine_pv, fine_charge) == set()
    # with gaps (a plane's sun behind it) the hour goes by its hourly values
    gaps = {s: {t: v for t, v in series.items() if t < 1800.0} for s, series in fine_pv.items()}
    assert built.output_hours("x", peak, charge, gaps, fine_charge) == {0.0}
    # without the battery's power sensor the output is not known
    blind = {**batteries, "b": {k: v for k, v in batteries["b"].items() if k != "battery_power"}}
    assert inst.build({"x": ["pv1"], "y": ["pv2"]}, {}, systems, blind, "free").outlets == ()
    # learning keeps the hour as a lower bound, the backtest leaves it out, the hour table names the limit
    arr = ln.ArrayConfig("x", "X", ("pv1",), model.ArrayGeometry(30, 180, 1000), None)
    history = ln.PvHistory({"pv1": {0.0: 6000.0, 3600.0: 5500.0}}, {}, {}, {}, output={"x": frozenset({0.0})})
    samples, _, floors = ln.array_samples(arr, history, [])
    assert [t for t, _ in samples] == [0.0, 3600.0] and floors == {0.0}
    assert list(btest.usable(arr, history, [])) == [3600.0]


def test_learning_leaves_out_full_hours_and_bounds_hours_at_a_shared_limit():
    arr = ln.ArrayConfig("x", "X", ("pv1",), model.ArrayGeometry(30, 180, 1000), None,
                         caps=((("pv1", "pv2"), 600.0),))
    assert arr.limit_w is None                                          # shared: no limit of its own
    history = ln.PvHistory({"pv1": {0.0: 300.0, 3600.0: 350.0, 7200.0: 100.0}, "pv2": {0.0: 300.0, 3600.0: 100.0}},
                           {}, {}, {}, full={"x": frozenset({3600.0})})
    samples, _, floors = ln.array_samples(arr, history, [])
    assert [t for t, _ in samples] == [0.0, 7200.0] and floors == {0.0}
    alone = ln.ArrayConfig("x", "X", ("pv1",), model.ArrayGeometry(30, 180, 1000), None, caps=((("pv1",), 600.0),))
    assert alone.limit_w == 600.0


def test_subsystems_share_the_output_limit_in_the_battery_forecast():
    shared = ("p", 800.0, ())
    ultra = bt.Battery(2000, 0.5, arrays=("south",), shared=shared)
    pro = bt.Battery(2000, 0.5, max_discharge_w=1200, shared=shared)
    caps = bt.limits([ultra, pro], {"south": {0.0: 1000.0, 3600.0: 300.0}}, [0.0, 3600.0])
    # 1000 W of PV behind 800 W together: 200 W only for the batteries, and they deliver nothing more
    assert caps.capped == {0.0: 200.0} and caps.discharge == {0.0: 0.0, 3600.0: 500.0}


def test_a_pv_only_subsystem_under_a_shared_limit_depends_on_the_other_batteries():
    micro = {**STREAM, "m": ("system", "Micro", {"name": "Micro", "template": "inverter", "parent": "p",
                                                 "regulation": "all"}),
             "balcony": ("array", "Balcony", {"system": "m"})}
    systems = sy.systems_of(micro)
    built = inst.build({"south": ["pv.s"], "balcony": ["pv.b"]}, {}, systems, BATTERIES, "free",
                       max_soc={"bu": 80})
    # the shared 800 W may hold back the micro-inverter once the batteries are full; a limit from an entity counts
    assert set(built.stores_of("balcony")) == {inst.Store("soc.a", 87.0), inst.Store("soc.u", 77.0)}
    effects = {(e["node"], e["setting"]): e for e in sy.effects({}, systems, micro)}
    # zero export (the default) adds nothing: the roof is no part of Stream
    assert effects[("u", "full_learning")]["value"] == 2 and effects[("a", "full_learning")]["value"] == 2


# EcoFlow Stream in three-phase mode: 800 W per phase, shared by the devices on it; three micro-inverters on L1, one
# on L2
PHASED = {"p": ("system", "Stream", {"name": "Stream", "template": "coupled", "regulation": "all",
                                     "output_limit_w": 800, "limit_per_phase": True}),
          **{f"m{i}": ("system", f"Micro {i}", {"name": f"Micro {i}", "template": "inverter", "parent": "p",
                                                "phase": "l2" if i == 4 else "l1"}) for i in range(1, 5)},
          **{f"a{i}": ("array", f"A{i}", {"system": f"m{i}"}) for i in range(1, 5)}}
PHASED_ARRAYS = {f"a{i}": [f"pv{i}"] for i in range(1, 5)}


def test_a_limit_per_phase_is_shared_by_the_devices_on_each_phase():
    built = inst.build(PHASED_ARRAYS, systems=sy.systems_of(PHASED))
    assert [(c.arrays, c.limit_w, c.phase) for c in built.caps] == [(("a1", "a2", "a3"), 800.0, "l1"),
                                                                   (("a4",), 800.0, "l2")]
    # the device alone on L2 has the whole 800 W; the three on L1 share theirs
    assert built.limited_arrays() == {"a4": 800.0} and built.forecast_caps() == [(("a1", "a2", "a3"), 800.0)]
    capped = ct.cap_group({"a1": 400.0, "a2": 400.0, "a3": 400.0, "a4": 700.0}, lambda a: None,
                          built.limited_arrays(), built.forecast_caps())
    assert capped["a4"] == 700.0 and sum(capped[a] for a in ("a1", "a2", "a3")) == pytest.approx(800.0)
    # 1500 W in total is no cut: L1 and L2 each stay below their limit
    peaks = {"pv1": {0.0: 300.0, 3600.0: 200.0}, "pv2": {0.0: 300.0, 3600.0: 200.0},
             "pv3": {0.0: 200.0, 3600.0: 200.0}, "pv4": {0.0: 700.0, 3600.0: 100.0}}
    assert ct.limited_hours(built, "a1", peaks) == {0.0} and ct.limited_hours(built, "a4", peaks) == set()
    cut = ct.cuts(built, ct.Observed({"pv1": ct.Stat(300), "pv2": ct.Stat(300), "pv3": ct.Stat(200),
                                      "pv4": ct.Stat(700)}))
    assert set(cut) == {"a1", "a2", "a3"} and cut["a1"].reason is ct.Reason.OUTPUT_LIMIT and cut["a1"].node == "p"
    effects = {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, sy.systems_of(PHASED), PHASED)}
    assert effects[("p", "output_limit")] == effects[("p", "limit_per_phase")] == effects[("m4", "phase")] == sy.EXACT
    # without "per phase" all four share one 800 W
    total = {**PHASED, "p": ("system", "Stream", {**PHASED["p"][2], "limit_per_phase": False})}
    assert [c.arrays for c in inst.build(PHASED_ARRAYS, systems=sy.systems_of(total)).caps] == [
        ("a1", "a2", "a3", "a4")]


# a three-phase hybrid takes the place of the micro-inverter on L2: a third of its output on each phase
THREE = {**PHASED, "m4": ("system", "Hybrid", {"name": "Hybrid", "template": "inverter", "parent": "p",
                                               "phase": "three"})}


def test_a_three_phase_device_takes_a_third_of_each_phase_limit():
    built = inst.build(PHASED_ARRAYS, systems=sy.systems_of(THREE))
    # L1 holds the three micro-inverters and a third of the hybrid; L2 and L3 only a third of the hybrid each,
    # which L1 already bounds
    assert [(c.arrays, c.limit_w, c.phase, c.shares) for c in built.caps] == [
        (("a1", "a2", "a3", "a4"), 800.0, "l1", (1.0, 1.0, 1.0, pytest.approx(1 / 3)))]
    assert built.array_limit("a4") is None and built.forecast_caps() == [
        (("a1", "a2", "a3", "a4"), 800.0, (1.0, 1.0, 1.0, pytest.approx(1 / 3)))]
    # 1200 W of micro-inverters and 1500 W of the hybrid put 1700 W on L1: everything gives up the same share
    capped = ct.cap_group({"a1": 400.0, "a2": 400.0, "a3": 400.0, "a4": 1500.0}, lambda a: None,
                          built.limited_arrays(), built.forecast_caps())
    assert sum(capped[a] for a in ("a1", "a2", "a3")) + capped["a4"] / 3 == pytest.approx(800.0)
    assert capped["a4"] / 1500.0 == pytest.approx(capped["a1"] / 400.0)
    # alone, the hybrid may reach three times the limit
    assert ct.cap_group({"a4": 2100.0}, lambda a: None, {}, built.forecast_caps()) == {"a4": 2100.0}
    # 600 W of micro-inverters and 600 W of the hybrid reach 800 W on L1; 300 W and 600 W do not
    peaks = {"pv1": {0.0: 300.0, 3600.0: 100.0}, "pv2": {0.0: 200.0, 3600.0: 100.0},
             "pv3": {0.0: 100.0, 3600.0: 100.0}, "pv4": {0.0: 600.0, 3600.0: 600.0}}
    assert ct.limited_hours(built, "a4", peaks) == {0.0} == ct.limited_hours(built, "a1", peaks)
    cut = ct.cuts(built, ct.Observed({"pv1": ct.Stat(300), "pv2": ct.Stat(200), "pv3": ct.Stat(100),
                                      "pv4": ct.Stat(600)}))
    assert set(cut) == {"a1", "a2", "a3", "a4"} and cut["a4"].reason is ct.Reason.OUTPUT_LIMIT
    assert ct.cuts(built, ct.Observed({"pv1": ct.Stat(300), "pv2": ct.Stat(200), "pv3": ct.Stat(100),
                                       "pv4": ct.Stat(300)})) == {}
    effects = {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, sy.systems_of(THREE), THREE)}
    assert effects[("p", "output_limit")] == effects[("m4", "phase")] == effects[("m1", "phase")] == sy.EXACT


def test_three_phase_devices_alone_share_three_times_the_phase_limit():
    subs = {**{k: v for k, v in THREE.items() if k not in ("m1", "m2", "m3", "a1", "a2", "a3")},
            "m3": ("system", "Hybrid 2", {"name": "Hybrid 2", "template": "inverter", "parent": "p", "phase": "three"}),
            "a3": ("array", "A3", {"system": "m3"})}
    arrays = {"a3": ["pv3"], "a4": ["pv4"]}
    built = inst.build(arrays, systems=sy.systems_of(subs))
    assert [(set(c.arrays), c.phase) for c in built.caps] == [({"a3", "a4"}, "three")]
    capped = ct.cap_group({"a3": 1500.0, "a4": 1500.0}, lambda a: None, {}, built.forecast_caps())
    assert sum(capped.values()) == pytest.approx(2400.0)
    # one alone has three times the limit as its own
    alone = {k: v for k, v in subs.items() if k not in ("m3", "a3")}
    assert inst.build({"a4": ["pv4"]}, systems=sy.systems_of(alone)).array_limit("a4") == pytest.approx(2400.0)
    # learning sees the same: by its sensors, with its share
    arr = ln.ArrayConfig("a4", "A4", ("pv4",), model.ArrayGeometry(30, 180, 3000), None,
                         caps=((("pv4",), 800.0, (1 / 3,)),))
    assert arr.limit_w == pytest.approx(2400.0)
    history = ln.PvHistory({"pv4": {0.0: 2390.0, 3600.0: 1000.0}}, {}, {}, {})
    assert ln.array_samples(arr, history, [])[2] == {0.0}


def test_a_device_without_a_phase_stays_out_of_the_phase_limits():
    # how much of a phase's limit it takes is not known: the phases stay an upper bound of the others, simplified
    subs = {**PHASED, "m4": ("system", "Hybrid", {"name": "Hybrid", "template": "inverter", "parent": "p"})}
    built = inst.build(PHASED_ARRAYS, systems=sy.systems_of(subs))
    assert [c.arrays for c in built.caps] == [("a1", "a2", "a3")] and built.array_limit("a4") is None
    effects = {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, sy.systems_of(subs), subs)}
    assert effects[("p", "output_limit")] == effects[("m1", "phase")] == sy.SIMPLIFIED
    # a phase without a limit per phase counts for nothing
    total = {**THREE, "p": ("system", "Stream", {**PHASED["p"][2], "limit_per_phase": False})}
    effects = {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, sy.systems_of(total), total)}
    assert effects[("m1", "phase")] == effects[("m4", "phase")] == sy.NOT_YET


def test_a_three_phase_battery_counts_with_a_third_at_the_phase_limits():
    subs = {**THREE, "m4": ("system", "Hybrid", {**THREE["m4"][2], "template": "pv_battery"}),
            "b4": ("battery", "Hybrid battery", {"system": "m4", "soc_sensor": "soc.h", "battery_power": "p.h"})}
    systems = sy.systems_of(subs)
    # the battery forecast bounds the hybrid by three times the phase limit, which holds whatever L1 takes
    assert sy.shared_limit(systems, "m4") == ("p:three", pytest.approx(2400.0), ())
    assert sy.shared_limit(systems, "m1") == ("p:l1", 800.0, ("a2", "a3"))
    built = inst.build(PHASED_ARRAYS, {}, systems, {"b4": subs["b4"][2]}, "free")
    assert built.caps == () and [(o.arrays, o.phase) for o in built.outlets] == [(("a1", "a2", "a3", "a4"), "l1")]
    # L1: 600 W of micro-inverters and a third of the hybrid's 1500 W less the 600 W its battery charged
    peak = {"pv1": {0.0: 300.0, 3600.0: 300.0}, "pv2": {0.0: 200.0, 3600.0: 200.0},
            "pv3": {0.0: 100.0, 3600.0: 100.0}, "pv4": {0.0: 1500.0, 3600.0: 1500.0}}
    charge = {"p.h": {0.0: 900.0, 3600.0: 1200.0}}
    assert built.output_hours("a4", peak, charge, {}, {}) == {0.0} == built.output_hours("a1", peak, charge, {}, {})
    effects = {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, systems, subs)}
    assert effects[("p", "output_limit")] == sy.SIMPLIFIED


def test_a_battery_shares_a_limit_per_phase_only_with_the_devices_on_its_phase():
    subs = {**PHASED, "m1": ("system", "Ultra", {"name": "Ultra", "template": "pv_battery", "parent": "p",
                                                "phase": "l1"}),
            "b1": ("battery", "Ultra battery", {"system": "m1", "soc_sensor": "soc.u", "battery_power": "p.u"})}
    systems = sy.systems_of(subs)
    assert sy.shared_limit(systems, "m1") == ("p:l1", 800.0, ("a2", "a3"))
    # the battery is full: it may hold back the devices on L1 through their shared limit, not the one on L2
    assert set(sy.curtailed_arrays(systems)["m1"]) == {"a1", "a2", "a3"}
    built = inst.build(PHASED_ARRAYS, {}, systems, {"b1": subs["b1"][2]}, "free")
    assert [c.arrays for c in built.caps] == [("a4",)]
    assert [(set(o.arrays), o.phase) for o in built.outlets] == [({"a1", "a2", "a3"}, "l1")]
    assert built.stores_of("a4") == ()
    effects = {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, systems, subs)}
    assert effects[("p", "output_limit")] == sy.SIMPLIFIED
    caps = bt.output_ceilings([bt.Battery(2000, 0.5, arrays=("a1",), shared=sy.shared_limit(systems, "m1"))])
    assert caps == [(("a1", "a2", "a3"), 800.0)]


def test_a_battery_charging_at_its_maximum_counts_like_a_full_one_where_the_rest_cannot_go_out():
    power = {**STREAM, "bu": ("battery", "Ultra battery", {"system": "u", "soc_sensor": "soc.u", "max_soc": 100,
                                                          "battery_power": "p.u", "max_charge_w": 1000}),
             "ba": ("battery", "AC Pro battery", {"system": "a", "soc_sensor": "soc.a", "battery_power": "p.a",
                                                  "battery_power_invert": True, "max_charge_w": 500})}
    systems = sy.systems_of(power)
    batteries = {k: v[2] for k, v in power.items() if v[0] == "battery"}
    built = inst.build({"south": ["pv.s"], "roof": ["pv.r"]}, {}, systems, batteries, "free")
    assert [c.sensor for c in built.chargers()] == ["p.a", "p.u"]
    # an inverted sensor reads charging as negative; kW to W
    means = inst.charge_power(built.chargers(), {"p.u": {0.0: 0.9, 3600.0: 0.9}, "p.a": {0.0: -0.45, 7200.0: -0.45}},
                              {"p.u": 1000.0, "p.a": 1000.0})
    assert means == {"p.u": {0.0: 900.0, 3600.0: 900.0}, "p.a": {0.0: 450.0, 7200.0: 450.0}}
    # both at their maximum: nothing takes more; the Ultra alone at it sends the rest to the AC Pro
    assert built.battery_hours("south", {}, means, {}) == (set(), {0.0}, set())
    assert built.battery_hours("roof", {}, means, {}) == (set(), set(), set())
    assert ct.cuts(built, ct.Observed({"pv.s": ct.Stat(900)}, charging={"p.u": 990.0})) == {}
    cut = ct.cuts(built, ct.Observed({"pv.s": ct.Stat(900)}, charging={"p.u": 990.0, "p.a": 490.0}))
    assert cut["south"].reason is ct.Reason.CHARGE_LIMIT and cut["south"].fixed and cut["south"].node == "p.u"
    # its own PV cannot reach the maximum (600 W of inputs, 1000 W of charge power): what it charges beyond that
    # comes from elsewhere, so it holds none of the own PV back
    small = inst.build({"south": ["pv.s"], "roof": ["pv.r"]}, {"pv.s": 600}, systems, batteries, "free")
    assert small.battery_hours("south", {}, means, {}) == (set(), set(), set())
    # learning keeps the hour as a lower bound instead of leaving it out
    arr = ln.ArrayConfig("south", "South", ("pv.s",), model.ArrayGeometry(30, 180, 1000), None)
    history = ln.PvHistory({"pv.s": {0.0: 900.0, 3600.0: 400.0}}, {}, {}, {}, charge={"south": frozenset({0.0})})
    samples, _, floors = ln.array_samples(arr, history, [])
    assert [t for t, _ in samples] == [0.0, 3600.0] and floors == {0.0}
    # delivering everything without a limit, the rest goes out: charging at its maximum curtails nothing
    free = {**power, "p": ("system", "Stream", {"name": "Stream", "template": "coupled", "regulation": "all"})}
    assert inst.build({"south": ["pv.s"]}, {}, sy.systems_of(free), batteries, "free").chargers() == []
    # under the household's zero export it holds the export at zero: the rest cannot go out
    assert [c.sensor for c in inst.build({"south": ["pv.s"]}, {}, sy.systems_of(free), batteries, "none").chargers()]         == ["p.u"]
    # unless it feeds the rest in anyway (its deviation)
    export = {**free, "p": ("system", "Stream", {**free["p"][2], "own_feed_in": "export"})}
    assert inst.build({"south": ["pv.s"]}, {}, sy.systems_of(export), batteries, "none").chargers() == []
    effects = {(e["node"], e["setting"]): e for e in sy.effects({"feed_in_mode": "free"}, systems, power)}
    assert effects[("u", "charge_learning")]["status"] == sy.SIMPLIFIED and effects[("u", "charge_learning")]["value"] == 1000
    unknown = {(e["node"], e["setting"]): e for e in sy.effects({"feed_in_mode": "free"}, systems, STREAM)}
    assert unknown[("u", "charge_learning")]["status"] == sy.NOT_YET


def test_the_charge_maximum_is_read_from_means_not_from_spikes():
    power = {**{k: v for k, v in STREAM.items() if k not in ("a", "ba")},
             "bu": ("battery", "Ultra battery", {"system": "u", "soc_sensor": "soc.u",
                                                 "battery_power": "p.u", "max_charge_w": 1000})}
    systems = sy.systems_of(power)
    batteries = {k: v[2] for k, v in power.items() if v[0] == "battery"}
    built = inst.build({"south": ["pv.s"]}, {}, systems, batteries, "free")
    h = 3600.0
    # hours known only by their mean: from 85 % at the maximum, from 70 % unsure, below free
    hourly = {"p.u": {0.0: 860.0, h: 750.0, 2 * h: 690.0, 3 * h: 400.0}}
    assert built.battery_hours("south", {}, hourly, {}) == (set(), {0.0}, {h})
    # with kept 5-minute means they decide: one period at the maximum makes the hour a lower bound, whatever the
    # hourly mean; an hour whose periods all stay below is free even with a high mean
    fine = {"p.u": {3 * h + 600: 960.0, 3 * h + 900: 300.0, 0.0: 900.0, 300.0: 900.0}}
    assert built.battery_hours("south", {}, hourly, fine) == (set(), {3 * h}, {h})
    # learning leaves an unsure hour out, as one with a full battery; the backtest too
    arr = ln.ArrayConfig("south", "South", ("pv.s",), model.ArrayGeometry(30, 180, 1000), None)
    history = ln.PvHistory({"pv.s": {0.0: 900.0, h: 400.0, 2 * h: 500.0}}, {}, {}, {},
                           charge={"south": frozenset({0.0})}, unsure={"south": frozenset({h})})
    samples, _, floors = ln.array_samples(arr, history, [])
    assert [t for t, _ in samples] == [0.0, 2 * h] and floors == {0.0}
    assert set(btest.usable(arr, history, [])) == {2 * h}


SHARED = {"s": ("system", "Inverter", {"name": "Inverter", "template": "inverter", "output_limit_w": 900}),
          "a": ("array", "A", {"system": "s"}), "b": ("array", "B", {"system": "s"})}
SHARED_INST = inst.build({"a": ["pv1", "pv2"], "b": ["pv3"]}, systems=sy.systems_of(SHARED))


def test_a_shared_limit_caps_the_sum_at_every_step_and_shares_the_cut_by_power():
    east, west = [400.0, 300.0, 200.0, 100.0], [100.0, 200.0, 300.0, 400.0]     # mean 250 each
    profiles = {"e": east, "w": west}
    # the sum is 500 at every step: under 500 nothing changes, not even by rounding
    assert ct.cap_group({"e": 250.0, "w": 250.0}, profiles.get, {}, [(("e", "w"), 500.0)]) == {"e": 250.0, "w": 250.0}
    out = ct.cap_group({"e": 500.0, "w": 250.0}, profiles.get, {}, [(("e", "w"), 900.0)])
    # e at 800, 600, 400, 200 and w at 100, 200, 300, 400: only the first step (900) is not above; at the second
    # 800 of 600 + 200: e gives up 3/4 of the cut
    steps_e = [800.0, 600.0, 400.0, 200.0]
    steps_w = [100.0, 200.0, 300.0, 400.0]
    capped = [(x, y) if x + y <= 900 else (x * 900 / (x + y), y * 900 / (x + y)) for x, y in zip(steps_e, steps_w)]
    assert abs(out["e"] - sum(x for x, _ in capped) / 4) < 1e-9 and abs(out["w"] - sum(y for _, y in capped) / 4) < 1e-9
    assert out["e"] + out["w"] <= 900 + 1e-9
    # own limits alone are cap_hour; an array without a profile counts with its mean at every step
    ramp = [0.0, 100.0, 200.0, 300.0, 400.0, 500.0]
    assert ct.cap_group({"x": 250.0}, {"x": ramp}.get, {"x": 300.0}, []) == {"x": ct.cap_hour(250.0, 300.0, ramp)}
    flat = ct.cap_group({"x": 600.0, "y": 600.0}, {"x": ramp}.get, {}, [(("x", "y"), 900.0)])
    assert abs(flat["x"] + flat["y"] - (sum(min(x * 2.4 + 600, 900) for x in ramp) / 6)) < 1e-9
    assert ct.cap_group({"x": 0.0, "y": -1.0}, profiles.get, {}, [(("x", "y"), 1.0)]) == {"x": 0.0, "y": -1.0}


def test_a_limit_shared_by_several_arrays_caps_their_forecast_together():
    plain, _, _ = run(10)
    capped, _, _ = run(10, SHARED_INST)
    assert capped.limits == {} and capped.caps == [(("a", "b"), 900.0)] and capped.capped == {"a", "b"}
    assert max(plain.forecast[None].values()) > 900
    for name in ("forecast", "day_ahead", "expected"):
        series = getattr(capped, name)
        assert max(series[None].values()) <= 900 + 1e-6
        assert capped.uncapped[name][None] == getattr(plain, name)[None]
    for t in capped.held["a"]:
        assert capped.held["a"][t] + capped.held["b"].get(t, 0.0) <= 900 + 1e-6
    # each array keeps its share: neither is cut below what the other leaves it, and below the limit nothing changes
    for t, v in plain.forecast[None].items():
        if v <= 900 * 0.8:
            assert capped.forecast["a"][t] == plain.forecast["a"][t] and capped.forecast["b"][t] == plain.forecast["b"][t]
        assert capped.forecast["a"][t] <= plain.forecast["a"][t] + 1e-9 and capped.forecast["b"][t] <= plain.forecast["b"][t] + 1e-9
    assert capped.clear["a"] == plain.clear["a"]


def test_the_band_of_a_shared_limit_stays_below_it():
    band = {"version": 2, "daily": {"all": [-0.3, 0.1, 20]}, "hourly": {"all": [-0.4, 0.1, 200]}}
    now = DAY_START + 9 * 3600
    plain, _, _ = run(9, k=0.5)
    fc.surplus(plain, SITE, band, [], [], now, DAY_END)
    capped, _, _ = run(9, SHARED_INST, k=0.5)
    fc.surplus(capped, SITE, band, [], [], now, DAY_END)
    for t, (lo, hi) in capped.band["hours"].items():
        assert hi <= 900 + 1e-6 and lo <= capped.forecast[None][t] + 1e-6 <= hi + 2e-6
    assert capped.band["days"][1][1] < plain.band["days"][1][1]


def test_a_shared_limit_without_battery_counts_exactly():
    effects = {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, sy.systems_of(SHARED), SHARED)}
    assert effects[("s", "output_limit")] == sy.EXACT


def test_band_learning_leaves_out_hours_whose_sum_reached_a_shared_limit():
    store = {}
    for d in range(50):
        hours = {}
        for h in (11, 12):
            t = DAY_START + d * 86400 + h * 3600
            hours[str(t)] = {"ghi": 800.0, "forecast": {"a": 500.0, "b": 400.0 if h == 12 else 200.0},
                             "actual": {"a": 300.0, "b": 100.0}}
        store[(DAY.date() + timedelta(days=d)).isoformat()] = {"hours": hours}
    kwargs = dict(clear_ghi=lambda ts: 900.0, clear_wh=lambda ts, ids: 1000.0)
    skipped = bd.learn_band(store, **kwargs, caps=[(("a", "b"), 900.0)])
    assert skipped["hourly"]["all"][2] == 50 and skipped["hourly"]["all"][0] == -0.3     # (400 - 700) / 1000


def test_nested_shared_limits_cut_from_the_inside_out():
    flat = {"a": [1.0], "b": [1.0], "c": [1.0]}.get
    out = ct.cap_group({"a": 400.0, "b": 400.0, "c": 600.0}, flat, {}, [(("a", "b", "c"), 1000.0), (("a", "b"), 500.0)])
    # the subsystem first: a and b at 250, then the parent takes 1000 of 1100 off all three
    assert abs(sum(out.values()) - 1000.0) < 1e-9 and abs(out["a"] + out["b"] - 500.0 * 1000 / 1100) < 1e-9


def test_the_archived_model_on_measured_weather_is_capped_by_a_shared_limit():
    t = DAY_START + 12 * 3600
    store = {"2026-06-01": {"hours": {str(t): {"forecast": {"a": 500.0, "b": 400.0}}}}}
    history = ln.PvHistory({"pv1": {t: 300.0}, "pv2": {t: 300.0}, "pv3": {t: 300.0}}, {}, {}, {},
                           {t: 20.0}, {t: 900.0})
    learned = {"a": model.LearnedArray(), "b": model.LearnedArray()}
    ln.record_archive(store, SITE, ARRAYS, learned, history, t + 7200, SHARED_INST)
    measured = store["2026-06-01"]["hours"][str(t)]["measured"]
    assert measured["a"] + measured["b"] <= 900.0 + 0.2
    plain = {"2026-06-01": {"hours": {str(t): {"forecast": {"a": 500.0, "b": 400.0}}}}}
    ln.record_archive(plain, SITE, ARRAYS, learned, history, t + 7200)
    assert sum(plain["2026-06-01"]["hours"][str(t)]["measured"].values()) > 1000.0


def test_a_system_following_the_load_without_battery_counts_held_back_hours_as_at_least():
    subs = {"b": ("system", "Balcony", {"name": "Balcony", "template": "inverter", "regulation": "load"}),
            "r": ("system", "Roof", {"name": "Roof", "template": "inverter", "regulation": "all"}),
            "s": ("system", "Stream", {"name": "Stream", "template": "pv_battery", "regulation": "load"}),
            "bal": ("array", "Balcony", {"system": "b"}), "roof": ("array", "Roof", {"system": "r"}),
            "south": ("array", "South", {"system": "s"}), "bs": ("battery", "Stream battery", {"system": "s"})}
    systems = sy.systems_of(subs)
    # only the system without a battery to take the rest; full power holds nothing back
    assert sy.held_back_arrays(systems) == ("bal",)
    built = inst.build({"bal": ["pv.b"], "roof": ["pv.r"], "south": ["pv.s"]}, {}, systems, {}, "free")
    # the household stopped importing at some time in the hour (export negative): the device may have regulated
    low = {0.0: 400.0, 3600.0: 20.0, 7200.0: -150.0}
    assert built.held_hours("bal", low) == {3600.0, 7200.0} and built.held_hours("roof", low) == set()
    # under zero export full power follows the rule too and holds the export at zero, unless it feeds the rest in
    # anyway
    zero = inst.build({"bal": ["pv.b"], "roof": ["pv.r"], "south": ["pv.s"]}, {}, systems, {}, "none")
    assert zero.held_hours("roof", low) == {3600.0, 7200.0}
    assert sy.held_back_arrays(systems, {"feed_in_mode": "none"}) == ("bal", "roof")
    export = {**subs, "r": ("system", "Roof", {**subs["r"][2], "own_feed_in": "export"})}
    assert sy.held_back_arrays(sy.systems_of(export), {"feed_in_mode": "none"}) == ("bal",)
    # a subsystem whose sibling has a battery under the same control: that battery takes the rest
    coupled = {**subs, "p": ("system", "Stream", {"name": "Stream", "template": "coupled", "regulation": "load"}),
               "b": ("system", "Balcony", {"name": "Balcony", "template": "inverter", "parent": "p"}),
               "s": ("system", "Ultra", {"name": "Ultra", "template": "pv_battery", "parent": "p"})}
    assert sy.held_back_arrays(sy.systems_of(coupled)) == ()
    arr = ln.ArrayConfig("bal", "Balcony", ("pv.b",), model.ArrayGeometry(30, 180, 800), None)
    history = ln.PvHistory({"pv.b": {0.0: 300.0, 3600.0: 250.0, 7200.0: 200.0}}, {}, {}, {},
                           held={"bal": frozenset({3600.0, 7200.0})})
    samples, _, floors = ln.array_samples(arr, history, [])
    assert [t for t, _ in samples] == [0.0, 3600.0, 7200.0] and floors == {3600.0, 7200.0}
    # the Installation tab: simplified with the grid sensor, not used yet without it
    rows = {(e["node"], e["setting"]): e["status"]
            for e in sy.effects({"grid_power": "sensor.grid", "feed_in_mode": "free"}, systems, subs)}
    assert rows[("b", "regulation")] == sy.SIMPLIFIED and rows[("b", "held_learning")] == sy.SIMPLIFIED
    assert ("r", "held_learning") not in rows and ("s", "held_learning") not in rows
    # under zero export the roof holds the export at zero too, known from the same hours
    rows = {(e["node"], e["setting"]): e["status"]
            for e in sy.effects({"grid_power": "sensor.grid", "feed_in_mode": "none"}, systems, subs)}
    assert rows[("r", "held_learning")] == sy.SIMPLIFIED and rows[("r", "feed_in_rule")] == sy.SIMPLIFIED
    # the backtest leaves such an hour out as a measure of the forecast, like one at a charge ceiling
    assert set(btest.usable(arr, history, [])) == {0.0}
    assert {(e["node"], e["setting"]): e["status"] for e in sy.effects({}, systems, subs)}[("b", "regulation")] \
        == sy.NOT_YET


def test_an_hour_without_a_grid_value_counts_as_held_back():
    subs = {"b": ("system", "Balcony", {"name": "Balcony", "template": "inverter", "regulation": "load"}),
            "bal": ("array", "Balcony", {"system": "b"})}
    built = inst.build({"bal": ["pv.b"]}, {}, sy.systems_of(subs), {}, "free")
    low = {0.0: 400.0, 3600.0: 20.0}
    # a gap in the grid sensor's statistics (7200) may hide a held-back hour: the safe side, as for a full battery
    assert built.held_hours("bal", low, [0.0, 3600.0, 7200.0]) == {3600.0, 7200.0}
    # without hours to judge (no grid sensor) only the measured ones count, as before
    assert built.held_hours("bal", low) == {3600.0}


def test_a_full_battery_is_judged_by_the_upper_limit_that_held_then():
    systems = sy.systems_of(STREAM)
    arrays = {"south": ["pv.s"], "roof": ["pv.r"]}
    batteries = {**BATTERIES, "bu": {**BATTERIES["bu"], "max_soc_entity": "number.limit"}}
    # the limit is 100 % now, it was 80 % until 7200: full from 77 % then, from 97 % since (default margin)
    log = {"bu": [[0.0, 80.0], [7200.0, 100.0]]}
    built = inst.build(arrays, {}, systems, batteries, "free", {"bu": 100.0}, limit_log=log)
    store = next(s for s in built.stores_of("south") if s.sensor == "soc.u")
    assert store.full_pct == 97.0
    assert [store.full_at(t) for t in (-3600.0, 0.0, 3600.0, 7200.0)] == [77.0, 77.0, 77.0, 97.0]
    # an hour in which the limit was lowered counts from the lower one
    lowered = inst.Store("soc.x", 95.0, None, ((0.0, 95.0), (1800.0, 75.0)))
    assert lowered.full_at(0.0) == 75.0
    soc = {"soc.u": {3600.0: 78.0, 10800.0: 78.0}, "soc.a": {3600.0: 89.0, 10800.0: 89.0}}
    assert built.battery_hours("south", soc, {}, {})[0] == {3600.0}
    # without the record every hour goes by today's limit
    plain = inst.build(arrays, {}, systems, batteries, "free", {"bu": 100.0})
    assert plain.battery_hours("south", soc, {}, {})[0] == set()


def test_the_upper_limit_is_recorded_at_each_change():
    log = inst.log_limit([], 100.0, 80.0, 0.0)
    assert log == [[100.0, 80.0]]
    assert inst.log_limit(log, 200.0, 80.0, 0.0) == log
    log = inst.log_limit(log, 300.0, 100.0, 0.0)
    assert log == [[100.0, 80.0], [300.0, 100.0]]
    # entries older than the window go, but the last of them still holds at its start
    assert inst.log_limit(log + [[400.0, 90.0]], 500.0, 90.0, 350.0) == [[300.0, 100.0], [400.0, 90.0]]


def test_hours_with_the_export_at_the_feed_in_limit_count_as_at_least():
    subs = {"r": ("system", "Roof", {"name": "Roof", "template": "inverter", "regulation": "all"}),
            "b": ("system", "Balcony", {"name": "Balcony", "template": "inverter", "regulation": "load"}),
            "roof": ("array", "Roof", {"system": "r"}), "bal": ("array", "Balcony", {"system": "b"})}
    systems = sy.systems_of(subs)
    # 6000 W: an hour counts from 5700 W export on (5 %); 800 W: from 700 W (at least 100 W)
    assert inst.limit_threshold(6000) == -5700 and inst.limit_threshold(800) == -700
    built = inst.build({"roof": ["pv.r"], "bal": ["pv.b"]}, {}, systems, {}, "limited",
                       export_limit=(("roof", "bal"), 6000))
    low = {0.0: 300.0, 3600.0: 50.0, 7200.0: -5600.0, 10800.0: -5800.0}
    assert built.held_hours("roof", low) == {10800.0}
    # the balcony also follows the load: the threshold that marks more hours wins
    assert built.held_hours("bal", low) == {3600.0, 7200.0, 10800.0}
    plain = inst.build({"roof": ["pv.r"]}, {}, systems, {}, "limited")
    assert plain.held_hours("roof", low) == set() and "roof" not in plain.held
    # an hour without a grid value counts only where the household's PV could reach the limit: the export never
    # exceeds it; the balcony follows the load, so every gap may hide a held-back hour there
    hours, peak = [14400.0, 18000.0, 21600.0], {14400.0: 5000.0, 18000.0: 6100.0}
    assert built.missing_grid("roof", low, hours, peak) == {18000.0, 21600.0}
    assert built.missing_grid("bal", low, hours, peak) == set(hours)
    assert built.held_hours("roof", low, hours, peak) == {10800.0, 18000.0, 21600.0}


def test_two_balancing_devices_curtail_only_when_neither_battery_takes_more():
    # two PV devices with a battery each under one control, each with two 500 W inputs, 1050 W of charge power
    # and an 800 W output
    subs = {"p": ("system", "Pair", {"name": "Pair", "template": "coupled", "regulation": "load", "balance": True}),
            "x": ("system", "X", {"name": "X", "template": "pv_battery", "parent": "p", "output_limit_w": 800,
                                  "charges_from": "own_pv"}),
            "y": ("system", "Y", {"name": "Y", "template": "pv_battery", "parent": "p", "output_limit_w": 800,
                                  "charges_from": "own_pv"}),
            "ax": ("array", "AX", {"system": "x"}), "ay": ("array", "AY", {"system": "y"}),
            "bx": ("battery", "BX", {"system": "x", "soc_sensor": "soc.x", "battery_power": "p.x", "max_charge_w": 1050}),
            "by": ("battery", "BY", {"system": "y", "soc_sensor": "soc.y", "battery_power": "p.y", "max_charge_w": 1050})}
    batteries = {k: v[2] for k, v in subs.items() if v[0] == "battery"}
    arrays = {"ax": ["pv.x1", "pv.x2"], "ay": ["pv.y1", "pv.y2"]}
    limits = {s: 500 for group in arrays.values() for s in group}
    built = inst.build(arrays, limits, sy.systems_of(subs), batteries, "none")
    h = 3600.0
    # Y charges at its maximum, partly from X's PV; X's battery has room: neither array is curtailed, whatever the
    # other battery does, since 1000 W of PV never fill 1050 W of charge power
    charging = {"p.y": {0.0: 1040.0}, "p.x": {0.0: 70.0, h: 1040.0}}
    assert built.battery_hours("ax", {}, charging, {}) == (set(), set(), set())
    assert built.battery_hours("ay", {}, charging, {}) == (set(), set(), set())
    # X full: its 1000 W of PV get only 800 W out, so it may be curtailed even while Y has room; Y is not
    soc = {"soc.x": {h: 98.0}}
    assert built.battery_hours("ax", soc, {}, {})[0] == {h}
    assert built.battery_hours("ay", soc, {}, {})[0] == set()
    # with room for all of it on the way out, X full still sends everything to Y: only both full curtail
    wide = {**subs, "x": ("system", "X", {**subs["x"][2], "output_limit_w": 1200})}
    open_ = inst.build(arrays, limits, sy.systems_of(wide), batteries, "none")
    assert open_.battery_hours("ax", soc, {}, {})[0] == set()
    assert open_.battery_hours("ax", {**soc, "soc.y": {h: 99.0}}, {}, {})[0] == {h}
    # X full while Y charges at its maximum: nothing takes more, and a full battery took part
    assert open_.battery_hours("ax", soc, {"p.y": {h: 1040.0}}, {}) == ({h}, set(), set())


def test_another_battery_without_a_known_charge_power_leaves_the_hour_out():
    subs = {"p": ("system", "Pair", {"name": "Pair", "template": "coupled", "regulation": "load", "balance": True}),
            "x": ("system", "X", {"name": "X", "template": "pv_battery", "parent": "p", "charges_from": "own_pv"}),
            "y": ("system", "Y", {"name": "Y", "template": "ac_battery", "parent": "p", "charges_from": "house"}),
            "ax": ("array", "AX", {"system": "x"}),
            "bx": ("battery", "BX", {"system": "x", "soc_sensor": "soc.x", "battery_power": "p.x", "max_charge_w": 1000}),
            "by": ("battery", "BY", {"system": "y", "soc_sensor": "soc.y"})}
    batteries = {k: v[2] for k, v in subs.items() if v[0] == "battery"}
    built = inst.build({"ax": ["pv.x"]}, {}, sy.systems_of(subs), batteries, "none")
    h = 3600.0
    # X at its maximum; Y may be at its own, nobody knows: left out, neither exact nor a lower bound
    assert built.battery_hours("ax", {}, {"p.x": {0.0: 990.0}}, {}) == (set(), set(), {0.0})
    # Y full: nothing takes more, and a full battery took part
    assert built.battery_hours("ax", {"soc.y": {h: 99.0}}, {"p.x": {h: 990.0}}, {}) == ({h}, set(), set())
    # X with room: free, whatever Y does
    assert built.battery_hours("ax", {"soc.y": {h: 99.0}}, {"p.x": {h: 100.0}}, {}) == (set(), set(), set())


def test_quarter_hours_of_a_capped_hour_stay_under_the_limit():
    for installation, members, limit in ((LIMITED, ("a",), 400.0), (SHARED_INST, ("a", "b"), 900.0)):
        capped, _, _ = run(10, installation)
        for name in ("forecast", "day_ahead", "expected"):
            quarters = capped.quarters[name]
            for t, wh in getattr(capped, name)["a"].items():
                assert abs(sum(quarters["a"][t + i * 900] for i in range(4)) - wh) < 1e-6
            for t in quarters["a"]:
                assert sum(quarters[sid][t] for sid in members) <= limit / 4 + 1e-6


def test_measured_hours_at_the_limit_stay_under_it_in_quarter_hours():
    t = DAY_START + 11 * 3600
    for installation, actual, members, limit in ((LIMITED, {"a": {t: 400.0}}, ("a",), 400.0),
                                                 (SHARED_INST, {"a": {t: 600.0}, "b": {t: 300.0}}, ("a", "b"), 900.0)):
        capped, _, _ = run(14, installation, actual)
        quarters = capped.quarters["expected"]
        assert capped.expected["a"][t] == actual["a"][t]
        assert abs(sum(quarters["a"][t + i * 900] for i in range(4)) - actual["a"][t]) < 1e-6
        for i in range(4):
            assert sum(quarters[sid][t + i * 900] for sid in members) <= limit / 4 + 1e-6


def test_a_full_battery_counts_only_where_the_output_met_the_next_ceiling():
    # a hybrid inverter with its battery, delivering everything, as one system
    subs = {"h": ("system", "Hybrid", {"name": "Hybrid", "template": "pv_battery", "regulation": "all"}),
            "roof": ("array", "Roof", {"system": "h"}),
            "bh": ("battery", "Battery", {"system": "h", "soc_sensor": "soc", "max_soc": 100})}
    systems = sy.systems_of(subs)
    batteries = {"bh": subs["bh"][2]}
    h = 3600.0
    soc = {"soc": {0.0: 99.0, h: 99.0, 2 * h: 99.0}}
    low = {0.0: 300.0, h: 40.0, 2 * h: -2000.0}
    # free feed-in, no output limit: the rest goes out, the full hours are as exact as any
    free = inst.build({"roof": ["pv.r"]}, {}, systems, batteries, "free", grid=True)
    assert free.after == {"roof": None}
    assert free.battery_hours("roof", soc, {}, {}, low)[0] == set()
    # zero export: only the hours in which the household stopped importing; one without a grid value counts
    zero = inst.build({"roof": ["pv.r"]}, {}, systems, batteries, "none", grid=True)
    assert zero.battery_hours("roof", soc, {}, {}, low)[0] == {h, 2 * h}
    assert zero.battery_hours("roof", {"soc": {3 * h: 99.0}}, {}, {}, low)[0] == {3 * h}
    # without the grid sensor nothing tells them apart: every full hour stays out
    blind = inst.build({"roof": ["pv.r"]}, {}, systems, batteries, "none")
    assert "roof" not in blind.after and blind.battery_hours("roof", soc, {}, {}, low)[0] == {0.0, h, 2 * h}
    # the household's feed-in limit: the hours with the export at it
    limited = inst.build({"roof": ["pv.r"]}, {}, systems, batteries, "limited", export_limit=(("roof",), 1800.0),
                         grid=True)
    assert limited.battery_hours("roof", soc, {}, {}, low)[0] == {2 * h}
    # an output limit with the battery below it: measured by output_hours (a lower bound) where the battery's power
    # sensor is known, else every full hour stays out
    capped = {**subs, "h": ("system", "Hybrid", {**subs["h"][2], "output_limit_w": 5000})}
    unknown = inst.build({"roof": ["pv.r"]}, {}, sy.systems_of(capped), batteries, "free", grid=True)
    assert unknown.battery_hours("roof", soc, {}, {}, low)[0] == {0.0, h, 2 * h}
    metered = {"bh": {**batteries["bh"], "battery_power": "p.h"}}
    known = inst.build({"roof": ["pv.r"]}, {}, sy.systems_of(capped), metered, "free", grid=True)
    charge = {t: 0.0 for t in soc["soc"]}
    assert known.after == {"roof": None} and known.battery_hours("roof", soc, {"p.h": charge}, {}, low)[0] == set()
    assert known.battery_hours("roof", soc, {}, {"p.h": {t + 300: 0.0 for t in charge}}, low)[0] == set()
    # an hour without its value: nobody knows whether the limit was met, so it stays out
    assert known.battery_hours("roof", soc, {"p.h": {h: 0.0}}, {}, low)[0] == {0.0, 2 * h}
    # a deviation decides over the household's rule: "never feeds in" holds the output at the load
    never = {**subs, "h": ("system", "Hybrid", {**subs["h"][2], "own_feed_in": "never"})}
    held = inst.build({"roof": ["pv.r"]}, {}, sy.systems_of(never), batteries, "free", grid=True)
    assert held.battery_hours("roof", soc, {}, {}, low)[0] == {h, 2 * h}
    # following the load is a ceiling of its own, under free feed-in too, unless it feeds the rest in anyway
    load = {**subs, "h": ("system", "Hybrid", {**subs["h"][2], "regulation": "load"})}
    follows = inst.build({"roof": ["pv.r"]}, {}, sy.systems_of(load), batteries, "free", grid=True)
    assert follows.battery_hours("roof", soc, {}, {}, low)[0] == {h, 2 * h}
    passes = {**subs, "h": ("system", "Hybrid", {**subs["h"][2], "regulation": "load", "own_feed_in": "export"})}
    assert inst.build({"roof": ["pv.r"]}, {}, sy.systems_of(passes), batteries, "free", grid=True).after == {"roof": None}
    # the Installation tab: exact with nothing after the battery, simplified where it is judged by measurement
    rows = {(e["node"], e["setting"]): e["status"] for e in sy.effects({"feed_in_mode": "free"}, systems, subs)}
    assert rows[("h", "full_learning")] == sy.EXACT
    rows = {(e["node"], e["setting"]): e["status"] for e in sy.effects({"feed_in_mode": "none"}, systems, subs)}
    assert rows[("h", "full_learning")] == sy.SIMPLIFIED
