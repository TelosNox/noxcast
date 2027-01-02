"""Load forecast: base load without consumers, median profile per day type, decaying correction."""
from datetime import datetime, timedelta, timezone

from conftest import load

lf = load("load")

H = 3600.0
UTC = timezone.utc
MONDAY = datetime(2026, 10, 5, tzinfo=UTC).timestamp()


def days(n, w_of_hour, start=MONDAY):
    return {start + d * 86400 + h * H: w_of_hour(d, h) for d in range(n) for h in range(24)}


def test_base_series_removes_consumers_and_drops_unknown_hours():
    load_ = {0.0: 500.0, H: 900.0, 2 * H: 400.0, 3 * H: 300.0}
    washer = {H: 600.0, 3 * H: 0.0}                     # missing at 2 H after its first value
    late = {3 * H: 50.0}                                 # did not exist before 3 H
    out = lf.base_series(load_, [washer, late])
    assert out == {0.0: 500.0, H: 300.0, 3 * H: 250.0}


def test_profile_is_median_per_day_type():
    # weekdays 200 W at noon, one weekday with a 3 kW spike; weekends 600 W
    series = days(28, lambda d, h: (600.0 if d % 7 >= 5 else (3000.0 if d == 2 and h == 12 else 200.0)))
    p = lf.learn_profile(series, UTC, MONDAY + 28 * 86400)
    assert p.at(MONDAY + 12 * H, UTC) == 200.0          # spike does not bend the median
    assert p.at(MONDAY + 5 * 86400 + 12 * H, UTC) == 600.0
    assert p.days == 28


def test_base_profile_is_the_mean_of_the_last_days_of_each_type():
    until = MONDAY + 42 * 86400
    at = lambda p, d: p.at(until + d * 86400 + 12 * H, UTC)                     # noqa: E731 – d 0: Monday, 5: Saturday
    # a change eleven days ago is all there is: the last 5 workdays and 2 weekend days lie behind it
    changed = days(42, lambda d, h: (900.0 if d % 7 >= 5 else 500.0) if d >= 31 else 200.0)
    p = lf.learn_base_profile(changed, UTC, until)
    assert at(p, 0) == 500.0 and at(p, 5) == 900.0 and p.days == 7
    # a run on one workday counts with its share instead of not at all
    once = days(42, lambda d, h: 1200.0 if d == 37 and h == 12 else 200.0)
    assert at(lf.learn_base_profile(once, UTC, until), 0) == 400.0
    assert at(lf.learn_profile(once, UTC, until), 0) == 200.0
    # missing days: the ones before them step in
    gap = {t: w for t, w in changed.items() if not 35 <= (t - MONDAY) // 86400 < 40}
    assert at(lf.learn_base_profile(gap, UTC, until), 0) == 320.0               # 2 new, 3 old workdays
    # a new installation without a weekend yet: the mean over all days
    start = lf.learn_base_profile(days(4, lambda d, h: 300.0), UTC, MONDAY + 4 * 86400)
    assert start.cells[lf.WEEKEND][12] is None and start.at(MONDAY + 5 * 86400, UTC) == 300.0
    # two days are enough for every day type: half a load forecast would read as a battery that is not needed
    start = lf.learn_base_profile(days(2, lambda d, h: 300.0), UTC, MONDAY + 2 * 86400)
    assert all(start.at(MONDAY + d * 86400, UTC) == 300.0 for d in range(7))


def test_base_profile_with_the_day_types_of_an_entity():
    # an input_select: every other workday is home office; the holiday seen once falls back to all days
    until = MONDAY + 42 * 86400
    first = datetime.fromtimestamp(MONDAY, UTC).date()
    types = {first + timedelta(days=d): "Holiday" if d == 41 else "Home office" if d % 2 else "Office" for d in range(42)}
    zone = lf.DayTypeZone(UTC, types)
    p = lf.learn_base_profile(days(42, lambda d, h: 800.0 if d % 2 else 200.0), zone, until)
    assert p.cells["Home office"][12] == 800.0 and p.cells["Office"][12] == 200.0
    assert p.cells["Holiday"][12] is None and p.fallback[12] is not None


def test_a_sustained_load_in_the_profile_is_not_added_again():
    # an air conditioner that has been running for eleven days is in the profile and in its floor
    until = MONDAY + 42 * 86400
    series = days(42, lambda d, h: 1000.0 if d >= 31 else 200.0)
    now = until + 12 * H
    floor = {now - i * H: 1000.0 for i in range(1, 6)}
    assert lf.sustained(floor, lf.learn_base_profile(series, UTC, until), UTC, now) == (0.0, None)
    assert lf.sustained(floor, lf.learn_profile(series, UTC, until), UTC, now)[0] == 800.0


def test_profile_falls_back_to_all_days():
    series = days(2, lambda d, h: 300.0)                 # two weekdays only: cells have too few values
    p = lf.learn_profile(series, UTC, MONDAY + 7 * 86400)
    assert p.cells[lf.WORKDAY][10] is None and p.at(MONDAY + 10 * H, UTC) is None
    series = days(7, lambda d, h: 300.0)
    p = lf.learn_profile(series, UTC, MONDAY + 7 * 86400)
    assert p.cells[lf.WEEKEND][10] is None and p.at(MONDAY + 5 * 86400 + 10 * H, UTC) == 300.0


def test_correction_is_clamped_and_decays_towards_one():
    p = lf.learn_profile(days(28, lambda d, h: 200.0), UTC, MONDAY + 28 * 86400)
    now = MONDAY + 28 * 86400 + 14 * H + 600
    recent = {now - now % H - i * H: 300.0 for i in range(1, 5)}
    k = lf.correction(recent, p, UTC, now)
    assert k == lf.K_MAX                                  # 1.5 clamped
    near, far = lf.k_at(k, now, now - now % H + H), lf.k_at(k, now, now - now % H + 8 * H)
    assert near > far > 1.0 and far - 1 < 0.01


def test_correction_needs_two_hours():
    p = lf.learn_profile(days(28, lambda d, h: 200.0), UTC, MONDAY + 28 * 86400)
    now = MONDAY + 28 * 86400 + 14 * H
    assert lf.correction({now - H: 400.0}, p, UTC, now) == 1.0


def test_sustained_load_needs_a_raised_floor_for_hours():
    until = MONDAY + 28 * 86400
    fp = lf.learn_profile(days(28, lambda d, h: 150.0), UTC, until)
    now = until + 12 * H + 600
    hour = now - now % H
    hot = {hour - i * H: 850.0 for i in range(1, 4)}
    hot[hour - 2 * H] = 0.0                              # one dropout does not end it (median of 3)
    hot[hour - 4 * H] = 700.0
    w, since = lf.sustained(hot, fp, UTC, now)
    assert w == 700.0 and since == hour - 4 * H
    short = {hour - H: 900.0, hour - 2 * H: 150.0, hour - 3 * H: 150.0}   # an event: floor raised one hour
    assert lf.sustained(short, fp, UTC, now) == (0.0, None)
    small = {hour - i * H: 280.0 for i in range(1, 4)}  # below max(150 W, 30 %)
    assert lf.sustained(small, fp, UTC, now) == (0.0, None)


def test_sustained_load_in_the_afternoon_needs_four_hours():
    until = MONDAY + 28 * 86400
    fp = lf.learn_profile(days(28, lambda d, h: 150.0), UTC, until)
    now = until + 16 * H + 600
    hour = now - now % H
    three = {hour - i * H: 900.0 for i in range(1, 4)}
    assert lf.sustained(three, fp, UTC, now) == (0.0, None)         # the fourth hour is unknown
    three[hour - 4 * H] = 150.0
    assert lf.sustained(three, fp, UTC, now)[0] == 750.0           # median of four: 3 of 4 raised


def test_sustained_load_is_added_flat_to_the_remaining_hours():
    until = MONDAY + 28 * 86400
    base = lf.learn_profile(days(28, lambda d, h: 200.0), UTC, until)
    now = until + 12 * H + 600
    fc = lf.forecast(base, [], UTC, now, until + 24 * H, 1.0, None, (500.0, now - 3 * H))
    assert fc.base[until + 23 * H] == 700.0 and fc.sustained == 500.0 and fc.sustained_since == now - 3 * H


def test_flexible_consumer_only_counts_while_running():
    end_learn = MONDAY + 28 * 86400
    base = lf.learn_profile(days(28, lambda d, h: 200.0), UTC, end_learn)
    washer = lf.learn_profile(days(28, lambda d, h: 500.0 if h == 11 else 0.0), UTC, end_learn)
    now = end_learn + 10 * H + 1800
    end = end_learn + 24 * H
    fixed = lf.forecast(base, [lf.Consumer("w", lf.TIMING_FIXED, washer)], UTC, now, end, 1.0)
    flexible = lf.forecast(base, [lf.Consumer("w", lf.TIMING_FLEXIBLE, washer)], UTC, now, end, 1.0)
    running = lf.forecast(base, [lf.Consumer("w", lf.TIMING_FLEXIBLE, washer)], UTC, now, end, 1.0, {"w": lf.Run(2000.0)})
    assert fixed.hours[end_learn + 11 * H] == 700.0
    assert flexible.hours[end_learn + 11 * H] == 200.0
    assert running.hours[end_learn + 10 * H] == 2200.0 and running.hours[end_learn + 11 * H] == 200.0
    assert abs(lf.remaining(flexible.hours, now, end) - (0.5 * 200 + 13 * 200)) < 1e-6


def test_backtest_leaves_flexible_consumers_out_on_both_sides():
    # base 500 W, a wallbox of 3 kW from 10 to 15 h every day: the forecast never holds it, so it is no error of it
    wallbox = days(60, lambda d, h: 3000.0 if 10 <= h < 15 else 0.0)
    house = {t: 500.0 + w for t, w in wallbox.items()}
    now = MONDAY + 60 * 86400 + 8 * H
    flexible = lf.backtest(house, {"w": wallbox}, {"w": lf.TIMING_FLEXIBLE}, UTC, now)
    assert flexible["cases"] == 42
    assert flexible["mae_kwh"] == flexible["bias_kwh"] == flexible["naive_mae_kwh"] == 0.0
    # a fixed consumer stays in: one that stopped two weeks ago is still expected
    gone = {t: w if t < now - 14 * 86400 else 0.0 for t, w in wallbox.items()}
    fixed = lf.backtest({t: 500.0 + w for t, w in gone.items()}, {"w": gone}, {"w": lf.TIMING_FIXED}, UTC, now)
    assert fixed["bias_kwh"] > 5


def test_backtest_beats_naive_mean_with_a_rare_fixed_consumer():
    # base 200 W; a 2 kW washer ran at noon every third day: the naive mean spreads it over all days
    total = days(60, lambda d, h: 200.0 + (2000.0 if h == 12 and d % 3 == 0 else 0.0))
    washer = days(60, lambda d, h: 2000.0 if h == 12 and d % 3 == 0 else 0.0)
    now = MONDAY + 60 * 86400 + 8 * H
    result = lf.backtest(total, {"w": washer}, {"w": lf.TIMING_FIXED}, UTC, now)
    assert result["cases"] > 0 and result["mae_kwh"] < result["naive_mae_kwh"]


def test_backtest_judges_model_and_naive_mean_on_the_same_cases():
    # no values from 10 to 12 h in the ten days before the last two: the 7-day mean lacks those hours, the 42-day
    # profile does not, so at 6 h neither may count
    now = MONDAY + 60 * 86400
    gap = {t for t in days(60, lambda d, h: 0.0) if 48 * 86400 <= t - MONDAY < 58 * 86400 and 10 <= t % 86400 // H < 12}
    house = {t: w for t, w in days(60, lambda d, h: 100.0 * (1 + d % 2)).items() if t not in gap}
    result = lf.backtest(house, {}, {}, UTC, now)
    # days 46 and 47 in full, ten days with the gap at 12 and 18 h only, day 58 without its case at 6 h (the week
    # before it has no value there), day 59 in full
    assert result["cases"] == 2 * 3 + 10 * 2 + 2 + 3


def test_profile_round_trip():
    p = lf.learn_profile(days(14, lambda d, h: 100.0 + h), UTC, MONDAY + 14 * 86400)
    assert lf.Profile.from_dict(p.as_dict()) == p


def test_program_counts_its_remaining_run():
    end_learn = MONDAY + 28 * 86400
    base = lf.learn_profile(days(28, lambda d, h: 200.0), UTC, end_learn)
    now = end_learn + 10 * H + 1800                      # 10:30, washer runs 120 more minutes at 2 kW
    run = {"w": lf.Run(2000.0, 120)}
    fc = lf.forecast(base, [lf.Consumer("w", lf.TIMING_FLEXIBLE, lf.Profile())], UTC, now, end_learn + 24 * H, 1.0, run)
    parts = fc.consumers["w"]
    assert parts[end_learn + 10 * H] == 2000.0           # whole rest of the running hour
    assert parts[end_learn + 11 * H] == 2000.0
    assert parts[end_learn + 12 * H] == 1000.0           # half of 12:00-13:00
    assert parts[end_learn + 13 * H] == 0.0
    energy = lf.remaining({t: v for t, v in parts.items()}, now, end_learn + 24 * H)
    assert abs(energy - 2000.0 * 2) < 1e-6


def washer_series(n):
    # a 2-hour run (2000 W, then 800 W) at 19:00 on every third day, otherwise off
    return days(n, lambda d, h: (2000.0 if h == 19 else 800.0 if h == 20 else 0.0) if d % 3 == 0 else 0.0)


def test_program_learns_start_rate_and_run_curve():
    until = MONDAY + 42 * 86400
    m = lf.learn_program(washer_series(42), UTC, until)
    assert m.shape == [2000.0, 800.0] and m.runs == 14
    assert m.runs_max == {lf.WORKDAY: 1, lf.WEEKEND: 1}
    assert 0.3 < m.starts[lf.WORKDAY][19] < 0.37 and m.starts[lf.WORKDAY][10] == 0.0
    assert lf.learn_profile(washer_series(42), UTC, until).at(until + 19 * H, UTC) == 0.0   # the median misses it


def test_program_forecast_expects_a_share_of_a_run_and_stops_after_the_daily_maximum():
    until = MONDAY + 42 * 86400                          # a Monday
    c = lf.learned_consumer("washer", lf.TIMING_FIXED, lf.KIND_PROGRAM, washer_series(42), UTC, until)
    now = until + 17 * H
    fc = lf.forecast(lf.Profile(fallback=[100.0] * 24), [c], UTC, now, until + 86400, 1.0)
    rate = c.program.starts[lf.WORKDAY][19]
    assert abs(fc.consumers["washer"][until + 19 * H] - round(rate * 2000, 1)) < 0.2
    assert abs(fc.consumers["washer"][until + 20 * H] - round(rate * 800, 1)) < 0.2
    c.runs_today = 1                                     # today's run is done: no further start expected
    fc = lf.forecast(lf.Profile(fallback=[100.0] * 24), [c], UTC, now, until + 86400, 1.0)
    assert fc.consumers["washer"][until + 19 * H] == 0.0


def test_runs_since_counts_blocks_that_started_today():
    s = {0.0: 500.0, H: 500.0, 3 * H: 400.0, 5 * H: 10.0}
    assert lf.runs_since(s, 0.0) == 2 and lf.runs_since(s, 2 * H) == 1
    assert lf.runs_since(s, 0.0, 4 * H + 60, running=True) == 1      # the run in the last hour is still going


def pc_series(n):
    # on from 18 to 23 on workdays at 150 W, off at weekends
    return days(n, lambda d, h: 150.0 if d % 7 < 5 and 18 <= h < 23 else 5.0)


def test_session_runs_until_the_learned_end_when_on():
    until = MONDAY + 42 * 86400
    m = lf.learn_session(pc_series(42), UTC, until)
    assert m.power == 150.0 and m.remaining[20] == 3.0 and m.p_on[lf.WORKDAY][20] == 1.0 and m.p_on[lf.WEEKEND][20] == 0.0
    now = until + 20 * H + 600
    on = lf.session_expected(m, UTC, now, until + 86400, 200.0)
    assert on[until + 20 * H] == 200.0 and on[until + 22 * H] == 200.0 and on[until + 23 * H] == 0.0
    off = lf.session_expected(m, UTC, now, until + 86400, None)
    assert off[until + 21 * H] == 150.0


def test_kinds_round_trip_and_backtest_runs_with_them():
    until = MONDAY + 42 * 86400
    p = lf.learn_program(washer_series(42), UTC, until)
    assert lf.ProgramModel.from_dict(p.as_dict()) == p
    s = lf.learn_session(pc_series(42), UTC, until)
    assert lf.SessionModel.from_dict(s.as_dict()) == s
    washer, pc = washer_series(60), pc_series(60)
    house = {t: 300.0 + washer[t] + pc[t] for t in washer}
    now = MONDAY + 60 * 86400
    plain = lf.backtest(house, {"washer": washer, "pc": pc}, {}, UTC, now)
    kinds = lf.backtest(house, {"washer": washer, "pc": pc}, {}, UTC, now, kinds={"washer": lf.KIND_PROGRAM, "pc": lf.KIND_SESSION})
    assert kinds["cases"] == plain["cases"] > 0
    # the median misses the washer on every third day; the program model gets the energy right on average
    assert plain["bias_kwh"] < -0.5 and abs(kinds["bias_kwh"]) < 0.15


def seasons(n):
    # daily mean temperature from -2 °C in winter to 26 °C in summer; constant over the day
    import math as m
    return {MONDAY + d * 86400 + h * H: 12 - 14 * m.cos(2 * m.pi * d / 365) for d in range(n) for h in range(24)}


def test_regulated_learns_a_heating_hinge_and_forecasts_with_the_temperature():
    temp = seasons(365)
    # heat pump: 300 W below 15 °C per K, nothing above; runs evenly over the day
    hp = {t: max(0.0, 15 - v) * 300 / 24 + 20 for t, v in temp.items()}
    until = MONDAY + 365 * 86400
    m = lf.learn_regulated(hp, temp, UTC, until)
    assert m.mode == "heat" and abs(m.threshold - 15) <= 1 and abs(m.slope_wh - 300) < 30 and m.r2 > 0.95
    assert abs(sum(m.shape) - 1) < 0.01
    day = datetime.fromtimestamp(until, UTC).date()
    out = lf.regulated_expected(m, UTC, until, until + 86400, {day: 5.0})
    assert abs(sum(out.values()) - (480 + 3000)) < 150          # base 20 W × 24 h + 10 K × 300 Wh
    hot = lf.regulated_expected(m, UTC, until, until + 86400, {day: 25.0})
    assert sum(hot.values()) < 600


def test_regulated_without_a_relation_is_dropped_and_a_run_fades_into_the_model():
    temp = seasons(120)
    flat = {t: 100.0 + (t // 86400 % 3) * 50 for t in temp}     # varies, but not with the temperature
    assert lf.learn_regulated(flat, temp, UTC, MONDAY + 120 * 86400) is None
    m = lf.RegulatedModel("cool", 22.0, 0.0, 500.0, [1 / 24] * 24, 0.9, 100)
    day = datetime.fromtimestamp(MONDAY, UTC).date()
    out = lf.regulated_expected(m, UTC, MONDAY, MONDAY + 6 * H, {day: 28.0}, run_power=1200.0)
    model = 500 * 6 / 24
    assert out[MONDAY] == 1200.0 and model < out[MONDAY + 5 * H] < out[MONDAY + H] < 1200
    assert lf.RegulatedModel.from_dict(m.as_dict()) == m


def test_day_type_zone_keeps_local_time_across_dst_and_overrides_dates():
    from zoneinfo import ZoneInfo
    berlin = ZoneInfo("Europe/Berlin")
    zone = lf.DayTypeZone(berlin, {datetime(2026, 10, 26).date(): lf.WEEKEND})   # a Monday off
    for ts in (datetime(2026, 3, 29, 0, 30, tzinfo=UTC).timestamp(), datetime(2026, 10, 25, 0, 30, tzinfo=UTC).timestamp(),
               datetime(2026, 10, 25, 1, 30, tzinfo=UTC).timestamp(), datetime(2026, 7, 1, 10, tzinfo=UTC).timestamp()):
        assert datetime.fromtimestamp(ts, zone).replace(tzinfo=None) == datetime.fromtimestamp(ts, berlin).replace(tzinfo=None)
        assert lf.local_hour(ts, zone) == lf.local_hour(ts, berlin)
    monday = datetime(2026, 10, 26, 10, tzinfo=berlin).timestamp()
    assert lf.day_type(monday, berlin) == lf.WORKDAY and lf.day_type(monday, zone) == lf.WEEKEND


def test_day_types_from_states_takes_the_state_at_noon():
    start = MONDAY
    changes = [(start - 3600, "on"), (start + 86400 + 13 * H, "off"), (start + 2 * 86400 + 11 * H, "home_office"),
               (start + 3 * 86400 + 8 * H, "unavailable")]
    out = lf.day_types_from_states(changes, UTC, start, start + 4 * 86400)
    days = [datetime.fromtimestamp(start + d * 86400, UTC).date() for d in range(4)]
    assert out == {days[0]: lf.WORKDAY, days[1]: lf.WORKDAY, days[2]: "home_office"}


def test_profile_learns_a_cell_per_day_type():
    series = days(28, lambda d, h: 600.0 if d % 7 == 2 else 200.0)          # every Wednesday at home
    types = {datetime.fromtimestamp(MONDAY + d * 86400, UTC).date(): "home" for d in range(28) if d % 7 == 2}
    zone = lf.DayTypeZone(UTC, types)
    p = lf.learn_profile(series, zone, MONDAY + 28 * 86400)
    assert p.cells["home"][10] == 600.0 and p.cells[lf.WORKDAY][10] == 200.0
    wednesday = MONDAY + 30 * 86400 + 10 * H
    assert p.at(wednesday, lf.DayTypeZone(UTC, {datetime.fromtimestamp(wednesday, UTC).date(): "home"})) == 600.0
    assert p.at(wednesday, UTC) == 200.0
    m = lf.learn_program(days(28, lambda d, h: 1000.0 if d % 7 == 2 and h == 9 else 0.0), zone, MONDAY + 28 * 86400)
    assert m.starts["home"][9] == 1.0 and m.runs_max["home"] == 1 and m.starts[lf.WORKDAY][9] == 0.0


def test_counter_gaps_count_as_no_consumption():
    load_ = {0.0: 500.0, H: 900.0, 2 * H: 400.0, 3 * H: 300.0}
    washer = lf.fill_counter_gaps({H: 600.0}, load_)     # unknown before and after its run
    assert washer == {H: 600.0, 2 * H: 0.0, 3 * H: 0.0}
    assert lf.base_series(load_, [washer]) == {0.0: 500.0, H: 300.0, 2 * H: 400.0, 3 * H: 300.0}
    assert lf.fill_counter_gaps({}, load_) == {}


def test_run_energy_with_either_kind_of_counter():
    assert lf.run_energy(600.0, [0.0, 200.0, 400.0]) == 600.0              # counter per program, from 0
    assert lf.run_energy(600.0, [300.0, 0.0, 200.0]) == 600.0              # previous program's value, then reset
    assert lf.run_energy(52_100.0, [51_600.0, 51_800.0]) == 500.0          # meter that keeps counting
    assert lf.run_energy(600.0, []) is None                                 # no history: kind of counter unknown
    assert lf.run_energy(None, [1.0]) is None


def test_until_cuts_every_series_at_the_end():
    fc = lf.LoadForecast({0.0: 1.0, H: 2.0, 2 * H: 3.0}, {0.0: 1.0, 2 * H: 3.0}, {"a": {H: 1.0, 2 * H: 1.0}}, 1.1, 50.0, 0.0)
    cut = lf.until(fc, 2 * H)
    assert cut.hours == {0.0: 1.0, H: 2.0} and cut.base == {0.0: 1.0} and cut.consumers == {"a": {H: 1.0}}
    assert (cut.k, cut.sustained, cut.sustained_since) == (1.1, 50.0, 0.0)
