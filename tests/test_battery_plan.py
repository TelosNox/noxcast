"""Battery plan: grid charging and discharge pauses that the user's automation announces (battery.Window)."""
from datetime import datetime, timedelta, timezone

import pytest
from conftest import load

bt = load("battery")

H = 3600.0
TZ = timezone(timedelta(hours=1))
DAY = datetime(2026, 12, 14, tzinfo=TZ)


def at(hour: float) -> float:
    return (DAY + timedelta(hours=hour)).timestamp()


def iso(hour: float) -> str:
    return (DAY + timedelta(hours=hour)).isoformat()


def hours(value, start, stop):
    return {at(h): value for h in range(start, stop)}


def test_a_plan_is_read_from_a_list_of_windows():
    raw = [{"start": iso(11), "end": iso(15), "mode": "hold"},
           {"start": iso(2), "end": iso(5), "mode": "charge", "power_w": 2500, "target_soc": 60}]
    plan = bt.parse_plan(raw, at(0))
    assert plan == (bt.Window(at(2), at(5), "charge", 2500.0, 0.6), bt.Window(at(11), at(15), "hold"))
    # a template that renders its list as text, and datetimes as an automation sets them
    assert bt.parse_plan('[{"start": "%s", "end": "%s", "mode": "hold"}]' % (iso(1), iso(2)), at(0)) \
        == (bt.Window(at(1), at(2), "hold"),)
    assert bt.parse_plan([{"start": DAY, "end": DAY + timedelta(hours=1), "mode": "charge"}], at(0), charge_w=800) \
        == (bt.Window(at(0), at(1), "charge"),)
    assert bt.parse_plan([], at(0)) == ()


def test_past_windows_and_those_beyond_the_outlook_are_left_out():
    raw = [{"start": iso(0), "end": iso(1), "mode": "hold"},          # over
           {"start": iso(1), "end": iso(3), "mode": "hold"},          # running
           {"start": iso(60), "end": iso(61), "mode": "hold"}]        # after 48 h
    assert bt.parse_plan(raw, at(2)) == (bt.Window(at(1), at(3), "hold"),)


@pytest.mark.parametrize(("raw", "where"), [
    ({"start": iso(1)}, "plan"),
    ("not a list", "plan"),
    (["x"], "plan[1]"),
    ([{"start": "02:00", "end": iso(5), "mode": "charge"}], "plan[1].start"),          # no date
    ([{"start": "2026-12-14T02:00:00", "end": iso(5), "mode": "charge"}], "plan[1].start"),  # no time zone
    ([{"start": iso(5), "end": iso(2), "mode": "charge"}], "plan[1].end"),
    ([{"start": iso(2), "end": iso(5), "mode": "discharge"}], "plan[1].mode"),
    ([{"start": iso(2), "end": iso(5), "mode": "charge", "power_w": 0}], "plan[1].power_w"),
    ([{"start": iso(2), "end": iso(5), "mode": "charge", "target_soc": 120}], "plan[1].target_soc"),
    ([{"start": iso(2), "end": iso(5), "mode": "charge", "target_soc": True}], "plan[1].target_soc"),
    ([{"start": iso(11), "end": iso(15), "mode": "hold"},
      {"start": iso(2), "end": iso(12), "mode": "charge"}], "plan[1].start"),             # overlap, named by the later one
])
def test_a_plan_that_cannot_be_read_names_the_place(raw, where):
    with pytest.raises(bt.PlanError) as err:
        bt.parse_plan(raw, at(0), charge_w=1000)
    assert err.value.where == where


def test_charging_without_a_power_needs_the_batterys_charge_power():
    raw = [{"start": iso(2), "end": iso(5), "mode": "charge"}]
    with pytest.raises(bt.PlanError) as err:
        bt.parse_plan(raw, at(0))
    assert err.value.where == "plan[1].power_w"
    assert bt.parse_plan(raw, at(0), charge_w=1500) == (bt.Window(at(2), at(5), "charge"),)


def test_power_and_target_only_count_for_charging():
    plan = bt.parse_plan([{"start": iso(1), "end": iso(2), "mode": "hold", "power_w": 500, "target_soc": 50}], at(0))
    assert plan == (bt.Window(at(1), at(2), "hold"),)


def test_charging_a_fixed_time_at_full_power():
    # a night tariff: three hours at the battery's full charge power, no target (the common case)
    plan = (bt.Window(at(2), at(5), "charge"),)
    b = bt.Battery(10000, 0.2, max_soc=1.0, min_soc=0.1, efficiency=1.0, max_charge_w=1000, plan=plan)
    sim = bt.simulate(b, {}, hours(400, 0, 8), at(0), at(8))
    # 0-2 h: 800 Wh from the battery; 2-5 h: 3 kWh from the grid, the load from the grid too; then down again
    assert abs(sim.soc_at(at(2)) - 0.12) < 1e-9 and abs(sim.soc_at(at(5)) - 0.42) < 1e-9
    assert abs(sim.grid_charge_wh - 3000) < 1e-6 and abs(sim.grid_wh - 1200) < 1e-6
    assert abs(sim.soc_at(at(8)) - 0.30) < 1e-9
    assert sim.hours[at(3)]["grid_charge"] == 1000 and sim.hours[at(3)]["grid"] == 400


def test_charging_stops_at_the_target_or_the_upper_limit():
    plan = (bt.Window(at(0), at(4), "charge", 2000.0, 0.6),)
    b = bt.Battery(10000, 0.2, max_soc=0.9, efficiency=1.0, plan=plan)
    sim = bt.simulate(b, {}, hours(0, 0, 4), at(0), at(4))
    assert abs(sim.soc_at(at(4)) - 0.6) < 1e-9 and abs(sim.grid_charge_wh - 4000) < 1e-6
    # above the upper limit the limit holds, and the battery counts as full
    plan = (bt.Window(at(0), at(8), "charge", 2000.0, 1.0),)
    sim = bt.simulate(bt.Battery(10000, 0.2, max_soc=0.9, efficiency=1.0, plan=plan), {}, hours(0, 0, 8), at(0), at(8))
    assert abs(sim.soc_at(at(8)) - 0.9) < 1e-9 and sim.full_at == at(4)
    # a target below the level: nothing is charged, and nothing discharged either
    plan = (bt.Window(at(0), at(2), "charge", None, 0.3),)
    sim = bt.simulate(bt.Battery(10000, 0.5, efficiency=1.0, plan=plan), {}, hours(500, 0, 2), at(0), at(2))
    assert sim.grid_charge_wh == 0 and abs(sim.soc_at(at(2)) - 0.5) < 1e-9 and sim.grid_wh == 1000


def test_charging_takes_pv_surplus_first_and_the_grid_fills_up():
    plan = (bt.Window(at(10), at(11), "charge", 1500.0),)
    b = bt.Battery(10000, 0.2, efficiency=1.0, max_charge_w=3000, plan=plan)
    sim = bt.simulate(b, hours(1000, 10, 11), hours(400, 10, 11), at(10), at(11))
    assert sim.charged_wh == 600 and abs(sim.grid_charge_wh - 900) < 1e-6 and sim.grid_wh == 0


def test_charging_counts_losses_as_charging_from_pv():
    plan = (bt.Window(at(0), at(1), "charge", 1000.0),)
    sim = bt.simulate(bt.Battery(10000, 0.2, efficiency=0.81, plan=plan), {}, {}, at(0), at(1))
    assert abs(sim.soc_at(at(1)) - (0.2 + 1000 * 0.9 / 10000)) < 1e-9


def test_a_discharge_pause_keeps_the_level_and_the_load_comes_from_the_grid():
    # cheap hours at midday: the battery keeps what it has for the expensive evening
    plan = (bt.Window(at(11), at(15), "hold"),)
    b = bt.Battery(10000, 0.5, min_soc=0.1, efficiency=1.0, plan=plan)
    pv, load_ = hours(300, 11, 15), hours(600, 9, 18)
    sim = bt.simulate(b, pv, load_, at(9), at(18))
    assert abs(sim.soc_at(at(11)) - 0.38) < 1e-9 and abs(sim.soc_at(at(15)) - 0.38) < 1e-9
    # PV still covers the load in the pause, only the rest comes from the grid
    assert sim.hours[at(12)]["grid"] == 300 and sim.hours[at(12)]["battery"] == 0
    assert abs(sim.soc_at(at(18)) - 0.20) < 1e-9 and sim.empty_at is None
    # PV surplus still charges in a pause
    sim = bt.simulate(b, hours(1000, 11, 12), hours(400, 11, 12), at(11), at(12))
    assert sim.charged_wh == 600


def test_a_window_that_starts_within_a_period_counts_for_its_part():
    plan = (bt.Window(at(1.5), at(3), "hold"),)
    b = bt.Battery(10000, 0.5, efficiency=1.0, plan=plan)
    sim = bt.simulate(b, {}, hours(400, 0, 3), at(0), at(3))
    assert sim.hours[at(1)]["battery"] == -200 and sim.hours[at(1)]["grid"] == 200


def test_the_forecast_without_plan_stays_as_it_was():
    plan = (bt.Window(at(2), at(5), "charge"), bt.Window(at(11), at(15), "hold"))
    bare = bt.Battery(10000, 0.3, min_soc=0.1, efficiency=0.9, max_charge_w=2000, max_discharge_w=2000)
    pv, load_ = hours(900, 10, 15), hours(500, 0, 48)
    ahead = (load_, at(48))
    without = bt.day_simulation([bare], pv, load_, None, at(0), at(24), ahead=ahead)
    with_ = bt.day_simulation([bt.Battery(**{**bare.__dict__, "plan": plan})], pv, load_, None, at(0), at(24), ahead=ahead)
    assert "plan" not in without
    assert with_["sim"].points == without["sim"].points and with_["ahead"].points == without["ahead"].points
    assert with_["storage"].plan == ()
    planned = with_["plan"]
    assert planned["sim"].grid_charge_wh > 0 and planned["ahead"].grid_charge_wh > 0
    assert planned["ahead"].empty_at > without["ahead"].empty_at
    assert planned["systems"] is None


def test_separate_systems_each_follow_their_own_plan():
    # system a holds, system b takes over its share of the load as when a were empty
    a = bt.Battery(5000, 0.5, efficiency=1.0, unit="a", plan=(bt.Window(at(0), at(2), "hold"),))
    b = bt.Battery(5000, 0.5, efficiency=1.0, unit="b")
    out = bt.day_simulation([a, b], {}, hours(800, 0, 4), None, at(0), at(24))
    per = out["plan"]["systems"]
    assert abs(per["a"].soc_at(at(2)) - 0.5) < 1e-9 and abs(per["b"].soc_at(at(2)) - (0.5 - 1600 / 5000)) < 1e-9
    assert out["plan"]["sim"].grid_wh == 0
    # charging from the grid in one system
    a = bt.Battery(5000, 0.2, efficiency=1.0, max_charge_w=1000, unit="a", plan=(bt.Window(at(0), at(2), "charge"),))
    out = bt.day_simulation([a, b], {}, hours(0, 0, 4), None, at(0), at(24))
    assert abs(out["plan"]["systems"]["a"].soc_at(at(2)) - 0.6) < 1e-9
    assert abs(out["plan"]["sim"].grid_charge_wh - 2000) < 1e-6
    assert out["plan"]["sim"].hours[at(1)]["grid_charge"] == 1000


def test_batteries_of_one_storage_with_different_plans_are_simulated_without():
    plan = (bt.Window(at(0), at(2), "hold"),)
    a, b = bt.Battery(5000, 0.5, plan=plan), bt.Battery(5000, 0.5)
    assert bt.combine([a, b]).plan == () and bt.combine([a, bt.Battery(5000, 0.4, plan=plan)]).plan == plan


def test_a_cleared_plan_is_no_plan():
    assert bt.parse_plan(None, at(0)) == ()


def test_a_window_within_a_period_counts_for_its_part_with_several_systems_too():
    # as with one storage: a battery delivers only the load of the part outside its window, the rest the grid
    a = bt.Battery(5000, 0.5, efficiency=1.0, max_discharge_w=800, unit="a", plan=(bt.Window(at(1.5), at(3), "hold"),))
    b = bt.Battery(5000, 0.0, min_soc=0.0, efficiency=1.0, unit="b")
    out = bt.day_simulation([a, b], {}, hours(400, 0, 3), None, at(0), at(3))
    assert out["plan"]["sim"].hours[at(1)]["grid"] == 200


def test_each_charge_window_counts_its_own_systems():
    # overlapping windows of two systems: each window counts the charge and the level of the system that follows it
    wa, wb = bt.Window(at(0), at(2), "charge"), bt.Window(at(1), at(3), "charge")
    a = bt.Battery(5000, 0.2, efficiency=1.0, max_charge_w=1000, unit="a", plan=(wa,))
    b = bt.Battery(10000, 0.2, efficiency=1.0, max_charge_w=1000, unit="b", plan=(wb,))
    out = bt.day_simulation([a, b], {}, hours(0, 0, 4), None, at(0), at(24))
    (_, grid_a, soc_a), (_, grid_b, soc_b) = bt.window_charges(out["plan"]["sim"], [wa, wb])
    assert abs(grid_a - 2000) < 1e-6 and abs(grid_b - 2000) < 1e-6
    assert abs(soc_a - 0.6) < 1e-9 and abs(soc_b - 0.4) < 1e-9


def test_windows_that_meet_within_a_period_each_count_their_part():
    w1, w2 = bt.Window(at(0), at(1 + 1 / 3), "charge"), bt.Window(at(1 + 1 / 3), at(2), "charge")
    b = bt.Battery(10000, 0.2, efficiency=1.0, max_charge_w=1000, plan=(w1, w2))
    sim = bt.simulate(b, {}, hours(0, 0, 3), at(0), at(3))
    (_, g1, _), (_, g2, _) = bt.window_charges(sim, [w1, w2])
    assert abs(g1 + g2 - sim.grid_charge_wh) < 1e-6 and abs(g1 - 4000 / 3) < 1e-6


def test_a_window_within_a_period_counts_the_load_after_pv():
    # half the hour in the window, 400 Wh load, 300 Wh PV: the battery covers half of the 100 Wh left, as one storage
    plan = (bt.Window(at(1.5), at(3), "hold"),)
    one = bt.simulate(bt.Battery(5000, 0.5, efficiency=1.0, plan=plan), hours(300, 0, 3), hours(400, 0, 3), at(0), at(3))
    a = bt.Battery(5000, 0.5, efficiency=1.0, max_discharge_w=800, unit="a", arrays=("x",), plan=plan)
    b = bt.Battery(5000, 0.0, min_soc=0.0, efficiency=1.0, unit="b")
    pv = hours(300, 0, 3)
    out = bt.day_simulation([a, b], pv, hours(400, 0, 3), None, at(0), at(3), pv_arrays={"x": pv})
    assert one.hours[at(1)]["grid"] == 50 and out["plan"]["sim"].hours[at(1)]["grid"] == 50


def test_the_level_at_a_window_end_within_a_period_is_interpolated():
    w = bt.Window(at(0), at(1.5), "charge")
    sim = bt.simulate(bt.Battery(10000, 0.2, efficiency=1.0, max_charge_w=1000, plan=(w,)), {}, hours(0, 0, 3), at(0), at(3))
    # between the period's ends (0.30 at 1 h, 0.35 at 2 h), not the level at the end of the period
    assert abs(bt.window_charges(sim, [w])[0][2] - 0.325) < 1e-9
