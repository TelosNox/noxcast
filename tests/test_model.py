"""Synthetic end-to-end check: a known shading mask and efficiency must be recovered."""
import math
import random

from conftest import load

solar = load("solar")
model = load("model")

SITE = solar.Site(48.0, 8.0, 300.0)
GEO = model.ArrayGeometry(tilt=60, azimuth=135, peak_w=920)
START = 1767225600.0          # 2026-01-01 UTC
EFF = 0.93


def true_transmission(az: float, el: float) -> float:
    return 0.0 if (az < 120 and el < 20) else 1.0


def synthetic_power(t: float, cloud: float) -> float:
    """Mean power over the hour with the true mask applied per sub-step."""
    dni_extra = solar.extra_radiation(t + 1800)
    total = 0.0
    for i in range(model.SUBSTEPS):
        sun = solar.sun_position(SITE, t + (i + 0.5) * 3600 / model.SUBSTEPS)
        if sun.elevation <= 0:
            continue
        ghi, dni, dhi = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, dni_extra)
        beam, diff = solar.plane_of_array(GEO.tilt, GEO.azimuth, sun, dni * cloud, dhi, ghi)
        total += GEO.peak_w * EFF * (beam * true_transmission(sun.azimuth, sun.elevation) + diff) / 1000
    return total / model.SUBSTEPS


def make_samples(days: int = 365):
    rng = random.Random(1)
    samples = []
    for d in range(days):
        cloud = 1.0 if rng.random() < 0.35 else rng.uniform(0.0, 0.7)
        for h in range(24):
            t = START + d * 86400 + h * 3600
            samples.append((t, synthetic_power(t, cloud)))
    return samples


def test_learn_recovers_mask_and_efficiency():
    samples = make_samples()
    learned = model.learn(SITE, GEO, samples, now=START + 365 * 86400)
    assert abs(learned.efficiency - EFF) < 0.03
    # Cells well inside / outside the mask. An hourly mean spans ~15° of azimuth, so cells next
    # to the mask edge legitimately see a mix of shaded and unshaded sub-steps.
    shaded = [v for k, v in learned.cells.items() if (lambda a, e: a * 10 + 10 <= 100 and e * 5 + 5 <= 15)(*map(int, k.split(",")))]
    free = [v for k, v in learned.cells.items() if (lambda a, e: a * 10 >= 130 or e * 5 >= 25)(*map(int, k.split(",")))]
    assert shaded and max(shaded) < 0.2
    assert free and sum(free) / len(free) > 0.9
    assert learned.coverage > 0.8
    # every learned cell says what its value rests on, for the panel's certainty layer
    assert set(learned.cell_info) == set(learned.cells)
    assert {origin for _, origin, _ in learned.cell_info.values()} <= {"all", "clear", "fit", "shaped", "limit"}
    assert all(hours > 0 and spread >= 0 for hours, origin, spread in learned.cell_info.values() if origin == "all")


def test_forecast_matches_clear_day():
    learned = model.learn(SITE, GEO, make_samples(), now=START + 365 * 86400)
    day = START + 170 * 86400
    weather = []
    for h in range(24):
        t = day + h * 3600
        # hourly mean clear-sky irradiance as "weather"
        g = d = n = 0.0
        for i in range(model.SUBSTEPS):
            sun = solar.sun_position(SITE, t + (i + 0.5) * 3600 / model.SUBSTEPS)
            cs = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, solar.extra_radiation(t))
            g, n, d = g + cs[0] / 6, n + cs[1] / 6, d + cs[2] / 6
        weather.append(model.WeatherHour(t, g, n, d))
    fc = model.forecast(SITE, GEO, learned, weather)
    expected = sum(synthetic_power(t, 1.0) for t in fc)
    assert abs(sum(fc.values()) - expected) / expected < 0.08


TEMP_COEFF = -0.0026


def make_temperature_samples(days: int = 365):
    """Like make_samples, with a seasonal air temperature and a true temperature loss."""
    rng = random.Random(2)
    samples, air, sat = [], {}, {}
    for d in range(days):
        cloud = 1.0 if rng.random() < 0.35 else rng.uniform(0.0, 0.7)
        season = -math.cos(2 * math.pi * (d - 15) / 365)
        for h in range(24):
            t = START + d * 86400 + h * 3600
            temp = 10 + 12 * season + 5 * math.sin(math.pi * (h - 8) / 12) + rng.gauss(0, 2)
            beam, diff, _, _, cs_ghi = model.clearsky_hour(SITE, GEO, t)
            sat[t] = cs_ghi * (1.0 if cloud == 1.0 else 0.3 + 0.5 * cloud)
            poa = (beam + diff) * (cloud if cloud < 1 else 1)
            factor = 1 + TEMP_COEFF * (temp + model.HEATING_K * poa / 1000 - 25)
            samples.append((t, synthetic_power(t, cloud) * factor))
            air[t] = temp
    return samples, air, sat


def test_learn_temperature_coefficient():
    samples, air, sat = make_temperature_samples()
    learned = model.learn(SITE, GEO, samples, now=START + 365 * 86400, air_temp=air, satellite_ghi=sat)
    assert learned.temp_learned and learned.temp_source == "learned"
    assert abs(learned.temp_coeff - TEMP_COEFF) < 0.0012
    assert abs(learned.efficiency - EFF) < 0.04


def test_without_temperature_no_correction():
    learned = model.learn(SITE, GEO, make_samples(30), now=START + 30 * 86400)
    assert learned.temp_coeff == 0.0 and not learned.temp_learned


def test_satellite_filter_and_agreement():
    samples = make_samples()
    rng = random.Random(1)
    sat = {}
    for d in range(365):                      # same cloud sequence as make_samples
        cloud = 1.0 if rng.random() < 0.35 else rng.uniform(0.0, 0.7)
        for h in range(24):
            t = START + d * 86400 + h * 3600
            *_, cs_ghi = model.clearsky_hour(SITE, GEO, t)
            sat[t] = cs_ghi * (1.0 if cloud == 1.0 else 0.3 + 0.5 * cloud)
    learned = model.learn(SITE, GEO, samples, now=START + 365 * 86400, satellite_ghi=sat)
    assert learned.clear_filter
    assert model.MIN_CLEAR_HOURS <= learned.clear_hours < learned.satellite_hours <= learned.samples
    few = model.learn(SITE, GEO, samples[:200], now=START + 365 * 86400, satellite_ghi=sat)
    assert not few.clear_filter and few.clear_hours < model.MIN_CLEAR_HOURS       # counted also while too few
    assert model.learn(SITE, GEO, samples, now=START + 365 * 86400).clear_hours is None
    assert abs(learned.efficiency - EFF) < 0.03
    assert learned.agreement is not None and learned.agreement > 0.8


def test_datasheet_coefficient_is_used_fixed():
    samples, air, _ = make_temperature_samples(120)
    learned = model.learn(SITE, GEO, samples, now=START + 120 * 86400, air_temp=air, datasheet_temp_coeff=-0.0026)
    assert learned.temp_coeff == -0.0026 and learned.temp_source == "datasheet"
    assert abs(learned.efficiency - EFF) < 0.04


def test_without_satellite_uses_typical_coefficient():
    samples, air, _ = make_temperature_samples(120)
    learned = model.learn(SITE, GEO, samples, now=START + 120 * 86400, air_temp=air)
    assert learned.temp_coeff == model.DEFAULT_TEMP_COEFF and learned.temp_source == "default"


def test_implausible_learned_coefficient_is_rejected():
    rows = [(t_cell, 0.9 + 0.001 * t_cell, 1.0) for t_cell in range(0, 60) for _ in range(20)]   # rises with heat
    coeff, learned = model._learn_temp_coeff(rows)
    assert coeff == model.DEFAULT_TEMP_COEFF and not learned


def _column(ai, values, start=0):
    return {f"{ai},{start + i}": v for i, v in enumerate(values)}


def test_shape_raises_dips_and_keeps_cores():
    cells = _column(18, [0.2, 0.5, 1.0, 0.85, 1.0, 1.0])          # dip above the free band start
    out = model.shape_cells(cells)
    assert out["18,0"] == 0.2 and out["18,1"] == 0.5
    assert out["18,3"] == 1.0


def test_shape_dead_band_and_edges():
    cells = {**_column(10, [0.3, 0.8, 0.95]), **_column(20, [1.0, 0.8, 1.0], start=5)}
    out = model.shape_cells(cells)
    assert out["10,1"] == 0.8                                       # transition next to a core
    assert out["10,2"] == 1.0                                       # dead band
    assert out["20,6"] == 1.0                                       # isolated 0.8: temperature, haze


def test_shape_side_edge_counts():
    # a wall to the side: shade changes across azimuth, not elevation
    cells = {"12,5": 0.3, "13,5": 0.8, "14,5": 1.0, "12,6": 0.35, "13,6": 0.82, "14,6": 1.0}
    out = model.shape_cells(cells)
    assert out["13,5"] == 0.8 and out["13,6"] == 0.82


def test_shape_overhang_from_above():
    out = model.shape_cells(_column(22, [1.0, 1.0, 1.0, 0.8, 0.4]))
    assert out["22,4"] == 0.4 and out["22,3"] == 0.8 and out["22,0"] == 1.0


def test_direction_factor_applies_to_beam_and_may_exceed_one():
    learned = model.LearnedArray(efficiency=0.9, temp_coeff=0.0)
    boosted = model.LearnedArray(efficiency=0.9, temp_coeff=0.0,
                                 direction={f"{a},{e}": 1.1 for a in range(18) for e in range(6)})
    hour = model.WeatherHour(start=1781258400.0, ghi=800.0)        # June noon, clear
    base = model.forecast(SITE, GEO, learned, [hour])[hour.start]
    more = model.forecast(SITE, GEO, boosted, [hour])[hour.start]
    assert 1.03 < more / base < 1.1                                  # beam only, diffuse unchanged
    assert model.direction_factor(model.LearnedArray(), 180, 40) == 1.0


def test_clearsky_profile_matches_hourly_clear_sky():
    learned = model.LearnedArray(efficiency=0.9, temp_coeff=0.0)
    start = 1781258400.0
    profile = model.clearsky_profile(SITE, GEO, learned, start)
    hourly = model.forecast(SITE, GEO, learned, [model.clearsky_weather(SITE, start)])[start]
    assert len(profile) == 12 and abs(sum(profile) / 12 / hourly - 1) < 0.02


SKY_VIEW = 0.5


def make_sky_view_samples(days: int = 240):
    """Clear and overcast days for a plane that sees only half of the sky; satellite GHI as measured."""
    rng = random.Random(3)
    samples, sat = [], {}
    for d in range(days):
        cloud = 1.0 if rng.random() < 0.5 else 0.25
        for h in range(24):
            t = START + d * 86400 + h * 3600
            dni_extra = solar.extra_radiation(t + 1800)
            power = ghi_sum = 0.0
            for i in range(model.SUBSTEPS):
                sun = solar.sun_position(SITE, t + (i + 0.5) * 3600 / model.SUBSTEPS)
                if sun.elevation <= 0:
                    continue
                ghi = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, dni_extra)[0] * cloud
                dni, dhi = solar.erbs(ghi, sun.zenith, dni_extra)
                beam, diff = solar.plane_of_array(GEO.tilt, GEO.azimuth, sun, dni, dhi, ghi, dni_extra, sky_view=SKY_VIEW)
                power += GEO.peak_w * EFF * (beam + diff) / 1000
                ghi_sum += ghi
            samples.append((t, power / model.SUBSTEPS))
            sat[t] = ghi_sum / model.SUBSTEPS
    return samples, sat


def test_sky_view_is_learned_from_overcast_hours():
    samples, sat = make_sky_view_samples()
    learned = model.learn(SITE, GEO, samples, now=START + 240 * 86400, satellite_ghi=sat)
    assert abs(learned.sky_view - SKY_VIEW) < 0.08
    assert learned.sky_view_learned
    assert abs(learned.efficiency - EFF) < 0.03
    overcast = [t for t, _ in samples if sat[t] > 30 and sat[t] / max(model.clearsky_hour(SITE, GEO, t)[4], 1) < 0.4]
    weather = [model.WeatherHour(start=t, ghi=sat[t]) for t in overcast]
    fc = model.forecast(SITE, GEO, learned, weather)
    actual = dict(samples)
    assert abs(sum(fc.values()) / sum(actual[t] for t in overcast) - 1) < 0.08


def test_sky_view_needs_satellite_data():
    learned = model.learn(SITE, GEO, make_samples(60), now=START + 60 * 86400)
    assert learned.sky_view == 1.0
    assert not learned.sky_view_learned


REFLECTION = 0.05


def make_reflection_samples(days: int = 200):
    """Clear days; a sunlit wall adds light from the west at low sun, where the module gets little beam."""
    samples, sat = [], {}
    for d in range(days):
        for h in range(24):
            t = START + 60 * 86400 + d * 86400 + h * 3600
            dni_extra = solar.extra_radiation(t + 1800)
            power = ghi_sum = 0.0
            for i in range(model.SUBSTEPS):
                sun = solar.sun_position(SITE, t + (i + 0.5) * 3600 / model.SUBSTEPS)
                if sun.elevation <= 0:
                    continue
                ghi = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, dni_extra)[0]
                dni, dhi = solar.erbs(ghi, sun.zenith, dni_extra)
                beam, diff = solar.plane_of_array(GEO.tilt, GEO.azimuth, sun, dni, dhi, ghi, dni_extra)
                wall = REFLECTION * dni if 230 <= sun.azimuth <= 290 and sun.elevation < 30 else 0.0
                power += GEO.peak_w * EFF * (beam + diff + wall) / 1000
                ghi_sum += ghi
            samples.append((t, power / model.SUBSTEPS))
            sat[t] = ghi_sum / model.SUBSTEPS
    return samples, sat


def test_reflection_is_learned_where_the_module_gets_little_beam():
    samples, sat = make_reflection_samples()
    learned = model.learn(SITE, GEO, samples, now=START + 260 * 86400, satellite_ghi=sat)
    assert 0.03 < model.reflection_factor(learned, 260, 15) < 0.07
    assert model.reflection_factor(learned, 100, 30) == 0.0
    assert all(v >= 0 for v in learned.reflection.values())
    assert max(learned.direction.values()) < 1.1             # the wall is not pushed into the direction factor


def test_steady_hours_from_hourly_min_and_max():
    mean = {0.0: 400.0, 3600.0: 400.0, 7200.0: 0.0, 10800.0: 400.0}
    low = {0.0: 380.0, 3600.0: 120.0, 7200.0: 0.0, 10800.0: 390.0}
    high = {0.0: 420.0, 3600.0: 500.0, 7200.0: 0.0, 10800.0: 405.0}
    assert model.steady_hours([(mean, low, high)]) == {0.0, 10800.0}
    assert model.steady_hours([]) == set()


def test_steady_hours_with_two_inputs():
    """A cloud reaches both inputs; a shadow edge or a shadow on one input does not."""
    a = ({0.0: 400.0, 3600.0: 300.0, 7200.0: 400.0, 10800.0: 400.0, 14400.0: 10.0},
         {0.0: 390.0, 3600.0: 100.0, 7200.0: 390.0, 10800.0: 300.0, 14400.0: 2.0},
         {0.0: 410.0, 3600.0: 500.0, 7200.0: 410.0, 10800.0: 500.0, 14400.0: 20.0})
    b = ({0.0: 400.0, 3600.0: 300.0, 7200.0: 300.0, 10800.0: 60.0, 14400.0: 2.0},
         {0.0: 390.0, 3600.0: 100.0, 7200.0: 150.0, 10800.0: 20.0, 14400.0: 0.5},
         {0.0: 410.0, 3600.0: 500.0, 7200.0: 400.0, 10800.0: 100.0, 14400.0: 5.0})
    steady = model.steady_hours([a, b])
    assert 0.0 in steady and 3600.0 not in steady              # calm / a passing cloud
    assert 7200.0 in steady                                    # shadow edge moving over b, a steady
    assert 10800.0 in steady                                   # b shaded while a sees passing light: shade evidence
    assert 14400.0 not in steady                               # low light is noise


def make_patchy_clear_samples(days: int = 200, share: float = 0.65):
    """Clear days by satellite; in most hours clouds still pass over the installation (not steady)."""
    rng = random.Random(4)
    samples, sat, steady = [], {}, set()
    for d in range(days):
        for h in range(24):
            t = START + 60 * 86400 + d * 86400 + h * 3600
            dni_extra = solar.extra_radiation(t + 1800)
            power = ghi_sum = 0.0
            for i in range(model.SUBSTEPS):
                sun = solar.sun_position(SITE, t + (i + 0.5) * 3600 / model.SUBSTEPS)
                if sun.elevation <= 0:
                    continue
                ghi = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, dni_extra)[0]
                dni, dhi = solar.erbs(ghi, sun.zenith, dni_extra)
                beam, diff = solar.plane_of_array(GEO.tilt, GEO.azimuth, sun, dni, dhi, ghi, dni_extra)
                power += GEO.peak_w * EFF * (beam + diff) / 1000
                ghi_sum += ghi
            power /= model.SUBSTEPS
            if power > 0 and rng.random() < share:
                power *= rng.uniform(0.5, 0.9)
            elif power > 0:
                steady.add(t)
            samples.append((t, power))
            sat[t] = ghi_sum / model.SUBSTEPS
    return samples, sat, steady


def test_steady_filter_ignores_clear_hours_with_passing_clouds():
    samples, sat, steady = make_patchy_clear_samples()
    now = START + 260 * 86400
    noisy = model.learn(SITE, GEO, samples, now=now, satellite_ghi=sat)
    calm = model.learn(SITE, GEO, samples, now=now, satellite_ghi=sat, steady=steady)
    clean = model.learn(SITE, GEO, [(t, p) for t, p in samples if t in steady or p == 0], now=now, satellite_ghi=sat,
                        steady=steady)
    assert not noisy.steady_filter and calm.steady_filter
    assert noisy.efficiency < EFF - 0.05                      # passing clouds pull the median down
    assert abs(calm.efficiency - EFF) < 0.02
    assert abs(calm.efficiency - clean.efficiency) < 0.005    # as if the cloudy hours were not there
    shared = [k for k in calm.direction if k in clean.direction]
    assert len(shared) >= 10 and max(abs(calm.direction[k] - clean.direction[k]) for k in shared) < 0.01


def test_steady_filter_needs_enough_hours():
    samples, sat, steady = make_patchy_clear_samples(days=60)
    few = set(sorted(steady)[:model.MIN_STEADY_HOURS - 1])
    learned = model.learn(SITE, GEO, samples, now=START + 120 * 86400, satellite_ghi=sat, steady=few)
    assert not learned.steady_filter


def test_single_sensor_learns_shade_from_unsteady_clear_hours():
    """A shadow edge makes every hour of a cell unsteady: with one sensor its clear hours still count for the map."""
    def edge(t: float) -> bool:
        return solar.sun_position(SITE, t + 1800).azimuth < 120

    samples, sat, _ = make_patchy_clear_samples(share=0.0)
    samples = [(t, p * (0.3 if edge(t) and int(t // 86400) % 4 else 1.0)) for t, p in samples]
    steady = {t for t, p in samples if p > 0 and not edge(t)}
    args = dict(now=START + 260 * 86400, satellite_ghi=sat, steady=steady)
    several = model.learn(SITE, GEO, samples, **args)
    single = model.learn(SITE, GEO, samples, fill_edges=True, **args)
    keys = [k for k in several.cells if int(k.split(",")[0]) in (9, 10) and int(k.split(",")[1]) >= 4]
    assert keys
    assert min(several.cells[k] for k in keys) > 0.8          # the P90 over all hours: hardly any shade
    assert max(single.cells[k] for k in keys) < 0.35
    assert abs(single.efficiency - several.efficiency) < 0.005
    free = [k for k in several.cells if 13 <= int(k.split(",")[0]) <= 20]
    assert free and all(abs(single.cells[k] - several.cells[k]) < 0.02 for k in free)


def test_single_sensor_fills_only_cells_that_lack_steady_clear_hours():
    """Steady hours decide where there are enough of them; low sun and hazy hours do not count as proof of shade."""
    samples, sat, steady = make_patchy_clear_samples()
    args = dict(now=START + 260 * 86400)
    several = model.learn(SITE, GEO, samples, satellite_ghi=sat, steady=steady, **args)
    single = model.learn(SITE, GEO, samples, satellite_ghi=sat, steady=steady, fill_edges=True, **args)
    enough = [k for k, (n, origin, _) in several.cell_info.items() if origin == "clear" and n >= model.MIN_CELL_SAMPLES]
    assert enough and all(single.cells[k] == several.cells[k] for k in enough)

    low = {t for t, _ in samples if solar.sun_position(SITE, t + 1800).elevation < model.EDGE_MIN_EL}
    calm = {t for t, p in samples if p > 0 and t not in low}
    dark = [(t, p * (0.4 if t in low and int(t // 86400) % 4 else 1.0)) for t, p in samples]
    learned = [model.learn(SITE, GEO, dark, satellite_ghi=sat, steady=calm, fill_edges=f, **args) for f in (False, True)]
    assert learned[0].cells == learned[1].cells               # low sun: as without the rule

    hazy = {t: v * 0.85 for t, v in sat.items()}               # clear enough for steady hours only
    learned = [model.learn(SITE, GEO, samples, satellite_ghi=hazy, steady=steady, fill_edges=f, **args)
               for f in (False, True)]
    assert learned[0].steady_filter and learned[0].cells == learned[1].cells


def test_a_change_needs_enough_recent_unsteady_hours():
    """A few may be clouds; more of them are a new obstacle, or a tree cut."""
    samples, sat, _ = make_patchy_clear_samples(share=0.0)
    now, days = START + 260 * 86400, model.RECENT_DAYS

    def edge(t: float) -> bool:
        return solar.sun_position(SITE, t + 1800).azimuth < 120
    steady = {t for t, p in samples if p > 0 and not edge(t)}
    recent = [(t, p * (0.3 if edge(t) and t > now - days * 86400 else 1.0)) for t, p in samples]
    base, dimmed = (model.learn(SITE, GEO, s, now=now, satellite_ghi=sat, steady=steady, fill_edges=True)
                    for s in (samples, recent))
    ages = {}
    for t, p in samples:
        sun = solar.sun_position(SITE, t + 1800)
        # not the cells next to the edge: the fit within the hour moves them with the steady hours beside it
        if p > 0 and sun.azimuth < 110 and sun.elevation >= model.EDGE_MIN_EL:
            ages.setdefault(model._key(*model._cell(sun.azimuth, sun.elevation)), []).append(t > now - days * 86400)
    few = [k for k, v in ages.items() if k in base.cells and 3 <= sum(v) < model.EDGE_RECENT]
    many = [k for k, v in ages.items() if k in base.cells and sum(v) >= model.EDGE_RECENT]
    # at least one cell where the median over all hours alone would not show it
    assert any(sum(ages[k]) < 0.4 * len(ages[k]) for k in many)
    assert few and all(dimmed.cells[k] > base.cells[k] - 0.1 for k in few)
    assert many and all(dimmed.cells[k] < base.cells[k] - 0.3 for k in many)


def test_heating_depends_on_the_mounting():
    learned = model.LearnedArray(efficiency=0.9, temp_coeff=-0.004)
    hour = [model.WeatherHour(START + 170 * 86400 + 11 * 3600, 800.0, temp=30.0)]
    roof = model.ArrayGeometry(GEO.tilt, GEO.azimuth, GEO.peak_w, heating=50.0)
    free_wh = model.forecast(SITE, GEO, learned, hour)[hour[0].start]
    roof_wh = model.forecast(SITE, roof, learned, hour)[hour[0].start]
    assert 0.9 < roof_wh / free_wh < 0.99                     # 20 K hotter at the plane irradiance
    assert model.temperature_factor(-0.004, 25.0, 0.0, heating=50.0) == 1.0


def test_shadow_edge_placed_within_the_hour():
    """A wall edge crossed during an hour: the fit over sub-steps keeps it sharp and dark."""
    def mask(az: float) -> float:
        return 0.0 if az < 112 else 1.0

    samples, sat, steady = [], {}, set()
    for d in range(240):
        for h in range(24):
            t = START + 60 * 86400 + d * 86400 + h * 3600
            dni_extra = solar.extra_radiation(t + 1800)
            power = ghi_sum = 0.0
            for i in range(model.SUBSTEPS):
                sun = solar.sun_position(SITE, t + (i + 0.5) * 3600 / model.SUBSTEPS)
                if sun.elevation <= 0:
                    continue
                ghi, dni, dhi = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, dni_extra)
                beam, diff = solar.plane_of_array(GEO.tilt, GEO.azimuth, sun, dni, dhi, ghi, dni_extra)
                power += GEO.peak_w * EFF * (beam * mask(sun.azimuth) + diff) / 1000
                ghi_sum += ghi
            power /= model.SUBSTEPS
            samples.append((t, power))
            sat[t] = ghi_sum / model.SUBSTEPS
            if power > 0:
                steady.add(t)
    now = START + 300 * 86400
    per_cell = model.learn(SITE, GEO, samples, now=now, satellite_ghi=sat)
    fitted = model.learn(SITE, GEO, samples, now=now, satellite_ghi=sat, steady=steady)
    assert fitted.steady_filter and not per_cell.steady_filter

    def edge_error(learned) -> float:
        err = total = 0.0
        for t, p in samples:
            azimuths = [solar.sun_position(SITE, t + s * 600).azimuth for s in (0, 6)]
            if p <= 0 or not min(azimuths) < 112 < max(azimuths):
                continue
            weather = [model.WeatherHour(t, sat[t])]
            err += abs(model.forecast(SITE, GEO, learned, weather)[t] - p)
            total += p
        return err / total

    assert edge_error(fitted) <= 1.02 * edge_error(per_cell)
    behind = [v for k, v in fitted.cells.items()                                         # 80-100°, 15-35°
              if int(k.split(",")[0]) in (8, 9) and 3 <= int(k.split(",")[1]) <= 6]
    assert behind and max(behind) < 0.05


def _proof_day(mask):
    """5-minute clear periods of a winter day with power from the true mask per cell, and the sun's cell per period."""
    day = START + 10 * 86400
    samples, sat, cells = [], {}, []
    for t in range(int(day + 7 * 3600), int(day + 16 * 3600), 300):
        sun = solar.sun_position(SITE, t + 150)
        if sun.elevation <= 2:
            continue
        dni_extra = solar.extra_radiation(t + 150)
        ghi, dni, dhi = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, dni_extra)
        beam, diff, _ = model.array_irradiance(GEO, sun, dni, dhi, ghi, dni_extra)
        cell = model._cell(sun.azimuth, sun.elevation)
        samples.append((float(t), GEO.peak_w * EFF * (beam * mask(cell) + diff) / 1000))
        sat[float(t)] = model.clearsky_weather(SITE, t, period=300).ghi
        cells.append(cell)
    return samples, sat, cells


def _proof_rows(samples, sat, age=0.0):
    """Rows as learning makes them, the periods age days old."""
    now = max(t for t, _ in samples) + age * 86400
    return model._proof_rows(SITE, GEO, model.Proofs(samples, sat, None, 300.0), 1.0, now)


def _prove(samples, sat, cells, fixed=frozenset(), darkened=frozenset()):
    return model._prove_free(SITE, GEO, _proof_rows(samples, sat), cells, lambda r: EFF, 300.0, fixed, darkened)


def test_clear_periods_prove_a_dark_cell_free_and_keep_a_real_shadow():
    """The map holds two dark cells on the day's sun path; only one of them is a real shadow. 5-minute periods with
    the sun in the other measured clear-sky light: that one is raised, the real shadow stays, nothing is lowered."""
    _, _, cells_crossed = _proof_day(lambda c: 1.0)
    path = list(dict.fromkeys(cells_crossed))
    long = [c for c in path if cells_crossed.count(c) >= 6]             # the sun stays half an hour or more
    wrong, real = long[0], long[-1]
    samples, sat, _ = _proof_day(lambda c: 0.0 if c == real else 1.0)
    cells = {model._key(*c): 1.0 for c in path} | {model._key(*wrong): 0.3, model._key(*real): 0.0, "0,0": 0.2}
    out, raised = _prove(samples, sat, cells)
    assert out[model._key(*wrong)] >= 0.85 and raised == {model._key(*wrong)}
    assert out[model._key(*real)] == 0.0
    assert all(out[k] >= v for k, v in cells.items()) and set(out) == set(cells)
    # a power limit hides the cell: left as it is
    held, _ = _prove(samples, sat, cells, fixed={model._key(*wrong)})
    assert held[model._key(*wrong)] == 0.3


def test_a_single_bright_period_proves_nothing():
    """A cloud edge can reflect light into one period: a cell needs SHADE_PROOF_PERIODS periods that prove it."""
    samples, sat, crossed = _proof_day(lambda c: 1.0)
    wrong = max(crossed, key=crossed.count)
    inside = [s for s, c in zip(samples, crossed) if c == wrong]
    cells = {model._key(*wrong): 0.3}
    assert _prove(inside[:1], sat, cells)[0] == cells
    assert _prove(inside, sat, cells)[0][model._key(*wrong)] > 0.3


def test_light_from_before_a_new_obstacle_proves_nothing():
    """A cell proved free long ago that recent periods prove dark (an awning, a grown tree) is not raised by the old
    light; neither where the recent hours darkened it and no recent period reached it."""
    samples, sat, crossed = _proof_day(lambda c: 1.0)
    wrong = max(crossed, key=crossed.count)
    key = model._key(*wrong)
    dark, _, _ = _proof_day(lambda c: 0.2 if c == wrong else 1.0)
    old = _proof_rows(samples, sat, age=model.RECENT_DAYS + 100)
    new = _proof_rows(dark, sat, age=10)
    cells = {key: 0.2}
    assert model._prove_free(SITE, GEO, old, cells, lambda r: EFF, 300.0)[0][key] > 0.8
    assert model._prove_free(SITE, GEO, old + new, cells, lambda r: EFF, 300.0)[0][key] < 0.3
    assert model._prove_free(SITE, GEO, old, cells, lambda r: EFF, 300.0, darkened={key})[0] == cells
    # an opaque one: its periods measured no light at all and still count as recent
    opaque, _, _ = _proof_day(lambda c: 0.0 if c == wrong else 1.0)
    new = _proof_rows(opaque, sat, age=10)
    assert model._prove_free(SITE, GEO, old + new, {key: 0.0}, lambda r: EFF, 300.0)[0][key] < 0.1


def test_a_hazy_hour_proves_less_than_a_clear_one():
    """The satellite has one clearness per hour: under a hazy one the period may hold more diffuse light than the
    clear sky's, and the same measured power proves less direct light."""
    samples, sat, crossed = _proof_day(lambda c: 1.0)
    wrong = max(crossed, key=crossed.count)
    cells = {model._key(*wrong): 0.2}
    hazy = {t: 0.82 * v for t, v in sat.items()}
    clear_bound = _prove(samples, sat, cells)[0][model._key(*wrong)]
    hazy_bound = _prove(samples, hazy, cells)[0][model._key(*wrong)]
    assert 0.2 <= hazy_bound < clear_bound


def test_cells_without_clear_hours_are_not_shade():
    """Winter noon: the sun crosses 25-30° elevation in the south only in February and November.
    If those weeks are all overcast, the P90 over all hours there is a cloud, not a shadow."""
    rng = random.Random(3)
    samples, sat = [], {}
    for d in range(365):
        grey = 31 <= d < 52 or 297 <= d < 315
        cloud = rng.uniform(0.0, 0.7) if grey or rng.random() >= 0.35 else 1.0
        for h in range(24):
            t = START + d * 86400 + h * 3600
            *_, cs_ghi = model.clearsky_hour(SITE, GEO, t)
            sat[t] = cs_ghi * (1.0 if cloud == 1.0 else 0.3 + 0.5 * cloud)
            samples.append((t, synthetic_power(t, cloud)))
    learned = model.learn(SITE, GEO, samples, now=START + 365 * 86400, satellite_ghi=sat)
    assert learned.clear_filter
    noon = {k: v for k, v in learned.cells.items() if k in {f"{a},5" for a in range(16, 20)}}
    assert all(v >= model.SHADE_FREE for v in noon.values()), noon
    shaded = [v for k, v in learned.cells.items() if (lambda a, e: a * 10 + 10 <= 100 and e * 5 + 5 <= 15)(*map(int, k.split(",")))]
    assert shaded and max(shaded) < 0.2                   # the real mask stays


def _facade_mask(az: float, el: float) -> float:
    """A row of houses opposite: 24° high at right angles (130°), from 60° to 200°."""
    if not 60 <= az <= 200:
        return 1.0
    edge = math.degrees(math.atan(math.tan(math.radians(24)) * max(math.cos(math.radians(az - 130)), 0)))
    return 0.0 if el < edge else 1.0


def _clear_year(mask, days: int = 365):
    rng = random.Random(5)
    samples, sat = [], {}
    for d in range(days):
        clear = rng.random() < 0.4
        for h in range(24):
            t = START + d * 86400 + h * 3600
            dni_extra = solar.extra_radiation(t + 1800)
            total = ghi_sum = 0.0
            for i in range(model.SUBSTEPS):
                sun = solar.sun_position(SITE, t + (i + 0.5) * 3600 / model.SUBSTEPS)
                if sun.elevation <= 0:
                    continue
                ghi, dni, dhi = solar.clearsky_simplified_solis(sun.elevation, SITE.pressure, dni_extra)
                k = 1.0 if clear else 0.3
                beam, diff = solar.plane_of_array(GEO.tilt, GEO.azimuth, sun, dni * k, dhi, ghi, dni_extra)
                total += GEO.peak_w * EFF * (beam * mask(sun.azimuth, sun.elevation) + diff) / 1000
                ghi_sum += ghi * (1.0 if clear else 0.45)
            samples.append((t, total / model.SUBSTEPS))
            sat[t] = ghi_sum / model.SUBSTEPS
    return samples, sat


def test_facade_is_learned_and_fills_cells_without_a_learned_value():
    samples, sat = _clear_year(_facade_mask)
    learned = model.learn(SITE, GEO, samples, now=START + 365 * 86400, satellite_ghi=sat)
    f = learned.facade
    assert f is not None and abs(f["direction"] - 130) <= 10 and abs(f["height"] - 24) <= 3
    assert f["start"] <= 70 and f["end"] >= 170       # drawn on along the row as far as the sun can get behind it
    gap = model.LearnedArray(cells={}, facade=f)                       # nothing learned: the facade decides
    assert model.transmission(gap, 130, 8) < 0.1 and model.transmission(gap, 130, 40) == 1.0
    own = model.LearnedArray(cells={"12,1": 1.0, "13,1": 1.0, "12,2": 1.0, "13,2": 1.0}, facade=f)
    assert model.transmission(own, 130, 10) == 1.0                     # learned cells stay as they are
    assert model.facade_cells(gap) and not set(model.facade_cells(own)) & set(own.cells)


def test_no_facade_without_shade():
    samples, sat = _clear_year(lambda az, el: 1.0)
    learned = model.learn(SITE, GEO, samples, now=START + 365 * 86400, satellite_ghi=sat)
    assert learned.facade is None


def test_facade_sector_may_cross_north():
    f = {"direction": 330.0, "height": 20.0, "start": 280.0, "end": 400.0, "gain": 0.5}
    assert model.facade_transmission(f, 20, 2) == 0.0 and model.facade_transmission(f, 60, 2) is None


FIVE_MIN = 300.0


def test_substeps_follow_the_period():
    assert [model._substeps(p) for p in (3600.0, 1800.0, 600.0, 300.0, 60.0)] == [6, 3, 1, 1, 1]


def test_forecast_of_shorter_periods_adds_up_to_the_hour():
    learned = model.LearnedArray(efficiency=0.9, temp_coeff=0.0)
    start = 1781258400.0
    hour = model.forecast(SITE, GEO, learned, [model.clearsky_weather(SITE, start)])[start]
    starts = [start + k * FIVE_MIN for k in range(12)]
    five = model.forecast(SITE, GEO, learned, [model.clearsky_weather(SITE, t, period=FIVE_MIN) for t in starts], FIVE_MIN)
    assert abs(sum(five.values()) / hour - 1) < 0.005           # Wh per period, not W
    half = [start, start + 1800.0]
    parts = model.forecast(SITE, GEO, learned, [model.clearsky_weather(SITE, t, period=1800.0) for t in half], 1800.0)
    assert abs(sum(parts.values()) / hour - 1) < 0.005


def test_clearsky_means_of_a_period_are_taken_over_that_period():
    start = 1781258400.0
    _, _, az_hour, _, ghi_hour = model.clearsky_hour(SITE, GEO, start)
    five = [model.clearsky_hour(SITE, GEO, start + k * FIVE_MIN, period=FIVE_MIN) for k in range(12)]
    assert abs(sum(r[4] for r in five) / 12 / ghi_hour - 1) < 0.005
    assert five[0][2] < az_hour < five[-1][2]                   # the sun moves within the hour


def test_learning_from_five_minutes_recovers_mask_and_efficiency():
    """Clear days at 5 minutes: the same result as a known mask, with thresholds meaning the same observed time."""
    samples, sat = [], {}
    for k in range(int(70 * 86400 / FIVE_MIN)):
        t = START + 60 * 86400 + k * FIVE_MIN
        sun = solar.sun_position(SITE, t + FIVE_MIN / 2)
        if sun.elevation <= 0:
            continue
        w = model.clearsky_weather(SITE, t, period=FIVE_MIN)
        beam, diff, _ = model.array_irradiance(GEO, sun, w.dni, w.dhi, w.ghi, solar.extra_radiation(t + FIVE_MIN / 2))
        samples.append((t, GEO.peak_w * EFF * (beam * true_transmission(sun.azimuth, sun.elevation) + diff) / 1000))
        sat[t] = w.ghi
    learned = model.learn(SITE, GEO, samples, samples[-1][0], satellite_ghi=sat, datasheet_temp_coeff=0.0,
                          steady={t for t, _ in samples}, period=FIVE_MIN)
    assert learned.steady_filter and abs(learned.efficiency / EFF - 1) < 0.03
    assert model.transmission(learned, 100.0, 10.0) < 0.3       # behind the mask
    assert model.transmission(learned, 180.0, 40.0) > 0.9       # free


def test_a_few_five_minute_samples_are_not_enough_for_a_cell():
    """Four periods of 5 minutes are not the four hours a cell needs."""
    t0 = START + 170 * 86400 + 10 * 3600
    samples = [(t0 + k * FIVE_MIN, 400.0) for k in range(4)]
    learned = model.learn(SITE, GEO, samples, t0 + 3600, period=FIVE_MIN, datasheet_temp_coeff=0.0)
    assert not learned.cells


def test_sky_view_flag_of_earlier_stored_data_is_unknown():
    stored = model.LearnedArray(sky_view=0.95, sky_view_learned=True).as_dict()
    del stored["sky_view_learned"]
    assert model.LearnedArray.from_dict(stored).sky_view_learned is None


def test_sun_paths_are_kept_only_during_a_run(monkeypatch):
    monkeypatch.setattr(model, "_paths", {})                  # outside the session-wide cache of conftest
    monkeypatch.setattr(model, "_paths_users", 0)
    inside = []

    @model.sun_path_cache
    def run():
        first = model._sun_path(SITE, START + 12 * 3600, 3600.0)
        inside.append(model._sun_path(SITE, START + 12 * 3600, 3600.0) is first)
        model._sun_path(SITE, START + 12 * 3600, 300.0)       # 5-minute periods stay uncached
        inside.append(len(model._paths))

    run()
    assert inside == [True, 1]
    assert model._paths == {} and model._paths_users == 0
    assert model._sun_path(SITE, START, 3600.0) and model._paths == {}   # outside a run nothing is kept
